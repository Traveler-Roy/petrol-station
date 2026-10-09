# 智能导入与首次使用引导 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让首次使用者通过一个统一入口预览并确认导入多个 Excel，同时宽容处理缺少便利店表、附加表和班报先于订单的正常业务场景。

**Architecture:** 保留现有订单、班报、参考表的持久化函数，在 `smart_import.py` 中增加短期预览批次：预览阶段只将文件和不含订单内容的 manifest 写入 `runtime/uploads/previews`；确认阶段根据 manifest 调用既有解析器和记录函数。前端将旧的两个上传触发器统一到一个多文件选择器和确认弹窗，并以业务日而非文件名组织预览结果。

**Tech Stack:** Python 3.8、FastAPI、pandas/openpyxl、SQLite、原生 HTML/CSS/JavaScript、pytest、PyInstaller 5.13.2、Windows Python 3.8 x86。

---

## File structure

- Modify: `src/petrol_station_app/parser.py` — 订单格式规则：便利店表可选，附加表只给提示。
- Create: `src/petrol_station_app/smart_import.py` — 预览批次存储、文件识别、日期配对检查、确认导入和受控清理。
- Modify: `src/petrol_station_app/app.py` — 智能导入预览/确认 API，复用既有持久化路径。
- Modify: `src/petrol_station_app/static/index.html` — 统一上传控件、首次使用操作卡、预览确认对话框。
- Modify: `src/petrol_station_app/static/app.js` — 多文件预览、勾选/日期选择/错日确认、结果刷新。
- Modify: `src/petrol_station_app/static/styles.css` — 操作卡、导入预览列表和状态样式。
- Modify: `src/petrol_station_app/build_info.py` — 发布构建标识。
- Modify: `tests/test_parser.py` — 缺便利店和附加“闪付”表回归。
- Create: `tests/test_smart_import.py` — 预览不落库、确认导入、部分成功、重复、参考表日期和错日防护 API 回归。
- Modify: `tests/test_static_ui.py` — 首次操作卡、统一入口和无障碍/安全渲染断言。
- Modify: `tests/test_api.py` — 默认 08:00 业务日切点与直接订单导入兼容回归。
- Modify: `deliverable/Windows7使用说明.txt` — 智能导入使用步骤和业务日切点说明，保持 UTF-8 BOM。
- Modify: `docs/Windows7兼容性测试记录-2026-07-23.md` — 新构建标识、测试与 Windows 冒烟记录。

当前工作目录不是有效 Git 仓库。不要初始化仓库、不要创建提交；每个任务以测试命令和结果作为检查点。

### Task 1: 放宽订单工作簿规则，并保留明确诊断

**Files:**
- Modify: `src/petrol_station_app/parser.py:8-82`
- Test: `tests/test_parser.py`

- [ ] **Step 1: 写出缺便利店、含闪付表的失败回归测试**

在 `tests/test_parser.py` 添加临时 XLSX helper，写入最小合法的“油品”和“加油卡充值”DataFrame，以及无商品列的“闪付”DataFrame：

```python
def test_order_workbook_allows_missing_store_sheet_and_reports_extra_sheet(tmp_path):
    target = tmp_path / "orders-with-flash-pay.xlsx"
    with pd.ExcelWriter(target, engine="openpyxl") as writer:
        _fuel_frame().to_excel(writer, sheet_name="油品", index=False)
        _recharge_frame().to_excel(writer, sheet_name="加油卡充值", index=False)
        _flash_pay_frame().to_excel(writer, sheet_name="闪付", index=False)

    validation = validate_order_workbook(target)

    assert validation.ok is True
    assert "未发现便利店 sheet，便利店订单将按 0 统计。" in validation.warnings
    assert "发现未纳入统计的附加表：闪付。" in validation.warnings
    workbook = load_order_workbook(target)
    assert workbook.store.empty
```

再添加一个保留防线的测试，证明“油品”或“加油卡充值”缺失仍失败，并在 errors 中指出具体 sheet。

