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
                station = str(StationSettingsService().get().get("active_station") or "")
            except Exception:
                station = ""
            if station:
                headers["X-Station"] = quote(station, safe="")
        if headers:
            kwargs["headers"] = headers
        return super().request(method, url, **kwargs)
