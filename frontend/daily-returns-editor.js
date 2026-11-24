import { PetrolStationAPI as api } from './api.js';
import { PetrolAppBridge as bridge } from './app-context.js';
import { dateReadOnly } from './business-date-permissions.js';
import { todayState } from './today-state.js';

// Empty form input means no return; malformed/nonzero values retain backend validation.
export function returnLitersInput(value) {
  const text = value == null ? '' : String(value).trim();
  return text === '' || /^(?:0+(?:\.0*)?|\.0+)$/.test(text) ? '0' : text;
}

let mountedEditor = null;
export function guardDailyReturns() { return mountedEditor ? mountedEditor.guard() : true; }

export const DailyReturnsEditor = {
  props: { businessDate: String },
  data: () => ({ server: null, rows: [], baseline: '', busy: false, error: '', notice: '', sequence: 0, loadedScope: '', unregister: null }),
  computed: {
    scope() { return `${api.currentStationName()}|${this.businessDate || ''}`; },
    value() { return { rows: this.rows.map(r => ({ oil: r.oil, liters: returnLitersInput(r.liters) })), original_prices: Object.fromEntries(this.rows.filter(r=>r.listed_price).map(r=>[r.oil,r.listed_price])) };  },
    dirty() { return this.baseline !== '' && JSON.stringify(this.value) !== this.baseline; },
    unavailable() { return this.busy || !this.server || dateReadOnly(this.server.mutation_permissions) || this.loadedScope !== this.scope; },
  },
  watch: { scope: { immediate: true, handler() { this.load(); } } },
  mounted() {
    mountedEditor = this;
    this.unregister = bridge.registerDraftGuard?.(() => this.guard(), { owner: 'daily-returns', scope: 'today' });
    window.addEventListener('beforeunload', this.beforeUnload);
  },
  beforeUnmount() {
    this.sequence += 1;
    if (mountedEditor === this) mountedEditor = null;
    this.unregister?.(); window.removeEventListener('beforeunload', this.beforeUnload);
  },
  methods: {
    guard() {
      if (this.busy) return false;
      if (!this.dirty) return true;
      if (!window.confirm('回罐核对尚未保存。放弃本次输入并离开？')) return false;
      this.baseline = JSON.stringify(this.value); return true;
    },
    beforeUnload(event) { if (this.dirty || this.busy) { event.preventDefault(); event.returnValue = ''; } },
    adopt(value) {
      this.server = value; this.rows = value.rows.map(r => ({ ...r, liters: returnLitersInput(r.liters) }));
      this.baseline = JSON.stringify(this.value);
    },
    async load() {
      const seq = ++this.sequence, scope = this.scope, station = api.currentStationName(), day = this.businessDate;
      this.server = null; this.rows = []; this.baseline = ''; this.loadedScope = ''; this.error = ''; this.notice = '';
      if (!station || !day) return;
      this.busy = true;
      try {
        const value = await api.request(`/api/business-days/${encodeURIComponent(day)}/daily-returns`, { stationName: station });
        if (seq !== this.sequence || scope !== this.scope) return;
        this.adopt(value); this.loadedScope = scope;
      } catch (error) { if (seq === this.sequence && scope === this.scope) this.error = error.message; }
      finally { if (seq === this.sequence) this.busy = false; }
    },
    async reload() { if (!this.busy && this.guard()) await this.load(); },
    difference(row) {
      if (row.difference == null || !Number.isFinite(Number(returnLitersInput(row.liters)))) return '待核对';
      return (Number(row.difference) - Number(returnLitersInput(row.liters))).toFixed(3);
    },
    finishLiters(row) { if (row.liters == null || String(row.liters).trim() === '') row.liters = '0'; },
    async save() {
      if (this.unavailable) return;
      const seq = this.sequence, scope = this.scope, station = api.currentStationName(), day = this.businessDate;
      this.busy = true; this.error = ''; this.notice = '';
      try {
        const value = await api.request(`/api/business-days/${encodeURIComponent(day)}/daily-returns`, {
          method: 'PUT', stationName: station, headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ value: this.value, expected_revision: this.server.revision,
            financial_revision: this.server.financial_revision, source_bindings: this.server.source_bindings,
            reason: '按油品核对回罐，统一归入原价档' }),
        });
        if (seq !== this.sequence || scope !== this.scope) return;
        this.adopt(value); this.notice = '回罐已保存，价档走字已更新；销量和收款不增加。';
        todayState.viewedWorkflowStep = null;
        await bridge.refreshBusinessDay?.(day);
      } catch (error) { if (seq === this.sequence && scope === this.scope) this.error = error.message; }
      finally { if (seq === this.sequence) this.busy = false; }
    },
  },
  template: `<section class="daily-returns-editor" aria-label="回罐核对与补录" :aria-busy="busy">
    <header class="returns-heading"><h2>回罐核对</h2><p>填写各油品的回罐油量（升），保存后将自动更新价档。未填写按 0 处理。</p></header>
    <p v-if="busy" role="status" class="returns-feedback">正在读取或保存…</p>
    <p v-if="error" role="alert" class="returns-feedback daily-price-error">{{ error }} <button type="button" class="text-button" :disabled="busy" @click="reload">重新读取</button></p>
    <p v-if="notice" role="status" class="returns-feedback returns-success">{{ notice }}</p>
    <p v-if="server?.has_saved && !server.confirmed" role="alert" class="returns-feedback returns-warning">价格或来源资料已变化，已保留回罐输入，请重新核对并保存。</p>
    <fieldset :disabled="unavailable" class="returns-fields">
      <legend class="returns-sr-only">各油品回罐油量与原价</legend>
      <div v-if="rows.length" class="returns-table-scroll">
        <table class="returns-table">
          <caption class="returns-sr-only">按油品填写回罐油量，原价缺失或需修正时可补填。</caption>
          <thead><tr><th scope="col">油品</th><th scope="col">原价（元/升）</th><th scope="col">回罐油量（升）</th></tr></thead>
          <tbody><tr v-for="row in rows" :key="row.oil">
            <th scope="row">{{ row.oil }}</th>
            <td><input class="returns-price-input" v-model="row.listed_price" inputmode="decimal" :aria-label="row.oil+'回罐原价'" placeholder="填写原价" title="有回罐时需确认原价；缺失或有误时可修改" /></td>
            <td><input class="returns-liters-input" v-model="row.liters" @blur="finishLiters(row)" inputmode="decimal" :aria-label="row.oil+'回罐升数'" placeholder="0" /></td>
          </tr></tbody>
        </table>
      </div>
      <p v-if="server && !rows.length" class="returns-empty">当天无油品需要核对，可保存完成此步骤。</p>
      <button type="button" class="primary-button returns-save" @click="save">{{ busy ? '正在处理…' : '保存回罐并更新价档' }}</button>
    </fieldset>
    <details v-if="rows.length" class="returns-reference">
      <summary>查看班报与订单核对资料</summary>
      <p>差额仅供核对，不自动认定为回罐油量；有回罐时请按实际记录填写。</p>
      <div v-for="row in rows" :key="row.oil"><strong>{{ row.oil }}</strong><p>班报走字 {{ row.gross_liters ?? '未提供' }} 升 · 已支付订单 {{ row.order_liters ?? '待核对' }} 升 · 差额 {{ row.difference ?? '无法计算' }} 升</p><p>{{ row.source }}。扣除回罐后，剩余差额：{{ difference(row) }} 升。</p></div>
    </details>
  </section>`,
};
