# Minigraph browser demo

Build minigraph using the [build instructions](../../tools/minigraph/README.md),
or unpack the standalone minigraph package. From its root:

```sh
python3 -m http.server 8000 --bind 127.0.0.1
```

Open <http://127.0.0.1:8000/examples/minigraph/>. This single-thread build works
on ordinary static HTTP without cross-origin isolation or SharedArrayBuffer.
Opening the HTML with `file://` does not support the required modules/workers.

Select **Load synthetic example**, then **Run minigraph**. Construction starts
from the synthetic reference and adds insertion and deletion assemblies in the
displayed order. The `-l10k` threshold is chosen for these small regional
sequences. The graph is downloadable as `constructed.gfa`. Select **Map to
this graph** to retain that exact output in the workspace and map the example
queries against it. Alternatively select **Map sequences to a graph** to use
the independently specified example graph. See the [fixture
description](../../datasets/minigraph/README.md) for provenance and truth.

The bubble-path preset accepts an rGFA graph and an assembly and returns
minigraph's original BED-like output. It does not produce VCF genotypes.

For your own data, upload FASTA/FASTQ sequences and optionally a GFA graph.
Gzip-compressed input is supported. Folder upload preserves relative paths.
Set the target filename and the JSON array of query filenames to the paths
shown in the file list. Graph construction processes assemblies in the
specified order. For custom commands edit the arguments JSON array; each
entry is passed directly, without shell expansion or redirection. Presets use
`-t 1`, the supported thread count for this browser build.

**Save standard output as** only names the downloadable result; it is not an
upstream CLI argument. Choose `.gfa` for construction, `.gaf` for mapping or
`.bed` for bubble calls. The output name must not overlap loaded input paths.
The demo captures standard output, not arbitrary files written by custom CLI
options. The [JavaScript API](../../runtime/MINIGRAPH.md) can request output
files explicitly. Diagnostics are separate and remain downloadable after a
completed command, including a nonzero exit.

Every command runs in a fresh worker and virtual filesystem. Starting a new
command or loading/clearing inputs removes stale results. Only a successful
construction result enables **Map to this graph**. Cancel terminates the worker;
the time limit covers loading and computation. A subsequent run starts fresh
after failure, cancellation or timeout. Text previews stop at 100,000 bytes;
downloads preserve the full original byte stream.

Inputs remain in this tab and are not sent to a remote service. Reloading
clears the workspace. Begin with regional graphs and selected query sequences;
input copies, outputs and the WebAssembly heap all consume browser memory.
The synthetic examples do not demonstrate whole-human pangenome capacity.

Run actual browser UI tests from the repository/package root after building:

```sh
node scripts/test-minigraph-demo.mjs --engine chromium
node scripts/test-minigraph-demo.mjs --engine firefox
node scripts/test-minigraph-demo.mjs --engine webkit
```

Install the package's pinned Playwright dependency and browser binaries first.
Reports are written to `reports/minigraph/<browser>/demo/`. These UI checks
complement the separate native/WASM scientific comparisons.
