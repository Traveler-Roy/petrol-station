import test from 'node:test';
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {prepareMerge} from '../frontend/report-row-merge.js';
import {attachOrderSources,applyDetailedMerge} from '../frontend/report-order-merge.js';
globalThis.crypto ||= webcrypto;
const channels={cash:'0',member:'30',bank:'0',third_party:'0'};
const source=(id,liters,price='7.74')=>({id:id.repeat(64),liters,paid:'10',unit_price:price,oil:'92#',channel:'member',payment_method:'个人储值卡支付',discounts:{优惠券优惠:'10'}});
const evidence={binding:'f'.repeat(64),rows:[source('a','10'),source('b','20'),source('c','5','7.75')]};
const doc=()=>({sales_price_rows:[{oil:'92#',unit_price:'7.74',net_liters:'30',report_tier_id:'a',report_previous_volume:'9'},{oil:'92#',unit_price:'7.75',net_liters:'5',report_tier_id:'b',report_previous_volume:'4'}],price_tiers:[{oil:'92#',unit_price:'7.74',net_liters:'30',report_tier_id:'a',report_channels:channels},{oil:'92#',unit_price:'7.75',net_liters:'5',report_tier_id:'b',report_channels:{...channels,member:'5'}}],pumps:[],settlements:[{fuel_sales:'100'}]});
const plan=(d,g='sales_price_rows')=>attachOrderSources(d,prepareMerge(d,g,[0,1]),evidence);
const selection=(p,fn)=>({kind:'orders',items:p.orderEntries.map(e=>({key:e.key,selected:fn(e),take:e.available,adopted:e.available}))});
test('partial extraction keeps residual, previous quantity, source allocations and other report intact',()=>{const d=doc(),p=plan(d),details=selection(p,e=>e.id===evidence.rows[0].id);details.items[0].take='4';details.items[0].adopted='4.1';const n=applyDetailedMerge(d,p,'7.79',{},['9','4'],details);assert.equal(n.sales_price_rows[0].net_liters,'4.1');assert.equal(n.sales_price_rows[0].report_previous_volume,'0');assert.equal(n.sales_price_rows[1].net_liters,'26');assert.equal(n.sales_price_rows[1].report_previous_volume,'9');assert.equal(n.sales_price_rows[1].report_order_allocations[0].liters,'6');assert.deepEqual(n.price_tiers,d.price_tiers);assert.deepEqual(n.settlements,d.settlements);assert.equal(d.sales_price_rows[0].net_liters,'30');
 const nextPlan=attachOrderSources(n,prepareMerge(n,'sales_price_rows',[0,1],true),evidence);assert.equal(nextPlan.orderEntries.length,3);assert.equal(nextPlan.orderUnavailable.length,0);
});
test('all selected orders merge exactly with channel edits and immutable actual receipts',()=>{const d=doc(),p=plan(d,'price_tiers'),details=selection(p,()=>true);const n=applyDetailedMerge(d,p,'7.79',{...channels,member:'35'},[],details);assert.equal(n.price_tiers.length,1);assert.equal(n.price_tiers[0].net_liters,'35');assert.equal(n.price_tiers[0].report_order_allocations.length,3);assert.deepEqual(n.sales_price_rows,d.sales_price_rows);assert.deepEqual(n.settlements,d.settlements);});
test('imbalance is retained while over-allocation, stale state and collisions are rejected',()=>{const d=doc(),p=plan(d,'price_tiers'),details=selection(p,e=>e.id===evidence.rows[0].id);details.items[0].take='11';assert.throws(()=>applyDetailedMerge(d,p,'7.79',channels,[],details),/不超过/);details.items[0].take='10';const row=applyDetailedMerge(d,p,'7.79',{...channels,bank:''},[],details).price_tiers[0];assert.equal(row.net_liters,'10');assert.equal(row.report_channels.member,'30');assert.equal(row.report_channels.bank,null);assert.throws(()=>applyDetailedMerge(d,p,'7.74',{...channels,member:'10'},[],details),/仍有未选中/);d.price_tiers[0].net_liters='31';assert.throws(()=>applyDetailedMerge(d,p,'7.79',channels,[],details),/已变化/);});
test('manual mismatch and linked pumps never guessed into order allocations',()=>{const d=doc();d.sales_price_rows[0].net_liters='31';assert.equal(plan(d).orderUnavailable.length,1);d.price_tiers[0].report_row_id='p';d.pumps=[{oil:'92#',report_row_id:'p',gross_liters:'30',returned_liters:'0'}];assert.equal(plan(d,'price_tiers').orderUnavailable.length,1);});
test('whole-row corrections preserve pump return and audit totals',()=>{const d=doc();const p=prepareMerge(d,'price_tiers',[0,1]);const n=applyDetailedMerge(d,p,'7.79',{...channels,member:'36'},[],{kind:'rows',values:['31','5'],note:'凭证核对'});assert.equal(n.price_tiers[0].net_liters,'36');assert.equal(n.price_tiers[0].report_merge_adjustment.taken,'35');assert.equal(n.price_tiers[0].report_merge_adjustment.adopted,'36');});
test('saved allocations cannot masquerade as another oil after manual oil change',()=>{
 const d=doc();d.sales_price_rows[0]={...d.sales_price_rows[0],oil:'95#',report_order_allocations:[{id:evidence.rows[0].id,liters:'10'},{id:evidence.rows[1].id,liters:'20'}],report_order_binding:evidence.binding};
 const p=attachOrderSources(d,prepareMerge(d,'sales_price_rows',[0],true),evidence);
 assert.equal(p.orderEntries.length,0);assert.equal(p.orderUnavailable.length,1);
});
test('overlapping old merged provenance cannot allocate the same original orders twice',()=>{
 const d=doc();d.sales_price_rows=[{oil:'92#',unit_price:'7.79',net_liters:'30',report_tier_id:'x',report_merge_sources:[{unit_price:'7.74',net_liters:'30'}]},{oil:'92#',unit_price:'7.80',net_liters:'30',report_tier_id:'y',report_merge_sources:[{unit_price:'7.74',net_liters:'30'}]}];
 const p=plan(d);assert.equal(p.orderEntries.length,0);assert.equal(p.orderUnavailable.length,2);
});
test('an unrelated incomplete tier does not block selecting valid source orders',()=>{
 const d=doc();d.sales_price_rows.push({oil:'92#',unit_price:'8',net_liters:null,report_tier_id:'manual'});
 const p=attachOrderSources(d,prepareMerge(d,'sales_price_rows',[0,1,2],true),evidence);
 assert.equal(p.orderEntries.length,3);assert.equal(p.orderUnavailable.length,1);
 const n=applyDetailedMerge(d,p,'7.79',{},[],selection(p,()=>true));assert.equal(n.sales_price_rows[0].net_liters,'35');assert.equal(n.sales_price_rows[1].net_liters,null);
});

