import { dateReadOnly, effectivePermissions } from '../frontend/history-protection.js';
import assert from 'node:assert/strict';
import { readFileSync } from './frontend-fixture-source.mjs';
import vm from 'node:vm';
import test from 'node:test';

const source = readFileSync(new URL('../frontend/report-preview.js', import.meta.url), 'utf8');
const apiSource = readFileSync(new URL('../frontend/api.js', import.meta.url), 'utf8');
function harness(data, responder, bridgeOverrides = {}, todayMode = false) {
  const listeners = new Map();
  const requests = [];
  const calls = [];
  const revoked = [];
  const clicked = [];
  const baseFetch = async (url, options) => {
    calls.push({ url, options, headers: options && options.headers });
    if (options && options.body) requests.push({ url, body: JSON.parse(options.body) });
    if (responder) {
      const outcome = await responder(url, options);
      if (outcome) return outcome;
    }
    return {
      ok: true, status: 200, statusText: 'OK',
      json: async () => structuredClone(data),
      text: async () => JSON.stringify(data),
      blob: async () => ({}),
      headers: new Headers({ 'content-type': 'application/json' }),
    };
  };
  const bridge = {
    getBusinessDate: () => '2026-06-25',
    getStationName: () => 'test',
    registerDraftGuard() {},
    ...bridgeOverrides,
  };
  const window = {
    confirm: () => true,
    addEventListener: (name, f) => listeners.set(name, f),
    PetrolAppBridge: bridge,
    Headers, AbortController,
    setTimeout: (fn, ms) => setTimeout(fn, ms),
    clearTimeout: (handle) => clearTimeout(handle),
    setInterval() { return 1; }, clearInterval() {},
    fetch: baseFetch,
    URL: {
      createObjectURL: () => 'blob:fake/1',
      revokeObjectURL: (url) => revoked.push(url),
    },
    document: {
      getElementById: () => null,
      createElement: () => {
        const link = { click() { clicked.push(link); }, remove() {} };
        return link;
      },
      body: { append() {} },
    },
  };
  const context = vm.createContext({ dateReadOnly, effectivePermissions,
    FinancialFactEditor: {}, ReportSheet: {},
    console, Intl, Map, Set, WeakMap, AbortController, Headers, KeyboardEvent: class {},
    computed: (f) => ({ get value() { return f(); } }), ref: (value) => ({ value }), watch() {}, onBeforeUnmount() {},
    nextTick: async (fn) => fn?.(), requestAnimationFrame() {},
    document: { getElementById: () => null },
    window,
    fetch: baseFetch,
  });
  vm.runInContext(apiSource, context);
  let code = source.replace(/^import .*;\n/gm, '').replace('todayMode, activeBlock,', 'findCell, editableValues, recomputeDerived, updateChange, baselineValues, gridInstances, rowId, insertClassifiedRowAfter, removeClassifiedRowAt, removeClassifiedRow, commitActiveEditor, persistChanges, guardNavigation, nonOilAmounts, nonOilRequirement, nonOilTotal, openNonOilEditor, saveNonOilFromSummary, showNonOilSummaryEditor, todayMode, activeBlock,');
  code += `\nglobalThis.api = PreviewWorkbench.setup({ todayMode: ${todayMode ? 'true' : 'false'} });`;
  vm.runInContext(code, context);
  return { api: window.api ?? context.api, requests, calls, revoked, clicked, context, window };
}
const cell = (key, value, format = 'volume') => ({ key, value, editable: !!key, format, pending: false });
function classifiedFixtureRow(i) {
  return [
    cell(`classified.${i}.oil`, '92#', 'text'),
    cell(`classified.${i}.unit_price`, 7 + i, 'price'),
    cell(`classified.${i}.walk_volume`, 100 * (i + 1)),
    cell(`classified.${i}.returned`, 20),
    cell(null, 100 * (i + 1) - 20), // 净销量=总走字数-回罐（只读派生）
    cell(`classified.${i}.cash`, 60 + i),
    cell(`classified.${i}.ic_card`, 20),
    cell(`classified.${i}.bank_card`, 10),
    cell(`classified.${i}.third_party`, 5),
    cell(`classified.${i}.other`, 5),
    ...Array.from({ length: 5 }, () => cell(null, 0)), // 金额列只读派生
  ];
}
function fixture() {
  const summaryRow = (label, receivable, paid) => [
    cell(null, label, 'text'), cell(null, 0), cell(null, 0), cell(null, 0), cell(null, receivable),
    cell(null, paid), cell(null, receivable - paid), cell(null, 0), cell(null, 0), cell(null, 0), cell(null, '完整', 'text'),
  ];
  return {
    payment: {
      summary_cards: [{ value: 46 }, { value: 46 }, { value: 0 }],
      meta: {},
      summary_block: {
        title: 'summary', headers: ['类别', '订单销量', '泵码', '差异', '应收', '实收', '差额', '回罐', '现金销售', '交班现金', '状态'],
        rows: [summaryRow('油品销售', 46, 46), summaryRow('非油品销售', 0, 0)],
        total_row: summaryRow('合计', 46, 46),
      },
      split_block: {
        title: 'split', headers: ['项目', '现金', '富友收款', '易宝收款', '本站会员卡消费', '电汇'],
        rows: [
          [cell(null, '油品销售', 'text'), cell('split.油品销售.现金', 12), cell('split.油品销售.富友收款', 34), cell(null, 0), cell(null, 0), cell(null, 0)],
          [cell(null, '非油品销售', 'text'), cell('split.非油品销售.现金', 0), cell('split.非油品销售.富友收款', 0), cell('split.非油品销售.易宝收款', 0), cell('split.非油品销售.本站会员卡消费', 0), cell('split.非油品销售.电汇', 0)],
        ],
      },
    },
    supplements: {},
    report_readiness: { can_generate: true, generated_financial_rule_version: 'orders-v1' },
    supplement_requirements: [{ key: 'non_oil', status: 'missing' }],
    handover: { classified_block: { title: 'classified', headers: Array(15).fill('值'), rows: [0, 1, 2].map(classifiedFixtureRow), total_row: Array.from({ length: 15 }, () => cell(null, 0)) } },
  };
}
function installClassifiedGrid(api, options = {}) {
  const block = api.payload.value.handover.classified_block;
  const classSet = () => {
    const values = new Set();
    return {
      add: (value) => values.add(value),
      remove: (value) => values.delete(value),
      contains: (value) => values.has(value),
      toggle: (value, force) => { if (force) values.add(value); else values.delete(value); return Boolean(force); },
    };
  };
  const makeRow = (data) => {
    const element = {
      isConnected: true,
      classList: classSet(),
      removeAttribute() {},
      setAttribute() {},
      scrollIntoView(options) { element.lastScrollOptions = options; },
      querySelector() { return null; },
    };
    return {
      data, element,
      getData() { return this.data; },
      getElement() { return element; },
      update(patch) {
        if (options.rejectUpdate) {
          const caught = options.rejectUpdate;
          options.rejectUpdate = null;
          return Promise.reject(caught);
        }
        Object.assign(this.data, patch);
        return Promise.resolve();
      },
      scrollTo(position, ifVisible) {
        element.lastScrollTo = { position, ifVisible };
        return options.rejectScrollTo ? Promise.reject(options.rejectScrollTo) : Promise.resolve();
      },
    };
  };
  const table = {
    rows: [...block.rows.map((row, index) => makeRow({ id: api.rowId(row), __rowIndex: index, __total: false })),
      makeRow({ id: api.rowId(block.total_row), __rowIndex: block.rows.length, __total: true })],
    element: {
      contains(element) { return table.rows.some((row) => row.element === element && element.isConnected); },
      setAttribute() {},
      focus() {},
    },
    destroyed: false,
    getRows() { return this.rows; },
    addRow(data, before, reference) {
      const referenceIndex = reference ? this.rows.indexOf(reference) : -1;
      this.rows.splice(referenceIndex < 0 ? this.rows.length : referenceIndex + (before ? 0 : 1), 0, makeRow(data));
      return Promise.resolve();
    },
    deleteRow(id) {
      this.rows.filter((row) => row.getData().id === id).forEach((row) => { row.element.isConnected = false; });
      this.rows = this.rows.filter((row) => row.getData().id !== id);
      return Promise.resolve();
    },
    replaceData(data) {
      this.rows.forEach((row) => { row.element.isConnected = false; });
      this.rows = data.map(makeRow);
      return Promise.resolve();
    },
    destroy() { this.destroyed = true; },
    updateData(patches) {
      patches.forEach((patch) => {
        const row = this.rows.find((item) => item.getData().id === patch.id);
        if (row) Object.assign(row.data, patch);
      });
      return Promise.resolve();
    },
    update(id, patch) {
      const row = this.rows.find((item) => item.getData().id === id);
      if (row) Object.assign(row.data, patch);
      return Promise.resolve();
    },
  };
  api.gridInstances.set(block.title, table);
  return table;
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
  installClassifiedGrid(api);
  const rows = api.activeBlock.value.rows; const last = rows[2]; const key = last[5].key;
  api.classifiedSelectedRow.value = 1; await api.removeClassifiedRow();
  assert.equal(rows[1], last); assert.equal(rows[1][5].key, 'classified.1.cash'); assert.notEqual(rows[1][5].key, key); assert.equal(rows[1][5].value, 62);
  assert.equal(api.activeBlock.value.total_row[5].value, 122);
  last[5].value = 100; api.updateChange(last[5], 'cash', 100); api.recomputeDerived();
  assert.equal(last[10].value, 900);
  await api.undoChange(rows[1][5].key); assert.equal(last[5].value, 62); assert.equal(last[10].value, 558);
  await api.undoAll(); assert.equal(api.activeBlock.value.rows.length, 3);
});

