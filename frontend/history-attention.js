
import { reactive } from "vue";
const panelState = reactive({ model: null });
export const HistoryAttention = {
  data: () => panelState,
  methods: { render(model) { this.model = model || null; } },
  template: `<div v-if="model && model.empty" class="empty-state"><strong>没有待处理事项</strong><span>订单、班报和补充数据的核对结果正常。</span></div><article v-else v-for="item in (model && model.items) || []" :key="item.title + item.detail" class="history-attention-row"><strong>{{ item.title }}</strong><span>{{ item.detail }}</span></article>`,
};
export const PetrolHistoryAttention = { render: function(model) { panelState.model = model || null; } };
