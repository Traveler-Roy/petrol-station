import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

test('late today refresh cannot replace a later requested page', async () => {
  const source = readFileSync(new URL('../frontend/controllers/shell.js', import.meta.url), 'utf8');
  const start = source.indexOf('export async function showView(');
  const end = source.indexOf('export function reportHistoryRows', start);
  let finishRefresh;
  const refresh = new Promise(resolve => {finishRefresh = resolve;});
  const commits = [];
  const context = {validViews: new Set(['today', 'help']), navigation: {view: 'report-preview'},
    shellState: {activeBusinessDate: '2026-10-08', stationSwitchEpoch: 0},
    guardPreviewNavigation: async () => true, loadDashboardDay: () => refresh,
    commitView(view) {commits.push(view);context.navigation.view = view;},
    updateGlobalNav() {}, nextTick: async () => {}, toastError() {},
  };
  vm.createContext(context);
  vm.runInContext(source.slice(start, end).replace('export async function', 'async function') + '\nglobalThis.navigate = showView;', context);
  const first = context.navigate('today');
  await Promise.resolve();
  await context.navigate('help');
  finishRefresh(true);
  assert.equal(await first, false);
  assert.equal(context.navigation.view, 'help');
  assert.deepEqual(commits, ['help']);
});
