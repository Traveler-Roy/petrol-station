
// 智能导入预览的唯一局部状态 owner。app.js 只负责 API 编排、对话框外壳和
// 成功后的业务日刷新；预览会话、文件选择和提交代次必须经本模块公共接口访问。
import { importsActions, importsState } from "./imports-state.js";
import { reactive } from "vue";
import { FinancialFactEditor } from './financial-fact-editor.js';

const state = reactive({
  items: [],
  preview: null,
  stationKey: "",
  mode: "order",
  committing: false,
  committed: false,
  session: 0,
  financialFacts: {},
});
let lastTrigger = null;

function normalizeMode(mode) { return mode === "shift_report" ? "shift_report" : "order"; }
function currentSession(station, token) {
  return state.stationKey === (station || "") && state.session === token;
}
function notifySelectionChanged() {
  importsActions.updateSmartImportConfirmState?.();
}
function cloneItems(items) {
  return (items || []).map((item) => ({
    ...item,
    checked: Boolean(item.checked),
    excludeInvalidRowsConfirmed: Boolean(item.excludeInvalidRowsConfirmed),
    handoverHintsConfirmed: Boolean(item.handoverHintsConfirmed),
    orderBusinessDate: item.orderBusinessDate || "",
  }));
}

export const SmartImportPreviewList = {
  components: { FinancialFactEditor },
  data() { return { state, imports: importsState }; },
  computed: {
    historicalDates() { return (state.preview?.historical_initial_dates || []).filter(day => state.items.some(item => item.checked && (item.orderBusinessDate ? item.orderBusinessDate === day : item.dates.split(',').includes(day)))); },
  },
  methods: {
    setItems(items) { state.items = cloneItems(items); },
    stageFinancial(entry) { state.financialFacts[entry.business_date]=entry; },
    setSelected(item, checked) { item.checked = Boolean(checked); notifySelectionChanged(); },
    setExcludedRowsConfirmed(item, checked) { item.excludeInvalidRowsConfirmed = Boolean(checked); notifySelectionChanged(); },
    setHandoverHintsConfirmed(item, checked) { item.handoverHintsConfirmed=Boolean(checked); notifySelectionChanged(); },
    setOrderBusinessDate(item, date) {
      item.orderBusinessDate = date || "";
      if (item.orderBusinessDate) item.dates = item.orderBusinessDate;
      notifySelectionChanged();
    },
  },
  template: `
    <section v-if="state.preview?.saved_business_dates?.length" class="smart-import-saved-reason"><p>本批涉及已有资料：{{ state.preview.saved_business_dates.join('、') }}。若补充或修改已有资料，必须填写本次原因；完全重复资料保持幂等。</p><label>本次补充或修订原因<input v-model="imports.replacementReason" maxlength="500" placeholder="按本次实际核对情况填写" /></label></section>
    <section v-if="historicalDates.length" aria-label="首次历史资料确认"><h3>首次历史资料：补齐后整批确认</h3>
      <article v-for="day in historicalDates" :key="day"><h4>{{ day }}</h4><FinancialFactEditor :business-date="day" :station-name="state.stationKey" :staged="true" :staged-channels="state.preview.settlement_channels" @staged-change="stageFinancial" /></article>
    </section>
    <article v-for="item in state.items" :key="item.id" :class="['smart-import-file-row', item.status, { 'needs-attention': item.needsAttention }]" :data-smart-import-file-id="item.id" :data-smart-import-kind="item.kind" :data-smart-import-original-kind="item.originalKind" :data-smart-import-dates="item.dates" :data-smart-import-expected-date="item.expectedDate" :data-smart-import-business-date-mismatch="item.businessDateMismatch ? 'true' : 'false'">
      <input class="smart-import-selection" type="checkbox" :checked="item.checked" :disabled="item.disabled" :aria-label="'选择 ' + item.filename" @change="setSelected(item, $event.target.checked)" />
      <div class="smart-import-file-content">
        <strong>{{ item.filename }}</strong><span class="smart-import-file-meta">{{ item.kindLabel }} · {{ item.dateLabel }}</span>
        <small v-for="(message, index) in item.messages" :key="index" class="smart-import-file-message">{{ message }}</small>
        <details v-if="item.handoverHints?.length"><summary>交班前后10分钟：人工匹配提示（{{ item.handoverHints.length }}）</summary><ul><li v-for="(hint,index) in item.handoverHints" :key="index">订单 {{ hint.order_no }}：支付 {{ hint.payment_time }}，距交接 {{ hint.offset_minutes }} 分钟；候选业务日 {{ hint.candidate_business_date }}。</li></ul><p>这些提示用于核对；不会拆分整份工作簿。</p></details>
        <label v-if="item.handoverHints?.length"><input type="checkbox" :checked="item.handoverHintsConfirmed" @change="setHandoverHintsConfirmed(item,$event.target.checked)" />已人工核对交班时间及本工作簿归属日期</label>
        <template v-if="item.requiresRowExclusion"><details class="smart-import-row-errors"><summary>查看 {{ item.invalidRows.length }} 行异常明细</summary><ul><li v-for="issue in item.invalidRows" :key="issue.key">{{ issue.text }}</li></ul></details><label class="smart-import-row-exclusion"><input type="checkbox" class="smart-import-row-exclusion-confirm" :checked="item.excludeInvalidRowsConfirmed" @change="setExcludedRowsConfirmed(item, $event.target.checked)"><span>我已核对上述行，确认仅排除这些异常记录后导入其余订单。</span></label></template>
        <label v-if="item.needsBusinessDate" class="smart-import-reference-date"><span>整张表归入</span><select class="smart-import-order-date" :value="item.orderBusinessDate" @change="setOrderBusinessDate(item, $event.target.value)"><option value="">请选择业务日</option><option v-for="option in item.dateOptions" :key="option.value" :value="option.value">{{ option.label }}</option></select></label>
        <small v-if="item.wrongEntryMessage" class="smart-import-file-message">{{ item.wrongEntryMessage }}</small><small v-if="item.hiddenReference" class="smart-import-file-message">该文件不属于日常导入内容，已跳过。</small>
      </div>
      <span :class="['smart-import-state', item.status]" :aria-label="item.initialState">{{ item.initialState }}</span>
    </article>
  `,
};

