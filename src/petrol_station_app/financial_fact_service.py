"""Station-scoped financial maintenance, audit, and shared readiness checks."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation, localcontext
import re
import json
from uuid import uuid4

from .business_date_policy import BusinessDatePolicy, assert_business_dates_writable
from .business_day_repository import BusinessDayRepository
from .database import begin_read, connect, now_text
from .financial_fact_repository import FinancialFactRepository
from .financial_rules import GENERATED_FINANCIAL_RULE_VERSION, TARGET_FINANCIAL_RULE_VERSION
from .file_utils import business_date_text
from .revision_service import RevisionConflictError, RevisionService
from .settlement_calculator import FinancialValidationError, calculate_settlement, decimal_text
from .station_settings_service import StationSettingsService
from .station_write_service import begin_station_write
from .order_status import is_effective_fuel_payload
from .analytics import normalize_oil_name
from .refund_import_repository import RefundImportRepository
from .sales_channel_bindings import SalesChannelBindings
from .report_fact_scope import report_sales_basis


class FinancialFactService:
    def __init__(self, connection_factory=None, now=None):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text
        self.revisions = RevisionService(self.connection_factory, self.now)

    @staticmethod
    def _reason(reason):
        reason = str(reason or '').strip()
        if not reason or len(reason) > 500:
            raise FinancialValidationError('维护财务事实必须填写原因，且不超过500字。')
        return reason

    @staticmethod
    def _revision(before, expected):
        if type(expected) is not int or expected < 0:
            raise FinancialValidationError('维护接口必须提供非负整数修订号。')
        if expected != before['revision']:
            raise RevisionConflictError('事实已被其他窗口修改，请刷新；保留你的未保存内容。', current_revision=before['revision'], current_value=before)

    @classmethod
    def check_report_revision(cls, repo, station, day, before, scope, expected_revision, expected_token):
        from .report_revision_token import report_tokens

        if scope not in ('sales', 'payment', 'handover') or not isinstance(expected_token, str) or len(expected_token) != 64:
            raise FinancialValidationError('报表修订标识无效，请重新读取。')
        if type(expected_revision) is not int or expected_revision < 0 or expected_revision > before['revision']:
            cls._revision(before, expected_revision)
        tokens = report_tokens(repo, station, day, before)
        if expected_token != tokens[scope]:
            raise RevisionConflictError('本报表或共同依据已变化，请核对最新资料；保留你的未保存内容。',
                current_revision=before['revision'], current_value=before)
        return tokens

    def order_sources(self, station, day):
        from .report_order_sources import report_order_sources
        with self.connection_factory() as connection:
            begin_read(connection)
            repo = FinancialFactRepository(connection)
            return report_order_sources(repo.fuel_orders(repo.day(station, business_date_text(day))))

    def view(self, station, day, *, draft=None, include_report_tokens=True, report_scope=None, historical_snapshot=False, reset_missing_fields=False, handover_preview=None):
        day = business_date_text(day)
        with self.connection_factory() as connection:
            begin_read(connection)
            repo = FinancialFactRepository(connection)
            day_id = repo.day(station, day)
            facts = report_sales_basis(repo, station, day, repo.facts(day_id))
            stored_facts = facts
            from .report_revision_token import report_tokens
            tokens = report_tokens(repo, station, day, stored_facts) if include_report_tokens else {}
            if draft is not None:
                from .report_fact_scope import canonical_report_facts, merge_report_facts
                candidate = {**draft, 'source': draft.get('source') or '未保存报表草稿'}
                if report_scope is not None:
                    base = stored_facts['data']
                    if base is None:
                        from .report_import_reference import imported_reference
                        base, _ = imported_reference(repo, day_id, repo.report_channels(station, day_id))
                    if report_scope == 'sales' and candidate.get('sales_follow_handover') and handover_preview is not None:
                        base = canonical_report_facts(merge_report_facts(base, handover_preview, 'handover'), 'handover')
                    candidate = merge_report_facts(base, candidate, report_scope, reset_missing_fields=reset_missing_fields)
                facts = {**facts, 'data': canonical_report_facts(candidate, report_scope) if not historical_snapshot else candidate}
                # Price-tier returns are owned by the daily return step. Match
                # the save path even when a stale cell document omits them.
                from .daily_returns import supplement, apply_returns, original_price_config
                saved_returns = supplement(repo, day_id, 'daily_returns')
                if saved_returns and report_scope in (None, 'handover') and not historical_snapshot:
                    tiers = facts['data']['price_tiers']
                    restored = apply_returns(tiers, original_price_config(repo, day_id), saved_returns, preserve_order=True)
                    if len(restored) != len(tiers):
                        raise FinancialValidationError('含回罐的原价档不能移除或改价；请在今日工作调整原价或回罐后重新生成。')
                    facts['data']['price_tiers'] = restored
                    facts['data']['return_oil_totals'] = {r['oil']: r['liters'] for r in saved_returns['rows']}
            from .report_pump_scope import with_pump_roles
            facts={**facts,'data':with_pump_roles(facts['data'])}
            current_bindings=repo.source_bindings(day_id)
            include_reference = not stored_facts['data'] or stored_facts['data'].get('source_bindings') != current_bindings
            source_changed=bool(draft is None and facts['data'] and facts['data'].get('source_bindings') is not None
                and facts['data']['source_bindings'] != current_bindings)
            calculation_facts={**facts['data'],'confirmed':False} if source_changed else facts['data']
            channels = repo.report_channels(station, day_id)
            refunds = repo.refunds(day_id)
            if draft is not None and '_refunds' in draft and report_scope in (None, 'payment'):
                from .report_refund_editor import prepare_rows, preview_rows
                refunds = preview_rows(refunds, prepare_rows(self, repo, station, day, draft['_refunds']))
            calculated = calculate_settlement(calculation_facts, refunds, {r['channel_id']:r for r in channels}, order_count=repo.order_count(day_id))
            if source_changed:
                calculated['missing_items'].append({'code':'financial_source_changed',
                    'message':'确认时绑定的订单、原班报或今日价格已修订；保留原确认资料，请核对来源、按需重新生成价档后再确认。'})
            order_volumes, incomplete_oils = {}, set()
            for order in repo.fuel_orders(day_id):
                if not is_effective_fuel_payload(order):
                    continue
                oil = normalize_oil_name(order.get('油号'))
                try:
                    quantity = Decimal(str(order.get('油量(升)')))
                    if not quantity.is_finite() or quantity < 0:
                        raise InvalidOperation
                    with localcontext() as context:
                        context.prec = 50
                        order_volumes[oil] = order_volumes.get(oil, Decimal(0)) + quantity
                except InvalidOperation:
                    incomplete_oils.add(oil)
            comparison = []
            for oil in sorted(set(order_volumes) | set(calculated['oil_metrics']) | incomplete_oils):
                pump = calculated['oil_metrics'].get(oil, {}).get('net_liters')
                orders = order_volumes.get(oil) if oil not in incomplete_oils else None
                with localcontext() as context:
                    context.prec = 50
                    delta = Decimal(pump) - orders if pump is not None and orders is not None else None
                comparison.append({'oil': oil, 'pump_net_liters': pump,
                    'order_liters': format(orders, 'f') if orders is not None else None,
                    'difference_liters': format(delta, 'f') if delta is not None else None,
                    'risk': abs(delta) > Decimal(1) if delta is not None else None,
                    'source': '已确认泵码净量与原消费订单量并列核对'})
                if delta is not None and abs(delta) > Decimal(1):
                    calculated['warnings'].append({'code':'order_pump_difference', 'oil':oil,
                        'message': f'{oil}订单与泵码净销量差异超过1L，请核对。', 'difference_liters':format(delta, 'f')})
            calculated['order_comparison'] = comparison
            pending_refunds = RefundImportRepository(connection).pending(station)
            if pending_refunds:
                calculated['warnings'].append({'code':'undated_refund_evidence',
                    'message':'存在退款来源待补录，尚未归日或扣减资金，请核对实际退款时间、金额和渠道。',
                    'count':len(pending_refunds)})
            source_revision = repo.source_revision()
            from .report_import_reference import imported_reference
            reference_data, order_report_reference = imported_reference(repo, day_id, channels)
            report_confirmation = repo.report_confirmation(day_id)
            mutation_permissions = BusinessDatePolicy().permissions(day, connection=connection)
            from .daily_returns import supplement
            from .report_fact_scope import follows_handover, sales_rows
            legacy_sales = (supplement(repo, day_id, 'price_detail') or {}).get('rows')
            sales_base = facts['data'] if facts['data'] is not None else reference_data
            sales_follow_handover = follows_handover(sales_base, legacy_sales)
            sales_reference_rows = sales_rows(sales_base, legacy_sales)
            # References are detached in the response; reads never write them.
            if facts['data'] is not None:
                displayed_data = {**facts['data'], 'sales_price_rows': sales_reference_rows}
                displayed_data.pop('sales_follow_handover', None)
                facts = {**facts, 'data': displayed_data}
            reference_data = {**reference_data, 'sales_price_rows': sales_rows(reference_data, legacy_sales)}
        refund_rows = draft['_refunds'] if draft is not None and '_refunds' in draft and report_scope in (None, 'payment') else [
            {**r, 'manually_confirmed':r['status']=='confirmed'} for r in refunds if r.get('original_order_type') in ('recharge', None)]
        return {'station_name':station, 'business_date':day, **facts, 'channels':channels, 'refunds':refunds, 'report_refund_rows':refund_rows,
                'reference_data':reference_data if include_reference else None, 'order_report_reference':order_report_reference,
                'pending_refunds':pending_refunds, 'report_tokens':tokens,
                'sales_reference_rows':sales_reference_rows, 'sales_follow_handover':sales_follow_handover,
                'report_confirmation':report_confirmation,
                'source_binding_status':'changed' if source_changed else 'bound' if facts['data'] and facts['data'].get('source_bindings') is not None else 'unbound',
                'mutation_permissions':mutation_permissions, 'settlement':calculated,
                'source_revision':source_revision}

    def readiness(self, station, day):
        return self.readiness_from_view(station, self.view(station, day, include_report_tokens=False))

    @staticmethod
    def readiness_from_view(station, view):
        result = view['settlement']
        enabled = GENERATED_FINANCIAL_RULE_VERSION == TARGET_FINANCIAL_RULE_VERSION
        missing = list(result['missing_items'])
        confirmation = view['report_confirmation']
        confirmation_missing = confirmation['has_report'] and confirmation['status'] != 'confirmed' and not confirmation['saved_confirmed']
        if confirmation_missing:
            missing.append({'code':'shift_confirmation_missing','message':'原综合班报尚未核对确认；可先生成报表，后续继续核对。'})
        if enabled and view['data'] and view['source_binding_status']=='unbound':
            missing.append({'code':'financial_source_unbound','message':'旧确认资料缺少来源绑定，须核对并重新确认；不推造原确认时的来源。'})
        if not enabled:
            missing.append({'code':'financial_rule_not_enabled', 'message':'新版正式口径尚未启用；当前报表仅作参考预览。'})
        # A known measurement difference can be acknowledged only when it is the
        # sole outstanding condition across every oil and the full workflow.
        differences = missing if all(item['code'] == 'price_volume_mismatch'
                                     and item.get('difference_liters') is not None for item in missing) else []
        message = ''
        if differences:
            message = '泵码与价档有销量差额，生成正式报表时可核对并确认。'
        elif any(item['code'] != 'financial_rule_not_enabled' for item in missing):
            message = '资料尚未完整，可继续生成报表和查看数据看板'
        elif not enabled:
            message = '新版正式口径尚未启用；当前可查看参考预览。'
        return {'station_name':station, 'business_date':view['business_date'], **result,
                'confirmable_volume_differences':differences,
                'financial_inputs_complete':result['can_generate'], 'can_generate':not missing and enabled,
                'missing_items':missing,
                'generated_financial_rule_version':GENERATED_FINANCIAL_RULE_VERSION,
                'source_revision':view['source_revision'], 'financial_revision':view['revision'],
                'message':message,
                'reference_label':('确认财务参考预览；不替代正式文件' if enabled else '确认财务参考预览；正式规则待验收启用'),
                'sources':{'facts':view['revision'], 'refunds':{r['event_key']:r['revision'] for r in view['refunds']}}}

    def save(self, station, day, data, expected_revision, reason, *, system_update=False, report_scope=None, expected_report_token=None, reset_missing_fields=False,
             include_view=True, initial_system_output=None):
        day = business_date_text(day)
        incoming = deepcopy(data)
        reason = self._reason(reason)
        with self.connection_factory() as connection:
            begin_station_write(connection, station)
            assert_business_dates_writable(connection, station, [day])
            repo = FinancialFactRepository(connection)
            day_id = repo.day(station, day)
            stored = repo.facts(day_id)
            before = report_sales_basis(repo, station, day, stored)
            if system_update and before is not stored and incoming.get('sales_price_rows') == stored['data']['sales_price_rows']:
                incoming.pop('sales_price_rows')
                incoming['sales_follow_handover'] = True
            if expected_report_token is None:
                self._revision(before, expected_revision)
            else:
                self.check_report_revision(repo, station, day, before, report_scope, expected_revision, expected_report_token)
            from .report_fact_scope import merge_report_facts, sales_rows
            from .daily_returns import supplement
            legacy_sales = (supplement(repo, day_id, 'price_detail') or {}).get('rows')
            scope_base = before['data']
            if report_scope is not None and scope_base is None:
                from .report_import_reference import imported_reference
                scope_base, _ = imported_reference(repo, day_id, repo.report_channels(station, day_id))
            sales_initial = sales_rows(scope_base or incoming, legacy_sales)
            if report_scope is not None:
                data = merge_report_facts(scope_base, incoming, report_scope, reset_missing_fields=reset_missing_fields)
            else:
                data = incoming
                if 'sales_price_rows' not in data and not data.get('sales_follow_handover') and (before['data'] or {}).get('sales_follow_handover'):
                    data['sales_follow_handover'] = True
                if 'sales_price_rows' not in data and 'sales_price_rows' in (before['data'] or {}):
                    data['sales_price_rows'] = deepcopy(before['data']['sales_price_rows'])
            refund_drafts = data.get('_refunds')
            from .report_fact_scope import canonical_report_facts
            data = canonical_report_facts(data, report_scope)
            allocation_groups = {'sales': ('sales_price_rows',), 'handover': ('price_tiers',), 'payment': ()}
            allocations = {g: data.get(g, []) for g in allocation_groups.get(report_scope, ('sales_price_rows', 'price_tiers'))}
            from .report_order_sources import detach_relabelled_sources, report_order_sources, validate_changed_allocations
            previous_rows = {**(scope_base or {}), 'sales_price_rows': sales_initial if scope_base else []}
            detach_relabelled_sources(allocations, previous_rows)
            if any('report_order_allocations' in r for rows in allocations.values() for r in rows):
                validate_changed_allocations(allocations, previous_rows, report_order_sources(repo.fuel_orders(day_id)))
            # A newly adopted workbench snapshot must still reference current
            # sources. Already saved reports remain independently editable.
            import hashlib
            for target in ('sales', 'handover'):
                key = target+'_workbench_origin'
                origin = data.get(key)
                if report_scope in (None, target) and origin and origin != (before['data'] or {}).get(key):
                    bindings = {k:v for k,v in repo.source_bindings(day_id).items() if k!='daily_prices_sha256'}
                    digest = hashlib.sha256(json.dumps(bindings,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
                    if origin['business_date'] != day or origin['station_name'] != station or origin['source_hash'] != digest:
                        raise FinancialValidationError('整理来源已变化或不属于当前站点业务日，请重新核对；草稿未保存。')
            if report_scope in (None, 'sales') and data.get('sales_reference') and data['sales_reference']['business_date'] != day:
                raise FinancialValidationError('客户快报来源日期与当前业务日不一致，请重新选择。')
            if refund_drafts is not None:
                from .database import borrow_transaction
                from .report_refund_editor import prepare_rows
                writer = FinancialFactService(lambda: borrow_transaction(connection), self.now)
                prepared = prepare_rows(writer, repo, station, day, refund_drafts)
                # Reuse the existing event service inside this one transaction.
                # Any conflict/failure rolls back both report facts and refunds.
                for item in prepared:
                    if item['before'] and all(item['before'].get(k) == v for k,v in item['clean'].items()):
                        continue
                    writer.save_refund(station, day, item['value'], item['revision'], reason, event_key=item['event_key'])
            from .daily_returns import supplement, apply_returns, original_price_config
            saved_returns = supplement(repo, day_id, 'daily_returns')
            if saved_returns and report_scope in (None, 'handover'):
                price_config = original_price_config(repo, day_id)
                expected_tiers = apply_returns(data['price_tiers'], price_config, saved_returns)
                def return_map(rows):
                    return sorted((r['oil'], Decimal(r.get('unit_price') or '0'), Decimal(r.get('report_returned_liters') or '0')) for r in rows)
                if return_map(expected_tiers) != return_map(data['price_tiers']):
                    raise FinancialValidationError('回罐统一归入原价档；请在今日工作“回罐核对”步骤修改，不能在表内移动或删除回罐。')
                data['price_tiers'] = expected_tiers
                data['return_oil_totals'] = {r['oil']: r['liters'] for r in saved_returns['rows']}
            current_bindings = repo.source_bindings(day_id)
            if report_scope is None or not (before['data'] or {}).get('confirmed'):
                data['source_bindings'] = current_bindings
            # A scoped edit of previously confirmed facts retains its original
            # source binding, including absence on legacy records.
            # Reading a preview is side-effect free. Freeze source-discovered
            # identities only when the user saves facts that reference them.
            existing_ids = {c['channel_id'] for c in repo.channels(station)}
            used_ids = {r['channel_id'] for r in data['settlements']}
            for channel in repo.report_channels(station, day_id):
                if channel['channel_id'] in used_ids and channel['channel_id'] not in existing_ids:
                    repo.save_channel(station, channel['channel_id'], channel, 1)
                    self.revisions.append_fact_in_connection(connection,station,'0001-01-01','settlement_channel',channel['channel_id'],'created',
                        {'before':None,'after':{**channel,'revision':1}},source_id='原始表支付渠道',reason=reason,revision=1)
            verify_channels = before['data'] is None or report_scope in (None, 'payment')
            if data['confirmed'] and verify_channels and data.get('source_bindings') == current_bindings:
                # Server-owned identity metadata; submitted client bindings are ignored.
                data['order_channel_bindings'] = SalesChannelBindings(repo).resolve(
                    station, day, before['data'], repo.sales_orders(day_id), confirming=True)
            elif (before['data'] or {}).get('order_channel_bindings'):
                data['order_channel_bindings'] = before['data']['order_channel_bindings']
            channels = {r['channel_id']:r for r in repo.channels(station)}
            for row in data['settlements'] if verify_channels else []:
                if row['channel_id'] not in channels:
                    raise FinancialValidationError('请选择已登记渠道；未知来源应归其他／待核对。')
                if not channels[row['channel_id']]['active'] and not any(r['channel_id'] == row['channel_id'] for r in (before['data'] or {}).get('settlements', [])):
                    raise FinancialValidationError('已停用渠道不能新增交易；历史渠道身份保留。')
            if before['data'] is None and initial_system_output is None:
                from .report_import_reference import imported_reference
                initial_system_output, _ = imported_reference(repo, day_id, repo.report_channels(station, day_id))
            day_id = BusinessDayRepository(connection).ensure_day(station,day,self.now())
            revision = before['revision'] + 1
            repo.save_facts(day_id,data,revision,self.now())
            self.revisions.append_fact_in_connection(connection,station,day,'financial_facts','daily','updated' if before['data'] else 'created',
                {'before':stored['data'], 'after':data, 'system_initial':initial_system_output, 'system_update':system_update,
                 'report_scope':report_scope, 'sales_initial':sales_initial},source_id=data['source'],reason=reason,revision=revision)
        if include_view:
            return self.view(station, day)

    def channels(self, station):
        with self.connection_factory() as connection:
            return {'station_name':station, 'channels':FinancialFactRepository(connection).channels(station)}

    def save_channel(self, station, channel_id, data, expected_revision, reason):
        reason = self._reason(reason)
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', channel_id):
            raise FinancialValidationError('渠道编号必须是1至64位字母、数字、下划线或短横线。')
        kind = data.get('kind')
        label = str(data.get('label') or '').strip()
        keywords = data.get('keywords', [])
        order = data.get('display_order')
        if not label or len(label) > 100 or kind not in ('receipt','member','other') or type(data.get('active')) is not bool or type(order) is not int or order < 0 or order > 10000 or not isinstance(keywords,list) or any(not isinstance(k,str) or not k.strip() for k in keywords):
            raise FinancialValidationError('渠道名称、资金类型、排序、启用状态或关键词格式不正确。')
        clean = {'label':label, 'kind':kind, 'active':data['active'], 'display_order':order, 'keywords':sorted(set(k.strip() for k in keywords))}
        with self.connection_factory() as connection:
            begin_station_write(connection,station)
            repo = FinancialFactRepository(connection)
            channels = repo.channels(station)
            before = next((r for r in channels if r['channel_id']==channel_id),None)
            self._revision(before or {'revision':0},expected_revision)
            if before and before['kind'] != kind:
                raise FinancialValidationError('渠道资金类型不可更改；请登记新渠道编号以保留历史口径。')
            if any(set(clean['keywords']) & set(r['keywords']) for r in channels if r['channel_id']!=channel_id and r['active'] and clean['active']):
                raise FinancialValidationError('启用渠道的关键词不能重复映射。')
            revision = (before or {'revision':0})['revision']+1
            repo.save_channel(station,channel_id,clean,revision)
            self.revisions.append_fact_in_connection(connection,station,'0001-01-01','settlement_channel',channel_id,'updated' if before else 'created',
                                                     {'before':before, 'after':clean},reason=reason,revision=revision)
        return self.channels(station)

    def map_channel(self, station, source):
        matches = [r for r in self.channels(station)['channels'] if r['active'] and any(k in source for k in r['keywords'])]
        return matches[0]['channel_id'] if len(matches)==1 else 'other'

    def save_refund(self, station, day, data, expected_revision, reason, *, event_key=None):
        """Missing event identity stays pending; manual confirmation requires reason."""
        reason = self._reason(reason)
        day = business_date_text(day)
        clean = self.prepare_refund(station, day, data)
        source, source_id = clean['source'], clean['source_event_id']
        original_id, channel_id = clean['original_order_record_id'], clean['channel_id']
        with self.connection_factory() as connection:
            begin_station_write(connection,station)
            repo = FinancialFactRepository(connection)
            before = repo.refund(station,event_key) if event_key else None
            if event_key and before is None:
                raise FinancialValidationError('没有找到当前站点的退款事件。')
            if source_id:
                existing = repo.refund_by_source(station,source,source_id)
                for event in existing:
                    if not event_key or event['event_key'] != event_key:
                        if all(event.get(k)==v for k,v in clean.items()) and event['business_date']==day:
                            return {'event_key':event['event_key'],'revision':event['revision'],'duplicate':True,'business_date':day}
                        raise FinancialValidationError('来源退款流水号已存在且内容不一致，请按原事件修订，不能重复记账。')
            assert_business_dates_writable(connection,station,[day]+([before['business_date']] if before else []))
            self._revision(before or {'revision':0},expected_revision)
            if original_id and not repo.order(station,original_id):
                raise FinancialValidationError('原订单缺失或属于其他站点；不能从订单最终状态推造原消费事实。')
            channels = {r['channel_id']:r for r in repo.channels(station)}
            if channel_id and (channel_id not in channels or channels[channel_id]['kind']!='receipt'):
                raise FinancialValidationError('实际资金退款必须选择已登记资金渠道。')
            event_key = event_key or uuid4().hex
            day_id = BusinessDayRepository(connection).ensure_day(station,day,self.now())
            revision = (before or {'revision':0})['revision']+1
            repo.save_refund(station,event_key,day_id,clean,revision,self.now())
            for audit_day in sorted({day, (before or {}).get('business_date',day)}):
                self.revisions.append_fact_in_connection(connection,station,audit_day,'refund_event',event_key,'updated' if before else 'created',
                    {'before':before,'after':clean},source_id=source_id or source,reason=reason)
        return {'event_key':event_key,'revision':revision,'duplicate':False,'business_date':day,'data':clean}

    def prepare_refund(self, station, day, data):
        """Shared normalization for transient report edits and persisted events."""
        source = str(data.get('source') or '').strip()
        source_id = str(data.get('source_event_id') or '').strip() or None
        amount = decimal_text(data.get('amount'),'实际退款金额',optional=True)
        timestamp = data.get('refunded_at') or None
        if timestamp:
            try:
                moment = datetime.strptime(timestamp, '%Y-%m-%d %H:%M:%S')
            except (ValueError,TypeError) as exc:
                raise FinancialValidationError('实际退款时间需使用YYYY-MM-DD HH:MM:SS。') from exc
            settings = StationSettingsService(self.connection_factory).configuration_snapshot_for_station(station,timestamp)['settings']
            hours, minutes = map(int, settings['business_day_boundary'].split(':'))
            actual_day = (moment - timedelta(hours=hours,minutes=minutes)).date().isoformat()
            if day != actual_day:
                raise FinancialValidationError(f'退款按实际时间及站点切点应归入{actual_day}，不能归入原消费日。')
        if not source:
            raise FinancialValidationError('退款必须记录来源。')
        channel_id = str(data.get('channel_id') or '').strip() or None
        original_id = data.get('original_order_record_id')
        if original_id is not None and (type(original_id) is not int or original_id <= 0):
            raise FinancialValidationError('原订单记录编号不正确。')
        manually_confirmed = data.get('manually_confirmed') is True
        original_fact_source = str(data.get('original_fact_source') or '').strip()
        status = 'confirmed' if timestamp and amount is not None and channel_id and original_id and original_fact_source and (source_id or manually_confirmed) else 'pending_confirmation'
        clean = {'source':source,'source_event_id':source_id, 'original_order_record_id':original_id,
                 'refunded_at':timestamp, 'amount':amount, 'channel_id':channel_id, 'original_fact_source':original_fact_source, 'status':status}
        return clean
