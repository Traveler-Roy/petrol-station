"""Application workflows for non-guided order, shift and reference imports."""

from __future__ import annotations

import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from .analytics import build_dashboard_summary
from .analytics_query_service import AnalyticsQueryService
from .business_day_query_service import BusinessDayQueryService
from .business_days import AmbiguousBusinessDateError, split_order_workbook
from .database import ensure_runtime_dirs
from .diagnostics import log_order_import_diagnostics
from .file_utils import contained_path, strict_business_date, order_upload_dir, rejected_upload_dir, safe_filename
from .order_import_query_service import OrderImportQueryService
from .order_import_workflow_service import (
    OrderConflictError,
    OrderImportWorkflowService,
)
from .order_record_query_service import OrderRecordQueryService
from .parser import inspect_order_workbook, load_order_workbook, validate_order_workbook
from .paths import uploads_dir
from .reference_import_service import ReferenceImportService
from .references import parse_customer_reference
from .report_service import report_business_date
from .shift_report_import_service import ShiftReportImportService
from .shift_report_parser import load_shift_report, validate_shift_report
from .shift_report_query_service import ShiftReportQueryService
from .station_settings_service import StationSettingsService
from .upload_record_service import UploadRecordService
from .import_mutation_service import ImportMutationValidationError, ImportRevisionConflictError


class ImportApplicationError(ValueError):
    def __init__(self, detail: Any, status_code: int):
        super().__init__(str(detail))
        self.detail = detail
        self.status_code = status_code


@dataclass(frozen=True)
class StagedUpload:
    filename: str | None
    path: Path
    file_hash: str
    byte_count: int


