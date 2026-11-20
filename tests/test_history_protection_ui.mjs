import test from 'node:test';
import assert from 'node:assert/strict';
import { createRenderer, nextTick } from 'vue';
import { historyProtection as state, acceptProtection, effectivePermissions, dateReadOnly, changeProtection } from '../frontend/history-protection.js';
import { FinancialFactEditor } from '../frontend/financial-fact-editor.js';
import { HistorySources } from '../frontend/history-sources.js';
import { PetrolStationAPI as api } from '../frontend/api.js';
globalThis.window = { setInterval(){}, clearInterval(){}, addEventListener(){}, removeEventListener(){}, localStorage:{ setItem(){} } };
const renderer = createRenderer({createElement:()=>({}),createText:()=>({}),createComment:()=>({}),insert(){},remove(){},setText(){},setElementText(){},parentNode(){},nextSibling(){},patchProp(){}});
const old = { business_date:'2026-06-25', can_modify:false, protection_revision:0, allowed_from:'2026-09-10', allowed_to:'2026-10-09' };
function set(enabled, revision) { acceptProtection({enabled,revision,allowed_from:enabled?'2026-09-10':'0001-01-01',allowed_to:'2026-10-09'}); }
test('same server policy changes mounted financial and history controls immediately, preserving draft',async()=>{
  state.revision=null;set(true,0);
  const financial=renderer.createApp({...FinancialFactEditor,render(){void this.readOnly;return null;}},{managed:true,stationName:'甲',businessDate:old.business_date});
  const history=renderer.createApp({...HistorySources,render(){void this.readOnly;return null;}});
  const editor=financial.mount({}),sources=history.mount({});
  try {
    editor.permissions=old;editor.baseline=JSON.stringify(editor.document);editor.document.discount_amount='10';
    sources.model={permissions:old};assert(!editor.readOnly);assert(!sources.readOnly);
    set(false,1);await nextTick();assert(!editor.readOnly);assert(!sources.readOnly);assert.equal(editor.document.discount_amount,'10');
    assert(dateReadOnly({...old,business_date:'2026-10-10'}));
    set(true,2);await nextTick();assert(!editor.readOnly);assert(!sources.readOnly);assert(editor.dirty);
    set(false,1);assert(state.enabled); // late response cannot reopen a restored lock
    assert(!dateReadOnly({...old, station_name:'乙'}));
  }finally { financial.unmount();history.unmount(); }
});
test('restore saves server state and leaves disabled state on a failed write',async()=>{
  state.revision=null;set(false,1);let body;
  api.request=async(url,options)=>{body=JSON.parse(options.body);return {enabled:true,revision:2,allowed_from:'2026-09-10',allowed_to:'2026-10-09'};};
  await changeProtection(true);assert.equal(body.expected_revision,1);assert(body.reason);assert(state.enabled);
  set(false,3);
  api.request=async(url,options)=>{if(options.method==='PUT')throw new Error('模拟失败');return {enabled:false,revision:3,allowed_from:'0001-01-01',allowed_to:'2026-10-09'};};
  await changeProtection(true);assert(!state.enabled);assert.match(state.error,/模拟失败/);assert(!state.busy);
});
test('newer day-permission response wins over older global settings',()=>{
  state.revision=null;set(false,0);
  assert.equal(effectivePermissions({...old,protection_revision:1}).can_modify,false);
});
