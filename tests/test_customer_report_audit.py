"""Sanitized checks for acceptance evidence; no customer data in the repository."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from decimal import Decimal

from openpyxl import Workbook

spec = importlib.util.spec_from_file_location('customer_audit',Path(__file__).parents[1]/'tools/audit_customer_reports.py')
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class Sheet:
    def __init__(self,rows,name='Sheet1'):
        self.rows=rows;self.name=name;self.nrows=len(rows);self.ncols=max(len(row) for row in rows)
    def row_values(self,row):return self.rows[row]
    def cell_value(self,row,col):return self.rows[row][col]
    def cell_type(self,row,col):return 2 if audit.number(self.cell_value(row,col)) else 1


def fixture_inputs(*,blank_return=False,changing_price=False):
    payment=Sheet([[label,'','',1,2,3,4,5,6,'',7,8,9,10,11,0,0,'','','']
                   for label in ('油品销售','会员充值','非油品销售')])
    handover=Sheet([['品种','走字数','','','','','','','','','','',''],
                   ['92#',10,'' if blank_return else 0,10,'','','','',6,0,0,0,0],
                   ['95#',10,0,10,'','','','',6,0,0,0,0],
                   ['0#',10,0,10,'','','','',6,0,0,0,0],
                   ['罐号','','','','','','','','','','','','']])
    guns=[{'oil':oil,'volume':10,'price':7} for oil in audit.OILS]
    if changing_price:guns.append({'oil':'92#','volume':1,'price':8})
    shift=SimpleNamespace(guns=guns,oils=[{'oil':oil,'machine_price':7} for oil in audit.OILS])
    labels=['现金','本站会员卡消费','富友收款','易宝收款','电汇','北国','滴滴','团油','抖音','交行']
    channels=[{'label':label,'channel_id':str(i)} for i,label in enumerate(labels)]
    return audit.reference_inputs(payment,handover,shift,channels)


def test_source_blank_zero_and_half_up_are_distinct():
    assert audit.source_number('') is None
    assert audit.source_number(0)=='0'
    assert audit.cell_equal(Decimal('1.005'),Decimal('1.01'))
    assert not audit.cell_equal(Decimal('1.005'),Decimal('1.00'))


def test_discounted_classification_prices_never_replace_listed_price():
    result=fixture_inputs()
    assert {row['unit_price'] for row in result['facts']['price_tiers']}=={'7'}
    assert result['facts']['discount_amount'] is None
    assert result['unassigned_bonus']=='5'
    assert all(row['recharge_bonus'] is None for row in result['facts']['settlements'])


def test_missing_returns_and_multiplied_price_evidence_remain_missing():
    result=fixture_inputs(blank_return=True,changing_price=True)
    pump=next(row for row in result['facts']['pumps'] if row['oil']=='92#')
    tier=next(row for row in result['facts']['price_tiers'] if row['oil']=='92#')
    assert pump['gross_liters']=='11' and pump['returned_liters'] is None
    assert tier['net_liters'] is None and tier['unit_price'] is None


def test_gun_semantic_mapping_accounts_for_inserted_price_column():
    sheet=Sheet([['92#',1,100,110,10,'','','','','','','','']])
    book=Workbook();target=book.active;target.title='油枪走字'
    for c,v in enumerate(['品种','枪号','油价','接班字码','交班字码','走字数'],1):target.cell(4,c,v)
    for c,v in enumerate(['92#',1,7,100,110,10],1):target.cell(5,c,v)
    rows=audit.inventory('2026-06-25','shift_handover',SimpleNamespace(sheets=lambda:[sheet]),book)
    assert all(row[4]=='match' for row in rows)
    assert rows[2][3]=='油枪走字!D5'


def test_original_internal_sum_error_has_proof_and_four_category_label():
    handover=Sheet([['92#',1,100,110,10,'','','','','','','',''],
                    ['品种','走字数','','','','','','','','','','',''],
                    ['合计',9,0,9,'','','','','','','','','']])
    empty=SimpleNamespace(sheets=lambda:[])
    payment=Sheet([['布局']+['']*19])
    issues=audit.source_arithmetic_issues('2026-06-25',{'shift_handover':SimpleNamespace(sheet_by_index=lambda _:handover),
        'payment_detail':SimpleNamespace(sheet_by_index=lambda _:payment),'sales_daily':empty})
    assert len(issues)==1 and issues[0]['category']=='原表错误'
    assert issues[0]['expected']=='10' and issues[0]['actual']==9


def test_worker_cannot_use_the_live_home(monkeypatch,tmp_path):
    import pytest
    monkeypatch.delenv('PETROL_CUSTOMER_AUDIT_ISOLATED',raising=False)
    with pytest.raises(ValueError,match='隔离运行目录'):
        audit.run(tmp_path,tmp_path,tmp_path)
