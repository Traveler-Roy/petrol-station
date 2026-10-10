// The report editor and historical import form share FinancialFactEditor's
// document, save/CAS, permissions, audit reasons and navigation guard.
export const reportFactMethods = {
  editFact(target) {
    if (this.actionBusy || this.externalBusy || this.readOnly || !this.baseline) return;
    const group = target.group;
    const rows = group === 'discount' ? [this.document] : this.document[group];
    let index = target.index ?? rows.findIndex(row => (target.oil ? row.oil === target.oil : target.channel_id ? row.channel_id === target.channel_id : false));
    const defaults = group === 'pumps' ? {oil: target.oil || '92#', gross_liters:'', returned_liters:''}
      : group === 'price_tiers' ? {oil:'92#', unit_price:'', net_liters:''}
      : group === 'settlements' ? {channel_id:target.channel_id || '', fuel_sales:'', non_oil_sales:'', recharge_principal:'', recharge_bonus:''}
      : {discount_amount:this.document.discount_amount, discount_source:this.document.discount_source};
    this.entry = {group, index, value:JSON.parse(JSON.stringify(index >= 0 ? (group === 'discount' ? defaults : rows[index]) : defaults))};
    this.$nextTick(() => this.$el.querySelector(`[data-entry-field="${target.field || this.entryFields[0]?.key}"]`)?.focus());
  },
  applyEntry() {
    if (!this.entry || this.actionBusy || this.externalBusy || this.readOnly) return;
    const {group, index, value} = this.entry;
    const fields = this.entryFields;
    for (const field of fields) {
      const raw = String(value[field.key] ?? '').trim();
      if (field.numeric && raw && (!/^\d+(\.\d{1,12})?$/.test(raw) || !Number.isFinite(Number(raw)) || Number(raw) >= 1e13)) {
        this.error = `${field.label}请输入非负数字（最多12位小数）；未修改报表。`; return;
      }
      value[field.key] = raw;
    }
    const next = JSON.parse(JSON.stringify(this.document));
    if (group === 'discount') Object.assign(next, value);
    else if (index >= 0) next[group][index] = value;
    else next[group].push(value);
    this.document = next; this.entry = null; this.error = ''; this.$emit('entry-applied',group);
  },
  removeEntry() {
    if (!this.entry || this.entry.index < 0 || this.readOnly || this.externalBusy) return;
    const next = JSON.parse(JSON.stringify(this.document));
    next[this.entry.group].splice(this.entry.index,1); this.document=next; this.entry=null;
  },
};
export const reportEntryFields = {
  pumps:[{key:'oil',label:'油品'}, {key:'gross_liters',label:'泵码毛走字/L',numeric:true}, {key:'returned_liters',label:'确认回罐/L',numeric:true}],
  price_tiers:[{key:'oil',label:'油品'}, {key:'unit_price',label:'挂牌价/元每升',numeric:true}, {key:'net_liters',label:'该档净量/L',numeric:true}],
  settlements:[{key:'channel_id',label:'收款渠道'}, ...[['fuel_sales','油品结算'],['non_oil_sales','非油品结算'],['recharge_principal','充值本金'],['recharge_bonus','充值赠金']].map(([key,label])=>({key,label:label+'/元',numeric:true}))],
  discount:[{key:'discount_amount',label:'明确优惠金额/元',numeric:true},{key:'discount_source',label:'优惠来源'}],
};
export const reportFactTemplate = `<section v-if="reportInline" class="report-fact-entry" aria-label="表内补录与确认">
  <p class="preview-cell-legend">黄色格点击修订；白底应收、合计、差额由系统计算。待录入表示缺失，0表示实际为零；参考资料须人工核对。撤销只影响本次未保存修改。</p>
  <div class="report-fact-actions">
    <template v-if="activeReport !== 'payment'"><button type="button" :disabled="actionBusy || externalBusy || readOnly" @click="editFact({group:'pumps'})">新增泵码油品</button><button type="button" :disabled="actionBusy || externalBusy || readOnly" @click="editFact({group:'price_tiers'})">新增挂牌价档</button></template>
    <template v-if="activeReport !== 'sales'"><button type="button" :disabled="actionBusy || externalBusy || readOnly" @click="editFact({group:'settlements'})">新增渠道收款</button><button type="button" :disabled="actionBusy || externalBusy || readOnly" @click="editFact({group:'discount'})">核对优惠凭证</button></template>
  </div>
  <p v-if="error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
  <fieldset :disabled="actionBusy || externalBusy || readOnly || !baseline" class="report-confirmation">
    <label>资料来源<input v-model="document.source" placeholder="班报、挂牌记录、收款凭证" maxlength="500" /></label>
    <label>本次补录或修订原因<input v-model="reason" placeholder="说明本次核对依据或修订原因" maxlength="500" /></label>
    <label><input type="checkbox" v-model="document.confirmed" />已对照凭证核对表内泵码、挂牌价和收款</label>
    <span>保存后再核对班报；生成报表不代表财务签字。</span>
  </fieldset>
  <div v-if="entry" class="report-entry-backdrop"><form role="dialog" aria-modal="true" :aria-label="entryTitle" class="report-entry-dialog" @submit.prevent="applyEntry">
    <h3>{{ entryTitle }}</h3><label v-if="entry.group !== 'discount' && document[entry.group].length">已有明细<select :value="entry.index" @change="editFact({group:entry.group,index:Number($event.target.value)})"><option :value="-1">新增一行</option><option v-for="(row,index) in document[entry.group]" :key="index" :value="index">第 {{ index + 1 }} 行 · {{ row.oil || availableChannels.find(c => c.channel_id === row.channel_id)?.label }}</option></select></label><p>无发生填0，缺失留空；应用后仍是未保存草稿。</p>
    <label v-for="field in entryFields" :key="field.key">{{ field.label }}<select v-if="field.key === 'channel_id'" v-model="entry.value[field.key]" :data-entry-field="field.key"><option value="">选择渠道</option><option v-for="channel in availableChannels" :key="channel.channel_id" :value="channel.channel_id">{{ channel.label }}</option></select><input v-else v-model="entry.value[field.key]" :data-entry-field="field.key" :inputmode="field.numeric ? 'decimal' : 'text'" /></label>
    <p v-if="error" role="alert">{{ error }}</p><footer><button type="button" @click="entry=null">取消</button><button v-if="entry.index >= 0 && entry.group !== 'discount'" type="button" @click="removeEntry">删除本行</button><button type="submit" class="primary">应用到报表</button></footer>
  </form></div>
</section>`;
