var PetrolTodayWorkflowProgressBundle = (() => {
  // frontend/today-workflow-progress.js
  var { createApp } = window.PetrolVue || {};
  var WorkflowProgress = {
    props: ["items"],
    template: `<li v-for="item in items" :key="item.step" :data-workflow-step="item.step" :class="{ complete: item.complete, skipped: item.skipped, current: item.current }"><span>{{ item.step }}</span><strong>{{ item.label }}</strong><small>{{ item.status }}</small></li>`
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
