"""Report generation, archive download, and history APIs."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
from typing import Any, Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..analytics import build_dashboard_summary
from ..business_day_query_service import BusinessDayQueryService
from ..database import backup_database, ensure_runtime_dirs
from ..file_utils import report_output_dir
from ..manual_supplement_query_service import ManualSupplementQueryService
from ..operation_log_repository import OperationLogService
from ..order_record_query_service import OrderRecordQueryService
from ..paths import application_root
from ..report_batch_query_service import ReportBatchQueryService
from ..report_batch_workflow_service import ReportBatchWorkflowService, ReportSourceChangedError
from ..report_service import assemble_report_input
from ..reports import generate_reports
from ..shift_query_service import ShiftQueryService
from ..shift_report_query_service import ShiftReportQueryService
from ..shift_workflow_service import SHIFT_OBJECT_KEY
from ..supplement_requirements import build_supplement_requirements
from ..upload_record_service import UploadRecordService
from .context import active_station

router = APIRouter()

class ReportRequest(BaseModel):
    upload_id: Optional[str] = None
    business_date: Optional[str] = None
    mode: str = "preview"
    shift_input: dict = {}


@router.post("/api/reports/generate")
def generate_report_files(request: ReportRequest) -> dict:
    ensure_runtime_dirs()
    if request.business_date:
        station = active_station(require_explicit=True)
        source_revision = ReportBatchQueryService().source_revision()
        workbook = OrderRecordQueryService().load_business_day_workbook(station, request.business_date)
        if workbook is None:
            raise HTTPException(status_code=404, detail="该业务日没有可用订单数据。")
        mode = request.mode if request.mode in {"preview", "formal"} else "preview"
        saved_shift = ShiftQueryService().for_business_day(request.business_date, station, SHIFT_OBJECT_KEY)
        shift_report = ShiftReportQueryService().for_business_day(request.business_date, station)
        day_state = BusinessDayQueryService().state(station, request.business_date)
        report_basis = "orders_only" if day_state["shift_report_mode"] == "skipped" else "orders_and_shift"
        if mode == "formal":
            # formal 门槛：班报确认（业务日置 confirmed）或旧的交接班 confirmed 任一即可
            day_status = day_state["status"]
            shift_confirmed = bool(saved_shift and saved_shift.get("status") == "confirmed")
            if not (shift_confirmed or day_status == "confirmed" or report_basis == "orders_only"):
                raise HTTPException(status_code=409, detail="正式报表需要确认班报；如当天不上传班报，请先明确选择仅订单数据出报。")
        supplements = ManualSupplementQueryService().supplements_for_business_day(station, request.business_date)
        requirements = build_supplement_requirements(
            workbook, build_dashboard_summary(workbook), shift_report, supplements, saved_shift,
        )
        report_warnings: list[str] = []
        payment_review_missing = any(
            item.get("key") == "payment_review" and item.get("status") == "missing"
            for item in requirements
        )
        if mode == "formal" and payment_review_missing:
            # 对账属于财务风险提示，不再作为生成门槛。未确认时保留系统推导值，
            # 其他已保存补录（尤其非油品渠道金额）仍独立进入正式报表。
            report_warnings.append(
                "油品销售/会员充值的现金·富友尚未人工对账，本次按系统参考值生成；"
                "非油品销售的人工补录已照常采用。"
            )
        shift_input = assemble_report_input(
            request.business_date,
            station,
            mode,
            workbook,
            saved_shift,
            shift_report,
            supplements,
            requirements,
            request.shift_input,
        )
        output_dir = report_output_dir(request.business_date, station)
        staging_dir = output_dir.with_name(f".{output_dir.name}.generating_{uuid4().hex}")
        batch_record_id: int | None = None
        try:
            batch_record_id = ReportBatchWorkflowService().begin(
                request.business_date,
                station,
                report_basis,
                staging_dir,
                source_revision,
            )
            database_backup = backup_database()
            generated = generate_reports(workbook, shift_input, staging_dir)
            manifest = {
                "business_date": request.business_date,
                "station_name": station,
                "mode": mode,
                "report_basis": report_basis,
                "source_revision": source_revision,
                "shift_status": saved_shift.get("status") if saved_shift else "not_started",
                "supplements": supplements,
                "supplement_requirements": requirements,
                "warnings": report_warnings,
                "database_backup": str(database_backup.resolve()) if database_backup else None,
                "reports": {key: path.name for key, path in generated.items()},
            }
            staging_manifest = staging_dir / "manifest.json"
            staging_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
            generated = ReportBatchWorkflowService().complete(
                batch_record_id,
                generated,
                staging_dir,
                output_dir,
                source_revision,
            )
        except ReportSourceChangedError as exc:
            if staging_dir.is_dir():
                shutil.rmtree(staging_dir)
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            if staging_dir.is_dir():
                shutil.rmtree(staging_dir)
            if batch_record_id is not None:
                ReportBatchWorkflowService().fail(batch_record_id, f"生成或发布失败：{exc}")
            raise
        manifest_path = output_dir / "manifest.json"
        OperationLogService().add("reports_generated", f"{request.business_date} 已生成{ '正式' if mode == 'formal' else '预览'}报表")
        return {
            "batch_id": output_dir.name,
            "mode": mode,
            "report_basis": report_basis,
            "warnings": report_warnings,
            "archive": {"absolute_dir": str(output_dir.resolve()), "relative_dir": str(output_dir.relative_to(application_root()))},
            "manifest_path": str(manifest_path.resolve()),
            "files": [
                {"type": key, "filename": path.name, "path": str(path.resolve()), "download_url": f"/api/reports/file/{output_dir.name}/{path.name}"}
                for key, path in generated.items()
            ],
        }

    # F02：旧版“按 upload_id 直接出报”入口退役。
    # upload_batches 只有文件名/路径/归档日期，没有站点与文件哈希，无法证明
    # 归属；该入口会绕过站点、业务日来源与正式条件门槛（B 站无订单仍可出报）。
    # 只保留 404（记录不存在）与 410（入口停用）两种明确结果，不猜站点。
    if not UploadRecordService().get(request.upload_id):
        raise HTTPException(status_code=404, detail="没有找到对应的订单明细上传记录，请重新上传。")
    raise HTTPException(
        status_code=410,
        detail=(
            "旧版按上传记录直接出报的入口已停用：该入口无法确定站点、业务日来源与正式条件。"
            "请在“今日工作”按当前站点和业务日重新生成报表。"
        ),
    )


@router.get("/api/reports/download/{upload_id}/{filename}")
def download_report(upload_id: str, filename: str) -> FileResponse:
    try:
        path = ReportBatchQueryService().registered_report_file(filename, active_station(), upload_id=upload_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if path is None:
        raise HTTPException(status_code=404, detail="报表文件不存在。")
    return FileResponse(path, filename=filename)


@router.get("/api/reports/file/{batch_id}/{filename}")
def download_report_file(batch_id: str, filename: str) -> FileResponse:
    try:
        path = ReportBatchQueryService().registered_report_file(filename, active_station(), batch_id=batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if path is None:
        raise HTTPException(status_code=404, detail="没有找到指定报表批次中的文件。")
    return FileResponse(path, filename=filename)


@router.get("/api/reports/history")
def list_report_history() -> dict:
    ensure_runtime_dirs()
    return {"reports": ReportBatchQueryService().history(active_station())}
