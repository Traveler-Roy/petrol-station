import test from 'node:test';
import assert from 'node:assert/strict';
import {computed} from 'vue';
import {createReportSession} from '../frontend/report-session.js';
import {createReportSaveCoordinator} from '../frontend/report-save-coordinator.js';
import {createReportEditHistory} from '../frontend/report-edit-history.js';

const context={station:'test',date:'2026-11-05'};
const operation=[{kind:'financial',body:{expected_revision:1}}];
function transport(send) {
  let sequence=0;
  return {newSaveRequestId:()=>`test-request-${++sequence}`,request:send};
}
test('session rejects old responses after date/station changes, including return to same document',()=>{
  let current={...context};const session=createReportSession(()=>current), old=session.capture();
  session.start(old);current={...context,date:'2026-11-06'};
  assert.equal(session.isCurrent(old),false);
  session.invalidate();current={...context};assert.equal(session.isCurrent(old),false);
  const next=session.capture();session.start(next);session.finish(old);
  assert.equal(session.inFlight,next);session.finish(next);assert.equal(session.inFlight,null);
  session.reset();assert.equal(session.isCurrent(next),false);
});
test('lost success response reuses immutable command and diagnostic ID',async()=>{
  const calls=[];const coordinator=createReportSaveCoordinator(transport(async(url,options)=>{
    calls.push(JSON.parse(options.body));
    assert.equal(options.headers['X-Diagnostic-ID'],calls.at(-1).request_id);
    if(calls.length===1)throw new TypeError('lost response');
    return {saved:true};
  }));
  const pending=computed(()=>coordinator.hasPending(context.station,context.date));
  let id;assert.equal(pending.value,false);
  const promise=coordinator.save(context,'sales',operation,value=>{id=value;});
  assert.equal(pending.value,true);await promise;
  assert.equal(pending.value,false);assert.deepEqual(calls[0],calls[1]);assert.equal(id,calls[0].request_id);
});
test('uncertain saves block changed payloads and cross-report replacement until receipt resolution',async()=>{
  let online=false;const calls=[];
  const coordinator=createReportSaveCoordinator(transport(async(url,options)=>{
    calls.push(JSON.parse(options.body));if(!online)throw new TypeError('offline');return {saved:true};
  }));
  await assert.rejects(coordinator.save(context,'sales',operation));
  await assert.rejects(coordinator.save(context,'handover',operation),/上次保存/);
  assert.equal(calls.length,2);
  online=true;await coordinator.resolve(context.station,context.date);
  assert.deepEqual(calls[2],calls[0]);assert.equal(coordinator.hasPending(context.station,context.date),false);
  await coordinator.save(context,'handover',operation);assert.notEqual(calls[3].request_id,calls[0].request_id);
});
test('definitive rejection releases pending state without retry and other days remain independent',async()=>{
  let attempts=0;const coordinator=createReportSaveCoordinator(transport(async()=>{
    attempts++;throw Object.assign(new Error('conflict'),{status:409});
  }));
  await assert.rejects(coordinator.save(context,'sales',operation));assert.equal(attempts,1);
  assert.equal(coordinator.hasPending(context.station,context.date),false);
  let fail=true;const independent=createReportSaveCoordinator(transport(async()=>{if(fail)throw new Error('lost');return {saved:true};}));
  await assert.rejects(independent.save(context,'sales',operation));fail=false;
  await independent.save({...context,date:'2026-11-06'},'sales',operation);
  assert.equal(independent.hasPending(context.station,context.date),true);
});
test('non-confirming response remains pending; rejected recovery clears only its own command',async()=>{
  let reject=false;const coordinator=createReportSaveCoordinator(transport(async()=>{
    if(reject)throw Object.assign(new Error('rejected'),{status:422});return {saved:false};
  }));
  await assert.rejects(coordinator.save(context,'sales',operation),/尚未确认/);
  assert.equal(coordinator.hasPending(context.station,context.date),true);
  reject=true;await coordinator.resolve(context.station,context.date);
  assert.equal(coordinator.hasPending(context.station,context.date),false);
});
function historyFixture() {
  let report='sales',value=10;
  const capture=()=>({report,facts:{sales_price_rows:[{net_liters:value}],payment_note:String(value)},forms:{},changes:[]});
  const history=createReportEditHistory({getReport:()=>report,capture,canCapture:()=>true});
  const restore=async frame=>{value=Number(frame.facts[report==='sales'?'sales_price_rows':'payment_note']?.[0]?.net_liters ?? frame.facts.payment_note);history.seed();};
  history.seed();
  return {history,restore,setValue:next=>{value=next;},getValue:()=>value,setReport:next=>{report=next;}};
}
test('save checkpoints preserve redo and undo; new edits alone cut the redo branch',async()=>{
  const f=historyFixture(),h=f.history;f.setValue(20);h.record();h.seed();
  await h.undoOne(f.restore);assert.equal(f.getValue(),10);h.seed();
  assert.equal(h.redo.value.length,1);await h.redoOne(f.restore);assert.equal(f.getValue(),20);
  await h.undoOne(f.restore);h.seed();f.setValue(30);h.record();assert.equal(h.redo.value.length,0);
});
test('report histories remain independent across switches and are cleared by session reset',async()=>{
  const f=historyFixture(),h=f.history;f.setValue(20);h.record();h.remember();
  f.setReport('payment');h.resume();assert.equal(h.undo.value.length,0);
  f.setValue(30);h.record();h.remember();f.setReport('sales');h.resume();
  assert.equal(h.undo.value.length,1);await h.undoOne(f.restore);assert.equal(f.getValue(),10);
  h.clear();f.setReport('payment');h.resume();assert.equal(h.undo.value.length,0);assert.equal(h.redo.value.length,0);
});
test('history caps edits and ignores updates while loading or restoring',()=>{
  const f=historyFixture(),h=f.history;h.state.loading=true;f.setValue(20);h.record();assert.equal(h.undo.value.length,0);
  h.state.loading=false;h.seed();h.state.restoring=true;f.setValue(30);h.record();assert.equal(h.undo.value.length,0);
  h.state.restoring=false;h.seed();for(let i=0;i<60;i++){f.setValue(i);h.record();}
  assert.equal(h.undo.value.length,50);h.discardDraft();assert.equal(h.undo.value.length,0);
});

test('formal report confirmation cancels without retry or sends a new acknowledged command',async()=>{
  const calls=[];
  const coordinator=createReportSaveCoordinator(transport(async(url, options)=>{
    const body=JSON.parse(options.body);
    calls.push(body);
    if(body.confirmed_formal_batch_id===42)return {saved:true};
    throw Object.assign(new Error('confirmation required'),{status:409,
      detail:{code:'report_revision_confirmation_required',batch_id:42}});
  }));
  assert.equal(await coordinator.save(context,'sales',operation,undefined,async()=>false),null);
  assert.equal(calls.length,1);
  assert.equal(coordinator.hasPending(context.station,context.date),false);
  assert.deepEqual(await coordinator.save(context,'sales',operation,undefined,async impact=>impact.batch_id===42),{saved:true});
  assert.equal(calls.length,3);
  assert.deepEqual(calls[2].operations,calls[1].operations);
  assert.notEqual(calls[2].request_id,calls[1].request_id);
});

test('discarding an unsaved edit retains the current report saved undo history',async()=>{
  const f=historyFixture(), h=f.history;
  f.setValue(20);h.record();h.markSaved();
  f.setValue(30);h.record();
  h.discardDraft();f.setValue(20);h.seed();
  assert.equal(h.undo.value.length,1);
  await h.undoOne(f.restore);
  assert.equal(f.getValue(),10);
});
