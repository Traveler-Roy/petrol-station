# 分离导入入口与结果状态 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将订单明细和综合班报拆成明确入口，并在导入完成后显示真实结果状态。

**Architecture:** 前端为同一个安全的预览/提交流程增加入口模式（订单或班报），不改变后端文件解析与提交协议。入口模式只影响前端可选文件的提示和预览显示；后端仍是最终校验者。订单提交成功关闭弹窗并加载导入业务日，班报提交成功保留结果说明。

**Tech Stack:** FastAPI 静态页面、原生 JavaScript、CSS、pytest 静态回归测试。

---

### Task 1: 为拆分入口写失败的静态回归

**Files:**
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: 写失败测试**

```python
def test_import_entries_are_separate_and_customer_reference_upload_is_not_exposed():
    assert 'id="order-upload-trigger"' in html
    assert 'id="shift-upload-trigger"' in html
    assert '客户历史对照表' not in first_use_card
    assert 'import-references' not in html
```

- [ ] **Step 2: 验证 RED**

Run: `.venv-check/bin/python -m pytest tests/test_static_ui.py -q`

Expected: FAIL，因为页面当前只有通用入口且仍展示客户历史对照表。

- [ ] **Step 3: 为提交结果与入口模式写失败测试**

```python
def test_smart_import_uses_entry_mode_and_updates_result_status_before_order_dialog_closes():
    assert 'smartImportMode' in js
    assert '状态：已导入' in js
    assert 'closeSmartImportAfterOrderSuccess' in js
    assert 'item.kind === "order" && item.status === "imported"' in js
```

- [ ] **Step 4: 验证第二个 RED**

Run: `.venv-check/bin/python -m pytest tests/test_static_ui.py -q`

Expected: FAIL，因为当前没有入口模式与结果行状态替换逻辑。

### Task 2: 实现订单、班报独立入口及预览约束

**Files:**
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `src/petrol_station_app/static/styles.css`

- [ ] **Step 1: 增加明确按钮**

```html
<button id="order-upload-trigger" type="button">上传订单明细</button>
<button id="shift-upload-trigger" type="button">上传综合班报</button>
<input id="order-import-files" type="file" accept=".xlsx,.xls" multiple />
<input id="shift-import-files" type="file" accept=".xlsx,.xls" multiple />
```

- [ ] **Step 2: 为入口保存模式并调用相同预览接口**

```javascript
let smartImportMode = null;

function openSmartImportPicker(mode, trigger) {
  smartImportMode = mode;
  const picker = el(mode === "shift_report" ? "shift-import-files" : "order-import-files");
  if (picker) picker.click();
}
```

- [ ] **Step 3: 在预览渲染中仅将当前入口期待类型设为默认可导入**

```javascript
const expected = smartImportMode === "shift_report" ? "shift_report" : "order";
pick.checked = item.kind === expected && item.status === "ready";
if (item.kind !== expected && item.status === "ready") {
  itemMessage = "请通过对应入口上传此文件。";
}
```

- [ ] **Step 4: 删除客户历史上传的客户可见入口和文案，保留已有补录表单**

- [ ] **Step 5: 运行静态测试**

Run: `.venv-check/bin/python -m pytest tests/test_static_ui.py -q`

Expected: PASS。

### Task 3: 实现提交后的真实状态和关闭规则

**Files:**
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `src/petrol_station_app/static/styles.css`
- Test: `tests/test_static_ui.py`

- [ ] **Step 1: 将提交响应映射回预览行**

```javascript
function markSmartImportRowsCommitted(payload) {
  (payload.files || []).forEach((result) => {
    const row = document.querySelector('[data-smart-import-file-id="' + result.id + '"]');
    if (!row) return;
    const state = row.querySelector(".smart-import-state");
    if (state) state.textContent = result.status === "imported" ? "已导入" : "已跳过";
  });
}
```

- [ ] **Step 2: 订单成功时先更新状态，再刷新并关闭预览卡**

```javascript
markSmartImportRowsCommitted(payload);
if ((payload.order_business_dates || []).length) {
  await loadDashboardDays();
  await loadDashboardDay(payload.order_business_dates[0]);
  setSmartImportDialogOpen(false);
}
```

- [ ] **Step 3: 班报提交成功时保留结果并显示等待同日订单说明**

```javascript
if (payload.waiting_for_order) {
  appendSmartImportText(target, "p", "班报已保存，等待同日订单后自动对账。", "smart-import-result-waiting");
}
```

- [ ] **Step 4: 错日确认仅保留给同一次预览中实际选中的订单与班报**

- [ ] **Step 5: 运行前端与接口回归**

Run: `.venv-check/bin/python -m pytest tests/test_static_ui.py tests/test_smart_import.py tests/test_api.py -q && node --check src/petrol_station_app/static/app.js`

Expected: PASS。

### Task 4: 验证边界说明与交付

**Files:**
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: 在订单预览提示中显示当前业务日边界**

```javascript
status.textContent = "按当前业务日边界 " + payload.boundary + " 识别；业务日从表内支付时间确定。";
```

- [ ] **Step 2: 运行业务日与完整重点回归**

Run: `.venv-check/bin/python -m pytest tests/test_business_days.py tests/test_parser.py tests/test_smart_import.py tests/test_static_ui.py tests/test_api.py tests/test_settings.py -q`

Expected: PASS。

- [ ] **Step 3: 重建后交付**

Run: 既有 `tools/build_win7_x86.ps1` 构建链；检查 PE32/i386、`/api/health` build id、哈希；将标准 EXE、说明与兼容记录直接更新到 `C:\Users\Roy\Desktop\ps-win7` 根目录。
