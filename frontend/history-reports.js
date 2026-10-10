import { uiActionMixin } from "./ui-actions.js";

import { reactive } from "vue";
const panelState = reactive({ model: null });
export const HistoryReports = {
  mixins: [uiActionMixin],
  data: () => panelState,
  methods: { render(model) { this.model = model || null; } },
  template: `<p v-if="model" role="status">{{ model.label }}</p><div v-if="model && model.empty" class="empty-state"><strong>{{ model.empty.title }}</strong><span>{{ model.empty.note }}</span></div><div v-else-if="model"><div v-for="item in model.files" :key="item.type" class="history-report-row"><strong>{{ item.label }}</strong><span>{{ item.filename }}</span><button type="button" class="text-button" :data-report-download="item.url" :data-report-filename="item.filename" @click="runAction($event)">下载</button></div></div>`,
};
export const PetrolHistoryReports = { render: function(model) { panelState.model = model || null; } };