- [ ] **Step 2: 运行测试，确认现有规则失败**

Run:

```bash
.venv-check/bin/python -m pytest -q -p no:cacheprovider tests/test_parser.py::test_order_workbook_allows_missing_store_sheet_and_reports_extra_sheet
```

Expected: FAIL，错误包含 `缺少 sheet：便利店`。

- [ ] **Step 3: 最小化修改验证和加载规则**

在 `parser.py` 使用以下稳定的规则边界：

```python
REQUIRED_ORDER_SHEETS = {"油品", "加油卡充值"}
OPTIONAL_STORE_SHEET = "便利店"

EMPTY_STORE_COLUMNS = ["订单号", "支付时间", "支付方式", "商品名称", "数量", "实付金额"]
```

`validate_order_workbook()` 应只要求两个核心 sheet；仅在“便利店”存在时校验其 `STORE_REQUIRED_COLUMNS`。缺少便利店时加入固定 warning。计算 `extra_sheets = sorted(sheet_set - REQUIRED_ORDER_SHEETS - {OPTIONAL_STORE_SHEET})`，每个额外表加入 `发现未纳入统计的附加表：{name}。` warning。

`load_order_workbook()` 在便利店不存在时构造：

```python
store = pd.DataFrame(columns=EMPTY_STORE_COLUMNS)
```

仍然对核心 sheet 的缺列返回精确 `"油品 sheet 缺少字段：支付时间"` 或 `"加油卡充值 sheet 缺少字段：实付金额"` 形式的消息。不要把“闪付”映射到任何业务金额。

- [ ] **Step 4: 运行 parser 回归测试**

Run:

```bash
.venv-check/bin/python -m pytest -q -p no:cacheprovider tests/test_parser.py
```

Expected: PASS；新用例确认缺便利店成功、闪付提示、核心表仍严格。

### Task 2: 实现持久化的智能导入预览和确认服务

**Files:**
- Create: `src/petrol_station_app/smart_import.py`
- Modify: `src/petrol_station_app/app.py:1-75,317-455`
- Test: `tests/test_smart_import.py`

- [ ] **Step 1: 写预览不会落库的 API 测试**

创建 `tests/test_smart_import.py`。用唯一站点名、临时构造的订单/闪付 XLSX 和现有班报 fixture 发起：

```python
response = client.post(
    "/api/smart-import/preview",
    data={"station": station},
    files=[
        ("files", ("orders.xlsx", order_bytes, XLSX_MIME)),
        ("files", ("shift.xlsx", shift_file, XLSX_MIME)),
        ("files", ("unknown.xlsx", b"not-an-xlsx", XLSX_MIME)),
    ],
)
assert response.status_code == 200
payload = response.json()
assert payload["preview_id"]
assert [item["kind"] for item in payload["files"]] == ["order", "shift_report", "unknown"]
assert payload["files"][0]["status"] == "ready"
assert "闪付" in payload["files"][0]["messages"][-1]
assert client.get("/api/business-days").json()["days"] == []
```

使用 unique station 后断言没有正式订单、班报或参考表记录。为本测试的 station 在 finally 中恢复原站点设置。

- [ ] **Step 2: 写错日、参考表和部分成功的失败测试**

添加以下三个测试：

```python
def test_smart_import_requires_acknowledgement_for_order_shift_date_mismatch():
    # 订单支付时间归属 2026-07-24，班报 fixture 归属 2026-06-25。
    # preview 标记 requires_date_acknowledgement。
    # selected 同时包含两者、confirm_date_mismatch=False 时 POST confirm 返回 409。

def test_smart_import_requires_reference_business_date():
    # 预览一个 sales_daily fixture，文件状态为 needs_business_date。
    # 未提供 reference_business_date 的确认请求返回 422。

def test_smart_import_commits_valid_files_and_skips_unknown_file():
    # 确认一个 ready order 和一个 unknown 文件。
    # 结果含 imported=1、skipped=1，订单业务日可由 GET /api/business-days/{date} 读取。
```

