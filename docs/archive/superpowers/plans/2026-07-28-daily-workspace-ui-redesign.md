# Daily Workspace UI Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将现有按后台模块组织的界面重构为“未完成时显示五步任务工作台、完成后显示经营看板”的双状态产品，并保持既有业务逻辑、Win7 x86 打包和 Firefox 115 ESR 兼容。

**Architecture:** 后端在现有业务日 payload 中补充该日最新报表信息；新增一个无依赖的前端工作流状态模块，从订单、班报、确认状态和报表历史推导五步状态。现有单页静态 HTML、CSS 和原生 JavaScript 保持不变，页面壳、导航和内容区在原文件内重组，避免引入构建链或联网依赖。

**Tech Stack:** FastAPI、SQLite、pandas、静态 HTML、CSS、原生 JavaScript、Node `node:test`、pytest、PyInstaller 5.13.2、Python 3.8 x86。

**Design Spec:** `docs/archive/superpowers/specs/2026-07-28-daily-workspace-ui-redesign.md`

**Accepted Concepts:**
- `.superpowers/brainstorm/9931-1785209119/content/concept-workday-incomplete.png`
- `.superpowers/brainstorm/9931-1785209119/content/concept-workday-complete.png`

**Repository Note:** 当前目录的 `git status` 返回“not a git repository”。本计划不包含虚假的 commit 步骤；每个任务以目标测试通过和检查点文件清单替代。若执行前恢复 Git 元数据，可在每个任务检查点正常提交。

---

## File Structure

- Create: `DESIGN.md` — 记录已确认视觉系统、组件语汇、响应式规则和兼容约束。
- Create: `src/petrol_station_app/static/workflow-state.js` — 纯函数推导五步状态、完成态和需要重生成报表状态。
- Create: `tests/test_workflow_state_ui.mjs` — 在 Node VM 中验证工作流状态，不依赖浏览器 DOM。
- Modify: `src/petrol_station_app/app.py` — 为业务日 payload 附加最新报表批次和可下载文件。
- Modify: `src/petrol_station_app/static/index.html` — 重组导航、双状态首页、历史业务日、设置与帮助页面语义结构。
- Modify: `src/petrol_station_app/static/app.js` — 渲染五步工作台、完成态看板、历史业务日和新导航，并复用现有导入、确认、报表和图表逻辑。
- Modify: `src/petrol_station_app/static/styles.css` — 落地已确认设计 tokens、组件、响应式和 Firefox 降级。
- Modify: `tests/test_api.py` — 验证业务日 payload 的最新报表契约。
- Modify: `tests/test_static_ui.py` — 将旧导航/顶栏断言更新为新信息架构，并覆盖无障碍、响应式和兼容语法。
- Modify: `tests/test_smart_import_ui.mjs` — 验证导入后推进工作流且刷新失败不反转成功状态。
- Modify: `src/petrol_station_app/build_info.py` — 构建前更新唯一 build id。
- Modify: `deliverable/Windows7使用说明.txt` — 更新五步流程、完成态和缓存刷新说明。
- Modify: `docs/Windows7兼容性测试记录-2026-07-23.md` — 追加本次 UI 兼容性验证记录。

---

### Task 1: Freeze the Accepted Design System

**Files:**
- Create: `DESIGN.md`
- Test: `tests/test_static_ui.py`

- [ ] **Step 1: Write the failing design-baseline test**

在 `tests/test_static_ui.py` 添加：

```python
def test_redesign_has_a_documented_product_design_system():
    root = STATIC.parents[2]
    product = (root / "PRODUCT.md").read_text(encoding="utf-8")
    design = (root / "DESIGN.md").read_text(encoding="utf-8")

    assert "## Register" in product
    assert "\nproduct\n" in product
    for text in [
        "可靠、清晰、克制",
        "#004B36",
        "#0A7D3A",
        "#F4F6F5",
        "#FFFFFF",
        "Firefox 115 ESR",
        "系统中文无衬线",
        "8–12px",
    ]:
        assert text in design
```

- [ ] **Step 2: Run the test and verify failure**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py::test_redesign_has_a_documented_product_design_system -q
```

Expected: FAIL because `DESIGN.md` does not exist.

- [ ] **Step 3: Create `DESIGN.md` from the accepted concepts**

Use this exact structure:

```markdown
# Design System

## Product Character
可靠、清晰、克制。界面服务于每日任务，不使用装饰制造专业感。

## Visual Theme
普通明亮办公环境中的本地经营工具。真实白色主表面、浅中性灰背景、深绿色品牌侧栏；主色只用于当前步骤、主要动作和成功状态。

## Color Palette
- Brand deep green: `#004B36`
- Primary action green: `#0A7D3A`
- Primary hover: `#086B33`
- Page background: `#F4F6F5`
- Surface: `#FFFFFF`
- Ink: `#101614`
- Muted ink: `#56635E`
- Border: `#DCE4E0`
- Warning: `#A66300`
- Warning surface: `#FFF4DD`
- Error: `#C9362B`
- Error surface: `#FDECEA`
- Info: `#1D6FC4`

## Typography
系统中文无衬线字体栈：`"Microsoft YaHei", "PingFang SC", "Segoe UI", Arial, sans-serif`。
正文 15–16px，数据表格 13–14px；标题比例克制；控件显式定义字号、字重和行高。

## Layout
- Desktop sidebar: 224px.
- Main content max width: none; use 28–32px page gutters.
- Component radii: 8–12px.
- Panels use 1px borders and minimal shadow.
- Avoid nested cards; prefer open rows, bands, lists, tables, and chart canvases.

## Components
- Navigation: selected state uses filled green surface plus text label.
- Workflow stepper: complete/current/waiting use shape and text, never color alone.
- Primary action: one per screen.
- Report band: report list plus “下载全部”; “重新生成报表” is a text action.
- KPI strip: open divided row, not four floating promotional cards.
- Settings save bar: appears only when dirty; contains status, discard, save.
- Drawers: 340–380px desktop; responsive modal below 900px.

## Motion
150–220ms state transitions; no decorative page-load sequence; reduced-motion disables nonessential transitions.

## Compatibility
Firefox 115 ESR and Windows 7 are required. Production CSS uses hex/RGB colors. Required behavior does not depend on `backdrop-filter`, Popover API, container queries, or untranspiled modern JavaScript syntax.
```

- [ ] **Step 4: Run the test and record the checkpoint**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py::test_redesign_has_a_documented_product_design_system -q
```

Expected: PASS.

Checkpoint files: `PRODUCT.md`, `DESIGN.md`, accepted concept PNGs.

---

### Task 2: Add the Business-Day Report Contract

**Files:**
- Modify: `src/petrol_station_app/app.py`
- Modify: `tests/test_api.py`

- [ ] **Step 1: Write the failing API test**

