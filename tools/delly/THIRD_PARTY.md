# Delly vendored-code notices

The build uses Delly v2.8.2 at commit
`4aac39489f2784262630fb7f18560706b4b14155`. Delly's project license is
BSD-3-Clause. The notices below also accompany the binary because Delly includes
or credits code from projects with their own MIT notices. These files supplement
Delly's license and the notices for the separately built dependencies.

## Edlib

Delly compiles its vendored `src/edlib.cpp` and includes `src/edlib.h` for pairwise
alignment. Both files as first imported in Delly commit
`28e99023a766cc3b97085b2e387196c0089fec8a` are byte-for-byte identical to the
corresponding files in Edlib v1.2.7, commit
`ec2310eda1841ab48c14cd3d866778a4f5eb1491`. Delly has since modified the C++ source;
this build retains those upstream Delly modifications. No additional Edlib
library is downloaded or linked.

The original MIT notice is retained verbatim in [LICENSE.edlib](LICENSE.edlib):

- Copyright: 2014 Martin Šošić.
- Source: <https://raw.githubusercontent.com/Martinsos/edlib/ec2310eda1841ab48c14cd3d866778a4f5eb1491/LICENSE>
- SHA256: `93d50a42c22dccf797a893353e5eec5a691a767a6d117e9e046d4496cb38003a`.
- Size: 1082 bytes.

## arfer

Delly's README explicitly credits [arfer](https://github.com/ekg/arfer) for SV
annotation. Delly's `src/popgen.h` implements the corresponding population
statistics used by `filter`, including allele- and genotype-frequency estimation,
Hardy-Weinberg tests, the inbreeding coefficient, and imputation-quality estimates.
The arfer acknowledgement was added alongside the introduction of these routines
in Delly's June 2026 changes. This attribution supports retaining arfer's original
notice; it does not identify Delly's current routines as an unmodified copy.
Neither the separate arfer executable nor its vcflib dependency is built or
bundled by this port.

The original MIT notice is retained verbatim in [LICENSE.arfer](LICENSE.arfer):

- Copyright: 2013 Adrian Tan, Erik Garrison.
- License-source commit: `bed085cce41480170d33144f70f5b894cadb13fd`.
- Source: <https://raw.githubusercontent.com/ekg/arfer/bed085cce41480170d33144f70f5b894cadb13fd/LICENSE>
- SHA256: `914416bfd6b501a0e528789044087586ea20d8bef7d25a591987c342ae96e929`.
- Size: 1069 bytes.

The commits above pin notice provenance. The implementation source actually
compiled for both components remains pinned by the Delly source commit.
