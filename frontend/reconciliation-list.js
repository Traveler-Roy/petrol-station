
import { reactive } from "vue";
const models = reactive({});

export const ReconciliationList = {
  props: ["targetId"],
  computed: { current() { return models[this.targetId] || { items: [] }; } },


  methods: {  },
  template: `
    <div v-if="!current.items.length" class="reconciliation-list empty-state">
      <strong>等待业务日数据</strong>
      <span>上传订单明细、综合班报和手工补录后展示差异来源。</span>
    </div>
    <div v-else class="reconciliation-list">
      <div v-for="item in current.items" :key="item.key" class="reconcile-row" :class="item.status">
        <strong>{{ item.label }}</strong>
        <span>{{ item.message }}</span>
      </div>
    </div>
  `,
};
export const PetrolReconciliationList = { render(targetId, model) { models[targetId] = { items: model || [] }; return true; }, clear(targetId) { delete models[targetId]; return true; }, dispose(targetId) { delete models[targetId]; return true; } };
