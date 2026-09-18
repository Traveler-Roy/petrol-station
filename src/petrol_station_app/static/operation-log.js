var PetrolOperationLogBundle = (() => {
  // frontend/operation-log.js
  var { createApp } = window.PetrolVue || {};
  var OperationLog = {
    data() {
      return { items: [] };
    },
    methods: {
      render(items) {
        this.items = Array.isArray(items) ? items : [];
      },
      prepend(item) {
        this.items.unshift(item);
      }
    },
    template: `
    <div v-if="!items.length" class="empty-state"><strong>\u6682\u65E0\u64CD\u4F5C\u8BB0\u5F55</strong><span>\u6587\u4EF6\u4E0A\u4F20\u3001\u62A5\u8868\u751F\u6210\u7B49\u5173\u952E\u52A8\u4F5C\u4F1A\u8BB0\u5F55\u5728\u8FD9\u91CC\u3002</span></div>
    <template v-else><div v-for="(item, index) in items" :key="item.key || index"><strong>{{ item.title }}</strong><span>{{ item.detail }}</span></div></template>
  `
  };
  var instance = null;
  function mount() {
    const target = document.getElementById("operation-log");
    if (!target || instance || !createApp) return;
    target.textContent = "";
    instance = createApp(OperationLog).mount(target);
  }
  window.PetrolOperationLog = {
    render(items) {
      mount();
      if (instance) instance.render(items);
    },
    prepend(item) {
      mount();
      if (instance) instance.prepend(item);
    }
  };
})();
