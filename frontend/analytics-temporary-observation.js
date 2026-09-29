
import { reactive } from "vue";
const panelState = reactive({ model: null });

export const AnalyticsTemporaryObservation = {
  data: () => panelState,
  methods: { render(model) { this.model = model || null; } },
  template: `
    <section v-if="model" class="analytics-temporary-card" aria-label="未确认业务日"><div class="analytics-temporary"><p class="analytics-temporary-message">{{ model.message }}</p><div class="analytics-temporary-metrics"><div v-for="item in model.items" :key="item.label" class="analytics-temporary-item"><span>{{ item.label }}</span><strong>{{ item.value }}</strong></div></div></div></section>
  `,
};
export const PetrolAnalyticsTemporaryObservation = { render: function(model) { panelState.model = model || null; } };
