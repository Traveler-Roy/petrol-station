const { createApp } = window.PetrolVue || {};
const HistorySources = {
  data() { return { model: null }; },
  methods: { render(model) { this.model = model || null; } },
  template: `<div v-if="model && model.empty" class="empty-state"><strong>没有来源文件记录</strong><span>该业务日尚未保存可追溯的导入批次。</span></div><article v-else v-for="item in (model && model.items) || []" :key="item.id" class="history-source-row"><div><span class="kind-badge" :class="item.shift ? 'shift-report' : 'order'">{{ item.shift ? '班报' : '订单' }}</span><strong>{{ item.name }}</strong><span>{{ item.meta }}</span></div><button type="button" class="text-button danger" :data-history-delete-source="item.id">删除错误文件</button></article>`,
};
let mounted = false;
let app = null;
function mountHistorySources() { const mount = document.getElementById("history-sources-app"); if (!mount || mounted || !createApp) return; app = createApp(HistorySources).mount(mount); mounted = true; }
window.PetrolHistorySources = { render(model) { mountHistorySources(); if (app) app.render(model); } };
mountHistorySources();
