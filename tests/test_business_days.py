from datetime import datetime

import pandas as pd
import pytest

from petrol_station_app.business_days import (
    AmbiguousBusinessDateError,
    business_date_for,
    infer_order_workbook_business_date,
    split_order_workbook,
)
from petrol_station_app.models import OrderWorkbook


def _workbook() -> OrderWorkbook:
    return OrderWorkbook(
        path="sample.xlsx",
        fuel=pd.DataFrame(
            [
                {"订单号": "F-1", "支付时间": "2026-06-26 07:59:00", "油量(升)": 10},
                {"订单号": "F-2", "支付时间": "2026-06-26 08:00:00", "油量(升)": 20},
            ]
        ),
        recharge=pd.DataFrame([{"订单号": "R-1", "支付时间": "2026-06-26 07:30:00"}]),
        store=pd.DataFrame([{"订单号": "S-1", "支付时间": "2026-06-26 08:30:00"}]),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )


def test_business_date_uses_eight_am_boundary():
    assert business_date_for(datetime(2026, 6, 26, 7, 59)) == "2026-06-25"
    assert business_date_for(datetime(2026, 6, 26, 8, 0)) == "2026-06-26"


def test_split_order_workbook_assigns_entire_file_to_majority_business_day():
    workbook = _workbook()
    workbook.fuel.loc[len(workbook.fuel)] = {
        "订单号": "F-3",
        "支付时间": "2026-06-26 09:00:00",
        "油量(升)": 30,
    }

    split = split_order_workbook(workbook)

    assert set(split) == {"2026-06-26"}
    assert split["2026-06-26"].fuel["订单号"].tolist() == ["F-1", "F-2", "F-3"]
    assert split["2026-06-26"].recharge["订单号"].tolist() == ["R-1"]
    assert split["2026-06-26"].store["订单号"].tolist() == ["S-1"]


def test_midnight_rows_remain_in_one_business_day():
    workbook = OrderWorkbook(
        path="overnight.xlsx",
        fuel=pd.DataFrame(
            [
                {"订单号": "F-1", "支付时间": "2026-07-28 20:00:00"},
                {"订单号": "F-2", "支付时间": "2026-07-29 01:00:00"},
            ]
        ),
        recharge=pd.DataFrame(columns=["订单号", "支付时间"]),
        store=pd.DataFrame(columns=["订单号", "支付时间"]),
        sheet_names=["油品"],
    )

    split = split_order_workbook(workbook)

    assert list(split) == ["2026-07-28"]
    assert split["2026-07-28"].fuel["订单号"].tolist() == ["F-1", "F-2"]


def test_exact_tie_requires_an_explicit_business_date():
    with pytest.raises(AmbiguousBusinessDateError) as exc_info:
        infer_order_workbook_business_date(_workbook())

    assert exc_info.value.candidate_counts == {"2026-06-25": 2, "2026-06-26": 2}
    assert exc_info.value.candidate_dates == ["2026-06-25", "2026-06-26"]

    split = split_order_workbook(_workbook(), business_date_override="2026-06-26")
    assert list(split) == ["2026-06-26"]
    assert len(split["2026-06-26"].fuel) == 2
    assert len(split["2026-06-26"].recharge) == 1
    assert len(split["2026-06-26"].store) == 1
