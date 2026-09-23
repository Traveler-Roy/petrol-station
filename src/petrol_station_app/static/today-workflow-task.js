var PetrolTodayWorkflowTaskBundle = (() => {
  // frontend/today-workflow-task.js
  var { createApp } = window.PetrolVue || {};
  var WorkflowTask = {
    props: ["model"],
    template: `
    <div class="workflow-task-copy"><h2>{{ model.title }}</h2><p>{{ model.description }}</p></div>
    <p v-if="model.status" class="workflow-task-status" role="status">{{ model.status }}</p>
    <dl v-if="model.recap && model.recap.length"><template v-for="row in model.recap" :key="row.label"><dt>{{ row.label }}</dt><dd>{{ row.value }}</dd></template></dl>
    <button v-for="action in model.actions" :key="action.id" :id="action.id" type="button" :class="action.className">{{ action.label }}</button>
    <div v-if="model.review" :class="['workflow-review', model.review.kind]"><strong>{{ model.review.title }}</strong><p>{{ model.review.text }}</p><button :id="model.review.button.id" type="button" :class="model.review.button.className">{{ model.review.button.label }}</button></div>
    <template v-for="action in model.afterActions || []" :key="action.id"><button type="button" :id="action.id" :class="action.className">{{ action.label }}</button></template>
    <button v-if="model.backAction" type="button" :id="model.backAction.id" :class="model.backAction.className">{{ model.backAction.label }}</button>
  `
  };
  var app = null;
  window.PetrolTodayWorkflowTask = {
    render(model) {
      const target = document.getElementById("workflow-current-task");
      if (!target || !createApp) return false;
      if (app) {
        app.unmount();
        app = null;
      }
      target.textContent = "";
      app = createApp(WorkflowTask, { model });
      app.mount(target);
      return true;
    }
  };
})();
