from pathlib import Path


from frontend_sources import controller_source

APP_JS = controller_source()
INDEX_HTML = (Path(__file__).parents[1] / "src/petrol_station_app/static/index.html").read_text(encoding="utf-8")

def _function_body(name: str, following: str) -> str:
    start = APP_JS.index(f"async function {name}")
    end = APP_JS.index(f"\nexport async function {following}", start)
    return APP_JS[start:end]


def test_successful_settings_save_refreshes_the_persisted_operation_log():
    body = _function_body("saveStationSettings", "discardStationSettings")

    assert body.index('await fetchJson("/api/settings/station"') < body.index("renderStationSettings(response.settings)")
    assert body.index("renderStationSettings(response.settings)") < body.index("await loadOperationLogs()")


def test_station_switch_refreshes_the_list_and_log_after_accepting_server_state():
    body = APP_JS.split("async function switchActiveStation", 1)[1].split(
        "async function loadDashboardDay", 1
    )[0]

    accepted = body.index("renderStationSettings(response.settings)")
    list_refresh = body.index("const stationListRefresh = loadStationList()")
    log_refresh = body.index("const operationLogRefresh = loadOperationLogs()")
    assert accepted < list_refresh < log_refresh
    assert "const stationListReady = await stationListRefresh" in body
    assert "已切换到站点 ${name}，但站点列表刷新失败，请手动刷新页面。" in body
    assert "站点切换失败：${error.message}" in body


def test_station_list_drops_late_responses_and_uses_the_current_settings_state():
    body = _function_body("loadStationList", "addStation")

    assert "const requestEpoch = ++settingsState.stationListRequestEpoch;" in body
    assert "if (requestEpoch !== settingsState.stationListRequestEpoch) return false;" in body
    assert "active: activeStation ? row.station_name === activeStation" in body


def test_older_switch_intent_stops_after_a_newer_selection_arrives():
    body = APP_JS.split("async function switchActiveStation", 1)[1].split(
        "async function loadDashboardDay", 1
    )[0]

    assert "const intentEpoch = ++shellState.stationSwitchIntentEpoch;" in body
    guard = body.index("const navigationAllowed = await guardPreviewNavigation()")
    assert body.index("if (intentEpoch !== shellState.stationSwitchIntentEpoch) return;", guard) > guard
    cancel = body.index("await cancelSmartImportPreview()", guard)
    assert body.index("if (intentEpoch !== shellState.stationSwitchIntentEpoch) return;", cancel) > cancel


def test_served_app_bundle_uses_content_hash_cache_key():
    import re

    from petrol_station_app.static_assets import asset_version

    static_dir = Path(__file__).parents[1] / "src" / "petrol_station_app" / "static"
    references = re.findall(
        r'(?:src|href)="/([A-Za-z0-9._/-]+\.(?:js|css))\?v=([0-9a-f]{12})"',
        INDEX_HTML,
    )

    assert "20260925-lookup-detail-jump1" not in INDEX_HTML
    assets = re.findall(r'(?:src|href)="/([\w./-]+\.(?:js|css))(?:\?[^"]*)?"', INDEX_HTML)
    assert {'app.js','app.css','styles.css'} <= set(assets)
    assert [name for name, _ in references] == assets
    for name, version in references:
        asset = static_dir / name
        assert asset.is_file(), f"index.html 引用的资源未打包: {name}"
        assert asset_version(asset.read_bytes()) == version, f"{name} 的缓存键与文件内容不匹配"
