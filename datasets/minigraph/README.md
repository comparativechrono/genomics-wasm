# Synthetic minigraph regional pangenome

Regenerate with `python3 scripts/generate-minigraph-fixtures.py`.

All sequences and graph records are generated from an explicit deterministic
PRNG. They are synthetic test data, released under CC0-1.0; no human or other
organism's reference sequence was used. `manifest.json` binds each file's byte
count and SHA-256 and the generating script. `minigraph/truth.json` records
sequence hashes, graph edges, structural allele sizes and mutation positions.

`reference.fa` is 34,629 bp. `insertion.fa` adds 907 bp; `deletion.fa` removes
1,409 bp; `combined.fa` combines those alleles. `reverse.fa` reverse-complements
the combined assembly. `noisy.fa` carries 20 substitutions across all eight byte
offsets in 64-bit words. `queries.fa` contains those six sequences.
`graph.gfa` independently represents both structural variants. Selected files
also have reproducible gzip counterparts; `empty.fa` is an empty-query control.

These deliberately small fixtures support browser correctness checks and the
interactive demo. They are not a pangenome benchmark or a representation of real
population variation.
