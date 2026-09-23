"""导入性能优化的行为与回归测试。

覆盖：
- 向量化行校验/业务日识别与历史标量口径逐格一致（含随机属性对照）；
- 大 frame 上行校验与业务日识别的耗时上界（防止回退到逐行慢路径）；
- 预览解析缓存的命中/淘汰/清空与确认导入的复用、哈希不符时回退重解析。
"""
from __future__ import annotations

import math
import random
import time
from datetime import date, datetime, timedelta
from uuid import uuid4

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app import database, parser, smart_import, smart_import_workflow_service
from petrol_station_app.app import app
from petrol_station_app.business_days import (
    business_date_for,
    order_workbook_business_date_counts,
)
from petrol_station_app.models import OrderWorkbook

client = TestClient(app)


FUEL_COLUMNS = ["订单号", "支付时间", "支付方式", "应付金额", "实付金额", "订单状态", "枪号", "油号", "油量(升)", "优惠金额", "积分抵扣"]


def _scalar_is_blank(value) -> bool:
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return not str(value).strip()


def _scalar_finite(value) -> bool:
    if _scalar_is_blank(value) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _reference_row_content_errors(label, frame):
    """历史标量实现的逐行校验（对照基准）。"""
    errors, row_errors = [], []
    for index, row in frame.iterrows():
        excel_row = int(index) + 2 if isinstance(index, int) else str(index)
        current = []

        def add(message):
            errors.append(message)
            current.append(message)

        for column in parser.REQUIRED_TEXT_COLUMNS.get(label, ()):
            if column in frame.columns and _scalar_is_blank(row[column]):
                add(f"{label} sheet 第 {excel_row} 行的{column}为空")
        for column in parser.REQUIRED_NUMERIC_COLUMNS.get(label, ()):
            if column in frame.columns and not _scalar_finite(row[column]):
                add(f"{label} sheet 第 {excel_row} 行的{column}不是有限数值：{row[column]!r}")
        for column in parser.OPTIONAL_NUMERIC_COLUMNS:
            if column in frame.columns and column not in parser.REQUIRED_NUMERIC_COLUMNS.get(label, ()):
                value = row[column]
                optional_missing = _scalar_is_blank(value) or str(value).strip() == "-"
                if not optional_missing and not _scalar_finite(value):
                    add(f"{label} sheet 第 {excel_row} 行的{column}不是有限数值：{value!r}")
        if "支付时间" in frame.columns and not _scalar_is_blank(row["支付时间"]):
            if pd.isna(pd.to_datetime(row["支付时间"], errors="coerce")):
                add(f"{label} sheet 第 {excel_row} 行的支付时间无法解析：{row['支付时间']!r}")
        if label == "油品" and "油量(升)" in frame.columns and _scalar_finite(row["油量(升)"]):
            if float(row["油量(升)"]) < 0:
                add(f"{label} sheet 第 {excel_row} 行的油量(升)不能为负数：{row['油量(升)']!r}")
        if current:
            row_errors.append({"sheet": label, "excel_row": excel_row, "row_index": int(index), "errors": current})
    return errors, row_errors


def _random_fuel_frame(rows: int, seed: int) -> pd.DataFrame:
    rng = random.Random(seed)
    base = datetime(2026, 8, 15, 9, 0, 0)
    frame = pd.DataFrame({
        "订单号": [f"F{index:06d}" for index in range(rows)],
        "支付时间": [(base + timedelta(minutes=index % 480)).strftime("%Y-%m-%d %H:%M:%S") for index in range(rows)],
        "支付方式": ["微信"] * rows,
        "应付金额": [round(rng.uniform(50, 500), 2) for _ in range(rows)],
        "实付金额": [round(rng.uniform(50, 500), 2) for _ in range(rows)],
        "订单状态": ["已支付"] * rows,
        "枪号": [str(index % 6 + 1) for index in range(rows)],
        "油号": ["92#"] * rows,
        "油量(升)": [round(rng.uniform(5, 60), 2) for _ in range(rows)],
        "优惠金额": [0.0] * rows,
        "积分抵扣": ["-"] * rows,
    })
    # 注入各种边界错误
    frame.loc[1, "订单号"] = ""
    frame.loc[2, "支付方式"] = "  "
    frame.loc[3, "应付金额"] = float("nan")
    frame.loc[4, "实付金额"] = "abc"
    frame.loc[5, "优惠金额"] = "x"
    frame.loc[6, "积分抵扣"] = "-"
    frame.loc[7, "支付时间"] = "not-a-date"
    frame.loc[8, "油量(升)"] = -0.5
    frame.loc[9, ["订单号", "支付方式", "应付金额", "支付时间"]] = ["", "", "bad", "bad"]
    return frame


