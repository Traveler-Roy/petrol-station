import { computed, onMounted, ref, watch } from "vue";
import { panelState } from "./today-workflow-progress.js";

// Display the existing workflow states; do not infer completion from selected steps.
export const WorkflowOverview = {
  setup() {
    const canvas = ref(null);
    const total = computed(() => panelState.items.length || 3);
    const processed = computed(() => panelState.items.filter(item => item.complete || item.skipped).length);
    const skipped = computed(() => panelState.items.filter(item => item.skipped).length);
    const percent = computed(() => Math.round(processed.value / total.value * 100));
    const current = computed(() => panelState.items.find(item => item.current)?.label || "数据准备完成");
    function draw() {
      const element = canvas.value;
      if (!element) return;
      const ratio = window.devicePixelRatio || 1;
      element.width = element.height = 120 * ratio;
      const ctx = element.getContext("2d");
      ctx.scale(ratio, ratio);
      ctx.lineWidth = 12;
      ctx.strokeStyle = "#eef0ee";
      ctx.beginPath(); ctx.arc(60, 60, 51, 0, Math.PI * 2); ctx.stroke();
      if (percent.value) {
        ctx.strokeStyle = "#0f5a43";
        ctx.lineCap = "round";
        ctx.beginPath(); ctx.arc(60, 60, 51, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * processed.value / total.value); ctx.stroke();
      }
    }
    onMounted(draw);
    watch(percent, draw);
    return { canvas, total, processed, skipped, percent, current };
  },
  template: `<aside class="home-progress-card" aria-label="今日进度">
    <h2>今日进度</h2>
    <div class="home-progress-content">
      <div class="home-progress-ring" role="progressbar" aria-label="今日流程已处理进度" :aria-valuenow="processed" :aria-valuemax="total" aria-valuemin="0">
        <canvas ref="canvas" aria-hidden="true"></canvas><strong>{{ percent }}%</strong>
      </div>
      <div class="home-progress-copy"><strong>{{ processed }} / {{ total }} 步</strong><p>{{ percent === 100 ? '数据准备完成' : processed ? '当前步骤：' + current : '开始处理今日业务日' }}</p><small v-if="skipped">含 {{ skipped }} 步已跳过</small></div>
    </div>
  </aside>`,
};
