"""Report view models: pure data for both xlsx writers and the preview workbench.

Cells carry a stable key, provenance, editability and formatting metadata so the
browser and exported workbooks can share one calculation basis.
"""
from __future__ import annotations

from typing import Any

from .confirmed_report_models import confirmed_payment, confirmed_sales, confirmed_handover
from .financial_rules import LEGACY_FINANCIAL_RULE_VERSION

from .analytics import build_dashboard_summary, normalize_oil_name
from .models import OrderWorkbook
from .shift import calculate_tank_rows
from .supplement_requirements import shift_report_cash_sales_amount
from .report_calculations import (
    auto_price_tier_rows, classified_balance_warnings, classified_customer_rows,
    classified_report_data, classified_channel_totals, handover_gun_totals,
    classified_payment_rows, classified_price_detail_rows, number,
    payment_columns_from_orders, payment_columns_with_review,
    pending_supplement_rows, price_detail_freshness, price_detail_totals, recharge_totals,
    report_business_notes, resolved_returns, return_oil_and_cash_values,
    sales_by_oil, sales_history_values, shift_price_detail_rows,
    shift_report_data, shift_volume_comparison, store_item_rows,
)

PAYMENT_CHANNELS = ["现金", "本站会员卡消费", "富友收款", "易宝收款", "电汇", "滴滴", "团油", "抖音", "交行", "北国", "充值返利", "充值退款", "其他"]
PAYMENT_CHANNEL_HEADERS = ["类别", "现金", "会员卡", "富友", "易宝", "电汇", "滴滴", "团油", "抖音", "交行", "北国", "充值返利", "充值退款", "其他"]
CUSTOMER_PAYMENT_HEADERS = ["类别", "销售数量", "应收金额", "现金", "本站会员卡消费", "富友收款", "易宝收款", "充值返利", "电汇", "充值卡退款（扣值）", "北国", "滴滴", "团油", "抖音", "交行", "实收金额", "差额(优惠金额）", "回罐油", "交班表现金", "备注"]
# (source block, source column). The first sheet and the preview both use this
# map, so customer-facing columns and editable source cells cannot drift apart.
CUSTOMER_PAYMENT_BINDINGS = [
    ("summary", 0), ("summary", 2), ("summary", 4),
    ("split", 1), ("split", 2), ("split", 3), ("split", 4),
    ("split", 11), ("split", 5), ("split", 12), ("split", 10),
    ("split", 6), ("split", 7), ("split", 8), ("split", 9),
    ("summary", 5), ("summary", 6), ("summary", 7),
    ("summary", 9), ("summary", 10),
]
SUMMARY_HEADERS = ["类别", "订单销量/L", "泵码净销量/L", "差异/L", "应收金额", "实收金额", "差额", "回罐油金额", "班报现金销售合计", "交班表现金", "状态"]
STORE_HEADERS = ["订单号", "商品名称", "数量", "单价/积分", "支付方式", "订单状态", "实付金额", "口径说明"]

EDITABLE_CHANNEL_TARGET = {
    ("油品销售", "现金"): ("payment_review", "fuel_cash"),
    ("油品销售", "富友收款"): ("payment_review", "fuel_fuyou"),
    ("会员充值", "现金"): ("payment_review", "recharge_cash"),
    ("会员充值", "富友收款"): ("payment_review", "recharge_fuyou"),
    ("会员充值", "充值退款"): ("payment_review", "recharge_refund"),
    ("非油品销售", "现金"): ("non_oil", "amounts.现金"),
    ("非油品销售", "富友收款"): ("non_oil", "amounts.富友"),
    ("非油品销售", "易宝收款"): ("non_oil", "amounts.易宝"),
    ("非油品销售", "本站会员卡消费"): ("non_oil", "amounts.会员卡"),
    ("非油品销售", "电汇"): ("non_oil", "amounts.电汇"),
}


def _cell(value: Any, *, key: str | None = None, editable: bool = False, pending: bool = False,
          source: str = "", format: str = "text", dirty: bool = False, fill: str | None = None,
          allow_negative: bool = False, system_value: Any = None) -> dict[str, Any]:
    return {
        "key": key, "value": value, "editable": editable, "pending": pending,
        "source": source, "format": format, "dirty": dirty, "fill": fill,
        "allow_negative": allow_negative,
        # 系统初始值：仅由订单+班报算出的原始结果；人工值与它不同即视为修改，用于留痕
        "system_value": system_value,
        "missing": format != "text" and (value in (None, "", "待录入", "待导入历史", "未补录", "无班报", "—")),
        "status": "missing" if format != "text" and value in (None, "", "待录入", "待导入历史", "未补录", "无班报", "—") else "confirmed" if dirty else "reference",
    }


def _block(title: str, headers: list[str], rows: list[list[dict[str, Any]]], total_row=None) -> dict[str, Any]:
    return {"title": title, "headers": headers, "rows": rows, **({"total_row": total_row} if total_row else {})}


