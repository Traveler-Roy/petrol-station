from pathlib import Path

import pytest

from petrol_station_app.shift_report_parser import load_shift_report, validate_shift_report


FIXTURES = Path(__file__).parent / "fixtures"


def test_shift_validation_closes_excel_file(monkeypatch):
    import petrol_station_app.shift_report_parser as parser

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

        def close(self):
            self.inner.close()
            self.closed = True

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            self.close()

    monkeypatch.setattr(parser.pd, "ExcelFile", TrackingExcelFile)

    result = validate_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx")

    assert result.ok is True
    assert opened
    assert all(item.closed for item in opened)


def test_parses_shift_report_0625_guns_totals_and_shift_info():
    report = load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx")

    assert report.station_name == "高源加油站"
    assert report.shift_date == "2026-06-25"
    assert report.shift_start == "06-25 08:00:04"
    assert report.shift_end == "06-26 08:00:08"
    assert "班次: 2026-06-25" in report.shift_label

    assert len(report.guns) == 22
    assert [row["gun_no"] for row in report.guns] == list(range(1, 23))
    gun1 = report.guns[0]
    assert gun1["oil"] == "92#"
    assert gun1["price"] == pytest.approx(7.93)
    assert gun1["start_volume"] == pytest.approx(191707.65)
    assert gun1["end_volume"] == pytest.approx(192014.43)
    assert gun1["volume"] == pytest.approx(306.78)
    assert gun1["missed_volume"] == pytest.approx(0)
    gun22 = report.guns[-1]
    assert gun22["oil"] == "0#"
    assert gun22["volume"] == pytest.approx(172.17)

    assert report.gun_total["volume"] == pytest.approx(17124.09)
    assert report.gun_total["amount_total"] == pytest.approx(138343.40)
    assert all(row["missed_volume"] == 0 for row in report.guns)

    assert [row["oil"] for row in report.oils] == ["92#", "95#", "0#", "-10#"]
    oil92 = report.oils[0]
    assert oil92["machine_price"] == pytest.approx(7.93)
    assert oil92["volume"] == pytest.approx(10761.97)
    assert oil92["receivable_amount"] == pytest.approx(85326.97)
    assert oil92["paid_amount"] == pytest.approx(85326.97)
    assert report.oils[3]["oil"] == "-10#"
    assert report.oils[3]["volume"] == pytest.approx(0)
    assert report.oil_total["volume"] == pytest.approx(17124.09)

    assert len(report.tanks) == 4
    assert report.finance[0]["支付类型"] == "现金"
    assert report.warnings == []


def test_parses_shift_report_0629_totals():
    report = load_shift_report(FIXTURES / "shift_report_2026-06-29.xlsx")

    assert report.shift_date == "2026-06-29"
    assert len(report.guns) == 22
    assert report.gun_total["volume"] == pytest.approx(15198.03)
    assert report.oil_total["volume"] == pytest.approx(15198.03)
    assert len(report.oils) == 4
    assert report.warnings == []


def test_validate_accepts_shift_report_fixtures():
    for name in ["shift_report_2026-06-25.xlsx", "shift_report_2026-06-29.xlsx"]:
        result = validate_shift_report(FIXTURES / name)
        assert result.ok is True
        assert result.errors == []


def test_rejects_order_details_in_shift_report_entrance():
    result = validate_shift_report(FIXTURES / "order_details.xlsx")

    assert result.ok is False
    assert any("订单明细" in error for error in result.errors)
    assert any("综合班报表" in error for error in result.errors)
    with pytest.raises(ValueError):
        load_shift_report(FIXTURES / "order_details.xlsx")


def test_rejects_sales_daily_in_shift_report_entrance():
    result = validate_shift_report(FIXTURES / "sales_daily.xls")

    assert result.ok is False
    assert any("销售日报" in error for error in result.errors)
    assert any("综合班报表" in error for error in result.errors)
    with pytest.raises(ValueError):
        load_shift_report(FIXTURES / "sales_daily.xls")
