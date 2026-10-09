"""文件身份计算：SHA-256、大小+哈希对、文件签名（启动记忆化用）。"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path


def file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_identity(path: Path) -> tuple[int, str]:
    """Registered identity of a report file: (size, sha256); missing file is (-1, "")."""
    if not path.is_file():
        return -1, ""
    return path.stat().st_size, file_sha256(path)


def file_signature(path: Path) -> tuple[int, int, int] | None:
    """Process-local change signature (mtime_ns, size, ino) for memoized initialization."""
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return (stat.st_mtime_ns, stat.st_size, stat.st_ino)
