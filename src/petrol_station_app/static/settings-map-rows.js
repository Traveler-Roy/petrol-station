var PetrolSettingsMapRowsBundle = (() => {
  // frontend/settings-map-rows.js
  var { createApp } = window.PetrolVue || {};
  var SettingsMapRows = {
    props: ["model"],
    template: `
    <div v-for="(row, index) in model.rows" :key="index" class="settings-map-row">
      <input :aria-label="model.kind === 'gun' ? '\u67AA\u53F7' : '\u7F50\u53F7'" type="number" min="1" :value="row[model.idField]" :data-settings-map="model.kind" :data-settings-index="index" :data-settings-field="model.idField" />
      <select aria-label="\u6CB9\u54C1" :value="row.oil" :data-settings-map="model.kind" :data-settings-index="index" data-settings-field="oil"><option v-for="oil in model.oils" :key="oil" :value="oil">{{ oil }}</option></select>
      <button type="button" class="ghost-button" :data-remove-settings-map="model.kind" :data-settings-index="index" aria-label="\u5220\u9664\u914D\u7F6E">\u5220\u9664</button>
    </div>
  `
  };
  var apps = { gun: null, tank: null };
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
        oils: kind === "gun" ? ["92#", "95#", "0#"] : ["\u67F4\u6CB9", "92#", "95#", "0#"]
      };
      apps[kind] = createApp(SettingsMapRows, { model });
      apps[kind].mount(target);
      return true;
    }
  };
})();
