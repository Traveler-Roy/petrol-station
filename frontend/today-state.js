import { reactive } from "vue";
// State owned by the today page/controller, never a process-global store.
export const todayState = reactive({ message: "", messageType: "", confirmedByDraft: "", confirmedReasonDraft: "", workflowVisible: true, preparationComplete: false, showPreparationReady: false, workflowStep: 1, shiftDetailOpen: false, dashboardEntryVisible: false, completionStatus: "", dateLabel: "当前业务日", orderFilename: "", shiftFeedback: "", shiftFeedbackType: "" });

todayState.uploadId = null;

todayState.latestSummary = null;

todayState.latestBusinessDayPayload = null;

todayState.shiftConfirmedBy = {};

todayState.viewedWorkflowStep = null;
todayState.handoverClosing = false;
todayState.workflowNavigating = false;
