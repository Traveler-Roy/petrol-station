import { effectivePermissions } from './history-protection.js';
import { PetrolStationAPI as api } from './api.js';
import { PetrolAppBridge } from './app-context.js';
import { reportFactMethods, reportEntryFields, reportFactTemplate } from './report-fact-entry.js';
import { FinancialMaintenance } from './financial-maintenance.js';
import { reportFactDirty, activePumpIndices } from './report-fact-scope.js';

const empty = () => ({ source: '', confirmed: false, pumps: [], price_tiers: [], settlements: [], discount_amount: '', discount_source: '' });
const copy = value => JSON.parse(JSON.stringify(value));
const reportDocument = (response, inline) => {
  const result=copy(response.data || (inline && response.reference_data) || empty());
  if(inline){
    const ids=new Set((result.settlements||[]).map(row=>row.channel_id));
    const added=(response.reference_data?.settlements||[]).filter(row=>!ids.has(row.channel_id));
    if(added.length){result.settlements.push(...copy(added));result.confirmed=false;}
  }
  return result;
};

export const FinancialFactEditor = {
  components: {FinancialMaintenance},
  props: { initialView: Object, reportInline: Boolean, showPumpHistory: {type: Boolean, default: true}, activeReport: String, businessDate: String, stationName: String, staged: Boolean, stagedChannels: Array, stagedDraft: Object, stagedBusy: Boolean, managed: Boolean, managedPermissions: Object, externalBusy: Boolean },
  emits: ['saved', 'loaded', 'staged-change', 'draft-change', 'entry-applied'],
  data: () => ({ entry: null, open: false, busy: false, savingAll: false, maintenance: null, error: '', notice: '', document: empty(), baseline: '', revision: 0, reportTokens: {}, channels: [], permissions: null, settlement: null, reason: '', history: [], restoring: false, epoch: 0, unregister: null, permissionTimer: null }),
  computed: {
    entryFields() { return reportEntryFields[this.entry?.group] || []; },
    entryTitle() { return {pumps:'泵码与回罐',price_tiers:'挂牌价档',settlements:'渠道收款',discount:'优惠凭证'}[this.entry?.group] || ''; },
    dirty() { return this.factDirty || Boolean(this.entry) || Boolean(this.maintenance?.dirty); },
    actionBusy() { return this.busy || this.savingAll || Boolean(this.maintenance?.busy); },
    factDirty() { return Boolean(this.baseline && (JSON.stringify(this.document) !== this.baseline || this.reason.trim())); },
    reportDirty() { return Boolean(this.baseline && reportFactDirty(this.document,JSON.parse(this.baseline),this.activeReport)); },
    datePermissions() { return effectivePermissions(this.managedPermissions || this.permissions); },
    readOnly() { return this.datePermissions?.can_modify === false; },
    availableChannels() { return this.channels.filter(row => row.active || this.document.settlements.some(item => item.channel_id === row.channel_id)); },
    unlinkedPumps() {
      const active=activePumpIndices(this.document);
      const linked=new Set((this.document.price_tiers||[]).filter(row=>row.report_row_id).map(row=>JSON.stringify([row.report_row_id,row.oil])));
      return (this.document.pumps||[]).map((row,index)=>({row,index,referenceOnly:!active.has(index)}))
        .filter(item=>!item.row.report_row_id||!linked.has(JSON.stringify([item.row.report_row_id,item.row.oil])));
    },
  },
  watch: {
    businessDate() { this.reset(); }, stationName() { this.reset(); },
    document: { deep: true, flush: 'sync', handler() { if (this.staged) this.emitStaged(); this.recordDraft(); if (this.reportInline && this.baseline && !this.restoring) this.$emit('draft-change'); } },
    reason() { if (this.staged) this.emitStaged(); },
  },
  mounted() {
    if (this.reportInline) { this.open = true; this.load(); }
    if (this.staged) { this.load(); return; }
    if (!this.managed) this.unregister = PetrolAppBridge?.registerDraftGuard?.(() => this.guard(), {
      owner: `confirmed-financial-facts-${this.$.uid}`, scope: 'global',
      isActive: () => Boolean(this.$el?.closest('.view-panel')?.classList.contains('active') && !this.$el?.closest('[hidden]')),
    });
    if (!this.managed) {
      this.permissionTimer = window.setInterval(() => this.refreshPermissions(), 30000);
      window.addEventListener('focus', this.refreshPermissions);
    }
    window.addEventListener('beforeunload', this.beforeUnload);
  },
  beforeUnmount() { this.epoch++; this.unregister?.(); window.clearInterval(this.permissionTimer); window.removeEventListener('focus', this.refreshPermissions); window.removeEventListener('beforeunload', this.beforeUnload); },
  methods: {
    ...reportFactMethods,
    setMaintenance(instance) { this.maintenance = instance; },
    recordDraft() {
      if (!this.baseline || this.restoring) return;
      const value = JSON.stringify(this.document);
      if (!this.history.length) this.history.push(this.baseline);
      if (this.history[this.history.length - 1] !== value) this.history.push(value);
    },
    discard() {
      if (this.actionBusy) return;
      this.entry = null;
      this.maintenance?.discard();
      if (!this.baseline) return;
      this.restoring = true;
      this.document = JSON.parse(this.baseline); this.reason = ''; this.history = [];
      this.restoring = false;
    },
    undo() {
      if (this.actionBusy) return;
      if (this.entry) { this.entry = null; return; }
      if (this.maintenance?.dirty) { this.maintenance.discard(); return; }
      if (this.history.length > 1) {
        this.history.pop(); this.restoring = true;
        this.document = JSON.parse(this.history[this.history.length - 1]);
        this.restoring = false;
      } else this.discard();
    },
    async maintenanceSaved(options = {}) {
      const epoch = this.epoch, scope = this.scope();
      try {
        const response = await api.request(`/api/business-days/${encodeURIComponent(this.businessDate)}/financial-facts`, {stationName:this.stationName});
        if (epoch !== this.epoch || scope !== this.scope()) return;
        this.channels=response.channels;this.settlement=response.settlement;if(options.notify!==false)this.$emit('saved');return true;
      } catch(error) { if(epoch===this.epoch)this.error='修改已保存，但维护资料重新读取失败：'+error.message; return false; }
    },
    emitStaged() { this.$emit('staged-change', {business_date:this.businessDate,data:copy(this.document),reason:this.reason,expected_revision:0}); },
    beforeUnload(event) { if (this.dirty || this.actionBusy) { event.preventDefault(); event.returnValue = ''; } },
    reset() { this.epoch++; this.entry = null; this.busy = false; this.savingAll = false; this.baseline = ''; this.history = []; this.document = empty(); this.permissions = null; this.settlement = null; this.error = ''; this.notice = ''; this.reason = ''; if (this.open) this.load(); },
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
      if (this.staged) { this.document=this.stagedDraft?.data ? copy(this.stagedDraft.data) : empty(); this.reason=this.stagedDraft?.reason || ''; this.baseline=JSON.stringify(this.document); this.channels=this.stagedChannels || []; this.permissions=null; this.emitStaged(); return; }
      const epoch = ++this.epoch, scope = this.scope();
      this.busy = true; this.error = '';
      try {
        const initial=this.initialView;
        const response = initial && initial.station_name===this.stationName && initial.business_date===this.businessDate
          ? copy(initial) : await api.request(`/api/business-days/${encodeURIComponent(this.businessDate)}/financial-facts`, { stationName: this.stationName });
        if (epoch !== this.epoch || scope !== this.scope()) return;
        this.document = reportDocument(response, this.reportInline); this.baseline = JSON.stringify(this.document);
        this.revision = response.revision; this.reportTokens=response.report_tokens||{}; this.channels = response.channels;
        this.permissions = response.mutation_permissions; this.settlement = response.settlement; this.reason = ''; this.history = [];
        this.$emit('loaded');
      } catch (error) { if (epoch === this.epoch) this.error = error.message; }
      finally { if (epoch === this.epoch) this.busy = false; }
    },
    toggle(event) { this.open = event.target.open; if (this.open && !this.baseline) this.load(); },
    add(group) {
      if (this.busy || this.readOnly) return;
      if (group === 'pumps') this.document.pumps.push({ oil: '92#', gross_liters: '', returned_liters: '' });
      if (group === 'price_tiers') this.document.price_tiers.push({ oil: '92#', unit_price: '', net_liters: '' });
      if (group === 'settlements') this.document.settlements.push({ channel_id: '', fuel_sales: '', non_oil_sales: '', recharge_principal: '', recharge_bonus: '' });
      if (group === 'discount_evidence') { this.document.discount_evidence ||= []; this.document.discount_evidence.push({ source: '', evidence_key: '', group_key: '', scope: 'detail', kind: '', amount: '' }); }
    },
    async save(options = {}) {
      if (this.staged || this.actionBusy) return false;
      if (this.entry) { this.applyEntry(); if (this.entry) return false; }
      const epoch = this.epoch, scope = this.scope();
      this.savingAll = true; this.error = '';
      try {
        const maintenance = this.maintenance;
        const maintenanceDirty = maintenance?.dirty;
        if(maintenanceDirty && this.factDirty && !this.reportInline && !this.reason.trim()){
          this.error='请填写本次确认或修订原因。';return false;
        }
        if (maintenanceDirty && !await maintenance.save({notify:false,
          financial:this.factDirty?{business_date:this.businessDate,data:this.document,expected_revision:this.revision,reason:this.reason?.trim()||'财务维护保存',...(this.reportInline?{report_scope:this.activeReport,expected_report_token:this.reportTokens[this.activeReport]}:{})}:null,
          onFinancialSaved:response=>{if(epoch===this.epoch && scope===this.scope()){
            this.document=reportDocument(response,this.reportInline);this.baseline=JSON.stringify(this.document);this.revision=response.revision;this.reportTokens=response.report_tokens||{};this.reason='';
          }}
        })) {
          this.error = maintenance.error || '维护草稿尚未保存，无法生成报表。'; return false;
        }
        if (epoch !== this.epoch || scope !== this.scope()) return false;
        if ((this.reportInline?this.reportDirty:this.factDirty) && !await this.saveFacts({notify:false})) return false;
        if (maintenanceDirty && !await this.maintenanceSaved({notify:false})) return false;
        if (epoch !== this.epoch || scope !== this.scope()) return false;
        if (options.notify !== false) this.$emit('saved');
        return !this.dirty;
      } finally { if (epoch === this.epoch) this.savingAll = false; }
    },
    async saveFacts(options = {}) {
      if (this.staged) return false;
      if (this.busy || this.readOnly || !this.baseline) return false;
      if (!this.reason.trim() && this.reportInline) this.reason = '报表原格保存';
      if (!this.reason.trim()) { this.error = '请填写本次确认或修订原因。'; return false; }
      if (this.reportInline && !this.document.source.trim()) this.document.source = '报表手工补录';
      const scope = this.scope(), epoch = this.epoch;
      this.busy = true; this.error = ''; this.notice = '';
      try {
        const response = await api.request(`/api/business-days/${encodeURIComponent(this.businessDate)}/financial-facts`, {
          method: 'PUT', stationName: this.stationName, headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ data: this.document, expected_revision: this.revision, reason: this.reason,
            ...(this.reportInline?{report_scope:this.activeReport,expected_report_token:this.reportTokens[this.activeReport]}:{}) }),
        });
        if (scope !== this.scope() || epoch !== this.epoch) return false;
        this.document = reportDocument(response, this.reportInline); this.baseline = JSON.stringify(this.document); this.revision = response.revision; this.reportTokens=response.report_tokens||{};
        this.permissions = response.mutation_permissions; this.settlement = response.settlement; this.reason = '';
        this.history = []; this.notice = this.document.confirmed ? '已保存核对资料及修订记录。' : '草稿已保存；可继续补齐，生成时再核对必要资料。'; if (options.notify !== false) this.$emit('saved'); return true;
      } catch (error) { if (scope === this.scope() && epoch === this.epoch) this.error = error.message; return false; }
      finally { if (epoch === this.epoch) this.busy = false; }
    },
    async guard() {
      if (this.actionBusy) return false;
      if (!this.dirty) return true;
      const choice = await PetrolAppBridge?.askUnsaved?.();
      if (choice === 'save') return this.save();
      if (choice === 'discard') { this.discard(); return true; }
      return false;
    },
  },
  template: `<div class="financial-editors">${reportFactTemplate}<details v-if="!reportInline" class="financial-fact-editor" @toggle="toggle">
    <summary>确认泵码、挂牌价与收款事实</summary>
    <p>依据已核对资料填写。金额与升数保留原精度；无发生填0，缺失留空。会员消费计入销售结算，充值赠金单列。</p>
    <p v-if="staged">首次历史导入：本页资料将随本批确认一并保存。确认前不落库；保存后该历史日期只读。</p>
    <p v-if="readOnly" role="status">该日期只读；允许修改 {{ datePermissions.allowed_from }} 至 {{ datePermissions.allowed_to }}。</p>
    <p v-if="error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <form v-if="baseline" @submit.prevent="save">
      <fieldset :disabled="actionBusy || readOnly || stagedBusy || externalBusy">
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
        <details><summary>优惠汇总与明细凭证核对</summary><p>仅录入来源明确的优惠。相同资料中的同一范围使用同一范围编号；汇总与明细同时录入时，金额及分类须一致，只计明细一次。没有可靠凭证编号或无法分类时保留待确认。使用凭证明细时，人工优惠合计可留空。</p>
          <div class="financial-table"><table><thead><tr><th>来源</th><th>凭证编号</th><th>范围编号</th><th>范围</th><th>明确分类</th><th>金额/元</th><th>操作</th></tr></thead><tbody>
            <tr v-for="(row,index) in document.discount_evidence" :key="index"><td><input v-model="row.source" aria-label="优惠凭证来源" maxlength="500" /></td><td><input v-model="row.evidence_key" aria-label="优惠凭证编号" maxlength="500" /></td><td><input v-model="row.group_key" aria-label="优惠范围编号" maxlength="500" /></td><td><select v-model="row.scope" aria-label="优惠凭证范围"><option value="detail">明细</option><option value="summary">汇总</option></select></td><td><select v-model="row.kind" aria-label="优惠明确分类"><option value="">待确认</option><option value="price_discount">价差优惠</option><option value="consumption_redemption">消费抵扣</option><option value="other_confirmed">其他已核对优惠</option></select></td><td><input v-model="row.amount" aria-label="优惠凭证金额" inputmode="decimal" /></td><td><button type="button" @click="document.discount_evidence.splice(index,1)">删除</button></td></tr>
          </tbody></table></div><button type="button" @click="add('discount_evidence')">新增优惠凭证</button>
        </details>
        <label class="financial-confirm"><input type="checkbox" v-model="document.confirmed" />已核对上述资料，确认作为财务事实</label>
        <label>确认或修订原因<input v-model="reason" maxlength="500" /></label>
        <button v-if="!staged" class="primary" type="submit">保存财务事实</button>
      </fieldset>
    </form>
    <p v-if="busy" role="status">正在读取或保存…</p>
    <section v-if="settlement" aria-label="确认财务复算"><h3>确认财务复算</h3>
      <ul v-if="!settlement.can_generate"><li v-for="(item,index) in settlement.missing_items" :key="index">{{ item.message }}</li></ul>
      <ul v-if="settlement.warnings?.length"><li v-for="(item,index) in settlement.warnings" :key="index">{{ item.message }}</li></ul>
      <dl class="financial-metrics"><div v-for="(cell,key) in settlement.metrics" :key="key"><dt>{{ {net_liters:'泵码净量/L',fuel_receivable:'油品应收/元',fuel_settlement:'油品结算/元',non_oil_settlement:'非油品结算/元',sales_settlement:'销售结算/元',member_consumption:'会员消费/元',recharge_principal:'充值本金/元',recharge_bonus:'充值赠金/元',actual_refunds:'实际退款/元',net_cash_inflow:'资金净流入/元',discount:'明确优惠/元',price_discount:'价差优惠/元',consumption_redemption:'消费抵扣/元',other_confirmed_discount:'其他已核对优惠/元',unexplained_difference:'待核对差额/元'}[key] }}</dt><dd>{{ cell.missing ? '缺失／待确认' : cell.value }}</dd></div></dl>
    </section>
  </details><FinancialMaintenance :ref="setMaintenance" :managed="true" :external-busy="busy || savingAll || externalBusy" v-if="!staged && !reportInline" :business-date="businessDate" :station-name="stationName" @saved="maintenanceSaved" /></div>`,
};
