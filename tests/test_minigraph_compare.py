"""Negative controls for graph and alignment correctness, not just byte parity."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.util.spec_from_file_location('minigraph_compare', ROOT / 'validation/minigraph/compare.py')
compare = importlib.util.module_from_spec(loader)
loader.loader.exec_module(compare)


class MinigraphComparatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.truth, cls.sequences = compare.fixture_truth()
        cls.graph = (ROOT / 'datasets/minigraph/minigraph/graph.gfa').read_bytes()

    def alignment(self, name='reference'):
        sequence = self.sequences[name]
        n = len(sequence)
        positions = self.truth['mutatedPositions'] if name == 'noisy' else []
        cigar = []
        start = 0
        for position in positions:
            if position > start:
                cigar.append(f'{position - start}=')
            cigar.append('1X')
            start = position + 1
        if start < n:
            cigar.append(f'{n - start}=')
        return f'{name}\t{n}\t0\t{n}\t+\treference\t{n}\t0\t{n}\t{n - len(positions)}\t{n}\t60\ttp:A:P\tNM:i:{len(positions)}\tcg:Z:{"".join(cigar)}\n'.encode()

    def parse_alignment(self, raw, name='reference'):
        return compare.gaf(raw, {'queries': [name]}, self.truth, self.sequences)

    def test_reference_alignment_is_checked_against_bases(self):
        self.assertEqual(self.parse_alignment(self.alignment())[1]['alignments'], 1)

    def test_all_byte_residues_have_known_mismatches(self):
        self.assertEqual({position % 8 for position in self.truth['mutatedPositions']}, set(range(8)))
        self.assertEqual(self.parse_alignment(self.alignment('noisy'), 'noisy')[1]['independentlyCheckedEdits'], 20)

    def test_false_exact_match_cigar_rejected(self):
        n = len(self.sequences['noisy'])
        wrong = self.alignment('noisy').decode().split('\t')
        wrong[-1] = f'cg:Z:{n}=\n'
        with self.assertRaisesRegex(ValueError, 'contradicts'):
            self.parse_alignment('\t'.join(wrong).encode(), 'noisy')

    def test_wrong_nm_rejected(self):
        with self.assertRaisesRegex(ValueError, 'edit count'):
            self.parse_alignment(self.alignment('noisy').replace(b'NM:i:20', b'NM:i:19'), 'noisy')

    def test_missing_query_rejected(self):
        with self.assertRaises(ValueError):
            self.parse_alignment(b'')

    def test_duplicate_query_rejected(self):
        with self.assertRaises(ValueError):
            self.parse_alignment(self.alignment() * 2)

    def test_out_of_bounds_coordinate_rejected(self):
        fields = self.alignment().decode().split('\t')
        fields[3] = str(int(fields[1]) + 1)
        with self.assertRaisesRegex(ValueError, 'coordinates'):
            self.parse_alignment('\t'.join(fields).encode())

    def test_wrong_query_orientation_rejected(self):
        with self.assertRaises(ValueError):
            self.parse_alignment(self.alignment().replace(b'\t+\treference', b'\t-\treference'))

    def test_graph_spells_all_four_haplotypes(self):
        result = compare.gfa(self.graph, {}, self.truth, self.sequences)
        self.assertEqual(result[1]['verifiedHaplotypes'], ['reference', 'insertion', 'deletion', 'combined'])

    def test_graph_corrupted_base_rejected(self):
        graph = self.graph.replace(b'S\tA\tC', b'S\tA\tA', 1)
        self.assertNotEqual(graph, self.graph)
        with self.assertRaisesRegex(ValueError, 'source assembly'):
            compare.gfa(graph, {}, self.truth, self.sequences)

    def test_graph_missing_insertion_edge_rejected(self):
        graph = self.graph.replace(b'L\tI\t+\tB\t+\t0M\n', b'')
        with self.assertRaisesRegex(ValueError, 'known haplotype'):
            compare.gfa(graph, {}, self.truth, self.sequences)

    def test_graph_dangling_edge_rejected(self):
        graph = self.graph.replace(b'L\tI\t+\tB', b'L\tI\t+\tMISSING')
        with self.assertRaisesRegex(ValueError, 'dangling'):
            compare.gfa(graph, {}, self.truth, self.sequences)

    def test_valid_but_changed_mapping_quality_is_not_normalized_away(self):
        with tempfile.TemporaryDirectory() as directory:
            a, b = Path(directory) / 'a', Path(directory) / 'b'
            a.mkdir(); b.mkdir()
            (a / 'result.txt').write_bytes(self.alignment())
            (b / 'result.txt').write_bytes(self.alignment().replace(b'\t60\t', b'\t59\t'))
            result = compare.compare(a, b, {'artifacts': [{'path': 'result.txt', 'kind': 'gaf', 'queries': ['reference']}]})
            self.assertFalse(result['equal'])

    def test_unsafe_artifact_path_rejected(self):
        with self.assertRaises(ValueError):
            compare.safe_file(ROOT, '../outside')


if __name__ == '__main__':
    unittest.main()
