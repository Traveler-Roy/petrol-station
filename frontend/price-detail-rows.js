const { createApp } = window.PetrolVue || {};

const PriceDetailRows = {
  props: ["rows"],
  data() { return { fields: ["unit_price", "today_volume", "previous_volume", "traffic_count", "cumulative_tons"] }; },
  template: `
    <p v-if="!rows.length" class="field-hint">尚无明细行。请依据客户快报或经核对的单价明细新增。</p>
    <template v-else>
      <div class="price-detail-head"><span>油品</span><span>单价</span><span>今日销量(L)</span><span>前日销量(L)</span><span>车流量</span><span>累计吨数</span><span></span></div>
      <div v-for="(row, index) in rows" :key="index" class="price-detail-row">
        <select :value="row.oil" data-price-detail-field="oil" :data-price-detail-index="index"><option value="92#">92#</option><option value="95#">95#</option><option value="0#">0#</option></select>
        <input v-for="field in fields" :key="field" :value="row[field]" :data-price-detail-field="field" :data-price-detail-index="index" type="number" step="0.01" inputmode="decimal" />
        <button type="button" class="ghost-button" :data-remove-price-detail-index="index">删除</button>
      </div>
    </template>
  `,
};

let app = null;

window.PetrolPriceDetailRows = {
  render(rows) {
    const target = document.getElementById("price-detail-rows");
    if (!target || !createApp) return false;
    if (app) app.unmount();
    target.textContent = "";
    app = createApp(PriceDetailRows, { rows: rows || [] });
    app.mount(target);
    return true;
  },
};
