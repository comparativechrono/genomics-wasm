"""Adversarial gate tests; synthetic fixtures here are never release evidence."""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4
import zipfile

SPEC = importlib.util.spec_from_file_location('delly_packager', Path(__file__).resolve().parents[1] / 'scripts/package-delly.py')
packager = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(packager)

COMPARATOR = '''import hashlib
def compare(expected, actual, spec):
    left = (expected / 'out.vcf').read_bytes()
    right = (actual / 'out.vcf').read_bytes()
    return {'equal': left == right == b'LABELLED SCIENTIFIC FIXTURE\\n',
            'biologicalDigest': hashlib.sha256(right).hexdigest(),
            'expectedFiles': {'out.vcf': hashlib.sha256(left).hexdigest()},
            'actualFiles': {'out.vcf': hashlib.sha256(right).hexdigest()}}
'''


class PackageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        patched = patch.object(packager, 'ROOT', self.root)
        patched.start()
        self.addCleanup(patched.stop)
        # These tests isolate the package protocol using labelled synthetic evidence.
        # Actual scientific parser tests use the installed, pinned pysam package.
        mocked_parser = patch.dict(sys.modules, {'pysam': SimpleNamespace(__version__=packager.PYSAM)})
        mocked_parser.start()
        self.addCleanup(mocked_parser.stop)
        self.numeric_matrix = {'schema': 1, 'count': 880,
            'cases': [[mean, sd, refcn, 10012, 10012] for mean in packager.CNV_MEANS for sd in packager.CNV_SDS for refcn in range(10)]}
        accumulator = 14695981039346656037
        for row in self.numeric_matrix['cases']:
            for number in row[3:]:
                for byte in number.to_bytes(8, 'little'):
                    accumulator = ((accumulator ^ byte) * 1099511628211) & ((1 << 64) - 1)
        self.numeric_matrix['qualityDigest'] = str(accumulator)
        # A labelled synthetic protocol fixture, never a scientific golden/report.
        numeric_digest = patch.object(packager, 'CNV_NUMERIC_DIGEST', str(accumulator))
        numeric_digest.start()
        self.addCleanup(numeric_digest.stop)
        sources = ('LICENSE', *packager.RUNTIME, *packager.VALIDATION, 'runtime/DELLY.md', 'runtime/README.md',
                   'scripts/setup-emsdk.sh', 'scripts/package-delly.py', 'scripts/test-delly-package.mjs',
                   'scripts/test-delly-demo.mjs', 'scripts/generate-delly-fixtures.py',
                   'scripts/test-delly-identity.py', 'tests/delly-identity.cpp',
                   'tests/runtime.test.mjs', 'tests/delly.test.mjs', 'tests/test_delly_compare.py',
                   'tests/test_delly_package.py', 'tests/fixtures/mock-tool.mjs', 'examples/delly/index.html',
                   'datasets/delly/README.md')
        for name in sources:
            self.write(name, f'LABELLED SOURCE FIXTURE {name}\n'.encode())
        self.write('validation/delly/compare.py', COMPARATOR.encode())
        self.write('requirements-dev.txt', b'pysam==0.23.3\n')
        self.write('datasets/delly/delly/input.fa', b'>LABELLED\nACGT\n')
        self.plan = {'schema': 1, 'datasets': ['delly'], 'tools': {'delly': {
            'datasets': ['delly'], 'fixtureInputs': ['input.fa'], 'runtime': list(packager.RUNTIME), 'cases': [{
                'id': 'sr', 'kind': 'success', 'runner': 'delly', 'program': 'delly',
                'args': ['sr', 'input.fa'], 'outputs': ['out.vcf'], 'stdoutFile': 'out.vcf',
                'executions': ['native', 'patched-native', 'wasm'],
                'comparisons': ['native-contract', 'patched-native', 'wasm'],
                'artifacts': [{'path': 'out.vcf', 'kind': 'vcf'}]}]}}}
        prototype = self.plan['tools']['delly']['cases'][0]
        self.plan['tools']['delly']['cases'] = [{**copy.deepcopy(prototype), 'id': command, 'args': [command, 'input.fa']} for command in sorted(packager.COMMANDS)]
        self.write_json('validation/delly/cases.json', self.plan)
        self.write_json('examples/delly/config.json', {
            'datasets': {'example': {'path': '../../datasets/delly/delly/', 'files': ['input.fa']}},
            'commands': {'sr': {'args': ['sr', 'input.fa'], 'outputs': ['out.vcf']}}})
        self.write_json('package.json', {'devDependencies': {'playwright': '1.64.0'}})
        self.write_json('package-lock.json', {'name': 'original', 'version': '0.1.0', 'lockfileVersion': 3,
            'packages': {'': {'name': 'original', 'version': '0.1.0', 'devDependencies': {'playwright': '1.64.0'}}}})
        self.lock = {'tool': 'delly', 'version': '2.8.2', 'revision': packager.REVISION, 'emscripten': '3.1.64',
                     'programs': ['delly'], 'archive': 'delly.tar.gz',
                     'sha256': packager.digest(b'LABELLED UPSTREAM ARCHIVE'), 'requiredNotices': ['LICENSE.txt'],
                     'dependencies': {'boost': {'archive': 'boost.tar.gz', 'sha256': packager.digest(b'LABELLED BOOST ARCHIVE')}}}
        self.write_json('tools/delly/sources.lock.json', self.lock)
        self.write('tools/delly/LICENSE.txt', b'LABELLED LICENCE')
        self.write('tools/delly/browser.patch', b'LABELLED PATCH')
        self.write('tools/delly/identity.patch', b'LABELLED IDENTITY PATCH')
        self.write('tools/delly/merge-cache.patch', b'LABELLED MERGE CACHE PATCH')
        self.write('tools/delly/cnv-phred.patch', b'LABELLED CNV PHRED PATCH')
        self.write('scripts/build-delly.sh', b'#!/bin/sh\n# LABELLED RECIPE\n').chmod(0o755)
        self.write('dist/delly/notices/LICENSE.txt', b'LABELLED LICENCE')
        self.write('dist/delly/sources/delly.tar.gz', b'LABELLED UPSTREAM ARCHIVE')
        self.write('dist/delly/sources/boost.tar.gz', b'LABELLED BOOST ARCHIVE')
        self.write('dist/delly/delly.mjs', b'// LABELLED JS FIXTURE\n')
        self.write('dist/delly/delly.wasm', packager.WASM_HEADER)
        for target in ('native', 'patched-native'):
            self.write(f'build/{target}/delly', f'LABELLED {target} FIXTURE'.encode())
        self.finish_build()
        self.manifest = {'schema': 1, 'datasets': {'delly': {'observations': {'synthetic': True}}},
                         'files': {}, 'regeneration': {'files': self.hashes(['scripts/generate-delly-fixtures.py'])}}
        for name in ('README.md', 'delly/input.fa'):
            data = (self.root / 'datasets/delly' / name).read_bytes()
            self.manifest['files'][name] = {'sha256': packager.digest(data), 'bytes': len(data)}
        self.write_json('datasets/delly/manifest.json', self.manifest)
        self.build = packager.check_build()[2]
        self.reports = []
        for engine in packager.ENGINES:
            run_id = str(uuid4())
            records = []
            for spec in self.plan['tools']['delly']['cases']:
                case_id = 'delly-delly-' + spec['id']
                output, empty = b'LABELLED SCIENTIFIC FIXTURE\n', packager.digest(b'')
                executions = {}
                for target in spec['executions']:
                    execution = {'inputs': {'input.fa': self.manifest['files']['delly/input.fa']['sha256']},
                                 'inputsFrom': [], 'stdin': None, 'exitCode': 0, 'canonicalExitCode': 0,
                                 'signal': None, 'missingOutputs': [], 'stdout': packager.digest(output), 'stderr': empty,
                                 'files': {'out.vcf': packager.digest(output)}, 'fileBytes': {'out.vcf': len(output)}}
                    if target != 'wasm':
                        execution['command'] = {'program': f'build/{target}/delly', 'args': spec['args']}
                    executions[target] = execution
                    base = f'reports/{engine}/{run_id}/{case_id}/{target}'
                    self.write(f'{base}/stdout.txt', output)
                    self.write(f'{base}/stderr.txt', b'')
                    self.write(f'{base}/out.vcf', output)
                    self.write_json(f'{base}/command-result.json', execution)
                evidence = self.root / f'reports/{engine}/{run_id}/{case_id}'
                comparison = packager.comparator().compare(evidence / 'native', evidence / 'native', spec)
                comparisons = {}
                for label in spec['comparisons']:
                    value = copy.deepcopy(comparison)
                    value.update(schema=1, tool='delly', dataset='delly', case=spec['id'], actualTarget='native' if label == 'native-contract' else label, manifestSha256=packager.digest((self.root / 'datasets/delly/manifest.json').read_bytes()))
                    comparisons[label] = value
                record = {'id': case_id, 'status': 'passed', 'tool': 'delly', 'dataset': 'delly', 'case': spec['id'],
                          'kind': 'success', 'runner': 'delly', 'program': 'delly', 'args': spec['args'],
                          'executions': executions, 'comparisons': comparisons}
                records.append(record)
            manifest_sha = packager.digest((self.root / 'datasets/delly/manifest.json').read_bytes())
            report = {'schema': 1, 'tool': 'delly', 'engine': engine, 'runId': run_id, 'reportDirectory': run_id,
                      'status': 'passed', 'node': 'v22.fixture', 'python': 'Python 3.12.1', 'pysam': packager.PYSAM, 'browserErrors': [],
                      'externalRequests': [], 'browserVersion': 'fixture', 'crossOriginIsolated': False,
                      'builds': {'delly': self.build}, 'runtime': self.hashes(packager.RUNTIME),
                      'validation': self.hashes(packager.VALIDATION), 'manifestSha256': manifest_sha,
                      'datasets': {'delly': {'manifestSha256': manifest_sha,
                          'files': {'delly/input.fa': self.manifest['files']['delly/input.fa']['sha256']},
                          'observations': {'synthetic': True}}}, 'expectedCases': [item['id'] for item in records], 'cases': records}
            self.reports.append(self.write_json(f'reports/{engine}/summary-delly-all.json', report))
        self.identity_report = self.make_identity_report()

    def make_identity_report(self):
        run_id = str(uuid4())
        report = {'schema': 1, 'tool': 'delly', 'version': packager.VERSION, 'revision': packager.REVISION,
                  'runId': run_id, 'reportDirectory': run_id, 'status': 'passed', 'compiler': 'emcc 3.1.64',
                  'inputs': self.hashes(packager.IDENTITY_INPUTS), 'buildManifestSha256': self.build['buildManifest'],
                  'sourceArchiveSha256': self.lock['sha256'], 'boostArchiveSha256': self.lock['dependencies']['boost']['sha256'],
                  'executions': {}}
        for name in ('native-original', 'native-patched', 'wasm-patched', 'wasm-original-control', 'wasm-merge-original-control', 'wasm-cnv-original-control'):
            controls = {'wasm-original-control': packager.IDENTITY_CONTROL, 'wasm-merge-original-control': packager.MERGE_CONTROL,
                        'wasm-cnv-original-control': packager.CNV_CONTROL}
            control = name in controls
            expected_output = controls.get(name, packager.IDENTITY_PASS)
            execution = {'exitCode': 1 if control else 0, 'stdout': expected_output,
                         'stderr': '', 'expectedFailure': control, 'command': ['LABELLED IDENTITY EXECUTION']}
            files = {'identity.cjs' if name.startswith('wasm-') else 'identity': b'LABELLED IDENTITY EXECUTABLE',
                     'compile-command.json': b'["LABELLED COMPILER COMMAND"]\n', 'identity-functions.h': b'LABELLED IDENTITY FUNCTIONS',
                     'merge-cache-key.h': b'LABELLED MERGE CACHE KEY',
                     'cnv-functions.h': b'LABELLED CNV FUNCTIONS',
                     'compile-stdout.txt': b'', 'compile-stderr.txt': b'',
                     'stdout.txt': execution['stdout'].encode(), 'stderr.txt': b'',
                     'command-result.json': packager.json_bytes(execution)}
            if 'patched' in name:
                files['read_identity.h'] = b'LABELLED IDENTITY PATCHED HEADER'
            if not control:
                files['numeric-results.json'] = packager.json_bytes(self.numeric_matrix)
            for filename, data in files.items():
                self.write(f'reports/identity/{run_id}/{name}/{filename}', data)
            execution['artifacts'] = {filename: packager.digest(data) for filename, data in files.items()}
            execution['artifactBytes'] = {filename: len(data) for filename, data in files.items()}
            report['executions'][name] = execution
        return self.write_json('reports/identity/summary.json', report)

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def write_json(self, name, value):
        return self.write(name, packager.json_bytes(value))

    def hashes(self, names):
        return {name: packager.digest((self.root / name).read_bytes()) for name in names}

    def finish_build(self):
        inputs = ['scripts/build-delly.sh', *[f'tools/delly/{name}' for name in packager.tree_hashes('tools/delly')]]
        self.write_json('dist/delly/build-manifest.json', {'schema': 1, 'tool': 'delly', 'version': '2.8.2',
            'revision': packager.REVISION, 'compiler': 'emcc 3.1.64', 'programs': ['delly'], 'inputs': self.hashes(inputs),
            'assets': packager.tree_hashes('dist/delly', exclude=('build-manifest.json',)),
            'nativeFiles': {target: {'delly': packager.digest((self.root / f'build/{target}/delly').read_bytes())}
                            for target in ('native', 'patched-native')}})

    def mutate_report(self, change, index=0):
        report = json.loads(self.reports[index].read_bytes())
        change(report)
        self.reports[index].write_bytes(packager.json_bytes(report))
        return report

    def collect(self):
        return packager.collect(self.reports, self.identity_report)

    def add_derived_input(self):
        source_case, next_case = self.plan['tools']['delly']['cases'][:2]
        source = {'case': source_case['id'], 'path': 'out.vcf', 'as': 'candidates.vcf'}
        next_case['inputsFrom'] = [source]
        self.write_json('validation/delly/cases.json', self.plan)
        for path in self.reports:
            report = json.loads(path.read_bytes())
            record = report['cases'][1]
            for target, execution in record['executions'].items():
                data = (path.parent / report['runId'] / report['cases'][0]['id'] / target / 'out.vcf').read_bytes()
                checksum = packager.digest(data)
                execution['inputs'][source['as']] = checksum
                execution['inputsFrom'] = [{**source, 'sourceTarget': target, 'sourceSha256': checksum,
                                           'sourceBytes': len(data), 'sha256': checksum, 'bytes': len(data)}]
                base = path.parent / report['runId'] / record['id'] / target
                (base / 'inputs').mkdir()
                (base / 'inputs' / source['as']).write_bytes(data)
                (base / 'command-result.json').write_bytes(packager.json_bytes(execution))
            report['validation'] = self.hashes(packager.VALIDATION)
            path.write_bytes(packager.json_bytes(report))

    def test_complete_evidence_produces_standalone_files(self):
        entries = self.collect()
        for name in ('dist/delly/delly.wasm', 'runtime/delly.mjs', 'examples/delly/index.html',
                     'scripts/test-delly-package.mjs', 'runtime/README.md', 'runtime/DELLY.md',
                     'requirements-dev.txt', 'SHA256SUMS', 'release.json'):
            self.assertIn(name, entries)
        self.assertFalse(any(name.startswith('build/native/') for name in entries))
        self.assertTrue(any(name.startswith('validation-reports/node/') and name.endswith('/out.vcf') for name in entries))

    def test_all_six_commands_must_have_scientific_evidence(self):
        self.plan['tools']['delly']['cases'].pop()
        self.write_json('validation/delly/cases.json', self.plan)
        with self.assertRaisesRegex(RuntimeError, 'one or more Delly commands'):
            self.collect()

    def test_changed_upstream_revision_is_rejected(self):
        self.lock['revision'] = '0' * 40
        self.write_json('tools/delly/sources.lock.json', self.lock)
        self.finish_build()
        with self.assertRaisesRegex(RuntimeError, 'pinned source'):
            self.collect()

    def test_wrong_parser_version_is_rejected(self):
        with patch.dict(sys.modules, {'pysam': SimpleNamespace(__version__='0.0.0')}):
            with self.assertRaisesRegex(RuntimeError, 'pinned pysam version'):
                self.collect()

    def test_wrong_reported_parser_version_is_rejected(self):
        self.mutate_report(lambda report: report.update(pysam='0.0.0'))
        with self.assertRaisesRegex(RuntimeError, 'validation identity'):
            self.collect()

    def test_identity_regression_is_required(self):
        with self.assertRaisesRegex(RuntimeError, 'read-identity regression report is required'):
            packager.collect(self.reports)

    def test_identity_regression_must_bind_exact_compiled_build(self):
        report = json.loads(self.identity_report.read_bytes())
        report['buildManifestSha256'] = '0' * 64
        self.identity_report.write_bytes(packager.json_bytes(report))
        with self.assertRaisesRegex(RuntimeError, 'read-identity regression identity'):
            self.collect()

    def test_identity_control_is_required(self):
        report = json.loads(self.identity_report.read_bytes())
        del report['executions']['wasm-original-control']
        self.identity_report.write_bytes(packager.json_bytes(report))
        with self.assertRaisesRegex(RuntimeError, 'omits native or WASM controls'):
            self.collect()

    def test_identity_control_cannot_be_reported_as_passing(self):
        report = json.loads(self.identity_report.read_bytes())
        report['executions']['wasm-original-control']['exitCode'] = 0
        self.identity_report.write_bytes(packager.json_bytes(report))
        with self.assertRaisesRegex(RuntimeError, 'independent collision regression'):
            self.collect()

    def test_identity_compiled_artifact_change_is_rejected(self):
        report = json.loads(self.identity_report.read_bytes())
        executable = self.identity_report.parent / report['runId'] / 'wasm-patched/identity.cjs'
        executable.write_bytes(b'CHANGED COMPILED IDENTITY ARTIFACT')
        with self.assertRaisesRegex(RuntimeError, 'Checksum mismatch'):
            self.collect()

    def test_identity_source_change_is_rejected(self):
        self.write('tests/delly-identity.cpp', b'CHANGED IDENTITY HARNESS')
        with self.assertRaisesRegex(RuntimeError, 'read-identity regression identity'):
            self.collect()

    def test_numeric_matrix_digest_is_recomputed(self):
        changed = copy.deepcopy(self.numeric_matrix)
        changed['cases'][0][-1] += 1
        with self.assertRaisesRegex(RuntimeError, 'pinned original native qualities'):
            packager.check_numeric_matrix(changed)

    def test_numeric_matrix_grid_is_required(self):
        changed = copy.deepcopy(self.numeric_matrix)
        changed['cases'][0][0] = 99
        with self.assertRaisesRegex(RuntimeError, 'unexpected coordinates'):
            packager.check_numeric_matrix(changed)

    def test_numeric_matrix_narrow_density_golden_is_required(self):
        changed = copy.deepcopy(self.numeric_matrix)
        row = next(row for row in changed['cases'] if row[:3] == [1.0, 0.025, 2])
        row[3:] = [10000, 10000]
        with self.assertRaisesRegex(RuntimeError, 'narrow-density quality case'):
            packager.check_numeric_matrix(changed)

    def test_derived_inputs_are_bound_to_producing_outputs(self):
        self.add_derived_input()
        self.assertIn('release.json', self.collect())

    def test_changed_derived_input_is_rejected(self):
        self.add_derived_input()
        report = json.loads(self.reports[0].read_bytes())
        data = self.reports[0].parent / report['runId'] / report['cases'][1]['id'] / 'wasm/inputs/candidates.vcf'
        data.write_bytes(b'CHANGED DERIVED INPUT')
        with self.assertRaisesRegex(RuntimeError, 'derived input differs'):
            self.collect()

    def test_changed_input_hash_is_rejected_even_when_raw_record_agrees(self):
        report = json.loads(self.reports[0].read_bytes())
        record = report['cases'][0]
        record['executions']['wasm']['inputs']['input.fa'] = '0' * 64
        raw = self.reports[0].parent / report['runId'] / record['id'] / 'wasm/command-result.json'
        raw.write_bytes(packager.json_bytes(record['executions']['wasm']))
        self.reports[0].write_bytes(packager.json_bytes(report))
        with self.assertRaisesRegex(RuntimeError, 'input bytes differ'):
            self.collect()

    def test_raw_evidence_change_during_collection_is_rejected(self):
        original = packager.check_reports
        def mutate_after_check(*args):
            result = original(*args)
            _, report, evidence, _ = result['node']
            (evidence / report['cases'][0]['id'] / 'wasm/out.vcf').write_bytes(b'CHANGED AFTER REPLAY')
            return result
        with patch.object(packager, 'check_reports', side_effect=mutate_after_check):
            with self.assertRaisesRegex(RuntimeError, 'Checksum mismatch'):
                self.collect()

    def test_notice_matches_exact_file_in_pinned_archive(self):
        output = io.BytesIO()
        content = b'LABELLED ARCHIVE LICENCE'
        with tarfile.open(fileobj=output, mode='w:gz') as archive:
            entry = tarfile.TarInfo('dependency/LICENSE')
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
        data = output.getvalue()
        self.lock['dependencies']['dependency'] = {'archive': 'dependency.tar.gz', 'sha256': packager.digest(data)}
        self.lock['requiredNotices'].append('LICENSE.dependency')
        self.lock['noticeSources'] = {'LICENSE.dependency': {'archive': 'dependency.tar.gz', 'path': 'dependency/LICENSE'}}
        self.write_json('tools/delly/sources.lock.json', self.lock)
        self.write('dist/delly/sources/dependency.tar.gz', data)
        self.write('dist/delly/notices/LICENSE.dependency', content)
        self.finish_build()
        packager.check_build()
        self.write('dist/delly/notices/LICENSE.dependency', b'INCORRECT LICENCE')
        self.finish_build()
        with self.assertRaisesRegex(RuntimeError, 'notice differs'):
            packager.check_build()

    def test_each_engine_is_required(self):
        with self.assertRaisesRegex(RuntimeError, 'Independent passing'):
            packager.collect(self.reports[:-1])

    def test_duplicate_engine_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, 'duplicate validation engine'):
            packager.collect(self.reports + self.reports[:1])

    def test_failed_report_is_rejected(self):
        self.mutate_report(lambda report: report.update(status='failed'))
        with self.assertRaisesRegex(RuntimeError, 'validation identity'):
            self.collect()

    def test_wrong_run_directory_is_rejected(self):
        self.mutate_report(lambda report: report.update(reportDirectory='../other'))
        with self.assertRaisesRegex(RuntimeError, 'run identity'):
            self.collect()

    def test_browser_errors_are_rejected(self):
        self.mutate_report(lambda report: report.update(browserErrors=['script error']), 1)
        with self.assertRaisesRegex(RuntimeError, 'validation identity'):
            self.collect()

    def test_external_requests_are_rejected(self):
        self.mutate_report(lambda report: report.update(externalRequests=['https://example.invalid']), 1)
        with self.assertRaisesRegex(RuntimeError, 'validation identity'):
            self.collect()

    def test_missing_case_is_rejected(self):
        self.mutate_report(lambda report: report.update(cases=[]))
        with self.assertRaisesRegex(RuntimeError, 'case plan'):
            self.collect()

    def test_missing_raw_evidence_is_rejected(self):
        report = json.loads(self.reports[0].read_bytes())
        (self.reports[0].parent / report['runId'] / report['cases'][0]['id'] / 'wasm/out.vcf').unlink()
        with self.assertRaisesRegex(RuntimeError, 'missing or unsafe'):
            self.collect()

    def test_changed_stdout_is_rejected(self):
        report = json.loads(self.reports[0].read_bytes())
        (self.reports[0].parent / report['runId'] / report['cases'][0]['id'] / 'wasm/stdout.txt').write_bytes(b'changed')
        with self.assertRaisesRegex(RuntimeError, 'Checksum mismatch'):
            self.collect()

    def test_changed_command_evidence_is_rejected(self):
        self.mutate_report(lambda report: report['cases'][0]['executions']['wasm'].update(exitCode=1))
        with self.assertRaisesRegex(RuntimeError, 'raw command evidence'):
            self.collect()

    def test_forged_passing_comparison_is_rejected(self):
        self.mutate_report(lambda report: report['cases'][0]['comparisons']['wasm'].update(biologicalDigest='0' * 64))
        with self.assertRaisesRegex(RuntimeError, 'recorded comparison differs'):
            self.collect()

    def test_coherently_rehashed_wrong_science_is_rejected(self):
        report = json.loads(self.reports[0].read_bytes())
        record = report['cases'][0]
        wrong = b'COHERENTLY REHASHED WRONG SCIENCE\n'
        checksum = packager.digest(wrong)
        for target, execution in record['executions'].items():
            directory = self.reports[0].parent / report['runId'] / record['id'] / target
            (directory / 'out.vcf').write_bytes(wrong)
            (directory / 'stdout.txt').write_bytes(wrong)
            execution['stdout'] = checksum
            execution['files']['out.vcf'] = checksum
            execution['fileBytes']['out.vcf'] = len(wrong)
            (directory / 'command-result.json').write_bytes(packager.json_bytes(execution))
        for comparison in record['comparisons'].values():
            comparison.update(equal=True, biologicalDigest=checksum,
                              expectedFiles={'out.vcf': checksum}, actualFiles={'out.vcf': checksum})
        self.reports[0].write_bytes(packager.json_bytes(report))
        with self.assertRaisesRegex(RuntimeError, 'recorded comparison differs'):
            self.collect()

    def test_fixture_change_during_collection_is_rejected(self):
        original = packager.check_reports
        def mutate_after_check(*args):
            result = original(*args)
            self.write('datasets/delly/delly/input.fa', b'>changed\nAAAA\n')
            return result
        with patch.object(packager, 'check_reports', side_effect=mutate_after_check):
            with self.assertRaisesRegex(RuntimeError, 'Checksum mismatch'):
                self.collect()

    def test_source_archive_change_is_rejected_even_with_updated_assets(self):
        self.write('dist/delly/sources/delly.tar.gz', b'changed')
        self.finish_build()
        with self.assertRaisesRegex(RuntimeError, 'source archives'):
            self.collect()

    def test_missing_licence_is_rejected(self):
        (self.root / 'dist/delly/notices/LICENSE.txt').unlink()
        self.finish_build()
        with self.assertRaisesRegex(RuntimeError, 'missing or unsafe'):
            self.collect()

    def test_added_unmanifested_asset_is_rejected(self):
        self.write('dist/delly/unexpected.mjs', b'changed')
        with self.assertRaisesRegex(RuntimeError, 'asset inventory'):
            self.collect()

    def test_changed_native_reference_is_rejected(self):
        self.write('build/native/delly', b'changed')
        with self.assertRaisesRegex(RuntimeError, 'Native reference binaries'):
            self.collect()

    def test_changed_runtime_is_rejected(self):
        self.write('runtime/delly.mjs', b'changed')
        with self.assertRaisesRegex(RuntimeError, 'validation identity'):
            self.collect()

    def test_extra_dataset_file_is_rejected(self):
        self.write('datasets/delly/delly/untracked.fa', b'>untracked\nACGT\n')
        with self.assertRaisesRegex(RuntimeError, 'file inventory'):
            self.collect()

    def test_stale_generator_is_rejected(self):
        self.write('scripts/generate-delly-fixtures.py', b'changed')
        with self.assertRaisesRegex(RuntimeError, 'Checksum mismatch'):
            self.collect()

    def test_remote_demo_fixture_is_rejected(self):
        self.write_json('examples/delly/config.json', {'datasets': {'example': {'path': 'https://example.invalid/', 'files': ['input.fa']}}, 'commands': {'sr': {}}})
        with self.assertRaisesRegex(RuntimeError, 'bundled local dataset'):
            self.collect()

    def test_symlink_is_rejected(self):
        (self.root / 'dist/delly/linked.mjs').symlink_to(self.root / 'runtime/delly.mjs')
        with self.assertRaisesRegex(RuntimeError, 'Symlink'):
            self.collect()

    def test_unsafe_paths_are_rejected(self):
        for name in ('../x', '/x', 'C:/x', 'a\\x', 'a//x', './x', 'a/../x', 'a\nx'):
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                packager.relative_name(name)

    def test_archive_is_deterministic_and_checksums_cover_contents(self):
        entries = self.collect()
        with contextlib.redirect_stdout(io.StringIO()):
            archive = packager.write_package(self.root / 'release', [], prepared=entries)
            first = archive.read_bytes()
            packager.write_package(self.root / 'release', [], prepared=entries)
        self.assertEqual(first, archive.read_bytes())
        self.assertTrue(archive.with_suffix('.zip.sha256').read_text().startswith(packager.digest(first)))
        with zipfile.ZipFile(archive) as bundle:
            self.assertIsNone(bundle.testzip())
            prefix = 'delly-2.8.2-wasm/'
            sums = bundle.read(prefix + 'SHA256SUMS').decode().splitlines()
            self.assertEqual(len(sums), len(entries) - 1)
            for line in sums:
                checksum, name = line.split('  ', 1)
                self.assertEqual(checksum, packager.digest(bundle.read(prefix + name)))


if __name__ == '__main__':
    unittest.main()
