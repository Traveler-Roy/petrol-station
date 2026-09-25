// 补录编辑器：历史业务日“修正与补充数据”区域的唯一状态所有者。
// app.js 只通过 setMainBusinessDate/selectDate/resetForStation 通知上下文事件；
// 日期、表单、修订号、加载、失败与保存全部由本模块管理，使用统一 API 层 PetrolStationAPI。
const { createApp, reactive } = window.PetrolVue || {};

const API = () => window.PetrolStationAPI || {};
const currentStation = () => {
  try { return API().currentStationName?.() || ""; } catch { return ""; }
};

const emptyRow = () => ({ oil: "92#", unit_price: "", today_volume: "", previous_volume: "", traffic_count: "", cumulative_tons: "" });

// 状态模型：selectedDate 为用户当前选择；loadedDate 为表单数据与修订号实际所属日期；
// 二者不一致、加载中、加载失败或保存中时均禁止保存。
const state = reactive({
  selectedDate: "",
  loadedDate: "",
  stationKey: "",
  loading: false,
  loadError: "",
  saveError: "",
  saving: false,
  dirty: false,
  nonOil: { cash_amount: "", payment_method: "现金", recorded_by: "", reason: "", updatedAt: "" },
  priceDetail: { rows: [], recorded_by: "", reason: "", updatedAt: "" },
  revisions: { non_oil: 0, price_detail: 0 },
});

let requestSeq = 0;
let saveSeq = 0;
let pendingGet = null;
let onSavedHook = null;
let awaitingMainDate = false;
let registeredBridge = null;
let unregisterDraftGuard = null;
let guardPending = null;
let dateIntent = 0;
const dirtyKinds = new Set();
function markDirty(category) { dirtyKinds.add(category); state.dirty = true; }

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
  return seq === requestSeq && state.selectedDate === date
    && state.stationKey === station && currentStation() === station;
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
  return Boolean(state.selectedDate && state.stationKey)
    && currentStation() === state.stationKey
    && state.selectedDate === state.loadedDate
    && !state.loading
    && !state.loadError
    && !state.saving;
}

function clearData() {
  dirtyKinds.clear();
  state.dirty = false;
  state.saveError = "";
  state.nonOil = { cash_amount: "", payment_method: "现金", recorded_by: "", reason: "", updatedAt: "" };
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
  const icons = { success: "✓", error: "✕", warning: "!", info: "i" };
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
    const nonOil = payload.supplements?.non_oil || null;
    state.nonOil = {
      cash_amount: nonOil?.data?.cash_amount ?? "",
      payment_method: nonOil?.data?.payment_method || "现金",
      recorded_by: nonOil?.recorded_by || "",
      reason: nonOil?.reason || "",
      updatedAt: nonOil?.updated_at || "",
    };
    state.revisions.non_oil = Number(nonOil?.revision) || 0;
    const priceDetail = payload.supplements?.price_detail || null;
    const rows = Array.isArray(priceDetail?.data?.rows) ? priceDetail.data.rows : [];
    state.priceDetail = {
      rows: rows.map((row) => ({ ...emptyRow(), ...row })),
      recorded_by: priceDetail?.recorded_by || "",
      reason: priceDetail?.reason || "",
      updatedAt: priceDetail?.updated_at || "",
    };
    state.revisions.price_detail = Number(priceDetail?.revision) || 0;
    state.loadedDate = date;
    state.loading = false;
    return true;
  } catch (error) {
    if (!isCurrent(mySeq, date, station)) {
      if (mySeq === requestSeq) syncInitialStation(currentStation());
      return false;
    }
    if (API().isAbortError?.(error)) {
      state.loading = false;
      return false;
    }
    // 加载失败：清除/隔离旧数据，保持保存不可用。
    clearData();
    state.loadedDate = "";
    state.loading = false;
    state.loadError = error?.message || "补录数据读取失败，请重试。";
    return false;
  }
}

