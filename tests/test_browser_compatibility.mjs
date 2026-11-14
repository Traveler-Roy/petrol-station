import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {startDesktopSession} from '../frontend/desktop-session.js';

test('desktop lease connects without randomUUID',()=>{
 const previous=Object.getOwnPropertyDescriptor(globalThis,'crypto');
 const oldWindow=globalThis.window,oldSource=globalThis.EventSource;
 let url;
 try {
  Object.defineProperty(globalThis,'crypto',{value:undefined,configurable:true});
  globalThis.window={addEventListener(){}};
  globalThis.EventSource=class {constructor(value){url=value;}};
  startDesktopSession();
  assert.match(url,/^\/api\/desktop\/session\?client_id=save-/);
 } finally {
  if(previous)Object.defineProperty(globalThis,'crypto',previous);else delete globalThis.crypto;
  globalThis.window=oldWindow;globalThis.EventSource=oldSource;
 }
});

test('unsupported browser gets visible guidance before the application bundle',()=>{
 const html=fs.readFileSync(new URL('../src/petrol_station_app/static/index.html',import.meta.url),'utf8');
 const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
 const element={style:{display:'none'}};
 vm.runInNewContext(script,{window:{},document:{getElementById:()=>element}});
 assert.equal(element.style.display,'block');
 assert.match(html,/<meta name="renderer" content="webkit">/);
 element.style.display='none';
 vm.runInNewContext(script,{window:{Proxy,Promise,fetch,Headers,BigInt,EventSource:function(){}},document:{getElementById:()=>element}});
 assert.equal(element.style.display,'none');
});
