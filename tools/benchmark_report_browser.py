"""Measure synthetic report editing through real local HTTP and Chromium."""
from __future__ import annotations
import argparse,json,os,socket,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from datetime import date
from urllib.request import urlopen
from benchmark_report_preview import measure

ROOT=Path(__file__).resolve().parents[1]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root',type=Path,default=ROOT)
    parser.add_argument('--orders',type=int,default=500)
    parser.add_argument('--days',type=int,default=2)
    parser.add_argument('--repeats',type=int,default=5)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();root=args.source_root.resolve()
    if args.orders<3 or args.days<1 or args.repeats<2:parser.error('orders >= 3, days >= 1, repeats >= 2 required')
    sys.path.insert(0,str(root/'src'))
    from playwright.sync_api import sync_playwright
    previous=os.environ.get('PETROL_STATION_HOME')
    with tempfile.TemporaryDirectory(prefix='petrol-browser-bench-') as directory:
        home=Path(directory);os.environ['PETROL_STATION_HOME']=directory
        try:
            seeded=measure(root,argparse.Namespace(orders=args.orders,days=args.days,repeats=2),home)
            site='PERF-REPORT-SYNTHETIC';day=date.today().isoformat()
            entry=home/'entry.js';bundle=home/'bundle.js'
            entry.write_text(f'''import {{createApp}} from 'vue';
import {{PreviewWorkbench}} from {json.dumps(str(root/'frontend/report-preview.js'))};
import {{PetrolAppBridge}} from {json.dumps(str(root/'frontend/app-context.js'))};
Object.assign(PetrolAppBridge,{{getStationName:()=>{json.dumps(site)},getBusinessDate:()=>{json.dumps(day)},registerDraftGuard:()=>()=>{{}},askUnsaved:async()=> 'cancel'}});
window.workbench=createApp(PreviewWorkbench).mount('#app');window.workbench.loadPreview({json.dumps(day)});''')
            subprocess.run([str(ROOT/'node_modules/.bin/esbuild'),str(entry),'--bundle','--format=iife',f'--alias:vue={ROOT}/node_modules/vue/dist/vue.esm-bundler.js','--loader:.css=empty','--define:__VUE_OPTIONS_API__=true','--define:__VUE_PROD_DEVTOOLS__=false','--define:__VUE_PROD_HYDRATION_MISMATCH_DETAILS__=false',f'--outfile={bundle}'],check=True,capture_output=True)
            code=bundle.read_text();needle='function captureUndoFrame() {'
            assert code.count(needle)==1
            # Benchmark-only instrumentation, never written to production assets.
            code=code.replace(needle,'''function captureUndoFrame() {const start=performance.now(); const frame=captureUndoFrameMeasured(); const ms=performance.now()-start; (window.historySamples??=[]).push({ms,bytes:new TextEncoder().encode(JSON.stringify(frame)).length}); return frame;} function captureUndoFrameMeasured() {''')
            with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            env=dict(os.environ,PYTHONPATH=str(root/'src'));log=(home/'server.log').open('w')
            server=subprocess.Popen([sys.executable,'-m','uvicorn','petrol_station_app.app:app','--host','127.0.0.1','--port',str(port),'--no-access-log'],env=env,cwd=root,stdout=log,stderr=log)
            base=f'http://127.0.0.1:{port}'
            try:
                for _ in range(200):
                    try:
                        with urlopen(base+'/api/health',timeout=.3) as response:
                            if response.status==200:break
                    except OSError:time.sleep(.1)
                else:raise RuntimeError('benchmark server did not start')
                with sync_playwright() as pw:
                    choices=[Path(os.environ.get('PETROL_CHROMIUM','')),Path(pw.chromium.executable_path),*sorted(Path.home().glob('.cache/ms-playwright/chromium-*/chrome-linux*/chrome'),reverse=True)]
                    executable=next(str(p) for p in choices if p.is_file())
                    browser=pw.chromium.launch(executable_path=executable,headless=True,args=['--no-sandbox'])
                    page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(30000)
                    errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.on('dialog',lambda d:d.accept())
                    html='<html><head><link rel="stylesheet" href="/styles.css"></head><body><div id="app"></div><script src="/bench.js"></script></body></html>'
                    page.route(base+'/',lambda r:r.fulfill(body=html,content_type='text/html'))
                    page.route(base+'/bench.js',lambda r:r.fulfill(body=code,content_type='text/javascript'))
                    page.route(base+'/styles.css',lambda r:r.fulfill(body=(root/'src/petrol_station_app/static/styles.css').read_text(),content_type='text/css'))
                    page.goto(base+'/')
                    idle='window.workbench?.financialEditor?.baseline && !window.workbench.loading && !window.workbench.busy && !window.workbench.factPreviewBusy && !window.workbench.factPreviewStructurePending'
                    page.wait_for_function(idle)
                    page.get_by_role('tab',name='销售日报',exact=True).click();page.wait_for_function(idle)
                    page.get_by_role('button',name='快报明细',exact=True).click()
                    page.evaluate('window.historySamples=[];window.longTasks=[];new PerformanceObserver(l=>window.longTasks.push(...l.getEntries().map(e=>e.duration))).observe({entryTypes:["longtask"]})')
                    cdp=page.context.new_cdp_session(page);cdp.send('HeapProfiler.collectGarbage');heap_before=cdp.send('Runtime.getHeapUsage')
                    samples=[];next_input=[]
                    for i in range(args.repeats):
                        page.locator('[data-sheet="快报明细"] [data-address="C3"]').click()
                        page.locator('.sheet-cell-input').fill(str(200+i))
                        page.evaluate('window.editStart=performance.now()');page.locator('.sheet-cell-input').press('Enter')
                        page.locator('[data-sheet="快报明细"] [data-address="C4"]').click()
                        page.locator('.sheet-cell-input').fill('456')
                        next_input.append(page.evaluate('performance.now()-window.editStart'))
                        page.locator('.sheet-cell-input').press('Escape')
                        page.wait_for_function(idle)
                        page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
                        samples.append(page.evaluate('performance.now()-window.editStart'))
                    cdp.send('HeapProfiler.collectGarbage');heap_after=cdp.send('Runtime.getHeapUsage')
                    result={'source':seeded['source'],'fixture':seeded['fixture'],'environment':{'browser':browser.version,'platform':seeded['environment']},
                        'status':'headless_chromium_real_local_http_not_customer_360_acceptance',
                        'edit_to_recalculated_ms':samples,'median_edit_ms':statistics.median(samples),
                        'next_input_ready_ms':next_input,'median_next_input_ms':statistics.median(next_input),
                        'history_capture':page.evaluate('window.historySamples'),'long_tasks_ms':page.evaluate('window.longTasks'),
                        'heap_before':heap_before,'heap_after':heap_after,'page_errors':errors}
                    assert not errors,errors
                    browser.close()
            finally:
                server.terminate();server.wait(timeout=15);log.close()
        finally:
            if previous is None:os.environ.pop('PETROL_STATION_HOME',None)
            else:os.environ['PETROL_STATION_HOME']=previous
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k in ('median_edit_ms','median_next_input_ms','heap_before','heap_after','page_errors')}))

if __name__=='__main__':main()
