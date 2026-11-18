import assert from 'node:assert/strict';
import test from 'node:test';
import { reportReviewSections } from '../frontend/report-review-layout.js';
import { ReportSheet } from '../frontend/report-sheet.js';

function row(number, values, action) {
  return { number, action, cells: values.map((value, index) => ({
    column: index + 1, address: String.fromCharCode(65 + index) + number, value, descriptor: {},
  })) };
}

test('summary, recharge and bases follow writer roles across title and position changes', () => {
  const total = { ...row(7, ['全站']), review_role:'total' };
  const recharge = { ...row(10, ['储值', null, 12, null, 3, 9]), review_role:'recharge' };
  const base = { ...row(14, ['92#', 2, 1, 3]), review_role:'base' };
  const sheet = {name:'当班汇总', review_layout:{kind:'sales_summary',
    recharge_columns:{label:1,current:3,previous:6,change:5},base_columns:[1,2,3,4]},
    rows:[total,row(8,['累计基数补录']),recharge,base,row(15,['备注'])]};
  const [summary, amount, bases] = reportReviewSections(sheet);
  assert.equal(summary.rows.length, 1);
  assert.equal(summary.rows[0].total, true);
  assert.deepEqual(amount.rows[0].cells.map(c=>c.address), ['A10','C10','F10','E10']);
  assert.equal(amount.rows[0].cells[1], recharge.cells[2]);
  assert.deepEqual(bases.rows.map(r=>r.number), [14]);
});

test('group controls keep oil, traffic and cumulative values attached to their original cells', () => {
  const detail = Array.from({ length: 8 }, (_, i) => row(i + 3, [i < 6 ? '92#' : '95#', 7, 1, 0.01, 2, -1, 3, 5],
    { group: 'sales_price_rows', index: i }));
  // The print layout merges traffic per oil, and cumulative tons across all detail rows.
  detail.forEach((r,i) => { r.cells = r.cells.filter(c => c.column < 7 || (c.column === 7 && (i===0 || i===6)) || i===0); });
  const total = row(11,['合计',null,8,0.08,16,-8,6,5]);
  for (const r of detail) r.review_role = 'tier';
  total.review_role = 'total';
  // Move traffic to a different workbook column and append a non-business footer.
  const columnMap = {oil:1,unit_price:2,net_liters:3,tons:4,previous_liters:5,change:6,traffic:9,cumulative_tons:8};
  for (const r of [...detail,total]) for (const c of r.cells) {
    if (c.column === 7) { c.column = columnMap.traffic; c.address = 'I' + r.number; }
  }
  const sheet = {name:'当地显示名', review_layout:{kind:'sales_detail',columns:columnMap},
    rows:[row(1,[]),row(2,[]),...detail,total,row(12,['备注'])]};
  const [section] = reportReviewSections(sheet);
  assert.deepEqual(section.rows.filter(r=>r.groupHeader).map(r=>r.groupHeader), ['92#','95#']);
  const context = {...ReportSheet.methods, oilGroups:{}, fullGroups:{}, commit:()=>true};
  const visible = () => section.rows.filter(r=>r.oil && context.reviewRowVisible(section,r)).length;
  assert.equal(visible(),5);
  context.fullGroups['92#'] = true;
  assert.equal(visible(),6);
  context.toggleOil(section.rows.find(r=>r.groupHeader==='95#'));
  assert.equal(visible(),8);
  assert.equal(section.rows[0].cells[0].address, 'I3');
  assert.equal(section.rows.at(-1).number, total.number);
  const cells = section.rows.flatMap(r=>r.cells);
  for (const r of detail) for (const c of r.cells) assert.equal(cells.filter(candidate=>candidate===c).length,1);
  assert.ok(cells.includes(total.cells[6]));
});

test('gun list unfolds both halves of the worksheet in gun order, with original meter bindings', () => {
  const values = n => [1,'92#',2,3,1].map((v,i)=>i===1?n:v);
  const rows = [row(1,[]),row(2,[]),row(3,[]),row(4,[...values(1),...values(4)]),
    row(5,[...values(2),...values(5)]),row(6,values(3))];
  const [section] = reportReviewSections({name:'油交接班表',rows,review_layout:{kind:'handover',gun_rows:[
    ...[4,5,6].map(row=>({row,columns:[2,1,3,4,5]})),
    ...[4,5].map(row=>({row,columns:[7,6,8,9,10]})),
  ]},screen_sections:[{key:'guns',start:1,end:6,columns:10}]});
  assert.deepEqual(section.rows.map(r=>r.cells[0].value), [1,2,3,4,5]);
  assert.equal(section.rows[4].cells[2],rows[4].cells[7]);
  assert.equal(section.rows.filter(r=>ReportSheet.methods.reviewRowVisible.call({allGuns:false},section,r)).length,4);
});

test('delete selected uses original indices and respects protected return rows', t => {
  const previousWindow = globalThis.window;
  globalThis.window = { confirm: () => true };
  t.after(() => { if (previousWindow === undefined) delete globalThis.window; else globalThis.window = previousWindow; });
  const actions = [1,4].map(index=>({index,group:'price_tiers'}));
  const calls=[];
  const context = {readOnly:false,busy:false,calculating:false,commit:()=>true,selectedActions:()=>[...actions],
    $emit:()=>{},editor:{changeReportRow:(action,remove)=>calls.push([action.index,remove])}};
  actions[1].remove_disabled=true;
  ReportSheet.methods.deleteSelected.call(context,{});
  assert.equal(calls.length,0);
  actions[1].remove_disabled=false;
  ReportSheet.methods.deleteSelected.call(context,{});
  assert.deepEqual(calls,[[4,true],[1,true]]);
});
