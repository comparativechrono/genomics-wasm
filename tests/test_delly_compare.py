"""Negative controls for independent Delly truth and strict scientific parity."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
try:
    import pysam
except ImportError:
    pysam = None

if pysam is not None:
    loader = importlib.util.spec_from_file_location('delly_compare', ROOT/'validation/delly/compare.py')
    compare = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(compare)


@unittest.skipIf(pysam is None, 'Delly comparison tests require requirements-dev.txt')
class DellyComparatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.directory = Path(self.tmp.name)
        self.truth, self.sequences = compare.fixture_truth()
        self.header = pysam.VariantHeader()
        for name, seq in self.sequences.items():
            self.header.contigs.add(name, length=len(seq))
        for name, number, typ in [('SVTYPE', 1, 'String'), ('SVLEN', 1, 'Integer'), ('CT', 1, 'String'), ('SR', 1, 'Integer'), ('MAPQ', 1, 'Integer')]:
            self.header.add_meta('INFO', items=[('ID', name), ('Number', number), ('Type', typ), ('Description', name)])
        for name, number, typ in [('GT', 1, 'String'), ('RV', 1, 'Integer'), ('GQ', 1, 'Integer'), ('CN', 1, 'Integer'), ('RDCN', 1, 'Float')]:
            self.header.add_meta('FORMAT', items=[('ID', name), ('Number', number), ('Type', typ), ('Description', name)])
        self.header.add_sample('LONG')
        self.spec = {'kind': 'vcf', 'types': ['DEL'], 'samples': ['LONG'], 'support': 13}

    def tearDown(self):
        self.tmp.cleanup()

    def deletion(self):
        ref = self.sequences['chr1'][19999:20503]
        r = self.header.new_record(contig='chr1', start=19999, stop=20503, id='DEL1', alleles=(ref, ref[0]), qual=780)
        r.filter.add('PASS')
        for name, value in [('SVTYPE', 'DEL'), ('SVLEN', -503), ('CT', '3to5'), ('SR', 13), ('MAPQ', 60)]:
            r.info[name] = value
        r.samples['LONG']['GT'] = (0, 1)
        r.samples['LONG']['RV'] = 13
        r.samples['LONG']['GQ'] = 99
        return r

    def write(self, name, records, binary=False):
        path = self.directory/name
        with pysam.VariantFile(str(path), 'wb' if binary else 'w', header=self.header) as f:
            for r in records:
                f.write(r)
        return path

    def parse(self, record, spec=None):
        return compare.variants(self.write('test.vcf', [record]), spec or self.spec)

    def test_exact_allele_reconstructs_independent_haplotype(self):
        self.assertEqual(self.parse(self.deletion())[1]['records'], 1)

    def test_bcf_and_vcf_decode_to_same_science(self):
        r = self.deletion()
        a = compare.variants(self.write('a.vcf', [r]), self.spec)
        b = compare.variants(self.write('b.bcf', [r], True), self.spec)
        self.assertEqual(a[0], b[0])

    def test_wrong_reference_base_rejected(self):
        r = self.deletion(); r.alleles = ('T'+r.ref[1:], 'T')
        with self.assertRaisesRegex(ValueError, 'REF allele'):
            self.parse(r)

    def test_wrong_deletion_haplotype_rejected(self):
        r = self.deletion(); r.alleles = (r.ref[:-1], r.alts[0])
        with self.assertRaisesRegex(ValueError, 'haplotype'):
            self.parse(r)

    def test_wrong_orientation_rejected(self):
        r = self.deletion(); r.info['CT'] = '5to3'
        with self.assertRaisesRegex(ValueError, 'orientation'):
            self.parse(r)

    def test_hash_collision_support_loss_rejected(self):
        r = self.deletion(); r.info['SR'] = 12
        with self.assertRaisesRegex(ValueError, 'split-read support'):
            self.parse(r)

    def test_wrong_genotype_rejected(self):
        r = self.deletion(); r.samples['LONG']['GT'] = (1, 1)
        with self.assertRaisesRegex(ValueError, 'genotype'):
            self.parse(r)

    def test_phase_change_rejected(self):
        r = self.deletion(); r.samples['LONG'].phased = True
        with self.assertRaisesRegex(ValueError, 'phasing'):
            self.parse(r)

    def test_missing_genotype_rejected(self):
        r = self.deletion(); r.samples['LONG']['GT'] = (None, None)
        with self.assertRaisesRegex(ValueError, 'missingness'):
            self.parse(r)

    def test_missing_and_duplicate_records_rejected(self):
        for records in ([], [self.deletion(), self.deletion()]):
            with self.assertRaisesRegex(ValueError, 'count'):
                compare.variants(self.write('test.vcf', records), self.spec)

    def test_valid_numeric_change_is_not_normalized(self):
        a = self.directory/'a'; b = self.directory/'b'; a.mkdir(); b.mkdir()
        r = self.deletion()
        self.write('a/calls.vcf', [r])
        r.samples['LONG']['GQ'] = 98
        self.write('b/calls.vcf', [r])
        result = compare.compare(a, b, {'artifacts': [dict(self.spec, path='calls.vcf')]})
        self.assertFalse(result['equal'])
        self.assertEqual(result['numericTolerance'], 0)

    def test_info_number_g_preserves_full_float_vector(self):
        original = self.write('base.vcf', [self.deletion()]).read_text()
        original = original.replace('#CHROM', '##INFO=<ID=GFmle,Number=G,Type=Float,Description="GT frequencies">\n#CHROM')
        original = original.replace('MAPQ=60', 'MAPQ=60;GFmle=0.1,0.2,0.7')
        a = self.directory/'a'; b = self.directory/'b'; a.mkdir(); b.mkdir()
        (a/'calls.vcf').write_text(original)
        (b/'calls.vcf').write_text(original.replace('GFmle=0.1,', 'GFmle=0.10000001,'))
        result = compare.compare(a, b, {'artifacts': [dict(self.spec, path='calls.vcf')]})
        self.assertFalse(result['equal'])
        value = compare.variants(a/'calls.vcf', self.spec)[0]
        self.assertIn('Number=G', '\n'.join(value['header']))
        vector = dict(value['records'][0]['info'])['GFmle']
        self.assertEqual(len(vector), 3)
        self.assertNotEqual(vector[0], 0.1)  # full float32, not rounded VCF text

    def test_known_copy_number(self):
        r = self.header.new_record(contig='chr1', start=140000, stop=180000, id='CNV1', alleles=('N', '<CNV>'))
        r.info['SVTYPE'] = 'CNV'; r.samples['LONG']['GT'] = (None, None)
        r.samples['LONG']['CN'] = 1; r.samples['LONG']['RDCN'] = 1.01
        spec = {'kind': 'vcf', 'types': ['CNV'], 'samples': ['LONG']}
        self.assertEqual(self.parse(r, spec)[1]['truth'][0]['copyNumber'], 1)
        r.samples['LONG']['CN'] = 2
        with self.assertRaisesRegex(ValueError, 'copy number'):
            self.parse(r, spec)

    def test_csi_independent_query_and_corruption(self):
        import pysam.bcftools
        path = self.write('calls.bcf', [self.deletion()], True)
        pysam.bcftools.index(str(path), catch_stdout=False)
        index = self.directory/'calls.bcf.csi'
        self.assertGreater(compare.csi(index, {'bcf': 'calls.bcf'})[1]['queries'], 2)
        index.write_bytes(b'not an index')
        with self.assertRaises((ValueError, OSError, EOFError)):
            compare.csi(index, {'bcf': 'calls.bcf'})

    def test_shifted_segment_boundary_rejected(self):
        raw = b'chr1\t200\t140211\tSEG1\t2.00103\nchr1\t140211\t180337\tSEG2\t1.00751\nchr1\t180337\t220491\tSEG3\t2.00805\nchr1\t220491\t260491\tSEG4\t2.99246\nchr1\t260491\t299800\tSEG5\t1.9902\nchr2\t200\t99796\tSEG6\t1.99755\n'
        self.assertEqual(compare.segments(raw)[1]['segments'], 6)
        with self.assertRaisesRegex(ValueError, 'boundaries'):
            compare.segments(raw.replace(b'140211', b'150211'))

    def test_unsafe_path_rejected(self):
        with self.assertRaises(ValueError):
            compare.safe_file(ROOT, '../outside')

    def test_fixture_inventory_and_recipe_match(self):
        manifest = json.loads((ROOT/'datasets/delly/manifest.json').read_text())
        files = {str(p.relative_to(ROOT/'datasets/delly')) for p in (ROOT/'datasets/delly').rglob('*') if p.is_file() and p.name != 'manifest.json'}
        self.assertEqual(files, set(manifest['files']))
        for name, spec in manifest['files'].items():
            raw = (ROOT/'datasets/delly'/name).read_bytes()
            self.assertEqual(len(raw), spec['bytes'])
            self.assertEqual(compare.hashlib.sha256(raw).hexdigest(), spec['sha256'])


if __name__ == '__main__':
    unittest.main()
