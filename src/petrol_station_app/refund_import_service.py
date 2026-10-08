"""Import explicit refund evidence without overwriting a paid consumption."""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json

from .database import borrow_transaction, connect, now_text, begin_immediate
from .financial_fact_service import FinancialFactService
from .refund_import_repository import RefundImportRepository
from .settlement_calculator import FinancialValidationError, decimal_text
from .station_settings_service import StationSettingsService
from .order_status import REFUND_STATUSES, has_original_payment
from .revision_service import RevisionConflictError
from .station_write_service import begin_station_write


class RefundImportService:
    def __init__(self, connection=None, now=None):
        self.connection = connection
        self.now = now or now_text

    @staticmethod
    def _field(payload, *keys):
        return next((payload[key] for key in keys if payload.get(key) not in (None,'')), None)

    def consume(self, station, business_date, order_type, order_no, payload, *, previous=None,
                original_record_id=None, source='', source_signature=''):
        if str(payload.get('订单状态') or '').strip() not in REFUND_STATUSES:
            return False
        connection = self.connection
        if connection is None:
            with connect() as ready:
                begin_immediate(ready)
                return RefundImportService(ready,self.now).consume(station,business_date,order_type,order_no,payload,
                    previous=previous,original_record_id=original_record_id,source=source,source_signature=source_signature)
        repo = RefundImportRepository(connection)
        original = repo.original(station,order_type,order_no)
        if original_record_id is None and original:
            original_record_id = original['id']
        if previous is None and original:
            previous = json.loads(original['payload_json'])
        timestamp = self._field(payload,'退款完成时间','退款时间','实际退款时间')
        amount = self._field(payload,'实际退款金额','退款金额')
        identity = self._field(payload,'退款流水号','退款交易号','退款订单号')
        channel = self._field(payload,'退款渠道','退款方式')
        missing = []
        if timestamp:
            try:
                moment = datetime.strptime(str(timestamp),'%Y-%m-%d %H:%M:%S')
            except ValueError:
                missing.append('退款日期无效')
                timestamp = None
        else:
            missing.append('退款日期缺失')
        try:
            amount = decimal_text(str(amount) if amount is not None else None,'退款金额',optional=True)
        except FinancialValidationError:
            missing.append('退款金额无效')
            amount = None
        if amount is None:
            missing.append('退款金额缺失')
        if not identity:
            missing.append('退款事件身份待确认')
        factory = lambda: borrow_transaction(connection)
        financial = FinancialFactService(factory,self.now)
        channel_id = financial.map_channel(station,str(channel)) if channel else None
        if not channel_id or channel_id == 'other':
            missing.append('退款渠道待确认')
        if (not original_record_id or not previous or not has_original_payment(previous)
                or str(previous.get('订单状态') or '').strip() not in REFUND_STATUSES | {'已支付'}
                or (amount is not None and Decimal(amount) > 0 and has_original_payment(previous)
                    and Decimal(str(previous['实付金额'])) == 0)):
            missing.append('原消费凭证待确认')
        fingerprint = sha256(json.dumps([station,order_type,order_no,timestamp,amount,identity,channel],
            ensure_ascii=False,separators=(',',':')).encode('utf-8')).hexdigest()
        if missing:
            repo.remember(fingerprint,station,order_type,order_no,source,payload,sorted(set(missing)),self.now())
        else:
            configuration = StationSettingsService(factory).configuration_snapshot_for_station(station,str(timestamp))['settings']
            hours,minutes = map(int,configuration['business_day_boundary'].split(':'))
            refund_day = (moment-timedelta(hours=hours,minutes=minutes)).date().isoformat()
            event = financial.save_refund(station,refund_day,{
                'source':'订单退款流水','source_event_id':str(identity),
                'original_order_record_id':original_record_id,'original_fact_source':str(original['import_batch_id']) if original else source,
                'refunded_at':str(timestamp),'amount':amount,'channel_id':channel_id,
            },0,'根据订单来源中的明确退款字段导入独立事件')
            repo.resolve(station,fingerprint,event['event_key'])
        # A later refund snapshot has no authority to replace the consumption.
        return bool(previous and has_original_payment(previous) and
                    str(previous.get('订单状态') or '').strip() in (REFUND_STATUSES | {'已支付'}))

    def pending(self, station):
        with connect() as connection:
            return {'station_name':station,'items':RefundImportRepository(connection).pending(station)}

    def resolve(self, station, evidence_key, data, expected_revision, reason):
        with connect() as connection:
            begin_station_write(connection, station)
            repo = RefundImportRepository(connection)
            evidence = repo.evidence(station, evidence_key)
            if not evidence:
                raise FinancialValidationError('未找到当前站点的待确认退款来源。')
            if expected_revision != evidence['revision']:
                raise RevisionConflictError('退款来源已经修改，请刷新后核对。',
                    current_revision=evidence['revision'], current_value=evidence)
            if evidence['resolved_event_key']:
                raise FinancialValidationError('该退款来源已关联事件，请在实际退款日修订原事件。')
            original = repo.original(station, evidence['order_type'], evidence['order_no'])
            if not original or not has_original_payment(json.loads(original['payload_json'])):
                raise FinancialValidationError('原消费凭证缺失或有多个候选，不能自动关联。')
            financial = FinancialFactService(lambda: borrow_transaction(connection), self.now)
            event = financial.save_refund(station, data.get('business_date'), {
                'source': '人工核对订单退款来源', 'source_event_id': evidence_key,
                'original_order_record_id':original['id'], 'original_fact_source':str(original['import_batch_id']),
                'refunded_at':data.get('refunded_at'), 'amount':data.get('amount'), 'channel_id':data.get('channel_id'),
            }, 0, reason)
            if event.get('data', {}).get('status') != 'confirmed' and not event.get('duplicate'):
                raise FinancialValidationError('实际退款时间、金额和渠道须补齐，不能将待确认来源标为已完成。')
            repo.resolve(station, evidence_key, event['event_key'])
            return event
