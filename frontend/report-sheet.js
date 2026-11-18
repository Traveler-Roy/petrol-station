import { reportReviewSections } from './report-review-layout.js';
import { paymentReviewRows, paymentDisplay } from './payment-review-layout.js';
import { ReportMergeDialog } from './report-merge-dialog.js';
import { PetrolStationAPI as api } from './api.js';
import { attachOrderSources } from './report-order-merge.js';
import { prepareMerge,mergeRows } from './report-row-merge.js';
import { nextTick } from 'vue';
import { PetrolAppBridge as bridge } from './app-context.js';
import { reportCellStyle } from './report-sheet-style.js';
import { decimalDifference } from './report-number.js';
import { numericCell, validNumericDraft, numericValue, cellEditValue } from './report-cell-input.js';

// A table cell owns only its transient input buffer. Committed edits go directly
// into report-owned fields; source references never share editable row arrays.
export const ReportSheet = {

  components:{ReportMergeDialog},
  emits:['locate-input','edit-state','structure-change','interaction-state'],
  props: { worksheetReview:Boolean, printPreview:Boolean, paymentReview:Boolean, sheets:Array, sheetTabs:Boolean, editor:Object, applyLegacy:Function, resolveLegacyKey:Function, legacyRowAction:Function, legacyChanges:Array, missingLegacyKeys:Array, readOnly:Boolean, busy:Boolean, calculating:Boolean },
  data:()=>({handoverTab:'guns', allGuns:false, oilGroups:{}, fullGroups:{}, mergeLoading:false,mergeSelection:[],mergeScope:'',mergePlan:null,mergeError:'',mergePrevious:[],mergeFocus:null,mergedId:'',activeSheet:'',pendingRow:null,editing:null,error:'',reviewOpen:false,selectedAddress:null,flashed:[],previousValues:null,previousScope:null,flashTimer:null,scrolling:false,pointerActive:false,scrollTimer:null}),
  computed:{
    reviewLayouts(){
      return this.worksheetReview ? Object.fromEntries(this.sheets.map(sheet => [sheet.name, reportReviewSections(sheet)])) : {};
    },
    paymentNote(){
      if (!this.paymentReview) return null;
      return this.sheets[0]?.rows.flatMap(row => row.cells).find(cell => cell.descriptor.fact_target?.field === 'payment_note');
    },
    mergeSheet(){
      const name=this.sheets?.some(s=>s.name===this.activeSheet)?this.activeSheet:this.sheets?.[0]?.name;
      return (this.sheets||[]).find(sheet=>(!this.sheetTabs||sheet.name===name)&&sheet.rows.some(this.mergeable));
    },
    selectedMergeCount(){return this.mergeSheet&&this.mergeScope.startsWith(this.mergeSheet.name+':')?this.mergeSelection.length:0;},
    savedDocument(){return this.editor?.baseline?JSON.parse(this.editor.baseline):null;},
    draftDirty(){return Boolean(this.editing && !this.sameValue(this.editing.cell,this.editing.value,this.editing.cell.descriptor.value));},
    reviewSheets(){return (this.sheets||[]).filter(sheet=>!this.sheetTabs||sheet.name===(this.activeSheet||this.sheets[0]?.name));},
    reviewChanges(){
      return this.reviewSheets.flatMap(sheet=>this.reviewCells(sheet).flatMap(cell=>{
        const derived=this.derived(cell),manual=this.marked(cell,sheet.name);
        if(!derived&&!manual)return [];
        const d=cell.descriptor,original=derived?d.calculated_origin:('edit_origin' in d?d.edit_origin:this.factValue(this.savedDocument,d.fact_target));
        return [{key:sheet.name+':'+cell.address,sheet:sheet.name,cell,kind:derived?'联动':'手动',original,current:d.value,
          label:d.change_label||sheet.name+' '+cell.address,delta:decimalDifference(d.value,original)}];
      }));
    },
    manualCount(){return this.reviewChanges.filter(c=>c.kind==='手动').length;},
    derivedCount(){return this.reviewChanges.filter(c=>c.kind==='联动').length;},
    checkRows(){return this.reviewSheets.flatMap(sheet=>(sheet.checks||[]).filter(check=>check.status==='mismatch').map(check=>({sheet:sheet.name,check})));},
    balanceRows(){return this.reviewSheets.flatMap(sheet=>sheet.rows.filter(row=>row.balance&&row.balance.status!=='balanced').map(row=>({sheet:sheet.name,row})));},
    mismatchCount(){return this.balanceRows.filter(item=>item.row.balance.status==='mismatch').length+this.checkRows.filter(item=>item.check.status==='mismatch').length;},
    incompleteCount(){return this.balanceRows.filter(item=>item.row.balance.status==='incomplete').length+this.checkRows.filter(item=>item.check.status==='incomplete').length;},
    shownChanges(){return this.selectedAddress?this.reviewChanges.filter(c=>c.key===this.selectedAddress):this.reviewChanges;},
  },
  watch:{'editor.document':{flush:'sync',handler(){this.mergeSelection=[];}},sheets:{flush:'post',handler(){this.revealAddedRow();this.flashUpdated();}},
    editing:{flush:'sync',handler(value){this.$emit('edit-state',Boolean(value));}}},
  mounted(){this.flashUpdated();window.addEventListener('pointerup',this.endScrollPointer,true);window.addEventListener('pointercancel',this.endScrollPointer,true);window.addEventListener('blur',this.endScrollPointer);},
  beforeUnmount(){clearTimeout(this.flashTimer);clearTimeout(this.scrollTimer);window.removeEventListener('pointerup',this.endScrollPointer,true);window.removeEventListener('pointercancel',this.endScrollPointer,true);window.removeEventListener('blur',this.endScrollPointer);},
  methods:{
    paymentDisplay,
    cellStyle:reportCellStyle,
    mergeable(row){return ['sales_price_rows','price_tiers'].includes(row.action?.group)&&row.action.index>=0;},
    mergeKey(sheet,group){return sheet.name+':'+group;},
    toggleMerge(sheet,row,event){
      if(!this.commit()){event.target.checked=false;return;}
      const key=this.mergeKey(sheet,row.action.group);
      if(this.mergeScope!==key){this.mergeSelection=[];this.mergeScope=key;}
      this.mergeSelection=event.target.checked?[...new Set([...this.mergeSelection,row.action.index])]:this.mergeSelection.filter(i=>i!==row.action.index);
    },
    async openMerge(sheet,sourceMode=false){
      if(this.readOnly||this.busy||this.calculating||this.mergeLoading||!this.commit())return;
      const group=sheet.rows.find(r=>this.mergeable(r))?.action.group;
      try{
        this.mergeLoading=true;this.error='';
        let indices=[...this.mergeSelection];
        const all=mergeRows(this.editor.document,group);
        if(sourceMode){
          const oils=new Set(indices.map(i=>all[i]?.oil));
          if(oils.size!==1)throw Error('请先勾选同一种油品的一行，再查看来源。');
          indices=all.flatMap((r,i)=>r.oil===all[indices[0]].oil?[i]:[]);
        }
        const scope=this.editor.scope(),fingerprint=JSON.stringify(this.editor.document);
        let plan=prepareMerge(this.editor.document,group,indices,sourceMode);
        this.mergeFocus=document.activeElement;this.mergeError='';
        try{
          const evidence=await api.request(`/api/business-days/${encodeURIComponent(this.editor.businessDate)}/report-order-sources`,{stationName:this.editor.stationName});
          if(scope!==this.editor.scope()||fingerprint!==JSON.stringify(this.editor.document))throw Error('表格或站点已变化，请重新选择。');
          plan=attachOrderSources(this.editor.document,plan,evidence);
        }catch(error){if(sourceMode)throw error;plan.sourceError='来源暂不可用：'+error.message;}
        if(scope!==this.editor.scope()||fingerprint!==JSON.stringify(this.editor.document))throw Error('表格或站点已变化，请重新选择。');
        this.mergePrevious=indices.map(index=>sheet.rows.find(r=>r.action?.group===group&&r.action.index===index)?.cells.find(c=>c.descriptor?.fact_target?.field==='report_previous_volume')?.descriptor.value);
        this.mergePlan={...plan,sourceMode};
      }catch(error){this.error=error.message;}
      finally{this.mergeLoading=false;}
    },
    async closeMerge(){this.mergePlan=null;this.mergeError='';await nextTick();this.mergeFocus?.focus({preventScroll:true});},
    async confirmMerge(price,channels,details){
      if(this.readOnly||this.busy||this.calculating)return;
      const existingIds=new Set(mergeRows(this.editor.document,this.mergePlan.group).map(r=>r.report_tier_id));
      if(!this.editor?.mergeReportRows(this.mergePlan,price,channels,this.mergePrevious,details)){this.mergeError=this.editor?.error||'当前不可合并，请稍后重试。';return;}
      const group=this.mergePlan.group,index=this.mergePlan.indices[0];
      this.mergedId=this.editor.document[group].find(r=>r.report_tier_id?.startsWith('merge-')&&!existingIds.has(r.report_tier_id))?.report_tier_id;
      this.mergeSelection=[];this.$emit('structure-change');await this.closeMerge();
    },
    beginScrollPointer(event){
      if(event.target!==event.currentTarget)return;
      const box=event.currentTarget.getBoundingClientRect();
      if(event.clientX<box.right-18&&event.clientY<box.bottom-18)return;
      this.pointerActive=true;this.reportScroll();
    },
    reportWheel(event){if(event.deltaX||event.shiftKey)this.reportScroll();},
    reportScroll(){
      if(!this.scrolling){this.scrolling=true;this.$emit('interaction-state',true);}
      clearTimeout(this.scrollTimer);
      this.scrollTimer=setTimeout(()=>{
        if(this.pointerActive)return;
        this.scrolling=false;this.$emit('interaction-state',false);
      },140);
    },
    endScrollPointer(){if(this.pointerActive){this.pointerActive=false;this.reportScroll();}},
    reviewCells(sheet){return sheet.rows.flatMap(row=>row.cells);},
    derived(cell){return Boolean(cell.descriptor?.calculation&&(!cell.descriptor.fact_target||cell.descriptor.automatic_default||cell.descriptor.automatic_alignment)&&!this.sameValue(cell,cell.descriptor.value,cell.descriptor.calculated_origin));},
    flashUpdated(){
      const scope=(this.sheets||[]).map(sheet=>sheet.name).join('|');
      const values=Object.fromEntries((this.sheets||[]).flatMap(sheet=>this.reviewCells(sheet).filter(c=>c.descriptor.calculation).map(c=>[sheet.name+':'+c.address,c.descriptor.value])));
      this.flashed=this.previousValues&&this.previousScope===scope?Object.keys(values).filter(key=>key in this.previousValues&&String(values[key]??'')!==String(this.previousValues[key]??'')):[];
      if(this.previousScope!==scope){this.reviewOpen=false;this.selectedAddress=null;}
      this.previousValues=values;this.previousScope=scope;clearTimeout(this.flashTimer);
      this.flashTimer=setTimeout(()=>{this.flashed=[];},1800);
    },
    async openReview(cell,sheet){this.selectedAddress=cell?sheet+':'+cell.address:null;this.reviewOpen=true;await nextTick();this.$el.querySelector('.sheet-review-close')?.focus({preventScroll:true});},
    locateMissing(cell,sheet){const input=cell.descriptor?.missing_inputs?.[0];if(input)this.locateReview(input.sheet||sheet,input.address);},
    async locateReview(sheetName,address){
      this.activeSheet=sheetName;await nextTick();
      const node=[...this.$el.querySelectorAll('[data-address]')].find(el=>el.dataset.address===address&&el.closest('[data-sheet]')?.dataset.sheet===sheetName);
      if(!node){
        const sheet=this.sheets.find(s=>s.name===sheetName);
        const output=sheet?.calculation_inputs?.[address];
        if(output?.calculation?.refs?.length){const ref=output.calculation.refs[0];const [name,addr]=ref.includes('!')?ref.split('!'):[sheetName,ref];return this.locateReview(name,addr);}
        // A print-only heading can be absent from the review layout. Reopening
        // this same report would just request the same missing DOM cell again.
        if (this.worksheetReview && sheet?.rows.some(row=>row.cells.some(cell=>cell.address===address))) return;
        this.$emit('locate-input',{sheet:sheetName,address});return;
      }
      await this.revealScreenCell(node);
      node?.scrollIntoView({block:'center',inline:'center'});node?.focus({preventScroll:true});
    },
    reviewValue(value){return value==null||value===''?'未填':String(value);},
    sameValue(cell,left,right){
      const a=String(left??'').trim(),b=String(right??'').trim();
      if(a===b)return true;
      if(!['money','price','volume','tons','count'].includes(cell.descriptor?.format))return false;
      const normalize=value=>{
        const number=value.replace(/,/g,'');
        if(!/^-?\d+(?:\.\d+)?$/.test(number))return null;
        const [whole,fraction='']=number.split('.');
        const decimals=fraction.replace(/0+$/,'');
        return whole.replace(/^0+(?=\d)/,'')+(decimals?'.'+decimals:'');
      };
      return a!==''&&b!==''&&normalize(a)!==null&&normalize(a)===normalize(b);
    },
    screenSections(sheet){
      if (this.worksheetReview && this.reviewLayouts[sheet.name]) return this.reviewLayouts[sheet.name];
      return !this.printPreview && sheet.screen_sections?.length?sheet.screen_sections:[{key:'whole',label:'',start:1,end:null,columns:sheet.widths.length}];
    },
    sectionRows(sheet,section){
      if (section.rows) return section.rows;
      if (this.paymentReview) return paymentReviewRows(sheet);
      return sheet.rows.filter(row=>row.number>=section.start&&(section.end==null||row.number<=section.end));},
    sectionCells(row,section){
      if (section.rows) return row.cells;
      const column=cell=>cell.column||[...cell.address.match(/^[A-Z]+/)[0]].reduce((value,letter)=>value*26+letter.charCodeAt(0)-64,0);
      return row.cells.filter(cell=>column(cell)<=section.columns).map(cell=>column(cell)+cell.colspan>section.columns+1
        ? {...cell,colspan:section.columns-column(cell)+1}:cell);
    },
    tableStyle(sheet,section){
      const width=44+sheet.widths.slice(0,section.columns).reduce((sum,value)=>sum+value*7+5,0);
      return 'width:'+(sheet.review_layout?.kind==='sales_summary'?`max(100%, ${width}px)`:`${width}px`);
    },
    rowHeight(sheet,row){return row.height*(sheet.review_layout?.kind==='sales_summary'?1.55:1.33)+'px';},
    factRow(document,target,currentRow){
      if(!document)return null;
      if(['report','discount'].includes(target.group))return document;
      const rows=document[target.group]||[];
      if(target.channel_id)return rows.find(row=>row.channel_id===target.channel_id);
      const identity=currentRow?.report_row_id||currentRow?.report_tier_id||currentRow?.event_key;
      if(identity)return rows.find(row=>(row.report_row_id||row.report_tier_id||row.event_key)===identity);
      return target.index!=null?rows[target.index]:rows.find(row=>row.oil===target.oil);
    },
    modified(cell){
      const target=cell.descriptor?.fact_target;
      if(!target||cell.descriptor.automatic_default||cell.descriptor.automatic_alignment)return false;
      const hasOrigin=Object.prototype.hasOwnProperty.call(cell.descriptor,'edit_origin');
      if(hasOrigin){
        const draft=target.group==='legacy'?cell.descriptor.value:this.factValue(this.editor?.document,target);
        const current=draft===undefined?cell.descriptor.value:draft;
        return !this.sameValue(cell,current,cell.descriptor.edit_origin);
      }
      if(target.group==='legacy')return Boolean(this.legacyChanges?.some(change=>change.key===(this.resolveLegacyKey?this.resolveLegacyKey(target.field):target.field)));
      if(!this.savedDocument)return false;
      return !this.sameValue(cell,this.factValue(this.editor?.document,target),this.factValue(this.savedDocument,target,this.factRow(this.editor?.document,target)));
    },
    factValue(document,target,currentRow){
      const row=this.factRow(document,target,currentRow);
      return target.field.startsWith('report_channels.')?row?.report_channels?.[target.field.split('.')[1]]:row?.[target.field];
    },
    marked(cell,sheet){
      if(this.editing?.sheet===sheet&&this.editing.cell.address===cell.address&&this.draftDirty){
        if(Object.prototype.hasOwnProperty.call(cell.descriptor,'edit_origin'))
          return !this.sameValue(cell,this.editing.value,cell.descriptor.edit_origin);
        return true;
      }
      return this.modified(cell);
    },
    markerDescription(cell,sheet){
      if(!this.marked(cell,sheet))return '';
      const target=cell.descriptor.fact_target;
      if(this.editing?.sheet===sheet&&this.editing.cell.address===cell.address&&this.draftDirty)return '本次未保存修改；';
      if(target?.group==='legacy'){
        const key=this.resolveLegacyKey?this.resolveLegacyKey(target.field):target.field;
        return this.legacyChanges?.some(change=>change.key===key)?'本次未保存修改；':'已保存编辑，与系统初始值不同；';
      }
      if(!this.savedDocument)return '已保存编辑，与系统初始值不同；';
      const current=this.factRow(this.editor?.document,target);
      return !this.sameValue(cell,this.factValue(this.editor?.document,target),this.factValue(this.savedDocument,target,current))
        ?'本次未保存修改；':'已保存编辑，与系统初始值不同；';
    },
    sectionVisible(sheet,section){
      if (!this.worksheetReview || !sheet.screen_sections) return true;
      if (section.key === 'tanks' || section.key === 'signatures') return this.handoverTab === 'tanks';
      if (section.key === 'guns') return this.handoverTab === 'guns';
      return this.handoverTab !== 'tanks';
    },
    groupOpen(row){return this.oilGroups[row.oil || row.more || row.groupHeader] ?? row.first;},
    reviewRowVisible(section,row){
      if (section.key === 'guns') return this.allGuns || row.index < 4;
      if (row.more) return this.groupOpen(row);
      if (row.oil) return this.groupOpen(row) && (row.index < 5 || this.fullGroups[row.oil]);
      return true;
    },
    toggleOil(row){
      if (this.commit()) this.oilGroups[row.groupHeader] = !this.groupOpen(row);
    },
    async selectHandover(key){
      if (!this.commit()) return;
      this.handoverTab = key;
      if (key === 'tanks') this.mergeSelection = [];
      await nextTick();
      this.$el.querySelector('[data-section="'+key+'"]')?.scrollIntoView({block:'nearest'});
    },
    async revealScreenCell(node){
      if (!this.worksheetReview) return;
      const section = node.closest('[data-section]')?.dataset.section;
      if (section === 'guns') {
        this.handoverTab = 'guns';
        if (Number(node.closest('tr')?.dataset.index) >= 4) this.allGuns = true;
      }
      if (section === 'prices') this.handoverTab = 'prices';
      if (section === 'tanks' || section === 'signatures') this.handoverTab = 'tanks';
      const oil = node.closest('tr')?.dataset.oil;
      if (oil) { this.oilGroups[oil] = true; this.fullGroups[oil] = true; }
      await nextTick();
    },
    selectedActions(sheet){
      return sheet.rows.filter(row => this.mergeable(row) && this.mergeScope === this.mergeKey(sheet,row.action.group)
        && this.mergeSelection.includes(row.action.index)).map(row => row.action);
    },
    selectAllRows(sheet,event){
      if (!this.commit()) { event.target.checked = false; return; }
      const rows = sheet.rows.filter(this.mergeable);
      if (!rows.length) return;
      this.mergeScope = this.mergeKey(sheet,rows[0].action.group);
      this.mergeSelection = event.target.checked ? rows.map(row => row.action.index) : [];
    },
    addReviewRow(sheet){
      const rows = sheet.rows.filter(row => row.action);
      const selected = this.selectedActions(sheet);
      const action = selected[selected.length - 1] || rows[rows.length - 1]?.action;
      if (action) this.changeRow(action);
    },
    deleteSelected(sheet){
      if (this.readOnly || this.busy || this.calculating || !this.commit()) return;
      const actions = this.selectedActions(sheet).sort((a,b) => b.index-a.index);
      if (!actions.length || actions.some(action => action.remove_disabled)) return;
      if (!window.confirm('删除所选的 '+actions.length+' 行？可用撤销恢复。')) return;
      this.mergeSelection = [];
      this.$emit('structure-change');
      for (const action of actions) this.editor.changeReportRow(action,true);
    },
    selectSheet(name){if(this.commit()){this.activeSheet=name;this.mergeSelection=[];this.mergeScope='';}},
    adoptSalesReference(){if(!this.readOnly&&!this.busy&&this.commit())this.editor?.adoptSalesReference?.();},
    alignment(row){return row.action?.group==='price_tiers'?this.editor?.netAlignment?.(row.action)||{}:{};},
    alignRow(row){
      if(this.readOnly||this.busy||!this.commit())return;
      if(!this.editor?.alignNet?.(row.action)&&this.editor?.error)this.error=this.editor.error;
      else this.error='';
    },
    async revealAddedRow(){
      const pending=this.pendingRow;if(!pending)return;
      if(pending.group==='legacy'){
        if(await this.focusTarget(t=>t.group==='legacy'&&t.field===pending.field))this.pendingRow=null;
        return;
      }
      const index=this.editor?.document?.[pending.group]?.findIndex(row=>(row.report_row_id||row.report_tier_id)===pending.report_row_id);
      if(index>=0 && await this.focusTarget(t=>t.group===pending.group&&t.index===index&&t.field===(pending.field||'oil'))) this.pendingRow=null;
    },
    options(cell){
      const target=cell.descriptor.fact_target;
      if(target?.field==='oil'||target?.group==='legacy'&&target.field.endsWith('.oil')){
        const oils=['92#','95#','0#',String(cell.descriptor.value||'')].filter(Boolean);
        return [...new Set(oils)].map(oil=>[oil,oil]);
      }
      if(target?.group==='_refunds'&&target.field==='channel_id')return [['','请选择'],...(this.editor?.availableChannels||[]).filter(c=>c.kind==='receipt').map(c=>[c.channel_id,c.label])];
      if(target?.field==='manually_confirmed')return [['false','待核对'],['true','已逐笔核对']];
      return target?.field==='scope'?[['detail','明细'],['summary','汇总']]:target?.field==='kind'?[['','待核对'],['price_discount','价差优惠'],['consumption_redemption','消费抵扣'],['other_confirmed','其他已核对优惠']]:null;
    },
    async start(cell,sheet){
      if(this.derived(cell)&&!cell.descriptor.fact_target){this.openReview(cell,sheet);return;}
      if(cell.descriptor?.subtotal&&cell.descriptor.partial&&!cell.descriptor.fact_target){this.locateMissing(cell,sheet);return;}
      if(this.readOnly||this.busy||!cell.descriptor?.fact_target||!this.commit())return;
      this.editing={cell,sheet,value:cellEditValue(cell.descriptor.value,cell.descriptor),composing:false};this.error='';
      await nextTick();this.$el.querySelector('.sheet-cell-input')?.focus({preventScroll:true});
    },
    commit(){
      if(!this.editing)return true;
      if(this.editing.composing)return false;
      if(!this.draftDirty){this.editing=null;this.error='';return true;}
      const descriptor=this.editing.cell.descriptor;
      if(numericCell(descriptor)){
        const value=numericValue(this.editing.value,descriptor);
        if(value===null){this.error='请输入有效数字；可取消本格输入。';return false;}
        this.editing.value=value;
      }
      if(!this.draftDirty){this.editing=null;this.error='';return true;}
      const target=this.editing.cell.descriptor.fact_target;
      const ok=target.group==='legacy'?this.applyLegacy?.(target.field,this.editing.value):this.editor?.applyCell(target,this.editing.value);
      if(!ok){
        this.error=`${this.editing.sheet} ${this.editing.cell.address}：${this.editor?.error||'请先完成当前格输入。'} 可修改当前格，或取消本格输入。`;return false;
      }
      const prefix=this.editing.cell.descriptor.display_prefix||'';
      this.editing.cell.value=prefix?prefix+this.editing.value:(this.editing.value||null);
      this.editing.cell.descriptor.value=this.editing.value||null;
      this.editing.cell.display=prefix+this.editing.value;
      this.editing.cell.descriptor.pending=!prefix&&this.editing.value==='';this.editing=null;this.error='';return true;
    },
    cancel(){if(this.error&&this.editor)this.editor.error='';this.editing=null;this.error='';},
    numericCell,
    beforeCellInput(event,cell){
      if(!numericCell(cell.descriptor)||event.isComposing||!event.cancelable||event.data==null||!event.inputType?.startsWith('insert'))return;
      const input=event.target;
      const next=input.value.slice(0,input.selectionStart)+event.data+input.value.slice(input.selectionEnd);
      if(!validNumericDraft(next,cell.descriptor))event.preventDefault();
    },
    cellInput(event,cell,sheet){
      if(!this.editing || this.editing.sheet!==sheet || this.editing.cell.address!==cell.address ||
        JSON.stringify(this.editing.cell.descriptor.fact_target)!==JSON.stringify(cell.descriptor.fact_target))return;
      // A recalculated preview can replace the descriptor object for the same
      // cell. Keep the active buffer connected to its stable sheet/address.
      this.editing.cell=cell;
      if(event.isComposing||this.editing.composing)return;
      const input=event.target;
      if(numericCell(cell.descriptor)&&!validNumericDraft(input.value,cell.descriptor)){
        const cursor=input.selectionStart;
        input.value=this.editing.value;
        input.setSelectionRange(cursor,cursor);
        return;
      }
      this.editing.value=input.value;
    },
    endCellComposition(event,cell,sheet){
      if(!this.editing)return;
      this.editing.composing=false;this.cellInput(event,cell,sheet);
    },
    commitCellKey(event){if(!event.isComposing&&event.keyCode!==229)this.commit();},
    editKey(event,cell,sheet){if(['Enter',' '].includes(event.key)&&(!this.editing||event.key==='Enter')){event.preventDefault();this.start(cell,sheet);}},
    async changeRow(action,remove=false){
      if(this.readOnly||this.busy||this.calculating||!this.commit())return;
      this.mergeSelection=[];this.$emit('structure-change');
      if(action.group==='legacy-tank'){this.pendingRow=await this.legacyRowAction?.(action,remove)||null;return;}
      this.pendingRow=this.editor?.changeReportRow(action,remove)||null;
    },
    async focusTarget(test){
      await nextTick();
      const nodes=this.$el.querySelectorAll('[data-cell-target]');
      for(const node of nodes){
        const target=JSON.parse(node.dataset.cellTarget);
        const sheet=this.sheets.find(s=>s.name===node.closest('[data-sheet]')?.dataset.sheet);
        const cell=sheet?.rows.flatMap(r=>r.cells).find(c=>c.address===node.dataset.address);
        if(test(target,cell)){this.activeSheet=sheet.name;await nextTick();await this.revealScreenCell(node);node.scrollIntoView({block:'center',inline:'center'});node.focus({preventScroll:true});return true;}
      }
      return false;
    },
    screenText(cell, section){
      if (section.key === 'signatures') return cell.descriptor.value;
      const value = this.text(cell);
      if (section.key === 'tanks' && cell.column === section.water_column) return value;
      if ((this.paymentReview || this.worksheetReview) && numericCell(cell.descriptor)) {
        return paymentDisplay(value, cell.descriptor.format);
      }
      return value;
    },
    text(cell){
      const d=cell.descriptor||{};
      if(d.subtotal&&d.partial&&d.value==null)return '—';
      if(d.pending&&cell.value==null)return '';
      if(cell.value==null)return '';
      return cell.display ?? String(cell.value);
    },
  },
  template:`<section class="report-paper-workspace" :class="{'has-merge-toolbar':mergeSheet && selectedMergeCount}" aria-label="可直接填写的报表主表">
    <div v-if="!printPreview && mergeSheet && selectedMergeCount" class="report-merge-toolbar" role="group" aria-label="价档合并操作栏">
      <span class="merge-toolbar-hint">勾选同一油品的多行</span><strong aria-live="polite">已选 {{selectedMergeCount}} 行</strong>
      <button type="button" :disabled="readOnly||busy||calculating||mergeLoading||selectedMergeCount<2" @click="openMerge(mergeSheet)">合并所选行</button>
      <button type="button" :disabled="readOnly||busy||calculating||mergeLoading||!selectedMergeCount" @click="openMerge(mergeSheet,true)">{{mergeLoading?'正在读取来源…':'查看来源并合并'}}</button>
      <button type="button" :disabled="!selectedMergeCount" @click="mergeSelection=[]">清空选择</button>
    </div>
    <ReportMergeDialog v-if="mergePlan" :plan="mergePlan" :error="mergeError" :busy="busy||calculating||readOnly" @cancel="closeMerge" @confirm="confirmMerge" />
    <p v-if="error" role="alert">{{error}} <button type="button" @click="cancel">取消本格输入</button></p>
    <nav v-if="sheetTabs&&sheets.length>1" class="report-worksheet-switcher" aria-label="销售日报工作表"><button v-for="sheet in sheets" :key="sheet.name" type="button" :disabled="busy" :aria-pressed="(sheets.some(s=>s.name===activeSheet)?activeSheet:sheets[0]?.name)===sheet.name" @click="selectSheet(sheet.name)">{{sheet.name}}</button><slot v-if="worksheetReview && reviewSheets[0]?.review_layout?.kind==='sales_detail'" name="worksheet-tools"></slot></nav>

    <div v-if="!paymentReview && !worksheetReview && !printPreview" class="report-sheet-marker-hint" role="note" aria-label="角标说明">
      <div class="sheet-marker-keys">
        <p><span class="sheet-marker-example sheet-marker-manual" aria-hidden="true"></span><span><strong>红色角标：手动修改</strong>你修改的数值，与系统初始值不同。</span></p>
        <p><span class="sheet-marker-example sheet-marker-auto" aria-hidden="true"></span><span><strong>蓝色角标：自动计算变化</strong>其他格修改后，系统联动算出的变化；点击可查看前后值。</span></p>
      </div>
      <p class="sheet-marker-retention">保存、重新打开后角标仍保留；恢复系统初始值后角标消失。</p>
    </div>
    <div v-if="!worksheetReview && !printPreview && (!paymentReview || mismatchCount || incompleteCount)" class="report-review-summary" role="status"><span>手动修改 {{manualCount}} 格 · 联动变化 {{derivedCount}} 格</span><span v-if="mismatchCount" class="sheet-balance-summary">⚠ {{mismatchCount}} 项差额待核对</span><span v-if="incompleteCount">{{incompleteCount}} 项未填齐</span><button type="button" @click="openReview(null)">查看数据变化</button></div>
    <aside v-if="reviewOpen" class="sheet-review-panel" role="region" aria-label="修改与联动详情" @keydown.esc.stop="reviewOpen=false">
      <div class="sheet-review-actions">
        <button v-if="selectedAddress" class="sheet-review-all" type="button" @click="selectedAddress=null">查看全部变化</button>
        <button type="button" class="sheet-review-close" aria-label="关闭详情" title="关闭" @click="reviewOpen=false">×</button>
      </div>
      <p v-if="!shownChanges.length">当前范围没有数值变化。</p>
      <article v-for="item in shownChanges" :key="item.key" :class="{'sheet-review-derived':item.kind==='联动'}">
        <strong class="sheet-review-label">{{item.kind}} · {{item.label}}</strong><p>系统初始 {{reviewValue(item.original)}} → <strong class="sheet-review-current">当前 {{reviewValue(item.current)}}</strong><span v-if="item.delta!==null" class="sheet-review-delta">（{{item.delta}}）</span></p>
      </article>
    </aside>
    <article v-for="sheet in sheets" v-show="!sheetTabs||(sheets.some(s=>s.name===activeSheet)?activeSheet:sheets[0]?.name)===sheet.name" :key="sheet.name" class="report-paper" :class="{'report-paper--sales':sheet.review_layout?.kind==='sales_summary'}" :data-sheet="sheet.name">

      <nav v-if="worksheetReview && sheet.screen_sections?.some(part=>part.key==='tanks')" class="handover-section-nav" aria-label="交接班核对分区">
        <button v-for="part in sheet.screen_sections" :key="part.key" type="button" :aria-pressed="handoverTab===part.key" @click="selectHandover(part.key)">{{part.label}}</button>
        <slot v-if="handoverTab==='tanks'" name="worksheet-tools"></slot>
      </nav>
      <details v-if="worksheetReview && sheet.checks?.some(check=>check.status==='mismatch')" class="worksheet-differences">
        <summary>{{sheet.checks.filter(check=>check.status==='mismatch').length}} 项差额待核对</summary>
        <button v-for="check in sheet.checks.filter(check=>check.status==='mismatch')" :key="check.address" type="button" @click="locateReview(sheet.name,check.address)">{{check.label}} · {{check.delta}} {{check.unit}}</button>
      </details>
      <div v-for="section in screenSections(sheet)" v-show="sectionVisible(sheet,section)" :key="section.key" class="report-paper-section" :data-section="section.key">
        <div v-if="section.label || section.controls" class="worksheet-section-heading">
          <h3 v-if="section.label" class="report-section-heading">{{section.label}}</h3>
          <button v-if="worksheetReview && section.key==='guns' && section.rows?.length>4" type="button" class="worksheet-expand-guns" :aria-expanded="allGuns" @click="commit() && (allGuns=!allGuns)">{{allGuns ? '收起油枪' : '查看全部 '+section.rows.length+' 把油枪'}}</button>
          <div v-if="section.controls" class="worksheet-row-actions">
            <button type="button" :disabled="readOnly||busy||calculating" @click="addReviewRow(sheet)">新增行</button>
            <button type="button" :disabled="readOnly||busy||calculating||!selectedActions(sheet).length||selectedActions(sheet).some(action=>action.remove_disabled)" @click="deleteSelected(sheet)">删除所选</button>
            <details class="worksheet-rules"><summary>填写规则</summary><p>黄底格可编辑，空白表示未填。红角标为手动修改，蓝角标为联动计算。保存后角标保留，恢复初始值后消失。</p></details>
          </div>
        </div>
        <slot name="section-actions" :section="section" :sheet="sheet"></slot>
        <div class="report-paper-scroll" @pointerdown.capture="beginScrollPointer" @scroll.passive="reportScroll" @wheel.passive="reportWheel"><table class="report-paper-table" :class="{ 'review-grid': paymentReview || (worksheetReview && section.rows) }" :aria-label="section.label||sheet.name" :style="paymentReview ? {width: 'calc(var(--payment-column-width) * ' + section.columns + ')'} : section.rows ? null : tableStyle(sheet,section)">
        <colgroup><col v-if="!paymentReview && !printPreview && (!section.rows || section.controls)" class="sheet-row-controls"/><col v-for="(width,index) in sheet.widths.slice(0,section.columns)" :key="index" :style="paymentReview || section.rows ? null : 'width:'+(width*7+5)+'px;min-width:'+(width*7+5)+'px'"/></colgroup>
        <thead v-if="section.headers">
          <tr v-for="(band,i) in section.headers" :key="i">
            <th v-if="section.controls && i===0" :rowspan="section.headers.length" class="worksheet-select">
              <input type="checkbox" aria-label="全选价档明细行" :disabled="readOnly||busy||calculating||!sheet.rows.some(mergeable)" :checked="sheet.rows.some(mergeable) && selectedActions(sheet).length===sheet.rows.filter(mergeable).length" @change="selectAllRows(sheet,$event)" />
            </th>
            <th v-for="(head,col) in band" :key="col" :colspan="head.colspan" :rowspan="head.rowspan">{{head.label}}</th>
          </tr>
        </thead>
        <tbody><tr v-for="row in sectionRows(sheet,section)" :key="row.key || row.number" v-show="!section.rows || reviewRowVisible(section,row)" :data-oil="row.oil" :data-index="row.index" :class="{'worksheet-total':row.total,'worksheet-group':row.groupHeader,'sheet-merged-row':row.action?.report_tier_id===mergedId,'sheet-selected-row':mergeScope===mergeKey(sheet,row.action?.group)&&mergeSelection.includes(row.action?.index)}" :data-row="row.number" :data-review-role="row.review_role" :style="paymentReview || section.rows ? null : 'height:'+rowHeight(sheet,row)">
          <td v-if="row.groupHeader || row.more" :colspan="row.groupHeader && row.cells.length ? 2 : section.columns+1">
            <button v-if="row.groupHeader" type="button" :aria-expanded="Boolean(groupOpen(row))" @click="toggleOil(row)">{{row.groupHeader}}</button>
            <button v-else type="button" :aria-expanded="Boolean(fullGroups[row.more])" @click="commit() && (fullGroups[row.more]=!fullGroups[row.more])">{{fullGroups[row.more] ? '收起明细' : '查看更多明细'}}</button>
          </td>
          <th v-else-if="!paymentReview && !printPreview && (!section.rows || section.controls)" class="sheet-row-controls"><input v-if="mergeable(row)" type="checkbox" :aria-label="'选择第'+(row.action.index+1)+'行合并'" :disabled="readOnly||busy||calculating" :checked="mergeScope===mergeKey(sheet,row.action.group)&&mergeSelection.includes(row.action.index)" @change="toggleMerge(sheet,row,$event)" /><template v-if="row.action && !section.controls"><button :disabled="readOnly||busy||calculating" type="button" :aria-label="'新增'+row.action.label" @click="changeRow(row.action)">＋</button><button v-if="row.action.index>=0" :disabled="readOnly||busy||calculating||row.action.remove_disabled" :title="row.action.remove_disabled?'含回罐的原价档；请先在今日工作调整回罐':''" type="button" :aria-label="'删除第'+(row.action.index+1)+'行'+row.action.label" @click="changeRow(row.action,true)">−</button></template></th>
          <td v-for="cell in sectionCells(row,section)" :key="cell.address" :rowspan="section.rows ? 1 : cell.rowspan" :colspan="row.groupHeader ? section.columns-1 : section.rows ? 1 : cell.colspan" :style="paymentReview || section.rows ? null : cellStyle(cell.style)"
            :class="{'review-number':worksheetReview && numericCell(cell.descriptor),'sheet-required-missing':missingLegacyKeys?.includes(cell.descriptor.fact_target?.group==='legacy'?cell.descriptor.fact_target.field:null),'sheet-editable':cell.descriptor.fact_target&&!readOnly,'sheet-note':cell.descriptor.multiline,'sheet-modified':marked(cell,sheet.name),'sheet-derived':derived(cell),'sheet-calculation-flash':flashed.includes(sheet.name+':'+cell.address),'sheet-unbalanced':row.balance?.status==='mismatch'&&cell.address===row.balance?.net_address,'sheet-editing':editing?.sheet===sheet.name&&editing?.cell.address===cell.address}"
            :role="paymentReview && ['heading','channels'].includes(row.review_role) ? 'columnheader' : null" :data-channel-heading="cell.channelHeading || null" :data-address="cell.address" :data-cell-target="cell.descriptor.fact_target?JSON.stringify(cell.descriptor.fact_target):null"
            :tabindex="cell.descriptor.fact_target||derived(cell)||cell.descriptor.partial?0:null" :title="(derived(cell)?'计算联动；初始 '+reviewValue(cell.descriptor.calculated_origin)+' → 当前 '+reviewValue(cell.descriptor.value)+'；点击查看变化；':markerDescription(cell,sheet.name))+(cell.descriptor.source||'')+(cell.descriptor.placeholder?'；'+cell.descriptor.placeholder:'')+(cell.descriptor.display_note?'；'+cell.descriptor.display_note:'')+(cell.descriptor.fact_target?'；点击原格修改':'；只读')"
            @click="start(cell,sheet.name)" @keydown="editKey($event,cell,sheet.name)">
            <span v-if="section.key==='details' && cell.column===section.trafficColumn" class="worksheet-count-label">车流量（辆）</span>
            <span v-if="section.key==='signatures'" class="worksheet-sign-label">{{cell.descriptor.display_prefix}}</span>
            <small v-if="section.key==='recharge' && section.amountLabels?.[cell.column]">{{section.amountLabels[cell.column]}}</small>
            <select v-if="editing?.sheet===sheet.name&&editing?.cell.address===cell.address&&options(cell)" class="sheet-cell-input" v-model="editing.value" :aria-label="sheet.name+' '+cell.address" @click.stop @change="commit" @keydown.stop @keydown.esc.prevent="cancel" @blur="commit"><option v-for="option in options(cell)" :value="option[0]" :key="option[0]">{{option[1]}}</option></select>
            <textarea v-else-if="editing?.sheet===sheet.name&&editing?.cell.address===cell.address&&cell.descriptor.multiline" class="sheet-cell-input sheet-note-input" v-model="editing.value" :aria-label="sheet.name+' '+cell.address" :placeholder="cell.descriptor.placeholder" @click.stop @keydown.stop @keydown.ctrl.enter.prevent="commit" @keydown.esc.prevent="cancel" @blur="commit"></textarea>
            <input v-else-if="editing?.sheet===sheet.name&&editing?.cell.address===cell.address" class="sheet-cell-input" :value="editing.value" :inputmode="numericCell(cell.descriptor)?(cell.descriptor.format==='count'?'numeric':'decimal'):null" :aria-label="sheet.name+' '+cell.address" :maxlength="cell.descriptor.max_length||null" @beforeinput="beforeCellInput($event,cell)" @input="cellInput($event,cell,sheet.name)" @compositionstart="editing.composing=true" @compositionend="endCellComposition($event,cell,sheet.name)" @click.stop @keydown.stop @keydown.enter.prevent="commitCellKey($event)" @keydown.esc.prevent="cancel" @blur="commit" />
            <span v-else-if="cell.descriptor.multiline&&!text(cell)" class="sheet-note-placeholder">{{cell.descriptor.placeholder}}</span>
            <span v-else class="sheet-cell-value">{{screenText(cell,section)}}</span>
            <button v-if="cell.descriptor.subtotal&&cell.descriptor.partial" type="button" class="sheet-subtotal-note" :aria-label="cell.descriptor.change_label+'：'+cell.descriptor.display_note+'，定位未填项'" @click.stop="locateMissing(cell,sheet.name)">{{cell.descriptor.display_note}}</button>
            <button v-if="row.balance?.status==='mismatch'&&cell.address===row.balance?.net_address" type="button" class="sheet-balance-indicator" :aria-label="row.balance.message" :title="row.balance.message" @click.stop="locateReview(sheet.name,cell.address)">!</button>
            <button v-if="cell.address===row.balance?.net_address&&alignment(row).changed" type="button" class="sheet-net-align" :disabled="readOnly||busy||!!alignment(row).error" :aria-label="'对齐第'+(row.action.index+1)+'个价档净销量'" :title="alignment(row).error||'按已填渠道合计对齐为 '+alignment(row).net+' 升；本行走字按净销量加回罐同步计算'" @click.stop="alignRow(row)">对齐净销量</button>
          </td>
        </tr></tbody>
      </table></div></div>
      <template v-if="paymentReview">
        <div class="payment-scroll-tools">
          <button type="button" @click="$el.querySelector('.report-paper-scroll').scrollBy({left:-360})">向左查看</button>
          <button type="button" @click="$el.querySelector('.report-paper-scroll').scrollBy({left:360})">向右查看更多渠道</button>
        </div>
        <div class="payment-note-row">
          <strong>备注（选填）</strong>
          <div v-if="paymentNote" class="payment-note-field" :data-address="paymentNote.address" :data-cell-target="JSON.stringify(paymentNote.descriptor.fact_target)">
            <textarea v-if="editing?.cell.address===paymentNote.address" class="sheet-cell-input" v-model="editing.value" aria-label="整表备注" :maxlength="paymentNote.descriptor.max_length" @blur="commit" @keydown.esc.stop.prevent="cancel" @keydown.ctrl.enter.prevent="commit"></textarea>
            <button v-else type="button" aria-label="编辑整表备注" :class="{'has-value':text(paymentNote),'note-modified':marked(paymentNote,sheet.name)}" :disabled="busy || readOnly" @click="start(paymentNote,sheet.name)">{{text(paymentNote) || '请输入备注内容'}}</button>
          </div>
          <details class="payment-rules">
            <summary>填写规则</summary>
            <div><p>黄底格可编辑，空白表示未填，实际为零请填 0。非油品销售应收金额按本行收款分项汇总。</p>
            <p>红色角标表示手动修改，蓝色角标表示联动计算。保存后角标保留，恢复初始值后消失。</p></div>
          </details>
        </div>
      </template>
      <p v-else-if="!worksheetReview" class="sheet-print-note">{{sheet.editing_only ? sheet.name+' · 仅供补录核对，不进入下载文件' : sheet.name+' · 与下载主表共用布局 · 打印范围 '+sheet.print_area}}</p>
    </article>

  </section>`,
};
