import { decimalSum, decimalDifference } from './report-number.js';

const valid=value=>{const match=String(value??'').match(/^(\d+)(?:\.(\d{1,12}))?$/);return Boolean(match&&match[1].replace(/^0+/,'').length<=13);};

// Plan against today's editor document, never the old DOM subtotal. A linked
// row shares a gross/return basis; independent physical readings stay separate.
export function planNetAlignment(document,action) {
  const tiers=document?.price_tiers||[];
  const index=action.report_row_id?tiers.findIndex(row=>row.report_row_id===action.report_row_id)
    :action.report_tier_id?tiers.findIndex(row=>row.report_tier_id===action.report_tier_id):action.index;
  const tier=tiers[index];
  if(!tier)return {error:'价档行已变化，请重新读取后再对齐。'};
  const values=['cash','member','bank','third_party'].map(key=>tier.report_channels?.[key]).filter(value=>value!=null&&String(value).trim()!=='');
  if(!values.length)return {error:'请先填写至少一项渠道升数。'};
  if(values.some(value=>!valid(value)))return {changed:true,error:'渠道升数格式不正确，请先修正。'};
  const net=decimalSum(values);
  if(!valid(net))return {net,changed:true,error:'渠道合计超出允许的数值范围。'};
  let pumpIndex=-1,gross=null,current=tier.net_liters;
  if(tier.report_row_id){
    const matches=(document.pumps||[]).map((row,index)=>({row,index})).filter(item=>item.row.report_row_id===tier.report_row_id);
    if(matches.length!==1||matches[0].row.oil!==tier.oil)return {net,changed:true,error:'对应的价档走字记录已变化，请重新读取。'};
    const pump=matches[0].row;pumpIndex=matches[0].index;
    if(!valid(pump.returned_liters))return {net,changed:true,error:'请先确认本价档回罐升数（无回罐填0），再对齐。'};
    gross=decimalSum([net,pump.returned_liters]);
    if(!valid(gross))return {net,changed:true,error:'对齐后的走字数超出允许范围。'};
    current=decimalDifference(pump.gross_liters,pump.returned_liters)?.replace(/^\+/,'');
  }
  return {index,net,pumpIndex,gross,changed:decimalDifference(net,current)!=='0'};
}
