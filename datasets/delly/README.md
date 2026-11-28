# Synthetic Delly 2.8.2 fixtures

All bases, reads, names, alignments and copy-number segments are generated in
this repository; no human sample or downloaded research data is present.
The fixture data is dedicated to the public domain under CC0-1.0.

Regenerate with `python3 -m pip install -r requirements-dev.txt` followed by
`python3 scripts/generate-delly-fixtures.py`. The generator requires exactly
pysam 0.23.3 (HTSlib/SAMtools 1.21), uses a specified xorshift32 seed, writes
sorted BAM directly, and creates BAI/FAI indexes without timestamps or absolute
paths in the files. `manifest.json` inventories every fixture, this README,
the generator and the dependency pin. Regeneration is byte reproducible.

The two random reference contigs contain 300,000 and 100,000 bases. The
independent `common/truth.json` records the planted changes using zero-based,
half-open reference intervals:

| Class | Junction or interval | Evidence |
| --- | --- | --- |
| DEL | chr1 [20000,20503), 503 bases | Short pairs/splits, long reads, assembly |
| INS | chr1:50000, 103 specified bases | Long reads, assembly |
| DUP | chr1 [79000,80000) | Long split reads, assembly |
| INV | chr1:120000 to chr1:126500, 3-to-3 | Forward/reverse split reads, assembly |
| BND | chr1:110000 to chr2:40000 | Long split reads; longer chr2 part primary |
| CN=1 | chr1 [140000,180000) | Half normal fragment density |
| CN=3 | chr1 [220000,260000) | 1.5 times normal fragment density |

`short.bam` has 13 alternate pairs and 13 alternate junction reads for the
deletion, on top of independently generated reference pairs. `control.bam`
contains only those reference pairs. Joint genotyping must return SHORT 0/1
and CONTROL 0/0. `long.bam` contains 13 independent molecules per variant,
plus reference reads. Two deletion molecules deliberately use the names
`delly-read-10038` and `delly-read-17229`, which collide under upstream's
32-bit Boost read hash; the browser port preserves the native 64-bit identity.

Use `-w 500` for long reads and assembly: this keeps consensus flanks shorter
than the 1,000-base tandem duplication. Long-read discovery must recover all
five classes with split-read support 13 and heterozygous genotypes. Assembly
validation requires DEL/INS/DUP/INV; this tiny assembly arrangement does not
produce a BND call in upstream Delly. The planted inversion tests its junction,
not both boundaries of a fully assembled inverted chromosome.
`long-primary-chr1.bam` keeps the identical read sequences/alignments but swaps
the BND primary/supplementary flags. Native Delly misses that BND in this
arrangement; a separate case records this known upstream limitation.

These are junction tests, not a realistic coverage simulation of a diploid
sample. Germline filtering deliberately removes the DEL and DUP whose depth
profiles do not satisfy its requirements, while retaining INS/INV/BND.
An additional high-quality threshold removes all remaining records. The
unaltered control, exclusion interval and high mapping-quality threshold
provide meaningful no-call controls.

`cnv.bam` covers the entire toy genome. Its regular density makes the default
strict scan-window selection discard identical windows. Its reproducible
arithmetic exercise therefore uses `-w 1000 --no-regional-gc
--no-window-selection`. It must recover CN=1 and CN=3, normal CN=2 segments,
and the corresponding coverage profile. This does not validate sensitivity,
GC correction or clinical performance on whole human genomes, exomes or
targeted sequencing. Upstream does not support targeted/exome CNV calling.

Delly can left-shift junctions through microhomology. Exact DEL/INS alleles
are checked by applying them to the reference and reproducing the independently
specified altered sequence. Upstream short/long-read DEL `SVLEN` is -504 in
this fixture even though its explicit allele removes 503 bases; assembly emits
-503. These upstream scientific fields are retained and compared exactly,
not corrected by the port or hidden by normalization.