def build_payment_model(order_workbook: OrderWorkbook, shift_input: dict[str, Any]) -> dict[str, Any]:
    """Build the payment-detail model from the same helpers as the xlsx writer."""
    recharge = recharge_totals(order_workbook)
    summary = build_dashboard_summary(order_workbook)
    system_columns = payment_columns_from_orders(order_workbook, shift_input.get("payment_mapping"))
    payment_columns, payment_review_meta = payment_columns_with_review(
        order_workbook, shift_input.get("payment_mapping"), shift_input.get("payment_review_supplement"),
    )
    non_oil_supplement = shift_input.get("non_oil_supplement") or {}
    has_non_oil_supplement = bool(non_oil_supplement)
    channel_amounts = non_oil_supplement.get("amounts") or {}
    if has_non_oil_supplement and channel_amounts:
        non_oil_amount = round(sum(number(value) for value in channel_amounts.values()), 2)
    elif has_non_oil_supplement:
        non_oil_amount = number(non_oil_supplement.get("cash_amount"))
    else:
        non_oil_amount = summary.store_amount
    if has_non_oil_supplement:
        # Manual amounts are a full-day replacement, never an addition to order facts.
        payment_columns["非油品销售"] = {channel: 0.0 for channel in PAYMENT_CHANNELS}
        channel_map = {
            "现金": "现金", "富友": "富友收款", "易宝": "易宝收款", "会员卡": "本站会员卡消费",
            "会员": "本站会员卡消费", "储值": "本站会员卡消费", "电汇": "电汇", "对公": "电汇",
        }
        applied_channels = False
        for channel, raw in channel_amounts.items():
            column = channel_map.get(str(channel).strip())
            value = number(raw)
            if column and value > 0:
                payment_columns["非油品销售"][column] = round(payment_columns["非油品销售"][column] + value, 2)
                applied_channels = True
        if not applied_channels:
            payment_method = str(non_oil_supplement.get("payment_method") or "现金")
            if "会员" in payment_method or "储值" in payment_method:
                payment_columns["非油品销售"]["本站会员卡消费"] = non_oil_amount
            elif "富友" in payment_method:
                payment_columns["非油品销售"]["富友收款"] = non_oil_amount
            elif "易宝" in payment_method or "微信" in payment_method or "支付宝" in payment_method:
                payment_columns["非油品销售"]["易宝收款"] = non_oil_amount
            elif "电汇" in payment_method or "对公" in payment_method:
                payment_columns["非油品销售"]["电汇"] = non_oil_amount
            else:
                payment_columns["非油品销售"]["现金"] = non_oil_amount
    store_items = store_item_rows(order_workbook)
    store_quantity = round(sum(item["quantity"] for item in store_items), 2)
    store_status = (
        ("人工分项补录" if channel_amounts else "人工/POS补录") if has_non_oil_supplement
        else "零元记录不代表无销售；需确认无销售或分项补录" if store_items and summary.store_amount == 0 else "订单明细已统计"
    )
    return_oil_amount, shift_cash_actual = return_oil_and_cash_values(order_workbook, shift_input, summary)
    def split_total(label: str) -> float:
        """退款按正数展示，但在实收合计中作为扣值。"""
        values = payment_columns[label]
        return round(sum(value for channel, value in values.items() if channel != "充值退款") - values["充值退款"], 2)

    fuel_split_total = split_total("油品销售")
    recharge_split_total = split_total("会员充值")
    fuel_amount_delta = round(summary.fuel_receivable_amount - fuel_split_total, 2)
    shift_report = shift_report_data(shift_input)
    cash_sales_amount = shift_input.get("shift_report_cash_sales_amount")
    if cash_sales_amount in (None, ""):
        cash_sales_amount = shift_report_cash_sales_amount(shift_report)
    cash_sales_value: Any = "无班报" if cash_sales_amount is None else cash_sales_amount
    requirements_supplied = "supplement_requirements" in shift_input
    missing_keys = {str(item.get("key")) for item in shift_input.get("supplement_requirements") or [] if item.get("status") == "missing"}
    handover_missing = bool({"return_oil", "shift_cash"} & missing_keys) if requirements_supplied else (
        return_oil_amount == "待录入" or shift_cash_actual == "待录入"
    )
    handover_status = "需补录交接班" if handover_missing else "交班数据已人工录入"
    total_status = "存在待补录数据" if (missing_keys or (not requirements_supplied and handover_missing)) else "数据已完整"
    meter_volume = round(number(((shift_report or {}).get("gun_total") or {}).get("volume")), 2)
    returns_by_oil, returns_confirmed, _ = resolved_returns(shift_input)
    returned_liters = round(sum(returns_by_oil.values()), 2)
    has_meter = bool(shift_report) and meter_volume > 0
    order_volume = round(number(summary.total_volume_liters), 2)
    meter_net_volume = round(meter_volume - returned_liters, 2) if has_meter and returns_confirmed else None
    meter_cell: Any = meter_net_volume if meter_net_volume is not None else "待补录回罐" if has_meter else "无班报"
    volume_delta: Any = round(meter_net_volume - order_volume, 2) if meter_net_volume is not None else "—"
    fuel_status = handover_status
    if payment_review_meta["reviewed"]:
        fuel_status = (f"{handover_status}；现金·富友经对账与系统参考值一致" if payment_review_meta["confirmed_without_changes"] else f"{handover_status}；现金·富友按人工对账值")
    elif "payment_review" in missing_keys:
        fuel_status = f"{handover_status}；现金·富友未对账，按系统参考值"
    if abs(fuel_amount_delta) > 0.004:
        fuel_status = f"{fuel_status}；差额为订单实付合计与分项渠道合计差异，需核对"

    def summary_row(label, volume, receivable, paid, status, return_oil="", cash_sales="", cash_actual="", meter="", delta="", cash_editable=False):
        return [
            _cell(label), _cell(volume if volume else 0, format="volume", source="订单明细"),
            _cell(meter, format="volume", source="综合班报·泵码毛走字-回罐量"), _cell(delta, format="volume", source="泵码净销量-订单销量"),
            _cell(receivable, format="money", source="订单实付合计"), _cell(paid, format="money", source="分项渠道合计"),
            _cell(round((receivable or paid) - paid, 2), format="money", source="应收-实收", allow_negative=True),
            _cell(return_oil, format="money", fill="input", source="回罐油补录"), _cell(cash_sales, format="money", source="综合班报·财务入账表"),
            _cell(cash_actual, format="money", fill="input", editable=cash_editable, pending=cash_editable and cash_actual == "待录入",
                  key="shift_cash" if cash_editable else None, source="交班与回罐补录·人工", dirty=cash_editable and cash_actual not in ("待录入", "")),
            _cell(status),
        ]

    summary_rows = [
        summary_row("油品销售", order_volume, summary.fuel_receivable_amount, fuel_split_total, fuel_status, return_oil_amount, cash_sales_value, shift_cash_actual, meter_cell, volume_delta, True),
        summary_row("会员充值", 0, summary.recharge_amount, recharge_split_total, "到账口径=充值本金+返利−退款；返利非客户现金收入"),
        summary_row("非油品销售", store_quantity, non_oil_amount, non_oil_amount, store_status),
    ]
    total_row = [
        _cell("合计"), _cell(order_volume, format="volume"), _cell(meter_cell, format="volume"), _cell(volume_delta, format="volume"),
        _cell(round(sum(number(r[4]["value"]) for r in summary_rows), 2), format="money"),
        _cell(round(sum(number(r[5]["value"]) for r in summary_rows), 2), format="money"),
        _cell(round(sum(number(r[6]["value"]) for r in summary_rows), 2), format="money", allow_negative=True),
        _cell(return_oil_amount, format="money", fill="input"), _cell(cash_sales_value, format="money"),
        _cell(shift_cash_actual, format="money", fill="input"), _cell(total_status),
    ]
    for c in total_row:
        c["fill"] = "total" if c["fill"] is None else c["fill"]

    review_data = shift_input.get("payment_review_supplement") or {}
    split_rows = []
    for label in ["油品销售", "会员充值", "非油品销售"]:
        row = [_cell(label)]
        for channel in PAYMENT_CHANNELS:
            target = EDITABLE_CHANNEL_TARGET.get((label, channel))
            dirty = False
            system_value = None
            if target:
                system_value = system_columns[label][channel]
                if target[0] == "payment_review":
                    dirty = review_data.get(target[1]) not in (None, "") and not review_data.get("confirmed_without_changes")
                    if review_data.get("confirmed_without_changes"):
                        # “无需修改”确认的就是系统口径：现金=现金+富友合并、富友=0，不算人工修改
                        system_value = round(system_columns[label]["现金"] + system_columns[label]["富友收款"], 2) if channel == "现金" else 0.0
                elif target[0] == "non_oil":
                    dirty = has_non_oil_supplement
            row.append(_cell(payment_columns[label][channel], key=f"split.{label}.{channel}" if target else None,
                             format="money", editable=bool(target), dirty=dirty,
                             source=(f"{target[0]}·{target[1]}" if target else "订单明细·自动统计"),
                             system_value=system_value))
        split_rows.append(row)

    # 合计行：每个支付渠道列求和（与客户手工班结收款明细一致）
    split_total = [_cell("合计")]
    for col_index in range(1, len(PAYMENT_CHANNEL_HEADERS)):
        split_total.append(_cell(
            round(sum(number(row[col_index]["value"]) for row in split_rows), 2),
            format="money", source="各渠道合计",
        ))
    for cell in split_total:
        cell["fill"] = "total"

    def customer_row(summary_source, split_source):
        return [summary_source[col] if source == "summary" else split_source[col]
                for source, col in CUSTOMER_PAYMENT_BINDINGS]

    customer_rows = [customer_row(summary_row, split_row)
                     for summary_row, split_row in zip(summary_rows, split_rows)]
    customer_total = customer_row(total_row, split_total)

    store_rows = []
    for item in store_items:
        store_rows.append([_cell(item["order_no"]), _cell(item["name"]), _cell(item["quantity"], format="count"),
                           _cell(item["unit_price"], fill="input"), _cell(item["payment"]), _cell(item["status"]),
                           _cell(item["paid"], format="money"), _cell("有商品记录；金额按实付金额统计，积分折现金待业务确认", fill="input")])
    if not store_rows:
        store_rows.append([_cell("无便利店记录"), _cell(""), _cell(0, format="count"), _cell("", fill="input"), _cell(""), _cell(""), _cell(0, format="money"), _cell("当前订单明细未提供非油品记录", fill="input")])
    pending_rows = [[_cell(str(col)) for col in row] for row in pending_supplement_rows(shift_input)]
    customer_block = _block("客户原表对照", CUSTOMER_PAYMENT_HEADERS, customer_rows, customer_total)
    customer_block["bindings"] = CUSTOMER_PAYMENT_BINDINGS
    model = {
        "summary_cards": [
            {"label": "油品销售", "value": fuel_split_total, "format": "money"},
            {"label": "实收合计", "value": round(fuel_split_total + recharge_split_total + non_oil_amount, 2), "format": "money"},
            {"label": "会员充值", "value": recharge_split_total, "format": "money"},
            {"label": "剔除订单", "value": summary.excluded_fuel_orders, "format": "count"},
        ],
        "summary_block": _block("订单收款汇总", SUMMARY_HEADERS, summary_rows, total_row),
        "split_block": _block("支付方式拆分", PAYMENT_CHANNEL_HEADERS, split_rows, split_total),
        "customer_block": customer_block,
        "store_block": _block("非油品/便利店明细", STORE_HEADERS, store_rows),
        "pending_block": _block("待补录数据", ["项目", "来源", "影响"], pending_rows),
        "notes": report_business_notes(shift_input),
        "meta": {"recharge_principal": recharge["principal"], "recharge_rebate": recharge["rebate"], "recharge_credited": recharge["credited"], "payment_reviewed": payment_review_meta["reviewed"], "confirmed_without_changes": payment_review_meta["confirmed_without_changes"],
                 "fuel_amount_delta": fuel_amount_delta, "handover_status": handover_status, "total_status": total_status},
    }
    if "confirmed_financial" in shift_input:
        return confirmed_payment(model, shift_input["confirmed_financial"])
    model["meta"]["reference_only"] = True
    model["meta"]["financial_rule_version"] = LEGACY_FINANCIAL_RULE_VERSION
    return model


