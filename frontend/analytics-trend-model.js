export const trendMetrics = [
  { key: "paid_amount", label: "销售结算", short: "销售结算", unit: "元" },
  { key: "volume_liters", label: "油品销量", short: "销量", unit: "升" },
  { key: "fuel_order_count", label: "油品订单", short: "订单", unit: "笔" },
];
const decimals = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const integers = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 });

export function formatValue(value, unit) {
  if (value == null || value === "" || !Number.isFinite(Number(value))) return "—";
  return (unit === "笔" ? integers : decimals).format(value);
}

function offsetDate(iso, days) {
  const date = new Date(iso + "T00:00:00Z");
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

export function previousRange(start, end) {
  const days = Math.round((Date.parse(end) - Date.parse(start)) / 86400000) + 1;
  return { current_start: start, current_end: end, previous_start: offsetDate(start, -days), previous_end: offsetDate(start, -1) };
}

export function trendPeriod(payload, range) {
  const end = payload.data_quality.cutoff;
  const monthly = range === "year";
  const week = range === "week";
  const series = monthly ? payload.monthly_series : week ? payload.daily_series : payload.daily_series_30;
  const summary = week ? payload.recent_summary : payload.rolling_30_summary;
  const start = monthly ? series[0].month + "-01" : week ? series[0]?.business_date || end : offsetDate(end, -29);
  const sourceDays = item => Object.keys(item?.completeness?.sources || {});
  const periods = monthly ? series : [summary];
  const recorded = new Set(periods.flatMap(sourceDays));
  const accepted = new Set(periods.flatMap(item => item?.completeness?.accepted_volume_difference_days || []));
  const pending = new Set(periods.flatMap(item => item?.completeness?.unconfirmed_days || []));
  const rows = [];
  if (monthly) {
    for (const item of series) {
      if (item.has_data || sourceDays(item).length) rows.push({ ...item, date: item.month });
    }
  } else {
    const byDate = new Map(series.map(row => [row.business_date, row]));
    const current = payload.current_day_summary;
    for (const day of byDate.keys()) recorded.add(day);
    for (const day of Array.from(week ? byDate.keys() : recorded).sort()) {
      const item = byDate.get(day) || (day === payload.current_business_date ? current : null);
      rows.push({ ...item, date: day });
    }
  }
  const totals = {};
  for (const { key } of trendMetrics) {
    const known = rows.map(row => row[key]).filter(value => value != null && value !== "");
    totals[key] = monthly || week ? (known.length ? known.reduce((sum, value) => sum + Number(value), 0) : null)
      : rows.length ? summary[key] : null;
  }
  const count = week ? rows.length : recorded.size;
  const missing = monthly ? 12 - rows.length : week ? 7 - count : 30 - count;
  const unconfirmed = week ? rows.filter(row => pending.has(row.date)).length : pending.size;
  return { start, end, monthly, count, unconfirmed, accepted: accepted.size, rows, totals, missing };
}
