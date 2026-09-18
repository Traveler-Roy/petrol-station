var PetrolSmartImportPreviewListBundle = (() => {
  var __defProp = Object.defineProperty;
  var __defProps = Object.defineProperties;
  var __getOwnPropDescs = Object.getOwnPropertyDescriptors;
  var __getOwnPropSymbols = Object.getOwnPropertySymbols;
  var __hasOwnProp = Object.prototype.hasOwnProperty;
  var __propIsEnum = Object.prototype.propertyIsEnumerable;
  var __defNormalProp = (obj, key, value) => key in obj ? __defProp(obj, key, { enumerable: true, configurable: true, writable: true, value }) : obj[key] = value;
  var __spreadValues = (a, b) => {
    for (var prop in b || (b = {}))
      if (__hasOwnProp.call(b, prop))
        __defNormalProp(a, prop, b[prop]);
    if (__getOwnPropSymbols)
      for (var prop of __getOwnPropSymbols(b)) {
        if (__propIsEnum.call(b, prop))
          __defNormalProp(a, prop, b[prop]);
      }
    return a;
  };
  var __spreadProps = (a, b) => __defProps(a, __getOwnPropDescs(b));

  // frontend/smart-import-preview-list.js
  var { createApp } = window.PetrolVue || {};
  var SmartImportPreviewList = {
    props: ["items"],
    data() {
      return { current: this.items || [] };
    },
    methods: {
      setItems(items) {
        this.current = items || [];
      },
      applyResults(files) {
        const byId = {};
        (files || []).forEach((file) => {
          byId[file.id] = file;
        });
        this.current = this.current.map((item) => {
          const result = byId[item.id];
          if (!result) return item;
          const replacementAllowed = !(result.impact && result.impact.replacement_allowed === false);
          const imported = result.status === "imported";
          const conflict = result.status === "conflict";
          const messages = (item.messages || []).slice();
          (result.messages || []).forEach((message) => {
            if (messages.indexOf(message) === -1) messages.push(message);
          });
          return __spreadProps(__spreadValues({}, item), {
            messages,
            status: imported ? "imported" : conflict ? "conflict" : "skipped",
            checked: imported || conflict && replacementAllowed,
            disabled: !conflict || !replacementAllowed,
            needsAttention: false,
            initialState: imported ? "\u5DF2\u5BFC\u5165" : conflict ? replacementAllowed ? "\u5F85\u786E\u8BA4\u66FF\u6362" : "\u6E90\u6587\u4EF6\u9700\u4FEE\u6B63" : "\u5DF2\u8DF3\u8FC7"
          });
        });
        return true;
      }
    },
    template: `
    <article v-for="item in current" :key="item.id" :class="['smart-import-file-row', item.status, { 'needs-attention': item.needsAttention }]" :data-smart-import-file-id="item.id" :data-smart-import-kind="item.kind" :data-smart-import-original-kind="item.originalKind" :data-smart-import-dates="item.dates" :data-smart-import-expected-date="item.expectedDate" :data-smart-import-business-date-mismatch="item.businessDateMismatch ? 'true' : 'false'">
      <input class="smart-import-selection" type="checkbox" :checked="item.checked" :disabled="item.disabled" :aria-label="'\u9009\u62E9 ' + item.filename" />
      <div class="smart-import-file-content">
        <strong>{{ item.filename }}</strong><span class="smart-import-file-meta">{{ item.kindLabel }} \xB7 {{ item.dateLabel }}</span>
        <small v-for="(message, index) in item.messages" :key="index" class="smart-import-file-message">{{ message }}</small>
        <template v-if="item.requiresRowExclusion"><details class="smart-import-row-errors"><summary>\u67E5\u770B {{ item.invalidRows.length }} \u884C\u5F02\u5E38\u660E\u7EC6</summary><ul><li v-for="issue in item.invalidRows" :key="issue.key">{{ issue.text }}</li></ul></details><label class="smart-import-row-exclusion"><input type="checkbox" class="smart-import-row-exclusion-confirm"><span>\u6211\u5DF2\u6838\u5BF9\u4E0A\u8FF0\u884C\uFF0C\u786E\u8BA4\u4EC5\u6392\u9664\u8FD9\u4E9B\u5F02\u5E38\u8BB0\u5F55\u540E\u5BFC\u5165\u5176\u4F59\u8BA2\u5355\u3002</span></label></template>
        <label v-if="item.needsBusinessDate" class="smart-import-reference-date"><span>\u6574\u5F20\u8868\u5F52\u5165</span><select class="smart-import-order-date"><option value="">\u8BF7\u9009\u62E9\u4E1A\u52A1\u65E5</option><option v-for="option in item.dateOptions" :key="option.value" :value="option.value">{{ option.label }}</option></select></label>
        <small v-if="item.wrongEntryMessage" class="smart-import-file-message">{{ item.wrongEntryMessage }}</small><small v-if="item.hiddenReference" class="smart-import-file-message">\u8BE5\u6587\u4EF6\u4E0D\u5C5E\u4E8E\u65E5\u5E38\u5BFC\u5165\u5185\u5BB9\uFF0C\u5DF2\u8DF3\u8FC7\u3002</small>
      </div>
      <span :class="['smart-import-state', item.status]" :aria-label="item.initialState">{{ item.initialState }}</span>
    </article>
  `
  };
  var record = null;
  function dispose(recordToDispose) {
    if (!recordToDispose) return null;
    if (recordToDispose.target.__vue_app__ === recordToDispose.app) recordToDispose.app.unmount();
    return null;
  }
  window.PetrolSmartImportPreviewList = {
    render(items) {
      const target = document.getElementById("smart-import-preview-list");
      if (!target || !createApp) return false;
      if (record && (record.target !== target || target.__vue_app__ !== record.app)) record = dispose(record);
      if (!record) {
        target.textContent = "";
        const app = createApp(SmartImportPreviewList, { items: items || [] });
        record = { target, app, instance: app.mount(target) };
      }
      record.instance.setItems(items || []);
      return true;
    },
    applyResults(files) {
      const target = document.getElementById("smart-import-preview-list");
      if (!target || !record || record.target !== target || target.__vue_app__ !== record.app) return false;
      return record.instance.applyResults(files || []);
    },
    clear() {
      const target = document.getElementById("smart-import-preview-list");
      if (!target || !createApp) return false;
      if (record) record = dispose(record);
      target.textContent = "";
      return true;
    }
  };
})();
