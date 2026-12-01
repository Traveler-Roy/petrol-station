from pathlib import Path

import pandas as pd
import pytest

from petrol_station_app.business_days import split_order_workbook
from petrol_station_app.parser import load_order_workbook, validate_order_workbook


FIXTURES = Path(__file__).parent / "fixtures"


def _track_excel_files(monkeypatch):
    import petrol_station_app.parser as parser

    real_excel_file = parser.pd.ExcelFile
    opened = []

    class TrackingExcelFile:
        def __init__(self, *args, **kwargs):
            self.inner = real_excel_file(*args, **kwargs)
            self.closed = False
            opened.append(self)

        @property
        def sheet_names(self):
            return self.inner.sheet_names

        def parse(self, *args, **kwargs):
            return self.inner.parse(*args, **kwargs)

        def close(self):
            self.inner.close()
            self.closed = True

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            self.close()

    monkeypatch.setattr(parser.pd, "ExcelFile", TrackingExcelFile)
    return opened


def test_order_validation_closes_excel_file(monkeypatch):
    opened = _track_excel_files(monkeypatch)

    result = validate_order_workbook(FIXTURES / "order_details.xlsx")

    assert result.ok is True
    assert opened
    assert all(item.closed for item in opened)


def test_order_loading_closes_excel_files(monkeypatch):
    opened = _track_excel_files(monkeypatch)

    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    assert len(workbook.fuel) == 520
    assert opened
    assert all(item.closed for item in opened)


def test_validates_order_export_with_expected_sheets_and_rows():
    result = validate_order_workbook(FIXTURES / "order_details.xlsx")

    assert result.ok is True
    assert result.errors == []
    assert set(result.sheet_names) == {"油品", "加油卡充值", "便利店"}

    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    assert len(workbook.fuel) == 520
    assert len(workbook.recharge) == 79
    assert len(workbook.store) == 2


def test_rejects_sales_daily_template_in_order_upload_entrance():
    result = validate_order_workbook(FIXTURES / "sales_daily.xls")

    assert result.ok is False
    assert any("订单明细" in error for error in result.errors)
    assert any("销售日报" in error for error in result.errors)


def test_allows_missing_store_sheet_and_warns_about_extra_sheets(tmp_path):
    workbook_path = tmp_path / "order-with-flash-pay.xlsx"
    fuel = pd.DataFrame(
        [{
            "订单号": "fuel-1",
            "支付时间": "2026-07-24 09:00:00",
            "支付方式": "现金",
            "应付金额": 100,
            "实付金额": 100,
            "订单状态": "已完成",
            "枪号": "1",
            "油号": "92#",
            "油量(升)": 10,
        }]
    )
    recharge = pd.DataFrame(
        [{"订单号": "recharge-1", "支付时间": "2026-07-24 09:00:00", "支付方式": "微信", "应付金额": 50, "实付金额": 50}]
    )
    flash_pay = pd.DataFrame(
        [{"订单号": "flash-1", "支付时间": "2026-07-24 09:00:00", "支付方式": "闪付", "实付金额": 20}]
    )
    with pd.ExcelWriter(workbook_path) as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)
        flash_pay.to_excel(writer, sheet_name="闪付", index=False)

    result = validate_order_workbook(workbook_path)

    assert result.ok is True
    assert result.errors == []
    assert result.warnings == [
        "加油卡充值有 1 笔缺少订单状态，原始记录保留，成功充值统计仅计入已支付订单。",
        "未发现便利店 sheet，便利店订单将按 0 统计。",
        "发现未纳入统计的附加表：闪付。",
    ]

    workbook = load_order_workbook(workbook_path)
    assert workbook.store.empty is True
    assert {"订单号", "支付时间", "支付方式", "商品名称", "数量", "实付金额"}.issubset(workbook.store.columns)


