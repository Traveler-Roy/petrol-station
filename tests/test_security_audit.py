from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from petrol_station_app import security, storage


STATION = "审计测试站"


@pytest.fixture(autouse=True)
def clean_security_state():
    storage.ensure_runtime_dirs()
    with storage.connect() as connection:
        connection.execute("DELETE FROM station_pin_credentials")
        connection.execute("DELETE FROM security_audit_events")
    security.clear_in_memory_state()
    yield
    security.clear_in_memory_state()


def insert_old_event(days_old: int, action: str = "phone_reveal") -> None:
    created_at = (datetime.now() - timedelta(days=days_old)).isoformat(timespec="microseconds")
    with storage.connect() as connection:
        connection.execute(
            """
            INSERT INTO security_audit_events(created_at, actor, station_name, customer_business_id, action, result)
            VALUES (?, 'station_manager', ?, 'C001', ?, 'success')
            """,
            (created_at, STATION, action),
        )


def test_audit_columns_have_no_free_text_or_secret_fields():
    with storage.connect() as connection:
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(security_audit_events)").fetchall()
        }
    assert columns == {"id", "created_at", "actor", "station_name", "customer_business_id", "action", "result"}


def test_record_and_query_audit_event():
    security.record_audit(
        actor="station_manager",
        station_name=STATION,
        action="pin_verify",
        result="success",
        customer_business_id="C001",
    )

    events = security.audit_events()
    assert len(events) == 1
    event = events[0]
    assert event["actor"] == "station_manager"
    assert event["station_name"] == STATION
    assert event["action"] == "pin_verify"
    assert event["result"] == "success"
    assert event["customer_business_id"] == "C001"
    assert event["created_at"]


def test_retention_cleanup_removes_events_older_than_one_year():
    security.record_audit(actor="station_manager", station_name=STATION, action="pin_setup", result="success")
    insert_old_event(days_old=security.AUDIT_RETENTION_DAYS + 30)

    deleted = security.cleanup_audit_retention()

    assert deleted == 1
    events = security.audit_events()
    assert len(events) == 1
    assert events[0]["action"] == "pin_setup"


def test_write_triggers_low_frequency_cleanup(monkeypatch):
    insert_old_event(days_old=security.AUDIT_RETENTION_DAYS + 30)
    monkeypatch.setattr(security, "_last_cleanup_check", 0.0)

    security.record_audit(actor="local_admin", station_name=STATION, action="pin_reset", result="success")

    actions = [event["action"] for event in security.audit_events()]
    assert actions == ["pin_reset"], "写入时应低频清理超期审计"


def test_pin_flows_are_audited_without_secrets():
    security.setup_pin("123456", STATION)
    with pytest.raises(security.PinInvalidError):
        security.verify_pin("000000", STATION)
    security.verify_pin("123456", STATION)
    admin_token = security.issue_local_admin_token()
    security.reset_pin(admin_token, STATION, STATION)

    events = security.audit_events()
    pairs = [(event["action"], event["result"]) for event in events]
    assert ("pin_setup", "success") in pairs
    assert ("pin_verify", "denied") in pairs
    assert ("pin_verify", "success") in pairs
    assert ("pin_reset", "success") in pairs
    reset_event = next(event for event in events if event["action"] == "pin_reset")
    assert reset_event["actor"] == "local_admin"

    dump = json.dumps(events, ensure_ascii=False)
    assert "123456" not in dump
    assert "000000" not in dump
    assert admin_token not in dump
