import { uiActionMixin } from "./ui-actions.js";
function maskPhone(value) { const text = String(value || "").trim(); return /^\d{11}$/.test(text) ? `${text.slice(0, 3)}****${text.slice(-4)}` : text; }
export const CustomerProfile = {
  mixins: [uiActionMixin],
  props: ["detail"],
  methods: { maskPhone },
  template: `<header class="customer-profile-header"><div class="customer-profile-identity"><div class="customer-profile-title"><h2>{{ detail.customer_id || '未命名客户' }}</h2><span class="analytics-segment-chip">{{ detail.rfm_segment_label || '分群待判断' }}</span></div><p><span>{{ maskPhone(detail.phone) || '手机号未记录' }}</span><span>{{ detail.favorite_oil ? '常购 ' + detail.favorite_oil : '油品偏好待判断' }}</span></p><details><summary>查看车牌</summary><span>{{ detail.plate || '车牌未记录' }}</span></details><small>最近到站：{{ detail.last_business_date || '—' }}</small></div><div class="customer-profile-actions"><button type="button" class="primary-button" data-customer-operation="followup" @click="runAction($event)">记录跟进</button><button type="button" class="secondary-button" data-customer-operation="reminder" @click="runAction($event)">设置提醒</button><button type="button" class="secondary-button" data-customer-operation="postpone" @click="runAction($event)">暂缓跟进</button></div></header>`,
};
