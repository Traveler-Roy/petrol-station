import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import { reactive } from 'vue';

const source = readFileSync(new URL('../frontend/controllers/shell.js', import.meta.url), 'utf8');
function extract(name, next) {
  return source.slice(source.indexOf(`export function ${name}`), source.indexOf(`export ${next}`, source.indexOf(`export function ${name}`))).replace(/^export /gm, '');
}

test('real Vue state releases workflow actions and ignores an old release callback', () => {
  const context = { shellState: reactive({}), pendingActions: reactive({}) };
  vm.createContext(context);
  vm.runInContext(extract('beginTodayWorkflowAction', 'function invalidateTodayPriceDetailResolution'), context);
  const begin = context.beginTodayWorkflowAction;
  const first = begin({ id: 'workflow-review-complete' });
  assert.equal(begin({ id: 'workflow-confirm-result' }), null);
  first();
  assert.equal(context.shellState.activeTodayWorkflowAction, null);
  assert.equal(context.pendingActions['workflow-review-complete'], false);
  const second = begin({ id: 'workflow-confirm-result' });
  assert.equal(typeof second, 'function');
  first();
  assert.equal(context.pendingActions['workflow-confirm-result'], true);
  second();
  for (let i = 0; i < 3; i++) {
    const release = begin({ id: 'workflow-continue-next-step' });
    assert.equal(typeof release, 'function');
    release();
    assert.equal(context.pendingActions['workflow-continue-next-step'], false);
  }
});

test('resolved missing-detail decisions leave real Vue state and can be reopened', async () => {
  const decisions = [];
  const context = {
    shellState: reactive({}), todayPriceDetailLaterChoices: new Set(),
    todayHandoverScopeKey: () => 'station/day', currentTodayHandoverScopeKey: () => 'station/day',
    requestDecision: () => {
      let finish;
      const promise = new Promise(resolve => { finish = resolve; });
      const decision = { promise, finish }; decisions.push(decision); return decision;
    },
  };
  context.invalidateTodayPriceDetailResolution = () => context.shellState.pendingTodayPriceDetailResolution?.finish('stale');
  vm.createContext(context);
  vm.runInContext(extract('askTodayPriceDetailLater', 'function requestTodayPriceDetailResolution'), context);
  for (const choice of ['return', 'later']) {
    const result = context.askTodayPriceDetailLater('2026-06-25');
    decisions.at(-1).finish(choice);
    assert.equal(await result, choice);
    assert.equal(context.shellState.pendingTodayPriceDetailResolution, null);
  }
  assert.equal(decisions.length, 2);
});
