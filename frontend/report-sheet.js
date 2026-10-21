import { nextTick } from 'vue';

// A table cell owns only its transient input buffer. Committed edits go directly
// into FinancialFactEditor's one document; there is no second form/draft store.
export const ReportSheet = {
  props: { sheets:Array, sheetTabs:Boolean, editor:Object, applyLegacy:Function, resolveLegacyKey:Function, legacyRowAction:Function, legacyChanges:Array, readOnly:Boolean, busy:Boolean },
  data:()=>({activeSheet:'',pendingRow:null,editing:null,error:''}),
  computed:{
    savedDocument(){return this.editor?.baseline?JSON.parse(this.editor.baseline):null;},
    draftDirty(){return Boolean(this.editing && !this.sameValue(this.editing.cell,this.editing.value,this.editing.cell.descriptor.value));},
  },
  watch:{sheets:{flush:'post',handler(){this.revealAddedRow();}}},
  methods:{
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
      return sheet.screen_sections?.length?sheet.screen_sections:[{key:'whole',label:'',start:1,end:null,columns:sheet.widths.length}];
    },
    sectionRows(sheet,section){return sheet.rows.filter(row=>row.number>=section.start&&(section.end==null||row.number<=section.end));},
    sectionCells(row,section){
      const column=cell=>cell.column||[...cell.address.match(/^[A-Z]+/)[0]].reduce((value,letter)=>value*26+letter.charCodeAt(0)-64,0);
      return row.cells.filter(cell=>column(cell)<=section.columns).map(cell=>column(cell)+cell.colspan>section.columns+1
        ? {...cell,colspan:section.columns-column(cell)+1}:cell);
    },
    tableStyle(sheet,section){
      const width=44+sheet.widths.slice(0,section.columns).reduce((sum,value)=>sum+value*7+5,0);
      return {width:sheet.name==='销售快报'?`max(100%, ${width}px)`:`${width}px`};
    },
    rowHeight(sheet,row){return row.height*(sheet.name==='销售快报'?1.55:1.33)+'px';},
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
      if(!target)return false;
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
    selectSheet(name){if(this.commit())this.activeSheet=name;},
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
      if(target?.group==='_refunds'&&target.field==='channel_id')return [['','请选择'],...(this.editor?.availableChannels||[]).filter(c=>c.kind==='receipt').map(c=>[c.channel_id,c.label])];
      if(target?.field==='manually_confirmed')return [['false','待核对'],['true','已逐笔核对']];
      return target?.field==='scope'?[['detail','明细'],['summary','汇总']]:target?.field==='kind'?[['','待核对'],['price_discount','价差优惠'],['consumption_redemption','消费抵扣'],['other_confirmed','其他已核对优惠']]:null;
    },
    async start(cell,sheet){
      if(this.readOnly||this.busy||!cell.descriptor?.fact_target||!this.commit())return;
      this.editing={cell,sheet,value:String(cell.descriptor.value??'')};this.error='';
      await nextTick();this.$el.querySelector('.sheet-cell-input')?.focus({preventScroll:true});
    },
    commit(){
      if(!this.editing)return true;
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
    editKey(event,cell,sheet){if(event.key==='Enter'){event.preventDefault();this.start(cell,sheet);}},
    async changeRow(action,remove=false){
      if(this.readOnly||this.busy||!this.commit())return;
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
        if(test(target,cell)){this.activeSheet=sheet.name;await nextTick();node.scrollIntoView({block:'center',inline:'center'});node.focus({preventScroll:true});return true;}
      }
      return false;
    },
    text(cell){
      const d=cell.descriptor||{};
      if(d.pending&&cell.value==null)return '';
      if(cell.value==null)return '';
      return cell.display ?? String(cell.value);
    },
  },
  template:`<section class="report-paper-workspace" aria-label="可直接填写的报表主表">
    <p v-if="error" role="alert">{{error}} <button type="button" @click="cancel">取消本格输入</button></p>
    <nav v-if="sheetTabs&&sheets.length>1" class="report-worksheet-switcher" aria-label="销售日报工作表"><button v-for="sheet in sheets" :key="sheet.name" type="button" :disabled="busy" :aria-pressed="(sheets.some(s=>s.name===activeSheet)?activeSheet:sheets[0]?.name)===sheet.name" @click="selectSheet(sheet.name)">{{sheet.name}}</button></nav>
    <p class="report-sheet-marker-hint">红色角标表示数值与系统初始输出不同；保存、重新打开后仍会保留，改回初始值后消失。</p>
    <article v-for="sheet in sheets" v-show="!sheetTabs||(sheets.some(s=>s.name===activeSheet)?activeSheet:sheets[0]?.name)===sheet.name" :key="sheet.name" class="report-paper" :class="{'report-paper--sales':sheet.name==='销售快报'}" :data-sheet="sheet.name">
      <div v-for="section in screenSections(sheet)" :key="section.key" class="report-paper-section" :data-section="section.key">
        <h3 v-if="section.label" class="report-section-heading">{{section.label}}</h3>
        <div class="report-paper-scroll"><table class="report-paper-table" :aria-label="section.label||sheet.name" :style="tableStyle(sheet,section)">
        <colgroup><col class="sheet-row-controls"/><col v-for="(width,index) in sheet.widths.slice(0,section.columns)" :key="index" :style="{width:(width*7+5)+'px',minWidth:(width*7+5)+'px'}"/></colgroup>
        <tbody><tr v-for="row in sectionRows(sheet,section)" :key="row.number" :style="{height:rowHeight(sheet,row)}">
          <th class="sheet-row-controls"><template v-if="row.action"><button :disabled="readOnly||busy" type="button" :aria-label="'新增'+row.action.label" @click="changeRow(row.action)">＋</button><button v-if="row.action.index>=0" :disabled="readOnly||busy" type="button" :aria-label="'删除第'+(row.action.index+1)+'行'+row.action.label" @click="changeRow(row.action,true)">−</button></template></th>
          <td v-for="cell in sectionCells(row,section)" :key="cell.address" :rowspan="cell.rowspan" :colspan="cell.colspan" :style="cell.style"
            :class="{'sheet-editable':cell.descriptor.fact_target&&!readOnly,'sheet-note':cell.descriptor.multiline,'sheet-modified':marked(cell,sheet.name),'sheet-editing':editing?.sheet===sheet.name&&editing?.cell.address===cell.address}"
            :data-address="cell.address" :data-cell-target="cell.descriptor.fact_target?JSON.stringify(cell.descriptor.fact_target):null"
            :tabindex="cell.descriptor.fact_target?0:null" :title="markerDescription(cell,sheet.name)+(cell.descriptor.source||'')+(cell.descriptor.placeholder?'；'+cell.descriptor.placeholder:'')+(cell.descriptor.display_note?'；'+cell.descriptor.display_note:'')+(cell.descriptor.fact_target?'；点击原格修改':'；只读')"
            @click="start(cell,sheet.name)" @keydown="editKey($event,cell,sheet.name)">
            <select v-if="editing?.sheet===sheet.name&&editing?.cell.address===cell.address&&options(cell)" class="sheet-cell-input" v-model="editing.value" :aria-label="sheet.name+' '+cell.address" @click.stop @change="commit" @keydown.stop @keydown.esc.prevent="cancel" @blur="commit"><option v-for="option in options(cell)" :value="option[0]" :key="option[0]">{{option[1]}}</option></select>
            <textarea v-else-if="editing?.sheet===sheet.name&&editing?.cell.address===cell.address&&cell.descriptor.multiline" class="sheet-cell-input sheet-note-input" v-model="editing.value" :aria-label="sheet.name+' '+cell.address" :placeholder="cell.descriptor.placeholder" @click.stop @keydown.stop @keydown.ctrl.enter.prevent="commit" @keydown.esc.prevent="cancel" @blur="commit"></textarea>
            <input v-else-if="editing?.sheet===sheet.name&&editing?.cell.address===cell.address" class="sheet-cell-input" v-model="editing.value" :aria-label="sheet.name+' '+cell.address" :maxlength="cell.descriptor.max_length||null" @click.stop @keydown.stop @keydown.enter.prevent="commit" @keydown.esc.prevent="cancel" @blur="commit" />
            <span v-else-if="cell.descriptor.multiline&&!text(cell)" class="sheet-note-placeholder">{{cell.descriptor.placeholder}}</span>
            <template v-else>{{text(cell)}}</template>
          </td>
        </tr></tbody>
      </table></div></div>
      <p class="sheet-print-note">{{sheet.editing_only ? sheet.name+' · 仅供补录核对，不进入下载文件' : sheet.name+' · 与下载主表共用布局 · 打印范围 '+sheet.print_area}}</p>
    </article>

  </section>`,
};
