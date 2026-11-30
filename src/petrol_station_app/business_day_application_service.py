"""Application-facing views and workflows for an individual business day."""

from __future__ import annotations

from .daily_return_service import DailyReturnService

from dataclasses import asdict
from pathlib import Path
from typing import Any

from .analytics import build_dashboard_summary, build_operational_analytics
from .analytics_query_service import AnalyticsQueryService
from .business_day_query_service import BusinessDayQueryService
from .business_date_policy import BusinessDatePolicy
from .financial_fact_service import FinancialFactService
from .business_day_workflow_service import BusinessDayWorkflowService
from .file_utils import business_date_text
from .manual_supplement_query_service import ManualSupplementQueryService
from .manual_supplement_service import ManualSupplementService
from .order_import_query_service import OrderImportQueryService
from .order_record_query_service import OrderRecordQueryService
from .parser import load_order_workbook
from .paths import application_root
from .reconciliation import build_reconciliation
from .reference_import_service import ReferenceImportService
from .report_batch_query_service import ReportBatchQueryService
from .report_service import (
    assemble_report_input,
    handover_preview_model,
    payment_preview_model,
    sales_preview_model,
)
from .revision_service import RevisionService
from .shift import default_shift_input
from .shift_query_service import ShiftQueryService
from .shift_report_import_service import ShiftReportImportService
from .shift_report_query_service import ShiftReportQueryService
from .shift_workflow_service import SHIFT_OBJECT_KEY, ShiftWorkflowService
from .station_settings_service import StationSettingsService
from .supplement_requirements import build_supplement_requirements
from .upload_record_service import UploadRecordService


class BusinessDayNotFoundError(ValueError):
    """The requested business-day view has no data source."""


