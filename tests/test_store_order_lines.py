"""A multi-item source order must survive import as separate unchanged facts."""
import io
from copy import deepcopy
from decimal import Decimal

import pandas as pd
import pytest

from petrol_station_app import database
from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.order_record_query_service import OrderRecordQueryService
from petrol_station_app.refund_import_repository import RefundImportRepository
from petrol_station_app.revision_service import RevisionService
from petrol_station_app.smart_import_workflow_service import SmartImportWorkflowError
from petrol_station_app.store_line_identity import order_record_key
from test_smart_import_history_acceptance import (
    RECENT, scenario, row, preview, commit, raw_orders,
)
from station_client import provision_station


def item(barcode, name, **changes):
    return {'订单号': 'S-0001', '支付时间': RECENT + ' 20:35:15', '支付方式': '验收收款',
        '应付金额': 0, '优惠金额': 0, '实付金额': 0, '订单状态': '已取货',
        '商品类型': '实物商品', '商品条码': barcode, '商品名称': name,
        '商品规格': '', '商品单价': '400积分', '数量': 1, **changes}


def items():
    return [item('00789', '陶瓷水杯'), item('00195', '八连包纸抽'),
            item('00678', '洗菜篮', 商品单价='200积分')]


def excel(store, fuel=None, recharge=None):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
        pd.DataFrame([row(RECENT)] if fuel is None else fuel).to_excel(writer, sheet_name='油品', index=False)
        pd.DataFrame(recharge or [], columns=['订单号','支付时间','支付方式','应付金额','实付金额']).to_excel(
            writer, sheet_name='加油卡充值', index=False)
        pd.DataFrame(store).to_excel(writer, sheet_name='便利店', index=False)
    return buffer.getvalue()


def import_items(scenario, store):
    p = preview(scenario, [('商品.xlsx', excel(store))])
    return commit(scenario, p)


def saved(scenario):
    return OrderRecordQueryService().load_business_day_workbook(scenario[0], RECENT)


def test_excel_three_distinct_skus_preserve_all_source_rows_and_count_one_store_order(scenario):
    source = items()
    result = import_items(scenario, source)
    assert result['files'][0]['imports'][0]['inserted_orders'] == 4  # Four source records, two orders.
    assert saved(scenario).store.to_dict('records') == source
    summary = build_dashboard_summary(saved(scenario))
    assert summary.store_orders == 1 and summary.total_fuel_orders == 1
    assert next(r for r in summary.category_breakdown if r['name']=='便利店')['orders'] == 1
    assert summary.store_amount == 0
    with database.connect() as connection:
        records = connection.execute("SELECT order_no,payload_json FROM order_records WHERE order_type='store'").fetchall()
        assert len(records) == 3 and len({r['order_no'] for r in records}) == 3
        assert all(r['order_no'].startswith('store-line-') for r in records)
        assert RefundImportRepository(connection).original(scenario[0], 'store', 'S-0001') is None


def test_reordered_export_and_repeated_upload_are_idempotent(scenario):
    source = items()
    import_items(scenario, source)
    before = raw_orders(scenario[0])
    revision = RevisionService().object_revision(scenario[0], RECENT, 'orders')
    # A changed file hash with the same item facts is a no-op, without an edit reason.
    result = import_items(scenario, list(reversed(source)))
    assert result['files'][0]['imports'][0]['inserted_orders'] == 0
    assert raw_orders(scenario[0]) == before
    assert RevisionService().object_revision(scenario[0], RECENT, 'orders') == revision
    assert build_dashboard_summary(saved(scenario)).store_orders == 1


def test_appending_new_sku_obeys_reason_and_cas(scenario):
    import_items(scenario, items())
    p = preview(scenario, [('新增商品.xlsx', excel(items()+[item('00321','水壶')]))])
    with pytest.raises(SmartImportWorkflowError, match='原因'):
        commit(scenario, p)
    with pytest.raises(SmartImportWorkflowError, match='修改|修订'):
        commit(scenario, p, replacement_reason='核对补入商品', expected_revisions={RECENT:0})
    assert len(saved(scenario).store) == 3
    commit(scenario, p, replacement_reason='按原购物明细补入第四项商品')
    assert len(saved(scenario).store) == 4
    assert build_dashboard_summary(saved(scenario)).store_orders == 1


