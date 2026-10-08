"""Confirmed financial comparison; order-derived team results remain labelled."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from functools import wraps
from uuid import uuid4

from .database import connect, now_text
from .financial_fact_service import FinancialFactService
from .file_utils import strict_business_date
from .operating_analysis_repository import OperatingAnalysisRepository
from .order_status import REFUND_STATUSES, has_original_payment, is_effective_fuel_payload
from .revision_service import RevisionConflictError, RevisionService
from .settlement_calculator import FinancialValidationError, decimal_text, money
from .station_write_service import begin_station_write
from .store_line_identity import source_order_identity

METRICS = ('sales_settlement', 'net_liters', 'fuel_receivable', 'net_cash_inflow', 'actual_refunds', 'discount', 'unexplained_difference')



def precise_calculation(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with localcontext() as context:
            context.prec = 50
            return function(*args, **kwargs)
    return wrapped


def dates_between(start, end):
    first, last = date.fromisoformat(strict_business_date(start)), date.fromisoformat(strict_business_date(end))
    if first > last or (last-first).days > 730:
        raise FinancialValidationError('日期区间需按先后排列，且最多731天。')
    return [(first+timedelta(days=i)).isoformat() for i in range((last-first).days+1)]


def previous_calendar_day(day):
    value = date.fromisoformat(day)
    return date(value.year-1,value.month,min(value.day,calendar.monthrange(value.year-1,value.month)[1])).isoformat()


def _number(value):
    if value is None or value == '' or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation,ValueError,TypeError):
        return None
    return result if result.is_finite() and result >= 0 else None


def change(current, previous):
    if current is None or previous is None:
        return {'absolute_change':None, 'percent_change':None, 'status':'insufficient', 'reason':'样本不足或必要分项缺失'}
    a,b = Decimal(str(current)),Decimal(str(previous))
    return {'absolute_change':money(a-b), 'percent_change':money((a-b)/b*100) if b else None,
            'status':'new' if b == 0 and a > 0 else 'zero_base' if b == 0 else 'comparable',
            'label':'新增' if b == 0 and a > 0 else '基期为零' if b == 0 else ''}


class OperatingAnalysisService:
    def __init__(self, connection_factory=None, now=None, today=None, financial_service=None):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text
        self.today = today or date.today
        self.financial = financial_service or FinancialFactService(self.connection_factory, self.now)
        self.revisions = RevisionService(self.connection_factory,self.now)

    def _cutoff(self, cutoff):
        cutoff = strict_business_date(cutoff or self.today().isoformat())
        if date.fromisoformat(cutoff) > self.today():
            raise FinancialValidationError('分析截止日不能晚于本机今天。')
        return cutoff

    def _revision(self):
        with self.connection_factory() as connection:
            return OperatingAnalysisRepository(connection).source_revision()

    def _check_snapshot(self, revision):
        if revision != self._revision():
            raise RevisionConflictError('分析期间来源发生变化，请重新查询。',current_revision=self._revision(),current_value=None)

    @staticmethod
    def _effective(row):
        payload = row['payload']
        if row['order_type'] == 'fuel':
            return is_effective_fuel_payload(payload)
        return row['order_type'] == 'store' and (str(payload.get('订单状态') or '').strip() == '已支付' or (str(payload.get('订单状态') or '').strip() in REFUND_STATUSES and has_original_payment(payload)))

    def _period(self, station, dates):
        dates = sorted(set(dates))
        with self.connection_factory() as connection:
            repo = OperatingAnalysisRepository(connection)
            available = repo.days(station,dates)
            orders = repo.orders(station,dates)
        effective = [row for row in orders if self._effective(row)]
        order_count = len({source_order_identity(row) for row in effective})
        # A recharge-only day with confirmed zero fuel facts is a real sample.
        # Sales-order counts remain fuel/store only; recharge is funding, not sales.
        order_days = {row['business_date'] for row in orders if self._effective(row) or
                      (row['order_type'] == 'recharge' and
                       (str(row['payload'].get('订单状态') or '').strip() == '已支付' or
                        (str(row['payload'].get('订单状态') or '').strip() in REFUND_STATUSES and has_original_payment(row['payload']))))}
        missing_dates = [day for day in dates if day not in available or day not in order_days]
        views = {day:self.financial.view(station,day) for day in dates if day in available}
        metrics = {}
        for key in METRICS:
            missing = []
            observed = Decimal(0)
            sources = []
            for day in dates:
                cell = views.get(day,{}).get('settlement',{}).get('metrics',{}).get(key,{})
                value = cell.get('value')
                if day in missing_dates or value is None or cell.get('status') != 'confirmed':
                    missing.append(day)
                else:
                    observed += Decimal(value)
                    sources.append({'business_date':day,'source':cell.get('source',''),'revision':views[day]['revision']})
            formatter = (lambda x:format(x,'f')) if key == 'net_liters' else money
            metrics[key] = {'value':formatter(observed) if not missing else None,'observed_subtotal':formatter(observed) if sources else None,
                            'complete':not missing,'missing_dates':missing,'source':sources,'reference':False}
        missing_items = [{'business_date':day,**item} for day,view in views.items() for item in view['settlement'].get('missing_items',[])]
        return {'start':dates[0] if dates else None,'end':dates[-1] if dates else None,'dates':dates,'metrics':metrics,
                'order_count':order_count if not missing_dates else None,'observed_order_count':order_count,
                'order_source':'有效原消费油品及非油订单，退款事件不删除原消费',
                'missing_dates':missing_dates,'missing_items':missing_items,'complete':not missing_dates and all(cell['complete'] for cell in metrics.values()),
                'financial_rule_version':'pump-settlement-v2','reference':False,
                '_views':views,'_orders':effective}

    @staticmethod
    def _public(period):
        return {key:value for key,value in period.items() if not key.startswith('_')}

    def _price_factors(self, current, previous):
        def oil_values(period):
            totals = {}
            incomplete = bool(period['missing_dates'])
            for day in period['dates']:
                view = period['_views'].get(day,{})
                facts = view.get('data') or {}
                if not facts.get('confirmed') or any(item['code'] in ('financial_facts_unconfirmed','pumps_missing','pump_or_return_missing','returned_exceeds_gross','listed_prices_missing','price_allocation_missing','price_volume_mismatch') for item in view.get('settlement',{}).get('missing_items',[])):
                    incomplete = True
                    continue
                for row in facts.get('price_tiers',[]):
                    quantity,price = _number(row.get('net_liters')),_number(row.get('unit_price'))
                    if quantity is None or price is None:
                        incomplete = True
                        continue
                    item = totals.setdefault(row['oil'],[Decimal(0),Decimal(0)])
                    item[0] += quantity
                    item[1] += quantity*price
            return totals,incomplete
        current_oils,bad_current = oil_values(current)
        previous_oils,bad_previous = oil_values(previous)
        rows = []
        for oil in sorted(set(current_oils)|set(previous_oils)):
            a,b = current_oils.get(oil),previous_oils.get(oil)
            if bad_current or bad_previous or not a or not b or not a[0] or not b[0]:
                rows.append({'oil':oil,'price_effect':None,'volume_effect':None,'reason':'确认价档或泵码样本不足，或零销量无法确定综合价格','reference':False})
                continue
            qa,qb = a[0],b[0]
            pa,pb = a[1]/qa,b[1]/qb
            price_effect = qa*(pa-pb)
            volume_effect = pb*(qa-qb)
            # Tier rounding can differ from raw q*p. Keep the residual explicit.
            def receivable(period):
                return sum((Decimal(amount) for day,view in period['_views'].items()
                            for tier,amount in zip((view.get('data') or {}).get('price_tiers',[]),view['settlement']['tier_receivables'])
                            if tier['oil']==oil and amount is not None),Decimal(0))
            delta = receivable(current)-receivable(previous)
            rows.append({'oil':oil,'current_quantity':format(qa,'f'),'previous_quantity':format(qb,'f'),
                         'current_price':format(pa,'f'),'previous_price':format(pb,'f'),
                         'price_effect':money(price_effect),'volume_effect':money(volume_effect),
                         'receivable_change':money(delta),'rounding_residual':money(delta-Decimal(money(price_effect))-Decimal(money(volume_effect))),
                         'source':'确认价档加权价格，仅供因素分解；应收仍逐价档舍入','reference':False,'reason':''})
        return {'oils':rows,'discount_change':change(current['metrics']['discount']['value'],previous['metrics']['discount']['value']),
                'source':'价格影响＝本期数量×价差；销量影响＝上期价格×量差；优惠变化单列',
                'reason':'缺少确认价档或样本不足' if bad_current or bad_previous or not rows else ''}

    def _comparison(self, station, current_dates, previous_dates):
        current,previous = self._period(station,current_dates),self._period(station,previous_dates)
        return {'station_name':station,'current':self._public(current),'previous':self._public(previous),
                'changes':{key:change(current['metrics'][key]['value'],previous['metrics'][key]['value']) for key in METRICS},
                'order_change':change(current['order_count'],previous['order_count']),
                'oil_price_factors':self._price_factors(current,previous),'reference':False}

    @precise_calculation
    def compare(self, station, start, end, previous_start, previous_end, cutoff=None):
        cutoff = self._cutoff(cutoff)
        current_dates,previous_dates = dates_between(start,end),dates_between(previous_start,previous_end)
        if max(current_dates+previous_dates) > cutoff:
            raise FinancialValidationError('比较区间不能晚于所选截止日。')
        revision = self._revision()
        result = self._comparison(station,current_dates,previous_dates)
        self._check_snapshot(revision)
        return {**result,'cutoff':cutoff,'source_revision':revision}

    @precise_calculation
    def year_over_year(self, station, start, end, cutoff=None):
        cutoff = self._cutoff(cutoff)
        dates = dates_between(start,end)
        if dates[-1] > cutoff or date.fromisoformat(dates[0]).year < 2:
            raise FinancialValidationError('同比日期超出有效截止范围。')
        previous_dates = sorted({previous_calendar_day(day) for day in dates})
        revision = self._revision()
        result = self._comparison(station,dates,previous_dates)
        self._check_snapshot(revision)
        return {**result,'cutoff':cutoff,'source_revision':revision,'mapping':'相同日历日期；闰日映射上年2月末并去重'}

    @staticmethod
    def _month(month):
        try:
            parsed = datetime.strptime(month,'%Y-%m')
            if parsed.strftime('%Y-%m') != month:
                raise ValueError()
        except (TypeError,ValueError) as exc:
            raise FinancialValidationError('月份必须使用YYYY-MM。') from exc
        return month

    @staticmethod
    def _source(data, reason):
        source = str(data.get('source') or '').strip()
        reason = str(reason or '').strip()
        if not source or len(source)>500 or not reason or len(reason)>500:
            raise FinancialValidationError('维护分析资料必须填写来源和修改原因，且各不超过500字。')
        return source,reason

    def target(self, station, month):
        month = self._month(month)
        with self.connection_factory() as connection:
            row = OperatingAnalysisRepository(connection).target(station,month)
        return {'station_name':station,'month':month,'data':row,'revision':row['revision'] if row else 0}

    def save_target(self, station, month, data, expected_revision, reason):
        month = self._month(month)
        source,reason = self._source(data,reason)
        values = {key:decimal_text(data.get(key),key,optional=True) for key in ('sales_settlement_target','net_liters_target')}
        if all(value is None for value in values.values()):
            raise FinancialValidationError('至少填写销售结算额或销量目标。')
        clean = {**values,'source':source}
        if type(expected_revision) is not int:
            raise FinancialValidationError('维护接口必须提供整数修订号。')
        with self.connection_factory() as connection:
            begin_station_write(connection,station)
            repo = OperatingAnalysisRepository(connection)
            before = repo.target(station,month)
            revision = before['revision'] if before else 0
            if revision != expected_revision:
                raise RevisionConflictError('目标已被其他窗口修改，请刷新；保留未保存内容。',current_revision=revision,current_value=before)
            repo.save_target(station,month,clean,revision+1,self.now())
            self.revisions.append_fact_in_connection(connection,station,month+'-01','monthly_target',month,'updated' if before else 'created',{'before':before,'after':clean},source_id=source,reason=reason,revision=revision+1)
        return self.target(station,month)

    def mappings(self, station):
        with self.connection_factory() as connection:
            return {'station_name':station,'mappings':OperatingAnalysisRepository(connection).mappings(station)}

    def save_mapping(self, station, data, expected_revision, reason, mapping_key=None):
        source,reason = self._source(data,reason)
        clean = {key:str(data.get(key) or '').strip() for key in ('attendant','team_name')}
        if any(not value or len(value)>100 for value in clean.values()):
            raise FinancialValidationError('加油员和班组名称必填且最多100字。')
        clean['effective_from'] = strict_business_date(data.get('effective_from'))
        clean['effective_to'] = strict_business_date(data['effective_to']) if data.get('effective_to') else None
        clean['source'] = source
        if clean['effective_to'] and clean['effective_to'] < clean['effective_from']:
            raise FinancialValidationError('生效结束日期不能早于开始日期。')
        if type(expected_revision) is not int:
            raise FinancialValidationError('维护接口必须提供整数修订号。')
        with self.connection_factory() as connection:
            begin_station_write(connection,station)
            repo = OperatingAnalysisRepository(connection)
            before = repo.mapping(station,mapping_key) if mapping_key else None
            if mapping_key and not before:
                raise FinancialValidationError('没有找到当前站点的班组映射。')
            revision = before['revision'] if before else 0
            if revision != expected_revision:
                raise RevisionConflictError('班组映射已被其他窗口修改，请刷新；保留未保存内容。',current_revision=revision,current_value=before)
            for row in repo.mappings(station):
                if row['mapping_key'] != mapping_key and row['attendant']==clean['attendant'] and row['effective_from'] <= (clean['effective_to'] or '9999-12-31') and clean['effective_from'] <= (row['effective_to'] or '9999-12-31'):
                    raise FinancialValidationError('同一加油员的班组生效日期不能重叠。')
            mapping_key = mapping_key or uuid4().hex
            repo.save_mapping(station,mapping_key,clean,revision+1,self.now())
            self.revisions.append_fact_in_connection(connection,station,clean['effective_from'],'attendant_team',mapping_key,'updated' if before else 'created',{'before':before,'after':clean},source_id=source,reason=reason,revision=revision+1)
        return {**self.mappings(station),'mapping_key':mapping_key}

    @staticmethod
    def _order_payment(orders):
        if len(orders) == 1 or orders[0]['order_type'] != 'store':
            value = _number(orders[0]['payload'].get('实付金额'))
            return value, '' if value is not None else '原消费订单实付金额缺失或无效'
        totals = [row['payload']['订单实付总额'] for row in orders
                  if row['payload'].get('订单实付总额') not in (None,'')]
        if totals:
            values = [_number(value) for value in totals]
            if all(value is not None for value in values) and len(set(values)) == 1:
                return values[0], ''
            return None, '同一来源订单的明确实付总额无效或相互冲突'
        amounts = [_number(row['payload'].get('实付金额')) for row in orders]
        if all(value == Decimal(0) for value in amounts):
            return Decimal(0), ''
        return None, '同一非油订单含多商品行，实付金额是整单金额还是行金额缺少明确来源，无法计算订单结算'

    def _teams(self, station, period):
        mappings = self.mappings(station)['mappings']
        orders_by_identity = {}
        for order in period['_orders']:
            orders_by_identity.setdefault(source_order_identity(order),[]).append(order)
        groups = {}
        for orders in orders_by_identity.values():
            order = orders[0]
            attendants = {str(item['payload'].get('加油员') or '').strip() for item in orders}
            attendant = next(iter(attendants)) if len(attendants) == 1 else None
            candidates = [row for row in mappings if row['attendant']==attendant and row['effective_from']<=order['business_date']<=(row['effective_to'] or '9999-12-31')]
            key = candidates[0]['team_name'] if len(candidates)==1 else None
            row = groups.setdefault(key,{'team_name':key,'order_count':0,'order_liters':Decimal(0),'sales_settlement':Decimal(0),
                'missing_order_ids':[], 'source_mapping_keys':set(),'reasons':set(),'volume_missing':False,'payment_missing':False})
            if candidates:
                row['source_mapping_keys'].update(candidate['mapping_key'] for candidate in candidates)
            row['order_count'] += 1
            volume = _number(order['payload'].get('油量(升)')) if order['order_type']=='fuel' else Decimal(0)
            paid,reason = self._order_payment(orders)
            if len(attendants)>1:
                row['reasons'].add('同一来源订单有多个加油员，无法唯一归属班组')
            if reason:
                row['reasons'].add(reason)
            if volume is None or paid is None:
                row['missing_order_ids'].extend(item['id'] for item in orders)
            if volume is None:
                row['volume_missing'] = True
                row['reasons'].add('原消费订单销量缺失或无效')
            else:
                row['order_liters'] += volume
            if paid is None:
                row['payment_missing'] = True
            else:
                row['sales_settlement'] += paid
        rows = []
        for key,row in sorted(groups.items(),key=lambda entry:entry[0] or ''):
            rows.append({'team_name':key,'order_count':row['order_count'],
                'order_liters':format(row['order_liters'],'f') if not row['volume_missing'] else None,
                'sales_settlement':money(row['sales_settlement']) if not row['payment_missing'] else None,
                'missing_order_ids':row['missing_order_ids'], 'reason':'；'.join(sorted(row['reasons'])),
                'source_mapping_keys':sorted(row['source_mapping_keys']),'reference':True})
        incomplete = any(row['team_name'] is None or row['missing_order_ids'] for row in rows)
        reasons = {row['reason'] for row in rows if row['reason']}
        if any(row['team_name'] is None for row in rows):
            reasons.add('存在未分配班组')
        return {'teams':[row for row in rows if row['team_name'] is not None],
                'unmatched':next((row for row in rows if row['team_name'] is None),{'team_name':None,'order_count':0,'order_liters':'0','sales_settlement':'0.00','missing_order_ids':[],'source_mapping_keys':[],'reason':'','reference':True}),
                'reference':True,'source':'原消费订单加油员、业务日、生效班组；订单结算含会员消费，不含充值及当日退款，不分摊泵码量',
                'missing_dates':period['missing_dates'],'reason':'；'.join(sorted(reasons)) if incomplete else ''}

    @precise_calculation
    def overview(self, station, cutoff=None):
        cutoff = self._cutoff(cutoff)
        revision = self._revision()
        period = self._period(station,dates_between(cutoff[:7]+'-01',cutoff))
        target = self.target(station,cutoff[:7])
        progress = {}
        for metric,field in (('sales_settlement','sales_settlement_target'),('net_liters','net_liters_target')):
            goal = (target['data'] or {}).get(field)
            actual = period['metrics'][metric]['value']
            progress[metric] = {'actual':actual,'target':goal,
                'completion_percent':money(Decimal(actual)/Decimal(goal)*100) if actual is not None and goal is not None and Decimal(goal)>0 else None,
                'reason':'缺少月目标' if goal is None else '月目标为零，无法计算完成率' if Decimal(goal)==0 else '当月样本不足' if actual is None else '',
                'source':(target['data'] or {}).get('source',''),'reference':False}
        result = {'station_name':station,'cutoff':cutoff,'current':self._public(period),
                  'year_over_year':self.year_over_year(station,period['start'],cutoff,cutoff),
                  'target_progress':progress,'target':target,'teams':self._teams(station,period),
                  'source_revision':revision,'financial_rule_version':'pump-settlement-v2','reference':False}
        self._check_snapshot(revision)
        return result
