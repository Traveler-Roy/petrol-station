import json
import sqlite3

from petrol_station_app.customer_metrics_service import CustomerMetricsService
from petrol_station_app.customer_identity_repository import IDENTITY_SCHEMA


def _connect(database):
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    return connection


def _create_schema(database):
    with _connect(database) as connection:
        connection.executescript(IDENTITY_SCHEMA)
        connection.executescript(
            """
            CREATE TABLE business_days(
                id INTEGER PRIMARY KEY,
                station_name TEXT NOT NULL,
                business_date TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE order_records(
                id INTEGER PRIMARY KEY,
                business_day_id INTEGER NOT NULL,
                order_type TEXT NOT NULL,
                payment_time TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            CREATE TABLE customer_daily_metrics(
                station_name TEXT NOT NULL,
                business_date TEXT NOT NULL,
                customer_id TEXT NOT NULL,
                order_count INTEGER NOT NULL DEFAULT 0,
                paid_amount REAL NOT NULL DEFAULT 0,
                volume_liters REAL NOT NULL DEFAULT 0,
                max_order_amount REAL NOT NULL DEFAULT 0,
                first_payment_time TEXT NOT NULL DEFAULT '',
                last_payment_time TEXT NOT NULL DEFAULT '',
                latest_phone TEXT NOT NULL DEFAULT '',
                latest_card TEXT NOT NULL DEFAULT '',
                latest_plate TEXT NOT NULL DEFAULT '',
                PRIMARY KEY(station_name, business_date, customer_id)
            );
            CREATE TABLE customer_intelligence_state(
                station_name TEXT PRIMARY KEY,
                source_signature TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT ''
            );
            """
        )


def _payload(customer_id, paid, volume, *, phone="", card="", plate="", cancelled=False):
    return json.dumps(
        {
            "客户子编号": customer_id,
            "实付金额": paid,
            "油量(升)": volume,
            "手机号": phone,
            "加油卡号": card,
            "客户车牌号": plate,
            "订单状态": "已取消" if cancelled else "已支付",
            "消单状态": "未消单" if cancelled else "已消单",
        },
        ensure_ascii=False,
    )


def _seed(database):
    with _connect(database) as connection:
        connection.execute(
            "INSERT INTO business_days VALUES (1, '站点甲', '2026-09-14', '2026-09-14 23:00:00')"
        )
        connection.execute(
            "INSERT INTO business_days VALUES (2, '站点甲', '2026-09-15', '2026-09-15 23:00:00')"
        )
        connection.executemany(
            "INSERT INTO order_records VALUES (?, ?, 'fuel', ?, ?)",
            [
                (1, 1, "2026-09-14 08:00:00", _payload("C-1", "20", "10", phone="13800000000")),
                (2, 1, "2026-09-14 09:00:00", _payload("C-1", 30, 12, phone="13800000000", card="CARD-1", plate="A12345")),
                (3, 1, "2026-09-14 10:00:00", _payload("C-ignored", 999, 99, cancelled=True)),
                (4, 2, "2026-09-15 11:00:00", _payload("C-2", 40, 20, phone="13900000000")),
            ],
        )


def _service(database):
    return CustomerMetricsService(
        lambda: _connect(database),
        lambda: "2026-09-15 12:00:00",
    )


def test_refresh_aggregates_effective_orders_and_incrementally_replaces_affected_days(tmp_path):
    database = tmp_path / "customer-metrics.db"
    _create_schema(database)
    _seed(database)

    service = _service(database)
    service.refresh("站点甲")

    assert [{k: v for k, v in row.items() if k not in {"customer_key", "identity_status", "manually_excluded", "exclusion_reason", "suspected_platform", "platform_reason", "identity_verified"}} for row in service.daily_metrics("站点甲", "2026-09-14")] == [
        {
            "station_name": "站点甲",
            "business_date": "2026-09-14",
            "customer_id": "C-1",
            "order_count": 2,
            "paid_amount": 50.0,
            "volume_liters": 22.0,
            "max_order_amount": 30.0,
            "first_payment_time": "2026-09-14 08:00:00",
            "last_payment_time": "2026-09-14 09:00:00",
            "latest_phone": "13800000000",
            "latest_card": "CARD-1",
            "latest_plate": "A12345",
        }
    ]

    with _connect(database) as connection:
        connection.execute("DELETE FROM order_records WHERE id = 4")
        connection.execute(
            "INSERT INTO order_records VALUES (5, 2, 'fuel', ?, ?)",
            ("2026-09-15 12:00:00", _payload("C-2", 60, 30, phone="13900000000")),
        )
    service.refresh("站点甲", ["2026-09-15"])

    metrics = service.daily_metrics("站点甲")
    assert [(row["business_date"], row["customer_id"], row["paid_amount"]) for row in metrics] == [
        ("2026-09-14", "C-1", 50.0),
        ("2026-09-15", "C-2", 60.0),
    ]


def test_daily_metrics_self_heals_and_refresh_in_connection_does_not_commit(tmp_path):
    database = tmp_path / "customer-metrics-transaction.db"
    _create_schema(database)
    _seed(database)
    service = _service(database)

    connection = _connect(database)
    service.refresh_in_connection(connection, "站点甲", ["2026-09-14"])
    connection.rollback()
    connection.close()
    with _connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM customer_daily_metrics_v2").fetchone()[0] == 0

    metrics = service.daily_metrics("站点甲")
    assert len(metrics) == 2
    with _connect(database) as connection:
        connection.execute(
            "INSERT INTO order_records VALUES (5, 2, 'fuel', ?, ?)",
            ("2026-09-15 12:00:00", _payload("C-3", 80, 40, phone="13700000000")),
        )
    assert {row["customer_id"] for row in service.daily_metrics("站点甲")} == {"C-1", "C-2", "C-3"}


def test_old_status_rule_cache_rebuilds_without_changing_source_orders(tmp_path):
    from petrol_station_app.order_status import ORDER_STATUS_RULE_VERSION
    database = tmp_path / "customer-status-rule.db"
    _create_schema(database)
    _seed(database)
    refunded = json.loads(_payload("C-1", 90, 9, phone="13800000000"))
    refunded["订单状态"] = "已退款"
    paid = json.loads(_payload("C-1", 10, 1, phone="13800000000"))
    paid["消单状态"] = "未消单"
    with _connect(database) as connection:
        connection.executemany("INSERT INTO order_records VALUES (?,1,'fuel',?,?)", [
            (5, "2026-09-14 12:00:00", json.dumps(refunded)),
            (6, "2026-09-14 13:00:00", json.dumps(paid)),
        ])
        before = [tuple(row) for row in connection.execute("SELECT * FROM order_records ORDER BY id")]
    old = _service(database)
    old.is_effective_fuel_payload = lambda row: row.get("订单状态") in ("已支付", "已退款")
    old.refresh("站点甲")
    with _connect(database) as connection:
        connection.execute("UPDATE customer_intelligence_state SET source_signature=replace(source_signature,?, '')",
                           (ORDER_STATUS_RULE_VERSION + ":",))
    current = _service(database).daily_metrics("站点甲")
    customer = next(row for row in current if row["customer_id"] == "C-1")
    assert customer["paid_amount"] == 60 and customer["order_count"] == 3
    with _connect(database) as connection:
        assert before == [tuple(row) for row in connection.execute("SELECT * FROM order_records ORDER BY id")]
