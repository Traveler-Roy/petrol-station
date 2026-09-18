const { createApp } = window.PetrolVue || {};

const SmartImportPreviewList = {
  props: ["items"],
  data() { return { current: this.items || [] }; },
  methods: {
    setItems(items) { this.current = items || []; },
    applyResults(files) {
      const byId = {};
      (files || []).forEach((file) => { byId[file.id] = file; });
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
      return true;
    },
  },
  template: `
    <article v-for="item in current" :key="item.id" :class="['smart-import-file-row', item.status, { 'needs-attention': item.needsAttention }]" :data-smart-import-file-id="item.id" :data-smart-import-kind="item.kind" :data-smart-import-original-kind="item.originalKind" :data-smart-import-dates="item.dates" :data-smart-import-expected-date="item.expectedDate" :data-smart-import-business-date-mismatch="item.businessDateMismatch ? 'true' : 'false'">
      <input class="smart-import-selection" type="checkbox" :checked="item.checked" :disabled="item.disabled" :aria-label="'选择 ' + item.filename" />
      <div class="smart-import-file-content">
        <strong>{{ item.filename }}</strong><span class="smart-import-file-meta">{{ item.kindLabel }} · {{ item.dateLabel }}</span>
        <small v-for="(message, index) in item.messages" :key="index" class="smart-import-file-message">{{ message }}</small>
        <template v-if="item.requiresRowExclusion"><details class="smart-import-row-errors"><summary>查看 {{ item.invalidRows.length }} 行异常明细</summary><ul><li v-for="issue in item.invalidRows" :key="issue.key">{{ issue.text }}</li></ul></details><label class="smart-import-row-exclusion"><input type="checkbox" class="smart-import-row-exclusion-confirm"><span>我已核对上述行，确认仅排除这些异常记录后导入其余订单。</span></label></template>
        <label v-if="item.needsBusinessDate" class="smart-import-reference-date"><span>整张表归入</span><select class="smart-import-order-date"><option value="">请选择业务日</option><option v-for="option in item.dateOptions" :key="option.value" :value="option.value">{{ option.label }}</option></select></label>
        <small v-if="item.wrongEntryMessage" class="smart-import-file-message">{{ item.wrongEntryMessage }}</small><small v-if="item.hiddenReference" class="smart-import-file-message">该文件不属于日常导入内容，已跳过。</small>
      </div>
      <span :class="['smart-import-state', item.status]" :aria-label="item.initialState">{{ item.initialState }}</span>
    </article>
  `,
};

let record = null;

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
  },
};
