import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import pytest
from tools import release_candidate as release


def run_git(root, *args):
    return subprocess.check_output(['git','-C',str(root),*args],text=True).strip()


@pytest.fixture
def fixture_source(tmp_path):
    source = tmp_path/'base';source.mkdir()
    run_git(source,'init')
    files = {
        'src/petrol_station_app/version.json':json.dumps({'version':'3.2.0-beta.1','windows_file_version':'3.2.0.1','channel':'beta'}),
        'installer/PetrolStationApp.iss':'#define MyAppVersion "3.2.0-beta.1"\nVersionInfoVersion=3.2.0.1\n',
        'frontend/example.js':'export const version = 1;\n',
        '.gitignore':'__pycache__/\n',
    }
    for name,text in files.items():
        p=source/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text)
    (source/'SOURCE_MANIFEST.json').write_text(json.dumps({'files':{n:sha256((source/n).read_bytes()).hexdigest() for n in files}}))
    run_git(source,'add','.')
    run_git(source,'-c','user.name=Test','-c','user.email=test@local.invalid','commit','-m','base')
    bundle=tmp_path/'base.bundle';run_git(source,'bundle','create',str(bundle),'--all')
    return source,bundle


def test_freeze_restores_exact_changed_source_and_refuses_output_reuse(fixture_source,tmp_path):
    source,bundle=fixture_source
    p=source/'src/petrol_station_app/version.json'
    p.write_text(json.dumps({'version':'3.2.0-beta.2','windows_file_version':'3.2.0.2','channel':'beta'}))
    release.sync_version(source)
    (source/'frontend/example.js').write_text('export const version = 2;\n')
    changes=tmp_path/'changes.json';changes.write_text(json.dumps({'files':['src/petrol_station_app/version.json','installer/PetrolStationApp.iss','frontend/example.js']}))
    args=argparse.Namespace(workspace=source,base_bundle=bundle,changes=changes,output=tmp_path/'frozen',version='3.2.0-beta.2',message='change')
    release.freeze(args)
    record=json.loads((args.output/'source.json').read_text())
    assert record['source_restore_verified'] and not record['installed']
    assert release.check_source(args.output/'restored',args.version)['version']==args.version
    assert run_git(source,'diff','--name-only')  # working copy not committed/reset
    with pytest.raises(FileExistsError): release.freeze(args)
    (args.output/'source/frontend/example.js').write_text('changed after freeze')
    with pytest.raises(ValueError,match='modified'):release.check_source(args.output/'source',args.version)


@pytest.mark.parametrize('name',['../escape.py','.git/config','runtime/data.db','data/customer.xlsx','secret.key','photo.jpg','screenshot.png','src/petrol_station_app/static/assets/customer.xlsx','__pycache__/x.pyc','datasets/store.py','active-dataset.json'])
def test_freeze_does_not_copy_escaped_or_business_payload(tmp_path,name):
    with pytest.raises(ValueError): release.source_file(tmp_path,name)


def test_freeze_allows_product_icons_but_not_external_symlinks(tmp_path):
    name = 'src/petrol_station_app/static/assets/home/icon.png'
    assert release.source_file(tmp_path, name) == tmp_path/name
    target = tmp_path/name
    target.parent.mkdir(parents=True)
    target.symlink_to('/tmp/external-icon.png')
    with pytest.raises(ValueError, match='escapes'):
        release.source_file(tmp_path, name)


def test_check_rejects_untracked_files_and_wrong_version(fixture_source):
    source,_=fixture_source
    with pytest.raises(ValueError,match='version'):release.check_source(source,'9.0.0')
    (source/'extra.py').write_text('untracked')
    with pytest.raises(ValueError,match='untracked'):release.check_source(source,'3.2.0-beta.1')


def test_windows_release_check_ignores_mode_only_but_rejects_content_changes(fixture_source):
    source,_=fixture_source
    path=source/'frontend/example.js'
    path.chmod(0o755)
    assert release.check_source(source,'3.2.0-beta.1')['version']=='3.2.0-beta.1'
    path.write_text('changed content')
    with pytest.raises(ValueError):release.check_source(source,'3.2.0-beta.1')
