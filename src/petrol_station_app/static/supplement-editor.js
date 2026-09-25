var PetrolSupplementEditorBundle = (() => {
  var __defProp = Object.defineProperty;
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

  // frontend/supplement-editor.js
  var { createApp, reactive } = window.PetrolVue || {};
  var API = () => window.PetrolStationAPI || {};
  var currentStation = () => {
    var _a, _b;
    try {
      return ((_b = (_a = API()).currentStationName) == null ? void 0 : _b.call(_a)) || "";
    } catch (e) {
      return "";
    }
  };
  var emptyRow = () => ({ oil: "92#", unit_price: "", today_volume: "", previous_volume: "", traffic_count: "", cumulative_tons: "" });
  var state = reactive({
    selectedDate: "",
    loadedDate: "",
    stationKey: "",
    loading: false,
    loadError: "",
    saveError: "",
    saving: false,
    dirty: false,
    nonOil: { cash_amount: "", payment_method: "\u73B0\u91D1", recorded_by: "", reason: "", updatedAt: "" },
    priceDetail: { rows: [], recorded_by: "", reason: "", updatedAt: "" },
    revisions: { non_oil: 0, price_detail: 0 }
  });
  var requestSeq = 0;
  var saveSeq = 0;
  var pendingGet = null;
  var onSavedHook = null;
  var awaitingMainDate = false;
  var registeredBridge = null;
  var unregisterDraftGuard = null;
  var guardPending = null;
  var dateIntent = 0;
  var dirtyKinds = /* @__PURE__ */ new Set();
  function markDirty(category) {
    dirtyKinds.add(category);
    state.dirty = true;
  }
  function invalidate(contextChanged = false) {
    requestSeq += 1;
    if (contextChanged) {
      saveSeq += 1;
      state.saving = false;
    }
    if (pendingGet) pendingGet.abort();
    pendingGet = null;
    state.loading = false;
  }
  function isCurrent(seq, date, station) {
    return seq === requestSeq && state.selectedDate === date && state.stationKey === station && currentStation() === station;
  }
  function syncInitialStation(station) {
    if (!station || state.stationKey === station) return;
    if (state.stationKey && state.stationKey !== station) return;
    const date = state.selectedDate;
    invalidate(true);
    state.stationKey = station;
    state.loadedDate = "";
    state.loadError = "";
    clearData();
    if (date) loadSupplements(date);
  }
  function canSave() {
    return Boolean(state.selectedDate && state.stationKey) && currentStation() === state.stationKey && state.selectedDate === state.loadedDate && !state.loading && !state.loadError && !state.saving;
  }
  function clearData() {
    dirtyKinds.clear();
    state.dirty = false;
    state.saveError = "";
    state.nonOil = { cash_amount: "", payment_method: "\u73B0\u91D1", recorded_by: "", reason: "", updatedAt: "" };
    state.priceDetail = { rows: [], recorded_by: "", reason: "", updatedAt: "" };
    state.revisions = { non_oil: 0, price_detail: 0 };
  }
  function showToast(kind, message) {
    let root = document.getElementById("toast-root");
    if (!root) {
      root = document.createElement("div");
      root.id = "toast-root";
      root.className = "toast-root";
      root.setAttribute("role", "status");
      root.setAttribute("aria-live", "polite");
      document.body.appendChild(root);
    }
    while (root.children.length >= 3) root.firstElementChild.remove();
    const icons = { success: "\u2713", error: "\u2715", warning: "!", info: "i" };
    const item = document.createElement("div");
    item.className = `toast ${kind || "info"}`;
    item.innerHTML = `<span class="toast-icon" aria-hidden="true">${icons[kind] || icons.info}</span><span class="toast-text"></span>`;
    item.querySelector(".toast-text").textContent = message || "";
    root.appendChild(item);
    window.setTimeout(() => {
      item.classList.add("leaving");
      window.setTimeout(() => item.remove(), 260);
    }, 3500);
  }
  async function loadSupplements(date) {
    var _a, _b, _c, _d, _e, _f, _g, _h;
    if (!date) return false;
    invalidate();
    const mySeq = requestSeq;
    const station = state.stationKey;
    const controller = new AbortController();
    pendingGet = controller;
    state.loading = true;
    state.loadError = "";
    state.loadedDate = "";
    clearData();
    try {
      const payload = await API().request(`/api/business-days/${encodeURIComponent(date)}/supplements`, { signal: controller.signal });
      if (!isCurrent(mySeq, date, station)) {
        if (mySeq === requestSeq) syncInitialStation(currentStation());
        return false;
      }
      clearData();
      const nonOil = ((_a = payload.supplements) == null ? void 0 : _a.non_oil) || null;
      state.nonOil = {
        cash_amount: (_c = (_b = nonOil == null ? void 0 : nonOil.data) == null ? void 0 : _b.cash_amount) != null ? _c : "",
        payment_method: ((_d = nonOil == null ? void 0 : nonOil.data) == null ? void 0 : _d.payment_method) || "\u73B0\u91D1",
        recorded_by: (nonOil == null ? void 0 : nonOil.recorded_by) || "",
        reason: (nonOil == null ? void 0 : nonOil.reason) || "",
        updatedAt: (nonOil == null ? void 0 : nonOil.updated_at) || ""
      };
      state.revisions.non_oil = Number(nonOil == null ? void 0 : nonOil.revision) || 0;
      const priceDetail = ((_e = payload.supplements) == null ? void 0 : _e.price_detail) || null;
      const rows = Array.isArray((_f = priceDetail == null ? void 0 : priceDetail.data) == null ? void 0 : _f.rows) ? priceDetail.data.rows : [];
      state.priceDetail = {
        rows: rows.map((row) => __spreadValues(__spreadValues({}, emptyRow()), row)),
        recorded_by: (priceDetail == null ? void 0 : priceDetail.recorded_by) || "",
        reason: (priceDetail == null ? void 0 : priceDetail.reason) || "",
        updatedAt: (priceDetail == null ? void 0 : priceDetail.updated_at) || ""
      };
      state.revisions.price_detail = Number(priceDetail == null ? void 0 : priceDetail.revision) || 0;
      state.loadedDate = date;
      state.loading = false;
      return true;
    } catch (error) {
      if (!isCurrent(mySeq, date, station)) {
        if (mySeq === requestSeq) syncInitialStation(currentStation());
        return false;
      }
      if ((_h = (_g = API()).isAbortError) == null ? void 0 : _h.call(_g, error)) {
        state.loading = false;
        return false;
      }
      clearData();
      state.loadedDate = "";
      state.loading = false;
      state.loadError = (error == null ? void 0 : error.message) || "\u8865\u5F55\u6570\u636E\u8BFB\u53D6\u5931\u8D25\uFF0C\u8BF7\u91CD\u8BD5\u3002";
      return false;
    }
  }
  async function saveSupplement(category) {
    var _a, _b, _c, _d;
    if (!canSave() || state.saving) return false;
    const date = state.selectedDate;
    const station = state.stationKey;
    if (currentStation() !== station) return false;
    const isNonOil = category === "non_oil";
    if (isNonOil && (state.nonOil.cash_amount === "" || !Number.isFinite(Number(state.nonOil.cash_amount)))) {
      showToast("warning", "\u8BF7\u586B\u5199\u975E\u6CB9\u54C1\u73B0\u91D1/POS\u91D1\u989D\u3002");
      return false;
    }
    if (!isNonOil && (!state.priceDetail.rows.length || state.priceDetail.rows.some((row) => ["unit_price", "today_volume", "previous_volume", "traffic_count", "cumulative_tons"].some((field) => row[field] === "" || !Number.isFinite(Number(row[field])))))) {
      showToast("warning", "\u8BF7\u81F3\u5C11\u586B\u5199\u4E00\u6761\u5B8C\u6574\u7684\u5FEB\u62A5\u5355\u4EF7\u660E\u7EC6\u3002");
      return false;
    }
    const mySave = ++saveSeq;
    const myRequest = requestSeq;
    state.saving = true;
    const body = isNonOil ? {
      data: {
        cash_amount: Number(state.nonOil.cash_amount),
        payment_method: state.nonOil.payment_method || "\u73B0\u91D1"
      },
      recorded_by: state.nonOil.recorded_by.trim(),
      reason: state.nonOil.reason.trim(),
      expected_revision: state.revisions.non_oil
    } : {
      data: { rows: state.priceDetail.rows.map((row) => ({
        oil: row.oil,
        unit_price: Number(row.unit_price),
        today_volume: Number(row.today_volume),
        previous_volume: Number(row.previous_volume),
        traffic_count: Number(row.traffic_count),
        cumulative_tons: Number(row.cumulative_tons)
      })) },
      recorded_by: state.priceDetail.recorded_by.trim(),
      reason: state.priceDetail.reason.trim(),
      expected_revision: state.revisions.price_detail
    };
    try {
      const payload = await API().request(`/api/business-days/${encodeURIComponent(date)}/supplements/${category}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
      if (mySave !== saveSeq || !isCurrent(myRequest, date, station) || state.loadedDate !== date) return false;
      const supplement = (payload == null ? void 0 : payload.supplement) || null;
      const revision = Number(supplement == null ? void 0 : supplement.revision) || 0;
      if (isNonOil) {
        state.revisions.non_oil = revision;
        if (supplement) {
          state.nonOil = {
            cash_amount: (_b = (_a = supplement.data) == null ? void 0 : _a.cash_amount) != null ? _b : "",
            payment_method: ((_c = supplement.data) == null ? void 0 : _c.payment_method) || "\u73B0\u91D1",
            recorded_by: supplement.recorded_by || "",
            reason: supplement.reason || "",
            updatedAt: supplement.updated_at || ""
          };
        }
      } else {
        state.revisions.price_detail = revision;
        if (supplement) {
          const rows = Array.isArray((_d = supplement.data) == null ? void 0 : _d.rows) ? supplement.data.rows : [];
          state.priceDetail = {
            rows: rows.map((row) => __spreadValues(__spreadValues({}, emptyRow()), row)),
            recorded_by: supplement.recorded_by || "",
            reason: supplement.reason || "",
            updatedAt: supplement.updated_at || ""
          };
        }
      }
      dirtyKinds.delete(category);
      state.dirty = dirtyKinds.size > 0;
      state.saveError = "";
      showToast("success", isNonOil ? `${date} \u7684\u975E\u6CB9\u54C1\u8865\u5F55\u5DF2\u4FDD\u5B58\u3002` : `${date} \u7684\u5FEB\u62A5\u5355\u4EF7\u660E\u7EC6\u5DF2\u4FDD\u5B58\u3002`);
      if (typeof onSavedHook === "function") {
        Promise.resolve().then(() => onSavedHook(date)).catch((error) => showToast("warning", `\u8865\u5F55\u5DF2\u4FDD\u5B58\uFF0C\u4F46\u5DE5\u4F5C\u533A\u5237\u65B0\u5931\u8D25\uFF1A${(error == null ? void 0 : error.message) || "\u8BF7\u91CD\u8BD5\u3002"}`));
      }
      return true;
    } catch (error) {
      if (mySave !== saveSeq || !isCurrent(myRequest, date, station)) return false;
      state.saveError = `${isNonOil ? "\u975E\u6CB9\u54C1\u8865\u5F55" : "\u5FEB\u62A5\u660E\u7EC6\u8865\u5F55"}\u4FDD\u5B58\u5931\u8D25\uFF1A${(error == null ? void 0 : error.message) || "\u8BF7\u7A0D\u540E\u91CD\u8BD5\u3002"}`;
      showToast("error", state.saveError);
      return false;
    } finally {
      if (mySave === saveSeq) state.saving = false;
    }
  }
  function guardNavigation() {
    if (state.saving) {
      showToast("warning", "\u8865\u5F55\u6B63\u5728\u4FDD\u5B58\uFF0C\u8BF7\u7B49\u5F85\u4FDD\u5B58\u5B8C\u6210\u540E\u518D\u5207\u6362\u3002");
      return false;
    }
    if (!state.dirty) return true;
    if (guardPending) return guardPending;
    guardPending = (async () => {
      var _a, _b;
      const choice = await ((_b = (_a = window.PetrolAppBridge) == null ? void 0 : _a.askUnsaved) == null ? void 0 : _b.call(_a));
      if (choice === "save") {
        for (const category of Array.from(dirtyKinds)) {
          if (!await saveSupplement(category)) return false;
        }
        return !state.dirty && !state.saving;
      }
      if (choice === "discard") {
        clearData();
        state.loadedDate = "";
        return true;
      }
      return false;
    })().catch((error) => {
      showToast("error", `\u79BB\u5F00\u8865\u5F55\u7F16\u8F91\u5668\u5931\u8D25\uFF1A${(error == null ? void 0 : error.message) || "\u8BF7\u91CD\u8BD5\u3002"}`);
      return false;
    }).finally(() => {
      guardPending = null;
    });
    return guardPending;
  }
  function isSupplementEditorActive() {
    var _a, _b;
    const mount = document.getElementById("supplement-editor-app");
    if (!(mount == null ? void 0 : mount.isConnected)) return false;
    for (let node = mount; node; node = node.parentElement) {
      if (node.hidden || ((_a = node.getAttribute) == null ? void 0 : _a.call(node, "aria-hidden")) === "true") return false;
    }
    const view = (_b = mount.closest) == null ? void 0 : _b.call(mount, ".view-panel");
    return !view || view.classList.contains("active");
  }
  function registerDraftGuard() {
    const bridge = window.PetrolAppBridge;
    if ((bridge == null ? void 0 : bridge.registerDraftGuard) && registeredBridge !== bridge) {
      unregisterDraftGuard == null ? void 0 : unregisterDraftGuard();
      unregisterDraftGuard = bridge.registerDraftGuard(guardNavigation, {
        owner: "supplement-editor",
        scope: "history-corrections",
        isActive: isSupplementEditorActive
      });
      registeredBridge = bridge;
    }
  }
  var SupplementEditor = {
    data: () => ({ state }),
    computed: {
      canSave() {
        return canSave() && !state.saving;
      },
      nonOilStatus() {
        if (state.loadError) return state.loadError;
        if (state.loading) return "\u6B63\u5728\u8BFB\u53D6\u8865\u5F55\u6570\u636E\u2026";
        if (state.loadedDate !== state.selectedDate) return "\u9009\u62E9\u4E1A\u52A1\u65E5\u540E\u8BFB\u53D6\u5DF2\u4FDD\u5B58\u7684\u8865\u5F55\u8BB0\u5F55\u3002";
        const saved = state.revisions.non_oil > 0 || state.nonOil.cash_amount !== "";
        return saved ? `\u5DF2\u4FDD\u5B58\uFF1A${state.nonOil.updatedAt || ""}\uFF0C\u8865\u5F55\u4EBA ${state.nonOil.recorded_by || "\u672A\u586B\u5199"}\u3002` : "\u5F53\u524D\u4E1A\u52A1\u65E5\u5C1A\u672A\u8865\u5F55\u975E\u6CB9\u54C1\u73B0\u91D1/POS\u91D1\u989D\u3002";
      },
      priceDetailStatus() {
        if (state.loadError) return state.loadError;
        if (state.loading) return "\u6B63\u5728\u8BFB\u53D6\u8865\u5F55\u6570\u636E\u2026";
        if (state.loadedDate !== state.selectedDate) return "\u672A\u8865\u5F55\u65F6\uFF0C\u9500\u552E\u65E5\u62A5\u4F1A\u660E\u786E\u6807\u6CE8\u201C\u5F85\u5F55\u5165\u201D\uFF0C\u4E0D\u4F1A\u4F2A\u9020\u5BA2\u6237\u5FEB\u62A5\u660E\u7EC6\u3002";
        const saved = state.revisions.price_detail > 0 || state.priceDetail.rows.length > 0;
        return saved ? `\u5DF2\u4FDD\u5B58 ${state.priceDetail.rows.length} \u6761\u660E\u7EC6\uFF1A${state.priceDetail.updatedAt || ""}\uFF0C\u8865\u5F55\u4EBA ${state.priceDetail.recorded_by || "\u672A\u586B\u5199"}\u3002` : "\u672A\u8865\u5F55\u65F6\uFF0C\u9500\u552E\u65E5\u62A5\u4F1A\u660E\u786E\u6807\u6CE8\u201C\u5F85\u5F55\u5165\u201D\uFF0C\u4E0D\u4F1A\u4F2A\u9020\u5BA2\u6237\u5FEB\u62A5\u660E\u7EC6\u3002";
      }
    },
    methods: {
      onDateChange(event) {
        return apiSelectDate(event.target.value, event.target);
      },
      retry() {
        if (state.selectedDate) loadSupplements(state.selectedDate);
      },
      edited(event) {
        var _a, _b;
        if (event.target.id !== "supplement-business-date" && !state.loading && !state.saving) {
          markDirty(((_b = (_a = event.target).closest) == null ? void 0 : _b.call(_a, ".supplement-detail")) ? "price_detail" : "non_oil");
        }
      },
      addRow() {
        state.priceDetail.rows.push(emptyRow());
        markDirty("price_detail");
      },
      removeRow(index) {
        state.priceDetail.rows.splice(Number(index), 1);
        markDirty("price_detail");
      },
      saveNonOil() {
        saveSupplement("non_oil");
      },
      savePriceDetail() {
        saveSupplement("price_detail");
      }
    },
    template: `
    <div @input="edited" @change="edited">
    <div class="panel-heading"><h2>\u4FEE\u6B63\u4E0E\u8865\u5145\u6570\u636E</h2><span>\u4EC5\u8865\u9F50\u8BA2\u5355\u65E0\u6CD5\u63A8\u5BFC\u7684\u4E1A\u52A1\u6570\u636E\uFF1B\u6240\u6709\u4FEE\u6539\u90FD\u4FDD\u7559\u64CD\u4F5C\u4EBA\u548C\u539F\u56E0\u3002</span></div>
    <div class="reference-import-controls supplement-controls">
      <label>\u4E1A\u52A1\u65E5<input id="supplement-business-date" type="date" :value="state.selectedDate" @change="onDateChange" /></label>
      <label>\u975E\u6CB9\u54C1\u73B0\u91D1/POS\u91D1\u989D<input id="non-oil-cash-amount" type="number" min="0" step="0.01" inputmode="decimal" placeholder="\u5982 891.70" v-model="state.nonOil.cash_amount" :disabled="!canSave" /></label>
      <label>\u6536\u6B3E\u65B9\u5F0F<select id="non-oil-payment-method" v-model="state.nonOil.payment_method" :disabled="!canSave"><option value="\u73B0\u91D1">\u73B0\u91D1</option><option value="\u5BCC\u53CB">\u5BCC\u53CB</option><option value="\u6613\u5B9D">\u6613\u5B9D</option><option value="\u4F1A\u5458\u5361">\u4F1A\u5458\u5361</option><option value="\u7535\u6C47">\u7535\u6C47</option></select></label>
      <label>\u8865\u5F55\u4EBA<input id="non-oil-recorded-by" type="text" placeholder="\u59D3\u540D\u6216\u5DE5\u53F7" v-model="state.nonOil.recorded_by" :disabled="!canSave" /></label>
      <label>\u8865\u5F55\u4F9D\u636E<input id="non-oil-reason" type="text" placeholder="POS\u73ED\u7ED3\u5355\u53F7\u3001\u6838\u5BF9\u8BF4\u660E" v-model="state.nonOil.reason" :disabled="!canSave" /></label>
      <button id="save-non-oil-supplement" class="secondary-button" type="button" :disabled="!canSave" @click="saveNonOil">\u4FDD\u5B58\u975E\u6CB9\u54C1\u8865\u5F55</button>
    </div>
    <p id="non-oil-supplement-status" class="field-hint" role="status">{{ nonOilStatus }}</p>
    <p v-if="state.saveError" id="supplement-save-error" class="field-hint" role="alert">{{ state.saveError }}\u3002\u5982\u4FEE\u8BA2\u53F7\u5DF2\u53D8\u5316\uFF0C\u8BF7\u91CD\u65B0\u8BFB\u53D6\u6700\u65B0\u8BB0\u5F55\u540E\u518D\u4FDD\u5B58\uFF08\u91CD\u65B0\u8BFB\u53D6\u4F1A\u8986\u76D6\u5F53\u524D\u672A\u4FDD\u5B58\u8F93\u5165\uFF09\u3002</p>
    <button v-if="state.loadError || state.saveError" id="supplement-retry" class="secondary-button" type="button" :disabled="state.loading || state.saving" @click="retry">\u91CD\u65B0\u8BFB\u53D6\u8865\u5F55\u6570\u636E</button>
    <div class="supplement-detail">
      <div class="panel-heading"><h3>\u5FEB\u62A5\u5355\u4EF7\u660E\u7EC6</h3><span>\u8BA2\u5355\u660E\u7EC6\u65E0\u6CD5\u53EF\u9760\u590D\u539F\u65F6\u518D\u586B\u5199\u3002</span></div>
      <div id="price-detail-rows" class="price-detail-rows">
        <p v-if="!state.priceDetail.rows.length" class="field-hint">\u5C1A\u65E0\u660E\u7EC6\u884C\u3002\u8BF7\u4F9D\u636E\u5BA2\u6237\u5FEB\u62A5\u6216\u7ECF\u6838\u5BF9\u7684\u5355\u4EF7\u660E\u7EC6\u65B0\u589E\u3002</p>
        <template v-else>
          <div class="price-detail-head"><span>\u6CB9\u54C1</span><span>\u5355\u4EF7</span><span>\u4ECA\u65E5\u9500\u91CF(L)</span><span>\u524D\u65E5\u9500\u91CF(L)</span><span>\u8F66\u6D41\u91CF</span><span>\u7D2F\u8BA1\u5428\u6570</span><span></span></div>
          <div v-for="(row, index) in state.priceDetail.rows" :key="index" class="price-detail-row">
            <select v-model="row.oil" :disabled="!canSave"><option value="92#">92#</option><option value="95#">95#</option><option value="0#">0#</option></select>
            <input v-model="row.unit_price" type="number" step="0.01" inputmode="decimal" :disabled="!canSave" />
            <input v-model="row.today_volume" type="number" step="0.01" inputmode="decimal" :disabled="!canSave" />
            <input v-model="row.previous_volume" type="number" step="0.01" inputmode="decimal" :disabled="!canSave" />
            <input v-model="row.traffic_count" type="number" step="0.01" inputmode="decimal" :disabled="!canSave" />
            <input v-model="row.cumulative_tons" type="number" step="0.01" inputmode="decimal" :disabled="!canSave" />
            <button type="button" class="ghost-button" :disabled="!canSave" @click="removeRow(index)">\u5220\u9664</button>
          </div>
        </template>
      </div>
      <div class="reference-import-controls supplement-controls">
        <button id="add-price-detail-row" class="secondary-button" type="button" :disabled="!canSave" @click="addRow">\u65B0\u589E\u660E\u7EC6\u884C</button>
        <label>\u8865\u5F55\u4EBA<input id="price-detail-recorded-by" type="text" placeholder="\u59D3\u540D\u6216\u5DE5\u53F7" v-model="state.priceDetail.recorded_by" :disabled="!canSave" /></label>
        <label>\u8865\u5F55\u4F9D\u636E<input id="price-detail-reason" type="text" placeholder="\u5BA2\u6237\u5FEB\u62A5\u3001\u6838\u5BF9\u8BF4\u660E" v-model="state.priceDetail.reason" :disabled="!canSave" /></label>
        <button id="save-price-detail-supplement" class="secondary-button" type="button" :disabled="!canSave" @click="savePriceDetail">\u4FDD\u5B58\u5FEB\u62A5\u660E\u7EC6\u8865\u5F55</button>
      </div>
      <p id="price-detail-supplement-status" class="field-hint" role="status">{{ priceDetailStatus }}</p>
    </div>
    </div>
  `
  };
  var mountedApp = null;
  function apiSelectDate(date, input) {
    const intent = ++dateIntent;
    const restore = () => {
      if (intent === dateIntent && input) input.value = state.selectedDate;
      return false;
    };
    const select = () => {
      if (intent !== dateIntent) return false;
      awaitingMainDate = false;
      if (date !== state.selectedDate) invalidate(true);
      state.selectedDate = date || "";
      state.loadedDate = "";
      state.loadError = "";
      clearData();
      if (date) return loadSupplements(date);
      invalidate(true);
      return false;
    };
    const allowed = guardNavigation();
    if (allowed === true) return select();
    if (allowed === false) return restore();
    return allowed.then((ok) => ok ? select() : restore());
  }
  window.PetrolSupplementEditor = {
    get mounted() {
      return Boolean(mountedApp);
    },
    mount() {
      var _a, _b;
      if (mountedApp) return true;
      if (!createApp) return false;
      const target = document.getElementById("supplement-editor-app");
      if (!target) return false;
      target.textContent = "";
      mountedApp = createApp(SupplementEditor).mount(target);
      registerDraftGuard();
      (_a = window.addEventListener) == null ? void 0 : _a.call(window, "petrol:app-bridge-ready", registerDraftGuard);
      (_b = window.addEventListener) == null ? void 0 : _b.call(window, "beforeunload", (event) => {
        if (!state.dirty && !state.saving) return;
        event.preventDefault();
        event.returnValue = "";
      });
      return true;
    },
    syncInitialStation,
    guardNavigation,
    selectDate(date) {
      return apiSelectDate(date);
    },
    setMainBusinessDate(date, changed) {
      if (changed || !date || awaitingMainDate || state.stationKey !== currentStation()) {
        if (date) awaitingMainDate = false;
        invalidate(true);
        state.stationKey = currentStation();
        state.selectedDate = date || "";
        state.loadedDate = "";
        state.loadError = "";
        clearData();
        return date ? loadSupplements(date) : Promise.resolve(false);
      }
      if (state.selectedDate === date && !state.saving && !state.dirty) return loadSupplements(date);
      return Promise.resolve(false);
    },
    resetForStation(stationKey) {
      invalidate(true);
      awaitingMainDate = true;
      state.stationKey = stationKey || "";
      state.selectedDate = "";
      state.loadedDate = "";
      state.loadError = "";
      clearData();
    },
    refreshCurrent() {
      if (state.selectedDate && !state.saving) return loadSupplements(state.selectedDate);
      return Promise.resolve(false);
    },
    setOnSaved(handler) {
      onSavedHook = handler;
    },
    getState() {
      return {
        selectedDate: state.selectedDate,
        loadedDate: state.loadedDate,
        stationKey: state.stationKey,
        loading: state.loading,
        loadError: state.loadError,
        saveError: state.saveError,
        saving: state.saving,
        dirty: state.dirty,
        revisions: __spreadValues({}, state.revisions),
        canSave: canSave(),
        nonOil: __spreadValues({}, state.nonOil),
        priceDetailRows: state.priceDetail.rows.length
      };
    }
  };
  window.PetrolSupplementEditor.mount();
})();