@pytest.mark.parametrize("seed", [7, 99])
def test_vectorized_row_content_errors_matches_scalar_reference(seed):
    frame = _random_fuel_frame(300, seed)
    expected = _reference_row_content_errors("油品", frame)
    actual = parser._row_content_errors("油品", frame)
    assert actual == expected


def test_vectorized_row_content_errors_clean_frame_is_empty():
    frame = _random_fuel_frame(500, 3)
    # 去掉全部注入错误：从原始生成规则重建一个干净 frame
    clean = frame.copy()
    clean["订单号"] = [f"F{index:06d}" for index in range(len(clean))]
    clean["支付方式"] = "微信"
    clean["应付金额"] = 100.0
    clean["实付金额"] = 100.0
    clean["优惠金额"] = 0.0
    clean["积分抵扣"] = "-"
    clean["支付时间"] = "2026-08-15 09:00:00"
    clean["油量(升)"] = 20.0
    assert parser._row_content_errors("油品", clean) == ([], [])


def test_row_content_errors_large_frame_stays_vectorized():
    frame = _random_fuel_frame(8000, 11)
    started = time.perf_counter()
    errors, _row_errors = parser._row_content_errors("油品", frame)
    elapsed = time.perf_counter() - started
    assert errors  # 注入的错误仍然全部报出
    assert elapsed < 1.0, f"行校验疑似退回逐行慢路径：{elapsed:.2f}s"


def _reference_counts(workbook, boundary):
    from collections import Counter
    counts = Counter()
    for frame in (workbook.fuel, workbook.recharge, workbook.store):
        if frame.empty:
            continue
        counts.update(business_date_for(value, boundary) for value in frame["支付时间"])
    return dict(sorted(counts.items()))


def test_vectorized_business_date_counts_matches_scalar_reference():
    rng = random.Random(5)
    start = datetime(2026, 8, 14, 6, 0, 0)
    times = [
        (start + timedelta(minutes=rng.randint(0, 3600))).strftime("%Y-%m-%d %H:%M:%S")
        for _ in range(500)
    ]
    for boundary in ("08:00", "07:30", None):
        workbook = OrderWorkbook(
            path="x",
            fuel=pd.DataFrame({"支付时间": times}),
            recharge=pd.DataFrame(columns=["支付时间"]),
            store=pd.DataFrame(columns=["支付时间"]),
            sheet_names=["油品"],
        )
        assert order_workbook_business_date_counts(workbook, boundary) == _reference_counts(workbook, boundary)


def test_business_date_counts_large_frame_stays_vectorized():
    start = datetime(2026, 8, 14, 6, 0, 0)
    times = pd.Series([
        (start + timedelta(minutes=index % 3000)).strftime("%Y-%m-%d %H:%M:%S")
        for index in range(20000)
    ])
    workbook = OrderWorkbook(
        path="x",
        fuel=pd.DataFrame({"支付时间": times}),
        recharge=pd.DataFrame(columns=["支付时间"]),
        store=pd.DataFrame(columns=["支付时间"]),
        sheet_names=["油品"],
    )
    started = time.perf_counter()
    counts = order_workbook_business_date_counts(workbook, "08:00")
    elapsed = time.perf_counter() - started
    assert sum(counts.values()) == 20000
    assert elapsed < 0.7, f"业务日识别疑似退回逐行慢路径：{elapsed:.2f}s"


def test_business_date_counts_rejects_unparseable_time():
    workbook = OrderWorkbook(
        path="x",
        fuel=pd.DataFrame({"支付时间": ["2026-08-15 09:00:00", "bad-date"]}),
        recharge=pd.DataFrame(columns=["支付时间"]),
        store=pd.DataFrame(columns=["支付时间"]),
        sheet_names=["油品"],
    )
    with pytest.raises(ValueError, match="无法识别支付时间"):
        order_workbook_business_date_counts(workbook, "08:00")


