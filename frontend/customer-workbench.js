import { uiActionMixin } from "./ui-actions.js";

import { reactive } from "vue";
const workbench = reactive({ tabs: [], list: { items: [], emptyTitle: "正在加载", emptyNote: "" } });

export const CustomerActionTabs = {
  mixins: [uiActionMixin],
  computed: { current() { return workbench.tabs; } },
  template: `<button v-for="item in current" :key="item.key" type="button" :class="['customer-action-tab', { active: item.active, unavailable: item.unavailable }]" :data-customer-action="item.key" role="tab" :aria-selected="item.active ? 'true' : 'false'" @click="runAction($event)"><strong>{{ item.label }}</strong><span>{{ item.count }}</span></button>`,
};

export const CustomerList = {
  mixins: [uiActionMixin],
  computed: { current() { return workbench.list; } },
  template: `
    <div v-if="!current.items.length" class="analytics-customer-empty empty-state"><strong>{{ current.emptyTitle }}</strong><span>{{ current.emptyNote }}</span><button v-if="current.retryAction" type="button" class="secondary-button" :data-analytics-retry="current.retryAction" @click="runAction($event)">重试</button></div>
    <template v-else><button v-for="item in current.items" :key="item.customerId" type="button" :class="['customer-nav-item', { selected: item.selected }]" :data-analytics-customer-id="item.customerId" role="option" :aria-selected="item.selected ? 'true' : 'false'" @click="runAction($event)">
      <span class="customer-nav-top"><b>{{ item.identity }}</b></span>
      <span class="customer-nav-meta"><span>{{ item.plate }}</span><span>{{ item.tags }}</span></span>
      <span class="customer-nav-fact"><span>{{ item.lastVisit }}</span><span>{{ item.total }}</span></span>
    </button></template>
  `,
};

export const PetrolCustomerWorkbench = {
  renderTabs(items) { workbench.tabs = items || []; return true; },
  renderList(model) { workbench.list = model || { items: [] }; return true; },
  dispose() { workbench.tabs = []; workbench.list = { items: [] }; },
};
