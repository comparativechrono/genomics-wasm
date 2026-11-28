#!/usr/bin/env python3
"""Package delly only after replaying complete native and browser evidence."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tarfile
from uuid import UUID
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TOOL = 'delly'
VERSION = '2.8.2'
REVISION = '4aac39489f2784262630fb7f18560706b4b14155'
COMMANDS = frozenset(('sr', 'lr', 'asm', 'cnv', 'filter', 'merge'))
PYSAM = '0.23.3'
IDENTITY_INPUTS = ('tools/delly/sources.lock.json', 'tools/delly/identity.patch', 'tools/delly/merge-cache.patch',
                   'tools/delly/cnv-phred.patch',
                   'tests/delly-identity.cpp', 'scripts/test-delly-identity.py')
IDENTITY_PASS = 'PASS 1002752 identities digest 13587133929221563401\n'
IDENTITY_CONTROL = 'FAIL width collision delly-read-10038 delly-read-17229 3882504997\n'
MERGE_CONTROL = 'FAIL merge cache collision 379757971\n'
CNV_CONTROL = 'FAIL CNV density QUAL 10000 GQ 10000\n'
CNV_MEANS = (0.0, 1.0, 1.0075066089630127, 1.25, 1.5, 1.9, 2.0, 2.99245548248291, 3.0, 4.1, 8.9)
CNV_SDS = (0.025, 0.02648431994020939, 0.1, 0.39, 0.4, 0.5, 1.0, 2.0)
CNV_NUMERIC_DIGEST = '18378403439987967128'
ENGINES = ('node', 'chromium', 'firefox', 'webkit')
RUNTIME = ('runtime/index.mjs', 'runtime/worker.mjs', 'runtime/execute.mjs', 'runtime/delly.mjs')
VALIDATION = ('scripts/validate-delly.mjs', 'validation/delly/compare.py', 'validation/delly/cases.json', 'requirements-dev.txt')
DATA = 'datasets/delly'
EXAMPLE = 'examples/delly'
SHA256 = re.compile(r'[0-9a-f]{64}')
WASM_HEADER = b'\0asm\1\0\0\0'


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_bytes(value) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def relative_name(name: str) -> str:
    if (not isinstance(name, str) or not name or '\\' in name
            or any(ord(char) < 32 for char in name) or PurePosixPath(name).is_absolute()
            or re.match(r'^[A-Za-z]:', name)
            or any(part in ('', '.', '..', '.git', '__pycache__') for part in name.split('/'))):
        raise RuntimeError(f'Unsafe package path: {name!r}')
    return name


def local_path(name: str) -> Path:
    path = ROOT / relative_name(name)
    if not path.resolve().is_relative_to(ROOT.resolve()):
        raise RuntimeError(f'Path escapes package root: {name}')
    return path


def required(path: Path) -> bytes:
    if path.is_symlink() or not path.resolve().is_relative_to(ROOT.resolve()) or not path.is_file():
        raise RuntimeError(f'Required regular package input is missing or unsafe: {path}')
    return path.read_bytes()


def verify(path: Path, checksum: str) -> bytes:
    if not isinstance(checksum, str) or not SHA256.fullmatch(checksum):
        raise RuntimeError(f'Invalid SHA256: {path}')
    data = required(path)
    if digest(data) != checksum:
        raise RuntimeError(f'Checksum mismatch: {path}')
    return data


def read_json(name: str):
    return json.loads(required(local_path(name)))


def tree_hashes(directory: str, *, exclude=(), source=False) -> dict[str, str]:
    base = local_path(directory)
    if base.is_symlink() or not base.is_dir():
        raise RuntimeError(f'Required directory is missing or unsafe: {directory}')
    result = {}
    for path in sorted(base.rglob('*')):
        if source and ('__pycache__' in path.parts or path.suffix in ('.pyc', '.pyo')):
            continue
        if path.is_symlink():
            raise RuntimeError(f'Symlink in package input: {path}')
        if path.is_file():
            name = relative_name(path.relative_to(base).as_posix())
            if name not in exclude:
                result[name] = digest(required(path))
    return result


def source_archives(lock: dict) -> dict[str, str]:
    records = [lock, *lock.get('sourceArchives', [])]
    for dependency in lock.get('dependencies', {}).values():
        records.extend(dependency if isinstance(dependency, list) else [dependency])
    archives = {}
    for record in records:
        name, checksum = relative_name(record['archive']), record['sha256']
        if not isinstance(checksum, str) or not SHA256.fullmatch(checksum):
            raise RuntimeError(f'Invalid source archive checksum: {name}')
        if name in archives:
            raise RuntimeError(f'Duplicate source archive: {name}')
        archives[name] = checksum
    return archives


def check_build() -> tuple[dict, dict, dict]:
    lock = read_json('tools/delly/sources.lock.json')
    raw = required(local_path('dist/delly/build-manifest.json'))
    identity = json.loads(raw)
    assets = tree_hashes('dist/delly', exclude=('build-manifest.json',))
    if (lock.get('tool') != TOOL or lock.get('version') != VERSION or lock.get('programs') != [TOOL]
            or identity.get('schema') != 1 or identity.get('tool') != TOOL
            or identity.get('version') != VERSION or identity.get('revision') != lock.get('revision')
            or lock.get('revision') != REVISION
            or identity.get('programs') != [TOOL] or identity.get('assets') != assets
            or not re.search(r'(?<![0-9.])' + re.escape(lock['emscripten']) + r'(?![0-9.])', identity.get('compiler', ''))):
        raise RuntimeError('Build identity differs from the pinned source and asset inventory')
    if (not required(local_path('dist/delly/delly.wasm')).startswith(WASM_HEADER)
            or not required(local_path('dist/delly/delly.mjs'))):
        raise RuntimeError('Missing WebAssembly program')
    expected_inputs = {'scripts/build-delly.sh', *lock.get('buildScripts', [])}
    expected_inputs.update(f'tools/delly/{name}' for name in tree_hashes('tools/delly', source=True))
    if not isinstance(identity.get('inputs'), dict) or not expected_inputs <= identity['inputs'].keys():
        raise RuntimeError('Build identity omits source recipes or patches')
    for name, checksum in identity['inputs'].items():
        verify(local_path(name), checksum)
    native = {target: {TOOL: digest(required(local_path(f'build/{target}/delly')))}
              for target in ('native', 'patched-native')}
    if identity.get('nativeFiles') != native:
        raise RuntimeError('Native reference binaries differ from the build identity')
    archives = source_archives(lock)
    if tree_hashes('dist/delly/sources') != archives:
        raise RuntimeError('Missing, changed or unpinned source archives')
    notices = lock.get('requiredNotices')
    if not isinstance(notices, list) or not notices or len(notices) != len(set(notices)):
        raise RuntimeError('Source lock omits complete licence notices')
    for name in notices:
        name = relative_name(name)
        source = lock.get('noticeSources', {}).get(name)
        if source:
            archive_name = relative_name(source['archive'])
            if archive_name not in archives:
                raise RuntimeError(f'Notice uses an unpinned source archive: {name}')
            archive_path = local_path('dist/delly/sources/' + archive_name)
            member_name = relative_name(source['path'])
            with tarfile.open(fileobj=io.BytesIO(required(archive_path)), mode='r:*') as archive:
                matches = [entry for entry in archive.getmembers() if entry.isfile() and entry.name == member_name]
                if len(matches) != 1:
                    raise RuntimeError(f'Pinned source archive has missing or ambiguous notice: {name}')
                original = archive.extractfile(matches[0]).read()
        else:
            original = required(local_path(f'tools/delly/{name}'))
        if original != required(local_path(f'dist/delly/notices/{name}')):
            raise RuntimeError(f'Distributed licence notice differs: {name}')
    return lock, identity, {'assets': assets, 'buildManifest': digest(raw), 'nativeFiles': native, 'inputs': identity['inputs']}


def checked_datasets() -> tuple[dict, str]:
    raw = required(local_path(f'{DATA}/manifest.json'))
    manifest = json.loads(raw)
    plan = read_json('validation/delly/cases.json')
    if (manifest.get('schema') != 1 or not plan.get('datasets')
            or set(manifest.get('datasets', {})) != set(plan['datasets']) or not manifest.get('files')):
        raise RuntimeError('Dataset manifest does not identify the complete case plan')
    actual = tree_hashes(DATA, exclude=('manifest.json',), source=True)
    if actual != {name: info['sha256'] for name, info in manifest['files'].items()}:
        raise RuntimeError('Dataset manifest differs from the complete bundled file inventory')
    for name, info in manifest['files'].items():
        data = verify(local_path(f'{DATA}/{relative_name(name)}'), info['sha256'])
        if type(info.get('bytes')) is not int or len(data) != info['bytes']:
            raise RuntimeError(f'Dataset byte count differs: {name}')
    regeneration = manifest.get('regeneration', {}).get('files', {})
    if 'scripts/generate-delly-fixtures.py' not in regeneration:
        raise RuntimeError('Dataset manifest omits the generation recipe')
    for name, info in regeneration.items():
        data = verify(local_path(name), info['sha256'] if isinstance(info, dict) else info)
        if isinstance(info, dict) and info.get('bytes') != len(data):
            raise RuntimeError(f'Generation recipe byte count differs: {name}')
    for dataset in plan['datasets']:
        for name in plan['tools'][TOOL]['fixtureInputs']:
            if f'{relative_name(dataset)}/{relative_name(name)}' not in manifest['files']:
                raise RuntimeError(f'Planned input is absent from dataset manifest: {dataset}/{name}')
    return manifest, digest(raw)


def planned_cases() -> dict:
    plan = read_json('validation/delly/cases.json')
    if plan.get('schema') != 1 or set(plan.get('tools', {})) != {TOOL}:
        raise RuntimeError('Unknown delly case-plan schema')
    result = {}
    for dataset in plan['datasets']:
        for spec in plan['tools'][TOOL]['cases']:
            if dataset not in spec.get('datasets', plan['datasets']):
                continue
            case_id = relative_name(f'{TOOL}-{dataset}-{spec["id"]}')
            if case_id in result or spec.get('runner') != TOOL or spec.get('program', TOOL) != TOOL:
                raise RuntimeError('Duplicate case or unsupported runner/program')
            if (not isinstance(spec.get('args'), list) or any(not isinstance(arg, str) for arg in spec['args'])
                    or spec.get('kind') not in ('success', 'repeat', 'failure', 'restriction')):
                raise RuntimeError(f'{case_id}: invalid case command or kind')
            targets = spec.get('executions', [])
            comparisons = spec.get('comparisons', [])
            if len(targets) != len(set(targets)) or len(comparisons) != len(set(comparisons)):
                raise RuntimeError(f'{case_id}: duplicate validation target')
            if spec['kind'] == 'repeat' and targets == ['wasm'] and comparisons == ['wasm']:
                if not spec.get('baseline'):
                    raise RuntimeError(f'{case_id}: repeat omits unchanged native baseline')
            elif spec['kind'] == 'restriction':
                if set(targets) != {'patched-native', 'wasm'} or comparisons or type(spec.get('expectedExitCode')) is not int or not spec.get('diagnosticRegex'):
                    raise RuntimeError(f'{case_id}: restriction must verify both patched implementations')
            elif (set(targets) != {'native', 'patched-native', 'wasm'}
                  or set(comparisons) != (set() if spec['kind'] in ('failure', 'restriction')
                                          else {'native-contract', 'patched-native', 'wasm'})):
                raise RuntimeError(f'{case_id}: required native and WebAssembly comparisons are missing')
            outputs = spec.get('outputs', [])
            if len(outputs) != len(set(outputs)):
                raise RuntimeError(f'{case_id}: duplicate output')
            for name in outputs:
                relative_name(name)
            for artifact in spec.get('artifacts', []):
                if relative_name(artifact['path']) not in outputs:
                    raise RuntimeError(f'{case_id}: compared artifact is not an executed output')
            result[case_id] = {**spec, '_dataset': dataset}
    if not result or not any(spec['kind'] == 'success' and spec.get('artifacts') for spec in result.values()):
        raise RuntimeError('Case plan omits biological output validation')
    covered = {spec['args'][0] for spec in result.values()
               if spec['kind'] == 'success' and spec.get('artifacts') and spec['args']}
    if not COMMANDS <= covered:
        raise RuntimeError('Case plan omits scientific validation of one or more Delly commands')
    return result


def checked_example(manifest: dict) -> None:
    config = read_json(f'{EXAMPLE}/config.json')
    prefix = '../../datasets/delly/'
    datasets = config.get('datasets', {})
    if not isinstance(datasets, dict) or not datasets:
        raise RuntimeError('Browser example must use a bundled local dataset')
    for dataset in datasets.values():
        path = dataset.get('path', '')
        if not path.startswith(prefix) or not path.endswith('/'):
            raise RuntimeError('Browser example must use a bundled local dataset')
        subdir = relative_name(path[len(prefix):-1])
        files = dataset.get('files', [])
        if not files or len(files) != len(set(files)):
            raise RuntimeError('Browser example omits its fixture inputs')
        for name in files:
            if f'{subdir}/{relative_name(name)}' not in manifest['files']:
                raise RuntimeError(f'Browser example input is not bundled: {name}')
    if not config.get('commands'):
        raise RuntimeError('Browser example omits its commands')


def comparator():
    spec = importlib.util.spec_from_file_location('delly_release_comparator', local_path('validation/delly/compare.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_reports(paths: list[Path], build: dict, manifest: dict, manifest_sha: str) -> dict:
    try:
        import pysam
    except ImportError as error:
        raise RuntimeError('Scientific replay requires python3 -m pip install -r requirements-dev.txt') from error
    if pysam.__version__ != PYSAM or f'pysam=={PYSAM}' not in required(local_path('requirements-dev.txt')).decode().splitlines():
        raise RuntimeError('Scientific replay requires the pinned pysam version')
    plan = planned_cases()
    runtime = {name: digest(required(local_path(name))) for name in RUNTIME}
    validation = {name: digest(required(local_path(name))) for name in VALIDATION}
    datasets = {name: {'manifestSha256': manifest_sha,
                      'files': {path: info['sha256'] for path, info in manifest['files'].items() if path.startswith(name + '/')},
                      'observations': info['observations']} for name, info in manifest['datasets'].items()}
    checked, run_ids, biology = {}, set(), {}
    compare = comparator().compare
    for path in paths:
        path = path.resolve()
        raw = required(path)
        report = json.loads(raw)
        engine, run_id = report.get('engine'), report.get('runId')
        if engine not in ENGINES or engine in checked:
            raise RuntimeError('Unknown or duplicate validation engine')
        if not isinstance(run_id, str) or str(UUID(run_id)) != run_id or run_id in run_ids or report.get('reportDirectory') != run_id:
            raise RuntimeError('Missing or reused independent validation run identity')
        run_ids.add(run_id)
        if (report.get('schema') != 1 or report.get('tool') != TOOL or report.get('status') != 'passed'
                or not report.get('node') or not re.fullmatch(r'Python 3\.\d+\.\d+', report.get('python', ''))
                or report.get('pysam') != PYSAM
                or (engine != 'node' and (not report.get('browserVersion') or report.get('crossOriginIsolated') is not False))
                or report.get('browserErrors') != [] or report.get('externalRequests') != []
                or report.get('builds') != {TOOL: build} or report.get('runtime') != runtime
                or report.get('validation') != validation or report.get('manifestSha256') != manifest_sha
                or report.get('datasets') != datasets or report.get('expectedCases') != list(plan)):
            raise RuntimeError(f'{engine}: stale, incomplete or failed validation identity')
        records = report.get('cases', [])
        if [record.get('id') for record in records] != list(plan):
            raise RuntimeError(f'{engine}: report omits the complete ordered case plan')
        by_id = {record['id']: record for record in records}
        evidence = path.parent / run_id
        evidence_hashes = tree_hashes(evidence.relative_to(ROOT).as_posix())
        for case_id, spec in plan.items():
            record, directory = by_id[case_id], evidence / case_id
            for key, value in {'status': 'passed', 'tool': TOOL, 'dataset': spec['_dataset'], 'case': spec['id'],
                               'kind': spec['kind'], 'runner': TOOL, 'program': TOOL, 'args': spec['args']}.items():
                if record.get(key) != value:
                    raise RuntimeError(f'{case_id}: command differs from the case plan')
            executions = record.get('executions', {})
            if set(executions) != set(spec['executions']):
                raise RuntimeError(f'{case_id}: missing execution target')
            failure = spec['kind'] in ('failure', 'restriction')
            codes = []
            for target, execution in executions.items():
                current = directory / target
                if json.loads(required(current / 'command-result.json')) != execution:
                    raise RuntimeError(f'{case_id}/{target}: summary differs from raw command evidence')
                code = execution.get('exitCode')
                canonical = code & 255 if type(code) is int and code < 0 else code
                if (type(code) is not int or execution.get('canonicalExitCode') != canonical
                        or 'signal' not in execution or execution['signal'] is not None or (canonical == 0) == failure
                        or ('expectedExitCode' in spec and canonical != spec['expectedExitCode'])):
                    raise RuntimeError(f'{case_id}/{target}: unexpected exit or signal')
                codes.append(canonical)
                command = {'program': f'build/{target}/delly', 'args': spec['args']}
                if (target != 'wasm' and execution.get('command') != command) or (target == 'wasm' and 'command' in execution):
                    raise RuntimeError(f'{case_id}/{target}: incorrect native command identity')
                inputs = {name: required(local_path(f'{DATA}/{spec["_dataset"]}/{name}'))
                          for name in read_json('validation/delly/cases.json')['tools'][TOOL]['fixtureInputs']}
                dependencies = []
                for source in spec.get('inputsFrom', []):
                    origin_target = source.get('target', target)
                    origin_id = f'{TOOL}-{spec["_dataset"]}-{source["case"]}'
                    origin = by_id[origin_id]['executions'][origin_target]
                    name, mounted = relative_name(source['path']), relative_name(source['as'])
                    data = verify(evidence / origin_id / origin_target / name, origin['files'][name])
                    info = {**source, 'sourceTarget': origin_target, 'sourceSha256': digest(data), 'sourceBytes': len(data)}
                    if source.get('transform'):
                        if source['transform'] != 'remove-final-newline' or not data.endswith(b'\n'):
                            raise RuntimeError(f'{case_id}: unsupported derived-input transformation')
                        data = data[:-1]
                        info['removedFinalByte'] = 10
                    info.update(sha256=digest(data), bytes=len(data))
                    dependencies.append(info)
                    if required(current / 'inputs' / mounted) != data:
                        raise RuntimeError(f'{case_id}: derived input differs from the producing command')
                    inputs[mounted] = data
                for name, value in spec.get('extraFiles', {}).items():
                    inputs[relative_name(name)] = value.encode()
                for name in spec.get('omitInputs', []):
                    inputs.pop(relative_name(name), None)
                if execution.get('inputsFrom') != dependencies or execution.get('inputs') != {name: digest(data) for name, data in inputs.items()}:
                    raise RuntimeError(f'{case_id}: input bytes differ from fixtures or derived outputs')
                stdin = None
                if spec.get('stdinFile'):
                    data = inputs[relative_name(spec['stdinFile'])]
                    stdin = {'sha256': digest(data), 'bytes': len(data), 'transport': 'stdin-bytes'}
                if 'stdin' not in execution or execution['stdin'] != stdin:
                    raise RuntimeError(f'{case_id}: standard input differs from the planned bytes')
                streams = {stream: verify(current / f'{stream}.txt', execution.get(stream)) for stream in ('stdout', 'stderr')}
                files, lengths, missing = execution.get('files', {}), execution.get('fileBytes', {}), execution.get('missingOutputs')
                if (not isinstance(missing, list) or len(missing) != len(set(missing)) or set(files) != set(lengths)
                        or set(files) & set(missing) or set(files) | set(missing) != set(spec['outputs'])
                        or (not failure and missing)):
                    raise RuntimeError(f'{case_id}: output inventory differs from the command')
                for name, checksum in files.items():
                    data = verify(current / relative_name(name), checksum)
                    if type(lengths[name]) is not int or lengths[name] != len(data):
                        raise RuntimeError(f'{case_id}: output byte count differs')
                    for stream in streams:
                        if spec.get(stream + 'File') == name and streams[stream] != data:
                            raise RuntimeError(f'{case_id}: redirected stream differs from captured bytes')
                if failure and (not spec.get('diagnosticRegex') or execution.get('diagnosticMatched') is not True
                                or not re.search(spec['diagnosticRegex'], (streams['stdout'] + streams['stderr']).decode(errors='replace'), re.I)):
                    raise RuntimeError(f'{case_id}: missing required failure diagnostic')
            if failure and len(set(codes)) != 1:
                raise RuntimeError(f'{case_id}: native and WebAssembly failure exits differ')
            comparisons = record.get('comparisons', {})
            if set(comparisons) != set(spec['comparisons']):
                raise RuntimeError(f'{case_id}: required scientific comparisons are missing')
            baseline_id = f'{TOOL}-{spec["_dataset"]}-{spec["baseline"]}' if spec['kind'] == 'repeat' else case_id
            for label, comparison in comparisons.items():
                target = 'native' if label == 'native-contract' else label
                observed = compare(evidence / baseline_id / 'native', directory / target, spec)
                observed.update(schema=1, tool=TOOL, dataset=spec['_dataset'], case=spec['id'], actualTarget=target, manifestSha256=manifest_sha)
                if observed.get('equal') is not True or observed != comparison:
                    raise RuntimeError(f'{case_id}/{label}: recorded comparison differs from output bytes or fixture truth')
                if biology.setdefault(case_id, observed['biologicalDigest']) != observed['biologicalDigest']:
                    raise RuntimeError(f'{case_id}: biological results differ across engines')
            baseline = spec.get('effect') or spec.get('equivalentTo')
            if baseline:
                before = by_id[f'{TOOL}-{spec["_dataset"]}-{baseline}']['comparisons']['native-contract']['biologicalDigest']
                after, changed = comparisons['native-contract']['biologicalDigest'], bool(spec.get('effect'))
                if (record.get('optionEffect') != {'baseline': baseline, 'before': before, 'after': after,
                                                 'changed': changed, 'expected': 'changed' if changed else 'equivalent'}
                        or (before != after) != changed):
                    raise RuntimeError(f'{case_id}: required option effect differs')
        checked[engine] = (raw, report, evidence, evidence_hashes)
    if set(checked) != set(ENGINES):
        raise RuntimeError('Independent passing Node, Chromium, Firefox and WebKit reports are required')
    return checked


def readme() -> str:
    return '''# Delly 2.8.2 for WebAssembly

This standalone bundle contains Delly 2.8.2, its JavaScript worker API, an interactive
browser example, pinned source archives, patches, licences, build recipes, small
synthetic fixtures, validation code and captured native/browser comparison evidence.

## Run the browser example

From this directory run `python3 -m http.server 8000 --bind 127.0.0.1` and open
<http://127.0.0.1:8000/examples/delly/>. Load the example or local files, call
structural variants and download the resulting variant files. Computation runs
in a fresh worker. HTTP(S) is required; cross-origin isolation is not required.
Keep the runtime, dist, examples and datasets directories together.

See `runtime/DELLY.md` for the JavaScript API, `tools/delly/README.md` for
supported options and rebuilding, and `validation/delly/README.md` for the
tested scientific scope. Inputs, working data and outputs occupy browser memory;
these regional fixtures do not establish whole-genome capacity or throughput.

## Check the package

```sh
sha256sum -c SHA256SUMS
python3 -m pip install -r requirements-dev.txt
npm ci
npm test
node scripts/test-delly-package.mjs
npx playwright install --with-deps chromium firefox webkit
BROWSER=chromium node scripts/test-delly-demo.mjs
BROWSER=firefox node scripts/test-delly-demo.mjs
BROWSER=webkit node scripts/test-delly-demo.mjs
```

The package gate verifies pinned sources, compiled assets, native references,
runtime and fixture hashes, complete command and exit evidence, and independently
replays scientific comparisons over captured raw outputs for all four engines.
It also requires read-identity, merge-cache and CNV-quality regressions against
original native64, patched native64 and wasm32, including original wasm32 failure
controls and an 880-case exact QUAL/GQ matrix. The source,
compiled regression programs and raw evidence are included under
`validation-reports/identity/`. Full Delly native executables are not distributed:
rebuild them before running `scripts/validate-delly.mjs`.
The standalone package smoke test needs Node, Python 3, the pinned pysam dependency
and the included WASM assets. It compares fresh WASM results with bundled native
evidence and checks the independent fixture truth. It works without a build directory.
ZIP entry order, timestamps and permissions are fixed: packaging identical recorded
inputs produces byte-identical archives. Independent rebuilds and validation runs
can differ because compiler outputs, run identities and retained temporary command
paths are evidence of those particular runs.

`LICENSE` covers project infrastructure. Upstream Delly and dependency
notices remain under `tools/delly/` and `dist/delly/notices/`. Preserve
these notices, accompanying source archives and recipes when redistributing.
'''


def check_numeric_matrix(value: dict) -> None:
    grid = [[mean, sd, refcn] for mean in CNV_MEANS for sd in CNV_SDS for refcn in range(10)]
    cases = value.get('cases', [])
    if (set(value) != {'schema', 'count', 'qualityDigest', 'cases'} or value.get('schema') != 1
            or value.get('count') != len(grid) or len(cases) != len(grid)):
        raise RuntimeError('CNV regression does not cover the complete numeric matrix')
    accumulator = 14695981039346656037
    for row, coordinates in zip(cases, grid):
        if (not isinstance(row, list) or len(row) != 5 or row[:3] != coordinates
                or any(type(number) not in (int, float) for number in row[:2]) or type(row[2]) is not int
                or any(type(number) is not int or not -(1 << 31) <= number < 1 << 31 for number in row[3:])):
            raise RuntimeError('CNV regression numeric matrix has unexpected coordinates or qualities')
        for number in row[3:]:
            for byte in (number & ((1 << 64) - 1)).to_bytes(8, 'little'):
                accumulator = ((accumulator ^ byte) * 1099511628211) & ((1 << 64) - 1)
        if coordinates == [1.0, 0.025, 2] and row[3:] != [10012, 10012]:
            raise RuntimeError('CNV regression failed the independent narrow-density quality case')
    if str(accumulator) != value.get('qualityDigest') or str(accumulator) != CNV_NUMERIC_DIGEST:
        raise RuntimeError('CNV regression numeric matrix differs from pinned original native qualities')


def check_identity(path: Path, lock: dict, build: dict) -> tuple:
    if path is None:
        raise RuntimeError('The original/native/wasm read-identity regression report is required')
    raw = required(path.resolve())
    report = json.loads(raw)
    run_id = report.get('runId')
    if (not isinstance(run_id, str) or str(UUID(run_id)) != run_id
            or report.get('reportDirectory') != run_id):
        raise RuntimeError('Missing read-identity regression run identity')
    expected_inputs = {name: digest(required(local_path(name))) for name in IDENTITY_INPUTS}
    if (report.get('schema') != 1 or report.get('tool') != TOOL or report.get('version') != VERSION
            or report.get('revision') != REVISION or report.get('status') != 'passed'
            or report.get('inputs') != expected_inputs
            or report.get('buildManifestSha256') != build['buildManifest']
            or report.get('sourceArchiveSha256') != lock['sha256']
            or report.get('boostArchiveSha256') != lock['dependencies']['boost']['sha256']
            or not re.search(r'(?<![0-9.])' + re.escape(lock['emscripten']) + r'(?![0-9.])', report.get('compiler', ''))):
        raise RuntimeError('Stale, incomplete or failed read-identity regression identity')
    executions = report.get('executions', {})
    names = ('native-original', 'native-patched', 'wasm-patched', 'wasm-original-control', 'wasm-merge-original-control',
             'wasm-cnv-original-control')
    if set(executions) != set(names):
        raise RuntimeError('Read-identity regression omits native or WASM controls')
    evidence = path.resolve().parent / run_id
    inventory = tree_hashes(evidence.relative_to(ROOT).as_posix())
    numeric_baseline = None
    for name in names:
        execution = executions[name]
        directory = evidence / name
        controls = {'wasm-original-control': IDENTITY_CONTROL, 'wasm-merge-original-control': MERGE_CONTROL,
                    'wasm-cnv-original-control': CNV_CONTROL}
        control = name in controls
        expected_output = controls.get(name, IDENTITY_PASS)
        if (type(execution.get('exitCode')) is not int or execution['exitCode'] != (1 if control else 0)
                or execution.get('expectedFailure') is not control or execution.get('stderr') != ''
                or execution.get('stdout') != expected_output
                or json.loads(required(directory / 'command-result.json')) != {
                    key: value for key, value in execution.items() if key not in ('artifacts', 'artifactBytes')}):
            raise RuntimeError(f'{name}: read-identity output differs from the independent collision regression')
        artifacts, sizes = execution.get('artifacts', {}), execution.get('artifactBytes', {})
        executable = 'identity.cjs' if name.startswith('wasm-') else 'identity'
        required_artifacts = {executable, 'compile-command.json', 'stdout.txt', 'stderr.txt',
                              'command-result.json', 'identity-functions.h', 'merge-cache-key.h', 'cnv-functions.h',
                              'compile-stdout.txt', 'compile-stderr.txt'}
        if 'patched' in name:
            required_artifacts.add('read_identity.h')
        if not control:
            required_artifacts.add('numeric-results.json')
        if not required_artifacts <= artifacts.keys() or artifacts.keys() != sizes.keys():
            raise RuntimeError(f'{name}: read-identity regression omits raw compiler or execution evidence')
        if set(tree_hashes(directory.relative_to(ROOT).as_posix())) != set(artifacts):
            raise RuntimeError(f'{name}: read-identity raw artifact inventory differs')
        for filename, checksum in artifacts.items():
            data = verify(directory / relative_name(filename), checksum)
            if type(sizes[filename]) is not int or len(data) != sizes[filename]:
                raise RuntimeError(f'{name}: read-identity artifact byte count differs')
            if filename in ('stdout.txt', 'stderr.txt') and data != execution[filename[:-4]].encode():
                raise RuntimeError(f'{name}: read-identity raw stream differs from its summary')
        if not control:
            numeric = json.loads(required(directory / 'numeric-results.json'))
            check_numeric_matrix(numeric)
            if numeric_baseline is not None and numeric != numeric_baseline:
                raise RuntimeError('CNV regression numeric matrix differs between native and WASM')
            numeric_baseline = numeric
    return raw, report, evidence, inventory


def collect(reports: list[Path], identity_report: Path | None = None) -> dict[str, tuple[bytes, int]]:
    lock, identity, build = check_build()
    manifest, manifest_sha = checked_datasets()
    checked_example(manifest)
    checked = check_reports(reports, build, manifest, manifest_sha)
    identity_raw, identity_report, identity_evidence, identity_hashes = check_identity(identity_report, lock, build)
    if identity_report['runId'] in {value[1]['runId'] for value in checked.values()}:
        raise RuntimeError('Read-identity regression reuses another validation run identity')
    entries, sources = {}, {}
    first_report = next(iter(checked.values()))[1]
    anchors = {**identity['inputs'], **first_report['runtime'], **first_report['validation'],
               f'{DATA}/manifest.json': manifest_sha,
               'dist/delly/build-manifest.json': build['buildManifest']}
    anchors.update({f'dist/delly/{name}': checksum for name, checksum in build['assets'].items()})
    anchors.update({f'{DATA}/{name}': info['sha256'] for name, info in manifest['files'].items()})
    anchors.update({name: info['sha256'] if isinstance(info, dict) else info
                    for name, info in manifest['regeneration']['files'].items()})
    anchors.update(identity_report['inputs'])

    def put(name: str, data: bytes, mode=0o644, *, source=True):
        relative_name(name)
        if name in entries and entries[name][0] != data:
            raise RuntimeError(f'Conflicting package entry: {name}')
        entries[name] = (data, mode)
        if source:
            sources[name] = digest(data)

    def add(name: str, *, source=True):
        path = local_path(name)
        data = verify(path, anchors[name]) if name in anchors else required(path)
        put(name, data, 0o755 if path.stat().st_mode & 0o111 else 0o644, source=source)

    def tree(directory: str, *, source=True):
        for name in tree_hashes(directory, source=source):
            add(f'{directory}/{name}', source=source)

    for name in ('LICENSE', *RUNTIME, 'runtime/DELLY.md', 'runtime/README.md', *VALIDATION, 'scripts/setup-emsdk.sh',
                 'scripts/package-delly.py', 'scripts/test-delly-package.mjs', 'scripts/test-delly-demo.mjs',
                 'scripts/generate-delly-fixtures.py', 'tests/runtime.test.mjs', 'tests/delly.test.mjs',
                 'scripts/test-delly-identity.py', 'tests/delly-identity.cpp',
                 'tests/fixtures/mock-tool.mjs'):
        add(name)
    tests = sorted((ROOT / 'tests').glob('test_delly_*.py'))
    if not tests:
        raise RuntimeError('Missing standalone comparator/package tests')
    for path in tests:
        add(path.relative_to(ROOT).as_posix())
    for directory in ('tools/delly', 'validation/delly', DATA, EXAMPLE):
        tree(directory)
    for name in identity['inputs']:
        add(name)
    tree('dist/delly', source=False)
    sources.update({f'dist/delly/sources/{name}': checksum for name, checksum in source_archives(lock).items()})
    playwright = read_json('package.json')['devDependencies']['playwright']
    if not re.fullmatch(r'\d+\.\d+\.\d+', playwright):
        raise RuntimeError('Playwright must use an exact pinned version')
    package = {'name': 'delly-wasm', 'version': '2.8.2', 'private': True, 'type': 'module',
               'scripts': {'test': 'python3 -m unittest discover -s tests -p "test_delly_*.py" && node --test tests/runtime.test.mjs tests/delly.test.mjs',
                           'validate': 'node scripts/validate-delly.mjs --engine node'},
               'devDependencies': {'playwright': playwright}, 'engines': {'node': '>=20'}}
    npm_lock = read_json('package-lock.json')
    if npm_lock['packages']['']['devDependencies'] != package['devDependencies']:
        raise RuntimeError('NPM lock differs from the pinned browser dependency')
    npm_lock.update(name=package['name'], version=package['version'])
    npm_lock['packages'][''].update(name=package['name'], version=package['version'])
    put('package.json', json_bytes(package))
    put('package-lock.json', json_bytes(npm_lock))
    report_hashes = {}
    for engine, (raw, report, evidence, evidence_hashes) in checked.items():
        put(f'validation-reports/{engine}/summary-delly-all.json', raw, source=False)
        report_hashes[engine] = digest(raw)
        if set(tree_hashes(evidence.relative_to(ROOT).as_posix())) != set(evidence_hashes):
            raise RuntimeError(f'{engine}: raw evidence inventory changed during collection')
        for name, checksum in evidence_hashes.items():
            put(f'validation-reports/{engine}/{report["runId"]}/{name}', verify(evidence / name, checksum), source=False)
    put('validation-reports/identity/summary.json', identity_raw, source=False)
    if set(tree_hashes(identity_evidence.relative_to(ROOT).as_posix())) != set(identity_hashes):
        raise RuntimeError('Read-identity evidence inventory changed during collection')
    for name, checksum in identity_hashes.items():
        put(f'validation-reports/identity/{identity_report["runId"]}/{name}',
            verify(identity_evidence / name, checksum),
            0o755 if (identity_evidence / name).stat().st_mode & 0o111 else 0o644, source=False)
    put('source-manifest.json', json_bytes({'schemaVersion': 1, 'tool': TOOL, 'upstreamVersion': VERSION,
        'files': dict(sorted(sources.items())), 'notes': 'Pinned sources, notices, patches, build recipes, runtime and synthetic fixtures.'}), source=False)
    put('release.json', json_bytes({'schemaVersion': 1, 'tool': TOOL, 'upstreamVersion': VERSION,
        'builds': {TOOL: build}, 'datasetManifestSha256': manifest_sha,
        'validationStatus': 'passed for the recorded test scope', 'testedEngines': list(ENGINES),
        'reports': report_hashes, 'identityRegressionReportSha256': digest(identity_raw),
        'requiresCrossOriginIsolation': False}), source=False)
    put('README.md', readme().encode(), source=False)
    put('SHA256SUMS', ''.join(f'{digest(data)}  {name}\n' for name, (data, _) in sorted(entries.items())).encode(), source=False)
    return entries


def write_package(output: Path, reports: list[Path], *, identity_report=None, prepared=None) -> Path:
    entries = prepared if prepared is not None else collect(reports, identity_report)
    stem = f'delly-{VERSION}-wasm'
    output.mkdir(parents=True, exist_ok=True)
    destination = output / f'{stem}.zip'
    temporary = destination.with_suffix('.zip.tmp')
    try:
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name, (data, mode) in sorted(entries.items()):
                info = zipfile.ZipInfo(f'{stem}/{relative_name(name)}', date_time=(1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | mode) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        with zipfile.ZipFile(temporary) as archive:
            if archive.testzip():
                raise RuntimeError('Package ZIP failed its CRC check')
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    destination.with_suffix('.zip.sha256').write_text(f'{digest(destination.read_bytes())}  {destination.name}\n')
    print(f'{destination}: {len(entries)} files, {destination.stat().st_size} bytes')
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'releases')
    parser.add_argument('--validation-report', action='append', type=Path, required=True)
    parser.add_argument('--identity-report', type=Path, required=True)
    args = parser.parse_args()
    write_package(args.output.resolve(), args.validation_report, identity_report=args.identity_report)


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, KeyError, OSError, TypeError, zipfile.BadZipFile) as error:
        print(f'Packaging failed: {error}', file=sys.stderr)
        raise SystemExit(1)
