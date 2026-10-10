from pathlib import Path
from datetime import date
from petrol_station_app.business_date_policy import BusinessDatePolicy
import json
import pandas as pd
import pytest
from petrol_station_app import paths, database
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService, OrderConflictError
from petrol_station_app.order_record_query_service import OrderRecordQueryService
from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app.report_calculations import store_item_rows, payment_columns_from_orders

@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, 'runtime_dir', lambda: tmp_path / 'runtime')
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, **kw: setattr(self, 'today', lambda: date(2026,6,28)))
    return tmp_path

def workbook(rows):
    return OrderWorkbook(path='multi.xlsx', fuel=pd.DataFrame(), recharge=pd.DataFrame(), store=pd.DataFrame(rows), sheet_names=['便利店'])

def lines(amount=80):
    facts={'订单号':'S001','支付时间':'2026-06-26 10:00:00','支付方式':'现金','应付金额':100,'优惠金额':20,'实付金额':amount,'订单状态':'已取货'}
    return [{**facts,'商品条码':'001','商品名称':'水','数量':2,'商品单价':10}, {**facts,'商品条码':'002','商品名称':'纸','数量':3,'商品单价':20}]

def save(home, rows, digest='first', **kwargs):
    return OrderImportWorkflowService().record('multi.xlsx', digest, home/'multi.xlsx', {'2026-06-26':workbook(rows)}, '多商品隔离', **kwargs)

def test_items_amount_count_and_reordered_duplicate(isolated):
    rows=lines()
    assert save(isolated, rows)[0]['inserted_orders']==1
    loaded=OrderRecordQueryService().load_business_day_workbook('多商品隔离','2026-06-26')
    for w in [workbook(rows),loaded]:
        summary=build_dashboard_summary(w)
        assert summary.store_orders==1 and summary.store_amount==80
        assert summary.payment_breakdown==[{'name':'现金','orders':1,'amount':80.0}]
        items=store_item_rows(w)
        assert [(r['name'],r['quantity']) for r in items]==[('水',2),('纸',3)]
        assert items[0]['paid']==80 and items[1]['paid']=='整单金额见首行'
        assert payment_columns_from_orders(w)['非油品销售']['现金']==80
    assert save(isolated,rows)[0]['file_duplicate']
    repeat=save(isolated,list(reversed(rows)),'reordered')[0]
    assert repeat['inserted_orders']==0 and repeat['duplicate_orders']==1
    with database.connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM order_records').fetchone()[0]==1
        payload=json.loads(conn.execute('SELECT payload_json FROM order_records').fetchone()[0])
        assert payload['应付金额']==100 and payload['优惠金额']==20 and len(payload['商品明细'])==2

@pytest.mark.parametrize('field,value',[('实付金额',70),('支付方式','微信'),('数量',5)])
def test_real_conflicts_are_still_atomic(isolated,field,value):
    rows=lines();rows[1][field]=value
    if field=='数量':rows[1].update({'商品条码':'001','商品名称':'水','商品单价':10})
    with pytest.raises(OrderConflictError) as rejected: save(isolated,rows)
    assert rejected.value.impact['replacement_allowed'] is False
    with database.connect() as conn:assert conn.execute('SELECT COUNT(*) FROM order_records').fetchone()[0]==0

def test_changed_product_requires_reasoned_replacement(isolated):
    rows=lines();save(isolated,rows)
    rows[1]['数量']=4
    with pytest.raises(OrderConflictError) as rejected:save(isolated,rows,'changed')
    result=save(isolated,rows,'changed',replace_conflicts=True,replacement_reason='核对商品数量',expected_replacement_revision=rejected.value.impact['expected_replacement_revision'])
    assert result[0]['replaced_orders']==1
    loaded=OrderRecordQueryService().load_business_day_workbook('多商品隔离','2026-06-26')
    assert store_item_rows(loaded)[1]['quantity']==4
    assert build_dashboard_summary(loaded).store_amount==80


def test_excel_product_barcodes_keep_leading_zeroes(isolated):
    from petrol_station_app.parser import inspect_order_workbook
    file=isolated/'barcode.xlsx'
    with pd.ExcelWriter(file,engine='openpyxl') as writer:
        pd.DataFrame(columns=['订单号','支付时间','支付方式','应付金额','实付金额','订单状态','枪号','油号','油量(升)']).to_excel(writer,sheet_name='油品',index=False)
        pd.DataFrame(columns=['订单号','支付时间','支付方式','应付金额','实付金额']).to_excel(writer,sheet_name='加油卡充值',index=False)
        pd.DataFrame(lines()).to_excel(writer,sheet_name='便利店',index=False)
    validation,parsed=inspect_order_workbook(file)
    assert validation.ok,validation.errors
    assert parsed.store['商品条码'].tolist()==['001','002']
    OrderImportWorkflowService().record(file.name,'barcode-source',file,{'2026-06-26':parsed},'条码隔离')
    loaded=OrderRecordQueryService().load_business_day_workbook('条码隔离','2026-06-26')
    assert [r['商品条码'] for r in loaded.store.iloc[0]['商品明细']]==['001','002']


def test_legacy_numeric_barcode_does_not_create_false_reimport_conflict(isolated):
    row=lines()[0];row['商品条码']='195'
    save(isolated,[row])
    with database.connect() as conn:
        legacy=dict(row,商品条码=195)
        conn.execute('UPDATE order_records SET payload_json=?',(json.dumps(legacy,ensure_ascii=False),))
    result=save(isolated,[row],'reexport')[0]
    assert result['duplicate_orders']==1 and result['inserted_orders']==0


@pytest.mark.parametrize('field,value', [('实付金额', 6), ('支付方式', '微信'), ('数量', 5)])
def test_preview_uses_the_same_product_conflict_rule(isolated, field, value):
    from petrol_station_app.smart_import import classify_file
    rows = lines(4)
    rows[1][field] = value
    if field == '数量':
        rows[1].update({'商品条码': '001', '商品名称': '水', '商品单价': 10})
    file = isolated / 'conflict.xlsx'
    with pd.ExcelWriter(file, engine='openpyxl') as writer:
        pd.DataFrame(columns=['订单号','支付时间','支付方式','应付金额','实付金额','订单状态','枪号','油号','油量(升)']).to_excel(writer, sheet_name='油品', index=False)
        pd.DataFrame(columns=['订单号','支付时间','支付方式','应付金额','实付金额']).to_excel(writer, sheet_name='加油卡充值', index=False)
        pd.DataFrame(rows).to_excel(writer, sheet_name='便利店', index=False)
    result = classify_file(file, '08:00')
    assert result['status'] == 'conflict'
    assert result['business_dates'] == []
    assert not result['requires_row_exclusion']
    assert 'S001' in result['messages'][-1] and field in result['messages'][-1]
    assert '不可导入' in result['messages'][-1]
    with pytest.raises(OrderConflictError):
        save(isolated, rows)


def test_preview_accepts_identical_order_totals_and_duplicate_lines(isolated):
    from petrol_station_app.store_orders import store_order_conflict_messages
    assert store_order_conflict_messages(pd.DataFrame(lines() + lines())) == []
