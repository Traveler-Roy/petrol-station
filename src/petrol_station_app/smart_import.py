"""Privacy-safe staging and classification for the guided import flow."""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import re
import shutil
from dataclasses import asdict
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import uuid4

from .business_days import AmbiguousBusinessDateError, infer_order_workbook_business_date, near_boundary_order_count
from .order_import_query_service import OrderImportQueryService
from .parser import (
    cache_order_workbook_parse,
    get_cached_order_workbook_parse,
    exclude_invalid_order_rows,
    inspect_order_workbook,
)
from .paths import uploads_dir
from .request_diagnostics import import_stage
from .references import parse_customer_reference
from .file_utils import safe_filename
from .shift_report_parser import load_shift_report, validate_shift_report
from .store_orders import store_order_conflict_messages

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


_cleanup_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="import-preview-cleanup")
_pending_cleanup: set[Path] = set()
_cleanup_lock = Lock()


def _delete_consumed_preview(root: Path) -> None:
    try:
        shutil.rmtree(root)
    except FileNotFoundError:
        pass
    except OSError:
        logging.getLogger(__name__).warning("导入已完成，稍后重试清理临时文件", exc_info=True)
    finally:
        with _cleanup_lock:
            _pending_cleanup.discard(root)


def schedule_preview_cleanup(root: Path) -> None:
    with _cleanup_lock:
        if root in _pending_cleanup:
            return
        _pending_cleanup.add(root)
        try:
            _cleanup_executor.submit(_delete_consumed_preview, root)
        except RuntimeError:
            _pending_cleanup.discard(root)
            logging.getLogger(__name__).warning("预览清理将在下次导入时重试")


def cleanup_previews(now: datetime | None = None) -> None:
    """Remove only UUID-named preview directories older than two hours."""
    base = previews_dir()
    base.mkdir(parents=True, exist_ok=True)
    cutoff = (now or datetime.now()) - timedelta(hours=2)
    for candidate in base.iterdir():
        if not candidate.is_dir() or not _ID.fullmatch(candidate.name):
            continue
        if candidate.is_symlink():
            continue
        # Only sweep retired manifests after the normal expiry window. Their
        # transaction may still be committing or rolling back in another process.
        manifest = candidate / "manifest.json"
        try:
            created = datetime.fromisoformat(json.loads(manifest.read_text(encoding="utf-8")).get("created_at", ""))
        except Exception:
            try:
                created = datetime.fromtimestamp(candidate.stat().st_mtime)
            except FileNotFoundError:
                continue
        if created < cutoff:
            safe = _safe_preview_dir(candidate.name)
            if (safe / "consumed.json").is_file():
                schedule_preview_cleanup(safe)
                continue
            try:
                shutil.rmtree(safe)
            except (PermissionError, FileNotFoundError):
                # Windows may briefly retain an Excel handle.  Leave this
                # preview for the next cleanup pass instead of blocking new
                # imports.
                continue


def _messages(exc: Exception) -> list[str]:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else "文件无法识别。"
    return [text[:300]]


def classify_file(path: Path, boundary: str, file_hash: str | None = None) -> dict[str, Any]:
    """Classify with order first, then shift report, then reference."""
    cached = get_cached_order_workbook_parse(file_hash) if file_hash else None
    if cached is None:
        with import_stage("excel_parse"):
            validation, workbook = inspect_order_workbook(path)
    else:
        validation, workbook = cached
    if workbook is not None and (validation.ok or validation.row_errors):
        if file_hash:
            # 确认导入会再次解析同一内容；按内容哈希缓存供其复用。
            cache_order_workbook_parse(file_hash, validation, workbook)
        invalid_rows = list(validation.row_errors)
        candidate = exclude_invalid_order_rows(workbook, invalid_rows) if invalid_rows else workbook
        conflicts = store_order_conflict_messages(candidate.store)
        if conflicts:
            return {
                "kind": "order", "status": "conflict",
                "messages": list(validation.warnings) + conflicts,
                "business_dates": [], "invalid_rows": invalid_rows,
                "requires_row_exclusion": False,
            }
        usable_count = len(candidate.fuel) + len(candidate.recharge) + len(candidate.store)
        if not usable_count:
            return {
                "kind": "order", "status": "skipped",
                "messages": ["所有订单行均存在内容错误，请修正源文件后重新上传。"],
                "business_dates": [], "invalid_rows": invalid_rows,
                "requires_row_exclusion": False,
            }
        with import_stage("business_date"):
            boundary_count = near_boundary_order_count(candidate, boundary)
        boundary_messages = ([
            f"发现 {boundary_count} 条支付记录位于业务日切点 {boundary} 前后10分钟（含边界）。"
            "此窗口仅提示核对，不改变候选日期或拆分文件；请人工核对整本归日，确认导入即采用页面所选业务日。"
        ] if boundary_count else [])
        try:
            with import_stage("business_date"):
                inference = infer_order_workbook_business_date(candidate, boundary)
        except AmbiguousBusinessDateError as exc:
            return {
                "kind": "order",
                "status": "needs_business_date",
                "messages": list(validation.warnings) + boundary_messages + ["候选业务日的订单数量相同，请选择整张表归属的业务日。"],
                "business_dates": exc.candidate_dates,
                "business_date_counts": exc.candidate_counts,
                "invalid_rows": invalid_rows,
                "requires_row_exclusion": bool(invalid_rows),
            }
        messages = list(validation.warnings) + boundary_messages
        if invalid_rows:
            messages.append(f"发现 {len(invalid_rows)} 行内容错误；确认后仅排除下列异常行。")
        if inference.reassigned_orders:
            messages.append(
                f"识别到 {inference.reassigned_orders} 条跨界时间记录，"
                f"整张表按多数订单归入 {inference.business_date}。"
            )
        return {
            "kind": "order",
            "status": "needs_row_exclusion" if invalid_rows else "ready",
            "messages": messages,
            "business_dates": [inference.business_date],
            "business_date_counts": inference.candidate_counts,
            "reassigned_order_count": inference.reassigned_orders,
            "invalid_rows": invalid_rows,
            "requires_row_exclusion": bool(invalid_rows),
        }
    with import_stage("excel_parse"):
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


