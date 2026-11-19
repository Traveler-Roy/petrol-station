import { mergeChannels } from './report-row-merge.js';
import { sourceSelection } from './report-order-merge.js';
import { decimalSum, decimalDifference } from './report-number.js';
export const ReportMergeDialog={
 props:{plan:Object,error:String,busy:Boolean},emits:['confirm','cancel'],
 data(){return {price:'',channels:this.plan.sourceMode?{}:{...this.plan.channels},mergeChannels,mode:this.plan.sourceMode?'orders':'rows',values:this.plan.rows.map(r=>r.net_liters),note:'',method:'',discount:'',page:0,localError:'',
  items:(this.plan.orderEntries||[]).map(e=>({...e,selected:false,take:e.available,adopted:e.available}))};},
 computed:{
  methods(){return [...new Set(this.items.map(e=>e.payment_method))];},
  discounts(){return [...new Set(this.items.flatMap(e=>Object.keys(e.discounts)))];},
  filtered(){return this.items.filter(e=>(!this.method||e.payment_method===this.method)&&(!this.discount||this.discount==='none'&&!Object.keys(e.discounts).length||e.discounts[this.discount]));},
  pageRows(){return this.filtered.slice(this.page*40,(this.page+1)*40);},
  selection(){try{return sourceSelection(this.plan,this.items);}catch(e){return {net:null,taken:null,channels:{},error:e.message};}},
  net(){return this.mode==='orders'?this.selection.net:decimalSum(this.values);},
  taken(){return this.mode==='orders'?this.selection.taken:this.plan.net;},
  delta(){return decimalDifference(this.net,this.taken);},
  channelTotal(){return decimalSum(Object.values(this.channels));},
  channelsComplete(){return mergeChannels.every(([key])=>/^\d+(?:\.\d+)?$/.test(String(this.channels[key] ?? '')));},
  remainder(){return decimalDifference(this.net,this.channelTotal||'0');},
 },
 watch:{method(){this.page=0;},discount(){this.page=0;},mode(){this.syncChannels();}},
 mounted(){this.$refs.dialog.showModal();this.$refs.price.focus({preventScroll:true});},
 beforeUnmount(){this.$refs.dialog?.close();},
 methods:{
  syncChannels(){if(this.mode==='orders')this.channels={...this.selection.channels};else this.channels={...this.plan.channels};},
  selectFiltered(value){this.filtered.forEach(e=>e.selected=value);this.syncChannels();},
  takeChanged(e){e.adopted=e.take;if(e.selected)this.syncChannels();},
  confirm(){this.localError='';if(this.mode==='orders'&&this.selection.error){this.localError=this.selection.error;return;}
   this.$emit('confirm',this.price,this.channels,this.mode==='orders'?{kind:'orders',items:this.items.map(({key,selected,take,adopted})=>({key,selected,take,adopted})),note:this.note}:{kind:'rows',values:this.values,note:this.note});},
  trap(event){if(event.key==='Tab'){const nodes=[...this.$refs.dialog.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled)')].filter(e=>e.getClientRects().length);if(event.shiftKey&&document.activeElement===nodes[0]){event.preventDefault();nodes[nodes.length-1]?.focus();}else if(!event.shiftKey&&document.activeElement===nodes[nodes.length-1]){event.preventDefault();nodes[0]?.focus();}}},
 },
 template:`<dialog ref="dialog" class="report-merge-dialog" aria-labelledby="merge-title" @cancel.prevent="$emit('cancel')" @keydown.stop="trap">
  <header class="merge-heading">
    <div>
      <p>报表预览　/　{{ plan.group==='price_tiers' ? '价档明细' : '快报明细' }}</p>
      <h2 id="merge-title">合并 {{ plan.oil }} 价档</h2>
    </div>
    <button type="button" class="merge-close" aria-label="关闭合并窗口" @click="$emit('cancel')">×</button>
  </header>
  <div class="merge-body">
    <section class="merge-before" aria-labelledby="merge-source-heading">
      <h3 id="merge-source-heading">来源价档 <small>{{ mode==='rows' ? '已选 '+plan.rows.length+' 行' : '已选 '+items.filter(e=>e.selected).length+' 笔' }}</small></h3>
      <nav class="merge-mode" aria-label="合并方式">
        <button :aria-pressed="mode==='rows'" :disabled="plan.rows.length<2||plan.net===null" @click="mode='rows'">整行合并</button>
        <button :aria-pressed="mode==='orders'" :disabled="!items.length" @click="mode='orders'">按来源订单选择</button>
      </nav>
      <p v-if="plan.sourceError" role="status">{{plan.sourceError}}</p>
      <template v-if="mode==='rows'">
        <p class="merge-instructions">整行移入，修改采用升数会记为人工调整。<br>要保留部分销量，请按来源订单选择。</p>
        <div class="merge-table-scroll">
          <table aria-label="来源价档">
            <thead><tr><th>原单价（元/升）</th><th>原销量（升）</th><th>本次采用（升）</th></tr></thead>
            <tbody><tr v-for="(row,index) in plan.rows" :key="plan.indices[index]">
              <td>{{ row.unit_price ?? '未填' }}</td><td>{{ row.net_liters }}</td>
              <td><input v-model="values[index]" inputmode="decimal" :aria-label="'第'+(index+1)+'行采用升数'"></td>
            </tr></tbody>
            <tfoot><tr><th scope="row">合计</th><td>{{ taken }}</td><td>{{ net ?? '待填写' }}</td></tr></tfoot>
          </table>
        </div>
      </template>
      <template v-else>
 <div class="merge-filters"><label>支付方式<select v-model="method" aria-label="支付方式"><option value="">全部支付方式</option><option v-for="m in methods">{{m}}</option></select></label><label>优惠类型<select v-model="discount" aria-label="优惠类型"><option value="">全部优惠类型</option><option value="none">未使用额外优惠</option><option v-for="d in discounts">{{d}}</option></select></label><button @click="selectFiltered(true)">选中全部筛选结果</button><button @click="selectFiltered(false)">取消筛选结果勾选</button></div>
 <p>筛选 {{filtered.length}} 笔 · 已选 {{items.filter(e=>e.selected).length}} 笔。原始订单只读；移入部分升数后，剩余留在原价档。</p>
 <div class="merge-table-scroll merge-source-orders"><table><thead><tr><th>选择</th><th>时间 / 支付方式</th><th>成交单价</th><th>原始升数 / 实付元</th><th>优惠明细</th><th>当前可用升数</th><th>移入升数</th><th>采用升数</th></tr></thead><tbody><tr v-for="e in pageRows" :key="e.key"><td><input type="checkbox" v-model="e.selected" @change="syncChannels" :aria-label="'选择来源订单 '+e.key"></td><td>{{e.time}}<br>{{e.payment_method}}</td><td>{{e.unit_price}}</td><td>{{e.liters}} / {{e.paid}}</td><td><div v-for="(amount,name) in e.discounts">{{name}} {{amount}} 元</div><span v-if="!Object.keys(e.discounts).length">—</span></td><td>{{e.available}}</td><td><input v-model="e.take" @input="takeChanged(e)" inputmode="decimal" :aria-label="'移入升数 '+e.key"></td><td><input v-model="e.adopted" @input="e.selected&&syncChannels()" inputmode="decimal" :aria-label="'采用升数 '+e.key"></td></tr></tbody></table></div>
 <div class="merge-pages"><button :disabled="page===0" @click="page--">上一页</button><span>{{page+1}} / {{Math.max(1,Math.ceil(filtered.length/40))}}</span><button :disabled="(page+1)*40>=filtered.length" @click="page++">下一页</button></div>
 <details v-if="plan.orderUnavailable?.length"><summary>{{plan.orderUnavailable.length}} 个价档无法准确对应订单</summary><p v-for="r in plan.orderUnavailable">{{r.price}} 元/升：{{r.reason}}</p></details>
      </template>
      <aside class="merge-scope"><strong>仅更新当前报表</strong>
        <p>{{ plan.group==='price_tiers' ? '分类金额按采用单价计算。原始实付与班结收款明细不变。' : '合并结果仅用于销售快报明细。' }}</p>
      </aside>
    </section>
    <section class="merge-after" aria-labelledby="merge-result-heading">
      <h3 id="merge-result-heading">合并结果预览</h3>
      <dl class="merge-metrics">
        <div><dt>移入</dt><dd>{{ taken ?? '—' }} <small>升</small></dd></div>
        <div><dt>采用</dt><dd>{{ net ?? '—' }} <small>升</small></dd></div>
        <div><dt>人工调整</dt><dd>{{ delta ?? '—' }} <small>升</small></dd></div>
      </dl>
      <div class="merge-input-pair">
        <label><span>采用单价（元/升） <em>*</em></span><input ref="price" v-model="price" required inputmode="decimal" aria-label="合并后单价" placeholder="请输入单价"></label>
        <label>调整说明（选填）<input v-model="note" maxlength="500" aria-label="合并调整说明" placeholder="如：按交班凭证修正"></label>
      </div>
      <template v-if="plan.group==='price_tiers'">
        <h4>渠道分配（升）</h4>
        <div class="merge-channel-fields"><label v-for="[key,label] in mergeChannels" :key="key">{{ label }}
          <input v-model="channels[key]" inputmode="decimal" :aria-label="'合并后'+label+'销量'" placeholder="待分配">
        </label></div>
        <div class="merge-balance" role="status"><strong>渠道合计　{{ channelTotal ?? '—' }} 升</strong>
          <strong :class="remainder==='0' && channelsComplete ? 'balanced' : 'pending'"><span v-if="remainder==='0' && channelsComplete" aria-hidden="true">✓ </span>待分配差额　{{ remainder ?? '—' }} 升</strong>
        </div>
        <p class="merge-caption">默认按所选来源汇总，重新选择订单后会重新汇总。</p>
      </template>
    </section>
  </div>
  <footer class="merge-footer">
    <span class="merge-undo-note">确认后可撤销，保存后仍保留撤销记录。</span>
    <span v-if="localError||error" role="alert" class="merge-error">{{ localError||error }}</span>
    <span v-else-if="!price.trim()" class="merge-required">请先填写采用单价</span>
    <div class="merge-footer-actions"><button @click="$emit('cancel')">取消</button>
      <button class="primary" :disabled="busy||!price.trim()" @click="confirm">确认合并</button></div>
  </footer>
 </dialog>`,
};
