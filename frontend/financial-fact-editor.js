import { PetrolStationAPI as api } from './api.js';
import { PetrolAppBridge } from './app-context.js';

const empty = () => ({ source: '', confirmed: false, pumps: [], price_tiers: [], settlements: [], discount_amount: '', discount_source: '' });
const copy = value => JSON.parse(JSON.stringify(value));

export const FinancialFactEditor = {
  props: { businessDate: String, stationName: String, staged: Boolean, stagedChannels: Array },
  emits: ['saved', 'staged-change'],
  data: () => ({ open: false, busy: false, error: '', notice: '', document: empty(), baseline: '', revision: 0, channels: [], permissions: null, settlement: null, reason: '', epoch: 0, unregister: null, permissionTimer: null }),
  computed: {
    dirty() { return Boolean(this.baseline && (JSON.stringify(this.document) !== this.baseline || this.reason.trim())); },
    readOnly() { return this.permissions?.can_modify === false; },
    availableChannels() { return this.channels.filter(row => row.active || this.document.settlements.some(item => item.channel_id === row.channel_id)); },
  },
  watch: {
    businessDate() { this.reset(); }, stationName() { this.reset(); },
    document: { deep: true, handler() { if (this.staged) this.emitStaged(); } },
    reason() { if (this.staged) this.emitStaged(); },
  },
  mounted() {
    if (this.staged) { this.load(); return; }
    this.unregister = PetrolAppBridge?.registerDraftGuard?.(() => this.guard(), {
      owner: `confirmed-financial-facts-${this.$.uid}`, scope: 'global',
      isActive: () => Boolean(this.$el?.closest('.view-panel')?.classList.contains('active') && !this.$el?.closest('[hidden]')),
    });
    this.permissionTimer = window.setInterval(() => this.refreshPermissions(), 30000);
    window.addEventListener('focus', this.refreshPermissions);
    window.addEventListener('beforeunload', this.beforeUnload);
  },
  beforeUnmount() { this.epoch++; this.unregister?.(); window.clearInterval(this.permissionTimer); window.removeEventListener('focus', this.refreshPermissions); window.removeEventListener('beforeunload', this.beforeUnload); },
  methods: {
    emitStaged() { this.$emit('staged-change', {business_date:this.businessDate,data:copy(this.document),reason:this.reason,expected_revision:0}); },
    beforeUnload(event) { if (this.dirty || this.busy) { event.preventDefault(); event.returnValue = ''; } },
    reset() { this.epoch++; this.busy = false; this.baseline = ''; this.document = empty(); this.permissions = null; this.settlement = null; this.error = ''; this.notice = ''; this.reason = ''; if (this.open) this.load(); },
    scope() { return `${this.stationName}|${this.businessDate}`; },
    async refreshPermissions() {
      if (!this.baseline || !this.businessDate || !this.stationName) return;
      const scope = this.scope();
      try {
        const response = await api.request(`/api/business-days/${encodeURIComponent(this.businessDate)}/mutation-permissions`, { stationName: this.stationName });
        if (scope === this.scope()) this.permissions = response;
      } catch { /* A subsequent save always checks the server policy again. */ }
    },
    async load() {
      if (!this.businessDate || !this.stationName) return;
      if (this.staged) { this.document=empty(); this.baseline=JSON.stringify(this.document); this.channels=this.stagedChannels || []; this.permissions=null; this.emitStaged(); return; }
      const epoch = ++this.epoch, scope = this.scope();
      this.busy = true; this.error = '';
      try {
        const response = await api.request(`/api/business-days/${encodeURIComponent(this.businessDate)}/financial-facts`, { stationName: this.stationName });
        if (epoch !== this.epoch || scope !== this.scope()) return;
        this.document = copy(response.data || empty()); this.baseline = JSON.stringify(this.document);
        this.revision = response.revision; this.channels = response.channels;
        this.permissions = response.mutation_permissions; this.settlement = response.settlement; this.reason = '';
      } catch (error) { if (epoch === this.epoch) this.error = error.message; }
      finally { if (epoch === this.epoch) this.busy = false; }
    },
    toggle(event) { this.open = event.target.open; if (this.open && !this.baseline) this.load(); },
    add(group) {
      if (this.busy || this.readOnly) return;
      if (group === 'pumps') this.document.pumps.push({ oil: '92#', gross_liters: '', returned_liters: '' });
      if (group === 'price_tiers') this.document.price_tiers.push({ oil: '92#', unit_price: '', net_liters: '' });
      if (group === 'settlements') this.document.settlements.push({ channel_id: '', fuel_sales: '', non_oil_sales: '', recharge_principal: '', recharge_bonus: '' });
    },
    async save() {
      if (this.staged) return false;
      if (this.busy || this.readOnly || !this.baseline) return false;
      if (!this.reason.trim()) { this.error = '请填写本次确认或修订原因。'; return false; }
      const scope = this.scope(), epoch = this.epoch;
      this.busy = true; this.error = ''; this.notice = '';
      try {
        const response = await api.request(`/api/business-days/${encodeURIComponent(this.businessDate)}/financial-facts`, {
          method: 'PUT', stationName: this.stationName, headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ data: this.document, expected_revision: this.revision, reason: this.reason }),
        });
        if (scope !== this.scope() || epoch !== this.epoch) return false;
        this.document = copy(response.data); this.baseline = JSON.stringify(this.document); this.revision = response.revision;
        this.permissions = response.mutation_permissions; this.settlement = response.settlement; this.reason = '';
        this.notice = '已保存确认事实及修订记录。'; this.$emit('saved'); return true;
      } catch (error) { if (scope === this.scope() && epoch === this.epoch) this.error = error.message; return false; }
      finally { if (epoch === this.epoch) this.busy = false; }
    },
    async guard() {
      if (this.busy) return false;
      if (!this.dirty) return true;
      const choice = await PetrolAppBridge?.askUnsaved?.();
      if (choice === 'save') return this.save();
      if (choice === 'discard') { this.document = JSON.parse(this.baseline); this.reason = ''; return true; }
      return false;
    },
  },
  template: `<details class="financial-fact-editor" @toggle="toggle">
    <summary>确认泵码、挂牌价与收款事实</summary>
    <p>依据已核对资料填写。金额与升数保留原精度；无发生填0，缺失留空。会员消费计入销售结算，充值赠金单列。</p>
    <p v-if="staged">首次历史导入：本页资料将随本批确认一并保存。确认前不落库；保存后该历史日期只读。</p>
    <p v-if="readOnly" role="status">该日期只读；允许修改 {{ permissions.allowed_from }} 至 {{ permissions.allowed_to }}。</p>
    <p v-if="error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <form v-if="baseline" @submit.prevent="save">
      <fieldset :disabled="busy || readOnly">
        <label>资料来源<input v-model="document.source" maxlength="500" placeholder="已核对班报、挂牌记录、收款凭证" /></label>
        <h3>泵码与回罐（升）</h3>
        <div class="financial-table"><table><thead><tr><th>油品</th><th>泵码毛走字/L</th><th>确认回罐/L</th><th>操作</th></tr></thead><tbody>
          <tr v-for="(row,index) in document.pumps" :key="index"><td><input v-model="row.oil" aria-label="泵码油品" /></td><td><input v-model="row.gross_liters" inputmode="decimal" aria-label="泵码毛走字" /></td><td><input v-model="row.returned_liters" inputmode="decimal" aria-label="确认回罐" /></td><td><button type="button" @click="document.pumps.splice(index,1)">删除</button></td></tr>
        </tbody></table></div><button type="button" @click="add('pumps')">新增泵码油品</button>
        <h3>挂牌价档净量分配</h3>
        <div class="financial-table"><table><thead><tr><th>油品</th><th>挂牌价/元每升</th><th>该档净量/L</th><th>操作</th></tr></thead><tbody>
          <tr v-for="(row,index) in document.price_tiers" :key="index"><td><input v-model="row.oil" aria-label="价档油品" /></td><td><input v-model="row.unit_price" inputmode="decimal" aria-label="挂牌价" /></td><td><input v-model="row.net_liters" inputmode="decimal" aria-label="价档净量" /></td><td><button type="button" @click="document.price_tiers.splice(index,1)">删除</button></td></tr>
        </tbody></table></div><button type="button" @click="add('price_tiers')">新增确认价档</button>
        <h3>渠道收款（元）</h3>
        <div class="financial-table"><table><thead><tr><th>渠道</th><th>油品结算</th><th>非油品结算</th><th>充值本金</th><th>充值赠金</th><th>操作</th></tr></thead><tbody>
          <tr v-for="(row,index) in document.settlements" :key="index"><td><select v-model="row.channel_id" aria-label="结算渠道"><option value="">选择渠道</option><option v-for="channel in availableChannels" :key="channel.channel_id" :value="channel.channel_id">{{ channel.label }}{{ channel.active ? '' : '（已停用）' }}</option></select></td><td><input v-model="row.fuel_sales" inputmode="decimal" aria-label="油品结算" /></td><td><input v-model="row.non_oil_sales" inputmode="decimal" aria-label="非油品结算" /></td><td><input v-model="row.recharge_principal" inputmode="decimal" aria-label="充值本金" /></td><td><input v-model="row.recharge_bonus" inputmode="decimal" aria-label="充值赠金" /></td><td><button type="button" @click="document.settlements.splice(index,1)">删除</button></td></tr>
        </tbody></table></div><button type="button" @click="add('settlements')">新增渠道收款</button>
        <div class="financial-form-row"><label>明确优惠金额/元<input v-model="document.discount_amount" inputmode="decimal" /></label><label>优惠来源<input v-model="document.discount_source" /></label></div>
        <label class="financial-confirm"><input type="checkbox" v-model="document.confirmed" />已核对上述资料，确认作为财务事实</label>
        <label>确认或修订原因<input v-model="reason" maxlength="500" /></label>
        <button v-if="!staged" class="primary" type="submit">保存财务事实</button>
      </fieldset>
    </form>
    <p v-if="busy" role="status">正在读取或保存…</p>
    <section v-if="settlement" aria-label="确认财务复算"><h3>确认财务复算</h3>
      <ul v-if="!settlement.can_generate"><li v-for="(item,index) in settlement.missing_items" :key="index">{{ item.message }}</li></ul>
      <dl class="financial-metrics"><div v-for="(cell,key) in settlement.metrics" :key="key"><dt>{{ {net_liters:'泵码净量/L',fuel_receivable:'油品应收/元',fuel_settlement:'油品结算/元',sales_settlement:'销售结算/元',member_consumption:'会员消费/元',recharge_principal:'充值本金/元',recharge_bonus:'充值赠金/元',actual_refunds:'实际退款/元',net_cash_inflow:'资金净流入/元',discount:'明确优惠/元',unexplained_difference:'待核对差额/元'}[key] }}</dt><dd>{{ cell.missing ? '缺失／待确认' : cell.value }}</dd></div></dl>
    </section>
  </details>`,
};
