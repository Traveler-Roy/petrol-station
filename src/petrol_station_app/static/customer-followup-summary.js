var PetrolCustomerFollowupSummaryBundle = (() => {
  // frontend/customer-followup-summary.js
  var { createApp } = window.PetrolVue || {};
  var CustomerFollowupSummary = {
    props: ["model"],
    template: `
    <section class="customer-followup-summary">
      <strong>\u6700\u8FD1\u8DDF\u8FDB</strong>
      <template v-if="model.hasFollowup">
        <span>{{ model.label }} \xB7 {{ model.createdAt }}</span>
        <p>{{ model.note }}</p>
      </template>
      <span v-else>\u6682\u65E0\u8DDF\u8FDB\u8BB0\u5F55\uFF0C\u53EF\u4F7F\u7528\u4E0A\u65B9\u64CD\u4F5C\u5F00\u59CB\u8BB0\u5F55\u3002</span>
    </section>
  `
  };
  var app = null;
  function dispose() {
    if (app) {
      app.unmount();
      app = null;
    }
  }
  window.PetrolCustomerFollowupSummary = {
    render(items) {
      const body = document.getElementById("customer-detail-content");
      if (!body || !createApp) return;
      dispose();
      const latest = Array.isArray(items) && items.length ? items[0] : null;
      const labels = { followup: "\u8DDF\u8FDB", reminder: "\u63D0\u9192", postpone: "\u6682\u7F13" };
      const model = latest ? {
        hasFollowup: true,
        label: labels[latest.action_type] || "\u8DDF\u8FDB",
        createdAt: latest.created_at || "\u65F6\u95F4\u672A\u8BB0\u5F55",
        note: latest.note || (latest.reminder_at ? `\u63D0\u9192\u65F6\u95F4 ${String(latest.reminder_at).replace("T", " ")}` : "\u672A\u586B\u5199\u8865\u5145\u8BF4\u660E")
      } : { hasFollowup: false };
      const mount = document.createElement("div");
      body.appendChild(mount);
      app = createApp(CustomerFollowupSummary, { model });
      app.mount(mount);
    },
    dispose
  };
})();
