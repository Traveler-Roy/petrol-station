// Editing ownership matches the backend allowlist. Source references are copies.
export const reportFields = {
  sales: ['sales_price_rows','traffic_92','traffic_95','traffic_0','cumulative_before_92','cumulative_before_95','cumulative_before_0'],
  payment: ['settlements','payment_note','payment_fuel_note','payment_recharge_note','payment_non_oil_note','payment_recharge_receivable','payment_non_oil_receivable','recharge_bonus_total','return_oil_amount','discount_amount','discount_source','discount_evidence','_refunds'],
  handover: ['pumps','price_tiers'],
};
export function salesReferenceRows(document) {
  return document.sales_price_rows ?? (document.price_tiers||[]).map((row,index)=>({
    oil:row.oil,unit_price:row.unit_price,net_liters:row.net_liters,
    report_tier_id:row.report_tier_id||row.report_row_id||`sales-row-${index}`,
    ...('report_previous_volume' in row?{report_previous_volume:row.report_previous_volume}:{}),
  }));
}
export function reportFactDirty(document,baseline,scope) {
  return (reportFields[scope]||[]).some(key=>JSON.stringify(document[key])!==JSON.stringify(baseline[key]));
}
