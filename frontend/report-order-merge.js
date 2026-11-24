import { PetrolStationAPI } from './api.js';
import {decimalSum,decimalDifference} from './report-number.js';
import {mergeChannels,mergeRows,applyMerge,mergeChannelVolumes} from './report-row-merge.js';
const copy=x=>JSON.parse(JSON.stringify(x));
const valid=x=>/^\d+(?:\.\d{1,12})?$/.test(String(x??''))&&String(x).split('.')[0].replace(/^0+/,'').length<=13;
const equal=(a,b)=>decimalDifference(a,b)==='0';
const minus=(a,b)=>decimalDifference(a,b)?.replace(/^\+/,'');
const sum=xs=>xs.length?decimalSum(xs):'0';
const positive=x=>valid(x)&&!equal(x,'0');

// Only attach exact evidence. A handwritten amount is never reverse-engineered.
export function attachOrderSources(document,plan,evidence){
 const all=mergeRows(document,plan.group), claimed=new Set(all.flatMap(r=>(r.report_order_allocations||[]).map(x=>x.id))), byId=new Map(evidence.rows.map(r=>[r.id,r]));
 const entries=[],unavailable=[],wholeRows=[];
 // Consider the entire report, not just the selected rows. Legacy merged rows
 // may share source prices even when their current display prices differ.
 const inferred=all.map(row=>row.report_order_allocations||row.report_order_source_detached?[]:evidence.rows.filter(e=>e.oil===row.oil&&(row.report_merge_sources||[row]).some(r=>equal(r.unit_price,e.unit_price))));
 const owners=new Map();inferred.forEach((rows,index)=>rows.forEach(e=>{if(!owners.has(e.id))owners.set(e.id,new Set());owners.get(e.id).add(index);}));
 for(let n=0;n<plan.rows.length;n++){
  const row=plan.rows[n],index=plan.indices[n];let allocations=row.report_order_allocations;
  const recorded = allocations && row.report_order_binding===evidence.binding && allocations.every(a=>byId.get(a.id)?.oil===row.oil);
  let reason='';
  if(row.report_row_id||positive(row.report_returned_liters))reason='关联泵码或含回罐，请使用整行合并';
  else if(row.report_order_source_detached)reason='已手工调整油品，未绑定来源订单；可使用整行合并';
  else if(allocations){
   if(!recorded)reason='来源订单已变化，请重新核对来源';
   else if(!equal(sum(allocations.map(a=>a.liters)),row.net_liters))reason='已采用人工销量，差额未分配到订单；可保存该销量，或使用整行合并';
  }else{
   const prices=(row.report_merge_sources||[row]).map(r=>r.unit_price);
   const matches=inferred[index];
   if(matches.some(r=>claimed.has(r.id)||owners.get(r.id).size>1)||!matches.length||!equal(sum(matches.map(r=>r.liters)),row.net_liters)||all.some((r,i)=>i!==index&&!r.report_order_source_detached&&r.oil===row.oil&&prices.some(p=>equal(p,r.unit_price))))reason='无法唯一对应原始订单，请使用整行合并';
   else allocations=matches.map(r=>({id:r.id,liters:r.liters}));
  }
  if(recorded || !reason)wholeRows.push(allocations);
  if(!reason&&plan.group==='price_tiers'){
   for(const [channel] of mergeChannels){
    const expected=sum(allocations.filter(a=>byId.get(a.id).channel===channel).map(a=>a.liters));
    if(!equal(expected,row.report_channels?.[channel]))reason='渠道已人工分配或未确认，请使用整行合并';
   }
  }
  if(reason){unavailable.push({index,price:row.unit_price,reason});continue;}
  for(const allocation of allocations)entries.push({...copy(byId.get(allocation.id)),key:index+':'+allocation.id,index,available:allocation.liters});
 }
 const wholeAllocations=wholeRows.length===plan.rows.length?collapse(wholeRows.flat()):null;
 return {...plan,wholeAllocations,orderEvidence:copy(evidence),orderEntries:entries,orderUnavailable:unavailable};
}

