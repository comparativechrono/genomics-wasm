#!/usr/bin/env python3
"""Compare every scientific field and check sequence/graph truth independently."""
import argparse
import hashlib
import json
import re
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
NORMALISATION = ['CRLF becomes LF. Scientific records, order, tags, numeric strings, coordinates, orientations and CIGAR operations are retained exactly. Runtime stderr timing is not a scientific artifact.']


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def safe_file(directory, name):
    p = PurePosixPath(name)
    if not name or p.is_absolute() or str(p) != name or any(x in ('.', '..') for x in p.parts):
        raise ValueError('unsafe artifact path')
    root = Path(directory).resolve()
    path = (root / name).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError('artifact escapes output directory')
    return path


def text(raw):
    value = raw.decode('utf-8').replace('\r\n', '\n')
    if any(ord(c) < 32 and c not in '\t\n' for c in value):
        raise ValueError('invalid output control character')
    return value


def fasta(path):
    records = {}
    name = None
    for line in path.read_text().splitlines():
        if line.startswith('>'):
            name = line[1:].split()[0]
            if name in records:
                raise ValueError('duplicate fixture sequence')
            records[name] = ''
        else:
            if name is None:
                raise ValueError('invalid fixture FASTA')
            records[name] += line
    return records


def fixture_truth():
    directory = ROOT / 'datasets/minigraph/minigraph'
    truth = json.loads((directory / 'truth.json').read_text())
    seqs = fasta(directory / 'queries.fa')
    for name, spec in truth['queries'].items():
        if len(seqs[name]) != spec['length'] or hashlib.sha256(seqs[name].encode()).hexdigest() != spec['sha256']:
            raise ValueError('fixture sequence differs from independent truth')
    # Stable coordinates in the hand-authored rGFA refer to the insertion
    # assembly; the inserted segment starts at its corresponding assembly offset.
    return truth, seqs


def reverse(sequence):
    return sequence.translate(str.maketrans('ACGTNacgtn', 'TGCANtgcan'))[::-1]


def tags(fields):
    result = {}
    for field in fields:
        pieces = field.split(':', 2)
        if len(pieces) != 3 or pieces[0] in result:
            raise ValueError('invalid or duplicate tag')
        result[pieces[0]] = (pieces[1], pieces[2])
    return result


def path_sequence(path, sequences):
    if path in sequences:
        return sequences[path]
    parts = re.findall(r'([><])([^><]+)', path)
    if not parts or ''.join(a + b for a, b in parts) != path:
        raise ValueError('invalid GAF stable-coordinate path')
    result = ''
    for orientation, interval in parts:
        match = re.fullmatch(r'(.+):(\d+)-(\d+)', interval)
        if not match or match[1] not in sequences:
            raise ValueError('unknown stable graph interval')
        start, end = int(match[2]), int(match[3])
        sequence = sequences[match[1]]
        if not 0 <= start < end <= len(sequence):
            raise ValueError('graph interval out of bounds')
        part = sequence[start:end]
        result += part if orientation == '>' else reverse(part)
    return result