def test_same_sku_quantity_revision_preserves_record_id_and_requires_confirmation(scenario):
    source = items()
    import_items(scenario, source)
    before = raw_orders(scenario[0])
    changed = deepcopy(source)
    changed[0]['数量'] = 2
    changed[0]['商品名称'] = '陶瓷水杯（核对名称）'
    p = preview(scenario, [('更正.xlsx', excel(changed))])
    with pytest.raises(SmartImportWorkflowError) as error:
        commit(scenario, p)
    assert error.value.detail['files'][0]['conflicts'][0]['order_no'] == 'S-0001'
    assert raw_orders(scenario[0]) == before
    commit(scenario, p, replace_order_conflicts=True, confirm_replacement_impact=True,
           replacement_reason='核对杯子数量及商品名称')
    assert saved(scenario).store.to_dict('records') == changed
    assert {r['id'] for r in raw_orders(scenario[0])} == {r['id'] for r in before}
    audit = next(r for r in RevisionService().fact_history(scenario[0], RECENT) if r['action']=='replaced')
    assert audit['data']['before']['数量'] == 1 and audit['data']['after']['数量'] == 2


def test_explicit_line_id_separates_same_sku_and_unidentified_conflict_is_not_guessed(scenario):
    a = item('001','同商品', 商品行号='00001', 数量=1)
    b = item('001','同商品', 商品行号='00002', 数量=2)
    import_items(scenario, [a,b])
    assert saved(scenario).store.to_dict('records') == [a,b]
    assert order_record_key('store',a) != order_record_key('store',b)
    other = '行身份歧义站'
    provision_station(other)
    ambiguous = (other, scenario[1], scenario[2])
    p = preview(ambiguous, [('缺行号.xlsx', excel([item('001','同商品'),item('001','同商品',数量=2)]))])
    with pytest.raises(SmartImportWorkflowError) as error:
        commit(ambiguous, p)
    assert error.value.detail['files'][0]['conflicts'][0]['source'] == 'same_file'
    assert raw_orders(other) == []


def test_legacy_single_item_identity_remains_compatible_and_refund_links_same_record(scenario):
    source = [item('001','普通商品',订单状态='已支付',应付金额=5,实付金额=5,商品单价=5)]
    import_items(scenario, source)
    # Simulate an existing pre-fix single-item row without rewriting its payload.
    with database.connect() as connection:
        connection.execute("UPDATE order_records SET order_no='S-0001' WHERE order_type='store'")
    before = raw_orders(scenario[0])
    reordered_columns = [{key: payload[key] for key in reversed(payload)} for payload in source]
    result = import_items(scenario, reordered_columns)
    assert result['files'][0]['imports'][0]['inserted_orders'] == 0
    assert raw_orders(scenario[0]) == before
    refund = [{**source[0], '订单状态':'部分退款','实际退款金额':2,
               '退款完成时间':RECENT+' 21:00:00','退款渠道':'验收收款','退款流水号':'STORE-R-01'}]
    import_items(scenario, refund)
    assert raw_orders(scenario[0]) == before
    events = FinancialFactService().view(scenario[0], RECENT)['refunds']
    assert len(events) == 1 and Decimal(events[0]['amount']) == 2
    store_id = next(r['id'] for r in before if 'S-0001' in r['payload_json'])
    assert events[0]['original_order_record_id'] == store_id


def test_store_item_identity_is_station_scoped(scenario):
    import_items(scenario, items())
    other = '同号其他站'
    provision_station(other)
    p = preview((other,scenario[1],scenario[2]), [('另一站.xlsx',excel(items()))])
    commit((other,scenario[1],scenario[2]),p)
    assert len(raw_orders(other)) == 4
    assert len(raw_orders(scenario[0])) == 4


@pytest.mark.parametrize('kind',['fuel','recharge'])
def test_fuel_and_recharge_order_number_conflicts_still_reject_whole_file(scenario,kind):
    if kind == 'fuel':
        payload = excel(items(),fuel=[row(RECENT),row(RECENT,实付金额=9)])
    else:
        recharge = [{'订单号':'R-1','支付时间':RECENT+' 11:00:00','支付方式':'验收收款','应付金额':5,'实付金额':v} for v in (5,4)]
        payload = excel(items(),recharge=recharge)
    p = preview(scenario,[('冲突.xlsx',payload)])
    with pytest.raises(SmartImportWorkflowError) as error:
        commit(scenario,p)
    assert error.value.detail['files'][0]['conflicts'][0]['source'] == 'same_file'
    assert raw_orders(scenario[0]) == []


def test_identical_sku_rows_without_source_line_id_are_not_silently_dropped(scenario):
    same = item('001','同商品')
    p = preview(scenario,[('无法区分明细.xlsx',excel([same,same]))])
    with pytest.raises(SmartImportWorkflowError) as error:
        commit(scenario,p)
    conflict = error.value.detail['files'][0]['conflicts'][0]
    assert conflict['source'] == 'same_file'
    assert conflict['differences'][0]['field'] == '商品行身份'
    assert raw_orders(scenario[0]) == []


def test_identical_explicit_source_line_is_idempotent(scenario):
    same = item('001','同商品',商品行号='0001')
    import_items(scenario,[same,same])
    assert saved(scenario).store.to_dict('records') == [same]
