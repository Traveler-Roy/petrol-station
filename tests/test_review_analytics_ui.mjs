import test from 'node:test';
import assert from 'node:assert/strict';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import { AnalyticsRollingSummary, PetrolAnalyticsRolling } from '../frontend/analytics-rolling-summary.js';

for (const complete of [true, false]) test(`rolling summary renders data without empty state (complete=${complete})`, async () => {
  PetrolAnalyticsRolling.render({ rolling_30_business_dates: ['2026-10-09'], rolling_30_summary: { paid_amount: 90, volume_liters: 10, fuel_order_count: 1,
    completeness: { complete, missing_days: [], unconfirmed_days: [] } } });
  const html = await renderToString(createSSRApp(AnalyticsRollingSummary));
  assert.match(html, /90 元/);
  assert.doesNotMatch(html, /最近 30 日暂无数据/);
  assert.equal(html.includes('区间不完整'), !complete);
});
test('rolling summary renders genuinely empty, loading and error states', async () => {
  PetrolAnalyticsRolling.render({ rolling_30_business_dates: [] });
  assert.match(await renderToString(createSSRApp(AnalyticsRollingSummary)), /最近 30 日暂无数据/);
  PetrolAnalyticsRolling.setLoading();
  assert.match(await renderToString(createSSRApp(AnalyticsRollingSummary)), /正在加载/);
  PetrolAnalyticsRolling.setError('测试失败');
  assert.match(await renderToString(createSSRApp(AnalyticsRollingSummary)), /测试失败/);
});
const source = readFileSync(new URL('../frontend/controllers/analysis.js', import.meta.url), 'utf8');
const section = (start, end) => source.slice(source.indexOf(`export function ${start}`), source.indexOf(`export function ${end}`)).replaceAll('export function', 'function');
test('period comparison labels new growth without inventing a percentage', () => {
  let model;
  const context = vm.createContext({ PetrolAnalyticsTrendDetails: { render: value => model = value }, analyticsTrendSummaryItems: () => [],
    ANALYTICS_METRIC_LABELS: { paid_amount: {label:'销售结算', unit:'元'} }, money: new Intl.NumberFormat('zh-CN'), analyticsMetricText: (_, value) => String(value) });
  vm.runInContext(section('renderAnalyticsTrendDetails', 'renderCustomerActionTabs'), context);
  for (const [status, previous, recent, expected] of [['new','0','90','新增 +90 元'], ['zero_base','0','0','0 元'], ['unavailable',null,'90','—']]) {
    context.payload = { data_quality: { sample_sufficient:true, recent_dates:[], previous_dates:[] }, comparison: { paid_amount: {status, previous, recent, absolute_change:previous === null ? null : recent, relative_change:null} } };
    vm.runInContext('renderAnalyticsTrendDetails(payload)', context);
    assert.equal(model.comparisonItems[0].change, expected);
  }
});
test('oil composition exposes receivable and order count with share', () => {
  let model;
  const context = vm.createContext({ PetrolAnalyticsDonut:{render:(_, value)=>model=value}, palette:['blue'], money:new Intl.NumberFormat('zh-CN'), analyticsFactText:(value, unit)=>`${value} ${unit}` });
  vm.runInContext(section('renderAnalyticsDonut','analyticsChangeText'),context);
  vm.runInContext(`renderAnalyticsDonut({id:'oil'},[{name:'92#',volume_liters:10,receivable_amount:'100.00',orders:2}], 'volume_liters','升','receivable_amount','元')`,context);
  assert.match(model.items[0].detail,/优惠前应收 100.00 元.*2 单/);
  assert.equal(model.items[0].percent,'100.0%');
});
test('payment chart keeps available amounts and updates shares with stable channel identity', () => {
  let model;
  const context = vm.createContext({ PetrolAnalyticsDonut:{render:(_, value)=>model=value}, palette:['blue','red'], money:new Intl.NumberFormat('zh-CN'), analyticsFactText:String });
  vm.runInContext(section('renderAnalyticsDonut','analyticsChangeText'),context);
  context.rows=[{channel_id:'cash',name:'同名渠道',paid_amount:'90',partial:true},{channel_id:'other',name:'同名渠道',paid_amount:'10'},{channel_id:'missing',paid_amount:null}];
  const render=()=>vm.runInContext("renderAnalyticsDonut({id:'payment'},rows,'paid_amount','元')",context);
  render();assert.equal(model.empty,false);assert.equal(model.total,'100');assert.equal(model.items.length,2);assert.equal(model.items[0].percent,'90.0%');assert.equal(model.items[0].key,'cash');assert.match(model.note,/未填金额未计入/);
  context.rows[0].paid_amount='40';render();assert.equal(model.items[0].percent,'80.0%');assert.equal(model.total,'50');
  context.rows=[{paid_amount:0},{paid_amount:null}];render();assert.equal(model.empty,true);assert.match(model.emptyNote,/均为零/);
  context.rows=[{paid_amount:null},{paid_amount:undefined},{paid_amount:''}];render();assert.equal(model.empty,true);assert.equal(model.items.length,0);assert.match(model.emptyNote,/尚无/);
});
