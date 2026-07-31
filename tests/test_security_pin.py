from __future__ import annotations

import re

import pytest

from petrol_station_app import security, storage


STATION = "PIN单元测试站"


@pytest.fixture(autouse=True)
def clean_security_state():
    storage.ensure_runtime_dirs()
    with storage.connect() as connection:
        connection.execute("DELETE FROM station_pin_credentials")
        connection.execute("DELETE FROM security_audit_events")
    security.clear_in_memory_state()
    yield
    security.clear_in_memory_state()


def credential_row() -> dict | None:
    with storage.connect() as connection:
        row = connection.execute("SELECT * FROM station_pin_credentials WHERE id = 1").fetchone()
        return dict(row) if row else None


def test_setup_pin_stores_pbkdf2_digest_not_plaintext():
    security.setup_pin("123456", STATION)

    row = credential_row()
    assert row is not None
    assert re.fullmatch(r"[0-9a-f]{64}", row["pin_hash"])
    assert re.fullmatch(r"[0-9a-f]{32}", row["salt"])
    assert row["iterations"] == security.PBKDF2_ITERATIONS
    assert row["credential_version"] == 1
    assert "123456" not in "".join(str(value) for value in row.values())
    status = security.pin_status()
    assert status["configured"] is True
    assert status["locked"] is False


def test_setup_pin_rejects_invalid_format():
    for bad in ["", "12345", "1234567", "abcdef", "12 34 6", "１２３４５６"]:
        with pytest.raises(security.PinFormatError):
            security.setup_pin(bad, STATION)
    assert security.pin_status()["configured"] is False


def test_setup_pin_twice_is_rejected():
    security.setup_pin("123456", STATION)
    with pytest.raises(security.PinAlreadyConfiguredError):
        security.setup_pin("654321", STATION)
    assert security.verify_pin("123456", STATION)["token"]


def test_verify_without_setup_raises():
    with pytest.raises(security.PinNotConfiguredError):
        security.verify_pin("123456", STATION)


def test_verify_success_issues_token_and_resets_failures():
    security.setup_pin("123456", STATION)
    with pytest.raises(security.PinInvalidError):
        security.verify_pin("000000", STATION)

    result = security.verify_pin("123456", STATION)

    assert result["token"]
    assert result["expires_in"] == security.TOKEN_TTL_SECONDS
    assert security.validate_authorization(result["token"], STATION) is True
    assert credential_row()["failed_attempts"] == 0


def test_wrong_pin_counts_failures_and_locks_after_max():
    security.setup_pin("123456", STATION)

    for expected_remaining in [4, 3, 2, 1]:
        with pytest.raises(security.PinInvalidError) as excinfo:
            security.verify_pin("000000", STATION)
        assert excinfo.value.remaining_attempts == expected_remaining
        assert security.pin_status()["locked"] is False

    with pytest.raises(security.PinLockedError):
        security.verify_pin("000000", STATION)
    status = security.pin_status()
    assert status["locked"] is True
    assert status["locked_until"]

    with pytest.raises(security.PinLockedError):
        security.verify_pin("123456", STATION), "锁定期间正确 PIN 也不得通过"


def test_lock_expires_after_duration():
    security.setup_pin("123456", STATION)
    for _ in range(security.MAX_FAILURES):
        with pytest.raises((security.PinInvalidError, security.PinLockedError)):
            security.verify_pin("000000", STATION)
    with storage.connect() as connection:
        connection.execute("UPDATE station_pin_credentials SET locked_until = '2000-01-01 00:00:00' WHERE id = 1")

    result = security.verify_pin("123456", STATION)

    assert result["token"]
    row = credential_row()
    assert row["failed_attempts"] == 0
    assert row["locked_until"] == ""


def test_token_expires_after_ttl(monkeypatch):
    security.setup_pin("123456", STATION)
    token = security.verify_pin("123456", STATION)["token"]

    now = security._now()
    monkeypatch.setattr(security, "_now", lambda: now + security.TOKEN_TTL_SECONDS + 1)

    assert security.validate_authorization(token, STATION) is False


def test_token_is_bound_to_station():
    security.setup_pin("123456", STATION)
    token = security.verify_pin("123456", STATION)["token"]

    assert security.validate_authorization(token, "另一个站点") is False
    assert security.validate_authorization(token, STATION) is True


def test_revoke_authorization_invalidates_token():
    security.setup_pin("123456", STATION)
    token = security.verify_pin("123456", STATION)["token"]

    assert security.revoke_authorization(token) is True
    assert security.validate_authorization(token, STATION) is False
    assert security.revoke_authorization(token) is False


def test_admin_reset_requires_confirmation_and_invalidates_everything():
    security.setup_pin("123456", STATION)
    token = security.verify_pin("123456", STATION)["token"]
    admin_token = security.issue_local_admin_token()

    with pytest.raises(security.AdminTokenError):
        security.reset_pin("伪造token", STATION, STATION)
    with pytest.raises(security.StationConfirmationError):
        security.reset_pin(admin_token, "错误的站名", STATION)
    assert security.pin_status()["configured"] is True, "站名确认失败不得重置"

    security.reset_pin(admin_token, STATION, STATION)

    status = security.pin_status()
    assert status["configured"] is False
    assert credential_row()["credential_version"] == 2
    assert security.validate_authorization(token, STATION) is False, "重置后全部授权必须失效"
    with pytest.raises(security.PinNotConfiguredError):
        security.verify_pin("123456", STATION)
    with pytest.raises(security.AdminTokenError):
        security.reset_pin(admin_token, STATION, STATION), "管理 token 一次性，成功后立即失效"


def test_reset_without_existing_pin_still_works():
    admin_token = security.issue_local_admin_token()
    security.reset_pin(admin_token, STATION, STATION)
    assert credential_row()["credential_version"] == 1
