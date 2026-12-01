import test from 'node:test';
import assert from 'node:assert/strict';
import { applyFinancialSaveResult, buildReportSaveOperations } from '../frontend/report-save-operations.js';

const draft = values => ({ keys: [], payload: {}, baseline: null, form: {}, ...values });
const cells = values => values.map(value => ({ value }));

test('sales saves generated quick rows with the loaded supplement revision, keeping zero volumes', () => {
  const source = draft({
    keys: ['price.0.today_volume'],
    payload: {
      sales: { price_block: { rows: [cells(['92#', '7.79', 0, null, 4.5, null, 0])] } },
      supplement_revisions: { price_detail: 6 },
    },
  });
  assert.deepEqual(buildReportSaveOperations('sales', source), [{
    kind: 'supplement', category: 'price_detail', body: {
      data: { rows: [{ oil: '92#', unit_price: 7.79, today_volume: 0, previous_volume: 4.5, traffic_count: 0 }] },
      expected_revision: 6, reason: '报表原格保存', recorded_by: '报表预览',
    },
  }]);
  source.payload.sales.price_block.rows[0][1].value = 'x';
  assert.throws(() => buildReportSaveOperations('sales', source), /未完成/);
});

test('payment batches changed review, non-oil splits and explicit confirmation under their own revisions', () => {
  const scopes = draft({
    keys: ['split.会员充值.充值退款', 'split.非油品销售.现金'],
    editableValues: () => ({ 'split.会员充值.充值退款': 0, 'split.非油品销售.现金': 15.5 }),
    nonOilChannels: [{ key: '现金', splitKey: 'split.非油品销售.现金' }],
    payload: { supplements: { payment_review: { revision: 2 } }, supplement_revisions: { payment_review: 1 } },
  });
  const [review, nonOil] = buildReportSaveOperations('payment', scopes, {
    supplements: [{ category: 'payment_review', data: { confirmed_without_changes: true } }],
  });
  assert.equal(review.body.data.recharge_refund, 0);
  assert.equal(review.body.data.confirmed_without_changes, true);
  assert.equal(review.body.expected_revision, 2);
  assert.equal(nonOil.body.expected_revision, 0);
  assert.deepEqual(nonOil.body.data, { amounts: { 现金: 15.5 }, cash_amount: 15.5, manual_confirmed: true, payment_method: '分项' });
});

test('handover patches return volumes, signature and cash without resurrecting saved field values', () => {
  const saved = { handover_person: '旧姓名', rows: [], cash_actual: 4, note: '保留' };
  const source = draft({
    keys: ['shift_cash', 'signature.cashier', 'tank.0.closing_liters'],
    payload: { supplements: { return_oil: { revision: 5, data: saved } } },
    form: { person: '新姓名', returnOil: [{ oil: '92#', liters: '1.25' }] },
    baseline: { person: '旧姓名', returnOil: [] }, editableValues: () => ({ shift_cash: 0 }),
    signatures: { cashier: '' }, validatedTankRows: () => [{ tank_no: 1, oil: '92#', closing_liters: 0 }],
    shiftRevision: 7, shiftReason: () => '核对后修改',
  });
  const [returns, signature, shift] = buildReportSaveOperations('handover', source, {
    supplements: [{ category: 'return_oil', data: { note: '已核对' } }],
  });
  assert.deepEqual(returns.body.data, { handover_person: '新姓名', rows: [{ oil: '92#', liters: 1.25 }], cash_actual: 0, note: '已核对' });
  assert.equal(returns.body.expected_revision, 5);
  assert.equal(saved.handover_person, '旧姓名');
  assert.deepEqual(signature.body.data, { cashier: '' });
  assert.deepEqual(shift.body, { expected_revision: 7, reason: '核对后修改', payload: {
    tank_rows: [{ tank_no: 1, oil: '92#', closing_liters: 0 }], fixed_tank_report: true,
  } });
});

test('gun-only editing never loads or submits unchanged tanks', () => {
  const source = draft({ keys: ['gun.2.start_meter'], payload: { handover: { gun_block: {
    rows: [cells(['92#', 2, null, null, null]), cells(['95#', 3, null, '1,000', 1001]), cells(['0#', 4])],
  } } }, shiftRevision: 2, shiftReason: () => '修订油枪' });
  const [shift] = buildReportSaveOperations('handover', source);
  assert.deepEqual(shift.body.payload, { gun_rows: [
    { gun_no: 2, oil: '92#', start_meter: null, end_meter: null },
    { gun_no: 3, oil: '95#', start_meter: 1000, end_meter: 1001 },
  ] });
});

test('financial edits use the token for the active report and preserve explicit blanks and absent fields', () => {
  const editor = {
    dirty: true, revision: 4, reportTokens: { sales: 's', payment: 'p', handover: 'h' },
    document: { source: '  ', payment_recharge_refund: '', sales_price_rows: [] }, reason: ' 已核对 ',
  };
  for (const report of Object.keys(editor.reportTokens)) {
    const [op] = buildReportSaveOperations(report, draft({ editor }));
    assert.deepEqual(op.body, {
      data: { source: '报表手工补录', payment_recharge_refund: '', sales_price_rows: [] },
      expected_revision: 4, expected_report_token: editor.reportTokens[report], reason: '已核对',
    });
  }
  delete editor.document.payment_recharge_refund;
  delete editor.reportTokens;
  const [older] = buildReportSaveOperations('payment', draft({ editor }));
  assert.ok(!('payment_recharge_refund' in older.body.data));
  assert.equal(older.body.expected_report_token, undefined);
});

test('misplaced edits and explicit cross-report supplements are rejected before a batch is sent', () => {
  assert.throws(() => buildReportSaveOperations('sales', draft({ keys: ['tank.0.closing_liters'] })), /其他报表/);
  assert.throws(() => buildReportSaveOperations('payment', draft({ baseline: { price: [] }, form: { price: [{}] } })), /其他报表/);
  assert.throws(() => buildReportSaveOperations('sales', draft({}), { supplements: [{ category: 'return_oil', data: {} }] }), /不属于当前报表/);
  assert.deepEqual(buildReportSaveOperations('handover', draft({})), []);
});

test('a save receipt advances only drafts based on the replaced version', () => {
  const editor = { document: {payment_note:'核对'}, reason:'调整' };
  const drafts = new Map([
    ['sales', {context:{reportToken:'sales-1', financialRevision:1}}],
    ['handover', {context:{reportToken:'older', financialRevision:0}}],
  ]);
  applyFinancialSaveResult(editor, drafts, {revision:2, report_tokens:{sales:'sales-2', handover:'handover-2'}},
    {sales:'sales-1', handover:'handover-1'});
  assert.deepEqual(drafts.get('sales').context, {reportToken:'sales-2', financialRevision:2});
  assert.deepEqual(drafts.get('handover').context, {reportToken:'older', financialRevision:0});
  assert.equal(editor.baseline, JSON.stringify(editor.document));
  assert.equal(editor.reason, '');
});
