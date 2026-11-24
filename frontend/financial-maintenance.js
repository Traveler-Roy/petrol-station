import { PetrolStationAPI as api } from './api.js';
import { PetrolAppBridge } from './app-context.js';

const channelDraft = () => ({label:'',kind:'receipt',active:true,display_order:0,keywords:''});
const refundDraft = () => ({business_date:'',refunded_at:'',amount:'',channel_id:'',source_event_id:'',manually_confirmed:false,existing_event_key:''});
export const FinancialMaintenance = {
  props: ['stationName','businessDate','managed','externalBusy'], emits: ['saved'],
  data: () => ({epoch:0,busy:false,loaded:false,error:'',notice:'',channels:[],evidence:[],events:[],
    channelId:'',channel:channelDraft(),channelBaseline:'',channelBaselineId:'',channelRevision:0,channelReason:'',
    evidenceKey:'',evidenceRevision:0,refund:refundDraft(),refundBaseline:'',refundReason:''}),
  computed: {
    dirty(){return this.channelDirty || this.refundDirty;},
    channelDirty(){return Boolean(this.channelBaseline && (JSON.stringify(this.channel)!==this.channelBaseline || this.channelId!==this.channelBaselineId || this.channelReason));},
    refundDirty(){return Boolean(this.refundBaseline && (JSON.stringify(this.refund)!==this.refundBaseline || this.refundReason));},
    refundReadOnly(){
      const now = new Date();
      const localDay = [now.getFullYear(), now.getMonth() + 1, now.getDate()]
        .map(value => String(value).padStart(2,'0')).join('-');
      return this.refund.business_date > localDay;
    },
    selectedEvidence(){return this.evidence.find(row=>row.evidence_key===this.evidenceKey);},
    receiptChannels(){return this.channels.filter(row=>row.kind==='receipt');},
  },
  watch: {stationName(){this.reset();},businessDate(){this.reset();}},
  mounted(){if(!this.managed)this.unregister=PetrolAppBridge.registerDraftGuard?.(()=>this.guard(),{
    owner:`financial-maintenance-${this.$.uid}`,scope:'global',
    isActive:()=>Boolean(this.$el?.closest('.view-panel')?.classList.contains('active') && !this.$el?.closest('[hidden]'))});
    window.addEventListener('beforeunload',this.beforeUnload);},
  beforeUnmount(){this.epoch++;this.unregister?.();window.removeEventListener('beforeunload',this.beforeUnload);},
  methods: {
    beforeUnload(event){if(this.busy || this.channelDirty || this.refundDirty){event.preventDefault();event.returnValue='';}},
    reset(){this.epoch++;this.busy=false;this.loaded=false;this.error='';this.notice='';this.channels=[];this.evidence=[];this.events=[];
      this.channelBaseline='';this.refundBaseline='';this.channelReason='';this.refundReason='';this.evidenceKey='';},
    async run(operation){if(this.busy || !this.stationName)return false;const epoch=this.epoch;this.busy=true;this.error='';this.notice='';
      try {const response=await operation();return epoch===this.epoch ? response : false;}
      catch(error){if(epoch===this.epoch)this.error=error.message;return false;}
      finally{if(epoch===this.epoch)this.busy=false;}},
    async load(){if(this.channelDirty || this.refundDirty){this.error='请先保存或撤销维护草稿，再刷新资料。';return;}
      const response=await this.run(()=>Promise.all([
        api.request('/api/settlement-channels',{stationName:this.stationName}),
        api.request('/api/refund-evidence',{stationName:this.stationName})]));
      if(response){this.channels=response[0].channels;this.evidence=response[1].items;this.loaded=true;}},
    toggle(event){if(event.target.open && !this.loaded)this.load();},
    selectChannel(row){if(this.channelDirty){this.error='请先保存或撤销渠道草稿。';return;}
      this.channelId=row?.channel_id || '';this.channelRevision=row?.revision || 0;
      this.channel={...channelDraft(),...(row || {}),keywords:(row?.keywords || []).join('\n')};
      this.channelBaseline=JSON.stringify(this.channel);this.channelBaselineId=this.channelId;this.channelReason='';},
    async saveChannel(options = {}){if(!this.channelReason.trim()){this.error='请填写本次渠道修订原因。';return false;}
      const response=await this.run(()=>api.request(`/api/settlement-channels/${encodeURIComponent(this.channelId)}`,{
        method:'PUT',stationName:this.stationName,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({data:{...this.channel,display_order:Number(this.channel.display_order),
          keywords:this.channel.keywords.split('\n').map(value=>value.trim()).filter(Boolean)},
          expected_revision:this.channelRevision,reason:this.channelReason})}));
      if(response){this.channels=response.channels;this.channelBaseline='';this.channelReason='';
        this.selectChannel(this.channels.find(row=>row.channel_id===this.channelId));this.notice='渠道配置已保存，历史交易保留原渠道编号。';if(options.notify!==false)this.$emit('saved');return true;}return false;},
    selectEvidence(row){if(this.refundDirty){this.error='请先保存或撤销退款核对草稿。';return;}
      this.evidenceKey=row.evidence_key;this.evidenceRevision=row.revision;
      this.refund={...refundDraft(),business_date:this.businessDate};this.refundBaseline=JSON.stringify(this.refund);this.refundReason='';this.events=[];},
    async loadEvents(){if(!this.refund.business_date)return;const response=await this.run(()=>api.request(
      `/api/business-days/${encodeURIComponent(this.refund.business_date)}/financial-facts`,{stationName:this.stationName}));
      if(response)this.events=response.refunds.filter(row=>row.status==='confirmed');},
    async saveRefund(options = {}){
      if(this.refundReadOnly){this.error='该退款业务日只读，无法保存。';return false;}if(!this.refundReason.trim()){this.error='请填写退款核对原因。';return false;}
      if(!this.refund.existing_event_key && !this.refund.source_event_id.trim() && !this.refund.manually_confirmed){
        this.error='缺可靠流水号时，须人工核对为一个独立退款事件；也可关联已有退款。';return false;}
      const response=await this.run(()=>api.request(`/api/refund-evidence/${encodeURIComponent(this.evidenceKey)}`,{
        method:'PUT',stationName:this.stationName,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({data:{...this.refund,existing_event_revision:this.events.find(row=>row.event_key===this.refund.existing_event_key)?.revision},
          expected_revision:this.evidenceRevision,reason:this.refundReason})}));
      if(response){this.evidence=this.evidence.filter(row=>row.evidence_key!==this.evidenceKey);this.evidenceKey='';
        this.refundBaseline='';this.refundReason='';this.notice='退款来源已核对，原消费事实保持独立。';if(options.notify!==false)this.$emit('saved');return true;}return false;},
    discard(){if(this.busy)return;if(this.channelBaseline){this.channel=JSON.parse(this.channelBaseline);this.channelId=this.channelBaselineId;}if(this.refundBaseline)this.refund=JSON.parse(this.refundBaseline);
      this.channelReason='';this.refundReason='';},
    async save(options = {}){
      if(this.busy)return false;
      const epoch=this.epoch;
      if(this.channelDirty && !this.channelReason.trim()){this.error='请填写本次渠道修订原因。';return false;}
      if(this.refundDirty && (this.refundReadOnly || !this.refundReason.trim())){this.error='请检查退款业务日修改权限并填写退款核对原因。';return false;}
      if(this.refundDirty && !this.refund.existing_event_key && !this.refund.source_event_id.trim() && !this.refund.manually_confirmed){
        this.error='缺可靠流水号时，须人工核对为一个独立退款事件；也可关联已有退款。';return false;}
      const body={};
      if(this.channelDirty)body.channel={id:this.channelId,data:{...this.channel,display_order:Number(this.channel.display_order),
        keywords:this.channel.keywords.split('\n').map(x=>x.trim()).filter(Boolean)},expected_revision:this.channelRevision,reason:this.channelReason};
      if(this.refundDirty)body.refund={id:this.evidenceKey,data:{...this.refund,
        existing_event_revision:this.events.find(x=>x.event_key===this.refund.existing_event_key)?.revision},expected_revision:this.evidenceRevision,reason:this.refundReason};
      if(options.financial)body.financial=options.financial;
      const response=await this.run(()=>api.request('/api/financial-maintenance/save',{method:'POST',stationName:this.stationName,
        headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}));
      if(!response || epoch!==this.epoch)return false;
      if(response.channel){this.channels=response.channel.channels;this.channelBaseline='';this.channelReason='';this.selectChannel(this.channels.find(x=>x.channel_id===this.channelId));}
      if(response.refund){this.evidence=this.evidence.filter(x=>x.evidence_key!==this.evidenceKey);this.evidenceKey='';this.refundBaseline='';this.refundReason='';}
      if(response.financial)options.onFinancialSaved?.(response.financial);
      if(options.notify!==false)this.$emit('saved');
      return true;
    },
    async guard(){if(this.busy)return false;if(!this.dirty)return true;const choice=await PetrolAppBridge.askUnsaved?.();
      if(choice==='discard'){this.discard();return true;}if(choice==='save')return this.save();return false;},
  },
  template:`<details class="financial-fact-editor financial-maintenance" @toggle="toggle">
    <summary>渠道维护与退款待确认资料</summary>
    <p v-if="error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <fieldset :disabled="busy || externalBusy"><button type="button" @click="load">刷新维护资料</button>
      <h3>稳定收款渠道</h3><p>停用后不能新增交易；历史渠道编号和资金类型保留。关键词一行一个。</p>
      <div class="financial-table"><table><thead><tr><th>渠道</th><th>类型</th><th>排序</th><th>状态</th><th>操作</th></tr></thead><tbody>
        <tr v-for="row in channels" :key="row.channel_id"><td>{{ row.label }}</td><td>{{ {receipt:'资金渠道',member:'会员消费',other:'其他／待核对'}[row.kind] }}</td><td>{{ row.display_order }}</td><td>{{ row.active?'启用':'停用' }}</td><td><button type="button" @click="selectChannel(row)">维护渠道</button></td></tr>
      </tbody></table></div><button type="button" @click="selectChannel(null)">新增渠道</button>
      <form v-if="channelBaseline" @submit.prevent="saveChannel"><label>渠道编号<input v-model="channelId" :disabled="channelRevision>0" maxlength="64"></label>
        <label>渠道名称<input v-model="channel.label" maxlength="100"></label><label>资金类型<select v-model="channel.kind" aria-label="资金类型" :disabled="channelRevision>0"><option value="receipt">资金渠道</option><option value="member">会员消费</option><option value="other">其他／待核对</option></select></label>
        <label>渠道排序<input v-model="channel.display_order" type="number" min="0" max="10000"></label><label>匹配关键词<textarea v-model="channel.keywords"></textarea></label>
        <label><input type="checkbox" v-model="channel.active">启用渠道</label><label>渠道修订原因<input v-model="channelReason" maxlength="500"></label>
        <button type="submit">保存渠道</button> <button type="button" @click="discard">撤销维护草稿</button></form>
      <h3>退款待确认资料</h3><p>请核对实际退款时间、金额和资金渠道。多个部分退款须逐个核对；已登记的事件应直接关联。</p>
      <p v-if="loaded && !evidence.length">没有待确认退款来源。</p>
      <article v-for="row in evidence" :key="row.evidence_key"><strong>原订单 {{ row.order_no }}</strong><p>来源：{{ row.source }}；缺项：{{ row.missing_items.join('、') }}</p><button type="button" @click="selectEvidence(row)">核对退款来源</button></article>
      <form v-if="refundBaseline && selectedEvidence" @submit.prevent="saveRefund"><p>正在核对原订单 {{ selectedEvidence.order_no }}；来源修订 {{ evidenceRevision }}。</p>
        <label>实际退款业务日<input v-model="refund.business_date" type="date"></label><button type="button" @click="loadEvents">查询该日已登记退款</button>
        <label>关联已有退款<select v-model="refund.existing_event_key" aria-label="关联已有退款"><option value="">登记核对后的独立退款</option><option v-for="event in events" :key="event.event_key" :value="event.event_key">{{ event.refunded_at }} · {{ event.amount }} 元 · {{ event.event_key }}</option></select></label>
        <template v-if="!refund.existing_event_key"><label>实际退款时间<input v-model="refund.refunded_at" placeholder="YYYY-MM-DD HH:MM:SS"></label><label>实际退款金额/元<input v-model="refund.amount" inputmode="decimal"></label>
          <label>实际退款渠道<select v-model="refund.channel_id" aria-label="实际退款渠道"><option value="">请选择资金渠道</option><option v-for="row in receiptChannels" :key="row.channel_id" :value="row.channel_id">{{ row.label }}{{ row.active?'':'（已停用）' }}</option></select></label>
          <label>可靠退款流水号<input v-model="refund.source_event_id" placeholder="没有可靠编号时留空"></label>
          <label><input type="checkbox" v-model="refund.manually_confirmed">已逐笔核对为一个独立退款事件</label></template>
        <label>退款核对原因<input v-model="refundReason" maxlength="500"></label><button type="submit" :disabled="refundReadOnly">保存退款核对</button> <button type="button" @click="discard">撤销维护草稿</button>
      </form>
    </fieldset><p v-if="busy" role="status">正在读取或保存…</p>
  </details>`,
};
