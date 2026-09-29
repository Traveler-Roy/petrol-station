
import { reactive } from "vue";
const panelState = reactive({ model: null });

export const HistoryResults = {
  data: () => panelState,
  methods: { render(model) { this.model = model || null; } },
  template: `
    <div v-if="model && model.empty" class="empty-state"><strong>{{ model.empty.title }}</strong><span>{{ model.empty.note }}</span></div>
    <template v-else-if="model"><div class="panel-heading"><h2>业务日 {{ model.businessDate }}</h2><span>已保存的经营结果只读展示，不会改变今日工作状态。</span></div><section class="kpi-strip history-kpi-strip"><div v-for="item in model.items" :key="item.label"><span>{{ item.label }}</span><strong>{{ item.value }}</strong></div></section></template>
  `,
};
export const PetrolHistoryResults = { render: function(model) { panelState.model = model || null; } };
