import test from 'node:test';
import assert from 'node:assert/strict';
import { numericCell, validNumericDraft, numericValue, cellEditValue } from '../frontend/report-cell-input.js';
import { ReportSheet } from '../frontend/report-sheet.js';
import { reportFactMethods } from '../frontend/report-fact-entry.js';

test('decimal fields keep exact precision and reject text, exponents and malformed pasted numbers',()=>{
  for(const format of ['money','volume','price','tons']){
    const d={format};assert.equal(numericCell(d),true);
    for(const v of ['', '0', '12.34', '.5', '12.', '9999999999999.999999999999'])assert.equal(validNumericDraft(v,d),true,v);
    for(const v of ['中文','12元','12abc','1e3','0x10','NaN','Infinity','1,234','1 234','1\n2','１.２','-1','+1','1.2.3','10000000000000','0.1234567890123']){
      assert.equal(validNumericDraft(v,d),false,v);assert.equal(numericValue(v,d),null,v);
    }
    assert.equal(numericValue('.5',d),'0.5');assert.equal(numericValue('12.',d),'12');
    assert.equal(numericValue('.',d),null);assert.equal(numericValue('',d),'');
  }
});
test('counts accept integers, transfers allow a signed decimal, text fields remain text',()=>{
  const d={format:'count'};
  assert.equal(validNumericDraft('12',d),true);
  for(const v of ['1.5','1.0','.','-1','1e2'])assert.equal(validNumericDraft(v,d),false,v);
  const signed={format:'volume',allow_negative:true};
  assert.equal(numericValue('-1.25',signed),'-1.25');assert.equal(numericValue('-.5',signed),'-0.5');
  assert.equal(validNumericDraft('-',signed),true);assert.equal(numericValue('-',signed),null);
  assert.equal(numericCell({format:'text'}),false);
  const state={...ReportSheet.methods};
  assert.deepEqual(state.options({descriptor:{value:'95#',fact_target:{field:'oil'}}}),[['92#','92#'],['95#','95#'],['0#','0#']]);
  assert.deepEqual(state.options({descriptor:{value:'0#',fact_target:{group:'legacy',field:'tank.0.oil'}}}),[['92#','92#'],['95#','95#'],['0#','0#']]);
});
test('a failed decimal commit cannot reach either fact or legacy mutation or alter its cell',()=>{
  for(const group of ['report','legacy']){
    const cell={address:'B9',descriptor:{format:'volume',value:'10',fact_target:{group,field:'opening_liters'}},value:'10'};
    let writes=0;const state={...ReportSheet.methods,editing:{cell,sheet:'表',value:'12abc'},
      applyLegacy:()=>{writes++;},editor:{applyCell:()=>{writes++;}},get draftDirty(){return true;}};
    assert.equal(state.commit(),false);assert.equal(writes,0);assert.equal(cell.value,'10');
    state.editing.value='-';state.editing.cell.descriptor.allow_negative=true;
    assert.equal(state.commit(),false);assert.equal(writes,0);
  }
});

test('opening a legacy integer fact is clean and does not rewrite saved data or create history',async()=>{
  for(const stored of ['2.0','002.000','0.0']){
    const cell={address:'F3',value:stored,descriptor:{format:'count',value:stored,edit_origin:stored,fact_target:{group:'report',field:'traffic_92'}}};
    let writes=0;
    const state={...ReportSheet.methods,editing:null,readOnly:false,busy:false,error:'',savedDocument:{traffic_92:stored},
      $el:{querySelector:()=>null},editor:{document:{traffic_92:stored},applyCell(){writes++;return true;}},
      get draftDirty(){return ReportSheet.computed.draftDirty.call(this);}};
    await state.start(cell,'销售快报');
    assert.equal(state.editing.value,stored.split('.')[0]);assert.equal(state.draftDirty,false);
    assert.equal(state.marked(cell,'销售快报'),false);assert.equal(state.commit(),true);
    assert.equal(state.editing,null);assert.equal(state.error,'');assert.equal(writes,0);
    assert.equal(cell.descriptor.value,stored);assert.equal(state.editor.document.traffic_92,stored);
    state.editing={cell,sheet:'销售快报',value:stored};assert.equal(state.commit(),true);assert.equal(writes,0);
  }
  assert.equal(cellEditValue('2.5',{format:'count'}),'2.5');
  assert.equal(cellEditValue('姓名2.0',{format:'text'}),'姓名2.0');
});
test('oil edits reject unknown new values before mutating a linked pair',()=>{
  const editor={...reportFactMethods,baseline:'loaded',document:{pumps:[{oil:'92#',report_row_id:'a'}],price_tiers:[{oil:'92#',report_row_id:'a'}]}};
  const before=JSON.stringify(editor.document);const target={group:'pumps',index:0,field:'oil'};
  for(const value of ['abc','','98#']){assert.equal(editor.applyCell(target,value),false);assert.equal(JSON.stringify(editor.document),before);}
  assert.equal(editor.applyCell(target,'95#'),true);assert.equal(editor.document.pumps[0].oil,'95#');assert.equal(editor.document.price_tiers[0].oil,'95#');
  editor.readOnly=true;assert.equal(editor.applyCell(target,'0#'),false);assert.equal(editor.document.pumps[0].oil,'95#');
  editor.readOnly=false;editor.document.pumps[0].oil='旧油品';const unchanged=editor.document;
  assert.equal(editor.applyCell(target,'旧油品'),true);assert.equal(editor.document,unchanged);
});

test('cent-formatted price edits start rounded and keep precision unless the draft changes',async()=>{
  const target={group:'price_tiers',index:0,field:'unit_price'};
  const original='7.743009320905';
  const cell={address:'I19',value:original,descriptor:{format:'price',display_price_to_cents:true,value:original,fact_target:target}};
  const writes=[];
  const state={...ReportSheet.methods,editing:null,$el:{querySelector:()=>null},
    editor:{applyCell(_target,value){writes.push(value);return true;}},
    get draftDirty(){return ReportSheet.computed.draftDirty.call(this);}};
  await state.start(cell,'油交接班表');
  assert.equal(state.editing.value,'7.74');
  assert.equal(state.draftDirty,false);
  assert.equal(state.commit(),true);
  assert.deepEqual(writes,[]);
  assert.equal(cell.descriptor.value,original);
  await state.start(cell,'油交接班表');
  state.editing.value='7.75';
  assert.equal(state.draftDirty,true);
  assert.equal(state.commit(),true);
  assert.deepEqual(writes,['7.75']);
  assert.equal(cellEditValue(null,cell.descriptor),'');
});
