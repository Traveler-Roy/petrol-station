"""人工快报依据签名的真实回归：非空历史价档 + 已保存签名的装配一致性。

与 test_report_calculations.py 中 monkeypatch 空历史的用例互补，这里用真实
存储装配验证产品行为：分类明细的前日/累计值与人工明细的依据签名都依赖历史
价档，依据（订单、分类、密度、历史价档）未变化时，已保存签名不得误报
“需复核”；依据变化后必须提示复核。缺失依据签名的记录则保守提示复核。
"""

from datetime import date
from importlib import import_module
import json
from pathlib import Path

import pytest

from petrol_station_app import database, report_service
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.analytics_query_service import AnalyticsQueryService
from petrol_station_app.manual_supplement_query_service import (
    ManualSupplementQueryService,
    ManualSupplementWriteService,
)
from petrol_station_app.order_record_query_service import OrderRecordQueryService
from petrol_station_app.report_calculations import (
    HISTORY_PENDING,
    auto_price_tier_rows,
    price_detail_freshness,
)
from petrol_station_app.station_settings_service import StationSettingsService

from station_client import StationAwareTestClient

api = import_module("petrol_station_app.app")
FIXTURES = Path(__file__).parent / "fixtures"
STATION = "签名回归站"


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    monkeypatch.setattr(
        BusinessDatePolicy, "__init__",
        lambda self, today=None: setattr(
            self, "today", today or (lambda: date(2026, 6, 26))
        ),
    )


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    monkeypatch.setattr(AnalyticsQueryService, "warm_v2", lambda *_: None)
    original = StationSettingsService().get()
    StationSettingsService().save(
        {
            **original,
            "stations": list(dict.fromkeys([*original["stations"], STATION])),
            "active_station": STATION,
        }
    )
    with StationAwareTestClient(api.app) as value:
        yield value


def import_orders(client):
    with (FIXTURES / "order_details.xlsx").open("rb") as stream:
        response = client.post(
            "/api/orders/import", files={"files": ("orders.xlsx", stream)}
        )
    assert response.status_code == 200


def seed_history_orders(day: str, orders: list[dict]) -> None:
    """直接写入已支付/已消单且带价档列的油品订单，构造真实的非空历史价档。"""
    database.ensure_runtime_dirs()
    created = f"{day} 00:00:00"
    with database.connect() as connection:
        connection.execute(
            "INSERT INTO order_import_batches(id, filename, file_hash, station_name, stored_path, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                f"hist-{day}-{orders[0]['order_no']}",
                "history.xlsx",
                f"hist-hash-{day}-{orders[0]['order_no']}",
                STATION,
                "history.xlsx",
                created,
            ),
        )
        connection.execute(
            "INSERT INTO business_days(station_name, business_date, status, created_at, updated_at)"
            " VALUES (?, ?, 'confirmed', ?, ?)"
            " ON CONFLICT(station_name, business_date) DO UPDATE SET status = 'confirmed'",
            (STATION, day, created, created),
        )
        day_id = int(
            connection.execute(
                "SELECT id FROM business_days WHERE station_name = ? AND business_date = ?",
                (STATION, day),
            ).fetchone()["id"]
        )
        records = []
        for index, order in enumerate(orders):
            price = float(order["tier_price"])
            volume = float(order["volume"])
            payload = {
                "订单号": order["order_no"],
                "支付时间": f"{day} {9 + index:02d}:30:00",
                "支付方式": "微信",
                "应付金额": round(volume * price, 2),
                "实付金额": round(volume * price, 2),
                "订单状态": "已支付",
                "消单状态": "已消单",
                "枪号": "1号油枪",
                "油号": f"{order['oil']}车用汽油"
                if order["oil"] in ("92#", "95#")
                else "0#车用柴油",
                "油量(升)": volume,
                "本次优惠价(元/升)": price,
                "挂牌价(元/升)": round(price + 0.5, 2),
            }
            records.append(
                (
                    day_id,
                    f"hist-{day}-{orders[0]['order_no']}",
                    "fuel",
                    order["order_no"],
                    payload["支付时间"],
                    json.dumps(payload, ensure_ascii=False),
                    created,
                )
            )
        connection.executemany(
            "INSERT OR IGNORE INTO order_records("
            "business_day_id, import_batch_id, order_type, order_no, payment_time, payload_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            records,
        )


def assemble_fresh(business_date: str):
    workbook = OrderRecordQueryService().load_business_day_workbook(STATION, business_date)
    supplements = ManualSupplementQueryService().supplements_for_business_day(STATION, business_date)
    shift_input = report_service.assemble_report_input(
        business_date,
        STATION,
        "preview",
        workbook,
        None,
        None,
        supplements,
        [],
    )
    return workbook, shift_input


