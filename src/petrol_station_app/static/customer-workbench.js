var PetrolCustomerWorkbenchBundle = (() => {
  // frontend/customer-workbench.js
  var { createApp } = window.PetrolVue || {};
  var CustomerActionTabs = {
    props: ["items"],
    data() {
      return { current: this.items || [] };
    },
    methods: { setItems(items) {
      this.current = items || [];
    } },
    template: `<button v-for="item in current" :key="item.key" type="button" :class="['customer-action-tab', { active: item.active, unavailable: item.unavailable }]" :data-customer-action="item.key" role="tab" :aria-selected="item.active ? 'true' : 'false'"><strong>{{ item.label }}</strong><span>{{ item.count }}</span></button>`
  };
  var CustomerList = {
    props: ["model"],
    data() {
      return { current: this.model || { items: [] } };
    },
    methods: { setModel(model) {
      this.current = model || { items: [] };
    } },
    template: `
    <div v-if="!current.items.length" class="analytics-customer-empty empty-state"><strong>{{ current.emptyTitle }}</strong><span>{{ current.emptyNote }}</span><button v-if="current.retryAction" type="button" class="secondary-button" :data-analytics-retry="current.retryAction">\u91CD\u8BD5</button></div>
    <template v-else><button v-for="item in current.items" :key="item.customerId" type="button" :class="['customer-nav-item', { selected: item.selected }]" :data-analytics-customer-id="item.customerId" role="option" :aria-selected="item.selected ? 'true' : 'false'">
      <span class="customer-nav-top"><b>{{ item.identity }}</b></span>
      <span class="customer-nav-meta"><span>{{ item.plate }}</span><span>{{ item.tags }}</span></span>
      <span class="customer-nav-fact"><span>{{ item.lastVisit }}</span><span>{{ item.total }}</span></span>
    </button></template>
  `
  };
  var tabsRecord = null;
  var listRecord = null;
  function dispose(record) {
    if (!record) return null;
    if (record.target.__vue_app__ === record.app) record.app.unmount();
    return null;
  }
  function ensureRecord(target, record, component, props) {
    if (record && (record.target !== target || target.__vue_app__ !== record.app)) record = dispose(record);
    if (!record) {
      target.textContent = "";
      const app = createApp(component, props);
      record = { target, app, instance: app.mount(target) };
    }
    return record;
  }
  function restoreFocus(target, selector, wasFocused) {
    if (!wasFocused) return;
    Promise.resolve().then(() => {
      const next = selector();
      if (next && document.activeElement !== next && (document.activeElement === document.body || target.contains(document.activeElement))) next.focus();
    });
  }
  window.PetrolCustomerWorkbench = {
    renderTabs(items) {
      const target = document.getElementById("customer-action-tabs");
      if (!target || !createApp) return false;
      const focusedAction = target.contains(document.activeElement) ? document.activeElement.dataset.customerAction : "";
      tabsRecord = ensureRecord(target, tabsRecord, CustomerActionTabs, { items: items || [] });
      tabsRecord.instance.setItems(items || []);
      restoreFocus(target, () => target.querySelector(`[data-customer-action="${focusedAction}"]`) || target.querySelector(".customer-action-tab.active"), focusedAction);
      return true;
    },
    renderList(model) {
      const target = document.getElementById("analytics-customer-list");
      if (!target || !createApp) return false;
      const focusedCustomer = target.contains(document.activeElement) ? document.activeElement.dataset.analyticsCustomerId : "";
      listRecord = ensureRecord(target, listRecord, CustomerList, { model: model || { items: [] } });
      listRecord.instance.setModel(model || { items: [] });
      restoreFocus(target, () => Array.from(target.querySelectorAll("[data-analytics-customer-id]")).find((node) => node.dataset.analyticsCustomerId === focusedCustomer) || target.querySelector(".customer-nav-item.selected"), focusedCustomer);
      return true;
    },
    dispose() {
      tabsRecord = dispose(tabsRecord);
      listRecord = dispose(listRecord);
    }
  };
})();