test('partial transfers carry only the chosen channel price and preserve residual prices',()=>{
 const d=doc();
 d.price_tiers[0].report_channel_prices={member:'8.01'};
 const p=plan(d,'price_tiers'), details=selection(p,e=>e.id===evidence.rows[0].id);
 const moved={...channels,member:'10'};
 const merge=()=>applyDetailedMerge(d,p,'7.79',moved,[],details);
 assert.equal(merge().price_tiers[0].report_channel_prices.member,'8.01');
 details.channelPrices={member:'0'};
 const result=merge();
 assert.equal(result.price_tiers[0].report_channel_prices.member,'0');
 assert.equal(result.price_tiers[1].report_channel_prices.member,'8.01');
 assert.deepEqual(result.sales_price_rows,d.sales_price_rows);
 details.channelPrices.member='-2';
 assert.throws(merge,/IC卡单价/);
 const whole={kind:'rows',values:['30','5']};
 assert.throws(()=>applyDetailedMerge(d,p,'7.79',{...channels,member:'35'},[],whole),/来源单价不同/);
});


test('whole-row volume correction preserves traced orders at their previous quantities',()=>{
 const d=doc(),p=plan(d,'price_tiers');
 const next=applyDetailedMerge(d,p,'7.79',{...channels,member:'35.04'},[],{kind:'rows',values:['30.04','5']});
 const tier=next.price_tiers[0];
 assert.equal(tier.net_liters,'35.04');
 assert.deepEqual(tier.report_order_allocations,evidence.rows.map(e=>({id:e.id,liters:e.liters})));
 assert.deepEqual(next.sales_price_rows,d.sales_price_rows);
 const reopened=attachOrderSources(next,prepareMerge(next,'price_tiers',[0],true),evidence);
 assert.match(reopened.orderUnavailable[0].reason,/差额未分配到订单/);
});

test('editing oil detaches orders even if the new oil has the same price and liters',async()=>{
 const {reportFactMethods}=await import('../frontend/report-fact-entry.js');
 const editor={document:doc(),baseline:true};
 editor.document.sales_price_rows[0].report_order_binding=evidence.binding;
 editor.document.sales_price_rows[0].report_order_allocations=[{id:evidence.rows[0].id,liters:'30'}];
 const old=editor.document;
 assert.ok(reportFactMethods.applyCell.call(editor,{group:'sales_price_rows',field:'oil',index:0},'95#'));
 const changed=editor.document;
 assert.deepEqual(changed.price_tiers,old.price_tiers);
 assert.ok(changed.sales_price_rows[0].report_order_source_detached);
 assert.equal(changed.sales_price_rows[0].report_order_allocations,undefined);
 const p=attachOrderSources(changed,prepareMerge(changed,'sales_price_rows',[0],true),
   {binding:evidence.binding,rows:[{...source('e','30'),oil:'95#'}]});
 assert.equal(p.orderEntries.length,0);
 assert.match(p.orderUnavailable[0].reason,/已手工调整油品/);
 assert.ok(old.sales_price_rows[0].report_order_allocations);
});

test('whole-row and order merges can price a fully allocated tier without a default price',()=>{
 const d=doc();
 const p=plan(d,'price_tiers');
 const split={cash:'5',member:'30',bank:'0',third_party:'0'};
 const overrides={cash:'7.7',member:'8.4'};
 const whole={kind:'rows',values:['30','5'],channelPrices:overrides};
 for(const details of [whole,{...selection(p,()=>true),channelPrices:overrides}]){
   const row=applyDetailedMerge(d,p,'',split,[],details).price_tiers[0];
   assert.equal(row.unit_price,'8.3');
   assert.deepEqual(row.report_channel_prices,overrides);
 }
 assert.throws(()=>applyDetailedMerge(d,p,'',{...split,cash:'4'},[],whole),/渠道销量须与采用升数一致/);
});
