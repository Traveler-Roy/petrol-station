import test from 'node:test';
import assert from 'node:assert/strict';
import { numericCell, validNumericDraft, numericValue } from '../frontend/report-cell-input.js';
import { ReportSheet } from '../frontend/report-sheet.js';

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