class BusinessDayApplicationService:
    """Orchestrates view assembly across the business-day domain services."""

    def __init__(self, analytics_queries: AnalyticsQueryService | None = None):
        self.analytics_queries = analytics_queries or AnalyticsQueryService()
        self.supplements = ManualSupplementService()

    def mutation_permissions(self, station_name: str, business_date: str) -> dict:
        return {"station_name": station_name, **BusinessDatePolicy().permissions(business_date_text(business_date))}

    @staticmethod
    def report_payload(
        business_date: str, item: dict | None, include_files: bool = True
    ) -> dict:
        status = str((item or {}).get("status") or "none")
        needs_regeneration = bool((item or {}).get("needs_regeneration"))
        current = (
            bool(item and item.get("reports"))
            and not needs_regeneration
            and status == "valid"
        )
        payload: dict[str, Any] = {
            "generated": current,
            "report_basis": (item or {}).get("report_basis") or "orders_and_shift",
            "needs_regeneration": needs_regeneration,
            "financial_rule_version": (item or {}).get('financial_rule_version') or 'orders-v1',
            "legacy_rule": bool(item and item.get('financial_rule_version', 'orders-v1') == 'orders-v1'),
            "report_mode": (item or {}).get('report_mode') or 'legacy_unverified',
            "formal_generated": current and (item or {}).get('report_mode') == 'formal',
        }
        if not include_files:
            return payload
        payload.update(
            {
                "status": status,
                "failure_reason": str((item or {}).get("failure_reason") or ""),
            }
        )
        if item is None or needs_regeneration or status != "valid":
            return {**payload, "business_date": business_date, "files": {}}
        batch_id = Path(str(item.get("folder") or "")).name
        paths = item.get("report_paths") or {}
        files = {
            report_type: {
                "filename": filename,
                "download_url": f"/api/reports/file/{batch_id}/{filename}",
            }
            for report_type, filename in (item.get("reports") or {}).items()
            if report_type in paths
        }
        return {
            **payload,
            "generated": bool(files),
            "business_date": business_date,
            "time": item.get("time") or "",
            "files": files,
        }

    def latest_report(self, station_name: str, business_date: str) -> dict:
        item = (
            ReportBatchQueryService()
            .latest_for_business_days(station_name, [business_date])
            .get(business_date_text(business_date))
        )
        return self.report_payload(business_date, item)

    @staticmethod
    def _enrich_shift_report(
        shift_report: dict[str, Any] | None, summary: dict[str, Any]
    ) -> dict[str, Any] | None:
        if shift_report is None:
            return None
        gross = float((shift_report.get("gun_total") or {}).get("volume") or 0)
        shift_report["meter_gross_volume"] = gross
        shift_report["missed_volume_guns"] = [
            row
            for row in shift_report.get("guns", [])
            if float(row.get("missed_volume") or 0) > 0
        ]
        shift_report["comparison"] = {
            "meter_gross_volume": gross,
            "order_volume": float(summary.get("total_volume_liters") or 0),
            "delta_liters": round(
                gross - float(summary.get("total_volume_liters") or 0), 2
            ),
        }
        return shift_report

    def detail(
        self, station_name: str, business_date: str, include_analytics: bool = True
    ) -> dict:
        workbook = OrderRecordQueryService().load_business_day_workbook(
            station_name, business_date
        )
        if workbook is None:
            raise BusinessDayNotFoundError("没有找到该业务日的结构化订单。")
        summary = asdict(build_dashboard_summary(workbook))
        previous_summary = None
        analytics = None
        if include_analytics:
            all_days = [item for item in BusinessDayQueryService().days_with_orders(station_name, 120)
                        if str(item['business_date']) <= business_date]
            confirmed = [item for item in all_days if item.get("status") == "confirmed"]
            workbooks: dict[str, Any] = {business_date: workbook}
            summaries: dict[str, dict] = {business_date: summary}
            history: list[dict] = []
            member_workbooks: list[Any] = []
            for item in all_days:
                day = str(item["business_date"])
                day_workbook = workbooks.get(
                    day
                ) or OrderRecordQueryService().load_business_day_workbook(
                    station_name, day
                )
                if day_workbook is None:
                    continue
                workbooks[day] = day_workbook
                day_summary = summaries.get(day) or asdict(
                    build_dashboard_summary(day_workbook)
                )
                summaries[day] = day_summary
                member_workbooks.append(day_workbook)
                history.append({"business_date": day, "summary": day_summary})
            earlier = sorted(day for day in summaries if day < business_date)
            previous_summary = summaries[earlier[-1]] if earlier else None
            analytics = build_operational_analytics(
                workbook,
                history,
                member_workbooks=member_workbooks,
                member_business_days=len(all_days),
                pending_days=max(0, len(all_days) - len(confirmed)),
            )
        references = ReferenceImportService().for_business_day(
            business_date, station_name
        )
        shift = ShiftQueryService().for_business_day(
            business_date, station_name, SHIFT_OBJECT_KEY
        )
        supplements = ManualSupplementQueryService().supplements_for_business_day(
            station_name, business_date
        )
        shift_report = self._enrich_shift_report(
            ShiftReportQueryService().for_business_day(business_date, station_name),
            summary,
        )
        state = BusinessDayQueryService().state(station_name, business_date)
        requirements = build_supplement_requirements(
            workbook, summary, shift_report, supplements, shift, station_name=station_name
        )
        readiness = FinancialFactService().readiness(station_name, business_date)
        return {
            "business_date": business_date,
            "business_day_status": state["status"],
            "mutation_permissions": state["mutation_permissions"],
            "report_readiness": readiness,
            "financial_summary": readiness['metrics'],
            "summary_basis": 'orders_reference',
            "shift_report_mode": state["shift_report_mode"],
            "summary": summary,
            "previous_summary": previous_summary,
            "references": references,
            "supplements": supplements,
            "daily_return_review": DailyReturnService().view(station_name, business_date),
            "supplement_requirements": requirements,
            "payment_preview": self.supplements.payment_preview(
                workbook, summary, shift_report, supplements
            ),
            "shift_report": shift_report,
            "source_batches": OrderImportQueryService().source_batches(
                business_date, station_name
            ),
            "latest_report": self.latest_report(station_name, business_date),
            "reconciliation": build_reconciliation(
                summary, references, shift, supplements, shift_report
            ),
            "analytics": analytics,
        }

    def history(self, station_name: str) -> dict:
        metadata = BusinessDayQueryService().history_metadata(station_name, 120)
        report_by_date: dict[str, dict] = {}
        for item in sorted(ReportBatchQueryService().history(station_name), key=lambda row: row.get('report_mode') != 'formal'):
            report_by_date.setdefault(str(item.get("business_date") or ""), item)
        days = []
        for item in metadata:
            business_date = str(item["business_date"])
            workbook = OrderRecordQueryService().load_business_day_workbook(
                station_name, business_date
            )
            days.append(
                {
                    **item,
                    "summary": asdict(build_dashboard_summary(workbook))
                    if workbook is not None
                    else None,
                    "latest_report": self.report_payload(
                        business_date,
                        report_by_date.get(business_date),
                        include_files=False,
                    ),
                    "financial_summary": FinancialFactService().view(station_name, business_date)['settlement']['metrics'],
                    "summary_basis": 'orders_reference',
                }
            )
        return {
            "boundary": str(StationSettingsService().runtime_settings_for_station(station_name)["business_day_boundary"]),
            "days": days,
        }

    def history_detail(self, station_name: str, business_date: str) -> dict:
        if (
            OrderRecordQueryService().load_business_day_workbook(
                station_name, business_date
            )
            is not None
        ):
            return self.detail(station_name, business_date, include_analytics=False)
        sources = OrderImportQueryService().source_batches(business_date, station_name)
        if not sources:
            raise BusinessDayNotFoundError("该业务日已没有订单或班报来源。")
        state = BusinessDayQueryService().state(station_name, business_date)
        return {
            "business_date": business_date,
            "business_day_status": state["status"],
            "mutation_permissions": state["mutation_permissions"],
            "shift_report_mode": state["shift_report_mode"],
            "summary": None,
            "financial_summary": FinancialFactService().view(station_name, business_date)['settlement']['metrics'],
            "summary_basis": 'orders_reference',
            "previous_summary": None,
            "references": ReferenceImportService().for_business_day(
                business_date, station_name
            ),
            "supplements": ManualSupplementQueryService().supplements_for_business_day(
                station_name, business_date
            ),
            "shift_report": ShiftReportQueryService().for_business_day(
                business_date, station_name
            ),
            "source_batches": sources,
            "latest_report": self.latest_report(station_name, business_date),
            "reconciliation": [],
            "analytics": None,
        }

    def revisions(self, station_name: str, business_date: str) -> dict:
        return {
            "business_date": business_date,
            "station_name": station_name,
            "revisions": RevisionService().fact_history(station_name, business_date),
        }

    def list_days(self, station_name: str) -> dict:
        return {"days": BusinessDayQueryService().days_with_orders(station_name, 120)}

    def confirm_shift_report(
        self, station_name: str, business_date: str, confirmed_by: str, *, expected_revision: int | None = None, reason: str = ''
    ) -> dict:
        result = ShiftReportImportService().confirm(
            business_date, confirmed_by, station_name, expected_revision=expected_revision, reason=reason
        )
        self.analytics_queries.warm_v2(station_name)
        return result

    def skip_shift_report(self, station_name: str, business_date: str) -> dict:
        return BusinessDayWorkflowService().skip_shift_report(
            station_name, business_date
        )

    def shift_payload(
        self, station_name: str, business_date: str, saved: dict | None = None
    ) -> dict:
        template = default_shift_input(StationSettingsService().runtime_settings_for_station(station_name))
        saved = saved or ShiftQueryService().for_business_day(
            business_date, station_name, SHIFT_OBJECT_KEY
        )
        if not saved:
            return {
                **template,
                "business_date": business_date,
                "status": "draft",
                "business_day_status": "open",
                "revision": RevisionService().object_revision(station_name, business_date, SHIFT_OBJECT_KEY),
            }
        saved_guns = {int(row["gun_no"]): row for row in saved.get("gun_rows", [])}
        tanks = list(saved.get("tank_rows", []))
        return {
            **template,
            **saved,
            "gun_rows": [
                {**row, **saved_guns.get(int(row["gun_no"]), {})}
                for row in template["gun_rows"]
            ],
            "tank_rows": tanks or template["tank_rows"],
        }

    def save_shift_draft(
        self,
        station_name: str,
        business_date: str,
        payload: dict,
        expected_revision: int | None,
        reason: str = "",
    ) -> dict:
        return self.shift_payload(
            station_name,
            business_date,
            ShiftWorkflowService(require_active_station=True).save_draft(
                business_date,
                payload,
                station_name,
                expected_revision=expected_revision,
                reason=reason,
            ),
        )

    def save_shift_handover(
        self,
        station_name: str,
        business_date: str,
        payload: dict,
        expected_revision: int | None,
        reason: str = "",
    ) -> dict:
        return self.shift_payload(
            station_name,
            business_date,
            ShiftWorkflowService(require_active_station=True).save_handover(
                business_date,
                payload,
                station_name,
                expected_revision=expected_revision,
                reason=reason,
            ),
        )

    def confirm_shift_takeover(
        self,
        station_name: str,
        business_date: str,
        payload: dict,
        expected_revision: int | None,
        reason: str = "",
    ) -> dict:
        return self.shift_payload(
            station_name,
            business_date,
            ShiftWorkflowService(require_active_station=True).confirm_takeover(
                business_date,
                payload,
                station_name,
                expected_revision=expected_revision,
                reason=reason,
            ),
        )

    def return_shift_handover(
        self,
        station_name: str,
        business_date: str,
        payload: dict,
        expected_revision: int | None,
        reason: str = "",
    ) -> dict:
        return self.shift_payload(
            station_name,
            business_date,
            ShiftWorkflowService(require_active_station=True).return_handover(
                business_date,
                payload,
                station_name,
                expected_revision=expected_revision,
                reason=reason,
            ),
        )

    def _dashboard_payload(self, upload: dict) -> dict:
        workbook_path = application_root() / str(upload["stored_path"])
        if not workbook_path.exists():
            raise BusinessDayNotFoundError("订单明细原始文件不存在，请重新上传。")
        workbook = load_order_workbook(workbook_path)
        summary = upload.get("summary") or asdict(build_dashboard_summary(workbook))
        history = UploadRecordService().dashboard_history()
        members = []
        records = UploadRecordService().history_records()
        for record in records:
            path = application_root() / str(record["stored_path"])
            if path.exists():
                try:
                    members.append(load_order_workbook(path))
                except Exception:  # noqa: BLE001, S112 - a corrupt historical upload must not block dashboard loading
                    continue
        return {
            "upload_id": upload["upload_id"],
            "filename": upload.get("filename", ""),
            "business_date": upload["business_date"],
            "summary": summary,
            "analytics": build_operational_analytics(
                workbook,
                history,
                member_workbooks=members or [workbook],
                member_business_days=len(records) or 1,
            ),
        }

    def current_dashboard(self) -> dict:
        upload = UploadRecordService().latest()
        return (
            self._dashboard_payload(upload)
            if upload
            else {
                "upload_id": None,
                "filename": "",
                "business_date": "",
                "summary": None,
                "analytics": None,
            }
        )

    def dashboard_days(self) -> dict:
        return {"days": UploadRecordService().days()}

    def dashboard_day(self, business_date: str) -> dict:
        upload = UploadRecordService().for_business_date(business_date)
        if not upload:
            raise BusinessDayNotFoundError("没有找到该日期的订单明细。")
        return self._dashboard_payload(upload)

    def report_preview(self, station_name: str, business_date: str, *, draft=None, report_edits=None, compact=False, report_scope=None, reset_missing_fields=False, handover_preview=None) -> dict:
        from .database import read_snapshot_scope
        with read_snapshot_scope() as connection:
            workbook = OrderRecordQueryService().load_business_day_workbook(
                station_name, business_date
            )
            if workbook is None:
                raise BusinessDayNotFoundError("该业务日没有可用订单数据。")
            saved = ShiftQueryService().for_business_day(
                business_date, station_name, SHIFT_OBJECT_KEY
            )
            shift_report = ShiftReportQueryService().for_business_day(
                business_date, station_name
            )
            supplement_snapshot = ManualSupplementQueryService().snapshot(
                station_name, business_date
            )
            supplements = supplement_snapshot['supplements']
            order_summary = build_dashboard_summary(workbook)
            requirements = build_supplement_requirements(
                workbook,
                order_summary,
                shift_report,
                supplements,
                saved,
                station_name=station_name,
            )
            shift_input = assemble_report_input(
                business_date,
                station_name,
                "preview",
                workbook,
                saved,
                shift_report,
                supplements,
                requirements,
            )
            if report_edits:
                from .report_preview_edits import apply_preview_edits
                shift_input = apply_preview_edits(shift_input, report_edits)
            state = BusinessDayQueryService().state(station_name, business_date)
            shift_input['saved_report_facts'] = shift_input['confirmed_financial'].get('data') or {}
            order_counts = {row['name']: row['orders'] for row in order_summary.oil_breakdown}
            shift_input['system_report_defaults'] = {
                field: order_counts.get(oil, 0) for oil, field in
                (('92#','traffic_92'),('95#','traffic_95'),('0#','traffic_0'))}
            shift_input['system_report_defaults'].update({
                field: (shift_input.get('confirmed_sales_history') or {}).get('cumulative_before_tons_by_oil', {}).get(oil)
                for oil, field in (('92#','cumulative_before_92'),('95#','cumulative_before_95'),('0#','cumulative_before_0'))})
            if draft is not None:
                from .financial_snapshot_model import financial_snapshot_model
                from .report_import_reference import preview_financial_view
                shift_input['confirmed_financial'] = preview_financial_view(FinancialFactService().view(
                    station_name, business_date, draft=draft, include_report_tokens=False,
                    report_scope=report_scope, reset_missing_fields=reset_missing_fields, handover_preview=handover_preview))
                shift_input['financial_snapshot'] = financial_snapshot_model(shift_input['confirmed_financial'])
            result = {
                "financial_view": None if compact else FinancialFactService().view(station_name, business_date),
                "business_date": business_date,
                "station_name": station_name,
                "data_status": "latest",
                "supplement_revisions": supplement_snapshot['supplement_revisions'],
                "report_readiness": None if compact else FinancialFactService().readiness(station_name, business_date),
                "business_day_status": state["status"],
                "mutation_permissions": state["mutation_permissions"],
                "shift_report_mode": state["shift_report_mode"],
                "supplements": supplements,
                "daily_return_review": None if compact else DailyReturnService().view(station_name, business_date),
                "supplement_requirements": requirements,
                "shift_revision": int(saved['revision']) if saved else RevisionService().object_revision(station_name, business_date, SHIFT_OBJECT_KEY),
                "tank_rows": shift_input.get("tank_rows") or [],
                "payment": payment_preview_model(workbook, shift_input),
                "financial_snapshot": shift_input['financial_snapshot'],
                "sales": sales_preview_model(workbook, shift_input),
                "handover": handover_preview_model(workbook, shift_input),
            }
            if not compact:
                result['snapshot_revisions'] = {
                    'source': result['financial_view']['source_revision'],
                    'financial': result['financial_view']['revision'],
                    'shift': result['shift_revision'], 'supplements':result['supplement_revisions'],
                }
            from .financial_fact_repository import FinancialFactRepository
            from .report_origin_document import recover_system_document, report_initial_snapshot
            from .report_import_reference import preview_financial_view
            repository = FinancialFactRepository(connection)
            revisions = repository.financial_history(station_name, business_date)
            system_facts = recover_system_document(shift_input['saved_report_facts'], revisions)
            shift_input['system_report_facts'] = system_facts
            if not compact:
                result['system_report_initial'] = report_initial_snapshot(
                    repository, station_name, business_date, shift_input, supplements, revisions,
                    shift_cash=(saved or {}).get('cash_actual'),
                )
            original_facts = system_facts or shift_input['saved_report_facts']
            if shift_input['confirmed_financial'].get('sales_follow_handover'):
                # Compare two projections of the handover tiers. The sales rows
                # in saved_report_facts already contain the latest merged values.
                original_facts = {**original_facts, 'sales_follow_handover': True}
            original_financial = preview_financial_view(FinancialFactService().view(
                station_name, business_date, draft=original_facts, include_report_tokens=False, historical_snapshot=True))
        from .report_fact_cells import attach_fact_cells
        attach_fact_cells(result, shift_input['confirmed_financial'])
        from .reports import confirmed_report_documents
        from .printable_report_sheets import serialize
        result['printable_sheets'] = { {'sales_daily':'sales','payment_detail':'payment','shift_handover':'handover'}[key]: [serialize(sheet) for sheet in item[3]] for key,item in confirmed_report_documents(workbook, shift_input, main_only=True, models=result).items() }
        from .report_edit_origins import annotate_saved_edit_origins
        annotate_saved_edit_origins(result['printable_sheets'], station_name, business_date, shift_input, revisions=revisions)
        from .handover_review import annotate_handover_review
        annotate_handover_review(result['printable_sheets'].get('handover', []))
        from .report_consistency_review import annotate_report_consistency
        annotate_report_consistency(result['printable_sheets'], station_name, business_date, shift_input, workbook, original_financial=original_financial)
        if compact:
            # A background trial calculation is not a new editor checkpoint.
            # Return all cross-sheet calculations, but no duplicate saved facts,
            # permissions or CAS tokens that could accidentally rebase a draft.
            blocks = {
                'sales': ('summary_block','comparison_block','price_reference_block','financial_block'),
                'payment': ('customer_block','summary_block','split_block','store_block','financial_block'),
                'handover': ('classified_block','tier_block','channel_block','financial_block'),
            }
            return {**{name: {key: result[name][key] for key in (*keys, 'summary_cards') if key in result[name]}
                       for name, keys in blocks.items()},
                    'fact_settlement': result['fact_settlement'], 'printable_sheets': result['printable_sheets']}
        return result
