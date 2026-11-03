
import { reactive } from "vue";
import { todayState } from './today-state.js';
import { uiActionMixin } from './ui-actions.js';
export const panelState = reactive({ items: [] });

export const WorkflowProgress = {
  data: () => panelState,
  mixins: [uiActionMixin],
  computed: { today() { return todayState; } },

  template: `<li v-for="item in items" :key="item.step" :data-workflow-step="item.step" :class="{ complete: item.complete, skipped: item.skipped, current: item.current, viewing: item.viewing }"><button type="button" class="workflow-step-button" :id="'workflow-step-'+item.step" :data-workflow-jump="item.step" :aria-current="item.viewing ? 'step' : null" :aria-label="'第'+item.step+'步 '+item.label+'，'+item.status" :disabled="!item.available || today.handoverClosing || today.workflowNavigating" :title="item.available ? '点击进入'+item.label : '请先上传当天订单'" @click="runAction($event)"><span>{{ item.step }}</span><strong>{{ item.label }}</strong><small>{{ item.status }}<span v-if="item.viewing" class="workflow-viewing-label"> · 正在查看</span></small></button></li>`,
};
export const PetrolTodayWorkflowProgress = { render(value) { panelState.items = value; return true; }, dispose() { panelState.items = []; } };
