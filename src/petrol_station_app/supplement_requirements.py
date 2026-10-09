from __future__ import annotations

from typing import Any

from .models import DashboardSummary, OrderWorkbook
from .order_status import effective_fuel_frame
from .station_settings_service import StationSettingsService


def _present(value: Any) -> bool:
    return value not in (None, "")


def _fuel_cash_fuyou_reference(workbook: OrderWorkbook) -> tuple[float, float]:
    """System reference split for 油品销售·现金/富友 (order-source guess).

    银行卡 payments are keyed in as 现金 at the till, so the system can only
    guess 富友 from the order source (双屏机). The clerk confirms against the
    富友 statement; this is just the reference value shown for comparison.
    """
    fuel = effective_fuel_frame(workbook.fuel)
    cash = 0.0
    fuyou = 0.0
    for _, row in fuel.iterrows():
        pay = str(row.get("支付方式", ""))
        if "现金" not in pay:
            continue
        amount = row.get("实付金额")
        try:
            value = float(amount or 0)
        except (TypeError, ValueError):
            value = 0.0
        if "双屏" in str(row.get("订单来源", "")):
            fuyou += value
        else:
            cash += value
    return round(cash, 2), round(fuyou, 2)


def shift_report_cash_sales_amount(shift_report: dict[str, Any] | None) -> float | None:
    """Return the shift report's cash-payment sales total, not till handover cash."""
    cash_rows = [
        row for row in (shift_report or {}).get("finance") or []
        if "现金" in str(row.get("支付类型") or "").strip()
    ]
    if not cash_rows:
        return None

    total = 0.0
    for row in cash_rows:
        if _present(row.get("合计")):
            total += float(row["合计"])
            continue
        component_fields = ["加油实收", "购物金额", "充值实收", "退卡退款"]
        if not any(_present(row.get(field)) for field in component_fields):
            return None
        total += (
            float(row.get("加油实收") or 0)
            + float(row.get("购物金额") or 0)
            + float(row.get("充值实收") or 0)
            - float(row.get("退卡退款") or 0)
        )
    return round(total, 2)