def test_parse_cache_hit_miss_eviction_and_clear():
    parser.clear_order_workbook_parse_cache()
    frame = pd.DataFrame({"订单号": ["A"], "支付时间": ["2026-08-15 09:00:00"]})
    workbook = OrderWorkbook(path="x", fuel=frame, recharge=frame, store=frame, sheet_names=[])
    validation = parser.ValidationResult(ok=True, errors=[], warnings=[])

    assert parser.get_cached_order_workbook_parse("nope") is None
    parser.cache_order_workbook_parse("hash-1", validation, workbook)
    assert parser.get_cached_order_workbook_parse("hash-1") == (validation, workbook)

    for index in range(parser._WORKBOOK_PARSE_CACHE_LIMIT):
        parser.cache_order_workbook_parse(f"hash-{2 + index}", validation, workbook)
    # 超过容量后最早插入的条目被淘汰
    assert parser.get_cached_order_workbook_parse("hash-1") is None
    assert parser.get_cached_order_workbook_parse("hash-2") is not None

    parser.clear_order_workbook_parse_cache()
    assert parser.get_cached_order_workbook_parse("hash-2") is None


def _order_upload_bytes(day: str, fuel_rows: int) -> bytes:
    import io

    fuel = pd.DataFrame([
        {
            "订单号": f"F-{day}-{index}", "支付时间": f"{day} 09:{index % 60:02d}:00",
            "支付方式": "微信", "应付金额": 10, "实付金额": 10, "订单状态": "已支付",
            "枪号": 1, "油号": "92#", "油量(升)": 2,
        }
        for index in range(fuel_rows)
    ])
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        pd.DataFrame(columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"]).to_excel(
            writer, sheet_name="加油卡充值", index=False
        )
    return out.getvalue()


def _preview_and_commit(station: str, content: bytes) -> dict:
    preview_response = client.post(
        "/api/smart-import/preview",
        data={"station": station},
        files=[("files", ("订单.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    )
    assert preview_response.status_code == 200, preview_response.text[:300]
    preview = preview_response.json()
    commit_response = client.post("/api/smart-import/commit", json={
        "preview_id": preview["preview_id"],
        "selections": [{"file_id": item["id"], "selected": True} for item in preview["files"] if item["kind"] == "order"],
    })
    assert commit_response.status_code == 200, commit_response.text[:300]
    return commit_response.json()


def _count_inspect_calls(monkeypatch) -> dict:
    """统计所有命名空间下 inspect_order_workbook 的实际解析次数。"""
    calls = {"count": 0}
    original = parser.inspect_order_workbook

    def counting_inspect(path):
        calls["count"] += 1
        return original(path)

    monkeypatch.setattr(parser, "inspect_order_workbook", counting_inspect)
    monkeypatch.setattr(smart_import, "inspect_order_workbook", counting_inspect)
    monkeypatch.setattr(smart_import_workflow_service, "inspect_order_workbook", counting_inspect)
    return calls


def test_commit_reuses_preview_parse(monkeypatch):
    parser.clear_order_workbook_parse_cache()
    calls = _count_inspect_calls(monkeypatch)

    station = f"缓存复用-{uuid4().hex}"
    result = _preview_and_commit(station, _order_upload_bytes("2026-08-20", 5))
    assert result["imported_count"] == 1
    # 预览解析一次；确认导入命中缓存，不再重复解析。
    assert calls["count"] == 1


def test_commit_reparses_when_staged_content_changed(monkeypatch):
    parser.clear_order_workbook_parse_cache()
    calls = _count_inspect_calls(monkeypatch)

    station = f"缓存回退-{uuid4().hex}"
    content = _order_upload_bytes("2026-08-21", 3)
    preview_response = client.post(
        "/api/smart-import/preview",
        data={"station": station},
        files=[("files", ("订单.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    )
    assert preview_response.status_code == 200, preview_response.text[:300]
    preview = preview_response.json()

    # 篡改暂存文件内容：哈希与清单不再一致，缓存必须被拒绝并回退重解析。
    from petrol_station_app.smart_import import staged_path, load_preview

    root, manifest = load_preview(preview["preview_id"])
    target = staged_path(root, manifest["files"][0])
    modified = _order_upload_bytes("2026-08-21", 6)
    target.write_bytes(modified)

    commit_response = client.post("/api/smart-import/commit", json={
        "preview_id": preview["preview_id"],
        "selections": [{"file_id": item["id"], "selected": True} for item in preview["files"] if item["kind"] == "order"],
    })
    assert commit_response.status_code == 200, commit_response.text[:300]
    assert calls["count"] == 2

    with database.connect() as connection:
        persisted = connection.execute(
            "SELECT COUNT(*) FROM order_records r JOIN business_days d ON d.id = r.business_day_id"
            " WHERE d.station_name = ?",
            (station,),
        ).fetchone()[0]
    # 重解析读取的是篡改后的 6 行内容，而不是缓存中的 3 行。
    assert persisted == 6
