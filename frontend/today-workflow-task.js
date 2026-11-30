import { actionBusy } from "./ui-actions.js";

import { reactive } from "vue";
import { todayState } from './today-state.js';
import { DailyReturnsEditor, guardDailyReturns } from './daily-returns-editor.js';
import { DailyPricesEditor, guardDailyPrices } from './daily-prices-editor.js';
export const panelState = reactive({ model: { title: "", description: "", actions: [] } });

export const WorkflowTask = {
  components: { DailyReturnsEditor, DailyPricesEditor },
  data: () => ({ dragging: false, showPrices: false }),
  emits: ['action', 'drop-orders'],
  computed: {
    today() { return todayState; },
    model() { return panelState.model; },
    uploadEntry() { return this.model.actions?.length === 1 && this.model.actions[0].id === 'workflow-order-upload' && !this.model.recap; },
  },
  watch: {
    'model.dailyReturns'(enabled) { if (!enabled) this.showPrices = false; },
    'model.businessDate'(next, prior) { if (next !== prior) this.showPrices = false; },
  },
  methods: {
    actionBusy,
    switchPreparation(showPrices) {
      if (showPrices === this.showPrices) return;
      if (!(this.showPrices ? guardDailyPrices() : guardDailyReturns())) return;
      this.showPrices = showPrices;
    },
    dragLeave(event) { if (!event.currentTarget.contains(event.relatedTarget)) this.dragging = false; },
    dropOrders(event) { this.dragging = false; this.$emit('drop-orders', event.dataTransfer?.files, this.$refs.orderButton); },
  },

  template: `
    <div v-if="uploadEntry" id="workflow-order-drop" class="home-upload-task" :class="{ 'is-dragging': dragging }" @dragover.prevent="dragging = true" @dragleave="dragLeave" @drop.prevent="dropOrders">
      <img class="home-upload-image" src="/assets/home/02-forms.png" alt="" />
      <div class="home-upload-content">
        <div class="workflow-task-copy"><h2>{{ model.title }}</h2><p>{{ model.description }}</p></div>
        <div class="home-upload-actions"><button id="workflow-order-upload" ref="orderButton" type="button" class="primary-button" @click="$emit('action', model.actions[0].id, $event.currentTarget)" :disabled="today.handoverClosing || actionBusy('workflow-order-upload') || actionBusy('workflow-order-drop')">选择订单明细</button><span>{{ dragging ? '松开文件，开始识别' : '或将文件拖拽到此处' }}</span></div>
      </div>
    </div>
    <template v-else>
    <div v-if="!model.dailyReturns" class="workflow-task-copy"><h2>{{ model.title }}</h2><p>{{ model.description }}</p></div>
    <p v-if="model.status" class="workflow-task-status" role="status">{{ model.status }}</p>
    <template v-if="model.dailyReturns">
      <div class="daily-price-nav" role="group" aria-label="价档与回罐">
        <button type="button" :aria-pressed="!showPrices" @click="switchPreparation(false)">回罐核对</button>
        <button type="button" :aria-pressed="showPrices" @click="switchPreparation(true)">固定优惠价</button>
      </div>
      <DailyPricesEditor v-if="showPrices" :business-date="model.businessDate" />
      <DailyReturnsEditor v-else :business-date="model.businessDate" />
    </template>
    <dl v-if="model.recap && model.recap.length"><template v-for="row in model.recap" :key="row.label"><dt>{{ row.label }}</dt><dd>{{ row.value }}</dd></template></dl>
    <div v-if="model.confirmationFields" class="workflow-confirmation-fields">
      <label>确认人<input v-model="today.confirmedByDraft" placeholder="姓名或工号（选填）"></label>
      <label>班报确认原因（选填）<input v-model="today.confirmedReasonDraft" maxlength="500" placeholder="确认依据或修订原因（选填）"></label>
    </div>
    <button v-for="action in model.actions" :key="action.id" :id="action.id" type="button" :class="action.className" @click="$emit('action', action.id, $event.currentTarget)" :disabled="today.handoverClosing || actionBusy(action.id)">{{ action.label }}</button>
    <div v-if="model.review" :class="['workflow-review', model.review.kind]"><strong>{{ model.review.title }}</strong><p>{{ model.review.text }}</p><button :id="model.review.button.id" type="button" :class="model.review.button.className" @click="$emit('action', model.review.button.id, $event.currentTarget)" :disabled="today.handoverClosing || actionBusy(model.review.button.id)">{{ model.review.button.label }}</button></div>
    <template v-for="action in model.afterActions || []" :key="action.id"><button type="button" :id="action.id" :class="action.className" @click="$emit('action', action.id, $event.currentTarget)" :disabled="today.handoverClosing || actionBusy(action.id)">{{ action.label }}</button></template>
    <button v-if="model.backAction" type="button" :id="model.backAction.id" :class="model.backAction.className" @click="$emit('action', model.backAction.id, $event.currentTarget)" :disabled="today.handoverClosing || actionBusy(model.backAction.id)">{{ model.backAction.label }}</button>
    </template>
  `,
};
export const PetrolTodayWorkflowTask = { render(value) { panelState.model = value; return true; }, dispose() { panelState.model = { title: "", description: "", actions: [] }; } };
