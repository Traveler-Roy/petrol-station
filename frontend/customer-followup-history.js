const { createApp } = window.PetrolVue || {};

const CustomerFollowupHistory = {
  props: ["items"],
  template: `
    <section class="customer-detail-card customer-followup-card">
      <div class="customer-card-heading"><h3>历史跟进</h3></div>
      <p v-if="!items.length" class="customer-compact-empty">暂无历史跟进记录。</p>
      <div v-else class="customer-followup-timeline">
        <article v-for="item in items" :key="item.key" class="customer-followup-row">
          <div><strong>{{ item.label }}</strong><time>{{ item.createdAt }}</time></div>
          <p>{{ item.note }}</p>
        </article>
      </div>
    </section>
  `,
};

let app = null;
function dispose() { if (app) { app.unmount(); app = null; } }

window.PetrolCustomerFollowupHistory = {
  render(parent, items) {
    if (!parent || !createApp) return;
    dispose();
    const mount = document.createElement("div");
    parent.appendChild(mount);
    app = createApp(CustomerFollowupHistory, { items: items || [] });
    app.mount(mount);
  },
  dispose,
};
