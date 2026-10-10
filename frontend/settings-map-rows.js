import { uiActionMixin } from "./ui-actions.js";

import { settingsState, settingsActions } from "./settings-state.js";

export const SettingsMapRows = {
  mixins: [uiActionMixin],
  props: ["kind"],
  setup: () => ({ state: settingsState, actions: settingsActions }),
  computed: { model() { return { kind: this.kind, rows: this.state.stationSettings?.[this.kind === "gun" ? "gun_map" : "tank_map"] || [], idField: this.kind === "gun" ? "gun_no" : "tank_no", oils: this.kind === "gun" ? ["92#", "95#", "0#"] : ["柴油", "92#", "95#", "0#"] }; } },
  template: `
    <div v-for="(row, index) in model.rows" :key="index" class="settings-map-row">
      <input :aria-label="model.kind === 'gun' ? '枪号' : '罐号'" type="number" min="1" v-model="row[model.idField]" @input="actions.markStationSettingsDirty()" :data-settings-map="model.kind" :data-settings-index="index" :data-settings-field="model.idField" />
      <select aria-label="油品" v-model="row.oil" @change="actions.markStationSettingsDirty()" :data-settings-map="model.kind" :data-settings-index="index" data-settings-field="oil"><option v-for="oil in model.oils" :key="oil" :value="oil">{{ oil }}</option></select>
      <button type="button" class="ghost-button" :data-remove-settings-map="model.kind" :data-settings-index="index" aria-label="删除配置" @click="runAction($event)">删除</button>
    </div>
  `,
};
