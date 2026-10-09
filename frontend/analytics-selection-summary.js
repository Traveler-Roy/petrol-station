
import { reactive } from "vue";
const models = reactive({});

export const AnalyticsSelectionSummary = {
  props: ["targetId"],
  computed: { current() { return models[this.targetId] || { empty: true, emptyText: "" }; } },


  methods: {  },
  template: `
    <span v-if="current.empty">{{ current.emptyText }}</span>
    <template v-else><strong>{{ current.title }}</strong><span v-for="item in current.items" :key="item">{{ item }}</span></template>
  `,
};
export const PetrolAnalyticsSelectionSummary = { render(targetId, model) { models[targetId] = model; return true; }, clear(targetId) { delete models[targetId]; return true; }, dispose(targetId) { delete models[targetId]; return true; } };
