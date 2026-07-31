"""Privacy-safe staging and classification for the guided import flow."""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import asdict
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import uuid4

from .business_days import split_order_workbook
from .parser import load_order_workbook, validate_order_workbook
from .references import parse_customer_reference
from .shift_report_parser import load_shift_report, validate_shift_report
from .storage import safe_filename, uploads_dir

_ID = re.compile(r"^[0-9a-f]{32}$")
_FILE_ID = re.compile(r"^[0-9a-f]{32}$")
PREVIEW_EXPIRED_MESSAGE = "导入预览已过期，请重新选择文件。"


class PreviewExpiredError(ValueError):
    pass


def previews_dir() -> Path:
    return uploads_dir() / "previews"


def _safe_preview_dir(preview_id: str) -> Path:
    if not _ID.fullmatch(preview_id):
        raise ValueError("预览标识无效。")
    base = previews_dir().resolve()
    candidate = (base / preview_id).resolve()
    if candidate.parent != base:
        raise ValueError("预览路径无效。")
    return candidate


def cleanup_previews(now: datetime | None = None) -> None:
    """Remove only UUID-named preview directories older than two hours."""
    base = previews_dir()
    base.mkdir(parents=True, exist_ok=True)
    cutoff = (now or datetime.now()) - timedelta(hours=2)
    for candidate in base.iterdir():
        if not candidate.is_dir() or not _ID.fullmatch(candidate.name):
            continue
        manifest = candidate / "manifest.json"
        try:
            created = datetime.fromisoformat(json.loads(manifest.read_text(encoding="utf-8")).get("created_at", ""))
        except Exception:
            created = datetime.fromtimestamp(candidate.stat().st_mtime)
        if created < cutoff:
            safe = _safe_preview_dir(candidate.name)
            try:
                shutil.rmtree(safe)
            except PermissionError:
                # Windows may briefly retain an Excel handle.  Leave this
                # preview for the next cleanup pass instead of blocking new
                # imports.
                continue


def _messages(exc: Exception) -> list[str]:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else "文件无法识别。"
    return [text[:300]]


def classify_file(path: Path, boundary: str) -> dict[str, Any]:
    """Classify with order first, then shift report, then reference."""
    validation = validate_order_workbook(path)
    if validation.ok:
        workbook = load_order_workbook(path)
        days = sorted(split_order_workbook(workbook, boundary))
        return {"kind": "order", "status": "ready", "messages": list(validation.warnings), "business_dates": days}
    shift_validation = validate_shift_report(path)
    if shift_validation.ok:
        report = load_shift_report(path)
        return {
            "kind": "shift_report", "status": "ready", "messages": list(report.warnings),
            "business_dates": [str(report.shift_date)], "report_type": "shift_report",
        }
    try:
        reference = parse_customer_reference(path)
    except Exception:
        return {"kind": "unknown", "status": "skipped", "messages": list(validation.errors)[:1] or ["无法识别的 Excel 文件。"], "business_dates": []}
    return {
        "kind": "reference", "status": "needs_business_date", "messages": ["请选择该参考表归属的业务日。"],
        "business_dates": [], "report_type": str(reference["report_type"]),
    }


def create_preview(files: list[tuple[str, bytes]], station: str, boundary: str, duplicate_hashes: set[str]) -> dict[str, Any]:
    cleanup_previews()
    preview_id = uuid4().hex
    root = _safe_preview_dir(preview_id)
    files_dir = root / "files"
    files_dir.mkdir(parents=True, exist_ok=False)
    items: list[dict[str, Any]] = []
    batch_hashes: set[str] = set()
    for original_name, content in files:
        suffix = Path(original_name or "").suffix.lower() or ".xlsx"
        name = safe_filename(original_name, f"upload{suffix}")
        file_id = uuid4().hex
        file_hash = sha256(content).hexdigest()
        staged = files_dir / f"{file_id}{suffix}"
        staged.write_bytes(content)
        item: dict[str, Any] = {
            "id": file_id, "filename": name, "file_hash": file_hash, "byte_count": len(content), "suffix": suffix,
            "staged_path": f"files/{staged.name}", "station": station, "boundary": boundary,
        }
        if file_hash in duplicate_hashes or file_hash in batch_hashes:
            # A duplicate is never persisted again, but it still needs a
            # read-only classification so the UI can return the user to the
            # already-imported business day instead of leaving the workflow
            # at its upload step.
            classified = classify_file(staged, boundary)
            item.update({
                "kind": "duplicate",
                "status": "skipped",
                "messages": ["该文件已导入或与本批文件重复，已跳过。"],
                "business_dates": list(classified.get("business_dates") or []),
                "report_type": classified.get("report_type"),
            })
        else:
            item.update(classify_file(staged, boundary))
            batch_hashes.add(file_hash)
        items.append(item)
    manifest = {"preview_id": preview_id, "station": station, "boundary": boundary, "created_at": datetime.now().isoformat(), "files": items}
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=True, sort_keys=True), encoding="utf-8")
    return manifest


def load_preview(preview_id: str) -> tuple[Path, dict[str, Any]]:
    root = _safe_preview_dir(preview_id)
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("预览不存在或已过期。")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("preview_id") != preview_id:
        raise ValueError("预览数据无效。")
    try:
        created = datetime.fromisoformat(str(manifest.get("created_at", "")))
    except ValueError:
        created = datetime.fromtimestamp(root.stat().st_mtime)
    if created < datetime.now() - timedelta(hours=2):
        shutil.rmtree(root)
        raise PreviewExpiredError(PREVIEW_EXPIRED_MESSAGE)
    return root, manifest


def staged_path(root: Path, item: dict[str, Any]) -> Path:
    relative = str(item.get("staged_path", ""))
    candidate = (root / relative).resolve()
    expected = (root / "files").resolve()
    if candidate.parent != expected or not candidate.is_file():
        raise ValueError("临时文件不存在或路径无效。")
    return candidate


def remove_preview(preview_id: str) -> None:
    root = _safe_preview_dir(preview_id)
    if root.exists():
        shutil.rmtree(root)
