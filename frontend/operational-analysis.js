import { PetrolStationAPI as api } from './api.js';
import { PetrolAppBridge } from './app-context.js';

const emptyMapping = () => ({attendant:'',crew:'',start_date:'',end_date:''});
export const OperationalAnalysis = {
  props: ['payload','stationName'], emits: ['updated'],
  data: () => ({epoch:0,busy:false,error:'',notice:'',currentStart:'',currentEnd:'',previousStart:'',previousEnd:'',period:null,
    targetOpen:false,targetMonth:'',target:{sales_settlement:'',volume_liters:''},targetBaseline:'',targetRevision:0,targetReason:'',
    mappingOpen:false,mappings:[],mappingId:'',mapping:emptyMapping(),mappingBaseline:'',mappingRevision:0,mappingReason:''}),
  computed: {
    cutoff() { return this.payload?.data_quality?.cutoff || ''; },
    operations() { return this.payload?.operations || {}; },
    targetDirty() { return Boolean(this.targetBaseline && (JSON.stringify(this.target)!==this.targetBaseline || this.targetReason)); },
    mappingDirty() { return Boolean(this.mappingBaseline && (JSON.stringify(this.mapping)!==this.mappingBaseline || this.mappingReason)); },
    comparisonRows() { const source=this.period?.comparison || this.operations.year_over_year?.comparison || {}; return [
      ['paid_amount','销售结算 / 元'],['volume_liters','泵码净销量 / L'],['net_cash_inflow','资金净流入 / 元'],['fuel_order_count','油品订单 / 单']
    ].map(([key,label]) => ({key,label,...(source[key] || {})})); },
    priceRows() { return (this.period?.price_analysis || this.operations.price_analysis)?.oils || []; },
  },
  watch: {cutoff:{immediate:true,handler(){this.reset();}},stationName(){this.reset();}},
  mounted() {
    this.unregister = PetrolAppBridge.registerDraftGuard?.(() => this.guard(), {owner:`operational-analysis-${this.$.uid}`,scope:'global',
      isActive:() => Boolean(this.$el?.closest('.view-panel')?.classList.contains('active') && !this.$el?.closest('[hidden]'))});
    window.addEventListener('beforeunload',this.beforeUnload);
  },
  beforeUnmount(){this.epoch++;this.unregister?.();window.removeEventListener('beforeunload',this.beforeUnload);},
  methods: {
    text(value){return value===null || value===undefined || value==='' ? '—' : String(value);},
    ratio(item){if(item.status==='new')return '新增';if(item.relative_change===null || item.relative_change===undefined)return '—';return `${(Number(item.relative_change)*100).toFixed(2)}%`;},
    completion(value){return value===null || value===undefined ? '—' : `${(Number(value)*100).toFixed(2)}%`;},
    beforeUnload(event){if(this.busy || this.targetDirty || this.mappingDirty){event.preventDefault();event.returnValue='';}},
    reset(){this.epoch++;this.busy=false;this.period=null;this.error='';this.notice='';this.targetOpen=false;this.mappingOpen=false;this.targetBaseline='';this.mappingBaseline='';this.targetReason='';this.mappingReason='';
      this.currentEnd=this.cutoff;this.currentStart=this.cutoff;this.previousStart=this.cutoff;this.previousEnd=this.cutoff;this.targetMonth=this.cutoff.slice(0,7);},
    async run(operation){if(this.busy || !this.stationName)return false;const epoch=this.epoch;this.busy=true;this.error='';this.notice='';
      try {const value=await operation();if(epoch!==this.epoch)return false;return value;}
      catch(error){if(epoch===this.epoch)this.error=error.message;return false;}
      finally{if(epoch===this.epoch)this.busy=false;}},
    async compare(year=false){const query=new URLSearchParams(year ? {start:this.currentStart,end:this.currentEnd,cutoff:this.cutoff} : {
      current_start:this.currentStart,current_end:this.currentEnd,previous_start:this.previousStart,previous_end:this.previousEnd,cutoff:this.cutoff});
      const result=await this.run(() => api.request(`/api/analytics/${year?'year-over-year':'period-comparison'}?${query}`,{stationName:this.stationName}));if(result)this.period=result;},
    async loadTarget(){if(this.targetDirty){this.error='请先保存或撤销当前目标草稿。';return;}const result=await this.run(() => api.request(`/api/analytics/monthly-targets/${encodeURIComponent(this.targetMonth)}`,{stationName:this.stationName}));
      if(result){this.target={sales_settlement:result.data?.sales_settlement ?? '',volume_liters:result.data?.volume_liters ?? ''};this.targetRevision=result.revision;this.targetBaseline=JSON.stringify(this.target);this.targetReason='';}},
    async saveTarget(){if(!this.targetReason.trim()){this.error='请填写目标修订原因。';return false;}
      const result=await this.run(() => api.request(`/api/analytics/monthly-targets/${encodeURIComponent(this.targetMonth)}`,{method:'PUT',stationName:this.stationName,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({data:this.target,expected_revision:this.targetRevision,reason:this.targetReason})}));
      if(result){this.targetRevision=result.revision;this.targetBaseline=JSON.stringify(this.target);this.targetReason='';this.notice='月度目标已保存，整月目标不按天摊派。';this.$emit('updated');return true;}return false;},
    async loadMappings(){const result=await this.run(() => api.request('/api/analytics/crew-mappings',{stationName:this.stationName}));if(result)this.mappings=result.mappings;},
    selectMapping(row){if(this.mappingDirty){this.error='请先保存或撤销班组草稿。';return;}this.mappingId=row?.mapping_id || `crew-${Date.now().toString(36)}-${Math.random().toString(36).slice(2,8)}`;
      this.mapping={attendant:row?.attendant || '',crew:row?.crew || '',start_date:row?.start_date || this.cutoff,end_date:row?.end_date || ''};this.mappingRevision=row?.revision || 0;this.mappingBaseline=JSON.stringify(this.mapping);this.mappingReason='';},
    async saveMapping(){if(!this.mappingReason.trim()){this.error='请填写班组修订原因。';return false;}
      const result=await this.run(() => api.request(`/api/analytics/crew-mappings/${encodeURIComponent(this.mappingId)}`,{method:'PUT',stationName:this.stationName,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({data:this.mapping,expected_revision:this.mappingRevision,reason:this.mappingReason})}));
      if(result){this.mappings=result.mappings;this.mappingBaseline='';this.mappingReason='';this.selectMapping(result.mappings.find(row=>row.mapping_id===this.mappingId));this.notice='班组生效映射已保存。';this.$emit('updated');return true;}return false;},
    discardTarget(){if(this.targetBaseline)this.target=JSON.parse(this.targetBaseline);this.targetReason='';},
    discardMapping(){if(this.mappingBaseline)this.mapping=JSON.parse(this.mappingBaseline);this.mappingReason='';},
    async guard(){if(this.busy)return false;if(!this.targetDirty && !this.mappingDirty)return true;const choice=await PetrolAppBridge.askUnsaved?.();
      if(choice==='discard'){this.discardTarget();this.discardMapping();return true;}if(choice==='save'){if(this.targetDirty && !await this.saveTarget())return false;if(this.mappingDirty && !await this.saveMapping())return false;return true;}return false;},
  },
  template:`<section class="analytics-trend-panel analytics-full-panel operational-analysis" aria-label="经营区间与目标">
    <h2>区间对比与经营目标</h2><p>事实截止日：{{ cutoff || '尚无业务日' }}。缺日和缺确认资料保留缺项。</p>
    <p v-if="error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <fieldset :disabled="busy || !cutoff"><legend>选择两个业务日期区间</legend>
      <div class="operational-date-fields"><label>本期开始<input type="date" v-model="currentStart" :max="cutoff"></label><label>本期结束<input type="date" v-model="currentEnd" :max="cutoff"></label>
      <label>上期开始<input type="date" v-model="previousStart" :max="cutoff"></label><label>上期结束<input type="date" v-model="previousEnd" :max="cutoff"></label></div>
      <button type="button" @click="compare(false)">对比两个区间</button> <button type="button" @click="compare(true)">本期同日历同比</button>
    </fieldset>
    <h3>{{ period ? (period.year_over_year ? '所选区间同比' : '所选区间对比') : '最近30个自然业务日同比' }}</h3>
    <p v-if="period && !period.completeness.complete">区间资料不完整。本期缺日：{{ period.current.completeness.missing_days.join('、') || '无' }}；上期缺日：{{ period.previous.completeness.missing_days.join('、') || '无' }}；未确认日期：{{ [...period.current.completeness.unconfirmed_days,...period.previous.completeness.unconfirmed_days].join('、') || '无' }}。<span v-if="period.current.completeness.accepted_volume_difference_days?.length || period.previous.completeness.accepted_volume_difference_days?.length">已接受出表销量差额：{{ [...new Set([...period.current.completeness.accepted_volume_difference_days,...period.previous.completeness.accepted_volume_difference_days])].join('、') }}。</span></p>
    <div class="operational-table-wrap"><table><thead><tr><th>指标</th><th>本期</th><th>上期</th><th>增减</th><th>变化</th></tr></thead><tbody><tr v-for="row in comparisonRows" :key="row.key"><th>{{ row.label }}</th><td>{{ text(row.recent) }}</td><td>{{ text(row.previous) }}</td><td>{{ text(row.absolute_change) }}</td><td>{{ ratio(row) }}</td></tr></tbody></table></div>
    <h3>{{ period ? '所选区间价格与销量影响 / 元' : '最近30日对前30日价格与销量影响 / 元' }}</h3><p>本期量×价差，上期价×量差。确认价档加权价仅用于因素分解；优惠变化单列，不代替应收。</p>
    <div class="operational-table-wrap"><table><thead><tr><th>油品</th><th>价格影响</th><th>销量影响</th><th>逐档舍入差额</th><th>不可计算原因</th></tr></thead><tbody><tr v-for="row in priceRows" :key="row.oil"><th>{{ row.oil }}</th><td>{{ text(row.price_effect) }}</td><td>{{ text(row.volume_effect) }}</td><td>{{ text(row.rounding_difference) }}</td><td>{{ row.reason || '—' }}</td></tr></tbody></table></div>
    <p>优惠变化：{{ text((period?.price_analysis || operations.price_analysis)?.discount_change) }} 元。</p>
    <h3>月度目标</h3><p>{{ operations.month_target?.month }}：截至 {{ cutoff }} 的当月累计 / 整月目标。</p>
    <div class="operational-table-wrap"><table><thead><tr><th>指标</th><th>累计</th><th>整月目标</th><th>完成率</th><th>缺项说明</th></tr></thead><tbody><tr v-for="(row,key) in operations.month_target?.metrics" :key="key"><th>{{ key==='sales_settlement' ? '销售结算 / 元' : '泵码净销量 / L' }}</th><td>{{ text(row.actual) }}</td><td>{{ text(row.target) }}</td><td>{{ completion(row.completion_ratio) }}</td><td>{{ row.reason || '—' }}</td></tr></tbody></table></div>
    <details @toggle="targetOpen=$event.target.open"><summary>维护月度目标</summary><fieldset :disabled="busy"><label>目标月份<input type="month" v-model="targetMonth" :disabled="targetDirty"></label> <button type="button" @click="loadTarget">读取目标</button>
      <template v-if="targetBaseline"><label>整月销售结算目标 / 元<input inputmode="decimal" v-model="target.sales_settlement"></label><label>整月销量目标 / L<input inputmode="decimal" v-model="target.volume_liters"></label><label>目标修订原因<input v-model="targetReason"></label><button type="button" @click="saveTarget">保存月度目标</button> <button type="button" @click="discardTarget">撤销目标草稿</button></template></fieldset></details>
    <h3>班组订单结果</h3><p>最近30个自然业务日，按订单加油员匹配生效班组；不分摊泵码量。未匹配单列。</p>
    <p v-if="operations.crew_results && !operations.crew_results.completeness.complete">班组区间资料不完整，当前结果仅覆盖已有订单。缺日：{{ operations.crew_results.completeness.missing_days.join('、') || '无' }}。</p>
    <div class="operational-table-wrap"><table><thead><tr><th>班组</th><th>订单 / 单</th><th>原消费订单量 / L</th><th>原消费结算 / 元</th></tr></thead><tbody><tr v-for="row in operations.crew_results?.groups" :key="String(row.matched)+':'+row.crew"><th>{{ row.label }}</th><td>{{ row.order_count }}</td><td>{{ text(row.order_volume_liters) }}</td><td>{{ text(row.order_sales_settlement) }}</td></tr></tbody></table></div>
    <details @toggle="mappingOpen=$event.target.open"><summary>维护班组生效映射</summary><fieldset :disabled="busy"><button type="button" @click="loadMappings">读取班组映射</button> <button type="button" @click="selectMapping(null)">新增班组映射</button>
      <div v-for="row in mappings" :key="row.mapping_id">{{ row.attendant }} → {{ row.crew }}（{{ row.start_date }} 至 {{ row.end_date || '长期' }}） <button type="button" @click="selectMapping(row)">修订映射</button></div>
      <template v-if="mappingBaseline"><label>加油员<input v-model="mapping.attendant"></label><label>班组<input v-model="mapping.crew"></label><label>生效开始日<input type="date" v-model="mapping.start_date"></label><label>生效结束日<input type="date" v-model="mapping.end_date"></label><label>班组修订原因<input v-model="mappingReason"></label><button type="button" @click="saveMapping">保存班组映射</button> <button type="button" @click="discardMapping">撤销班组草稿</button></template></fieldset></details>
  </section>`,
};