- [ ] **Step 3: 运行测试，确认端点不存在**

Run:

```bash
.venv-check/bin/python -m pytest -q -p no:cacheprovider tests/test_smart_import.py
```

Expected: FAIL，404 或缺少 smart-import API。

- [ ] **Step 4: 新建 `smart_import.py`，定义预览 manifest 和受控清理**

实现下列公开函数，保持所有返回值 JSON 可序列化：

```python
def preview_directory(preview_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", preview_id):
        raise ValueError("导入预览已失效，请重新选择文件。")
    return uploads_dir() / "previews" / preview_id

def cleanup_expired_previews(max_age_seconds: int = 7200) -> None:
    previews_root = uploads_dir() / "previews"
    now = time.time()
    for candidate in previews_root.iterdir() if previews_root.exists() else []:
        if candidate.is_dir() and candidate.parent == previews_root and now - candidate.stat().st_mtime > max_age_seconds:
            shutil.rmtree(candidate)

def create_preview(files: list[dict[str, Any]], station_name: str, boundary: str) -> dict[str, Any]:
    return _write_preview_manifest(files, station_name, boundary)

def load_preview(preview_id: str) -> dict[str, Any]:
    return json.loads((preview_directory(preview_id) / "manifest.json").read_text(encoding="utf-8"))

def commit_preview(
    preview_id: str,
    station_name: str,
    selections: list[dict[str, Any]],
    confirm_date_mismatch: bool,
) -> dict[str, Any]:
    return _commit_manifest(load_preview(preview_id), station_name, selections, confirm_date_mismatch)
```

`preview_directory()` 必须只接受 32 位十六进制 UUID，返回 `uploads_dir() / "previews" / preview_id`；任何不匹配的 id 抛出 `ValueError("导入预览已失效，请重新选择文件。")`。`cleanup_expired_previews()` 只删除该固定目录下、修改时间早于两小时的子目录，使用 `shutil.rmtree()` 前逐个验证 parent 为 previews 目录。

`create_preview()` 对每个 staged path 依次：

1. 调用 `validate_order_workbook()`；成功时调用 `load_order_workbook()` 和 `split_order_workbook(workbook, boundary)`，产生 `kind="order"`、`business_dates`、warnings 和 `status="ready"`。
2. 否则调用 `validate_shift_report()`；成功时调用 `load_shift_report()`，产生 `kind="shift_report"`、`business_dates=[report.shift_date]`。
3. 否则调用 `parse_customer_reference()`；成功时产生 `kind="reference"`、`status="needs_business_date"`、`report_type`。
4. 全部失败时产生 `kind="unknown"`、`status="skipped"`，message 使用每个识别器给出的简短中文原因，绝不含 Python traceback。

manifest 仅保存 `file_id`、安全文件名、hash、suffix、相对 staged path、kind、status、messages、business_dates、report_type、created_at 和 station；不得保存订单行、客户字段或金额。计算 order/shift 日期集合；两者都非空且集合不同则在 manifest 写 `requires_date_acknowledgement=True`。

实现轻量 storage 查询 helper：

```python
def imported_file_kinds(file_hash: str, station_name: str) -> set[str]:
    with connect() as connection:
        order = connection.execute(
            "SELECT 1 FROM order_import_batches WHERE station_name = ? AND file_hash = ? LIMIT 1",
            (station_name, file_hash),
        ).fetchone()
        shift = connection.execute(
            "SELECT 1 FROM shift_report_imports WHERE station_name = ? AND file_hash = ? LIMIT 1",
            (station_name, file_hash),
        ).fetchone()
        reference = connection.execute(
            "SELECT 1 FROM customer_references WHERE station_name = ? AND file_hash = ? LIMIT 1",
            (station_name, file_hash),
        ).fetchone()
    return {kind for kind, row in (("order", order), ("shift_report", shift), ("reference", reference)) if row}
```

