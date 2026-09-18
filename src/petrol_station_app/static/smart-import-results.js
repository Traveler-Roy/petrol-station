var PetrolSmartImportResultsBundle = (() => {
  // frontend/smart-import-results.js
  var { createApp } = window.PetrolVue || {};
  var SmartImportResults = {
    props: ["model"],
    template: `
    <p v-for="item in model.items" :key="item.key" :class="item.className">{{ item.text }}</p>
    <section v-if="model.conflict" class="smart-import-replacement-panel">
      <strong>{{ model.conflict.title }}</strong><p>{{ model.conflict.summary }}</p>
      <details class="smart-import-conflict-details"><summary>\u67E5\u770B {{ model.conflict.count }} \u6761\u8BA2\u5355\u7684\u9010\u5B57\u6BB5\u5DEE\u5F02</summary><div class="smart-import-conflict-list"><section v-for="entry in model.conflict.entries" :key="entry.key" class="smart-import-conflict-entry"><strong>{{ entry.title }}</strong><ul><li v-for="difference in entry.differences" :key="difference">{{ difference }}</li></ul></section></div></details>
      <template v-if="!model.conflict.blocked"><label>\u66FF\u6362\u539F\u56E0<input id="smart-import-replacement-reason" type="text" maxlength="200" placeholder="\u5FC5\u586B\uFF0C\u5C06\u5199\u5165\u4FEE\u8BA2\u8BB0\u5F55"></label><label class="smart-import-mismatch"><input id="smart-import-replacement-impact" type="checkbox"><span>\u6211\u5DF2\u6838\u5BF9\u5DEE\u5F02\u5E76\u786E\u8BA4\u65E7\u8BA2\u5355\u5931\u6548\u3001\u76F8\u5173\u62A5\u8868\u9700\u91CD\u65B0\u751F\u6210\u3002</span></label></template>
    </section>
    <p v-if="model.waitingText" class="smart-import-result-waiting">{{ model.waitingText }}</p>
  `
  };
  var app = null;
  window.PetrolSmartImportResults = {
    render(model) {
      const target = document.getElementById("smart-import-result");
      if (!target || !createApp) return false;
      if (app) app.unmount();
      target.textContent = "";
      app = createApp(SmartImportResults, { model });
      app.mount(target);
      return true;
    },
    clear() {
      const target = document.getElementById("smart-import-result");
      if (!target || !createApp) return false;
      if (app) {
        app.unmount();
        app = null;
      }
      target.textContent = "";
      return true;
    }
  };
})();
