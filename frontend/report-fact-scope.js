// Editing ownership matches the backend allowlist. Source references are copies.
export const reportFields = {
  sales: ['sales_price_rows','traffic_92','traffic_95','traffic_0','cumulative_before_92','cumulative_before_95','cumulative_before_0','sales_reference','sales_workbench_origin','sales_follow_handover'],
  payment: ['settlements','payment_note','payment_fuel_note','payment_recharge_note','payment_non_oil_note','payment_recharge_receivable','payment_non_oil_receivable','recharge_bonus_total','payment_recharge_refund','return_oil_amount','discount_amount','discount_source','discount_evidence','_refunds'],
  handover: ['pumps','price_tiers','handover_workbench_origin'],
};
export function salesReferenceRows(document) {
  return document.sales_price_rows ?? (document.price_tiers||[]).map((row,index)=>({
    oil:row.oil,unit_price:row.unit_price,net_liters:row.net_liters,
    report_tier_id:row.report_tier_id||row.report_row_id||`sales-row-${index}`,
    ...(row.report_order_source_detached?{report_order_source_detached:true}:{}),
    ...(row.report_order_allocations?{report_order_allocations:JSON.parse(JSON.stringify(row.report_order_allocations)),report_order_binding:row.report_order_binding}:{}),
    ...(row.report_merge_adjustment?{report_merge_adjustment:JSON.parse(JSON.stringify(row.report_merge_adjustment))}:{}),
    ...(row.report_merge_sources?{report_merge_sources:JSON.parse(JSON.stringify(row.report_merge_sources))}:{}),
    ...('report_previous_volume' in row?{report_previous_volume:row.report_previous_volume}:{}),
  }));
}
export function activePumpIndices(document) {
  const pairs=new Set((document.price_tiers||[]).filter(row=>row.report_row_id).map(row=>JSON.stringify([row.report_row_id,row.oil])));
  const linked=new Set((document.pumps||[]).flatMap((row,index)=>row.report_reference_only!==true&&row.report_row_id&&pairs.has(JSON.stringify([row.report_row_id,row.oil]))?[index]:[]));
  const oils=new Set([...linked].map(index=>document.pumps[index].oil));
  const knownPairs=new Set([...linked].map(index=>JSON.stringify([document.pumps[index].report_row_id,document.pumps[index].oil])));
  for(const row of document.price_tiers||[])if(!knownPairs.has(JSON.stringify([row.report_row_id,row.oil])))oils.delete(row.oil);
  return new Set((document.pumps||[]).flatMap((row,index)=>row.report_reference_only!==true&&(linked.has(index)||!oils.has(row.oil))?[index]:[]));
}
export function reportFactDirty(document,baseline,scope) {
  return (reportFields[scope]||[]).some(key=>{
    if(key==='sales_price_rows' && document.sales_follow_handover && baseline.sales_follow_handover)return false;
    return JSON.stringify(document[key])!==JSON.stringify(baseline[key]);
  });
}
