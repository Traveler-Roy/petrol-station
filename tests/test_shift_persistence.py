from pathlib import Path

import pytest

from petrol_station_app import storage


def test_shift_handover_and_takeover_are_persisted(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")

    saved = storage.save_shift_handover(
        "2026-06-25",
        {
            "shift_start": "2026-06-25T08:00",
            "shift_end": "2026-06-26T08:00",
            "handover_leader": "交班人",
            "handover_employee_id": "E-1",
            "gun_rows": [{"oil": "92#", "gun_no": 1, "start_meter": 100, "end_meter": 150, "returned_liters": 2}],
        },
    )

    assert saved["status"] == "handover_pending_takeover"
    reviewed = storage.confirm_shift_takeover(
        "2026-06-25",
        {"takeover_leader": "接班人", "takeover_employee_id": "E-2", "gun_numbers": [1]},
    )

    assert reviewed["status"] == "confirmed"
    assert reviewed["business_day_status"] == "confirmed"
    restored = storage.shift_for_business_day("2026-06-25")
    assert restored["gun_rows"][0]["handover_status"] == "submitted"
    assert restored["gun_rows"][0]["takeover_status"] == "confirmed"
    assert restored["takeover_leader"] == "接班人"


def test_empty_shift_cannot_be_confirmed_by_takeover_request(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")

    reviewed = storage.confirm_shift_takeover(
        "2026-06-25",
        {"takeover_leader": "接班人", "takeover_employee_id": "E-2", "gun_numbers": []},
    )

    assert reviewed["status"] == "draft"
    assert reviewed["gun_rows"] == []


def test_takeover_requires_receiver_name_and_employee_id(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    storage.save_shift_handover(
        "2026-06-25",
        {
            "handover_leader": "交班人",
            "handover_employee_id": "E-1",
            "gun_rows": [{"oil": "92#", "gun_no": 1, "start_meter": 100, "end_meter": 150}],
        },
    )

    with pytest.raises(ValueError, match="接班人和工号"):
        storage.confirm_shift_takeover(
            "2026-06-25",
            {"takeover_leader": "", "takeover_employee_id": "", "gun_numbers": [1]},
        )


def test_takeover_only_confirms_submitted_pending_guns(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    storage.save_shift_draft(
        "2026-06-25",
        {"gun_rows": [{"oil": "92#", "gun_no": 1, "start_meter": 100, "end_meter": 150}]},
    )

    with pytest.raises(ValueError, match="尚未提交交班"):
        storage.confirm_shift_takeover(
            "2026-06-25",
            {"takeover_leader": "接班人", "takeover_employee_id": "E-2", "gun_numbers": [1]},
        )


def test_takeover_can_return_one_gun_to_handover_draft_with_a_reason(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")

    storage.save_shift_handover(
        "2026-06-25",
        {
            "handover_leader": "交班人",
            "handover_employee_id": "E-1",
            "gun_rows": [
                {"oil": "92#", "gun_no": 1, "start_meter": 100, "end_meter": 150},
                {"oil": "92#", "gun_no": 2, "start_meter": 200, "end_meter": 260},
            ],
        },
    )
    storage.confirm_shift_takeover(
        "2026-06-25",
        {"takeover_leader": "接班人", "takeover_employee_id": "E-2", "gun_numbers": [1]},
    )

    returned = storage.return_shift_handover(
        "2026-06-25",
        {
            "takeover_leader": "接班人",
            "takeover_employee_id": "E-2",
            "gun_numbers": [1],
            "return_reason": "油机读数与交班字码不一致",
        },
    )

    guns = {row["gun_no"]: row for row in returned["gun_rows"]}
    assert returned["status"] == "draft"
    assert returned["business_day_status"] == "open"
    assert returned["return_reason"] == "油机读数与交班字码不一致"
    assert guns[1]["handover_status"] == "draft"
    assert guns[1]["takeover_status"] == "returned"
    assert guns[1]["end_meter"] == 150
    assert guns[2]["handover_status"] == "submitted"
    assert guns[2]["takeover_status"] == "pending"


def test_shift_draft_persists_per_gun_and_survives_reload(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")

    saved = storage.save_shift_draft(
        "2026-06-25",
        {
            "shift_start": "2026-06-25T08:00",
            "shift_end": "2026-06-26T08:00",
            "gun_rows": [
                {"oil": "92#", "gun_no": 1, "start_meter": 191707.65, "end_meter": None, "returned_liters": None},
                {"oil": "95#", "gun_no": 13, "start_meter": 266781.54, "end_meter": 267345.64, "returned_liters": 0},
            ],
            "tank_rows": [{"tank_no": 1, "oil": "92#", "opening_liters": 16461, "closing_liters": None}],
        },
    )

    assert saved["status"] == "draft"
    assert saved["business_day_status"] == "open"
    restored = storage.shift_for_business_day("2026-06-25")
    guns = {row["gun_no"]: row for row in restored["gun_rows"]}
    assert guns[1]["start_meter"] == 191707.65
    assert guns[1]["end_meter"] is None
    assert guns[1]["handover_status"] == "draft"
    assert guns[13]["end_meter"] == 267345.64
    assert restored["tank_rows"][0]["opening_liters"] == 16461
    assert restored["tank_rows"][0]["closing_liters"] is None
