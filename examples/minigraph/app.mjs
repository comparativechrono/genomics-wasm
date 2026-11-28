import { MinigraphRunner, MINIGRAPH_VERSION } from '../../runtime/minigraph.mjs';
import { workspacePath } from '../../runtime/index.mjs';

const $ = id => document.getElementById(id);
const inputs = new Map(), urls = [], decoder = new TextDecoder();
let config, controller, graphResult;

function busy(active) {
  $('controls').disabled = active;
  for (const id of ['load-data', 'upload', 'upload-folder', 'clear']) $(id).disabled = active;
  $('cancel').disabled = !active;
  $('use-graph').disabled = active || !graphResult;
}
function resetResults() {
  graphResult = null; $('use-graph').disabled = true;
  urls.splice(0).forEach(url => URL.revokeObjectURL(url));
  for (const id of ['downloads', 'stream-downloads']) $(id).replaceChildren();
  for (const id of ['preview', 'stderr']) $(id).textContent = 'No output yet.';
}
function download(container, label, path, bytes) {
  const url = URL.createObjectURL(new Blob([bytes], { type: 'application/octet-stream' })); urls.push(url);
  const anchor = document.createElement('a');
  anchor.className = 'download'; anchor.href = url; anchor.download = path.split('/').at(-1); anchor.textContent = label;
  $(container).append(anchor);
}
function preview(bytes) {
  if (!bytes.length) return '(empty)';
  if (bytes.subarray(0, 8192).includes(0) || (bytes[0] === 0x1f && bytes[1] === 0x8b)) return `Binary or compressed data (${bytes.length.toLocaleString()} bytes). Download the original file.`;
  return decoder.decode(bytes.subarray(0, 100000)) + (bytes.length > 100000 ? '\n[Preview truncated. Download the complete file.]' : '');
}
function refreshFiles() {
  $('files').replaceChildren(...[...inputs].map(([path, bytes]) => {
    const item = document.createElement('li'); item.textContent = `${path.slice(6)} (${bytes.length.toLocaleString()} bytes)`; return item;
  }));
  if (!inputs.size) { const item = document.createElement('li'); item.textContent = 'No files loaded.'; $('files').append(item); }
}
function stringArray(text, label) {
  const value = JSON.parse(text);
  if (!Array.isArray(value) || value.some(item => typeof item !== 'string' || item.includes('\0'))) throw new Error(`${label} must be a JSON array of strings without NUL characters.`);
  return value;
}
function fillPreset({ operationChanged = false } = {}) {
  const command = config.commands[$('command').value];
  $('command-description').textContent = command.description;
  if (operationChanged) $('output-file').value = command.output;
  try {
    const queries = stringArray($('query-files').value, 'Query filenames');
    $('arguments').value = JSON.stringify(command.noInputs ? command.flags : [...command.flags, '-t', '1', $('target-file').value.trim(), ...queries], null, 2);
  } catch (error) { $('status').textContent = `Check inputs: ${error.message}`; }
}
function examplePreset() {
  const preset = config.commands[$('command').value];
  $('target-file').value = preset.target ?? config.commands.construct.target;
  $('query-files').value = JSON.stringify(preset.queries ?? config.commands.construct.queries, null, 2);
  fillPreset({ operationChanged: true });
}
async function loadExample() {
  if (controller) return;
  const current = new AbortController(); controller = current; busy(true); resetResults();
  $('status').textContent = 'Loading synthetic data…';
  try {
    const base = new URL(config.dataset.path, import.meta.url);
    const files = await Promise.all(config.dataset.files.map(async name => {
      const response = await fetch(new URL(name, base), { signal: current.signal });
      if (!response.ok) throw new Error(`Could not load ${name} (HTTP ${response.status}). See the setup instructions.`);
      return [workspacePath(name), new Uint8Array(await response.arrayBuffer())];
    }));
    if (current.signal.aborted) throw new DOMException('Loading cancelled', 'AbortError');
    inputs.clear(); for (const [path, bytes] of files) inputs.set(path, bytes);
    refreshFiles(); examplePreset(); $('status').textContent = 'Synthetic data loaded. Choose an operation and run it.';
  } catch (error) { $('status').textContent = error.name === 'AbortError' ? 'Loading cancelled.' : `Error: ${error.message}`; }
  finally { controller = null; busy(false); }
}
async function upload(event) {
  if (controller) return;
  busy(true); $('cancel').disabled = true;
  try {
    const files = await Promise.all([...event.target.files].map(async file => [workspacePath(file.webkitRelativePath || file.name), new Uint8Array(await file.arrayBuffer())]));
    for (const [path, bytes] of files) inputs.set(path, bytes);
    resetResults(); refreshFiles(); $('status').textContent = 'Files loaded. Set the target and query filenames before running.';
  } catch (error) { $('status').textContent = `Error: ${error.message}`; }
  finally { event.target.value = ''; busy(false); }
}
$('load-data').addEventListener('click', loadExample);
$('upload').addEventListener('change', upload);
$('upload-folder').addEventListener('change', upload);
$('command').addEventListener('change', () => {
  // Switch example filenames only while those exact example inputs exist.
  const preset = config.commands[$('command').value];
  if (preset.target && inputs.has(workspacePath(preset.target)) && preset.queries.every(path => inputs.has(workspacePath(path)))) examplePreset();
  else fillPreset({ operationChanged: true });
});
for (const id of ['target-file', 'query-files']) $(id).addEventListener('change', () => fillPreset());
$('cancel').addEventListener('click', () => controller?.abort());
$('clear').addEventListener('click', () => { inputs.clear(); resetResults(); refreshFiles(); $('status').textContent = 'Files cleared.'; });
$('use-graph').addEventListener('click', () => {
  if (controller || !graphResult) return;
  const { path, data } = graphResult; inputs.set(path, data); refreshFiles();
  $('command').value = 'map'; $('target-file').value = path.slice(6);
  const exampleQueries = config.commands.map.queries;
  if (exampleQueries.every(name => inputs.has(workspacePath(name)))) $('query-files').value = JSON.stringify(exampleQueries, null, 2);
  fillPreset({ operationChanged: true }); resetResults();
  $('status').textContent = 'Constructed graph added to inputs. Choose query sequences and run mapping.';
});
$('command-form').addEventListener('submit', async event => {
  event.preventDefault(); if (controller) return;
  let args, outputPath, timeoutMs;
  try {
    args = stringArray($('arguments').value, 'Arguments');
    outputPath = workspacePath($('output-file').value.trim());
    if ([...inputs.keys()].some(path => path === outputPath || path.startsWith(`${outputPath}/`) || outputPath.startsWith(`${path}/`))) throw new Error('Choose an output filename separate from the loaded input paths.');
    timeoutMs = Number($('timeout').value) * 1000;
    if (!Number.isInteger(timeoutMs) || timeoutMs < 1000 || timeoutMs > 3600000) throw new Error('The time limit must be between 1 and 3600 seconds.');
  } catch (error) { resetResults(); $('status').textContent = `Check command: ${error.message}`; return; }
  const current = new AbortController(); controller = current; busy(true); resetResults();
  $('status').textContent = `Running minigraph ${MINIGRAPH_VERSION}… The first command also loads the program.`;
  const started = performance.now();
  try {
    const result = await new MinigraphRunner().run(args, {
      files: [...inputs].map(([path, data]) => ({ path, data })), signal: current.signal, timeoutMs,
    });
    $('preview').textContent = preview(result.stdout); $('stderr').textContent = preview(result.stderr);
    download('stream-downloads', 'Download standard output', `minigraph-${MINIGRAPH_VERSION}-stdout.txt`, result.stdout);
    download('stream-downloads', 'Download diagnostics', `minigraph-${MINIGRAPH_VERSION}-stderr.txt`, result.stderr);
    if (result.exitCode === 0) {
      download('downloads', `Download ${outputPath.slice(6)}`, outputPath, result.stdout);
      // This button is a convenience for successful construction outputs only;
      // it does not infer graph semantics from a mapping or a failed command.
      if ($('command').value === 'construct' && /(?:^|\n)S\t/.test(decoder.decode(result.stdout.subarray(0, 100000)))) graphResult = { path: outputPath, data: result.stdout };
    }
    const seconds = ((performance.now() - started) / 1000).toFixed(2);
    $('status').textContent = `Exited with status ${result.exitCode} after ${seconds} seconds.${result.exitCode === 0 && !result.stdout.length ? ' Standard output is empty.' : ''}`;
  } catch (error) { $('status').textContent = error.name === 'AbortError' ? 'Command cancelled.' : `${error.name}: ${error.message}`; }
  finally { controller = null; busy(false); }
});

try {
  $('version').textContent = MINIGRAPH_VERSION;
  const response = await fetch(new URL('config.json', import.meta.url));
  if (!response.ok) throw new Error(`Could not load config.json (HTTP ${response.status}).`);
  config = await response.json();
  for (const [id, command] of Object.entries(config.commands)) $('command').add(new Option(command.label, id));
  if (!$('command').options.length || !config.dataset.files.length) throw new Error('No commands or example files are configured.');
  if (config.dataset.description) $('data-description').textContent = config.dataset.description;
  examplePreset(); busy(false); $('status').textContent = 'Ready. Load files, then choose an operation.';
} catch (error) { $('status').textContent = `Error: ${error.message}`; }