它只查询既有 `order_import_batches`、`shift_report_imports`、`customer_references` 的 `file_hash` 和 station，用于把预览项标为 `duplicate`；不增加数据库表。

- [ ] **Step 5: 实现确认导入，复用既有持久化函数**

`commit_preview()` 必须：

1. 加载 manifest 并拒绝 station 不一致。
2. 用 `file_id` 建立 selection 映射；未知、重复和未选择项作为 skipped 返回，且不读取其内容。
3. 若同时选择订单和班报、manifest 的 `requires_date_acknowledgement` 为真、且 `confirm_date_mismatch` 为假，抛出 `ValueError("订单和班报业务日不一致，请确认分别导入后继续。")`。
4. 对 order：从 staged path 加载、按 manifest boundary split，复制到 `uploads/incoming/<hash前16位>/` 后调用 `log_order_import_diagnostics()` 和 `record_order_import()`。
5. 对 shift report：加载后复制到 `uploads/shift_reports/<hash前16位>/`，调用 `record_shift_report_import()`；如果该业务日尚无 `load_business_day_workbook()`，在结果写 `waiting_for_order=True`，不调用 `_business_day_payload()`。
6. 对 reference：只有 selection 的 `reference_business_date` 是 `YYYY-MM-DD`，并且属于 `existing business_days(station)` 或本次成功的 order/shift dates 时才复制到 `uploads/references/<date>/<hash前16位>/` 并调用 `record_reference_import()`；否则抛出 `ValueError("请为客户历史参考表选择本次或已有的业务日。")`。
7. 成功后删除该 preview directory；失败时保留 preview directory 以便用户修正选择或重试。所有返回项含 file_id、filename、kind、status、business_dates、messages 和 import result。

- [ ] **Step 6: 在 `app.py` 公开 API**

添加请求模型：

```python
class SmartImportSelection(BaseModel):
    file_id: str
    selected: bool = True
    reference_business_date: Optional[str] = None

class SmartImportCommitRequest(BaseModel):
    preview_id: str
    selections: list[SmartImportSelection]
    confirm_date_mismatch: bool = False
```

添加：

```python
@app.post("/api/smart-import/preview")
async def preview_smart_import(files: list[UploadFile] = File(...), station: Optional[str] = Form(None)) -> dict:
    return await _stage_and_preview(files, station)

@app.post("/api/smart-import/commit")
def commit_smart_import(request: SmartImportCommitRequest) -> dict:
    return _commit_preview_request(request)
```

预览端点在 `uploads/previews/<uuid>/files/` 写原始文件，使用 `safe_filename()`，写入前调用 `cleanup_expired_previews()`；传给 `create_preview()` 的每个 dict 包含已算好的 SHA-256、byte_count、suffix、filename、relative staged path。`ValueError` 转为 409（日期确认缺失）或 422（选择/日期不完整），并保留易读中文 `detail`。确认端点只对本次成功导入的订单日期构造 `_business_day_payload()`，避免班报先到时触发“没有找到结构化订单”。

原 `/api/orders/import`、`/api/shift-reports/import` 和 `/api/references/import` 保持兼容；直接订单端点因 Task 1 同样接受缺便利店表。

- [ ] **Step 7: 运行服务层测试**

Run:

```bash
.venv-check/bin/python -m pytest -q -p no:cacheprovider tests/test_smart_import.py tests/test_parser.py tests/test_api.py tests/test_shift_report_storage.py
```

Expected: PASS。特别确认 preview 不落库、确认后才落库、错日 409、参考表未选日期 422、坏文件不阻断有效订单、班报先到是 waiting 而非 404。

### Task 3: 构建首次使用操作卡和统一导入预览 UI

**Files:**
- Modify: `src/petrol_station_app/static/index.html:37-108`
- Modify: `src/petrol_station_app/static/app.js:1-240,1550-1735`
- Modify: `src/petrol_station_app/static/styles.css`
- Test: `tests/test_static_ui.py`

- [ ] **Step 1: 写静态 UI 失败测试**

