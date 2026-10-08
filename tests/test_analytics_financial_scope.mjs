import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('../frontend/controllers/analysis.js', import.meta.url), 'utf8');
const start = source.indexOf('export function renderAnalyticsQuality(');
const end = source.indexOf('\nexport function renderAnalyticsSummary(', start);

function render(completeness, quality = {}) {
  let model;
  const analysisState = {};
  const payload = {
    data_quality: { recent_dates: ['2026-10-01', '2026-10-02'], cutoff: '2026-10-02',
      confirmed_day_count: 2, recent_missing_count: 0, sample_sufficient: true, ...quality },
    recent_summary: { completeness },
  };
  const context = { analysisState, el: () => ({}), PetrolAnalyticsQualityPanel: { render(value) { model = value; } } };
  vm.runInNewContext(`${source.slice(start, end).replace(/^export /, '')}\nrenderAnalyticsQuality(payload);`, { ...context, payload });
  return { analysisState, model };
}

test('order dates with no gaps still warn when formal finances are unconfirmed', () => {
  const { analysisState, model } = render({ complete: false, missing_days: [], unconfirmed_days: ['2026-10-02'] });
  assert.equal(analysisState.scopeStatus, '2 个有订单业务日 · 财务缺失 0 天 · 财务未确认 1 天');
  assert.equal(analysisState.scopeWarning, true);
  assert.equal(model.financialUnconfirmedDates, '2026-10-02');
  assert.equal(model.attentionItems.find(item => item.label === '近期财务完整性').warning, true);
});

test('business and financial date arrays are deduplicated independently', () => {
  const { analysisState, model } = render({ complete: false,
    missing_days: ['2026-10-01', '2026-10-01'], unconfirmed_days: ['2026-10-02', '2026-10-02'] },
  { recent_dates: ['2026-10-01', '2026-10-01', '2026-10-02'], recent_missing_dates: ['2026-09-30', '2026-09-30'] });
  assert.equal(analysisState.scopeStatus, '2 个有订单业务日 · 财务缺失 1 天 · 财务未确认 1 天');
  assert.equal(model.financialMissingDates, '2026-10-01');
  assert.equal(model.financialUnconfirmedDates, '2026-10-02');
  assert.equal(model.missingDates, '2026-09-30');
});

test('only explicit financial completeness with empty date lists reports complete', () => {
  const { analysisState } = render({ complete: true, missing_days: [], unconfirmed_days: [] });
  assert.equal(analysisState.scopeStatus, '2 个有订单业务日 · 财务完整');
  assert.equal(analysisState.scopeWarning, false);
});

test('absent, incomplete or malformed completeness never implies confirmed finances', () => {
  for (const completeness of [undefined, null, {}, { complete: false, missing_days: [], unconfirmed_days: [] },
    { complete: true }, { complete: true, missing_days: null, unconfirmed_days: [] }]) {
    const { analysisState, model } = render(completeness);
    assert.equal(analysisState.scopeStatus, '2 个有订单业务日 · 财务完整性待核验');
    assert.equal(analysisState.scopeWarning, true);
    assert.equal(model.attentionItems.find(item => item.label === '近期财务完整性').warning, true);
  }
});

test('financial issues override a contradictory completeness flag', () => {
  const { analysisState } = render({ complete: true, missing_days: ['2026-10-01'], unconfirmed_days: [] });
  assert.match(analysisState.scopeStatus, /财务缺失 1 天/);
  assert.equal(analysisState.scopeWarning, true);
});