export function sourceSelection(plan,items){
 const known=new Map((plan.orderEntries||[]).map(e=>[e.key,e]));const seen=new Set();
 const selected=items.filter(i=>i.selected).map(i=>{
  const source=known.get(i.key);
  if(!source||seen.has(i.key))throw Error('来源选择已变化，请重新打开窗口。');seen.add(i.key);
  if(!positive(i.take)||!valid(i.adopted)||minus(source.available,i.take)?.startsWith('-'))throw Error('移入升数须大于0且不超过可用升数；采用升数须为非负数字。');
  return {...source,take:String(i.take),adopted:String(i.adopted)};
 });
 if(!selected.length)throw Error('请至少勾选一笔订单。');
 if(selected.length>10000)throw Error('一次最多采用10000条来源，请分批处理。');
 return {selected,taken:sum(selected.map(x=>x.take)),net:sum(selected.map(x=>x.adopted)),channels:Object.fromEntries(mergeChannels.map(([c])=>[c,sum(selected.filter(x=>x.channel===c).map(x=>x.adopted))]))};
}

// Carry previous channel prices only for the volume included in this merge.
export function suggestedChannelPrices(plan, selectedOrders, rowVolumes) {
 const prices = {};
 if (plan.group !== 'price_tiers') return prices;
 for (const [key] of mergeChannels) {
  const indices = selectedOrders && new Set(selectedOrders.filter(e => e.channel === key && positive(e.adopted)).map(e => e.index));
  const rows = plan.rows.filter((row, i) => {
   if (indices) return indices.has(plan.indices[i]);
   return positive(row.report_channels?.[key]) && (!rowVolumes || positive(rowVolumes[i]));
  });
  if (!rows.some(row => row.report_channel_prices?.[key] != null)) continue;
  const effective = rows.map(row => row.report_channel_prices?.[key] ?? row.unit_price);
  prices[key] = effective.every(price => equal(price, effective[0])) ? effective[0] : null;
 }
 return prices;
}

export function resolveMergePricing(plan, defaultPrice, channels, channelPrices, net, suggested) {
 const price=String(defaultPrice??'').trim();
 if (price && !valid(price)) throw Error('请输入有效的合并后单价。');
 if (plan.group !== 'price_tiers') {
  if (!price) throw Error('请填写采用单价。');
  return {price, overrides:{}};
 }
 const overrides={}, weighted=[];
 for (const [key, label] of mergeChannels) {
  const liters=String(channels?.[key]??'').trim();
  if (!positive(liters)) continue;
  const value=channelPrices?.[key] ?? suggested[key];
  if (value === null) throw Error(label + '的来源单价不同，请填写合并后的渠道单价。');
  const entered=String(value??'').trim();
  if (entered && !valid(entered)) throw Error(label + '单价须为有效非负数字。');
  if (entered) overrides[key]=entered;
  if (!price && !entered) throw Error('请填写'+label+'单价，或填写默认单价。');
  weighted.push([liters,entered]);
 }
 if (price) return {price,overrides};
 if (!weighted.length || !equal(sum(weighted.map(([liters])=>liters)),net)) {
  throw Error('渠道销量须与采用升数一致才能按渠道单价计算，或填写默认单价。');
 }
 // Every entered value has at most 12 fractional digits. Round the weighted
 // unit price once to the precision accepted by the saved report.
 const scale=BigInt(1000000000000);
 const scaled=value=>{
  const [whole,fraction='']=String(value).split('.');
  return BigInt(whole+fraction.padEnd(12,'0'));
 };
 const numerator=weighted.reduce((total,[liters,unitPrice])=>total+scaled(liters)*scaled(unitPrice),BigInt(0));
 const denominator=scaled(net);
 const result=(numerator*BigInt(2)+denominator)/(denominator*BigInt(2));
 const fraction=(result%scale).toString().padStart(12,'0').replace(/0+$/,'');
 return {price:String(result/scale)+(fraction?'.'+fraction:''),overrides};
}

