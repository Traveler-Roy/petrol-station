"""A same-day refresh keeps the table mounted and respects later user scrolling."""
import time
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
    switch(page,'油交接班表');edit(page,'油交接班表','I19','11')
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
