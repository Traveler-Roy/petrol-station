const { createApp } = window.PetrolVue || {};

const WorkflowProgress = {
  props: ["items"],
  template: `<li v-for="item in items" :key="item.step" :data-workflow-step="item.step" :class="{ complete: item.complete, skipped: item.skipped, current: item.current, viewing: item.viewing }"><span>{{ item.step }}</span><strong>{{ item.label }}</strong><small>{{ item.status }}<span v-if="item.viewing" class="workflow-viewing-label"> · 正在查看</span></small></li>`,
};

let app = null;

window.PetrolTodayWorkflowProgress = {
  render(items) {
    const target = document.getElementById("workflow-steps");
    if (!target || !createApp) return false;
    if (app) {
      app.unmount();
      app = null;
    }
    target.textContent = "";
    app = createApp(WorkflowProgress, { items: items || [] });
    app.mount(target);
    return true;
  },
};
