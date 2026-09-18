import { createApp, reactive } from "vue";

// 渐进迁移的本地 Vue 运行时：仅提供页面挂载所需的最小 API。
// 报表预览仍使用其既有 bundle，待后续独立切片再评估是否合并。
window.PetrolVue = { createApp, reactive };
