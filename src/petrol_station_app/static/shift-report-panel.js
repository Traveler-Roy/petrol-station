var PetrolShiftReportPanelBundle = (() => {
  // frontend/shift-report-panel.js
  var { createApp } = window.PetrolVue || {};
  var ShiftReportPanel = {
    props: ["model"],
    template: `
    <section v-if="model.empty" class="module-card empty-state shift-report-empty"><strong>\u5F85\u4E0A\u4F20\u7EFC\u5408\u73ED\u62A5\u8868</strong><span>\u8BF7\u4F7F\u7528\u201C\u4E0A\u4F20\u7EFC\u5408\u73ED\u62A5\u201D\u9009\u62E9\u73ED\u62A5\u6587\u4EF6\uFF1B\u5BFC\u5165\u540E\u8FD9\u91CC\u5C55\u793A\u9010\u67AA\u6CF5\u7801\u3001\u53CC\u53E3\u5F84\u6C47\u603B\u4E0E\u81EA\u52A8\u5BF9\u8D26\u3002</span><button id="shift-upload-trigger" class="secondary-button" type="button">\u4E0A\u4F20\u7EFC\u5408\u73ED\u62A5</button></section>
    <template v-else>
      <div id="shift-feedback" class="shift-feedback" role="status" aria-live="polite"></div>
      <section class="module-card shift-hero"><div class="shift-hero-main"><span class="shift-hero-label">\u73ED\u6B21</span><strong class="shift-hero-title">{{ model.shiftLabel }}</strong><span class="shift-hero-time">{{ model.shiftTime }}</span></div><div class="shift-hero-meta"><div><span>\u6765\u6E90\u6587\u4EF6</span><strong>{{ model.filename }}</strong></div><div><span>\u62AC\u5934\u7AD9\u540D</span><strong>{{ model.stationName }}</strong></div></div><div class="shift-hero-status shift-confirm-cell"><template v-if="model.confirmed"><span class="confirm-badge confirmed large">\u5DF2\u786E\u8BA4</span><span v-if="model.confirmedBy" class="shift-confirmer">\u786E\u8BA4\u4EBA\uFF1A{{ model.confirmedBy }}</span></template><template v-else><span class="confirm-badge pending large">\u672A\u786E\u8BA4</span><input id="shift-confirm-by" type="text" placeholder="\u786E\u8BA4\u4EBA\uFF08\u53EF\u7559\u7A7A\uFF09"><button id="confirm-shift-report" class="primary-button" type="button">\u786E\u8BA4\u73ED\u62A5</button></template></div></section>
      <section v-if="model.warnings.length" class="module-card shift-warnings"><div class="panel-heading"><h2>\u73ED\u62A5\u544A\u8B66</h2></div><ul><li v-for="warning in model.warnings" :key="warning">{{ warning }}</li></ul></section>
      <section class="module-card"><div class="panel-heading"><h2>\u9010\u67AA\u6CF5\u7801\u8868</h2><span>\u6765\u81EA\u6CB9\u673A\u7EFC\u5408\u73ED\u62A5\u8868\uFF1B\u6F0F\u4F20\u6CB9\u91CF\u5927\u4E8E 0 \u7684\u67AA\u53F7\u5DF2\u6807\u7EA2</span></div><div class="shift-table-scroll" v-html="model.gunTable"></div></section>
      <section class="module-card"><div class="panel-heading"><h2>\u9500\u91CF\u53CC\u53E3\u5F84\u6C47\u603B</h2><span>{{ model.caliberNote }}</span></div><div class="caliber-cards"><div v-for="card in model.cards" :key="card.label" class="caliber-metric"><span>{{ card.label }}</span><strong>{{ card.value }}</strong></div></div></section>
      <section class="module-card"><div class="panel-heading"><h2>\u81EA\u52A8\u5BF9\u8D26</h2><span>\u8BA2\u5355\u53E3\u5F84\u4E0E\u6CB9\u673A\u73ED\u62A5\u53E3\u5F84\u81EA\u52A8\u6BD4\u5BF9</span></div><div id="shift-reconciliation-list" class="reconciliation-list"></div></section>
      <section class="module-card"><div class="panel-heading"><h2>\u5206\u6CB9\u54C1\u7EDF\u8BA1</h2><span>\u6765\u81EA\u73ED\u62A5\u300C\u6CB9\u54C1\u9500\u552E\u7EDF\u8BA1\u8868\u300D\u533A\u5757</span></div><div class="shift-table-scroll" v-html="model.oilTable"></div></section>
    </template>
  `
  };
  var record = null;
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
    dispose
  };
})();
