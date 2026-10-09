# 可选班报与独立业务日导入 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 订单业务日可明确跳过班报核对并生成订单版报表，同时始终可导入新的订单业务日。

**Architecture:** `business_days` 持久化 `shift_report_mode`，报告批次持久化 `report_basis` 和 `needs_regeneration`。FastAPI 将这些状态返回给原生 JavaScript 状态机；顶部订单导入入口不再受当前工作步骤约束。

**Tech Stack:** Python 3.8、SQLite、FastAPI、原生 JavaScript/CSS、pytest、Node `node:test`、PyInstaller 5.13.2 x86。

---

## 文件与职责

- `src/petrol_station_app/storage.py`：字段迁移、跳过/补传状态、报告批次口径。
- `src/petrol_station_app/app.py`：业务日 API 载荷、跳过端点、订单版报告门槛。
- `src/petrol_station_app/static/workflow-state.js`：订单版业务日状态机。
- `src/petrol_station_app/static/index.html`、`app.js`、`styles.css`：独立导入、跳过确认、订单版看板与补传入口。
- `tests/test_shift_report_storage.py`、`tests/test_workflow_state_ui.mjs`、`tests/test_static_ui.py`：后端、状态机和静态 UI 回归。

### Task 1: 持久化班报模式与报告状态

**Files:**

- Modify: `src/petrol_station_app/storage.py:223-373, 1142-1360, 1942-2005`
- Test: `tests/test_shift_report_storage.py`

- [ ] **Step 1: 写失败测试**

```python
def test_skip_shift_report_persists_and_later_shift_import_clears_it(monkeypatch, tmp_path):
    _configure_runtime(monkeypatch, tmp_path)
    _record_orders("2026-06-25")
    assert storage.skip_shift_report("2026-06-25")["shift_report_mode"] == "skipped"
    assert storage.business_day_state("2026-06-25")["shift_report_mode"] == "skipped"
    storage.record_shift_report_import("shift.xlsx", "shift-hash", REPORT_0625, load_shift_report(REPORT_0625))
    assert storage.business_day_state("2026-06-25")["shift_report_mode"] == "available"

def test_skip_shift_report_requires_orders_and_no_shift(monkeypatch, tmp_path):
    _configure_runtime(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="没有可用订单数据"):
        storage.skip_shift_report("2026-06-25")
```

- [ ] **Step 2: 验证测试失败**

Run: `.venv-check/bin/python -m pytest tests/test_shift_report_storage.py -k 'skip_shift_report' -q`  
Expected: FAIL，因为新存储函数不存在。

- [ ] **Step 3: 最小实现**

在 `ensure_runtime_dirs()` 对旧数据库执行：

```python
if "shift_report_mode" not in business_day_columns:
    connection.execute("ALTER TABLE business_days ADD COLUMN shift_report_mode TEXT NOT NULL DEFAULT 'pending'")
if "report_basis" not in report_batch_columns:
    connection.execute("ALTER TABLE report_batches ADD COLUMN report_basis TEXT NOT NULL DEFAULT 'orders_and_shift'")
if "needs_regeneration" not in report_batch_columns:
    connection.execute("ALTER TABLE report_batches ADD COLUMN needs_regeneration INTEGER NOT NULL DEFAULT 0")
```

新增 `business_day_state()`、`skip_shift_report()`、`set_shift_report_available()` 和 `mark_order_only_reports_for_regeneration()`。跳过函数校验目标站点日期有订单且无班报，重复调用保持幂等；`record_shift_report_import()` 成功时设为 `available` 并标记既有订单版报表失效；删除班报时恢复 `pending`。扩展报告写入与历史查询，返回 `report_basis`、`needs_regeneration`。

- [ ] **Step 4: 验证通过**

Run: `.venv-check/bin/python -m pytest tests/test_shift_report_storage.py -q`  
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/petrol_station_app/storage.py tests/test_shift_report_storage.py
git commit -m "feat: persist optional shift report workflow"
```

### Task 2: API 允许确认后的订单版正式报表

**Files:**

- Modify: `src/petrol_station_app/app.py:221-345, 726-740, 866-950`
- Test: `tests/test_shift_report_storage.py`, `tests/test_api.py`

- [ ] **Step 1: 写失败 API 测试**

```python
def test_order_only_formal_report_requires_skip_then_returns_basis(client):
    _import_orders(client, ORDERS_0625)
    assert client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "formal"}).status_code == 409
    assert client.post("/api/business-days/2026-06-25/skip-shift-report").status_code == 200
    generated = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "formal"})
    assert generated.status_code == 200
    assert generated.json()["report_basis"] == "orders_only"
    assert client.get("/api/business-days/2026-06-25").json()["shift_report_mode"] == "skipped"
