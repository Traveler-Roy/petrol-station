"""Exercise the current built report-preview bundle without a backend or customer data."""

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "petrol_station_app" / "static"


def cell(key, value, editable=False, fmt="volume"):
    return dict(key=key, value=value, editable=editable, format=fmt, pending=False)


def classified(index):
    fields = [
        "oil",
        "unit_price",
        "walk_volume",
        "returned",
        None,
        "cash",
        "ic_card",
        "bank_card",
        "third_party",
        "other",
    ]
    values = ["92#", 7 + index, 100, 0, 100, 100, 0, 0, 0, 0]
    return [
        cell(
            f"classified.{index}.{field}" if field else None,
            values[column],
            bool(field),
            "text" if column == 0 else "volume",
        )
        for column, field in enumerate(fields)
    ] + [cell(None, 700 + index * 100) for _ in range(5)]


PAYLOAD = {
    "station_name": "isolated",
    "payment": {},
    "sales": {},
    "handover": {
        "classified_caliber": {
            "status": "pending",
            "source": "订单推导参考",
            "amount_source": "订单实付",
            "meter_volume": 300,
            "walk_volume": 300,
            "returned": 0,
            "meter_delta": 0,
            "order_delta": 0,
            "channel_volume_delta": 0,
            "row_channel_deltas": [0, 0, 0],
        },
        "classified_block": {
            "title": "分类收款明细",
            "headers": [
                "油品",
                "单价",
                "走字",
                "回罐",
                "净销量",
                "现金",
                "IC",
                "银行",
                "第三方",
                "其他",
                "金额1",
                "金额2",
                "金额3",
                "金额4",
                "金额5",
            ],
            "rows": [classified(index) for index in range(3)],
            "total_row": [cell(None, 0) for _ in range(15)],
        },
        "tank_block": {
            "title": "油罐库存",
            "headers": ["罐号", "油品"] + [str(index) for index in range(9)],
            "rows": [
                [
                    cell(f"tank.{index}.tank_no", index + 1, True),
                    cell(f"tank.{index}.oil", "92#", True, "text"),
                ]
                + [cell(f"tank.{index}.{column}", 100, True) for column in range(9)]
                for index in range(2)
            ],
        },
    },
    "supplement_requirements": [{"key": "price_detail", "status": "missing"}],
}


