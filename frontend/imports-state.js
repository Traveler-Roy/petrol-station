import { reactive } from "vue";
export const importsState = reactive({ open: false, committing: false, status: "", validation: "", mismatchReason: "", confirmLabel: "确认导入", confirmDisabled: true, replacement: false, replacementBlocked: false, replacementReason: "", replacementImpact: false });
export const importsActions = {};