def test_saved_signature_with_nonempty_history_stays_fresh_until_basis_changes(client):
    import_orders(client)
    business_date = "2026-06-25"
    preview_url = f"/api/business-days/{business_date}/report-preview"
    url = f"/api/business-days/{business_date}/supplements/price_detail"

    workbook, shift_input = assemble_fresh(business_date)
    rows_without_history = auto_price_tier_rows(
        workbook, shift_input, shift_input["density"]
    )
    assert rows_without_history, "订单夹具应能产生今日价档行"
    assert all(
        row["previous_volume"] == HISTORY_PENDING for row in rows_without_history
    )
    assert all(row["cumulative_tons"] != HISTORY_PENDING for row in rows_without_history)

    # 取今日最大销量价档，按同价档构造前日历史，使前日销量/累计吨数真实依赖历史价档。
    top = max(rows_without_history, key=lambda row: row["today_volume"])
    seed_history_orders(
        "2026-06-24",
        [
            {
                "order_no": "H-924-1",
                "oil": top["oil"],
                "volume": 400.0,
                "tier_price": top["unit_price"],
            },
            {
                "order_no": "H-924-2",
                "oil": top["oil"],
                "volume": 100.0,
                "tier_price": round(top["unit_price"] + 0.4, 2),
            },
        ],
    )

    workbook, shift_input = assemble_fresh(business_date)
    assert len(shift_input["price_tier_history"]) >= len(rows_without_history) + 2
    rows = auto_price_tier_rows(workbook, shift_input, shift_input["density"])
    history_row = next(
        row
        for row in rows
        if row["oil"] == top["oil"] and row["unit_price"] == top["unit_price"]
    )
    assert history_row["previous_volume"] == 400.0
    assert history_row["cumulative_tons"] != HISTORY_PENDING

    saved = client.put(
        url,
        json={
            "data": {
                "rows": [
                    {
                        "oil": top["oil"],
                        "unit_price": top["unit_price"],
                        "today_volume": 500.0,
                    }
                ],
            }
        },
    )
    assert saved.status_code == 200, saved.text
    signature = saved.json()["supplement"]["data"]["basis_signature"]
    assert len(signature) == 64

    # 依据未变化：反复装配仍与已保存签名一致，不得提示“需复核”。
    for _ in range(2):
        workbook, shift_input = assemble_fresh(business_date)
        fresh = price_detail_freshness(workbook, shift_input)
        assert fresh["price_detail_basis_signature"] == signature
        assert fresh["price_detail_stale"] is False
        assert fresh["warnings"] == []
    preview = client.get(preview_url)
    assert preview.status_code == 200, preview.text
    assert preview.json()["sales"]["meta"]["price_detail_stale"] is False
    assert preview.json()["sales"]["meta"]["price_detail_basis_signature"] == signature

    # 改变历史依据：前日同价档追加一笔订单 → 前日销量与累计变化 → 必须提示复核。
    seed_history_orders(
        "2026-06-24",
        [
            {
                "order_no": "H-924-3",
                "oil": top["oil"],
                "volume": 50.0,
                "tier_price": top["unit_price"],
            },
        ],
    )
    workbook, shift_input = assemble_fresh(business_date)
    stale = price_detail_freshness(workbook, shift_input)
    assert stale["price_detail_basis_signature"] != signature
    assert stale["price_detail_stale"] is True
    assert any("需复核" in warning for warning in stale["warnings"])
    changed_row = next(
        row
        for row in auto_price_tier_rows(workbook, shift_input, shift_input["density"])
        if row["oil"] == top["oil"] and row["unit_price"] == top["unit_price"]
    )
    assert changed_row["previous_volume"] == 450.0
    preview_after = client.get(preview_url)
    assert preview_after.status_code == 200, preview_after.text
    assert preview_after.json()["sales"]["meta"]["price_detail_stale"] is True

    # 重新保存后签名与依据重新对齐，恢复新鲜。
    assert (
        client.put(
            url,
            json={
                "reason": "重新核对快报价档",
                "expected_revision": 1,
                "data": {
                    "rows": [
                        {
                            "oil": top["oil"],
                            "unit_price": top["unit_price"],
                            "today_volume": 500.0,
                        }
                    ],
                }
            },
        ).status_code
        == 200
    )
    workbook, shift_input = assemble_fresh(business_date)
    assert price_detail_freshness(workbook, shift_input)["price_detail_stale"] is False


def test_price_detail_without_basis_signature_conservatively_requires_review(client):
    # 防御性用例：直接写入库中的快报记录可能没有依据签名，保守提示复核即可，
    # 与任何历史兼容无关。
    import_orders(client)
    business_date = "2026-06-25"
    ManualSupplementWriteService().save(
        business_date,
        "price_detail",
        {"rows": [{"oil": "92#", "unit_price": 6.4, "today_volume": 500.0}]},
        recorded_by="",
        reason="",
        station_name=STATION,
        expected_revision=None,
    )
    workbook, shift_input = assemble_fresh(business_date)
    fresh = price_detail_freshness(workbook, shift_input)
    assert fresh["price_detail_stale"] is True
    assert any("需复核" in warning for warning in fresh["warnings"])
    assert shift_input["price_detail_rows"][0]["today_volume"] == 500.0
    preview = client.get(f"/api/business-days/{business_date}/report-preview")
    assert preview.status_code == 200, preview.text
    assert preview.json()["sales"]["meta"]["price_detail_stale"] is True
