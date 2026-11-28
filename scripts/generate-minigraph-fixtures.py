#!/usr/bin/env python3
"""Generate small, wholly synthetic variation graphs; no personal/genomic inputs."""
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'datasets/minigraph'
SEED = 210606


def digest(data):
    return hashlib.sha256(data).hexdigest()


def generate():
    destination = OUT / 'minigraph'
    destination.mkdir(parents=True, exist_ok=True)
    state = SEED

    def dna(length):
        nonlocal state
        result = []
        for _ in range(length):
            state ^= state << 13 & 0xffffffff
            state ^= state >> 17
            state ^= state << 5 & 0xffffffff
            state &= 0xffffffff
            result.append('ACGT'[state & 3])
        return ''.join(result)

    def fasta(records):
        return ''.join('>' + name + '\n' + '\n'.join(seq[i:i + 80] for i in range(0, len(seq), 80)) + '\n' for name, seq in records).encode()

    segments = {name: dna(length) for name, length in [('A', 10003), ('B', 1201), ('C', 12007), ('D', 1409), ('E', 10009), ('I', 907)]}
    paths = {'reference': ['A', 'B', 'C', 'D', 'E'], 'insertion': ['A', 'I', 'B', 'C', 'D', 'E'], 'deletion': ['A', 'B', 'C', 'E'], 'combined': ['A', 'I', 'B', 'C', 'E']}
    sequences = {name: ''.join(segments[x] for x in path) for name, path in paths.items()}
    reverse = sequences['combined'].translate(str.maketrans('ACGT', 'TGCA'))[::-1]
    # Offsets around 32/64-bit boundaries and deliberately long matching runs
    # drive scalar word-extension code; 64-bit ctz must not truncate in WASM32.
    positions = sorted([33, 65, 129, 1025, 4097, 8193, 10037, 11237, 16385, 23245, 24653, 32769] + [1000 + 105 * i for i in range(8)])
    mutated = list(sequences['reference'])
    for position in positions:
        mutated[position] = 'ACGT'[('ACGT'.index(mutated[position]) + 1) % 4]
    noisy = ''.join(mutated)
    files = {
        'reference.fa': fasta([('reference', sequences['reference'])]),
        'insertion.fa': fasta([('insertion', sequences['insertion'])]),
        'deletion.fa': fasta([('deletion', sequences['deletion'])]),
        'combined.fa': fasta([('combined', sequences['combined'])]),
        'reverse.fa': fasta([('reverse', reverse)]),
        'noisy.fa': fasta([('noisy', noisy)]),
        'queries.fa': fasta(list(sequences.items()) + [('reverse', reverse), ('noisy', noisy)]),
        'empty.fa': b'',
    }
    offsets = {}
    offset = 0
    lines = ['H\tVN:Z:1.0']
    for name in ['A', 'B', 'C', 'D', 'E']:
        offsets[name] = offset
        lines.append(f'S\t{name}\t{segments[name]}\tSN:Z:reference\tSO:i:{offset}\tSR:i:0')
        offset += len(segments[name])
    offsets['I'] = len(segments['A'])
    lines.append(f'S\tI\t{segments["I"]}\tSN:Z:insertion\tSO:i:{offsets["I"]}\tSR:i:1')
    links = [('A', 'B'), ('A', 'I'), ('I', 'B'), ('B', 'C'), ('C', 'D'), ('C', 'E'), ('D', 'E')]
    lines += [f'L\t{a}\t+\t{b}\t+\t0M' for a, b in links]
    files['graph.gfa'] = ('\n'.join(lines) + '\n').encode()
    for name in ['queries.fa', 'graph.gfa', 'insertion.fa']:
        # Fix gzip header, including OS byte, independent of Python/zlib version.
        value = bytearray(gzip.compress(files[name], mtime=0))
        value[9] = 255
        files[name + '.gz'] = bytes(value)
    truth = {
        'schema': 1, 'seed': SEED, 'synthetic': True,
        'referenceLength': len(sequences['reference']),
        'segments': {name: {'length': len(seq), 'sha256': digest(seq.encode()), 'offset': offsets[name]} for name, seq in segments.items()},
        'links': links,
        'queries': {name: {'length': len(seq), 'sha256': digest(seq.encode()), 'nodes': paths[name], 'orientation': '+'} for name, seq in sequences.items()},
        'bubbles': [{'start': len(segments['A']), 'end': len(segments['A']), 'insertionLength': len(segments['I'])}, {'start': offsets['D'], 'end': offsets['E'], 'deletionLength': len(segments['D'])}],
        'mutatedPositions': positions,
    }
    truth['queries']['reverse'] = {'length': len(reverse), 'sha256': digest(reverse.encode()), 'nodes': list(reversed(paths['combined'])), 'orientation': '-'}
    truth['queries']['noisy'] = {'length': len(noisy), 'sha256': digest(noisy.encode()), 'nodes': paths['reference'], 'orientation': '+', 'substitutions': len(positions)}
    files['truth.json'] = (json.dumps(truth, indent=2, sort_keys=True) + '\n').encode()
    for name, data in files.items():
        (destination / name).write_bytes(data)
    manifest = {
        'schema': 1, 'description': 'Deterministic synthetic regional pangenome with insertion, deletion, reverse traversal and mismatch word-boundary probes.',
        'license': 'CC0-1.0',
        'regeneration': {'command': 'python3 scripts/generate-minigraph-fixtures.py', 'files': {'scripts/generate-minigraph-fixtures.py': digest(Path(__file__).read_bytes())}},
        'files': {str(path.relative_to(OUT)): {'bytes': path.stat().st_size, 'sha256': digest(path.read_bytes())} for path in sorted(OUT.rglob('*')) if path.is_file() and path != OUT / 'manifest.json'},
        'datasets': {'minigraph': {'observations': {'referenceBases': len(sequences['reference']), 'insertionBases': len(segments['I']), 'deletionBases': len(segments['D']), 'segments': len(segments), 'links': len(links), 'mappingQueries': len(truth['queries']), 'mismatchPositions': positions}}},
    }
    (OUT / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    print(f'Generated {len(files)} synthetic fixtures in {destination}')


if __name__ == '__main__':
    generate()
