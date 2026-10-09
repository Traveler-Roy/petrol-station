
import { settingsState, settingsActions } from "./settings-state.js";

export const SettingsBasicForm = {
  setup: () => ({ state: settingsState, actions: settingsActions }),
  template: `
    <label>业务日开始时间<input id="business-day-boundary" v-model="state.form.boundary" @input="actions.markStationSettingsDirty()" type="time" step="60"></label>
    <label>油罐差异提醒阈值（升）<input id="tank-difference-threshold" v-model="state.form.threshold" @input="actions.markStationSettingsDirty()" type="number" min="0" step="0.01"></label>
    <label>92# 密度<input id="density-92" v-model="state.form.density92" @input="actions.markStationSettingsDirty()" type="number" min="0.01" step="0.001"></label>
    <label>95# 密度<input id="density-95" v-model="state.form.density95" @input="actions.markStationSettingsDirty()" type="number" min="0.01" step="0.001"></label>
    <label>0# 密度<input id="density-0" v-model="state.form.density0" @input="actions.markStationSettingsDirty()" type="number" min="0.01" step="0.001"></label>
  `,
};
