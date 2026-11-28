# Delly JavaScript API

`DellyRunner` runs Delly 2.8.2 in a disposable worker, using the upstream C++
algorithms and CLI. The executable is named `delly`, including in the 2.x
releases. This version provides `sr`, `lr`, `asm`, `cnv`, `merge` and `filter`;
short-read discovery uses `sr`. See the shared [`ToolRunner` contract](README.md).

```js
import { DellyRunner } from './runtime/delly.mjs';

const runner = new DellyRunner();
const alignmentFiles = [
  { path: 'reference.fa', data: referenceBytes },
  { path: 'reference.fa.fai', data: referenceIndexBytes },
  { path: 'sample.bam', data: alignmentBytes },
  { path: 'sample.bam.bai', data: alignmentIndexBytes },
];
const calls = await runner.run([
  'sr', '--threads', '1', '-g', 'reference.fa', '-o', 'calls.bcf', 'sample.bam',
], {
  files: alignmentFiles,
  outputs: ['calls.bcf', 'calls.bcf.csi'],
  timeoutMs: 300000,
});
if (calls.exitCode !== 0 || calls.missingOutputs.length) {
  throw new Error(new TextDecoder().decode(calls.stderr) || 'Missing Delly output');
}

// Each command starts with an empty filesystem. Carry results forward explicitly.
const genotypes = await runner.run([
  'sr', '--threads', '1', '-g', 'reference.fa', '-v', 'calls.bcf',
  '-o', 'genotyped.bcf', 'sample.bam',
], {
  files: [...alignmentFiles, ...calls.files],
  outputs: ['genotyped.bcf', 'genotyped.bcf.csi'],
  timeoutMs: 300000,
});
if (genotypes.exitCode !== 0 || genotypes.missingOutputs.length) {
  throw new Error(new TextDecoder().decode(genotypes.stderr) || 'Missing Delly output');
}
// genotypes.files contains binary BCF and CSI bytes, suitable for downloads
// or inputs to another command. Keep them as Uint8Array values.
```

Pass arguments as an array without the executable name. Shell pipes, wildcards
and redirection are not interpreted. Input paths are relative to `/work`; the
runner stages the bytes supplied through `files`. Each command has its own
upstream options, available with `runner.run(['sr', '--help'])`, for example.
Provide sorted, indexed alignments and matching reference sequences and indexes.
For reference-based CRAM, stage the decoding reference locally. Remote HTSlib
URLs, cloud access and external HTSlib plugins are disabled in this build.

Delly defaults to VCF on standard output. Omit `-o` for a VCF preview and decode
`result.stdout` using `TextDecoder`. Named `-o` outputs use BCF, regardless of
their filename extension; commands may also create CSI indexes, coverage tables
and compressed support files. Collect the files explicitly through `outputs`
or `outputDirectories`, and preserve binary data unchanged. The browser example
retains successful outputs for subsequent commands and provides downloads.

The result has `exitCode`, byte arrays `stdout` and `stderr`, `files` containing
`{path, data}`, and `missingOutputs`. A nonzero CLI exit is returned normally;
check it before using any outputs. Worker errors and WebAssembly traps reject
the promise. An `AbortSignal` or `timeoutMs` terminates the worker and rejects
with `AbortError` or `TimeoutError`. Each subsequent invocation gets fresh state.

The default module is `dist/delly/delly.mjs`, beside `delly.wasm`. Override
`baseUrl` with an absolute directory URL ending in `/`, or provide `moduleUrl`
for an explicit module location. Keep the shared runtime modules together.
In Node.js, use `file:` URLs and load inputs with `node:fs/promises`.

Browser execution is serial and does not require cross-origin isolation or
SharedArrayBuffer. `sr` accepts only `--threads 1` in this port. Serve the files
over HTTP(S), with JavaScript and WASM MIME types. The WASM heap can grow to
2 GiB; staged files, intermediate structures and output copies also consume
memory. Start with bounded datasets and measure actual browser capacity.

All six commands are included, but this does not establish whole-human-genome
capacity. The CNV validation uses complete synthetic toy chromosomes, not a
targeted slice of a human genome, and does not establish clinical or whole-genome
accuracy. See the [port notes](../tools/delly/README.md),
[validation scope](../validation/delly/README.md) and
[browser example](../examples/delly/README.md).
