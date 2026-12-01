import test from 'node:test';
import assert from 'node:assert/strict';
import { DailyPricesEditor } from '../frontend/daily-prices-editor.js';
import { PetrolStationAPI } from '../frontend/api.js';
import { PetrolAppBridge } from '../frontend/app-context.js';

test('a failed dashboard refresh can be retried without writing prices again', async t => {
  const config = {oils: []};
  const saved = {config, revision: 2};
  const requests = [];
  t.mock.method(PetrolStationAPI, 'request', async (url, options) => {
    requests.push(options.method);
    return saved;
  });
  let attempts = 0;
  PetrolAppBridge.refreshBusinessDay = async () => {
    if (++attempts === 1) throw new Error('工作台超时');
  };
  t.after(() => { delete PetrolAppBridge.refreshBusinessDay; });
  const editor = {...DailyPricesEditor.data(), ...DailyPricesEditor.methods, config,
    businessDate: '2026-11-10', server: {revision: 1, has_orders: true}, $nextTick: async () => {}};
  await editor.submit(true);
  assert.equal(editor.server.revision, 2);
  assert.equal(editor.trial, saved);
  assert.equal(editor.error, '');
  assert.match(editor.refreshError, /已确认保存成功.*工作台超时/);
  await editor.refreshSavedDay();
  assert.equal(editor.refreshError, '');
  assert.deepEqual(requests, ['PUT']);
});
