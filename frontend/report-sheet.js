import { nextTick } from 'vue';
import { decimalDifference } from './report-number.js';

// A table cell owns only its transient input buffer. Committed edits go directly
// into FinancialFactEditor's one document; there is no second form/draft store.
export const ReportSheet = {
  emits:['locate-input'],
  props: { sheets:Array, sheetTabs:Boolean, editor:Object, applyLegacy:Function, resolveLegacyKey:Function, legacyRowAction:Function, legacyChanges:Array, readOnly:Boolean, busy:Boolean },
  data:()=>({activeSheet:'',pendingRow:null,editing:null,error:'',reviewOpen:false,selectedAddress:null,flashed:[],previousValues:null,previousScope:null,flashTimer:null}),
  computed:{
    savedDocument(){return this.editor?.baseline?JSON.parse(this.editor.baseline):null;},
    draftDirty(){return Boolean(this.editing && !this.sameValue(this.editing.cell,this.editing.value,this.editing.cell.descriptor.value));},
    reviewSheets(){return (this.sheets||[]).filter(sheet=>!this.sheetTabs||sheet.name===(this.activeSheet||this.sheets[0]?.name));},
    reviewChanges(){
      return this.reviewSheets.flatMap(sheet=>this.reviewCells(sheet).flatMap(cell=>{
        const derived=this.derived(cell),manual=this.marked(cell,sheet.name),partial=cell.descriptor?.subtotal&&cell.descriptor.partial;
        if(!derived&&!manual&&!partial)return [];
        const d=cell.descriptor,original=(derived||partial)?d.calculated_origin:('edit_origin' in d?d.edit_origin:this.factValue(this.savedDocument,d.fact_target));
        return [{key:sheet.name+':'+cell.address,sheet:sheet.name,cell,kind:derived?'联动':manual?'手动':'小计',original,current:d.value,
          label:d.change_label||sheet.name+' '+cell.address,delta:decimalDifference(d.value,original)}];
      }));
    },
    manualCount(){return this.reviewChanges.filter(c=>c.kind==='手动').length;},
    derivedCount(){return this.reviewChanges.filter(c=>c.kind==='联动').length;},
    checkRows(){return this.reviewSheets.flatMap(sheet=>(sheet.checks||[]).filter(check=>check.status!=='balanced').map(check=>({sheet:sheet.name,check})));},
    balanceRows(){return this.reviewSheets.flatMap(sheet=>sheet.rows.filter(row=>row.balance&&row.balance.status!=='balanced').map(row=>({sheet:sheet.name,row})));},
    mismatchCount(){return this.balanceRows.filter(item=>item.row.balance.status==='mismatch').length+this.checkRows.filter(item=>item.check.status==='mismatch').length;},
    incompleteCount(){return this.balanceRows.filter(item=>item.row.balance.status==='incomplete').length+this.checkRows.filter(item=>item.check.status==='incomplete').length;},
    shownChanges(){return this.selectedAddress?this.reviewChanges.filter(c=>c.key===this.selectedAddress):this.reviewChanges;},
  },
  watch:{sheets:{flush:'post',handler(){this.revealAddedRow();this.flashUpdated();}}},
  mounted(){this.flashUpdated();},
  beforeUnmount(){clearTimeout(this.flashTimer);},
  methods:{
    reviewCells(sheet){return [...sheet.rows.flatMap(row=>row.cells),...(sheet.review_outputs||[]).map(address=>({address,descriptor:sheet.calculation_inputs[address]}))];},
    sectionOutputs(sheet,section){return this.reviewCells(sheet).filter(cell=>cell.descriptor.review_output&&cell.descriptor.section===section.key);},
    derived(cell){return Boolean(cell.descriptor?.calculation&&(!cell.descriptor.fact_target||cell.descriptor.automatic_default)&&!this.sameValue(cell,cell.descriptor.value,cell.descriptor.calculated_origin));},
    flashUpdated(){
      const scope=(this.sheets||[]).map(sheet=>sheet.name).join('|');
      const values=Object.fromEntries((this.sheets||[]).flatMap(sheet=>this.reviewCells(sheet).filter(c=>c.descriptor.calculation).map(c=>[sheet.name+':'+c.address,c.descriptor.value])));
      this.flashed=this.previousValues&&this.previousScope===scope?Object.keys(values).filter(key=>key in this.previousValues&&String(values[key]??'')!==String(this.previousValues[key]??'')):[];
      if(this.previousScope!==scope){this.reviewOpen=false;this.selectedAddress=null;}
      this.previousValues=values;this.previousScope=scope;clearTimeout(this.flashTimer);
      this.flashTimer=setTimeout(()=>{this.flashed=[];},1800);
    },
    async openReview(cell,sheet){this.selectedAddress=cell?sheet+':'+cell.address:null;this.reviewOpen=true;await nextTick();this.$el.querySelector('.sheet-review-close')?.focus({preventScroll:true});},
    async locateReview(sheetName,address){
      this.activeSheet=sheetName;await nextTick();
      const node=[...this.$el.querySelectorAll('[data-address]')].find(el=>el.dataset.address===address&&el.closest('[data-sheet]')?.dataset.sheet===sheetName);
      if(!node){
        const sheet=this.sheets.find(s=>s.name===sheetName);
        const output=sheet?.calculation_inputs?.[address];
        if(output?.calculation?.refs?.length){const ref=output.calculation.refs[0];const [name,addr]=ref.includes('!')?ref.split('!'):[sheetName,ref];return this.locateReview(name,addr);}
        this.$emit('locate-input',{sheet:sheetName,address});return;
      }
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
      if(!target||cell.descriptor.automatic_default)return false;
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
      if((this.derived(cell)&&!cell.descriptor.fact_target)||(cell.descriptor?.subtotal&&cell.descriptor.partial&&!cell.descriptor.fact_target)){this.openReview(cell,sheet);return;}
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
    editKey(event,cell,sheet){if(['Enter',' '].includes(event.key)&&(!this.editing||event.key==='Enter')){event.preventDefault();this.start(cell,sheet);}},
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
      if(d.subtotal&&d.partial&&d.value==null)return '—';
      if(d.pending&&cell.value==null)return '';
      if(cell.value==null)return '';
      return cell.display ?? String(cell.value);
    },
  },
  template:`<section class="report-paper-workspace" aria-label="可直接填写的报表主表">
    <p v-if="error" role="alert">{{error}} <button type="button" @click="cancel">取消本格输入</button></p>
    <nav v-if="sheetTabs&&sheets.length>1" class="report-worksheet-switcher" aria-label="销售日报工作表"><button v-for="sheet in sheets" :key="sheet.name" type="button" :disabled="busy" :aria-pressed="(sheets.some(s=>s.name===activeSheet)?activeSheet:sheets[0]?.name)===sheet.name" @click="selectSheet(sheet.name)">{{sheet.name}}</button></nav>
    <p class="report-sheet-marker-hint">红色角标：手动修改。蓝色角标：计算联动。与系统初始结果不同的标记在保存、重新打开后保留；改回初始结果后消失。</p>
    <div class="report-review-summary" role="status"><span>手动修改 {{manualCount}} 格 · 联动变化 {{derivedCount}} 格</span><span v-if="mismatchCount" class="sheet-balance-summary">⚠ {{mismatchCount}} 项差额待核对</span><span v-if="incompleteCount">{{incompleteCount}} 项未填齐</span><button type="button" @click="openReview(null)">查看变化与核对</button></div>
    <aside v-if="reviewOpen" class="sheet-review-panel" role="region" aria-label="修改与联动详情" @keydown.esc.stop="reviewOpen=false">
      <header><strong>修改与联动详情</strong><button type="button" class="sheet-review-close" @click="reviewOpen=false">关闭详情</button></header>
      <button v-if="selectedAddress" type="button" @click="selectedAddress=null">查看全部变化</button>
      <p v-if="!shownChanges.length">当前范围没有数值变化。</p>
      <article v-for="item in shownChanges" :key="item.key" :class="{'sheet-review-derived':item.kind==='联动','sheet-review-balance':item.cell.descriptor.partial}">
        <strong>{{item.kind}} · {{item.label}}</strong><p>系统初始 {{reviewValue(item.original)}} → 当前 {{reviewValue(item.current)}}<span v-if="item.delta!==null">（{{item.delta}}）</span></p>
        <p v-if="item.kind==='联动'">{{item.cell.descriptor.source}}</p>
        <p v-if="item.cell.descriptor.subtotal&&item.cell.descriptor.partial" class="sheet-partial-explanation">{{item.cell.descriptor.display_note}}。缺项未计入，当前数值仅供核对。</p>
        <ul v-if="item.cell.descriptor.missing_inputs?.length"><li v-for="input in item.cell.descriptor.missing_inputs" :key="input.address"><button type="button" @click="locateReview(input.sheet||item.sheet,input.address)">定位待补齐：{{input.label}}（{{input.address}}）</button></li></ul>
        <details v-if="item.cell.descriptor.calculation_sources?.length"><summary>计算依据</summary><ul><li v-for="source in item.cell.descriptor.calculation_sources" :key="source.address">{{source.label}}：{{reviewValue(source.value)}}</li></ul></details>
        <button type="button" @click="locateReview(item.sheet,item.cell.address)">定位单元格 {{item.cell.address}}</button>
      </article>
      <article v-for="item in checkRows" :key="item.sheet+item.check.label" class="sheet-review-balance"><strong>{{item.check.label}}</strong><p>{{item.check.message}}</p><button type="button" @click="locateReview(item.sheet,item.check.address)">定位核对位置</button></article>
      <article v-for="item in balanceRows" :key="item.sheet+item.row.number" class="sheet-review-balance"><strong>{{item.row.balance.status==='mismatch'?'⚠ 渠道不平衡':'渠道未填齐'}}</strong><p>{{item.row.balance.message}}</p><button type="button" @click="locateReview(item.sheet,'D'+item.row.number)">定位第 {{item.row.action.index+1}} 个价档</button></article>
    </aside>
    <article v-for="sheet in sheets" v-show="!sheetTabs||(sheets.some(s=>s.name===activeSheet)?activeSheet:sheets[0]?.name)===sheet.name" :key="sheet.name" class="report-paper" :class="{'report-paper--sales':sheet.name==='销售快报'}" :data-sheet="sheet.name">
      <div v-for="section in screenSections(sheet)" :key="section.key" class="report-paper-section" :data-section="section.key">
        <h3 v-if="section.label" class="report-section-heading">{{section.label}}</h3>
        <div v-if="sectionOutputs(sheet,section).length" class="report-section-totals" aria-label="分区汇总核对"><button v-for="cell in sectionOutputs(sheet,section)" :key="cell.address" type="button" :class="{'sheet-derived':derived(cell),'sheet-calculation-flash':flashed.includes(sheet.name+':'+cell.address)}" :data-summary-address="cell.address" @click="openReview(cell,sheet.name)"><span>{{cell.descriptor.change_label}}</span><strong>{{reviewValue(cell.descriptor.value)}} 升</strong><small v-if="cell.descriptor.partial">{{cell.descriptor.display_note}}</small></button></div>
        <div class="report-paper-scroll"><table class="report-paper-table" :aria-label="section.label||sheet.name" :style="tableStyle(sheet,section)">
        <colgroup><col class="sheet-row-controls"/><col v-for="(width,index) in sheet.widths.slice(0,section.columns)" :key="index" :style="{width:(width*7+5)+'px',minWidth:(width*7+5)+'px'}"/></colgroup>
        <tbody><tr v-for="row in sectionRows(sheet,section)" :key="row.number" :style="{height:rowHeight(sheet,row)}">
          <th class="sheet-row-controls"><template v-if="row.action"><button :disabled="readOnly||busy" type="button" :aria-label="'新增'+row.action.label" @click="changeRow(row.action)">＋</button><button v-if="row.action.index>=0" :disabled="readOnly||busy||row.action.remove_disabled" :title="row.action.remove_disabled?'含回罐的原价档；请先在今日工作调整回罐':''" type="button" :aria-label="'删除第'+(row.action.index+1)+'行'+row.action.label" @click="changeRow(row.action,true)">−</button></template></th>
          <td v-for="cell in sectionCells(row,section)" :key="cell.address" :rowspan="cell.rowspan" :colspan="cell.colspan" :style="cell.style"
            :class="{'sheet-editable':cell.descriptor.fact_target&&!readOnly,'sheet-note':cell.descriptor.multiline,'sheet-modified':marked(cell,sheet.name),'sheet-derived':derived(cell),'sheet-calculation-flash':flashed.includes(sheet.name+':'+cell.address),'sheet-unbalanced':row.balance?.status==='mismatch'&&cell.address==='D'+row.number,'sheet-editing':editing?.sheet===sheet.name&&editing?.cell.address===cell.address}"
            :data-address="cell.address" :data-cell-target="cell.descriptor.fact_target?JSON.stringify(cell.descriptor.fact_target):null"
            :tabindex="cell.descriptor.fact_target||derived(cell)||cell.descriptor.partial?0:null" :title="(derived(cell)?'计算联动；初始 '+reviewValue(cell.descriptor.calculated_origin)+' → 当前 '+reviewValue(cell.descriptor.value)+'；点击查看依据；':markerDescription(cell,sheet.name))+(cell.descriptor.source||'')+(cell.descriptor.placeholder?'；'+cell.descriptor.placeholder:'')+(cell.descriptor.display_note?'；'+cell.descriptor.display_note:'')+(cell.descriptor.fact_target?'；点击原格修改':'；只读')"
            @click="start(cell,sheet.name)" @keydown="editKey($event,cell,sheet.name)">
            <select v-if="editing?.sheet===sheet.name&&editing?.cell.address===cell.address&&options(cell)" class="sheet-cell-input" v-model="editing.value" :aria-label="sheet.name+' '+cell.address" @click.stop @change="commit" @keydown.stop @keydown.esc.prevent="cancel" @blur="commit"><option v-for="option in options(cell)" :value="option[0]" :key="option[0]">{{option[1]}}</option></select>
            <textarea v-else-if="editing?.sheet===sheet.name&&editing?.cell.address===cell.address&&cell.descriptor.multiline" class="sheet-cell-input sheet-note-input" v-model="editing.value" :aria-label="sheet.name+' '+cell.address" :placeholder="cell.descriptor.placeholder" @click.stop @keydown.stop @keydown.ctrl.enter.prevent="commit" @keydown.esc.prevent="cancel" @blur="commit"></textarea>
            <input v-else-if="editing?.sheet===sheet.name&&editing?.cell.address===cell.address" class="sheet-cell-input" v-model="editing.value" :aria-label="sheet.name+' '+cell.address" :maxlength="cell.descriptor.max_length||null" @click.stop @keydown.stop @keydown.enter.prevent="commit" @keydown.esc.prevent="cancel" @blur="commit" />
            <span v-else-if="cell.descriptor.multiline&&!text(cell)" class="sheet-note-placeholder">{{cell.descriptor.placeholder}}</span>
            <template v-else>{{text(cell)}}</template>
            <button v-if="cell.descriptor.subtotal&&cell.descriptor.partial" type="button" class="sheet-subtotal-note" :aria-label="cell.descriptor.change_label+'：'+cell.descriptor.display_note+'，查看缺项'" @click.stop="openReview(cell,sheet.name)">{{cell.descriptor.display_note}}</button>
            <button v-if="row.balance?.status==='mismatch'&&cell.address==='D'+row.number" type="button" class="sheet-balance-indicator" :aria-label="row.balance.message" :title="row.balance.message" @click.stop="openReview(null)">!</button>
          </td>
        </tr></tbody>
      </table></div></div>
      <p class="sheet-print-note">{{sheet.editing_only ? sheet.name+' · 仅供补录核对，不进入下载文件' : sheet.name+' · 与下载主表共用布局 · 打印范围 '+sheet.print_area}}</p>
    </article>

  </section>`,
};
