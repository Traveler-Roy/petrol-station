import { advanceWorkflowView, navigateWorkflowStep, skipShiftReport } from './today.js';
import { openSmartImportPicker, previewSmartImportFiles, smartImportIsOpen } from './imports.js';
import { showView, smartImportOwner, toastError, withButtonLoading } from './shell.js';

export async function jumpToStep(step, button) {
  try { return await navigateWorkflowStep(step, button); }
  catch (error) { toastError('步骤切换失败：', error); return false; }
}

export async function dropOrders(files, button) {
  if (!files?.length || smartImportIsOpen() || !smartImportOwner()?.preparePicker(button, 'order')) return;
  try { await previewSmartImportFiles(files, 'order'); }
  catch (error) { toastError('文件识别失败：', error); }
}

const actions = {
  'workflow-order-upload': button => openSmartImportPicker(button, 'order'),
  'workflow-shift-upload': button => openSmartImportPicker(button, 'shift_report'),
  'workflow-skip-shift-report': button => withButtonLoading(button, skipShiftReport)
    .catch(error => toastError('登记暂不上传班报失败：', error)),
  'workflow-continue-next-step': advanceWorkflowView,
  'workflow-return-to-completed': advanceWorkflowView,
  'workflow-open-report-preview': () => showView('report-preview'),
};

export function runWorkflowAction(id, button) {
  return actions[id](button);
}
