from decimal import Decimal
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from test_financial_fact_service import station, data


def test_quick_detail_seeds_detached_prices_and_shares_sales_count_facts(station):
    facts=data(); facts.update(confirmed=False,traffic_92='347')
    facts['price_tiers'][0]['report_previous_volume']='25'
    FinancialFactService().save(station,'2026-09-30',facts,0,'快报同源录入')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    sales=preview['printable_sheets']['sales']
    assert [s['name'] for s in sales]==['销售快报','快报明细']
    cells=lambda sheet:{c['address']:c for row in sheet['rows'] for c in row['cells']}
    summary,quick=cells(sales[0]),cells(sales[1])
    assert Decimal(str(summary['F3']['value']))==Decimal(str(quick['G3']['value']))==347
    assert Decimal(str(summary['D3']['value']))==Decimal(str(quick['E3']['value']))==25
    assert Decimal(str(quick['F3']['value']))==-15
    assert quick['D4']['value']==summary['C4']['value']
    assert quick['B3']['descriptor']['fact_target']=={'group':'sales_price_rows','field':'unit_price','index':0}
    assert quick['C3']['descriptor']['fact_target']=={'group':'sales_price_rows','field':'net_liters','index':0}
    assert 'fact_target' not in quick['D3']['descriptor']
    assert 'fact_target' not in quick['F3']['descriptor']
    handover=cells(preview['printable_sheets']['handover'][0])
    assert Decimal(str(handover['I19']['value']))==Decimal(str(quick['B3']['value']))
    assert Decimal(str(handover['D19']['value']))==Decimal(str(quick['C3']['value']))
