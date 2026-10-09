from __future__ import annotations

import asyncio
from hashlib import sha256
from pathlib import Path

import pytest
from fastapi import HTTPException

from petrol_station_app.routers import imports as app_module


class ChunkedUpload:
    def __init__(
        self,
        content: bytes,
        fail_after: int | None = None,
        filename: str = "upload.xlsx",
    ):
        self.content = content
        self.offset = 0
        self.read_sizes: list[int] = []
        self.fail_after = fail_after
        self.filename = filename

    async def read(self, size: int) -> bytes:
        assert size == app_module.UPLOAD_CHUNK_SIZE
        self.read_sizes.append(size)
        if self.fail_after is not None and self.offset >= self.fail_after:
            raise OSError("simulated upload interruption")
        chunk = self.content[self.offset : self.offset + size]
        self.offset += len(chunk)
        return chunk


class CancelledUpload(ChunkedUpload):
    async def read(self, size: int) -> bytes:
        assert size == app_module.UPLOAD_CHUNK_SIZE
        self.read_sizes.append(size)
        raise asyncio.CancelledError("simulated upload cancellation")


def test_upload_spooling_reads_fixed_chunks_and_hashes_incrementally(
    tmp_path, monkeypatch
):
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
    upload = ChunkedUpload(
        b"a" * (app_module.UPLOAD_CHUNK_SIZE * 2),
        fail_after=app_module.UPLOAD_CHUNK_SIZE,
    )

    try:
        asyncio.run(app_module._spool_upload(upload, ".xlsx"))
    except OSError as exc:
        assert "interruption" in str(exc)
    else:
        raise AssertionError("中断上传必须失败")

    assert list((upload_root / "tmp").iterdir()) == []


def test_batch_staging_removes_prior_files_when_the_second_read_fails(
    tmp_path, monkeypatch
):
    upload_root = Path(tmp_path) / "uploads"
    monkeypatch.setattr(app_module, "uploads_dir", lambda: upload_root)
    first = ChunkedUpload(b"first", filename="first.xlsx")
    second = ChunkedUpload(b"second", fail_after=0, filename="second.xlsx")

    with pytest.raises(OSError, match="interruption"):
        asyncio.run(app_module._stage_upload_batch([first, second]))

    assert list((upload_root / "tmp").iterdir()) == []


def test_batch_staging_removes_all_files_when_the_second_read_is_cancelled(
    tmp_path, monkeypatch
):
    upload_root = Path(tmp_path) / "uploads"
    monkeypatch.setattr(app_module, "uploads_dir", lambda: upload_root)
    first = ChunkedUpload(b"first", filename="first.xlsx")
    second = CancelledUpload(b"", filename="second.xlsx")

    with pytest.raises(asyncio.CancelledError, match="cancellation"):
        asyncio.run(app_module._stage_upload_batch([first, second]))

    assert list((upload_root / "tmp").iterdir()) == []


def test_order_import_rejects_invalid_replacement_before_staging(monkeypatch):
    async def unexpected_staging(_files):
        raise AssertionError("参数校验失败时不应暂存上传文件")

    monkeypatch.setattr(app_module, "_stage_upload_batch", unexpected_staging)

    with pytest.raises(HTTPException) as rejected:
        asyncio.run(
            app_module.import_order_files(
                files=[object()],
                station="测试站",
                replace_order_conflicts=True,
                confirm_replacement_impact=False,
                replacement_reason="",
            )
        )

    assert rejected.value.status_code == 422


def test_order_import_resolves_required_station_before_staging(monkeypatch):
    def missing_station(*, require_explicit: bool = False):
        assert require_explicit
        raise HTTPException(status_code=422, detail="请先选择站点。")

    async def unexpected_staging(_files):
        raise AssertionError("站点校验失败时不应暂存上传文件")

    monkeypatch.setattr(app_module, "active_station", missing_station)
    monkeypatch.setattr(app_module, "_stage_upload_batch", unexpected_staging)

    with pytest.raises(HTTPException) as rejected:
        asyncio.run(
            app_module.import_order_files(
                files=[object()],
                station=None,
                replace_order_conflicts=False,
                confirm_replacement_impact=False,
                replacement_reason="",
            )
        )

    assert rejected.value.status_code == 422


@pytest.mark.parametrize(
    ("endpoint", "kwargs"),
    [
        (
            "import_shift_report_files",
            {"files": [object()], "station": None, "business_date": None},
        ),
        (
            "import_customer_references",
            {"files": [object()], "business_date": "2026-09-19"},
        ),
        (
            "smart_import_preview",
            {
                "files": [object()],
                "station": None,
                "expected_business_date": None,
            },
        ),
    ],
)
def test_each_station_scoped_upload_resolves_station_before_staging(
    monkeypatch, endpoint, kwargs
):
    def missing_station(*, require_explicit: bool = False):
        assert require_explicit
        raise HTTPException(status_code=422, detail="请先选择站点。")

    async def unexpected_staging(_files):
        raise AssertionError("站点校验失败时不应暂存上传文件")

    monkeypatch.setattr(app_module, "active_station", missing_station)
    monkeypatch.setattr(app_module, "_stage_upload_batch", unexpected_staging)

    with pytest.raises(HTTPException) as rejected:
        asyncio.run(getattr(app_module, endpoint)(**kwargs))

    assert rejected.value.status_code == 422


def test_smart_preview_rejects_invalid_expected_date_before_staging(monkeypatch):
    async def unexpected_staging(_files):
        raise AssertionError("参数校验失败时不应暂存上传文件")

    monkeypatch.setattr(app_module, "_stage_upload_batch", unexpected_staging)

    with pytest.raises(HTTPException) as rejected:
        asyncio.run(
            app_module.smart_import_preview(
                files=[object()],
                station="测试站",
                expected_business_date="invalid-date",
            )
        )

    assert rejected.value.status_code == 422