在 `tests/test_static_ui.py` 添加：

```python
def test_static_ui_has_smart_import_first_use_card_and_safe_preview_controls():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="smart-import-files"' in html
    assert 'type="file"' in html and 'id="smart-import-files"' in html
    assert 'id="smart-import-dialog"' in html
    assert "从这里开始：导入营业数据" in html
    assert "multiple" in html.split('id="smart-import-files"', 1)[1].split(">", 1)[0]
    assert "/api/smart-import/preview" in js
    assert "/api/smart-import/commit" in js
    assert "function renderSmartImportPreview" in js
    assert "function confirmSmartImport" in js
```

添加一条断言，文件名/服务端消息渲染使用 `textContent`，而非将 `filename` 直接拼接到 `innerHTML`。

- [ ] **Step 2: 运行静态测试，确认 RED**

Run:

```bash
.venv-check/bin/python -m pytest -q -p no:cacheprovider tests/test_static_ui.py::test_static_ui_has_smart_import_first_use_card_and_safe_preview_controls
```

Expected: FAIL，缺少 smart import HTML/API 字符串。

- [ ] **Step 3: 添加 HTML 结构**

在 topbar 用一个 `智能导入` 按钮取代/补充现有订单与班报上传触发器；添加唯一隐藏多文件 input：

```html
<input id="smart-import-files" class="hidden-file-input" type="file" accept=".xlsx,.xls" multiple />
```

在 dashboard 的空态中加入：

```html
<section id="first-use-import-card" class="first-use-import-card" hidden>
  <div>
    <h2>从这里开始：导入营业数据</h2>
    <p>一次选择订单明细、综合班报或历史参考表，系统会先识别，再由你确认导入。</p>
  </div>
  <ol><li>选择文件</li><li>核对识别结果</li><li>确认导入</li></ol>
  <button id="first-use-import-trigger" type="button" class="primary-button">选择营业文件</button>
</section>
```

添加可访问的 `<dialog id="smart-import-dialog" aria-labelledby="smart-import-title">`：标题、预览状态区、逐文件列表容器、错日确认 checkbox、取消和确认导入按钮。参考表行的日期 `<select>` 由 JS 动态生成。使用现有 toast，不引入外部 UI 库。

- [ ] **Step 4: 实现前端预览和确认状态机**

在 `app.js` 顶部加入：

```javascript
let smartImportPreview = null;
```

实现四个具名函数：`previewSmartImport(files)`、`renderSmartImportPreview(payload)`、`smartImportSelections()`、`confirmSmartImport()`，以及清理弹窗状态的 `closeSmartImportDialog()`。

`previewSmartImport(files)` 把 `Array.from(files)` 的每个 File 追加到同一个 `FormData("files")`，附带当前 station，调用 `/api/smart-import/preview`，然后打开 dialog。`renderSmartImportPreview()` 用 `document.createElement()`、`textContent` 和属性赋值逐项建立文件行，显示类型、日期、status/message；不把文件名、服务端 message 或 reference type 直接插入 `innerHTML`。

对于 `needs_business_date`，只提供 `payload.reference_date_options` 的 `<option>`；未选择时确认按钮保持 disabled。对于 `requires_date_acknowledgement`，显示订单和班报日期、默认未勾选的确认框；同时选择两类文件前保持确认按钮 disabled。重复/跳过项默认取消选择且禁用。确认时发送：

```javascript
{
  preview_id: smartImportPreview.preview_id,
  selections: smartImportSelections(),
  confirm_date_mismatch: Boolean(el("smart-import-date-mismatch-confirm")?.checked),
}
```

确认成功后显示 `已导入 N 个文件；跳过 M 个文件。`，逐项把 waiting 班报写为 `班报已保存，等待同日订单后自动对账。`。调用 `loadDashboardDays()`；只在返回的 `order_business_dates` 非空时调用 `loadDashboardDay()`，否则保留当前页面并显示成功状态。最后 `loadImportBatches()`、关闭 dialog、清空 input。

