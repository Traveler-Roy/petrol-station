import test from 'node:test';
import assert from 'node:assert/strict';
import {saveOutcome} from '../frontend/save-outcome.js';
test('commit evidence dominates refresh errors and pending state',()=>{
 assert.equal(saveOutcome({committed:true,pending:true,status:500}).code,'COMMITTED_REFRESH_FAILED');
 assert.equal(saveOutcome({pending:true,status:500}).code,'SAVE_OUTCOME_UNKNOWN');
 assert.equal(saveOutcome({status:409}).code,'NOT_COMMITTED');
 assert.equal(saveOutcome({}).code,'NOT_COMMITTED');
 assert.equal(saveOutcome({reasonCode:'revision_conflict',status:409}).code,'REVISION_CONFLICT');
 assert.equal(saveOutcome({reasonCode:'business_date_read_only',status:409}).code,'BUSINESS_DATE_READ_ONLY');
 assert.equal(saveOutcome({pending:true,reasonCode:'revision_conflict'}).code,'SAVE_OUTCOME_UNKNOWN');
});

test('API exposes request identity without exporting request or error content',async()=>{
 const {PetrolStationAPI:api}=await import('../frontend/api.js');
 const old=globalThis.fetch;let trace;
 globalThis.fetch=async(url,opts)=>{trace=opts.headers.get('X-Diagnostic-ID');return new Response(JSON.stringify({detail:'PRIVATE-DETAIL'}),{status:409,headers:{'content-type':'application/json'}});};
 try {
  await assert.rejects(api.request('/api/private',{method:'POST',body:'PRIVATE-BODY'}),e=>e.requestId===trace&&e.status===409);
  assert.ok(trace);
  const snapshot=JSON.stringify(api.diagnosticSnapshot());
  assert.ok(snapshot.includes(trace));assert.ok(!snapshot.includes('PRIVATE'));
 } finally {globalThis.fetch=old;}
});
