"""Adversarial gate tests; synthetic fixtures here are never release evidence."""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
import zipfile

SPEC = importlib.util.spec_from_file_location('minigraph_packager', Path(__file__).resolve().parents[1] / 'scripts/package-minigraph.py')
packager = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(packager)

COMPARATOR = '''import hashlib
def compare(expected, actual, spec):
    left = (expected / 'out.gaf').read_bytes()
    right = (actual / 'out.gaf').read_bytes()
    return {'equal': left == right == b'LABELLED SCIENTIFIC FIXTURE\\n',
            'biologicalDigest': hashlib.sha256(right).hexdigest(),
            'expectedFiles': {'out.gaf': hashlib.sha256(left).hexdigest()},
            'actualFiles': {'out.gaf': hashlib.sha256(right).hexdigest()}}
'''


class PackageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        patched = patch.object(packager, 'ROOT', self.root)
        patched.start()
        self.addCleanup(patched.stop)
        sources = ('LICENSE', *packager.RUNTIME, *packager.VALIDATION, 'runtime/MINIGRAPH.md', 'runtime/README.md',
                   'scripts/setup-emsdk.sh', 'scripts/package-minigraph.py', 'scripts/test-minigraph-package.mjs',
                   'scripts/test-minigraph-demo.mjs', 'scripts/generate-minigraph-fixtures.py', 'scripts/test-minigraph-kernels.py', 'tests/minigraph-kernels.c',
                   'tests/runtime.test.mjs', 'tests/minigraph.test.mjs', 'tests/test_minigraph_compare.py',
                   'tests/test_minigraph_package.py', 'tests/fixtures/mock-tool.mjs', 'examples/minigraph/index.html',
                   'datasets/minigraph/README.md')
        for name in sources:
            self.write(name, f'LABELLED SOURCE FIXTURE {name}\n'.encode())
        self.write('validation/minigraph/compare.py', COMPARATOR.encode())
        self.write('datasets/minigraph/minigraph/input.fa', b'>LABELLED\nACGT\n')
        self.plan = {'schema': 1, 'datasets': ['minigraph'], 'tools': {'minigraph': {
            'datasets': ['minigraph'], 'fixtureInputs': ['input.fa'], 'runtime': list(packager.RUNTIME), 'cases': [{
                'id': 'mapping', 'kind': 'success', 'runner': 'minigraph', 'program': 'minigraph',
                'args': ['-cxasm', 'input.fa', 'input.fa'], 'outputs': ['out.gaf'], 'stdoutFile': 'out.gaf',
                'executions': ['native', 'patched-native', 'wasm'],
                'comparisons': ['native-contract', 'patched-native', 'wasm'],
                'artifacts': [{'path': 'out.gaf', 'kind': 'gaf'}]}]}}}
        self.write_json('validation/minigraph/cases.json', self.plan)
        self.write_json('examples/minigraph/config.json', {
            'dataset': {'path': '../../datasets/minigraph/minigraph/', 'files': ['input.fa']},
            'commands': {'map': {'flags': ['-cxasm'], 'output': 'out.gaf'}}})
        self.write_json('package.json', {'devDependencies': {'playwright': '1.64.0'}})
        self.write_json('package-lock.json', {'name': 'original', 'version': '0.1.0', 'lockfileVersion': 3,
            'packages': {'': {'name': 'original', 'version': '0.1.0', 'devDependencies': {'playwright': '1.64.0'}}}})
        self.lock = {'tool': 'minigraph', 'version': '0.21', 'revision': 'f' * 40, 'emscripten': '3.1.64',
                     'programs': ['minigraph'], 'archive': 'minigraph.tar.gz',
                     'sha256': packager.digest(b'LABELLED UPSTREAM ARCHIVE'), 'requiredNotices': ['LICENSE.txt']}
        self.write_json('tools/minigraph/sources.lock.json', self.lock)
        self.write('tools/minigraph/LICENSE.txt', b'LABELLED LICENCE')
        self.write('tools/minigraph/browser.patch', b'LABELLED PATCH')
        self.write('scripts/build-minigraph.sh', b'#!/bin/sh\n# LABELLED RECIPE\n').chmod(0o755)
        self.write('dist/minigraph/notices/LICENSE.txt', b'LABELLED LICENCE')
        self.write('dist/minigraph/sources/minigraph.tar.gz', b'LABELLED UPSTREAM ARCHIVE')
        self.write('dist/minigraph/minigraph.mjs', b'// LABELLED JS FIXTURE\n')
        self.write('dist/minigraph/minigraph.wasm', packager.WASM_HEADER)
        for target in ('native', 'patched-native'):
            self.write(f'build/{target}/minigraph', f'LABELLED {target} FIXTURE'.encode())
        self.finish_build()
        self.manifest = {'schema': 1, 'datasets': {'minigraph': {'observations': {'synthetic': True}}},
                         'files': {}, 'regeneration': {'files': self.hashes(['scripts/generate-minigraph-fixtures.py'])}}
        for name in ('README.md', 'minigraph/input.fa'):
            data = (self.root / 'datasets/minigraph' / name).read_bytes()
            self.manifest['files'][name] = {'sha256': packager.digest(data), 'bytes': len(data)}
        self.write_json('datasets/minigraph/manifest.json', self.manifest)
        self.build = packager.check_build()[2]
        self.reports = []
        for engine in packager.ENGINES:
            run_id = str(uuid4())
            case_id = 'minigraph-minigraph-mapping'
            spec = self.plan['tools']['minigraph']['cases'][0]
            output, empty = b'LABELLED SCIENTIFIC FIXTURE\n', packager.digest(b'')
            executions = {}
            for target in spec['executions']:
                execution = {'inputs': {'input.fa': self.manifest['files']['minigraph/input.fa']['sha256']},
                             'inputsFrom': [], 'stdin': None, 'exitCode': 0, 'canonicalExitCode': 0,
                             'signal': None, 'missingOutputs': [], 'stdout': packager.digest(output), 'stderr': empty,
                             'files': {'out.gaf': packager.digest(output)}, 'fileBytes': {'out.gaf': len(output)}}
                if target != 'wasm':
                    execution['command'] = {'program': f'build/{target}/minigraph', 'args': spec['args']}
                executions[target] = execution
                base = f'reports/{engine}/{run_id}/{case_id}/{target}'
                self.write(f'{base}/stdout.txt', output)
                self.write(f'{base}/stderr.txt', b'')
                self.write(f'{base}/out.gaf', output)
                self.write_json(f'{base}/command-result.json', execution)
            evidence = self.root / f'reports/{engine}/{run_id}/{case_id}'
            comparison = packager.comparator().compare(evidence / 'native', evidence / 'native', spec)
            comparisons = {}
            for label in spec['comparisons']:
                value = copy.deepcopy(comparison)
                value.update(schema=1, tool='minigraph', dataset='minigraph', case='mapping', actualTarget='native' if label == 'native-contract' else label, manifestSha256=packager.digest((self.root / 'datasets/minigraph/manifest.json').read_bytes()))
                comparisons[label] = value
            record = {'id': case_id, 'status': 'passed', 'tool': 'minigraph', 'dataset': 'minigraph', 'case': 'mapping',
                      'kind': 'success', 'runner': 'minigraph', 'program': 'minigraph', 'args': spec['args'],
                      'executions': executions, 'comparisons': comparisons}
            manifest_sha = packager.digest((self.root / 'datasets/minigraph/manifest.json').read_bytes())
            report = {'schema': 1, 'tool': 'minigraph', 'engine': engine, 'runId': run_id, 'reportDirectory': run_id,
                      'status': 'passed', 'node': 'v22.fixture', 'python': 'Python 3.12.1', 'browserErrors': [],
                      'externalRequests': [], 'browserVersion': 'fixture', 'crossOriginIsolated': False,
                      'builds': {'minigraph': self.build}, 'runtime': self.hashes(packager.RUNTIME),
                      'validation': self.hashes(packager.VALIDATION), 'manifestSha256': manifest_sha,
                      'datasets': {'minigraph': {'manifestSha256': manifest_sha,
                          'files': {'minigraph/input.fa': self.manifest['files']['minigraph/input.fa']['sha256']},
                          'observations': {'synthetic': True}}}, 'expectedCases': [case_id], 'cases': [record]}
            self.reports.append(self.write_json(f'reports/{engine}/summary-minigraph-all.json', report))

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
        inputs = ['scripts/build-minigraph.sh', *[f'tools/minigraph/{name}' for name in packager.tree_hashes('tools/minigraph')]]
        self.write_json('dist/minigraph/build-manifest.json', {'schema': 1, 'tool': 'minigraph', 'version': '0.21',
            'revision': 'f' * 40, 'compiler': 'emcc 3.1.64', 'programs': ['minigraph'], 'inputs': self.hashes(inputs),
            'assets': packager.tree_hashes('dist/minigraph', exclude=('build-manifest.json',)),
            'nativeFiles': {target: {'minigraph': packager.digest((self.root / f'build/{target}/minigraph').read_bytes())}
                            for target in ('native', 'patched-native')}})

    def mutate_report(self, change, index=0):
        report = json.loads(self.reports[index].read_bytes())
        change(report)
        self.reports[index].write_bytes(packager.json_bytes(report))
        return report

    def collect(self):
        return packager.collect(self.reports)

    def test_complete_evidence_produces_standalone_files(self):
        entries = self.collect()
        for name in ('dist/minigraph/minigraph.wasm', 'runtime/minigraph.mjs', 'examples/minigraph/index.html',
                     'scripts/test-minigraph-package.mjs', 'SHA256SUMS', 'release.json'):
            self.assertIn(name, entries)
        self.assertFalse(any(name.startswith('build/native/') for name in entries))
        self.assertTrue(any(name.startswith('validation-reports/node/') and name.endswith('/out.gaf') for name in entries))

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
        (self.reports[0].parent / report['runId'] / report['cases'][0]['id'] / 'wasm/out.gaf').unlink()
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
            (directory / 'out.gaf').write_bytes(wrong)
            (directory / 'stdout.txt').write_bytes(wrong)
            execution['stdout'] = checksum
            execution['files']['out.gaf'] = checksum
            execution['fileBytes']['out.gaf'] = len(wrong)
            (directory / 'command-result.json').write_bytes(packager.json_bytes(execution))
        for comparison in record['comparisons'].values():
            comparison.update(equal=True, biologicalDigest=checksum,
                              expectedFiles={'out.gaf': checksum}, actualFiles={'out.gaf': checksum})
        self.reports[0].write_bytes(packager.json_bytes(report))
        with self.assertRaisesRegex(RuntimeError, 'recorded comparison differs'):
            self.collect()

    def test_fixture_change_during_collection_is_rejected(self):
        original = packager.check_reports
        def mutate_after_check(*args):
            result = original(*args)
            self.write('datasets/minigraph/minigraph/input.fa', b'>changed\nAAAA\n')
            return result
        with patch.object(packager, 'check_reports', side_effect=mutate_after_check):
            with self.assertRaisesRegex(RuntimeError, 'Checksum mismatch'):
                self.collect()

    def test_source_archive_change_is_rejected_even_with_updated_assets(self):
        self.write('dist/minigraph/sources/minigraph.tar.gz', b'changed')
        self.finish_build()
        with self.assertRaisesRegex(RuntimeError, 'source archives'):
            self.collect()

    def test_missing_licence_is_rejected(self):
        (self.root / 'dist/minigraph/notices/LICENSE.txt').unlink()
        self.finish_build()
        with self.assertRaisesRegex(RuntimeError, 'missing or unsafe'):
            self.collect()

    def test_added_unmanifested_asset_is_rejected(self):
        self.write('dist/minigraph/unexpected.mjs', b'changed')
        with self.assertRaisesRegex(RuntimeError, 'asset inventory'):
            self.collect()

    def test_changed_native_reference_is_rejected(self):
        self.write('build/native/minigraph', b'changed')
        with self.assertRaisesRegex(RuntimeError, 'Native reference binaries'):
            self.collect()

    def test_changed_runtime_is_rejected(self):
        self.write('runtime/minigraph.mjs', b'changed')
        with self.assertRaisesRegex(RuntimeError, 'validation identity'):
            self.collect()

    def test_extra_dataset_file_is_rejected(self):
        self.write('datasets/minigraph/minigraph/untracked.fa', b'>untracked\nACGT\n')
        with self.assertRaisesRegex(RuntimeError, 'file inventory'):
            self.collect()

    def test_stale_generator_is_rejected(self):
        self.write('scripts/generate-minigraph-fixtures.py', b'changed')
        with self.assertRaisesRegex(RuntimeError, 'Checksum mismatch'):
            self.collect()

    def test_remote_demo_fixture_is_rejected(self):
        self.write_json('examples/minigraph/config.json', {'dataset': {'path': 'https://example.invalid/', 'files': ['input.fa']}, 'commands': {'map': {}}})
        with self.assertRaisesRegex(RuntimeError, 'bundled local dataset'):
            self.collect()

    def test_symlink_is_rejected(self):
        (self.root / 'dist/minigraph/linked.mjs').symlink_to(self.root / 'runtime/minigraph.mjs')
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
            prefix = 'minigraph-0.21-wasm/'
            sums = bundle.read(prefix + 'SHA256SUMS').decode().splitlines()
            self.assertEqual(len(sums), len(entries) - 1)
            for line in sums:
                checksum, name = line.split('  ', 1)
                self.assertEqual(checksum, packager.digest(bundle.read(prefix + name)))


if __name__ == '__main__':
    unittest.main()
