import test from 'node:test';
import assert from 'node:assert/strict';
import {createRenderer, h, nextTick} from 'vue';
import {FinancialFactEditor} from '../frontend/financial-fact-editor.js';
import {FinancialMaintenance} from '../frontend/financial-maintenance.js';
import {PetrolStationAPI as api} from '../frontend/api.js';
import {PetrolAppBridge as bridge} from '../frontend/app-context.js';

globalThis.window = {setInterval(){},clearInterval(){},addEventListener(){},removeEventListener(){}};
const renderer = createRenderer({createElement:()=>({}),createText:()=>({}),createComment:()=>({}),insert(){},remove(){},setText(){},setElementText(){},parentNode(){},nextSibling(){},patchProp(){}});
const channel = {channel_id:'cash',label:'现金',kind:'receipt',active:true,display_order:0,keywords:['现金'],revision:1};
const Maintenance = {...FinancialMaintenance,render(){return null;}};
function fixture() {
  const calls=[], events=[];
  const app=renderer.createApp({...FinancialFactEditor, render(){void this.dirty;void this.actionBusy;return h(Maintenance,{ref:this.setMaintenance,managed:true,stationName:this.stationName,businessDate:this.businessDate});}},
    {managed:true,stationName:'合成站',businessDate:'2026-10-09',onSaved:()=>events.push('saved')});
  const parent=app.mount({}), child=parent.maintenance;
  child.channels=[channel];child.selectChannel(channel);
  api.request=async (url,options={})=>{
    calls.push({url,...options});
    if(url==='/api/financial-maintenance/save'){
      const body=JSON.parse(options.body), response={};
      if(body.channel)response.channel={channels:[{...channel,...body.channel.data,revision:2}]};
      if(body.refund)response.refund={resolved:true};
      if(body.financial)response.financial={data:parent.document,revision:2};
      return response;
    }
    if(url.includes('settlement-channels'))return {channels:[{...channel,...JSON.parse(options.body).data,revision:2}]};
    if(url.includes('refund-evidence'))return {};
    return {data:parent.document,revision:2,channels:child.channels,settlement:{},mutation_permissions:{can_modify:true}};
  };
  return {parent,child,app,calls,events};
}
test('mounted nested draft propagates immediately and parent undo/discard restores channel and refund', async()=>{
  const f=fixture();try {
    assert.equal(f.parent.dirty,false);
    f.child.channel.label='现金新名称';await nextTick();assert.equal(f.parent.dirty,true);
    f.parent.undo();assert.equal(f.child.channel.label,'现金');assert.equal(f.parent.dirty,false);
    f.child.selectEvidence({evidence_key:'e1',revision:1});f.child.refund.amount='7';assert.equal(f.parent.dirty,true);
    f.parent.discard();assert.equal(f.child.refund.amount,'');assert.equal(f.parent.dirty,false);
  }finally{f.app.unmount();}
});
test('maintenance-only save needs its own reason, saves before refresh and suppresses intermediate notifications', async()=>{
  const f=fixture();try {
    f.child.channel.label='现金新名称';assert.equal(await f.parent.save({notify:false}),false);
    assert.match(f.parent.error,/渠道修订原因/);assert.equal(f.calls.length,0);assert(f.parent.dirty);
    f.child.channelReason='核对名称';assert.equal(await f.parent.save({notify:false}),true);
    assert.deepEqual(f.calls.map(r=>r.method||'GET'),['POST','GET']);assert.equal(f.parent.channels[0].label,'现金新名称');
    assert.equal(f.parent.dirty,false);assert.deepEqual(f.events,[]);
  }finally{f.app.unmount();}
});
test('mixed fact/channel/refund save validates all drafts before a single atomic request', async()=>{
  const f=fixture();try {
    f.parent.baseline=JSON.stringify(f.parent.document);f.parent.document.discount_amount='10';f.parent.reason='核对优惠';
    f.child.channel.label='新名称';f.child.channelReason='核对名称';
    f.child.selectEvidence({evidence_key:'e1',revision:1});f.child.refund.amount='7';
    assert.equal(await f.parent.save({notify:false}),false);assert.match(f.parent.error,/退款核对原因/);
    assert.equal(f.child.channelDirty,true);assert(f.child.refundDirty);assert(f.parent.factDirty);assert.equal(f.calls.length,0);
    f.child.refundReason='核对退款';f.child.refund.manually_confirmed=true;
    assert.equal(await f.parent.save({notify:false}),true);assert.equal(f.parent.dirty,false);
    assert.equal(f.calls.filter(r=>r.url==='/api/financial-maintenance/save').length,1);
    assert.deepEqual(Object.keys(JSON.parse(f.calls[0].body)).sort(),['channel','financial','refund']);
    assert.deepEqual(f.calls.map(r=>r.method||'GET'),['POST','GET']);assert.deepEqual(f.events,[]);
  }finally{f.app.unmount();}
});
test('conflict retains nested draft, pending requests lock parent, discard guard covers maintenance', async()=>{
  const f=fixture();try {
    f.child.channel.label='冲突名称';f.child.channelReason='核对';
    let fail;api.request=()=>new Promise((_,reject)=>{fail=reject;});
    const saving=f.parent.save({notify:false});assert(f.parent.actionBusy);f.parent.discard();assert(f.parent.dirty);
    assert.equal(await f.parent.save(),false);fail(new Error('409 修订冲突'));assert.equal(await saving,false);
    assert.match(f.parent.error,/409/);assert.equal(f.child.channel.label,'冲突名称');assert.equal(f.parent.actionBusy,false);
    bridge.askUnsaved=async()=> 'discard';assert.equal(await f.parent.guard(),true);assert.equal(f.parent.dirty,false);
  }finally{f.app.unmount();}
});
test('scope reset during save prevents stale success and subsequent writes', async()=>{
  const f=fixture();try {
    f.child.channel.label='旧站草稿';f.child.channelReason='核对';
    let complete;api.request=()=>new Promise(resolve=>{complete=resolve;});
    const saving=f.parent.save({notify:false});f.parent.reset();f.child.reset();
    complete({channels:[channel]});assert.equal(await saving,false);assert.equal(f.parent.dirty,false);assert.deepEqual(f.events,[]);
  }finally{f.app.unmount();}
});