def build_sales_model(order_workbook: OrderWorkbook, shift_input: dict[str, Any]) -> dict[str, Any]:
    """Build the sales daily summary, caliber comparison and editable price-detail model."""
    freshness = price_detail_freshness(order_workbook, shift_input)
    summary = build_dashboard_summary(order_workbook)
    density = shift_input.get("density") or {"92#": 0.75, "95#": 0.75, "0#": 0.835}
    # 销售日报主表固定使用订单口径，不能因交接班是否提交而在不同业务日自动切换含义。
    # 泵码毛走字、回罐和净销量只作为独立对账口径展示。
    oil_breakdown = summary.oil_breakdown
    shift_report = shift_report_data(shift_input)
    total_volume = summary.total_volume_liters
    order_counts = {item["name"]: int(item.get("orders", 0)) for item in summary.oil_breakdown}
    source = "订单销量（销售主口径）"
    summary_rows: list[list[dict[str, Any]]] = []
    histories: list[tuple[Any, Any, Any]] = []
    for item in oil_breakdown:
        oil = item["name"]
        volume = number(item.get("volume"))
        tons = round(volume * density.get(oil, 0.75) / 1000, 4)
        previous, change, cumulative = sales_history_values(shift_input, oil, volume, tons)
        histories.append((previous, change, cumulative))
        summary_rows.append([_cell(oil), _cell(volume, format="volume", source=source), _cell(tons, format="tons", source=f"销量×密度 {density.get(oil, 0.75)}"),
                             _cell(previous, format="volume", source="本地上一业务日"), _cell(change, format="volume", source="今日-前日", allow_negative=True),
                             _cell(order_counts.get(oil, int(item.get("orders", 0))), format="count", source="订单明细"),
                             _cell(cumulative, format="tons", source="本地历史累计"), _cell(source)])
    history_complete = histories and all(value != "待导入历史" for triple in histories for value in triple)
    total_row = [_cell("合计"), _cell(total_volume, format="volume"),
                 _cell(round(sum(number(item.get("volume")) * density.get(item["name"], 0.75) / 1000 for item in oil_breakdown), 4), format="tons"),
                 _cell(round(sum(number(v[0]) for v in histories), 2) if history_complete else "待导入历史", format="volume"),
                 _cell(round(sum(number(v[1]) for v in histories), 2) if history_complete else "待导入历史", format="volume", allow_negative=True),
                 _cell(summary.total_fuel_orders, format="count"), _cell(round(sum(number(v[2]) for v in histories), 4) if history_complete else "待导入历史", format="tons"), _cell(source)]
    for cell in total_row: cell["fill"] = "total"

    comparison_rows = []
    comparison_values = []
    if shift_report:
        comparison_values = shift_volume_comparison(shift_input, shift_report, summary)
        for values in comparison_values:
            comparison_rows.append([_cell(value, format="text" if index in (0, 7) else "volume", allow_negative=index in (5, 6)) for index, value in enumerate(values)])
    else:
        comparison_rows.append([_cell("未导入综合班报"), *[_cell("—", format="volume") for _ in range(6)], _cell("仅有订单口径")])

    volume_caliber = {
        "primary_label": "订单销量",
        "primary_value": total_volume,
        "meter_available": bool(comparison_values),
        "meter_gross": None,
        "returned": None,
        "meter_net": None,
        "net_delta": None,
        "status": "无班报",
        "note": "销售日报主表固定使用订单销量；未导入综合班报，暂不能核对泵码口径。",
    }
    if comparison_values:
        total_comparison = comparison_values[-1]
        returned_resolved = total_comparison[2] != "未补录"
        net_delta = number(total_comparison[6]) if returned_resolved else None
        volume_caliber.update({
            "meter_gross": number(total_comparison[1]),
            "returned": number(total_comparison[2]) if returned_resolved else None,
            "meter_net": number(total_comparison[3]) if returned_resolved else None,
            "net_delta": net_delta,
            "status": "需核对" if net_delta is not None and abs(net_delta) > 0.004 else "口径一致" if net_delta is not None else "待补录回罐",
            "note": "差异仅用于核对，不改写订单销量、销售额、单价档和历史趋势。",
        })

    manual_rows = shift_price_detail_rows(shift_input, density)
    classified_rows = classified_price_detail_rows(order_workbook, shift_input, density) if classified_price_detail_rows else []
    reference_price_rows = classified_rows or auto_price_tier_rows(order_workbook, shift_input, density)
    price_rows = manual_rows
    reference_price_detail_rows = []
    for item in reference_price_rows:
        reference_price_detail_rows.append([_cell("" if field == "cumulative_tons" else item.get(field), format=fmt, source="订单／分类参考", system_value=item.get(field))
                                            for field,fmt in (("oil","text"),("unit_price","price"),("today_volume","volume"),("tons","tons"),("previous_volume","volume"),("change","volume"),("traffic_count","count"),("cumulative_tons","tons"))])
    reference_traffic = {}
    for item in reference_price_rows:
        oil = str(item.get('oil', ''))
        count = int(item.get('traffic_count') or 0)
        reference_traffic[oil] = max(reference_traffic.get(oil, 0), count) if classified_rows else reference_traffic.get(oil, 0) + count
    reference_totals = price_detail_totals(reference_price_rows, reference_traffic) if reference_price_rows else None
    reference_shown = set()
    for row in reference_price_detail_rows:
        oil = row[0]['value']
        row[6]['value'] = reference_traffic.get(oil, 0) if oil not in reference_shown else ''
        row[6]['missing'] = False
        reference_shown.add(oil)
    reference_total_row = [_cell('合计'), _cell('')] + [
        _cell(reference_totals.get(field), format=fmt, source='参考合计')
        for field,fmt in (('today_volume','volume'),('tons','tons'),('previous_volume','volume'),('change','volume'),('traffic_count','count'),('cumulative_tons','tons'))
    ] if reference_totals else None
    classified_source = False
    price_detail_rows = []
    dirty = bool(manual_rows)
    traffic_by_oil: dict[str, int] = {}
    for item in price_rows:
        oil = str(item.get("oil", ""))
        count = int(item.get("traffic_count") or 0)
        # 自动价档按档位计数求和；人工/分类明细通常每行已带油品总数，只取最大值。
        if dirty or classified_source:
            traffic_by_oil[oil] = max(traffic_by_oil.get(oil, 0), count)
        else:
            traffic_by_oil[oil] = traffic_by_oil.get(oil, 0) + count
    traffic_shown: set[str] = set()
    price_totals = price_detail_totals(price_rows, traffic_by_oil) if price_rows else None
    for index, item in enumerate(price_rows):
        prefix = f"price.{index}"
        row_source = "人工快报明细" if dirty else "分类收款明细联动" if classified_source else "订单单价档"
        oil = str(item.get("oil", ""))
        traffic_display: Any = traffic_by_oil.get(oil, 0) if oil not in traffic_shown else ""
        traffic_shown.add(oil)
        price_detail_rows.append([
            _cell(item.get("oil", ""), key=f"{prefix}.oil", editable=True, source=row_source, dirty=dirty),
            _cell(item.get("unit_price", ""), key=f"{prefix}.unit_price", editable=True, format="price", source=row_source, dirty=dirty),
            _cell(item.get("today_volume", 0), key=f"{prefix}.today_volume", editable=True, format="volume", source=row_source, dirty=dirty),
            _cell(item.get("tons", 0), format="tons", source="今日销量×密度"),
            _cell(item.get("previous_volume", "待导入历史"), key=f"{prefix}.previous_volume", editable=True, format="volume", source=row_source, dirty=dirty),
            _cell(item.get("change", "待导入历史"), format="volume", source="今日-前日", allow_negative=True),
            _cell(traffic_display, key=f"{prefix}.traffic_count" if traffic_display != "" else None, editable=traffic_display != "", format="count", source=row_source, dirty=dirty),
            _cell("", format="tons", source="全站累计吨数仅在合计行展示"),
        ])
    price_total_row = None
    if price_totals:
        price_total_row = [
            _cell("合计"), _cell(""), _cell(price_totals["today_volume"], format="volume"),
            _cell(price_totals["tons"], format="tons"), _cell(price_totals["previous_volume"], format="volume"),
            _cell(price_totals["change"], format="volume", allow_negative=True),
            _cell(price_totals["traffic_count"], format="count"),
            _cell(price_totals["cumulative_tons"], format="tons"),
        ]
        for cell in price_total_row:
            cell["fill"] = "total"
    model = {
        "summary_cards": [{"label": "订单销量", "value": total_volume, "format": "volume"}, {"label": "油品销售额", "value": summary.fuel_paid_amount, "format": "money"},
                          {"label": "充值本金", "value": recharge_totals(order_workbook)["principal"], "format": "money"}, {"label": "有效订单", "value": summary.total_fuel_orders, "format": "count"}],
        "volume_caliber": volume_caliber,
        "summary_block": _block("订单口径销售明细", ["品名", "订单销量/L", "订单口径吨数/T", "前日订单销量/L", "订单销量较前日/L", "有效订单数", "订单口径累计吨数/T", "口径说明"], summary_rows, total_row),
        "comparison_block": _block("销量口径对照", ["油品", "泵码毛走字/L", "回罐修订/L", "泵码净销量/L", "订单销量/L", "差异(毛-订单)/L", "差异(净-订单)/L", "口径说明"], comparison_rows),
        "price_reference_block": _block("订单／分类价档参考（采用后需保存确认）", ["项目", "参考单价", "参考销量/L", "参考吨数/T", "前日参考销量/L", "较前日参考增减", "订单数", "参考累计吨数/T"], reference_price_detail_rows, reference_total_row),
        "price_block": _block("快报单价明细" if manual_rows else "快报单价明细（待录入）", ["项目", "单价", "今日销量/L", "吨数/T", "前日销量/L", "较前日增减", "车流量", "累计吨数/T"], price_detail_rows, price_total_row),
        "notes": report_business_notes(shift_input),
        "warnings": freshness["warnings"] + report_business_notes(shift_input),
        "meta": {"volume_source": source, "price_detail_manual": dirty, **freshness},
    }
    if "confirmed_financial" in shift_input:
        return confirmed_sales(model, shift_input["confirmed_financial"], shift_input)
    model["meta"]["reference_only"] = True
    model["meta"]["financial_rule_version"] = LEGACY_FINANCIAL_RULE_VERSION
    return model


