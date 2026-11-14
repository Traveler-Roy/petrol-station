import { PetrolStationAPI } from './api.js';
import {decimalSum,decimalDifference} from './report-number.js';
import {mergeChannels,mergeRows,applyMerge} from './report-row-merge.js';
const copy=x=>JSON.parse(JSON.stringify(x));
const valid=x=>/^\d+(?:\.\d{1,12})?$/.test(String(x??''))&&String(x).split('.')[0].replace(/^0+/,'').length<=13;
const equal=(a,b)=>decimalDifference(a,b)==='0';
const minus=(a,b)=>decimalDifference(a,b)?.replace(/^\+/,'');
const sum=xs=>xs.length?decimalSum(xs):'0';
const positive=x=>valid(x)&&!equal(x,'0');

// Only attach exact evidence. A handwritten amount is never reverse-engineered.
export function attachOrderSources(document,plan,evidence){
 const all=mergeRows(document,plan.group), claimed=new Set(all.flatMap(r=>(r.report_order_allocations||[]).map(x=>x.id))), byId=new Map(evidence.rows.map(r=>[r.id,r]));
 const entries=[],unavailable=[];
 // Consider the entire report, not just the selected rows. Legacy merged rows
 // may share source prices even when their current display prices differ.
 const inferred=all.map(row=>row.report_order_allocations?[]:evidence.rows.filter(e=>e.oil===row.oil&&(row.report_merge_sources||[row]).some(r=>equal(r.unit_price,e.unit_price))));
 const owners=new Map();inferred.forEach((rows,index)=>rows.forEach(e=>{if(!owners.has(e.id))owners.set(e.id,new Set());owners.get(e.id).add(index);}));
 for(let n=0;n<plan.rows.length;n++){
  const row=plan.rows[n],index=plan.indices[n];let allocations=row.report_order_allocations;
  let reason='';
  if(row.report_row_id||positive(row.report_returned_liters))reason='关联泵码或含回罐，请使用整行合并';
  else if(allocations){
   if(row.report_order_binding!==evidence.binding||allocations.some(a=>!byId.has(a.id)||byId.get(a.id).oil!==row.oil)||!equal(sum(allocations.map(a=>a.liters)),row.net_liters))reason='来源已变化或销量已人工修改，无法自动拆分';
  }else{
   const prices=(row.report_merge_sources||[row]).map(r=>r.unit_price);
   const matches=inferred[index];
   if(matches.some(r=>claimed.has(r.id)||owners.get(r.id).size>1)||!matches.length||!equal(sum(matches.map(r=>r.liters)),row.net_liters)||all.some((r,i)=>i!==index&&r.oil===row.oil&&prices.some(p=>equal(p,r.unit_price))))reason='无法唯一对应原始订单，请使用整行合并';
   else allocations=matches.map(r=>({id:r.id,liters:r.liters}));
  }
  if(!reason&&plan.group==='price_tiers'){
   for(const [channel] of mergeChannels){
    const expected=sum(allocations.filter(a=>byId.get(a.id).channel===channel).map(a=>a.liters));
    if(!equal(expected,row.report_channels?.[channel]))reason='渠道已人工分配或未确认，请使用整行合并';
   }
  }
  if(reason){unavailable.push({index,price:row.unit_price,reason});continue;}
  for(const allocation of allocations)entries.push({...copy(byId.get(allocation.id)),key:index+':'+allocation.id,index,available:allocation.liters});
 }
 return {...plan,orderEvidence:copy(evidence),orderEntries:entries,orderUnavailable:unavailable};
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

export function applyDetailedMerge(document,plan,price,channels,previous,details){
 if(!details)return applyMerge(document,plan,price,channels,previous);
 if(details.kind==='rows'){
  if(details.values.length!==plan.rows.length||details.values.some(x=>!valid(x)))throw Error('每行采用升数须为有效非负数字。');
  const net=sum(details.values),next=applyMerge(document,{...plan,net},price,channels,previous),row=next[plan.group][plan.indices[0]];
  row.report_merge_adjustment={taken:plan.net,adopted:net,note:String(details.note||'').slice(0,500)};
  // Whole-row merges retain allocations only when their quantities remain exact.
  if(details.values.every((v,i)=>equal(v,plan.rows[i].net_liters))&&plan.orderEntries?.length&&!plan.orderUnavailable.length){
   row.report_order_allocations=collapse(plan.orderEntries.map(e=>({id:e.id,liters:e.available})));
   row.report_order_binding=plan.orderEvidence.binding;
  }
  return next;
 }
 if(details.kind!=='orders')throw Error('合并方式无效。');
 if(JSON.stringify([mergeRows(document,plan.group),plan.group==='price_tiers'?document.pumps:null])!==plan.fingerprint)throw Error('表格已变化，请关闭窗口并重新选择。');
 const chosen=sourceSelection(plan,details.items),all=mergeRows(document,plan.group);
 if(!valid(price))throw Error('请输入有效的合并后单价。');
 if(plan.group==='price_tiers'&&(mergeChannels.some(([c])=>!valid(channels[c]))||!equal(sum(mergeChannels.map(([c])=>channels[c])),chosen.net)))throw Error('四个渠道的销量合计必须等于总销量；没有销量的渠道请填0。');
 const next=copy(document),selected=new Map(chosen.selected.map(e=>[e.key,e])),touched=new Set(chosen.selected.map(e=>e.index));
 const merged={oil:plan.oil,unit_price:String(price).trim(),net_liters:chosen.net,report_tier_id:'merge-'+PetrolStationAPI.newSaveRequestId(),
  report_order_allocations:collapse(chosen.selected.map(e=>({id:e.id,liters:e.adopted}))),report_order_binding:plan.orderEvidence.binding,
  report_merge_adjustment:{taken:chosen.taken,adopted:chosen.net,note:String(details.note||'').slice(0,500)}};
 if(plan.group==='price_tiers')merged.report_channels=copy(channels);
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
