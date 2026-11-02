"""Sync/check the Win11 installer against the program's single version source."""
from pathlib import Path
import argparse
import json
import re


def release_metadata(root: Path) -> dict:
    value = json.loads((root/'src/petrol_station_app/version.json').read_text(encoding='utf-8'))
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?', value['version']):
        raise ValueError('version.json 软件版本格式不正确')
    parts = value['windows_file_version'].split('.')
    if len(parts) != 4 or any(not p.isdigit() or int(p) > 65535 for p in parts):
        raise ValueError('version.json Windows文件版本需为四段0至65535的数字')
    if '.'.join(parts[:3]) != value['version'].split('-')[0]:
        raise ValueError('Windows文件版本的前三段必须与软件版本一致')
    if not value.get('channel'):
        raise ValueError('version.json 缺少发布通道')
    return value


def sync_version(root: Path, *, check: bool = False) -> dict:
    value = release_metadata(root)
    path = root/'installer/PetrolStationApp.iss'
    text = path.read_text(encoding='utf-8')
    display = re.findall(r'^#define MyAppVersion "([^"]+)"$', text, re.M)
    numeric = re.findall(r'^VersionInfoVersion=(.+)$', text, re.M)
    if len(display) != 1 or len(numeric) != 1:
        raise ValueError('Win11安装脚本版本字段缺失或重复')
    if check:
        if display[0] != value['version'] or numeric[0] != value['windows_file_version']:
            raise ValueError('安装包版本与version.json不一致；请运行 python tools/sync_version.py')
    else:
        text = re.sub(r'^#define MyAppVersion "[^"]+"$', '#define MyAppVersion "'+value['version']+'"', text, flags=re.M)
        text = re.sub(r'^VersionInfoVersion=.+$', 'VersionInfoVersion='+value['windows_file_version'], text, flags=re.M)
        path.write_text(text, encoding='utf-8')
    return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    print(json.dumps(sync_version(Path(__file__).resolve().parents[1], check=args.check), ensure_ascii=False))