Add to `tests/test_api.py`:

```python
def test_business_day_payload_exposes_latest_generated_report_batch():
    with (FIXTURES / "order_details.xlsx").open("rb") as file:
        imported = client.post(
            "/api/orders/import",
            files=[(
                "files",
                ("workflow-report-source.xlsx", file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            )],
        )
    assert imported.status_code == 200

    generated = client.post(
        "/api/reports/generate",
        json={"business_date": "2026-06-25", "mode": "preview"},
    )
    assert generated.status_code == 200

    payload = client.get("/api/business-days/2026-06-25").json()
    latest = payload["latest_report"]
    assert latest["business_date"] == "2026-06-25"
    assert latest["generated"] is True
    assert set(latest["files"]) == {"sales_daily", "payment_detail", "shift_handover"}
    assert all(item["download_url"].startswith("/api/reports/file/") for item in latest["files"].values())
```

- [ ] **Step 2: Run the test and verify failure**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_api.py::test_business_day_payload_exposes_latest_generated_report_batch -q
```

Expected: FAIL with missing `latest_report`.

- [ ] **Step 3: Add a pure payload helper**

In `src/petrol_station_app/app.py`, add:

```python
def _latest_business_day_report(business_date: str, station_name: str) -> dict:
    item = next(
        (
            row
            for row in report_history(station_name)
            if str(row.get("business_date")) == business_date
        ),
        None,
    )
    if item is None:
        return {"generated": False, "business_date": business_date, "files": {}}

    batch_id = Path(str(item.get("folder") or "")).name
    report_paths = item.get("report_paths") or {}
    files = {
        report_type: {
            "filename": filename,
            "download_url": f"/api/reports/file/{batch_id}/{filename}",
        }
        for report_type, filename in (item.get("reports") or {}).items()
        if report_type in report_paths
    }
    return {
        "generated": bool(files),
        "business_date": business_date,
        "time": item.get("time") or "",
        "files": files,
    }
```

Add this field to `_business_day_payload`:

```python
"latest_report": _latest_business_day_report(business_date, station),
```

- [ ] **Step 4: Run focused API tests**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_api.py::test_business_day_payload_exposes_latest_generated_report_batch tests/test_api.py::test_business_day_report_generation_is_listed_in_report_history -q
```

Expected: 2 passed.

- [ ] **Step 5: Run Python 3.8 compatibility checks**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_python38_compatibility.py -q
```

Expected: PASS; no Python 3.10-only syntax added outside already guarded files.

Checkpoint: business-day payload contains download-ready latest report metadata without a new database table.

---

### Task 3: Implement the Five-Step State Machine

**Files:**
- Create: `src/petrol_station_app/static/workflow-state.js`
- Create: `tests/test_workflow_state_ui.mjs`
- Modify: `src/petrol_station_app/static/index.html`

- [ ] **Step 1: Write failing Node state tests**

Create `tests/test_workflow_state_ui.mjs`:

```javascript
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(
  new URL("../src/petrol_station_app/static/workflow-state.js", import.meta.url),
  "utf8",
);

function loadWorkflow() {
  const context = { globalThis: {} };
  vm.createContext(context);
  vm.runInContext(source, context);
  return context.globalThis.PetrolWorkflow;
}

test("empty day starts at order upload", () => {
  const state = loadWorkflow().derive(null);
  assert.equal(state.currentStep, 1);
  assert.equal(state.mode, "workflow");
});

test("order day without shift report advances to step two", () => {
  const state = loadWorkflow().derive({ summary: {}, shift_report: null });
  assert.equal(state.currentStep, 2);
});

test("shift report with difference advances to review and reports attention", () => {
  const state = loadWorkflow().derive({
    summary: {},
    shift_report: { guns: [] },
    reconciliation: [{ key: "shift_net_volume", status: "difference" }],
    business_day_status: "open",
    latest_report: { generated: false, files: {} },
  });
  assert.equal(state.currentStep, 3);
  assert.equal(state.attentionCount, 1);
});

test("confirmed day without reports advances to generation", () => {
  const state = loadWorkflow().derive({
    summary: {},
    shift_report: { guns: [] },
    reconciliation: [{ key: "shift_net_volume", status: "matched" }],
    business_day_status: "confirmed",
    latest_report: { generated: false, files: {} },
  });
  assert.equal(state.currentStep, 5);
});

