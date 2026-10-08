"""Application workflow for the staged smart-import preview and commit flow."""

from __future__ import annotations

from contextvars import ContextVar

import hashlib
import json
import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .analytics_query_service import AnalyticsQueryService
from .business_days import split_order_workbook
from .database import ensure_runtime_dirs, atomic_write_scope, connect, borrow_transaction
from .diagnostics import log_order_import_diagnostics
from .file_utils import safe_filename
from .operation_log_repository import OperationLogService
from .order_import_query_service import OrderImportQueryService
from .order_import_workflow_service import (
    OrderConflictError,
    OrderImportWorkflowService,
    records_from_frame,
)
from .refund_import_repository import RefundImportRepository
from .order_status import REFUND_STATUSES, has_original_payment
from .store_line_identity import order_record_key
from .order_record_query_service import OrderRecordQueryService
from .parser import (
    exclude_invalid_order_rows,
    get_cached_order_workbook_parse,
    inspect_order_workbook,
    load_order_workbook,
)
from .paths import uploads_dir
from .manual_supplement_service import ManualSupplementService
from .business_date_policy import BusinessDateImportPolicy, BusinessDateLockedError, BusinessDatePolicy, BusinessDateFactsRepository, bind_initial_import, reset_initial_import
from .financial_fact_service import FinancialFactService
from .revision_service import RevisionService
from .reference_import_service import ReferenceImportService
from .references import parse_customer_reference
from .shift_report_import_service import ShiftReportImportService
from .shift_report_parser import load_shift_report
from .smart_import import (
    PreviewExpiredError,
    create_preview,
    load_preview,
    remove_preview,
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
                "handover_hints",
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
            ensure_runtime_dirs()
            expected = self.validate_preview_request(expected_business_date)
            boundary = str(StationSettingsService().runtime_settings_for_station(station_name)["business_day_boundary"])
            incoming = [(item.filename or "upload.xlsx", item.path) for item in uploads]
            hashes = {item.file_hash for item in uploads}
            manifest = create_preview(
                incoming,
                station_name,
                boundary,
                OrderImportQueryService().existing_hashes(hashes, station_name),
                expected_business_date=expected,
            )
        finally:
            self._discard_staged_uploads(uploads)
        files = manifest["files"]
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
        all_dates = sorted({day for item in files for day in item.get('business_dates',[])})
        with connect() as connection:
            facts = BusinessDateFactsRepository(connection)
            historical_dates = sorted({day for item in files if item['kind'] in ('order','shift_report')
                for day in item.get('business_dates',[]) if BusinessDatePolicy().permissions(day)['read_only_reason']=='outside_30_day_window'
                and not facts.has_facts(station_name, day)})
            saved_dates = [day for day in all_dates if facts.has_facts(station_name,day)]
        revisions = RevisionService()
        expected_revisions = {day:revisions.object_revision(station_name,day,'orders') for day in all_dates}
        shift_revisions = {day:revisions.object_revision(station_name,day,'shift_report') for day in all_dates}
        return {
            "preview_id": manifest["preview_id"],
            "station": station_name,
            "boundary": boundary,
            "expected_business_date": expected,
            "files": [self._public_item(item) for item in files],
            "order_business_dates": order_dates,
            "shift_business_dates": shift_dates,
            "duplicate_shift_business_dates": duplicates,
            "historical_initial_dates": historical_dates,
            "settlement_channels": FinancialFactService().channels(station_name)['channels'] if historical_dates else [],
            "expected_revisions":expected_revisions, "shift_report_revisions":shift_revisions,
            "saved_business_dates":saved_dates,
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
            if self._file_sha256(target) != self._file_sha256(source):
                raise ValueError("目标原始资料已存在且内容不同，不能覆盖。")
            return target
        shutil.copy2(source, target)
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
        initial_token = None
        copied_sources = []
        copy_token = _CREATED_IMPORT_SOURCES.set(copied_sources)
        preview_id = str(request.get("preview_id") or "")
        try:
            with atomic_write_scope() as connection:
                # Evaluate all selected dates under the same write lock before
                # saving any file. Duplicate-only entries perform no mutation.
                try:
                    preview_root, manifest = load_preview(preview_id)
                except PreviewExpiredError as exc:
                    raise SmartImportWorkflowError(str(exc), 410) from exc
                except ValueError as exc:
                    raise SmartImportWorkflowError(str(exc), 404) from exc
                selected_by_id = {str(item.get('file_id')): item for item in request.get('selections') or [] if item.get('selected', True)}
                affected_dates = set()
                non_order_dates = set()
                for item in manifest['files']:
                    choice = selected_by_id.get(item['id'])
                    if choice is None or item['kind'] in ('duplicate', 'skipped', 'unknown'):
                        continue
                    if item['kind'] == 'reference':
                        chosen = str(choice.get('reference_business_date') or '')
                        if chosen:
                            affected_dates.add(chosen)
                            non_order_dates.add(chosen)
                    elif item['kind'] == 'order' and choice.get('order_business_date'):
                        affected_dates.add(str(choice['order_business_date']))
                    else:
                        affected_dates.update(item.get('business_dates') or [])
                        if item['kind'] != 'order':
                            non_order_dates.update(item.get('business_dates') or [])
                affected_dates.update(str(item.get('business_date')) for item in request.get('manual_supplements') or [])
                # A staged document is tied to a selected file day, never a
                # request-controlled exception for an unrelated historical day.
                for entry in request.get('financial_facts') or []:
                    if str(entry.get('business_date')) not in affected_dates:
                        raise SmartImportWorkflowError('财务补录必须属于本批所选资料的业务日。',422)
                non_order_dates.update(str(item.get('business_date')) for item in
                    (request.get('manual_supplements') or []) + (request.get('financial_facts') or []))
                safe_evidence = self._locked_order_evidence_dates(connection,manifest,preview_root,selected_by_id)
                affected_dates -= safe_evidence - non_order_dates
                initial_history_dates = BusinessDateImportPolicy().validate(connection, str(manifest['station']), affected_dates)
                initial_token = bind_initial_import(connection, str(manifest["station"]), initial_history_dates)
                result = self._commit_items(request, requested_station_name)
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
                _, manifest = load_preview(preview_id)
                station = str(manifest['station'])
                result['initial_history_dates'] = initial_history_dates
                for entry in request.get('manual_supplements') or []:
                    if str(entry.get('business_date')) not in result['business_dates']:
                        raise SmartImportWorkflowError('整批补录必须属于本次导入业务日。', 422)
                    BusinessDatePolicy().validate(affected_dates - set(initial_history_dates))
                    ManualSupplementService(require_active_station=True).save(
                        station, str(entry['business_date']), str(entry.get('category') or ''), entry.get('data'),
                        reason=str(entry.get('reason') or ''), expected_revision=entry.get('expected_revision'),
                    )
                financial = FinancialFactService(lambda: borrow_transaction(connection))
                seen_financial_dates = set()
                for entry in request.get('financial_facts') or []:
                    day = str(entry.get('business_date'))
                    if day in seen_financial_dates:
                        raise SmartImportWorkflowError('同一业务日只能确认一份财务事实。',422)
                    seen_financial_dates.add(day)
                    financial.save(station,day,entry.get('data'),entry.get('expected_revision'),entry.get('reason'))
                incomplete = [{**financial.readiness(station,day)} for day in initial_history_dates
                    if not financial.readiness(station,day)['financial_inputs_complete']]
                if incomplete:
                    raise SmartImportWorkflowError({'code':'historical_batch_incomplete',
                        'message':'首次历史资料需在本批预览补齐并确认泵码、回罐、挂牌价档及收款后整体保存；数据缺失，无法进入下一步骤。',
                        'days':incomplete,'preview_id':preview_id},409)
                # Re-evaluate before publication: an existing date that became
                # locked across midnight rolls back the entire batch.
                BusinessDatePolicy().validate(affected_dates - set(initial_history_dates))
        except BaseException as exc:
            # Only files created by this attempt are removed; the staged preview
            # and previously registered original source files are preserved.
            for target in copied_sources:
                try:
                    target.unlink()
                except OSError:
                    pass
            if isinstance(exc, BusinessDateLockedError):
                raise SmartImportWorkflowError(exc.detail, 409) from exc
            if isinstance(exc, SmartImportWorkflowError) or not isinstance(exc, Exception):
                raise
            raise SmartImportWorkflowError({
                'code': 'batch_import_rolled_back', 'message': '整批保存失败，所有业务写入已回滚，预览已保留。',
                'reason': str(exc).splitlines()[0][:300], 'preview_id': preview_id,
            }, 409) from exc
        finally:
            if initial_token is not None:
                reset_initial_import(initial_token)
            _CREATED_IMPORT_SOURCES.reset(copy_token)
        if result['imported_count']:
            try:
                self.analytics_queries.warm_v2(station)
            except Exception as exc:  # Cache warming cannot undo the committed batch.
                result['analytics_refresh_pending'] = True
                message = f'导入已完成，分析缓存预热失败，查询时会按已保存资料重新计算：{str(exc).splitlines()[0][:300]}'
                try:
                    OperationLogService().add('smart_import_analytics_refresh_deferred', message, 'warn')
                except Exception:
                    logging.getLogger(__name__).warning(message, exc_info=True)
        try:
            remove_preview(preview_id)
        except PermissionError as exc:
            OperationLogService().add('smart_import_preview_cleanup_deferred', f'导入已完成，临时预览文件稍后清理：{exc}', 'warn')
        return result

    @staticmethod
    def _locked_order_evidence_dates(connection, manifest, preview_root, choices):
        """Exact duplicates and refund evidence cannot mutate locked consumption.

        The underlying services still check every actual mutation and the
        actual refund date under this same transaction.
        """
        repo = RefundImportRepository(connection)
        states = {}
        station = str(manifest['station'])
        for item in manifest['files']:
            choice = choices.get(item['id'])
            if not choice or item['kind'] != 'order':
                continue
            candidates = item.get('business_dates') or []
            day = str(choice.get('order_business_date') or (candidates[0] if len(candidates)==1 else ''))
            if not day or BusinessDatePolicy().permissions(day)['read_only_reason'] != 'outside_30_day_window':
                continue
            validation,workbook=inspect_order_workbook(staged_path(preview_root,item))
            if workbook is None or not (validation.ok or validation.row_errors):
                states[day]=False; continue
            if validation.row_errors:
                if not choice.get('confirm_exclude_invalid_rows'):
                    states[day]=False; continue
                workbook=exclude_invalid_order_rows(workbook,validation.row_errors)
            safe,seen=True,False
            for kind,frame in (('fuel',workbook.fuel),('recharge',workbook.recharge),('store',workbook.store)):
                for payload in records_from_frame(frame):
                    seen=True
                    original=repo.original(station,kind,order_record_key(kind,payload))
                    if not original:
                        safe=False; break
                    previous=json.loads(original['payload_json'])
                    if original['business_date']==day and previous==payload:
                        continue
                    if str(payload.get('订单状态') or '').strip() in REFUND_STATUSES and has_original_payment(previous):
                        continue
                    safe=False; break
            states[day]=states.get(day,True) and safe and seen
        return {day for day,safe in states.items() if safe}

    def _commit_items(
        self,
        request: dict[str, Any],
        requested_station_name: str | None,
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
        if any(item.get('handover_hints') and item['kind']=='order' and
               not choices[item['id']].get('confirm_handover_hints') for item in selected):
            raise SmartImportWorkflowError('请人工核对并确认交班前后10分钟的匹配提示；整份订单工作簿保持归入所选业务日。',422)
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
                        expected_revisions=request.get('expected_revisions') or {},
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
                        reason=str(request.get('replacement_reason') or ''),
                        expected_revision=(request.get('shift_report_revisions') or {}).get(date),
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
