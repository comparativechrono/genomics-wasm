# Minigraph equivalence and scientific validation

Run `node scripts/validate-minigraph.mjs --engine node` after
`scripts/build-minigraph.sh all`. Replace `node` with `chromium`, `firefox`, or
`webkit` to run the same plan in a real browser. Browser runs use ordinary HTTP
hosting without cross-origin isolation. All executions use fresh workers and
virtual filesystems. `--tool minigraph` and `--dataset minigraph` can be supplied;
`all` is the default for both.

The 20-case plan compares the pinned, unchanged native minigraph 0.21-r606,
the patched native build, and WebAssembly. A separate native contract check
prevents matching incorrect outputs from passing. The thread-restriction case
applies only to patched-native and WASM; upstream supports multiple threads.

## Fixtures and independent truth

`python3 scripts/generate-minigraph-fixtures.py` deterministically creates wholly
synthetic data. Its explicit xorshift32 generator, fixed gzip metadata, hashes,
recipe and expected biological observations are recorded in the dataset
manifest. There are no personal or downloaded reference sequences.

The reference contains 34,629 bases. A hand-authored rGFA contains a 907-base
insertion and a 1,409-base deletion. Its four possible forward haplotypes and a
reverse-complement traversal have independently recorded sequence hashes. A
sixth query contains exactly 20 substitutions, with positions covering all eight
byte offsets within a 64-bit word. Long exact stretches and odd sequence lengths
exercise extension code in both linear and graph base alignment.

## Assertions

* Graph construction must preserve every reference base and spell all four
  expected haplotypes. This tolerates equivalent repeat-shifted breakpoints in
  the independent truth check, but output comparison still retains exact node
  identities, tags, sequence, links and record order.
* Every GAF query must appear once, in order, with valid coordinates. The
  comparator reconstructs stable-coordinate graph paths and checks CIGAR
  operations against query and graph bases. Exact queries have zero edits; the
  noisy query has precisely the 20 planted substitutions. Match totals, NM,
  alignment lengths and reverse traversal orientation are checked independently.
* Bubble calls must contain the correct insertion/deletion allele lengths and
  query orientation for reference, insertion, deletion, combined and reverse
  assemblies. Minigraph also reports the fixture's trivial segment boundary.
* Gzip graph/query and gzip construction inputs match their plain equivalents;
  stdin mapping matches file mapping. Each execution's own constructed graph
  feeds its subsequent mapping case. Repeated runs match the original output.
* Empty query input emits no alignments. Missing inputs and unknown options
  fail cleanly with diagnostics; unsupported thread counts fail with status 2.

Every scientific field and numeric string compares exactly; the only text
normalization is CRLF to LF. Runtime diagnostics and timings are preserved as
raw evidence but are not compared as scientific output. The comparator has
negative controls for false CIGAR matches, wrong edit counts, missing/duplicate
queries, bad coordinates/orientations, corrupted graph bases, missing/dangling
edges, and changes to otherwise valid mapping quality.

## Evidence and limitations

Reports live under `reports/minigraph/ENGINE/RUN_ID/`, with a stable
`summary-minigraph-all.json` pointer. Raw stdout/stderr, outputs, execution
records, derived-input bytes, comparator results, runtime hashes, fixture
hashes and build/native identity are retained. Identity is checked before and
after validation. The standalone packager replays comparisons from these bytes.

These tests establish correctness for small regional graphs; they do not
establish whole-human pangenome memory capacity, throughput, or equivalent
results on every possible cyclic/complex graph. The port retains a 2 GiB
maximum memory profile and a single execution thread. The external k8 helper
scripts are not part of this CLI port.