def build_handover_model(order_workbook: OrderWorkbook, shift_input: dict[str, Any]) -> dict[str, Any]:
    """Build oil-gun, classified-sales, entity-tank and reference inventory blocks."""
    shift_report = shift_report_data(shift_input)
    guns = []
    effective_guns = {int(row.get("gun_no")): row for row in shift_input.get("gun_rows", []) if row.get("gun_no") is not None}
    saved_guns = {int(row.get("gun_no")): row for row in shift_input.get("saved_gun_rows", []) if row.get("gun_no") is not None}
    if shift_report:
        for raw in shift_report.get("guns", []):
            gun_no = raw.get("gun_no")
            effective = effective_guns.get(int(gun_no), {}) if gun_no is not None else {}
            saved = saved_guns.get(int(gun_no), {}) if gun_no is not None else {}
            oil = effective.get("oil") or raw.get("oil")
            start = effective.get("start_meter") if effective.get("start_meter") not in (None, "") else raw.get("start_volume")
            end = effective.get("end_meter") if effective.get("end_meter") not in (None, "") else raw.get("end_volume")
            walk = round(number(end) - number(start), 2) if start not in (None, "") and end not in (None, "") else raw.get("volume")
            source = "客户修订" if saved else "综合班报·油枪泵码表"
            guns.append([_cell(oil, key=f"gun.{gun_no}.oil", editable=True, source=source, dirty=source == "客户修订"), _cell(gun_no, format="count"), _cell(raw.get("price"), format="price"),
                         _cell(start, key=f"gun.{gun_no}.start_meter", editable=True, format="volume", source=source, dirty=source == "客户修订"),
                         _cell(end, key=f"gun.{gun_no}.end_meter", editable=True, format="volume", source=source, dirty=source == "客户修订"),
                         _cell(walk, format="volume", source="交班字码−接班字码"),
                         _cell(raw.get("missed_volume") or 0, format="volume", source="综合班报·漏传油量")])
    else:
        for raw in shift_input.get("gun_rows", []):
            start, end = raw.get("start_meter"), raw.get("end_meter")
            walk = round(number(end) - number(start), 2) if start not in (None, "") and end not in (None, "") else "待录入"
            guns.append([_cell(raw.get("oil")), _cell(raw.get("gun_no"), format="count"), _cell("—", format="price"),
                         _cell(start if start not in (None, "") else "待录入", format="volume"),
                         _cell(end if end not in (None, "") else "待录入", format="volume"), _cell(walk, format="volume"), _cell("—", format="volume")])

    data = classified_report_data(order_workbook, shift_input)
    suggested_rows, suggested_totals = data["suggested"], data["suggested_totals"]
    customer_rows = data["customer"]
    classified_confirmed, classified_draft = data["confirmed"], data["draft"]
    classified_warnings = data["warnings"]
    classified, totals = data["rows"], data["totals"]
    channels = ("现金", "IC卡", "银行卡", "第三方", "其他/待核对")

    def classified_cells(items, *, editable: bool, prefix: str):
        model = []
        field_names = ("cash", "ic_card", "bank_card", "third_party", "other")
        source = "客户人工确认" if classified_confirmed and editable else "人工草稿（未确认）" if classified_draft else "订单明细推导（待核对修订）"
        for index, item in enumerate(items):
            unit_price = item["unit_price"] if item["unit_price"] is not None else ""
            row = [
                _cell(item["oil"], key=f"{prefix}.{index}.oil" if editable else None,
                      editable=editable, source=source, dirty=(classified_confirmed or classified_draft) and editable),
                _cell(unit_price, key=f"{prefix}.{index}.unit_price" if editable else None,
                      editable=editable, format="price", source=source, dirty=(classified_confirmed or classified_draft) and editable),
                _cell(item["walk_volume"], key=f"{prefix}.{index}.walk_volume" if editable else None,
                      editable=editable, format="volume", source=source, dirty=(classified_confirmed or classified_draft) and editable),
                _cell(item["returned"], key=f"{prefix}.{index}.returned" if editable else None,
                      editable=editable, format="volume", source=source, dirty=(classified_confirmed or classified_draft) and editable),
                _cell(item["net_volume"], format="volume", source="总走字数-回罐"),
            ]
            for channel, field in zip(channels, field_names):
                row.append(_cell(
                    item["channels"][channel]["volume"], key=f"{prefix}.{index}.{field}" if editable else None,
                    editable=editable, format="volume", source=source, dirty=(classified_confirmed or classified_draft) and editable,
                ))
            for channel in channels:
                amount = (
                    round(item["channels"][channel]["volume"] * (item["unit_price"] or 0), 2)
                    if classified_confirmed or classified_draft else item["channels"][channel]["amount"]
                )
                row.append(_cell(amount, format="money", source="渠道升数×单价" if classified_confirmed or classified_draft else "订单实付金额"))
            model.append(row)
        return model

    classified_model = classified_cells(classified, editable=True, prefix="classified")

    def classified_total(items, item_totals, *, derive_amounts: bool):
        row = [
            _cell("合计"), _cell(""), _cell(item_totals["walk_volume"], format="volume"),
            _cell(item_totals["returned"], format="volume"), _cell(item_totals["net_volume"], format="volume"),
        ]
        volumes, amounts = classified_channel_totals(items, derive_amounts=derive_amounts)
        row.extend(_cell(value, format="volume") for value in volumes)
        row.extend(_cell(value, format="money") for value in amounts)
        for cell in row:
            cell["fill"] = "total"
        return row

    classified_total_row = classified_total(classified, totals, derive_amounts=classified_confirmed or classified_draft)
    classified_status = "confirmed" if classified_confirmed else "draft" if classified_draft else "pending"
    classified_title = "分类收款明细（已确认）" if classified_confirmed else "分类收款明细（人工草稿未确认；金额按升数×单价）" if classified_draft else "分类收款明细（订单推导待核对；金额按订单实付）"
    classified_headers = [
        "品种", "单价", "总走字数/L", "回罐/L", "净销量/L",
        "现金/L", "IC卡/L", "银行卡/L", "第三方/L", "其他/L",
        "现金/元", "IC卡/元", "银行卡/元", "第三方/元", "其他/元",
    ]

    tank_rows, tank_warnings = calculate_tank_rows(shift_input.get("tank_rows", []), sales_by_oil(order_workbook), number(shift_input.get("tank_difference_threshold")) or 100)
    tank_model = []
    tank_row_index = 0
    tank_fields = ["opening_total_height", "opening_water_height", "opening_liters", "incoming_liters", "transfer_liters", "closing_total_height", "closing_liters"]
    for item in tank_rows:
        if item.get("aggregate"):
            row = [_cell("品种合计"), _cell(item.get("oil")), _cell(""), _cell(""), _cell(item.get("opening_liters"), format="volume"),
                   _cell(item.get("incoming_liters"), format="volume"), _cell(item.get("transfer_liters"), format="volume", allow_negative=True), _cell(""),
                   _cell(item.get("closing_liters"), format="volume"), _cell(item.get("expected_closing_liters"), format="volume"),
                   _cell(item.get("difference_liters"), format="volume", allow_negative=True)]
            for cell in row: cell["fill"] = "total"
            tank_model.append(row)
            continue
        key_base = f"tank.{tank_row_index}"
        source = item.get("source") or "现场实体罐人工读数"
        row = [
            _cell(item.get("tank_no"), key=f"{key_base}.tank_no", editable=True, format="count", source=source, dirty=bool(item.get("source"))),
            _cell(item.get("oil"), key=f"{key_base}.oil", editable=True, source=source, dirty=bool(item.get("source"))),
        ]
        for field in tank_fields:
            value = item.get(field)
            optional = field in {"opening_total_height", "opening_water_height", "closing_total_height"}
            row.append(_cell(value if value not in (None, "") else ("现场实测（可选）" if optional else "待录入"),
                             key=f"{key_base}.{field}", editable=True, pending=value in (None, "") and not optional,
                             format="volume", source=source, dirty=value not in (None, ""), fill="input",
                             allow_negative=field == "transfer_liters"))
        row.extend([_cell(item.get("expected_closing_liters") if not item.get("pending") else "按品种汇总", format="volume", source="接班+进油+调整-销量"),
                    _cell(item.get("difference_liters") if not item.get("pending") else "待录入", format="volume", source="预计-实际", allow_negative=True)])
        tank_model.append(row)
        tank_row_index += 1

    notes = report_business_notes(shift_input)
    balance_warnings = classified_balance_warnings(customer_rows)
    warnings = list((shift_report or {}).get("warnings") or []) + classified_warnings + tank_warnings + balance_warnings + notes
    gun_totals = handover_gun_totals([row[5]["value"] for row in guns], shift_input)
    revised_total = gun_totals["revised_volume"]
    model = {
        "summary_cards": [{"label": "油枪毛走字", "value": totals["meter_volume"] or totals["walk_volume"], "format": "volume"},
                          {"label": "分类明细净销量", "value": totals["net_volume"] if classified_confirmed else "待确认", "format": "volume"},
                          {"label": "回罐修订", "value": totals["returned"], "format": "volume"},
                          {"label": "库存异常", "value": len(tank_warnings), "format": "count"}],
        "gun_totals": gun_totals,
        "notes": notes,
        "gun_block": _block("油枪走字", ["品种", "枪号", "油价", "接班字码", "交班字码", "走字数", "漏传油量"], guns, [_cell("修订后合计"), _cell(""), _cell(""), _cell(""), _cell(""), _cell(revised_total, format="volume"), _cell("")]),
        "classified_block": _block(classified_title, classified_headers, classified_model, classified_total_row),
        "tank_block": _block("现场实体油罐库存", ["罐号", "品种", "接班油水总高", "接班水高", "接班净油升数", "原发进油升数", "库存调整/移库", "交班油水总高", "交班净油升数", "预计交班合计", "差异"], tank_model),
        "warnings": warnings,
        "classified_caliber": {
            "status": classified_status,
            "amount_source": "渠道升数×单价" if classified_confirmed or classified_draft else "订单实付金额",
            "channel_volume_delta": round(sum(sum(value["volume"] for value in row["channels"].values()) - row["net_volume"] for row in classified), 2),
            "row_channel_deltas": [round(sum(value["volume"] for value in row["channels"].values()) - row["net_volume"], 2) for row in classified],
            "balance_warnings": balance_warnings,
            "source": "客户人工确认" if classified_confirmed else "已按订单推导预填，请逐行核对修订后再确认",
            "input_required": not classified_confirmed,
            "suggested_row_count": len(suggested_rows),
            "customer_row_count": len(customer_rows),
            "meter_volume": totals["meter_volume"],
            "walk_volume": totals["walk_volume"],
            "returned": totals["returned"],
            "net_volume": totals["net_volume"],
            "meter_delta": totals["meter_delta"],
            "order_net_volume": suggested_totals["net_volume"],
            "order_delta": round(totals["net_volume"] - suggested_totals["net_volume"], 2),
        },
        "meta": {
            "tank_difference_threshold": number(shift_input.get("tank_difference_threshold")) or 100,
            "gun_count": len(guns),
            "classified_row_count": len(classified),
            "classified_reference_row_count": len(suggested_rows),
        },
    }
    if "confirmed_financial" in shift_input:
        return confirmed_handover(model, shift_input["confirmed_financial"])
    model["meta"]["reference_only"] = True
    model["meta"]["financial_rule_version"] = LEGACY_FINANCIAL_RULE_VERSION
    return model
