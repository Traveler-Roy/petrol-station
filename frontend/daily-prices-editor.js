import { PetrolStationAPI as api } from './api.js';
import { PetrolAppBridge as bridge } from './app-context.js';
import { dateReadOnly } from './business-date-permissions.js';
import { todayState } from './today-state.js';

let mountedEditor = null;
const oilOrder = ['92#', '95#', '0#'];
const compareOils = (left, right) => oilOrder.indexOf(left.oil) - oilOrder.indexOf(right.oil);
export function guardDailyPrices() {
  return mountedEditor ? mountedEditor.guard() : true;
}

export const DailyPricesEditor = {
  props: { businessDate: String },
  data: () => ({ server: null, rows: [], baseline: '', busy: false, error: '', notice: '',
    trial: null, sequence: 0, unregister: null, loadedScope: '', selectedOil: '92#' }),
  computed: {
    scope() { return `${api.currentStationName()}|${this.businessDate || ''}`; },
    config() { return { oils: this.rows.map(row => ({ oil: row.oil, prices: row.prices.slice(), listed_price: row.listed_price || null })) }; },
    dirty() { return this.baseline !== '' && JSON.stringify(this.config) !== this.baseline; },
    readOnly() { return !this.server || dateReadOnly(this.server.mutation_permissions); },
    unavailable() { return this.busy || this.readOnly || this.loadedScope !== this.scope; },
    remainingOils() { return ['92#','95#','0#'].filter(oil => !this.rows.some(row => row.oil === oil)); },
  },
  watch: {
    scope: { immediate: true, handler() { this.load(); } },
    config: { deep: true, handler() { if (this.dirty) { this.trial = null; this.notice = ''; } } },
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
      this.baseline = JSON.stringify(this.config);
      return true;
    },
    beforeUnload(event) {
      if (!this.dirty && !this.busy) return;
      event.preventDefault(); event.returnValue = '';
    },
    adopt(config, required = []) {
      const rows = (config?.oils || []).map(row => ({ oil: row.oil, prices: row.prices.slice(), listed_price: row.listed_price || this.server?.original_prices?.[row.oil]?.listed_price || '' }));
      for (const oil of required) if (!rows.some(row => row.oil === oil)) rows.push({ oil, prices: [''], listed_price: this.server?.original_prices?.[oil]?.listed_price || '' });
      this.rows = rows.sort(compareOils);
    },
    async load() {
      const seq = ++this.sequence, scope = this.scope, day = this.businessDate, station = api.currentStationName();
      this.server = null; this.loadedScope = ''; this.baseline = ''; this.rows = []; this.trial = null; this.error = ''; this.notice = '';
      if (!day || !station) return;
      this.busy = true;
      try {
        const value = await api.request(`/api/business-days/${encodeURIComponent(day)}/daily-prices`, { stationName: station });
        if (seq !== this.sequence || scope !== this.scope) return;
        this.server = value; this.adopt(value.config, value.required_oils);
        this.baseline = JSON.stringify(this.config); this.loadedScope = scope;
      } catch (error) { if (seq === this.sequence && scope === this.scope) this.error = error.message; }
      finally { if (seq === this.sequence) this.busy = false; }
    },
    async reload() {
      if (this.busy || !this.guard()) return;
      await this.load();
    },
    addOil() {
      const oil = this.remainingOils[0];
      if (oil) this.rows.push({ oil, prices: [''], listed_price: this.server?.original_prices?.[oil]?.listed_price || '' });
      this.rows.sort(compareOils);
    },
    reuse() {
      if (this.unavailable || !this.server.previous) return;
      if (this.dirty && !window.confirm('用上次价格替换当前未保存输入？')) return;
      this.adopt({ oils: this.server.previous.config.oils.map(row => ({ ...row, listed_price: this.server.original_prices?.[row.oil]?.listed_price || '' })) }, this.server.required_oils);
    },
    async submit(save = false, apply = true) {
      if (this.unavailable) return;
      if (save && apply && this.server.has_saved_tiers && !window.confirm(
        '重新生成将替换已保存的价档单价、分类升数，撤销原确认状态。已在回罐步骤保存的数量会保留并重新归入原价档；旧价档回罐会带入回罐步骤供核对。原始油枪走字、收款、油罐和备注保留。确认重新生成？')) return;
      const seq = this.sequence, scope = this.scope, station = api.currentStationName(), day = this.businessDate;
      const config = JSON.parse(JSON.stringify(this.config));
      this.busy = true; this.error = ''; this.notice = '';
      try {
        const body = save ? { config, apply, expected_revision: this.server.revision,
          financial_revision: this.server.financial_revision, source_bindings: this.server.source_bindings,
          reason: apply ? '按今日优惠价重新生成订单价档，保留原走字和收款待核对' : '修订今日优惠价，保留已填价档待复核' } : { config };
        const value = await api.request(`/api/business-days/${encodeURIComponent(day)}/daily-prices${save ? '' : '/preview'}`,
          { method: save ? 'PUT' : 'POST', stationName: station, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        if (seq !== this.sequence || scope !== this.scope) return;
        if (save) {
          this.server = value; this.adopt(value.config, value.required_oils); this.baseline = JSON.stringify(this.config);
          this.notice = apply ? '今日价格和价档已保存，请继续回罐核对与补录。' : '价格已保存，原价档已保留；需要时再按新价格生成。';
          todayState.viewedWorkflowStep = 3;
          await bridge.refreshBusinessDay?.(day);
        }
        if (seq === this.sequence && scope === this.scope) this.trial = value;
      } catch (error) { if (seq === this.sequence && scope === this.scope) this.error = error.message; }
      finally { if (seq === this.sequence) this.busy = false; }
    },
  },
  template: `<section class="daily-prices-editor" aria-label="今日优惠价">
    <p v-if="busy" role="status">正在读取或计算，请稍候…</p>
    <p v-if="error" role="alert" class="daily-price-error">{{ error }} <button type="button" :disabled="busy" @click="reload">重新读取</button></p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="server">价格只用于 {{ businessDate }} 当前站点；仅统计已支付订单。收款表油品应收仍取订单实付合计。</p>
    <fieldset :disabled="unavailable">
      <button v-if="server?.previous" type="button" class="secondary-button" @click="reuse">沿用 {{ server.previous.business_date }} 的价格</button>
      <div v-for="(row,index) in rows" :key="row.oil" class="daily-price-oil">
        <h3>{{ row.oil === '0#' ? '0# 柴油' : row.oil }}</h3>
        <div class="daily-price-inputs">
          <label v-for="(price,i) in row.prices" :key="i">优惠价 {{ i+1 }}
            <span><input v-model="row.prices[i]" inputmode="decimal" :aria-label="row.oil+'优惠价'+(i+1)" placeholder="例如8.09" />
              <button type="button" @click="row.prices.splice(i,1)" :aria-label="'删除'+row.oil+'优惠价'+(i+1)">−</button></span>
          </label>
          <button type="button" class="secondary-button" :disabled="row.prices.length >= 100" @click="row.prices.push('')">＋ 添加优惠价</button>
          <label>原价（回罐归档价）<input v-model="row.listed_price" inputmode="decimal" :aria-label="row.oil+'原价'" /></label>
          <p v-if="server?.original_prices?.[row.oil]?.prices.length === 1">班报原价：{{ server.original_prices[row.oil].listed_price }} 元/升。可核对后修订。</p>
          <p v-else-if="server?.original_prices?.[row.oil]?.prices.length > 1" role="alert">班报存在多个原价：{{ server.original_prices[row.oil].prices.join('、') }}，请确认回罐归档原价。</p>
          <p v-else>班报未提供原价；有回罐时需填写原价。</p>
        </div>
        <button v-if="!server?.required_oils.includes(row.oil)" type="button" class="secondary-button" @click="rows.splice(index,1)">移除此油品</button>
      </div>
      <button v-if="remainingOils.length" type="button" class="secondary-button" @click="addOil">添加 {{ remainingOils[0] }} 价格</button>
      <div class="daily-price-actions">
        <button type="button" class="secondary-button" @click="submit(false)">试算价档</button>
        <button type="button" class="primary-button" @click="submit(true)">保存价格并生成价档</button>
        <button v-if="server?.has_saved_tiers" type="button" class="secondary-button" @click="submit(true,false)">仅保存价格，保留已填明细</button>
      </div>
    </fieldset>
    <template v-if="trial">
      <p v-if="trial.issues.length" role="alert">有 {{ trial.issues.length }} 笔订单待核对，尚不能保存完整价档。</p>
      <ul v-if="trial.issues.length"><li v-for="(item,i) in trial.issues.slice(0,20)" :key="i">{{ item.oil }} · {{ item.order_no }}：{{ item.message }}</li></ul>
      <div class="daily-price-results"><table><caption>价档试算（{{ trial.price_tiers.length }} 档）</caption>
        <thead><tr><th>油品</th><th>单价</th><th>净升数</th><th>现金升数</th><th>IC卡升数</th><th>银行卡升数</th><th>第三方升数</th></tr></thead>
        <tbody><tr v-for="row in trial.price_tiers" :key="row.report_tier_id"><td>{{ row.oil }}</td><td>{{ row.unit_price }}</td><td>{{ row.net_liters }}</td><td>{{ row.report_channels.cash }}</td><td>{{ row.report_channels.member }}</td><td>{{ row.report_channels.bank }}</td><td>{{ row.report_channels.third_party }}</td></tr></tbody>
      </table></div>
      <details><summary>查看分组依据</summary><p v-for="(group,i) in trial.allocations" :key="i">{{ group.oil }} · {{ ({cash:'现金',member:'IC卡',bank:'银行卡',third_party:'第三方'})[group.channel] }} · {{ group.kind === 'fixed' ? '固定价' : '区间平均价' }} {{ group.unit_price }} · {{ group.order_count }} 笔 · {{ group.liters }} 升 · 实付 {{ group.paid_amount }} 元</p></details>
    </template>
  </section>`,
};
