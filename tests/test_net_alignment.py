from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from petrol_station_app.settlement_calculator import canonical_facts
from test_financial_fact_service import station, data
from test_handover_review import prepare_cash, cells_and_rows
from test_daily_returns import confirm


def test_aligned_standalone_net_keeps_returns_and_original_sources_with_saved_blue_origin(station):
    prepare_cash(station);confirm(station,'2.5')
    financial=FinancialFactService();service=BusinessDayApplicationService()
    saved=financial.view(station,'2026-09-30');draft=deepcopy(saved['data'])
    pumps=deepcopy(draft['pumps']);returned=[row.get('report_returned_liters') for row in draft['price_tiers']]
    draft['price_tiers'][0]['report_channels'].update(cash='4',member='7',bank=None,third_party=None)
    trial,rows,total=cells_and_rows(service.report_preview(station,'2026-09-30',draft=draft))
    r=rows[0]['number'];assert Decimal(trial[f'D{r}']['value'])==10
    assert rows[0]['balance']['status']=='mismatch' and Decimal(rows[0]['balance']['channel_total'])==11
    draft['price_tiers'][0].update(net_liters='11',report_aligned_net_liters='11')
    before=deepcopy(draft)
    cells,rows,_=cells_and_rows(service.report_preview(station,'2026-09-30',draft=draft))
    assert draft==before and draft['pumps']==pumps
    assert [row.get('report_returned_liters') for row in draft['price_tiers']]==returned
    assert rows[0]['balance']['status']=='balanced'
    assert Decimal(cells[f'D{r}']['value'])==11 and Decimal(cells[f'B{r}']['value'])==11
    assert cells[f'D{r}']['descriptor']['automatic_alignment']
    assert Decimal(cells[f'D{r}']['descriptor']['calculated_origin'])==10
    financial.save(station,'2026-09-30',draft,saved['revision'],'按已填渠道对齐净销量')
    reloaded=service.report_preview(station,'2026-09-30')
    detail=next(sheet for sheet in reloaded['printable_sheets']['sales'] if sheet['name']=='快报明细')
    quick_net=next(cell['descriptor'] for row in detail['rows'] for cell in row['cells'] if cell['address']=='C3')
    assert not quick_net.get('automatic_alignment')
    assert Decimal(quick_net['value'])==10  # Independent sales copy is not aligned with the handover.
    loaded,_,_=cells_and_rows(reloaded)
    assert loaded[f'D{r}']['descriptor']['automatic_alignment']
    assert Decimal(loaded[f'D{r}']['descriptor']['calculated_origin'])==10
    generated=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    book=load_workbook(next(f['path'] for f in generated['files'] if f['type']=='shift_handover'),data_only=True)
    assert book.active[f'D{r}'].value==11 and book.active[f'D{total}'].value==11
    book.close()
    draft['price_tiers'][0]['net_liters']='12'
    assert 'report_aligned_net_liters' not in canonical_facts(draft)['price_tiers'][0]


def test_linked_alignment_uses_gross_plus_preserved_returns_and_clears_stale_provenance(station):
    financial=FinancialFactService();facts=data()
    facts['pumps'][0]['report_row_id']='linked';facts['price_tiers'][0]['report_row_id']='linked'
    facts['price_tiers'][0]['report_channels']={'cash':'0.1','member':'0.2','bank':None,'third_party':None}
    financial.save(station,'2026-09-30',facts,0,'合成关联行')
    saved=financial.view(station,'2026-09-30');draft=deepcopy(saved['data'])
    draft['pumps'][0].update(gross_liters='1.3',report_aligned_gross_liters='1.3')
    draft['price_tiers'][0].update(net_liters='0.3',report_aligned_net_liters='0.3')
    clean=canonical_facts(draft)
    assert clean['pumps'][0]['returned_liters']=='1'
    assert Decimal(clean['price_tiers'][0]['net_liters'])==Decimal('0.3')
    cells,rows,_=cells_and_rows(BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=draft))
    r=rows[0]['number']
    assert cells[f'B{r}']['descriptor']['automatic_alignment']
    assert cells[f'D{r}']['descriptor']['automatic_alignment']
    assert rows[0]['balance']['status']=='balanced'
    financial.save(station,'2026-09-30',draft,saved['revision'],'按渠道对齐关联净销量')
    assert financial.view(station,'2026-09-30')['data']['price_tiers'][0]['report_aligned_net_liters']=='0.3'
    draft['pumps'][0]['gross_liters']='2.3';manual=canonical_facts(draft)
    assert 'report_aligned_gross_liters' not in manual['pumps'][0]
    assert 'report_aligned_net_liters' not in manual['price_tiers'][0]
    assert Decimal(manual['price_tiers'][0]['net_liters'])==Decimal('1.3')
