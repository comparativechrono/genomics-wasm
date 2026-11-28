# minigraph WebAssembly

This package builds minigraph **0.21 (r606)** for browsers and Node from the
exact upstream revision in `sources.lock.json`. It includes sequence-to-graph
mapping, base alignment (`-c`), incremental structural-variation graph
construction (`-xggs`), graph coverage and assembly bubble-path calls
(`--call`). Mapping produces GAF, construction produces rGFA, and `--call`
produces BED-format output. This is not a VCF caller for arbitrary reads.

## Build

Install Python 3.11+, curl, make, patch, a native x86-64 C compiler and
Emscripten 3.1.64. From the repository root:

```sh
bash scripts/build-minigraph.sh all
```

`native`, `patched-native` and `wasm` build the individual variants. Archive
SHA-256 checks are mandatory, and every build starts from fresh extraction.

- `build/native/minigraph`: pristine upstream source, native CPU build.
- `build/patched-native/minigraph`: browser compatibility patch, native build.
- `dist/minigraph/minigraph.mjs` and `minigraph.wasm`: ES module and binary.
- `dist/minigraph/build-manifest.json`: source/build inputs, binaries, licence
  files and source-archive hashes for validation and packaging.

The ES module's default export is the `createMinigraph` factory. The common
`ToolRunner` executes it in a fresh worker for each invocation, releasing the
program's globals and heap at termination. Shell redirection in the following
examples means saving the returned stdout, or using `-o` and requesting that
output file from the runner.

```sh
# Construct a structural-variation graph; assembly order matters.
minigraph -cxggs -t 1 reference.fa assembly1.fa assembly2.fa > graph.gfa

# Map an assembly with base alignment to the graph.
minigraph -cxasm -t 1 graph.gfa assembly.fa > assembly.gaf

# Call the assembly's path through each graph bubble.
minigraph -cxasm -t 1 --call graph.gfa assembly.fa > assembly.bed

# Long-read mapping, with a smaller input batch.
minigraph -cx lr -t 1 -K 5M graph.gfa reads.fastq.gz > reads.gaf
```

## Port boundaries

The browser build defaults to one thread and rejects every `-t` value except
`1` with exit code 2. It requires WebAssembly SIMD128 but no SharedArrayBuffer
or cross-origin isolation. The growing heap is capped at 2 GiB with an 8 MiB
stack. Regional graphs and selected sequence sets are the intended scope;
whole-human pangenome construction is not a supported browser workload.
`-K` controls mapping batches, but graph construction loads each assembly and
the graph itself must fit in memory.

The patch replaces kthread scheduling with serial callbacks, checks the thread
option, fixes `size_t` diagnostic formats and uses explicit 64-bit trailing-zero
operations in both wavefront alignment kernels. The latter is necessary because
`unsigned long` is only 32 bits in wasm32. Unaligned sequence-word loads use
`memcpy` to avoid relying on C alignment assumptions. The graph algorithms,
scoring and output formats otherwise remain upstream code. The pristine native
baseline does not receive these patches.

The `minigraph` executable is included. Auxiliary upstream `mgutils`/`gafcall`
scripts require k8 and are not exposed as browser commands. GFA inputs must
satisfy minigraph's upstream requirements; richly fragmented SNP graphs and
arbitrary GFA dialects are not interchangeable with minigraph rGFA.

## Validation

The validation suite compares pristine native, patched native, Node and browser
results on deterministic regional graphs and sequences. It checks complete
mapping, graph and bubble-call output, with explicit biological assertions.
See the validation reports for the cases and engines that actually passed;
buildability alone is not a claim of result parity.

minigraph and its bundled klib code are MIT licensed. The package includes the
exact minigraph and zlib source archives and their licence notices.