将现有 `#top-upload-trigger`、`#hero-upload-trigger` 和 `#top-shift-upload-trigger` 全部改为打开 `#smart-import-files`。旧 `uploadOrderFile()` / `uploadShiftReportFiles()` 可在本任务删除，或改为 `previewSmartImport(files)` 的薄包装；不得保留单文件 `files?.[0]` 逻辑。

在 `loadCurrentDashboard()` 或其调用链中，根据 `days.length === 0` 切换 `#first-use-import-card.hidden`；已有数据时隐藏操作卡。

- [ ] **Step 5: 添加样式和交互细节**

在 `styles.css` 添加 `.first-use-import-card`、`.smart-import-dialog`、`.smart-import-preview-list`、`.smart-import-row`、`.smart-import-status.ready/.skipped/.needs-confirmation`、`.smart-import-warning`。使用现有 CSS variables、足够的文字对比度、键盘 focus 样式和窄屏单列布局；加入：

```css
@media (prefers-reduced-motion: reduce) {
  .smart-import-dialog, .smart-import-row { transition: none; }
}
```

不要添加渐变字、玻璃拟态或依赖现代 Chromium 的 API；Firefox 115 ESR/Windows 7 环境必须可用。

- [ ] **Step 6: 运行静态 UI 回归**

Run:

```bash
.venv-check/bin/python -m pytest -q -p no:cacheprovider tests/test_static_ui.py
```

Expected: PASS。更新任何依赖旧上传触发器文本的断言，使其验证统一入口而不是过时的单文件行为。

### Task 4: 业务日设置文案、直接导入回归和用户反馈

**Files:**
- Modify: `src/petrol_station_app/static/index.html:285-310`
- Modify: `src/petrol_station_app/static/app.js:419-560`
- Modify: `tests/test_api.py`
- Modify: `tests/test_settings.py`

- [ ] **Step 1: 写默认 08:00 和边界归属测试**

在 `tests/test_api.py` 使用包含 `2026-07-24 08:00:00`、`2026-07-25 07:59:59`、`2026-07-25 08:00:00` 的订单工作簿，断言直接 `/api/orders/import` 后前两条记录归 `2026-07-24`、第三条归 `2026-07-25`。在 `tests/test_settings.py` 断言默认 settings 为 `08:00`，保存 `06:30` 后该值仍被读取。

- [ ] **Step 2: 运行边界测试确认当前行为/测试 RED**

Run:

```bash
.venv-check/bin/python -m pytest -q -p no:cacheprovider tests/test_api.py::test_order_import_uses_eight_am_business_day_boundary tests/test_settings.py
```

Expected: 新测试在尚未添加时 FAIL；既有 storage 默认可能已为 08:00，但 API 回归必须先证明实际导入链路。

- [ ] **Step 3: 保持并明确管理员设置行为**

`storage.DEFAULT_STATION_SETTINGS["business_day_boundary"]` 必须保持 `"08:00"`；不要为历史 business_days 创建迁移或重算。更新设置页说明为：

```html
<span>默认 08:00。修改后只影响之后新导入的数据；已导入的业务日和历史报表不会重新归属。</span>
```

`saveStationSettings()` 成功文案替换为：

```javascript
"站点配置已保存；新的业务日切点只影响之后导入的数据。"
```

保留现有 `type="time" step="60"`，不新建另一个设置入口。

- [ ] **Step 4: 运行设置和直接导入回归**

Run:

```bash
.venv-check/bin/python -m pytest -q -p no:cacheprovider tests/test_api.py tests/test_settings.py tests/test_parser.py
```

Expected: PASS。确认旧直接订单接口也接受没有便利店表，且默认 08:00 的精确边界正确。

### Task 5: 全量验证、文档、Win7 x86 构建和共享目录交付

