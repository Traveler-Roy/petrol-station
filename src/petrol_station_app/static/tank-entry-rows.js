var PetrolTankEntryRowsBundle = (() => {
  // frontend/tank-entry-rows.js
  var { createApp } = window.PetrolVue || {};
  var TankEntryRows = {
    props: ["rows"],
    data() {
      return {
        fields: ["opening_total_height", "opening_water_height", "opening_liters", "incoming_liters", "transfer_liters", "closing_total_height", "closing_liters"],
        labels: ["\u63A5\u73ED\u6CB9\u6C34\u603B\u9AD8", "\u63A5\u73ED\u6C34\u9AD8", "\u63A5\u73ED\u51C0\u6CB9\u5347\u6570", "\u539F\u53D1\u8FDB\u6CB9\u5347\u6570", "\u5E93\u5B58\u8C03\u6574/\u79FB\u5E93", "\u4EA4\u73ED\u6CB9\u6C34\u603B\u9AD8", "\u4EA4\u73ED\u51C0\u6CB9\u5347\u6570"]
      };
    },
    methods: {
      optional(field) {
        return field === "opening_total_height" || field === "opening_water_height" || field === "closing_total_height";
      }
    },
    template: `
    <div class="selected-gun-table-head"><span>\u7F50\u53F7</span><span>\u54C1\u79CD</span><span v-for="label in labels" :key="label">{{ label }}</span></div>
    <div v-for="row in rows" :key="row.tank_no + '-' + row.oil" class="selected-gun-row tank-row"><strong>{{ row.tank_no }}\u53F7\u7F50<small>{{ row.oil }}</small></strong><input v-for="field in fields" :key="field" :data-tank-no="row.tank_no" :data-tank-oil="row.oil" :data-tank-field="field" :value="row[field] == null ? '' : row[field]" inputmode="decimal" :placeholder="optional(field) ? '\u73B0\u573A\u5B9E\u6D4B\uFF08\u53EF\u9009\uFF09' : '\u81EA\u52A8\u53D6\u5F97\uFF0C\u53EF\u4FEE\u8BA2'" :title="optional(field) ? '\u7EFC\u5408\u73ED\u62A5\u4E0D\u63D0\u4F9B\u6B64\u9AD8\u5EA6\uFF1B\u4EC5\u5B8C\u6574\u73B0\u573A\u4EA4\u63A5\u65F6\u9009\u586B' : '\u6765\u81EA\u7EFC\u5408\u73ED\u62A5\uFF1B\u4EC5\u5728\u6570\u636E\u6709\u8BEF\u65F6\u4FEE\u8BA2'" /></div>
  `
  };
  var app = null;
  window.PetrolTankEntryRows = {
    render(targetId, rows) {
      const target = document.getElementById(targetId || "tank-entry-rows");
      if (!target || !createApp) return false;
      if (app) app.unmount();
      target.textContent = "";
      app = createApp(TankEntryRows, { rows: rows || [] });
      app.mount(target);
      return true;
    }
  };
})();
