import assert from 'node:assert/strict';
import test from 'node:test';
import { AnalyticsTodaySummary, PetrolAnalyticsToday } from '../frontend/analytics-today-summary.js';
import { AnalyticsRollingSummary } from '../frontend/analytics-rolling-summary.js';

test('confirmed finance shows missing as a dash and real zero as zero', () => {
  assert.equal(PetrolAnalyticsToday.factText(null, '元'), '—');
  assert.equal(PetrolAnalyticsToday.factText(undefined, '元'), '—');
  assert.equal(PetrolAnalyticsToday.factText('', '元'), '—');
  assert.equal(PetrolAnalyticsToday.factText('0.00', '元'), '0 元');
  const kpis = AnalyticsTodaySummary.computed.kpis.call({summary:{paid_amount:'100.00',net_cash_inflow:'180.00',recharge_amount:'100'}});
  assert.deepEqual(kpis.filter(row=>['销售结算','资金净流入'].includes(row[0])), [['销售结算','100 元'],['资金净流入','180 元']]);
});

test('sales composition requires every component and does not include recharge', () => {
  const compute = AnalyticsTodaySummary.computed.revenueRows;
  assert.deepEqual(compute.call({summary:{fuel_paid_amount:100,store_amount:null,recharge_amount:100}}), []);
  assert.deepEqual(compute.call({summary:{fuel_paid_amount:0,store_amount:0,recharge_amount:100}}), []);
  const rows = compute.call({summary:{fuel_paid_amount:80,store_amount:20,recharge_amount:100}});
  assert.equal(rows.reduce((sum,row)=>sum+row.value,0), 100);
});

test('missing 30-day totals and averages stay missing and zero base shows new', () => {
  const state = {summary:{paid_amount:null,volume_liters:null,average_paid_per_business_day:null,average_volume_per_business_day:null},
    comparison:{paid_amount:{absolute_change:'100',relative_change:null,status:'new'}},dates:['2026-10-08'],hasData:true};
  const metrics = AnalyticsRollingSummary.computed.metrics.call(state);
  assert.equal(metrics[0].value,'—');
  assert.equal(metrics[0].change,'新增');
  assert.equal(AnalyticsRollingSummary.computed.efficiencyMetrics.call(state)[2][1],'—');
});
