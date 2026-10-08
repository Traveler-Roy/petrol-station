import { PetrolStationAPI as api } from './api.js';
import { PetrolAppBridge } from './app-context.js';

const empty = () => ({ source: '', confirmed: false, pumps: [], price_tiers: [], settlements: [], discount_amount: '', discount_source: '', discount_items: [], recharge_bonus_total: '', recharge_bonus_source: '' });
const copy = value => JSON.parse(JSON.stringify(value));

export const FinancialFactEditor = {
  props: { businessDate: String, stationName: String, staged: Boolean, stagedChannels: Array },
  emits: ['saved', 'staged-change'],
  data: () => ({ open: false, busy: false, error: '', notice: '', document: empty(), baseline: '', revision: 0, channels: [], pendingRefunds: [], refundDrafts: {}, permissions: null, settlement: null, reason: '', epoch: 0, unregister: null, permissionTimer: null }),
  computed: {
    financeDirty() { return Boolean(this.baseline && (JSON.stringify(this.document) !== this.baseline || this.reason.trim())); },
    dirty() { return this.financeDirty || this.dirtyRefunds.length > 0; },
    dirtyRefunds() { return this.pendingRefunds.filter(row => Object.values(this.refundDrafts[row.evidence_key] || {}).some(value => value !== '')); },
    savedConfirmed() { return Boolean(this.baseline && JSON.parse(this.baseline).confirmed); },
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
    saveDocument() { const data=copy(this.document); if (data.discount_items?.length) { data.discount_amount=null; data.discount_source=''; } return data; },
    emitStaged() { this.$emit('staged-change', {business_date:this.businessDate,data:this.saveDocument(),reason:this.reason,expected_revision:0}); },
    removeDiscount(index) { this.document.discount_items.splice(index,1); if (!this.document.discount_items.length) { this.document.discount_amount=''; this.document.discount_source=''; } },
    beforeUnload(event) { if (this.dirty || this.busy) { event.preventDefault(); event.returnValue = ''; } },
    reset() { this.epoch++; this.busy = false; this.baseline = ''; this.document = empty(); this.pendingRefunds=[]; this.refundDrafts={}; this.permissions = null; this.settlement = null; this.error = ''; this.notice = ''; this.reason = ''; if (this.open) this.load(); },
    scope() { return `${this.stationName}|${this.businessDate}`; },
    async refreshPermissions() {
      if (!this.baseline || !this.businessDate || !this.stationName) return;
      const scope = this.scope();
      try {
        const response = await api.request(`/api/business-days/${encodeURIComponent(this.businessDate)}/mutation-permissions`, { stationName: this.stationName });
        if (scope === this.scope()) this.permissions = response;
      } catch { /* A subsequent save always checks the server policy again. */ }
    },
    async load(preserveDrafts = false) {
      if (this.busy || !this.businessDate || !this.stationName) return;
      if (this.staged) { this.document=empty(); this.baseline=JSON.stringify(this.document); this.channels=this.stagedChannels || []; this.permissions=null; this.emitStaged(); return; }
      const epoch = ++this.epoch, scope = this.scope();
      this.busy = true; this.error = '';
      try {
        const response = await api.request(`/api/business-days/${encodeURIComponent(this.businessDate)}/financial-facts`, { stationName: this.stationName });
        if (epoch !== this.epoch || scope !== this.scope()) return;
        const keepFinance = preserveDrafts && this.financeDirty;
        if (!keepFinance) {
          this.document = { ...empty(), ...copy(response.data || {}) }; this.document.discount_items ||= []; this.baseline = JSON.stringify(this.document);
          this.revision = response.revision; this.reason = '';
        }
        this.channels = response.channels;
        this.setPendingRefunds(response.pending_refunds || [], preserveDrafts);
        this.permissions = response.mutation_permissions; this.settlement = response.settlement;
        if (preserveDrafts) this.notice = this.dirty ? '复算与来源已刷新；未保存草稿及原修订号已保留。若存在修订冲突，请核对后重新读取并处理草稿。' : '复算与来源已刷新。';
      } catch (error) { if (epoch === this.epoch) this.error = error.message; }
      finally { if (epoch === this.epoch) this.busy = false; }
    },
    refresh() { return this.load(true); },
    async reloadDrafts() { if (!this.busy && await this.guard()) await this.load(); },
    toggle(event) { this.open = event.target.open; if (this.open && !this.baseline) this.load(); },
    setPendingRefunds(items, preserveDrafts = false) {
      const kept = new Map((preserveDrafts ? this.dirtyRefunds : []).map(row => [row.evidence_key, row]));
      const previousDrafts = this.refundDrafts;
      this.pendingRefunds = items.map(row => kept.get(row.evidence_key) || row);
      for (const [key, row] of kept) if (!items.some(item => item.evidence_key === key)) this.pendingRefunds.push(row);
      this.refundDrafts=Object.fromEntries(this.pendingRefunds.map(row => [row.evidence_key, kept.has(row.evidence_key) ? previousDrafts[row.evidence_key] : {business_date:'',refunded_at:'',amount:'',channel_id:'',reason:''}]));
    },
    async saveRefund(row) {
      if (this.busy) return false;
      const draft=this.refundDrafts[row.evidence_key];
      if (!draft || !draft.business_date || !draft.refunded_at || draft.amount.trim()==='' || !draft.channel_id || !draft.reason.trim()) { this.error='请补齐实际退款日、时间、金额、渠道和核对原因。'; return false; }
      const scope=this.scope(),epoch=this.epoch;
      this.busy=true; this.error='';
      try {
        await api.request(`/api/refund-evidence/${encodeURIComponent(row.evidence_key)}`, {method:'PUT',stationName:this.stationName,headers:{'Content-Type':'application/json'},
          body:JSON.stringify({data:{business_date:draft.business_date,refunded_at:draft.refunded_at.replace('T',' ').padEnd(19,':00'),amount:draft.amount,channel_id:draft.channel_id},expected_revision:row.revision,reason:draft.reason})});
        if (scope!==this.scope() || epoch!==this.epoch) return false;
        this.pendingRefunds=this.pendingRefunds.filter(item => item.evidence_key!==row.evidence_key); delete this.refundDrafts[row.evidence_key];
        this.notice='已关联实际退款事件；原消费记录保留。'; this.$emit('saved');
        try {
          const updated=await api.request(`/api/business-days/${encodeURIComponent(this.businessDate)}/financial-facts`,{stationName:this.stationName});
          if (scope===this.scope() && epoch===this.epoch) this.settlement=updated.settlement;
        } catch { if (scope===this.scope() && epoch===this.epoch) this.notice+='复算显示未刷新，请点击“刷新复算与来源”。'; }
        return true;
      } catch(error) { if (scope===this.scope() && epoch===this.epoch) this.error=error.message; return false; }
      finally { if (epoch===this.epoch) this.busy=false; }
    },
    add(group) {
      if (this.busy || this.readOnly) return;
      if (group === 'pumps') this.document.pumps.push({ oil: '92#', gross_liters: '', returned_liters: '' });
      if (group === 'price_tiers') this.document.price_tiers.push({ oil: '92#', unit_price: '', net_liters: '' });
      if (group === 'settlements') this.document.settlements.push({ channel_id: '', fuel_sales: '', non_oil_sales: '', recharge_principal: '', recharge_bonus: '' });
      if (group === 'discount_items') { if (!this.document.discount_items.length) { this.document.discount_amount=''; this.document.discount_source=''; } this.document.discount_items.push({source_key:'',source:'',amount:'',kind:'unclassified',coverage_key:'',level:'detail'}); }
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
          body: JSON.stringify({ data: this.saveDocument(), expected_revision: this.revision, reason: this.reason }),
        });
        if (scope !== this.scope() || epoch !== this.epoch) return false;
        this.document = { ...empty(), ...copy(response.data) }; this.baseline = JSON.stringify(this.document); this.revision = response.revision;
        this.permissions = response.mutation_permissions; this.settlement = response.settlement; this.reason = '';
        this.notice = '已保存确认事实及修订记录。'; this.$emit('saved'); return true;
      } catch (error) { if (scope === this.scope() && epoch === this.epoch) this.error = error.message; return false; }
      finally { if (epoch === this.epoch) this.busy = false; }
    },
    async guard() {
      if (this.busy) return false;
      if (!this.dirty) return true;
      const choice = await PetrolAppBridge?.askUnsaved?.();
      if (choice === 'save') {
        if (this.financeDirty && !await this.save()) return false;
        for (const row of this.dirtyRefunds.slice()) if (!await this.saveRefund(row)) return false;
        return true;
      }
      if (choice === 'discard') { this.document = JSON.parse(this.baseline); this.reason = ''; this.setPendingRefunds(this.pendingRefunds); return true; }
      return false;
    },
  },
  template: `<details class="financial-fact-editor" @toggle="toggle">
    <summary>确认泵码、挂牌价与收款事实</summary>
    <p>依据已核对资料填写。金额与升数保留原精度；无发生填0，缺失留空。会员消费计入销售结算，充值赠金单列。</p>
    <p v-if="staged">首次历史导入：本页资料将随本批确认一并保存。确认前不落库；保存后该历史日期只读。</p>
    <p v-if="readOnly" role="status">该日期只读；允许修改 {{ permissions.allowed_from }} 至 {{ permissions.allowed_to }}。</p>
    <p v-if="error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <div v-if="baseline && !staged"><button type="button" :disabled="busy" @click="refresh">刷新复算与来源</button> <button v-if="dirty" type="button" :disabled="busy" @click="reloadDrafts">重新读取并处理草稿</button><p role="status">已保存财务事实：{{ savedConfirmed ? '已确认' : '未确认' }}{{ financeDirty ? '；本页有未保存修改' : '' }}。</p></div>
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
        <div class="financial-form-row"><label>赠金来源合计／元<input v-model="document.recharge_bonus_total" inputmode="decimal" placeholder="原始资料仅提供赠金合计时填写" /></label><label>赠金合计来源<input v-model="document.recharge_bonus_source" maxlength="500" placeholder="明确赠金合计凭证" /></label></div>
        <p>赠金合计独立记录，不分摊到实际收款渠道，不计入充值本金或资金收入。缺失留空；真实无发生才填0。同一赠金不会与渠道明细重复累加。</p>
        <div class="financial-form-row"><label>明确优惠汇总/元<input v-model="document.discount_amount" inputmode="decimal" :disabled="document.discount_items.length > 0" /></label><label>优惠汇总来源<input v-model="document.discount_source" :disabled="document.discount_items.length > 0" /></label></div>
        <details><summary>按明确来源分类优惠</summary><p>采用明细时，汇总只由明细计算。相同凭证或同一范围的汇总与明细不能重复计入；无法可靠分类选择“优惠类型待确认”。</p>
          <div class="financial-table"><table><thead><tr><th>凭证编号</th><th>分类</th><th>金额/元</th><th>来源依据</th><th>覆盖范围编号</th><th>汇总或明细</th><th>操作</th></tr></thead><tbody>
            <tr v-for="(row,index) in document.discount_items" :key="index"><td><input v-model="row.source_key" aria-label="优惠凭证编号" /></td><td><select v-model="row.kind" aria-label="优惠分类"><option value="unclassified">优惠类型待确认</option><option value="platform">平台优惠</option><option value="member">会员优惠</option><option value="other">其他明确优惠</option></select></td><td><input v-model="row.amount" inputmode="decimal" aria-label="优惠金额" /></td><td><input v-model="row.source" aria-label="优惠来源依据" /></td><td><input v-model="row.coverage_key" aria-label="优惠覆盖范围" placeholder="同一订单或同一汇总范围" /></td><td><select v-model="row.level" aria-label="优惠层级"><option value="detail">明细</option><option value="summary">汇总</option></select></td><td><button type="button" @click="removeDiscount(index)">删除</button></td></tr>
          </tbody></table></div><button type="button" @click="add('discount_items')">新增来源优惠项目</button>
        </details>
        <label class="financial-confirm"><input type="checkbox" v-model="document.confirmed" />本次草稿：已核对上述资料，保存后确认作为财务事实</label>
        <label>确认或修订原因<input v-model="reason" maxlength="500" /></label>
        <button v-if="!staged" class="primary" type="submit">保存财务事实</button>
      </fieldset>
    </form>
    <details v-if="!staged && pendingRefunds.length" class="financial-refund-evidence"><summary>退款来源待补录（{{ pendingRefunds.length }}）</summary>
      <p>以下来源尚未扣减资金。核对原消费凭证后，填写实际退款日及渠道；服务端按该日检查修改范围。</p>
      <article v-for="row in pendingRefunds" :key="row.evidence_key"><h4>订单 {{ row.order_no }}</h4><p>{{ row.missing_items.join('；') }}</p>
        <form @submit.prevent="saveRefund(row)"><fieldset :disabled="busy">
          <label>实际退款业务日<input type="date" v-model="refundDrafts[row.evidence_key].business_date" required /></label>
          <label>实际退款时间<input type="datetime-local" step="1" v-model="refundDrafts[row.evidence_key].refunded_at" required /></label>
          <label>实际退款金额/元<input inputmode="decimal" v-model="refundDrafts[row.evidence_key].amount" required /></label>
          <label>退款渠道<select v-model="refundDrafts[row.evidence_key].channel_id" required><option value="">选择资金渠道</option><option v-for="channel in channels.filter(item => item.kind==='receipt')" :key="channel.channel_id" :value="channel.channel_id">{{ channel.label }}</option></select></label>
          <label>核对原因<input v-model="refundDrafts[row.evidence_key].reason" maxlength="500" required /></label>
          <button type="submit">确认实际退款</button>
        </fieldset></form>
      </article>
    </details>
    <p v-if="busy" role="status">正在读取或保存…</p>
    <section v-if="settlement" aria-label="确认财务复算"><h3>确认财务复算</h3>
      <ul v-if="!settlement.can_generate"><li v-for="(item,index) in settlement.missing_items" :key="index">{{ item.message }}</li></ul>
      <dl class="financial-metrics"><div v-for="(cell,key) in settlement.metrics" :key="key"><dt>{{ {net_liters:'泵码净量/L',fuel_receivable:'油品应收/元',fuel_settlement:'油品结算/元',non_oil_settlement:'非油品结算/元',sales_settlement:'销售结算/元',member_consumption:'会员消费/元',recharge_principal:'充值本金/元',recharge_bonus:'充值赠金/元',actual_refunds:'实际退款/元',net_cash_inflow:'资金净流入/元',discount:'明确优惠/元',gross_difference:'应收与油品结算差额/元',unexplained_difference:'待核对差额/元'}[key] }}</dt><dd>{{ cell.missing ? '待录入／不完整' : cell.value }}</dd></div></dl>
    </section>
  </details>`,
};
