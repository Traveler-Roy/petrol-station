import { PetrolStationAPI } from './api.js';
import { decimalSum, decimalDifference } from './report-number.js';
import { salesReferenceRows } from './report-fact-scope.js';
export const mergeChannels = [['cash','现金'],['member','IC卡'],['bank','银行卡'],['third_party','第三方']];
const clone=value=>JSON.parse(JSON.stringify(value));
const valid=value=>/^\d+(?:\.\d{1,12})?$/.test(String(value??'')) && String(value).split('.')[0].replace(/^0+/,'').length<=13;
const sum=values=>values.every(valid)?decimalSum(values):null;
export function mergeChannelVolumes(channels){
  return Object.fromEntries(mergeChannels.map(([key,label])=>{
    const value=String(channels?.[key]??'').trim();
    if(value && !valid(value))throw Error(label+'销量须为有效非负数字。');
    return [key,value||null];
  }));
}
export function mergeRows(document,group){return group==='sales_price_rows'?salesReferenceRows(document):document.price_tiers||[];}
export function prepareMerge(document,group,indices,allowSingle=false){
  if(!['sales_price_rows','price_tiers'].includes(group))throw Error('当前表不支持合并。');
  indices=[...new Set(indices)].sort((a,b)=>a-b);
  const all=mergeRows(document,group),rows=indices.map(i=>{
    const row=all[i];
    if(group!=='price_tiers'||!row?.report_row_id)return row;
    const pump=(document.pumps||[]).find(p=>p.report_row_id===row.report_row_id&&p.oil===row.oil);
    const net=pump?decimalDifference(pump.gross_liters,pump.returned_liters):null;
    return {...row,net_liters:net?.replace(/^\+/,'')??null};
  });
  if(rows.length<(allowSingle?1:2)||rows.some(r=>!r))throw Error('请至少勾选两行。');
  if(new Set(rows.map(r=>r.oil)).size!==1)throw Error('只能合并同一种油品。');
  const net=sum(rows.map(r=>r.net_liters));
  if((net===null||!valid(net))&&!allowSingle)throw Error('请先补齐所选行的销量，再合并。');
  const channels={},channelMissing={};
  for(const [key] of mergeChannels){
    const values=rows.map(row=>row.report_channels?.[key]);
    channels[key]=decimalSum(values)??'';
    channelMissing[key]=values.filter(value=>value==null||value==='').length;
  }
  return {group,indices,rows:clone(rows),fingerprint:JSON.stringify([all,group==='price_tiers'?document.pumps:null]),net,channels,channelMissing,price:'',oil:rows[0].oil};
}
export function applyMerge(document,plan,price,channels,previous){
  if(JSON.stringify([mergeRows(document,plan.group),plan.group==='price_tiers'?document.pumps:null])!==plan.fingerprint)throw Error('表格已变化，请关闭窗口并重新选择。');
  price=String(price).trim();
  if(!valid(price))throw Error('请输入有效的合并后单价。');
  if(mergeRows(document,plan.group).some((r,i)=>!plan.indices.includes(i)&&r.oil===plan.oil&&decimalDifference(r.unit_price,price)==='0'))throw Error('当前表已有该油品、该单价的行，请一并勾选后合并。');
  const next=clone(document),row={oil:plan.oil,unit_price:price,net_liters:plan.net,report_tier_id:'merge-'+PetrolStationAPI.newSaveRequestId()};
  if(plan.rows.some(source=>source.report_order_source_detached))row.report_order_source_detached=true;
  row.report_merge_sources=plan.rows.flatMap(r=>r.report_merge_sources||[{id:r.report_tier_id||r.report_row_id||'',unit_price:r.unit_price,net_liters:r.net_liters}]);
  if(row.report_merge_sources.length>1000)throw Error('合并来源超过1000行，请分开处理。');
  if(plan.group==='price_tiers'){
    row.report_channels=mergeChannelVolumes(channels);
    const pairs=plan.rows.filter(r=>r.report_row_id).map(r=>{
      const matches=(next.pumps||[]).filter(p=>p.report_row_id===r.report_row_id&&p.oil===r.oil);
      if(matches.length!==1)throw Error('关联走字记录已变化，请重新读取。');
      return matches[0];
    });
    const returns=plan.rows.map(r=>r.report_row_id?pairs.find(p=>p.report_row_id===r.report_row_id).returned_liters:(r.report_returned_liters??'0'));
    const returned=sum(returns);
    if(returned===null)throw Error('请先补齐所选行的回罐升数，无回罐填0。');
    if(next.return_oil_totals&&plan.rows.some(r=>Number(r.report_returned_liters)>0&&decimalDifference(r.unit_price,price)!=='0'))throw Error('含已确认回罐的价档须保留其原单价；请修改合并后单价，或取消勾选该行。');
    if(pairs.length){
      const ids=new Set(pairs.map(p=>p.report_row_id));
      next.pumps=(next.pumps||[]).filter(p=>!ids.has(p.report_row_id));
      row.report_row_id=row.report_tier_id;
      next.pumps.push({oil:row.oil,report_row_id:row.report_row_id,gross_liters:decimalSum([plan.net,returned]),returned_liters:returned});
    }
    if(plan.rows.some(r=>'report_returned_liters' in r))row.report_returned_liters=returned;
  }else if(previous?.length){row.report_previous_volume=sum(previous);}
  const selected=new Set(plan.indices);
  next[plan.group]=mergeRows(document,plan.group).flatMap((r,i)=>i===plan.indices[0]?[row]:selected.has(i)?[]:[clone(r)]);
  return next;
}
