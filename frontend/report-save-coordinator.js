import {ref} from 'vue';
import {PetrolStationAPI} from './api.js';

// One pending command per station/day: a second payload must never bypass an
// uncertain first write. Entries survive document navigation within this editor.
export function createReportSaveCoordinator(api=PetrolStationAPI) {
  const pending = new Map(), sequence = ref(0);
  const key = (station, day) => JSON.stringify([station, day]);
  const rejected = error => error.status >= 400 && error.status < 500;
  function forget(identity, command) {
    if (pending.get(identity) === command) { pending.delete(identity); sequence.value++; }
  }
  function hasPending(station, day) { sequence.value; return pending.has(key(station, day)); }
  function send(station, day, command) {
    return api.request(`/api/business-days/${encodeURIComponent(day)}/report-save`, {
      method:'POST', stationName:station,
      headers:{'Content-Type':'application/json','X-Diagnostic-ID':command.body.request_id},
      body:JSON.stringify(command.body), timeout:120000,
    });
  }
  async function save({station, date}, reportScope, operations, onRequest=()=>{}, confirmRevision, confirmedBatchId) {
    const identity=key(station,date), content=JSON.stringify({report_scope:reportScope,operations});
    let command=pending.get(identity);
    if(command && command.content!==content)
      throw new Error('上次保存结果尚未确认，请先恢复到上次提交内容并重试，或重新读取核对已保存数据；当前草稿仍保留。');
    if(!command) {
      const body={...JSON.parse(content),request_id:api.newSaveRequestId()};
      if(confirmedBatchId !== undefined) body.confirmed_formal_batch_id=confirmedBatchId;
      command={content,body};
      pending.set(identity,command); sequence.value++;
    }
    onRequest(command.body.request_id);
    try {
      let result;
      try { result=await send(station,date,command); }
      catch(error) { if(rejected(error))throw error; result=await send(station,date,command); }
      if(!result.saved)throw new Error('保存结果尚未确认，请重试。');
      forget(identity,command);
      return result;
    } catch(error) {
      if(rejected(error))forget(identity,command);
      if(error.status===409 && error.detail?.code==='report_revision_confirmation_required' && confirmRevision) {
        if(!(await confirmRevision(error.detail))) return null;
        // The rejected command has no receipt. The accepted batch belongs to
        // the new command and is kept with it if the result becomes uncertain.
        return save({station,date},reportScope,operations,onRequest,confirmRevision,error.detail.batch_id);
      }
      throw error;
    }
  }
  async function resolve(station, day) {
    const identity=key(station,day), command=pending.get(identity);
    if(!command)return;
    try {
      const result=await send(station,day,command);
      if(!result.saved)throw new Error('上次保存结果仍待确认，请稍后重试；草稿保留。');
      forget(identity,command);
    } catch(error) {
      // Durable receipts are checked before revision/protection validation.
      if(rejected(error))forget(identity,command); else throw error;
    }
  }
  return {hasPending, save, resolve};
}
