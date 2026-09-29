import { uiActionMixin } from "./ui-actions.js";

import { reactive } from "vue";
export const panelState = reactive({ current: { empty: true } });

export const AnalyticsMonthlyChart = {
  data: () => panelState,
  mixins: [uiActionMixin],



  template: `
    <div v-if="current.empty" class="empty-state"><strong>{{ current.title || '暂无月度趋势' }}</strong><span>{{ current.note || '有订单月份会显示在这里' }}</span></div>
    <template v-else>
      <span class="analytics-chart-unit">单位：{{ current.unit }}</span>
      <div class="analytics-monthly-plot"><svg viewBox="0 0 1100 270" preserveAspectRatio="none" role="img" :aria-label="current.ariaLabel"><path :d="current.path" class="analytics-monthly-line"></path><template v-for="point in current.points" :key="point.month"><circle v-if="point.hasData" :cx="point.x" :cy="point.y" :r="point.selected ? 7 : 5" :class="point.selected ? 'analytics-monthly-dot selected' : 'analytics-monthly-dot'"></circle></template></svg></div>
      <div class="analytics-monthly-labels"><button v-for="item in current.labels" :key="item.month" type="button" :class="{ missing: !item.hasData }" :data-analytics-month="item.month" :disabled="!item.hasData" :aria-pressed="item.selected ? 'true' : 'false'" :title="item.title" @click="runAction($event)">{{ item.label }}</button></div>
    </template>
  `,
};
export const PetrolAnalyticsMonthlyChart = { render(value) { panelState.current = value; return true; }, setState(title, note) { panelState.current = { empty: true, title, note, ariaLabel: title }; return true; }, dispose() { panelState.current = { empty: true }; } };
