import { DellyRunner, DELLY_VERSION } from '../../runtime/delly.mjs';
import { workspacePath } from '../../runtime/index.mjs';

const $ = id => document.getElementById(id);
const workspace = new Map(), generated = new Set();
const fileUrls = [], streamUrls = [];
const decoder = new TextDecoder();
let config, controller;

function busy(active) {
  $('controls').disabled = active;
  for (const id of ['dataset', 'load-data', 'upload', 'upload-folder', 'clear']) $(id).disabled = active;
  $('cancel').disabled = !active;
}
function revoke(urls) { urls.splice(0).forEach(url => URL.revokeObjectURL(url)); }
function link(container, urls, label, name, data) {
  const url = URL.createObjectURL(new Blob([data], { type: 'application/octet-stream' }));
  urls.push(url);
  const anchor = document.createElement('a');
  anchor.className = 'download'; anchor.href = url; anchor.download = name.split('/').at(-1); anchor.textContent = label;
  $(container).append(anchor);
}
function preview(data) {
  if (!data?.length) return '(empty)';
  if ((data[0] === 0x1f && data[1] === 0x8b) || decoder.decode(data.subarray(0, 3)) === 'BCF' || data.subarray(0, 8192).includes(0)) {
    return `Compressed or binary file (${data.length.toLocaleString()} bytes). Use the download link.`;
  }
  return decoder.decode(data.subarray(0, 100000)) + (data.length > 100000 ? '\n\n[Preview truncated. Download the full file.]' : '');
}
function refreshFiles() {
  $('files').replaceChildren(...[...workspace].map(([path, data]) => {
    const item = document.createElement('li'); item.textContent = `${path.slice(6)} (${data.length.toLocaleString()} bytes)${generated.has(path) ? ' — result, available as input' : ''}`; return item;
  }));
  if (!workspace.size) $('files').textContent = 'No files loaded.';
}
function refreshResults(preferred) {
  const previous = preferred || $('result-file').value;
  const paths = [...generated].filter(path => workspace.has(path)).sort();
  $('result-file').replaceChildren(...paths.map(path => new Option(path.slice(6), path)));
  $('result-file').disabled = !paths.length;
  if (paths.includes(previous)) $('result-file').value = previous;
  $('preview').textContent = paths.length ? preview(workspace.get($('result-file').value)) : 'No output yet.';
  revoke(fileUrls); $('downloads').replaceChildren();
  for (const path of paths) link('downloads', fileUrls, `Download ${path.slice(6)}`, path, workspace.get(path));
}
function clearStreams() {
  revoke(streamUrls); $('stream-downloads').replaceChildren();
  $('stdout').textContent = 'No output yet.'; $('stderr').textContent = 'No output yet.';
}
function selectCommand() {
  const command = config.commands[$('command').value];
  $('arguments').value = JSON.stringify(command.args, null, 2);
  $('outputs').value = (command.outputs || []).join('\n');
  $('output-directories').value = (command.outputDirectories || []).join('\n');
  $('stdout-path').value = command.stdoutPath || '';
  $('command-description').textContent = command.description;
}
async function loadExample() {
  if (controller) return;
  controller = new AbortController(); busy(true); $('status').textContent = 'Loading example data…';
  try {
    const dataset = config.datasets[$('dataset').value];
    const base = new URL(dataset.path, import.meta.url);
    const files = await Promise.all(dataset.files.map(async name => {
      const response = await fetch(new URL(name, base), { signal: controller.signal });
      if (!response.ok) throw new Error(`Could not load ${name} (HTTP ${response.status}). See README.md for preparing the example data.`);
      return [workspacePath(name), new Uint8Array(await response.arrayBuffer())];
    }));
    workspace.clear(); generated.clear(); clearStreams();
    for (const [path, data] of files) workspace.set(path, data);
    refreshFiles(); refreshResults(); $('status').textContent = 'Synthetic data loaded. Choose a command and run it.';
  } catch (error) { $('status').textContent = error.name === 'AbortError' ? 'Loading cancelled.' : `Error: ${error.message}`; }
  finally { controller = null; busy(false); }
}
async function uploadFiles(event) {
  if (controller) return;
  busy(true); $('cancel').disabled = true;
  try {
    const files = await Promise.all([...event.target.files].map(async file => [workspacePath(file.webkitRelativePath || file.name), new Uint8Array(await file.arrayBuffer())]));
    for (const [path, data] of files) { workspace.set(path, data); generated.delete(path); }
    refreshFiles(); refreshResults(); $('status').textContent = 'Files loaded. Check the filenames in your arguments.';
  } catch (error) { $('status').textContent = `Error: ${error.message}`; }
  finally { event.target.value = ''; busy(false); }
}
$('dataset').addEventListener('change', () => { $('data-description').textContent = config.datasets[$('dataset').value].description; });
$('command').addEventListener('change', selectCommand);
$('load-data').addEventListener('click', loadExample);
$('upload').addEventListener('change', uploadFiles);
$('upload-folder').addEventListener('change', uploadFiles);
$('result-file').addEventListener('change', () => { $('preview').textContent = preview(workspace.get($('result-file').value)); });
$('clear').addEventListener('click', () => { workspace.clear(); generated.clear(); clearStreams(); refreshFiles(); refreshResults(); $('status').textContent = 'Files cleared.'; });
$('cancel').addEventListener('click', () => controller?.abort());
$('command-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (controller) return;
  let args, outputs, outputDirectories, timeoutMs, stdoutPath, isOutput;
  try {
    args = JSON.parse($('arguments').value);
    if (!Array.isArray(args) || args.some(arg => typeof arg !== 'string' || arg.includes('\0'))) throw new Error('Arguments must be a JSON array of strings without NUL characters.');
    const paths = id => [...new Set($(id).value.split('\n').map(path => path.trim()).filter(Boolean).map(workspacePath))];
    outputs = paths('outputs'); outputDirectories = paths('output-directories');
    timeoutMs = Number($('timeout').value) * 1000;
    if (!Number.isFinite(timeoutMs) || timeoutMs < 1000 || timeoutMs > 3600000) throw new Error('The time limit must be between 1 and 3600 seconds.');
    stdoutPath = $('stdout-path').value.trim() ? workspacePath($('stdout-path').value.trim()) : null;
    if (stdoutPath && (outputs.includes(stdoutPath) || outputDirectories.some(path => stdoutPath === path || stdoutPath.startsWith(`${path}/`)))) throw new Error('Use different paths for saved standard output and collected files or folders.');
    const filePaths = [...outputs, ...(stdoutPath ? [stdoutPath] : [])];
    const conflicts = (a, b) => a === b || a.startsWith(`${b}/`) || b.startsWith(`${a}/`);
    for (const path of filePaths) {
      if (filePaths.some(other => other !== path && conflicts(path, other)) || outputDirectories.some(dir => dir === path || dir.startsWith(`${path}/`))) throw new Error(`Output file and folder paths conflict: ${path.slice(6)}`);
    }
    for (const path of workspace.keys()) {
      if (!generated.has(path) && (filePaths.some(output => conflicts(path, output)) || outputDirectories.some(dir => dir === path || dir.startsWith(`${path}/`)))) throw new Error(`An output would replace a loaded input: ${path.slice(6)}`);
    }
    isOutput = path => filePaths.includes(path) || outputDirectories.some(dir => path === dir || path.startsWith(`${dir}/`));
    // Existing results may be replaced, but must not also serve as input.
    const outputFlags = ['-o', '--outfile', '-d', '--dump', ...(args[0] === 'cnv' ? ['-c', '--covfile', '-u', '--segmentation'] : [])];
    for (const path of workspace.keys()) if (generated.has(path) && isOutput(path) && args.some((arg, index) => (arg === path || arg === path.slice(6)) && !outputFlags.includes(args[index - 1]))) {
      throw new Error(`Choose a different output name from the input being read: ${path.slice(6)}`);
    }
  } catch (error) { $('status').textContent = `Check command: ${error.message}`; return; }
  // Remove stale copies before running. A failed rerun must not leave a previous
  // file with the requested name looking like its new result.
  for (const path of workspace.keys()) if (generated.has(path) && isOutput(path)) { workspace.delete(path); generated.delete(path); }
  const inputPaths = new Set([...workspace.keys()].filter(path => !generated.has(path)));
  refreshFiles(); refreshResults(); clearStreams();
  controller = new AbortController(); busy(true);
  $('status').textContent = `Running Delly ${DELLY_VERSION}. The first command also loads the program files…`;
  const started = performance.now();
  try {
    const runner = new DellyRunner();
    const result = await runner.run(args, {
      files: [...workspace].map(([path, data]) => ({ path, data })),
      outputs, outputDirectories, signal: controller.signal, timeoutMs,
    });
    $('stdout').textContent = preview(result.stdout); $('stderr').textContent = preview(result.stderr);
    link('stream-downloads', streamUrls, 'Download standard output', `delly-${DELLY_VERSION}-stdout.txt`, result.stdout);
    link('stream-downloads', streamUrls, 'Download diagnostics', `delly-${DELLY_VERSION}-stderr.txt`, result.stderr);
    if (result.exitCode === 0 && !result.missingOutputs.length) {
      // A collected folder may also contain uploaded inputs. Retain those as
      // inputs, and publish only the newly created files from that folder.
      const resultFiles = result.files.filter(file => !inputPaths.has(file.path));
      for (const file of resultFiles) { workspace.set(file.path, file.data); generated.add(file.path); }
      if (stdoutPath) { workspace.set(stdoutPath, result.stdout); generated.add(stdoutPath); }
      refreshFiles(); refreshResults(stdoutPath || resultFiles[0]?.path);
    }
    const seconds = ((performance.now() - started) / 1000).toFixed(2);
    $('status').textContent = `Exited with status ${result.exitCode} after ${seconds} seconds.${result.missingOutputs.length ? ` Missing requested files: ${result.missingOutputs.join(', ')}.` : ''}`;
  } catch (error) { $('status').textContent = error.name === 'AbortError' ? 'Command cancelled.' : `${error.name}: ${error.message}`; }
  finally { controller = null; busy(false); }
});

try {
  const response = await fetch(new URL('config.json', import.meta.url));
  if (!response.ok) throw new Error(`Could not load config.json (HTTP ${response.status}).`);
  config = await response.json();
  $('version').textContent = DELLY_VERSION;
  for (const [id, dataset] of Object.entries(config.datasets)) $('dataset').add(new Option(dataset.label, id));
  for (const [id, command] of Object.entries(config.commands)) $('command').add(new Option(command.label, id));
  if (!$('command').options.length || !$('dataset').options.length) throw new Error('No commands or datasets are configured.');
  $('data-description').textContent = config.datasets[$('dataset').value].description;
  selectCommand(); busy(false); $('status').textContent = 'Ready. Load files, then choose a command.';
} catch (error) { $('status').textContent = `Error: ${error.message}`; }
