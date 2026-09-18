var PetrolCustomerDetailDataBundle = (() => {
  // frontend/customer-detail-data.js
  var { createApp } = window.PetrolVue || {};
  var DetailRows = {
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
  `
  };
  var ScoreNote = {
    props: ["text"],
    template: `<section class="customer-detail-card customer-score-note"><div class="customer-card-heading"><h3>\u8BC4\u5206\u8BF4\u660E</h3></div><p>{{ text }}</p></section>`
  };
  var contactApp = null;
  var statsApp = null;
  var scoreApp = null;
  function replaceApp(previous, component, props, parent) {
    if (previous) previous.unmount();
    const mount = document.createElement("div");
    parent.appendChild(mount);
    const app = createApp(component, props);
    app.mount(mount);
    return app;
  }
  function dispose() {
    [contactApp, statsApp, scoreApp].forEach((app) => {
      if (app) app.unmount();
    });
    contactApp = null;
    statsApp = null;
    scoreApp = null;
  }
  window.PetrolCustomerDetailData = {
    renderContacts(parent, rows) {
      if (!parent || !createApp) return;
      contactApp = replaceApp(contactApp, DetailRows, { title: "\u5B8C\u6574\u8EAB\u4EFD\u4FE1\u606F", rows, className: "customer-contact-card" }, parent);
    },
    renderStats(parent, rows, scoreText) {
      if (!parent || !createApp) return;
      statsApp = replaceApp(statsApp, DetailRows, { title: "\u5173\u952E\u6570\u636E", rows, className: "customer-key-data" }, parent);
      scoreApp = replaceApp(scoreApp, ScoreNote, { text: scoreText }, parent);
    },
    dispose
  };
})();
