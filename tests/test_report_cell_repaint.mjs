import test from 'node:test';
import assert from 'node:assert/strict';
import {ReportSheet} from '../frontend/report-sheet.js';
const cell=()=>({address:'I44',descriptor:{value:'',format:'text',fact_target:{group:'legacy',field:'signature.bookkeeper'}}});
test('repainted same cell accepts input into its active draft',()=>{
 const old=cell(), fresh=cell(), editor={editing:{sheet:'油交接班表',cell:old,value:'',composing:false}};
 ReportSheet.methods.cellInput.call(editor,{target:{value:'赵记账'}},fresh,'油交接班表');
 assert.equal(editor.editing.value,'赵记账');assert.equal(editor.editing.cell,fresh);
});
test('another cell or sheet cannot overwrite active input',()=>{
 const editor={editing:{sheet:'油交接班表',cell:cell(),value:'保留',composing:false}};
 ReportSheet.methods.cellInput.call(editor,{target:{value:'错格'}},{...cell(),address:'G44'},'油交接班表');
 ReportSheet.methods.cellInput.call(editor,{target:{value:'错表'}},cell(),'销售日报');
 assert.equal(editor.editing.value,'保留');
});
