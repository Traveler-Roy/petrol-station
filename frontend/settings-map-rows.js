const { createApp } = window.PetrolVue || {};

const SettingsMapRows = {
  props: ["model"],
  template: `
    <div v-for="(row, index) in model.rows" :key="index" class="settings-map-row">
      <input :aria-label="model.kind === 'gun' ? '枪号' : '罐号'" type="number" min="1" :value="row[model.idField]" :data-settings-map="model.kind" :data-settings-index="index" :data-settings-field="model.idField" />
      <select aria-label="油品" :value="row.oil" :data-settings-map="model.kind" :data-settings-index="index" data-settings-field="oil"><option v-for="oil in model.oils" :key="oil" :value="oil">{{ oil }}</option></select>
      <button type="button" class="ghost-button" :data-remove-settings-map="model.kind" :data-settings-index="index" aria-label="删除配置">删除</button>
    </div>
  `,
};

const apps = { gun: null, tank: null };

window.PetrolSettingsMapRows = {
  render(kind, rows) {
    const target = document.getElementById(kind === "gun" ? "settings-gun-map" : "settings-tank-map");
    if (!target || !createApp) return false;
    if (apps[kind]) apps[kind].unmount();
    target.textContent = "";
    const model = {
      kind,
      rows: rows || [],
      idField: kind === "gun" ? "gun_no" : "tank_no",
      oils: kind === "gun" ? ["92#", "95#", "0#"] : ["柴油", "92#", "95#", "0#"],
    };
    apps[kind] = createApp(SettingsMapRows, { model });
    apps[kind].mount(target);
    return true;
  },
};
