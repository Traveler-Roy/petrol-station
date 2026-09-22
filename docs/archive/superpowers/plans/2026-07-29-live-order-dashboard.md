# 实时订单看板 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 订单明细导入后，在未完成班报和报表流程时立即显示经营看板。

**Architecture:** 复用已完成态看板的 KPI 与图表渲染函数，为工作流模式增加独立的实时预览容器。工作流状态机仍返回当前待办步骤，预览仅由订单摘要是否存在决定。

**Tech Stack:** 原生 JavaScript、HTML、CSS、Node 状态机测试、pytest 静态页面测试。

---

### Task 1: 为实时预览建立失败测试

**Files:**
- Modify: `tests/test_workflow_state_ui.mjs`
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: 写入失败测试**

```javascript
assert.equal(PetrolWorkflow.shouldShowLiveDashboard({ summary: {}, shift_report: null }), true);
assert.equal(PetrolWorkflow.shouldShowLiveDashboard(null), false);
```

```python
assert 'id="live-order-dashboard"' in html
assert '实时经营看板（订单数据）' in html
```

- [ ] **Step 2: 验证失败**

Run: `node tests/test_workflow_state_ui.mjs && .venv-check/bin/python -m pytest tests/test_static_ui.py -q`

Expected: 状态机因 `shouldShowLiveDashboard` 未定义失败。

### Task 2: 增加实时预览容器与状态机判断

**Files:**
- Modify: `src/petrol_station_app/static/workflow-state.js`
- Modify: `src/petrol_station_app/static/index.html`

- [ ] **Step 1: 实现最小状态函数**

```javascript
function shouldShowLiveDashboard(payload) {
  return Boolean(payload && payload.summary);
}
```

- [ ] **Step 2: 添加工作流模式可见的预览区域**

```html
<section id="live-order-dashboard" hidden aria-label="实时经营看板">
  <header><h2>实时经营看板（订单数据）</h2><p>班报核对和正式报表仍待完成。</p></header>
  <section id="live-order-kpi-strip"></section>
  <section id="live-order-chart-layout"></section>
</section>
```

- [ ] **Step 3: 验证测试通过**

Run: `node tests/test_workflow_state_ui.mjs && .venv-check/bin/python -m pytest tests/test_static_ui.py -q`

Expected: PASS。

### Task 3: 在工作流模式渲染实时看板

**Files:**
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `src/petrol_station_app/static/styles.css`

- [ ] **Step 1: 使用现有完成态渲染函数渲染预览**

```javascript
function renderLiveOrderDashboard(payload, visible) {
  var panel = el("live-order-dashboard");
  panel.hidden = !visible;
  if (!visible) return;
  renderCompletedKpis(payload.summary || {});
  renderCompletedCharts(payload);
}
```

- [ ] **Step 2: 在 `renderTodayWorkspace` 中调用**

```javascript
var liveVisible = PetrolWorkflow.shouldShowLiveDashboard(payload) && state.mode !== "dashboard";
renderLiveOrderDashboard(payload, liveVisible);
```

- [ ] **Step 3: 添加紧凑布局样式**

```css
.live-order-dashboard { margin-top: 20px; }
.live-order-dashboard > header { display: flex; justify-content: space-between; }
```

- [ ] **Step 4: 回归验证**

Run: `node --check src/petrol_station_app/static/app.js && node tests/test_workflow_state_ui.mjs && .venv-check/bin/python -m pytest -q`

Expected: 全部通过。
