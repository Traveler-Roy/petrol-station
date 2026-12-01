import { PetrolStationAPI as api } from './api.js';
import { PetrolAppBridge as bridge } from './app-context.js';
import { reportSaveFailure } from './save-outcome.js';
import { dateReadOnly } from './business-date-permissions.js';
import { decimalSum, displayUnitPrice } from './report-number.js';

let mountedEditor = null;
const oilOrder = ['92#', '95#', '0#'];
const channels = { cash: '现金', member: 'IC卡', bank: '银行卡', third_party: '第三方' };
const priceType = { fixed: '固定优惠价', average: '渠道余单均价', actual: '成交单价', pending: '待核对' };
const priceForm = row => ({
  oil: row.oil,
  split_price: row.split_price || '',
  listed_price: row.listed_price || null,
  prices: row.prices?.length ? row.prices.slice() : [''],
});
const displayPrice = value => value == null ? '待核对' : displayUnitPrice(value);
export function guardDailyPrices() {
  return mountedEditor ? mountedEditor.guard() : true;
}

export const DailyPricesEditor = {
  props: { businessDate: String },
  data: () => ({ server: null, rows: [], baseline: '', average: 'weighted', saving: false, busy: false, error: '', notice: '',
    trial: null, refreshError: '', sequence: 0, unregister: null, loadedScope: '', channels, priceType, selectedOil: '92#' }),
  computed: {
    scope() { return `${api.currentStationName()}|${this.businessDate || ''}`; },
    config() {
      return { average: this.average, oils: this.rows.map(row => ({
        oil: row.oil, listed_price: row.listed_price, split_price: row.split_price,
        prices: row.prices.map(value => value.trim()).filter(Boolean),
      })) };
    },
    dirty() { return this.baseline !== '' && JSON.stringify(this.config) !== this.baseline; },
    readOnly() { return !this.server || dateReadOnly(this.server.mutation_permissions); },
    unavailable() { return this.busy || this.saving || this.readOnly || this.loadedScope !== this.scope; },
    selectedRow() { return this.rows.find(row => row.oil === this.selectedOil); },
    configuredPriceCount() { return this.config.oils.reduce((sum, row) => sum + row.prices.length, 0); },
    pendingVolumes() {
      const totals = {};
      for (const group of this.trial?.allocations || []) {
        if (group.kind !== 'pending') continue;
        const total = totals[group.oil] ||= { known: [], missing: 0 };
        total.known.push(group.known_liters);
        total.missing += group.missing_liters;
      }
      return totals;
    },
    matchedPrices() {
      return new Set((this.trial?.allocations || []).filter(group => group.kind === 'fixed')
        .map(group => group.oil + ':' + group.unit_price));
    },
  },
  watch: {
    scope: { immediate: true, handler() { this.load(); } },
    config: { deep: true, handler() { this.trial = null; if (this.dirty) this.notice = ''; } },
  },
  mounted() {
    mountedEditor = this;
    this.unregister = bridge.registerDraftGuard?.(() => this.guard(), { owner: 'daily-prices', scope: 'today' });
    window.addEventListener('beforeunload', this.beforeUnload);
  },
  beforeUnmount() {
    this.sequence += 1;
    if (mountedEditor === this) mountedEditor = null;
    this.unregister?.();
    window.removeEventListener('beforeunload', this.beforeUnload);
  },
  methods: {
    guard() {
      if (this.busy) return false;
      if (!this.dirty) return true;
      if (!window.confirm('今日优惠价尚未保存。放弃本次输入并离开？')) return false;
      this.adopt(this.server?.config);
      return true;
    },
    beforeUnload(event) {
      if (!this.dirty && !this.busy) return;
      event.preventDefault(); event.returnValue = '';
    },
    decimalSum, displayPrice,
    adopt(config) {
      this.average = config?.average || 'weighted';
      this.rows = oilOrder.map(oil => priceForm(config?.oils.find(row => row.oil === oil) || { oil }));
    },
    addPrice() {
      this.selectedRow.prices.push('');
      this.$nextTick(() => this.$el.querySelector('.daily-price-field:last-of-type input')?.focus());
    },
    removePrice(index) {
      const prices = this.selectedRow.prices;
      if (prices.length === 1) prices[0] = '';
      else prices.splice(index, 1);
    },
    async load() {
      const seq = ++this.sequence, scope = this.scope, day = this.businessDate, station = api.currentStationName();
      this.saving = false; this.refreshError = ''; this.server = null; this.loadedScope = ''; this.baseline = ''; this.rows = []; this.trial = null; this.error = ''; this.notice = '';
      if (!day || !station) return;
      this.busy = true;
      try {
        const value = await api.request(`/api/business-days/${encodeURIComponent(day)}/daily-prices`, { stationName: station });
        if (seq !== this.sequence || scope !== this.scope) return;
        this.server = value; this.adopt(value.config);
        this.selectedOil = value.required_oils[0] || oilOrder[0];
        this.baseline = JSON.stringify(this.config); this.loadedScope = scope;
      } catch (error) { if (seq === this.sequence && scope === this.scope) this.error = error.message; }
      finally { if (seq === this.sequence) this.busy = false; }
    },
    async reload() {
      if (this.busy || !this.guard()) return;
      await this.load();
    },
    reuse() {
      if (this.unavailable || !this.server.previous) return;
      if (this.dirty && !window.confirm('用上次价格替换当前未保存输入？')) return;
      const oils = this.rows.map(row => ({
        oil: row.oil, ...this.server.previous.config.oils.find(old => old.oil === row.oil), listed_price: row.listed_price,
      }));
      this.adopt({ oils, average: this.server.previous.config.average });
    },
    async refreshSavedDay() {
      const seq = this.sequence;
      this.refreshError = '';
      try {
        const scope = this.scope;
        const refreshed = await bridge.refreshBusinessDay?.(this.businessDate, { preserveWorkflowStep: true });
        if (seq !== this.sequence || scope !== this.scope) return;
        if (refreshed === false) throw new Error('工作台未刷新');
        this.busy = false;
        if (await bridge.showView?.('report-preview', undefined, 'handover-prices') === false)
          throw new Error('价档明细尚未打开');
      } catch (error) {
        if (seq === this.sequence) this.refreshError = reportSaveFailure(error, {committed:true}).message;
      }
    },
    async submit(save = false) {
      if (this.unavailable || !this.server.has_orders || (save && this.trial?.generation_error)) return;
      const formalBatchId = this.server.formal_batch_id;
      if (save && (this.server.has_saved_tiers || formalBatchId) && !window.confirm(formalBatchId
        ? '此业务日已生成正式报表。重新分档将替换已保存的价档及人工微调，保存后需重新生成正式报表。是否继续？'
        : '重新分档将替换已保存的价档及人工微调，已确认的回罐升数会带入。是否继续？')) return;
      const seq = this.sequence, scope = this.scope, station = api.currentStationName(), day = this.businessDate;
      const config = JSON.parse(JSON.stringify(this.config));
      this.busy = true; this.saving = save; this.error = ''; this.notice = '';
      try {
        const body = save ? { config, expected_revision: this.server.revision, confirmed_formal_batch_id: formalBatchId,
          financial_revision: this.server.financial_revision, source_bindings: this.server.source_bindings,
          reason: '按各油品的固定优惠价生成订单价档' } : { config };
        const value = await api.request(`/api/business-days/${encodeURIComponent(day)}/daily-prices${save ? '' : '/preview'}`,
          { method: save ? 'PUT' : 'POST', stationName: station, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        if (seq !== this.sequence || scope !== this.scope) return;
        if (save) {
          this.server = value; this.adopt(value.config); this.baseline = JSON.stringify(this.config);
          this.notice = '价档已生成。可在报表预览核对和微调净销量。';
          await this.$nextTick();
          if (seq !== this.sequence || scope !== this.scope) return;
        }
        if (seq === this.sequence && scope === this.scope) this.trial = value;
        if (save) await this.refreshSavedDay();
      } catch (error) { if (seq === this.sequence && scope === this.scope) this.error = error.message; }
      finally { if (seq === this.sequence) { this.busy = false; this.saving = false; } }
    },
  },
  template: `<section class="daily-prices-editor" aria-label="固定优惠价录入" :aria-busy="busy">
    <p v-if="busy" role="status">正在读取或计算…</p>
    <p v-if="error" role="alert" class="daily-price-error">{{ error }} <button type="button" :disabled="busy" @click="reload">重新读取</button></p>
    <p v-if="refreshError" role="alert">{{ refreshError }} <button type="button" :disabled="busy" @click="refreshSavedDay">重新打开价档明细</button></p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="server?.from_channel_prices" role="status">已将之前按渠道填写的价格汇总到对应油品。核对后可重新生成价档。</p>
    <p v-if="server && !server.has_orders">暂无已支付油品订单。</p>
    <fieldset :disabled="unavailable || !server?.has_orders" aria-label="固定优惠价">
      <p class="daily-price-help">未用券订单按「本次优惠价」匹配固定档，相差一分钱也可归入。其余订单按渠道求均价。留空时按成交单价四舍五入到分后归档。</p>
      <div class="daily-price-oil-tabs" role="group" aria-label="选择油品">
        <button v-for="row in rows" :key="row.oil" type="button" :aria-pressed="row.oil === selectedOil" @click="selectedOil = row.oil">{{ row.oil }}</button>
      </div>
      <div v-if="selectedRow" :key="selectedOil" class="daily-price-oil">
        <h3>{{ selectedOil }} 固定优惠价 <span>元/升</span></h3>
        <div class="daily-price-inputs">
          <div v-for="(price, index) in selectedRow.prices" :key="index" class="daily-price-field">
            <input v-model="selectedRow.prices[index]" data-decimals="2" min="0" inputmode="decimal" :aria-label="selectedOil + '固定优惠价 ' + (index+1)" placeholder="例如 7.80">
            <button v-if="price || selectedRow.prices.length > 1" type="button" @click="removePrice(index)" :aria-label="'删除固定优惠价 ' + (index+1)">×</button>
          </div>
          <button type="button" class="secondary-button daily-price-add" :disabled="selectedRow.prices.length >= 400" @click="addPrice">＋ 添加价格</button>
        </div>
      </div>
      <details v-if="configuredPriceCount || selectedRow?.split_price"><summary>余单均价与分组</summary>
        <label>当日均价算法 <select v-model="average"><option value="weighted">总实付 ÷ 总升数</option><option value="simple">逐笔成交单价的简单平均</option></select></label>
        <label v-if="selectedRow">{{ selectedOil }} 余单分界价（选填）
          <input v-model="selectedRow.split_price" inputmode="decimal" data-decimals="2" placeholder="同渠道分两组时填写">
        </label><p>按订单的「本次优惠价」分组，低于分界价一组，等于或高于一组。</p>
      </details>
      <div class="daily-price-actions">
        <button v-if="server?.previous?.config.oils.some(row => row.prices?.length)" type="button" class="text-button daily-price-reuse" @click="reuse">沿用 {{ server.previous.business_date }} 的价格</button>
        <button type="button" class="secondary-button" @click="submit(false)">试算价档</button>
        <button type="button" class="primary-button" :disabled="Boolean(trial?.generation_error)" @click="submit(true)">{{ saving ? '正在生成价档…' : '保存价格并生成价档' }}</button>
      </div>
    </fieldset>
    <template v-if="trial">
      <p v-if="trial.generation_error" role="alert" class="daily-price-error">{{ trial.generation_error }}</p>
      <p v-if="configuredPriceCount" role="status">已填写 {{ configuredPriceCount }} 个固定优惠价，本次匹配到 {{ matchedPrices.size }} 个价档。</p>
      <details v-if="trial.issues.length" open>
        <summary>{{ trial.issues.length }} 项订单待核对</summary>
        <ul><li v-for="(item,i) in trial.issues.slice(0,20)" :key="i">{{ item.oil }} · {{ item.order_no }} · {{ item.message }}</li></ul>
        <p v-if="trial.issues.length > 20">显示前 20 项，请结合原始订单核对。</p>
      </details>
      <div class="daily-price-results"><table><caption>价档计算结果（{{ trial.price_tiers.length }} 档）</caption>
        <thead><tr><th scope="col">油品</th><th scope="col">单价</th><th scope="col">净升数</th><th v-for="(label,key) in channels" :key="key" scope="col">{{ label }}升数</th></tr></thead>
        <tbody><tr v-for="row in trial.price_tiers" :key="row.report_tier_id">
          <td>{{ row.oil }}</td><td>{{ displayPrice(row.unit_price) }} <small v-if="matchedPrices.has(row.oil + ':' + row.unit_price)" class="sheet-fixed-discount">固定优惠价</small></td><td><template v-if="row.net_liters == null && pendingVolumes[row.oil]">已知 {{ decimalSum(pendingVolumes[row.oil].known) }} 升，缺 {{ pendingVolumes[row.oil].missing }} 笔升数</template><template v-else>{{ row.net_liters }}</template></td><td v-for="(label,key) in channels" :key="key">{{ row.report_channels[key] ?? '待核对' }}</td>
        </tr></tbody>
      </table></div>
      <details><summary>查看分组依据</summary><p v-for="(group,i) in trial.allocations" :key="i">{{ group.oil }} · {{ channels[group.channel] || '待核对渠道' }} · {{ priceType[group.kind] }} {{ displayPrice(group.unit_price) }} · {{ group.order_count }} 笔 · 已知 {{ group.known_liters }} 升<span v-if="group.missing_liters">，缺 {{ group.missing_liters }} 笔升数</span><span v-if="group.missing_paid">，缺 {{ group.missing_paid }} 笔实付金额</span></p></details>
    </template>
  </section>`,
};
