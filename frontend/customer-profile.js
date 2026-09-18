const { createApp } = window.PetrolVue || {};
function maskPhone(value) { const text = String(value || "").trim(); return /^\d{11}$/.test(text) ? `${text.slice(0, 3)}****${text.slice(-4)}` : text; }
const CustomerProfile = {
  props: ["detail"],
  methods: { maskPhone },
  template: `<header class="customer-profile-header"><div class="customer-profile-identity"><div class="customer-profile-title"><h2>{{ detail.customer_id || '未命名客户' }}</h2><span class="analytics-segment-chip">{{ detail.rfm_segment_label || '分群待判断' }}</span></div><p><span>{{ maskPhone(detail.phone) || '手机号未记录' }}</span><span>{{ detail.plate || '车牌未记录' }}</span><span>{{ detail.favorite_oil ? '常购 ' + detail.favorite_oil : '油品偏好待判断' }}</span></p><small>最近到站：{{ detail.last_business_date || '—' }}</small></div><div class="customer-profile-actions"><button type="button" class="primary-button" data-customer-operation="followup">记录跟进</button><button type="button" class="secondary-button" data-customer-operation="reminder">设置提醒</button><button type="button" class="secondary-button" data-customer-operation="postpone">暂缓跟进</button></div></header>`,
};
let app = null;
function dispose() { if (app) { app.unmount(); app = null; } }
window.PetrolCustomerProfile = {
  render(detail) {
    const body = document.getElementById("customer-detail-content");
    if (!body || !createApp) return;
    dispose();
    const mount = document.createElement("div");
    mount.className = "customer-profile-vue-mount";
    body.appendChild(mount);
    app = createApp(CustomerProfile, { detail: detail || {} });
    app.mount(mount);
  },
  dispose,
};
