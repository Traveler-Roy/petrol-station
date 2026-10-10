"""F04：文本身份列读取不得丢失前导零。

pandas 列级数值推断会把混合列中的文本 "001" 推成 1，把 "013800000001" 推成
浮点数。标识列必须按原始单元格类型读取；`001` 与 `1` 不得被误去重。已被
Excel 自身存成数字的单元格不承诺恢复前导零。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook

from petrol_station_app import database, paths
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderConflictError, OrderImportWorkflowService
from petrol_station_app.order_record_query_service import OrderRecordQueryService
from petrol_station_app.parser import inspect_order_workbook
from petrol_station_app.revision_service import RevisionService

DEFAULT_STATION = "盈曦建北加油站"


@pytest.fixture(autouse=True)
def recent_identity_fixtures(monkeypatch):
    from datetime import date
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(
        self, 'today', today or (lambda: date(2026, 6, 25))))


def _write_workbook(path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "油品"
    sheet.append(["订单号", "支付时间", "支付方式", "应付金额", "实付金额", "订单状态", "枪号", "油号", "油量(升)", "客户子编号", "手机号", "车牌号"])
    sheet.append(["001", "2026-06-25 08:10:00", "现金", 70, 70, "已支付", 1, "92#", 10, "0007", "013800000001", "京A00001"])
    sheet.append([1, "2026-06-25 08:11:00", "现金", 70, 70, "已支付", 1, "92#", 10, "7", "13800000002", ""])
    sheet.append(["2026010100000000123", "2026-06-25 08:12:00", "现金", 30, 30, "已支付", 1, "92#", 3, "", "", None])
    recharge = workbook.create_sheet("加油卡充值")
    recharge.append(["订单号", "支付时间", "支付方式", "应付金额", "实付金额"])
    recharge.append(["R001", "2026-06-25 08:20:00", "现金", 100, 100])
    workbook.save(path)


def test_identity_columns_preserve_text_and_leading_zeros(tmp_path):
    path = tmp_path / "ids.xlsx"
    _write_workbook(path)
    validation, workbook = inspect_order_workbook(path)
    assert validation.ok, validation.errors

    assert workbook.fuel["订单号"].tolist() == ["001", "1", "2026010100000000123"]
    assert workbook.fuel["客户子编号"].tolist() == ["0007", "7", ""]
    assert workbook.fuel["手机号"].tolist() == ["013800000001", "13800000002", ""]
    assert workbook.fuel["车牌号"].tolist() == ["京A00001", "", ""]
    assert workbook.recharge["订单号"].tolist() == ["R001"]
    # 数值列仍保持数值类型，不被强制转成文本。
    assert workbook.fuel["油量(升)"].tolist() == [10, 10, 3]
    assert str(workbook.fuel["实付金额"].dtype).startswith("int")


def _workbook(order_no: str) -> OrderWorkbook:
    return OrderWorkbook(
        path="source.xlsx",
        fuel=pd.DataFrame([{
            "订单号": order_no, "支付时间": "2026-06-25 08:10:00", "支付方式": "现金",
            "应付金额": 70, "实付金额": 70, "订单状态": "已支付", "枪号": 1, "油号": "92#", "油量(升)": 10,
        }]),
        recharge=pd.DataFrame(columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"]),
        store=pd.DataFrame(columns=["订单号", "支付时间", "支付方式", "商品名称", "数量"]),
        sheet_names=["油品", "加油卡充值"],
    )


def test_text_and_numeric_order_numbers_are_not_deduped(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    first = OrderImportWorkflowService().record("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook("001")}, DEFAULT_STATION)
    second = OrderImportWorkflowService().record("b.xlsx", "hash-b", tmp_path / "b.xlsx", {"2026-06-25": _workbook("1")}, DEFAULT_STATION)
    assert first[0]["inserted_orders"] == 1
    assert second[0]["inserted_orders"] == 1, "001 与 1 是不同订单号，不得误去重"

    with database.connect() as connection:
        order_numbers = sorted(
            row[0] for row in connection.execute(
                "SELECT order_no FROM order_records WHERE order_type = 'fuel'"
            ).fetchall()
        )
    assert order_numbers == ["001", "1"]

    # 同文件重传仍按哈希幂等，不追加。
    repeat = OrderImportWorkflowService().record("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook("001")}, DEFAULT_STATION)
    assert repeat[0]["file_duplicate"] is True
    assert repeat[0]["inserted_orders"] == 0


def test_conflicting_order_requires_reasoned_replacement_and_keeps_revision(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    original = _workbook("001")
    incoming = _workbook("001")
    incoming.fuel.loc[0, "实付金额"] = 99
    OrderImportWorkflowService().record("old.xlsx", "hash-old", tmp_path / "old.xlsx", {"2026-06-25": original}, DEFAULT_STATION)

    with pytest.raises(OrderConflictError) as rejected:
        OrderImportWorkflowService().record("new.xlsx", "hash-new", tmp_path / "new.xlsx", {"2026-06-25": incoming}, DEFAULT_STATION)
    replacement_revision = rejected.value.impact['expected_replacement_revision']
    assert len(replacement_revision) == 64
    assert {key:value for key,value in rejected.value.impact.items() if key!='expected_replacement_revision'} == {
        "replacement_orders": 1,
        "business_dates": ["2026-06-25"],
        "report_batches_to_invalidate": 0,
        "replacement_allowed": True,
    }
    with pytest.raises(ValueError, match="替换原因"):
        OrderImportWorkflowService().record(
            "new.xlsx", "hash-new", tmp_path / "new.xlsx", {"2026-06-25": incoming},
            DEFAULT_STATION,
            replace_conflicts=True,
        )

    result = OrderImportWorkflowService().record(
        "new.xlsx", "hash-new", tmp_path / "new.xlsx", {"2026-06-25": incoming},
        DEFAULT_STATION,
        replace_conflicts=True, replacement_reason="复核原始流水后更正金额",
        expected_replacement_revision=replacement_revision,
    )
    assert result[0]["replaced_orders"] == 1
    with database.connect() as connection:
        row = connection.execute("SELECT import_batch_id, payload_json FROM order_records").fetchone()
    assert row["import_batch_id"] == result[0]["import_batch_id"]
    assert __import__("json").loads(row["payload_json"])["实付金额"] == 99
    revision = RevisionService().fact_history(DEFAULT_STATION, "2026-06-25")[0]
    assert revision["action"] == "replaced"
    assert revision["reason"] == "复核原始流水后更正金额"
    assert revision["data"]["before"]["实付金额"] == 70
    assert revision["data"]["after"]["实付金额"] == 99


def test_controlled_replacement_never_masks_conflicting_duplicates_inside_source_file(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    original = _workbook("001")
    OrderImportWorkflowService().record("old.xlsx", "hash-old", tmp_path / "old.xlsx", {"2026-06-25": original}, DEFAULT_STATION)
    contradictory = _workbook("001")
    second = contradictory.fuel.iloc[0].copy()
    contradictory.fuel.loc[0, "实付金额"] = 80
    second["实付金额"] = 90
    contradictory.fuel = pd.concat([contradictory.fuel, second.to_frame().T], ignore_index=True)

    with pytest.raises(OrderConflictError) as rejected:
        OrderImportWorkflowService().record(
            "bad.xlsx", "hash-bad", tmp_path / "bad.xlsx", {"2026-06-25": contradictory},
            DEFAULT_STATION,
            replace_conflicts=True, replacement_reason="不能掩盖源文件矛盾",
        )
    assert any(item["source"] == "same_file" for item in rejected.value.conflicts)
    assert rejected.value.impact["replacement_allowed"] is False
    assert OrderRecordQueryService().load_business_day_workbook(DEFAULT_STATION, "2026-06-25").fuel.iloc[0]["实付金额"] == 70
