import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { compile } from 'vue';
import { ReportSheet } from '../frontend/report-sheet.js';
import { planNetAlignment } from '../frontend/report-net-alignment.js';
import { decimalDifference, decimalSum, displayUnitPrice } from '../frontend/report-number.js';
test('report worksheet template compiles in the production Vue compiler',()=>{
 assert.equal(typeof compile(ReportSheet.template,{onError:e=>{throw e;}}),'function');
});
test('weighted unit price display rounds decimal text to cents without changing its precision',()=>{
 assert.equal(displayUnitPrice('7.752992187221'),'7.75');
 assert.equal(displayUnitPrice('7.754999999999'),'7.75');
 assert.equal(displayUnitPrice('7.755'),'7.76');
 assert.equal(displayUnitPrice('9.995'),'10.00');
 assert.equal(displayUnitPrice('0'),'0.00');
 assert.equal(displayUnitPrice(null),'');
});
test('derived markers distinguish actual changes and exact decimal deltas',()=>{
 const state={...ReportSheet.methods};
 const cell={descriptor:{format:'money',value:'0.30',calculated_origin:'0.3',calculation:{operation:'sum',refs:[]}}};
 assert.equal(state.derived(cell),false);
 cell.descriptor.value='0.31';assert.equal(state.derived(cell),true);
 assert.equal(decimalDifference('0.31','0.30'),'+0.01');
 assert.equal(decimalDifference('9999999999999.999999999999','9999999999999.999999999998'),'+0.000000000001');
 assert.equal(decimalDifference('0','0.01'),'-0.01');
 assert.equal(decimalDifference(null,'0.01'),null);
 cell.descriptor.value='0.3';assert.equal(state.derived(cell),false);
});
test('unchanged partial subtotals stay out of value changes while their missing input remains locatable',()=>{
 const cell={address:'E21',descriptor:{format:'volume',value:'3',subtotal:true,partial:true,
  calculated_origin:'3',calculation:{operation:'known_sum',refs:['E19','E20']},change_label:'现金升数合计',missing_inputs:[{sheet:'油交接班表',address:'E20'}]}};
 const state={...ReportSheet.methods,reviewSheets:[{name:'油交接班表',rows:[{cells:[cell]}]}],editing:null};
 assert.equal(state.derived(cell),false);
 const changes=ReportSheet.computed.reviewChanges.call(state);
 assert.equal(changes.length,0);
 let location;state.locateReview=(...args)=>{location=args;};state.locateMissing(cell,'油交接班表');assert.deepEqual(location,['油交接班表','E20']);
 cell.descriptor.value='4';const changed=ReportSheet.computed.reviewChanges.call(state);assert.equal(changed[0].kind,'联动');assert.equal(changed[0].delta,'+1');
 assert.equal(state.text({value:'待补齐，缺 2 项',descriptor:{subtotal:true,partial:true,value:null}}),'—');
 assert.equal(state.text({value:0,display:'0.00',descriptor:{subtotal:true,partial:true,value:'0'}}),'0.00');
});
const scope={planNetAlignment,PetrolStationAPI:{newSaveRequestId:()=> 'unique-row'},JSON};
vm.createContext(scope);
vm.runInContext(fs.readFileSync('frontend/report-fact-entry.js','utf8').replace(/^import .*$/gm,'').replaceAll('export const ','const ')+'\nglobalThis.methods=reportFactMethods;',scope);
const editor=()=>({...scope.methods,baseline:'loaded',document:{pumps:[],price_tiers:[],settlements:[{channel_id:'one',fuel_sales:'10'},{channel_id:'two',fuel_sales:'20'}]}});

test('in-cell edit binds stable channel identity and retains all decimal digits',()=>{
 const e=editor(),value='9999999999999.999999999999';
 assert.equal(e.applyCell({group:'settlements',channel_id:'two',field:'fuel_sales'},value),true);
 assert.equal(e.document.settlements[0].fuel_sales,'10');assert.equal(e.document.settlements[1].fuel_sales,value);
 const before=JSON.stringify(e.document);
 assert.equal(e.applyCell({group:'settlements',channel_id:'two',field:'fuel_sales'},'-0.52'),false);
 assert.equal(JSON.stringify(e.document),before);
});
test('row add/remove changes only its explicit linked pair; missing remains missing',()=>{
 const e=editor();e.changeReportRow({group:'price_tiers',index:-1});
 assert.equal(e.document.price_tiers.length,1);assert.equal(e.document.pumps[0].returned_liters,'');
 assert.equal(e.document.pumps[0].report_row_id,e.document.price_tiers[0].report_row_id);
 e.applyCell({group:'price_tiers',index:0,field:'oil'},'95#');assert.equal(e.document.pumps[0].oil,'95#');
 e.changeReportRow({group:'price_tiers',index:0},true);assert.equal(e.document.pumps.length,0);assert.equal(e.document.settlements.length,2);
});
test('unchanged empty cells do not create phantom drafts and saving/read-only locks edits',()=>{
 const e=editor();e.document.discount_amount=null;const original=e.document;
 assert.equal(e.applyCell({group:'discount',field:'discount_amount'},''),true);assert.equal(e.document,original);
 e.externalBusy=true;assert.equal(e.applyCell({group:'settlements',channel_id:'one',field:'fuel_sales'},'30'),false);
 e.externalBusy=false;e.readOnly=true;e.changeReportRow({group:'price_tiers',index:-1});assert.equal(e.document.price_tiers.length,0);
});

