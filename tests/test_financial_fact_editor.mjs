import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('../frontend/financial-fact-editor.js', import.meta.url), 'utf8')
  .replace(/^import .*;\n/gm, '').replace('export const FinancialFactEditor', 'const FinancialFactEditor');
const response = (revision = 3, pending = []) => ({
  revision, data: { source: '已保存凭证', confirmed: false, pumps: [], price_tiers: [], settlements: [], discount_amount: '', discount_source: '', discount_items: [] },
  pending_refunds: pending, channels: [], mutation_permissions: { can_modify: true }, settlement: { marker: revision },
});
const row = (key, revision = 2) => ({ evidence_key: key, revision, order_no: key, missing_items: ['实际退款时间'] });
const draft = amount => ({ business_date: '2026-10-08', refunded_at: '2026-10-08T10:00', amount, channel_id: 'cash', reason: '核对实际退款凭证' });

function harness(request = async () => response()) {
  const calls = [], decisions = [], events = [];
  const component = vm.runInNewContext(`${source}\nFinancialFactEditor`, {
    api: { request: async (url, options) => { calls.push([url, options]); return request(url, options); } },
    PetrolAppBridge: { askUnsaved: async () => decisions.shift() || 'cancel' },
  });
  const state = Object.assign(component.data(), { businessDate: '2026-10-08', stationName: '甲站', staged: false, $emit: (...args) => events.push(args) });
  for (const [name, method] of Object.entries(component.methods)) state[name] = method.bind(state);
  for (const [name, getter] of Object.entries(component.computed)) Object.defineProperty(state, name, { get: getter.bind(state) });
  return { state, calls, decisions, events };
}

test('saved confirmation stays distinct from the unsaved confirmation checkbox', async () => {
  const { state } = harness();
  await state.load();
  assert.equal(state.savedConfirmed, false);
  state.document.confirmed = true;
  assert.equal(state.savedConfirmed, false);
  assert.equal(state.financeDirty, true);
});

test('refresh updates calculation but preserves all dirty facts and refund CAS versions', async () => {
  let latest = response(3, [row('A'), row('B'), row('C')]);
  const { state, calls } = harness(async () => latest);
  await state.load();
  state.document.source = '未保存来源'; state.document.confirmed = true; state.reason = '本次修订';
  state.refundDrafts.A = draft('12.50'); state.refundDrafts.B = draft('7');
  const baseline = state.baseline;
  latest = response(8, [row('A', 5), row('C', 6), row('D', 1)]);
  await state.refresh();
  assert.equal(state.document.source, '未保存来源');
  assert.equal(state.document.confirmed, true);
  assert.equal(state.reason, '本次修订');
  assert.equal(state.revision, 3);
  assert.equal(state.baseline, baseline);
  assert.equal(state.settlement.marker, 8);
  assert.equal(state.pendingRefunds.find(item => item.evidence_key === 'A').revision, 2);
  assert.equal(state.pendingRefunds.find(item => item.evidence_key === 'B').revision, 2, 'a concurrent resolution must not delete a local draft');
  assert.equal(state.pendingRefunds.find(item => item.evidence_key === 'C').revision, 6);
  assert.equal(state.refundDrafts.A.amount, '12.50'); assert.equal(state.refundDrafts.B.amount, '7');
  assert.equal(state.refundDrafts.C.amount, ''); assert.equal(state.refundDrafts.D.amount, '');
  assert.match(state.notice, /原修订号已保留/);
  assert.equal(calls.length, 2);
});

test('refresh advances a clean financial revision without rebasing dirty refunds', async () => {
  let latest = response(3, [row('A')]);
  const { state } = harness(async () => latest);
  await state.load(); state.refundDrafts.A = draft('9');
  latest = response(4, [row('A', 7)]); latest.data.confirmed = true;
  await state.refresh();
  assert.equal(state.revision, 4); assert.equal(state.savedConfirmed, true);
  assert.equal(state.pendingRefunds[0].revision, 2); assert.equal(state.refundDrafts.A.amount, '9');
});

test('a saved refund followed by a failed GET remains successful and can refresh explicitly', async () => {
  let getCount = 0;
  const { state, calls, events } = harness(async (_url, options) => {
    if (options.method === 'PUT') return { saved: true };
    if (++getCount === 2) throw new Error('读取失败');
    return response(getCount + 2, getCount === 1 ? [row('A'), row('B')] : [row('B', 3)]);
  });
  await state.load(); state.refundDrafts.A = draft('12.50'); state.refundDrafts.B = draft('7');
  assert.equal(await state.saveRefund(state.pendingRefunds[0]), true);
  assert.equal(state.error, ''); assert.match(state.notice, /已关联实际退款事件.*刷新复算与来源/);
  assert.equal(state.refundDrafts.A, undefined); assert.equal(state.refundDrafts.B.amount, '7');
  assert.equal(events.length, 1);
  await state.refresh();
  assert.equal(state.settlement.marker, 5);
  assert.equal(state.refundDrafts.B.amount, '7'); assert.equal(state.pendingRefunds[0].revision, 2);
  const saved = JSON.parse(calls[1][1].body);
  assert.equal(saved.expected_revision, 2); assert.equal(saved.data.refunded_at, '2026-10-08 10:00:00');
});

