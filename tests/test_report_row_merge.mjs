import test from 'node:test';
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {prepareMerge,applyMerge} from '../frontend/report-row-merge.js';
globalThis.crypto ||= webcrypto;
const doc=()=>({sales_price_rows:[{oil:'92#',unit_price:'7.74',net_liters:'0.1',report_tier_id:'a'},{oil:'92#',unit_price:'7.75',net_liters:'0.2',report_tier_id:'b'}],price_tiers:[{oil:'92#',unit_price:'7.74',net_liters:'10',report_tier_id:'c',report_channels:{cash:'4',member:'6',bank:'0',third_party:'0'}},{oil:'92#',unit_price:'7.75',net_liters:'20',report_tier_id:'d',report_channels:{cash:'0',member:'0',bank:'20',third_party:'0'}}],pumps:[],settlements:[{channel_id:'cash',fuel_sales:'999'}]});
test('sales exact decimal merge is isolated, immutable and keeps sources and previous values',()=>{const original=doc(),before=JSON.stringify(original),plan=prepareMerge(original,'sales_price_rows',[1,0]);const next=applyMerge(original,plan,'7.74',{},['2','3']);assert.equal(next.sales_price_rows[0].net_liters,'0.3');assert.equal(next.sales_price_rows[0].report_previous_volume,'5');assert.equal(next.sales_price_rows[0].report_merge_sources.length,2);assert.deepEqual(next.price_tiers,original.price_tiers);assert.deepEqual(next.settlements,original.settlements);assert.equal(JSON.stringify(original),before);});
test('handover defaults sum independently and retains imbalance and rejects stale input and mixed oils',()=>{const original=doc(),plan=prepareMerge(original,'price_tiers',[0,1]);assert.deepEqual(plan.channels,{cash:'4',member:'6',bank:'20',third_party:'0'});assert.equal(applyMerge(original,plan,'7.74',{...plan.channels,cash:'5'}).price_tiers[0].report_channels.cash,'5');assert.throws(()=>applyMerge(original,plan,'7.74',{...plan.channels,cash:'-1'}),/现金销量/);const next=applyMerge(original,plan,'7.74',{cash:'10',member:'20',bank:'0',third_party:'0'});assert.deepEqual(next.sales_price_rows,original.sales_price_rows);assert.deepEqual(next.settlements,original.settlements);original.price_tiers[0].net_liters='12';assert.throws(()=>applyMerge(original,plan,'7.74',plan.channels),/变化/);original.price_tiers[0].oil='95#';assert.throws(()=>prepareMerge(original,'price_tiers',[0,1]),/同一种/);});
test('handing over merged tiers preserves both original pump readings and copies their returns',()=>{
 const original=doc();
 original.price_tiers.forEach((row,index)=>row.report_row_id='p'+index);
 original.pumps=[{oil:'92#',report_row_id:'p0',gross_liters:'12',returned_liters:'2'},{oil:'92#',report_row_id:'p1',gross_liters:'23',returned_liters:'3'}];
 const plan=prepareMerge(original,'price_tiers',[0,1]);
 const next=applyMerge(original,{...plan,net:'28'},'7.74',plan.channels);
 assert.deepEqual(next.pumps,original.pumps);
 assert.equal(next.price_tiers[0].report_row_id,undefined);
 assert.equal(next.price_tiers[0].report_returned_liters,'5');
 assert.equal(next.price_tiers[0].net_liters,'28');
});
test('unknown channels remain unassigned, zero price valid, missing volume rejected',()=>{const original=doc();delete original.price_tiers[0].report_channels;delete original.price_tiers[1].report_channels.third_party;const plan=prepareMerge(original,'price_tiers',[0,1]);assert.equal(plan.channels.cash,'0');assert.equal(plan.channelMissing.cash,1);assert.equal(plan.channelMissing.third_party,2);assert.deepEqual(applyMerge(original,plan,'0',plan.channels).price_tiers[0].report_channels,{cash:'0',member:'0',bank:'20',third_party:null});assert.equal(applyMerge(original,plan,'0',{cash:'30',member:'0',bank:'0',third_party:'0'}).price_tiers[0].unit_price,'0');original.price_tiers[0].net_liters=null;assert.throws(()=>prepareMerge(original,'price_tiers',[0,1]),/补齐/);});
test('confirmed returns stay at original price and are not discarded',()=>{const original=doc();original.return_oil_totals={'92#':'2'};original.price_tiers[0].report_returned_liters='2';original.price_tiers[1].report_returned_liters='0';const plan=prepareMerge(original,'price_tiers',[0,1]);assert.throws(()=>applyMerge(original,plan,'7.75',plan.channels),/原单价/);assert.equal(applyMerge(original,plan,'7.74',plan.channels).price_tiers[0].report_returned_liters,'2');});
test('a target price already on an unselected row requires selecting that row',()=>{const original=doc();original.sales_price_rows.push({oil:'92#',unit_price:'7.76',net_liters:'1',report_tier_id:'e'});const plan=prepareMerge(original,'sales_price_rows',[0,1]);assert.throws(()=>applyMerge(original,plan,'7.76',{},[]),/一并勾选/);});

test('merge works when browser has no randomUUID',()=>{
 const previous=Object.getOwnPropertyDescriptor(globalThis,'crypto');
 try {
  Object.defineProperty(globalThis,'crypto',{value:undefined,configurable:true});
  const original=doc(),plan=prepareMerge(original,'sales_price_rows',[0,1]);
  const a=applyMerge(original,plan,'7.74',{},[]),b=applyMerge(original,plan,'7.74',{},[]);
  assert.equal(a.sales_price_rows[0].net_liters,'0.3');
  assert.notEqual(a.sales_price_rows[0].report_tier_id,b.sales_price_rows[0].report_tier_id);
 } finally { if(previous)Object.defineProperty(globalThis,'crypto',previous);else delete globalThis.crypto; }
});
