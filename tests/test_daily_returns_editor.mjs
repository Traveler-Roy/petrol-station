import test from 'node:test';
import assert from 'node:assert/strict';
import { DailyReturnsEditor, returnLitersInput } from '../frontend/daily-returns-editor.js';
import { PetrolStationAPI as api } from '../frontend/api.js';
import { PetrolAppBridge as bridge } from '../frontend/app-context.js';

function editor() {
  const state = { ...DailyReturnsEditor.data(), ...DailyReturnsEditor.methods, scope: '测试站|2026-11-17', businessDate: '2026-11-17' };
  for (const name of ['value', 'dirty']) Object.defineProperty(state, name, { get: () => DailyReturnsEditor.computed[name].call(state) });
  return state;
}
const payload = () => ({ rows: [
  { oil: '92#', liters: null, listed_price: '7.55' },
  { oil: '95#', liters: '', listed_price: '8.12' },
  { oil: '0#', liters: '2.345', listed_price: '7.03' },
], revision: 7, financial_revision: 4, source_bindings: { order: 9 } });

test('missing and cleared inputs mean zero; saved precision and invalid drafts are preserved', () => {
  for (const value of [undefined, null, '', ' ', 0, '0.00', '.000']) assert.equal(returnLitersInput(value), '0');
  for (const value of ['59.920', '2.345', '-1', 'wrong', '.', '0x0', '0e0']) assert.equal(returnLitersInput(value), value);
  const state = editor(); state.adopt(payload());
  assert.deepEqual(state.rows.map(row => row.liters), ['0', '0', '2.345']);
  assert.equal(state.dirty, false);
  state.rows[0].liters = ''; assert.equal(state.value.rows[0].liters, '0'); assert.equal(state.dirty, false);
  state.rows[0].liters = '59.92'; assert.equal(state.dirty, true);
  state.finishLiters(state.rows[0]); assert.equal(state.rows[0].liters, '59.92');
  state.rows[0].liters = ' '; state.finishLiters(state.rows[0]); assert.equal(state.rows[0].liters, '0');
});

test('save sends zeros and existing quantities with original conflict tokens and leaves failed input recoverable', async () => {
  const originals = { request: api.request, station: api.currentStationName, refresh: bridge.refreshBusinessDay };
  const state = editor(); state.adopt(payload()); state.loadedScope = state.scope; state.unavailable = false;
  let sent, refreshed = 0;
  api.currentStationName = () => '测试站';
  api.request = async (_url, options) => { sent = JSON.parse(options.body); return payload(); };
  bridge.refreshBusinessDay = async () => { refreshed++; };
  try {
    state.rows[0].liters = ''; await state.save();
    assert.deepEqual(sent.value.rows.map(row => row.liters), ['0', '0', '2.345']);
    assert.equal(sent.expected_revision, 7); assert.equal(sent.financial_revision, 4);
    assert.deepEqual(sent.source_bindings, { order: 9 }); assert.equal(refreshed, 1);
    assert.equal(state.dirty, false);
    api.request = async () => { throw new Error('来源已变化'); };
    state.rows[0].liters = '59.92'; await state.save();
    assert.equal(state.error, '来源已变化'); assert.equal(state.rows[0].liters, '59.92');
    assert.equal(state.dirty, true); assert.equal(refreshed, 1); assert.equal(state.busy, false);
  } finally { api.request = originals.request; api.currentStationName = originals.station; bridge.refreshBusinessDay = originals.refresh; }
});

test('read-only, unloaded and switched scopes cannot save default zeros', async () => {
  const original = api.request; let writes = 0;
  api.request = async () => { writes++; };
  try {
    const state = editor();
    Object.defineProperty(state, 'unavailable', { get: () => DailyReturnsEditor.computed.unavailable.call(state) });
    await state.save(); assert.equal(writes, 0);
    state.adopt({ ...payload(), mutation_permissions: { can_modify: false } }); state.loadedScope = state.scope;
    await state.save(); assert.equal(writes, 0);
    state.server.mutation_permissions.can_modify = true; state.loadedScope = '另一个站|2026-11-16';
    await state.save(); assert.equal(writes, 0);
  } finally { api.request = original; }
});
