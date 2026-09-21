var PetrolHistoryPageBundle = (() => {
  // frontend/history-page.js
  var { createApp } = window.PetrolVue || {};
  var HistoryPage = {
    data() {
      return { mode: "loading", rows: [], message: "", visible: true };
    },
    methods: {
      render(rows) {
        this.rows = Array.isArray(rows) ? rows : [];
        this.mode = "ready";
        this.message = "";
      },
      setLoading() {
        this.mode = "loading";
        this.message = "";
      },
      setError(message) {
        this.mode = "error";
        this.message = message || "\u8BF7\u7A0D\u540E\u91CD\u8BD5";
      },
      setVisible(visible) {
        this.visible = Boolean(visible);
      }
    },
    template: `
    <section v-show="visible">
      <div v-if="mode === 'loading'" class="empty-state"><strong>\u6B63\u5728\u52A0\u8F7D\u5386\u53F2\u4E1A\u52A1\u65E5</strong><span>\u8BF7\u7A0D\u5019\uFF0C\u6B63\u5728\u6C47\u603B\u5DF2\u4FDD\u5B58\u7684\u4E1A\u52A1\u65E5\u3002</span></div>
      <div v-else-if="mode === 'error'" class="empty-state"><strong>\u5386\u53F2\u4E1A\u52A1\u65E5\u52A0\u8F7D\u5931\u8D25</strong><span>{{ message }}</span></div>
      <div v-else-if="!rows.length" class="empty-state"><strong>\u8FD8\u6CA1\u6709\u5386\u53F2\u4E1A\u52A1\u65E5</strong><span>\u5B8C\u6210\u5F53\u5929\u4E94\u6B65\u5DE5\u4F5C\u540E\uFF0C\u7ED3\u679C\u4F1A\u6309\u4E1A\u52A1\u65E5\u4FDD\u5B58\u5728\u8FD9\u91CC\u3002</span></div>
      <article v-else v-for="row in rows" :key="row.businessDate" class="business-day-row"><div class="business-day-row-main"><strong>{{ row.businessDate }}</strong><span class="status-pill">{{ row.status }}</span></div><div class="business-day-row-metrics">{{ row.metrics }}</div><button type="button" class="secondary-button" :data-history-date="row.businessDate">\u67E5\u770B</button></article>
    </section>
  `
  };
  var mounted = false;
  var app = null;
  function mountHistoryPage() {
    const mount = document.getElementById("business-day-history-list");
    if (!mount || mounted || !createApp) return;
    app = createApp(HistoryPage).mount(mount);
    mounted = true;
  }
  function setHistoryListVisible(visible) {
    mountHistoryPage();
    if (app) {
      app.setVisible(visible);
      return;
    }
    const mount = document.getElementById("business-day-history-list");
    if (mount) mount.hidden = !visible;
  }
  window.PetrolHistoryPage = {
    render(rows) {
      mountHistoryPage();
      if (app) app.render(rows);
    },
    setLoading() {
      mountHistoryPage();
      if (app) app.setLoading();
    },
    setError(message) {
      mountHistoryPage();
      if (app) app.setError(message);
    },
    showList() {
      setHistoryListVisible(true);
    },
    hideForDetail() {
      setHistoryListVisible(false);
    },
    resetForStation() {
      setHistoryListVisible(true);
      if (app) app.setLoading();
    }
  };
  window.addEventListener("petrol:station-changed", () => window.PetrolHistoryPage.resetForStation());
  mountHistoryPage();
})();
