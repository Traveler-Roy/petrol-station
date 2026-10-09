import { uiActionMixin } from "./ui-actions.js";

import { reactive } from "vue";
const panelState = reactive({ mode: "loading", rows: [], message: "", visible: true });

export const HistoryPage = {
  mixins: [uiActionMixin],
  data: () => panelState,
  methods: {
    render(rows) { this.rows = Array.isArray(rows) ? rows : []; this.mode = "ready"; this.message = ""; },
    setLoading() { this.mode = "loading"; this.message = ""; },
    setError(message) { this.mode = "error"; this.message = message || "请稍后重试"; },
    setVisible(visible) { this.visible = Boolean(visible); },
  },
  template: `
    <section v-show="visible">
      <div v-if="mode === 'loading'" class="empty-state"><strong>正在加载历史业务日</strong><span>请稍候，正在汇总已保存的业务日。</span></div>
      <div v-else-if="mode === 'error'" class="empty-state"><strong>历史业务日加载失败</strong><span>{{ message }}</span></div>
      <div v-else-if="!rows.length" class="empty-state"><strong>还没有历史业务日</strong><span>完成当天五步工作后，结果会按业务日保存在这里。</span></div>
      <article v-else v-for="row in rows" :key="row.businessDate" class="business-day-row"><div class="business-day-row-main"><strong>{{ row.businessDate }}</strong><span class="status-pill">{{ row.status }}</span></div><div class="business-day-row-metrics">{{ row.metrics }}</div><button type="button" class="secondary-button" :data-history-date="row.businessDate" @click="runAction($event)">查看</button></article>
    </section>
  `,
};
export const PetrolHistoryPage = { render: function(rows) { panelState.rows = Array.isArray(rows) ? rows : []; panelState.mode = "ready"; panelState.message = ""; },
setLoading: function() { panelState.mode = "loading"; panelState.message = ""; },
setError: function(message) { panelState.mode = "error"; panelState.message = message || "请稍后重试"; },
setVisible: function(visible) { panelState.visible = Boolean(visible); }, showList() { panelState.visible = true; }, hideForDetail() { panelState.visible = false; }, resetForStation() { panelState.visible = true; panelState.mode = "loading"; } };
