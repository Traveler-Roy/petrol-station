import { uiActionMixin } from "./ui-actions.js";

import { reactive } from "vue";
const panelState = reactive({ model: { date: "", completion: "报表已生成", confirmation: "班报核对已确认", orderOnly: false } });
export const CompletedSummary = {
  mixins: [uiActionMixin],
  data: () => panelState,
  methods: { render(model) { this.model = model || this.model; } },
  template: `<header class="completed-header"><div><p>{{ model.date }}</p><h1>今日工作已完成</h1></div><div class="completed-status-stack"><span class="completion-mark">{{ model.completion }}</span><span class="completed-confirmation-status" role="status">{{ model.confirmation }}</span><button id="completed-upload-shift-report" class="text-button" type="button" :hidden="!model.orderOnly" @click="runAction($event)" :disabled="actionBusy('completed-upload-shift-report')">补传班报</button></div></header>`,
};
export const PetrolCompletedSummary = { render: function(model) { panelState.model = model || panelState.model; } };
