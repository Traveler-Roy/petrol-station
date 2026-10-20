"""OS-held instance lock, released even if a launcher crashes."""
from __future__ import annotations

import json
import os
from hashlib import sha256

from .paths import runtime_dir


class DesktopInstance:
    def __init__(self, build_id, base_port):
        key = sha256((build_id + ":" + str(base_port)).encode()).hexdigest()[:24]
        directory = runtime_dir()
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / ("desktop-instance-" + key + ".json")
        self.file = (directory / ("desktop-instance-" + key + ".lock")).open("a+b")
        self.owned = False

    def acquire(self):
        if self.owned:
            return True
        try:
            self.file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        self.owned = True
        return True

    def publish(self, port, ready=False):
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"pid": os.getpid(), "port": port, "ready": ready}),
                             encoding="utf-8")
        os.replace(str(temporary), str(self.path))

    def read(self):
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
            if (isinstance(value, dict) and isinstance(value.get("port"), int)
                    and 0 < value["port"] < 65536):
                return value
        except (OSError, ValueError):
            pass
        return {}

    def close(self):
        if self.owned:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
        self.file.close()
        self.owned = False
