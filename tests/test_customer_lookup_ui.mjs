import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

const appSource = readFileSync(new URL('../src/petrol_station_app/static/app.js', import.meta.url), 'utf8');
const analyticsSource = readFileSync(new URL('../src/petrol_station_app/static/analytics-ui.js', import.meta.url), 'utf8');
const apiSource = readFileSync(new URL('../frontend/api.js', import.meta.url), 'utf8');
const lookupStart = appSource.indexOf('function clearCustomerLookupRows() {');
const lookupEnd = appSource.indexOf('\nfunction closeCustomerPlatformAccounts()', lookupStart);
const fetchStart = appSource.indexOf('async function fetchJson(url, options) {');
const fetchEnd = appSource.indexOf('\n}', fetchStart) + 2;
assert.notEqual(lookupStart, -1, 'customer lookup must remain in the served app.js');
assert.notEqual(lookupEnd, -1, 'customer lookup function boundary must be present');
assert.notEqual(fetchStart, -1, 'the app must continue using its shared API wrapper');
const lookupSource = appSource.slice(lookupStart, lookupEnd);
const fetchJsonSource = appSource.slice(fetchStart, fetchEnd);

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
  const elements = {
    'customer-lookup-panel': { hidden: false },
    'customer-lookup-backdrop': { hidden: false },
    'customer-lookup-input': { value: query, focus() {} },
    'customer-lookup-results': { id: 'customer-lookup-results' },
    'customer-lookup-status': { textContent: '' },
    'customer-lookup-error': { textContent: '', hidden: true },
    'customer-phone-lookup-open': { focus() {} },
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
  context.renderCustomerLookupRows = (target, items, emptyMessage) => {
    rendered.push({ targetId: target.id, items: JSON.parse(JSON.stringify(items)), emptyMessage });
  };
  context.friendlyErrorMessage = (error) => error.message;
  context.window.PetrolCustomerLookupResults = {
    clear() { clearCount += 1; },
  };
  vm.runInContext(`${fetchJsonSource}\n${lookupSource}\nglobalThis.runCustomerLookup = loadCustomerLookup; globalThis.openCustomerLookup = openCustomerLookup; globalThis.closeCustomerLookup = closeCustomerLookup;`, context);
  return {
    context,
    elements,
    calls,
    rendered,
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
