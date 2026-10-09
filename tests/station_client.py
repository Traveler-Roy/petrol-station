"""测试用 HTTP 客户端。

F01 之后，写入类接口要求请求显式携带站点（`X-Station`，percent-encoded）。
真实前端每个标签页都从本地状态附带自己的站点；本客户端模拟该行为，按当前
全局活动站点自动附加头，使既有“单用户新建站点后操作”的测试继续有效。
显式缺失/未知站点的拒绝行为由 `test_station_request_scope.py` 覆盖。
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi.testclient import TestClient

from petrol_station_app.station_settings_service import StationSettingsService


class StationAwareTestClient(TestClient):
    def request(self, method, url, **kwargs):
        headers = dict(kwargs.pop("headers", None) or {})
        if "X-Station" not in headers:
            try:
                station = str((kwargs.get("data") or {}).get("station") or StationSettingsService().get().get("active_station") or "")
            except Exception:
                station = ""
            if station:
                headers["X-Station"] = quote(station, safe="")
        if method.upper() in {"PUT", "POST", "DELETE"} and str(url).startswith("/api/settings/") and "If-Match" not in headers:
            headers["If-Match"] = str(StationSettingsService().snapshot()["revision"])
        if headers:
            kwargs["headers"] = headers
        return super().request(method, url, **kwargs)

    def configure_station_settings(self, *, json):
        """Set up a test through the explicit directory/preference/config APIs."""
        payload = dict(json["settings"])
        current = StationSettingsService().get()
        for name in payload.get("stations", current["stations"]):
            if name not in current["stations"]:
                response = self.post("/api/settings/stations", json={"name": name})
                if response.status_code != 200:
                    return response
        target = payload.get("active_station", current["active_station"])
        if target != current["active_station"]:
            response = self.put("/api/settings/active-station", json={"name": target})
            if response.status_code != 200:
                return response
        # Test setup can omit preexisting stations; removal itself is exercised
        # explicitly by delete tests, never hidden in a business-config PUT.
        payload.pop("stations", None)
        return self.put("/api/settings/station", json={"settings": payload})


def provision_station(name):
    """Explicit directory setup for import fixtures; imports never create stations."""
    from petrol_station_app.station_settings_service import StationSettingsService
    service = StationSettingsService()
    snapshot = service.snapshot()
    if name not in snapshot["settings"]["stations"]:
        service.mutate_configuration("add", name, snapshot["revision"])
