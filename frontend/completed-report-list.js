
import { reactive } from "vue";
const panelState = reactive({ items: [] });
export const CompletedReportList = {
  data: () => panelState,
  methods: { render(items) { this.items = Array.isArray(items) ? items : []; } },
  template: `<div class="completed-report-list"><div v-for="item in items" :key="item.type" class="completed-report-row"><strong>{{ item.label }}</strong><span :title="item.filename">{{ item.filename }}</span></div></div>`,
};
export const PetrolCompletedReportList = { render: function(items) { panelState.items = Array.isArray(items) ? items : []; } };
