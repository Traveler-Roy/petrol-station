"""Source-driven columns, stable saved identities, and side-effect-free previews."""
import json
from copy import deepcopy
from decimal import Decimal
from uuid import uuid4

import pandas as pd
from openpyxl import load_workbook
from petrol_station_app import database
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.report_import_reference import preview_financial_view
from petrol_station_app.report_application_service import ReportApplicationService
from test_financial_fact_service import station

DAY='2026-09-30'


def import_receipts(station, tmp_path, entries):
    rows=[dict(订单号=uuid4().hex,支付时间=DAY+' 10:00:00',支付方式=name,应付金额=amount,
               实付金额=amount,油号='92#',订单状态=status,消单状态='已消单',**{'油量(升)':1,'挂牌价(元/升)':7})
          for name,amount,status in entries]
    workbook=OrderWorkbook('synthetic-new-channels.xlsx',pd.DataFrame(rows),pd.DataFrame(),pd.DataFrame(),[])
    OrderImportWorkflowService().record('synthetic-new-channels.xlsx',uuid4().hex,tmp_path/'source.xlsx',{DAY:workbook},station)


def test_new_source_names_add_columns_and_save_with_stable_ids(station,tmp_path):
    service=FinancialFactService()
    import_receipts(station,tmp_path,[('新支付甲',12,'已支付'),('新支付甲扩展',23,'已支付'),('未成交渠道',9,'已取消'),('合计',999,'已支付'),('缺额渠道',None,'已支付')])
    registered=deepcopy(service.channels(station))
    view=service.view(station,DAY)
    ids={c['label']:c['channel_id'] for c in view['channels']}
    assert '未成交渠道' not in ids and '合计' not in ids
    assert ids['新支付甲']!=ids['新支付甲扩展']
    settlements={r['channel_id']:r for r in view['reference_data']['settlements']}
    assert Decimal(settlements[ids['新支付甲']]['fuel_sales'])==12
    assert Decimal(settlements[ids['新支付甲扩展']]['fuel_sales'])==23
    assert settlements[ids['缺额渠道']]['fuel_sales'] is None
    preview=BusinessDayApplicationService().report_preview(station,DAY)
    block=preview['payment']['customer_block']
    assert '新支付甲' in block['headers'] and '新支付甲扩展' in block['headers']
    assert 'cash' not in block['headers']  # configured but not in the day's sources/facts
    assert service.channels(station)==registered
    assert service.view(station,DAY)['source_revision']==view['source_revision']
    saved=service.save(station,DAY,view['reference_data'],0,'保存原始表带入结果')
    assert {r['channel_id']:r for r in saved['data']['settlements']}==settlements
    assert ids['新支付甲'] in {c['channel_id'] for c in service.channels(station)['channels']}
    generated=ReportApplicationService().generate(station,DAY,'preview',{},None)
    book=load_workbook(next(f['path'] for f in generated['files'] if f['type']=='payment_detail'))
    sheet=book['班结收款明细']
    column=next(c.column for c in sheet[3] if c.value=='新支付甲扩展')
    assert Decimal(str(sheet.cell(4,column).value))==23
    assert book.sheetnames==['班结收款明细']
    book.close()
    assert not any(h.startswith('新支付') for h in BusinessDayApplicationService().report_preview(station,'2026-09-29')['payment']['customer_block']['headers'])
    # A later source name containing the old name must remain a distinct channel.
    import_receipts(station,tmp_path,[('新支付甲扩展二',31,'已支付')])
    changed=service.view(station,DAY)
    combined=preview_financial_view(changed)
    new_id=next(c['channel_id'] for c in changed['channels'] if c['label']=='新支付甲扩展二')
    assert Decimal(next(r['fuel_sales'] for r in combined['data']['settlements'] if r['channel_id']==new_id))==31
    assert combined['data']['confirmed'] is False
    assert service.view(station,DAY)['data']==saved['data']


def test_shift_source_channels_aliases_and_saved_corrections_are_preserved(station,tmp_path):
    service=FinancialFactService()
    import_receipts(station,tmp_path,[('原渠道甲',12,'已支付')])
    view=service.view(station,DAY);draft=deepcopy(view['reference_data'])
    draft['settlements'][0]['fuel_sales']='777'
    saved=service.save(station,DAY,draft,0,'已有原格修订')
    with database.connect() as connection:
        day_id=connection.execute('SELECT id FROM business_days WHERE station_name=? AND business_date=?',(station,DAY)).fetchone()[0]
        finance={'rows':[{'支付类型':'班报新渠道','加油实收':25,'购物金额':2,'充值实收':3},
                         {'支付类型':'富友','加油实收':40}, {'支付类型':'总计','加油实收':65}]}
        connection.execute('INSERT INTO shift_report_imports(id,business_day_id,station_name,filename,file_hash,stored_path,created_at,finance_payload_json) VALUES (?,?,?,?,?,?,?,?)',
                           ('synthetic',day_id,station,'synthetic.xlsx','synthetic','',DAY,json.dumps(finance)))
    changed=service.view(station,DAY)
    result=preview_financial_view(changed)
    ids={c['label']:c['channel_id'] for c in changed['channels']}
    rows={r['channel_id']:r for r in result['data']['settlements']}
    assert rows[draft['settlements'][0]['channel_id']]['fuel_sales']=='777'
    assert rows[ids['班报新渠道']]['fuel_sales']=='25'
    assert rows[ids['班报新渠道']]['non_oil_sales']=='2'
    assert rows[ids['富友收款']]['fuel_sales']=='40'
    assert '总计' not in ids
    assert service.view(station,DAY)['data']==saved['data']