**Files:**
- Modify: `src/petrol_station_app/build_info.py`
- Modify: `deliverable/Windows7使用说明.txt`
- Modify: `docs/Windows7兼容性测试记录-2026-07-23.md`
- Output: `deliverable/PetrolStationApp-Win7-x86.exe`
- Output: `C:\Users\Roy\Desktop\ps-win7\PetrolStationApp-Win7-x86.exe`

- [ ] **Step 1: 更新构建标识和交付说明**

把 `BUILD_ID` 改为：

```python
BUILD_ID = "win7-x86-20260727-smart-import1"
```

在 Windows 7 说明中（保留 UTF-8 BOM）添加：智能导入三步、订单/班报可一次多选、系统按内容而非文件名识别、默认 08:00 业务日规则、班报先到会等待订单、闪付等附加表不纳入统计但不阻断导入、管理员设置的影响范围。更新兼容性记录，真实记录新 hash、构建号、自动化和 Windows 冒烟结果；Win7 实机验证状态只能在完成后填写。

- [ ] **Step 2: Python 3.8 语法和全量测试**

Run:

```bash
/mnt/c/Python38-32/python.exe -m compileall -q src desktop_launcher.py
.venv-check/bin/python -m pytest -q -p no:cacheprovider
```

Expected: Python 3.8 编译无错误。完整 pytest 若仍有既知 Linux 缺 Windows sqlite3/OpenSSL/libffi DLL 的失败，记录它们的准确数量和名称；任何新增失败必须修复后再构建。

- [ ] **Step 3: 用 Windows Python 3.8 x86 重建 EXE**

Run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command '$env:PYTHON38_X86="C:\Python38-32\python.exe"; $env:UCRT_X86_DIR="C:\Program Files (x86)\Windows Kits\10\Redist\10.0.19041.0\ucrt\DLLs\x86"; $env:HTTP_PROXY="http://127.0.0.1:7897"; $env:HTTPS_PROXY="http://127.0.0.1:7897"; & "\\wsl.localhost\Ubuntu-24.04\home\roy\petrol-station\tools\build_win7_x86.ps1"; exit $LASTEXITCODE'
```

Expected: `deliverable/PetrolStationApp-Win7-x86.exe` 创建成功。验证：

```bash
file deliverable/PetrolStationApp-Win7-x86.exe
sha256sum deliverable/PetrolStationApp-Win7-x86.exe
```

Expected: `PE32 executable (GUI) Intel 80386`。

- [ ] **Step 4: Windows 打包后冒烟**

用独立的 `PETROL_STATION_HOME` 和空闲端口启动新 EXE，验证：

1. `/api/health` 返回 `win7-x86-20260727-smart-import1`。
2. 预览“油品 + 加油卡充值 + 闪付、无便利店”文件，显示 ready 和附加表提示，且预览前无业务日。
3. 确认该订单后业务日可读取、便利店订单/金额为 0。
4. 预览日期不同的订单和班报，确认请求在未勾选错日确认时被拒绝。
5. 班报单独确认成功并显示 waiting，不出现“没有找到该业务日的结构化订单”。
6. 参考表未选日期不能确认，选中日期后只读导入成功。

测试结束时只终止明确端口所属 PID，并确认没有 LISTENING。

- [ ] **Step 5: 直接交付到 VirtualBox 共享目录**

先只读确认 `C:\Users\Roy\Desktop\ps-win7\PetrolStationApp-Win7-x86.exe` 的现有 hash 和是否有运行中的同名进程。若正在运行，停止并告知用户；把旧 EXE 可恢复地移到 `/tmp/PetrolStationApp-Win7-x86-pre-smart-import1.exe`，再复制新包到固定位置：

```text
C:\Users\Roy\Desktop\ps-win7\PetrolStationApp-Win7-x86.exe
```

同时同步 `Windows7使用说明.txt` 和 `Windows7兼容性测试记录-2026-07-23.md` 到同一个 `ps-win7` 目录，不创建新的交付文件夹。最后验证共享目录的三份文件与 deliverable 的 SHA-256 一致，并在最终报告中提供 build id、EXE hash、大小和 Win7 待测项目。