```

- [ ] **Step 2: 验证测试失败**

Run: `.venv-check/bin/python -m pytest tests/test_shift_report_storage.py -k 'order_only_formal_report' -q`  
Expected: FAIL，因为端点和响应字段不存在。

- [ ] **Step 3: 最小实现**

新增端点：

```python
@app.post("/api/business-days/{business_date}/skip-shift-report")
def skip_shift_report_endpoint(business_date: str) -> dict:
    try:
        return skip_shift_report(business_date, _active_station())
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
```

`_business_day_payload()` 合并 `business_day_state()`；`_latest_business_day_report()` 返回报告口径和失效状态。正式报告只在班报确认、旧交接确认或 `shift_report_mode == "skipped"` 时通过，跳过时向 `record_business_day_report_batch()` 写入 `report_basis="orders_only"` 并返回该值。

- [ ] **Step 4: 验证通过**

Run: `.venv-check/bin/python -m pytest tests/test_shift_report_storage.py tests/test_api.py -q`  
Expected: PASS。

### Task 3: 前端状态机建模订单版业务日

**Files:**

- Modify: `src/petrol_station_app/static/workflow-state.js`
- Test: `tests/test_workflow_state_ui.mjs`

- [ ] **Step 1: 写失败 Node 测试**

```javascript
test("skipped shift report advances order-only day to report generation", () => {
  const state = loadWorkflow().derive({ summary: {}, shift_report: null, shift_report_mode: "skipped", latest_report: { generated: false, files: {} } });
  assert.equal(state.currentStep, 5);
  assert.equal(state.orderOnly, true);
});

test("generated order-only report opens dashboard", () => {
  const state = loadWorkflow().derive({ summary: {}, shift_report: null, shift_report_mode: "skipped", latest_report: { generated: true, report_basis: "orders_only", files: {} } });
  assert.equal(state.mode, "dashboard");
  assert.equal(state.orderOnly, true);
});
```

- [ ] **Step 2: 验证失败后实现**

Run: `node --test tests/test_workflow_state_ui.mjs`  
Expected before implementation: FAIL，第 2 步没有 `orderOnly`。  
Implementation: 在无班报分支前处理 `shift_report_mode === "skipped"`；未出报返回第 5 步，已出报返回 dashboard，两者均含 `orderOnly: true`。其他无班报数据仍返回第 2 步。

- [ ] **Step 3: 验证通过**

Run: `node --test tests/test_workflow_state_ui.mjs`  
Expected: PASS。

### Task 4: 独立导入入口、可选班报与补传动作

**Files:**

- Modify: `src/petrol_station_app/static/index.html:52-72`
- Modify: `src/petrol_station_app/static/app.js:700-740, 882-945, 2680-2760`
- Modify: `src/petrol_station_app/static/styles.css`
- Test: `tests/test_static_ui.py`

- [ ] **Step 1: 写失败静态 UI 测试**

```python
def test_today_workflow_has_independent_import_and_optional_shift_actions():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'id="top-new-business-day"' in html
    assert "导入新业务日" in html
    assert "上传班报（可选）" in js
    assert "workflow-skip-shift-report" in js
    assert "skipShiftReport" in js
    assert "completed-upload-shift-report" in js
```

- [ ] **Step 2: 验证测试失败**

Run: `.venv-check/bin/python -m pytest tests/test_static_ui.py -k 'independent_import_and_optional_shift' -q`  
Expected: FAIL。

- [ ] **Step 3: 最小实现**

在 topbar 添加 `#top-new-business-day`，点击总是调用 `openSmartImportPicker(el("top-new-business-day"), "order")`；导入成功后保留现有按识别日期切换的逻辑。第 2 步使用标题“上传班报（可选）”，并提供 `#workflow-skip-shift-report`；确认弹窗必须明确订单版限制，确认才调用跳过 API、重新加载当前日期。

订单版第 5 步显示“将生成仅订单数据报表”。订单版看板改为“订单版报表 · 班报未上传”，不显示“班报核对已确认”或“今日工作已完成”，并添加 `#completed-upload-shift-report` 进入既有班报选择器。历史行优先显示“班报已补传，需重新生成报表”或“订单版报表 · 待补班报”。

- [ ] **Step 4: 验证通过与兼容检查**

Run: `.venv-check/bin/python -m pytest tests/test_static_ui.py -q && node --check src/petrol_station_app/static/app.js`  
Expected: PASS；不得新增 `?.`、`??` 或 `flatMap(`。

### Task 5: 发布验证与交付

**Files:**

- Modify: `src/petrol_station_app/build_info.py`
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `deliverable/Windows7使用说明.txt`
- Modify: `docs/Windows7兼容性测试记录-2026-07-23.md`

- [ ] **Step 1: 版本更新**

将 BUILD_ID 和三处静态资源版本统一更新为 `win7-x86-20260729-optional-shift1`，同步交付说明与兼容性记录。

- [ ] **Step 2: 全量回归与 x86 打包**

```bash
.venv-check/bin/python -m pytest -q
node --test tests/test_workflow_state_ui.mjs tests/test_smart_import_ui.mjs
node --check src/petrol_station_app/static/app.js
/mnt/c/Python38-32/python.exe -m compileall -q /home/roy/petrol-station/src/petrol_station_app
/mnt/c/Python38-32/python.exe /tmp/build_win7_local_output.py
```

Expected: 全部通过；新 EXE 是 `PE32 executable (GUI) Intel 80386`。

- [ ] **Step 3: 共享目录替换与健康检查**

备份共享目录旧 EXE，只终止同一路径对应进程，复制新文件至 `C:\Users\Roy\Desktop\ps-win7\PetrolStationApp-Win7-x86.exe`。用隔离数据目录启动，Windows 本机健康接口必须返回新 BUILD_ID，然后结束测试进程。

## 自检

- 独立导入、跳过确认、刷新后持久化、订单版看板、补传失效与 Firefox 115 兼容均有对应任务。
- 字段名统一为 `shift_report_mode`、`report_basis`、`needs_regeneration`。