test('stale finance and refund saves keep original revisions and all drafts after refresh', async () => {
  let latest = response(3, [row('A')]);
  const { state, calls } = harness(async (_url, options) => {
    if (options.method === 'PUT') throw new Error('记录已被其他会话修改');
    return latest;
  });
  await state.load(); state.document.source = '修订草稿'; state.reason = '修订原因'; state.refundDrafts.A = draft('1');
  latest = response(5, [row('A', 9)]); await state.refresh();
  assert.equal(await state.save(), false); assert.equal(await state.saveRefund(state.pendingRefunds[0]), false);
  assert.equal(JSON.parse(calls[2][1].body).expected_revision, 3);
  assert.equal(JSON.parse(calls[3][1].body).expected_revision, 2);
  assert.equal(state.document.source, '修订草稿'); assert.equal(state.refundDrafts.A.amount, '1');
  assert.equal(state.reason, '修订原因'); assert.equal(state.revision, 3);
  assert.match(state.error, /其他会话修改/);
});

test('guarded reread cancellation and failed save preserve every draft', async () => {
  const { state, decisions, calls } = harness(async (_url, options) => {
    if (options.method === 'PUT') throw new Error('修订冲突');
    return response(3, [row('A'), row('B')]);
  });
  await state.load(); state.document.source = '草稿来源'; state.reason = '新原因';
  state.refundDrafts.A = draft('1'); state.refundDrafts.B = draft('2');
  decisions.push('cancel'); await state.reloadDrafts();
  assert.equal(calls.length, 1);
  decisions.push('save'); await state.reloadDrafts();
  assert.equal(calls.length, 2);
  assert.equal(state.document.source, '草稿来源'); assert.equal(state.reason, '新原因');
  assert.equal(state.refundDrafts.A.amount, '1'); assert.equal(state.refundDrafts.B.amount, '2');
  assert.equal(state.revision, 3);
});

test('only explicit discard replaces dirty financial facts and refund drafts with current server versions', async () => {
  let latest = response(3, [row('A')]);
  const { state, decisions } = harness(async () => latest);
  await state.load(); state.document.source = '草稿'; state.reason = '原因'; state.refundDrafts.A = draft('1');
  latest = response(7, [row('A', 8)]); latest.data.confirmed = true;
  decisions.push('discard'); await state.reloadDrafts();
  assert.equal(state.document.source, '已保存凭证'); assert.equal(state.reason, '');
  assert.equal(state.revision, 7); assert.equal(state.savedConfirmed, true);
  assert.equal(state.refundDrafts.A.amount, ''); assert.equal(state.pendingRefunds[0].revision, 8);
  assert.equal(state.dirty, false);
});

test('responses from a previous date or station cannot replace the current editor state', async () => {
  let release;
  const { state } = harness(async () => new Promise(resolve => { release = resolve; }));
  const loading = state.load();
  state.businessDate = '2026-10-09'; state.stationName = '乙站'; state.reset();
  release(response(20, [row('A')])); await loading;
  assert.equal(state.revision, 0); assert.equal(state.document.source, ''); assert.equal(state.pendingRefunds.length, 0);
  assert.equal(state.baseline, ''); assert.equal(state.busy, false);
});

test('old documents and initial historical staging leave unprovided bonus totals blank', async () => {
  const { state, calls, events } = harness();
  await state.load();
  assert.equal(state.document.recharge_bonus_total, '');
  assert.equal(state.document.recharge_bonus_source, '');
  assert.equal(state.saveDocument().recharge_bonus_total, '');
  state.staged = true; await state.load();
  assert.equal(calls.length, 1, 'historical staged facts remain local');
  assert.equal(events.at(-1)[1].data.recharge_bonus_total, '');
});

test('staged historical bonus total retains original precision and provenance without allocating channels', async () => {
  const { state, calls, events } = harness(); state.staged = true;
  await state.load();
  state.document.recharge_bonus_total = '12.005123456789'; state.document.recharge_bonus_source = '原始充值表赠金合计';
  state.document.settlements = [{channel_id:'cash',recharge_principal:'100',recharge_bonus:''}];
  state.emitStaged();
  const data = events.at(-1)[1].data;
  assert.equal(data.recharge_bonus_total, '12.005123456789');
  assert.equal(data.recharge_bonus_source, '原始充值表赠金合计');
  assert.equal(data.settlements[0].recharge_principal, '100');
  assert.equal(data.settlements[0].recharge_bonus, '');
  assert.equal(calls.length, 0);
});

test('bonus save validation failure preserves aggregate and source for correction', async () => {
  const { state, calls } = harness(async (_url, options) => {
    if (options.method === 'PUT') throw new Error('赠金合计必须提供来源');
    return response();
  });
  await state.load(); state.document.recharge_bonus_total = '20.50'; state.reason = '核对赠金资料';
  assert.equal(await state.save(), false);
  assert.equal(state.document.recharge_bonus_total, '20.50'); assert.equal(state.document.recharge_bonus_source, '');
  assert.equal(state.revision, 3); assert.equal(state.reason, '核对赠金资料');
  assert.match(state.error, /必须提供来源/);
  const data = JSON.parse(calls[1][1].body).data;
  assert.equal(data.recharge_bonus_total, '20.50'); assert.equal(data.recharge_bonus_source, '');
});

test('an explicit zero bonus remains zero through save and later reload', async () => {
  let saved;
  const { state } = harness(async (_url, options) => {
    if (options.method === 'PUT') {saved = JSON.parse(options.body).data; return {...response(4), data:saved};}
    return saved ? {...response(4),data:saved} : response();
  });
  await state.load(); state.document.recharge_bonus_total = '0'; state.document.recharge_bonus_source = '明确无赠金的充值表'; state.reason = '核对零值';
  assert.equal(await state.save(), true);
  assert.equal(saved.recharge_bonus_total, '0'); assert.equal(state.document.recharge_bonus_total, '0');
  assert.equal(state.financeDirty, false);
  await state.load(); assert.equal(state.document.recharge_bonus_total, '0');
  assert.equal(state.document.recharge_bonus_source, '明确无赠金的充值表');
});