test('invalid cell retains its buffer and identifies the cell; cancelling restores an editable workspace',()=>{
 const saved={fuel_sales:'787'};
 const cell={address:'D4',value:'787',display:'787.00',descriptor:{value:'787',fact_target:{group:'settlements',channel_id:'cash',field:'fuel_sales'}}};
 const sheet={...ReportSheet.methods,get draftDirty(){return ReportSheet.computed.draftDirty.call(this);},editing:{sheet:'班结收款明细',cell,value:'1,500.00'},error:'',editor:{error:'金额格式不正确',applyCell:()=>false,document:saved}};
 assert.equal(sheet.commit(),false);
 assert.equal(sheet.editing.value,'1,500.00');assert.equal(cell.value,'787');assert.equal(saved.fuel_sales,'787');
 assert.match(sheet.error,/班结收款明细 D4/);
 sheet.cancel();assert.equal(sheet.editing,null);assert.equal(sheet.error,'');assert.equal(sheet.editor.error,'');assert.equal(cell.value,'787');
 assert.equal(sheet.commit(),true);
});

test('red edit markers compare saved facts by channel/row identity and clear on undo or save',()=>{
 const saved={settlements:[{channel_id:'a',fuel_sales:'10'},{channel_id:'b',fuel_sales:'20'}],price_tiers:[{report_row_id:'old',oil:'92#',unit_price:'7'}]};
 const s={...ReportSheet.methods,savedDocument:JSON.parse(JSON.stringify(saved)),editor:{document:JSON.parse(JSON.stringify(saved))},legacyChanges:[]};
 const channel={descriptor:{fact_target:{group:'settlements',channel_id:'b',field:'fuel_sales'}}};
 assert.equal(s.modified(channel),false);
 s.editor.document.settlements.reverse();assert.equal(s.modified(channel),false);
 s.editor.document.settlements[0].fuel_sales='21';assert.equal(s.modified(channel),true);
 s.editor.document.settlements[0].fuel_sales='20';assert.equal(s.modified(channel),false);
 s.editor.document.price_tiers.unshift({report_row_id:'new',oil:'95#',unit_price:'8'});
 const tier=index=>({descriptor:{fact_target:{group:'price_tiers',index,field:'unit_price'}}});
 assert.equal(s.modified(tier(0)),true);assert.equal(s.modified(tier(1)),false);
 s.savedDocument=JSON.parse(JSON.stringify(s.editor.document));assert.equal(s.modified(tier(0)),false);
 s.legacyChanges=[{key:'tank.0.closing_liters'}];assert.equal(s.modified({descriptor:{fact_target:{group:'legacy',field:'tank.0.closing_liters'}}}),true);
 assert.equal(s.modified({descriptor:{status:'confirmed',dirty:true}}),false);
 assert.equal(s.text({value:null,descriptor:{placeholder:'备注（选填）'}}),'');
});

test('saved edit marker survives reload and clears only when restored to system origin',()=>{
 const target={group:'report',field:'cumulative_before_92'};
 const cell={address:'B9',descriptor:{format:'tons',value:'242.3292',edit_origin:null,fact_target:target}};
 const saved={cumulative_before_92:'242.3292'};
 const state={...ReportSheet.methods,editor:{document:{...saved}},savedDocument:{...saved},legacyChanges:[],editing:null,
   get draftDirty(){return ReportSheet.computed.draftDirty.call(this);}};
 assert.equal(state.modified(cell),true);
 assert.equal(state.markerDescription(cell,'销售快报'),'已保存编辑，与系统初始值不同；');
 state.editor.document.cumulative_before_92=null;
 assert.equal(state.modified(cell),false);
 state.editor.document.cumulative_before_92='242.3292';
 state.editing={sheet:'销售快报',cell,value:''};
 assert.equal(state.marked(cell,'销售快报'),false);
 state.editing=null;
 const signature={descriptor:{format:'text',value:'新收银员',edit_origin:'原收银员',fact_target:{group:'legacy',field:'signature.cashier'}}};
 assert.equal(state.modified(signature),true);
 signature.descriptor.value='原收银员';
 assert.equal(state.modified(signature),false);
});

