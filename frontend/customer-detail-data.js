const { createApp } = window.PetrolVue || {};

const DetailRows = {
  props: ["title", "rows", "className"],
  template: `
    <section :class="['customer-detail-card', className]">
      <div class="customer-card-heading"><h3>{{ title }}</h3></div>
      <div :class="className === 'customer-key-data' ? 'customer-key-grid' : ''">
        <div v-for="row in rows" :key="row.label" class="analytics-detail-row">
          <span>{{ row.label }}</span><strong>{{ row.value }}</strong>
        </div>
      </div>
    </section>
  `,
};

const ScoreNote = {
  props: ["text"],
  template: `<section class="customer-detail-card customer-score-note"><div class="customer-card-heading"><h3>评分说明</h3></div><p>{{ text }}</p></section>`,
};

let contactApp = null;
let statsApp = null;
let scoreApp = null;

function replaceApp(previous, component, props, parent) {
  if (previous) previous.unmount();
  const mount = document.createElement("div");
  parent.appendChild(mount);
  const app = createApp(component, props);
  app.mount(mount);
  return app;
}

function dispose() {
  [contactApp, statsApp, scoreApp].forEach((app) => { if (app) app.unmount(); });
  contactApp = null;
  statsApp = null;
  scoreApp = null;
}

window.PetrolCustomerDetailData = {
  renderContacts(parent, rows) {
    if (!parent || !createApp) return;
    contactApp = replaceApp(contactApp, DetailRows, { title: "完整身份信息", rows, className: "customer-contact-card" }, parent);
  },
  renderStats(parent, rows, scoreText) {
    if (!parent || !createApp) return;
    statsApp = replaceApp(statsApp, DetailRows, { title: "关键数据", rows, className: "customer-key-data" }, parent);
    scoreApp = replaceApp(scoreApp, ScoreNote, { text: scoreText }, parent);
  },
  dispose,
};
