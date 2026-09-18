const { createApp } = window.PetrolVue || {};

const ShiftReportPanel = {
  props: ["model"],
  template: `
    <section v-if="model.empty" class="module-card empty-state shift-report-empty"><strong>待上传综合班报表</strong><span>请使用“上传综合班报”选择班报文件；导入后这里展示逐枪泵码、双口径汇总与自动对账。</span><button id="shift-upload-trigger" class="secondary-button" type="button">上传综合班报</button></section>
    <template v-else>
      <div id="shift-feedback" class="shift-feedback" role="status" aria-live="polite"></div>
      <section class="module-card shift-hero"><div class="shift-hero-main"><span class="shift-hero-label">班次</span><strong class="shift-hero-title">{{ model.shiftLabel }}</strong><span class="shift-hero-time">{{ model.shiftTime }}</span></div><div class="shift-hero-meta"><div><span>来源文件</span><strong>{{ model.filename }}</strong></div><div><span>抬头站名</span><strong>{{ model.stationName }}</strong></div></div><div class="shift-hero-status shift-confirm-cell"><template v-if="model.confirmed"><span class="confirm-badge confirmed large">已确认</span><span v-if="model.confirmedBy" class="shift-confirmer">确认人：{{ model.confirmedBy }}</span></template><template v-else><span class="confirm-badge pending large">未确认</span><input id="shift-confirm-by" type="text" placeholder="确认人（可留空）"><button id="confirm-shift-report" class="primary-button" type="button">确认班报</button></template></div></section>
      <section v-if="model.warnings.length" class="module-card shift-warnings"><div class="panel-heading"><h2>班报告警</h2></div><ul><li v-for="warning in model.warnings" :key="warning">{{ warning }}</li></ul></section>
      <section class="module-card"><div class="panel-heading"><h2>逐枪泵码表</h2><span>来自油机综合班报表；漏传油量大于 0 的枪号已标红</span></div><div class="shift-table-scroll" v-html="model.gunTable"></div></section>
      <section class="module-card"><div class="panel-heading"><h2>销量双口径汇总</h2><span>{{ model.caliberNote }}</span></div><div class="caliber-cards"><div v-for="card in model.cards" :key="card.label" class="caliber-metric"><span>{{ card.label }}</span><strong>{{ card.value }}</strong></div></div></section>
      <section class="module-card"><div class="panel-heading"><h2>自动对账</h2><span>订单口径与油机班报口径自动比对</span></div><div id="shift-reconciliation-list" class="reconciliation-list"></div></section>
      <section class="module-card"><div class="panel-heading"><h2>分油品统计</h2><span>来自班报「油品销售统计表」区块</span></div><div class="shift-table-scroll" v-html="model.oilTable"></div></section>
    </template>
  `,
};

let record = null;

function dispose() {
  if (window.PetrolReconciliationList && typeof window.PetrolReconciliationList.dispose === "function") {
    window.PetrolReconciliationList.dispose("shift-reconciliation-list");
  }
  if (record && record.target.isConnected && record.target.__vue_app__ === record.app) record.app.unmount();
  record = null;
}

window.PetrolShiftReportPanel = {
  render(model) {
    const target = document.getElementById("shift-report-panel");
    if (!target || !createApp) return false;
    dispose();
    target.textContent = "";
    const app = createApp(ShiftReportPanel, { model });
    record = { target, app };
    app.mount(target);
    return true;
  },
  dispose,
};
