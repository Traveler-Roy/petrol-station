"""Application orchestration for report generation and archive lookup."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any
from uuid import uuid4

from .analytics import build_dashboard_summary
from .business_day_query_service import BusinessDayQueryService
from .database import backup_database, ensure_runtime_dirs
from .file_utils import report_output_dir
from .financial_rules import GENERATED_FINANCIAL_RULE_VERSION, TARGET_FINANCIAL_RULE_VERSION
from .financial_fact_service import FinancialFactService
from .manual_supplement_query_service import ManualSupplementQueryService
from .operation_log_repository import OperationLogService
from .order_record_query_service import OrderRecordQueryService
from .paths import application_root
from .report_batch_query_service import ReportBatchQueryService
from .report_batch_workflow_service import (
    ReportBatchWorkflowService,
    ReportSourceChangedError,
)
from .report_service import assemble_report_input
from .reports import generate_reports
from .shift_query_service import ShiftQueryService
from .shift_report_query_service import ShiftReportQueryService
from .shift_workflow_service import SHIFT_OBJECT_KEY
from .station_settings_service import StationSettingsService
from .supplement_requirements import build_supplement_requirements
from .upload_record_service import UploadRecordService


class ReportApplicationError(ValueError):
    def __init__(self, detail: str | dict, status_code: int):
        super().__init__(detail.get('message', str(detail)) if isinstance(detail, dict) else detail)
        self.detail = detail
        self.status_code = status_code


class ReportApplicationService:
    def generate(
        self,
        station_name: str | None,
        business_date: str | None,
        mode: str,
        shift_input: dict[str, Any],
        upload_id: str | None,
        expected_source_revision: int | None = None,
        *, accept_volume_difference: bool = False,
    ) -> dict:
        ensure_runtime_dirs()
        if not business_date:
            if not UploadRecordService().get(upload_id):
                raise ReportApplicationError(
                    "没有找到对应的订单明细上传记录，请重新上传。", 404
                )
            raise ReportApplicationError(
                "旧版按上传记录直接出报的入口已停用：该入口无法确定站点、业务日来源与正式条件。请在“今日工作”按当前站点和业务日重新生成报表。",
                410,
            )
        if not station_name:
            raise ReportApplicationError("当前请求缺少站点。", 422)
        from .database import read_snapshot_scope
        with read_snapshot_scope():
            readiness = FinancialFactService().readiness(station_name, business_date)
            report_mode = mode if mode in {"preview", "formal"} else "preview"
            incomplete = not readiness['can_generate']
            if accept_volume_difference and expected_source_revision is None:
                raise ReportApplicationError('请重新读取报表，再确认本次销量差额。', 409)
            confirmed_differences = (readiness['confirmable_volume_differences']
                                     if report_mode == 'formal' and accept_volume_difference else [])
            if report_mode == 'formal' and incomplete and not confirmed_differences:
                report_mode = 'preview'
            if expected_source_revision is not None and expected_source_revision != readiness['source_revision']:
                raise ReportApplicationError({'code':'report_source_changed', 'message':'报表来源已变化，请重新核对后生成。',
                                              'source_revision':readiness['source_revision']},409)
            configuration_snapshot = (
                StationSettingsService().runtime_configuration_snapshot_for_station(
                    station_name
                )
            )
            station_settings = configuration_snapshot["settings"]
            station_config_version_id = configuration_snapshot["version_id"]
            source_revision = readiness['source_revision']
            workbook = OrderRecordQueryService().load_business_day_workbook(
                station_name, business_date
            )
            if workbook is None:
                raise ReportApplicationError("该业务日没有可用订单数据。", 404)
            saved_shift = ShiftQueryService().for_business_day(
                business_date, station_name, SHIFT_OBJECT_KEY
            )
            shift_report = ShiftReportQueryService().for_business_day(
                business_date, station_name
            )
            state = BusinessDayQueryService().state(station_name, business_date)
            report_basis = (
                "orders_only"
                if state["shift_report_mode"] == "skipped"
                else "orders_and_shift"
            )
            if report_mode == "formal" and GENERATED_FINANCIAL_RULE_VERSION != TARGET_FINANCIAL_RULE_VERSION and not (
                bool(saved_shift and saved_shift.get("status") == "confirmed")
                or state["status"] == "confirmed"
                or report_basis == "orders_only"
            ):
                raise ReportApplicationError(
                    "正式报表需要确认班报；如当天不上传班报，请先明确选择仅订单数据出报。",
                    409,
                )
            supplements = ManualSupplementQueryService().supplements_for_business_day(
                station_name, business_date
            )
            requirements = build_supplement_requirements(
                workbook,
                build_dashboard_summary(workbook),
                shift_report,
                supplements,
                saved_shift,
                station_name=station_name,
                station_settings=station_settings,
            )
            warnings: list[str] = ['资料未完整：已按当前保存资料生成，空白保留，参考值待核对；不代表财务签字。'] if incomplete and not confirmed_differences else []
            if confirmed_differences:
                warnings.append('已确认按泵码净量与价档销量的差额出表。详见报表页脚和本批生成记录。')
            if report_mode == "formal" and GENERATED_FINANCIAL_RULE_VERSION != TARGET_FINANCIAL_RULE_VERSION and any(
                item.get("key") == "payment_review" and item.get("status") == "missing"
                for item in requirements
            ):
                warnings.append(
                    "油品销售/会员充值的现金·富友尚未人工对账，本次按系统参考值生成；非油品销售的人工补录已照常采用。"
                )
            assembled = assemble_report_input(
                business_date,
                station_name,
                report_mode,
                workbook,
                saved_shift,
                shift_report,
                supplements,
                requirements,
                shift_input,
                station_settings=station_settings,
            )
            assembled['confirmed_volume_differences'] = confirmed_differences
        output_dir = report_output_dir(business_date, station_name)
        staging_dir = output_dir.with_name(
            f".{output_dir.name}.generating_{uuid4().hex}"
        )
        batch_id: int | None = None
        try:
            batch_id = ReportBatchWorkflowService().begin(
                business_date,
                station_name,
                report_basis,
                staging_dir,
                source_revision,
                station_config_version_id=station_config_version_id,
                report_mode=report_mode,
            )
            database_backup = backup_database()
            generated = generate_reports(workbook, assembled, staging_dir)
            manifest = {
                "financial_rule_version": GENERATED_FINANCIAL_RULE_VERSION,
                "report_readiness": readiness,
                "business_date": business_date,
                "station_name": station_name,
                "mode": report_mode,
                "report_basis": report_basis,
                "source_revision": source_revision,
                "station_config_version_id": station_config_version_id,
                "shift_status": saved_shift.get("status")
                if saved_shift
                else "not_started",
                "supplements": supplements,
                "supplement_requirements": requirements,
                "warnings": warnings,
                "database_backup": str(database_backup.resolve())
                if database_backup
                else None,
                "reports": {key: path.name for key, path in generated.items()},
            }
            if confirmed_differences:
                manifest['volume_difference_confirmation'] = {
                    'source_revision': source_revision, 'differences': confirmed_differences,
                }
            (staging_dir / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            generated = ReportBatchWorkflowService().complete(
                batch_id, generated, staging_dir, output_dir, source_revision,
                volume_confirmation={**manifest['volume_difference_confirmation'],
                                     'financial_revision': readiness['financial_revision']} if confirmed_differences else None,
            )
        except ReportSourceChangedError as exc:
            if staging_dir.is_dir():
                shutil.rmtree(staging_dir)
            raise ReportApplicationError(str(exc), 409) from exc
        except Exception as exc:
            if staging_dir.is_dir():
                shutil.rmtree(staging_dir)
            if batch_id is not None:
                ReportBatchWorkflowService().fail(batch_id, f"生成或发布失败：{exc}")
            raise
        OperationLogService().add(
            "reports_generated",
            f"{business_date} 已生成"
            f"{'正式' if report_mode == 'formal' else '预览'}报表",
        )
        return {
            "financial_rule_version": GENERATED_FINANCIAL_RULE_VERSION,
            "report_readiness": readiness,
            "batch_id": output_dir.name,
            "mode": report_mode,
            "report_basis": report_basis,
            "warnings": warnings,
            "archive": {
                "absolute_dir": str(output_dir.resolve()),
                "relative_dir": str(output_dir.relative_to(application_root())),
            },
            "manifest_path": str((output_dir / "manifest.json").resolve()),
            "files": [
                {
                    "type": key,
                    "filename": path.name,
                    "path": str(path.resolve()),
                    "download_url": f"/api/reports/file/{output_dir.name}/{path.name}",
                }
                for key, path in generated.items()
            ],
        }

    def registered_file(
        self,
        station_name: str,
        filename: str,
        *,
        upload_id: str | None = None,
        batch_id: str | None = None,
    ) -> Path:
        try:
            path = ReportBatchQueryService().registered_report_file(
                filename, station_name, upload_id=upload_id, batch_id=batch_id
            )
        except ValueError as exc:
            raise ReportApplicationError(str(exc), 409) from exc
        if path is None:
            message = (
                "报表文件不存在。" if upload_id else "没有找到指定报表批次中的文件。"
            )
            raise ReportApplicationError(message, 404)
        return path

    def history(self, station_name: str) -> dict:
        ensure_runtime_dirs()
        return {"reports": ReportBatchQueryService().history(station_name)}
