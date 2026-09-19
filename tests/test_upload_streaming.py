from __future__ import annotations

import asyncio
from hashlib import sha256
from pathlib import Path

from petrol_station_app.routers import imports as app_module


class ChunkedUpload:
    def __init__(self, content: bytes, fail_after: int | None = None):
        self.content = content
        self.offset = 0
        self.read_sizes: list[int] = []
        self.fail_after = fail_after

    async def read(self, size: int) -> bytes:
        assert size == app_module.UPLOAD_CHUNK_SIZE
        self.read_sizes.append(size)
        if self.fail_after is not None and self.offset >= self.fail_after:
            raise OSError("simulated upload interruption")
        chunk = self.content[self.offset:self.offset + size]
        self.offset += len(chunk)
        return chunk


def test_upload_spooling_reads_fixed_chunks_and_hashes_incrementally(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "uploads_dir", lambda: Path(tmp_path) / "uploads")
    content = b"a" * (app_module.UPLOAD_CHUNK_SIZE * 2 + 17)
    upload = ChunkedUpload(content)

    path, digest, byte_count = asyncio.run(app_module._spool_upload(upload, ".xlsx"))

    assert len(upload.read_sizes) == 4  # three data chunks plus EOF
    assert byte_count == len(content)
    assert digest == sha256(content).hexdigest()
    assert path.read_bytes() == content


def test_interrupted_upload_removes_partial_spool_file(tmp_path, monkeypatch):
    upload_root = Path(tmp_path) / "uploads"
    monkeypatch.setattr(app_module, "uploads_dir", lambda: upload_root)
    upload = ChunkedUpload(b"a" * (app_module.UPLOAD_CHUNK_SIZE * 2), fail_after=app_module.UPLOAD_CHUNK_SIZE)

    try:
        asyncio.run(app_module._spool_upload(upload, ".xlsx"))
    except OSError as exc:
        assert "interruption" in str(exc)
    else:
        raise AssertionError("中断上传必须失败")

    assert list((upload_root / "tmp").iterdir()) == []
