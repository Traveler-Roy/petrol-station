"""Run against /tmp-only esbuild fixture; no backend or customer runtime is used."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path('/tmp/petrol-browser-audit/preview-audit.js')

def cell(key, value, editable=False, fmt='volume'):
    return dict(key=key, value=value, editable=editable, format=fmt, pending=False)

def classified(index):
    fields = ['oil', 'unit_price', None, 'returned', 'net_volume', 'cash', 'ic_card', 'bank_card', 'third_party', 'other']
    values = ['92#', 7 + index, 100, 0, 100, 100, 0, 0, 0, 0]
    return [cell(f'classified.{index}.{field}' if field else None, values[c], bool(field), 'text' if c == 0 else 'volume') for c, field in enumerate(fields)] + [cell(None, 700 + index * 100) for _ in range(5)]

payload = {'station_name': 'isolated', 'payment': {}, 'sales': {}, 'handover': {'classified_caliber': {'status': 'pending'}, 'classified_block': {'title': '分类收款明细', 'headers': ['油品', '单价', '走字', '回罐', '净销量', '现金', 'IC', '银行', '第三方', '其他', '金额1', '金额2', '金额3', '金额4', '金额5'], 'rows': [classified(i) for i in range(3)], 'total_row': [cell(None, 0) for _ in range(15)]}, 'tank_block': {'title': '油罐库存', 'headers': ['罐号', '油品'] + [str(i) for i in range(9)], 'rows': [[cell(f'tank.{i}.tank_no', i + 1, True), cell(f'tank.{i}.oil', '92#', True, 'text')] + [cell(f'tank.{i}.{j}', 100, True) for j in range(9)] for i in range(2)]}}}

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path='/home/roy/.cache/ms-playwright/chromium-1228/chrome-linux64/chrome', headless=True, args=['--no-sandbox'])
    page = browser.new_page(viewport={'width': 1440, 'height': 1000})
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('dialog', lambda dialog: dialog.accept())
    html = '<link rel="stylesheet" href="/preview.css"><div id="report-preview-app"></div><script>window.PetrolAppBridge={getBusinessDate:()=>"2026-06-25",getStationName:()=>"isolated",registerDraftGuard:g=>window.guard=g};</script><script src="/preview.js"></script>'
    def route(request):
        url = request.request.url
        if url.endswith('/preview.js'):
            request.fulfill(body=BUNDLE.read_text(), content_type='application/javascript')
        elif url.endswith('/preview.css'):
            request.fulfill(body=BUNDLE.with_suffix('.css').read_text(), content_type='text/css')
        elif '/api/' in url:
            body = {'days': [{'business_date': '2026-06-25'}]} if url.endswith('/business-days') else payload
            request.fulfill(body=json.dumps(body), content_type='application/json')
        else:
            request.fulfill(body=html, content_type='text/html')
    page.route('http://audit.test/**', route)
    page.goto('http://audit.test/')
    page.evaluate('window.dispatchEvent(new Event("petrol:report-preview-activate"))')
    page.get_by_role('tab', name='油交接班表', exact=True).click()
    page.get_by_role('tab', name='分类收款明细', exact=True).click()
    page.wait_for_selector('.tabulator-row')
    def value(row, col):
        return page.locator('.tabulator-row').nth(row).locator(f'[tabulator-field="c{col}"]')
    value(0, 1).click()
    value(0, 1).locator('input').fill('9')
    # Insertion commits the still-active editor and destroys the old table before splice.
    page.get_by_role('button', name='在第 1 行下方插入新价档', exact=True).click()
    page.wait_for_timeout(100)
    assert value(0, 1).inner_text() == '9.00'
    assert value(2, 1).inner_text() == '8.00'
    page.get_by_role('button', name='删除第 2 行价档', exact=True).click()
    page.wait_for_timeout(100)
    assert value(1, 1).inner_text() == '8.00'
    assert value(2, 1).inner_text() == '9.00'
    value(0, 5).click()
    page.keyboard.press('Escape')
    value(0, 5).evaluate('(e)=>{const d=new DataTransfer();d.setData("text/plain","11\\t22");e.dispatchEvent(new ClipboardEvent("paste",{clipboardData:d,bubbles:true,cancelable:true}));}')
    page.wait_for_timeout(100)
    assert value(0, 5).inner_text() == '11.00'
    assert value(0, 6).inner_text() == '22.00'
    value(0, 1).click()
    page.keyboard.press('Escape')
    value(0, 1).evaluate('(e)=>{const d=new DataTransfer();d.setData("text/plain","88\\t99");e.dispatchEvent(new ClipboardEvent("paste",{clipboardData:d,bubbles:true,cancelable:true}));}')
    assert value(0, 1).inner_text() == '9.00'
    assert '只读' in page.locator('.preview-input-error').inner_text()
    page.get_by_role('tab', name='油罐库存', exact=True).click()
    value(0, 0).click()
    assert page.get_by_role('button', name='删除选中罐').is_enabled()
    assert not errors, errors
    print('PASS: active editor, insertion/deletion identity, rectangular paste, protected paste, tank rowClick; no page errors')
    browser.close()
