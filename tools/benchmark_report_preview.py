"""Isolated synthetic preview timings; never connects to a customer database."""
from __future__ import annotations
import argparse
import cProfile
import hashlib
import inspect
import json
import os
from pathlib import Path
import platform
import pstats
import statistics
import sys
import tempfile
import time
import tracemalloc
from datetime import date,timedelta
from decimal import Decimal


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--orders',type=int,default=500)
    parser.add_argument('--days',type=int,default=2)
    parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.orders<3 or args.days<1 or args.repeats<2:parser.error('orders >= 3, days >= 1, repeats >= 2 required')
    root=args.source_root.resolve();sys.path.insert(0,str(root/'src'))
    previous=os.environ.get('PETROL_STATION_HOME')
    with tempfile.TemporaryDirectory(prefix='petrol-preview-bench-') as home:
        os.environ['PETROL_STATION_HOME']=home
        try:result=measure(root,args,Path(home))
        finally:
            if previous is None:os.environ.pop('PETROL_STATION_HOME',None)
            else:os.environ['PETROL_STATION_HOME']=previous
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'output':str(args.output),'metrics':result['metrics']},ensure_ascii=False))


def measure(root,args,home):
    import pandas as pd
    from petrol_station_app.station_settings_service import StationSettingsService
    from petrol_station_app.models import OrderWorkbook
    from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
    from petrol_station_app.business_day_application_service import BusinessDayApplicationService
    from petrol_station_app.financial_fact_service import FinancialFactService
    from petrol_station_app import database
    settings=StationSettingsService();site='PERF-REPORT-SYNTHETIC'
    settings.mutate_configuration('add',site,settings.snapshot()['revision'])
    current=date.today();started=time.perf_counter()
    for offset in range(args.days):
        day=(current-timedelta(days=offset)).isoformat();rows=[]
        for i in range(args.orders):
            price=Decimal('7.00')+Decimal(i%11)/100;liters=Decimal('20')+Decimal(i%7)/100
            rows.append({'订单号':f'{day}-{i}','支付时间':day+' 10:00:00','应付金额':float(price*liters),
                '实付金额':float((price*liters).quantize(Decimal('.01'))),'油量(升)':float(liters),
                '订单状态':'已支付','油号':('92#','95#','0#')[i%3],'支付方式':('现金支付','个人储值卡支付','微信支付')[i%3],
                '本次优惠价':float(price),'枪号':str(i%3+1)})
        frame=pd.DataFrame(rows);book=OrderWorkbook('synthetic.xlsx',frame,pd.DataFrame(),pd.DataFrame(),[])
        OrderImportWorkflowService().record('synthetic.xlsx',hashlib.sha256(day.encode()).hexdigest(),home/'synthetic.xlsx',{day:book},site)
    seed_seconds=time.perf_counter()-started;day=current.isoformat()
    finance=FinancialFactService();initial=finance.view(site,day)
    draft=initial['data'] or initial['reference_data'];draft['source']='合成性能数据';draft['confirmed']=False
    initial=finance.save(site,day,draft,initial['revision'],'synthetic benchmark')
    draft=initial['data'];draft['sales_price_rows'][0]['net_liters']='123.45'
    service=BusinessDayApplicationService();metrics={}
    cases=[('full',{}),('draft',{'draft':draft})]
    if 'compact' in inspect.signature(service.report_preview).parameters:
        cases.append(('compact_draft',{'draft':draft,'compact':True}))
    for name,kw in cases:
        samples=[];sizes=[];encode=[]
        for _ in range(args.repeats):
            t=time.perf_counter();result=service.report_preview(site,day,**kw);samples.append(time.perf_counter()-t)
            t=time.perf_counter();encoded=json.dumps(result,ensure_ascii=False).encode();encode.append(time.perf_counter()-t);sizes.append(len(encoded))
        metrics[name]={'seconds':samples,'median_seconds':statistics.median(samples),'max_seconds':max(samples),'json_bytes':sizes,'json_encode_seconds':encode,'sheets_sha256':hashlib.sha256(json.dumps(result['printable_sheets'],sort_keys=True,ensure_ascii=False).encode()).hexdigest()}
    profile=cProfile.Profile();profile.enable();service.report_preview(site,day,draft=draft);profile.disable()
    stats=pstats.Stats(profile)
    functions=[{'file':str(Path(key[0]).name),'line':key[1],'function':key[2],'calls':value[1],'own_seconds':value[2],'cumulative_seconds':value[3]} for key,value in stats.stats.items()]
    functions.sort(key=lambda x:x['cumulative_seconds'],reverse=True)
    tracemalloc.start();service.report_preview(site,day,draft=draft);_,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    files={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((root/'src/petrol_station_app').rglob('*.py'))}
    with database.connect() as conn:count=conn.execute('SELECT COUNT(*) FROM order_records').fetchone()[0]
    return {'status':'isolated_measurement_not_customer_acceptance','environment':{'platform':platform.platform(),'python':sys.version,'cpu_count':os.cpu_count()},
        'fixture':{'orders_per_day':args.orders,'days':args.days,'actual_orders':count,'price_groups':len(draft['sales_price_rows']),'seed_seconds':seed_seconds},
        'source':{'root':str(root),'version':json.loads((root/'src/petrol_station_app/version.json').read_text())['version'],'python_sha256':hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()},
        'metrics':metrics,'draft_traced_peak_bytes':peak,'profile_top':functions[:35]}

if __name__=='__main__':main()
