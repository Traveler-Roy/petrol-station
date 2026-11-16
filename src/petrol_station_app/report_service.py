"""Report application service: shared inputs and preview model composition.

HTTP handlers use this public boundary; legacy report helpers remain internal
to the report domain until the next measured extraction. No HTTP dependencies.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from typing import Any

from .analytics import build_dashboard_summary
from .business_day_query_service import BusinessDayQueryService
from .order_record_query_service import OrderRecordQueryService
from .shift import default_shift_input
from .station_settings_service import StationSettingsService
from .supplement_requirements import shift_report_cash_sales_amount
from .report_models import build_handover_model, build_payment_model, build_sales_model
from .report_calculations import number, payment_columns_from_orders, report_date
from .financial_fact_service import FinancialFactService
from .financial_snapshot_model import financial_snapshot_model
from .confirmed_report_history import confirmed_sales_history


def order_payment_reference(workbook: Any) -> dict:
    return payment_columns_from_orders(workbook)


def report_business_date(workbook: Any, station_name: str | None = None) -> str:
    """Resolve an order workbook's business date with that station's boundary.

    The optional fallback keeps old in-process callers compatible.  Request
    workflows must pass their resolved station so another tab's active-station
    preference cannot affect its archive date.
    """
    settings = (
        StationSettingsService().legacy_compatible_settings_for_station(station_name)
        if station_name
        else StationSettingsService().get()
    )
    return report_date(workbook, settings["business_day_boundary"]).date().isoformat()


def sales_history(
    business_date: str,
    station_name: str,
    station_settings: dict[str, Any] | None = None,
) -> dict:
    """Build report-only comparison fields from earlier locally archived order days.

    前日销量只取紧邻前一自然业务日；该日未导入时不冒充前日（返回空 previous_by_oil）。
    累计吨数仍统计全部更早历史 + 当日，口径自本地最早业务日起算。
    """
    station = station_name
    settings = (
        station_settings
        if station_settings is not None
        else StationSettingsService().runtime_settings_for_station(station)
    )
    density = settings["density"]
    prev_date = (datetime.strptime(business_date, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    earlier_days = sorted(
        str(item["business_date"])
        for item in BusinessDayQueryService().analytics_days(station, cutoff=business_date)
        if str(item["business_date"]) < business_date
    )
    if not earlier_days:
        return {
            "history_available": False,
            "history_incomplete": False,
            "previous_by_oil": {},
            "previous_cumulative_tons_by_oil": {},
            "source": "本地首个订单业务日",
        }

    cumulative_tons: dict[str, float] = {}
    previous_by_oil: dict[str, float] = {}
    unavailable_days: list[str] = []
    for day in earlier_days:
        workbook = OrderRecordQueryService().load_business_day_workbook(station, day)
        if workbook is None:
            unavailable_days.append(day)
            continue
        summary = build_dashboard_summary(workbook)
        day_by_oil = {str(item["name"]): float(item["volume"]) for item in summary.oil_breakdown}
        if day == prev_date:
            previous_by_oil = day_by_oil
        for oil, volume in day_by_oil.items():
            cumulative_tons[oil] = round(cumulative_tons.get(oil, 0.0) + volume * density.get(oil, 0.75) / 1000, 4)

    return {
        "history_available": True,
        "history_incomplete": bool(unavailable_days),
        "unavailable_days": unavailable_days,
        "previous_by_oil": previous_by_oil,
        "previous_cumulative_tons_by_oil": cumulative_tons,
        "source": (
            "本地订单历史不完整，累计吨数待补齐历史"
            if unavailable_days
            else "本地订单业务日（累计自本地最早业务日起算）"
        ),
    }


def assemble_report_input(
    business_date: str,
    station: str,
    mode: str,
    workbook: Any,
    saved_shift: dict[str, Any] | None,
    shift_report: dict[str, Any] | None,
    supplements: dict[str, dict[str, Any]],
    requirements: list[dict[str, Any]],
    extra_shift_input: dict[str, Any] | None = None,
    station_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the shared report input used by preview models and xlsx exports."""
    settings = (
        station_settings
        if station_settings is not None
        else StationSettingsService().runtime_settings_for_station(station)
    )
    shift_input = default_shift_input(settings)
    shift_input['system_gun_rows'] = deepcopy(shift_input.get('gun_rows') or [])
    shift_input['system_tank_rows'] = deepcopy(shift_input.get('tank_rows') or [])
    shift_input["station_name"] = station
    if saved_shift:
        shift_input.update(saved_shift)
    if mode != "formal" or not saved_shift:
        shift_input.update(extra_shift_input or {})
    classified_data = (supplements.get("classified_sales") or {}).get("data") or {}
    # Legacy persisted records omitted confirmed; explicit drafts never become report facts.
    classified_confirmed = classified_data.get("confirmed", classified_data.get("status", "confirmed") == "confirmed") is True
    shift_input["classified_sales_supplement"] = classified_data if classified_confirmed else {}
    classified_rows = shift_input["classified_sales_supplement"].get("rows") or []
    return_oil_record = supplements.get("return_oil") or {}
    shift_input["return_oil_supplement"] = dict(return_oil_record.get("data") or {})
    if classified_rows:
        classified_returns: dict[str, float] = {}
        for row in classified_rows:
            oil = str(row.get("oil") or "").strip()
            classified_returns[oil] = round(classified_returns.get(oil, 0.0) + number(row.get("returned")), 2)
        shift_input["return_oil_supplement"]["rows"] = [
            {"oil": oil, "liters": liters} for oil, liters in classified_returns.items()
        ]
    if shift_report:
        shift_input["shift_report"] = shift_report
        # Resolve confirmed classified returns before constructing gun and sales models.
        returned_by_oil = {
            str(item.get("oil") or "").strip(): item.get("liters")
            for item in (shift_input["return_oil_supplement"].get("rows") or [])
            if str(item.get("oil") or "").strip() and item.get("liters") not in (None, "")
        }
        returned_by_gun = {
            int(row["gun_no"]): row.get("returned_liters")
            for row in (saved_shift or {}).get("gun_rows", [])
            if row.get("gun_no") is not None and row.get("returned_liters") not in (None, "")
        }
        imported_guns = {
            int(row["gun_no"]): {
                "gun_no": int(row["gun_no"]),
                "oil": row.get("oil"),
                "start_meter": row.get("start_volume"),
                "end_meter": row.get("end_volume"),
                "returned_liters": None,
            }
            for row in shift_report.get("guns", [])
            if row.get("gun_no") is not None
        }
        shift_input['system_gun_rows'] = list(imported_guns.values())
        saved_guns = {
            int(row["gun_no"]): row
            for row in (saved_shift or {}).get("gun_rows", [])
            if row.get("gun_no") is not None
        }
        shift_input["saved_gun_rows"] = list(saved_guns.values())
        shift_input["gun_rows"] = [
            {**row, **saved_guns.get(gun_no, {})}
            for gun_no, row in sorted(imported_guns.items())
        ]
        oil_written: set[str] = set()
        for row in shift_input.get("gun_rows", []):
            gun_no = row.get("gun_no")
            oil = str(row.get("oil") or "").strip()
            if oil in returned_by_oil:
                # 按油品补录映射到该油品第一把枪，其余枪清空避免重复计入
                row["returned_liters"] = None if oil in oil_written else returned_by_oil[oil]
                oil_written.add(oil)
            elif gun_no is not None and int(gun_no) in returned_by_gun:
                row["returned_liters"] = returned_by_gun[int(gun_no)]
        # 综合班报“罐号”是按油品汇总的系统槽位，不是现场实体罐号。
        # 已保存的实体罐列表（包括主动清空）优先，未录入时才使用站点配置。
        configured_tanks = default_shift_input(settings)["tank_rows"]
        shift_input['system_tank_rows'] = deepcopy(configured_tanks)
        saved_tanks = list((saved_shift or {}).get("tank_rows") or [])
        shift_input["tank_rows"] = saved_tanks if saved_shift is not None else configured_tanks
        shift_input["shift_report_tank_reference"] = list(shift_report.get("tanks") or [])
    from .fixed_tank_report import fixed_tank_rows
    shift_input['system_tank_rows'] = fixed_tank_rows(shift_input['system_tank_rows'])
    shift_input['tank_rows'] = fixed_tank_rows(shift_input['tank_rows'])
    # Keep saved readings by exact tank/oil identity; only unsaved days inherit.
    if saved_shift is None:
        from .tank_opening_reference import opening_reference
        shift_input['system_tank_rows'] = opening_reference(shift_input['system_tank_rows'], station, business_date, inherit_structure=False)
        shift_input['tank_rows'] = opening_reference(shift_input['tank_rows'], station, business_date, inherit_structure=False)
    # 前日销量/增减/累计：预览和正式报表都注入本地历史（累计自本地最早业务日起算）
    shift_input["sales_history"] = sales_history(business_date, station, settings)
    shift_input["business_day_boundary"] = settings["business_day_boundary"]
    shift_input["non_oil_supplement"] = (supplements.get("non_oil") or {}).get("data") or {}
    shift_input["payment_review_supplement"] = (supplements.get("payment_review") or {}).get("data") or {}
    shift_input["system_shift_report_basis"] = bool(shift_report and not return_oil_record and not classified_rows)
    # 今日工作中的人员字段进入交接班表签字区；完整交接班保存值仍具有更高优先级。
    return_oil_data = shift_input["return_oil_supplement"]
    if not shift_input.get("handover_leader") and return_oil_data.get("handover_person"):
        shift_input["handover_leader"] = str(return_oil_data["handover_person"]).strip()
    if not shift_input.get("bookkeeper") and return_oil_record.get("recorded_by"):
        shift_input["bookkeeper"] = str(return_oil_record["recorded_by"]).strip()
    # Report-only names override workflow actors and inferred defaults.  A
    # deliberately empty name is meaningful: leave the printable slot blank.
    signature_data = (supplements.get("report_signatures") or {}).get("data") or {}
    shift_input['system_signatures'] = {field: str(shift_input.get(field) or '') for field in
        ("handover_leader", "takeover_leader", "cashier", "bookkeeper")}
    for field in ("handover_leader", "takeover_leader", "cashier", "bookkeeper"):
        if field in signature_data:
            shift_input[field] = signature_data[field]
    # 交班表现金只能来自人工补录或已保存交接班，不能用班报现金销售合计代替。
    if shift_input.get("cash_actual") in (None, "") and saved_shift and saved_shift.get("cash_actual") is not None:
        shift_input["cash_actual"] = saved_shift["cash_actual"]
    shift_input["shift_report_cash_sales_amount"] = shift_report_cash_sales_amount(shift_report)
    price_detail_data = (supplements.get("price_detail") or {}).get("data") or {}
    shift_input["price_detail_rows"] = price_detail_data.get("rows") or []
    shift_input["price_detail_basis_signature"] = price_detail_data.get("basis_signature")
    # 分类明细的前日/累计字段和人工明细的依据签名都依赖同一历史价档事实。
    # 装配必须始终加载：缺历史会让前日/累计失真，也会让未变化的依据被误判为需复核。
    shift_input["price_tier_history"] = BusinessDayQueryService().fuel_price_tier_history(station)
    shift_input["supplement_requirements"] = requirements
    shift_input["business_date"] = business_date
    shift_input["report_mode"] = mode
    shift_input['confirmed_financial'] = FinancialFactService().view(station, business_date, include_report_tokens=False)
    if mode != 'formal':
        from .report_import_reference import preview_financial_view
        shift_input['confirmed_financial'] = preview_financial_view(shift_input['confirmed_financial'])
    shift_input['financial_density'] = StationSettingsService().configuration_snapshot_for_station(station, business_date + ' 12:00:00')['settings'].get('density', {})
    shift_input['confirmed_sales_history'] = confirmed_sales_history(station, business_date)
    shift_input['financial_snapshot'] = financial_snapshot_model(shift_input['confirmed_financial'])
    from .reference_import_service import ReferenceImportService
    from .file_utils import contained_path
    from .paths import application_root
    reference = ReferenceImportService().for_business_day(business_date, station).get("shift_handover")
    if reference:
        shift_input["handover_reference_path"] = str(contained_path(application_root(), reference["stored_path"]))
    return shift_input


def payment_preview_model(workbook: Any, shift_input: dict[str, Any]) -> dict[str, Any]:
    return build_payment_model(workbook, shift_input)


def sales_preview_model(workbook: Any, shift_input: dict[str, Any]) -> dict[str, Any]:
    return build_sales_model(workbook, shift_input)


def handover_preview_model(workbook: Any, shift_input: dict[str, Any]) -> dict[str, Any]:
    return build_handover_model(workbook, shift_input)
