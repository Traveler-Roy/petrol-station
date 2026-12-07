"""A same-day refresh keeps the table mounted and respects later user scrolling."""
import time
from pathlib import Path
from petrol_station_app.financial_fact_service import FinancialFactService
from test_financial_fact_service import station
from test_report_isolation_browser import workbench, ready, switch, edit, save


def settled(page):
    ready(page)
    page.wait_for_function('window.workbench.financialEditor?.baseline && !window.workbench.financialEditor.actionBusy')
    page.wait_for_timeout(80)


def bottom(page):
    page.set_viewport_size({'width':1440,'height':650});switch(page,'油交接班表');settled(page)
    page.evaluate('window.scrollTo(0,document.documentElement.scrollHeight-750)');page.wait_for_timeout(160)
    y=page.evaluate('window.scrollY');assert y>200
    return y


def open_long_handover_report(page, site):
    service = FinancialFactService()
    day = '2026-09-30'
    view = service.view(site, day)
    facts = view['data']
    facts['pumps'].append({'oil': '95#', 'gross_liters': '12', 'returned_liters': '0'})
    facts['price_tiers'].extend(
        {'oil': '92#', 'unit_price': f'8.{i:02}', 'net_liters': '1', 'report_tier_id': f'tier-{i}'}
        for i in range(30)
    )
    service.save(site, day, facts, view['revision'], '历史泵码及长价档', system_update=True)
    page.reload()
    ready(page)
    page.add_style_tag(path=Path(__file__).resolve().parents[1]/'src/petrol_station_app/static/payment-review.css')
    switch(page, '油交接班表')
    return page.get_by_role('navigation', name='交接班核对分区')


def test_background_refresh_keeps_vertical_position_and_existing_paper(workbench):
    page,site,requests,tmp=workbench;y=bottom(page)
    def delay(route):time.sleep(.35);route.fallback()
    page.route('**/report-preview',delay)
    page.evaluate('''() => {
      window.originalPaper=document.querySelector('.report-paper');window.samples=[];window.sampleActive=true;
      function sample(){samples.push({y:scrollY,paper:originalPaper.isConnected});if(sampleActive)requestAnimationFrame(sample);}
      requestAnimationFrame(sample);
      window.dispatchEvent(new CustomEvent('petrol:business-day-changed',{detail:{businessDate:'2026-09-30'}}));
    }''')
    page.wait_for_timeout(900);settled(page)
    samples=page.evaluate('sampleActive=false;samples')
    assert all(item['paper'] for item in samples)
    assert max(abs(item['y']-y) for item in samples)<=2,samples


def test_save_and_followup_refresh_preserve_position_and_undo(workbench):
    page,site,requests,tmp=workbench
    nav = open_long_handover_report(page, site)
    nav.get_by_role('button', name='价档明细').click()
    edit(page,'油交接班表','I19','11')
    y=bottom(page);save(page);settled(page)
    assert abs(page.evaluate('scrollY')-y)<=2
    page.evaluate("window.dispatchEvent(new CustomEvent('petrol:business-day-changed',{detail:{businessDate:'2026-09-30'}}))")
    settled(page)
    assert abs(page.evaluate('scrollY')-y)<=2
    page.locator('.preview-top-actions').get_by_role('button',name='撤销上一步修改',exact=True).click();settled(page)
    assert page.evaluate('window.workbench.financialEditor.document.price_tiers[0].unit_price')=='10'


def test_user_scroll_during_refresh_is_not_reversed(workbench):
    page,site,requests,tmp=workbench;y=bottom(page)
    def delay(route):time.sleep(.45);route.fallback()
    page.route('**/report-preview',delay)
    page.evaluate("window.dispatchEvent(new CustomEvent('petrol:business-day-changed',{detail:{businessDate:'2026-09-30'}}))")
    # The delayed network response leaves time for a real wheel event.
    page.mouse.move(1420,400);page.mouse.wheel(0,-250)
    page.wait_for_timeout(180);target=page.evaluate('scrollY')
    assert target<y
    settled(page)
    assert abs(page.evaluate('scrollY')-target)<=2


def test_switch_to_price_details_keeps_viewport_and_tab_strip_in_place(workbench):
    page, site, _, _ = workbench
    nav = open_long_handover_report(page, site)
    prices = nav.get_by_role('button', name='价档明细')
    for width, height in [(1440, 680), (800, 420)]:
        page.set_viewport_size({'width': width, 'height': height})
        if width == 800:
            prices.evaluate("""button => {
                const header = document.querySelector('.preview-sticky-header');
                const gap = button.getBoundingClientRect().top - header.getBoundingClientRect().bottom;
                window.scrollBy(0, Math.floor(gap / 2));
            }""")
        # Record the actual pointer-down position after any scrolling required to reach the tab.
        prices.evaluate("""button => button.addEventListener('pointerdown', () => {
          window.tabSamples = [];
          const sample = () => tabSamples.push([window.scrollY, button.getBoundingClientRect().top]);
          sample();
          const frame = () => { sample(); if (tabSamples.length < 8) requestAnimationFrame(frame); };
          requestAnimationFrame(frame);
        }, {once: true})""")
        prices.click()
        page.wait_for_function('window.tabSamples.length >= 8')
        assert prices.get_attribute('aria-pressed') == 'true'
        samples = page.evaluate('window.tabSamples')
        if width == 800:
            assert samples[0][0] > 0
        for y, tab_top in samples:
            assert abs(y - samples[0][0]) <= 1 and abs(tab_top - samples[0][1]) <= 1, samples
        nav.get_by_role('button', name='油枪走字').click()
