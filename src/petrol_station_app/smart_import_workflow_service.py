"""Application workflow for the staged smart-import preview and commit flow."""

from __future__ import annotations

from contextvars import ContextVar

import json
import logging
import hashlib
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .save_receipt_repository import SaveReceiptRepository
from .request_diagnostics import import_stage
from .analytics_query_service import AnalyticsQueryService
from .business_days import split_order_workbook
from .database import ensure_runtime_dirs, atomic_write_scope, borrow_transaction
from .diagnostics import log_order_import_diagnostics
from .file_utils import safe_filename
from .order_import_query_service import OrderImportQueryService
from .order_import_workflow_service import (
    OrderConflictError,
    OrderImportWorkflowService,
)
from .order_record_query_service import OrderRecordQueryService
from .parser import (
    exclude_invalid_order_rows,
    get_cached_order_workbook_parse,
    inspect_order_workbook,
    load_order_workbook,
)
from .paths import uploads_dir
from .manual_supplement_service import ManualSupplementService
from .business_date_policy import BusinessDateLockedError, BusinessDatePolicy
from .financial_fact_service import FinancialFactService
from .reference_import_service import ReferenceImportService
from .references import parse_customer_reference
from .shift_report_import_service import ShiftReportImportService
from .shift_report_query_service import ShiftReportQueryService
from .shift_report_parser import load_shift_report
from .smart_import import (
    PreviewExpiredError,
    create_preview,
    load_preview,
    remove_preview,
    schedule_preview_cleanup,
    staged_path,
)
from .station_settings_service import StationSettingsService


_CREATED_IMPORT_SOURCES = ContextVar("petrol_created_import_sources", default=None)


class SmartImportWorkflowError(ValueError):
    """A domain error with the existing HTTP status mapping made explicit."""

    def __init__(self, detail: Any, status_code: int):
        super().__init__(str(detail))
        self.detail = detail
        self.status_code = status_code


@dataclass(frozen=True)
class SmartImportUpload:
    filename: str
    path: Path
    file_hash: str
    byte_count: int


