import { mergeChannels } from './report-row-merge.js';
import { resolveMergePricing, sourceSelection, suggestedChannelPrices } from './report-order-merge.js';
import { decimalSum, decimalDifference, displayUnitPrice } from './report-number.js';
export const ReportMergeDialog={
 props:{plan:Object,error:String,busy:Boolean},emits:['confirm','cancel'],
 data(){return {price:'',channelPrices:{},channels:this.plan.sourceMode?{}:{...this.plan.channels},mergeChannels,mode:this.plan.sourceMode?'orders':'rows',values:this.plan.rows.map(r=>r.net_liters),note:'',sourceIndex:'',method:'',discount:'',page:0,localError:'',
  items:(this.plan.orderEntries||[]).map(e=>({...e,selected:false,take:e.available,adopted:e.available}))};},
 computed:{
  methods(){return [...new Set(this.items.map(e=>e.payment_method))];},
  discounts(){return [...new Set(this.items.flatMap(e=>Object.keys(e.discounts)))];},
  selectedCount(){return this.items.filter(e=>e.selected).length;},
  filtered(){return this.items.filter(e=>(this.sourceIndex===''||e.index===this.sourceIndex)&&(!this.method||e.payment_method===this.method)&&(!this.discount||this.discount==='none'&&!Object.keys(e.discounts).length||e.discounts[this.discount]));},
  pageRows(){return this.filtered.slice(this.page*40,(this.page+1)*40);},
  selection(){try{return sourceSelection(this.plan,this.items);}catch(e){return {net:null,taken:null,channels:{},error:e.message};}},
  suggestedPrices(){return suggestedChannelPrices(this.plan,this.mode==='orders'?(this.selection.selected||[]):undefined,this.values);},
  net(){return this.mode==='orders'?this.selection.net:decimalSum(this.values);},
  taken(){return this.mode==='orders'?this.selection.taken:this.plan.net;},
  pricing(){
   try{return resolveMergePricing(this.plan,this.price,this.channels,this.channelPrices,this.net,this.suggestedPrices);}
   catch(error){return {error:error.message};}
  },
  delta(){return decimalDifference(this.net,this.taken);},
  channelTotal(){return decimalSum(Object.values(this.channels));},
  channelsComplete(){return mergeChannels.every(([key])=>/^\d+(?:\.\d+)?$/.test(String(this.channels[key] ?? '')));},
  remainder(){return decimalDifference(this.net,this.channelTotal);},
 },
 watch:{filtered(){this.page=0;this.scrollToFirstOrder();},page(){this.scrollToFirstOrder();},mode(){this.syncChannels();}},
 mounted(){this.$refs.dialog.showModal();(this.$refs.method || this.$refs.price).focus({preventScroll:true});},
 beforeUnmount(){this.$refs.dialog?.close();},
 methods:{
  displayUnitPrice,
  scrollToFirstOrder(){if(this.$refs.orders)this.$refs.orders.scrollTop=0;},
  syncChannels(){if(this.mode==='orders')this.channels={...this.selection.channels};else this.channels={...this.plan.channels};},
  selectFiltered(value){this.filtered.forEach(e=>e.selected=value);this.syncChannels();},
  takeChanged(e){e.adopted=e.take;if(e.selected)this.syncChannels();},
  confirm(){this.localError='';if(this.pricing.error){this.localError=this.pricing.error;return;}if(this.mode==='orders'&&this.selection.error){this.localError=this.selection.error;return;}
   this.$emit('confirm',this.price,this.channels,this.mode==='orders'?{kind:'orders',items:this.items.map(({key,selected,take,adopted})=>({key,selected,take,adopted})),note:this.note,channelPrices:this.channelPrices}:{kind:'rows',values:this.values,note:this.note,channelPrices:this.channelPrices});},
  trap(event){if(event.key==='Tab'){const nodes=[...this.$refs.dialog.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled)')].filter(e=>e.getClientRects().length);if(event.shiftKey&&document.activeElement===nodes[0]){event.preventDefault();nodes[nodes.length-1]?.focus();}else if(!event.shiftKey&&document.activeElement===nodes[nodes.length-1]){event.preventDefault();nodes[0]?.focus();}}},
 },
 template:`<dialog ref="dialog" class="report-merge-dialog" :class="{'merge-orders-mode': mode==='orders'}"
   :aria-label="'合并 '+plan.oil+(plan.group==='price_tiers' ? ' 价档明细' : ' 快报明细')" @cancel.prevent="$emit('cancel')" @keydown.stop="trap">
  <div class="merge-body">
    <section class="merge-before" aria-labelledby="merge-list-heading">
      <div class="merge-list-heading">
        <h3 id="merge-list-heading">{{ plan.oil }} · {{ mode==='orders' ? '来源订单' : '所选价档' }}</h3>
        <span v-if="mode==='orders'" role="status">筛选 {{ filtered.length }} 笔 · 已选 {{ selectedCount }} 笔</span>
        <span v-else>{{ plan.rows.length }} 行</span>
      </div>
      <div v-if="mode==='rows'" class="merge-table-scroll">
        <table aria-label="来源价档">
          <thead><tr><th>原单价（元/升）</th><th>原销量（升）</th><th>本次采用（升）</th></tr></thead>
          <tbody><tr v-for="(row,index) in plan.rows" :key="plan.indices[index]">
            <td>{{ row.unit_price ?? '未填' }}</td><td>{{ row.net_liters }}</td>
            <td><input v-model="values[index]" inputmode="decimal" :aria-label="'第'+(index+1)+'行采用升数'"></td>
          </tr></tbody>
          <tfoot><tr><th scope="row">合计</th><td>{{ taken }}</td><td>{{ net ?? '待填写' }}</td></tr></tfoot>
        </table>
      </div>
      <template v-else>
        <div ref="orders" class="merge-table-scroll merge-source-orders">
          <table aria-label="来源订单">
            <thead><tr><th>选择</th><th>时间 / 支付方式</th><th>成交单价</th><th>原始升数 / 实付元</th><th>优惠明细</th><th>可用升数</th><th>移入升数</th><th>采用升数</th></tr></thead>
            <tbody>
              <tr v-for="e in pageRows" :key="e.key" :class="{'merge-selected': e.selected}">
                <td><input type="checkbox" v-model="e.selected" @change="syncChannels" :aria-label="'选择来源订单 '+e.key"></td>
                <td>{{ e.time }}<br>{{ e.payment_method }}</td>
                <td>{{ e.unit_price }}</td><td>{{ e.liters }} / {{ e.paid }}</td>
                <td><div v-for="(amount,name) in e.discounts" :key="name">{{ name }} {{ amount }} 元</div><span v-if="!Object.keys(e.discounts).length">—</span></td>
                <td>{{ e.available }}</td>
                <td><input v-model="e.take" @input="takeChanged(e)" inputmode="decimal" :aria-label="'移入升数 '+e.key"></td>
                <td><input v-model="e.adopted" @input="e.selected&&syncChannels()" inputmode="decimal" :aria-label="'采用升数 '+e.key"></td>
              </tr>
              <tr v-if="!filtered.length"><td colspan="8" class="merge-empty">没有符合筛选条件的订单</td></tr>
            </tbody>
          </table>
        </div>
        <nav v-if="filtered.length>40" class="merge-pages" aria-label="订单翻页">
          <button :disabled="page===0" @click="page--">上一页</button><span>{{page+1}} / {{Math.ceil(filtered.length/40)}}</span>
          <button :disabled="(page+1)*40>=filtered.length" @click="page++">下一页</button>
        </nav>
      </template>
    </section>
    <section class="merge-after" aria-label="合并设置">
      <div class="merge-sidebar-heading"><h3>合并方式</h3>
        <button type="button" class="merge-close" aria-label="关闭合并窗口" @click="$emit('cancel')">×</button>
      </div>
      <nav class="merge-mode" aria-label="合并方式">
        <button :aria-pressed="mode==='rows'" :disabled="plan.rows.length<2||plan.net===null" @click="mode='rows'">整行合并</button>
        <button :aria-pressed="mode==='orders'" :disabled="!items.length" @click="mode='orders'">按来源订单选择</button>
      </nav>
      <p v-if="plan.sourceError" role="status">{{plan.sourceError}}</p>
      <template v-if="mode==='orders'">
        <div class="merge-filters">
          <label v-if="plan.rows.length>1" class="merge-source-filter">来源价档
            <select v-model="sourceIndex"><option value="">全部价档</option>
              <option v-for="(row,n) in plan.rows" :key="plan.indices[n]" :value="plan.indices[n]">{{ row.unit_price }} 元/升 · 第 {{ plan.indices[n]+1 }} 行</option>
            </select>
          </label>
          <label>支付方式<select ref="method" v-model="method" aria-label="支付方式"><option value="">全部支付方式</option><option v-for="m in methods" :key="m">{{m}}</option></select></label>
          <label>优惠类型<select v-model="discount" aria-label="优惠类型"><option value="">全部优惠类型</option><option value="none">未使用额外优惠</option><option v-for="d in discounts" :key="d">{{d}}</option></select></label>
        </div>
        <div class="merge-filter-actions"><button :disabled="!filtered.length" @click="selectFiltered(true)">选中全部筛选结果</button>
          <button :disabled="!filtered.length" @click="selectFiltered(false)">取消筛选结果勾选</button></div>
        <details v-if="plan.orderUnavailable?.length"><summary>{{plan.orderUnavailable.length}} 个价档无法准确对应订单</summary>
          <p v-for="r in plan.orderUnavailable">{{r.price}} 元/升：{{r.reason}}</p></details>
      </template>
      <h3 class="merge-result-heading">合并结果</h3>
      <dl class="merge-metrics">
        <div><dt>移入</dt><dd>{{ taken ?? '—' }} <small>升</small></dd></div>
        <div><dt>采用</dt><dd>{{ net ?? '—' }} <small>升</small></dd></div>
        <div><dt>人工调整</dt><dd>{{ delta ?? '—' }} <small>升</small></dd></div>
      </dl>
      <div class="merge-input-pair">
        <label><span>{{ plan.group==='price_tiers' ? '默认单价' : '采用单价' }}（元/升） <em v-if="plan.group!=='price_tiers'">*</em></span><input ref="price" v-model="price" :required="plan.group!=='price_tiers'" inputmode="decimal" aria-label="合并后单价" placeholder="请输入单价"></label>
        <label>调整说明（选填）<input v-model="note" maxlength="500" aria-label="合并调整说明" placeholder="如：按交班凭证修正"></label>
      </div>
      <template v-if="plan.group==='price_tiers'">
        <h4>渠道分配</h4>
        <p v-if="!price.trim()" class="merge-caption">{{ pricing.price ? '合并单价按渠道加权计算：'+displayUnitPrice(pricing.price)+' 元/升' : Object.keys(channelPrices).length ? pricing.error : '可先填渠道单价。渠道销量分配齐全时，默认单价可留空。' }}</p>
        <table class="merge-channel-prices">
          <thead><tr><th>渠道</th><th>销量（升）</th><th>单价（元/升）</th></tr></thead>
          <tbody><tr v-for="[key,label] in mergeChannels" :key="key">
            <th scope="row">{{label}}</th>
            <td><input v-model="channels[key]" inputmode="decimal" :aria-label="'合并后'+label+'销量'" placeholder="待分配">
              <small v-if="mode==='rows' && plan.channelMissing?.[key]">原档 {{plan.channelMissing[key]}} 行未填</small></td>
            <td><input :value="channelPrices[key] ?? suggestedPrices[key] ?? ''" @input="channelPrices[key]=$event.target.value"
              inputmode="decimal" :aria-label="label+'单价'"
              :placeholder="suggestedPrices[key]===null && channelPrices[key]===undefined ? '价格不同，请填写' : (price || '默认单价')"></td>
          </tr></tbody>
        </table>
        <div class="merge-balance" role="status"><strong>渠道合计　{{ channelTotal ?? '—' }} 升</strong>
          <strong :class="remainder==='0' && channelsComplete ? 'balanced' : 'pending'"><span v-if="remainder==='0' && channelsComplete" aria-hidden="true">✓ </span>{{channelsComplete ? '待分配差额' : '按已填渠道计算的差额'}}　{{ remainder ?? '—' }} 升</strong>
        </div>
        <p v-if="price.trim() && net!==null && (!channelsComplete || remainder!=='0')" class="merge-caption">可按当前填写值合并，空白和差额将保留。</p>
        <p v-if="mode==='orders'" class="merge-caption">更改勾选会重新分配渠道升数。</p>
      </template>
    </section>
  </div>
  <footer class="merge-footer">
    <span v-if="localError||error" role="alert" class="merge-error">{{ localError||error }}</span>
    <div class="merge-footer-actions"><button @click="$emit('cancel')">取消</button>
      <button class="primary" :disabled="busy||(!price.trim()&&!pricing.price)" @click="confirm">确认合并</button></div>
  </footer>
 </dialog>`,
};
