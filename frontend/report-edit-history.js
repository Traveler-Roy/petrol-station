import {ref} from 'vue';
import {reportFields} from './report-fact-scope.js';

export function historyContent(frame) {
      const facts=Object.fromEntries((reportFields[frame.report]||[]).map(key=>[key,frame.facts?.[key]]));
      const formKeys={sales:['price','priceReason','pricePerson'],payment:['cash'],handover:['returnOil','person','classifiedImbalanceNote','classifiedNote','classifiedRevisionReason']}[frame.report]||[];
      return JSON.stringify({facts,changes:frame.changes,forms:Object.fromEntries(formKeys.map(key=>[key,frame.forms[key]])),
        ...(frame.report==='payment'?{nonOil:frame.nonOil}:{}),...(frame.report==='handover'?{signatures:frame.signatures}:{}),reason:frame.factReason});
    }

// Checkpoints change the comparison anchor only. Saving never clears redo.
export function createReportEditHistory({getReport, capture, canCapture}) {
  const undo = ref([]), redo = ref([]), reports = new Map();
  const state = {last:null, restoring:false, loading:false};
  function seed() { state.last=canCapture()?capture():null; }
  function remember() { reports.set(getReport(), {undo:undo.value,redo:redo.value}); }
  function resume() {
    const history=reports.get(getReport());
    undo.value=history?.undo||[]; redo.value=history?.redo||[]; seed();
  }
  function clear() { reports.clear(); undo.value=[]; redo.value=[]; state.last=null; }
  function discardCurrent() { undo.value=[]; redo.value=[]; reports.delete(getReport()); state.last=null; }
  function record() {
    if(state.restoring || state.loading || !canCapture())return;
    const current=capture();
    if(state.last?.facts && state.last.report===getReport() && historyContent(state.last)!==historyContent(current)) {
      undo.value.push(state.last); if(undo.value.length>50)undo.value.shift();
      redo.value=[];
    }
    state.last=current;
  }
  async function undoOne(restore) { redo.value.push(capture()); await restore(undo.value.pop()); }
  async function redoOne(restore) { undo.value.push(capture()); await restore(redo.value.pop()); }
  function resetToCheckpoint(previous) { undo.value=[]; redo.value=[previous]; seed(); state.restoring=false; }
  return {undo,redo,state,seed,remember,resume,clear,discardCurrent,record,undoOne,redoOne,resetToCheckpoint};
}
