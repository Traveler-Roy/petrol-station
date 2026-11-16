from copy import deepcopy
from test_financial_fact_service import station
from test_report_isolation_browser import workbench,ready,edit,switch,save
from petrol_station_app.financial_fact_service import FinancialFactService


def test_editor_uses_preview_snapshot_and_other_report_save_does_not_conflict(workbench):
    page,site,requests,tmp=workbench
    reads=[]
    def reject_extra_read(route):
        reads.append(route.request.url);route.fulfill(status=500,json={'detail':'unexpected second read'})
    page.route('**/financial-facts',reject_extra_read)
    page.reload();ready(page)
    assert not reads
    switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click()
    edit(page,'快报明细','C3','25')
    service=FinancialFactService();before=service.view(site,'2026-09-30');draft=deepcopy(before['data']);draft['payment_note']='other report saved'
    service.save(site,'2026-09-30',draft,before['revision'],'other report',report_scope='payment',expected_report_token=before['report_tokens']['payment'])
    save(page)
    assert not page.evaluate('window.workbench.error')
    after=service.view(site,'2026-09-30')
    assert after['data']['sales_price_rows'][0]['net_liters']=='25'
    assert after['data']['payment_note']=='other report saved'
    assert requests[-1]['expected_report_token']==before['report_tokens']['sales']
    assert not reads
