# Delly scientific validation

Run `python3 -m pip install -r requirements-dev.txt`, build with
`./scripts/build-delly.sh all`, then run `node scripts/validate-delly.mjs
--engine node`. Repeat with `chromium`, `firefox` and `webkit` after installing
Playwright browsers. All four complete evidence sets are required by the
package gate. Browser tests use ordinary HTTP without cross-origin isolation.

`cases.json` specifies success, error, serial-runtime restriction, option and
fresh-worker repeat cases. Every successful biological case runs the original
pinned native Delly, the same source with portability patches in a native
build, and the browser binary. Each target consumes its own earlier BCF and
CSI output for merge, genotype and filter, so browser chaining is exercised.
Both stdout VCF and named BCF output are covered. CSI indexes are queried by
independent HTSlib through pinned pysam, including contig and position-boundary
queries. The browser does not need pysam, SAMtools or BCFtools to execute.

The comparator checks independent truth before checking equality. It requires
the expected variant count/type/order, sample identities, genotypes, junction
orientations, split-read support, allele-to-reference consistency, exact
insertion/deletion haplotypes, CN=1/2/3 segments and coverage windows.
Only the VCF `fileDate` header is omitted. All other VCF/BCF headers and every
typed scientific field are compared exactly, including floats, quality,
missing values, genotype phasing and ordering. Gzip headers and CSI block
addresses are container metadata; decompressed tables and indexed retrieval
are compared. Native and WASM bytes, including those containers, remain
recorded and hash-bound in raw evidence.

pysam rejects typed extraction of Delly's `INFO/GFmle` with `Number=G`.
The comparator translates a record copy through a temporary variable-length
header to extract the complete float32 vector. It still compares the original
header, every original field and every vector element at full precision.
There is no scientific numeric tolerance or rounding normalization, including
CNV genotype qualities; a real unsigned-conversion portability defect found
by these tests is corrected in the browser patch rather than tolerated.

Each run stores captured stdout/stderr, command status, input/output bytes and
SHA-256 values under a unique directory in `reports/delly/ENGINE`. Published
`summary-delly-all.json` binds the complete case plan, fixtures, recipe,
runtime, validation source, pysam version, pristine/patched native binaries
and browser assets. Packaging independently replays all comparisons against
those captured bytes and rejects stale or missing evidence. The extracted
standalone package repeats the same plan using its own bundled runtime and
fixtures. Comparator negative controls corrupt known science and indexes;
they are skipped only in unrelated test environments without pysam installed.

See `datasets/delly/README.md` for synthetic scope, intended filtering effects
and upstream breakpoint conventions. These fixtures establish correctness on
the defined cases, not performance or accuracy guarantees on clinical data.

An explicit upstream limitation control (`lr-primary-chr1`) retains every
translocation molecule and alignment but marks the chr1 part primary instead
of the longer chr2 part. Unchanged native Delly then emits only DEL/INS/DUP/INV;
it misses this BND. The consensus assembly loop skips chromosomes with no
primary split-read store, while this BND is finalized at the higher chromosome
index. The browser preserves that observed upstream behavior. The main
fixture's longer chr2-primary alignment produces the BND; this is a tested
fixture condition, not a general workaround or a repair of upstream calling.

The merge case collapses the DEL shared by short/long inputs and retains the
distinct INS/DUP/INV sites. It deliberately expects no BND: upstream merge
requires two carrier samples for a translocation singleton below the default
recurrent-sample threshold, regardless of its 13 supporting reads. The BND
has only the LONG carrier here. The germline filter case separately retains
the BND, INS and INV while removing depth-inconsistent DEL/DUP records.
