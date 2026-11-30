"""Atomic, retryable report saves. Receipt and business writes commit together."""
import hashlib
import json
import re
from .database import atomic_write_scope
from .business_date_policy import BusinessDatePolicy
from .financial_fact_repository import FinancialFactRepository
from .save_receipt_repository import SaveReceiptRepository
from .financial_fact_service import FinancialFactService
from .manual_supplement_service import ManualSupplementService
from .shift_workflow_service import ShiftWorkflowService
from .report_fact_scope import REPORT_FIELDS, report_sales_basis

ALLOWED = {
    'sales': {'price_detail'},
    'payment': {'payment_review', 'non_oil', 'return_oil'},
    'handover': {'report_signatures', 'return_oil', 'classified_sales'},
}

class ReportRevisionConfirmationRequired(RuntimeError):
    def __init__(self, batch_id, day):
        self.detail = {
            'code': 'report_revision_confirmation_required',
            'batch_id': batch_id,
            'message': f'{day} 的正式报表已生成。保存后需要重新生成报表，原文件会保留。',
        }
        super().__init__(self.detail['message'])


def save_report(station, day, request):
    from .file_utils import business_date_text
    day=business_date_text(day)
    scope=request['report_scope']; operations=request['operations']; key=request['request_id']
    if scope not in REPORT_FIELDS or not re.fullmatch(r'[a-zA-Z0-9-]{16,80}',key):
        raise ValueError('报表保存标识无效。')
    if not 1 <= len(operations) <= 20:
        raise ValueError('报表保存操作数量无效。')
    digest=hashlib.sha256(json.dumps(request,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    with atomic_write_scope() as conn:
        previous=SaveReceiptRepository(conn).find(station,day,key)
        if previous:
            if previous['digest']!=digest:raise ValueError('保存请求标识已被其他内容使用，请重新核对。')
            return json.loads(previous['response'])
        BusinessDatePolicy().validate([day])
        repository = FinancialFactRepository(conn)
        formal = repository.current_formal_batch(station, day)
        if formal and formal['id'] != request.get('confirmed_formal_batch_id'):
            raise ReportRevisionConfirmationRequired(formal['id'], day)
        financial_ops = [op for op in operations if isinstance(op, dict) and op.get('kind') == 'financial']
        financial_body = financial_ops[0].get('body') if len(financial_ops) == 1 else None
        prechecked = isinstance(financial_body, dict) and financial_body.get('expected_report_token') is not None
        if prechecked:
            # Validate before this transaction updates shared supplements or
            # shift inputs, which can legitimately change the report token.
            before = repository.facts(repository.day(station, day))
            previous_tokens = FinancialFactService.check_report_revision(repository, station, day, report_sales_basis(repository, station, day, before), scope,
                financial_body.get('expected_revision'), financial_body['expected_report_token'])
        results=[]
        for operation in operations:
            if not isinstance(operation,dict) or not isinstance(operation.get('body'),dict):
                raise ValueError('报表保存内容格式无效。')
            kind=operation.get('kind'); body=operation['body']
            if type(body.get('expected_revision')) is not int or body['expected_revision']<0:
                raise ValueError('报表保存必须提供有效修订号。')
            if kind=='financial' and not isinstance(body.get('data'),dict):
                raise ValueError('财务保存内容格式无效。')
            if kind=='shift' and not isinstance(body.get('payload'),dict):
                raise ValueError('油罐与油枪保存内容格式无效。')
            if kind=='supplement' and operation.get('category') in ALLOWED[scope]:
                result=ManualSupplementService(require_active_station=True).save(station,day,operation['category'],
                    body['data'],recorded_by=body.get('recorded_by',''),reason=body.get('reason',''),expected_revision=body['expected_revision'])
            elif kind=='shift' and scope=='handover':
                payload=dict(body['payload'])
                if 'tank_rows' in payload:payload['fixed_tank_report']=True
                result=ShiftWorkflowService().save_draft(day,payload,station,body['expected_revision'],reason=body.get('reason',''))
            elif kind=='financial':
                expected_revision = (repository.facts(repository.day(station, day))['revision']
                                     if prechecked else body['expected_revision'])
                result=FinancialFactService().save(station,day,body['data'],expected_revision,body.get('reason',''),
                    report_scope=scope, expected_report_token=None if prechecked else body.get('expected_report_token'),
                    reset_missing_fields=body.get('reset_missing_fields') is True)
            else:raise ValueError('保存内容不属于当前报表。')
            results.append(result)
        response={'saved':True,'request_id':key,'results':results}
        if prechecked:
            response['previous_report_tokens'] = previous_tokens
        SaveReceiptRepository(conn).add(station,day,key,digest,json.dumps(response,ensure_ascii=False))
    return response
