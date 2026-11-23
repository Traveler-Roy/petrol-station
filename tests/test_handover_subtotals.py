from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from test_daily_returns import confirm
from test_financial_fact_service import station
from test_handover_review import prepare_cash, cells_and_rows


def test_partial_cash_subtotals_survive_save_reload_and_numeric_excel_export(station):
    prepare_cash(station);confirm(station,'2.5')
    financial=FinancialFactService();service=BusinessDayApplicationService()
    saved=financial.view(station,'2026-09-30');draft=deepcopy(saved['data'])
    draft['price_tiers'][0]['report_channels'].update(cash='3',member='7')
    draft['price_tiers'][1]['report_channels']['cash']=None
    original=deepcopy(draft)
    cells,rows,total=cells_and_rows(service.report_preview(station,'2026-09-30',draft=draft))
    missing_row=rows[1]['number']
    for col,expected,origin in [('E','3','10'),('J','30','100')]:
        descriptor=cells[f'{col}{total}']['descriptor']
        assert Decimal(descriptor['value'])==Decimal(expected)
        assert Decimal(descriptor['calculated_origin'])==Decimal(origin)
        assert descriptor['partial'] and descriptor['missing_count']==1
        assert descriptor['display_note']=='已填小计，缺 1 项'
        assert [item['address'] for item in descriptor['missing_inputs']]==[f'E{missing_row}']
    assert cells[f'E{missing_row}']['value'] is None
    assert cells[f'J{missing_row}']['value'] is None
    assert not cells[f'F{total}']['descriptor'].get('partial')
    assert draft==original
    financial.save(station,'2026-09-30',draft,saved['revision'],'保存含缺项的渠道草稿')
    reloaded,_,_=cells_and_rows(service.report_preview(station,'2026-09-30'))
    assert reloaded[f'E{total}']['descriptor']['partial']
    assert Decimal(reloaded[f'J{total}']['value'])==30
    generated=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    path=Path(next(f['path'] for f in generated['files'] if f['type']=='shift_handover'))
    book=load_workbook(path,data_only=True);ws=book['油交接班表']
    for col,value in [('E',3),('J',30)]:
        output=ws[f'{col}{total}']
        assert output.value==value and output.data_type=='n'
        assert '" *"' in output.number_format
        assert output.comment is None
    assert ws[f'E{missing_row}'].value is None
    assert ws[f'J{missing_row}'].value is None
    assert '缺项未计入' in ws.oddFooter.left.text
    assert '现金升数缺1项' in ws.oddFooter.left.text
    assert '现金金额缺1项' in ws.oddFooter.left.text
    assert '财务规则' in ws.oddFooter.left.text
    book.close()


def test_empty_cash_column_is_pending_while_explicit_zero_is_a_complete_total(station):
    prepare_cash(station);confirm(station,'2.5')
    view=FinancialFactService().view(station,'2026-09-30');draft=view['data']
    service=BusinessDayApplicationService()
    for tier in draft['price_tiers']:tier['report_channels']['cash']=None
    cells,_,total=cells_and_rows(service.report_preview(station,'2026-09-30',draft=draft))
    for col in 'EJ':
        descriptor=cells[f'{col}{total}']['descriptor']
        assert descriptor['value'] is None
        assert descriptor['partial'] and descriptor['missing_count']==2
        assert cells[f'{col}{total}']['value']=='待补齐，缺 2 项'
        assert len(descriptor['missing_inputs'])==2
    FinancialFactService().save(station,'2026-09-30',draft,view['revision'],'保存全空现金草稿')
    files=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)['files']
    book=load_workbook(next(item['path'] for item in files if item['type']=='shift_handover'),data_only=True)
    assert book.active[f'E{total}'].value=='待补齐，缺 2 项'
    assert book.active[f'J{total}'].value=='待补齐，缺 2 项'
    book.close()
    for tier in draft['price_tiers']:tier['report_channels']['cash']='0'
    cells,_,_=cells_and_rows(service.report_preview(station,'2026-09-30',draft=draft))
    for col in 'EJ':
        assert Decimal(str(cells[f'{col}{total}']['value']))==0
        assert not cells[f'{col}{total}']['descriptor'].get('partial')


def test_missing_price_keeps_amount_subtotal_and_locates_price_without_losing_cash_volume(station):
    prepare_cash(station);confirm(station,'2.5')
    draft=FinancialFactService().view(station,'2026-09-30')['data']
    draft['price_tiers'][0]['unit_price']=None
    cells,rows,total=cells_and_rows(BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=draft))
    assert Decimal(str(cells[f'E{total}']['value']))==10
    assert not cells[f'E{total}']['descriptor'].get('partial')
    amount=cells[f'J{total}']['descriptor']
    assert Decimal(amount['value'])==0 and amount['missing_count']==1
    assert [item['address'] for item in amount['missing_inputs']]==[f"I{rows[0]['number']}"]


def test_channel_prices_survive_save_preview_and_numeric_excel_export(station):
    prepare_cash(station)
    confirm(station, '2.5')
    day = '2026-09-30'
    financial = FinancialFactService()
    view = financial.view(station, day)
    draft = deepcopy(view['data'])
    tier = draft['price_tiers'][0]
    tier['report_channels'].update(cash='3', member='2', bank='4', third_party='1')
    tier['report_channel_prices'] = {'cash': '8.015', 'member': '0', 'bank': '8.02'}
    financial.save(station, day, draft, view['revision'], '核对渠道单价')
    assert financial.view(station, day)['data']['price_tiers'][0]['report_channel_prices'] == tier['report_channel_prices']
    cells, rows, total = cells_and_rows(BusinessDayApplicationService().report_preview(station, day))
    files = ReportApplicationService().generate(station, day, 'preview', {}, None)['files']
    book = load_workbook(next(f['path'] for f in files if f['type']=='shift_handover'), data_only=True)
    try:
        for col, value, price in [('J', '24.05', '8.015'), ('K', '32.08', '8.02'), ('L', '10', None), ('M', '0', '0')]:
            addr = f"{col}{rows[0]['number']}"
            desc = cells[addr]['descriptor']
            assert Decimal(desc['value']) == Decimal(value)
            assert desc.get('channel_price') == price
            if price is not None:
                assert desc['calculation_sources'][1]['value'] == price
            output = book['油交接班表'][addr]
            assert output.data_type == 'n' and Decimal(str(output.value)) == Decimal(value)
            if price is None:
                assert '单价' not in output.number_format
            else:
                assert '单价 ' + price in output.number_format
        assert Decimal(cells[f'J{total}']['value']) == Decimal('24.05')
    finally:
        book.close()
