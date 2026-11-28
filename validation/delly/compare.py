#!/usr/bin/env python3
"""Strict Delly field parity plus independent synthetic SV/copy-number truth."""
import argparse
import gzip
import hashlib
import json
import math
import re
from pathlib import Path, PurePosixPath
import pysam

ROOT = Path(__file__).resolve().parents[2]
NORMALISATION = ['VCF/BCF decoded by independent pysam 0.23.3 / HTSlib 1.21. Only fileDate header is omitted. Every other header, record order, allele, INFO/FORMAT field, typed value, genotype phase and missing value is compared.', 'For pysam INFO/Number=G decoding, a temporary copied header uses variable cardinality; the original header and every typed vector element remain in the comparison.', 'BCF CSI indexes are validated by independent HTSlib indexed retrieval over every contig and every called position; compressed block offsets are transport metadata.', 'Gzip coverage is decompressed; its complete scientific table is compared. CRLF becomes LF. Runtime stderr timing is not a scientific artifact.']


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def safe_file(directory, name):
    p = PurePosixPath(name)
    if not name or p.is_absolute() or str(p) != name or any(x in ('.', '..') for x in p.parts):
        raise ValueError('unsafe artifact path')
    root = Path(directory).resolve()
    result = (root / name).resolve(strict=True)
    if not result.is_relative_to(root) or not result.is_file():
        raise ValueError('artifact escapes output directory')
    return result


def text(raw):
    result = raw.decode('utf-8').replace('\r\n', '\n')
    if any(ord(c) < 32 and c not in '\t\n' for c in result):
        raise ValueError('invalid output control character')
    return result


def fixture_truth():
    directory = ROOT / 'datasets/delly/common'
    truth = json.loads((directory / 'truth.json').read_text())
    with pysam.FastaFile(str(directory / 'reference.fa')) as f:
        sequences = {name: f.fetch(name) for name in f.references}
    for name, spec in truth['reference'].items():
        if len(sequences[name]) != spec['length'] or hashlib.sha256(sequences[name].encode()).hexdigest() != spec['sha256']:
            raise ValueError('fixture reference differs from independent truth')
    return truth, sequences