class SmartImportWorkflowService:
    def __init__(self, analytics_queries: AnalyticsQueryService | None = None):
        self.analytics_queries = analytics_queries or AnalyticsQueryService()

    @staticmethod
    def _public_item(item: dict) -> dict:
        return {
            key: item.get(key)
            for key in (
                "id",
                "filename",
                "kind",
                "original_kind",
                "status",
                "messages",
                "business_dates",
                "business_date_counts",
                "reassigned_order_count",
                "report_type",
                "file_hash",
                "byte_count",
                "suffix",
                "expected_business_date",
                "business_date_mismatch",
                "invalid_rows",
                "requires_row_exclusion",
                'shift_replacement',
            )
        }

    @staticmethod
    def validate_preview_request(expected_business_date: str | None) -> str | None:
        expected = (expected_business_date or "").strip() or None
        if expected and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expected):
            raise SmartImportWorkflowError("当前业务日格式无效。", 422)
        return expected

    @staticmethod
    def _discard_staged_uploads(uploads: list[SmartImportUpload]) -> None:
        for upload in uploads:
            upload.path.unlink(missing_ok=True)

    def preview(
        self,
        station_name: str,
        expected_business_date: str | None,
        uploads: list[SmartImportUpload],
    ) -> dict:
        try:
            with import_stage("prepare"):
                ensure_runtime_dirs()
                expected = self.validate_preview_request(expected_business_date)
                boundary = str(StationSettingsService().runtime_settings_for_station(station_name)["business_day_boundary"])
            incoming = [(item.filename or "upload.xlsx", item.path) for item in uploads]
            hashes = {item.file_hash for item in uploads}
            with import_stage("duplicate_check"):
                duplicate_hashes = OrderImportQueryService().existing_hashes(hashes, station_name)
            manifest = create_preview(
                incoming,
                station_name,
                boundary,
                duplicate_hashes,
                expected_business_date=expected,
            )
        finally:
            self._discard_staged_uploads(uploads)
        files = manifest["files"]
        for item in files:
            if item['kind']=='shift_report' and item['status']=='ready':
                item['shift_replacement']=ShiftReportQueryService().replacement_for_business_day(item['business_dates'][0],station_name)
        order_dates = sorted(
            {
                day
                for item in files
                if item["kind"] == "order" and item["status"] == "ready"
                for day in item["business_dates"]
            }
        )
        shift_dates = sorted(
            {
                day
                for item in files
                if item["kind"] == "shift_report" and item["status"] == "ready"
                for day in item["business_dates"]
            }
        )
        duplicates = sorted(
            {
                day
                for item in files
                if item["kind"] == "duplicate"
                and item.get("report_type") == "shift_report"
                for day in item["business_dates"]
            }
        )
        return {
            "preview_id": manifest["preview_id"],
            "station": station_name,
            "boundary": boundary,
            "expected_business_date": expected,
            "files": [self._public_item(item) for item in files],
            "order_business_dates": order_dates,
            "shift_business_dates": shift_dates,
            "duplicate_shift_business_dates": duplicates,
            "requires_date_acknowledgement": bool(
                order_dates and shift_dates and set(order_dates) != set(shift_dates)
            ),
        }

    def _copy_source(
        self, source: Path, kind: str, business_date: str, file_hash: str, filename: str
    ) -> Path:
        if self._file_sha256(source) != file_hash:
            raise ValueError("文件内容已变化，与预览结果不一致，请重新预览后再导入。")
        suffix = source.suffix or ".xlsx"
        if kind == "order":
            target_dir = uploads_dir() / "incoming" / file_hash[:16]
        elif kind == "shift_report":
            target_dir = uploads_dir() / "shift_reports" / file_hash[:16]
        else:
            target_dir = uploads_dir() / "references" / business_date / file_hash[:16]
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / safe_filename(filename, f"{kind}{suffix}")
        # An existing registered source is immutable, including rollback paths.
        if target.exists():
            if self._file_sha256(target) != file_hash:
                raise ValueError("目标原始资料已存在且内容不同，不能覆盖。")
            return target
        with tempfile.NamedTemporaryFile(dir=target_dir, delete=False) as handle:
            staged = Path(handle.name)
        try:
            shutil.copy2(source, staged)
            if self._file_sha256(staged) != file_hash:
                raise ValueError("复制后的原始资料校验失败，请重新导入。")
            staged.replace(target)
        finally:
            staged.unlink(missing_ok=True)
        created = _CREATED_IMPORT_SOURCES.get()
        if created is not None:
            created.append(target)
        return target

    @staticmethod
    def _file_sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def commit(self, request: dict[str, Any], requested_station_name: str | None) -> dict:
        """Publish selected facts together, retaining preview and sources on failure."""
        copied_sources = []
        copy_token = _CREATED_IMPORT_SOURCES.set(copied_sources)
        preview_id = str(request.get("preview_id") or "")
        namespace = 'smart-import'
        receipt_station = requested_station_name or ''
        digest = hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        retired_manifest = None

        def remove_uncommitted_sources():
            if retired_manifest is not None:
                retired_manifest.rename(retired_manifest.with_name("manifest.json"))
            # Another import may reuse this file as soon as SQLite releases its writer lock.
            for target in copied_sources:
                try:
                    target.unlink(missing_ok=True)
                except OSError:
                    logging.getLogger(__name__).warning("未能清理回滚导入的文件", exc_info=True)

        try:
            with atomic_write_scope(stage=import_stage, before_rollback=remove_uncommitted_sources) as connection:
                receipts = SaveReceiptRepository(connection)
                receipt = receipts.find(receipt_station, namespace, preview_id)
                if receipt:
                    if receipt['digest'] != digest:
                        raise SmartImportWorkflowError('此批次已导入。如需更改，请重新选择文件。', 409)
                    return json.loads(receipt['response'])
                if request.get('shift_confirmations'):
                    raise SmartImportWorkflowError('请刷新页面导入原始资料，随后在确认班报步骤核对班报。', 422)
                with import_stage('import_items'):
                    result = self._commit_items(request, requested_station_name, connection)
                selected = {str(item.get('file_id')) for item in request.get('selections') or [] if item.get('selected', True)}
                failures = [item for item in result['files'] if item['id'] in selected and (
                    item['status'] == 'conflict'
                    or any(str(message).startswith('导入失败：') for message in item.get('messages') or [])
                    or (item.get('kind') == 'reference' and item['status'] == 'skipped')
                )]
                if failures:
                    raise SmartImportWorkflowError({
                        'code': 'batch_import_rolled_back', 'message': '整批保存失败，所有业务写入已回滚，预览已保留。',
                        'files': [{**item, 'status': 'rolled_back'} if item['status'] == 'imported' else item for item in result['files']],
                        'imported_count': 0, 'business_dates': [], 'order_business_dates': [],
                        'replacement_required': any(item['status'] == 'conflict' for item in failures), 'preview_id': preview_id,
                    }, 409)
                root, manifest = load_preview(preview_id)
                station = str(manifest['station'])
                for entry in request.get('manual_supplements') or []:
                    if str(entry.get('business_date')) not in result['business_dates']:
                        raise SmartImportWorkflowError('整批补录必须属于本次导入业务日。', 422)
                    ManualSupplementService(require_active_station=True).save(
                        station, str(entry['business_date']), str(entry.get('category') or ''), entry.get('data'),
                        reason=str(entry.get('reason') or ''), expected_revision=entry.get('expected_revision'),
                    )
                financial = FinancialFactService(lambda: borrow_transaction(connection))
                seen_financial_dates = set()
                for entry in request.get('financial_facts') or []:
                    day = str(entry.get('business_date'))
                    if day not in result['business_dates']:
                        raise SmartImportWorkflowError('财务补录必须属于本次导入业务日。', 422)
                    if day in seen_financial_dates:
                        raise SmartImportWorkflowError('同一业务日只能确认一份财务事实。',422)
                    seen_financial_dates.add(day)
                    financial.save(station, day, entry.get('data'), entry.get('expected_revision'), entry.get('reason'))
                BusinessDatePolicy().validate(result['business_dates'], connection=connection)
                # Retire the ticket while SQLite still serializes confirmations.
                # Excel files can stay open on Windows without delaying this rename.
                with import_stage('preview_retire'):
                    consumed = root / 'consumed.json'
                    (root / 'manifest.json').rename(consumed)
                    retired_manifest = consumed
                    receipts.add(receipt_station, namespace, preview_id, digest, json.dumps(result, ensure_ascii=False))
        except BaseException as exc:
            if isinstance(exc, BusinessDateLockedError):
                raise SmartImportWorkflowError(exc.detail, 409) from exc
            if isinstance(exc, SmartImportWorkflowError) or not isinstance(exc, Exception):
                raise
            raise SmartImportWorkflowError({
                'code': 'batch_import_rolled_back', 'message': '整批保存失败，所有业务写入已回滚，预览已保留。',
                'reason': str(exc).splitlines()[0][:300], 'preview_id': preview_id,
            }, 409) from exc
        finally:
            _CREATED_IMPORT_SOURCES.reset(copy_token)
        if result['imported_count']:
            try:
                with import_stage('analytics_warm_start'):
                    self.analytics_queries.warm_v2(station, result['business_dates'][-1])
            except Exception:
                logging.getLogger(__name__).warning("导入已完成，经营看板将在打开时计算", exc_info=True)
        with import_stage('preview_cleanup_enqueue'):
            schedule_preview_cleanup(root)
        return result

    def _commit_items(
        self,
        request: dict[str, Any],
        requested_station_name: str | None,
        connection,
    ) -> dict:
        ensure_runtime_dirs()
        preview_id = str(request.get("preview_id") or "")
        try:
            root, manifest = load_preview(preview_id)
        except PreviewExpiredError as exc:
            raise SmartImportWorkflowError(str(exc), 410) from exc
        except ValueError as exc:
            raise SmartImportWorkflowError(str(exc), 404) from exc
        station_name, boundary = str(manifest["station"]), str(manifest["boundary"])
        if request.get("replace_order_conflicts") and (
            not request.get("confirm_replacement_impact")
            or not str(request.get("replacement_reason") or "").strip()
        ):
            raise SmartImportWorkflowError("受控替换必须确认影响并填写替换原因。", 422)
        if requested_station_name and requested_station_name != station_name:
            raise SmartImportWorkflowError(
                "当前请求的站点与预览批次不一致，请返回对应站点重新预览后再提交。", 409
            )
        choices = {
            str(item.get("file_id") or ""): item
            for item in request.get("selections") or []
        }
        selected = [
            item
            for item in manifest["files"]
            if choices.get(item["id"], {"selected": False}).get("selected", True)
        ]
        for item in selected:
            if item["status"] == "conflict":
                raise SmartImportWorkflowError(
                    "源文件存在未解决的订单冲突，请修正后重新预览。" + "；".join(item.get("messages", [])), 422
                )
        resolved_order_dates: dict[str, str] = {}
        errors: dict[str, str] = {}
        for item in selected:
            if item["kind"] != "order":
                continue
            choice = choices[item["id"]]
            if item["status"] in ("ready", "needs_row_exclusion"):
                resolved_order_dates[item["id"]] = str(item["business_dates"][0])
            elif item["status"] == "needs_business_date":
                date = str(choice.get("order_business_date") or "").strip()
                if date not in item.get("business_dates", []):
                    errors[item["id"]] = (
                        "请选择列表中的业务日，整张订单表只会归入该日期。"
                    )
                else:
                    resolved_order_dates[item["id"]] = date
        if errors:
            raise SmartImportWorkflowError(next(iter(errors.values())), 422)
        unconfirmed = [
            item
            for item in selected
            if item.get("requires_row_exclusion")
            and not choices[item["id"]].get("confirm_exclude_invalid_rows")
        ]
        if unconfirmed:
            raise SmartImportWorkflowError("请先确认排除已列出的异常订单行。", 422)
        order_dates = set(resolved_order_dates.values())
        shift_dates = {
            day
            for item in selected
            if item["kind"] == "shift_report" and item["status"] == "ready"
            for day in item["business_dates"]
        }
        if (
            order_dates
            and shift_dates
            and order_dates != shift_dates
            and not request.get("confirm_date_mismatch")
        ):
            raise SmartImportWorkflowError(
                "订单明细与综合班报的业务日不一致，请确认后分别导入。", 409
            )
        expected = str(manifest.get("expected_business_date") or "")
        expected_mismatch = bool(
            expected and any(day != expected for day in shift_dates)
        )
        if expected_mismatch and not request.get("confirm_expected_date_mismatch"):
            actual_dates = "、".join(sorted(shift_dates))
            raise SmartImportWorkflowError(
                f"当前业务日为 {expected}，"
                f"所选班报属于 {actual_dates}；请确认后导入班报实际业务日。",
                409,
            )
        reference_errors: dict[str, str] = {}
        writable = 0
        expected_dates = order_dates | shift_dates
        for item in selected:
            if (item["kind"] == "order" and item["id"] in resolved_order_dates) or (
                item["kind"] == "shift_report" and item["status"] == "ready"
            ):
                writable += 1
            elif item["kind"] == "reference":
                date = str(
                    choices[item["id"]].get("reference_business_date") or ""
                ).strip()
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
                    reference_errors[item["id"]] = "请选择 YYYY-MM-DD 格式的业务日。"
                elif (
                    date not in expected_dates
                    and OrderRecordQueryService().load_business_day_workbook(
                        station_name, date
                    )
                    is None
                ):
                    reference_errors[item["id"]] = (
                        "只能关联已有订单或本次导入的业务日。"
                    )
                else:
                    writable += 1
        selected_duplicate = any(
            item.get("kind") == "duplicate"
            and choices.get(item["id"])
            and choices[item["id"]].get("selected")
            for item in selected
        )
        if not writable and not selected_duplicate:
            raise SmartImportWorkflowError(
                next(iter(reference_errors.values()), "没有可导入的文件。"), 422
            )
        affected_dates = expected_dates | {
            choices[item['id']]['reference_business_date'] for item in selected
            if item['kind'] == 'reference' and item['id'] not in reference_errors
        }
        BusinessDatePolicy().validate(affected_dates, connection=connection)
        files: list[dict] = []
        imported_dates: set[str] = set()
        successful_orders: set[str] = set()
        successful_shifts: set[str] = set()
        for item in manifest["files"]:
            choice = choices.get(item["id"])
            if (
                not choice
                or not choice.get("selected", True)
                or item["status"] == "skipped"
            ):
                files.append({**self._public_item(item), "status": "skipped"})
                continue
            try:
                if item["id"] in reference_errors:
                    files.append(
                        {
                            **self._public_item(item),
                            "status": "skipped",
                            "messages": [reference_errors[item["id"]]],
                        }
                    )
                    continue
                source = staged_path(root, item)
                if item["kind"] == "order" and item["id"] in resolved_order_dates:
                    resolved = resolved_order_dates[item["id"]]
                    # 暂存内容必须与预览清单一致：不一致说明预览已过期，
                    # 拒绝导入该文件并要求重新预览，避免旧清单的业务日/
                    # 异常行排除/文件哈希被套用到新内容上。
                    if self._file_sha256(source) != item["file_hash"]:
                        raise ValueError("文件内容已变化，与预览结果不一致，请重新预览后再导入。")
                    target = self._copy_source(
                        source, "order", resolved, item["file_hash"], item["filename"]
                    )
                    cached_parse = get_cached_order_workbook_parse(item["file_hash"])
                    if item.get("requires_row_exclusion"):
                        if cached_parse is not None:
                            validation, parsed = cached_parse
                        else:
                            validation, parsed = inspect_order_workbook(target)
                        if parsed is None or not validation.row_errors:
                            raise ValueError("异常行清单与当前文件不一致，请重新预览。")
                        if validation.row_errors != item.get("invalid_rows"):
                            raise ValueError("异常行清单已变化，请重新预览后确认。")
                        workbook = exclude_invalid_order_rows(
                            parsed, validation.row_errors
                        )
                    else:
                        workbook = (
                            cached_parse[1]
                            if cached_parse is not None
                            else load_order_workbook(target)
                        )
                    split = split_order_workbook(
                        workbook, boundary, business_date_override=resolved
                    )
                    log_order_import_diagnostics(
                        file_hash=item["file_hash"],
                        byte_count=item["byte_count"],
                        suffix=item["suffix"],
                        station_name=station_name,
                        boundary=boundary,
                        business_workbooks=split,
                    )
                    result = OrderImportWorkflowService().record(
                        item["filename"],
                        item["file_hash"],
                        target,
                        split,
                        station_name,
                        replace_conflicts=bool(request.get("replace_order_conflicts")),
                        replacement_reason=str(request.get("replacement_reason") or ""),
                        expected_replacement_revision=choice.get('expected_replacement_revision'),
                        excluded_rows=item.get("invalid_rows")
                        if item.get("requires_row_exclusion")
                        else None,
                        require_active_station=True,
                    )
                    dates = {str(entry["business_date"]) for entry in result}
                    successful_orders.update(dates)
                    imported_dates.update(dates)
                    files.append(
                        {
                            **self._public_item(item),
                            "status": "imported",
                            "business_dates": [resolved],
                            "imports": result,
                        }
                    )
                elif item["kind"] == "shift_report" and item["status"] == "ready":
                    date = str(item["business_dates"][0])
                    target = self._copy_source(
                        source,
                        "shift_report",
                        date,
                        item["file_hash"],
                        item["filename"],
                    )
                    result = ShiftReportImportService().record(
                        item["filename"],
                        item["file_hash"],
                        target,
                        load_shift_report(target),
                        None,
                        station_name=station_name,
                        require_active_station=True,
                        expected_replacement_revision=choice.get('expected_replacement_revision'),
                        replacement_reason=str(choice.get('replacement_reason') or ''),
                    )
                    successful_shifts.add(str(result["business_date"]))
                    imported_dates.add(str(result["business_date"]))
                    files.append(
                        {
                            **self._public_item(item),
                            "status": "imported",
                            "import": result,
                        }
                    )
                elif item["kind"] == "reference":
                    date = str(choice.get("reference_business_date") or "").strip()
                    target = self._copy_source(
                        source, "reference", date, item["file_hash"], item["filename"]
                    )
                    ReferenceImportService().record(
                        date,
                        item["filename"],
                        item["file_hash"],
                        target,
                        parse_customer_reference(target),
                        station_name,
                        require_active_station=True,
                    )
                    imported_dates.add(date)
                    files.append(
                        {
                            **self._public_item(item),
                            "status": "imported",
                            "business_dates": [date],
                            "read_only": True,
                        }
                    )
                else:
                    files.append({**self._public_item(item), "status": "skipped"})
            except BusinessDateLockedError:
                raise
            except OrderConflictError as exc:
                files.append(
                    {
                        **self._public_item(item),
                        "status": "conflict",
                        "messages": [str(exc)],
                        "conflicts": exc.conflicts,
                        "impact": exc.impact,
                    }
                )
            except Exception as exc:  # noqa: BLE001 - a mixed batch keeps per-file failures non-fatal
                files.append(
                    {
                        **self._public_item(item),
                        "status": "skipped",
                        "messages": [f"导入失败：{str(exc).splitlines()[0][:300]}"],
                    }
                )
        waiting = sorted(
            day
            for day in successful_shifts
            if day not in successful_orders
            and OrderRecordQueryService().load_business_day_workbook(station_name, day)
            is None
        )
        imported_count = sum(1 for item in files if item["status"] == "imported")
        has_conflict = any(item["status"] == "conflict" for item in files)
        return {
            "files": files,
            "imported_count": imported_count,
            "skipped_count": len(files) - imported_count,
            "order_business_dates": sorted(successful_orders),
            "business_dates": sorted(imported_dates),
            "waiting_for_order": bool(waiting),
            "waiting_for_order_dates": waiting,
            "replacement_required": has_conflict,
        }

    def cancel(self, preview_id: str) -> dict:
        try:
            remove_preview(preview_id)
        except ValueError as exc:
            raise SmartImportWorkflowError(str(exc), 422) from exc
        return {"preview_id": preview_id, "cancelled": True}
