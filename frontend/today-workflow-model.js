import { dateReadOnly } from './business-date-permissions.js';

export const todayWorkflowAction = (id, label, className = 'primary-button') => ({ id, label, className });
export function workflowSourceFilename(payload, kind) {
  const row = payload?.source_batches?.find(item => kind === 'shift_report' ? item.kind === kind : item.kind !== 'shift_report');
  return row?.filename || (kind === 'shift_report' ? '未找到班报来源文件记录' : '未找到订单来源文件记录');
}
export function buildTodayWorkflowTask(step, payload, state) {
  const action = todayWorkflowAction;
  if (step == null && state.complete) return {
    preparationReady: true, title: '数据准备完成', status: '3 步资料准备已完成',
    description: '进入报表预览，继续修改、补录和核对数据，确认后生成报表。',
    recap: [{ label: '业务日', value: payload.business_date }, { label: '班报', value: state.orderOnly ? '已选择暂不上传' : '已上传' }, { label: '回罐核对', value: '已保存确认' }],
    actions: [action('workflow-open-report-preview', '进入报表预览')],
  };
  if (dateReadOnly(payload?.mutation_permissions)) return {
    title: '查看已保存的资料', description: '该业务日只读，可在报表预览查看已保存内容、下载或按已有资料重新生成报表。',
    actions: [action('workflow-open-report-preview', '进入报表预览')],
  };
  if (step === 3) return {
    title: '回罐核对', description: '回罐油量默认 0，填写后保存确认。', dailyReturns: true, businessDate: payload?.business_date,
    actions: state.complete ? [action('workflow-open-report-preview', '进入报表预览'), action('workflow-return-to-completed', '返回数据准备完成', 'text-button')] : [],
  };
  if (step === 2) {
    if (payload?.shift_report || state.orderOnly) return {
      title: state.orderOnly ? '班报步骤已跳过' : '综合班报已上传',
      description: state.orderOnly ? '本日已选择暂不上传班报，继续核对回罐。后续资料在报表预览补录与核对。' : '已载入当天综合班报，下一步核对回罐油量。',
      recap: [{ label: '班报状态', value: state.orderOnly ? '暂不上传' : workflowSourceFilename(payload, 'shift_report') }],
      actions: [action('workflow-continue-next-step', '继续回罐核对'), action('workflow-shift-upload', state.orderOnly ? '补传班报' : '重新选择班报', 'secondary-button')],
    };
    return { title: '上传当天的综合班报', description: '选择与订单同一业务日的班报，上传后继续回罐核对。',
      actions: [action('workflow-shift-upload', '选择综合班报'), action('workflow-skip-shift-report', '暂不上传班报', 'secondary-button')] };
  }
  if (payload?.summary) return {
    title: '订单明细已上传', description: '当天订单已载入，下一步上传综合班报。', status: '第 1 步已完成',
    recap: [{ label: '来源文件', value: workflowSourceFilename(payload, 'order') }, { label: '业务日', value: payload.business_date }],
    actions: [action('workflow-continue-next-step', '继续上传班报'), action('workflow-order-upload', '重新上传订单', 'secondary-button')],
  };
  return { title: '上传今天的订单明细', description: '系统按表内支付时间识别业务日，不会按文件名或下载时间判断。', actions: [action('workflow-order-upload', '选择订单明细')] };
}
