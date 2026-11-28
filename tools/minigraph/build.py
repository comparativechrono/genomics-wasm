#!/usr/bin/env python3
"""Build pinned minigraph with native reference and checked WASM provenance."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tarfile
import uuid

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / 'tools/minigraph'
DIST = ROOT / 'dist/minigraph'
LOCK = json.loads((TOOL / 'sources.lock.json').read_text())
JOBS = int(os.environ.get('JOBS', '2'))


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inputs():
    paths = [ROOT / 'scripts/build-minigraph.sh', *TOOL.rglob('*')]
    return {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted(paths)
            if p.is_file() and '__pycache__' not in p.parts and p.suffix not in ('.pyc', '.pyo')}


def run(command, *, cwd=None, env=None):
    print('+ ' + shlex.join(map(str, command)), flush=True)
    subprocess.run(list(map(str, command)), cwd=cwd, env=env, check=True)


def archive(spec):
    target = ROOT / 'build/downloads' / spec['archive']
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        saved = DIST / 'sources' / spec['archive']
        if saved.is_file():
            shutil.copyfile(saved, target)
        else:
            temporary = target.with_suffix('.partial')
            run(['curl', '--fail', '--location', '--retry', '3', '--max-time', '300',
                 spec['url'], '-o', temporary])
            if sha(temporary) != spec['sha256']:
                raise RuntimeError('Source archive checksum mismatch: ' + spec['archive'])
            temporary.replace(target)
    if sha(target) != spec['sha256']:
        raise RuntimeError('Source archive checksum mismatch: ' + spec['archive'])
    return target


def extract(archive_path, destination):
    destination.mkdir(parents=True)
    with tarfile.open(archive_path) as bundle:
        roots = {m.name.split('/')[0] for m in bundle.getmembers() if m.name.strip('/')}
        if len(roots) != 1:
            raise RuntimeError('Unexpected archive structure: ' + str(archive_path))
        prefix = roots.pop() + '/'
        for member in bundle.getmembers():
            if not member.name.startswith(prefix) or member.name == prefix:
                continue
            member.name = member.name[len(prefix):]
            bundle.extract(member, destination, filter='data')


def build(kind, work, archives, env):
    directory = work / kind
    source, zlib = directory / 'source', directory / 'zlib'
    extract(archives[0], source)
    extract(archives[1], zlib)
    wasm = kind == 'wasm'
    cc = 'emcc' if wasm else env.get('CC', 'cc')
    ar = 'emar' if wasm else env.get('AR', 'ar')
    ranlib = 'emranlib' if wasm else env.get('RANLIB', 'ranlib')
    compiler = subprocess.check_output(shlex.split(cc) + ['--version'], env=env, text=True).splitlines()[0]
    if wasm and LOCK['emscripten'] not in compiler:
        raise RuntimeError('Expected Emscripten ' + LOCK['emscripten'])
    zenv = {**env, 'CC': cc, 'AR': ar, 'RANLIB': ranlib, 'CFLAGS': '-O3'}
    run(['./configure', '--static', '--prefix=' + str(directory / 'zlib-prefix')], cwd=zlib, env=zenv)
    run(['make', '-j' + str(JOBS)], cwd=zlib, env=zenv)
    run(['make', 'install'], cwd=zlib, env=zenv)
    flags = '-O3 -Wall -Wno-unused-function -std=c99 -ffp-contract=off'
    flags += ' -msimd128' if wasm else ' -msse4'
    libraries = str(directory / 'zlib-prefix/lib/libz.a') + ' -lm'
    if kind == 'native':
        libraries += ' -lpthread'
    else:
        with (TOOL / 'browser.patch').open('rb') as patch:
            subprocess.run(['patch', '--batch', '--forward', '-p1'], cwd=source, stdin=patch, check=True, env=env)
        shutil.copy2(TOOL / 'port.h', source / 'port.h')
        flags += ' -Werror=format -include port.h'
    if wasm:
        pre = directory / 'pre.js'
        pre.write_text('Module["thisProgram"] = Module["thisProgram"] || "minigraph";\n')
        link = ['-sMODULARIZE=1', '-sEXPORT_ES6=1', '-sEXPORT_NAME=createMinigraph',
                '-sINVOKE_RUN=0', '-sEXPORTED_RUNTIME_METHODS=FS,callMain',
                '-sINCOMING_MODULE_JS_API=preRun,noInitialRun,stdin,stdout,stderr,onExit,quit,locateFile,wasmBinary,print,printErr,onAbort,thisProgram',
                '-sENVIRONMENT=web,worker,node', '-sALLOW_MEMORY_GROWTH=1',
                '-sABORTING_MALLOC=1', '-sINITIAL_MEMORY=67108864',
                '-sMAXIMUM_MEMORY=2147483648', '-sSTACK_SIZE=8388608',
                '-sEXIT_RUNTIME=1', '-sFORCE_FILESYSTEM=1', '-Wl,--fatal-warnings',
                '--pre-js', str(pre)]
        makefile = source / 'Makefile'
        text = makefile.read_text()
        old = '$(CC) $(CFLAGS) $^ -o $@ $(LIBS)'
        if text.count(old) != 1:
            raise RuntimeError('Upstream link rule changed')
        makefile.write_text(text.replace(old, '$(CC) $(CFLAGS) $^ -o $@.mjs $(LDFLAGS) $(LIBS)'))
    else:
        link = []
    run(['make', '-j' + str(JOBS), 'CC=' + cc, 'CFLAGS=' + flags,
         'INCLUDES=-I' + str(directory / 'zlib-prefix/include'),
         'LDFLAGS=' + shlex.join(link), 'LIBS=' + libraries], cwd=source, env=env)
    return source / ('minigraph.mjs' if wasm else 'minigraph'), compiler, zlib


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('all', 'native', 'patched-native', 'wasm'), nargs='?', default='all')
    mode = parser.parse_args().mode
    before = inputs()
    archives = [archive(LOCK), archive(LOCK['dependencies']['zlib'])]
    work = Path(os.environ.get('MINIGRAPH_BUILD_ROOT', str(ROOT / 'build/minigraph'))).resolve() / uuid.uuid4().hex
    (work / 'tmp').mkdir(parents=True)
    env = {**os.environ, 'TMPDIR': str(work / 'tmp')}
    built = {}
    for kind in ('native', 'patched-native', 'wasm'):
        if mode in ('all', kind):
            executable, compiler, zlib = build(kind, work, archives, env)
            if inputs() != before:
                raise RuntimeError('Build inputs changed during compilation; rerun for a consistent manifest')
            if kind != 'wasm':
                target = ROOT / 'build' / kind / 'minigraph'
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(executable, target)
            built[kind] = executable, compiler, zlib
    if 'wasm' not in built:
        return
    executable, compiler, zlib = built['wasm']
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    for path in (executable, executable.with_suffix('.wasm')):
        shutil.copy2(path, DIST / path.name)
    (DIST / 'sources').mkdir()
    for path in archives:
        shutil.copy2(path, DIST / 'sources' / path.name)
    (DIST / 'notices').mkdir()
    for name in LOCK['requiredNotices']:
        path = zlib / 'LICENSE' if name == 'LICENSE.zlib' else TOOL / name
        shutil.copy2(path, DIST / 'notices' / name)
    manifest = {'schema': 1, 'tool': 'minigraph', 'version': LOCK['version'],
                'revision': LOCK['revision'], 'compiler': compiler, 'inputs': before,
                'programs': LOCK['programs'], 'sourcePatched': True,
                'assets': {p.relative_to(DIST).as_posix(): sha(p)
                           for p in sorted(DIST.rglob('*')) if p.is_file()}, 'nativeFiles': {}}
    for kind in ('native', 'patched-native'):
        path = ROOT / 'build' / kind / 'minigraph'
        if path.is_file():
            manifest['nativeFiles'][kind] = {'minigraph': sha(path)}
    (DIST / 'build-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    main()
