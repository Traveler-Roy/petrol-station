import { uiActionMixin } from "./ui-actions.js";

import { reactive } from "vue";
import { todayState } from './today-state.js';
import { DailyPricesEditor } from './daily-prices-editor.js';
import { DailyReturnsEditor } from './daily-returns-editor.js';
export const panelState = reactive({ model: { title: "", description: "", actions: [] } });

export const WorkflowTask = {
  components: { DailyPricesEditor, DailyReturnsEditor },
  data: () => panelState,
  mixins: [uiActionMixin],
  computed: { today() { return todayState; } },

  template: `
    <div class="workflow-task-copy"><h2>{{ model.title }}</h2><p>{{ model.description }}</p></div>
    <p v-if="model.status" class="workflow-task-status" role="status">{{ model.status }}</p>
    <DailyPricesEditor v-if="model.dailyPrices" :business-date="model.businessDate" />
    <DailyReturnsEditor v-if="model.dailyReturns" :business-date="model.businessDate" />
    <dl v-if="model.recap && model.recap.length"><template v-for="row in model.recap" :key="row.label"><dt>{{ row.label }}</dt><dd>{{ row.value }}</dd></template></dl>
    <div v-if="model.confirmationFields" class="workflow-confirmation-fields">
      <label>确认人<input v-model="today.confirmedByDraft" placeholder="姓名或工号（选填）"></label>
      <label>班报确认原因（选填）<input v-model="today.confirmedReasonDraft" maxlength="500" placeholder="确认依据或修订原因（选填）"></label>
    </div>
    <button v-for="action in model.actions" :key="action.id" :id="action.id" type="button" :class="action.className" @click="runAction($event)" :disabled="today.handoverClosing || actionBusy(action.id)">{{ action.label }}</button>
    <div v-if="model.review" :class="['workflow-review', model.review.kind]"><strong>{{ model.review.title }}</strong><p>{{ model.review.text }}</p><button :id="model.review.button.id" type="button" :class="model.review.button.className" @click="runAction($event)" :disabled="today.handoverClosing || actionBusy(model.review.button.id)">{{ model.review.button.label }}</button></div>
    <template v-for="action in model.afterActions || []" :key="action.id"><button type="button" :id="action.id" :class="action.className" @click="runAction($event)" :disabled="today.handoverClosing || actionBusy(action.id)">{{ action.label }}</button></template>
    <button v-if="model.backAction" type="button" :id="model.backAction.id" :class="model.backAction.className" @click="runAction($event)" :disabled="today.handoverClosing || actionBusy(model.backAction.id)">{{ model.backAction.label }}</button>
  `,
};
export const PetrolTodayWorkflowTask = { render(value) { panelState.model = value; return true; }, dispose() { panelState.model = { title: "", description: "", actions: [] }; } };
