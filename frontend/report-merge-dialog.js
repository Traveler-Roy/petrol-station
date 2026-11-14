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
 <header><div><h2 id="merge-title">合并 {{plan.oil}} 价档</h2><p>选来源、改采用值，确认后只更新当前报表。</p></div><button aria-label="关闭合并窗口" @click="$emit('cancel')">×</button></header>
 <nav class="merge-mode"><button :aria-pressed="mode==='rows'" :disabled="plan.rows.length<2||plan.net===null" @click="mode='rows'">整行合并</button><button :aria-pressed="mode==='orders'" :disabled="!items.length" @click="mode='orders'">按来源订单选择</button></nav>
 <p v-if="plan.sourceError" role="status">{{plan.sourceError}}</p>
 <section v-if="mode==='rows'" class="merge-before"><h3>所选价档</h3><div class="merge-table-scroll"><table><thead><tr><th>原单价</th><th>原销量（升）</th><th>本次采用升数</th></tr></thead><tbody><tr v-for="(row,index) in plan.rows" :key="index"><td>{{row.unit_price??'未填'}}</td><td>{{row.net_liters}}</td><td><input v-model="values[index]" inputmode="decimal" :aria-label="'第'+(index+1)+'行采用升数'"></td></tr></tbody></table></div><p>整行移入；修改采用升数会记录为人工调整。需要保留部分销量时，请切换“按来源订单选择”。</p></section>
 <section v-else class="merge-before">
 <div class="merge-filters"><label>支付方式<select v-model="method" aria-label="支付方式"><option value="">全部支付方式</option><option v-for="m in methods">{{m}}</option></select></label><label>优惠类型<select v-model="discount" aria-label="优惠类型"><option value="">全部优惠类型</option><option value="none">未使用额外优惠</option><option v-for="d in discounts">{{d}}</option></select></label><button @click="selectFiltered(true)">选中全部筛选结果</button><button @click="selectFiltered(false)">取消筛选结果勾选</button></div>
 <p>筛选 {{filtered.length}} 笔 · 已选 {{items.filter(e=>e.selected).length}} 笔。原始订单只读；移入部分升数后，剩余留在原价档。</p>
 <div class="merge-table-scroll merge-source-orders"><table><thead><tr><th>选择</th><th>时间 / 支付方式</th><th>成交单价</th><th>原始升数 / 实付元</th><th>优惠明细</th><th>当前可用升数</th><th>移入升数</th><th>采用升数</th></tr></thead><tbody><tr v-for="e in pageRows" :key="e.key"><td><input type="checkbox" v-model="e.selected" @change="syncChannels" :aria-label="'选择来源订单 '+e.key"></td><td>{{e.time}}<br>{{e.payment_method}}</td><td>{{e.unit_price}}</td><td>{{e.liters}} / {{e.paid}}</td><td><div v-for="(amount,name) in e.discounts">{{name}} {{amount}} 元</div><span v-if="!Object.keys(e.discounts).length">—</span></td><td>{{e.available}}</td><td><input v-model="e.take" @input="takeChanged(e)" inputmode="decimal" :aria-label="'移入升数 '+e.key"></td><td><input v-model="e.adopted" @input="e.selected&&syncChannels()" inputmode="decimal" :aria-label="'采用升数 '+e.key"></td></tr></tbody></table></div>
 <div class="merge-pages"><button :disabled="page===0" @click="page--">上一页</button><span>{{page+1}} / {{Math.max(1,Math.ceil(filtered.length/40))}}</span><button :disabled="(page+1)*40>=filtered.length" @click="page++">下一页</button></div>
 <details v-if="plan.orderUnavailable?.length"><summary>{{plan.orderUnavailable.length}} 个价档无法准确对应订单</summary><p v-for="r in plan.orderUnavailable">{{r.price}} 元/升：{{r.reason}}</p></details>
 </section>
 <section class="merge-after"><h3>合并结果</h3><label>采用单价（元/升）<input ref="price" v-model="price" inputmode="decimal" aria-label="合并后单价" placeholder="填写采用单价" /></label><p class="merge-total">移入 {{taken??'待选择'}} 升 → 采用 <strong>{{net??'待填写'}} 升</strong> · 人工调整 {{delta??'待核对'}} 升</p>
 <label>调整说明（选填）<input v-model="note" maxlength="500" aria-label="合并调整说明" placeholder="如：按交班凭证修正" /></label>
 <template v-if="plan.group==='price_tiers'"><p>默认按所选来源汇总，可修改渠道分配；重新选择订单会重新汇总。</p><div class="merge-channel-fields"><label v-for="c in mergeChannels">{{c[1]}}（升）<input v-model="channels[c[0]]" inputmode="decimal" :aria-label="'合并后'+c[1]+'销量'" placeholder="待分配" /></label></div><p role="status">渠道合计 {{channelTotal??'待填写'}} 升 · 待分配差额 {{remainder??'待核对'}} 升</p><p>分类金额按采用单价计算；原始实付与班结收款明细不变。</p></template>
 </section><p v-if="error||localError" role="alert" class="merge-error">{{localError||error}}</p>
 <footer><span>确认后可撤销；保存不清空撤销记录。</span><button @click="$emit('cancel')">取消</button><button class="primary" :disabled="busy||!price.trim()" @click="confirm">确认合并</button></footer></dialog>`,
};
