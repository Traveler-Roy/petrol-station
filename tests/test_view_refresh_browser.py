"""Measure requests through the shipped shell, including its hidden editor mounts."""
from collections import Counter
import json
from urllib.parse import urlsplit

from playwright.sync_api import expect
from test_financial_fact_service import station
from test_today_step_navigation_browser import app_page


def test_day_switch_and_editor_focus_only_refresh_visible_work(station, app_page, tmp_path):
    page, _ = app_page
    page.add_init_script('''(() => {
      const original = window.setInterval.bind(window);
      window.permissionTimers = [];
      window.setInterval = (fn, delay, ...args) => {
        if (delay === 30000 || delay === 5000) window.permissionTimers.push(fn);
        return original(fn, delay, ...args);
      };
    })();''')
    page.goto('http://127.0.0.1:18987/#today')
    selector = page.locator('#business-day-select')
    expect(selector).to_have_value('2026-09-30')
    page.wait_for_load_state('networkidle')
    page.evaluate('''() => {
      const fetch = window.fetch;
      window.refreshProbe = { pending: 0, changed: performance.now() };
      window.fetch = async (...args) => {
        const probe = window.refreshProbe;
        probe.pending++;
        try { return await fetch(...args); }
        finally { probe.pending--; probe.changed = performance.now(); }
      };
    }''')
    requests = []
    page.on('request', lambda r: requests.append(urlsplit(r.url).path))

    def sample(action):
        page.wait_for_load_state('networkidle')
        requests.clear()
        page.evaluate('window.refreshProbe.changed = performance.now()')
        action()
        page.wait_for_function('!window.refreshProbe.pending && performance.now() - window.refreshProbe.changed > 500')
        return dict(Counter(path for path in requests if path.startswith('/api/')))

    home = sample(lambda: selector.select_option('2026-09-29'))
    # Await the committed day even if an event returns before rendering finishes.
    expect(page.locator('#today-business-date')).to_contain_text('2026-09-29')
    opened = sample(lambda: page.locator('.nav-drawer [data-target-view="report-preview"]').click())
    preview = page.locator('#report-preview-app')
    expect(preview.locator('.report-paper').first).to_be_visible()
    report = sample(lambda: selector.select_option('2026-09-30'))
    focused = sample(lambda: page.evaluate("window.dispatchEvent(new Event('focus'))"))
    counts = dict(home=home, opened=opened, report=report, focused=focused)
    print(json.dumps(counts))
    def simulate_hidden_poll():
        page.evaluate("""() => {
          Object.defineProperty(document, 'hidden', { configurable: true, value: true });
          if (!window.permissionTimers.length) throw new Error('No permission polls registered');
          for (const tick of window.permissionTimers) tick();
        }""")
    hidden = sample(simulate_hidden_poll)
    page.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))")
    assert not any(path.endswith(('/mutation-permissions', '/history-protection')) for path in hidden)
    layout = {}
    for width in (1500, 850, 520):
        page.set_viewport_size({'width': width, 'height': 900})
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_function("Math.abs(document.querySelector('.topbar').getBoundingClientRect().height - parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--global-topbar-height'))) < 2")
        layout[width] = page.evaluate("""() => Object.fromEntries(['.topbar','.nav-drawer','#report-preview-app .preview-sticky-header'].map(s=>{
          const el=document.querySelector(s), b=el.getBoundingClientRect(), css=getComputedStyle(el);
          return [s,[b.x,b.y,b.width,b.height,css.position,css.display,css.top]];
        }))""")
        page.screenshot(path=str(tmp_path/f'report-{width}.png'))
    print(json.dumps(layout))
    page.get_by_role('button', name='打开导航').click()
    expect(page.locator('#global-nav-drawer')).to_have_css('width', '250px')
    page.locator('.nav-drawer [data-target-view="today"]').click()
    expect(page.locator('#today-header')).to_be_visible()
    expect(page.locator('#global-nav-drawer')).not_to_be_visible()
    for width, boxes in layout.items():
        topbar, rail, tools = boxes['.topbar'], boxes['.nav-drawer'], boxes['#report-preview-app .preview-sticky-header']
        assert topbar[4] == tools[4] == 'sticky'
        assert abs(tools[1] - topbar[3]) < 2
        assert rail[2] == (76 if width > 600 else 0)
        assert tools[0] == topbar[0] == rail[2]
    assert '/api/business-days/2026-09-29/supplements' not in home
    assert '/api/business-days/2026-09-30/financial-facts' not in report
    assert home.get('/api/business-days/2026-09-29/report-preview', 0) == 0
    assert opened.get('/api/business-days/2026-09-29/report-preview') == 1
    assert '/api/business-days' not in opened
    assert report.get('/api/business-days/2026-09-30/report-preview') == 1
    assert focused.get('/api/business-days/2026-09-30/mutation-permissions') == 1


def test_history_supplements_load_when_corrections_open(station, app_page):
    page, _ = app_page
    page.goto('http://127.0.0.1:18987/#history')
    page.locator('[data-history-date="2026-09-29"]').click()
    section = page.locator('[data-history-section="corrections"]')
    expect(section).to_be_visible()
    with page.expect_response(lambda r: r.url.endswith('/2026-09-29/supplements')) as response:
        section.click()
    assert response.value.ok
    expect(page.locator('#supplement-business-date')).to_have_value('2026-09-29')
