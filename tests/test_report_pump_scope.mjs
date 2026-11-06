import test from 'node:test';
import assert from 'node:assert/strict';
import { activePumpIndices } from '../frontend/report-fact-scope.js';

test('UI roles retain independent oils and exclude same-oil historical references',()=>{
  const document={pumps:[{oil:'92#',report_row_id:'current'},{oil:'92#'},{oil:'95#'}],price_tiers:[{oil:'92#',report_row_id:'current'}]};
  assert.deepEqual([...activePumpIndices(document)],[0,2]);
  document.price_tiers=[];
  assert.deepEqual([...activePumpIndices(document)],[0,1,2]);
});
test('a saved historical role survives deleting the last current row',()=>{
  assert.deepEqual([...activePumpIndices({pumps:[{oil:'92#',report_reference_only:true}],price_tiers:[]})],[]);
});
test('two expressly linked records are both counted regardless of equal quantities',()=>{
  const document={pumps:['one','two'].map(report_row_id=>({oil:'92#',report_row_id,gross_liters:'10'})),price_tiers:['one','two'].map(report_row_id=>({oil:'92#',report_row_id}))};
  assert.deepEqual([...activePumpIndices(document)],[0,1]);
});
test('a mixed legacy tier basis keeps independent meters until its role is explicit',()=>{
  const document={pumps:[{oil:'92#',report_row_id:'one'},{oil:'92#'}],price_tiers:[{oil:'92#',report_row_id:'one'},{oil:'92#'}]};
  assert.deepEqual([...activePumpIndices(document)],[0,1]);
});