def test_rejects_order_workbook_when_required_core_sheet_is_missing(tmp_path):
    workbook_path = tmp_path / "missing-recharge.xlsx"
    with pd.ExcelWriter(workbook_path) as writer:
        pd.DataFrame(columns=list({"订单号", "支付时间", "支付方式", "应付金额", "实付金额", "订单状态", "枪号", "油号", "油量(升)"})).to_excel(
            writer, sheet_name="油品", index=False
        )

    result = validate_order_workbook(workbook_path)

    assert result.ok is False
    assert result.errors == ["当前文件不是订单明细，缺少 sheet：加油卡充值。已读取 sheet：油品"]


def test_load_normalizes_whitespace_in_headers_before_business_day_split(tmp_path):
    workbook_path = tmp_path / "whitespace-headers.xlsx"
    fuel = pd.DataFrame(
        [["fuel-1", "2026-07-24 09:00:00", "现金", 100, 100, "已完成", "1", "92#", 10]],
        columns=[" 订单号 ", " 支付时间 ", " 支付方式 ", " 应付金额 ", " 实付金额 ", " 订单状态 ", " 枪号 ", " 油号 ", " 油量(升) "],
    )
    recharge = pd.DataFrame(
        [["recharge-1", "2026-07-24 09:00:00", "微信", 50, 50]],
        columns=[" 订单号 ", " 支付时间 ", " 支付方式 ", " 应付金额 ", " 实付金额 "],
    )
    with pd.ExcelWriter(workbook_path) as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)

    workbook = load_order_workbook(workbook_path)
    split = split_order_workbook(workbook)

    assert "支付时间" in workbook.fuel.columns
    assert split["2026-07-24"].fuel["订单号"].tolist() == ["fuel-1"]


def test_rejects_duplicate_headers_after_whitespace_normalization(tmp_path):
    workbook_path = tmp_path / "duplicate-headers.xlsx"
    fuel = pd.DataFrame(
        [["fuel-1", "duplicate", "2026-07-24 09:00:00", "现金", 100, 100, "已完成", "1", "92#", 10]],
        columns=["订单号", " 订单号 ", "支付时间", "支付方式", "应付金额", "实付金额", "订单状态", "枪号", "油号", "油量(升)"],
    )
    recharge = pd.DataFrame(
        [["recharge-1", "2026-07-24 09:00:00", "微信", 50, 50]],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"],
    )
    with pd.ExcelWriter(workbook_path) as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)

    result = validate_order_workbook(workbook_path)

    assert result.ok is False
    assert result.errors == ["无法读取油品 sheet：油品 sheet 存在重复字段：订单号"]


def test_rejects_exact_duplicate_headers_before_pandas_renames_them(tmp_path):
    workbook_path = tmp_path / "exact-duplicate-headers.xlsx"
    fuel = pd.DataFrame(
        [["F-1", "2026-07-24 09:00:00", "现金", 100, 100, 100, "已支付", "1", "92#", 10]],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额", "实付金额", "订单状态", "枪号", "油号", "油量(升)"],
    )
    recharge = pd.DataFrame(
        [["R-1", "2026-07-24 09:00:00", "微信", 50, 50]],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"],
    )
    with pd.ExcelWriter(workbook_path) as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)

    result = validate_order_workbook(workbook_path)

    assert result.ok is False
    assert result.errors == ["无法读取油品 sheet：油品 sheet 存在重复字段：实付金额"]


def test_loads_whitespace_padded_sheet_names_before_business_day_split(tmp_path):
    workbook_path = tmp_path / "whitespace-sheet-names.xlsx"
    fuel = pd.DataFrame(
        [["fuel-1", "2026-07-24 09:00:00", "现金", 100, 100, "已完成", "1", "92#", 10]],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额", "订单状态", "枪号", "油号", "油量(升)"],
    )
    recharge = pd.DataFrame(
        [["recharge-1", "2026-07-24 09:00:00", "微信", 50, 50]],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"],
    )
    with pd.ExcelWriter(workbook_path) as writer:
        fuel.to_excel(writer, sheet_name="油品 ", index=False)
        recharge.to_excel(writer, sheet_name=" 加油卡充值", index=False)

    result = validate_order_workbook(workbook_path)
    workbook = load_order_workbook(workbook_path)
    split = split_order_workbook(workbook)

    assert result.ok is True
    assert result.sheet_names == ["油品", "加油卡充值"]
    assert split["2026-07-24"].recharge["订单号"].tolist() == ["recharge-1"]


