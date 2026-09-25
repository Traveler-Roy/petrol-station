import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

const appSource = readFileSync(new URL('../src/petrol_station_app/static/app.js', import.meta.url), 'utf8');
const analyticsSource = readFileSync(new URL('../src/petrol_station_app/static/analytics-ui.js', import.meta.url), 'utf8');
const apiSource = readFileSync(new URL('../frontend/api.js', import.meta.url), 'utf8');
const lookupStart = appSource.indexOf('function clearCustomerLookupRows() {');
const lookupEnd = appSource.indexOf('\nfunction closeCustomerPlatformAccounts()', lookupStart);
const rowsStart = appSource.indexOf('function renderCustomerLookupRows(');
const rowsEnd = appSource.indexOf('\nfunction clearCustomerLookupRows()', rowsStart);
const fetchStart = appSource.indexOf('async function fetchJson(url, options) {');
const fetchEnd = appSource.indexOf('\n}', fetchStart) + 2;
assert.notEqual(lookupStart, -1, 'customer lookup must remain in the served app.js');
assert.notEqual(lookupEnd, -1, 'customer lookup function boundary must be present');
assert.notEqual(rowsStart, -1, 'customer lookup row mapping must remain in the served app.js');
assert.notEqual(rowsEnd, -1, 'customer lookup row mapping boundary must be present');
assert.notEqual(fetchStart, -1, 'the app must continue using its shared API wrapper');
const lookupSource = appSource.slice(lookupStart, lookupEnd);
const rowsSource = appSource.slice(rowsStart, rowsEnd);
const fetchJsonSource = appSource.slice(fetchStart, fetchEnd);
const componentSource = readFileSync(new URL('../frontend/customer-lookup-results.js', import.meta.url), 'utf8');

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
    text: async () => JSON.stringify(body),
  };
}

