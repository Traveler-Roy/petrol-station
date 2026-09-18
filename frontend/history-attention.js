const { createApp } = window.PetrolVue || {};
const HistoryAttention = {
  data() { return { model: null }; },
  methods: { render(model) { this.model = model || null; } },
  template: `<div v-if="model && model.empty" class="empty-state"><strong>没有待处理事项</strong><span>订单、班报和补充数据的核对结果正常。</span></div><article v-else v-for="item in (model && model.items) || []" :key="item.title + item.detail" class="history-attention-row"><strong>{{ item.title }}</strong><span>{{ item.detail }}</span></article>`,
};
let mounted = false;
let app = null;
function mountHistoryAttention() { const mount = document.getElementById("history-attention-app"); if (!mount || mounted || !createApp) return; app = createApp(HistoryAttention).mount(mount); mounted = true; }
window.PetrolHistoryAttention = { render(model) { mountHistoryAttention(); if (app) app.render(model); } };
mountHistoryAttention();
