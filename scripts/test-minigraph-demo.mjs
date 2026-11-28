#!/usr/bin/env node
// Real WASM/browser UI checks; scientific native comparisons are a separate gate.
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { createHash, randomUUID } from 'node:crypto';
import { mkdir, readFile, readdir, stat, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { extname, join, resolve, sep } from 'node:path';
import { chromium, firefox, webkit } from 'playwright';
import { MINIGRAPH_VERSION } from '../runtime/minigraph.mjs';

const root = resolve(fileURLToPath(new URL('../', import.meta.url)));
let engine = process.env.BROWSER || 'chromium';
if (process.argv.length > 2) {
  if (process.argv.length !== 4 || process.argv[2] !== '--engine') throw new Error('Usage: test-minigraph-demo.mjs [--engine chromium|firefox|webkit]');
  engine = process.argv[3];
}
const browserType = { chromium, firefox, webkit }[engine];
if (!browserType) throw new Error('BROWSER or --engine must be chromium, firefox or webkit');
const reportDir = resolve(process.env.MINIGRAPH_DEMO_REPORT || join(root, 'reports/minigraph', engine, 'demo'));
await mkdir(reportDir, { recursive: true });
const hash = bytes => createHash('sha256').update(bytes).digest('hex');
const summary = { schema: 1, runId: randomUUID(), engine, tools: ['minigraph'], version: MINIGRAPH_VERSION, status: 'running', startedAt: new Date().toISOString(), cases: [], sources: {}, assets: {}, downloads: [], requests: [], serverRequests: [], externalRequests: [], pageErrors: [], workerCalls: [] };
const pass = (id, details = {}) => { summary.cases.push({ id, status: 'passed', ...details }); console.log(`[minigraph ${engine}] PASS ${id}`); };
const mime = { '.html': 'text/html', '.mjs': 'text/javascript', '.js': 'text/javascript', '.css': 'text/css', '.wasm': 'application/wasm', '.json': 'application/json' };
const config = JSON.parse(await readFile(join(root, 'examples/minigraph/config.json'), 'utf8'));
const truth = JSON.parse(await readFile(join(root, 'datasets/minigraph/minigraph/truth.json'), 'utf8'));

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
}
async function outputBytes(page, name) {
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('link', { name: `Download ${name}`, exact: true }).click()]);
  assert.equal(download.suggestedFilename(), name === 'standard output' ? `minigraph-${MINIGRAPH_VERSION}-stdout.txt` : name === 'diagnostics' ? `minigraph-${MINIGRAPH_VERSION}-stderr.txt` : name.split('/').at(-1));
  const bytes = await readFile(await download.path());
  const captured = await page.evaluate(async name => {
    const result = window.__minigraphResults.at(-1);
    const data = name === 'diagnostics' ? result.stderr : result.stdout;
    const digest = await crypto.subtle.digest('SHA-256', data);
    return { bytes: data.length, sha256: [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('') };
  }, name);
  assert.equal(bytes.length, captured.bytes); assert.equal(hash(bytes), captured.sha256, `Download bytes differ from worker output: ${name}`);
  summary.downloads.push({ name, ...captured }); return bytes;
}
function checkGaf(bytes) {
  const rows = bytes.toString().trim().split('\n').map(line => line.split('\t'));
  assert.deepEqual(rows.map(row => row[0]).sort(), Object.keys(truth.queries).sort());
  for (const row of rows) {
    assert.ok(row.length >= 12); assert.equal(Number(row[1]), truth.queries[row[0]].length);
    assert.ok(Number(row[3]) - Number(row[2]) > Number(row[1]) * 0.95);
    assert.ok(row.some(field => field.startsWith('cg:Z:')), `${row[0]} missing base-alignment CIGAR`);
  }
  const reverse = rows.find(row => truth.queries[row[0]].orientation === '-');
  assert.ok(reverse && (reverse[4] === '-' || reverse[5].includes('<')), 'Reverse sequence must traverse the graph in reverse');
}

