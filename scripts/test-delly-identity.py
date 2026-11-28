#!/usr/bin/env python3
"""Check Delly read identities, merge-cache equality and CNV qualities on wasm32.

Run after building Delly, with pinned Emscripten active:
  python3 scripts/test-delly-identity.py
Unpatched wasm32 controls must reproduce concrete read-name and allele-cache
collisions and a CNV signed-conversion error; positive cases retain original
native64 identities and QUAL/GQ results for 880 mean/SD/reference-CN inputs.
No downloads are performed. Source and Boost archives are checksum verified.
"""
import hashlib
import json
import os
import re
from pathlib import Path
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = 'PASS 1002752 identities digest 13587133929221563401\n'
NUMERIC_DIGEST = '18378403439987967128'
CNV_FAILURE = 'FAIL CNV density QUAL 10000 GQ 10000\n'
MERGE_COLLISION = 'FAIL merge cache collision 379757971\n'
COLLISION = 'FAIL width collision delly-read-10038 delly-read-17229 3882504997\n'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args, **kwargs):
    result = subprocess.run(list(map(str, args)), capture_output=True, text=True,
                            timeout=120, **kwargs)
    if result.returncode:
        raise RuntimeError(f'{args[0]} failed:\n{result.stdout}\n{result.stderr}')
    return result


def archive_for(lock):
    for directory in (ROOT / 'build/downloads', ROOT / 'dist/delly/sources'):
        path = directory / lock['archive']
        if path.is_file() and sha(path) == lock['sha256']:
            return path
    raise RuntimeError('Build Delly first: checksum-verified ' + lock['archive'] + ' required')


def extract(archive, destination, select):
    with tarfile.open(archive) as bundle:
        for member in bundle.getmembers():
            parts = Path(member.name).parts
            if len(parts) < 2:
                continue
            relative = Path(*parts[1:])
            if not select(relative):
                continue
            if not (member.isfile() or member.isdir()):
                raise RuntimeError('Unexpected source archive member: ' + member.name)
            member.name = str(relative)
            bundle.extract(member, destination, filter='data')


def functions(source, destination, patched):
    tags = (source / 'src/tags.h').read_text()
    util = (source / 'src/util.h').read_text()
    start = tags.index('  inline unsigned hash_string(')
    end = tags.index('\n  template', start)
    declaration = '  inline ReadId hash_pair(' if patched else '  inline std::size_t hash_pair('
    first = util.index(declaration)
    last = util.index('\n  inline char', first)
    preamble = '#include "read_identity.h"\n' if patched else ''
    text = preamble + 'namespace torali {\n' + tags[start:end] + util[first:last] + '\n}\n'
    # Use the exact assembly sample-key mixing operation from the source.
    asm = (source / 'src/asmode.h').read_text()
    operation = ('read_identity_combine' if patched else 'boost::hash_combine')
    if f'{operation}(seed, c.fileSample[file_c]);' not in asm:
        raise RuntimeError('Delly assembly identity operation changed; update regression')
    operation = 'torali::' + operation if patched else operation
    text += ('template<class T> void assembly_identity_combine(T& seed, uint32_t sample) {'
             + operation + '(seed, sample);}\n')
    (destination / 'identity-functions.h').write_text(text)
    merge = (source / 'src/merge.h').read_text()
    declaration = re.search(r'typedef std::tuple<[^;]+> TTractKey;', merge)
    expression = re.search(r'TTractKey mk = ([^;]+);', merge)
    if declaration is None or expression is None:
        raise RuntimeError('Delly merge cache key changed; update regression')
    cache = ('struct MergeNode { int32_t svStart, svEnd, size, trperiod; std::string seq; };\n'
             + declaration.group(0) + '\n'
             + 'inline TTractKey merge_cache_key(MergeNode const& mn) { return '
             + expression.group(1) + '; }\n')
    (destination / 'merge-cache-key.h').write_text(cache)
    bolog = (source / 'src/bolog.h').read_text()
    start = bolog.index('  // refcn:')
    end = bolog.index('\n  template<typename TConfig>', bolog.index('_computeCNLs(', start))
    numeric = ('#include <boost/math/special_functions/round.hpp>\n'
               '#include <boost/math/distributions/normal.hpp>\n'
               '#define MAX_CN 10\n#define SMALLEST_GL -1000\n'
               'namespace torali {\n' + bolog[start:end] + '\n}\n')
    (destination / 'cnv-functions.h').write_text(numeric)


