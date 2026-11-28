#!/usr/bin/env python3
"""Deterministic, wholly synthetic reads and SV truth (pysam 0.23.3)."""
import hashlib
import json
from pathlib import Path
import pysam

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'datasets/delly'
SEED = 280221


def digest(data):
    return hashlib.sha256(data).hexdigest()


def generate():
    if pysam.__version__ != '0.23.3':
        raise RuntimeError('Install requirements-dev.txt: pysam 0.23.3 is required')
    dest = OUT / 'common'
    dest.mkdir(parents=True, exist_ok=True)
    state = SEED

    def dna(n):
        nonlocal state
        result = []
        for _ in range(n):
            state ^= state << 13 & 0xffffffff
            state ^= state >> 17
            state ^= state << 5 & 0xffffffff
            state &= 0xffffffff
            result.append('ACGT'[state & 3])
        return ''.join(result)

    refs = {'chr1': dna(300000), 'chr2': dna(100000)}
    insertion = dna(103)
    (dest / 'reference.fa').write_text(''.join('>' + name + '\n' + '\n'.join(seq[i:i+80] for i in range(0, len(seq), 80)) + '\n' for name, seq in refs.items()))
    pysam.faidx(str(dest / 'reference.fa'))
    header = {'HD': {'VN': '1.6', 'SO': 'coordinate'}, 'SQ': [{'SN': name, 'LN': len(seq)} for name, seq in refs.items()]}

    def alignment(name, tid, start, cigar, seq, flag=0):
        record = pysam.AlignedSegment()
        record.query_name = name
        record.reference_id = tid
        record.reference_start = start
        record.flag = flag
        record.mapping_quality = 60
        record.cigartuples = cigar
        record.query_sequence = seq
        record.query_qualities = pysam.qualitystring_to_array('I' * len(seq))
        record.set_tag('RG', 'rg')
        record.set_tag('NM', sum(n for op, n in cigar if op in (1, 2)))
        return record

    def bam(name, records, sample):
        h = dict(header, RG=[{'ID': 'rg', 'SM': sample, 'PL': 'ILLUMINA' if name.startswith('short') or name == 'control' else 'PACBIO', 'LB': 'synthetic'}])
        with pysam.AlignmentFile(str(dest / (name + '.bam')), 'wb', header=h) as output:
            for record in sorted(records, key=lambda r: (r.reference_id, r.reference_start, r.query_name, r.flag)):
                output.write(record)
        pysam.index(str(dest / (name + '.bam')))

    def pair(name, tid, left, right, records, normal=True):
        seq = list(refs.values())[tid]
        span = right + 150 - left
        a = alignment(name, tid, left, [(0, 150)], seq[left:left+150], 99 if normal else 97)
        b = alignment(name, tid, right, [(0, 150)], seq[right:right+150], 147 if normal else 145)
        a.next_reference_id = b.next_reference_id = tid
        a.next_reference_start, b.next_reference_start = right, left
        a.template_length, b.template_length = span, -span
        records.extend((a, b))

    short = []
    for tid, seq in enumerate(refs.values()):
        for i, left in enumerate(range(100, len(seq)-600, 35)):
            pair(f'background-{tid}-{i}', tid, left, left+250+(i % 11-5)*3, short)
    control = list(short)
    # Exact heterozygous 503-bp deletion: independent molecule sequences.
    for i in range(13):
        left = 20000 - 270 + 7*i
        pair(f'del-pair-{i}', 0, left, left + 250 + 503, short, False)
        n = 40 + 5*i
        seq = refs['chr1'][20000-n:20000] + refs['chr1'][20503:20503+150-n]
        short.append(alignment(f'del-split-{i}', 0, 20000-n, [(0, n), (2, 503), (0, 150-n)], seq))
    bam('short', short, 'SHORT')
    bam('control', control, 'CONTROL')

    long = []
    for tid, seq in enumerate(refs.values()):
        for i, start in enumerate(range(100, len(seq)-3100, 300)):
            long.append(alignment(f'long-ref-{tid}-{i}', tid, start, [(0, 3000)], seq[start:start+3000]))
    assembly = []
    for i in range(13):
        flank = 1200 + i*7
        start = 20000-flank
        seq = refs['chr1'][start:20000] + refs['chr1'][20503:22000]
        name = ['delly-read-10038', 'delly-read-17229'][i] if i < 2 else f'long-del-{i}'
        r = alignment(name, 0, start, [(0, flank), (2, 503), (0, 1497)], seq)
        long.append(r)
        if i == 0:
            assembly.append(r)
        start = 50000-flank
        seq = refs['chr1'][start:50000] + insertion + refs['chr1'][50000:51500]
        r = alignment(f'long-ins-{i}', 0, start, [(0, flank), (1, len(insertion)), (0, 1500)], seq)
        long.append(r)
        if i == 0:
            assembly.append(r)
        # Tandem duplication [79000, 80000), represented by split alignments.
        start = 80000-flank
        seq = refs['chr1'][start:80000] + refs['chr1'][79000:80500]
        a = alignment(f'long-dup-{i}', 0, start, [(0, flank), (4, 1500)], seq)
        b = alignment(f'long-dup-{i}', 0, 79000, [(4, flank), (0, 1500)], seq, 2048)
        long.extend((a, b))
        if i == 0:
            assembly.extend((a, b))
        # Translocation junction chr1:110000 -> chr2:40000.
        start = 110000-flank
        seq = refs['chr1'][start:110000] + refs['chr2'][40000:41500]
        # The longer chr2 alignment is primary, as a mapper would choose.
        a = alignment(f'long-bnd-{i}', 0, start, [(0, flank), (4, 1500)], seq, 2048)
        b = alignment(f'long-bnd-{i}', 1, 40000, [(4, flank), (0, 1500)], seq)
        long.extend((a, b))
        if i == 0:
            assembly.extend((a, b))
        # Reverse-complement the supplementary sequence for SAM flag 0x10.
        start = 120000-flank
        reverse = lambda s: s.translate(str.maketrans('ACGT', 'TGCA'))[::-1]
        seq = refs['chr1'][start:120000] + reverse(refs['chr1'][125000:126500])
        a = alignment(f'long-inv-{i}', 0, start, [(0, flank), (4, 1500)], seq)
        b = alignment(f'long-inv-{i}', 0, 125000, [(0, 1500), (4, flank)], reverse(seq), 2048+16)
        long.extend((a, b))
        if i == 0:
            assembly.extend((a, b))
    bam('long', long, 'LONG')
    bam('assembly', assembly, 'ASSEMBLY')
    # Explicit upstream limitation control: unchanged molecule sequences,
    # but chromosome1 is marked primary for every translocation molecule.
    for record in long:
        if record.query_name.startswith('long-bnd-'):
            record.flag ^= 2048
    bam('long-primary-chr1', long, 'LONG')
    # A complete toy genome with uniform fragment density and broad CN=1/3
    # segments. This exercises read-depth arithmetic, not clinical CNV accuracy.
    cnv = []
    for tid, seq in enumerate(refs.values()):
        for i, left in enumerate(range(100, len(seq)-600, 10)):
            if tid == 0 and 140000 <= left < 180000 and i % 2:
                continue
            pair(f'cnv-{tid}-{i}', tid, left, left+250+(i % 11-5)*3, cnv)
            if tid == 0 and 220000 <= left < 260000 and i % 2 == 0:
                pair(f'cnv-dup-{tid}-{i}', tid, left+1, left+251+(i % 11-5)*3, cnv)
    bam('cnv', cnv, 'CNV')
    (dest / 'exclude.tsv').write_text('chr1\t19000\t22000\n')
    (dest / 'malformed.bam').write_bytes(b'not a BAM\n')
    truth = {'schema': 1, 'synthetic': True, 'seed': SEED,
             'reference': {name: {'length': len(seq), 'sha256': digest(seq.encode())} for name, seq in refs.items()},
             'variants': [{'type': 'DEL', 'chrom': 'chr1', 'start': 20000, 'end': 20503, 'length': 503},
                          {'type': 'INS', 'chrom': 'chr1', 'start': 50000, 'end': 50000, 'length': 103, 'sequence': insertion},
                          {'type': 'DUP', 'chrom': 'chr1', 'start': 79000, 'end': 80000, 'length': 1000},
                          {'type': 'BND', 'chrom': 'chr1', 'start': 110000, 'chrom2': 'chr2', 'end': 40000},
                          {'type': 'INV', 'chrom': 'chr1', 'start': 120000, 'end': 126500, 'length': 6500}],
             'cnv': [{'chrom': 'chr1', 'start': 140000, 'end': 180000, 'copyNumber': 1}, {'chrom': 'chr1', 'start': 220000, 'end': 260000, 'copyNumber': 3}],
             'observations': {'shortAlignments': len(short), 'controlAlignments': len(control), 'longAlignments': len(long), 'assemblyAlignments': len(assembly), 'cnvAlignments': len(cnv)}}
    (dest / 'truth.json').write_text(json.dumps(truth, indent=2, sort_keys=True)+'\n')
    manifest = {'schema': 1, 'license': 'CC0-1.0', 'description': 'Wholly synthetic SV junctions, matched reference reads, assembly alignments and complete toy-genome copy-number segments.',
                'regeneration': {'command': 'python3 scripts/generate-delly-fixtures.py', 'pysam': pysam.__version__, 'files': {p: digest((ROOT/p).read_bytes()) for p in ['scripts/generate-delly-fixtures.py', 'requirements-dev.txt']}},
                'files': {str(p.relative_to(OUT)): {'bytes': p.stat().st_size, 'sha256': digest(p.read_bytes())} for p in sorted(OUT.rglob('*')) if p.is_file() and p.name != 'manifest.json'},
                'datasets': {'common': {'observations': truth['observations']}}}
    (OUT/'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True)+'\n')
    print(f'Generated Delly fixtures in {dest}')


if __name__ == '__main__':
    generate()