test('opening an editor is clean; changed and invalid buffers remain unsaved until restored or cancelled',()=>{
 const cell={descriptor:{value:'20'}};
 const state={editing:null,sameValue:ReportSheet.methods.sameValue};const dirty=()=>ReportSheet.computed.draftDirty.call(state);
 assert.equal(dirty(),false);
 state.editing={cell,value:'20'};assert.equal(dirty(),false);
 state.editing.value='21';assert.equal(dirty(),true);
 state.editing.value='invalid';assert.equal(dirty(),true);
 state.editing.value=' 20 ';assert.equal(dirty(),false);
 state.editing=null;assert.equal(dirty(),false);
 state.editing={cell:{descriptor:{value:null}},value:''};assert.equal(dirty(),false);
 state.editing.value='0';assert.equal(dirty(),true);
});

test('one-click alignment uses exact current channels, ignores blanks and commits a linked pair atomically',()=>{
 const e=editor();let writes=0;let facts={pumps:[{report_row_id:'row',oil:'92#',gross_liters:'11',returned_liters:'1'}],price_tiers:[{report_row_id:'row',oil:'92#',net_liters:'10',report_channels:{cash:'0.1',member:'0.2',bank:'',third_party:null}}],settlements:[{channel_id:'cash',fuel_sales:'123'}]};
 Object.defineProperty(e,'document',{get:()=>facts,set:value=>{facts=value;writes++;}});
 assert.equal(decimalSum(['0.1','0.2']), '0.3');
 assert.equal(decimalSum(['9999999999999.999999999998','0.000000000001']),'9999999999999.999999999999');
 assert.equal(decimalSum([null,'']),null);
 assert.equal(e.alignNet({index:0,report_row_id:'row'}),true);assert.equal(writes,1);
 assert.equal(facts.price_tiers[0].net_liters,'0.3');assert.equal(facts.price_tiers[0].report_aligned_net_liters,'0.3');
 assert.equal(facts.pumps[0].gross_liters,'1.3');assert.equal(facts.pumps[0].returned_liters,'1');
 assert.equal(facts.settlements[0].fuel_sales,'123');assert.equal(facts.price_tiers[0].report_channels.bank,'');
 assert.equal(e.alignNet({index:0}),false);assert.equal(writes,1);
});
test('standalone alignment keeps original pump records and rejects empty, invalid and oversized plans without writes',()=>{
 const e=editor();e.document.pumps=[{oil:'92#',gross_liters:'11',returned_liters:'1'}];
 e.document.price_tiers=[{oil:'92#',report_tier_id:'tier',net_liters:'10',report_channels:{cash:'3',member:'8'}}];
 assert.equal(e.alignNet({index:9,report_tier_id:'tier'}),true);assert.equal(e.document.price_tiers[0].net_liters,'11');
 assert.equal(e.document.pumps[0].gross_liters,'11');
 for(const channels of [{},{cash:'-1'},{cash:'9999999999999',member:'1'}]){
  e.document.price_tiers[0].report_channels=channels;const before=JSON.stringify(e.document);
  assert.equal(e.alignNet({index:0}),false);assert.equal(JSON.stringify(e.document),before);
 }
 e.document.price_tiers[0].report_channels={cash:'0',bank:null};assert.equal(e.alignNet({index:0}),true);assert.equal(e.document.price_tiers[0].net_liters,'0');
 e.readOnly=true;e.document.price_tiers[0].report_channels.cash='1';const before=JSON.stringify(e.document);assert.equal(e.alignNet({index:0}),false);assert.equal(JSON.stringify(e.document),before);
 e.readOnly=false;e.externalBusy=true;assert.equal(e.alignNet({index:0}),false);
});

test('linked alignment cannot invent returns or edit stale identities',()=>{
 const e=editor();e.document.pumps=[{report_row_id:'a',oil:'92#',gross_liters:'11',returned_liters:''}];
 e.document.price_tiers=[{report_row_id:'a',oil:'92#',net_liters:null,report_channels:{cash:'3'}}];
 const before=JSON.stringify(e.document);assert.equal(e.alignNet({index:0,report_row_id:'a'}),false);assert.match(e.error,/回罐/);assert.equal(JSON.stringify(e.document),before);
 assert.equal(e.alignNet({index:0,report_row_id:'removed'}),false);assert.equal(JSON.stringify(e.document),before);
});
