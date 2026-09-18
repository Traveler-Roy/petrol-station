const { createApp } = window.PetrolVue || {};

const TankEntryRows = {
  props: ["rows"],
  data() {
    return {
      fields: ["opening_total_height", "opening_water_height", "opening_liters", "incoming_liters", "transfer_liters", "closing_total_height", "closing_liters"],
      labels: ["接班油水总高", "接班水高", "接班净油升数", "原发进油升数", "库存调整/移库", "交班油水总高", "交班净油升数"],
    };
  },
  methods: {
    optional(field) { return field === "opening_total_height" || field === "opening_water_height" || field === "closing_total_height"; },
  },
  template: `
    <div class="selected-gun-table-head"><span>罐号</span><span>品种</span><span v-for="label in labels" :key="label">{{ label }}</span></div>
    <div v-for="row in rows" :key="row.tank_no + '-' + row.oil" class="selected-gun-row tank-row"><strong>{{ row.tank_no }}号罐<small>{{ row.oil }}</small></strong><input v-for="field in fields" :key="field" :data-tank-no="row.tank_no" :data-tank-oil="row.oil" :data-tank-field="field" :value="row[field] == null ? '' : row[field]" inputmode="decimal" :placeholder="optional(field) ? '现场实测（可选）' : '自动取得，可修订'" :title="optional(field) ? '综合班报不提供此高度；仅完整现场交接时选填' : '来自综合班报；仅在数据有误时修订'" /></div>
  `,
};

let app = null;
window.PetrolTankEntryRows = {
  render(targetId, rows) {
    const target = document.getElementById(targetId || "tank-entry-rows");
    if (!target || !createApp) return false;
    if (app) app.unmount();
    target.textContent = "";
    app = createApp(TankEntryRows, { rows: rows || [] });
    app.mount(target);
    return true;
  },
};