def create_preview(
    files: list[tuple[str, bytes | Path]],
    station: str,
    boundary: str,
    duplicate_hashes: set[str],
    expected_business_date: str | None = None,
) -> dict[str, Any]:
    with import_stage("preview_cleanup"):
        cleanup_previews()
    preview_id = uuid4().hex
    root = _safe_preview_dir(preview_id)
    files_dir = root / "files"
    files_dir.mkdir(parents=True, exist_ok=False)
    items: list[dict[str, Any]] = []
    batch_hashes: set[str] = set()
    with import_stage("duplicate_check"):
        persisted_duplicates = OrderImportQueryService().existing_metadata(duplicate_hashes, station)
    for original_name, content in files:
        suffix = Path(original_name or "").suffix.lower() or ".xlsx"
        name = safe_filename(original_name, f"upload{suffix}")
        file_id = uuid4().hex
        staged = files_dir / f"{file_id}{suffix}"
        with import_stage("file_staging"):
            if isinstance(content, Path):
                digest = sha256()
                with content.open("rb") as source, staged.open("wb") as destination:
                    for chunk in iter(lambda: source.read(1024 * 1024), b""):
                        digest.update(chunk)
                        destination.write(chunk)
                file_hash = digest.hexdigest()
                byte_count = staged.stat().st_size
            else:
                file_hash = sha256(content).hexdigest()
                byte_count = len(content)
                staged.write_bytes(content)
        item: dict[str, Any] = {
            "id": file_id, "filename": name, "file_hash": file_hash, "byte_count": byte_count, "suffix": suffix,
            "staged_path": f"files/{staged.name}", "station": station, "boundary": boundary,
        }
        if file_hash in duplicate_hashes or file_hash in batch_hashes:
            # A duplicate is never persisted again, but it still needs a
            # read-only classification so the UI can return the user to the
            # already-imported business day instead of leaving the workflow
            # at its upload step.
            classified = persisted_duplicates.get(file_hash) or classify_file(staged, boundary, file_hash=file_hash)
            original_kind = str(classified.get("kind") or "unknown")
            item.update({
                "kind": "duplicate",
                "original_kind": original_kind,
                "status": "skipped",
                "messages": ["该文件已导入或与本批文件重复，已自动跳过；其他新文件仍可继续导入。"],
                "business_dates": list(classified.get("business_dates") or []),
                "report_type": classified.get("report_type") or ("shift_report" if original_kind == "shift_report" else None),
            })
        else:
            item.update(classify_file(staged, boundary, file_hash=file_hash))
            batch_hashes.add(file_hash)
        item_dates = list(item.get("business_dates") or [])
        if expected_business_date and (
            item.get("kind") == "shift_report"
            or (item.get("kind") == "duplicate" and item.get("original_kind") == "shift_report")
        ):
            item["expected_business_date"] = expected_business_date
            item["business_date_mismatch"] = any(day != expected_business_date for day in item_dates)
            if item["business_date_mismatch"]:
                item.setdefault("messages", []).append(
                    f"当前业务日为 {expected_business_date}；该班报属于 {'、'.join(item_dates)}，确认后将导入班报实际业务日。"
                )
        items.append(item)
    manifest = {
        "preview_id": preview_id,
        "station": station,
        "boundary": boundary,
        "expected_business_date": expected_business_date,
        "created_at": datetime.now().isoformat(),
        "files": items,
    }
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
    if root.exists() and not (root / "consumed.json").exists():
        shutil.rmtree(root)