function renderItems(items) { state.items = cloneItems(items); return true; }

function applyResults(files) {
  const byId = {};
  (files || []).forEach((file) => { byId[file.id] = file; });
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
    if (result.status === "rolled_back") {
      if (!messages.includes("整批回滚，尚未保存，可修正后重试。")) messages.push("整批回滚，尚未保存，可修正后重试。");
      return { ...item, messages };
    }
    return {
      ...item,
      messages,
      status: imported ? "imported" : (conflict ? "conflict" : "skipped"),
      checked: imported || (conflict && replacementAllowed),
      disabled: !conflict || !replacementAllowed,
      needsAttention: false,
      initialState: imported ? "已导入" : (conflict ? (replacementAllowed ? "待确认替换" : "源文件需修正") : "已跳过"),
    };
  });
  notifySelectionChanged();
  return true;
}

export const PetrolSmartImportPreviewList = {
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
    state.financialFacts = {};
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
  finishCommit(token) { if (state.session === token) state.committing = false; },
  isCurrent(station, token) { return currentSession(station, token); },
  markCommitted(replacementRequired) {
    state.committed = !replacementRequired;
    if (!replacementRequired) state.preview = null;
  },
  discard() {
    if (state.committing) return null;
    const discarded = { previewId: state.preview?.preview_id || null, lastTrigger };
    state.session += 1;
    state.items = [];
    state.financialFacts = {};
    state.preview = null;
    state.stationKey = "";
    state.mode = "order";
    state.committed = false;
    lastTrigger = null;
    return discarded;
  },
  getMode() { return state.mode; },
  hasPreview() { return Boolean(state.preview); },
  isCommitting() { return state.committing; },
  isCommitted() { return state.committed; },
  getSelectedItems() { return state.items.filter((item) => item.checked); },
  getSelections() {
    return state.items.map((item) => ({
      file_id: item.id,
      selected: Boolean(item.checked),
      order_business_date: item.needsBusinessDate ? item.orderBusinessDate || null : null,
      confirm_exclude_invalid_rows: Boolean(item.excludeInvalidRowsConfirmed),
      confirm_handover_hints: Boolean(item.handoverHintsConfirmed),
    }));
  },
  getFinancialFacts() {
    const selected = state.items.filter(item => item.checked);
    return Object.values(state.financialFacts).filter(entry => selected.some(item => item.orderBusinessDate ? item.orderBusinessDate===entry.business_date : item.dates.split(',').includes(entry.business_date)));
  },
  getState() {
    return {
      previewId: state.preview?.preview_id || null,
      stationKey: state.stationKey,
      mode: state.mode,
      committing: state.committing,
      committed: state.committed,
      session: state.session,
      items: cloneItems(state.items),
    };
  },
  render: renderItems,
  applyResults,
  clear() {
    state.items = [];
    return true;
  },
};
