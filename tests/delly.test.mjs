import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { gunzipSync } from 'node:zlib';
import { DellyRunner, DELLY_VERSION } from '../runtime/delly.mjs';

test('Delly runner selects the pinned local module and validates directory URLs', () => {
  assert.equal(DELLY_VERSION, '2.8.2');
  assert.equal(new DellyRunner().moduleUrl, new URL('../dist/delly/delly.mjs', import.meta.url).href);
  assert.equal(new DellyRunner({ baseUrl: 'https://example.test/tools/' }).moduleUrl, 'https://example.test/tools/delly.mjs');
  assert.equal(new DellyRunner().waitForExit, false);
  for (const baseUrl of ['https://example.test/tools', 'data:text/plain,example/']) assert.throws(() => new DellyRunner({ baseUrl }), TypeError);
});

// Source-only checkouts skip actual-binary integration checks. Scientific native
// comparisons and all-browser UI verification are separate mandatory gates.
const built = existsSync(new URL('../dist/delly/delly.wasm', import.meta.url));
const runner = new DellyRunner(), decode = bytes => new TextDecoder().decode(bytes);
test('actual Delly preserves upstream version/help and recovers after a missing input', { skip: !built }, async () => {
  const failed = await runner.run(['sr', '-g', 'absent.fa', 'absent.bam'], { timeoutMs: 30000 });
  assert.notEqual(failed.exitCode, 0);
  assert.match(decode(failed.stderr), /absent|failed|open|read|exist/i);
  const recovered = await runner.run(['--version'], { timeoutMs: 30000 });
  assert.equal(recovered.exitCode, 0);
  assert.match(decode(recovered.stderr), /Delly version: v2\.8\.2\b/);
  for (const command of ['sr', 'lr', 'asm', 'cnv', 'merge', 'filter']) {
    const help = await runner.run([command, '--help'], { timeoutMs: 30000 });
    assert.equal(help.exitCode, command === 'cnv' ? 1 : 0, decode(help.stderr));
    assert.match(decode(help.stderr) + decode(help.stdout), /[Uu]sage|[Oo]ptions/);
  }
});

test('actual Delly retains indexed binary results for a fresh subsequent command', { skip: !built }, async () => {
  const files = await Promise.all(['reference.fa', 'reference.fa.fai', 'short.bam', 'short.bam.bai'].map(async path => ({
    path, data: await readFile(new URL(`../datasets/delly/common/${path}`, import.meta.url)),
  })));
  const before = files.map(file => Buffer.from(file.data));
  const called = await runner.run(['sr', '-g', 'reference.fa', '-o', 'short.bcf', 'short.bam'], { files, outputs: ['short.bcf', 'short.bcf.csi'], timeoutMs: 120000 });
  assert.equal(called.exitCode, 0, decode(called.stderr)); assert.deepEqual(called.missingOutputs, []);
  assert.equal(gunzipSync(called.files.find(file => file.path === '/work/short.bcf').data).subarray(0, 3).toString(), 'BCF');
  assert.equal(gunzipSync(called.files.find(file => file.path === '/work/short.bcf.csi').data).subarray(0, 3).toString(), 'CSI');
  const filtered = await runner.run(['filter', '-f', 'germline', 'short.bcf'], { files: called.files, timeoutMs: 120000 });
  assert.equal(filtered.exitCode, 0, decode(filtered.stderr)); assert.match(decode(filtered.stdout), /^##fileformat=VCF/);
  for (let i = 0; i < files.length; i++) assert.deepEqual(files[i].data, before[i]);
});

test('actual Delly can be cancelled or timed out and run again', { skip: !built }, async () => {
  const controller = new AbortController();
  const pending = runner.run(['--version'], { signal: controller.signal, timeoutMs: 30000 }); controller.abort();
  await assert.rejects(pending, { name: 'AbortError' });
  await assert.rejects(runner.run(['--version'], { timeoutMs: 1 }), { name: 'TimeoutError' });
  assert.equal((await runner.run(['--version'], { timeoutMs: 30000 })).exitCode, 0);
});
