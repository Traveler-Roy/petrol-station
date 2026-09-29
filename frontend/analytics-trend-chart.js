import { uiActionMixin } from "./ui-actions.js";

import { reactive } from "vue";
export const panelState = reactive({ current: { empty: true } });

export const AnalyticsTrendChart = {
  data: () => panelState,
  mixins: [uiActionMixin],



  template: `
    <div v-if="current.empty" class="empty-state">
      <strong>{{ current.title || '暂无趋势' }}</strong>
      <span>{{ current.note || '导入订单明细后显示' }}</span>
    </div>
    <template v-else>
      <span class="analytics-chart-unit">单位：{{ current.unit }}</span>
      <span class="analytics-chart-average-label">日均 {{ current.average }} {{ current.unit }}</span>
      <div class="analytics-trend-plot">
        <div class="analytics-y-axis"><span v-for="tick in current.ticks" :key="tick">{{ tick }}</span></div>
        <div class="analytics-average-line" :style="{ bottom: current.averageBottom + '%' }"></div>
        <div class="analytics-bar-series">
          <div v-for="item in current.items" :key="item.businessDate" class="analytics-bar-item">
            <button class="analytics-bar" :class="{ selected: item.selected }" type="button" :data-analytics-trend-date="item.businessDate" :aria-pressed="item.selected ? 'true' : 'false'" :aria-label="item.title" :title="item.title" :style="{ height: item.height + '%' }" @click="runAction($event)">
              <span class="analytics-extreme-marker" :class="item.markerClass" :hidden="!item.marker">{{ item.marker }}</span>
              <span class="analytics-chart-tooltip">{{ item.value }} {{ current.unit }}</span>
            </button>
            <small>{{ item.shortDate }}</small>
          </div>
        </div>
      </div>
    </template>
  `,
};
export const PetrolAnalyticsTrendChart = { render(value) { panelState.current = value; return true; }, setState(title, note) { panelState.current = { empty: true, title, note, ariaLabel: title }; return true; }, dispose() { panelState.current = { empty: true }; } };