export function applyDetailedMerge(document,plan,price,channels,previous,details){
 if(!details)return applyMerge(document,plan,price,channels,previous);
 if(details.kind==='rows'){
  if(details.values.length!==plan.rows.length||details.values.some(x=>!valid(x)))throw Error('每行采用升数须为有效非负数字。');
  const net=sum(details.values);
  const pricing=resolveMergePricing(plan,price,channels,details.channelPrices,net,suggestedChannelPrices(plan,undefined,details.values));
  const next=applyMerge(document,{...plan,net},pricing.price,channels,previous),row=next[plan.group][plan.indices[0]];
  if(Object.keys(pricing.overrides).length)row.report_channel_prices=pricing.overrides;
  row.report_merge_adjustment={taken:plan.net,adopted:net,note:String(details.note||'').slice(0,500)};
  // Keep the known order quantities even when the adopted row volumes are corrected.
  if(plan.wholeAllocations?.length){
   row.report_order_allocations=copy(plan.wholeAllocations);
   row.report_order_binding=plan.orderEvidence.binding;
  }
  return next;
 }
 if(details.kind!=='orders')throw Error('合并方式无效。');
 if(JSON.stringify([mergeRows(document,plan.group),plan.group==='price_tiers'?document.pumps:null])!==plan.fingerprint)throw Error('表格已变化，请关闭窗口并重新选择。');
 const chosen=sourceSelection(plan,details.items),all=mergeRows(document,plan.group);
 const pricing=resolveMergePricing(plan,price,channels,details.channelPrices,chosen.net,suggestedChannelPrices(plan,chosen.selected));
 price=pricing.price;
 const next=copy(document),selected=new Map(chosen.selected.map(e=>[e.key,e])),touched=new Set(chosen.selected.map(e=>e.index));
 const merged={oil:plan.oil,unit_price:String(price).trim(),net_liters:chosen.net,report_tier_id:'merge-'+PetrolStationAPI.newSaveRequestId(),
  report_order_allocations:collapse(chosen.selected.map(e=>({id:e.id,liters:e.adopted}))),report_order_binding:plan.orderEvidence.binding,
  report_merge_adjustment:{taken:chosen.taken,adopted:chosen.net,note:String(details.note||'').slice(0,500)}};
 if(plan.group==='price_tiers'){
  merged.report_channels=mergeChannelVolumes(channels);
  if(Object.keys(pricing.overrides).length)merged.report_channel_prices=pricing.overrides;
 }
 let before=[];const consumed=[];
 const rows=all.flatMap((r,index)=>{
  if(!touched.has(index))return [copy(r)];
  const entries=plan.orderEntries.filter(e=>e.index===index),rest=entries.map(e=>({...e,remaining:minus(e.available,selected.get(e.key)?.take||'0')})).filter(e=>positive(e.remaining));
  if(!rest.length){before.push(previous?.[plan.indices.indexOf(index)]??r.report_previous_volume);consumed.push(...(r.report_merge_sources||[{id:r.report_tier_id||'',unit_price:r.unit_price,net_liters:r.net_liters}]));return [];}
  return [{...copy(r),net_liters:sum(rest.map(e=>e.remaining)),report_order_allocations:collapse(rest.map(e=>({id:e.id,liters:e.remaining}))),report_order_binding:plan.orderEvidence.binding,
    ...(plan.group==='price_tiers'?{report_channels:Object.fromEntries(mergeChannels.map(([c])=>[c,sum(rest.filter(e=>e.channel===c).map(e=>e.remaining))]))}:{})}];
 });
 if(rows.some(r=>r.oil===plan.oil&&equal(r.unit_price,price)))throw Error('该目标单价仍有未选中的销量，请选择其他采用单价或一并移入剩余订单。');
 if(plan.group==='sales_price_rows')merged.report_previous_volume=before.length?(before.every(valid)?sum(before):null):'0';
 // One-row extraction needs no synthetic merge source; previous values stay with remainder.
 if(consumed.length>1000)throw Error('合并价档来源超过1000行，请分批处理。');
 if(consumed.length)merged.report_merge_sources=consumed;
 const first=Math.min(...touched),position=all.slice(0,first).filter(r=>rows.some(x=>x.report_tier_id===r.report_tier_id)).length;
 rows.splice(position,0,merged);next[plan.group]=rows;return next;
}
function collapse(entries){const groups=new Map();for(const e of entries)groups.set(e.id,decimalSum([groups.get(e.id)||'0',e.liters]));return [...groups].map(([id,liters])=>({id,liters}));}
