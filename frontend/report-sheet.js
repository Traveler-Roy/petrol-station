import { nextTick } from 'vue';

// A table cell owns only its transient input buffer. Committed edits go directly
// into FinancialFactEditor's one document; there is no second form/draft store.
export const ReportSheet = {
  props: { sheets:Array, editor:Object, applyLegacy:Function, legacyRowAction:Function, readOnly:Boolean, busy:Boolean },
  data:()=>({pendingRow:null,editing:null,error:'',channelRow:false,channelId:''}),
  watch:{sheets:{flush:'post',handler(){this.revealAddedRow();}}},
  methods:{
    async revealAddedRow(){
      const pending=this.pendingRow;if(!pending)return;
      const index=this.editor?.document?.[pending.group]?.findIndex(row=>row.report_row_id===pending.report_row_id);
      if(index>=0 && await this.focusTarget(t=>t.group===pending.group&&t.index===index&&t.field==='oil')) this.pendingRow=null;
    },
    options(cell){return cell.descriptor.fact_target?.field==='scope'?[['detail','明细'],['summary','汇总']]:cell.descriptor.fact_target?.field==='kind'?[['','待核对'],['price_discount','价差优惠'],['consumption_redemption','消费抵扣'],['other_confirmed','其他已核对优惠']]:null;},
    async start(cell,sheet){
      if(this.readOnly||this.busy||!cell.descriptor?.fact_target||!this.commit())return;
      this.editing={cell,sheet,value:String(cell.descriptor.value??'')};this.error='';
      await nextTick();this.$el.querySelector('.sheet-cell-input')?.focus();
    },
    commit(){
      if(!this.editing)return true;
      const target=this.editing.cell.descriptor.fact_target;
      const ok=target.group==='legacy'?this.applyLegacy?.(target.field,this.editing.value):this.editor?.applyCell(target,this.editing.value);
      if(!ok){
        this.error=this.editor?.error||'请先完成当前格输入。';return false;
      }
      this.editing.cell.value=this.editing.value||null;this.editing.cell.descriptor.value=this.editing.value||null;
      this.editing.cell.display=this.editing.value;this.editing.cell.descriptor.pending=this.editing.value==='';this.editing=null;this.error='';return true;
    },
    cancel(){this.editing=null;this.error='';},
    editKey(event,cell,sheet){if(event.key==='Enter'){event.preventDefault();this.start(cell,sheet);}},
    async changeRow(action,remove=false){
      if(this.readOnly||this.busy||!this.commit())return;
      if(action.action==='channel'){this.channelRow=true;return;}
      if(action.group==='legacy-tank'){await this.legacyRowAction?.(action,remove);return;}
      this.pendingRow=this.editor?.changeReportRow(action,remove)||null;
    },
    addChannel(){
      if(!this.channelId)return;
      this.editor?.applyCell({group:'settlements',channel_id:this.channelId,field:'fuel_sales'},'');this.channelRow=false;
    },
    async focusTarget(test){
      await nextTick();
      const nodes=this.$el.querySelectorAll('[data-cell-target]');
      for(const node of nodes){
        const target=JSON.parse(node.dataset.cellTarget);
        const sheet=this.sheets.find(s=>s.name===node.closest('[data-sheet]')?.dataset.sheet);
        const cell=sheet?.rows.flatMap(r=>r.cells).find(c=>c.address===node.dataset.address);
        if(test(target,cell)){node.scrollIntoView({block:'center',inline:'center'});node.focus();return true;}
      }
      return false;
    },
    text(cell){
      const d=cell.descriptor||{};if(d.pending&&cell.value==null)return '待录入';
      if(cell.value==null)return '';
      return cell.display ?? String(cell.value);
    },
  },
  template:`<section class="report-paper-workspace" aria-label="可直接填写的报表主表">
    <p v-if="error" role="alert">{{error}}</p>
    <article v-for="sheet in sheets" :key="sheet.name" class="report-paper" :data-sheet="sheet.name">
      <div class="report-paper-scroll"><table class="report-paper-table" :aria-label="sheet.name">
        <colgroup><col class="sheet-row-controls"/><col v-for="(width,index) in sheet.widths" :key="index" :style="{width:width*7+'px',minWidth:width*7+'px'}"/></colgroup>
        <tbody><tr v-for="row in sheet.rows" :key="row.number" :style="{height:row.height*1.33+'px'}">
          <th class="sheet-row-controls"><template v-if="row.action"><button :disabled="readOnly||busy" type="button" :aria-label="'新增'+row.action.label" @click="changeRow(row.action)">＋</button><button v-if="row.action.index>=0" :disabled="readOnly||busy" type="button" :aria-label="'删除第'+(row.action.index+1)+'行'+row.action.label" @click="changeRow(row.action,true)">−</button></template></th>
          <td v-for="cell in row.cells" :key="cell.address" :rowspan="cell.rowspan" :colspan="cell.colspan" :style="cell.style"
            :class="{'sheet-editable':cell.descriptor.fact_target&&!readOnly,'sheet-editing':editing?.sheet===sheet.name&&editing?.cell.address===cell.address}"
            :data-address="cell.address" :data-cell-target="cell.descriptor.fact_target?JSON.stringify(cell.descriptor.fact_target):null"
            :tabindex="cell.descriptor.fact_target?0:null" :title="(cell.descriptor.source||'')+(cell.descriptor.fact_target?'；点击原格修改':'；只读')"
            @click="start(cell,sheet.name)" @keydown="editKey($event,cell,sheet.name)">
            <select v-if="editing?.sheet===sheet.name&&editing?.cell.address===cell.address&&options(cell)" class="sheet-cell-input" v-model="editing.value" :aria-label="sheet.name+' '+cell.address" @click.stop @change="commit" @keydown.stop @keydown.esc.prevent="cancel" @blur="commit"><option v-for="option in options(cell)" :value="option[0]" :key="option[0]">{{option[1]}}</option></select>
            <input v-else-if="editing?.sheet===sheet.name&&editing?.cell.address===cell.address" class="sheet-cell-input" v-model="editing.value" :aria-label="sheet.name+' '+cell.address" @click.stop @keydown.stop @keydown.enter.prevent="commit" @keydown.esc.prevent="cancel" @blur="commit" />
            <template v-else>{{text(cell)}}<small v-if="(cell.descriptor.fact_target||cell.descriptor.status==='reference')&&cell.value!=null" class="sheet-status">{{cell.descriptor.status==='confirmed'?'已确认':'参考／待核对'}}</small></template>
          </td>
        </tr></tbody>
      </table></div>
      <p class="sheet-print-note">{{sheet.name}} · 与下载主表共用布局 · 打印范围 {{sheet.print_area}}</p>
    </article>
    <label v-if="channelRow" class="sheet-channel-choice">新增收款列<select v-model="channelId" aria-label="选择收款渠道"><option value="">选择渠道</option><option v-for="channel in editor.availableChannels" :key="channel.channel_id" :value="channel.channel_id">{{channel.label}} · {{channel.channel_id.slice(-6)}}</option></select><button type="button" @click="addChannel">加入本表</button><button type="button" @click="channelRow=false">取消</button></label>
  </section>`,
};