def chromium_executable(playwright):
    requested = os.environ.get("PETROL_CHROMIUM") or os.environ.get("CHROMIUM_PATH")
    candidates = [Path(requested).expanduser()] if requested else []
    candidates.append(Path(playwright.chromium.executable_path))
    candidates.extend(
        sorted(
            Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux*/chrome"),
            reverse=True,
        )
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    checked = ", ".join(str(candidate) for candidate in candidates)
    raise RuntimeError(f"No Chromium executable found; checked: {checked}")


def fixture_html(price_detail_choice="later", hold_price_resolution=False, hold_formal_response=False):
    payload = json.dumps(PAYLOAD, ensure_ascii=False).replace("</", "<\\/")
    hold_flag = "true" if hold_price_resolution else "false"
    hold_report_flag = "true" if hold_formal_response else "false"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>Report preview audit</title>
  <link rel="stylesheet" href="/styles.css">
  <link rel="stylesheet" href="/report-preview.css">
</head>
<body>
  <header class="topbar">
    <label for="business-day-select">业务日</label>
    <select id="business-day-select"><option value="2026-06-25">2026-06-25</option><option value="2026-06-26">2026-06-26</option></select>
  </header>
  <div id="report-preview-app"></div>
  <script>
    const previewPayload = {payload};
    window.PetrolAppBridge = {{
      activeBusinessDate: "2026-06-25",
      getBusinessDate: () => window.PetrolAppBridge.activeBusinessDate,
      activeStation: "isolated",
      getStationName: () => window.PetrolAppBridge.activeStation,
      registerDraftGuard: (guard) => {{ window.guard = guard; return () => {{}}; }},
      selectBusinessDate: async (date) => {{
        window.PetrolAppBridge.activeBusinessDate = date;
        if (window.PetrolAppBridge.resolvePriceDetail) {{
          window.PetrolAppBridge.resolvePriceDetail("stale");
          window.PetrolAppBridge.resolvePriceDetail = null;
        }}
        return true;
      }},
      priceDetailResolutionCalls: [],
      reportGenerationRequests: [],
      reportPreviewRequests: [],
      reportDownloadRequests: [],
      filledPriceDetailOpens: 0,
      holdPriceResolution: {hold_flag},
      holdFormalReportResponse: {hold_report_flag},
      requestTodayPriceDetailResolution: async (date, status) => {{
        window.PetrolAppBridge.priceDetailResolutionCalls.push({{ date, status }});
        if (window.PetrolAppBridge.holdPriceResolution) {{
          return new Promise((resolve) => {{ window.PetrolAppBridge.resolvePriceDetail = resolve; }});
        }}
        return "{price_detail_choice}";
      }},
      openTodayPriceDetail: async () => {{ window.PetrolAppBridge.filledPriceDetailOpens += 1; }},
    }};
    document.getElementById("business-day-select").addEventListener("change", async (event) => {{
      const businessDate = event.target.value;
      if (await window.PetrolAppBridge.selectBusinessDate(businessDate)) {{
        window.dispatchEvent(new CustomEvent("petrol:business-day-changed", {{ detail: {{ businessDate }} }}));
      }}
    }});
    window.PetrolStationAPI = {{
      request: async (url, options = {{}}) => {{
        if (url === "/api/business-days") return {{ days: [{{ business_date: "2026-06-25" }}, {{ business_date: "2026-06-26" }}] }};
        if (url.endsWith("/report-preview")) {{
          window.PetrolAppBridge.reportPreviewRequests.push(url);
          return JSON.parse(JSON.stringify(previewPayload));
        }}
        if (url.endsWith("/supplements/classified_sales") && options.method === "PUT") {{
          const fields = ["oil", "unit_price", "walk_volume", "returned", null, "cash", "ic_card", "bank_card", "third_party", "other"];
          const saved = JSON.parse(options.body);
          previewPayload.handover.classified_block.rows = saved.data.rows.map((row, index) => fields.map((field, column) => ({{
            key: field ? `classified.${{index}}.${{field}}` : null,
            value: field ? row[field] : row.walk_volume - row.returned,
            editable: Boolean(field), format: column === 0 ? "text" : "volume", pending: false, dirty: false,
          }})).concat(Array.from({{ length: 5 }}, () => ({{ key: null, value: 0, editable: false, format: "money", pending: false, dirty: false }}))));
          return {{ status: "draft" }};
        }}
        if (url === "/api/reports/generate") {{
          window.PetrolAppBridge.reportGenerationRequests.push(JSON.parse(options.body));
          if (window.PetrolAppBridge.holdFormalReportResponse) {{
            return new Promise((resolve) => {{
              window.PetrolAppBridge.resolveFormalReport = () => resolve({{
                files: [{{ download_url: "/api/reports/download/original/report.xlsx", filename: "original.xlsx" }}],
                warnings: [],
              }});
            }});
          }}
          return {{ files: [], warnings: [] }};
        }}
        return JSON.parse(JSON.stringify(previewPayload));
      }},
      download: async (url, options = {{}}) => {{
        window.PetrolAppBridge.reportDownloadRequests.push({{ url, stationName: options.stationName }});
        return true;
      }},
    }};
  </script>
  <script src="/report-preview.js"></script>
</body>
</html>"""


def workflow_fixture_html():
    return """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"></head><body>
  <ol id="workflow-steps" aria-label="今日工作进度"></ol>
  <section id="workflow-current-task"></section>
  <script src="/vue-runtime.js"></script>
  <script src="/today-workflow-progress.js"></script>
  <script src="/today-workflow-task.js"></script>
  <script>
    window.PetrolTodayWorkflowProgress.render([
      { step: 1, label: "上传订单", complete: true, current: false, skipped: false, viewing: true, status: "已完成" },
      { step: 2, label: "上传班报", complete: false, current: true, skipped: false, viewing: false, status: "当前步骤" },
    ]);
    window.PetrolTodayWorkflowTask.render({
      title: "订单明细已上传",
      description: "服务端已载入此业务日的订单数据。",
      status: "第 1 步已完成",
      recap: [{ label: "来源文件", value: "orders-0625.xlsx" }],
      actions: [{ id: "workflow-continue-next-step", label: "继续下一步", className: "primary-button" }],
    });
  </script>
</body></html>"""


def completed_reports_fixture_html():
    return """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><link rel="stylesheet" href="/styles.css"></head><body>
  <section class="report-download-band">
    <div id="completed-report-list"></div>
    <button id="completed-regenerate" class="text-button" type="button">去报表预览下载或重新生成</button>
  </section>
  <script src="/vue-runtime.js"></script>
  <script src="/completed-report-list.js"></script>
  <script>
    window.PetrolCompletedReportList.render([
      { type: "sales_daily", label: "销售日报", filename: "销售日报_盈曦建北加油站_2026-06-25.xlsx" },
      { type: "payment_detail", label: "支付汇总", filename: "收款明细_盈曦建北加油站_2026-06-25.xlsx" },
      { type: "shift_handover", label: "班报核对表", filename: "油交接班表_盈曦建北加油站_2026-06-25.xlsx" }
    ]);
  </script>
</body></html>"""


def audit_analytics_scope_alignment(browser):
    stylesheet = (STATIC / "styles.css").read_text(encoding="utf-8")
    markup = """<div class="app-shell"><main class="workspace">
      <section class="view-panel active analytics-view">
        <nav class="analytics-dashboard-tabs"><button>今日数据</button><button>趋势总览</button></nav>
        <p class="analytics-dashboard-note">说明</p>
        <div class="analytics-scope-strip"><span>分析范围</span><strong>6 个业务日</strong></div>
        <div class="analytics-workspace"><section class="analytics-trend-panel analytics-full-panel">趋势卡片</section></div>
      </section>
    </main></div>"""
    page = browser.new_page(viewport={"width": 2048, "height": 1000})
    page.set_content(f"<!doctype html><meta name='viewport' content='width=device-width, initial-scale=1'><style>{stylesheet}</style>{markup}")
    for width in (2048, 1440, 1100, 900):
        page.set_viewport_size({"width": width, "height": 1000})
        boxes = page.locator(".analytics-dashboard-tabs, .analytics-scope-strip, .analytics-full-panel").evaluate_all(
            "elements => elements.map(element => { const rect = element.getBoundingClientRect(); return [rect.left, rect.right]; })"
        )
        assert len(boxes) == 3
        assert max(box[0] for box in boxes) - min(box[0] for box in boxes) <= 1, {"width": width, "boxes": boxes}
        assert max(box[1] for box in boxes) - min(box[1] for box in boxes) <= 1, {"width": width, "boxes": boxes}
    page.close()


def main():
    script = STATIC / "report-preview.js"
    stylesheet = STATIC / "report-preview.css"
    if not script.is_file() or not stylesheet.is_file():
        raise RuntimeError("Run npm run build:frontend before the browser audit")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=chromium_executable(playwright),
            headless=True,
            args=["--no-sandbox"],
        )
        try:
            audit_analytics_scope_alignment(browser)
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
            page.on(
                "console",
                lambda message: errors.append(f"console {message.type}: {message.text}")
                if message.type in {"error", "warning"}
                else None,
            )
            page.on("dialog", lambda dialog: dialog.accept())

            def route(route):
                url = route.request.url
                if url.endswith("/report-preview.js"):
                    route.fulfill(
                        body=script.read_text(encoding="utf-8"),
                        content_type="application/javascript",
                    )
                elif url.endswith("/report-preview.css"):
                    route.fulfill(
                        body=stylesheet.read_text(encoding="utf-8"),
                        content_type="text/css",
                    )
                elif url.endswith("/styles.css"):
                    route.fulfill(
                        body=(STATIC / "styles.css").read_text(encoding="utf-8"),
                        content_type="text/css",
                    )
                elif url.endswith("/vue-runtime.js"):
                    route.fulfill(
                        body=(STATIC / "vue-runtime.js").read_text(encoding="utf-8"),
                        content_type="application/javascript",
                    )
                elif url.endswith("/today-workflow-progress.js"):
                    route.fulfill(
                        body=(STATIC / "today-workflow-progress.js").read_text(encoding="utf-8"),
                        content_type="application/javascript",
                    )
                elif url.endswith("/today-workflow-task.js"):
                    route.fulfill(
                        body=(STATIC / "today-workflow-task.js").read_text(encoding="utf-8"),
                        content_type="application/javascript",
                    )
                elif url.endswith("/completed-report-list.js"):
                    route.fulfill(
                        body=(STATIC / "completed-report-list.js").read_text(encoding="utf-8"),
                        content_type="application/javascript",
                    )
                elif url.endswith("/completed-ui"):
                    route.fulfill(body=completed_reports_fixture_html(), content_type="text/html")
                elif url.endswith("/workflow-ui"):
                    route.fulfill(body=workflow_fixture_html(), content_type="text/html")
                else:
                    choice = "return" if "resolve=return" in url else "later"
                    hold = "resolve=hold" in url
                    hold_formal = "hold-formal=1" in url
                    route.fulfill(body=fixture_html(choice, hold, hold_formal), content_type="text/html")

            page.route("http://audit.test/**", route)
            page.goto("http://audit.test/")
            assert page.url == "http://audit.test/"
            assert page.title() == "Report preview audit"
            page.evaluate('window.dispatchEvent(new Event("petrol:report-preview-activate"))')
            page.wait_for_selector(".preview-actions-rail")
            assert "报表预览" in page.locator("body").inner_text()
            assert not page.locator(".vite-error-overlay, #webpack-dev-server-client-overlay").count()
            page.locator(".preview-actions-rail").click()
            page.get_by_role("button", name="生成正式报表", exact=True).click()
            page.wait_for_function("window.PetrolAppBridge.reportGenerationRequests.length === 1")
            assert page.evaluate("window.PetrolAppBridge.priceDetailResolutionCalls") == [
                {"date": "2026-06-25", "status": "missing"}
            ]
            assert page.evaluate("window.PetrolAppBridge.reportGenerationRequests") == [
                {"business_date": "2026-06-25", "mode": "formal"}
            ]
            assert page.evaluate("window.PetrolAppBridge.priceDetailResolutionCalls.length") == 1
            page.wait_for_selector(".preview-tabs")
            page.get_by_role("tab", name="油交接班表", exact=True).click()
            page.get_by_role("tab", name="分类收款明细", exact=True).click()
            page.wait_for_selector(".tabulator-row")
            short_metrics = page.locator(".preview-grid-classified").evaluate("""element => {
              const holder = element.querySelector('.tabulator-tableholder');
              return { tableHeight: element.clientHeight, bodyHeight: holder.clientHeight,
                contentHeight: holder.scrollHeight, maxHeight: getComputedStyle(element).maxHeight };
            }""")
            assert short_metrics["tableHeight"] < 400, short_metrics
            assert short_metrics["contentHeight"] <= short_metrics["bodyHeight"] + 1, short_metrics
            page.evaluate("document.body.style.paddingTop = '900px'")
            page.evaluate("window.__classifiedTableRoot = document.querySelector('#report-preview-app .tabulator')")

            def value(row, column):
                return page.locator(".tabulator-row").nth(row).locator(
                    f'[tabulator-field="c{column}"]'
                )

            def active_row_is_attached():
                return page.evaluate("""() => {
                  const table = document.querySelector('#report-preview-app .tabulator');
                  const row = document.getElementById(table?.getAttribute('aria-activedescendant'));
                  return Boolean(row?.isConnected && table?.contains(row));
                }""")

            # Row mutation keeps Tabulator's root and the current horizontal position.
            insert_button = page.get_by_role("button", name="在第 1 行下方插入新价档", exact=True)
            insert_button.evaluate("element => element.scrollIntoView({ block: 'center' })")
            holder_box = page.locator("#report-preview-app .tabulator-tableholder").bounding_box()
            assert holder_box is not None
            page.mouse.move(holder_box["x"] + holder_box["width"] / 2, holder_box["y"] + holder_box["height"] / 2)
            page.mouse.wheel(120, 0)
            page.wait_for_function("document.querySelector('#report-preview-app .tabulator-tableholder').scrollLeft > 0")
            scroll_before_insert = page.evaluate("window.scrollY")
            horizontal_before_insert = page.evaluate("document.querySelector('#report-preview-app .tabulator-tableholder').scrollLeft")
            assert scroll_before_insert > 0
            assert horizontal_before_insert > 0
            insert_box = insert_button.bounding_box()
            assert insert_box is not None
            page.mouse.click(insert_box["x"] + insert_box["width"] / 2, insert_box["y"] + insert_box["height"] / 2)
            try:
                page.wait_for_function("Array.from(document.querySelectorAll('#report-preview-app .preview-row-number'), node => node.innerText).join(',') === '1,2,3,4'", timeout=5000)
            except Exception as error:
                raise AssertionError({
                    "error": str(error),
                    "numbers": page.locator("#report-preview-app .preview-row-number").all_inner_texts(),
                    "buttons": page.locator("#report-preview-app .preview-row-remove-button").evaluate_all("buttons => buttons.map(button => button.getAttribute('aria-label'))"),
                    "console": errors,
                }) from error
            row_numbers_after_insert = page.locator("#report-preview-app .preview-row-number").all_inner_texts()
            assert row_numbers_after_insert == ["1", "2", "3", "4"]
            scroll_after_insert = page.evaluate("window.scrollY")
            horizontal_after_insert = page.evaluate("document.querySelector('#report-preview-app .tabulator-tableholder').scrollLeft")
            assert scroll_after_insert > 0
            assert abs(scroll_after_insert - scroll_before_insert) <= 2
            assert horizontal_after_insert == horizontal_before_insert, {
                "before": horizontal_before_insert,
                "after": horizontal_after_insert,
                "holder": page.locator("#report-preview-app .tabulator-tableholder").evaluate(
                    "element => ({ scrollWidth: element.scrollWidth, clientWidth: element.clientWidth, scrollLeft: element.scrollLeft })"
                ),
                "tableWidth": page.locator("#report-preview-app .tabulator-table").evaluate("element => element.getBoundingClientRect().width"),
            }
            assert page.evaluate("window.__classifiedTableRoot === document.querySelector('#report-preview-app .tabulator')")
            assert page.locator(".tabulator-row").nth(1).locator(".preview-added-row-header").get_attribute("title") == "新增行"
            assert page.locator(".tabulator-row").nth(1).locator(".preview-dirty-cell").count() == 0
            assert page.locator(".tabulator-row").nth(1).locator(".preview-added-row-header").evaluate(
                "element => getComputedStyle(element, '::before').width"
            ) == "3px"
            assert page.evaluate("document.activeElement?.getAttribute('aria-label')") == "分类收款明细，第 2 行已选中"
            assert page.evaluate("Boolean(document.getElementById(document.activeElement?.getAttribute('aria-activedescendant'))?.classList.contains('preview-grid-active-row'))")
            assert active_row_is_attached()
            assert value(0, 1).inner_text() == "7.00"
            assert value(2, 1).inner_text() == "8.00"
            assert value(4, 5).inner_text() == "300.00"
            value(1, 1).click()
            page.locator(".tabulator-editing input").fill("7.5")
            page.keyboard.press("Enter")
            assert page.locator(".tabulator-row").nth(1).locator(".preview-dirty-cell").count() == 0
            assert page.locator(".tabulator-row").nth(1).locator(".preview-added-row-header").count() == 1
            inserted_box = page.locator(".tabulator-row").nth(1).bounding_box()
            assert inserted_box is not None
            assert 0 <= inserted_box["y"] and inserted_box["y"] + inserted_box["height"] <= page.viewport_size["height"]
            page.screenshot(path="/tmp/classified-row-inserted.png", full_page=False)

            scroll_before_delete = page.evaluate("window.scrollY")
            horizontal_before_delete = page.evaluate("document.querySelector('#report-preview-app .tabulator-tableholder').scrollLeft")
            delete_button = page.get_by_role("button", name="删除第 2 行价档", exact=True)
            delete_box = delete_button.bounding_box()
            assert delete_box is not None
            page.mouse.click(delete_box["x"] + delete_box["width"] / 2, delete_box["y"] + delete_box["height"] / 2)
            page.wait_for_function("Array.from(document.querySelectorAll('#report-preview-app .preview-row-number'), node => node.innerText).join(',') === '1,2,3'", timeout=5000)
            row_numbers_after_delete = page.locator("#report-preview-app .preview-row-number").all_inner_texts()
            assert row_numbers_after_delete == ["1", "2", "3"], row_numbers_after_delete
            scroll_after_delete = page.evaluate("window.scrollY")
            horizontal_after_delete = page.evaluate("document.querySelector('#report-preview-app .tabulator-tableholder').scrollLeft")
            assert abs(scroll_after_delete - scroll_before_delete) <= 2
            assert horizontal_after_delete == horizontal_before_delete
            assert page.evaluate("window.__classifiedTableRoot === document.querySelector('#report-preview-app .tabulator')")
            assert page.evaluate("document.activeElement?.getAttribute('aria-label')") == "分类收款明细，第 2 行已选中"
            assert page.evaluate("Boolean(document.getElementById(document.activeElement?.getAttribute('aria-activedescendant'))?.classList.contains('preview-grid-active-row'))")
            assert active_row_is_attached()
            assert value(1, 1).inner_text() == "8.00"
            assert value(2, 1).inner_text() == "9.00"
            assert value(3, 5).inner_text() == "300.00"
            page.screenshot(path="/tmp/classified-row-deleted.png", full_page=False)

            value(0, 5).click()
            page.keyboard.press("Enter")
            value(0, 5).evaluate(
                """(element) => {
                  const data = new DataTransfer();
                  data.setData("text/plain", "11\\t22");
                  element.dispatchEvent(new ClipboardEvent("paste", {
                    clipboardData: data, bubbles: true, cancelable: true,
                  }));
                }"""
            )
            page.wait_for_function("document.querySelectorAll('.tabulator-row')[0]?.querySelector('[tabulator-field=\"c5\"]')?.innerText === '11.00'")
            assert value(0, 5).inner_text() == "11.00"
            assert value(0, 6).inner_text() == "22.00"
            assert value(0, 5).get_attribute("class") and "preview-dirty-cell" in value(0, 5).get_attribute("class")

            value(0, 3).click()
            page.keyboard.press("Enter")
            value(0, 3).evaluate(
                """(element) => {
                  const data = new DataTransfer();
                  data.setData("text/plain", "11\\t22");
                  element.dispatchEvent(new ClipboardEvent("paste", {
                    clipboardData: data, bubbles: true, cancelable: true,
                  }));
                }"""
            )
            page.wait_for_function("document.querySelectorAll('.preview-input-error').length > 0")
            returned = value(0, 3).inner_text()
            net = value(0, 4).inner_text()
            assert float(returned) == 0, f"protected paste changed returned: {returned!r}"
            assert float(net) == 100, f"protected paste changed net volume: {net!r}"
            assert "只读" in page.locator(".preview-input-error").inner_text()

            page.get_by_role("tab", name="油罐库存", exact=True).click()
            value(0, 0).click()
            assert page.get_by_role("button", name="删除选中罐").is_enabled()
            assert not errors, errors

            long_page = browser.new_page(viewport={"width": 1100, "height": 760})
            long_page.on("dialog", lambda dialog: dialog.accept())
            long_page.route("http://audit.test/**", route)
            long_page.goto("http://audit.test/")
            long_page.evaluate("""() => {
              const block = previewPayload.handover.classified_block;
              block.rows = Array.from({ length: 28 }, (_, index) => block.rows[index % 3].map(cell => ({ ...cell })));
              block.rows.forEach((row, index) => row.forEach(cell => {
                if (cell.key) cell.key = cell.key.replace(/^classified\\.\\d+/, `classified.${index}`);
              }));
            }""")
            long_page.evaluate('window.dispatchEvent(new Event("petrol:report-preview-activate"))')
            long_page.wait_for_selector(".preview-actions-rail")
            long_page.get_by_role("tab", name="油交接班表", exact=True).click()
            long_page.get_by_role("tab", name="分类收款明细", exact=True).click()
            long_page.wait_for_selector(".preview-grid-classified .tabulator-row")
            long_page.locator(".preview-grid-classified").evaluate("element => element.scrollIntoView({ block: 'start' })")
            metrics = long_page.locator(".preview-grid-classified").evaluate("""element => {
              const holder = element.querySelector('.tabulator-tableholder');
              const header = element.querySelector('.tabulator-header');
              return { height: element.clientHeight, viewport: innerHeight, scrollHeight: holder.scrollHeight,
                bodyHeight: holder.clientHeight, headerBottom: header.getBoundingClientRect().bottom };
            }""")
            assert 260 <= metrics["height"] <= metrics["viewport"] - 100, metrics
            assert metrics["scrollHeight"] > metrics["bodyHeight"], metrics
            long_page.locator(".tabulator-tableholder").evaluate("element => element.scrollTop = element.scrollHeight")
            long_page.wait_for_function("document.querySelector('.tabulator-tableholder').scrollTop > 0")
            assert long_page.locator(".preview-grid-classified .tabulator-header").is_visible()
            assert long_page.locator(".preview-grid-classified .tabulator-header").evaluate(
                "element => element.getBoundingClientRect().bottom < innerHeight"
            )
            long_page.locator(".tabulator-tableholder").evaluate("element => element.scrollLeft = 180")
            long_page.wait_for_function("document.querySelector('.tabulator-tableholder').scrollLeft > 0")
            aligned = long_page.locator(".preview-grid-classified").evaluate("""element => {
              const head = element.querySelector('.tabulator-header [tabulator-field="c5"]');
              const row = element.querySelector('.tabulator-row [tabulator-field="c5"]');
              return Math.abs(head.getBoundingClientRect().left - row.getBoundingClientRect().left);
            }""")
            assert aligned <= 1, aligned
            holder = long_page.locator(".tabulator-tableholder")
            long_page.get_by_role("button", name="在第 28 行下方插入新价档", exact=True).scroll_into_view_if_needed()
            before = holder.evaluate("element => ({ x: element.scrollLeft, y: element.scrollTop, page: scrollY })")
            long_page.get_by_role("button", name="在第 28 行下方插入新价档", exact=True).click()
            long_page.wait_for_selector(".preview-added-row-header")
            after = holder.evaluate("element => ({ x: element.scrollLeft, y: element.scrollTop, page: scrollY })")
            assert after["x"] == before["x"] and abs(after["page"] - before["page"]) <= 2, {"before": before, "after": after}
            assert long_page.locator(".preview-added-row-header").count() == 1
            added_row = long_page.locator(".tabulator-row.preview-grid-added-row")
            added_row.locator('[tabulator-field="c1"]').click()
            long_page.locator(".tabulator-editing input").fill("7.5")
            long_page.keyboard.press("Enter")
            assert added_row.locator(".preview-dirty-cell").count() == 0
            assert added_row.locator('[tabulator-field="c1"]').inner_text() == "7.50"
            long_page.get_by_role("button", name="暂存，不采用到正式口径", exact=True).click()
            long_page.wait_for_function("window.PetrolAppBridge.reportPreviewRequests.length >= 2")
            long_page.wait_for_function("previewPayload.handover.classified_block.rows.length === 29")
            assert long_page.locator(".preview-error").count() == 0, long_page.locator(".preview-error").all_inner_texts()
            assert long_page.locator(".preview-added-row-header").count() == 0
            assert long_page.locator(".preview-dirty-cell").count() == 0
            long_page.set_viewport_size({"width": 900, "height": 600})
            small_height = long_page.locator(".preview-grid-classified").evaluate("element => element.clientHeight")
            assert 260 <= small_height <= 500, small_height
            long_page.close()

            for failure, expected_status, detail in (
                ("put", "保存失败", "修订冲突：请重新核对。"),
                ("reload", "修改已保存，但重新读取失败", "保存后的读取暂不可用。"),
            ):
                status_page = browser.new_page(viewport={"width": 1440, "height": 900})
                status_page.on("dialog", lambda dialog: dialog.accept())
                status_page.route("http://audit.test/**", route)
                status_page.goto("http://audit.test/")
                status_page.evaluate('window.dispatchEvent(new Event("petrol:report-preview-activate"))')
                status_page.wait_for_selector(".preview-actions-rail")
                status_page.get_by_role("tab", name="油交接班表", exact=True).click()
                status_page.get_by_role("tab", name="分类收款明细", exact=True).click()
                price = status_page.locator('.tabulator-row').first.locator('[tabulator-field="c1"]')
                price.click()
                status_page.locator(".tabulator-editing input").fill("7.5")
                status_page.keyboard.press("Enter")
                status_page.evaluate("""failure => {
                  let wrote = false;
                  const original = window.PetrolStationAPI.request;
                  window.PetrolStationAPI.request = async (url, options = {}) => {
                    if (options.method === 'PUT') {
                      if (failure === 'put') throw new Error('修订冲突：请重新核对。');
                      wrote = true;
                    }
                    if (wrote && failure === 'reload' && url.endsWith('/report-preview')) {
                      throw new Error('保存后的读取暂不可用。');
                    }
                    return original(url, options);
                  };
                }""", failure)
                status_page.locator(".preview-actions-rail").click()
                status_page.get_by_role("button", name="保存修改", exact=True).click()
                status_page.get_by_text(detail, exact=False).first.wait_for()
                assert expected_status in status_page.locator(".preview-data-status").inner_text()
                assert status_page.locator('.tabulator-row').first.locator('[tabulator-field="c1"]').inner_text() == "7.50"
                status_page.close()

            return_page = browser.new_page(viewport={"width": 1440, "height": 1000})
            return_page.on("dialog", lambda dialog: dialog.accept())
            return_page.route("http://audit.test/**", route)
            return_page.goto("http://audit.test/?resolve=return")
            return_page.evaluate('window.dispatchEvent(new Event("petrol:report-preview-activate"))')
            return_page.wait_for_selector(".preview-actions-rail")
            return_page.locator(".preview-actions-rail").click()
            return_page.get_by_role("button", name="生成正式报表", exact=True).click()
            return_page.wait_for_function("window.PetrolAppBridge.filledPriceDetailOpens === 1")
            assert return_page.evaluate("window.PetrolAppBridge.reportGenerationRequests") == []
            assert return_page.evaluate("window.PetrolAppBridge.priceDetailResolutionCalls.length") == 1
            return_page.close()

            context_page = browser.new_page(viewport={"width": 1440, "height": 1000})
            context_page.on("dialog", lambda dialog: dialog.accept())
            context_page.route("http://audit.test/**", route)
            context_page.goto("http://audit.test/?resolve=hold")
            context_page.evaluate('window.dispatchEvent(new Event("petrol:report-preview-activate"))')
            context_page.wait_for_selector(".preview-actions-rail")
            context_page.locator(".preview-actions-rail").click()
            context_page.get_by_role("button", name="生成正式报表", exact=True).click()
            context_page.wait_for_function("window.PetrolAppBridge.priceDetailResolutionCalls.length === 1")
            context_page.locator("#business-day-select").select_option("2026-06-26")
            context_page.wait_for_function("window.PetrolAppBridge.activeBusinessDate === '2026-06-26'")
            context_page.wait_for_function("document.querySelector('#business-day-select').value === '2026-06-26'")
            assert context_page.evaluate("window.PetrolAppBridge.reportGenerationRequests") == []
            assert context_page.locator("#business-day-select").input_value() == "2026-06-26"
            context_page.close()

            race_page = browser.new_page(viewport={"width": 1440, "height": 1000})
            race_errors = []
            race_page.on("pageerror", lambda error: race_errors.append(f"pageerror: {error}"))
            race_page.on(
                "console",
                lambda message: race_errors.append(f"console {message.type}: {message.text}")
                if message.type in {"error", "warning"}
                else None,
            )
            race_page.on("dialog", lambda dialog: dialog.accept())
            race_page.route("http://audit.test/**", route)
            race_page.goto("http://audit.test/?resolve=hold")
            race_page.evaluate('window.dispatchEvent(new Event("petrol:report-preview-activate"))')
            race_page.wait_for_selector(".preview-actions-rail")
            race_page.locator(".preview-actions-rail").click()
            formal_button = race_page.get_by_role("button", name="生成正式报表", exact=True)
            formal_button.evaluate("button => { button.click(); button.click(); }")
            race_page.wait_for_function("window.PetrolAppBridge.priceDetailResolutionCalls.length === 1")
            assert formal_button.is_disabled()
            assert race_page.evaluate("window.PetrolAppBridge.reportGenerationRequests") == []
            race_page.screenshot(path="/tmp/bug12-formal-report-pending.png", full_page=False)
            race_page.evaluate("window.PetrolAppBridge.resolvePriceDetail('later')")
            race_page.wait_for_function("window.PetrolAppBridge.reportGenerationRequests.length === 1")
            assert race_page.evaluate("window.PetrolAppBridge.priceDetailResolutionCalls.length") == 1
            assert race_page.evaluate("window.PetrolAppBridge.reportGenerationRequests") == [
                {"business_date": "2026-06-25", "mode": "formal"}
            ]
            assert not race_errors, race_errors
            race_page.close()

            stale_response_page = browser.new_page(viewport={"width": 1440, "height": 1000})
            stale_response_page.on("dialog", lambda dialog: dialog.accept())
            stale_response_page.route("http://audit.test/**", route)
            stale_response_page.goto("http://audit.test/?hold-formal=1")
            stale_response_page.evaluate('window.dispatchEvent(new Event("petrol:report-preview-activate"))')
            stale_response_page.wait_for_selector(".preview-actions-rail")
            stale_response_page.locator(".preview-actions-rail").click()
            stale_response_page.get_by_role("button", name="生成正式报表", exact=True).click()
            stale_response_page.wait_for_function("window.PetrolAppBridge.reportGenerationRequests.length === 1")
            stale_response_page.locator("#business-day-select").select_option("2026-06-26")
            stale_response_page.wait_for_function("document.querySelector('#business-day-select').value === '2026-06-26'")
            stale_response_page.evaluate("window.PetrolAppBridge.resolveFormalReport()")
            stale_response_page.wait_for_function("!document.querySelector('.preview-actions-rail button')?.disabled")
            assert stale_response_page.evaluate("window.PetrolAppBridge.reportGenerationRequests") == [
                {"business_date": "2026-06-25", "mode": "formal"}
            ]
            assert stale_response_page.evaluate("window.PetrolAppBridge.reportDownloadRequests") == []
            assert stale_response_page.locator(".preview-success").count() == 0
            assert stale_response_page.evaluate(
                "window.PetrolAppBridge.reportPreviewRequests.filter(url => url.includes('/2026-06-25/')).length"
            ) == 1, "a stale response must not reload the original business day in the new context"
            stale_response_page.screenshot(path="/tmp/bug12-stale-formal-response.png", full_page=False)
            stale_response_page.close()

            workflow_page = browser.new_page(viewport={"width": 1440, "height": 1000})
            workflow_errors = []
            workflow_page.on("pageerror", lambda error: workflow_errors.append(f"pageerror: {error}"))
            workflow_page.route("http://audit.test/**", route)
            workflow_page.goto("http://audit.test/workflow-ui")
            workflow_page.get_by_text("orders-0625.xlsx", exact=True).wait_for()
            assert workflow_page.get_by_role("button", name="继续下一步", exact=True).is_visible()
            assert workflow_page.locator('[data-workflow-step="1"]').get_attribute("class") == "complete viewing"
            assert "当前步骤" in workflow_page.locator('[data-workflow-step="2"]').inner_text()
            assert not workflow_errors, workflow_errors
            workflow_page.close()

            completed_page = browser.new_page(viewport={"width": 1440, "height": 900})
            completed_errors = []
            completed_page.on("pageerror", lambda error: completed_errors.append(f"pageerror: {error}"))
            completed_page.route("http://audit.test/**", route)
            completed_page.goto("http://audit.test/completed-ui")
            completed_page.wait_for_selector(".completed-report-row")
            rows = completed_page.locator(".completed-report-row")
            assert rows.count() == 3
            row_boxes = [rows.nth(index).bounding_box() for index in range(3)]
            assert all(box is not None for box in row_boxes)
            assert row_boxes[0]["y"] < row_boxes[1]["y"] < row_boxes[2]["y"]
            assert row_boxes[0]["y"] + row_boxes[0]["height"] <= row_boxes[1]["y"]
            assert row_boxes[1]["y"] + row_boxes[1]["height"] <= row_boxes[2]["y"]
            completed_page.screenshot(path="/tmp/completed-report-layout-fixed.png", full_page=False)
            assert not completed_errors, completed_errors
            completed_page.close()
            print(
                "PASS: completed report rows, workflow component render and authoritative/viewing statuses; "
                "active editor, insertion/deletion identity, rectangular paste, protected paste, "
                "tank row selection, missing-detail report choices, double-click single-flight, "
                "and a report POST released after a business-day switch; no page or console errors"
            )
        finally:
            browser.close()


if __name__ == "__main__":
    main()
