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
  var reactive = window.PetrolVue && window.PetrolVue.reactive || ((value) => value);
  var state = reactive({
    items: [],
    preview: null,
    stationKey: "",
    mode: "order",
    committing: false,
    committed: false,
    session: 0
  });
  var lastTrigger = null;
  function normalizeMode(mode) {
    return mode === "shift_report" ? "shift_report" : "order";
  }
  function currentSession(station, token) {
    return state.stationKey === (station || "") && state.session === token;
  }
  function notifySelectionChanged() {
    var _a;
    (_a = window.dispatchEvent) == null ? void 0 : _a.call(window, new CustomEvent("petrol:smart-import-selection-changed"));
  }
  function cloneItems(items) {
    return (items || []).map((item) => __spreadProps(__spreadValues({}, item), {
      checked: Boolean(item.checked),
      excludeInvalidRowsConfirmed: Boolean(item.excludeInvalidRowsConfirmed),
      orderBusinessDate: item.orderBusinessDate || ""
    }));
  }
  var SmartImportPreviewList = {
    data() {
      return { state };
    },
    methods: {
      setItems(items) {
        state.items = cloneItems(items);
      },
      setSelected(item, checked) {
        item.checked = Boolean(checked);
        notifySelectionChanged();
      },
      setExcludedRowsConfirmed(item, checked) {
        item.excludeInvalidRowsConfirmed = Boolean(checked);
        notifySelectionChanged();
      },
      setOrderBusinessDate(item, date) {
        item.orderBusinessDate = date || "";
        if (item.orderBusinessDate) item.dates = item.orderBusinessDate;
        notifySelectionChanged();
      }
    },
    template: `
    <article v-for="item in state.items" :key="item.id" :class="['smart-import-file-row', item.status, { 'needs-attention': item.needsAttention }]" :data-smart-import-file-id="item.id" :data-smart-import-kind="item.kind" :data-smart-import-original-kind="item.originalKind" :data-smart-import-dates="item.dates" :data-smart-import-expected-date="item.expectedDate" :data-smart-import-business-date-mismatch="item.businessDateMismatch ? 'true' : 'false'">
      <input class="smart-import-selection" type="checkbox" :checked="item.checked" :disabled="item.disabled" :aria-label="'\u9009\u62E9 ' + item.filename" @change="setSelected(item, $event.target.checked)" />
      <div class="smart-import-file-content">
        <strong>{{ item.filename }}</strong><span class="smart-import-file-meta">{{ item.kindLabel }} \xB7 {{ item.dateLabel }}</span>
        <small v-for="(message, index) in item.messages" :key="index" class="smart-import-file-message">{{ message }}</small>
        <template v-if="item.requiresRowExclusion"><details class="smart-import-row-errors"><summary>\u67E5\u770B {{ item.invalidRows.length }} \u884C\u5F02\u5E38\u660E\u7EC6</summary><ul><li v-for="issue in item.invalidRows" :key="issue.key">{{ issue.text }}</li></ul></details><label class="smart-import-row-exclusion"><input type="checkbox" class="smart-import-row-exclusion-confirm" :checked="item.excludeInvalidRowsConfirmed" @change="setExcludedRowsConfirmed(item, $event.target.checked)"><span>\u6211\u5DF2\u6838\u5BF9\u4E0A\u8FF0\u884C\uFF0C\u786E\u8BA4\u4EC5\u6392\u9664\u8FD9\u4E9B\u5F02\u5E38\u8BB0\u5F55\u540E\u5BFC\u5165\u5176\u4F59\u8BA2\u5355\u3002</span></label></template>
        <label v-if="item.needsBusinessDate" class="smart-import-reference-date"><span>\u6574\u5F20\u8868\u5F52\u5165</span><select class="smart-import-order-date" :value="item.orderBusinessDate" @change="setOrderBusinessDate(item, $event.target.value)"><option value="">\u8BF7\u9009\u62E9\u4E1A\u52A1\u65E5</option><option v-for="option in item.dateOptions" :key="option.value" :value="option.value">{{ option.label }}</option></select></label>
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
  function renderItems(items) {
    state.items = cloneItems(items);
    const target = document.getElementById("smart-import-preview-list");
    if (!target || !createApp) return false;
    if (record && (record.target !== target || target.__vue_app__ !== record.app)) record = dispose(record);
    if (!record) {
      target.textContent = "";
      const app = createApp(SmartImportPreviewList);
      record = { target, app, instance: app.mount(target) };
    }
    record.instance.setItems(state.items);
    return true;
  }
  function applyResults(files) {
    const byId = {};
    (files || []).forEach((file) => {
      byId[file.id] = file;
    });
    state.items = state.items.map((item) => {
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
    if (record) record.instance.setItems(state.items);
    notifySelectionChanged();
    return true;
  }
  window.PetrolSmartImportPreviewList = {
    // 会话 API：调用方永远不能直接写 preview/mode/提交标志。
    preparePicker(trigger, mode) {
      if (state.committing) return false;
      state.mode = normalizeMode(mode);
      lastTrigger = trigger || document.activeElement || null;
      return true;
    },
    startPreview(station, mode) {
      if (state.committing) return null;
      state.session += 1;
      state.preview = null;
      state.items = [];
      state.committed = false;
      state.stationKey = station || "";
      state.mode = normalizeMode(mode);
      return state.session;
    },
    completePreview(payload, station, token) {
      if (!currentSession(station, token)) return false;
      state.preview = payload || null;
      state.committed = false;
      return Boolean(state.preview);
    },
    startCommit(station) {
      if (state.committing || !state.preview || state.stationKey !== (station || "")) return null;
      state.committing = true;
      return { preview: state.preview, token: state.session, station: state.stationKey };
    },
    finishCommit(token) {
      if (state.session === token) state.committing = false;
    },
    isCurrent(station, token) {
      return currentSession(station, token);
    },
    markCommitted(replacementRequired) {
      state.committed = !replacementRequired;
      if (!replacementRequired) state.preview = null;
    },
    discard() {
      var _a;
      if (state.committing) return null;
      const discarded = { previewId: ((_a = state.preview) == null ? void 0 : _a.preview_id) || null, lastTrigger };
      state.session += 1;
      state.items = [];
      state.preview = null;
      state.stationKey = "";
      state.mode = "order";
      state.committed = false;
      lastTrigger = null;
      return discarded;
    },
    getMode() {
      return state.mode;
    },
    hasPreview() {
      return Boolean(state.preview);
    },
    isCommitting() {
      return state.committing;
    },
    isCommitted() {
      return state.committed;
    },
    getSelectedItems() {
      return state.items.filter((item) => item.checked);
    },
    getSelections() {
      return state.items.map((item) => ({
        file_id: item.id,
        selected: Boolean(item.checked),
        order_business_date: item.needsBusinessDate ? item.orderBusinessDate || null : null,
        confirm_exclude_invalid_rows: Boolean(item.excludeInvalidRowsConfirmed)
      }));
    },
    // 供无 Vue 运行时的渐进降级界面回写；app.js 不接触 state 本身。
    updateItem(id, patch) {
      const item = state.items.find((candidate) => candidate.id === id);
      if (!item || !patch) return false;
      if (Object.prototype.hasOwnProperty.call(patch, "checked")) item.checked = Boolean(patch.checked);
      if (Object.prototype.hasOwnProperty.call(patch, "excludeInvalidRowsConfirmed")) {
        item.excludeInvalidRowsConfirmed = Boolean(patch.excludeInvalidRowsConfirmed);
      }
      if (Object.prototype.hasOwnProperty.call(patch, "orderBusinessDate")) {
        item.orderBusinessDate = patch.orderBusinessDate || "";
        if (item.orderBusinessDate) item.dates = item.orderBusinessDate;
      }
      notifySelectionChanged();
      return true;
    },
    getState() {
      var _a;
      return {
        previewId: ((_a = state.preview) == null ? void 0 : _a.preview_id) || null,
        stationKey: state.stationKey,
        mode: state.mode,
        committing: state.committing,
        committed: state.committed,
        session: state.session,
        items: cloneItems(state.items)
      };
    },
    render: renderItems,
    applyResults,
    clear() {
      state.items = [];
      const target = document.getElementById("smart-import-preview-list");
      if (!target || !createApp) return false;
      if (record) record = dispose(record);
      target.textContent = "";
      return true;
    }
  };
})();
