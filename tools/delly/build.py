#!/usr/bin/env python3
"""Build pinned Delly with pristine native, portable native and WASM references."""
import argparse
import concurrent.futures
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
TOOL = ROOT / 'tools/delly'
DIST = ROOT / 'dist/delly'
LOCK = json.loads((TOOL / 'sources.lock.json').read_text())
JOBS = int(os.environ.get('JOBS', '2'))


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inputs():
    paths = [ROOT / 'scripts/build-delly.sh', *TOOL.rglob('*')]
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
            run(['curl', '--fail', '--location', '--retry', '3', '--max-time', '600',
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


def flags(kind):
    return ['-O2', '-ffp-contract=off', '-ffunction-sections', '-fdata-sections',
            '-D_FILE_OFFSET_BITS=64', '-D_LARGEFILE_SOURCE']


def environment(kind, work):
    temporary = work / 'tmp'
    temporary.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, 'TMPDIR': str(temporary), 'LC_ALL': 'C', 'TZ': 'UTC'}
    if kind == 'wasm':
        env.update(CC='emcc', CXX='em++', AR='emar', RANLIB='emranlib', NM='emnm')
    else:
        env.update(CC=env.get('CC', 'cc'), CXX=env.get('CXX', 'c++'),
                   AR=env.get('AR', 'ar'), RANLIB=env.get('RANLIB', 'ranlib'), NM=env.get('NM', 'nm'))
    return env


def configure(source, arguments, env, kind):
    host = ['--host=wasm32-unknown-emscripten'] if kind == 'wasm' else []
    run([source / 'configure', *host, *arguments], cwd=source, env=env)


def dependencies(kind, work, archives, boost, env):
    prefix = work / 'prefix'
    (prefix / 'include').mkdir(parents=True)
    (prefix / 'lib').mkdir()
    build_env = {**env, 'CFLAGS': shlex.join(flags(kind))}
    zlib = work / 'zlib'
    extract(archives['zlib'], zlib)
    run([zlib / 'configure', '--static', '--prefix=' + str(prefix)], cwd=zlib, env=build_env)
    run(['make', '-j' + str(JOBS)], cwd=zlib, env=build_env)
    run(['make', 'install'], cwd=zlib, env=build_env)
    bzip2 = work / 'bzip2'
    extract(archives['bzip2'], bzip2)
    run(['make', '-j' + str(JOBS), 'libbz2.a', 'CC=' + env['CC'], 'AR=' + env['AR'],
         'RANLIB=' + env['RANLIB'], 'CFLAGS=' + shlex.join(flags(kind))], cwd=bzip2, env=env)
    shutil.copyfile(bzip2 / 'libbz2.a', prefix / 'lib/libbz2.a')
    shutil.copyfile(bzip2 / 'bzlib.h', prefix / 'include/bzlib.h')
    xz = work / 'xz'
    extract(archives['xz'], xz)
    configure(xz, ['--disable-shared', '--disable-xz', '--disable-xzdec', '--disable-lzmadec',
                   '--disable-lzmainfo', '--disable-nls', '--disable-scripts', '--disable-doc',
                   '--disable-threads', '--prefix=' + str(prefix)], build_env, kind)
    run(['make', '-j' + str(JOBS)], cwd=xz, env=build_env)
    run(['make', 'install'], cwd=xz, env=build_env)
    hts = work / 'htslib'
    extract(archives['htslib'], hts)
    build_env.update(CPPFLAGS='-I' + str(prefix / 'include'),
                     LDFLAGS='-L' + str(prefix / 'lib'),
                     PKG_CONFIG_LIBDIR=str(prefix / 'lib/pkgconfig'))
    configure(hts, ['--disable-libcurl', '--disable-s3', '--disable-gcs', '--disable-plugins',
                    '--without-libdeflate'], build_env, kind)
    run(['make', '-j' + str(JOBS), 'lib-static'], cwd=hts, env=build_env)

    # Build the upstream Boost translation units needed by Delly. Compression
    # formats used directly by Delly are gzip/zlib; HTSlib separately retains
    # its complete BAM, CRAM, VCF and BCF codec implementations.
    sources = {
        'filesystem': ['codecvt_error_category', 'exception', 'directory', 'operations', 'path',
                       'path_traits', 'portability', 'unique_path', 'utf8_codecvt_facet'],
        'program_options': ['cmdline', 'config_file', 'options_description', 'parsers', 'variables_map',
                            'value_semantic', 'positional_options', 'utf8_codecvt_facet', 'convert', 'winmain', 'split'],
        'iostreams': ['file_descriptor', 'mapped_file', 'zlib', 'gzip'],
        'date_time': ['gregorian/greg_month'],
    }
    cxxflags = [*flags(kind), '-std=c++17', '-fexceptions', '-I' + str(boost),
                '-I' + str(prefix / 'include'), '-DBOOST_ALL_NO_LIB', '-DBOOST_FILESYSTEM_STATIC_LINK']
    cxxflags += ['-DBOOST_FILESYSTEM_SINGLE_THREADED'] if kind == 'wasm' else ['-DBOOST_FILESYSTEM_NO_CXX20_ATOMIC_REF']
    jobs = []
    for library, files in sources.items():
        output = work / 'boost-objects' / library
        output.mkdir(parents=True)
        for name in files:
            src = boost / 'libs' / library / 'src' / (name + '.cpp')
            obj = output / (name.replace('/', '_') + '.o')
            extra = ['-DBOOST_FILESYSTEM_SOURCE'] if library == 'filesystem' else []
            extra += ['-DBOOST_IOSTREAMS_USE_DEPRECATED'] if library == 'iostreams' else []
            extra += ['-DDATE_TIME_INLINE'] if library == 'date_time' else []
            jobs.append((library, obj, [env['CXX'], *cxxflags, *extra, '-c', src, '-o', obj]))
    with concurrent.futures.ThreadPoolExecutor(max_workers=JOBS) as pool:
        list(pool.map(lambda job: run(job[2], env=env), jobs))
    for library in sources:
        run([env['AR'], 'rcs', prefix / 'lib' / ('libboost_' + library + '.a'),
             *[obj for name, obj, command in jobs if name == library]], env=env)
    return prefix, hts


def build(kind, work, archives, boost, prefix, hts, env):
    source = work / 'source'
    extract(archives['delly'], source)
    compiler = subprocess.check_output([env['CXX'], '--version'], env=env, text=True).splitlines()[0]
    if kind == 'wasm' and LOCK['emscripten'] not in compiler:
        raise RuntimeError('Expected Emscripten ' + LOCK['emscripten'] + ', got ' + compiler)
    if kind != 'native':
        for name in ('browser.patch', 'identity.patch', 'merge-cache.patch', 'cnv-phred.patch'):
            run(['patch', '--batch', '--fuzz=0', '-p1', '-i', TOOL / name], cwd=source, env=env)
    cxxflags = [*flags(kind), '-std=c++17', '-fexceptions', '-DNDEBUG', '-fno-strict-aliasing',
                '-fno-tree-vectorize', '-DBOOST_ALL_NO_LIB', '-DBOOST_FILESYSTEM_STATIC_LINK',
                '-Wno-unknown-pragmas', '-isystem', boost, '-isystem', hts, '-isystem', prefix / 'include']
    if kind == 'native':
        cxxflags += ['-pthread']
    output = source / ('delly.mjs' if kind == 'wasm' else 'delly')
    libraries = [prefix / 'lib' / ('libboost_' + name + '.a')
                 for name in ('iostreams', 'filesystem', 'program_options', 'date_time')]
    libraries += [hts / 'libhts.a', prefix / 'lib/liblzma.a', prefix / 'lib/libbz2.a', prefix / 'lib/libz.a', '-lm']
    if kind == 'wasm':
        pre = work / 'pre.js'
        pre.write_text('Module["thisProgram"] = Module["thisProgram"] || "delly";\n')
        link = ['-sMODULARIZE=1', '-sEXPORT_ES6=1', '-sEXPORT_NAME=createDelly',
                '-sINVOKE_RUN=0', '-sEXPORTED_RUNTIME_METHODS=FS,callMain',
                '-sINCOMING_MODULE_JS_API=preRun,noInitialRun,stdin,stdout,stderr,onExit,quit,locateFile,wasmBinary,print,printErr,onAbort,thisProgram',
                '-sENVIRONMENT=web,worker,node', '-sALLOW_MEMORY_GROWTH=1', '-sABORTING_MALLOC=1',
                '-sINITIAL_MEMORY=67108864', '-sMAXIMUM_MEMORY=2147483648', '-sSTACK_SIZE=8388608',
                '-sEXIT_RUNTIME=1', '-sFORCE_FILESYSTEM=1', '-Wl,--fatal-warnings', '--pre-js', pre]
    else:
        link = ['-Wl,--gc-sections', '-pthread']
    run([env['CXX'], *cxxflags, source / 'src/delly.cpp', source / 'src/edlib.cpp',
         '-o', output, *libraries, *link], env=env)
    return output, compiler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('all', 'native', 'patched-native', 'wasm'), nargs='?', default='all')
    mode = parser.parse_args().mode
    before = inputs()
    specs = {'delly': LOCK, **LOCK['dependencies']}
    archives = {name: archive(spec) for name, spec in specs.items()}
    work = Path(os.environ.get('DELLY_BUILD_ROOT', str(ROOT / 'build/delly'))).resolve() / uuid.uuid4().hex
    boost = work / 'boost'
    extract(archives['boost'], boost)
    built, dependencies_built = {}, {}
    for kind in ('native', 'patched-native', 'wasm'):
        if mode not in ('all', kind):
            continue
        env = environment(kind, work)
        dep_kind = 'wasm' if kind == 'wasm' else 'native'
        if dep_kind not in dependencies_built:
            dependencies_built[dep_kind] = dependencies(dep_kind, work / (dep_kind + '-deps'), archives, boost, env)
        prefix, hts = dependencies_built[dep_kind]
        executable, compiler = build(kind, work / kind, archives, boost, prefix, hts, env)
        if inputs() != before:
            raise RuntimeError('Build inputs changed during compilation; rerun for a consistent manifest')
        if kind != 'wasm':
            target = ROOT / 'build' / kind / 'delly'
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(executable, target)
        built[kind] = executable, compiler
    if 'wasm' not in built:
        return
    executable, compiler = built['wasm']
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    for path in (executable, executable.with_suffix('.wasm')):
        shutil.copy2(path, DIST / path.name)
    (DIST / 'sources').mkdir()
    for path in archives.values():
        shutil.copy2(path, DIST / 'sources' / path.name)
    (DIST / 'notices').mkdir()
    archive_by_name = {path.name: path for path in archives.values()}
    for name in LOCK['requiredNotices']:
        notice = LOCK.get('noticeSources', {}).get(name)
        if notice:
            with tarfile.open(archive_by_name[notice['archive']]) as bundle:
                content = bundle.extractfile(notice['path']).read()
            (DIST / 'notices' / name).write_bytes(content)
        else:
            shutil.copy2(TOOL / name, DIST / 'notices' / name)
    manifest = {'schema': 1, 'tool': 'delly', 'version': LOCK['version'], 'revision': LOCK['revision'],
                'compiler': compiler, 'inputs': before, 'programs': LOCK['programs'], 'sourcePatched': True,
                'assets': {p.relative_to(DIST).as_posix(): sha(p) for p in sorted(DIST.rglob('*')) if p.is_file()},
                'nativeFiles': {}}
    for kind in ('native', 'patched-native'):
        path = ROOT / 'build' / kind / 'delly'
        if path.is_file():
            manifest['nativeFiles'][kind] = {'delly': sha(path)}
    (DIST / 'build-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    main()