def gaf(raw, spec, truth, sequences):
    lines = [line.split('\t') for line in text(raw).splitlines()]
    required = spec.get('queries', list(sequences))
    if [row[0] for row in lines] != required:
        raise ValueError('missing, duplicated or reordered query alignments')
    edits = 0
    for row in lines:
        if len(row) < 12:
            raise ValueError('short GAF record')
        name, qlen, qs, qe, strand, graph_path, plen, ps, pe, nmatch, block, mapq = row[:12]
        qlen, qs, qe, plen, ps, pe, nmatch, block, mapq = map(int, (qlen, qs, qe, plen, ps, pe, nmatch, block, mapq))
        if qlen != len(sequences[name]) or not (0 <= qs < qe <= qlen and 0 <= ps < pe <= plen and 0 <= nmatch <= block and 0 <= mapq <= 255):
            raise ValueError('invalid alignment coordinates/counts')
        if qe - qs < qlen - 100:
            raise ValueError('synthetic query is not substantially aligned')
        if strand not in ('+', '-'):
            raise ValueError('invalid GAF query orientation')
        target = path_sequence(graph_path, sequences)
        if len(target) != plen:
            raise ValueError('path length does not match spelled graph sequence')
        query = sequences[name][qs:qe]
        if strand == '-':
            query = reverse(query)
        aligned_target = target[ps:pe]
        optional = tags(row[12:])
        if optional.get('tp') != ('A', 'P'):
            raise ValueError('unexpected non-primary alignment')
        if spec.get('baseAlignment', True):
            if 'cg' not in optional or optional['cg'][0] != 'Z':
                raise ValueError('missing base alignment CIGAR')
            cigar = optional['cg'][1]
            ops = re.findall(r'(\d+)([=XIDM])', cigar)
            if not ops or ''.join(n + op for n, op in ops) != cigar:
                raise ValueError('invalid CIGAR')
            qi = ti = match_count = mismatch_count = indel = 0
            for count, op in ops:
                count = int(count)
                if count <= 0:
                    raise ValueError('empty CIGAR operation')
                if op in '=XM':
                    q, t = query[qi:qi + count], aligned_target[ti:ti + count]
                    if len(q) != count or len(t) != count:
                        raise ValueError('CIGAR consumes beyond alignment')
                    matches = sum(a == b for a, b in zip(q, t))
                    if (op == '=' and matches != count) or (op == 'X' and matches):
                        raise ValueError('CIGAR contradicts independent query/graph sequence')
                    match_count += matches
                    mismatch_count += count - matches
                    qi += count
                    ti += count
                elif op == 'I':
                    qi += count
                    indel += count
                else:
                    ti += count
                    indel += count
            if qi != len(query) or ti != len(aligned_target) or match_count != nmatch:
                raise ValueError('CIGAR coverage/matches mismatch')
            expected_edits = truth['queries'][name].get('substitutions', 0)
            if mismatch_count + indel != expected_edits or optional.get('NM') != ('i', str(expected_edits)):
                raise ValueError('wrong independently known edit count')
            if block != match_count + mismatch_count + indel:
                raise ValueError('GAF block length mismatch')
            edits += expected_edits
        elif 'cg' in optional:
            raise ValueError('unexpected base alignment under chaining-only preset')
        # All exact queries must spell their sequence through the graph. The
        # noisy query's mismatch positions are checked above via actual bases.
        if name != 'noisy' and query != aligned_target:
            raise ValueError('graph path does not spell exact query')
        if name == 'reverse' and not (graph_path.startswith('<') or strand == '-'):
            raise ValueError('reverse traversal orientation lost')
    return lines, {'kind': 'gaf', 'alignments': len(lines), 'independentlyCheckedEdits': edits}, lines


def gfa(raw, spec, truth, sequences):
    records = [line.split('\t') for line in text(raw).splitlines()]
    nodes = {}
    links = []
    for row in records:
        if row[0] == 'S':
            if len(row) < 3 or row[1] in nodes or not re.fullmatch('[ACGTN]+', row[2]):
                raise ValueError('invalid or duplicate graph segment')
            optional = tags(row[3:])
            if optional.get('LN', ('i', str(len(row[2])))) != ('i', str(len(row[2]))):
                raise ValueError('segment length tag mismatch')
            for key in ('SN', 'SO', 'SR'):
                if key not in optional:
                    raise ValueError('missing rGFA provenance')
            start = int(optional['SO'][1])
            source = sequences.get(optional['SN'][1])
            if source is None or source[start:start + len(row[2])] != row[2]:
                raise ValueError('segment disagrees with source assembly coordinates')
            nodes[row[1]] = (row[2], optional)
        elif row[0] == 'L':
            if len(row) < 6 or row[2] not in '+-' or row[4] not in '+-' or row[5] != '0M':
                raise ValueError('invalid graph link')
            links.append((row[1], row[2], row[3], row[4]))
        elif row[0] != 'H':
            raise ValueError('unexpected graph record')
    if len(nodes) < spec.get('minSegments', 5) or len(links) < spec.get('minLinks', 6):
        raise ValueError('graph construction omitted structural variation')
    if len(links) != len(set(links)) or any(a not in nodes or b not in nodes for a, _, b, _ in links):
        raise ValueError('duplicate or dangling graph edge')
    reference = sorted((int(t['SO'][1]), sequence) for sequence, t in nodes.values() if t['SR'] == ('i', '0'))
    offset = 0
    for start, sequence in reference:
        if start != offset:
            raise ValueError('reference graph has gaps or overlapping segments')
        offset += len(sequence)
    if ''.join(s for _, s in reference) != sequences['reference']:
        raise ValueError('graph does not preserve complete reference')
    # The toy graph is a small DAG. Check sequence spelling independently of
    # segment IDs/breakpoint placement, allowing equivalent repeat shifts.
    edges = {}
    for a, ao, b, bo in links:
        edges.setdefault((a, ao), []).append((b, bo))
        edges.setdefault((b, '+' if bo == '-' else '-'), []).append((a, '+' if ao == '-' else '-'))
    def represented(sequence):
        stack = [(node, orientation, 0, frozenset()) for node in nodes for orientation in '+-']
        while stack:
            node, orientation, pos, visited = stack.pop()
            key = (node, orientation)
            if key in visited:
                continue
            piece = nodes[node][0] if orientation == '+' else reverse(nodes[node][0])
            if not sequence.startswith(piece, pos):
                continue
            end = pos + len(piece)
            if end == len(sequence):
                return True
            stack.extend((n, o, end, visited | {key}) for n, o in edges.get(key, []))
        return False
    for name in spec.get('haplotypes', ['reference', 'insertion', 'deletion', 'combined']):
        if not represented(sequences[name]):
            raise ValueError(f'graph cannot spell known haplotype {name}')
    return records, {'kind': 'gfa', 'segments': len(nodes), 'links': len(links), 'referenceBases': offset, 'verifiedHaplotypes': spec.get('haplotypes', ['reference', 'insertion', 'deletion', 'combined'])}, records


