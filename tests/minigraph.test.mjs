import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { MinigraphRunner, MINIGRAPH_VERSION } from '../runtime/minigraph.mjs';

test('minigraph runner selects the pinned local module and validates directory URLs', () => {
  assert.equal(MINIGRAPH_VERSION, '0.21');
  assert.equal(new MinigraphRunner().moduleUrl, new URL('../dist/minigraph/minigraph.mjs', import.meta.url).href);
  assert.equal(new MinigraphRunner({ baseUrl: 'https://example.test/tools/' }).moduleUrl, 'https://example.test/tools/minigraph.mjs');
  assert.equal(new MinigraphRunner().waitForExit, false);
  for (const baseUrl of ['https://example.test/tools', 'data:text/plain,example/']) assert.throws(() => new MinigraphRunner({ baseUrl }), TypeError);
});

// Scientific validation is mandatory separately. Source-only checkouts skip
// these actual-binary integration checks instead of pretending a mock is WASM.
const built = existsSync(new URL('../dist/minigraph/minigraph.wasm', import.meta.url));
const runner = new MinigraphRunner(), decode = bytes => new TextDecoder().decode(bytes);
test('actual minigraph reports its upstream version and recovers after a missing input', { skip: !built }, async () => {
  const failed = await runner.run(['-cxasm', '-t', '1', 'absent.gfa', 'absent.fa'], { timeoutMs: 30000 });
  assert.notEqual(failed.exitCode, 0);
  assert.match(decode(failed.stderr), /absent|failed|open|read/i);
  const recovered = await runner.run(['--version'], { timeoutMs: 30000 });
  assert.equal(recovered.exitCode, 0);
  assert.match(decode(recovered.stdout), /^0\.21(?:-|\b)/);
});

test('actual minigraph maps plain and gzip queries identically without detaching caller inputs', { skip: !built }, async () => {
  const files = await Promise.all(['graph.gfa', 'queries.fa', 'queries.fa.gz'].map(async path => ({
    path, data: await readFile(new URL(`../datasets/minigraph/minigraph/${path}`, import.meta.url)),
  })));
  const before = files.map(file => Buffer.from(file.data));
  const options = { files, timeoutMs: 60000 };
  const plain = await runner.run(['-cxasm', '-t', '1', 'graph.gfa', 'queries.fa'], options);
  const compressed = await runner.run(['-cxasm', '-t', '1', 'graph.gfa', 'queries.fa.gz'], options);
  assert.equal(plain.exitCode, 0, decode(plain.stderr));
  assert.equal(compressed.exitCode, 0, decode(compressed.stderr));
  assert.deepEqual(plain.stdout, compressed.stdout);
  const rows = decode(plain.stdout).trim().split('\n').map(line => line.split('\t'));
  assert.ok(rows.length >= 3 && rows.every(row => row.length >= 12));
  assert.ok(rows.some(row => row.some(field => field.startsWith('cg:Z:'))));
  for (let i = 0; i < files.length; i++) assert.deepEqual(files[i].data, before[i]);
});

test('actual minigraph can be cancelled or timed out and run again', { skip: !built }, async () => {
  const controller = new AbortController();
  const pending = runner.run(['--version'], { signal: controller.signal, timeoutMs: 30000 }); controller.abort();
  await assert.rejects(pending, { name: 'AbortError' });
  await assert.rejects(runner.run(['--version'], { timeoutMs: 1 }), { name: 'TimeoutError' });
  assert.equal((await runner.run(['--version'], { timeoutMs: 30000 })).exitCode, 0);
});