def plain(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError('non-finite scientific value')
    if isinstance(value, tuple):
        return [plain(x) for x in value]
    return value


def canonical_record(record):
    # pysam rejects Number=G on INFO even though Delly emits GFmle there.
    # Translate a copy solely for typed vector extraction; compare the original
    # header unchanged and retain every float32 element, not printed rounding.
    info_record = record
    genotype_vectors = [key for key in record.info if record.header.info[key].number == 'G']
    if genotype_vectors:
        header = record.header.copy()
        for key in genotype_vectors:
            metadata = record.header.info[key]
            header.info.remove_header(key)
            header.add_meta('INFO', items=[('ID', key), ('Number', '.'), ('Type', metadata.type), ('Description', metadata.description)])
        info_record = record.copy()
        info_record.translate(header)
    return {'chrom': record.chrom, 'pos': record.pos, 'stop': record.stop, 'id': record.id,
            'alleles': list(record.alleles), 'qual': plain(record.qual), 'filters': list(record.filter),
            'info': [[k, plain(info_record.info[k])] for k in record.info],
            'format': list(record.format),
            'samples': [[name, [[k, plain(v)] for k, v in sample.items()], sample.phased] for name, sample in record.samples.items()]}


def variants(path, spec):
    truth, sequences = fixture_truth()
    with pysam.VariantFile(str(path)) as f:
        header = [line for line in str(f.header).splitlines() if not line.startswith('##fileDate=')]
        samples = list(f.header.samples)
        records = list(f)
    if samples != spec.get('samples', samples):
        raise ValueError('wrong sample order or identity')
    types = [r.info.get('SVTYPE') for r in records]
    if types != spec['types']:
        raise ValueError(f'wrong SV types/order/count: {types}')
    if len({r.id for r in records}) != len(records):
        raise ValueError('duplicate variant identifier')
    verified = []
    for r in records:
        kind = r.info['SVTYPE']
        if r.chrom not in sequences or r.pos < 1 or r.stop > len(sequences[r.chrom]):
            raise ValueError('invalid structural variant coordinates')
        if kind == 'CNV':
            candidates = [v for v in truth['cnv'] if r.chrom == v['chrom'] and abs(r.pos-v['start']) < 1500 and abs(r.stop-v['end']) < 1500]
            if len(candidates) != 1:
                raise ValueError('CNV interval differs from independent copy-number truth')
            target = candidates[0]
            if not r.samples:
                raise ValueError('CNV sample missing')
            for name, sample in r.samples.items():
                if sample.get('CN') != target['copyNumber'] or abs(sample.get('RDCN', -999)-target['copyNumber']) > 0.08:
                    raise ValueError('wrong independently known copy number')
            verified.append({'type': kind, 'copyNumber': target['copyNumber']})
            continue
        candidates = [v for v in truth['variants'] if kind == v['type'] and r.chrom == v['chrom'] and abs(r.pos-v['start']) < 5]
        if kind == 'BND':
            candidates = [v for v in truth['variants'] if kind == v['type'] and r.chrom == v['chrom2'] and abs(r.pos-v['end']) < 5]
        if len(candidates) != 1:
            raise ValueError('SV breakpoint differs from independent truth')
        target = candidates[0]
        if kind in ('DEL', 'DUP', 'INV') and abs(r.stop-target['end']) > 5:
            raise ValueError('SV end differs from independent truth')
        if kind == 'BND':
            if r.info.get('CHR2') != target['chrom'] or abs(r.info.get('POS2', -999)-target['start']) > 5 or not re.fullmatch(r'\]chr1:\d+\][ACGT]', r.alts[0]):
                raise ValueError('breakend partner differs from independent truth')
        if r.info.get('CT') != {'DEL': '3to5', 'INS': 'NtoN', 'DUP': '5to3', 'INV': '3to3', 'BND': '5to3'}[kind]:
            raise ValueError('wrong independently known junction orientation')
        if kind in ('DEL', 'INS') and not r.alts[0].startswith('<'):
            reference = sequences[r.chrom]
            if reference[r.start:r.start+len(r.ref)] != r.ref:
                raise ValueError('REF allele contradicts reference bases')
            observed = reference[:r.start] + r.alts[0] + reference[r.start+len(r.ref):]
            expected = reference[:target['start']] + (target.get('sequence', '') if kind == 'INS' else '') + reference[target['end']:]
            if observed != expected:
                raise ValueError('allele does not reproduce independent variant haplotype')
        if kind == 'INS' and r.info.get('SVLEN') != target['length']:
            raise ValueError('wrong insertion length')
        if 'support' in spec and r.info.get('SR') != spec['support']:
            raise ValueError('wrong independently known split-read support')
        for name, sample in r.samples.items():
            expected_gt = tuple(spec.get('genotypes', {}).get(name, [0, 1]))
            if sample.get('GT') != expected_gt or sample.phased:
                raise ValueError('wrong known genotype, missingness or phasing')
            if name == 'CONTROL' and (sample.get('DV', 0) != 0 or sample.get('RV', 0) != 0):
                raise ValueError('reference control has alternate support')
            if expected_gt != (0, 0) and sample.get('RV', 0) < spec.get('minAltReads', 1):
                raise ValueError('missing alternate allele evidence')
        verified.append({'type': kind, 'independentStart': target['start'], 'independentEnd': target['end']})
    body = [canonical_record(r) for r in records]
    return {'header': header, 'records': body}, {'kind': spec['kind'], 'records': len(records), 'samples': samples, 'truth': verified}, body


def csi(path, spec):
    bcf = safe_file(path.parent, spec['bcf'])
    if not gzip.decompress(path.read_bytes()).startswith(b'CSI\x01'):
        raise ValueError('invalid CSI magic')
    with pysam.VariantFile(str(bcf)) as stream:
        records = list(stream)
        contigs = list(stream.header.contigs)
    queries = []
    with pysam.VariantFile(str(bcf), index_filename=str(path)) as indexed:
        for contig in contigs:
            got = [canonical_record(r) for r in indexed.fetch(contig)]
            expected = [canonical_record(r) for r in records if r.chrom == contig]
            if got != expected:
                raise ValueError('CSI contig query lost or changed records')
            queries.append([contig, got])
        for record in records:
            for start in (record.start, max(record.start, record.stop-1)):
                got = [canonical_record(r) for r in indexed.fetch(record.chrom, start, start+1)]
                expected = [canonical_record(r) for r in records if r.chrom == record.chrom and r.start < start+1 and r.stop > start]
                if got != expected:
                    raise ValueError('CSI boundary query lost or changed records')
                queries.append([record.chrom, start, got])
    return queries, {'kind': 'csi', 'queries': len(queries), 'records': len(records)}, queries


def coverage(raw):
    value = text(gzip.decompress(raw))
    rows = [line.split('\t') for line in value.splitlines()]
    if rows[0] != ['chr', 'start', 'end', 'CNV_uniqfrac', 'CNV_logR', 'CNV_CN'] or len(rows) < 300:
        raise ValueError('invalid or incomplete coverage table')
    observed = {1: [], 2: [], 3: []}
    for row in rows[1:]:
        if len(row) != 6 or int(row[2]) <= int(row[1]):
            raise ValueError('invalid coverage interval')
        pos = int(row[1])
        expected = 1 if row[0] == 'chr1' and 142000 <= pos < 178000 else 3 if row[0] == 'chr1' and 222000 <= pos < 258000 else 2
        if row[5] != 'NA' and (expected != 2 or row[0] == 'chr2' and 10000 < pos < 90000):
            number = float(row[5])
            if not math.isfinite(number) or abs(number-expected) > 0.12:
                raise ValueError('coverage contradicts independent copy-number truth')
            observed[expected].append(number)
    if min(map(len, observed.values())) < 20:
        raise ValueError('copy-number coverage is absent')
    return rows, {'kind': 'coverage', 'windows': len(rows)-1, 'checkedWindows': {str(k): len(v) for k, v in observed.items()}}, rows


def segments(raw):
    rows = [line.split('\t') for line in text(raw).splitlines()]
    if len(rows) != 6 or [r[0] for r in rows] != ['chr1']*5+['chr2']:
        raise ValueError('missing copy-number segmentation')
    bounds = [(0, 140000), (140000, 180000), (180000, 220000), (220000, 260000), (260000, 300000), (0, 100000)]
    for row, expected, (start, end) in zip(rows, [2, 1, 2, 3, 2, 2], bounds):
        if len(row) != 5 or int(row[1]) >= int(row[2]) or abs(float(row[4])-expected) > 0.08:
            raise ValueError('wrong independently known segment copy number')
        if abs(int(row[1])-start) > 1500 or abs(int(row[2])-end) > 1500:
            raise ValueError('segment boundaries differ from independent truth')
    return rows, {'kind': 'segments', 'segments': len(rows)}, rows


def parse_artifact(path, spec):
    kind = spec['kind']
    if kind in ('vcf', 'bcf'):
        return variants(path, spec)
    if kind == 'csi':
        return csi(path, spec)
    raw = path.read_bytes()
    if kind == 'coverage':
        return coverage(raw)
    if kind == 'segments':
        return segments(raw)
    if kind == 'text':
        value = text(raw)
        if not value.strip() or any(required not in value for required in spec.get('required', [])):
            raise ValueError('missing required textual output')
        return value, {'kind': 'text', 'lines': len(value.splitlines())}, value
    raise ValueError('unknown artifact kind')


def compare(expected_dir, actual_dir, spec):
    if pysam.__version__ != '0.23.3':
        raise ValueError('pysam0.23.3 required')
    artifacts = spec.get('artifacts', [])
    paths = [a['path'] for a in artifacts]
    if not paths or len(paths) != len(set(paths)):
        raise ValueError('empty or duplicate artifact plan')
    values, invariants, hashes, sizes, bios = {}, {}, {}, {}, {}
    for side, directory in [('expected', expected_dir), ('actual', actual_dir)]:
        values[side], invariants[side], hashes[side], sizes[side], bios[side] = {}, {}, {}, {}, {}
        for artifact in artifacts:
            name = artifact['path']
            path = safe_file(directory, name)
            values[side][name], invariants[side][name], bios[side][name] = parse_artifact(path, artifact)
            raw = path.read_bytes()
            hashes[side][name], sizes[side][name] = hashlib.sha256(raw).hexdigest(), len(raw)
    expected, actual = values['expected'], values['actual']
    differences = [p for p in paths if expected[p] != actual[p]]
    return {'equal': not differences, 'semanticDigest': digest(actual), 'expectedSemanticDigest': digest(expected), 'biologicalDigest': digest([bios['actual'][p] for p in paths]), 'expectedBiologicalDigest': digest([bios['expected'][p] for p in paths]), 'nativeInvariants': invariants['expected'], 'invariants': invariants['actual'], 'expectedFiles': hashes['expected'], 'actualFiles': hashes['actual'], 'expectedFileBytes': sizes['expected'], 'actualFileBytes': sizes['actual'], 'expectedCanonicalFiles': {p: digest(expected[p]) for p in paths}, 'canonicalFiles': {p: digest(actual[p]) for p in paths}, 'normalisation': NORMALISATION, 'numericTolerance': 0, 'numericComparisons': {}, 'differences': differences}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('expected', type=Path)
    p.add_argument('actual', type=Path)
    p.add_argument('--tool', choices=['delly'], required=True)
    p.add_argument('--dataset', required=True)
    p.add_argument('--case', required=True)
    p.add_argument('--actual-target', required=True)
    p.add_argument('--manifest', type=Path, required=True)
    p.add_argument('--report', type=Path, required=True)
    a = p.parse_args()
    plan = json.loads((Path(__file__).parent/'cases.json').read_text())
    spec = next(t for t in plan['tools'][a.tool]['cases'] if t['id'] == a.case)
    if a.dataset not in spec.get('datasets', plan['tools'][a.tool]['datasets']):
        raise ValueError('case dataset mismatch')
    raw = a.manifest.read_bytes()
    json.loads(raw)['datasets'][a.dataset]
    result = compare(a.expected, a.actual, spec)
    result.update(schema=1, tool=a.tool, dataset=a.dataset, case=a.case, actualTarget=a.actual_target, manifestSha256=hashlib.sha256(raw).hexdigest())
    a.report.parent.mkdir(parents=True, exist_ok=True)
    a.report.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result))
    raise SystemExit(0 if result['equal'] else 1)


if __name__ == '__main__':
    main()
