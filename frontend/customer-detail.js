import { reactive } from "vue";
import { CustomerProfile } from "./customer-profile.js";
import { CustomerRecommendation } from "./customer-recommendation.js";
import { CustomerRfm } from "./customer-rfm.js";
import { CustomerTrend } from "./customer-trend.js";
import { CustomerFollowupSummary } from "./customer-followup-summary.js";
import { CustomerFollowupHistory } from "./customer-followup-history.js";
import { DetailRows, ScoreNote } from "./customer-detail-data.js";

// This state belongs to the customer page. Requests only publish data; Vue owns
// the entire detail tree, including loading, failures and disclosure lifecycle.
export const customerDetail = reactive({ detail: null, title: "选择客户查看详情", note: "客户身份、RFM 指标和跟进摘要会显示在这里。" });
const money = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });
const number = value => money.format(Number(value || 0));
const labels = { followup: "电话/到店跟进", reminder: "设置提醒", postpone: "暂缓跟进" };
export const CustomerDetail = {
  components: { CustomerProfile, CustomerRecommendation, CustomerRfm, CustomerTrend, CustomerFollowupSummary, CustomerFollowupHistory, DetailRows, ScoreNote },
  setup: () => ({ state: customerDetail }),
  computed: {
    detail() { return this.state.detail; },
    contacts() { return [["手机号", this.detail.phone], ["加油卡号", this.detail.card], ["车牌号", this.detail.plate]].map(([label, value]) => ({ label, value: value || "—" })); },
    stats() { const d = this.detail; return [["首次消费", d.first_business_date || "—"], ["最近消费", d.last_business_date || "—"], ["累计订单", `${Number(d.orders || 0)} 单`], ["累计实收", `${number(d.fuel_paid_amount)} 元`], ["累计升数", `${number(d.volume_liters)} 升`], ["平均客单", `${number(d.average_ticket)} 元`], ["常用支付", d.favorite_payment || "—"]].map(([label, value]) => ({ label, value })); },
    rfm() { const d = this.detail, r = d.rfm; return r?.code ? { available: true, items: [
      { key: "R", score: Number(r.r || 0), label: "最近消费", fact: `${Number(d.customer_intelligence?.recency_days || 0)} 天前` },
      { key: "F", score: Number(r.f || 0), label: "消费频率", fact: `${Number(d.orders || 0)} 笔` },
      { key: "M", score: Number(r.m || 0), label: "消费金额", fact: `${number(d.fuel_paid_amount)} 元` },
    ] } : { available: false }; },
    trend() { const rows = this.detail.consumption_series || []; const max = Math.max(...rows.map(row => Number(row.paid_amount || 0)), 1); const first = rows[0] || {}; return {
      items: rows.map(row => ({ date: String(row.business_date || "").slice(5), visits: Number(row.order_count || 0), amountText: number(row.paid_amount), height: Math.max(6, Number(row.paid_amount || 0) / max * 74) })),
      singleSummary: `${first.business_date || "最近一次"} 到站 ${Number(first.order_count || 0)} 次，消费 ${number(first.paid_amount)} 元。当前仅有一次消费记录，不绘制趋势。`,
    }; },
    followups() { return (this.detail.followups || []).map((item, index) => ({ key: `${item.created_at || ""}-${index}`, label: labels[item.action_type] || "跟进记录", createdAt: item.created_at || "—", note: item.note || (item.reminder_at ? `提醒时间：${String(item.reminder_at).replace("T", " ")}` : "未填写补充说明") })); },
    latest() { const item = (this.detail.followups || [])[0]; return item ? { hasFollowup: true, label: ({ followup: "跟进", reminder: "提醒", postpone: "暂缓" })[item.action_type] || "跟进", createdAt: item.created_at || "时间未记录", note: item.note || (item.reminder_at ? `提醒时间 ${String(item.reminder_at).replace("T", " ")}` : "未填写补充说明") } : { hasFollowup: false }; },
  },
  template: `<template v-if="detail"><CustomerProfile :detail="detail"/><CustomerRecommendation :detail="detail"/><CustomerRfm :model="rfm"/><CustomerFollowupSummary :model="latest"/>
    <details :key="detail.customer_key || detail.customer_id" class="customer-expanded-details"><summary>查看完整消费与跟进详情</summary><div class="customer-expanded-content">
      <DetailRows title="完整身份信息" :rows="contacts" class-name="customer-contact-card"/><CustomerTrend :model="trend"/><DetailRows title="关键数据" :rows="stats" class-name="customer-key-data"/>
      <ScoreNote :text="detail.rfm_reason || 'R、F、M 为本站客户范围内的相对五档评分。'"/><CustomerFollowupHistory :items="followups"/>
    </div></details></template><div v-else class="analytics-customer-empty empty-state"><strong>{{ state.title }}</strong><span>{{ state.note }}</span></div>`,
};
