from pathlib import Path

from fastapi.testclient import TestClient

from petrol_station_app.order_import_workflow_service import OrderConflictError, OrderImportWorkflowService


FIXTURES = Path(__file__).parent / "fixtures"


def test_order_import_conflict_returns_structured_409_without_silent_ignore(tmp_path, monkeypatch):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "app"))
    import petrol_station_app.app as app_module

    conflict = {
        "business_date": "2026-06-25",
        "order_type": "fuel",
        "order_no": "001",
        "differences": [{"field": "实付金额", "existing": 70, "incoming": 99}],
    }

    def reject(*args, **kwargs):
        raise OrderConflictError([conflict])

    monkeypatch.setattr(OrderImportWorkflowService, "record", reject)
    with (FIXTURES / "order_details.xlsx").open("rb") as stream:
        response = TestClient(app_module.app).post(
            "/api/orders/import",
            files=[("files", ("conflict.xlsx", stream, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )

    assert response.status_code == 409
    assert response.json()["detail"] == {
        "code": "order_conflict",
        "message": "订单号与已保存记录相同，但内容不同；本次未覆盖或忽略。",
        "conflicts": [conflict],
        "impact": {
            "replacement_orders": 1,
            "business_dates": ["2026-06-25"],
            "report_batches_to_invalidate": 0,
        },
    }


def test_order_controlled_replacement_requires_reason_and_impact_confirmation(tmp_path, monkeypatch):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "app"))
    import petrol_station_app.app as app_module

    with (FIXTURES / "order_details.xlsx").open("rb") as stream:
        response = TestClient(app_module.app).post(
            "/api/orders/import",
            data={"replace_order_conflicts": "true", "replacement_reason": "已复核"},
            files=[("files", ("conflict.xlsx", stream, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )
    assert response.status_code == 422
    assert response.json()["detail"] == "受控替换必须确认影响并填写替换原因。"
