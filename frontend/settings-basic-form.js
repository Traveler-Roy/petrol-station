const { createApp } = window.PetrolVue || {};

const SettingsBasicForm = {
  template: `
    <label>业务日开始时间<input id="business-day-boundary" type="time" step="60"></label>
    <label>油罐差异提醒阈值（升）<input id="tank-difference-threshold" type="number" min="0" step="0.01"></label>
    <label>92# 密度<input id="density-92" type="number" min="0.01" step="0.001"></label>
    <label>95# 密度<input id="density-95" type="number" min="0.01" step="0.001"></label>
    <label>0# 密度<input id="density-0" type="number" min="0.01" step="0.001"></label>
  `,
};

window.PetrolSettingsBasicForm = {
  render() {
    const target = document.getElementById("settings-basic-grid");
    if (!target || !createApp) return;
    target.textContent = "";
    createApp(SettingsBasicForm).mount(target);
  },
};

window.PetrolSettingsBasicForm.render();
