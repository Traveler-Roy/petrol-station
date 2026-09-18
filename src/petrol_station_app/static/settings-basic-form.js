var PetrolSettingsBasicFormBundle = (() => {
  // frontend/settings-basic-form.js
  var { createApp } = window.PetrolVue || {};
  var SettingsBasicForm = {
    template: `
    <label>\u4E1A\u52A1\u65E5\u5F00\u59CB\u65F6\u95F4<input id="business-day-boundary" type="time" step="60"></label>
    <label>\u6CB9\u7F50\u5DEE\u5F02\u63D0\u9192\u9608\u503C\uFF08\u5347\uFF09<input id="tank-difference-threshold" type="number" min="0" step="0.01"></label>
    <label>92# \u5BC6\u5EA6<input id="density-92" type="number" min="0.01" step="0.001"></label>
    <label>95# \u5BC6\u5EA6<input id="density-95" type="number" min="0.01" step="0.001"></label>
    <label>0# \u5BC6\u5EA6<input id="density-0" type="number" min="0.01" step="0.001"></label>
  `
  };
  window.PetrolSettingsBasicForm = {
    render() {
      const target = document.getElementById("settings-basic-grid");
      if (!target || !createApp) return;
      target.textContent = "";
      createApp(SettingsBasicForm).mount(target);
    }
  };
  window.PetrolSettingsBasicForm.render();
})();
