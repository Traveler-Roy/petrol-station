import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

const source = readFileSync(new URL('../frontend/report-preview.js', import.meta.url), 'utf8');
function harness(data) {
  const listeners = new Map();
  const requests = [];
  const context = {
    console, Intl, Map, Set, WeakMap, AbortController, KeyboardEvent: class {},
    computed: (f) => ({ get value() { return f(); } }), ref: (value) => ({ value }), watch() {},
    nextTick: async (fn) => fn?.(), requestAnimationFrame() {},
    document: { getElementById: () => null },
    window: { confirm: () => true, addEventListener: (name, f) => listeners.set(name, f), PetrolAppBridge: { getBusinessDate: () => '2026-06-25', getStationName: () => 'test', registerDraftGuard() {} } },
    fetch: async (url, options) => { if (options) requests.push({ url, body: JSON.parse(options.body) }); return { ok: true, json: async () => structuredClone(data) }; },
  };
  let code = source.replace(/^import .*;\n/gm, '').replace('todayMode, actionsOpen, activeBlock,', 'findCell, editableValues, recomputeDerived, updateChange, baselineValues, gridInstances, commitActiveEditor, persistChanges, guardNavigation, todayMode, actionsOpen, activeBlock,');
  code += '\nglobalThis.api = PreviewWorkbench.setup({ todayMode: false });';
  vm.runInNewContext(code, context);
  return { api: context.api, requests, context };
}
const cell = (key, value, format = 'volume') => ({ key, value, editable: !!key, format, pending: false });
function fixture() {
  return { payment: { split_block: { title: 'split', headers: ['项目', '现金', '富友收款'], rows: [[cell(null, '油品销售'), cell('split.油品销售.现金', 12), cell('split.油品销售.富友收款', 34)]] } }, handover: { classified_block: { title: 'classified', headers: Array(15).fill('值'), rows: [0, 1, 2].map((i) => [cell(`classified.${i}.oil`, '92#', 'text'), ...Array.from({ length: 14 }, (_, c) => cell(`classified.${i}.${c}`, 10 * (i + 1) + c))]), total_row: Array.from({ length: 15 }, () => cell(null, 0)) } } };
}
test('save extracts payment values while another report is active', async () => {
  const { api, requests } = harness(fixture()); await api.loadPreview('2026-06-25');
  api.findCell('split.油品销售.现金').cell.value = 99;
  api.changes.value = [{ key: 'split.油品销售.现金' }];
  await api.switchReport('handover'); await api.persistChanges();
  assert.equal(requests[0].body.data.fuel_cash, 99);
  assert.equal(requests[0].body.data.fuel_fuyou, 34);
});
test('middle deletion keeps descriptor identity and undo recomputes derived amounts', async () => {
  const { api } = harness(fixture()); await api.loadPreview('2026-06-25');
  await api.switchReport('handover'); await api.switchSection('classified');
  const rows = api.activeBlock.value.rows; const last = rows[2]; const key = last[5].key;
  api.classifiedSelectedRow.value = 1; await api.removeClassifiedRow();
  assert.equal(rows[1], last); assert.equal(rows[1][5].key, key); assert.equal(rows[1][5].value, 34);
  last[5].value = 100; api.updateChange(last[5], 'cash', 100); api.recomputeDerived();
  await api.undoChange(key); assert.equal(last[5].value, 34); assert.equal(last[10].value, 1020);
  await api.undoAll(); assert.equal(api.activeBlock.value.rows.length, 3);
});
test('insertion preserves old keys and active editor commits before switching report', async () => {
  const { api } = harness(fixture()); await api.loadPreview('2026-06-25');
  await api.switchReport('handover'); await api.switchSection('classified');
  const old = api.activeBlock.value.rows.map((row) => row[0].key);
  await api.addClassifiedRow();
  assert.deepEqual(Array.from(api.activeBlock.value.rows.slice(0, 3), (row) => row[0].key), Array.from(old));
  assert.match(api.activeBlock.value.rows[3][0].key, /classified\.new-/);
  let committed = false;
  const edit = { currentCell: { getComponent: () => ({ getElement: () => ({ querySelector: () => ({ dispatchEvent: () => { committed = true; edit.currentCell = null; } }) }) }) } };
  api.gridInstances.set('fake', { modules: { edit }, destroy() {} });
  await api.switchReport('payment'); assert.equal(committed, true); assert.equal(api.activeReport.value, 'payment');
});
test('auxiliary cash draft is guarded and persisted without grid changes', async () => {
  const { api, context, requests } = harness(fixture()); await api.loadPreview('2026-06-25');
  api.shiftCashInput.value = '123.45';
  context.window.PetrolAppBridge.askUnsaved = async () => 'cancel';
  assert.equal(await api.guardNavigation(), false);
  context.window.PetrolAppBridge.askUnsaved = async () => 'save';
  assert.equal(await api.guardNavigation(), true); assert.equal(requests[0].body.data.cash_actual, 123.45);
});
test('classified generic save is draft and unbalanced confirmation requires reason', async () => {
  const { api, requests } = harness(fixture()); await api.loadPreview('2026-06-25');
  await api.switchReport('handover');
  api.changes.value = [{ key: 'classified.0.cash' }];
  await api.persistChanges();
  assert.equal(requests[0].body.data.confirmed, false);
  assert.equal(requests[0].body.data.status, 'draft');
  await api.saveClassifiedCaliber();
  assert.match(api.error.value, /不平衡/);
  assert.equal(requests.length, 1);
  api.classifiedImbalanceNote.value = '人工复核差异';
  api.classifiedNote.value = '回罐交接说明';
  api.classifiedRevisionReason.value = '按手工记录修正';
  await api.saveClassifiedCaliber();
  const confirmed = requests.find((item) => item.body.data.confirmed === true);
  assert.equal(confirmed.body.data.imbalance_note, '人工复核差异');
  assert.equal(confirmed.body.data.note, '回罐交接说明');
  assert.equal(confirmed.body.data.revision_reason, '按手工记录修正');
});
test('zero non-oil sales needs explicit manual confirmation', async () => {
  const { api, requests } = harness(fixture()); await api.loadPreview('2026-06-25');
  await api.confirmNoNonOil();
  assert.equal(requests[0].body.data.manual_confirmed, true);
  assert.equal(requests[0].body.data.cash_amount, 0);
});
test('header uses authoritative freshness, not arbitrary success notices, and exposes report warnings', async () => {
  const data = fixture(); data.latest_report = { generated: true };
  data.sales = { meta: { price_detail_stale: true, warnings: ['人工快报需复核'] }, warnings: ['人工快报需复核'], notes: ['回罐备注'] };
  const { api } = harness(data); await api.loadPreview('2026-06-25');
  api.successNotice.value = '其他操作成功';
  assert.equal(api.reportStateLabel.value, '已生成最新报表');
  await api.switchReport('sales');
  assert.deepEqual(Array.from(api.reportWarnings.value), ['人工快报需复核']);
  assert.deepEqual(Array.from(api.reportNotes.value), ['回罐备注']);
  data.latest_report.generated = false; await api.loadPreview('2026-06-25');
  assert.equal(api.reportStateLabel.value, '已保存，需重新生成');
});
test('Tabulator false sentinel and direct CellComponent normalize safely', async () => {
  const { api } = harness(fixture()); await api.loadPreview('2026-06-25');
  const edit = { currentCell: false };
  api.gridInstances.set('fake', { modules: { edit }, destroy() {} });
  assert.equal(await api.commitActiveEditor(), true);
  let committed = false;
  edit.currentCell = { getElement: () => ({ querySelector: () => ({ dispatchEvent: () => { committed = true; edit.currentCell = false; } }) }) };
  assert.equal(await api.commitActiveEditor(), true);
  assert.equal(committed, true);
  await api.switchReport('handover'); assert.equal(api.activeReport.value, 'handover');
});
test('grouped price fields edit inside their merged overlay instead of a Tabulator row cell', () => {
  assert.match(source, /const openGroupedEditor = async/);
  assert.match(source, /output\.classList\.add\("preview-group-span-editing"\)/);
  assert.match(source, /input\.className = "preview-group-input"/);
  assert.match(source, /return Boolean\(descriptor\.editable && !record\.__groups\?\.\[`c\$\{col\}`\]\)/);
  assert.match(source, /host\.classList\.add\("preview-group-host-editing"\)/);
  assert.match(source, /descriptor\.value === parsed && Boolean\(descriptor\.pending\) === isEmpty/);
  assert.match(source, /groupedEditor\?\.cancel\(\);/);
  assert.match(source, /Boolean\(groupedEditor\) \|\|/);
});
test('late bridge registration on preview activation is idempotent', async () => {
  const { api, context } = harness(fixture());
  let registrations = 0; let guard;
  context.window.PetrolAppBridge = { getBusinessDate: () => '2026-06-25', getStationName: () => 'test', registerDraftGuard: (handler) => { registrations += 1; guard = handler; }, askUnsaved: async () => 'cancel' };
  await api.loadPreview('2026-06-25'); await api.loadPreview('2026-06-25');
  assert.equal(registrations, 1);
  api.changes.value = [{ key: 'split.油品销售.现金' }];
  assert.equal(await guard(), false);
  assert.equal(api.changes.value.length, 1);
});
test('active invalid editor blocks persistence and navigation', async () => {
  const { api, requests } = harness(fixture()); await api.loadPreview('2026-06-25');
  api.gridInstances.set('fake', { modules: { edit: { currentCell: { getComponent: () => ({ getElement: () => ({ querySelector: () => null }) }) } } } });
  assert.equal(await api.commitActiveEditor(), false);
  assert.equal(await api.guardNavigation(), false);
  await assert.rejects(api.persistChanges()); assert.equal(requests.length, 0);
});
test('unsaved navigation supports cancel, save and discard', async () => {
  const { api, context, requests } = harness(fixture()); await api.loadPreview('2026-06-25');
  api.findCell('split.油品销售.现金').cell.value = 99; api.changes.value = [{ key: 'split.油品销售.现金' }];
  context.window.PetrolAppBridge.askUnsaved = async () => 'cancel';
  assert.equal(await api.guardNavigation(), false); assert.equal(api.changes.value.length, 1);
  context.window.PetrolAppBridge.askUnsaved = async () => 'save';
  assert.equal(await api.guardNavigation(), true); assert.equal(requests[0].body.data.fuel_cash, 99);
  api.changes.value = [{ key: 'split.油品销售.现金' }];
  context.window.PetrolAppBridge.askUnsaved = async () => 'discard';
  assert.equal(await api.guardNavigation(), true); assert.equal(api.changes.value.length, 0);
});
