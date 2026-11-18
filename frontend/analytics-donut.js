import { reactive } from "vue";

const models = reactive({});
export const AnalyticsDonut = {
  props: ["targetId"],
  computed: {
    current() { return models[this.targetId] || {}; },
    oil() { return this.targetId === "analytics-oil-breakdown"; },
  },
  template: `
    <div v-if="current.items?.length" class="day-table-wrap">
      <table class="day-breakdown-table" :class="{ 'day-payment-table': !oil }" :aria-label="oil ? '油品销量构成' : '支付方式构成'">
        <thead :class="{ 'day-sr-head': !oil }"><tr>
          <th scope="col">{{ oil ? '油品' : '渠道' }}</th><th scope="col">{{ oil ? '销量（升）' : '金额（元）' }}</th>
          <th v-if="oil" scope="col">订单（笔）</th><th scope="col">{{ oil ? '销量占比' : '金额占比' }}</th>
        </tr></thead>
        <tbody><tr v-for="item in current.items" :key="item.key" :title="item.detail">
          <th scope="row"><i class="day-dot" :style="{ backgroundColor: item.color }"></i>{{ item.name }}</th>
          <td>{{ item.amount }}</td><td v-if="oil">{{ item.orders }}</td>
          <td><div class="day-share"><span aria-hidden="true"><i v-if="item.percent !== '—'" :style="{width:item.percent, backgroundColor:item.color}"></i></span><b>{{ item.percent }}</b></div></td>
        </tr></tbody>
      </table>
    </div>
    <p v-if="!current.items?.length || current.empty" class="day-feedback">{{ current.title }} {{ current.emptyNote || (!current.title ? '正在读取…' : '') }}</p>
    <p v-if="current.note" class="day-partial">{{ current.note }}</p>`,
};
export const PetrolAnalyticsDonut = {
  render(targetId, model) { models[targetId] = model; return true; },
  clear(targetId) { delete models[targetId]; return true; },
  dispose(targetId) { delete models[targetId]; return true; },
  setState(targetId, title, note) { models[targetId] = { empty: true, title, emptyNote: note }; return true; },
};
