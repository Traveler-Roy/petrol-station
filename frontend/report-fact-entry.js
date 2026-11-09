// The report editor and historical import form share FinancialFactEditor's
// document, save/CAS, permissions, audit reasons and navigation guard.
import { planNetAlignment } from './report-net-alignment.js';
import { salesReferenceRows } from './report-fact-scope.js';
import { decimalDifference, decimalSum } from './report-number.js';
import { PetrolStationAPI as api } from './api.js';

export const reportFactMethods = {
  async adoptCustomerQuick(file) {
    if(!file||this.actionBusy||this.externalBusy||this.readOnly||!this.baseline||this.activeReport!=='sales')return false;
    const epoch=this.epoch,scope=this.scope(),document=JSON.stringify(this.document);
    this.busy=true;this.error='';
    try {
      const form=new FormData();form.append('file',file);
      const reference=await api.request(`/api/business-days/${encodeURIComponent(this.businessDate)}/sales-reference/preview`,{method:'POST',stationName:this.stationName,body:form});
      if(epoch!==this.epoch||scope!==this.scope()||document!==JSON.stringify(this.document))return false;
      const before=salesReferenceRows(this.document);
      const total=rows=>decimalSum(rows.map(row=>row.net_liters));
      const message=`采用 ${reference.filename} 的快报明细？\n业务日：${reference.business_date}\n行数：${before.length} → ${reference.row_count}\n今日销量：${total(before)??'未填'} → ${reference.current_liters??'缺项'} 升\n前日销量：${reference.previous_liters??'缺项'} 升\n\n本表的单价、销量、前日对比，以及原表明确提供的车流量和累计基数将更新。\n交接班价档和泵码保留。确认后先进入草稿，可撤销；核对后点击保存修改。`;
      if(!window.confirm(message))return false;
      this.busy=false;
      this.document={...JSON.parse(document),...JSON.parse(JSON.stringify(reference.patch))};
      this.notice='已采用客户快报，核对后保存修改。';
      return true;
    } catch(error){if(epoch===this.epoch)this.error=error.message;return false;}
    finally{if(epoch===this.epoch)this.busy=false;}
  },
  adoptSalesReference() {
    if(this.actionBusy||this.externalBusy||this.readOnly||!this.baseline)return false;
    const old=salesReferenceRows(this.document),rows=salesReferenceRows({price_tiers:this.document.price_tiers});
    for(const row of rows){
      const prior=old.find(r=>r.report_tier_id===row.report_tier_id && r.oil===row.oil && decimalDifference(r.unit_price,row.unit_price)==='0');
      if(prior && 'report_previous_volume' in prior)row.report_previous_volume=prior.report_previous_volume;
    }
    const details=rows.filter(row=>!old.some(r=>r.report_tier_id===row.report_tier_id && r.oil===row.oil && decimalDifference(r.unit_price,row.unit_price)==='0' && decimalDifference(r.net_liters,row.net_liters)==='0'));
    const total=items=>decimalSum(items.map(r=>r.net_liters).filter(v=>v!=null&&String(v).trim()!==''));
    const description=`将用当前交接班价档更新本表参考，交接班表不变。\n行数：${old.length} → ${rows.length}；销量合计：${total(old)} → ${total(rows)} 升。\n`+
      details.slice(0,6).map(r=>`${r.oil} · ${r.unit_price??'未填'} 元/升 · ${r.net_liters??'未填'} 升`).join('\n')+'\n替换本表明细草稿后可撤销；核对后需保存。是否继续？';
    if(!window.confirm(description))return false;
    const next={...JSON.parse(JSON.stringify(this.document)),sales_price_rows:JSON.parse(JSON.stringify(rows))};
    delete next.sales_reference;
    this.document=next;this.error='';return true;
  },
  historicalOilOptions(row) {return [...new Set(['92#','95#','0#',row.oil].filter(Boolean))];},
  netAlignment(action) {return planNetAlignment(this.document,action);},
  alignNet(action) {
    if(this.actionBusy||this.externalBusy||this.readOnly||!this.baseline)return false;
    const plan=planNetAlignment(this.document,action);
    if(plan.error){this.error=plan.error;return false;}
    if(!plan.changed)return false;
    const next=JSON.parse(JSON.stringify(this.document));
    next.price_tiers[plan.index].net_liters=plan.net;
    next.price_tiers[plan.index].report_aligned_net_liters=plan.net;
    if(plan.pumpIndex>=0){
      next.pumps[plan.pumpIndex].gross_liters=plan.gross;
      next.pumps[plan.pumpIndex].report_aligned_gross_liters=plan.gross;
    }
    this.document=next;this.error='';return true;
  },
  commitHistoricalPump(target, event) {
    const input = event.target;
    const previous = String(this.document.pumps?.[target.index]?.[target.field] ?? '');
    if (input.value === previous) return;
    if (!this.applyCell(target, input.value)) input.value = previous;
    else input.value = String(this.document.pumps?.[target.index]?.[target.field] ?? '');
  },
  applyCell(target, value) {
    if (this.actionBusy || this.externalBusy || this.readOnly || !this.baseline) return false;
    const {group, field} = target;
    const raw = String(value ?? '').trim();
    const numeric = group==='_refunds' ? field==='amount' : !['oil','source','evidence_key','group_key','scope','kind','discount_source','payment_note','payment_fuel_note','payment_recharge_note','payment_non_oil_note'].includes(field);
    if (numeric && raw && (!/^\d+(\.\d{1,12})?$/.test(raw) || raw.split('.')[0].replace(/^0+/, '').length > 13)) {
      this.error='请输入非负数字，最多12位小数；差额不能填写为优惠。';return false;
    }
    const existingRows=group==='sales_price_rows'?salesReferenceRows(this.document):(this.document[group]||[]);
    const existing=['discount','report'].includes(group)?this.document:existingRows[target.index??existingRows.findIndex(row=>target.channel_id?row.channel_id===target.channel_id:row.oil===target.oil)];
    const previous=field.startsWith('report_channels.')?existing?.report_channels?.[field.split('.')[1]]:existing?.[field];
    if(existing && String(previous??'')===raw){this.error='';return true;}
    if(field==='oil'&&!['92#','95#','0#'].includes(raw)){
      this.error='请从油品选项中选择92#、95#或0#；未修改报表。';return false;
    }
    const next=JSON.parse(JSON.stringify(this.document));
    if(group==='sales_price_rows')next.sales_price_rows=JSON.parse(JSON.stringify(salesReferenceRows(next)));
    if(['discount','report'].includes(group))next[field]=raw;
    else {
      next[group] ||= [];
      let index=target.index ?? next[group].findIndex(row=>target.channel_id ? row.channel_id===target.channel_id : row.oil===target.oil);
      if(index<0 || !next[group][index]) {
        if(group==='settlements'){index=next[group].length;next[group].push({channel_id:target.channel_id,fuel_sales:'',non_oil_sales:'',recharge_principal:'',recharge_bonus:''});}
        else {this.error='请先使用行旁的＋新增该行。';return false;}
      }
      if(field.startsWith('report_channels.')){next[group][index].report_channels||={};next[group][index].report_channels[field.split('.')[1]]=raw;}
      else next[group][index][field]=raw;
      const id=next[group][index].report_row_id;
      if(id&&group!=='sales_price_rows'&&field==='oil')for(const key of ['pumps','price_tiers']){const pair=next[key].find(row=>row.report_row_id===id);if(pair)pair.oil=raw;}
    }
    this.document=next;this.error='';return true;
  },
  changeReportRow(action, remove=false) {
    if(this.actionBusy||this.externalBusy||this.readOnly||!this.baseline)return;
    const next=JSON.parse(JSON.stringify(this.document));const group=action.group;let added=null;
    if(group==='sales_price_rows')next.sales_price_rows=JSON.parse(JSON.stringify(salesReferenceRows(next)));
    next[group] ||= [];
    if(remove){
      const row=next[group][action.index];if(!row)return;
      if(group==='_refunds'&&row.event_key){this.error='已保存退款请修订原记录，不能直接删除资金流水。';return;}
      if(row.report_row_id&&['pumps','price_tiers'].includes(group))for(const key of ['pumps','price_tiers'])next[key]=next[key].filter(item=>item.report_row_id!==row.report_row_id);
      else next[group].splice(action.index,1);
    } else if(group==='sales_price_rows'){
      const id='sales-'+crypto.randomUUID();const oil=next[group][action.index]?.oil||'92#';
      next[group].splice((action.index??next[group].length-1)+1,0,{oil,report_tier_id:id,unit_price:'',net_liters:''});
      added={group,report_row_id:id};
    } else if(group==='price_tiers'){
      const id='row-'+crypto.randomUUID();added={group,report_row_id:id};const oil=next.price_tiers[action.index]?.oil||'92#';
      if(action.quantityOnly){
        next.price_tiers.splice((action.index??next.price_tiers.length-1)+1,0,{oil,report_tier_id:id,unit_price:'',net_liters:''});
      }else{
        next.pumps.push({oil,report_row_id:id,gross_liters:'',returned_liters:''});
        next.price_tiers.splice((action.index??next.price_tiers.length-1)+1,0,{oil,report_row_id:id,unit_price:'',net_liters:''});
      }
    } else if(group==='_refunds'){
      const id='refund-'+crypto.randomUUID();added={group,report_row_id:id,field:'amount'};
      next[group].push({report_row_id:id,event_key:'',revision:0,original_order_no:'',refunded_at:'',channel_id:'',amount:'',source:'',source_event_id:'',manually_confirmed:false});
    } else if(group==='discount_evidence')next[group].push({source:'',evidence_key:'',group_key:'',scope:'detail',kind:'',amount:''});
    else if(group==='pumps')next[group].push({oil:'92#',gross_liters:'',returned_liters:''});
    this.document=next;return added;
  },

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
      if (field.numeric && raw && (!/^\d+(\.\d{1,12})?$/.test(raw) || raw.split('.')[0].replace(/^0+/, '').length > 13)) {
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
  <p class="preview-cell-legend">黄色格点击修订；油品应收、合计、差额由系统计算；充值应收可修订，非油品应收按收款分项自动汇总。空白保留未填状态，0表示实际为零；参考资料须人工核对。撤销与恢复保留本次打开期间的操作；撤销已保存内容后需再次保存。</p>
  <p v-if="error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
  <details v-if="activeReport==='handover' && unlinkedPumps.length" class="legacy-pump-review">
    <summary>独立／历史泵码记录（{{ unlinkedPumps.length }} 条）</summary>
    <p>用途按当前价档关联区分：历史参考不计销量，独立泵码继续计入。原记录保留。</p>
    <div class="legacy-pump-review-scroll"><table><thead><tr><th>用途</th><th>油品</th><th>原走字/L</th><th>原回罐/L</th></tr></thead><tbody>
      <tr v-for="item in unlinkedPumps" :key="item.index"><td>{{item.referenceOnly?'历史参考·不计销量':'独立泵码·计入销量'}}</td><td><select :value="item.row.oil" :data-pump-index="item.index" data-pump-field="oil" :aria-label="'第'+(item.index+1)+'条历史油品'" :disabled="actionBusy || externalBusy || readOnly || !baseline" @change="commitHistoricalPump({group:'pumps',index:item.index,field:'oil'},$event)"><option v-for="oil in historicalOilOptions(item.row)" :key="oil" :value="oil">{{oil}}</option></select></td><td><input :value="item.row.gross_liters" inputmode="decimal" :data-pump-index="item.index" data-pump-field="gross_liters" :aria-label="item.row.oil+'历史走字'" :disabled="actionBusy || externalBusy || readOnly || !baseline" @change="commitHistoricalPump({group:'pumps',index:item.index,field:'gross_liters'},$event)" /></td><td><span v-if="document.return_oil_totals">{{ item.row.returned_liters || '—' }}</span><input v-else :value="item.row.returned_liters" inputmode="decimal" :data-pump-index="item.index" data-pump-field="returned_liters" :aria-label="item.row.oil+'历史回罐'" :disabled="actionBusy || externalBusy || readOnly || !baseline" @change="commitHistoricalPump({group:'pumps',index:item.index,field:'returned_liters'},$event)" /></td></tr>
    </tbody></table></div>
  </details>
</section>`;
