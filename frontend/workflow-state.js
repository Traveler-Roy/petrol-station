// Workbench preparation is separate from report review, confirmation and generation.
export const PREPARATION_STEPS = ['上传订单', '上传班报', '回罐核对'];

function derive(payload) {
  const orderOnly = Boolean(!payload?.shift_report && payload?.shift_report_mode === 'skipped');
  if (!payload?.summary) return { mode: 'workflow', currentStep: 1, complete: false, orderOnly: false, attentionCount: 0 };
  if (!payload.shift_report && !orderOnly) return { mode: 'workflow', currentStep: 2, complete: false, orderOnly, attentionCount: 0 };
  const complete = payload.daily_return_review?.confirmed === true;
  return { mode: complete ? 'ready' : 'workflow', currentStep: 3, complete, orderOnly, attentionCount: 0 };
}

function progressItems(state, viewedStep) {
  return PREPARATION_STEPS.map((label, index) => {
    const step = index + 1;
    const skipped = step === 2 && state.orderOnly;
    const complete = !skipped && (step < state.currentStep || state.complete);
    const current = step === state.currentStep && !state.complete;
    return { step, label, skipped, complete, current,
      viewing: step === viewedStep || (viewedStep == null && current),
      available: step <= state.currentStep || state.complete,
      status: skipped ? '已跳过' : complete ? '已完成' : current ? '当前步骤' : '等待' };
  });
}

export const PetrolWorkflow = {
  derive, progressItems,
  shouldShowLiveDashboard: payload => Boolean(payload?.summary),
  reconciliationIssues: payload => (payload?.reconciliation || []).filter(row => row?.key === 'shift_net_volume' && row.status === 'difference'),
};
