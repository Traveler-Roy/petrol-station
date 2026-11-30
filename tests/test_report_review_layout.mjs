import assert from 'node:assert/strict';
import test from 'node:test';
import { reportReviewSections } from '../frontend/report-review-layout.js';
import { ReportSheet } from '../frontend/report-sheet.js';

function row(number, values, action) {
  return { number, action, cells: values.map((value, index) => ({
    column: index + 1, address: String.fromCharCode(65 + index) + number, value, descriptor: {},
  })) };
}

test('sales summary keeps recharge and cumulative bases within the same worksheet grid', () => {
  const header = { ...row(2, ['品名','销量（升）','销量（吨）','前日销量','增减情况','车流量','累计数量']), review_role:'summary_header' };
  const total = { ...row(7, ['全站']), review_role:'total' };
  const recharge = { ...row(10, ['储值', null, 12, null, 3, 9]), review_role:'recharge' };
  const baseHeader = { ...row(12, ['累计基数补录','截至前日累计吨数','今日吨数','截至今日累计吨数']), review_role:'base_header' };
  const base = { ...row(14, ['92#', 2, 1, 3]), review_role:'base' };
  const sheet = {name:'当班汇总', widths:Array(7).fill(15), review_layout:{kind:'sales_summary',
    recharge_columns:{previous:6,change:5}},
    rows:[row(1,['表名']),header,total,recharge,row(11,[]),baseHeader,base,row(15,['备注'])]};
  const sections = reportReviewSections(sheet);
  assert.equal(sections.length, 1);
  const [summary] = sections;
  assert.equal(summary.columns, 7);
  assert.equal(summary.headers[0][1].label, '销量（升）');
  assert.deepEqual(summary.rows.map(r=>r.number), [7,10,12,14]);
  assert.equal(summary.rows[0].total, true);
  assert.equal(summary.rows[1].cells, recharge.cells);
  assert.equal(summary.rows[3].cells, base.cells);
  assert.deepEqual(summary.amountLabels, { 6:'前日金额', 5:'较前日增减' });
});

test('all three oils use one continuous table with the original row actions and traffic cells', () => {
  const detail = Array.from({ length: 8 }, (_, i) => row(i + 3, [i < 6 ? '92#' : i === 6 ? '95#' : '0#', 7, 1, 0.01, 2, -1, 3, 5],
    { group: 'sales_price_rows', index: i }));
  // The print layout merges traffic per oil, and cumulative tons across all detail rows.
  detail.forEach((r,i) => { r.cells = r.cells.filter(c => c.column < 7 || (c.column === 7 && (i===0 || i>=6)) || i===0); });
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
  assert.equal(reportReviewSections(sheet).length, 1);
  assert.deepEqual(section.rows.map(r => r.number), [...detail, total].map(r => r.number));
  assert.deepEqual(section.rows.slice(0,-1).map(r => r.action), detail.map(r => r.action));
  assert.equal(section.headers[0].length, 8);
  assert.equal(section.rows[0].cells[6].address, 'I3');
  assert.equal(section.rows.at(-1).total, true);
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
