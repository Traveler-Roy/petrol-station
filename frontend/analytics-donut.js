
import { reactive } from "vue";
const models = reactive({});

export const AnalyticsDonut = {
  props: ["targetId"],
  computed: { current() { return models[this.targetId] || { empty: true }; } },


  methods: {  },
  template: `
    <div v-if="current.empty" class="empty-state"><strong>{{ current.title || '暂无数据' }}</strong><span>{{ current.emptyNote }}</span></div>
    <template v-else>
      <div class="analytics-donut-figure">
        <svg viewBox="0 0 200 200" role="img" :aria-label="current.ariaLabel">
          <circle v-for="slice in current.slices" :key="slice.key" cx="100" cy="100" r="78" fill="none" :stroke="slice.color" stroke-width="34" :stroke-dasharray="slice.dasharray" :stroke-dashoffset="slice.dashoffset" transform="rotate(-90 100 100)"></circle>
        </svg>
        <div class="analytics-donut-center"><strong>{{ current.total }}</strong><span>{{ current.unit }}</span></div>
      </div>
      <div class="analytics-donut-legend">
        <div v-for="item in current.items" :key="item.key" class="analytics-donut-legend-row"><i class="analytics-donut-dot" :style="{ backgroundColor: item.color }"></i><strong>{{ item.name }}</strong><span>{{ item.detail }}</span><b>{{ item.percent }}</b></div>
      </div>
      <p v-if="current.note" class="analytics-quality-note">{{ current.note }}</p>
    </template>
  `,
};
export const PetrolAnalyticsDonut = { render(targetId, model) { models[targetId] = model; return true; }, clear(targetId) { delete models[targetId]; return true; }, dispose(targetId) { delete models[targetId]; return true; }, setState(targetId, title, note) { models[targetId] = { empty: true, title, emptyNote: note }; return true; } };
