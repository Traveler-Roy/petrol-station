"""F02：旧 `upload_id` 出报入口必须退役或统一，不能绕过站点/日期/模式门槛。

审查复现：B 站无订单，传旧 `upload_id` 且 `mode=formal`，旧分支仍返回 200 并
在 B 站登记报表。`upload_batches` 无站点字段、无文件哈希，无法证明归属，
因此该入口退役，返回明确错误，不猜站点。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app import paths
from petrol_station_app.app import app
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.operation_log_repository import OperationLogService
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.report_batch_query_service import ReportBatchQueryService
from petrol_station_app.station_settings_service import StationSettingsService

from station_client import StationAwareTestClient

# 显式携带当前活动站点（站点乙）的头，模拟真实前端，验证旧入口本身是否被退役；
# “缺站点标识”路径由 F01 覆盖。
client = StationAwareTestClient(app)

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    monkeypatch.setattr(BusinessDatePolicy, "__init__", lambda self, today=None: setattr(self, "today", today or (lambda: date(2026, 6, 26))))
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _workbook(tag: str) -> OrderWorkbook:
    return OrderWorkbook(
        path="source.xlsx",
        fuel=pd.DataFrame([{"订单号": f"F-{tag}", "支付时间": "2026-06-25 08:10:00", "油量(升)": 20, "油号": "92#"}]),
        recharge=pd.DataFrame([{"订单号": f"R-{tag}", "支付时间": "2026-06-25 08:20:00", "实付金额": 100}]),
        store=pd.DataFrame([{"订单号": f"S-{tag}", "支付时间": "2026-06-25 08:30:00", "商品名称": "纸抽", "数量": 1}]),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )


def test_legacy_upload_id_generate_is_retired(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    OrderImportWorkflowService().record("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook("A1")}, "站点甲")
    original = StationSettingsService().get()
    StationSettingsService().save({
        **original,
        "stations": [*original["stations"], "站点甲", "站点乙"],
        "active_station": "站点乙",
    })
    OperationLogService().add("station_settings_saved", "站点配置已保存")

    with (FIXTURES / "order_details.xlsx").open("rb") as stream:
        validated = client.post("/api/orders/validate", files={"file": ("legacy.xlsx", stream, XLSX_MIME)})
    assert validated.status_code == 200
    upload_id = validated.json()["upload_id"]

    before = ReportBatchQueryService().history("站点乙")
    response = client.post("/api/reports/generate", json={"upload_id": upload_id, "mode": "formal"})
    assert response.status_code == 410, response.text
    assert "停用" in response.json()["detail"] or "重新生成" in response.json()["detail"]
    assert ReportBatchQueryService().history("站点乙") == before, "退役入口不得登记任何报表批次"


def test_legacy_upload_id_generate_unknown_id_still_404():
    response = client.post("/api/reports/generate", json={"upload_id": "does-not-exist"})
    assert response.status_code == 404
