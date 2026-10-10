import { reactive } from "vue";
// State owned by the history page/controller, never a process-global store.
export const historyState = reactive({ detailOpen: false, section: "", boundaryNote: "正在读取业务日切分规则。" });

historyState.historicalBusinessDayPayload = null;

historyState.historyDetailRequestToken = 0;
historyState.deletionReasonDrafts = {};
