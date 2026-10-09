import json
import logging

import pandas as pd

from petrol_station_app import diagnostics
from petrol_station_app.build_info import BUILD_ID
from petrol_station_app.diagnostics import log_order_import_diagnostics
from petrol_station_app.models import OrderWorkbook


def test_order_import_diagnostic_is_comparable_and_excludes_row_values(caplog):
    workbook = OrderWorkbook(
        path="private-customer-orders.xlsx",
        fuel=pd.DataFrame(
            [
                {
                    "订单号": "SECRET-ORDER-9988",
                    "客户姓名": "PRIVATE-CUSTOMER",
                    "实付金额": 123.45,
                }
            ]
        ),
        recharge=pd.DataFrame(columns=["支付方式"]),
        store=pd.DataFrame(columns=["商品名称", "实付金额"]),
        sheet_names=["PRIVATE-SHEET-NAME"],
    )

    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        log_order_import_diagnostics(
            file_hash="abc123",
            byte_count=456,
            suffix=".XLSX",
            station_name="测试站",
            boundary="08:00",
            business_workbooks={"2026-07-01": workbook},
        )

    messages = [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("ORDER_IMPORT_DIAGNOSTIC ")
    ]
    assert len(messages) == 1
    text = messages[0]
    payload = json.loads(text.split("ORDER_IMPORT_DIAGNOSTIC ", 1)[1])

    assert set(payload) == {
        "build_id",
        "file_hash",
        "byte_count",
        "suffix",
        "station_name",
        "business_day_boundary",
        "platform",
        "locale",
        "preferred_encoding",
        "days",
    }
    assert payload["build_id"] == BUILD_ID
    assert payload["file_hash"] == "abc123"
    assert payload["byte_count"] == 456
    assert payload["suffix"] == ".xlsx"
    assert payload["station_name"] == "测试站"
    assert payload["business_day_boundary"] == "08:00"
    assert isinstance(payload["platform"], str)
    assert isinstance(payload["locale"], list)
    assert len(payload["locale"]) == 2
    assert isinstance(payload["preferred_encoding"], str)
    assert payload["days"]["2026-07-01"]["rows"] == {
        "fuel": 1,
        "recharge": 0,
        "store": 0,
    }
    assert payload["days"]["2026-07-01"]["columns"] == {
        "fuel": [
            "\\u8ba2\\u5355\\u53f7",
            "\\u5ba2\\u6237\\u59d3\\u540d",
            "\\u5b9e\\u4ed8\\u91d1\\u989d",
        ],
        "recharge": ["\\u652f\\u4ed8\\u65b9\\u5f0f"],
        "store": [
            "\\u5546\\u54c1\\u540d\\u79f0",
            "\\u5b9e\\u4ed8\\u91d1\\u989d",
        ],
    }

    assert "private-customer-orders.xlsx" not in text
    assert "PRIVATE-SHEET-NAME" not in text
    assert "SECRET-ORDER-9988" not in text
    assert "PRIVATE-CUSTOMER" not in text
    assert "123.45" not in text


def test_order_import_diagnostic_swallows_logging_failures(monkeypatch):
    workbook = OrderWorkbook(
        path="private.xlsx",
        fuel=pd.DataFrame(),
        recharge=pd.DataFrame(),
        store=pd.DataFrame(),
        sheet_names=[],
    )

    class FailingLogger:
        def info(self, *args, **kwargs):
            raise RuntimeError("primary diagnostic logging failed")

        def warning(self, *args, **kwargs):
            raise RuntimeError("fallback diagnostic logging failed")

    real_get_logger = logging.getLogger

    def failing_diagnostic_logger(name=None):
        if name == "uvicorn.error":
            return FailingLogger()
        return real_get_logger(name)

    monkeypatch.setattr(diagnostics.logging, "getLogger", failing_diagnostic_logger)

    log_order_import_diagnostics(
        file_hash="abc123",
        byte_count=456,
        suffix=".xlsx",
        station_name="测试站",
        boundary="08:00",
        business_workbooks={"2026-07-01": workbook},
    )
