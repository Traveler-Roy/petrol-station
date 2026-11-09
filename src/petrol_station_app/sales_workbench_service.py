"""Transactional workbench drafts and explicit report preparation."""
from copy import deepcopy
import json
import hashlib
from decimal import Decimal
from .database import connect, begin_read, borrow_transaction
from .business_date_policy import BusinessDatePolicy, assert_business_dates_writable
from .station_write_service import begin_station_write
from .file_utils import business_date_text
from .financial_fact_repository import FinancialFactRepository
from .financial_fact_service import FinancialFactService
from .manual_supplement_query_service import ManualSupplementWriteService
from .revision_service import RevisionConflictError
from .daily_returns import supplement, shift_reference, apply_returns, original_price_config
from .sales_workbench import CATEGORY, source_orders, calculate, empty_document, trial_document


class SalesWorkbenchService:
    def __init__(self, connection_factory=None):
        self.connection_factory=connection_factory or connect

    def _snapshot(self, connection, station, day):
        repo=FinancialFactRepository(connection);day_id=repo.day(station,day)
        if day_id is None:raise ValueError('请先导入该业务日的原始订单。')
        orders,ignored=source_orders(repo,day_id)
        bindings={k:v for k,v in repo.source_bindings(day_id).items() if k!='daily_prices_sha256'}
        saved=supplement(repo,day_id,CATEGORY)
        revision=connection.execute('SELECT revision FROM object_revisions WHERE station_name=? AND business_date=? AND object_key=?',(station,day,'supplement:'+CATEGORY)).fetchone()
        return repo,day_id,orders,ignored,bindings,saved,revision[0] if revision else 0

    @staticmethod
    def _source(bindings, document):
        if not isinstance(document,dict) or document.get('source_bindings')!=bindings:
            raise ValueError('原始订单或班报已变化，请重新读取并整理；已保存报表不变。')

    def view(self,station,day):
        day=business_date_text(day)
        with self.connection_factory() as c:
            begin_read(c)
            repo,did,orders,ignored,bindings,saved,revision=self._snapshot(c,station,day)
            document=saved or empty_document(bindings)
            stale=document.get('source_bindings')!=bindings
            calculation=None if stale else calculate(document,orders)
            return dict(station_name=station,business_date=day,orders=[{k:v for k,v in o.items() if k!='raw'} for o in orders],ignored_count=ignored,
                document=document,revision=revision,source_bindings=bindings,stale=stale,calculation=calculation,
                original_prices=shift_reference(repo,did),price_config=supplement(repo,did,'daily_prices'),
                mutation_permissions=BusinessDatePolicy().permissions(day,connection=c))

    def preview(self,station,day,document=None,config=None):
        day=business_date_text(day)
        with self.connection_factory() as c:
            begin_read(c)
            _,_,orders,_,bindings,_,_=self._snapshot(c,station,day)
            if config is not None:return trial_document(orders,bindings,config)
            self._source(bindings,document)
            return calculate(document,orders)

    def save(self,station,day,document,revision):
        day=business_date_text(day)
        with self.connection_factory() as c:
            begin_station_write(c,station);assert_business_dates_writable(c,station,[day])
            _,_,orders,_,bindings,_,_=self._snapshot(c,station,day)
            self._source(bindings,document)
            clean=calculate(document,orders)['document']
            ManualSupplementWriteService(lambda:borrow_transaction(c),require_active_station=True).save(
                day,CATEGORY,clean,'','保存销售明细整理',station,revision)
        return self.view(station,day)

    def prepare(self,station,day,target,revision):
        if target not in ('sales','handover'):raise ValueError('请选择销售快报或油交接班。')
        day=business_date_text(day)
        with self.connection_factory() as c:
            begin_read(c)
            repo,did,orders,_,bindings,saved,current=self._snapshot(c,station,day)
            if revision!=current or not saved:raise ValueError('整理结果已变化或尚未保存，请重新读取。')
            self._source(bindings,saved)
            result=calculate(saved,orders,complete=True,handover=target=='handover')
            view=FinancialFactService(lambda:borrow_transaction(c)).view(station,day)
            data=deepcopy(view['data'] or view['reference_data'])
            old=deepcopy(data)
            rows=[dict(oil=r['oil'],unit_price=r['unit_price'],net_liters=r['net_liters'],report_tier_id='workbench-'+r['id']) for r in result['rows']]
            if target=='sales':
                # Preserve explicit prior values only for an unambiguous same-price match.
                previous={}
                for r in data.get('sales_price_rows',[]):
                    if r.get('unit_price') is not None:previous.setdefault((r['oil'],Decimal(r['unit_price'])),[]).append(r)
                unmatched=[]
                for r in rows:
                    matches=previous.pop((r['oil'],Decimal(r['unit_price'])),[])
                    if len(matches)==1 and 'report_previous_volume' in matches[0]:r['report_previous_volume']=matches[0]['report_previous_volume']
                    elif any('report_previous_volume' in m for m in matches):unmatched.extend(matches)
                unmatched.extend(r for group in previous.values() for r in group if 'report_previous_volume' in r)
                data['sales_price_rows']=rows;data.pop('sales_reference',None)
            else:
                unmatched=[]
                for r,computed in zip(rows,result['rows']):r['report_channels']=computed['report_channels']
                returned=supplement(repo,did,'daily_returns')
                if returned:rows=apply_returns(rows,original_price_config(repo,did),returned)
                data['price_tiers']=rows
                # Existing rows no longer share identities with the new tiers.
                # Preserve all physical values; handover save retains pump roles.
            data['confirmed']=False
            data[target+'_workbench_origin']=dict(business_date=day,station_name=station,revision=current,
                source_hash=hashlib.sha256(json.dumps(bindings,sort_keys=True,ensure_ascii=False).encode()).hexdigest())
            return dict(target=target,data=data,before=old,revision=view['revision'],workbench_revision=current,
                source_bindings=bindings,summary=result['summary'],unmatched_previous=unmatched)

    def save_report(self,station,day,target,data,revision,workbench_revision,bindings):
        if target not in ('sales','handover'):raise ValueError('报表范围无效。')
        day=business_date_text(day)
        with self.connection_factory() as c:
            begin_station_write(c,station);assert_business_dates_writable(c,station,[day])
            _,_,_,_,current,saved,rev=self._snapshot(c,station,day)
            if current!=bindings or rev!=workbench_revision or not saved:raise ValueError('来源或整理结果已变化，报表草稿保留，请重新核对。')
            self._source(current,saved)
            return FinancialFactService(lambda:borrow_transaction(c)).save(station,day,data,revision,
                '明确采用销售明细整理结果／撤销恢复',report_scope=target)
