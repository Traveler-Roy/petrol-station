import { uiActionMixin } from "./ui-actions.js";

import { computed, reactive } from "vue";
const workbench = reactive({ tabs: [], list: { items: [], emptyTitle: "正在加载", emptyNote: "" } });

export const customerListHasItems = computed(() => workbench.list.items.length > 0);

export const CustomerActionTabs = {
  mixins: [uiActionMixin],
  computed: { current() { return workbench.tabs; } },
  methods: {
    move(event, index) {
      const buttons = Array.from(event.currentTarget.parentElement.querySelectorAll('[role="tab"]'));
      const last = buttons.length - 1;
      const next = { ArrowRight: (index + 1) % buttons.length, ArrowLeft: (index + last) % buttons.length, Home: 0, End: last }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      buttons[next].focus();
      buttons[next].click();
    },
  },
  template: `<button v-for="(item,index) in current" :key="item.key" type="button" :class="['customer-action-tab', { active: item.active, unavailable: item.unavailable }]" :data-customer-action="item.key" role="tab" :disabled="item.loading" :tabindex="item.active ? 0 : -1" @keydown="move($event, index)" :aria-selected="item.active ? 'true' : 'false'" @click="runAction($event)"><strong>{{ item.label }}</strong><span>{{ item.count }}</span></button>`,
};

export const CustomerList = {
  mixins: [uiActionMixin],
  computed: { current() { return workbench.list; } },
  template: `
    <div v-if="!current.items.length" class="followup-empty" role="status">
      <svg v-if="current.settled" class="followup-clipboard" viewBox="0 0 64 78" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2">
        <path d="M21 9H11a6 6 0 0 0-6 6v52a6 6 0 0 0 6 6h42a6 6 0 0 0 6-6V15a6 6 0 0 0-6-6H43"/>
        <path d="M27 8a5 5 0 1 1 10 0h4a2 2 0 0 1 2 2v4H21v-4a2 2 0 0 1 2-2z"/>
        <circle cx="18" cy="28" r="3.2"/><circle cx="18" cy="42" r="3.2"/><circle cx="18" cy="56" r="3.2"/>
        <path d="M28 28h22m-22 14h22m-22 14h22"/>
      </svg><strong>{{ current.emptyTitle }}</strong><span>{{ current.emptyNote }}</span><button v-if="current.retryAction" type="button" class="secondary-button" :data-analytics-retry="current.retryAction" @click="runAction($event)">重试</button></div>
    <template v-else><button v-for="item in current.items" :key="item.customerId" type="button" :class="['customer-nav-item', { selected: item.selected }]" :data-analytics-customer-id="item.customerId" role="option" :aria-selected="item.selected ? 'true' : 'false'" @click="runAction($event)">
      <span class="customer-nav-top"><b>{{ item.identity }}</b></span>
      <span class="customer-nav-meta"><span>{{ item.phone }}</span><span>{{ item.tags }}</span></span>
      <span class="customer-nav-fact"><span>{{ item.lastVisit }}</span><span>{{ item.total }}</span></span>
    </button></template>
  `,
};

export const PetrolCustomerWorkbench = {
  renderTabs(items) { workbench.tabs = items || []; return true; },
  renderList(model) { workbench.list = model || { items: [] }; return true; },
  dispose() { workbench.tabs = []; workbench.list = { items: [] }; },
};
