var PetrolTodayWorkflowProgressBundle = (() => {
  // frontend/today-workflow-progress.js
  var { createApp } = window.PetrolVue || {};
  var WorkflowProgress = {
    props: ["items"],
    template: `<li v-for="item in items" :key="item.step" :data-workflow-step="item.step" :class="{ complete: item.complete, skipped: item.skipped, current: item.current, viewing: item.viewing }"><span>{{ item.step }}</span><strong>{{ item.label }}</strong><small>{{ item.status }}<span v-if="item.viewing" class="workflow-viewing-label"> \xB7 \u6B63\u5728\u67E5\u770B</span></small></li>`
  };
  var app = null;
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
    }
  };
})();
