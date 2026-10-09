import { ref, onErrorCaptured } from "vue";
import { PreviewWorkbench } from "./report-preview.js";
export const PreviewBoundary = {
  props: ["todayMode"], components: { PreviewWorkbench },
  setup() { const failure = ref(""); onErrorCaptured(error => { failure.value = String(error?.message || error); return false; }); return { failure }; },
  template: `<div v-if="failure" class="preview-error" role="alert"><strong>预览界面加载失败</strong><span>{{ failure }}</span></div><PreviewWorkbench v-else :today-mode="todayMode" />`,
};
