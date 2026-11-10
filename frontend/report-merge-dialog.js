import { mergeChannels } from './report-row-merge.js';
import { decimalSum, decimalDifference } from './report-number.js';
export const ReportMergeDialog={
  props:{plan:Object,error:String,busy:Boolean},emits:['confirm','cancel'],
  data(){return {price:'',channels:{...this.plan.channels},mergeChannels};},
  computed:{
    channelTotal(){return decimalSum(Object.values(this.channels));},
    remainder(){return decimalDifference(this.plan.net,this.channelTotal||'0');},
  },
  mounted(){this.$refs.dialog.showModal();this.$refs.price.focus({preventScroll:true});},
  beforeUnmount(){this.$refs.dialog?.close();},
  methods:{trap(event){if(event.key==='Tab'){const nodes=[...this.$refs.dialog.querySelectorAll('button:not(:disabled),input:not(:disabled)')];if(event.shiftKey&&document.activeElement===nodes[0]){event.preventDefault();nodes.at(-1)?.focus();}else if(!event.shiftKey&&document.activeElement===nodes.at(-1)){event.preventDefault();nodes[0]?.focus();}}}},
  template:`<dialog ref="dialog" class="report-merge-dialog" aria-labelledby="merge-title" @cancel.prevent="$emit('cancel')" @keydown.stop="trap">
    <header><div><h2 id="merge-title">合并 {{plan.oil}} 价档</h2><p>{{plan.rows.length}} 行合为 1 行 · 总销量保持 {{plan.net}} 升</p></div><button aria-label="关闭合并窗口" @click="$emit('cancel')">×</button></header>
    <div class="merge-before"><h3>合并前</h3><div class="merge-table-scroll"><table><thead><tr><th>单价（元/升）</th><th>销量（升）</th><template v-if="plan.group==='price_tiers'"><th v-for="c in mergeChannels">{{c[1]}}（升）</th></template></tr></thead><tbody><tr v-for="(row,index) in plan.rows" :key="index"><td>{{row.unit_price??'未填'}}</td><td>{{row.net_liters}}</td><template v-if="plan.group==='price_tiers'"><td v-for="c in mergeChannels">{{row.report_channels?.[c[0]]??'待分配'}}</td></template></tr></tbody></table></div></div>
    <section class="merge-after"><h3>合并后</h3><label>采用单价（元/升）<input ref="price" v-model="price" inputmode="decimal" aria-label="合并后单价" placeholder="填写采用单价" /></label><p class="merge-total">{{plan.oil}} · {{price||'待填单价'}} 元/升 · <strong>{{plan.net}} 升</strong></p>
      <template v-if="plan.group==='price_tiers'"><p>各渠道默认汇总所选行，可重新分配；无销量填 0。</p><div class="merge-channel-fields"><label v-for="c in mergeChannels">{{c[1]}}（升）<input v-model="channels[c[0]]" inputmode="decimal" :aria-label="'合并后'+c[1]+'销量'" placeholder="待分配" /></label></div><p role="status">渠道合计 {{channelTotal??'待填写'}} 升 · 待分配差额 {{remainder??'待核对'}} 升</p><p>分类计算金额仍按渠道升数 × 采用单价联动；原始订单实收和班结收款明细不变。</p></template>
    </section><p v-if="error" role="alert" class="merge-error">{{error}}</p>
    <footer><span>确认后返回预览，核对后保存；支持撤销。</span><button @click="$emit('cancel')">取消</button><button class="primary" :disabled="busy||!price.trim()" @click="$emit('confirm',price,channels)">确认合并</button></footer>
  </dialog>`,
};