class OrderImportApplicationService:
    """Coordinates durable import flows after the HTTP adapter has streamed files."""

    def __init__(self, analytics_queries: AnalyticsQueryService | None = None):
        self.analytics_queries = analytics_queries or AnalyticsQueryService()

    @staticmethod
    def _move(source: Path, target: Path) -> None:
        try:
            shutil.copy2(source, target)
        finally:
            source.unlink(missing_ok=True)

    @staticmethod
    def _discard_staged_uploads(uploads: list[StagedUpload]) -> None:
        """Release temporary request files not consumed by a durable import."""
        for upload in uploads:
            upload.path.unlink(missing_ok=True)

    @staticmethod
    def validate_order_import_request(
        *,
        replace_conflicts: bool,
        replacement_reason: str,
        confirm_replacement_impact: bool,
    ) -> None:
        if replace_conflicts and (
            not confirm_replacement_impact or not replacement_reason.strip()
        ):
            raise ImportApplicationError("受控替换必须确认影响并填写替换原因。", 422)

    @staticmethod
    def _business_day_summary(business_date: str, station_name: str) -> dict | None:
        workbook = OrderRecordQueryService().load_business_day_workbook(
            station_name, business_date
        )
        return (
            asdict(build_dashboard_summary(workbook)) if workbook is not None else None
        )

    def validate_order(self, upload: StagedUpload, station_name: str | None = None) -> dict:
        try:
            ensure_runtime_dirs()
            suffix = upload.path.suffix or ".xlsx"
            upload_id = uuid4().hex
            validation = validate_order_workbook(upload.path)
            if not validation.ok:
                rejected_dir = rejected_upload_dir()
                rejected_dir.mkdir(parents=True, exist_ok=True)
                rejected_name = safe_filename(upload.filename, f"rejected{suffix}")
                target = rejected_dir / f"{upload_id}_{rejected_name}"
                self._move(upload.path, target)
                from .operation_log_repository import OperationLogService

                OperationLogService().add(
                    "order_upload_rejected",
                    f"订单明细入口拒绝文件：{upload.filename}",
                    "warn",
                )
                raise ImportApplicationError(validation.errors, 400)
            workbook = load_order_workbook(upload.path)
            business_date = report_business_date(workbook, station_name)
            archive_dir = order_upload_dir(business_date)
            archive_dir.mkdir(parents=True, exist_ok=True)
            archived_name = safe_filename(upload.filename, f"order_details{suffix}")
            archived = archive_dir / f"{upload_id}_{archived_name}"
            self._move(upload.path, archived)
            summary = asdict(build_dashboard_summary(workbook))
            UploadRecordService().record(
                upload_id,
                upload.filename,
                archived,
                business_date,
                asdict(validation),
                summary,
            )
            return {
                "upload_id": upload_id,
                "filename": upload.filename,
                "validation": asdict(validation),
                "summary": summary,
            }
        finally:
            upload.path.unlink(missing_ok=True)

    def import_orders(
        self,
        station_name: str,
        uploads: list[StagedUpload],
        *,
        replace_conflicts: bool = False,
        replacement_reason: str = "",
        expected_replacement_revision: str | None = None,
        confirm_replacement_impact: bool = False,
    ) -> dict:
        try:
            ensure_runtime_dirs()
            self.validate_order_import_request(
                replace_conflicts=replace_conflicts,
                confirm_replacement_impact=confirm_replacement_impact,
                replacement_reason=replacement_reason,
            )
            outcomes: list[dict] = []
            imported_days: set[str] = set()
            order_conflicts: list[dict[str, Any]] = []
            for upload in uploads:
                suffix = upload.path.suffix or ".xlsx"
                incoming_dir = uploads_dir() / "incoming" / upload.file_hash[:16]
                incoming_dir.mkdir(parents=True, exist_ok=True)
                stored_path = incoming_dir / safe_filename(
                    upload.filename, f"order_details{suffix}"
                )
                self._move(upload.path, stored_path)
                validation, workbook = inspect_order_workbook(stored_path)
                if not validation.ok or workbook is None:
                    rejected = rejected_upload_dir()
                    rejected.mkdir(parents=True, exist_ok=True)
                    rejected_name = safe_filename(upload.filename, f"rejected{suffix}")
                    shutil.copy2(
                        stored_path, rejected / f"{uuid4().hex}_{rejected_name}"
                    )
                    outcomes.append(
                        {
                            "filename": upload.filename,
                            "validation": asdict(validation),
                            "imports": [],
                            "status": "invalid",
                        }
                    )
                    continue
                boundary = StationSettingsService().legacy_compatible_settings_for_station(station_name)["business_day_boundary"]
                try:
                    split = split_order_workbook(workbook, boundary)
                except AmbiguousBusinessDateError:
                    outcomes.append(
                        {
                            "filename": upload.filename,
                            "validation": asdict(validation),
                            "imports": [],
                            "status": "needs_business_date",
                            "message": (
                                "订单记录对应多个业务日且数量并列，请使用页面上的订单上传入口"
                                "选择整张表归属的业务日。"
                            ),
                        }
                    )
                    continue
                log_order_import_diagnostics(
                    file_hash=upload.file_hash,
                    byte_count=upload.byte_count,
                    suffix=suffix,
                    station_name=station_name,
                    boundary=boundary,
                    business_workbooks=split,
                )
                try:
                    results = OrderImportWorkflowService().record(
                        upload.filename or stored_path.name,
                        upload.file_hash,
                        stored_path,
                        split,
                        station_name,
                        replace_conflicts=replace_conflicts,
                        replacement_reason=replacement_reason,
                        expected_replacement_revision=expected_replacement_revision,
                        require_active_station=True,
                    )
                except OrderConflictError as exc:
                    order_conflicts.extend(exc.conflicts)
                    outcomes.append(
                        {
                            "filename": upload.filename,
                            "validation": asdict(validation),
                            "imports": [],
                            "status": "conflict",
                            "message": str(exc),
                            "conflicts": exc.conflicts,
                            "impact": exc.impact,
                        }
                    )
                    continue
                except ImportMutationValidationError as exc:
                    raise ImportApplicationError(str(exc),422) from exc
                imported_days.update(str(item["business_date"]) for item in results)
                outcomes.append(
                    {
                        "filename": upload.filename,
                        "validation": asdict(validation),
                        "imports": results,
                        "status": "imported",
                    }
                )
            if not imported_days and order_conflicts:
                raise ImportApplicationError(
                    {
                        "code": "order_conflict",
                        "message": (
                            "订单号与已保存记录相同，但内容不同；本次未覆盖或忽略。"
                        ),
                        "conflicts": order_conflicts,
                        "impact": next(
                            (
                                item.get("impact")
                                for item in outcomes
                                if item.get("impact")
                            ),
                            None,
                        ),
                    },
                    409,
                )
            if not imported_days and outcomes:
                raise ImportApplicationError(
                    ["没有可导入的订单明细，请检查文件格式。"], 400
                )
            self.analytics_queries.warm_v2(station_name, max(imported_days) if imported_days else None)
            return {
                "files": outcomes,
                "business_days": [
                    {
                        **item,
                        "summary": self._business_day_summary(
                            str(item["business_date"]), station_name
                        ),
                    }
                    for item in BusinessDayQueryService().days_with_orders(
                        station_name, 120
                    )
                    if str(item["business_date"]) in imported_days
                ],
            }
        finally:
            self._discard_staged_uploads(uploads)

    def import_shift_reports(
        self,
        station_name: str,
        uploads: list[StagedUpload],
        business_date: str | None = None,
        *, expected_replacement_revision: str | None = None, replacement_reason: str = '',
    ) -> dict:
        try:
            ensure_runtime_dirs()
            outcomes: list[dict] = []
            imported_days: set[str] = set()
            for upload in uploads:
                suffix = upload.path.suffix or ".xlsx"
                target_dir = uploads_dir() / "shift_reports" / upload.file_hash[:16]
                target_dir.mkdir(parents=True, exist_ok=True)
                target = target_dir / safe_filename(
                    upload.filename, f"shift_report{suffix}"
                )
                self._move(upload.path, target)
                validation = validate_shift_report(target)
                if not validation.ok:
                    rejected = rejected_upload_dir()
                    rejected.mkdir(parents=True, exist_ok=True)
                    rejected_name = safe_filename(upload.filename, f"rejected{suffix}")
                    shutil.copy2(target, rejected / f"{uuid4().hex}_{rejected_name}")
                    outcomes.append(
                        {
                            "filename": upload.filename,
                            "validation": asdict(validation),
                            "import": None,
                            "status": "invalid",
                        }
                    )
                    continue
                report = load_shift_report(target)
                try:
                    result = ShiftReportImportService().record(
                        upload.filename or target.name,
                        upload.file_hash,
                        target,
                        report,
                        business_date=business_date,
                        station_name=station_name,
                        require_active_station=True,
                        expected_replacement_revision=expected_replacement_revision,
                        replacement_reason=replacement_reason,
                    )
                except ImportRevisionConflictError as exc:
                    raise ImportApplicationError(exc.detail,409) from exc
                except ImportMutationValidationError as exc:
                    raise ImportApplicationError(str(exc),422) from exc
                except ValueError as exc:
                    outcomes.append(
                        {
                            "filename": upload.filename,
                            "validation": asdict(validation),
                            "import": None,
                            "status": "failed",
                            "message": str(exc),
                        }
                    )
                    continue
                imported_days.add(str(result["business_date"]))
                outcomes.append(
                    {
                        "filename": upload.filename,
                        "validation": asdict(validation),
                        "import": result,
                        "status": "imported",
                    }
                )
            if not imported_days and outcomes:
                raise ImportApplicationError(
                    ["没有可导入的综合班报表，请检查文件格式。"], 400
                )
            return {"files": outcomes, "business_days": sorted(imported_days)}
        finally:
            self._discard_staged_uploads(uploads)

    def import_references(
        self, station_name: str, business_date: str, uploads: list[StagedUpload]
    ) -> dict:
        try:
            try:
                business_date = strict_business_date(business_date)
            except ValueError as exc:
                raise ImportApplicationError(str(exc), 422) from exc
            ensure_runtime_dirs()
            imported: list[dict] = []
            outcomes: list[dict] = []
            for upload in uploads:
                suffix = upload.path.suffix or ".xlsx"
                try:
                    target_dir = contained_path(uploads_dir(), "references", business_date, upload.file_hash[:16])
                    target = contained_path(uploads_dir(), "references", business_date, upload.file_hash[:16], safe_filename(upload.filename, f"reference{suffix}"))
                except ValueError as exc:
                    raise ImportApplicationError(str(exc), 422) from exc
                target_dir.mkdir(parents=True, exist_ok=True)
                self._move(upload.path, target)
                try:
                    reference = parse_customer_reference(target)
                except Exception as exc:  # noqa: BLE001 - parse failures are intentionally a per-file result
                    outcomes.append(
                        {
                            "filename": upload.filename,
                            "status": "failed",
                            "message": (
                                f"无法导入客户历史表 {upload.filename}："
                                f"{str(exc).splitlines()[0][:300]}"
                            ),
                        }
                    )
                    continue
                ReferenceImportService().record(
                    business_date,
                    upload.filename or target.name,
                    upload.file_hash,
                    target,
                    reference,
                    station_name,
                    require_active_station=True,
                )
                result = {
                    "filename": upload.filename,
                    "report_type": reference["report_type"],
                    "read_only": True,
                }
                imported.append(result)
                outcomes.append({**result, "status": "imported"})
            if not imported and outcomes:
                raise ImportApplicationError(
                    {"message": "没有可导入的客户历史表。", "files": outcomes}, 400
                )
            return {
                "business_date": business_date,
                "references": imported,
                "files": outcomes,
            }
        finally:
            self._discard_staged_uploads(uploads)

    def history(self, station_name: str) -> dict:
        batches = OrderImportQueryService().list_batches(station_name)
        for batch in batches:
            batch["kind"] = "order"
        shift_batches = [
            {**item, "kind": "shift_report", "business_dates": [item["business_date"]]}
            for item in ShiftReportQueryService().list_imports(station_name)
        ]
        merged = sorted(
            [*batches, *shift_batches],
            key=lambda item: str(item["created_at"]),
            reverse=True,
        )
        flags = BusinessDayQueryService().data_flags(
            station_name,
            sorted({day for batch in merged for day in batch["business_dates"]}),
        )
        for batch in merged:
            batch["day_flags"] = {day: flags[day] for day in batch["business_dates"]}
        return {"batches": merged}

    def delete_batch(self, station_name: str, batch_id: str, *, expected_revision: str, reason: str = '') -> dict:
        if batch_id.startswith("shiftreport_"):
            try:
                result = ShiftReportImportService().delete(batch_id, station_name, expected_revision=expected_revision, reason=reason)
            except ImportRevisionConflictError as exc:
                raise ImportApplicationError(exc.detail, 409) from exc
            except ImportMutationValidationError as exc:
                raise ImportApplicationError(str(exc), 422) from exc
            if result is None:
                raise ImportApplicationError("导入批次不存在。", 404)
            flags = BusinessDayQueryService().data_flags(
                station_name, [result["business_date"]]
            )
            return {
                **result,
                "kind": "shift_report",
                "business_dates": [
                    {
                        "business_date": result["business_date"],
                        **flags.get(
                            result["business_date"],
                            {"has_shift": False, "has_reports": False},
                        ),
                    }
                ],
            }
        try:
            result = OrderImportWorkflowService().delete(batch_id, station_name, expected_revision=expected_revision, reason=reason)
        except ImportRevisionConflictError as exc:
            raise ImportApplicationError(exc.detail, 409) from exc
        except ImportMutationValidationError as exc:
            raise ImportApplicationError(str(exc), 422) from exc
        except ValueError as exc:
            raise ImportApplicationError(str(exc),409) from exc
        if result is None:
            raise ImportApplicationError("导入批次不存在。", 404)
        self.analytics_queries.warm_v2(station_name)
        flags = BusinessDayQueryService().data_flags(
            station_name, [item["business_date"] for item in result["business_dates"]]
        )
        return {
            **result,
            "business_dates": [
                {
                    **item,
                    **flags.get(
                        item["business_date"],
                        {"has_shift": False, "has_reports": False},
                    ),
                }
                for item in result["business_dates"]
            ],
        }