def calls(raw, spec, truth, sequences):
    rows = [line.split('\t') for line in text(raw).splitlines()]
    if len(rows) != 3:
        raise ValueError('expected both structural bubbles and trivial segment boundary')
    name = spec['query']
    observed = {}
    for row in rows:
        if len(row) != 6 or row[0] != 'reference':
            raise ValueError('invalid bubble call columns')
        start, end = int(row[1]), int(row[2])
        fields = row[5].split(':')
        if len(fields) != 6:
            raise ValueError('invalid bubble allele call')
        path, size, strand, contig, qs, qe = fields
        size, qs, qe = map(int, (size, qs, qe))
        if contig != name or strand not in '+-' or not 0 <= qs <= qe <= len(sequences[name]):
            raise ValueError('invalid sample bubble coordinates')
        observed[(start, end)] = (path, size, strand)
    insertion = truth['bubbles'][0]
    deletion = truth['bubbles'][1]
    has_insertion = name in ('insertion', 'combined', 'reverse')
    has_deletion = name in ('deletion', 'combined', 'reverse')
    # Calls report the graph's forward allele path even for reverse query contigs.
    expected_strand = '-' if name == 'reverse' else '+'
    expected_i = ('>I', insertion['insertionLength'], expected_strand) if has_insertion else ('*', 0, expected_strand)
    expected_d = ('*', 0, expected_strand) if has_deletion else ('>D', deletion['deletionLength'], expected_strand)
    if observed.get((insertion['start'], insertion['end'])) != expected_i or observed.get((deletion['start'], deletion['end'])) != expected_d:
        raise ValueError('wrong insertion/deletion allele or orientation')
    return rows, {'kind': 'calls', 'bubbles': len(rows), 'insertionPresent': has_insertion, 'deletionPresent': has_deletion}, rows


def parse_artifact(path, spec):
    raw = path.read_bytes()
    kind = spec['kind']
    if kind in ('gaf', 'gfa', 'calls'):
        truth, sequences = fixture_truth()
        return {'gaf': gaf, 'gfa': gfa, 'calls': calls}[kind](raw, spec, truth, sequences)
    if kind == 'text':
        value = text(raw)
        if not value.strip() or any(required not in value for required in spec.get('required', [])):
            raise ValueError('missing required textual output')
        return value, {'kind': kind, 'lines': len(value.splitlines())}, value
    if kind == 'empty':
        if raw:
            raise ValueError('expected no alignments for empty query')
        return '', {'kind': kind, 'bytes': 0}, ''
    raise ValueError('unknown artifact kind')


def compare(expected_dir, actual_dir, spec):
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
    p.add_argument('--tool', choices=['minigraph'], required=True)
    p.add_argument('--dataset', required=True)
    p.add_argument('--case', required=True)
    p.add_argument('--actual-target', required=True)
    p.add_argument('--manifest', type=Path, required=True)
    p.add_argument('--report', type=Path, required=True)
    a = p.parse_args()
    plan = json.loads((Path(__file__).parent / 'cases.json').read_text())
    spec = next(t for t in plan['tools'][a.tool]['cases'] if t['id'] == a.case)
    if a.dataset not in spec.get('datasets', plan['tools'][a.tool]['datasets']):
        raise ValueError('case dataset mismatch')
    raw = a.manifest.read_bytes()
    json.loads(raw)['datasets'][a.dataset]
    result = compare(a.expected, a.actual, spec)
    result.update(schema=1, tool=a.tool, dataset=a.dataset, case=a.case, actualTarget=a.actual_target, manifestSha256=hashlib.sha256(raw).hexdigest())
    a.report.parent.mkdir(parents=True, exist_ok=True)
    a.report.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))
    raise SystemExit(0 if result['equal'] else 1)


if __name__ == '__main__':
    main()
