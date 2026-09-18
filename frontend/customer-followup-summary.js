const { createApp } = window.PetrolVue || {};

const CustomerFollowupSummary = {
  props: ["model"],
  template: `
    <section class="customer-followup-summary">
      <strong>最近跟进</strong>
      <template v-if="model.hasFollowup">
        <span>{{ model.label }} · {{ model.createdAt }}</span>
        <p>{{ model.note }}</p>
      </template>
      <span v-else>暂无跟进记录，可使用上方操作开始记录。</span>
    </section>
  `,
};

let app = null;
function dispose() { if (app) { app.unmount(); app = null; } }

window.PetrolCustomerFollowupSummary = {
  render(items) {
    const body = document.getElementById("customer-detail-content");
    if (!body || !createApp) return;
    dispose();
    const latest = Array.isArray(items) && items.length ? items[0] : null;
    const labels = { followup: "跟进", reminder: "提醒", postpone: "暂缓" };
    const model = latest ? {
      hasFollowup: true,
      label: labels[latest.action_type] || "跟进",
      createdAt: latest.created_at || "时间未记录",
      note: latest.note || (latest.reminder_at ? `提醒时间 ${String(latest.reminder_at).replace("T", " ")}` : "未填写补充说明"),
    } : { hasFollowup: false };
    const mount = document.createElement("div");
    body.appendChild(mount);
    app = createApp(CustomerFollowupSummary, { model });
    app.mount(mount);
  },
  dispose,
};
