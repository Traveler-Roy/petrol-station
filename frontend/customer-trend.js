const { createApp } = window.PetrolVue || {};

const CustomerTrend = {
  props: ["model"],
  template: `
    <section class="customer-detail-card customer-trend-card">
      <div class="customer-card-heading"><h3>消费趋势</h3><span>金额与到站次数拆分显示</span></div>
      <p v-if="!model.items.length" class="customer-compact-empty">暂无逐日消费数据。</p>
      <p v-else-if="model.items.length === 1" class="customer-single-consumption">{{ model.singleSummary }}</p>
      <template v-else>
        <div class="customer-trend-chart">
          <div v-for="item in model.items" :key="item.date" class="customer-trend-column">
            <span class="customer-trend-amount">{{ item.amountText }}元</span>
            <span class="customer-trend-bar" :style="{ height: item.height + 'px' }"></span>
            <span class="customer-trend-date">{{ item.date }}</span>
          </div>
        </div>
        <div class="customer-visit-strip"><strong>到站次数</strong><span v-for="item in model.items" :key="item.date + '-visits'">{{ item.date }} {{ item.visits }}次</span></div>
      </template>
    </section>
  `,
};

let app = null;
function dispose() { if (app) { app.unmount(); app = null; } }

window.PetrolCustomerTrend = {
  render(parent, model) {
    if (!parent || !createApp) return;
    dispose();
    const mount = document.createElement("div");
    parent.appendChild(mount);
    app = createApp(CustomerTrend, { model: model || { items: [], singleSummary: "" } });
    app.mount(mount);
  },
  dispose,
};
