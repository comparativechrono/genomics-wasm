#!/usr/bin/env node
// Real WASM/browser UI checks; scientific native comparisons are a separate gate.
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { createHash, randomUUID } from 'node:crypto';
import { mkdir, readFile, readdir, stat, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { extname, join, resolve, sep } from 'node:path';
import { chromium, firefox, webkit } from 'playwright';
import { gunzipSync } from 'node:zlib';
import { DELLY_VERSION } from '../runtime/delly.mjs';

const root = resolve(fileURLToPath(new URL('../', import.meta.url)));
let engine = process.env.BROWSER || 'chromium';
if (process.argv.length > 2) {
  if (process.argv.length !== 4 || process.argv[2] !== '--engine') throw new Error('Usage: test-delly-demo.mjs [--engine chromium|firefox|webkit]');
  engine = process.argv[3];
}
const browserType = { chromium, firefox, webkit }[engine];
if (!browserType) throw new Error('BROWSER or --engine must be chromium, firefox or webkit');
const reportDir = resolve(process.env.DELLY_DEMO_REPORT || join(root, 'reports/delly', engine, 'demo'));
await mkdir(reportDir, { recursive: true });
const hash = bytes => createHash('sha256').update(bytes).digest('hex');
const summary = { schema: 1, runId: randomUUID(), engine, tools: ['delly'], version: DELLY_VERSION, status: 'running', startedAt: new Date().toISOString(), cases: [], sources: {}, assets: {}, downloads: [], requests: [], serverRequests: [], externalRequests: [], pageErrors: [], workerCalls: [] };
const pass = (id, details = {}) => { summary.cases.push({ id, status: 'passed', ...details }); console.log(`[delly ${engine}] PASS ${id}`); };
const mime = { '.html': 'text/html', '.mjs': 'text/javascript', '.js': 'text/javascript', '.css': 'text/css', '.wasm': 'application/wasm', '.json': 'application/json' };
const config = JSON.parse(await readFile(join(root, 'examples/delly/config.json'), 'utf8'));
const truth = JSON.parse(await readFile(join(root, 'datasets/delly/common/truth.json'), 'utf8'));

async function recordTree(directory, target) {
  for (const entry of await readdir(join(root, directory), { withFileTypes: true })) {
    if (entry.name === '__pycache__' || /\.py[co]$/.test(entry.name)) continue;
    const path = `${directory}/${entry.name}`;
    if (entry.isDirectory()) await recordTree(path, target);
    else { assert.ok(entry.isFile(), path); target[path] = hash(await readFile(join(root, path))); }
  }
}
async function serve() {
  const holds = new Map();
  const server = createServer(async (request, response) => {
    // No COOP/COEP: prove the serial module works on an ordinary static host.
    response.setHeader('Cache-Control', 'no-store');
    try {
      const pathname = decodeURIComponent(new URL(request.url, 'http://localhost').pathname);
      const served = { pathname, method: request.method, completed: false }; summary.serverRequests.push(served);
      response.once('finish', () => { served.completed = true; served.status = response.statusCode; });
      const held = holds.get(pathname);
      if (held) { holds.delete(pathname); held.arrived(); await held.unblocked; }
      if (response.destroyed) return;
      const path = resolve(root, `.${pathname}`);
      if (!path.startsWith(`${root}${sep}`)) { response.writeHead(403).end(); return; }
      const filename = (await stat(path)).isDirectory() ? join(path, 'index.html') : path;
      const bytes = await readFile(filename); served.bytes = bytes.length; served.sha256 = hash(bytes);
      response.writeHead(200, { 'Content-Type': mime[extname(filename)] || 'application/octet-stream' }).end(bytes);
    } catch { if (!response.destroyed) response.writeHead(404).end('Not found'); }
  });
  await new Promise((resolve, reject) => { server.once('error', reject); server.listen(0, '127.0.0.1', resolve); });
  return { server, origin: `http://127.0.0.1:${server.address().port}`, hold(pathname) {
    assert.equal(holds.has(pathname), false);
    let arrived, unblock;
    const requested = new Promise(resolve => { arrived = resolve; });
    const unblocked = new Promise(resolve => { unblock = resolve; });
    const value = { arrived, unblocked }; holds.set(pathname, value);
    return { requested, release() { if (holds.get(pathname) === value) holds.delete(pathname); unblock(); } };
  } };
}
async function deadline(promise, ms, message) {
  let timer;
  try { return await Promise.race([promise, new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(message)), ms); })]); }
  finally { clearTimeout(timer); }
}
async function finished(page) {
  await page.waitForFunction(() => !document.getElementById('controls').disabled && !document.getElementById('status').textContent.startsWith('Running '), null, { timeout: 120000 });
  return page.locator('#status').innerText();
}
async function run(page) {
  await page.locator('#run').click();
  const status = await finished(page);
  assert.match(status, /^Exited with status 0 /, `${status}\n${await page.locator('#stderr').innerText()}`);
  assert.doesNotMatch(status, /Missing requested files/);
}
async function outputBytes(page, name, stream) {
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('link', { name: `Download ${name}`, exact: true }).click()]);
  assert.equal(download.suggestedFilename(), name === 'standard output' ? `delly-${DELLY_VERSION}-stdout.txt` : name === 'diagnostics' ? `delly-${DELLY_VERSION}-stderr.txt` : name.split('/').at(-1));
  const bytes = await readFile(await download.path());
  const captured = await page.evaluate(async ({ name, stream }) => {
    const result = window.__dellyResults.at(-1);
    const data = stream === 'stdout' || name === 'standard output' ? result.stdout : name === 'diagnostics' ? result.stderr : result.files.find(file => file.path === `/work/${name}`)?.data;
    if (!data) throw new Error(`Worker output was not captured: ${name}`);
    const digest = await crypto.subtle.digest('SHA-256', data);
    return { bytes: data.length, sha256: [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('') };
  }, { name, stream });
  assert.equal(bytes.length, captured.bytes); assert.equal(hash(bytes), captured.sha256, `Download bytes differ from worker output: ${name}`);
  summary.downloads.push({ name, ...captured }); return bytes;
}
function checkVcf(bytes, { variant = 'DEL' } = {}) {
  const text = bytes.toString();
  assert.match(text, /^##fileformat=VCFv4\./); assert.match(text, /^#CHROM\t/m);
  const rows = text.split('\n').filter(line => line && !line.startsWith('#')).map(line => line.split('\t'));
  if (variant) {
    assert.ok(rows.length > 0, 'Discovery must find a synthetic structural variant');
    const expected = truth.variants.find(item => item.type === variant);
    assert.ok(rows.some(row => row[0] === expected.chrom && Math.abs(Number(row[1]) - expected.start) < 100 && new RegExp(`(?:^|;)SVTYPE=${variant}(?:;|$)`).test(row[7])), `Expected synthetic ${variant} not found near its independent truth position`);
  }
  return rows;
}
function checkBcf(bytes) { assert.equal(gunzipSync(bytes).subarray(0, 3).toString(), 'BCF'); }
function checkIndex(bytes) { assert.equal(gunzipSync(bytes).subarray(0, 3).toString(), 'CSI'); }
function variantTypes(rows) { return rows.map(row => row[7].match(/(?:^|;)SVTYPE=([^;]+)/)[1]).sort(); }

let browser, page, host, held;
try {
  await recordTree('dist/delly', summary.assets);
  await recordTree('examples/delly', summary.sources);
  await recordTree('datasets/delly', summary.sources);
  for (const path of ['runtime/index.mjs', 'runtime/delly.mjs', 'runtime/execute.mjs', 'runtime/worker.mjs', 'scripts/test-delly-demo.mjs']) summary.sources[path] = hash(await readFile(join(root, path)));
  host = await serve(); browser = await browserType.launch({ headless: true }); summary.browserVersion = browser.version();
  const context = await browser.newContext({ viewport: { width: 1100, height: 950 } }); context.setDefaultTimeout(30000);
  context.on('request', request => { summary.requests.push(request.url()); if (/^https?:/.test(request.url()) && new URL(request.url()).origin !== host.origin) summary.externalRequests.push(request.url()); });
  await context.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (/^https?:$/.test(url.protocol) && url.origin !== host.origin) { summary.externalRequests.push(url.href); await route.abort('blockedbyclient'); }
    else await route.continue();
  });
  await context.addInitScript(() => {
    window.__dellyCalls = []; window.__dellyResults = [];
    const OriginalWorker = window.Worker;
    window.Worker = class extends OriginalWorker {
      constructor(url, options) { super(url, options); this.addEventListener('message', event => { if (event.data.type === 'result') window.__dellyResults.push(event.data.result); }); }
      postMessage(message, ...rest) {
        if (Array.isArray(message.args)) window.__dellyCalls.push({ args: message.args, moduleUrl: message.moduleUrl, inputs: message.files.map(file => file.path) });
        return super.postMessage(message, ...rest);
      }
    };
  });
  page = await context.newPage(); page.on('pageerror', error => summary.pageErrors.push(error.message));
  await page.goto(`${host.origin}/examples/delly/`);
  await page.waitForFunction(() => document.getElementById('status').textContent.startsWith('Ready.'));
  assert.equal(await page.evaluate(() => crossOriginIsolated), false); pass('ordinary-http-without-isolation');

  await page.locator('#load-data').click();
  await page.waitForFunction(() => document.getElementById('status').textContent.startsWith('Synthetic data loaded.'));
  assert.equal(await page.locator('#files li').count(), config.datasets.synthetic.files.length);
  await run(page);
  const shortVcf = await outputBytes(page, 'short.vcf', 'stdout'); const shortRows = checkVcf(shortVcf);
  assert.deepEqual(variantTypes(shortRows), ['DEL']);
  assert.match(await page.locator('#preview').innerText(), /^##fileformat=VCF/);
  await outputBytes(page, 'standard output'); await outputBytes(page, 'diagnostics');
  await page.screenshot({ path: join(reportDir, 'short-read-discovery.png'), fullPage: true });
  pass('short-read-discovery-viewable-vcf', { records: shortRows.length });

  await page.locator('#command').selectOption('sr-bcf'); await run(page);
  checkBcf(await outputBytes(page, 'short.bcf')); checkIndex(await outputBytes(page, 'short.bcf.csi'));
  await page.locator('#result-file').selectOption('/work/short.bcf');
  assert.match(await page.locator('#preview').innerText(), /^Compressed or binary file/);
  assert.equal(await page.getByRole('link', { name: 'Download short.vcf', exact: true }).count(), 1);
  pass('binary-bcf-and-csi-exact-downloads');

  await page.locator('#command').selectOption('merge'); await run(page);
  checkBcf(await outputBytes(page, 'sites.bcf')); checkIndex(await outputBytes(page, 'sites.bcf.csi'));
  assert.ok((await page.evaluate(() => window.__dellyCalls.at(-1).inputs)).includes('/work/short.bcf'));
  await page.locator('#command').selectOption('genotype'); await run(page);
  checkBcf(await outputBytes(page, 'genotype.bcf')); checkIndex(await outputBytes(page, 'genotype.bcf.csi'));
  assert.ok((await page.evaluate(() => window.__dellyCalls.at(-1).inputs)).includes('/work/sites.bcf.csi'));
  await page.locator('#command').selectOption('genotype-vcf'); await run(page);
  const genotypeRows = checkVcf(await outputBytes(page, 'genotype.vcf', 'stdout'));
  assert.ok(genotypeRows.some(row => /(?:^|;)SVTYPE=DEL(?:;|$)/.test(row[7]) && row[9].split(':')[row[8].split(':').indexOf('GT')] === '0/1'));
  pass('merge-then-genotype-generated-bcf-without-reupload');

  await page.locator('#command').selectOption('lr'); await run(page);
  checkBcf(await outputBytes(page, 'long.bcf')); checkIndex(await outputBytes(page, 'long.bcf.csi'));
  await page.locator('#command').selectOption('lr-vcf'); await run(page);
  const longRows = checkVcf(await outputBytes(page, 'long.vcf', 'stdout'));
  assert.deepEqual(variantTypes(longRows), ['BND', 'DEL', 'DUP', 'INS', 'INV']);
  pass('long-read-discovery-bcf-and-viewable-vcf', { records: longRows.length });

  await page.locator('#command').selectOption('filter'); await run(page);
  checkBcf(await outputBytes(page, 'filtered.bcf')); checkIndex(await outputBytes(page, 'filtered.bcf.csi'));
  await page.locator('#command').selectOption('filter-vcf'); await run(page);
  const filteredRows = checkVcf(await outputBytes(page, 'filtered.vcf', 'stdout'), { variant: 'INS' });
  assert.deepEqual(variantTypes(filteredRows), ['BND', 'INS', 'INV']);
  await page.screenshot({ path: join(reportDir, 'germline-filtering.png'), fullPage: true });
  pass('long-read-calls-to-germline-filtered-bcf-and-vcf', { records: filteredRows.length });

  await page.locator('#command').selectOption('asm'); await run(page);
  const assemblyRows = checkVcf(await outputBytes(page, 'assembly.vcf', 'stdout'));
  assert.deepEqual(variantTypes(assemblyRows), ['DEL', 'DUP', 'INS', 'INV']);
  const insertion = truth.variants.find(item => item.type === 'INS');
  assert.ok(assemblyRows.some(row => row[0] === insertion.chrom && Math.abs(Number(row[1]) - insertion.start) < 100 && /(?:^|;)SVTYPE=INS(?:;|$)/.test(row[7])));
  pass('assembly-variant-discovery', { records: assemblyRows.length });

  await page.locator('#command').selectOption('cnv'); await run(page);
  checkBcf(await outputBytes(page, 'cnv.bcf')); checkIndex(await outputBytes(page, 'cnv.bcf.csi'));
  assert.ok(gunzipSync(await outputBytes(page, 'coverage.gz')).length > 0);
  const segments = (await outputBytes(page, 'segments.bed')).toString().trim().split('\n').filter(line => !line.startsWith('#')).map(line => line.split('\t'));
  for (const expected of truth.cnv) assert.ok(segments.some(row => row[0] === expected.chrom && Math.abs(Number(row[1]) - expected.start) <= 2000 && Math.abs(Number(row[2]) - expected.end) <= 2000 && Math.abs(Number(row[4]) - expected.copyNumber) <= 0.2), `CNV segment near ${expected.chrom}:${expected.start}-${expected.end}, CN=${expected.copyNumber} missing`);
  pass('toy-genome-cnv-coverage-and-segmentation', { segments: segments.length });

  for (const command of ['asm-help', 'cnv-help']) {
    await page.locator('#command').selectOption(command);
    await page.locator('#run').click();
    assert.match(await finished(page), command === 'cnv-help' ? /^Exited with status 1 / : /^Exited with status 0 /);
    assert.match(await page.locator('#stderr').innerText(), /[Uu]sage|[Oo]ptions/);
  }
  pass('assembly-and-cnv-upstream-help');

  await page.locator('#command').selectOption('sr-bcf');
  await page.locator('#arguments').fill(JSON.stringify(['sr', '-g', 'reference.fa', '-o', 'short.bcf', 'absent.bam']));
  await page.locator('#run').click(); assert.match(await finished(page), /^Exited with status (?!0\b)-?\d+ /);
  assert.equal(await page.getByRole('link', { name: 'Download short.bcf', exact: true }).count(), 0);
  assert.equal(await page.getByRole('link', { name: 'Download short.bcf.csi', exact: true }).count(), 0);
  assert.equal(await page.getByRole('link', { name: 'Download long.bcf', exact: true }).count(), 1);
  assert.match((await outputBytes(page, 'diagnostics')).toString(), /absent|open|read|failed|exist/i);
  await page.locator('#command').selectOption('sr-bcf'); await run(page); checkBcf(await outputBytes(page, 'short.bcf'));
  pass('failed-rerun-removes-stale-outputs-and-recovers');

  await page.locator('#arguments').fill('["--version", 7]');
  const before = await page.evaluate(() => window.__dellyCalls.length);
  await page.locator('#run').click(); assert.match(await page.locator('#status').innerText(), /^Check command:/);
  assert.equal(await page.evaluate(() => window.__dellyCalls.length), before);
  await page.locator('#arguments').fill('["--version"]'); await page.locator('#outputs').fill('');
  for (const path of ['../escape.vcf', 'reference.fa', '/tmp/out.vcf', 'reference.fa/child']) {
    await page.locator('#stdout-path').fill(path); await page.locator('#run').click();
    assert.match(await page.locator('#status').innerText(), /^Check command:/);
    assert.equal(await page.evaluate(() => window.__dellyCalls.length), before);
  }
  await page.locator('#stdout-path').fill(''); await page.locator('#outputs').fill('generated.vcf\ngenerated.vcf/child');
  await page.locator('#run').click(); assert.match(await page.locator('#status').innerText(), /^Check command:/);
  assert.equal(await page.evaluate(() => window.__dellyCalls.length), before);
  pass('invalid-arguments-and-conflicting-output-paths-rejected');

  await page.locator('#outputs').fill('missing.bcf');
  await page.locator('#arguments').fill('["--version"]'); await page.locator('#run').click();
  assert.match(await finished(page), /Missing requested files: \/work\/missing.bcf/);
  assert.equal(await page.getByRole('link', { name: 'Download missing.bcf', exact: true }).count(), 0);
  pass('missing-requested-output-is-not-published');

  await page.locator('#command').selectOption('version');
  await page.locator('#arguments').fill(JSON.stringify(['x'.repeat(120000)]));
  await page.locator('#run').click(); assert.match(await finished(page), /^Exited with status 1 /);
  const largeDiagnostics = await outputBytes(page, 'diagnostics'); assert.ok(largeDiagnostics.length > 100000);
  assert.match(await page.locator('#stderr').innerText(), /Preview truncated/);
  assert.ok((await page.locator('#stderr').innerText()).length < largeDiagnostics.length);
  pass('complete-stream-download-beyond-preview-limit');

  await page.locator('#clear').click();
  const fixtures = await Promise.all(['reference.fa', 'reference.fa.fai', 'short.bam', 'short.bam.bai'].map(async name => ({ name, mimeType: 'application/octet-stream', buffer: await readFile(join(root, 'datasets/delly/common', name)) })));
  await page.locator('#upload').setInputFiles(fixtures);
  await page.waitForFunction(() => document.getElementById('status').textContent.startsWith('Files loaded.'));
  await page.locator('#command').selectOption('sr-vcf'); await run(page);
  const uploadedRows = checkVcf(await outputBytes(page, 'short.vcf', 'stdout'));
  assert.deepEqual(uploadedRows, shortRows); pass('uploaded-bam-index-and-reference');

  const uploadFolder = join(root, 'build/delly-demo', summary.runId, 'locus'); await mkdir(uploadFolder, { recursive: true });
  for (const file of fixtures) await writeFile(join(uploadFolder, file.name), file.buffer);
  await page.locator('#clear').click(); await page.locator('#upload-folder').setInputFiles(uploadFolder);
  await page.waitForFunction(() => document.getElementById('status').textContent.startsWith('Files loaded.'));
  await page.locator('#arguments').fill(JSON.stringify(['sr', '-g', 'locus/reference.fa', 'locus/short.bam']));
  await run(page); assert.deepEqual(checkVcf(await outputBytes(page, 'short.vcf', 'stdout')), shortRows);
  assert.ok((await page.evaluate(() => window.__dellyCalls.at(-1).inputs)).includes('/work/locus/short.bam.bai'));
  pass('folder-upload-preserves-relative-paths-and-index-pairing');

  await page.locator('#arguments').fill(JSON.stringify(['sr', '-g', 'locus/reference.fa', '-o', 'locus/calls.bcf', 'locus/short.bam']));
  await page.getByText('Collect an output folder', { exact: true }).click();
  await page.locator('#stdout-path').fill(''); await page.locator('#outputs').fill(''); await page.locator('#output-directories').fill('locus');
  await run(page); checkBcf(await outputBytes(page, 'locus/calls.bcf')); checkIndex(await outputBytes(page, 'locus/calls.bcf.csi'));
  assert.equal(await page.getByRole('link', { name: 'Download locus/reference.fa', exact: true }).count(), 0);
  assert.match(await page.locator('#files').innerText(), /locus\/short.bam.bai/);
  pass('output-folder-collects-bcf-and-index-without-republishing-inputs');
  await page.locator('#output-directories').fill(''); await page.locator('#stdout-path').fill('short.vcf');
  await page.locator('#arguments').fill(JSON.stringify(['sr', '-g', 'locus/reference.fa', 'locus/short.bam']));

  held = host.hold('/dist/delly/delly.wasm');
  await page.locator('#run').click(); await deadline(held.requested, 30000, 'WASM did not reach cancellation hold');
  assert.equal(await page.getByRole('link', { name: 'Download short.vcf', exact: true }).count(), 0);
  await page.locator('#cancel').click(); assert.equal(await finished(page), 'Command cancelled.');
  held.release(); held = null;
  await run(page); checkVcf(await outputBytes(page, 'short.vcf', 'stdout')); pass('in-flight-cancellation-and-recovery');

  await page.locator('#timeout').fill('1'); held = host.hold('/dist/delly/delly.wasm');
  await page.locator('#run').click(); await deadline(held.requested, 30000, 'WASM did not reach timeout hold');
  assert.match(await finished(page), /^TimeoutError:/); assert.equal(await page.getByRole('link', { name: 'Download short.vcf', exact: true }).count(), 0);
  held.release(); held = null;
  await page.locator('#timeout').fill('300'); await run(page); checkVcf(await outputBytes(page, 'short.vcf', 'stdout')); pass('timeout-and-recovery');

  await page.locator('#clear').click();
  assert.equal(await page.locator('#downloads a').count(), 0); assert.equal(await page.locator('#stream-downloads a').count(), 0);
  assert.equal(await page.locator('#files').innerText(), 'No files loaded.'); pass('clear-discards-inputs-and-downloads');
  await page.locator('#command').selectOption('version'); await run(page);
  assert.match((await outputBytes(page, 'diagnostics')).toString(), /Delly version: v2\.8\.2\b/); pass('version-without-inputs');

  assert.deepEqual(summary.externalRequests, []); assert.deepEqual(summary.pageErrors, []);
  summary.workerCalls = await page.evaluate(() => window.__dellyCalls);
  assert.ok(summary.workerCalls.length >= 20);
  assert.ok(summary.workerCalls.every(call => call.moduleUrl === `${host.origin}/dist/delly/delly.mjs`));
  assert.ok(summary.serverRequests.some(request => request.pathname === '/dist/delly/delly.wasm' && request.completed && request.sha256 === summary.assets['dist/delly/delly.wasm']));
  pass('local-only-inputs-and-verified-program-requests'); summary.status = 'passed';
} catch (error) {
  summary.status = 'failed'; summary.error = { name: error.name, message: error.message, stack: error.stack };
  if (page) { await page.screenshot({ path: join(reportDir, 'failure.png'), fullPage: true }).catch(() => {}); summary.workerCalls = await page.evaluate(() => window.__dellyCalls || []).catch(() => []); }
  process.exitCode = 1; console.error(error);
} finally {
  held?.release(); await browser?.close(); host?.server.closeAllConnections(); host?.server.close();
  summary.finishedAt = new Date().toISOString();
  await writeFile(join(reportDir, 'summary.json'), JSON.stringify(summary, null, 2) + '\n');
}
