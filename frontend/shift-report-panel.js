import { todayState } from "./today-state.js";
import { uiActionMixin } from "./ui-actions.js";
import { ReconciliationList } from "./reconciliation-list.js";
import { reactive } from "vue";
export const panelState = reactive({ model: { empty: true } });

export const ShiftReportPanel = {
  data: () => panelState,
  components: { ReconciliationList },
  setup: () => ({ today: todayState }),
  mixins: [uiActionMixin],

  template: `
    <section v-if="model.empty" class="module-card empty-state shift-report-empty"><strong>待上传综合班报表</strong><span>请使用“上传综合班报”选择班报文件；导入后这里展示逐枪泵码、双口径汇总与自动对账。</span><button id="shift-upload-trigger" class="secondary-button" type="button" @click="runAction($event)" :disabled="actionBusy('shift-upload-trigger')">上传综合班报</button></section>
    <template v-else>
      <div id="shift-feedback" class="shift-feedback" :class="today.shiftFeedbackType" role="status" aria-live="polite">{{ today.shiftFeedback }}</div>
      <details v-if="model.matchingHints && model.matchingHints.length" class="module-card"><summary>交班前后10分钟订单核对（{{ model.matchingHints.length }} 条）</summary><p>仅供人工匹配和确认；订单文件保持整份归日。</p><ul><li v-for="(hint, index) in model.matchingHints" :key="index">{{ hint.order_no }} · {{ hint.payment_time }} · 候选业务日 {{ hint.candidate_business_date }} · 距交班 {{ hint.offset_minutes }} 分钟</li></ul></details>
      <section class="module-card shift-hero"><div class="shift-hero-main"><span class="shift-hero-label">班次</span><strong class="shift-hero-title">{{ model.shiftLabel }}</strong><span class="shift-hero-time">{{ model.shiftTime }}</span></div><div class="shift-hero-meta"><div><span>来源文件</span><strong>{{ model.filename }}</strong></div><div><span>抬头站名</span><strong>{{ model.stationName }}</strong></div></div><div class="shift-hero-status shift-confirm-cell"><template v-if="model.confirmed"><span class="confirm-badge confirmed large">已确认</span><span v-if="model.confirmedBy" class="shift-confirmer">确认人：{{ model.confirmedBy }}</span></template><template v-else><span class="confirm-badge pending large">未确认</span><input id="shift-confirm-by" v-model="today.confirmedByDraft" type="text" placeholder="确认人（可留空）"><button id="confirm-shift-report" class="primary-button" type="button" @click="runAction($event)" :disabled="actionBusy('confirm-shift-report')">确认班报</button></template></div></section>
      <section v-if="model.warnings.length" class="module-card shift-warnings"><div class="panel-heading"><h2>班报告警</h2></div><ul><li v-for="warning in model.warnings" :key="warning">{{ warning }}</li></ul></section>
      <section class="module-card"><div class="panel-heading"><h2>逐枪泵码表</h2><span>来自油机综合班报表；漏传油量大于 0 的枪号已标红</span></div><div class="shift-table-scroll"><table class="shift-gun-table"><thead><tr><th v-for="label in ['枪号','油品','油价','起始字码','截止字码','走字','漏传油量']" :key="label">{{ label }}</th></tr></thead><tbody><tr v-for="(row, index) in model.gunTable.rows" :key="index" :class="{ 'missed-row': row.missed }"><td v-for="(value, column) in row.values" :key="column">{{ value }}</td></tr></tbody><tfoot><tr><td colspan="5">合计</td><td>{{ model.gunTable.volume }}</td><td>{{ model.gunTable.missed }}</td></tr></tfoot></table></div></section>
      <section class="module-card"><div class="panel-heading"><h2>销量双口径汇总</h2><span>{{ model.caliberNote }}</span></div><div class="caliber-cards"><div v-for="card in model.cards" :key="card.label" class="caliber-metric"><span>{{ card.label }}</span><strong>{{ card.value }}</strong></div></div></section>
      <section class="module-card"><div class="panel-heading"><h2>自动对账</h2><span>订单口径与油机班报口径自动比对</span></div><div id="shift-reconciliation-list" class="reconciliation-list"><ReconciliationList target-id="shift-reconciliation-list" /></div></section>
      <section class="module-card"><div class="panel-heading"><h2>分油品统计</h2><span>来自班报「油品销售统计表」区块</span></div><div class="shift-table-scroll"><table class="shift-oil-table"><thead><tr><th v-for="label in ['油品','油机价','合计升数','应收','实收']" :key="label">{{ label }}</th></tr></thead><tbody><tr v-for="(row, index) in model.oilTable.rows" :key="index"><td v-for="(value, column) in row" :key="column">{{ value }}</td></tr></tbody><tfoot v-if="model.oilTable.total"><tr><td v-for="(value, column) in model.oilTable.total" :key="column">{{ value }}</td></tr></tfoot></table></div></section>
    </template>
  `,
};
export const PetrolShiftReportPanel = { render(value) { panelState.model = value; return true; }, dispose() { panelState.model = { empty: true }; } };