def shift_report_tank_rows(shift_report: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Map reliable comprehensive-report inventory fields to handover tank rows."""
    rows: list[dict[str, Any]] = []
    for raw in (shift_report or {}).get("tanks") or []:
        tank_no = raw.get("罐号")
        oil = str(raw.get("油品") or "").strip()
        opening = raw.get("起始库存")
        incoming = raw.get("本班进油")
        adjustment = raw.get("调整量")
        closing = raw.get("截止库存")
        if not _present(tank_no) or not oil or not (_present(opening) and _present(closing)):
            continue
        numeric_tank = float(tank_no)
        rows.append({
            "tank_no": int(numeric_tank) if numeric_tank.is_integer() else numeric_tank,
            "oil": oil,
            "opening_total_height": None,
            "opening_water_height": None,
            "opening_liters": opening,
            "incoming_liters": incoming if _present(incoming) else 0,
            "transfer_liters": adjustment if _present(adjustment) else 0,
            "closing_total_height": None,
            "closing_liters": closing,
            "source": "综合班报·油罐进销存统计表",
            "measurement_fields_optional": True,
        })
    return rows


def _requirement(
    key: str,
    label: str,
    group: str,
    status: str,
    source_label: str,
    impact: str,
    missing_fields: list[str],
    value_summary: str,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "group": group,
        "status": status,
        "source_label": source_label,
        "impact": impact,
        "missing_fields": missing_fields,
        "blocking": False,
        "value_summary": value_summary,
    }


def build_supplement_requirements(
    workbook: OrderWorkbook,
    summary: DashboardSummary | dict[str, Any],
    shift_report: dict[str, Any] | None,
    supplements: dict[str, dict[str, Any]],
    saved_shift: dict[str, Any] | None,
    station_name: str | None = None,
    station_settings: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Describe only facts that files cannot reliably supply for report generation."""
    summary_value = summary if isinstance(summary, dict) else summary.__dict__
    classified_supplement = supplements.get("classified_sales")
    classified_data = (classified_supplement or {}).get("data") or {}
    classified_rows = classified_data.get("rows") or []
    classified_saved = bool(classified_rows) and classified_data.get("confirmed", True) is not False
    if classified_saved:
        classified_status, classified_source = "saved", "客户人工确认"
        classified_summary = f"已确认 {len(classified_rows)} 个油品价档"
    else:
        classified_status, classified_source = "missing", "订单推导预填待核对"
        classified_summary = "尚未确认；已按订单推导预填价档，请逐行核对修正"

    return_supplement = supplements.get("return_oil")
    return_data = (return_supplement or {}).get("data") or {}
    return_saved = return_supplement is not None or classified_saved
    return_rows = return_data.get("rows") or []
    returned_total = (
        sum(float(row.get("returned") or 0) for row in classified_rows)
        if classified_saved
        else sum(float(row.get("liters") or 0) for row in return_rows)
    )
    saved_cash = (
        return_data.get("cash_actual")
        if _present(return_data.get("cash_actual"))
        else (saved_shift or {}).get("cash_actual")
    )
    cash_saved = _present(saved_cash)
    if cash_saved:
        cash_status, cash_source, cash_summary = "saved", "人工录入", f"{float(saved_cash):,.2f} 元"
    else:
        cash_status, cash_source, cash_summary = "missing", "需人工录入", "实际交班现金尚未录入"

    if return_saved:
        return_status, return_source = "saved", "分类收款明细" if classified_saved else "人工修订"
        return_summary = f"已修订 {returned_total:,.2f} 升"
    elif shift_report is not None:
        return_status, return_source = "auto", "综合班报·系统班结口径"
        return_summary = "按系统班报口径，无额外回罐修订"
    else:
        return_status, return_source, return_summary = "missing", "文件未提供", "回罐情况尚未取得"

    non_oil_supplement = supplements.get("non_oil")
    has_store_source = bool(
        int(summary_value.get("store_orders") or 0)
        or float(summary_value.get("store_amount") or 0)
        or (workbook.store is not None and not workbook.store.empty)
    )
    if non_oil_supplement is not None:
        non_oil_status, non_oil_source = "saved", "人工补充"
        supplement_data = non_oil_supplement.get("data") or {}
        amounts = supplement_data.get("amounts") or {}
        if amounts:
            parts = [f"{name} {float(value or 0):,.2f}" for name, value in amounts.items() if float(value or 0) > 0]
            non_oil_summary = "；".join(parts) + " 元" if parts else f"{float(supplement_data.get('cash_amount') or 0):,.2f} 元"
        else:
            amount = supplement_data.get("cash_amount")
            non_oil_summary = f"{float(amount or 0):,.2f} 元"
    elif has_store_source and float(summary_value.get("store_amount") or 0) != 0:
        non_oil_status, non_oil_source = "auto", "订单明细·便利店记录"
        non_oil_summary = f"{float(summary_value.get('store_amount') or 0):,.2f} 元"
    else:
        non_oil_status, non_oil_source, non_oil_summary = "missing", "文件未提供", "零元记录不能确认无销售；请确认无销售或分项补录"

    price_supplement = supplements.get("price_detail")
    oil_rows = [
        row for row in (shift_report or {}).get("oils") or []
        if float(row.get("volume") or 0) or float(row.get("receivable_amount") or 0)
    ]
    if price_supplement is not None:
        price_status, price_source = "saved", "人工补充"
        price_summary = f"{len(((price_supplement.get('data') or {}).get('rows') or []))} 条明细"
    elif oil_rows:
        price_status, price_source = "auto", "综合班报·油品销售统计表"
        price_summary = f"{len(oil_rows)} 个油品"
    else:
        price_status, price_source, price_summary = "missing", "文件未提供", "单价明细尚未取得"

    settings = station_settings
    if settings is None:
        settings = (
            StationSettingsService().runtime_settings_for_station(station_name)
            if station_name is not None
            else StationSettingsService().get()
        )
    configured_tanks = settings.get("tank_map") or []
    saved_tanks = {
        (str(row.get("tank_no")), str(row.get("oil"))): row
        for row in (saved_shift or {}).get("tank_rows") or []
    }
    complete_tanks = [
        item for item in configured_tanks
        if (saved := saved_tanks.get((str(item.get("tank_no")), str(item.get("oil")))))
        and _present(saved.get("opening_liters")) and _present(saved.get("closing_liters"))
    ]
    if configured_tanks and len(complete_tanks) == len(configured_tanks):
        tank_status, tank_source, tank_summary = "saved", "现场实体罐人工读数", f"{len(complete_tanks)} 个实体罐"
    elif shift_report_tank_rows(shift_report):
        tank_status, tank_source = "missing", "班报仅提供按油品汇总"
        tank_summary = f"实体罐已录入 {len(complete_tanks)}/{len(configured_tanks)}；班报汇总无法自动拆分"
    else:
        tank_status, tank_source = "missing", "现场实体罐未完整录入"
        tank_summary = f"实体罐已录入 {len(complete_tanks)}/{len(configured_tanks)}"

    # 现金/富友：订单里银行卡被按现金录入，系统只能按订单来源猜测，必须由人工
    # 按富友对账单确认后才可出正式报表。该 requirement 无补录时恒为 missing。
    payment_supplement = supplements.get("payment_review")
    if payment_supplement is not None:
        payment_data = payment_supplement.get("data") or {}
        ref_cash, ref_fuyou = _fuel_cash_fuyou_reference(workbook)
        cash_value = payment_data.get("fuel_cash")
        fuyou_value = payment_data.get("fuel_fuyou")
        cash_value = ref_cash if cash_value in (None, "") else float(cash_value)
        fuyou_value = ref_fuyou if fuyou_value in (None, "") else float(fuyou_value)
        payment_status, payment_source = "saved", "人工对账确认"
        payment_summary = f"油品·现金 {cash_value:,.2f} / 富友 {fuyou_value:,.2f} 元"
    else:
        ref_cash, ref_fuyou = _fuel_cash_fuyou_reference(workbook)
        payment_status, payment_source = "missing", "需人工对账"
        payment_summary = f"系统参考值 现金 {ref_cash:,.2f} / 富友 {ref_fuyou:,.2f} 元，未经对账"

    return [
        _requirement(
            "classified_sales", "分类收款明细（油品价档）", "handover", classified_status, classified_source,
            "决定油交接班表最终价档、回罐与渠道销量；金额按升数×单价自动计算",
            [] if classified_saved else ["rows"], classified_summary,
        ),
        _requirement(
            "return_oil", "回罐油", "handover", return_status, return_source,
            "影响净销量和回罐油金额",
            [] if return_status != "missing" else ["rows"], return_summary,
        ),
        _requirement(
            "shift_cash", "交班表现金", "handover", cash_status, cash_source,
            "影响班报现金销售与实际交班现金核对",
            [] if cash_status != "missing" else ["cash_actual"], cash_summary,
        ),
        _requirement(
            "non_oil", "非油品销售：收款分项", "non_oil", non_oil_status, non_oil_source,
            "在支付方式拆分的“非油品销售”行填写并保存后，此项待补录会自动完成",
            [] if non_oil_status != "missing" else ["cash_amount", "payment_method"], non_oil_summary,
        ),
        _requirement(
            "tank_inventory", "油罐库存", "tank", tank_status, tank_source,
            "影响交接班库存与差异",
            [] if tank_status != "missing" else ["opening_liters", "closing_liters"], tank_summary,
        ),
        _requirement(
            "price_detail", "快报单价明细", "price_detail", price_status, price_source,
            "影响销售日报快报明细",
            [] if price_status != "missing" else ["rows"], price_summary,
        ),
        _requirement(
            "payment_review", "现金·富友对账（仅油品销售/会员充值）", "payment_review", payment_status, payment_source,
            "只核对油品销售与会员充值里的现金、富友金额（银行卡按现金录入，需按富友对账单确认）；与非油品销售的富友收款无关",
            [] if payment_status != "missing" else ["fuel_cash", "fuel_fuyou"], payment_summary,
        ),
    ]


def missing_supplement_requirements(requirements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in requirements if item.get("status") == "missing"]
