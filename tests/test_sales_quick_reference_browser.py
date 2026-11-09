"""Customer finished reports are comparison fixtures, not product inputs."""
from playwright.sync_api import expect
from petrol_station_app.financial_fact_service import FinancialFactService
from test_report_isolation_browser import station, workbench, ready, switch


def test_customer_report_adoption_is_not_offered(workbench):
    page,station,requests,tmp=workbench
    service=FinancialFactService();before=service.view(station,'2026-09-30')
    switch(page,'销售日报')
    page.get_by_role('button',name='快报明细',exact=True).click();ready(page)
    expect(page.get_by_role('button',name='采用客户快报',exact=True)).to_have_count(0)
    expect(page.get_by_label('选择客户销售日报')).to_have_count(0)
    assert page.evaluate('typeof window.workbench.financialEditor.adoptCustomerQuick')=='undefined'
    after=service.view(station,'2026-09-30')
    assert after['revision']==before['revision'] and after['data']==before['data']
    assert requests==[]
