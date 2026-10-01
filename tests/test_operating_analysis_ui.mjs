import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

function harness(request, initial = {}) {
  let station = '站点A';
  const requests = [];
  const source = readFileSync(new URL('../frontend/operating-analysis.js', import.meta.url), 'utf8')
    .replace(/^import .*;\n/gm, '').replace('export const OperatingAnalysis', 'const OperatingAnalysis');
  const api = { currentStationName: () => station, request: async (url, options) => {
    requests.push([url, options]); return request(url, options);
  } };
  const component = vm.runInNewContext(`${source}\nOperatingAnalysis`, { api, PetrolAppBridge: { askUnsaved: async () => 'save' }, navigation: { view: 'analytics' }, template: '', Date, URLSearchParams });
  const state = Object.assign(component.data(), { station, cutoff: '2026-10-01', loadedCutoff: '2026-09-30' }, initial);
  for (const [name, method] of Object.entries(component.methods)) state[name] = method.bind(state);
  for (const [name, getter] of Object.entries(component.computed)) Object.defineProperty(state, name, { get: getter.bind(state) });
  state.resetTeam();
  return { state, requests, setStation(value) { station = value; } };
}

test('a cutoff change saves dirty targets against the loaded month before querying the new month', async () => {
  const { state, requests } = harness(async () => ({ revision: 3 }), { targetRevision: 2 });
  state.target = { sales_settlement_target: '100', net_liters_target: '', source: '月计划' };
  state.targetBaseline = JSON.stringify({ ...state.target, sales_settlement_target: '80' });
  state.targetReason = '修订旧月计划';
  assert.equal(await state.saveTarget(), true);
  assert.equal(requests[0][0], '/api/analytics/targets/2026-09');
  assert.equal(JSON.parse(requests[0][1].body).expected_revision, 2);
  assert.equal(state.targetRevision, 3);
  assert.equal(state.targetDirty, false);
});

test('failed save retains target data and revision and blocks leaving via draft guard', async () => {
  const { state } = harness(async () => { throw new Error('修订冲突'); });
  state.targetBaseline = JSON.stringify(state.target);
  state.target.sales_settlement_target = '100';
  state.targetReason = '修改目标';
  assert.equal(await state.guard(), false);
  assert.equal(state.target.sales_settlement_target, '100');
  assert.equal(state.targetReason, '修改目标');
  assert.equal(state.targetRevision, 0);
  assert.equal(state.error, '修订冲突');
});

test('comparison response from a former station cannot populate current station results', async () => {
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  const { state, setStation } = harness(async () => pending);
  state.currentStart = '2026-09-01'; state.currentEnd = '2026-09-30';
  state.previousStart = '2025-09-01'; state.previousEnd = '2025-09-30';
  const loading = state.compare();
  setStation('站点B'); state.epoch++; state.comparison = null; state.busy = false;
  release({ station_name: '站点A', current: { value: '100' } });
  await loading;
  assert.equal(state.comparison, null);
  assert.equal(state.busy, false);
});

test('team conflict preserves effective dates and mapping identity for correction', async () => {
  const { state, requests } = harness(async () => { throw new Error('生效日期重叠'); });
  state.teamKey = 'stable-key'; state.teamRevision = 4;
  state.team = { attendant: '001', team_name: '早班', effective_from: '2026-09-01', effective_to: '', source: '排班' };
  state.teamReason = '修改映射';
  assert.equal(await state.saveTeam(), false);
  assert.equal(requests[0][0], '/api/analytics/team-mappings/stable-key');
  assert.equal(state.teamKey, 'stable-key'); assert.equal(state.teamRevision, 4);
  assert.equal(state.team.effective_from, '2026-09-01');
  assert.equal(state.error, '生效日期重叠');
});
