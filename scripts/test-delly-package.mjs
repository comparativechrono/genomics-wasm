#!/usr/bin/env node
/** Execute every packaged WASM case against retained, hash-verified native evidence. */
import assert from 'node:assert/strict';
import {createHash, randomUUID} from 'node:crypto';
import {readFile, writeFile, mkdir} from 'node:fs/promises';
import {spawnSync} from 'node:child_process';
import {dirname, join, resolve} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = resolve(process.env.DELLY_PACKAGE_ROOT || fileURLToPath(new URL('../', import.meta.url)));
const reportDir = resolve(process.env.DELLY_PACKAGE_REPORT || join(root, 'reports/delly/package-node'));
const hash = data => createHash('sha256').update(data).digest('hex');
const json = async path => JSON.parse(await readFile(join(root, path), 'utf8'));
const report = {schema: 1, tool: 'delly', version: '2.8.2', runId: randomUUID(), node: process.version,
  root, status: 'running', startedAt: new Date().toISOString(), cases: []};
await mkdir(reportDir, {recursive: true});

try {
  // Verify the relocated bundle before executing any packaged code.
  const sums = (await readFile(join(root, 'SHA256SUMS'), 'utf8')).trim().split('\n');
  for (const line of sums) {
    const match = /^([0-9a-f]{64})  ([^\r\n]+)$/.exec(line);
    assert.ok(match, 'Valid checksum manifest entry');
    const [, checksum, name] = match;
    assert.ok(!name.startsWith('/') && !name.includes('\\') && !name.split('/').some(part => ['', '.', '..'].includes(part)), 'Safe checksum path');
    assert.equal(hash(await readFile(join(root, name))), checksum, `Packaged checksum: ${name}`);
  }
  const release = await json('release.json');
  assert.equal(release.tool, 'delly');
  assert.equal(release.upstreamVersion, '2.8.2');
  assert.deepEqual([...release.testedEngines].sort(), ['chromium', 'firefox', 'node', 'webkit']);
  const parser = spawnSync('python3', ['-c', 'import pysam; print(pysam.__version__)'], {encoding: 'utf8'});
  if (parser.error) throw parser.error;
  assert.equal(parser.status, 0, 'Install the pinned Python dependency: python3 -m pip install -r requirements-dev.txt\n' + parser.stderr);
  assert.equal(parser.stdout.trim(), '0.23.3', 'Use the pinned independent HTS parser');
  report.pysam = parser.stdout.trim();
  const identityRaw = await readFile(join(root, 'validation-reports/identity/summary.json'));
  assert.equal(hash(identityRaw), release.identityRegressionReportSha256, 'Compiler regression evidence is release-bound');
  const plan = await json('validation/delly/cases.json');
  const baselinePath = 'validation-reports/node/summary-delly-all.json';
  const baselineRaw = await readFile(join(root, baselinePath));
  assert.equal(hash(baselineRaw), release.reports.node, 'Native evidence report is release-bound');
  const baseline = JSON.parse(baselineRaw);
  const evidence = join(root, 'validation-reports/node', baseline.runId);
  const {DellyRunner} = await import(pathToFileURL(join(root, 'runtime/delly.mjs')));
  for (const dataset of plan.datasets) {
    const baseFiles = new Map(await Promise.all(plan.tools.delly.fixtureInputs.map(async path =>
      [path, await readFile(join(root, 'datasets/delly', dataset, path))])));
    const cache = new Map();
    for (const spec of plan.tools.delly.cases.filter(item => !item.datasets || item.datasets.includes(dataset))) {
      if (!spec.executions.includes('wasm')) continue;
      const id = `delly-${dataset}-${spec.id}`;
      const record = {id, args: spec.args, status: 'running'};
      report.cases.push(record);
      console.log(`[Delly package] ${id}`);
      const inputs = new Map(baseFiles);
      for (const source of spec.inputsFrom || []) {
        let data;
        if (!source.target || source.target === 'wasm') data = cache.get(source.case)?.get(source.path);
        else data = await readFile(join(evidence, `delly-${dataset}-${source.case}`, source.target, source.path));
        assert.ok(data, `Derived input exists: ${source.case}/${source.path}`);
        if (source.transform) {
          assert.equal(source.transform, 'remove-final-newline');
          assert.equal(data.at(-1), 10);
          data = data.subarray(0, data.length - 1);
        }
        inputs.set(source.as, data);
      }
      for (const [name, value] of Object.entries(spec.extraFiles || {})) inputs.set(name, Buffer.from(value));
      for (const name of spec.omitInputs || []) inputs.delete(name);
      const files = [...inputs].map(([path, data]) => ({path, data}));
      const result = await new DellyRunner({baseUrl: pathToFileURL(`${join(root, 'dist/delly')}/`)})
        .run(spec.args, {files, outputs: spec.outputs.filter(path => path !== spec.stdoutFile && path !== spec.stderrFile),
          stdin: spec.stdinFile ? inputs.get(spec.stdinFile) : undefined, timeoutMs: 300000});
      const outputs = new Map(result.files.map(file => [file.path.replace(/^\/work\//, ''), Buffer.from(file.data)]));
      if (spec.stdoutFile) outputs.set(spec.stdoutFile, Buffer.from(result.stdout));
      if (spec.stderrFile) outputs.set(spec.stderrFile, Buffer.from(result.stderr));
      const directory = join(reportDir, report.runId, id);
      await mkdir(directory, {recursive: true});
      await writeFile(join(directory, 'stdout.txt'), result.stdout);
      await writeFile(join(directory, 'stderr.txt'), result.stderr);
      for (const [name, bytes] of outputs) {
        await mkdir(dirname(join(directory, name)), {recursive: true});
        await writeFile(join(directory, name), bytes);
      }
      Object.assign(record, {exitCode: result.exitCode, missingOutputs: result.missingOutputs,
        inputs: Object.fromEntries([...inputs].map(([name, bytes]) => [name, hash(bytes)])),
        outputs: Object.fromEntries([...outputs].map(([name, bytes]) => [name, hash(bytes)]))});
      assert.ok(Number.isInteger(result.exitCode), 'Normal program exit');
      const original = baseline.cases.find(item => item.id === id).executions.wasm;
      assert.deepEqual([...outputs.keys()].sort(), Object.keys(original.files).sort(), 'Output inventory matches release evidence');
      assert.deepEqual(result.missingOutputs, original.missingOutputs, 'Missing-output inventory matches release evidence');
      const canonical = result.exitCode < 0 ? result.exitCode & 255 : result.exitCode;
      if (['failure', 'restriction'].includes(spec.kind)) {
        assert.notEqual(canonical, 0, 'Invalid input fails');
        if (spec.expectedExitCode !== undefined) assert.equal(canonical, spec.expectedExitCode);
        assert.equal(canonical, original.canonicalExitCode, 'Failure exit matches release evidence');
        assert.match(Buffer.from(result.stdout).toString() + Buffer.from(result.stderr).toString(), new RegExp(spec.diagnosticRegex, 'i'));
      } else {
        assert.equal(canonical, 0, Buffer.from(result.stderr).toString());
        assert.deepEqual(result.missingOutputs, []);
        const baselineId = `delly-${dataset}-${spec.kind === 'repeat' ? spec.baseline : spec.id}`;
        const comparisonPath = join(directory, 'comparison.json');
        const compared = spawnSync('python3', ['-B', join(root, 'validation/delly/compare.py'),
          join(evidence, baselineId, 'native'), directory, '--tool', 'delly', '--dataset', dataset,
          '--case', spec.id, '--actual-target', 'wasm', '--manifest', join(root, 'datasets/delly/manifest.json'),
          '--report', comparisonPath], {encoding: 'utf8', maxBuffer: 16 * 1024 * 1024});
        if (compared.error) throw compared.error;
        assert.equal(compared.status, 0, compared.stdout + compared.stderr);
        record.comparison = JSON.parse(await readFile(comparisonPath, 'utf8'));
        assert.equal(record.comparison.equal, true);
      }
      cache.set(spec.id, outputs);
      record.status = 'passed';
    }
  }
  assert.equal(report.cases.length, baseline.expectedCases.length, 'Standalone test covers the complete released case inventory');
  report.status = 'passed';
} catch (error) {
  report.status = 'failed';
  report.error = error.stack;
  console.error(error.stack);
  process.exitCode = 1;
} finally {
  report.finishedAt = new Date().toISOString();
  await writeFile(join(reportDir, 'summary.json'), JSON.stringify(report, null, 2) + '\n');
  console.log(`Delly package: ${report.status}; ${report.cases.filter(item => item.status === 'passed').length}/${report.cases.length} cases`);
}
