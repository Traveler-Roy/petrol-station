# 设置重算与明细抽屉 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 提供可确认的历史订单业务日重算、明确的配置保存交互和不遮挡看板的响应式明细抽屉。

**Architecture:** 存储层只重新关联 `order_records.business_day_id`，根据已保存的支付时间和当前边界计算目标日；班报、手工补录、参考表和已生成报表不自动移动。API 返回迁移摘要及未移动关联数据警告。前端将普通配置保存与显式历史重算分开，抽屉则以桌面保留工作区空间、小屏覆盖的方式布局。

**Tech Stack:** FastAPI、SQLite、pandas、原生 JavaScript/CSS、pytest、Node 内置测试。

---

### Task 1: 订单业务日重算存储层和 API

**Files:**
- Modify: `src/petrol_station_app/storage.py`
- Modify: `src/petrol_station_app/app.py`
- Modify: `tests/test_api.py`

- [ ] **Step 1: 写失败 API 测试**

```python
def test_rebuild_order_business_days_reassigns_archived_orders_only():
    # 按 09:00 导入 2026-07-24 08:02 订单，先归到 2026-07-23
    # 将边界保存为 08:00 后调用确认重算 API
    # 断言订单只存在于 2026-07-24；班报/手工补录未被自动移动；响应有 moved_orders
```

- [ ] **Step 2: 验证 RED**

Run: `.venv-check/bin/python -m pytest tests/test_api.py::test_rebuild_order_business_days_reassigns_archived_orders_only -q`

Expected: FAIL/404，因为重算 API 不存在。

- [ ] **Step 3: 写最小事务实现**

```python
def rebuild_order_business_days(station_name: str, boundary: str) -> dict[str, Any]:
    # 读取本站所有 order_records 及 payment_time
    # 对每条记录调用 business_date_for(payment_time, boundary)
    # 创建需要的 business_days，再更新 business_day_id
    # 事务完成后返回 moved_orders、affected_dates 和没有自动移动的关联数据计数
```

API:

```python
@app.post("/api/settings/rebuild-order-business-days")
def rebuild_order_business_days_endpoint(request: RebuildBusinessDaysRequest) -> dict:
    if not request.confirm:
        raise HTTPException(status_code=400, detail="请确认后再重新分析已导入订单。")
    return rebuild_order_business_days(_active_station(), station_settings()["business_day_boundary"])
```

- [ ] **Step 4: 验证 GREEN 和隔离**

Run: `.venv-check/bin/python -m pytest tests/test_api.py tests/test_business_days.py tests/test_reports.py -q`

Expected: PASS。

### Task 2: 设置保存状态和显式重算交互

**Files:**
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `src/petrol_station_app/static/styles.css`
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: 写失败静态测试**

```python
def test_settings_show_dirty_state_save_discard_and_explicit_reanalysis_confirmation():
    assert 'id="save-station-settings"' in html
    assert 'id="discard-station-settings"' in html
    assert 'id="rebuild-order-business-days"' in html
    assert 'id="rebuild-business-days-dialog"' in html
    assert 'setStationSettingsDirty' in js
```

- [ ] **Step 2: 验证 RED**

Run: `.venv-check/bin/python -m pytest tests/test_static_ui.py -q`

Expected: FAIL，因为没有放弃修改和确认重算交互。

- [ ] **Step 3: 实现保存与放弃修改**

```javascript
function setStationSettingsDirty(dirty) {
  settingsDirty = dirty;
  el("save-station-settings").disabled = !dirty;
  el("discard-station-settings").disabled = !dirty;
  el("station-settings-status").textContent = dirty ? "有未保存修改。" : savedText;
}
```

所有 settings 输入、映射新增/删除/编辑调用该函数；放弃修改重新调用 `loadStationSettings()`。

- [ ] **Step 4: 实现确认重算对话框和提交结果**

```javascript
async function rebuildOrderBusinessDays() {
  const result = await fetchJson("/api/settings/rebuild-order-business-days", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirm: true }),
  });
  await loadCurrentDashboard();
  setStationSettingsDirty(false);
}
```

确认框必须说明仅重算订单，不移动班报/补录/历史报表，并显示返回摘要。

- [ ] **Step 5: 验证前端回归**

Run: `.venv-check/bin/python -m pytest tests/test_static_ui.py tests/test_api.py -q && node --check src/petrol_station_app/static/app.js`

Expected: PASS。

### Task 3: 响应式明细抽屉

**Files:**
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `src/petrol_station_app/static/styles.css`
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: 写失败静态测试**

```python
def test_chart_detail_drawer_reserves_desktop_space_and_has_structured_header():
    assert 'class="chart-detail-drawer-header"' in html
    assert 'chart-detail-open' in css and 'padding-right' in css
    assert 'chart-detail-summary' in html
    assert 'chart-detail-all-items' in js
```

- [ ] **Step 2: 验证 RED**

Run: `.venv-check/bin/python -m pytest tests/test_static_ui.py -q`

Expected: FAIL，因为现有抽屉覆盖工作区且仅渲染选中项。

- [ ] **Step 3: 实现结构与完整内容**

```javascript
// 选中项在 summary 中展示；all-items 始终渲染全部 rows，并为选中项加 active。
```

```html
<aside ...>
  <header class="chart-detail-drawer-header">...</header>
  <section id="chart-detail-summary"></section>
  <section id="chart-detail"></section>
</aside>
```

- [ ] **Step 4: 实现桌面预留与小屏覆盖 CSS**

```css
@media (min-width: 1181px) {
  body.chart-detail-open .workspace { padding-right: var(--chart-detail-drawer-width); }
}
.chart-detail-backdrop { background: rgba(11, 24, 18, .05); }
.chart-detail-drawer { overflow-y: auto; }
```

- [ ] **Step 5: 验证关闭、焦点与回归**

Run: `.venv-check/bin/python -m pytest tests/test_static_ui.py -q && node --check src/petrol_station_app/static/app.js`

Expected: PASS。

### Task 4: 整体验证和交付构建

**Files:**
- Modify: `deliverable/Windows7使用说明.txt`
- Modify: `docs/Windows7兼容性测试记录-2026-07-23.md`

- [ ] **Step 1: 运行重点全套**

Run: `.venv-check/bin/python -m pytest tests/test_api.py tests/test_business_days.py tests/test_parser.py tests/test_smart_import.py tests/test_static_ui.py tests/test_settings.py tests/test_reports.py -q && node --test tests/test_smart_import_ui.mjs && node --check src/petrol_station_app/static/app.js`

- [ ] **Step 2: 更新说明**

说明新增：修改业务日边界后，普通保存仅影响以后导入；需在设置中明确确认“重新分析已导入订单”才能修正旧归属，且班报/手工补录不会自动移动。

- [ ] **Step 3: 重建并交付**

用既有 Win7 x86 构建链更新 build id，核验 PE32/i386、health build id、hash；仅把标准 EXE、说明和记录更新到 `C:\Users\Roy\Desktop\ps-win7` 根目录。
