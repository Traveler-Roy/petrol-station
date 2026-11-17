import test from 'node:test';
import assert from 'node:assert/strict';
import { PetrolWorkflow } from '../frontend/workflow-state.js';
import { buildTodayWorkflowTask } from '../frontend/today-workflow-model.js';
import { renderTodayWorkspace, navigateWorkflowStep, advanceWorkflowView } from '../frontend/controllers/today.js';
import { todayState } from '../frontend/today-state.js';
import { panelState as progress } from '../frontend/today-workflow-progress.js';
import { panelState as task } from '../frontend/today-workflow-task.js';
import { DailyReturnsEditor } from '../frontend/daily-returns-editor.js';
import { PetrolStationAPI as api } from '../frontend/api.js';
import { registerDraftGuard, bindEvents } from '../frontend/controllers/shell.js';
import { runAction } from '../frontend/ui-actions.js';
import { navigation } from '../frontend/navigation.js';

const day = overrides => ({ business_date: '2026-11-17', summary: {}, shift_report: {},
  daily_return_review: { confirmed: false }, mutation_permissions: { can_modify: true }, ...overrides });

test('three stages depend on source availability and saved return confirmation, not report generation', () => {
  assert.equal(PetrolWorkflow.derive(null).currentStep, 1);
  assert.equal(PetrolWorkflow.derive(day({ shift_report: null })).currentStep, 2);
  assert.equal(PetrolWorkflow.derive(day({ shift_report: null, daily_return_review: { confirmed: true } })).complete, false);
  assert.equal(PetrolWorkflow.derive(day({ business_day_status: 'confirmed', latest_report: { formal_generated: true } })).complete, false);
  const prepared = day({ daily_return_review: { confirmed: true }, business_day_status: 'open', report_readiness: { can_generate: false } });
  assert.equal(PetrolWorkflow.derive(prepared).mode, 'ready');
  const items = PetrolWorkflow.progressItems(PetrolWorkflow.derive(prepared), null);
  assert.deepEqual(items.map(item => item.label), ['上传订单', '上传班报', '回罐核对']);
  assert.equal(items.filter(item => item.complete).length, 3);
  assert.equal(items.some(item => item.current || item.viewing), false);
  assert.equal(buildTodayWorkflowTask(null, prepared, PetrolWorkflow.derive(prepared)).title, '数据准备完成');
  assert.equal(buildTodayWorkflowTask(3, prepared, PetrolWorkflow.derive(prepared)).dailyReturns, true);
});

test('explicitly skipped shift still requires saved return review and stale confirmation reopens step three', () => {
  const skipped = day({ shift_report: null, shift_report_mode: 'skipped' });
  const pending = PetrolWorkflow.derive(skipped);
  assert.equal(pending.currentStep, 3); assert.equal(pending.complete, false);
  const ready = PetrolWorkflow.derive({ ...skipped, daily_return_review: { confirmed: true } });
  const items = PetrolWorkflow.progressItems(ready, null);
  assert.equal(items[1].skipped, true);
  assert.equal(items.filter(item => item.complete || item.skipped).length, 3);
  assert.equal(PetrolWorkflow.derive(day({ daily_return_review: { has_saved: true, confirmed: false } })).complete, false);
});

test('real controller switches three steps, preserves guard rejection, shows ready and opens report preview without writes', async () => {
  const originals = { document: globalThis.document, window: globalThis.window, requestAnimationFrame: globalThis.requestAnimationFrame,
    location: globalThis.location, history: globalThis.history, CustomEvent: globalThis.CustomEvent, request: api.request };
  let writes = 0; const events = [];
  globalThis.document = { getElementById: () => null, addEventListener() {} };
  globalThis.window = { addEventListener() {}, removeEventListener() {}, dispatchEvent: event => events.push(event.type) };
  globalThis.CustomEvent = class { constructor(type, options) { this.type = type; this.detail = options?.detail; } };
  globalThis.requestAnimationFrame = fn => fn();
  globalThis.location = { hash: '#today' };
  globalThis.history = { state: {}, pushState(_state, _title, url) { globalThis.location.hash = url; } };
  api.request = async () => { writes++; throw new Error('workbench navigation must not write'); };
  let unguard;
  try {
    todayState.viewedWorkflowStep = null; todayState.shiftDetailOpen = false;
    renderTodayWorkspace(null);
    assert.equal(await navigateWorkflowStep(3), false);
    renderTodayWorkspace(day({ shift_report: null }));
    assert.equal(await navigateWorkflowStep(3), false);
    assert.equal(await navigateWorkflowStep(7), false);
    renderTodayWorkspace(day());
    assert.equal(await navigateWorkflowStep(3), true);
    const editor = { sequence: 0, guard: () => false, beforeUnload() {}, unregister: null };
    DailyReturnsEditor.mounted.call(editor);
    assert.equal(await navigateWorkflowStep(1), false);
    assert.equal(todayState.viewedWorkflowStep, 3);
    DailyReturnsEditor.beforeUnmount.call(editor);
    assert.equal(await navigateWorkflowStep(1), true);
    assert.equal(await advanceWorkflowView(), true); assert.equal(todayState.workflowStep, 2);
    assert.equal(await advanceWorkflowView(), true); assert.equal(todayState.workflowStep, 3);
    assert.equal(await advanceWorkflowView(), false);
    todayState.viewedWorkflowStep = null;
    renderTodayWorkspace(day({ daily_return_review: { confirmed: true } }));
    assert.equal(todayState.showPreparationReady, true);
    assert.equal(task.model.title, '数据准备完成'); assert.equal(progress.items.length, 3);
    assert.equal(await navigateWorkflowStep(3), true);
    assert.equal(task.model.dailyReturns, true);
    assert.equal(todayState.showPreparationReady, false);
    await advanceWorkflowView(); assert.equal(todayState.showPreparationReady, true);
    bindEvents(); navigation.view = 'today';
    const event = { currentTarget: { matches: selector => selector === '#workflow-open-report-preview' } };
    unguard = registerDraftGuard(() => false, { owner: 'test-draft', scope: 'today' });
    assert.equal(await runAction(event), false); assert.equal(navigation.view, 'today'); unguard(); unguard = null;
    await runAction(event); assert.equal(navigation.view, 'report-preview');
    assert.ok(events.includes('petrol:report-preview-activate')); assert.equal(writes, 0);
  } finally {
    unguard?.(); api.request = originals.request;
    for (const key of ['document','window','requestAnimationFrame','location','history','CustomEvent']) {
      if (originals[key] === undefined) delete globalThis[key]; else globalThis[key] = originals[key];
    }
    navigation.view = 'today'; todayState.viewedWorkflowStep = null;
  }
});
