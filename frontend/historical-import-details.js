// These drafts are emitted to the batch owner; no request saves them separately.
export const HistoricalImportDetails = {
  props: {businessDate:String, draft:Object, busy:Boolean}, emits:['change'],
  data() { return {value:this.draft || {confirm_shift:false, confirmed_by:'', reason:'',
    quick:false, rows:[], cash_actual:''}}; },
  watch: {value:{deep:true,handler(){this.$emit('change',{business_date:this.businessDate,...this.value});}}},
  methods: {add(){this.value.rows.push({oil:'92#',unit_price:'',today_volume:'',previous_volume:'',traffic_count:''});}},
  template:`<details class="financial-fact-editor"><summary>本批班报确认与人工资料</summary>
    <p>这些内容随整批保存。缺少的人工资料保留空白；原班报须在本次核对确认，保存后历史日只读。</p>
    <fieldset :disabled="busy"><label><input type="checkbox" v-model="value.confirm_shift" />已核对本日原综合班报，随批次确认</label>
      <label>本批班报确认人<input v-model="value.confirmed_by" maxlength="100" /></label>
      <label>本批资料确认原因<input v-model="value.reason" maxlength="500" /></label>
      <label><input type="checkbox" v-model="value.quick" />本批录入人工快报</label>
      <div v-if="value.quick" class="financial-table"><table><thead><tr><th>油品</th><th>单价</th><th>今日销量/L</th><th>前日销量/L</th><th>车流量</th><th>操作</th></tr></thead><tbody>
        <tr v-for="(row,index) in value.rows" :key="index"><td><input v-model="row.oil" aria-label="历史快报油品" /></td><td><input v-model="row.unit_price" aria-label="历史快报单价" /></td><td><input v-model="row.today_volume" aria-label="历史快报今日销量" /></td><td><input v-model="row.previous_volume" aria-label="历史快报前日销量" /></td><td><input v-model="row.traffic_count" aria-label="历史快报车流量" /></td><td><button type="button" @click="value.rows.splice(index,1)">删除</button></td></tr>
      </tbody></table><button type="button" @click="add">新增历史快报行</button></div>
      <label>本批人工交班现金/元<input v-model="value.cash_actual" inputmode="decimal" /></label>
    </fieldset></details>`,
};
