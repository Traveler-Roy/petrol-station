// Classify from commit evidence, never from error wording or HTTP status alone.
export function saveOutcome({committed=false,pending=false,requestId='',status=0,reasonCode=''}={}) {
  if(committed)return {code:'COMMITTED_REFRESH_FAILED',stage:'reload',requestId,status,
    guidance:'服务器已确认保存成功，页面更新未完成。无需重复保存；可重试刷新。'};
  if(pending)return {code:'SAVE_OUTCOME_UNKNOWN',stage:'pending',requestId,status,
    guidance:'尚未收到确定的保存结果。请勿关闭页面，先核对上次保存；不要重复录入。'};
  if(reasonCode==='revision_conflict')return {code:'REVISION_CONFLICT',stage:'save',requestId,status,
    guidance:'资料已被其他操作更新，本次修改未写入，页面草稿保留。请先核对最新数据。'};
  if(reasonCode==='business_date_read_only')return {code:'BUSINESS_DATE_READ_ONLY',stage:'save',requestId,status,
    guidance:'当前业务日不允许修改，本次修改未写入，页面草稿保留。请核对历史保护设置和业务日期。'};
  return {code:'NOT_COMMITTED',stage:'save',requestId,status,
    guidance:'本次修改未写入，页面草稿仍保留。请处理原因后再次保存。'};
}