function harness({ query = '', responder = null, station = '甲站' } = {}) {
  const focused = [];
  const jumps = [];
  const pane = {
    hidden: false,
    attrs: {},
    setAttribute(name, value) { this.attrs[name] = value; },
    hasAttribute(name) { return Object.prototype.hasOwnProperty.call(this.attrs, name); },
    focus() { focused.push(this); },
  };
  const elements = {
    'customer-lookup-panel': { hidden: false },
    'customer-lookup-backdrop': { hidden: false },
    'customer-lookup-input': { value: query, focus() {} },
    'customer-lookup-results': { id: 'customer-lookup-results' },
    'customer-lookup-status': { textContent: '' },
    'customer-lookup-error': { textContent: '', hidden: true },
    'customer-phone-lookup-open': { focus() {} },
    'customer-detail-pane': pane,
  };
  const calls = [];
  const rendered = [];
  let clearCount = 0;
  const window = {
    PetrolAppBridge: { getStationName: () => station },
    AbortController,
    Headers,
    setTimeout: (fn, ms) => setTimeout(fn, ms),
    clearTimeout: (handle) => clearTimeout(handle),
    URL: { createObjectURL: () => 'blob:unused', revokeObjectURL() {} },
    document: { getElementById: () => null, createElement: () => ({ click() {}, remove() {} }), body: { append() {} } },
    fetch(url, options) {
      calls.push({ url, options });
      return responder ? responder(url, options) : Promise.resolve(jsonResponse({ items: [], total: 0 }));
    },
  };
  const context = vm.createContext({ window, console, Headers, AbortController, setTimeout, clearTimeout });
  vm.runInContext(apiSource, context);
  vm.runInContext(analyticsSource, context);
  context.PetrolStationAPI = window.PetrolStationAPI;
  context.analyticsV2 = context.PetrolAnalyticsUI.createState();
  context.analyticsV2.cutoff = '2026-07-02';
  context.el = (id) => elements[id] || null;
  context.renderCustomerLookupRows = (target, items, emptyMessage, onSelect) => {
    rendered.push({ targetId: target.id, items: JSON.parse(JSON.stringify(items)), emptyMessage, onSelect });
  };
  context.friendlyErrorMessage = (error) => error.message;
  context.window.PetrolCustomerLookupResults = {
    clear() { clearCount += 1; },
  };
  vm.runInContext(`${fetchJsonSource}\n${lookupSource}\nglobalThis.runCustomerLookup = loadCustomerLookup; globalThis.openCustomerLookup = openCustomerLookup; globalThis.closeCustomerLookup = closeCustomerLookup; globalThis.openCustomerDetailFromLookup = openCustomerDetailFromLookup;`, context);
  return {
    context,
    elements,
    calls,
    rendered,
    focused,
    jumps,
    get clearCount() { return clearCount; },
  };
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

test('customer lookup sends all identifier kinds through PetrolStationAPI with the active station', async () => {
  const returned = [{ customer_id: 'C-001', phone: '13800000002', card: 'CARD-001', plate: '渝A12345' }];
  for (const query of ['C-001', '13800000002', 'CARD-001', '渝A12345']) {
    const ui = harness({
      query: `  ${query}  `,
      responder: async () => jsonResponse({ items: returned, total: 1 }),
    });
    ui.context.runCustomerLookup();
    await settle();
    const request = ui.calls[0];
    const requested = new URL(request.url, 'http://localhost');
    assert.equal(requested.searchParams.get('q'), query);
    assert.equal(requested.searchParams.get('cutoff'), '2026-07-02');
    assert.equal(request.options.headers.get('X-Station'), encodeURIComponent('甲站'));
    assert.deepEqual(ui.rendered.at(-1).items, returned, 'render every backend result without a phone-only filter');
    assert.match(ui.elements['customer-lookup-status'].textContent, /找到 1 位匹配客户/);
  }
});

test('customer lookup prompts on blank input and renders no-result responses', async () => {
  const blank = harness({ query: '  ' });
  blank.context.runCustomerLookup();
  assert.equal(blank.calls.length, 0);
  assert.equal(blank.elements['customer-lookup-error'].hidden, false);
  assert.match(blank.elements['customer-lookup-error'].textContent, /请输入客户编号、手机号、卡号或车牌/);
  assert.equal(blank.elements['customer-lookup-status'].textContent, '尚未查询。');

  const none = harness({ query: 'missing', responder: async () => jsonResponse({ items: [], total: 0 }) });
  none.context.runCustomerLookup();
  await settle();
  assert.equal(none.elements['customer-lookup-status'].textContent, '没有找到匹配的客户');
  assert.deepEqual(none.rendered.at(-1).items, []);
  assert.equal(none.rendered.at(-1).emptyMessage, '没有找到匹配的客户');
});

test('customer lookup reports multiple results and handles API failures', async () => {
  const items = [{ customer_id: 'A' }, { customer_id: 'B' }];
  const multiple = harness({ query: 'shared', responder: async () => jsonResponse({ items, total: 2 }) });
  multiple.context.runCustomerLookup();
  await settle();
  assert.equal(multiple.elements['customer-lookup-status'].textContent, '找到 2 位匹配客户');
  assert.deepEqual(multiple.rendered.at(-1).items, items);

  const failed = harness({ query: 'A', responder: async () => jsonResponse({ detail: '本地服务不可用' }, 503) });
  failed.context.runCustomerLookup();
  await settle();
  assert.equal(failed.elements['customer-lookup-status'].textContent, '客户查询失败');
  assert.equal(failed.elements['customer-lookup-error'].hidden, false);
  assert.equal(failed.elements['customer-lookup-error'].textContent, '本地服务不可用');
  assert.deepEqual(failed.rendered.at(-1).items, []);
  assert.equal(failed.rendered.at(-1).emptyMessage, '查询未完成，请稍后重试');
});

test('closing and reopening lookup invalidates an older in-flight response', async () => {
  let resolveOldRequest;
  const ui = harness({
    query: 'CANCELLED-A',
    responder: () => new Promise((resolve) => { resolveOldRequest = resolve; }),
  });
  ui.context.runCustomerLookup();
  assert.equal(ui.context.analyticsV2.requestTokens.search, 1);

  ui.context.closeCustomerLookup();
  assert.equal(ui.elements['customer-lookup-panel'].hidden, true);
  assert.equal(ui.context.analyticsV2.requestTokens.search, 2);
  ui.context.openCustomerLookup();
  assert.equal(ui.elements['customer-lookup-panel'].hidden, false);
  assert.equal(ui.context.analyticsV2.requestTokens.search, 3);

  resolveOldRequest(jsonResponse({
    items: [{ customer_id: 'CANCELLED-A' }],
    total: 1,
  }));
  await settle();
  assert.deepEqual(ui.rendered, [], 'a cancelled query must not populate the reopened panel');
  assert.equal(ui.elements['customer-lookup-status'].textContent, '输入客户编号、手机号、卡号或车牌后查询。');
});

test('customer lookup wires a detail jump callback into successful results', async () => {
  const ui = harness({
    query: '13800000002',
    responder: async () => jsonResponse({ items: [{ customer_id: 'C-001', phone: '13800000002' }], total: 1 }),
  });
  ui.context.runCustomerLookup();
  await settle();
  assert.equal(typeof ui.rendered.at(-1).onSelect, 'function', 'successful lookup offers a detail jump callback');
});

function rowsHarness(onSelect) {
  const rendered = [];
  const window = {
    PetrolCustomerLookupResults: {
      render(targetId, model) { rendered.push({ targetId, model }); },
    },
  };
  const context = vm.createContext({
    window,
    maskCustomerPhone: (phone) => phone,
    money: { format: (value) => `¥${value}` },
  });
  vm.runInContext(rowsSource, context);
  const target = { id: 'customer-lookup-results' };
  context.renderCustomerLookupRows(target, [
    { customer_id: 'C-001', phone: '13800000002', last_business_date: '2026-09-01', orders: 3, fuel_paid_amount: 200 },
    { phone: '13900000003', last_business_date: '', orders: 0, fuel_paid_amount: 0 },
  ], '没有找到匹配的客户', onSelect);
  return rendered;
}

test('lookup row mapping exposes the customer id only when a jump handler is provided', () => {
  const withJump = rowsHarness(() => {});
  const withJumpModel = withJump[0].model;
  assert.equal(typeof withJumpModel.onSelect, 'function');
  assert.equal(withJumpModel.items[0].customerId, 'C-001');
  assert.equal(withJumpModel.items[0].selectable, true);
  assert.equal(withJumpModel.items[1].customerId, '');
  assert.equal(withJumpModel.items[1].selectable, false, 'rows without a customer id stay non-interactive');

  const withoutJump = rowsHarness(null);
  const withoutJumpModel = withoutJump[0].model;
  assert.equal(withoutJumpModel.onSelect, null, 'platform-account reuse keeps results non-interactive');
  assert.equal(withoutJumpModel.items[0].selectable, false);
  assert.equal(withoutJumpModel.items[0].customerId, 'C-001');
});

function loadLookupComponent() {
  let component = null;
  const target = { textContent: '', __vue_app__: null };
  const window = {
    PetrolVue: {
      createApp(definition) {
        component = definition;
        const app = { mount() { return { setModel() {} }; } };
        target.__vue_app__ = app;
        return app;
      },
    },
  };
  const documentStub = { getElementById: (id) => (id === 'lookup-test-target' ? target : null) };
  const context = vm.createContext({ window, document: documentStub, console });
  vm.runInContext(componentSource, context);
  context.window.PetrolCustomerLookupResults.render('lookup-test-target', { hidden: true, items: [], emptyMessage: '' });
  assert.ok(component, 'lookup results component must register through PetrolVue');
  return component;
}

test('lookup result component jumps to customer detail only for selectable rows', () => {
  const component = loadLookupComponent();
  const calls = [];
  const selectable = { current: { hidden: false, items: [], onSelect: (customerId) => calls.push(customerId) } };
  component.methods.activate.call(selectable, { selectable: true, customerId: 'C-001' });
  assert.deepEqual(calls, ['C-001']);
  component.methods.activate.call(selectable, { selectable: false, customerId: 'C-002' });
  assert.deepEqual(calls, ['C-001'], 'non-selectable rows never trigger the jump');
  component.methods.activate.call({ current: { onSelect: null } }, { selectable: true, customerId: 'C-003' });
  assert.deepEqual(calls, ['C-001'], 'missing handler never triggers the jump');
  assert.match(component.template, /<button v-if="item\.selectable" type="button"/);
  assert.match(component.template, /@click="activate\(item\)"/);
  assert.match(component.template, /<article v-else/);
});

test('lookup jump closes the panel, selects the customer, and moves focus to the detail pane', async () => {
  const ui = harness();
  ui.context.selectAnalyticsCustomer = (customerId) => { ui.jumps.push(customerId); return Promise.resolve(); };
  ui.context.openCustomerDetailFromLookup('C-001');
  await settle();
  assert.deepEqual(ui.jumps, ['C-001']);
  assert.equal(ui.elements['customer-lookup-panel'].hidden, true, 'jump closes the lookup panel');
  assert.equal(ui.focused.length, 1, 'focus moves away from the lookup open button');
  assert.equal(ui.focused[0], ui.elements['customer-detail-pane']);
  assert.equal(ui.elements['customer-detail-pane'].attrs.tabindex, '-1', 'detail pane becomes focusable once');
  ui.context.openCustomerDetailFromLookup('C-002');
  await settle();
  assert.equal(ui.elements['customer-detail-pane'].attrs.tabindex, '-1', 'tabindex is not rewritten on later jumps');
});

test('lookup jump focuses the detail pane immediately when selection needs no reload', () => {
  const ui = harness();
  ui.context.selectAnalyticsCustomer = (customerId) => { ui.jumps.push(customerId); return undefined; };
  ui.context.openCustomerDetailFromLookup('C-001');
  assert.deepEqual(ui.jumps, ['C-001']);
  assert.equal(ui.focused.length, 1, 'pane focuses even when the detail is already loaded');
});

function listHarness({ responder } = {}) {
  const detailLoads = [];
  const listRenders = [];
  const calls = [];
  const context = vm.createContext({ window: {}, console });
  vm.runInContext(analyticsSource, context);
  context.analyticsV2 = context.PetrolAnalyticsUI.createState();
  context.analyticsV2.actionType = 'repurchase';
  context.el = () => null;
  context.analyticsNode = (tag, className, text) => ({ tagName: tag, className: String(className || ''), textContent: String(text || ''), append() {}, appendChild() {} });
  context.disposeCustomerDetailVue = () => {};
  context.renderAnalyticsCustomerListMessage = () => {};
  context.renderAnalyticsCustomersLoading = () => {};
  context.renderAnalyticsCustomers = (payload) => { listRenders.push(payload); };
  context.loadAnalyticsCustomerDetail = (customerId) => { detailLoads.push(customerId); };
  context.analyticsBeginScope = (channel) => {
    const token = context.PetrolAnalyticsUI.beginRequest(context.analyticsV2, channel);
    return { token, options: {} };
  };
  context.fetchJson = (url, options) => {
    calls.push({ url, options });
    return responder ? responder(url, options) : Promise.resolve({ items: [], summary: {} });
  };
  context.analyticsIsAbort = () => false;
  context.friendlyErrorMessage = (error) => error.message;
  const listStart = appSource.indexOf('function loadAnalyticsCustomers() {');
  const listEnd = appSource.indexOf('\nfunction renderCustomerLookupRows(', listStart);
  assert.notEqual(listStart, -1, 'customer list loader must remain in the served app.js');
  assert.notEqual(listEnd, -1, 'customer list loader boundary must be present');
  vm.runInContext(`${appSource.slice(listStart, listEnd)}\nglobalThis.runLoadCustomers = loadAnalyticsCustomers;`, context);
  return { context, calls, detailLoads, listRenders };
}

test('a late customer-list response keeps the lookup-selected customer and does not reload detail', async () => {
  let resolveList;
  const ui = listHarness({ responder: () => new Promise((resolve) => { resolveList = resolve; }) });
  ui.context.runLoadCustomers();
  assert.equal(ui.calls.length, 1);
  ui.context.PetrolAnalyticsUI.selectCustomer(ui.context.analyticsV2, 'KH-001');
  resolveList({ items: [{ customer_id: 'A' }, { customer_id: 'B' }], summary: { available: true, candidate_count: 2 } });
  await settle();
  assert.equal(ui.context.analyticsV2.selectedCustomerId, 'KH-001', 'late list response must not steal the lookup selection');
  assert.deepEqual(ui.detailLoads, [], 'late list response must not abort and reissue the detail request');
  assert.equal(ui.listRenders.length, 1, 'list still renders with the late response');
});

test('an empty selection still defaults to the first recommended customer and loads detail once', async () => {
  const ui = listHarness({ responder: async () => ({ items: [{ customer_id: 'A' }, { customer_id: 'B' }], summary: {} }) });
  ui.context.runLoadCustomers();
  await settle();
  assert.equal(ui.context.analyticsV2.selectedCustomerId, 'A');
  assert.deepEqual(ui.detailLoads, ['A']);
});