test("generated confirmed day becomes dashboard mode", () => {
  const state = loadWorkflow().derive({
    summary: {},
    shift_report: { guns: [] },
    reconciliation: [{ key: "shift_net_volume", status: "matched" }],
    business_day_status: "confirmed",
    latest_report: { generated: true, files: { sales_daily: {} } },
  });
  assert.equal(state.mode, "dashboard");
  assert.equal(state.complete, true);
});
```

- [ ] **Step 2: Run the test and verify failure**

Run:

```bash
node --test tests/test_workflow_state_ui.mjs
```

Expected: FAIL because `workflow-state.js` does not exist.

- [ ] **Step 3: Implement the dependency-free state module**

Create `src/petrol_station_app/static/workflow-state.js`:

```javascript
(function attachWorkflow(root) {
  function reconciliationIssues(payload) {
    var rows = payload && payload.reconciliation ? payload.reconciliation : [];
    return rows.filter(function isBlocking(row) {
      return row && row.key === "shift_net_volume" && row.status === "difference";
    });
  }

  function derive(payload) {
    if (!payload || !payload.summary) {
      return { mode: "workflow", currentStep: 1, complete: false, attentionCount: 0 };
    }
    if (!payload.shift_report) {
      return { mode: "workflow", currentStep: 2, complete: false, attentionCount: 0 };
    }

    var issues = reconciliationIssues(payload);
    if (issues.length) {
      return { mode: "workflow", currentStep: 3, complete: false, attentionCount: issues.length };
    }
    if (payload.business_day_status !== "confirmed") {
      return { mode: "workflow", currentStep: 4, complete: false, attentionCount: 0 };
    }
    if (!payload.latest_report || !payload.latest_report.generated) {
      return { mode: "workflow", currentStep: 5, complete: false, attentionCount: 0 };
    }
    return { mode: "dashboard", currentStep: 5, complete: true, attentionCount: 0 };
  }

  root.PetrolWorkflow = {
    derive: derive,
    reconciliationIssues: reconciliationIssues,
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
```

- [ ] **Step 4: Load the module before `app.js`**

At the bottom of `index.html`:

```html
<script src="/workflow-state.js?v=20260728-daily-workspace1"></script>
<script src="/app.js?v=20260728-daily-workspace1"></script>
```

- [ ] **Step 5: Run Node tests and syntax checks**

Run:

```bash
node --test tests/test_workflow_state_ui.mjs
node --check src/petrol_station_app/static/workflow-state.js
```

Expected: 5 tests pass; syntax check exits 0.

Checkpoint: all workflow state decisions are testable without DOM or browser.

---

### Task 4: Replace the App Shell and Navigation

**Files:**
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: Replace obsolete navigation assertions with failing IA assertions**

Update `test_sidebar_navigation_uses_real_view_switching`:

```python
def test_sidebar_navigation_matches_customer_goal_architecture():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    nav = html.split('<nav class="side-nav"')[1].split("</nav>")[0]
    nav_targets = re.findall(r'data-target-view="([^"]+)"', nav)
    assert nav_targets == ["today", "history", "analytics"]
    assert "班报核对" not in nav
    assert "数据中心" not in nav
    assert 'data-target-view="settings"' in html
    assert 'data-target-view="help"' in html
    assert 'data-view="today"' in html
    assert 'data-view="history"' in html
    assert 'data-view="analytics"' in html
    assert 'data-view="settings"' in html
    assert 'data-view="help"' in html
    assert 'const subViewParents = {' not in js
```

Add:

```python
def test_global_header_does_not_compete_with_daily_workflow():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    topbar = html.split('<header class="topbar">')[1].split("</header>")[0]

    assert "上传订单明细" not in topbar
    assert "上传综合班报" not in topbar
    assert "生成并下载报表" not in topbar
    assert 'id="business-day-select"' in topbar
    assert 'id="station-select"' in topbar
    assert "本地数据" in topbar
```

- [ ] **Step 2: Run the focused tests and verify failure**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py::test_sidebar_navigation_matches_customer_goal_architecture tests/test_static_ui.py::test_global_header_does_not_compete_with_daily_workflow -q
```

Expected: both FAIL against the old shell.

- [ ] **Step 3: Rebuild the semantic shell in `index.html`**

The main navigation must be exactly:

```html
<nav class="side-nav" aria-label="主导航">
  <button class="nav-link active" type="button" data-target-view="today">
    <span class="nav-icon" data-icon="clipboard" aria-hidden="true"></span>
    <span><strong>今日工作</strong><small id="today-nav-status">等待数据</small></span>
  </button>
  <button class="nav-link" type="button" data-target-view="history">
    <span class="nav-icon" data-icon="calendar" aria-hidden="true"></span>
    <span><strong>历史业务日</strong></span>
  </button>
  <button class="nav-link" type="button" data-target-view="analytics">
    <span class="nav-icon" data-icon="chart" aria-hidden="true"></span>
    <span><strong>经营分析</strong></span>
  </button>
</nav>
<div class="sidebar-utilities">
  <button type="button" data-target-view="settings">系统设置</button>
  <button type="button" data-target-view="help">帮助与使用说明</button>
</div>
```

The global header contains only station name, business day, station selection, and:

```html
<span class="local-status"><span aria-hidden="true"></span>本地数据 · 正常</span>
```

Create five top-level panels:

```html
<section class="view-panel active" data-view="today" aria-label="今日工作"></section>
<section class="view-panel" data-view="history" aria-label="历史业务日"></section>
<section class="view-panel" data-view="analytics" aria-label="经营分析"></section>
<section class="view-panel" data-view="settings" aria-label="系统设置"></section>
<section class="view-panel" data-view="help" aria-label="帮助与使用说明"></section>
```

Move the hidden order/shift file inputs outside the topbar but keep their existing ids.

- [ ] **Step 4: Simplify view routing in `app.js`**

Use:

```javascript
function showView(view, updateUrl) {
  var targetView = validViews.has(view) ? view : "today";
  document.querySelectorAll(".view-panel").forEach(function toggle(panel) {
    panel.classList.toggle("active", panel.dataset.view === targetView);
  });
  document.querySelectorAll("[data-target-view]").forEach(function toggle(button) {
    button.classList.toggle("active", button.dataset.targetView === targetView);
  });
  if (updateUrl !== false) history.replaceState(null, "", "#" + targetView);
  if (targetView === "history") loadBusinessDayHistory();
  if (targetView === "settings") loadStationSettings();
}
```

Remove `subViewParents` and the dedicated data-center hub routing. Keep legacy render helpers only until Tasks 6–7 move their content.

- [ ] **Step 5: Run static UI tests**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py::test_sidebar_navigation_matches_customer_goal_architecture tests/test_static_ui.py::test_global_header_does_not_compete_with_daily_workflow -q
node --check src/petrol_station_app/static/app.js
```

Expected: focused tests pass and JS syntax exits 0.

Checkpoint: users see only today, history, analytics, settings, and help destinations.

---

### Task 5: Render and Operate the Daily Workflow

**Files:**
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `tests/test_static_ui.py`
- Modify: `tests/test_smart_import_ui.mjs`

- [ ] **Step 1: Write failing workflow markup tests**

Add:

```python
def test_today_view_contains_one_five_step_workflow_and_one_primary_task():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    today = html.split('data-view="today"')[1].split('<section class="view-panel"', 1)[0]

    for step in ["上传订单", "上传班报", "核对差异", "确认结果", "生成报表"]:
        assert step in today
    assert today.count('data-workflow-step="') == 5
    assert 'id="workflow-current-task"' in today
    assert 'id="workflow-context"' in today
    assert "function renderTodayWorkspace" in js
    assert "PetrolWorkflow.derive" in js
```

Add to `tests/test_smart_import_ui.mjs`:

```javascript
test("successful order import refreshes and returns to today workspace", () => {
  assert.match(source, /closeSmartImportAfterOrderImport\(\)/);
  assert.match(source, /showView\("today"\)/);
  assert.match(source, /renderTodayWorkspace/);
});
```

- [ ] **Step 2: Run tests and verify failure**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py::test_today_view_contains_one_five_step_workflow_and_one_primary_task -q
node --test tests/test_smart_import_ui.mjs
```

Expected: new assertions FAIL.

- [ ] **Step 3: Add stable workflow containers**

Inside the today view:

```html
<header class="today-header">
  <div><p id="today-business-date">当前业务日</p><h1 id="today-title">完成今天的工作</h1></div>
  <p id="today-completion-status" role="status" aria-live="polite"></p>
</header>
<ol id="workflow-steps" class="workflow-steps" aria-label="今日工作进度">
  <li data-workflow-step="1"><span>1</span><strong>上传订单</strong><small>等待</small></li>
  <li data-workflow-step="2"><span>2</span><strong>上传班报</strong><small>等待</small></li>
  <li data-workflow-step="3"><span>3</span><strong>核对差异</strong><small>等待</small></li>
  <li data-workflow-step="4"><span>4</span><strong>确认结果</strong><small>等待</small></li>
  <li data-workflow-step="5"><span>5</span><strong>生成报表</strong><small>等待</small></li>
</ol>
<section id="workflow-current-task" class="workflow-current-task"></section>
<aside id="workflow-context" class="workflow-context" aria-label="已完成步骤摘要"></aside>
<section id="completed-dashboard" hidden></section>
```

- [ ] **Step 4: Render each task with DOM-safe functions**

Add named functions:

```javascript
function headingBlock(title, description) {
  var wrapper = document.createElement("div");
  var heading = document.createElement("h2");
  var copy = document.createElement("p");
  heading.textContent = title;
  copy.textContent = description;
  wrapper.className = "workflow-task-copy";
  wrapper.append(heading, copy);
  return wrapper;
}

function workflowButton(id, label, className) {
  var button = document.createElement("button");
  button.id = id;
  button.type = "button";
  button.className = className || "primary-button";
  button.textContent = label;
  return button;
}

function renderWorkflowStepOne(target) {
  target.replaceChildren();
  target.append(
    headingBlock(
      "上传今天的订单明细",
      "系统按表内支付时间识别业务日，不会按文件名或下载时间判断。",
    ),
    workflowButton("workflow-order-upload", "选择订单明细"),
  );
}

function renderWorkflowStepTwo(target, payload) {
  target.replaceChildren();
  target.append(
    headingBlock(
      "上传今天的综合班报",
      "系统会核对表内业务日，不会按文件名判断。",
    ),
    workflowButton("workflow-shift-upload", "选择综合班报"),
  );
  renderWorkflowOrderContext(payload);
}

function renderWorkflowOrderContext(payload) {
  var context = el("workflow-context");
  var sources = payload && payload.source_batches ? payload.source_batches : [];
  var orderSource = sources.find(function findOrder(item) {
    return item.kind !== "shift_report";
  });
  context.replaceChildren();
  context.append(
    headingBlock("已导入的订单文件", orderSource ? orderSource.filename : "订单明细已导入"),
  );
}

function renderWorkflowStepThree(target, payload) {
  var rows = payload && payload.reconciliation ? payload.reconciliation : [];
  var shiftCheck = rows.find(function findShift(row) {
    return row.key === "shift_net_volume";
  });
  var issue = shiftCheck && shiftCheck.status === "difference";
  var result = document.createElement("div");
  var title = document.createElement("strong");
  var values = document.createElement("p");
  var detailButton = workflowButton("workflow-show-full-shift", "查看完整班报", "secondary-button");
  result.className = issue ? "workflow-review warning" : "workflow-review success";
  title.textContent = issue ? "发现 1 项需要确认" : "核对通过";
  values.textContent = shiftCheck && shiftCheck.system_value != null
    ? "订单口径 " + formatNumber(shiftCheck.system_value) + " 升；班报口径 "
      + formatNumber(shiftCheck.reference_value) + " 升；差异 "
      + formatNumber(shiftCheck.difference) + " 升。"
    : "系统已完成订单与班报核对。";
  result.append(title, values, detailButton);
  target.replaceChildren(
    headingBlock("核对订单与班报差异", "先看核对结论，需要时再展开逐枪泵码。"),
    result,
  );
  if (!issue) {
    target.append(workflowButton("workflow-review-complete", "继续确认结果"));
  }
}

function renderWorkflowStepFour(target, payload) {
  var summary = payload && payload.summary ? payload.summary : {};
  var report = payload && payload.shift_report ? payload.shift_report : {};
  var comparison = report.comparison || {};
  var recap = document.createElement("dl");
  [
    ["订单业务日", payload.business_date || "—"],
    ["班报业务日", report.business_date || payload.business_date || "—"],
    ["订单口径总销量", formatNumber(summary.total_volume_liters) + " 升"],
    ["班报口径总销量", formatNumber(comparison.meter_gross_volume) + " 升"],
  ].forEach(function add(row) {
    var term = document.createElement("dt");
    var value = document.createElement("dd");
    term.textContent = row[0];
    value.textContent = row[1];
    recap.append(term, value);
  });
  target.replaceChildren(
    headingBlock("确认今天的核对结果", "确认后即可生成正式经营报表。"),
    recap,
    workflowButton("workflow-confirm-result", "确认今日结果"),
  );
}

function renderWorkflowStepFive(target, payload) {
  target.replaceChildren(
    headingBlock("生成今天的经营报表", "系统将生成销售日报、支付汇总和班报核对表。"),
    workflowButton("workflow-generate-reports", "生成经营报表"),
  );
  if (payload && payload.latest_report && payload.latest_report.generated) {
    target.append(workflowButton("workflow-download-existing", "下载已生成报表", "secondary-button"));
  }
}

function renderCurrentWorkflowTask(step, payload) {
  var target = el("workflow-current-task");
  if (step === 1) renderWorkflowStepOne(target);
  else if (step === 2) renderWorkflowStepTwo(target, payload);
  else if (step === 3) renderWorkflowStepThree(target, payload);
  else if (step === 4) renderWorkflowStepFour(target, payload);
  else renderWorkflowStepFive(target, payload);
}
```

`renderTodayWorkspace(payload)` must:

```javascript
function renderTodayWorkspace(payload) {
  latestBusinessDayPayload = payload || null;
  var state = PetrolWorkflow.derive(payload);
  renderWorkflowProgress(state);
  updateTodayNavigationStatus(state);
  el("workflow-steps").hidden = state.mode === "dashboard";
  el("workflow-current-task").hidden = state.mode === "dashboard";
  el("workflow-context").hidden = state.mode === "dashboard";
  el("completed-dashboard").hidden = state.mode !== "dashboard";
  if (state.mode === "dashboard") {
    renderCompletedDashboard(payload);
    return;
  }
  renderCurrentWorkflowTask(state.currentStep, payload);
}
```

- [ ] **Step 5: Bind the new single-purpose controls**

Use delegated events:

```javascript
if (event.target.closest("#workflow-order-upload")) {
  openSmartImportPicker(el("workflow-order-upload"), "order");
}
if (event.target.closest("#workflow-shift-upload")) {
  openSmartImportPicker(el("workflow-shift-upload"), "shift_report");
}
if (event.target.closest("#workflow-confirm-result")) {
  confirmShiftReport().catch(function handle(error) {
    toastError("确认失败：", error);
  });
}
if (event.target.closest("#workflow-generate-reports")) {
  withButtonLoading(el("workflow-generate-reports"), generateReports);
}
```

After successful order import call `showView("today")`, load the imported day, close the modal, and render step two. After shift import, reload the same business day and render step three.

- [ ] **Step 6: Run workflow tests**

Run:

```bash
node --test tests/test_workflow_state_ui.mjs tests/test_smart_import_ui.mjs
.venv-check/bin/python -m pytest tests/test_static_ui.py::test_today_view_contains_one_five_step_workflow_and_one_primary_task -q
node --check src/petrol_station_app/static/app.js
```

Expected: all pass.

Checkpoint: the user can complete the existing order, shift, review, confirmation, and report actions without leaving today view.

---

### Task 6: Build the Completed Dashboard and Report Download Band

**Files:**
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: Write failing completed-state tests**

Add:

```python
def test_completed_dashboard_prioritizes_reports_and_visual_results():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        'id="completed-dashboard"',
        'id="completed-report-band"',
        'id="completed-download-all"',
        'id="completed-kpi-strip"',
        'id="completed-oil-chart"',
        'id="completed-payment-chart"',
        'id="completed-trend-chart"',
        "返回今日任务进行修正",
    ]:
        assert text in html
    assert "function renderCompletedDashboard" in js
    assert "function renderCompletedReportBand" in js
    assert "function downloadCompletedReportBatch" in js
```

- [ ] **Step 2: Run and verify failure**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py::test_completed_dashboard_prioritizes_reports_and_visual_results -q
```

Expected: FAIL.

- [ ] **Step 3: Add completed dashboard structure**

Use this section order:

```html
<section id="completed-dashboard" hidden>
  <header class="completed-header">
    <div><p id="completed-date"></p><h1>今日经营结果</h1></div>
    <p class="completion-mark">今日工作已完成</p>
  </header>
  <section id="completed-report-band" class="report-download-band" aria-label="报表下载">
    <div id="completed-report-list"></div>
    <button id="completed-download-all" class="primary-button" type="button">下载全部</button>
    <button id="completed-regenerate" class="text-button" type="button">重新生成报表</button>
  </section>
  <section id="completed-kpi-strip" class="kpi-strip"></section>
  <section class="completed-chart-layout">
    <article id="completed-oil-chart"></article>
    <article id="completed-payment-chart"></article>
  </section>
  <section id="completed-trend-chart"></section>
  <button id="return-to-workflow" class="text-button" type="button">发现上传错误？返回今日任务进行修正</button>
</section>
```

- [ ] **Step 4: Reuse chart renderers with direct labels**

`renderCompletedDashboard(payload)` must call:

```javascript
function renderCompletedKpis(summary) {
  var target = el("completed-kpi-strip");
  var items = [
    ["实收金额", formatNumber(summary.paid_amount) + " 元"],
    ["总销量", formatNumber(summary.total_volume_liters) + " 升"],
    ["油品订单", formatNumber(summary.total_fuel_orders) + " 单"],
    ["充值金额", formatNumber(summary.recharge_amount) + " 元"],
  ];
  target.replaceChildren();
  items.forEach(function add(item) {
    var wrapper = document.createElement("div");
    var label = document.createElement("span");
    var value = document.createElement("strong");
    label.textContent = item[0];
    value.textContent = item[1];
    wrapper.append(label, value);
    target.append(wrapper);
  });
}

function renderCompletedReportBand(report) {
  var list = el("completed-report-list");
  var names = {
    sales_daily: "销售日报",
    payment_detail: "支付汇总",
    shift_handover: "班报核对表",
  };
  list.replaceChildren();
  Object.keys(report.files || {}).forEach(function add(type) {
    var row = document.createElement("div");
    var name = document.createElement("strong");
    var filename = document.createElement("span");
    var download = document.createElement("button");
    name.textContent = names[type] || type;
    filename.textContent = report.files[type].filename;
    download.type = "button";
    download.className = "text-button";
    download.dataset.reportDownload = report.files[type].download_url;
    download.textContent = "下载";
    row.append(name, filename, download);
    list.append(row);
  });
}

function renderCompletedDashboard(payload) {
  el("completed-date").textContent = payload.business_date || "";
  renderCompletedReportBand(payload.latest_report);
  renderCompletedKpis(payload.summary);
  renderDonut("completed-oil-chart", payload.summary.oil_breakdown || [], "volume");
  renderDonut("completed-payment-chart", payload.summary.payment_breakdown || [], "amount");
  renderTrendChartInto(el("completed-trend-chart"), payload.analytics, payload.summary);
}

function renderTrendChart(analytics, summary) {
  renderTrendChartInto(el("trend-chart"), analytics, summary);
}
```

Rename the existing trend renderer body to `renderTrendChartInto(target, analytics, summary)` and keep the wrapper above for old callers. Update the donut renderer so each row contains name, absolute value, and percentage in text. Keep the existing chart-detail drawer behavior and focus trap.

- [ ] **Step 5: Implement report downloads without pop-up ambiguity**

Use the existing hidden-link download pattern:

```javascript
function triggerDownload(url) {
  var link = document.createElement("a");
  link.href = url;
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
}

function downloadCompletedReportBatch() {
  var report = latestBusinessDayPayload && latestBusinessDayPayload.latest_report;
  var files = report && report.files ? Object.keys(report.files) : [];
  files.forEach(function download(type, index) {
    window.setTimeout(function trigger() {
      triggerDownload(report.files[type].download_url);
    }, index * 180);
  });
}
```

The individual report rows use real filenames and one “下载” button each. `重新生成报表` returns to step five and keeps existing reports visible until generation succeeds.

- [ ] **Step 6: Run tests**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py::test_completed_dashboard_prioritizes_reports_and_visual_results -q
node --check src/petrol_station_app/static/app.js
```

Expected: PASS.

Checkpoint: report generation success automatically produces the accepted completed dashboard state.

---

### Task 7: Replace Data Center with Historical Business Days

**Files:**
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: Write failing history tests**

Add:

```python
def test_history_is_organized_by_business_day_not_backend_modules():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    history = html.split('data-view="history"')[1].split('<section class="view-panel"', 1)[0]
    assert 'id="business-day-history-list"' in history
    assert 'id="history-day-detail"' in history
    for label in ["经营结果", "报表下载", "数据来源", "待处理事项", "修正与补充数据"]:
        assert label in history
    assert "数据中心" not in html
    assert "function loadBusinessDayHistory" in js
    assert "function renderBusinessDayHistory" in js
    assert "function openHistoricalBusinessDay" in js
```

- [ ] **Step 2: Run and verify failure**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py::test_history_is_organized_by_business_day_not_backend_modules -q
```

Expected: FAIL.

- [ ] **Step 3: Build history list and date detail**

The history view contains:

```html
<div class="view-header"><h1>历史业务日</h1><p>按日期查看经营结果、报表和数据来源。</p></div>
<div id="business-day-history-list" class="business-day-list"></div>
<section id="history-day-detail" hidden>
  <button id="history-back" class="text-button" type="button">返回历史业务日</button>
  <nav class="history-detail-tabs" aria-label="业务日内容">
    <button data-history-section="results">经营结果</button>
    <button data-history-section="reports">报表下载</button>
    <button data-history-section="sources">数据来源</button>
    <button data-history-section="attention">待处理事项</button>
    <button data-history-section="corrections">修正与补充数据</button>
  </nav>
  <div id="history-detail-content"></div>
</section>
```

`loadBusinessDayHistory()` calls `/api/business-days`. Each row displays date, status, real summary values if present, source count, and report status. `openHistoricalBusinessDay(date)` calls `/api/business-days/{date}` and reuses completed-dashboard renderers in a history-scoped container.

Add the complete data-loading and selection path:

```javascript
function historyStatusLabel(payload) {
  if (payload.business_day_status === "confirmed" && payload.latest_report) return "已完成";
  if (payload.business_day_status === "confirmed") return "待生成报表";
  if (payload.shift_report) return "待确认";
  return "待上传班报";
}

function renderBusinessDayHistory(rows) {
  var list = el("business-day-history-list");
  if (!list) return;
  list.innerHTML = "";
  if (!rows.length) {
    renderEmptyState(list, "还没有历史业务日", "完成当天五步工作后，结果会按业务日保存在这里。");
    return;
  }
  rows.forEach(function appendHistoryRow(payload) {
    var summary = payload.summary || {};
    var article = document.createElement("article");
    article.className = "business-day-row";

    var main = document.createElement("div");
    main.className = "business-day-row-main";
    var title = document.createElement("strong");
    title.textContent = payload.business_date || "--";
    var status = document.createElement("span");
    status.className = "status-pill";
    status.textContent = historyStatusLabel(payload);
    main.appendChild(title);
    main.appendChild(status);

    var metrics = document.createElement("div");
    metrics.className = "business-day-row-metrics";
    metrics.textContent =
      "销售额 ¥" + money.format(Number(summary.total_paid_amount || 0)) +
      " · 销量 " + money.format(Number(summary.total_volume_liters || 0)) + " L" +
      " · 数据来源 " + String((payload.source_batches || []).length) + " 个";

    var openButton = document.createElement("button");
    openButton.type = "button";
    openButton.className = "secondary-button";
    openButton.dataset.historyDate = payload.business_date || "";
    openButton.textContent = "查看";

    article.appendChild(main);
    article.appendChild(metrics);
    article.appendChild(openButton);
    list.appendChild(article);
  });
}

async function loadBusinessDayHistory() {
  var result = await fetchJson("/api/business-days");
  var days = Array.isArray(result.days) ? result.days : [];
  var rows = await Promise.all(days.map(function loadHistoryDay(day) {
    return fetchJson("/api/business-days/" + encodeURIComponent(day.business_date));
  }));
  renderBusinessDayHistory(rows);
}

async function openHistoricalBusinessDay(date) {
  var payload = await fetchJson("/api/business-days/" + encodeURIComponent(date));
  var list = el("business-day-history-list");
  var detail = el("history-day-detail");
  if (list) list.hidden = true;
  if (detail) detail.hidden = false;
  renderHistorySection("results", payload);
}
```

Use delegated click handling on `#business-day-history-list` so rerendering does not lose event handlers. `#history-back` restores the list and hides the detail. `renderHistorySection(section, payload)` owns the five detail tabs and passes the selected business-day payload only to history-scoped renderers; it must not overwrite `activeBusinessDate` or today’s workflow state.

- [ ] **Step 4: Move legacy operations under the correct date**

- Source batches render under “数据来源” and keep current delete warnings.
- Reconciliation warnings render under “待处理事项”.
- Manual non-oil and price-detail inputs render under “修正与补充数据”.
- Report history is filtered to the selected business date and rendered under “报表下载”.
- Remove data-center, report-management, imports, and alerts top-level view panels after their content has a new home.

- [ ] **Step 5: Run history and legacy behavior tests**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py::test_history_is_organized_by_business_day_not_backend_modules tests/test_import_batches.py tests/test_manual_supplements.py tests/test_report_archive.py -q
node --check src/petrol_station_app/static/app.js
```

Expected: all pass.

Checkpoint: every correction, source file, issue, and report has a visible business-day context.

---

### Task 8: Reshape Settings, Analytics, and Help

**Files:**
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: Write failing secondary-screen tests**

Add:

```python
def test_settings_groups_risk_and_keeps_dirty_actions_visible():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    settings = html.split('data-view="settings"')[1].split('<section class="view-panel"', 1)[0]

    for text in [
        "站点管理",
        "业务日与核对规则",
        "油枪、油罐和支付映射",
        "本地数据与备份",
        "操作日志",
        'id="settings-save-bar"',
        "有未保存修改",
        "放弃修改",
        "保存更改",
    ]:
        assert text in settings
    assert settings.index("保存更改") < settings.index("重新分析已导入订单")


def test_help_view_teaches_the_five_step_workday():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    help_view = html.split('data-view="help"')[1]
    for text in ["上传订单", "上传班报", "核对差异", "确认结果", "生成报表", "业务日"]:
        assert text in help_view
```

- [ ] **Step 2: Run and verify failure**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py::test_settings_groups_risk_and_keeps_dirty_actions_visible tests/test_static_ui.py::test_help_view_teaches_the_five_step_workday -q
```

Expected: FAIL.

- [ ] **Step 3: Reorder settings without changing storage semantics**

Use collapsible, semantic sections for mappings and logs. Add:

```html
<div id="settings-save-bar" class="settings-save-bar" hidden role="status" aria-live="polite">
  <span>有未保存修改</span>
  <button id="discard-station-settings" class="secondary-button" type="button">放弃修改</button>
  <button id="save-station-settings" class="primary-button" type="button">保存更改</button>
</div>
```

`setStationSettingsDirty(true)` shows the bar; successful save hides it. Keep the existing reanalysis modal but place its trigger in a separate danger zone below explanatory copy.

- [ ] **Step 4: Tighten analytics empty states**

Keep existing forecast and member logic. Remove filler KPI containers when no sample exists. Render one teaching empty state:

```javascript
function renderEmptyState(target, title, description) {
  if (!target) return;
  target.innerHTML = "";
  var empty = document.createElement("div");
  empty.className = "empty-state";
  var heading = document.createElement("strong");
  heading.textContent = title;
  var body = document.createElement("span");
  body.textContent = description;
  empty.appendChild(heading);
  empty.appendChild(body);
  target.appendChild(empty);
}

renderEmptyState(
  el("forecast-chart"),
  "需要至少 3 个业务日",
  "继续完成每天的订单导入和确认后，这里会显示销量趋势与预测。",
);
```

- [ ] **Step 5: Add static help content**

The help view explains:

- the five daily steps;
- `[08:00, 次日 08:00)` business-day rule;
- how to correct a wrong file;
- where local data is stored;
- how to fully exit both EXE processes;
- required Win7 SP1 update `KB3063858`.

- [ ] **Step 6: Run settings and analytics tests**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py tests/test_settings.py -q
node --check src/petrol_station_app/static/app.js
```

Expected: PASS after obsolete static assertions are intentionally updated to the approved design.

Checkpoint: low-frequency screens use the same vocabulary and no longer compete with daily work.

---

### Task 9: Implement the Accepted Visual System, Accessibility, and Responsive Rules

**Files:**
- Modify: `src/petrol_station_app/static/styles.css`
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: Write failing visual-contract tests**

Add:

```python
def test_redesign_css_matches_accepted_tokens_and_responsive_contract():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    for text in [
        "--brand-deep: #004b36",
        "--primary: #0a7d3a",
        "--page-bg: #f4f6f5",
        "--surface: #ffffff",
        "--ink: #101614",
        "--muted-ink: #56635e",
        ".workflow-steps",
        ".workflow-current-task",
        ".report-download-band",
        ".kpi-strip",
        ".business-day-list",
        ".settings-save-bar",
        "@media (max-width: 1180px)",
        "@media (max-width: 900px)",
        "@media (prefers-reduced-motion: reduce)",
    ]:
        assert text in css
    assert "backdrop-filter:" not in css
    assert "background-clip: text" not in css
```

Add:

```python
def test_core_redesign_controls_have_accessible_names_and_live_status():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'aria-label="今日工作进度"' in html
    assert 'aria-live="polite"' in html
    assert 'aria-label="报表下载"' in html
    assert 'aria-label="主导航"' in html
    assert 'aria-label="关闭明细"' in html
```

- [ ] **Step 2: Run and verify failure**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py::test_redesign_css_matches_accepted_tokens_and_responsive_contract tests/test_static_ui.py::test_core_redesign_controls_have_accessible_names_and_live_status -q
```

Expected: FAIL.

- [ ] **Step 3: Replace the root token layer**

At the top of `styles.css`:

```css
:root {
  --brand-deep: #004b36;
  --primary: #0a7d3a;
  --primary-hover: #086b33;
  --page-bg: #f4f6f5;
  --surface: #ffffff;
  --ink: #101614;
  --muted-ink: #56635e;
  --border: #dce4e0;
  --warning: #a66300;
  --warning-soft: #fff4dd;
  --error: #c9362b;
  --error-soft: #fdecea;
  --info: #1d6fc4;
  --radius-sm: 8px;
  --radius-md: 10px;
  --radius-lg: 12px;
  --sidebar-width: 224px;
  --drawer-width: 360px;
  --focus-ring: 0 0 0 3px rgba(29, 111, 196, 0.35);
}
```

Remove decorative sidebar gradients, global `backdrop-filter`, redundant old token aliases, and shadow-heavy card rules.

- [ ] **Step 4: Implement component geometry**

- Sidebar: fixed 224px, true deep green, selected row with shape plus text.
- Header: 64–72px, no action buttons, 1px bottom border.
- Workflow: horizontal at desktop, vertical below 900px.
- Current task: open two-column layout at desktop; single column below 900px.
- Report band: horizontal report rows and one primary download button.
- KPI strip: one surface with separators, not four independent floating cards.
- Charts: two columns above 1180px, one column below.
- Drawer: 360px desktop with layout reservation; fixed modal below 900px.
- Settings save bar: sticky near bottom of viewport only when dirty.

- [ ] **Step 5: Implement control states**

Every button/input/select has explicit default, hover, focus-visible, active, disabled, and loading styles. Use:

```css
button:focus-visible,
input:focus-visible,
select:focus-visible,
textarea:focus-visible,
[tabindex]:focus-visible {
  outline: 2px solid #1d6fc4;
  outline-offset: 2px;
  box-shadow: var(--focus-ring);
}

button[disabled] {
  cursor: not-allowed;
  opacity: 0.55;
}
```

- [ ] **Step 6: Add Firefox-safe responsive and reduced-motion rules**

Use standard media queries only. Do not make required layout depend on container queries, `:has`, Popover API, or `backdrop-filter`.

```css
@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    scroll-behavior: auto !important;
    transition-duration: 0.01ms !important;
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
  }
}
```

- [ ] **Step 7: Run static and compatibility tests**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py tests/test_python38_compatibility.py -q
node --check src/petrol_station_app/static/workflow-state.js
node --check src/petrol_station_app/static/app.js
```

Expected: PASS.

Checkpoint: production CSS and HTML reflect the accepted concepts without depending on unsupported effects.

---

### Task 10: Browser Fidelity and Interaction Verification

**Files:**
- No persistent QA scripts.
- Temporary screenshots: `/tmp/petrol-redesign-qa/*.png`

- [ ] **Step 1: Run an isolated local server**

Run:

```bash
env PETROL_STATION_HOME=/tmp/petrol-redesign-data PETROL_STATION_PORT=8877 .venv-check/bin/python run_server.py
```

Expected: `/api/health` returns `local-running`.

- [ ] **Step 2: Seed only project fixtures**

Run:

```bash
curl -s -F files=@tests/fixtures/order_details.xlsx http://127.0.0.1:8877/api/orders/import
curl -s -F files=@tests/fixtures/shift_report_2026-06-25.xlsx http://127.0.0.1:8877/api/shift-reports/import
```

Expected: order and shift import responses identify `2026-06-25`.

- [ ] **Step 3: Capture required states with the approved Chromium fallback**

Capture at 1440×1000 and 1366×768:

1. Empty step one.
2. Step two after order import.
3. Step three reconciliation.
4. Step four confirmation.
5. Step five report generation.
6. Completed dashboard.
7. Historical business-day list and detail.
8. Settings dirty save bar.
9. Chart detail drawer.
10. 900px responsive layout.

Use `/home/roy/.cache/ms-playwright/chromium-1228/chrome-linux64/chrome --headless` and CDP only because Firefox is unavailable in the build environment; final compatibility remains Firefox 115 ESR in the VM.

- [ ] **Step 4: Compare accepted concepts and implementation with `view_image`**

Inspect in one QA pass:

- accepted unfinished concept vs step-two screenshot;
- accepted complete concept vs completed-dashboard screenshot.

Write a fidelity ledger covering at least:

1. navigation width and selected state;
2. global header content;
3. single primary action;
4. workflow spacing and text hierarchy;
5. report band order;
6. KPI container model;
7. chart palette and direct labels;
8. bottom correction action;
9. 1366×768 clipping;
10. responsive drawer behavior.

Fix all material mismatches before continuing.

- [ ] **Step 5: Verify core interactions**

Keyboard and pointer checks:

- Tab order reaches current primary action first within main content.
- Enter/Space opens chart detail.
- Escape closes import dialog, report confirmation, and chart detail.
- Focus returns to the triggering control.
- Dirty settings prevent accidental station switch.
- Order import success advances to step two.
- Shift import advances to reconciliation.
- Confirmation advances to report generation.
- Report generation switches to dashboard.
- Return-to-workflow exposes correction controls without deleting data.

- [ ] **Step 6: Run the focused and full automated suites**

Run:

```bash
node --test tests/test_workflow_state_ui.mjs tests/test_smart_import_ui.mjs
node --check src/petrol_station_app/static/workflow-state.js
node --check src/petrol_station_app/static/app.js
.venv-check/bin/python -m pytest \
  tests/test_static_ui.py \
  tests/test_api.py \
  tests/test_smart_import.py \
  tests/test_import_batches.py \
  tests/test_shift_report_storage.py \
  tests/test_manual_supplements.py \
  tests/test_settings.py \
  tests/test_packaging.py \
  tests/test_python38_compatibility.py -q
.venv-check/bin/python -m pytest -q
```

Expected: all suites pass; only the pre-existing non-Windows real-DLL discovery skip is acceptable.

Checkpoint: browser render matches the accepted visual concepts and the complete workflow is functional.

---

### Task 11: Update Build Identity, Package, and Deliver

**Files:**
- Modify: `src/petrol_station_app/build_info.py`
- Modify: `deliverable/Windows7使用说明.txt`
- Modify: `docs/Windows7兼容性测试记录-2026-07-23.md`
- Output: `deliverable/PetrolStationApp-Win7-x86.exe`
- Output: `C:\Users\Roy\Desktop\ps-win7\PetrolStationApp-Win7-x86.exe`

- [ ] **Step 1: Write the failing build-id expectation**

Update the health assertion in `tests/test_api.py`:

```python
assert BUILD_ID == "win7-x86-20260728-daily-workspace1"
```

Run:

```bash
.venv-check/bin/python -m pytest tests/test_api.py::test_health_endpoint_reports_local_status -q
```

Expected: FAIL with the old build id.

- [ ] **Step 2: Update the build id and asset cache keys**

Set:

```python
BUILD_ID = "win7-x86-20260728-daily-workspace1"
```

Ensure `index.html` uses:

```html
<link rel="stylesheet" href="/styles.css?v=20260728-daily-workspace1" />
<script src="/workflow-state.js?v=20260728-daily-workspace1"></script>
<script src="/app.js?v=20260728-daily-workspace1"></script>
```

- [ ] **Step 3: Update customer-facing docs**

`Windows7使用说明.txt` must explain:

- start at “今日工作”;
- complete five steps in order;
- completed days automatically show the dashboard;
- reports download from the top report band;
- wrong files are corrected through “返回今日任务进行修正”;
- use `Ctrl+F5` after replacing the EXE if Firefox shows cached UI;
- KB3063858 remains required for the tested Win7 environment.

Append the build id, test commands, browser fallback note, and pending/complete Win7 VM result to the compatibility record.

- [ ] **Step 4: Run final pre-build verification**

Run:

```bash
/mnt/c/Python38-32/python.exe -m compileall -q src desktop_launcher.py build_exe.py build_win7_x86.py
.venv-check/bin/python -m pytest -q
node --test tests/test_workflow_state_ui.mjs tests/test_smart_import_ui.mjs
node --check src/petrol_station_app/static/workflow-state.js
node --check src/petrol_station_app/static/app.js
```

Expected: all pass.

- [ ] **Step 5: Build with the existing Win7 x86 chain**

Run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command '$env:PYTHON38_X86="C:\Python38-32\python.exe"; $env:UCRT_X86_DIR="C:\Program Files (x86)\Windows Kits\10\Redist\10.0.19041.0\ucrt\DLLs\x86"; & "\\wsl.localhost\Ubuntu-24.04\home\roy\petrol-station\tools\build_win7_x86.ps1"; exit $LASTEXITCODE'
```

Expected: exit 0 and rebuilt `deliverable/PetrolStationApp-Win7-x86.exe`.

- [ ] **Step 6: Validate the deliverable**

Run:

```bash
file deliverable/PetrolStationApp-Win7-x86.exe
objdump -f deliverable/PetrolStationApp-Win7-x86.exe
sha256sum deliverable/PetrolStationApp-Win7-x86.exe
```

Expected:

- PE32 executable;
- machine `i386`;
- a new recorded SHA-256.

Start the built EXE with an isolated data directory and verify `/api/health` returns build id `win7-x86-20260728-daily-workspace1`.

- [ ] **Step 7: Replace the fixed shared deliverable safely**

Before copying:

1. Read the current desktop EXE hash.
2. Confirm no `PetrolStationApp-Win7-x86.exe` process is running.
3. Copy the previous desktop EXE to `/tmp/PetrolStationApp-Win7-x86-pre-daily-workspace1.exe`.
4. Copy the new EXE and updated documents directly into:

```text
C:\Users\Roy\Desktop\ps-win7
```

Do not create a new delivery folder.

- [ ] **Step 8: Verify the copied file**

Run:

```bash
file /mnt/c/Users/Roy/Desktop/ps-win7/PetrolStationApp-Win7-x86.exe
sha256sum deliverable/PetrolStationApp-Win7-x86.exe /mnt/c/Users/Roy/Desktop/ps-win7/PetrolStationApp-Win7-x86.exe
```

Expected: both hashes match and the desktop file is PE32/i386.

- [ ] **Step 9: Perform the final Win7 Firefox 115 ESR acceptance**

In the Win7 SP1 VM:

1. End all old EXE processes.
2. Start the new EXE and confirm the build id in logs.
3. Press `Ctrl+F5`.
4. Complete order import, shift import, reconciliation, confirmation, report generation, dashboard switch, report download, correction return, history view, settings save, and chart drawer.
5. Confirm no console/ASGI errors and no clipped primary controls at the VM resolution.

Record the result in `docs/Windows7兼容性测试记录-2026-07-23.md`.

Checkpoint: the fixed shared EXE is byte-identical to the verified build and ready for customer testing.

---

## Plan Self-Review

### Spec coverage

- New IA and removed module-centric navigation: Tasks 4 and 7.
- Five-step guided flow: Tasks 3 and 5.
- Automatic completed dashboard: Tasks 2, 3, and 6.
- Report downloads and regeneration: Tasks 2 and 6.
- Historical business-day organization: Task 7.
- Settings risk separation and dirty actions: Task 8.
- Analytics and help: Task 8.
- Visual system, accessibility, responsive behavior: Tasks 1 and 9.
- Firefox 115 ESR and Win7 x86: Tasks 9–11.
- Fixed desktop delivery path: Task 11.

### Placeholder scan

The plan contains no `TBD`, `TODO`, “implement later”, or undefined “similar to” steps. Each new helper named by a later task is introduced in the same or an earlier task.

### Type and naming consistency

- Backend field is consistently `latest_report`.
- Workflow global is consistently `PetrolWorkflow`.
- Main views are consistently `today`, `history`, `analytics`, `settings`, and `help`.
- Completed state container is consistently `completed-dashboard`.
- Build id is consistently `win7-x86-20260728-daily-workspace1`.
