"""Parameterised, immutable source freeze and Win11 build. Never installs software.

Run --help for subcommands. Each output directory must be new. Local bundles
may retain local-only history; this tool never pushes them to GitHub.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.sync_version import sync_version


def digest(path):
    result = sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''): result.update(chunk)
    return result.hexdigest()


def write_json(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def git(source, *args):
    # Windows reads a WSL checkout with different executable-bit and global
    # CRLF defaults. Content hashes below remain authoritative; these scoped
    # settings do not modify the checkout or the user's global Git config.
    return subprocess.check_output(['git', '-c', 'core.filemode=false', '-c', 'core.autocrlf=false',
                                    '-C', str(source), *args], text=True).strip()


def source_file(source, relative):
    path = Path(relative)
    if path.is_absolute() or '..' in path.parts or '.git' in path.parts:
        raise ValueError(f'Invalid source path: {relative}')
    candidate = (source / path).resolve()
    if source.resolve() not in candidate.parents:
        raise ValueError(f'Source path escapes workspace: {relative}')
    # Customer input/output and secrets do not belong in a source changes list.
    ui_png = ((path.parts[:4] == ('src', 'petrol_station_app', 'static', 'assets')
               or path.parts[:2] == ('installer', 'assets'))
              and path.suffix.lower() == '.png')
    if (path.suffix.lower() in {'.db', '.sqlite', '.xlsx', '.xls', '.jpg', '.exe', '.zip', '.pem', '.key', '.pyc'}
            or (path.suffix.lower() == '.png' and not ui_png)
            or path.parts[0] in {'runtime', 'deliverable', 'data', 'datasets', 'archives', '.aws', '.ssh'}
            or path.name in {'active-dataset.json', '.env'} or '__pycache__' in path.parts):
        raise ValueError(f'Not a source change: {relative}')
    return candidate


def check_source(source, version):
    meta = sync_version(source, check=True)
    if meta['version'] != version:
        raise ValueError('Requested version differs from frozen source')
    # Content-level diff works on Windows/WSL shared filesystems as well.
    if git(source, 'diff', 'HEAD', '--name-only'):
        raise ValueError('Frozen source has modified tracked files')
    if git(source, 'ls-files', '--others', '--exclude-standard'):
        raise ValueError('Frozen source contains untracked files')
    manifest = json.loads((source / 'SOURCE_MANIFEST.json').read_text(encoding='utf-8'))
    for name, expected in manifest['files'].items():
        path = source / name
        if not path.is_file() or digest(path) != expected:
            raise ValueError(f'Frozen source hash mismatch: {name}')
    return meta


def freeze(args):
    changes = json.loads(args.changes.read_text(encoding='utf-8'))
    files, deleted = changes['files'], changes.get('deleted', [])
    if len(set(files + deleted)) != len(files + deleted): raise ValueError('Duplicate change paths')
    for name in files: source_file(args.workspace, name).stat()
    for name in deleted: source_file(args.workspace, name)
    if sync_version(args.workspace, check=True)['version'] != args.version: raise ValueError('Version mismatch')
    args.output.mkdir(parents=True, exist_ok=False)
    source = args.output / 'source'
    subprocess.run(['git', 'clone', str(args.base_bundle.resolve()), str(source)], check=True)
    previous = git(source, 'rev-parse', 'HEAD')
    tag = 'v' + args.version
    if git(source, 'tag', '--list', tag): raise ValueError('Version tag already exists; choose a new version')
    manifest = json.loads((source / 'SOURCE_MANIFEST.json').read_text(encoding='utf-8'))
    for name in deleted:
        (source / name).unlink()
        manifest['files'].pop(name, None)
    for name in files:
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_file(args.workspace, name), target)
        manifest['files'][name] = digest(target)
    manifest.update(version=args.version, parent_commit=previous)
    (source / 'SOURCE_MANIFEST.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    git(source, 'add', '--', *files, *deleted, 'SOURCE_MANIFEST.json')
    git(source, '-c', 'user.name=Codex', '-c', 'user.email=codex@local.invalid', 'commit', '-m', args.message)
    git(source, 'tag', tag)
    check_source(source, args.version)
    bundle = args.output / (args.version + '.bundle')
    git(source, 'bundle', 'create', str(bundle.resolve()), '--all')
    restored = args.output / 'restored'
    subprocess.run(['git', 'clone', str(bundle.resolve()), str(restored)], check=True)
    check_source(restored, args.version)
    record = {'version':args.version, 'tag':tag, 'source_commit':git(source, 'rev-parse', 'HEAD'),
              'parent_commit':previous, 'workspace':str(args.workspace.resolve()),
              'files':files, 'deleted':deleted, 'bundle':str(bundle.resolve()), 'bundle_sha256':digest(bundle),
              'source_restore_verified':True, 'installed':False, 'rollback_exercised':False,
              'created_at':datetime.now(timezone.utc).isoformat()}
    write_json(args.output / 'source.json', record)
    print(json.dumps(record, ensure_ascii=False))


def build_win11(args):
    if os.name != 'nt' or struct.calcsize('P') != 8:
        raise ValueError('build-win11 must run under Windows x64 Python')
    if args.tool_path:
        os.environ['PATH'] = os.pathsep.join(args.tool_path) + os.pathsep + os.environ['PATH']
    source = args.source.resolve()
    meta = check_source(source, args.version)
    if not args.compiler.is_file(): raise ValueError('Inno Setup compiler not found')
    args.output.mkdir(parents=True, exist_ok=False)
    output = args.output.resolve()
    artifacts = output / 'artifacts'
    environment = {'python':sys.version, 'bits':64, 'source_commit':git(source,'rev-parse','HEAD'),
                   'packages':{d.metadata['Name']:d.version for d in importlib.metadata.distributions()},
                   'dependency_files':{name:digest(source/name) for name in ('requirements.txt','package.json','package-lock.json')}}
    write_json(output / 'environment.json', environment)
    (output / 'requirements-resolved.txt').write_text('\n'.join(k+'=='+v for k,v in sorted(environment['packages'].items()))+'\n', encoding='utf-8')
    env = dict(os.environ, PETROL_SKIP_FRONTEND_BUILD='1', PYTHONPATH=str(source/'src'),
               PETROL_DELIVERY_DIR=str(artifacts), PETROL_BUILD_DIR=str(output/'work'), PETROL_STATION_HOME=str(output/'isolated-home'))
    env.pop('PETROL_BUILD_ID', None)
    with (output / 'build.log').open('x', encoding='utf-8') as log:
        subprocess.run([sys.executable,'build_exe.py'], cwd=source, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
        recipe = (source/'installer/PetrolStationApp.iss').read_text(encoding='utf-8')
        old_output, old_source = 'OutputDir=..\\deliverable', 'Source: "..\\deliverable\\PetrolStationApp\\*"'
        if recipe.count(old_output) != 1 or recipe.count(old_source) != 1: raise ValueError('Installer recipe layout changed')
        recipe = recipe.replace(old_output, 'OutputDir='+str(artifacts)).replace(old_source, 'Source: "'+str(artifacts/'PetrolStationApp')+'\\*"')
        # The generated recipe lives in the build directory; its icon must
        # still resolve against the immutable source installer directory.
        recipe = recipe.replace('SetupIconFile=assets\\app-icon.ico',
                                'SetupIconFile='+str(source/'installer/assets/app-icon.ico'))
        target = output/'PetrolStationApp.iss'; target.write_text(recipe, encoding='utf-8')
        subprocess.run([str(args.compiler), str(target)], cwd=source, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
    bundled = artifacts/'PetrolStationApp/_internal/petrol_station_app'
    if json.loads((bundled/'version.json').read_text(encoding='utf-8')) != meta: raise ValueError('Embedded version mismatch')
    static = source/'src/petrol_station_app/static'
    for item in static.rglob('*'):
        relative = item.relative_to(static)
        if item.is_file() and digest(item) != digest(bundled/'static'/relative): raise ValueError('Static asset mismatch: '+str(relative))
    from build_exe import pe_machine
    for item in (artifacts/'PetrolStationApp').rglob('*'):
        if item.suffix.lower() in {'.exe','.dll','.pyd'} and pe_machine(item) != 0x8664: raise ValueError('Non-x64 binary: '+str(item))
    package = artifacts/'PetrolStationApp.zip'
    with zipfile.ZipFile(package) as archive:
        if archive.testzip(): raise ValueError('Corrupt ZIP')
        for item in (artifacts/'PetrolStationApp').rglob('*'):
            if item.is_file() and sha256(archive.read(item.relative_to(artifacts).as_posix())).hexdigest() != digest(item):
                raise ValueError('ZIP content mismatch: '+str(item))
    check_source(source, args.version)
    record = {**environment, 'version':args.version, 'build_id':(bundled/'static/_build_id').read_text().strip(),
              'platform':'Windows 11 x64', 'artifacts':{p.name:{'sha256':digest(p),'size':p.stat().st_size} for p in (package, artifacts/('PetrolStationApp-Setup-'+args.version+'.exe'))},
              'embedded_resources_verified':True, 'runtime_identity_verified':False,
              'installed':False, 'customer_360_acceptance':'pending', 'rollback_exercised':False}
    write_json(output/'package.json', record)
    print(json.dumps(record, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='command', required=True)
    freeze_parser = subs.add_parser('freeze')
    for name in ('workspace','base-bundle','changes','output'): freeze_parser.add_argument('--'+name, type=Path, required=True)
    freeze_parser.add_argument('--version', required=True); freeze_parser.add_argument('--message', required=True)
    freeze_parser.set_defaults(run=freeze)
    check = subs.add_parser('check')
    check.add_argument('--source',type=Path,required=True); check.add_argument('--version',required=True)
    check.set_defaults(run=lambda args: print(json.dumps(check_source(args.source,args.version))))
    build = subs.add_parser('build-win11')
    for name in ('source','output','compiler'): build.add_argument('--'+name,type=Path,required=True)
    build.add_argument('--version',required=True); build.add_argument('--tool-path',action='append',default=[])
    build.set_defaults(run=build_win11)
    args = parser.parse_args(); args.run(args)


if __name__ == '__main__': main()
