import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

const appSource = readFileSync(new URL('../src/petrol_station_app/static/app.js', import.meta.url), 'utf8');
const functionStart = appSource.indexOf('function loadCustomerLookup() {');
const functionEnd = appSource.indexOf('\nfunction closeCustomerPlatformAccounts()', functionStart);
assert.notEqual(functionStart, -1, 'customer lookup must remain in the served app.js');
assert.notEqual(functionEnd, -1, 'customer lookup function boundary must be present');
const lookupSource = appSource.slice(functionStart, functionEnd);

function harness({ query = '', payload = { items: [], total: 0 }, failure = null } = {}) {
  const elements = {
    'customer-lookup-input': { value: query },
    'customer-lookup-results': { id: 'customer-lookup-results' },
    'customer-lookup-status': { textContent: '' },
    'customer-lookup-error': { textContent: '', hidden: true },
  };
  const calls = [];
  const rendered = [];
  let clearCount = 0;
  const context = vm.createContext({
    el: (id) => elements[id] || null,
    setCustomerLookupError(message) {
      elements['customer-lookup-error'].textContent = message || '';
      elements['customer-lookup-error'].hidden = !message;
    },
    clearCustomerLookupRows() { clearCount += 1; },
    renderCustomerLookupRows(target, items, emptyMessage) {
      rendered.push({ targetId: target.id, items: JSON.parse(JSON.stringify(items)), emptyMessage });
    },
    friendlyErrorMessage(error) { return error.message; },
    analyticsV2: { cutoff: '2026-07-02' },
    PetrolAnalyticsUI: {
      beginRequest: () => 7,
      isCurrentRequest: () => true,
      buildSearchQuery: (state) => `q=${encodeURIComponent(String(state.searchQuery || '').trim())}&cutoff=${encodeURIComponent(state.cutoff || '')}`,
    },
    fetchJson(url) {
      calls.push(url);
      return failure ? Promise.reject(failure) : Promise.resolve(payload);
    },
  });
  vm.runInContext(`${lookupSource}\nglobalThis.runCustomerLookup = loadCustomerLookup;`, context);
  return { context, elements, calls, rendered, get clearCount() { return clearCount; } };
}

const asText = (value) => String(value);
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

test('customer lookup submits customer id, phone, card, and plate as the same q query', async () => {
  for (const query of ['客户/A', '13800000002', 'CARD-001', '渝A12345']) {
    const returned = [{ customer_id: '客户/A', phone: '13800000002', card: 'CARD-001', plate: '渝A12345' }];
    const ui = harness({ query: `  ${query}  `, payload: { items: returned, total: 1 } });
    ui.context.runCustomerLookup();
    await settle();
    const requested = new URL(ui.calls[0], 'http://localhost');
    assert.equal(requested.searchParams.get('q'), query);
    assert.equal(requested.searchParams.get('cutoff'), '2026-07-02');
    assert.deepEqual(ui.rendered.at(-1).items, returned, 'render every backend result without a phone-only filter');
    assert.match(asText(ui.elements['customer-lookup-status'].textContent), /找到 1 位匹配客户/);
  }
});

test('customer lookup prompts on blank input and renders no-result responses', async () => {
  const blank = harness({ query: '  ' });
  blank.context.runCustomerLookup();
  assert.equal(blank.calls.length, 0);
  assert.equal(blank.elements['customer-lookup-error'].hidden, false);
  assert.match(blank.elements['customer-lookup-error'].textContent, /请输入客户编号、手机号、卡号或车牌/);
  assert.equal(blank.elements['customer-lookup-status'].textContent, '尚未查询。');

  const none = harness({ query: 'missing', payload: { items: [], total: 0 } });
  none.context.runCustomerLookup();
  await settle();
  assert.equal(none.elements['customer-lookup-status'].textContent, '没有找到匹配的客户');
  assert.deepEqual(none.rendered.at(-1).items, []);
  assert.equal(none.rendered.at(-1).emptyMessage, '没有找到匹配的客户');
});

test('customer lookup reports multiple results and handles API failures', async () => {
  const items = [{ customer_id: 'A' }, { customer_id: 'B' }];
  const multiple = harness({ query: 'shared', payload: { items, total: 2 } });
  multiple.context.runCustomerLookup();
  await settle();
  assert.equal(multiple.elements['customer-lookup-status'].textContent, '找到 2 位匹配客户');
  assert.deepEqual(multiple.rendered.at(-1).items, items);

  const failed = harness({ query: 'A', failure: new Error('本地服务不可用') });
  failed.context.runCustomerLookup();
  await settle();
  assert.equal(failed.elements['customer-lookup-status'].textContent, '客户查询失败');
  assert.equal(failed.elements['customer-lookup-error'].hidden, false);
  assert.equal(failed.elements['customer-lookup-error'].textContent, '本地服务不可用');
  assert.deepEqual(failed.rendered.at(-1).items, []);
  assert.equal(failed.rendered.at(-1).emptyMessage, '查询未完成，请稍后重试');
});
