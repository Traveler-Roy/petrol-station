"""Read the release identity shipped with this program, independently of user data."""
from __future__ import annotations

import json
from pathlib import Path
from .paths import bundled_resource_dir


def read_release_version(path: Path | None = None) -> dict:
    try:
        value = json.loads((path or bundled_resource_dir('version.json')).read_text(encoding='utf-8'))
        if not isinstance(value, dict) or any(not isinstance(value.get(key), str) or not value[key].strip()
                                             for key in ('version', 'windows_file_version', 'channel')):
            raise ValueError('Invalid release identity')
        return {key:value[key].strip() for key in ('version', 'windows_file_version', 'channel')}
    except (OSError, ValueError, TypeError):
        return dict(version=None, windows_file_version=None, channel=None)


RELEASE_VERSION = read_release_version()
