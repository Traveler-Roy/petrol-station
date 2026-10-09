import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {parse} from 'acorn';
import {test} from 'node:test';

const source=readFileSync(new URL('../frontend/application.js',import.meta.url),'utf8');
const tree=parse(source,{ecmaVersion:'latest',sourceType:'module'});
const assignment=tree.body.find(node=>node.type==='FunctionDeclaration' && node.id.name==='initializeControllers').body.body.find(node=>node.type==='ExpressionStatement' && node.expression.type==='CallExpression'
  && node.expression.callee.type==='MemberExpression' && node.expression.callee.object.name==='Object'
  && node.expression.callee.property.name==='assign');
const handler=assignment.expression.arguments[1].properties.find(node=>node.key.name==='closeTodayHandover').value;
const deferred=()=>{let resolve;return {promise:new Promise(done=>resolve=done),resolve:value=>resolve(value)};};
function setup(guard,load){
  const state={handoverClosing:false,shiftDetailOpen:true};
  const shell={activeBusinessDate:'2026-10-08',stationSwitchEpoch:1};
  const context={todayState:state,shellState:shell,guardPreviewNavigation:guard,loadDashboardDay:load,
    toastError(){},requestAnimationFrame(){},el(){return null;}};
  vm.createContext(context);
  vm.runInContext(`globalThis.close = ${source.slice(handler.start,handler.end)}`,context);
  return {state,shell,close:context.close};
}
test('返回刷新期间重复操作被拒绝，完成后解锁并关闭原班结页',async()=>{
  const refresh=deferred();let loads=0;
  const {state,close}=setup(async()=>true,async()=>{loads++;return refresh.promise;});
  const first=close();await Promise.resolve();
  assert.equal(state.handoverClosing,true);
  assert.equal(await close(),false);
  assert.equal(loads,1);assert.equal(state.shiftDetailOpen,true);
  refresh.resolve(true);assert.equal(await first,true);
  assert.equal(state.handoverClosing,false);assert.equal(state.shiftDetailOpen,false);
});
test('切站后的旧返回响应不能关闭新站班结页',async()=>{
  const refresh=deferred();const {state,shell,close}=setup(async()=>true,()=>refresh.promise);
  const pending=close();await Promise.resolve();shell.stationSwitchEpoch++;
  refresh.resolve(true);assert.equal(await pending,false);
  assert.equal(state.shiftDetailOpen,true);assert.equal(state.handoverClosing,false);
});
test('取消草稿处理或刷新失败均保留班结页并释放锁',async()=>{
  for(const failedRefresh of [false,true]){
    const {state,close}=setup(async()=>failedRefresh,async()=>{throw new Error('保存后刷新失败');});
    assert.equal(await close(),false);assert.equal(state.shiftDetailOpen,true);assert.equal(state.handoverClosing,false);
  }
});
