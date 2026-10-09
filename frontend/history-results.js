
import { reactive } from "vue";
const panelState = reactive({ model: null });

export const HistoryResults = {
  data: () => panelState,
  methods: { render(model) { this.model = model || null; } },
  template: `
    <div v-if="model && model.empty" class="empty-state"><strong>{{ model.empty.title }}</strong><span>{{ model.empty.note }}</span></div>
    <template v-else-if="model"><div class="panel-heading"><h2>业务日 {{ model.businessDate }}</h2><span>已保存的确认财务结果；缺失资料保持待确认。</span></div><section class="kpi-strip history-kpi-strip"><div v-for="item in model.items" :key="item.label"><span>{{ item.label }}</span><strong>{{ item.value }}</strong></div></section><details v-if="model.reference?.length"><summary>订单独立核对参考</summary><dl><template v-for="item in model.reference" :key="item.label"><dt>{{ item.label }}</dt><dd>{{ item.value }}</dd></template></dl></details></template>
  `,
};
export const PetrolHistoryResults = { render: function(model) { panelState.model = model || null; } };
