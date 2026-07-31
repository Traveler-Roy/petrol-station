from datetime import datetime

import pandas as pd

from petrol_station_app.business_days import business_date_for, split_order_workbook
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


def test_split_order_workbook_assigns_each_row_to_its_business_day():
    split = split_order_workbook(_workbook())

    assert set(split) == {"2026-06-25", "2026-06-26"}
    assert split["2026-06-25"].fuel["订单号"].tolist() == ["F-1"]
    assert split["2026-06-25"].recharge["订单号"].tolist() == ["R-1"]
    assert split["2026-06-26"].fuel["订单号"].tolist() == ["F-2"]
    assert split["2026-06-26"].store["订单号"].tolist() == ["S-1"]