async function saveSupplement(category) {
  if (!canSave() || state.saving) return false;
  const date = state.selectedDate;
  const station = state.stationKey;
  if (currentStation() !== station) return false;
  const isNonOil = category === "non_oil";
  if (isNonOil && (state.nonOil.cash_amount === "" || !Number.isFinite(Number(state.nonOil.cash_amount)))) {
    showToast("warning", "请填写非油品现金/POS金额。");
    return false;
  }
  if (!isNonOil && (!state.priceDetail.rows.length || state.priceDetail.rows.some((row) =>
    ["unit_price", "today_volume", "previous_volume", "traffic_count", "cumulative_tons"]
      .some((field) => row[field] === "" || !Number.isFinite(Number(row[field])))))) {
    showToast("warning", "请至少填写一条完整的快报单价明细。");
    return false;
  }
  const mySave = ++saveSeq;
  const myRequest = requestSeq;
  state.saving = true;
  const body = isNonOil
    ? {
      data: {
        cash_amount: Number(state.nonOil.cash_amount),
        payment_method: state.nonOil.payment_method || "现金",
      },
      recorded_by: state.nonOil.recorded_by.trim(),
      reason: state.nonOil.reason.trim(),
      expected_revision: state.revisions.non_oil,
    }
    : {
      data: { rows: state.priceDetail.rows.map((row) => ({
        oil: row.oil,
        unit_price: Number(row.unit_price),
        today_volume: Number(row.today_volume),
        previous_volume: Number(row.previous_volume),
        traffic_count: Number(row.traffic_count),
        cumulative_tons: Number(row.cumulative_tons),
      })) },
      recorded_by: state.priceDetail.recorded_by.trim(),
      reason: state.priceDetail.reason.trim(),
      expected_revision: state.revisions.price_detail,
    };
  try {
    const payload = await API().request(`/api/business-days/${encodeURIComponent(date)}/supplements/${category}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    // PUT 响应返回时复核站点、日期与请求代次：保存期间切日/切站的晚到响应不得修改新上下文。
    if (mySave !== saveSeq || !isCurrent(myRequest, date, station) || state.loadedDate !== date) return false;
    const supplement = payload?.supplement || null;
    const revision = Number(supplement?.revision) || 0;
    if (isNonOil) {
      state.revisions.non_oil = revision;
      if (supplement) {
        state.nonOil = {
          cash_amount: supplement.data?.cash_amount ?? "",
          payment_method: supplement.data?.payment_method || "现金",
          recorded_by: supplement.recorded_by || "",
          reason: supplement.reason || "",
          updatedAt: supplement.updated_at || "",
        };
      }
    } else {
      state.revisions.price_detail = revision;
      if (supplement) {
        const rows = Array.isArray(supplement.data?.rows) ? supplement.data.rows : [];
        state.priceDetail = {
          rows: rows.map((row) => ({ ...emptyRow(), ...row })),
          recorded_by: supplement.recorded_by || "",
          reason: supplement.reason || "",
          updatedAt: supplement.updated_at || "",
        };
      }
    }
    dirtyKinds.delete(category);
    state.dirty = dirtyKinds.size > 0;
    state.saveError = "";
    showToast("success", isNonOil ? `${date} 的非油品补录已保存。` : `${date} 的快报单价明细已保存。`);
    if (typeof onSavedHook === "function") {
      Promise.resolve().then(() => onSavedHook(date)).catch((error) =>
        showToast("warning", `补录已保存，但工作区刷新失败：${error?.message || "请重试。"}`));
    }
    return true;
  } catch (error) {
    if (mySave !== saveSeq || !isCurrent(myRequest, date, station)) return false;
    state.saveError = `${isNonOil ? "非油品补录" : "快报明细补录"}保存失败：${error?.message || "请稍后重试。"}`;
    showToast("error", state.saveError);
    return false;
  } finally {
    if (mySave === saveSeq) state.saving = false;
  }
}

function guardNavigation() {
  if (state.saving) {
    showToast("warning", "补录正在保存，请等待保存完成后再切换。");
    return false;
  }
  if (!state.dirty) return true;
  if (guardPending) return guardPending;
  guardPending = (async () => {
    const choice = await window.PetrolAppBridge?.askUnsaved?.();
    if (choice === "save") {
      for (const category of Array.from(dirtyKinds)) {
        if (!(await saveSupplement(category))) return false;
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
    showToast("error", `离开补录编辑器失败：${error?.message || "请重试。"}`);
    return false;
  }).finally(() => { guardPending = null; });
  return guardPending;
}

function isSupplementEditorActive() {
  const mount = document.getElementById("supplement-editor-app");
  if (!mount?.isConnected) return false;
  for (let node = mount; node; node = node.parentElement) {
    if (node.hidden || node.getAttribute?.("aria-hidden") === "true") return false;
  }
  const view = mount.closest?.(".view-panel");
  return !view || view.classList.contains("active");
}

function registerDraftGuard() {
  const bridge = window.PetrolAppBridge;
  if (bridge?.registerDraftGuard && registeredBridge !== bridge) {
    unregisterDraftGuard?.();
    unregisterDraftGuard = bridge.registerDraftGuard(guardNavigation, {
      owner: "supplement-editor",
      scope: "history-corrections",
      isActive: isSupplementEditorActive,
    });
    registeredBridge = bridge;
  }
}

const SupplementEditor = {
  data: () => ({ state }),
  computed: {
    canSave() { return canSave() && !state.saving; },
    nonOilStatus() {
      if (state.loadError) return state.loadError;
      if (state.loading) return "正在读取补录数据…";
      if (state.loadedDate !== state.selectedDate) return "选择业务日后读取已保存的补录记录。";
      const saved = state.revisions.non_oil > 0 || state.nonOil.cash_amount !== "";
      return saved
        ? `已保存：${state.nonOil.updatedAt || ""}，补录人 ${state.nonOil.recorded_by || "未填写"}。`
        : "当前业务日尚未补录非油品现金/POS金额。";
    },
    priceDetailStatus() {
      if (state.loadError) return state.loadError;
      if (state.loading) return "正在读取补录数据…";
      if (state.loadedDate !== state.selectedDate) return "未补录时，销售日报会明确标注“待录入”，不会伪造客户快报明细。";
      const saved = state.revisions.price_detail > 0 || state.priceDetail.rows.length > 0;
      return saved
        ? `已保存 ${state.priceDetail.rows.length} 条明细：${state.priceDetail.updatedAt || ""}，补录人 ${state.priceDetail.recorded_by || "未填写"}。`
        : "未补录时，销售日报会明确标注“待录入”，不会伪造客户快报明细。";
    },
  },
  methods: {
    onDateChange(event) { return apiSelectDate(event.target.value, event.target); },
    retry() { if (state.selectedDate) loadSupplements(state.selectedDate); },
    edited(event) {
      if (event.target.id !== "supplement-business-date" && !state.loading && !state.saving) {
        markDirty(event.target.closest?.(".supplement-detail") ? "price_detail" : "non_oil");
      }
    },
    addRow() { state.priceDetail.rows.push(emptyRow()); markDirty("price_detail"); },
    removeRow(index) { state.priceDetail.rows.splice(Number(index), 1); markDirty("price_detail"); },
    saveNonOil() { saveSupplement("non_oil"); },
    savePriceDetail() { saveSupplement("price_detail"); },
  },
  template: `
    <div @input="edited" @change="edited">
    <div class="panel-heading"><h2>修正与补充数据</h2><span>仅补齐订单无法推导的业务数据；所有修改都保留操作人和原因。</span></div>
    <div class="reference-import-controls supplement-controls">
      <label>业务日<input id="supplement-business-date" type="date" :value="state.selectedDate" @change="onDateChange" /></label>
      <label>非油品现金/POS金额<input id="non-oil-cash-amount" type="number" min="0" step="0.01" inputmode="decimal" placeholder="如 891.70" v-model="state.nonOil.cash_amount" :disabled="!canSave" /></label>
      <label>收款方式<select id="non-oil-payment-method" v-model="state.nonOil.payment_method" :disabled="!canSave"><option value="现金">现金</option><option value="富友">富友</option><option value="易宝">易宝</option><option value="会员卡">会员卡</option><option value="电汇">电汇</option></select></label>
      <label>补录人<input id="non-oil-recorded-by" type="text" placeholder="姓名或工号" v-model="state.nonOil.recorded_by" :disabled="!canSave" /></label>
      <label>补录依据<input id="non-oil-reason" type="text" placeholder="POS班结单号、核对说明" v-model="state.nonOil.reason" :disabled="!canSave" /></label>
      <button id="save-non-oil-supplement" class="secondary-button" type="button" :disabled="!canSave" @click="saveNonOil">保存非油品补录</button>
    </div>
    <p id="non-oil-supplement-status" class="field-hint" role="status">{{ nonOilStatus }}</p>
    <p v-if="state.saveError" id="supplement-save-error" class="field-hint" role="alert">{{ state.saveError }}。如修订号已变化，请重新读取最新记录后再保存（重新读取会覆盖当前未保存输入）。</p>
    <button v-if="state.loadError || state.saveError" id="supplement-retry" class="secondary-button" type="button" :disabled="state.loading || state.saving" @click="retry">重新读取补录数据</button>
    <div class="supplement-detail">
      <div class="panel-heading"><h3>快报单价明细</h3><span>订单明细无法可靠复原时再填写。</span></div>
      <div id="price-detail-rows" class="price-detail-rows">
        <p v-if="!state.priceDetail.rows.length" class="field-hint">尚无明细行。请依据客户快报或经核对的单价明细新增。</p>
        <template v-else>
          <div class="price-detail-head"><span>油品</span><span>单价</span><span>今日销量(L)</span><span>前日销量(L)</span><span>车流量</span><span>累计吨数</span><span></span></div>
          <div v-for="(row, index) in state.priceDetail.rows" :key="index" class="price-detail-row">
            <select v-model="row.oil" :disabled="!canSave"><option value="92#">92#</option><option value="95#">95#</option><option value="0#">0#</option></select>
            <input v-model="row.unit_price" type="number" step="0.01" inputmode="decimal" :disabled="!canSave" />
            <input v-model="row.today_volume" type="number" step="0.01" inputmode="decimal" :disabled="!canSave" />
            <input v-model="row.previous_volume" type="number" step="0.01" inputmode="decimal" :disabled="!canSave" />
            <input v-model="row.traffic_count" type="number" step="0.01" inputmode="decimal" :disabled="!canSave" />
            <input v-model="row.cumulative_tons" type="number" step="0.01" inputmode="decimal" :disabled="!canSave" />
            <button type="button" class="ghost-button" :disabled="!canSave" @click="removeRow(index)">删除</button>
          </div>
        </template>
      </div>
      <div class="reference-import-controls supplement-controls">
        <button id="add-price-detail-row" class="secondary-button" type="button" :disabled="!canSave" @click="addRow">新增明细行</button>
        <label>补录人<input id="price-detail-recorded-by" type="text" placeholder="姓名或工号" v-model="state.priceDetail.recorded_by" :disabled="!canSave" /></label>
        <label>补录依据<input id="price-detail-reason" type="text" placeholder="客户快报、核对说明" v-model="state.priceDetail.reason" :disabled="!canSave" /></label>
        <button id="save-price-detail-supplement" class="secondary-button" type="button" :disabled="!canSave" @click="savePriceDetail">保存快报明细补录</button>
      </div>
      <p id="price-detail-supplement-status" class="field-hint" role="status">{{ priceDetailStatus }}</p>
    </div>
    </div>
  `,
};

let mountedApp = null;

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
  get mounted() { return Boolean(mountedApp); },
  mount() {
    if (mountedApp) return true;
    if (!createApp) return false;
    const target = document.getElementById("supplement-editor-app");
    if (!target) return false;
    target.textContent = "";
    mountedApp = createApp(SupplementEditor).mount(target);
    registerDraftGuard();
    window.addEventListener?.("petrol:app-bridge-ready", registerDraftGuard);
    window.addEventListener?.("beforeunload", (event) => {
      if (!state.dirty && !state.saving) return;
      event.preventDefault();
      event.returnValue = "";
    });
    return true;
  },
  syncInitialStation,
  guardNavigation,
  selectDate(date) { return apiSelectDate(date); },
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
  setOnSaved(handler) { onSavedHook = handler; },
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
      revisions: { ...state.revisions },
      canSave: canSave(),
      nonOil: { ...state.nonOil },
      priceDetailRows: state.priceDetail.rows.length,
    };
  },
};

window.PetrolSupplementEditor.mount();
