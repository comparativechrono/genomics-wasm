#!/usr/bin/env python3
"""Check exact minigraph extension kernels on native and WASM, including a failing upstream control.

Run after building minigraph with Emscripten active:
  python3 scripts/test-minigraph-kernels.py
No downloads are performed; the pinned source archive must already be available.
"""
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = '4206592 extension cases passed for each kernel\n'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command, **kwargs):
    return subprocess.run(list(map(str, command)), capture_output=True, text=True,
                          timeout=120, **kwargs)


def require(result, label):
    if result.returncode:
        raise RuntimeError(f'{label} failed:\n{result.stdout}\n{result.stderr}')


def main():
    lock_path = ROOT / 'tools/minigraph/sources.lock.json'
    lock = json.loads(lock_path.read_text())
    archives = [ROOT / 'build/downloads' / lock['archive'],
                ROOT / 'dist/minigraph/sources' / lock['archive']]
    archive = next((path for path in archives if path.is_file()), None)
    if archive is None or sha(archive) != lock['sha256']:
        raise RuntimeError('Build minigraph first: its checksum-verified source archive is required')
    compiler = run(['emcc', '--version'])
    require(compiler, 'Emscripten version check')
    if lock['emscripten'] not in compiler.stdout.splitlines()[0]:
        raise RuntimeError('Activate pinned Emscripten ' + lock['emscripten'])
    directory = ROOT / 'build/minigraph-kernel-tests'
    directory.mkdir(parents=True, exist_ok=True)
    report = {'schema': 1, 'tool': 'minigraph', 'version': lock['version'],
              'compiler': compiler.stdout.splitlines()[0], 'casesPerKernel': 4206592,
              'inputs': {name: sha(ROOT / name) for name in
                         ('tools/minigraph/sources.lock.json', 'tools/minigraph/browser.patch',
                          'tests/minigraph-kernels.c', 'scripts/test-minigraph-kernels.py')},
              'sourceArchiveSha256': sha(archive), 'executions': {}}
    with tempfile.TemporaryDirectory(prefix='run-', dir=directory) as temporary:
        work = Path(temporary)
        original = work / 'original'
        original.mkdir()
        with tarfile.open(archive) as bundle:
            for member in bundle.getmembers():
                parts = Path(member.name).parts
                if len(parts) < 2:
                    continue
                member.name = str(Path(*parts[1:]))
                if not (member.isfile() or member.isdir()):
                    raise RuntimeError('Unexpected non-regular source archive member')
                bundle.extract(member, original, filter='data')
        patched = work / 'patched'
        shutil.copytree(original, patched)
        patch = run(['patch', '--batch', '--forward', '-p1'], cwd=patched,
                    input=(ROOT / 'tools/minigraph/browser.patch').read_text())
        require(patch, 'Portability patch')
        harness = ROOT / 'tests/minigraph-kernels.c'
        modes = [('native-original', original, False), ('native-patched', patched, False),
                 ('wasm-patched', patched, True), ('wasm-original-control', original, True)]
        for name, source, wasm in modes:
            output = work / (name + ('.cjs' if wasm else ''))
            command = (['emcc'] if wasm else shlex.split(os.environ.get('CC', 'cc')))
            command += ['-O3', '-ffunction-sections', '-fdata-sections', '-Wl,--gc-sections',
                        '-I', str(source), str(harness), '-o', str(output)]
            if wasm:
                command += ['-sENVIRONMENT=node', '-sSINGLE_FILE=1']
            require(run(command), name + ' compilation')
            execute = [os.environ.get('EM_NODE_JS', 'node'), str(output)] if wasm else [str(output)]
            result = run(execute)
            expected_failure = name == 'wasm-original-control'
            if expected_failure:
                if result.returncode != 1 or not result.stdout.startswith('FAIL '):
                    raise RuntimeError('Unpatched WASM control did not demonstrate the width regression')
            elif result.returncode or result.stdout != EXPECTED:
                raise RuntimeError(f'{name}: unexpected extension result\n{result.stdout}\n{result.stderr}')
            report['executions'][name] = {'exitCode': result.returncode, 'stdout': result.stdout,
                                         'stderr': result.stderr, 'expectedFailure': expected_failure}
            print(name + ': ' + result.stdout.strip(), flush=True)
    report['status'] = 'passed'
    destination = ROOT / 'reports/minigraph/kernels/summary.json'
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    main()