def main():
    lock = json.loads((ROOT / 'tools/delly/sources.lock.json').read_text())
    build_manifest = ROOT / 'dist/delly/build-manifest.json'
    if not build_manifest.is_file():
        raise RuntimeError('Build Delly first: finished dist/delly/build-manifest.json required')
    manifest_digest = sha(build_manifest)
    source_archive = archive_for(lock)
    boost_archive = archive_for(lock['dependencies']['boost'])
    compiler = run(['em++', '--version']).stdout.splitlines()[0]
    if lock['emscripten'] not in compiler:
        raise RuntimeError('Activate pinned Emscripten ' + lock['emscripten'])
    directory = ROOT / 'build/delly-identity-tests'
    directory.mkdir(parents=True, exist_ok=True)
    run_id = str(uuid.uuid4())
    report_root = ROOT / 'reports/delly/identity'
    report_directory = report_root / run_id
    report_directory.mkdir(parents=True)
    report = {'schema': 1, 'tool': 'delly', 'version': lock['version'],
              'revision': lock['revision'], 'runId': run_id, 'reportDirectory': run_id,
              'buildManifestSha256': manifest_digest,
              'compiler': compiler, 'sourceArchiveSha256': sha(source_archive),
              'boostArchiveSha256': sha(boost_archive), 'executions': {},
              'inputs': {name: sha(ROOT / name) for name in (
                  'tools/delly/sources.lock.json', 'tools/delly/identity.patch',
                  'tools/delly/merge-cache.patch', 'tools/delly/cnv-phred.patch',
                  'tests/delly-identity.cpp', 'scripts/test-delly-identity.py')}}
    with tempfile.TemporaryDirectory(prefix='run-', dir=directory) as temporary:
        work = Path(temporary)
        original, patched, boost = (work / name for name in ('original', 'patched', 'boost'))
        extract(source_archive, original, lambda path: path.parts[0] == 'src' and len(path.parts) == 2)
        extract(boost_archive, boost, lambda path: path.parts[0] == 'boost')
        shutil.copytree(original, patched)
        for patch in ('identity.patch', 'merge-cache.patch', 'cnv-phred.patch'):
            run(['patch', '--batch', '--forward', '--fuzz=0', '-p1'], cwd=patched,
                input=(ROOT / 'tools/delly' / patch).read_text())
        baseline = None
        numeric_baseline = None
        for name, source, wasm in (
            ('native-original', original, False), ('native-patched', patched, False),
            ('wasm-patched', patched, True), ('wasm-original-control', original, True),
            ('wasm-merge-original-control', original, True),
            ('wasm-cnv-original-control', original, True)):
            mode = work / name
            mode.mkdir()
            functions(source, mode, source == patched)
            output = mode / ('identity.cjs' if wasm else 'identity')
            command = ['em++'] if wasm else shlex.split(os.environ.get('CXX', 'c++'))
            command += ['-std=c++17', '-O2', '-I', str(mode), '-I', str(source / 'src'),
                        '-I', str(boost), str(ROOT / 'tests/delly-identity.cpp'), '-o', str(output)]
            if wasm:
                command += ['-sENVIRONMENT=node', '-sSINGLE_FILE=1', '-sNODERAWFS=1']
            compiled = run(command)
            execute = [os.environ.get('EM_NODE_JS', 'node'), str(output)] if wasm else [str(output)]
            if name == 'wasm-merge-original-control':
                execute.append('--merge-cache-control')
            elif name == 'wasm-cnv-original-control':
                execute.append('--cnv-density-control')
            result = subprocess.run(execute, cwd=mode, capture_output=True, text=True, timeout=120)
            control = name.endswith('-original-control')
            collision = {'wasm-merge-original-control': MERGE_COLLISION,
                         'wasm-cnv-original-control': CNV_FAILURE}.get(name, COLLISION)
            if control:
                if result.returncode != 1 or result.stdout != collision:
                    raise RuntimeError('Unpatched wasm32 control failed to reproduce expected collision')
            else:
                if result.returncode or result.stdout != EXPECTED:
                    raise RuntimeError(f'{name}: {result.stdout}\n{result.stderr}')
                if baseline is None:
                    baseline = result.stdout
                numeric = json.loads((mode / 'numeric-results.json').read_text())
                if numeric.get('schema') != 1 or numeric.get('count') != 880 or len(numeric.get('cases', [])) != 880 or numeric.get('qualityDigest') != NUMERIC_DIGEST:
                    raise RuntimeError('Unexpected CNV numeric matrix output')
                if numeric_baseline is None:
                    numeric_baseline = numeric
                if numeric != numeric_baseline:
                    raise RuntimeError(name + ' CNV QUAL/GQ matrix diverged from original native')
                if result.stdout != baseline:
                    raise RuntimeError(f'{name} diverged from original native64:\n{baseline}{result.stdout}')
            retained = report_directory / name
            retained.mkdir()
            shutil.copy2(output, retained / output.name)
            shutil.copy2(mode / 'identity-functions.h', retained / 'identity-functions.h')
            shutil.copy2(mode / 'merge-cache-key.h', retained / 'merge-cache-key.h')
            shutil.copy2(mode / 'cnv-functions.h', retained / 'cnv-functions.h')
            if (mode / 'numeric-results.json').is_file():
                shutil.copy2(mode / 'numeric-results.json', retained / 'numeric-results.json')
            if source == patched:
                shutil.copy2(source / 'src/read_identity.h', retained / 'read_identity.h')
            (retained / 'compile-command.json').write_text(json.dumps(command, indent=2) + '\n')
            (retained / 'compile-stdout.txt').write_text(compiled.stdout)
            (retained / 'compile-stderr.txt').write_text(compiled.stderr)
            (retained / 'stdout.txt').write_text(result.stdout)
            (retained / 'stderr.txt').write_text(result.stderr)
            execution = {'exitCode': result.returncode, 'stdout': result.stdout,
                         'stderr': result.stderr, 'expectedFailure': control,
                         'command': execute}
            (retained / 'command-result.json').write_text(json.dumps(execution, indent=2, sort_keys=True) + '\n')
            execution['artifacts'] = {p.name: sha(p) for p in sorted(retained.iterdir())}
            execution['artifactBytes'] = {p.name: p.stat().st_size for p in sorted(retained.iterdir())}
            report['executions'][name] = execution
            print(name + ': ' + result.stdout.strip(), flush=True)
    if sha(build_manifest) != manifest_digest:
        raise RuntimeError('Delly build manifest changed during identity regression')
    report['status'] = 'passed'
    destination = ROOT / 'reports/delly/identity/summary.json'
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    main()