let browser, page, host, held;
try {
  await recordTree('dist/minigraph', summary.assets);
  await recordTree('examples/minigraph', summary.sources);
  await recordTree('datasets/minigraph', summary.sources);
  for (const path of ['runtime/index.mjs', 'runtime/minigraph.mjs', 'runtime/execute.mjs', 'runtime/worker.mjs', 'scripts/test-minigraph-demo.mjs']) summary.sources[path] = hash(await readFile(join(root, path)));
  host = await serve(); browser = await browserType.launch({ headless: true }); summary.browserVersion = browser.version();
  const context = await browser.newContext({ viewport: { width: 1100, height: 950 } }); context.setDefaultTimeout(30000);
  context.on('request', request => { summary.requests.push(request.url()); if (/^https?:/.test(request.url()) && new URL(request.url()).origin !== host.origin) summary.externalRequests.push(request.url()); });
  await context.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (/^https?:$/.test(url.protocol) && url.origin !== host.origin) { summary.externalRequests.push(url.href); await route.abort('blockedbyclient'); }
    else await route.continue();
  });
  await context.addInitScript(() => {
    window.__minigraphCalls = []; window.__minigraphResults = [];
    const OriginalWorker = window.Worker;
    window.Worker = class extends OriginalWorker {
      constructor(url, options) { super(url, options); this.addEventListener('message', event => { if (event.data.type === 'result') window.__minigraphResults.push(event.data.result); }); }
      postMessage(message, ...rest) {
        if (Array.isArray(message.args)) window.__minigraphCalls.push({ args: message.args, moduleUrl: message.moduleUrl, inputs: message.files.map(file => file.path) });
        return super.postMessage(message, ...rest);
      }
    };
  });
  page = await context.newPage(); page.on('pageerror', error => summary.pageErrors.push(error.message));
  await page.goto(`${host.origin}/examples/minigraph/`);
  await page.waitForFunction(() => document.getElementById('status').textContent.startsWith('Ready.'));
  assert.equal(await page.evaluate(() => crossOriginIsolated), false); pass('ordinary-http-without-isolation');

  await page.locator('#load-data').click();
  await page.waitForFunction(() => document.getElementById('status').textContent.startsWith('Synthetic data loaded.'));
  assert.equal(await page.locator('#files li').count(), config.dataset.files.length);
  await run(page);
  const constructed = await outputBytes(page, 'constructed.gfa');
  const graphLines = constructed.toString().trim().split('\n');
  assert.ok(graphLines.filter(line => line.startsWith('S\t')).length >= 3);
  assert.ok(graphLines.filter(line => line.startsWith('L\t')).length >= 3);
  assert.equal(await page.locator('#use-graph').isEnabled(), true);
  await page.screenshot({ path: join(reportDir, 'construction.png'), fullPage: true });
  pass('construct-graph-and-download-exact-bytes');

  await page.locator('#use-graph').click();
  assert.equal(await page.locator('#command').inputValue(), 'map');
  assert.equal(await page.locator('#target-file').inputValue(), 'constructed.gfa');
  assert.equal(await page.locator('#downloads a').count(), 0);
  await run(page); checkGaf(await outputBytes(page, 'mapped.gaf'));
  assert.ok((await page.evaluate(() => window.__minigraphCalls.at(-1).inputs)).includes('/work/constructed.gfa'));
  pass('map-to-constructed-graph-without-reupload');

  // Explicitly return to the independently specified graph for comparisons.
  await page.locator('#target-file').fill('graph.gfa'); await page.locator('#target-file').press('Tab');
  await run(page); const plainGaf = await outputBytes(page, 'mapped.gaf'); checkGaf(plainGaf);
  await page.locator('#query-files').fill('["queries.fa.gz"]'); await page.locator('#query-files').press('Tab');
  await run(page); assert.deepEqual(await outputBytes(page, 'mapped.gaf'), plainGaf);
  await outputBytes(page, 'standard output'); await outputBytes(page, 'diagnostics');
  await page.screenshot({ path: join(reportDir, 'mapping.png'), fullPage: true });
  pass('plain-and-gzip-mapping-match-with-separate-diagnostics');

  await page.locator('#command').selectOption('call'); await run(page);
  const bubbleRows = (await outputBytes(page, 'bubbles.bed')).toString().trim().split('\n');
  assert.ok(bubbleRows.length >= 2 && bubbleRows.every(row => row.split('\t').length >= 4));
  assert.equal(await page.getByRole('link', { name: 'Download mapped.gaf', exact: true }).count(), 0);
  pass('bubble-path-preset-replaces-prior-results');

  await page.locator('#arguments').fill(JSON.stringify(['-cxasm', '-t', '1', 'absent.gfa', 'queries.fa']));
  await page.locator('#run').click(); assert.match(await finished(page), /^Exited with status (?!0\b)-?\d+ /);
  assert.equal(await page.locator('#downloads a').count(), 0); assert.equal(await page.locator('#use-graph').isEnabled(), false);
  assert.match((await outputBytes(page, 'diagnostics')).toString(), /absent|open|read|failed/i);
  await page.locator('#command').selectOption('map'); await run(page); checkGaf(await outputBytes(page, 'mapped.gaf'));
  pass('missing-input-fails-clearly-and-next-command-recovers');

  await page.locator('#arguments').fill('["--version", 7]');
  const before = await page.evaluate(() => window.__minigraphCalls.length);
  await page.locator('#run').click(); assert.match(await page.locator('#status').innerText(), /^Check command:/);
  assert.equal(await page.evaluate(() => window.__minigraphCalls.length), before);
  await page.locator('#arguments').fill('["--version"]');
  for (const path of ['../escape.gaf', 'graph.gfa', '/tmp/out.gaf']) {
    await page.locator('#output-file').fill(path); await page.locator('#run').click();
    assert.match(await page.locator('#status').innerText(), /^Check command:/);
    assert.equal(await page.evaluate(() => window.__minigraphCalls.length), before);
  }
  assert.equal(await page.locator('#downloads a').count(), 0); pass('invalid-arguments-and-conflicting-output-paths-rejected');

  await page.locator('#clear').click();
  const fixtures = await Promise.all(['graph.gfa', 'queries.fa.gz'].map(async name => ({ name, mimeType: 'application/octet-stream', buffer: await readFile(join(root, 'datasets/minigraph/minigraph', name)) })));
  await page.locator('#upload').setInputFiles(fixtures);
  await page.waitForFunction(() => document.getElementById('status').textContent.startsWith('Files loaded.'));
  await page.locator('#command').selectOption('map');
  await page.locator('#target-file').fill('graph.gfa'); await page.locator('#target-file').press('Tab');
  await page.locator('#query-files').fill('["queries.fa.gz"]'); await page.locator('#query-files').press('Tab');
  await run(page); assert.deepEqual(await outputBytes(page, 'mapped.gaf'), plainGaf); pass('uploaded-gfa-and-gzip-sequences');

  const uploadFolder = join(root, 'build/minigraph-demo', summary.runId, 'locus'); await mkdir(uploadFolder, { recursive: true });
  for (const file of fixtures) await writeFile(join(uploadFolder, file.name), file.buffer);
  await page.locator('#clear').click(); await page.locator('#upload-folder').setInputFiles(uploadFolder);
  await page.waitForFunction(() => document.getElementById('status').textContent.startsWith('Files loaded.'));
  await page.locator('#target-file').fill('locus/graph.gfa'); await page.locator('#target-file').press('Tab');
  await page.locator('#query-files').fill('["locus/queries.fa.gz"]'); await page.locator('#query-files').press('Tab');
  await run(page); assert.deepEqual(await outputBytes(page, 'mapped.gaf'), plainGaf);
  assert.ok((await page.evaluate(() => window.__minigraphCalls.at(-1).inputs)).includes('/work/locus/graph.gfa')); pass('folder-upload-preserves-relative-paths');

  const reference = await readFile(join(root, 'datasets/minigraph/minigraph/reference.fa'), 'utf8');
  const largeReference = Array.from({ length: 4 }, (_, i) => reference.replace(/^>[^\n]*/, `>copy${i}`)).join('');
  await page.locator('#upload').setInputFiles({ name: 'large-reference.fa', mimeType: 'text/plain', buffer: Buffer.from(largeReference) });
  await page.waitForFunction(() => document.getElementById('status').textContent.startsWith('Files loaded.'));
  await page.locator('#command').selectOption('construct');
  await page.locator('#target-file').fill('large-reference.fa'); await page.locator('#target-file').press('Tab');
  await page.locator('#query-files').fill('[]'); await page.locator('#query-files').press('Tab');
  await run(page); const largeGraph = await outputBytes(page, 'constructed.gfa');
  assert.ok(largeGraph.length > 100000);
  assert.match(await page.locator('#preview').innerText(), /Preview truncated/);
  assert.ok((await page.locator('#preview').innerText()).length < largeGraph.length);
  assert.equal(largeGraph.toString().split('\n').filter(line => line.startsWith('S\t')).length, 4);
  pass('complete-download-beyond-preview-limit');
  await page.locator('#command').selectOption('map');
  await page.locator('#target-file').fill('locus/graph.gfa'); await page.locator('#target-file').press('Tab');
  await page.locator('#query-files').fill('["locus/queries.fa.gz"]'); await page.locator('#query-files').press('Tab');

  held = host.hold('/dist/minigraph/minigraph.wasm');
  await page.locator('#run').click(); await deadline(held.requested, 30000, 'WASM did not reach cancellation hold');
  assert.equal(await page.locator('#downloads a').count(), 0);
  await page.locator('#cancel').click(); assert.equal(await finished(page), 'Command cancelled.');
  held.release(); held = null;
  await run(page); checkGaf(await outputBytes(page, 'mapped.gaf')); pass('in-flight-cancellation-and-recovery');

  await page.locator('#timeout').fill('1'); held = host.hold('/dist/minigraph/minigraph.wasm');
  await page.locator('#run').click(); await deadline(held.requested, 30000, 'WASM did not reach timeout hold');
  assert.match(await finished(page), /^TimeoutError:/); assert.equal(await page.locator('#downloads a').count(), 0);
  held.release(); held = null;
  await page.locator('#timeout').fill('300'); await run(page); checkGaf(await outputBytes(page, 'mapped.gaf')); pass('timeout-and-recovery');

  await page.locator('#clear').click();
  assert.equal(await page.locator('#downloads a').count(), 0); assert.equal(await page.locator('#stream-downloads a').count(), 0);
  assert.equal(await page.locator('#files').innerText(), 'No files loaded.'); pass('clear-discards-inputs-and-downloads');
  await page.locator('#command').selectOption('version'); await run(page);
  assert.match((await outputBytes(page, 'minigraph-version.txt')).toString(), /^0\.21(?:-|\b)/); pass('version-without-inputs');

  assert.deepEqual(summary.externalRequests, []); assert.deepEqual(summary.pageErrors, []);
  summary.workerCalls = await page.evaluate(() => window.__minigraphCalls);
  assert.ok(summary.workerCalls.length >= 10);
  assert.ok(summary.workerCalls.every(call => call.moduleUrl === `${host.origin}/dist/minigraph/minigraph.mjs`));
  assert.ok(summary.serverRequests.some(request => request.pathname === '/dist/minigraph/minigraph.wasm' && request.completed && request.sha256 === summary.assets['dist/minigraph/minigraph.wasm']));
  pass('local-only-inputs-and-verified-program-requests'); summary.status = 'passed';
} catch (error) {
  summary.status = 'failed'; summary.error = { name: error.name, message: error.message, stack: error.stack };
  if (page) { await page.screenshot({ path: join(reportDir, 'failure.png'), fullPage: true }).catch(() => {}); summary.workerCalls = await page.evaluate(() => window.__minigraphCalls || []).catch(() => []); }
  process.exitCode = 1; console.error(error);
} finally {
  held?.release(); await browser?.close(); host?.server.closeAllConnections(); host?.server.close();
  summary.finishedAt = new Date().toISOString();
  await writeFile(join(reportDir, 'summary.json'), JSON.stringify(summary, null, 2) + '\n');
}
