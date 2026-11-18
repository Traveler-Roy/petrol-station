import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { PetrolAnalyticsUI } from '../frontend/analytics-ui.js';
import { AnalyticsTodaySummary, PetrolAnalyticsToday } from '../frontend/analytics-today-summary.js';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

function controller(){
  const source=fs.readFileSync('frontend/controllers/analysis.js','utf8');
  const pending=[],rendered=[],errors=[];
  const state={day:'2026-10-18',view:'analytics'};
  const context={state,analyticsV2:PetrolAnalyticsUI.createState(),analysisState:{},PetrolAnalyticsUI,
    analyticsActiveView:()=>state.view,PetrolAppBridge:{getBusinessDate:()=>state.day},
    renderAnalyticsLoading:()=>{},analyticsBeginScope:()=>({token:PetrolAnalyticsUI.beginRequest(context.analyticsV2,'overview')}),
    renderAnalyticsOverview:payload=>rendered.push(payload),renderAnalyticsOverviewError:e=>errors.push(e.message),
    analyticsIsAbort:()=>false,fetchJson:url=>new Promise((resolve,reject)=>pending.push({url,resolve,reject}))};
  vm.createContext(context);
  vm.runInContext(source.slice(source.indexOf('export function loadAnalyticsOverview('),source.indexOf('export function loadAnalyticsDashboard(')).replace('export function','function'),context);
  return {context,state,pending,rendered,errors,load:()=>context.loadAnalyticsOverview()};
}

test('dashboard loads the selected date and discards late success and failure from old dates/views',async()=>{
  const c=controller();const old=c.load();assert.match(c.pending[0].url,/business_date=2026-10-18/);
  c.state.day='2026-06-25';const current=c.load();assert.match(c.pending[1].url,/business_date=2026-06-25/);
  c.pending[1].resolve({day:'June'});await current;
  c.pending[0].resolve({day:'October'});await old;
  assert.deepEqual(c.rendered,[{day:'June'}]);
  const stale=c.load();c.state.day='2026-10-18';c.pending[2].reject(new Error('old failure'));await stale;
  assert.deepEqual(c.errors,[]);
  const leaving=c.load();c.state.view='customer-analysis';c.pending[3].resolve({day:'October'});await leaving;
  assert.equal(c.rendered.length,1);
});
test('customer analysis retains its default range; an absent dashboard date never requests latest',async()=>{
  const c=controller();c.state.view='customer-analysis';const p=c.load();
  assert.equal(c.pending[0].url,'/api/analytics/overview');c.pending[0].resolve({});await p;
  c.state.view='analytics';c.state.day='';await c.load();assert.equal(c.pending.length,1);
  assert.match(c.errors[0],/选择业务日/);
});
test('empty selected business day shows its own date instead of a prior-day result or endless loading',async()=>{
  PetrolAnalyticsToday.render({selected_business_date:'2026-06-24',current_business_date:'2026-06-24',current_day_has_orders:false,
    data_quality:{confirmed_day_count:2},current_day_summary:{paid_amount:null,volume_liters:null,metrics:{paid_amount:{value:null}}}});
  let html=await renderToString(createSSRApp(AnalyticsTodaySummary));
  assert.match(html,/所选业务日/);assert.match(html,/2026-06-24/);assert.match(html,/暂无订单业务日/);assert.doesNotMatch(html,/最新有订单业务日/);
  PetrolAnalyticsToday.render({selected_business_date:'2026-06-24',current_business_date:'2026-06-24',current_day_has_orders:false,
    data_quality:{confirmed_day_count:0},current_day_summary:{paid_amount:'12',metrics:{paid_amount:{value:'12'}}}});
  html=await renderToString(createSSRApp(AnalyticsTodaySummary));assert.match(html,/已有资料/);assert.match(html,/12 元/);
});

test('today compares settlement with recharge principal and keeps missing separate from zero', async () => {
  async function render(paid, recharge) {
    PetrolAnalyticsToday.render({
      selected_business_date: '2026-11-04', current_day_has_orders: true,
      current_day_summary: { paid_amount: paid, recharge_amount: recharge, completeness: { complete: false } },
    });
    return renderToString(createSSRApp(AnalyticsTodaySummary));
  }
  const sample = await render('141031.57', '94600.00');
  for (const value of ['235,631.57 元', '59.9%', '40.1%', '资料待核对']) assert.ok(sample.includes(value));
  const partial = await render(null, '0.00');
  assert.match(partial, /已填小计/);
  assert.match(partial, /0\.00 元/);
  assert.doesNotMatch(partial, /day-mix-track/);
  const zero = await render(0, 0);
  assert.match(zero, /两项合计/);
  assert.doesNotMatch(zero, /NaN|day-mix-track/);
  assert.match(await render(0, 100), /100\.0%/);
});
