var PetrolPriceDetailRowsBundle = (() => {
  // frontend/price-detail-rows.js
  var { createApp } = window.PetrolVue || {};
  var PriceDetailRows = {
    props: ["rows"],
    data() {
      return { fields: ["unit_price", "today_volume", "previous_volume", "traffic_count", "cumulative_tons"] };
    },
    template: `
    <p v-if="!rows.length" class="field-hint">\u5C1A\u65E0\u660E\u7EC6\u884C\u3002\u8BF7\u4F9D\u636E\u5BA2\u6237\u5FEB\u62A5\u6216\u7ECF\u6838\u5BF9\u7684\u5355\u4EF7\u660E\u7EC6\u65B0\u589E\u3002</p>
    <template v-else>
      <div class="price-detail-head"><span>\u6CB9\u54C1</span><span>\u5355\u4EF7</span><span>\u4ECA\u65E5\u9500\u91CF(L)</span><span>\u524D\u65E5\u9500\u91CF(L)</span><span>\u8F66\u6D41\u91CF</span><span>\u7D2F\u8BA1\u5428\u6570</span><span></span></div>
      <div v-for="(row, index) in rows" :key="index" class="price-detail-row">
        <select :value="row.oil" data-price-detail-field="oil" :data-price-detail-index="index"><option value="92#">92#</option><option value="95#">95#</option><option value="0#">0#</option></select>
        <input v-for="field in fields" :key="field" :value="row[field]" :data-price-detail-field="field" :data-price-detail-index="index" type="number" step="0.01" inputmode="decimal" />
        <button type="button" class="ghost-button" :data-remove-price-detail-index="index">\u5220\u9664</button>
      </div>
    </template>
  `
  };
  var app = null;
  window.PetrolPriceDetailRows = {
    render(rows) {
      const target = document.getElementById("price-detail-rows");
      if (!target || !createApp) return false;
      if (app) app.unmount();
      target.textContent = "";
      app = createApp(PriceDetailRows, { rows: rows || [] });
      app.mount(target);
      return true;
    }
  };
})();
