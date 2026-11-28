# Delly 2.8.2

The upstream project is named Delly and its executable is `delly`. This port
builds the pinned original C++ implementation, including all six upstream
commands: `sr`, `lr`, `asm`, `cnv`, `merge`, and `filter`.

Run `scripts/build-delly.sh all` with Emscripten 3.1.64 and a native C/C++17
toolchain. It builds an unmodified native reference, a native reference with
the portability patches, and `dist/delly/delly.mjs` / `delly.wasm`. The module
factory is `createDelly`. Individual build modes are `native`, `patched-native`,
and `wasm`. `JOBS` controls dependency compilation concurrency (default 2).

`sources.lock.json` pins upstream Delly, Boost, HTSlib (with its bundled
htscodecs), zlib, bzip2, and xz using original archive SHA-256 checksums.
Dependency libraries are statically linked. No dependency source is substituted
from a system installation. Original source archives and complete license
notices are bundled in `dist/delly`; the build manifest covers their bytes,
compiler identity, build inputs, and both native references.

## Portability changes

`browser.patch` replaces Delly's short-read worker pool with immediate serial
execution. Every submitted task runs, and its original `std::future` exception
contract is retained. The default short-read thread count is one and requesting
any other count is rejected. The pristine native reference retains upstream
threads; scientific comparisons pass `sr --threads 1` explicitly.

`identity.patch` keeps read identities at 64 bits on wasm32. Upstream stores
read identities in `size_t`, which otherwise changes both their width and the
Boost hash algorithm in WebAssembly. The patch reproduces Boost 1.87's native
64-bit hashing algorithm and uses explicit 64-bit identities throughout the
caller. This prevents a browser-only loss of read identity information. The
native and WASM portable implementations use the same code.

`merge-cache.patch` preserves the full allele sequence in the tandem-repeat
tract cache key. Upstream retains only a `std::hash` result there, which allows
distinct sequences to share a cache entry when their hashes collide. Sequence
equality removes this ambiguity on both platforms.

`cnv-phred.patch` keeps the intermediate CNV Phred density scores signed.
A normal probability density can exceed one when its standard deviation is
small, producing a negative Phred score. Upstream converts that value to an
unsigned integer, which is outside the defined floating-to-integer conversion
range and behaves differently on native CPUs and WebAssembly. Signed
intermediates preserve the native quality-score differences without changing
the likelihood model or applying a comparison tolerance.

All modes use C++17, `-O2`, disabled floating-point contraction, and exceptions.
WASM uses a serial filesystem implementation of Boost, no WebAssembly pthreads,
and a fresh module instance per command. HTSlib retains BAM, CRAM, VCF, BCF,
indexing and compression support; its optional network, cloud and external
plugin loaders are disabled in all references. Stage references and indexes
locally, including the FASTA required to decode reference-based CRAM.

The WASM module grows memory up to 2 GiB. Delly's genomic data structures and
browser file staging share that budget. Presence of all upstream commands does
not imply that whole-genome datasets fit in a browser. Validation uses small
deterministic fixtures and must be consulted for the tested scientific scope.

Delly writes VCF to standard output by default; named `-o` outputs use BCF and
may create CSI indexes. Other commands can also emit coverage, statistics, and
compressed support files. Retain these as binary files rather than treating
every output as text. The root README and runtime wrapper document the public
JavaScript interface.