test('classified row insertion uses Tabulator row APIs and reindexes moved descriptors and changes', async () => {
  const { api } = harness(fixture()); await api.loadPreview('2026-06-25');
  await api.switchReport('handover'); await api.switchSection('classified');
  const table = installClassifiedGrid(api);
  const block = api.activeBlock.value;
  const originalRow = block.rows[2];
  originalRow[5].value = 77;
  api.updateChange(originalRow[5], 'cash', 77);
  const originalId = api.rowId(originalRow);

  await api.insertClassifiedRowAfter(0);

  assert.equal(api.gridInstances.get(block.title), table);
  assert.equal(table.destroyed, false);
  assert.equal(block.rows[3], originalRow);
  assert.equal(api.rowId(block.rows[3]), originalId);
  assert.equal(block.rows[3][5].key, 'classified.3.cash');
  assert.equal(api.changes.value.find((change) => change.key === 'classified.3.cash')?.after, 77);
  assert.equal(api.baselineValues.get('classified.3.cash'), 62);
  assert.equal(block.rows[1][5].key, 'classified.1.cash');
  assert.equal(table.getRows()[1].getData().__added, true);
  assert.equal(table.getRows()[0].getData().__added, false);
  assert.equal(block.total_row[5].value, 198);
  api.updateChange(block.rows[1][5], 'cash', 12);
  assert.equal(table.getRows()[1].getData().__added, true);
  assert.deepEqual(table.getRows().map((row) => row.getData().__rowIndex), [0, 1, 2, 3, 4]);
  assert.equal(table.getRows()[4].getData().__total, true);
  assert.equal(table.getRows()[1].getElement().lastScrollTo.position, 'nearest');
  assert.equal(table.getRows()[1].getElement().lastScrollTo.ifVisible, false);
  assert.equal(api.classifiedSelectedRow.value, 1);
  assert.equal(api.changes.value.some((change) => change.key === 'classified.structure'), true);
});
test('report and today workbenches use distinct accessible row IDs', () => {
  const report = harness(fixture()).api;
  const today = harness(fixture(), undefined, {}, true).api;
  assert.match(report.rowId([]), /^report-preview-preview-row-/);
  assert.match(today.rowId([]), /^today-workbench-preview-row-/);
});
test('classified structural failures roll back and the live table is resynchronized', async () => {
  const addHarness = harness(fixture());
  await addHarness.api.loadPreview('2026-06-25');
  await addHarness.api.switchReport('handover');
  await addHarness.api.switchSection('classified');
  const addTable = installClassifiedGrid(addHarness.api);
  addTable.addRow = () => Promise.reject(new Error('addRow rejected'));
  await addHarness.api.addClassifiedRow();
  assert.equal(addHarness.api.activeBlock.value.rows.length, 3);
  assert.equal(addTable.getRows().length, 4);
  assert.match(addHarness.api.error.value, /addRow rejected/);

  const deleteHarness = harness(fixture());
  await deleteHarness.api.loadPreview('2026-06-25');
  await deleteHarness.api.switchReport('handover');
  await deleteHarness.api.switchSection('classified');
  const deleteTable = installClassifiedGrid(deleteHarness.api);
  deleteHarness.api.classifiedSelectedRow.value = 0;
  deleteTable.deleteRow = () => Promise.reject(new Error('deleteRow rejected'));
  await deleteHarness.api.removeClassifiedRow();
  assert.equal(deleteHarness.api.activeBlock.value.rows.length, 3);
  assert.equal(deleteTable.getRows().length, 4);
  assert.match(deleteHarness.api.error.value, /deleteRow rejected/);

  const metadataHarness = harness(fixture());
  await metadataHarness.api.loadPreview('2026-06-25');
  await metadataHarness.api.switchReport('handover');
  await metadataHarness.api.switchSection('classified');
  const metadataOptions = { rejectUpdate: new Error('metadata update rejected') };
  const metadataTable = installClassifiedGrid(metadataHarness.api, metadataOptions);
  const metadataReplaceData = metadataTable.replaceData.bind(metadataTable);
  let metadataResyncs = 0;
  metadataTable.replaceData = (rows) => { metadataResyncs += 1; return metadataReplaceData(rows); };
  const metadataBlock = metadataHarness.api.activeBlock.value;
  const originalKeys = Array.from(metadataBlock.rows, (row) => row[0].key);
  await metadataHarness.api.addClassifiedRow();
  assert.equal(metadataBlock.rows.length, 3);
  assert.equal(metadataTable.getRows().length, 4);
  assert.equal(metadataResyncs, 1);
  assert.deepEqual(Array.from(metadataBlock.rows, (row) => row[0].key), originalKeys);
  assert.equal(metadataHarness.api.changes.value.some((change) => change.key === 'classified.structure'), false);
  assert.match(metadataHarness.api.error.value, /metadata update rejected/);

  const deleteMetadataHarness = harness(fixture());
  await deleteMetadataHarness.api.loadPreview('2026-06-25');
  await deleteMetadataHarness.api.switchReport('handover');
  await deleteMetadataHarness.api.switchSection('classified');
  const deleteMetadataOptions = { rejectUpdate: new Error('delete metadata update rejected') };
  const deleteMetadataTable = installClassifiedGrid(deleteMetadataHarness.api, deleteMetadataOptions);
  const deleteMetadataBlock = deleteMetadataHarness.api.activeBlock.value;
  const deleteOriginalKeys = Array.from(deleteMetadataBlock.rows, (row) => row[0].key);
  deleteMetadataHarness.api.classifiedSelectedRow.value = 1;
  await deleteMetadataHarness.api.removeClassifiedRow();
  assert.equal(deleteMetadataBlock.rows.length, 3);
  assert.equal(deleteMetadataTable.getRows().length, 4);
  assert.deepEqual(Array.from(deleteMetadataBlock.rows, (row) => row[0].key), deleteOriginalKeys);
  assert.equal(deleteMetadataHarness.api.changes.value.some((change) => change.key === 'classified.structure'), false);
  assert.match(deleteMetadataHarness.api.error.value, /delete metadata update rejected/);

  const scrollHarness = harness(fixture());
  await scrollHarness.api.loadPreview('2026-06-25');
  await scrollHarness.api.switchReport('handover');
  await scrollHarness.api.switchSection('classified');
  const scrollOptions = { rejectScrollTo: new Error('scrollTo rejected') };
  const scrollTable = installClassifiedGrid(scrollHarness.api, scrollOptions);
  await scrollHarness.api.addClassifiedRow();
  assert.equal(scrollHarness.api.activeBlock.value.rows.length, 4);
  assert.equal(scrollTable.getRows().length, 5);
  assert.match(scrollHarness.api.error.value, /已新增，但无法定位到新行.*scrollTo rejected/);
  assert.doesNotMatch(scrollHarness.api.error.value, /行操作失败/);
  scrollOptions.rejectScrollTo = null;
  await scrollHarness.api.removeClassifiedRow();
  assert.equal(scrollHarness.api.activeBlock.value.rows.length, 3);
  assert.equal(scrollHarness.api.error.value, '');

  const otherErrorHarness = harness(fixture());
  await otherErrorHarness.api.loadPreview('2026-06-25');
  await otherErrorHarness.api.switchReport('handover');
  await otherErrorHarness.api.switchSection('classified');
  installClassifiedGrid(otherErrorHarness.api);
  otherErrorHarness.api.error.value = '保存业务错误';
  await otherErrorHarness.api.addClassifiedRow();
  assert.equal(otherErrorHarness.api.error.value, '保存业务错误');
});
test('missing or detached target rows are reported after a completed row operation', async () => {
  async function readyGrid() {
    const { api } = harness(fixture());
    await api.loadPreview('2026-06-25');
    await api.switchReport('handover');
    await api.switchSection('classified');
    return { api, table: installClassifiedGrid(api) };
  }

  const missingNewRow = await readyGrid();
  missingNewRow.table.addRow = () => Promise.resolve();
  await missingNewRow.api.addClassifiedRow();
  assert.equal(missingNewRow.api.activeBlock.value.rows.length, 4);
  assert.match(missingNewRow.api.error.value, /已新增，但无法定位到新行.*新行未出现在表格中/);
  assert.doesNotMatch(missingNewRow.api.error.value, /行操作失败/);

  const detachedNewRow = await readyGrid();
  const originalAdd = detachedNewRow.table.addRow.bind(detachedNewRow.table);
  detachedNewRow.table.addRow = async (...args) => {
    await originalAdd(...args);
    detachedNewRow.table.getRows().find((row) => row.getData().id === args[0].id).element.isConnected = false;
  };
  await detachedNewRow.api.addClassifiedRow();
  assert.equal(detachedNewRow.api.activeBlock.value.rows.length, 4);
  assert.match(detachedNewRow.api.error.value, /已新增，但无法定位到新行.*新行未出现在表格中/);

  const outsideNewRow = await readyGrid();
  const addOutsideRow = outsideNewRow.table.addRow.bind(outsideNewRow.table);
  outsideNewRow.table.addRow = async (...args) => {
    await addOutsideRow(...args);
    const addedElement = outsideNewRow.table.getRows().find((row) => row.getData().id === args[0].id).element;
    const originalContains = outsideNewRow.table.element.contains.bind(outsideNewRow.table.element);
    outsideNewRow.table.element.contains = (element) => element !== addedElement && originalContains(element);
  };
  await outsideNewRow.api.addClassifiedRow();
  assert.equal(outsideNewRow.api.activeBlock.value.rows.length, 4);
  assert.match(outsideNewRow.api.error.value, /已新增，但无法定位到新行.*新行未出现在表格中/);

  const missingAdjacentElement = await readyGrid();
  const block = missingAdjacentElement.api.activeBlock.value;
  const adjacentId = missingAdjacentElement.api.rowId(block.rows[2]);
  const originalDelete = missingAdjacentElement.table.deleteRow.bind(missingAdjacentElement.table);
  missingAdjacentElement.table.deleteRow = async (id) => {
    await originalDelete(id);
    missingAdjacentElement.table.getRows()
      .find((row) => row.getData().id === adjacentId).element.isConnected = false;
  };
  missingAdjacentElement.api.classifiedSelectedRow.value = 1;
  await missingAdjacentElement.api.removeClassifiedRow();
  assert.equal(block.rows.length, 2);
  assert.match(missingAdjacentElement.api.error.value, /已删除，但无法定位到相邻行.*相邻行未出现在表格中/);
  assert.doesNotMatch(missingAdjacentElement.api.error.value, /行操作失败/);

  const missingAdjacentRow = await readyGrid();
  const adjacentRowId = missingAdjacentRow.api.rowId(missingAdjacentRow.api.activeBlock.value.rows[2]);
  const deleteRow = missingAdjacentRow.table.deleteRow.bind(missingAdjacentRow.table);
  missingAdjacentRow.table.deleteRow = async (id) => {
    await deleteRow(id);
    await deleteRow(adjacentRowId);
  };
  missingAdjacentRow.api.classifiedSelectedRow.value = 1;
  await missingAdjacentRow.api.removeClassifiedRow();
  assert.equal(missingAdjacentRow.api.activeBlock.value.rows.length, 2);
  assert.match(missingAdjacentRow.api.error.value, /已删除，但无法定位到相邻行.*相邻行未出现在表格中/);

  const visibleAdjacentRow = await readyGrid();
  const visibleAdjacentId = visibleAdjacentRow.api.rowId(visibleAdjacentRow.api.activeBlock.value.rows[2]);
  const adjacentComponent = visibleAdjacentRow.table.getRows().find((row) => row.getData().id === visibleAdjacentId);
  visibleAdjacentRow.api.classifiedSelectedRow.value = 1;
  await visibleAdjacentRow.api.removeClassifiedRow();
  assert.equal(visibleAdjacentRow.api.error.value, '');
  assert.equal(adjacentComponent.element.lastScrollTo.position, 'nearest');
  assert.equal(adjacentComponent.element.lastScrollTo.ifVisible, false);
});
test('end insertion keeps existing descriptor indexes and active editor commits before switching report', async () => {
  const { api } = harness(fixture()); await api.loadPreview('2026-06-25');
  await api.switchReport('handover'); await api.switchSection('classified');
  installClassifiedGrid(api);
  const old = api.activeBlock.value.rows.map((row) => row[0].key);
  await api.addClassifiedRow();
  assert.deepEqual(Array.from(api.activeBlock.value.rows.slice(0, 3), (row) => row[0].key), Array.from(old));
  assert.equal(api.activeBlock.value.rows[3][0].key, 'classified.3.oil');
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
  assert.equal(requests[0].body.data.rows[0].walk_volume, 100);
  assert.equal(requests[0].body.data.rows[0].net_volume, 80); // 净销量=总走字数-回罐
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
test('walk volume entry derives net volume and persists the manual table', async () => {
  const { api, requests } = harness(fixture()); await api.loadPreview('2026-06-25');
  await api.switchReport('handover'); await api.switchSection('classified');
  const rows = api.activeBlock.value.rows;
  rows[0][2].value = 300; // 按客户实际表录入总走字数
  api.updateChange(rows[0][2], 'walk_volume', 300);
  api.recomputeDerived();
  assert.equal(rows[0][4].value, 280); // 净销量自动重算
  await api.persistChanges();
  const saved = requests[0].body.data.rows[0];
  assert.equal(saved.walk_volume, 300);
  assert.equal(saved.returned, 20);
  assert.equal(saved.net_volume, 280);
  const freshRows = api.activeBlock.value.rows; // persistChanges 已重载预览，需取新行引用
  freshRows[1][2].value = 10; freshRows[1][3].value = 20; // 回罐大于总走字数
  api.updateChange(freshRows[1][2], 'walk_volume', 10);
  api.updateChange(freshRows[1][3], 'returned', 20);
  await assert.rejects(api.persistChanges(), /回罐不能大于总走字数/);
});
test('zero non-oil sales needs explicit manual confirmation', async () => {
  const { api, requests } = harness(fixture()); await api.loadPreview('2026-06-25');
  await api.confirmNoNonOil();
  assert.equal(requests[0].body.data.manual_confirmed, true);
  assert.equal(requests[0].body.data.cash_amount, 0);
});
test('summary page saves non-oil channels through the shared supplement endpoint', async () => {
  const { api, requests } = harness(fixture()); await api.loadPreview('2026-06-25');
  assert.equal(api.showNonOilSummaryEditor.value, true);
  await api.openNonOilEditor();
  api.nonOilAmounts.value.现金 = '12.50';
  api.nonOilAmounts.value.富友 = '3.20';
  api.nonOilAmounts.value.易宝 = '4.30';
  api.nonOilAmounts.value.会员卡 = '5';
  api.nonOilAmounts.value.电汇 = '6';
  assert.equal(api.nonOilTotal.value, 31);
  await api.saveNonOilFromSummary();
  assert.deepEqual(requests[0].body.data, {
    amounts: { 现金: 12.5, 富友: 3.2, 易宝: 4.3, 会员卡: 5, 电汇: 6 },
    cash_amount: 31,
    payment_method: '分项',
    manual_confirmed: true,
  });
  assert.equal(requests[0].body.expected_revision, 0);
  assert.match(requests[0].url, /supplements\/non_oil$/);
});
test('summary non-oil editor rejects invalid and zero-valued supplements', async () => {
  const { api, requests } = harness(fixture()); await api.loadPreview('2026-06-25');
  await api.openNonOilEditor();
  api.nonOilAmounts.value.现金 = '-1';
  await api.saveNonOilFromSummary();
  assert.match(api.error.value, /非负数字/);
  assert.equal(requests.length, 0);
  api.nonOilAmounts.value.现金 = 0;
  await api.saveNonOilFromSummary();
  assert.match(api.error.value, /合计为 0.00 元/);
  assert.equal(requests.length, 0);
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
  assert.match(source, /return Boolean\(!readOnly\.value && descriptor\.editable && !record\.__groups\?\.\[`c\$\{col\}`\]\)/);
  assert.match(source, /host\.classList\.add\("preview-group-host-editing"\)/);
  assert.match(source, /output\.addEventListener\("mousedown", blockRangeSelection\)/);
  assert.match(source, /const setGroupedRangeOverlayHidden = \(hidden\) =>/);
  assert.match(source, /overlay\.hidden = hidden;/);
  assert.match(source, /setGroupedRangeOverlayHidden\(true\)/);
  assert.match(source, /setGroupedRangeOverlayHidden\(false\)/);
  assert.match(source, /input\.addEventListener\("mousedown", \(inputEvent\) => inputEvent\.stopPropagation\(\)\)/);
  assert.match(source, /descriptor\.value === parsed && Boolean\(descriptor\.pending\) === isEmpty/);
  assert.match(source, /groupedEditor\?\.cancel\(\);/);
  assert.match(source, /Boolean\(groupedEditor\) \|\|/);
});
test('table editing restores the original page and table scroll positions', () => {
  assert.match(source, /const captureEditScroll = \(\) =>/);
  assert.match(source, /const restoreEditScroll = \(state\) =>/);
  assert.match(source, /window\.scrollTo\?\.\(state\.pageLeft, state\.pageTop\)/);
  assert.match(source, /input\.focus\(\{ preventScroll: true \}\)/);
  assert.match(source, /const settleEditScroll = \(\) =>/);
  assert.match(source, /editScrollState = captureEditScroll\(\)/);
  assert.match(source, /settleEditScroll\(\);/);
});
test('classified row structure changes keep one Tabulator and update rows in place', () => {
  const start = source.indexOf('async function insertClassifiedRowAfter');
  const end = source.indexOf('function classifiedRowsPayload', start);
  const rowOperations = source.slice(start, end);
  assert.match(rowOperations, /await table\.addRow\(/);
  assert.match(rowOperations, /table\.deleteRow\(/);
  assert.match(rowOperations, /await updateClassifiedGridMetadata\(table, block\)/);
  assert.match(rowOperations, /syncClassifiedDescriptorIndexes\(block/);
  assert.doesNotMatch(rowOperations, /stopGrids\(\)|renderBlocks\(\)|window\.scrollTo/);
});
test('report and section navigation live in the persistent preview header', () => {
  assert.match(source, /class="preview-sticky-header"/);
  assert.match(source, /class="preview-navigation"/);
  assert.match(source, /<nav class="preview-tabs" role="tablist" aria-label="报表类型">/);
  assert.match(source, /<div class="preview-sticky-header">/);
});
test('today work makes manual quick-detail entry primary and preserves a return path from report preview', () => {
  assert.match(source, /class="today-work-tabs"/);
  assert.match(source, /class="today-price-detail-editor"/);
  assert.match(source, /按油交接班记录逐条填写单价档和销量/);
  assert.match(source, /async function saveTodayPriceDetail/);
  assert.match(source, /function normalizedPriceDetailRows/);
  assert.match(source, /function orderTrafficForOil/);
  assert.match(source, /const priceDetailChecks = computed/);
  assert.match(source, /class="preview-price-source"/);
  assert.match(source, /去今日工作填写/);
  assert.match(source, /function openTodayPriceDetail/);
});
test('missing quick detail is checked for report generation, not registered as a navigation guard', () => {
  assert.doesNotMatch(source, /registerTodayHandoverExitGuard/);
  assert.doesNotMatch(source, /hasSavedTodayPriceDetail/);
  assert.match(source, /requestTodayPriceDetailResolution\?\.\(businessDate, "missing"\)/);
  assert.match(source, /if \(resolution === "return"\)/);
  assert.match(source, /openTodayPriceDetail\?\.\(\)/);
});
test('formal report can proceed later without writing a zero or completing the missing detail', async () => {
  const data = fixture();
  data.supplement_requirements = [{ key: 'price_detail', status: 'missing' }];
  let resolutionCalls = 0;
  const { api, requests } = harness(data, null, {
    requestTodayPriceDetailResolution: async () => { resolutionCalls += 1; return 'later'; },
  });
  await api.loadPreview('2026-06-25');
  await api.generateFormal();
  assert.equal(resolutionCalls, 1);
  assert.equal(requests.length, 1);
  assert.deepEqual(requests[0].body, { business_date: '2026-06-25', mode: 'formal' });
  assert.deepEqual(Array.from(api.payload.value.supplement_requirements, (item) => ({ ...item })), [{ key: 'price_detail', status: 'missing' }]);
});
test('formal report ignores concurrent triggers while the missing-detail decision is pending', async () => {
  const data = fixture();
  data.supplement_requirements = [{ key: 'price_detail', status: 'missing' }];
  let resolutionCalls = 0;
  let releaseResolution;
  let lockAcquisitions = 0;
  let locked = false;
  const { api, requests } = harness(data, null, {
    beginTodayWorkflowAction: () => {
      lockAcquisitions += 1;
      if (locked) return null;
      locked = true;
      return () => { locked = false; };
    },
    requestTodayPriceDetailResolution: () => {
      resolutionCalls += 1;
      return new Promise((resolve) => { releaseResolution = resolve; });
    },
  });
  await api.loadPreview('2026-06-25');
  const first = api.generateFormal();
  const second = api.generateFormal();
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(resolutionCalls, 1);
  assert.equal(lockAcquisitions, 1);
  assert.equal(api.formalActionPending.value, true);
  assert.equal(requests.length, 0);
  releaseResolution('later');
  await Promise.all([first, second]);
  assert.equal(requests.length, 1);
  assert.deepEqual(requests[0].body, { business_date: '2026-06-25', mode: 'formal' });
  assert.equal(locked, false);
  assert.equal(api.formalActionPending.value, false);
});
test('returning to fill quick detail leaves formal report generation untouched', async () => {
  const data = fixture();
  data.supplement_requirements = [{ key: 'price_detail', status: 'missing' }];
  let opened = 0;
  const { api, requests } = harness(data, null, {
    requestTodayPriceDetailResolution: async () => 'return',
    openTodayPriceDetail: async () => { opened += 1; },
  });
  await api.loadPreview('2026-06-25');
  await api.generateFormal();
  assert.equal(opened, 1);
  assert.equal(requests.length, 0);
});
test('late formal generation response after date/station switch cannot download or update the new scope', async () => {
  let station = 'test';
  let activeDate = '2026-06-25';
  let releaseGeneration;
  let signalGenerationStarted;
  const generationStarted = new Promise((resolve) => { signalGenerationStarted = resolve; });
  const { api, calls, clicked } = harness(fixture(), async (url, options) => {
    if (url !== '/api/reports/generate') return null;
    signalGenerationStarted();
    return new Promise((resolve) => { releaseGeneration = resolve; });
  }, {
    getBusinessDate: () => activeDate,
    getStationName: () => station,
  });
  await api.loadPreview('2026-06-25');

  const pendingGeneration = api.generateFormal();
  await generationStarted;
  const generateCall = calls.find((item) => item.url === '/api/reports/generate');
  assert.ok(generateCall, 'the formal generation POST must already be in flight');
  assert.equal(generateCall.headers.get('X-Station'), encodeURIComponent('test'));

  station = 'other';
  activeDate = '2026-06-26';
  await api.loadPreview('2026-06-26');
  releaseGeneration({
    ok: true, status: 200, statusText: 'OK',
    json: async () => ({ files: [{ download_url: '/api/reports/download/old/old.xlsx', filename: 'old.xlsx' }], warnings: [] }),
    text: async () => JSON.stringify({ files: [{ download_url: '/api/reports/download/old/old.xlsx', filename: 'old.xlsx' }], warnings: [] }),
    blob: async () => ({}),
    headers: new Headers({ 'content-type': 'application/json' }),
  });
  await pendingGeneration;
  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.equal(api.selectedDate.value, '2026-06-26');
  assert.equal(api.successNotice.value, '');
  assert.equal(clicked.length, 0, 'stale generated files must not be downloaded');
  assert.equal(calls.filter((item) => item.url === '/api/business-days/2026-06-25/report-preview').length, 1,
    'the stale response must not reload the old date under the new station');
  assert.equal(calls.some((item) => item.url.startsWith('/api/reports/download/')), false);
});
test('formal generation response is still stale after leaving and returning to the same date and station', async () => {
  let station = 'test';
  let activeDate = '2026-06-25';
  let releaseGeneration;
  let signalGenerationStarted;
  const generationStarted = new Promise((resolve) => { signalGenerationStarted = resolve; });
  const { api, calls, clicked } = harness(fixture(), async (url) => {
    if (url !== '/api/reports/generate') return null;
    signalGenerationStarted();
    return new Promise((resolve) => { releaseGeneration = resolve; });
  }, {
    getBusinessDate: () => activeDate,
    getStationName: () => station,
  });
  await api.loadPreview('2026-06-25');
  const pendingGeneration = api.generateFormal();
  await generationStarted;

  station = 'other';
  activeDate = '2026-06-26';
  await api.loadPreview('2026-06-26');
  station = 'test';
  activeDate = '2026-06-25';
  await api.loadPreview('2026-06-25');
  releaseGeneration({
    ok: true, status: 200, statusText: 'OK',
    json: async () => ({ files: [{ download_url: '/api/reports/download/old/old.xlsx', filename: 'old.xlsx' }], warnings: [] }),
    text: async () => JSON.stringify({ files: [{ download_url: '/api/reports/download/old/old.xlsx', filename: 'old.xlsx' }], warnings: [] }),
    blob: async () => ({}),
    headers: new Headers({ 'content-type': 'application/json' }),
  });
  await pendingGeneration;
  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.equal(api.selectedDate.value, '2026-06-25');
  assert.equal(api.successNotice.value, '');
  assert.equal(clicked.length, 0, 'returning to the same visible scope must not revive an old request');
  assert.equal(calls.filter((item) => item.url === '/api/business-days/2026-06-25/report-preview').length, 2,
    'only the initial load and explicit return may read the original date');
});
test('non-oil summary editor makes the missing-data state and shared save path explicit', () => {
  assert.match(source, /class="preview-non-oil-editor"/);
  assert.match(source, /订单未提供实际非油品收款/);
  assert.match(source, /保存后会同步更新支付方式拆分与正式收款明细/);
  assert.match(source, /async function saveNonOilFromSummary/);
  assert.match(source, /nonOilAmounts: amounts/);
  assert.match(source, /确认本日无非油品销售/);
  assert.match(source, /async function jumpToNonOilSummary/);
});
test('downloads fetch the file with station scope before creating a local blob link', async () => {
  const generate = { files: [{ type: 'payment_detail', download_url: '/api/reports/download/b1/report.xlsx', filename: 'report.xlsx' }] };
  const { api, calls, revoked, clicked, window } = harness(fixture(), async (url) => {
    if (url === '/api/reports/generate') {
      return { ok: true, status: 200, statusText: 'OK', json: async () => structuredClone(generate), text: async () => JSON.stringify(generate), blob: async () => ({}), headers: new Headers({ 'content-type': 'application/json' }) };
    }
    if (url.startsWith('/api/reports/download/')) {
      return { ok: true, status: 200, statusText: 'OK', json: async () => { throw new Error('binary'); }, text: async () => '', blob: async () => ({ size: 1 }), headers: new Headers({ 'content-type': 'application/octet-stream', 'content-disposition': 'attachment; filename="report.xlsx"' }) };
    }
    return null;
  });
  assert.ok(window.PetrolStationAPI, '报表预览与主界面共用统一 API 模块');
  await api.loadPreview('2026-06-25');
  await api.downloadPreview();
  const downloadCall = calls.find((item) => item.url.startsWith('/api/reports/download/'));
  assert.ok(downloadCall, '下载必须经带站点头的请求通道，不允许普通 <a href> 绕过');
  assert.equal(downloadCall.headers.get('X-Station'), encodeURIComponent('test'));
  assert.equal(clicked.length, 1);
  assert.equal(clicked[0].download, 'report.xlsx');
  assert.equal(clicked[0].rel, 'noopener');
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(revoked, ['blob:fake/1'], 'Blob URL 下载后必须清理');
});

test('preview download follows the selected report tab type', async () => {
  const reportTypes = [
    ['payment', 'payment_detail'],
    ['sales', 'sales_daily'],
    ['handover', 'shift_handover'],
  ];
  const files = reportTypes.map(([key, type]) => ({
    type,
    download_url: `/api/reports/download/${type}/${key}.xlsx`,
    filename: `${key}.xlsx`,
  }));
  for (const [key, type] of reportTypes) {
    const { api, calls } = harness(fixture(), async (url) => {
      if (url === '/api/reports/generate') {
        const body = { files };
        return { ok: true, status: 200, statusText: 'OK', json: async () => structuredClone(body), text: async () => JSON.stringify(body), headers: new Headers({ 'content-type': 'application/json' }) };
      }
      if (url.startsWith('/api/reports/download/')) {
        return { ok: true, status: 200, statusText: 'OK', text: async () => '', blob: async () => ({ size: 1 }), headers: new Headers({ 'content-type': 'application/octet-stream' }) };
      }
      return null;
    });
    await api.loadPreview('2026-06-25');
    if (key !== 'payment') await api.switchReport(key);
    await api.downloadPreview();
    const downloaded = calls.filter((item) => item.url.startsWith('/api/reports/download/'));
    assert.equal(downloaded.length, 1);
    assert.equal(downloaded[0].url, `/api/reports/download/${type}/${key}.xlsx`);
  }
});

test('preview download locks the visible report tab while its file is being generated', async () => {
  let releaseGeneration;
  let signalGenerationStarted;
  const generationStarted = new Promise((resolve) => { signalGenerationStarted = resolve; });
  const files = [
    { type: 'payment_detail', download_url: '/api/reports/download/payment_detail/payment.xlsx', filename: 'payment.xlsx' },
    { type: 'sales_daily', download_url: '/api/reports/download/sales_daily/sales.xlsx', filename: 'sales.xlsx' },
    { type: 'shift_handover', download_url: '/api/reports/download/shift_handover/handover.xlsx', filename: 'handover.xlsx' },
  ];
  const { api, calls } = harness(fixture(), async (url) => {
    if (url === '/api/reports/generate') {
      signalGenerationStarted();
      return new Promise((resolve) => { releaseGeneration = resolve; });
    }
    if (url.startsWith('/api/reports/download/')) {
      return { ok: true, status: 200, statusText: 'OK', text: async () => '', blob: async () => ({ size: 1 }), headers: new Headers({ 'content-type': 'application/octet-stream' }) };
    }
    return null;
  });
  await api.loadPreview('2026-06-25');
  const pending = api.downloadPreview();
  await generationStarted;
  await api.switchReport('sales');
  assert.equal(api.activeReport.value, 'payment', 'the visible tab remains aligned with the pending download');
  const body = { files };
  releaseGeneration({ ok: true, status: 200, statusText: 'OK', json: async () => body, text: async () => JSON.stringify(body), headers: new Headers({ 'content-type': 'application/json' }) });
  await pending;
  const downloaded = calls.filter((item) => item.url.startsWith('/api/reports/download/'));
  assert.equal(downloaded.length, 1);
  assert.equal(downloaded[0].url, '/api/reports/download/payment_detail/payment.xlsx');
});

test('concurrent preview download calls generate and download only once', async () => {
  let releaseGeneration;
  let signalGenerationStarted;
  const generationStarted = new Promise((resolve) => { signalGenerationStarted = resolve; });
  const body = {
    files: [{ type: 'payment_detail', download_url: '/api/reports/download/payment_detail/payment.xlsx', filename: 'payment.xlsx' }],
  };
  const { api, calls } = harness(fixture(), async (url) => {
    if (url === '/api/reports/generate') {
      signalGenerationStarted();
      return new Promise((resolve) => { releaseGeneration = resolve; });
    }
    if (url.startsWith('/api/reports/download/')) {
      return { ok: true, status: 200, statusText: 'OK', text: async () => '', blob: async () => ({ size: 1 }), headers: new Headers({ 'content-type': 'application/octet-stream' }) };
    }
    return null;
  });
  await api.loadPreview('2026-06-25');
  const first = api.downloadPreview();
  const second = api.downloadPreview();
  await generationStarted;
  await api.downloadPreview();
  const generated = { ...body };
  releaseGeneration({ ok: true, status: 200, statusText: 'OK', json: async () => generated, text: async () => JSON.stringify(generated), headers: new Headers({ 'content-type': 'application/json' }) });
  await Promise.all([first, second]);

  assert.equal(calls.filter((item) => item.url === '/api/reports/generate').length, 1);
  assert.equal(calls.filter((item) => item.url.startsWith('/api/reports/download/')).length, 1);
});

test('preview download stays locked after saving unsaved changes while generation is pending', async () => {
  let releaseGeneration;
  let signalGenerationStarted;
  const generationStarted = new Promise((resolve) => { signalGenerationStarted = resolve; });
  const body = {
    files: [{ type: 'payment_detail', download_url: '/api/reports/download/payment_detail/payment.xlsx', filename: 'payment.xlsx' }],
  };
  let generationCount = 0;
  const { api, calls, requests } = harness(fixture(), async (url) => {
    if (url === '/api/reports/generate') {
      generationCount += 1;
      if (generationCount === 1) {
        signalGenerationStarted();
        return new Promise((resolve) => { releaseGeneration = resolve; });
      }
      return { ok: true, status: 200, statusText: 'OK', json: async () => body, text: async () => JSON.stringify(body), headers: new Headers({ 'content-type': 'application/json' }) };
    }
    if (url.startsWith('/api/reports/download/')) {
      return { ok: true, status: 200, statusText: 'OK', text: async () => '', blob: async () => ({ size: 1 }), headers: new Headers({ 'content-type': 'application/octet-stream' }) };
    }
    return null;
  });
  await api.loadPreview('2026-06-25');
  api.findCell('split.油品销售.现金').cell.value = 99;
  api.changes.value = [{ key: 'split.油品销售.现金' }];

  const first = api.downloadPreview();
  await generationStarted;
  assert.equal(requests.filter((item) => item.url.endsWith('/supplements/payment_review')).length, 1, 'unsaved data has been persisted before generation starts');

  // persistChanges has completed and cleared busy, while the first generation
  // request is still pending. A second click must remain blocked in this window.
  await api.downloadPreview();
  releaseGeneration({ ok: true, status: 200, statusText: 'OK', json: async () => body, text: async () => JSON.stringify(body), headers: new Headers({ 'content-type': 'application/json' }) });
  await first;

  assert.equal(calls.filter((item) => item.url === '/api/reports/generate').length, 1);
  assert.equal(calls.filter((item) => item.url.startsWith('/api/reports/download/')).length, 1);
});

test('preview download never falls back to a file for another tab', async () => {
  const body = { files: [{ type: 'payment_detail', download_url: '/api/reports/download/payment_detail/payment.xlsx', filename: 'payment.xlsx' }] };
  const { api, calls } = harness(fixture(), async (url) => {
    if (url === '/api/reports/generate') {
      return { ok: true, status: 200, statusText: 'OK', json: async () => body, text: async () => JSON.stringify(body), headers: new Headers({ 'content-type': 'application/json' }) };
    }
    if (url.startsWith('/api/reports/download/')) {
      return { ok: true, status: 200, statusText: 'OK', text: async () => '', blob: async () => ({ size: 1 }), headers: new Headers({ 'content-type': 'application/octet-stream' }) };
    }
    return null;
  });
  await api.loadPreview('2026-06-25');
  await api.switchReport('sales');
  await api.downloadPreview();
  assert.equal(calls.some((item) => item.url.startsWith('/api/reports/download/')), false);
  assert.equal(api.error.value, '当前预览报表没有可下载文件。');
});

test('revision conflict surfaces the backend 409 detail instead of a generic failure', async () => {
  const detail = { code: 'revision_conflict', message: '该记录已被其他会话修改。', current_revision: 3 };
  const { api } = harness(fixture(), async (url, options) => {
    if (options && options.method === 'PUT') {
      return { ok: false, status: 409, statusText: 'Conflict', json: async () => ({ detail }), text: async () => '', blob: async () => ({}), headers: new Headers({ 'content-type': 'application/json' }) };
    }
    return null;
  });
  await api.loadPreview('2026-06-25');
  api.findCell('split.油品销售.现金').cell.value = 99;
  api.changes.value = [{ key: 'split.油品销售.现金' }];
  await assert.rejects(api.persistChanges(), /该记录已被其他会话修改。/);
  assert.match(api.error.value, /该记录已被其他会话修改。/);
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
  assert.equal(await api.guardNavigation(), true); assert.equal(requests[0].body.data.fuel_cash, 99); assert.equal(api.hasUnsaved.value, false);
  api.changes.value = [{ key: 'split.油品销售.现金' }];
  context.window.PetrolAppBridge.askUnsaved = async () => 'discard';
  assert.equal(await api.guardNavigation(), true); assert.equal(api.changes.value.length, 0);
});
test('save failure keeps navigation blocked, shows the backend error, and asks once', async () => {
  let prompts = 0;
  const detail = { message: '分类收款明细保存失败：磁盘只读。' };
  const { api, context } = harness(fixture(), async (_url, options) => {
    if (options?.method === 'PUT') {
      return { ok: false, status: 500, statusText: 'Server Error', json: async () => ({ detail }), text: async () => '', blob: async () => ({}), headers: new Headers({ 'content-type': 'application/json' }) };
    }
    return null;
  }, { askUnsaved: async () => { prompts += 1; return 'save'; } });
  await api.loadPreview('2026-06-25');
  api.findCell('split.油品销售.现金').cell.value = 99;
  api.changes.value = [{ key: 'split.油品销售.现金' }];

  assert.equal(await api.guardNavigation(), false);
  assert.equal(prompts, 1);
  assert.match(api.error.value, /分类收款明细保存失败：磁盘只读。/);
  assert.equal(api.changes.value.length, 1, 'the failed save retains the draft on the current page');
});

test('preview distinguishes a failed PUT and preserves backend detail and the draft', async () => {
  const { api, calls } = harness(fixture(), async (_url, options) => options?.method === 'PUT'
    ? { ok: false, status: 409, statusText: 'Conflict', json: async () => ({ detail: { message: '修订冲突：请重新核对。' } }), headers: new Headers({ 'content-type': 'application/json' }) }
    : null, { getStationName: () => '乙站' });
  await api.loadPreview('2026-06-25');
  api.findCell('split.油品销售.现金').cell.value = 99;
  api.changes.value = [{ key: 'split.油品销售.现金' }];
  await assert.rejects(api.persistChanges(), /修订冲突：请重新核对。/);
  assert.equal(api.reportStateLabel.value, '保存失败');
  assert.equal(api.error.value, '修订冲突：请重新核对。');
  assert.equal(api.hasUnsaved.value, true);
  assert.equal(calls.find((call) => call.options?.method === 'PUT').headers.get('X-Station'), encodeURIComponent('乙站'));
});

test('initial GET failure is identified as a read failure', async () => {
  const { api } = harness(fixture(), async (url) => url.endsWith('/report-preview')
    ? { ok: false, status: 503, statusText: 'Unavailable', json: async () => ({ detail: '预览暂不可用。' }), headers: new Headers({ 'content-type': 'application/json' }) }
    : null);
  await api.loadPreview('2026-06-25');
  assert.equal(api.reportStateLabel.value, '数据读取失败');
  assert.equal(api.error.value, '预览暂不可用。');
});

test('successful PUT followed by failed reload keeps the draft and reports the saved state', async () => {
  let saved = false;
  const { api } = harness(fixture(), async (_url, options) => {
    if (options?.method === 'PUT') { saved = true; return null; }
    if (saved && !options?.method) return { ok: false, status: 503, statusText: 'Unavailable', json: async () => ({ detail: '重新读取暂不可用' }), headers: new Headers({ 'content-type': 'application/json' }) };
    return null;
  });
  await api.loadPreview('2026-06-25');
  api.findCell('split.油品销售.现金').cell.value = 99;
  api.changes.value = [{ key: 'split.油品销售.现金' }];
  await assert.rejects(api.persistChanges(), /重新读取暂不可用/);
  assert.equal(api.reportStateLabel.value, '修改已保存，但重新读取失败');
  assert.equal(api.error.value, '重新读取暂不可用');
  assert.equal(api.hasUnsaved.value, true);
  assert.ok(api.model.value, 'the existing preview remains visible');
});

test('a new direct save PUT failure replaces a previous post-save reload failure', async () => {
  let writes = 0;
  const { api } = harness(fixture(), async (url, options) => {
    if (options?.method === 'PUT') {
      writes += 1;
      if (writes === 2) return { ok: false, status: 409, statusText: 'Conflict', json: async () => ({ detail: '修订冲突：数据已变更。' }), headers: new Headers({ 'content-type': 'application/json' }) };
    }
    if (writes === 1 && url.endsWith('/report-preview')) return { ok: false, status: 503, statusText: 'Unavailable', json: async () => ({ detail: '重新读取暂不可用' }), headers: new Headers({ 'content-type': 'application/json' }) };
    return null;
  });
  await api.loadPreview('2026-06-25');
  await api.saveClassifiedDraft();
  assert.equal(api.reportStateLabel.value, '修改已保存，但重新读取失败');
  await api.saveClassifiedDraft();
  assert.equal(writes, 2);
  assert.equal(api.reportStateLabel.value, '保存失败');
  assert.equal(api.error.value, '修订冲突：数据已变更。');
});

test('successful save and reload clears the draft and error state', async () => {
  const { api, calls } = harness(fixture());
  await api.loadPreview('2026-06-25');
  api.findCell('split.油品销售.现金').cell.value = 99;
  api.changes.value = [{ key: 'split.油品销售.现金' }];
  await api.persistChanges();
  assert.equal(calls.filter((call) => call.options?.method === 'PUT').length, 1);
  assert.equal(calls.filter((call) => !call.options?.method && call.url.endsWith('/report-preview')).length, 2);
  assert.equal(api.error.value, '');
  assert.equal(api.hasUnsaved.value, false);
  assert.notEqual(api.reportStateLabel.value, '数据读取失败');
});

test('formal action cannot start while readiness is absent or blocked', async () => {
  for (const readiness of [undefined, { can_generate: false }]) {
    const data = fixture();
    data.report_readiness = readiness;
    const { api, requests } = harness(data);
    await api.loadPreview('2026-06-25');
    await api.generateFormal();
    assert.equal(requests.length, 0, 'missing or blocked readiness must not POST a formal generation');
  }
});

test('v2 formal confirmation does not promise legacy reference payment fallback', async () => {
  const data = fixture();
  data.report_readiness = { can_generate: true, generated_financial_rule_version: 'pump-settlement-v2' };
  data.supplement_requirements = [{ key: 'payment_review', status: 'missing' }];
  const { api, requests, window } = harness(data);
  let prompt = '';
  window.confirm = (message) => { prompt = message; return true; };
  await api.loadPreview('2026-06-25');
  await api.generateFormal();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].body.mode, 'formal');
  assert.doesNotMatch(prompt, /按系统参考值生成/);
});

for (const saveSucceeds of [true, false]) test(`financial draft participates in generation; save succeeds=${saveSucceeds}`, async () => {
  const data = fixture();
  data.report_readiness = { can_generate: true, source_revision: 1 };
  const { api, requests } = harness(data);
  await api.loadPreview('2026-06-25');
  const order = [];
  api.financialEditor.value = { dirty: true, busy: false, error: '修订冲突，草稿已保留',
    async save(options) {
      assert.equal(options.notify, false);
      order.push('saved');
      if (saveSucceeds) this.dirty = false;
      return saveSucceeds;
    },
    discard() { this.dirty = false; },
  };
  assert.equal(api.hasUnsaved.value, true);
  assert.equal(api.reportStateLabel.value, '有未保存修改');
  await api.generateFormal();
  assert.deepEqual(order, ['saved']);
  assert.equal(requests.some(row => row.url.includes('/reports/generate')), saveSucceeds);
  assert.equal(api.hasUnsaved.value, !saveSucceeds);
  if (!saveSucceeds) assert.match(api.error.value, /修订冲突/);
});
test('undo all includes the financial draft', async () => {
  const { api } = harness(fixture());
  await api.loadPreview('2026-06-25');
  api.financialEditor.value = { dirty: true, discard() { this.dirty = false; } };
  await api.undoAll();
  assert.equal(api.hasUnsaved.value, false);
});

function tankFixture() {
  const data=fixture();
  const fields=['tank_no','oil','opening_total_height','opening_water_height','opening_liters','incoming_liters','transfer_liters','closing_total_height','closing_liters'];
  data.handover.tank_block={title:'实体罐',headers:fields,rows:[0,1,2].map(i=>fields.map((f,c)=>cell(`tank.${i}.${f}`,c===1?'92#':c===0?i+1:100+i,c===1?'text':'volume')))};
  return data;
}
test('tank insertion is adjacent and edits follow displayed rows after insertion and deletion',async()=>{
  const {api}=harness(tankFixture());await api.loadPreview('2026-06-25');
  const added=await api.changeSheetTankRow({index:0},false);
  assert.equal(added.field,'tank.1.tank_no');
  assert.equal(api.tankRows.value.length,4);
  assert.equal(api.tankRows.value[0].tank_no,1);assert.equal(api.tankRows.value[2].tank_no,2);
  assert.equal(api.applySheetLegacy('tank.1.tank_no','9'),true);
  assert.equal(api.applySheetLegacy('tank.2.closing_liters','222'),true);
  assert.equal(api.tankRows.value[1].tank_no,9);
  assert.equal(api.tankRows.value[2].closing_liters,222);
  assert.equal(api.tankRows.value[1].closing_liters,null);
  await api.changeSheetTankRow({index:0},true);
  assert.equal(api.tankRows.value.length,3);
  assert.equal(api.applySheetLegacy('tank.1.closing_liters','333'),true);
  assert.equal(api.tankRows.value[0].tank_no,9);
  assert.equal(api.tankRows.value[1].tank_no,2);assert.equal(api.tankRows.value[1].closing_liters,333);
  await api.undoAll();
  assert.deepEqual(Array.from(api.tankRows.value,r=>r.tank_no),[1,2,3]);
  assert.equal(api.tankRows.value[1].closing_liters,101);
});
test('all tanks can be removed and an empty section can insert again',async()=>{
  const {api}=harness(tankFixture());await api.loadPreview('2026-06-25');
  for(let i=0;i<3;i++)await api.changeSheetTankRow({index:0},true);
  assert.equal(api.tankRows.value.length,0);
  await api.changeSheetTankRow({index:-1},false);
  assert.equal(api.tankRows.value.length,1);
  assert.equal(api.applySheetLegacy('tank.0.tank_no','7'),true);
  assert.equal(api.tankRows.value[0].tank_no,7);
});
test('unfinished tank blocks every write, retains edits and retries after correction',async()=>{
  const {api,requests}=harness(tankFixture());await api.loadPreview('2026-06-25');
  await api.changeSheetTankRow({index:0},false);
  api.applySheetLegacy('tank.1.closing_liters','222');
  api.applySheetLegacy('split.油品销售.现金','15');
  await api.saveChanges();
  assert.match(api.error.value,/第 2 行实体油罐编号/);
  assert.equal(requests.length,0);
  assert.equal(api.hasUnsaved.value,true);
  assert.equal(api.tankRows.value[1].closing_liters,222);
  api.applySheetLegacy('tank.1.tank_no','9');
  await api.saveChanges();
  const saved=requests.find(r=>r.url.endsWith('/draft'));
  assert.equal(saved.body.payload.tank_rows[1].tank_no,9);
  assert.equal(saved.body.payload.tank_rows[1].closing_liters,222);
  assert.equal('gun_rows' in saved.body.payload,false);
  assert.equal(api.hasUnsaved.value,false);
});
test('gun-only save does not submit or replace untouched tank rows',async()=>{
  const data=tankFixture();
  data.handover.tank_block.rows[0][0].value=null;
  data.handover.gun_block={title:'油枪',headers:Array(6).fill('值'),rows:[[
    cell(null,'92#','text'),cell(null,1),cell(null,0),cell('gun.1.start_meter',100),cell('gun.1.end_meter',110),cell(null,10),
  ]]};
  const {api,requests}=harness(data);await api.loadPreview('2026-06-25');
  api.applySheetLegacy('gun.1.end_meter','120');
  await api.saveChanges();
  const saved=requests.find(r=>r.url.endsWith('/draft'));
  assert.equal(saved.body.payload.gun_rows[0].end_meter,120);
  assert.equal('tank_rows' in saved.body.payload,false);
  assert.equal(api.hasUnsaved.value,false);
});

for (const financialComplete of [true, false]) test(`report confirmation accepts a blank optional reason and keeps its source revision; financial complete=${financialComplete}`, async () => {
  const data = fixture();
  data.report_readiness = { financial_inputs_complete: financialComplete, missing_items: [] };
  const { api, context, requests } = harness(data, async (url, options) => {
    if (url === '/api/business-days/2026-06-25' && !options?.method) {
      return { ok: true, headers: new Headers({ 'content-type': 'application/json' }), text: async () => JSON.stringify({ shift_report: { confirmation_revision: 7 } }) };
    }
  });
  context.window.prompt = () => '';
  await api.loadPreview('2026-06-25');
  await api.confirmReportReview();
  const write = requests.find(item => item.url.endsWith('/confirm-shift-report'));
  assert.ok(write, String(api.error.value));
  assert.equal(write.body.reason, '');
  assert.equal(write.body.expected_revision, 7);
});
