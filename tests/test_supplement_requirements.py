from __future__ import annotations

import pandas as pd

from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.supplement_requirements import (
    build_supplement_requirements,
    missing_supplement_requirements,
    shift_report_cash_sales_amount,
    shift_report_tank_rows,
)


def workbook(*, store: bool = False) -> OrderWorkbook:
    fuel = pd.DataFrame([{
        "订单号": "F-1", "支付时间": "2026-08-13 10:00:00", "支付方式": "微信",
        "应付金额": 100, "实付金额": 100, "优惠金额": 0, "订单状态": "已支付",
        "消单状态": "已消单", "油号": "92#", "油量(升)": 10,
    }])
    store_frame = pd.DataFrame([{
        "订单号": "S-1", "商品名称": "水", "数量": 1, "单价": 3, "支付方式": "现金",
        "实付金额": 3, "订单状态": "已支付", "支付时间": "2026-08-13 10:05:00",
    }]) if store else pd.DataFrame()
    return OrderWorkbook(path="orders.xlsx", fuel=fuel, recharge=pd.DataFrame(), store=store_frame, sheet_names=[])


def shift_report() -> dict:
    return {
        "oils": [{"oil": "92#", "machine_price": 10, "volume": 10, "receivable_amount": 100}],
        "tanks": [{"罐号": 1.0, "油品": "92#", "起始库存": 5000, "本班进油": 1000, "截止库存": 5990}],
        "finance": [{"支付类型": "现金", "加油实收": 100, "购物金额": 3, "合计": 103}],
    }


def by_key(requirements: list[dict]) -> dict[str, dict]:
    return {item["key"]: item for item in requirements}


def test_shift_report_supplies_price_detail_and_core_tank_inventory():
    orders = workbook()
    requirements = by_key(build_supplement_requirements(
        orders, build_dashboard_summary(orders), shift_report(), {}, None,
    ))

    assert requirements["price_detail"]["status"] == "auto"
    assert requirements["tank_inventory"]["status"] == "missing"
    assert requirements["tank_inventory"]["source_label"] == "班报仅提供按油品汇总"
    assert requirements["return_oil"]["status"] == "auto"
    assert requirements["return_oil"]["value_summary"] == "按系统班报口径，无额外回罐修订"
    assert requirements["shift_cash"]["status"] == "missing"
    assert requirements["shift_cash"]["label"] == "交班表现金"
    assert requirements["shift_cash"]["source_label"] == "需人工录入"
    assert requirements["shift_cash"]["value_summary"] == "实际交班现金尚未录入"
    assert shift_report_tank_rows(shift_report()) == [{
        "tank_no": 1, "oil": "92#", "opening_total_height": None, "opening_water_height": None,
        "opening_liters": 5000, "incoming_liters": 1000, "transfer_liters": 0,
        "closing_total_height": None, "closing_liters": 5990,
        "source": "综合班报·油罐进销存统计表", "measurement_fields_optional": True,
    }]


def test_shift_report_cash_sales_accepts_zero_and_component_fallback():
    assert shift_report_cash_sales_amount({"finance": [{"支付类型": "现金", "合计": 0}]}) == 0
    assert shift_report_cash_sales_amount({"finance": [{
        "支付类型": "现金", "加油实收": 100, "购物金额": 3,
        "充值实收": 20, "退卡退款": 5,
    }]}) == 118
    assert shift_report_cash_sales_amount({"finance": [{"支付类型": "会员卡", "合计": 100}]}) is None


def test_explicit_zero_return_and_cash_are_saved_not_missing():
    orders = workbook()
    supplements = {"return_oil": {"data": {"rows": [], "cash_actual": 0}, "recorded_by": "站长"}}
    requirements = by_key(build_supplement_requirements(
        orders, build_dashboard_summary(orders), shift_report(), supplements, None,
    ))

    assert requirements["return_oil"]["status"] == "saved"
    assert requirements["return_oil"]["value_summary"] == "已修订 0.00 升"
    assert requirements["shift_cash"]["status"] == "saved"
    assert requirements["shift_cash"]["value_summary"] == "0.00 元"


def test_shift_report_without_finance_only_leaves_cash_missing():
    orders = workbook(store=True)
    report = shift_report()
    report["finance"] = []
    requirements = by_key(build_supplement_requirements(
        orders, build_dashboard_summary(orders), report, {}, None,
    ))

    assert requirements["return_oil"]["status"] == "auto"
    assert requirements["tank_inventory"]["status"] == "missing"
    assert requirements["tank_inventory"]["source_label"] == "班报仅提供按油品汇总"
    assert requirements["price_detail"]["status"] == "auto"
    assert requirements["shift_cash"]["status"] == "missing"


def test_store_orders_supply_non_oil_while_absent_store_requires_confirmation():
    with_store = workbook(store=True)
    without_store = workbook(store=False)
    auto = by_key(build_supplement_requirements(
        with_store, build_dashboard_summary(with_store), None, {}, None,
    ))
    missing = build_supplement_requirements(
        without_store, build_dashboard_summary(without_store), None, {}, None,
    )

    assert auto["non_oil"]["status"] == "auto"
    assert "订单明细" in auto["non_oil"]["source_label"]
    assert {item["key"] for item in missing_supplement_requirements(missing)} >= {
        "return_oil", "shift_cash", "non_oil", "tank_inventory", "price_detail",
    }


def test_non_oil_fuyou_and_fuel_payment_review_are_distinct_requirements():
    """录入非油品富友只完成非油品项，不能误报成该金额未保存。"""
    orders = workbook(store=False)
    requirements = by_key(build_supplement_requirements(
        orders,
        build_dashboard_summary(orders),
        None,
        {"non_oil": {"data": {
            "amounts": {"富友": 891.70},
            "cash_amount": 891.70,
            "payment_method": "分项",
        }}},
        None,
    ))

    assert requirements["non_oil"]["status"] == "saved"
    assert requirements["non_oil"]["value_summary"] == "富友 891.70 元"
    assert requirements["payment_review"]["status"] == "missing"
    assert "仅油品销售/会员充值" in requirements["payment_review"]["label"]
    assert "与非油品销售的富友收款无关" in requirements["payment_review"]["impact"]