def test_rejects_duplicate_sheet_names_after_whitespace_normalization(tmp_path):
    workbook_path = tmp_path / "duplicate-sheet-names.xlsx"
    fuel = pd.DataFrame(
        [["fuel-1", "2026-07-24 09:00:00", "现金", 100, 100, "已完成", "1", "92#", 10]],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额", "订单状态", "枪号", "油号", "油量(升)"],
    )
    recharge = pd.DataFrame(
        [["recharge-1", "2026-07-24 09:00:00", "微信", 50, 50]],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"],
    )
    with pd.ExcelWriter(workbook_path) as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        fuel.to_excel(writer, sheet_name=" 油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)

    result = validate_order_workbook(workbook_path)

    assert result.ok is False
    assert result.errors == ["工作簿存在规范化后重复 sheet：油品"]


def test_order_numbers_are_normalized_to_text_without_scientific_notation(tmp_path):
    workbook_path = tmp_path / "numeric-order-no.xlsx"
    fuel = pd.DataFrame(
        [[20202606286410804629, "2026-07-24 09:00:00", "现金", 100, 100, "已完成", "1", "92#", 10]],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额", "订单状态", "枪号", "油号", "油量(升)"],
    )
    recharge = pd.DataFrame(
        [["R-文本-1", "2026-07-24 09:00:00", "微信", 50, 50]],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"],
    )
    with pd.ExcelWriter(workbook_path) as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)

    workbook = load_order_workbook(workbook_path)

    fuel_no = workbook.fuel["订单号"].iloc[0]
    assert isinstance(fuel_no, str)
    assert "E+" not in fuel_no.upper()
    assert fuel_no.isdigit()
    assert len(fuel_no) >= 15
    assert workbook.recharge["订单号"].tolist() == ["R-文本-1"]


def test_rejects_invalid_numeric_and_empty_order_number_with_excel_rows(tmp_path):
    workbook_path = tmp_path / "invalid-content.xlsx"
    fuel = pd.DataFrame(
        [
            ["F-1", "2026-07-24 09:00:00", "现金", 100, 100, "已支付", "1", "92#", "wrong"],
            ["", "2026-07-24 10:00:00", "现金", 50, 50, "已支付", "2", "95#", 5],
        ],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额", "订单状态", "枪号", "油号", "油量(升)"],
    )
    recharge = pd.DataFrame(
        [["R-1", "not-a-date", "微信", 50, 50]],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"],
    )
    with pd.ExcelWriter(workbook_path) as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)

    result = validate_order_workbook(workbook_path)

    assert result.ok is False
    assert any("油品 sheet 第 2 行的油量(升)不是有限数值" in error for error in result.errors)
    assert any("油品 sheet 第 3 行的订单号为空" in error for error in result.errors)
    assert any("加油卡充值 sheet 第 2 行的支付时间无法解析" in error for error in result.errors)
    with pytest.raises(ValueError, match="油量"):
        load_order_workbook(workbook_path)


def test_rejects_negative_fuel_volume_instead_of_counting_it(tmp_path):
    workbook_path = tmp_path / "negative-volume.xlsx"
    fuel = pd.DataFrame(
        [["F-1", "2026-07-24 09:00:00", "现金", 100, 100, "已支付", "1", "92#", -1]],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额", "订单状态", "枪号", "油号", "油量(升)"],
    )
    recharge = pd.DataFrame(
        [["R-1", "2026-07-24 09:00:00", "微信", 50, 50]],
        columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"],
    )
    with pd.ExcelWriter(workbook_path) as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)

    result = validate_order_workbook(workbook_path)
    assert result.ok is False
    assert any("油量(升)不能为负数" in error for error in result.errors)
