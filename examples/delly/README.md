# Delly browser demo

The demo runs Delly 2.8.2 locally in a disposable WebAssembly worker. It exposes
the original `sr`, `lr`, `asm`, `cnv`, `merge` and `filter` commands with editable
JSON arguments. A matched local program and data bundle is sufficient; there are
no external runtime downloads or server-side analysis requests.

From the repository root:

```sh
bash scripts/build-delly.sh all
python3 scripts/generate-delly-fixtures.py
python3 -m http.server 8000
```

Open <http://localhost:8000/examples/delly/>. For an extracted release ZIP, serve
its top-level directory and skip the build and data preparation. An ordinary
static HTTP server is sufficient; no cross-origin isolation headers are needed.
Opening HTML directly with `file://` does not support the required browser
module and worker loading.

## Example workflows

Load the synthetic example and choose a preset:

1. **Short reads → viewable VCF** discovers structural variants and captures VCF
   from standard output for inspection and download.
2. **Short reads → BCF and index**, **Short-read BCF → merged sites**,
   then **Merged sites → short-read genotypes** demonstrate a discovery, merge
   and genotype pipeline without
   downloading and re-uploading intermediate files. For a cohort, add additional
   sample BCF paths to the merge arguments and genotype each sample against the
   resulting site list. Delly's site merge does not combine sample genotypes into
   a cohort genotype matrix.
3. Run **Long reads → BCF and index**, then either long-read germline-filter
   preset. The synthetic insertion, inversion and translocation are retained
   while the deletion and duplication are removed by depth checks, making the
   filtering effect visible. The discovery preset uses `lr -y ont -w 500`.
   Change the technology to `-y pb` for PacBio input; `merge -l` and `filter -l`
   select the long-read modes.
4. The assembly preset runs `asm -w 500` on synthetic assembly alignments. The
   500 bp consensus window in the long-read and assembly presets resolves the
   synthetic duplication; choose appropriate settings for your own data. Original
   options such as `-y diploid` remain available for the appropriate inputs.
5. The CNV preset uses a complete small toy genome with controlled coverage,
   fixed 1 kb windows, and disabled regional GC correction/window selection. It
   demonstrates copy-number arithmetic and downloads BCF/CSI, compressed coverage
   and BED segments. These fixture-specific settings are not recommendations for
   real data. Real CNV analysis requires whole-genome sequencing with suitable
   coverage and bias modeling; regional, panel and exome inputs are unsuitable.

The example data are wholly synthetic. These small fixtures and browser tests
do not establish human whole-genome capacity or clinical suitability. See the
[data description](../../datasets/delly/README.md) for independent truth and
limitations, and the separate native-comparison reports for scientific checks.

## Your files and results

Upload coordinate-sorted BAMs with their BAI indexes and the matching reference
FASTA with its FAI index. VCF/BCF inputs need the indexes required by the original
command. Additional inputs, including exclusion regions and somatic sample
classification files, can be uploaded in the same way. Folder uploads preserve
relative paths. The files are kept in an in-memory `/work` directory; use the
displayed relative names in arguments.

Arguments are passed literally to Delly without the executable name. Shell
redirection and pipes are not interpreted. Delly writes **VCF to standard output
when `-o` is omitted**. Named `-o` files contain **BCF regardless of their file
extension**, and successful calls normally create a `.csi` index. Declare both
files in the output list. The optional output-folder collector retains new files
created below an existing uploaded folder, including sidecars. Delly does not
create output folders. Original uploaded files within a collected folder remain
inputs and are excluded from its results.

Successful files and saved standard output stay in the workspace for the next
command. Downloads preserve the original bytes. Binary BCF, CSI and compressed
files show a download prompt; text previews are limited to 100,000 bytes. Use a
VCF preset for a readable preview. Standard output and diagnostics have separate
complete downloads; upstream version and help text appear in Diagnostics.
Upstream `cnv --help` exits with status 1 even when displaying its help
successfully; other command help exits 0.

Use different paths for inputs and outputs. Uploaded files cannot be overwritten.
Rerunning a generated output name removes the old result before executing the
command, so a failure cannot leave a stale output under that name. Other results
remain available. Files are committed only when the command exits successfully
and every requested output exists.

Each invocation gets fresh worker memory and module state. **Cancel** terminates
that worker, as does the editable time limit. The next command starts cleanly.
**Clear files and results** removes all inputs, outputs and stream downloads;
reloading the page also clears the workspace. Memory holds the program, inputs
and outputs, so begin with modest datasets. This build uses one computational
thread.

## Browser verification

The real-browser test exercises all six commands, generated BCF/CSI chaining,
VCF previews, exact binary and stream downloads, uploads, folder paths, invalid
arguments, failures, cancellation, timeouts and recovery. It verifies local asset
hashes and rejects external requests and uncaught page errors. Native scientific
comparisons remain a separate mandatory gate.

```sh
npm ci
npx playwright install --with-deps chromium firefox webkit
BROWSER=chromium node scripts/test-delly-demo.mjs
BROWSER=firefox node scripts/test-delly-demo.mjs
BROWSER=webkit node scripts/test-delly-demo.mjs
```

`--engine chromium|firefox|webkit` also selects the browser. Reports and
screenshots default to `reports/delly/<browser>/demo/`; `DELLY_DEMO_REPORT`
overrides the report directory.

See the [JavaScript API](../../runtime/DELLY.md) and
[build documentation](../../tools/delly/README.md).
