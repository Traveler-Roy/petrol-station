import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import { AnalyticsPeriodComparison } from '../frontend/analytics-period-comparison.js';
import { trendPeriod, formatValue, previousRange } from '../frontend/analytics-trend-model.js';

test('calendar window keeps a recorded zero and excludes missing days from totals', () => {
  const day = '2024-03-01';
  const summary = { paid_amount: '0.00', volume_liters: null, fuel_order_count: 0,
    completeness: { sources: { [day]: {} }, unconfirmed_days: [day] } };
  const payload = { data_quality: { cutoff: day }, rolling_30_summary: summary,
    daily_series_30: [{ business_date: day, ...summary }] };
  const period = trendPeriod(payload, 'month');
  assert.equal(period.start, '2024-02-01');
  assert.equal(period.missing, 29);
  assert.equal(period.unconfirmed, 1);
  summary.completeness.unconfirmed_days = [];
  summary.completeness.accepted_volume_difference_days = [day];
  const issued = trendPeriod(payload, 'month');
  assert.equal(issued.unconfirmed, 0);
  assert.equal(issued.accepted, 1);
  assert.equal(formatValue(period.totals.paid_amount, '元'), '0.00');
  assert.equal(formatValue(period.totals.volume_liters, '升'), '—');
  assert.equal(previousRange(period.start, day).previous_start, '2024-01-02');
});

test('comparison distinguishes new growth, zero base and unchanged values', () => {
  const rate = AnalyticsPeriodComparison.methods.rate;
  assert.equal(rate({ status: 'new', relative_change: null }), '新增');
  assert.equal(rate({ status: 'zero_base', relative_change: null }), '—');
  assert.equal(rate({ status: 'unavailable', relative_change: null }), '—');
  assert.equal(rate({ status: 'comparable', relative_change: '0' }), '0.0%');
});

const source = readFileSync(new URL('../frontend/controllers/analysis.js', import.meta.url), 'utf8');
const section = (start, end) => source.slice(source.indexOf(`export function ${start}`), source.indexOf(`export function ${end}`)).replaceAll('export function', 'function');
test('oil composition exposes receivable and order count with share', () => {
  let model;
  const context = vm.createContext({ PetrolAnalyticsDonut:{render:(_, value)=>model=value}, palette:['blue'], money:new Intl.NumberFormat('zh-CN'), analyticsFactText:(value, unit)=>`${value} ${unit}` });
  vm.runInContext(section('renderAnalyticsDonut','renderAnalyticsToday'),context);
  vm.runInContext(`renderAnalyticsDonut({id:'oil'},[{name:'92#',volume_liters:10,receivable_amount:'100.00',orders:2}], 'volume_liters','升','receivable_amount','元')`,context);
  assert.match(model.items[0].detail,/优惠前应收 100.00 元.*2 单/);
  assert.equal(model.items[0].percent,'100.0%');
});
test('payment chart keeps available amounts and updates shares with stable channel identity', () => {
  let model;
  const context = vm.createContext({ PetrolAnalyticsDonut:{render:(_, value)=>model=value}, palette:['blue','red'], money:new Intl.NumberFormat('zh-CN'), analyticsFactText:String });
  vm.runInContext(section('renderAnalyticsDonut','renderAnalyticsToday'),context);
  context.rows=[{channel_id:'cash',name:'同名渠道',paid_amount:'90',partial:true},{channel_id:'other',name:'同名渠道',paid_amount:'10'},{channel_id:'missing',paid_amount:null}];
  const render=()=>vm.runInContext("renderAnalyticsDonut({id:'payment'},rows,'paid_amount','元')",context);
  render();assert.equal(model.empty,false);assert.equal(model.total,'100');assert.equal(model.items.length,2);assert.equal(model.items[0].percent,'90.0%');assert.equal(model.items[0].key,'cash');assert.match(model.note,/未填金额未计入/);
  context.rows[0].paid_amount='40';render();assert.equal(model.items[0].percent,'80.0%');assert.equal(model.total,'50');
  context.rows=[{paid_amount:0},{paid_amount:null}];render();assert.equal(model.empty,true);assert.match(model.emptyNote,/均为零/);
  context.rows=[{paid_amount:null},{paid_amount:undefined},{paid_amount:''}];render();assert.equal(model.empty,true);assert.equal(model.items.length,0);assert.match(model.emptyNote,/尚无/);
});
