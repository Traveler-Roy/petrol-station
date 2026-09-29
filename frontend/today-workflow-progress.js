
import { reactive } from "vue";
export const panelState = reactive({ items: [] });

export const WorkflowProgress = {
  data: () => panelState,

  template: `<li v-for="item in items" :key="item.step" :data-workflow-step="item.step" :class="{ complete: item.complete, skipped: item.skipped, current: item.current, viewing: item.viewing }"><span>{{ item.step }}</span><strong>{{ item.label }}</strong><small>{{ item.status }}<span v-if="item.viewing" class="workflow-viewing-label"> · 正在查看</span></small></li>`,
};
export const PetrolTodayWorkflowProgress = { render(value) { panelState.items = value; return true; }, dispose() { panelState.items = []; } };
