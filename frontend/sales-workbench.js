import { PetrolStationAPI as api } from './api.js';
import { PetrolAppBridge as bridge } from './app-context.js';
import { dateReadOnly } from './history-protection.js';
import { todayState } from './today-state.js';
import { reportFields } from './report-fact-scope.js';
import { decimalSum, decimalDifference } from './report-number.js';
const copy=x=>JSON.parse(JSON.stringify(x));
const channels={cash:'现金',member:'IC卡',bank:'银行卡',third_party:'第三方'};
const sum=values=>values.some(v=>v==null||v==='')?'缺项':decimalSum(values)||'0';
const plus=(a,b)=>decimalDifference(a,String(b).startsWith('-')?String(b).slice(1):'-'+b)?.replace(/^\+/,'')??'待核对';
const compare=(a,b)=>{const d=decimalDifference(a,b);return d==null?null:d.startsWith('-')?-1:d==='0'?0:1;};
const mountedWorkbenches=new Set();
export function guardSalesWorkbench(){for(const editor of mountedWorkbenches)if(!editor.embedded&&!editor.guard())return false;return true;}
export const SalesWorkbench = {
  props:{businessDate:String,stationName:String,targetReport:String,embedded:Boolean},
  emits:['adopt','report-saved','close'],
  data:()=>({server:null,doc:null,baseline:'',frames:[],cursor:0,busy:false,error:'',notice:'',epoch:0,unregister:null,
    toolOpen:false,toolBefore:null,toolFrames:null,toolCursor:0,toolCalculation:null,stage:2,advancedOpen:false,selectedGroups:[],groupDetail:'',selected:[],pane:'orders',channel:'',oil:'',method:'',priceField:'actual_price',low:'',high:'',from:'',to:'',state:'unassigned',page:1,
    groupName:'',unit:'',moveTo:'',reason:'',details:null,calculation:null,trial:{oils:[]},trialVisible:false,
    target:'sales',prepared:null,targetSessions:{},targetFrames:[],targetCursor:0,targetBaseline:'',permissionsTimer:null}),
  computed:{
    station(){return this.stationName||api.currentStationName();},
    scope(){return this.station+'|'+this.businessDate;},
    dirty(){return Boolean(this.doc&&JSON.stringify(this.doc)!==this.baseline);},
    targetDirty(){return Boolean(this.prepared&&this.targetFingerprint(this.targetData,this.prepared.target)!==this.targetBaseline);},
    targetData(){return this.targetFrames[this.targetCursor]||null;},
    unavailable(){return this.busy||!this.server||dateReadOnly(this.server.mutation_permissions)||this.server.stale;},
    referenceGroups(){const groups=new Map();for(const o of this.server?.orders||[]){const price=o.discount_price==null?'':decimalSum([o.discount_price])||'';const key=o.oil+'|'+price;if(!groups.has(key))groups.set(key,{oil:o.oil,unit_price:price,order_ids:[],volumes:[],payments:[]});const g=groups.get(key);g.order_ids.push(o.id);g.volumes.push(o.liters);g.payments.push(o.paid);}return [...groups.values()].sort((a,b)=>['92#','95#','0#'].indexOf(a.oil)-['92#','95#','0#'].indexOf(b.oil)||(compare(a.unit_price,b.unit_price)||0));},
    memberships(){const result={};for(const g of this.doc?.groups||[])for(const id of g.order_ids)result[id]=g.id;return result;},
    filtered(){return (this.server?.orders||[]).filter(o=>{
      const assigned=this.memberships[o.id],excluded=Boolean(this.doc?.excluded[o.id]);
      return (!this.oil||o.oil===this.oil)&&(!this.method||o.method===this.method)&&(!this.channel||o.channel===this.channel)&&
        (!this.low||(o[this.priceField]!=null&&compare(o[this.priceField],this.low)!=null&&compare(o[this.priceField],this.low)>=0))&&(!this.high||(o[this.priceField]!=null&&compare(o[this.priceField],this.high)!=null&&compare(o[this.priceField],this.high)<=0))&&
        (!this.from||o.time>=this.from.replace('T',' '))&&(!this.to||o.time<=this.to.replace('T',' ')+':59')&&
        (this.state==='all'||(this.state==='unassigned'&&!assigned&&!excluded)||(this.state==='assigned'&&assigned)||(this.state==='excluded'&&excluded)||this.state===assigned);
    });},
    pageRows(){return this.filtered.slice((this.page-1)*50,this.page*50);},
    pages(){return Math.max(1,Math.ceil(this.filtered.length/50));},
    selectedRows(){const ids=new Set(this.selected);return(this.server?.orders||[]).filter(o=>ids.has(o.id));},
    methods(){return [...new Set((this.server?.orders||[]).map(o=>o.method))];},
    rows(){const index=new Map((this.server?.orders||[]).map(o=>[o.id,o]));return(this.doc?.groups||[]).map(g=>{
      const orders=g.order_ids.map(id=>index.get(id)).filter(Boolean),volume=sum(orders.map(o=>o.liters));
      return {...g,count:orders.length,order_liters:volume,net_liters:plus(volume,g.adjustment),paid:orders.some(o=>o.paid==null)?null:sum(orders.map(o=>o.paid))};
    });},
    stats(){const orders=this.server?.orders||[],unassigned=orders.filter(o=>!this.memberships[o.id]&&!this.doc?.excluded[o.id]);return {count:orders.length,total:sum(orders.map(o=>o.liters)),unassigned:unassigned.length,unassignedLiters:sum(unassigned.map(o=>o.liters)),grouped:sum(this.rows.map(r=>r.order_liters))};},
    targetRows(){return this.targetData?.[this.prepared?.target==='sales'?'sales_price_rows':'price_tiers']||[];},
  },
  watch:{scope:{immediate:true,handler(){this.load();}},filtered(){this.page=1;}},
  mounted(){
    mountedWorkbenches.add(this);
    this.unregister=bridge.registerDraftGuard?.(()=>this.guard(),{owner:'sales-workbench-'+this.$.uid,scope:'global'});
    window.addEventListener('beforeunload',this.beforeUnload);
    this.permissionsTimer=setInterval(()=>this.permissions(),30000);
  },
  beforeUnmount(){mountedWorkbenches.delete(this);this.epoch++;this.unregister?.();clearInterval(this.permissionsTimer);window.removeEventListener('beforeunload',this.beforeUnload);},
  methods:{
    sum,plus,
    openTools(){if(this.unavailable||this.toolOpen)return;this.toolBefore=copy(this.doc);this.toolFrames=copy(this.frames);this.toolCursor=this.cursor;this.toolCalculation=this.calculation;this.toolOpen=true;},
    cancelTools(){if(this.busy)return;this.doc=copy(this.toolBefore);this.frames=this.toolFrames;this.cursor=this.toolCursor;this.calculation=this.toolCalculation;this.toolOpen=false;this.selectedGroups=[];this.error='';},
    async applyTools(){if(this.unavailable)return;await this.inspect();if(this.error)return;const next=copy(this.doc);this.doc=copy(this.toolBefore);this.frames=this.toolFrames;this.cursor=this.toolCursor;this.toolOpen=false;if(JSON.stringify(next)!==JSON.stringify(this.doc))this.change(()=>next);},

    useReference(){if(this.unavailable)return;if(this.doc.groups.length&&!window.confirm('用参考分组替换当前整理？报表不变，可撤销。'))return;this.change(()=>({source_bindings:this.server.source_bindings,groups:this.referenceGroups.filter(g=>g.volumes.every(v=>v!=null&&compare(v,'0')>0)).map(g=>({id:'g-'+api.newSaveRequestId(),oil:g.oil,unit_price:g.unit_price,order_ids:g.order_ids,adjustment:'0',note:''})),excluded:{},rule:'sales-workbench-v1'}));this.stage=2;},
    mergeGroups(){const chosen=this.doc.groups.filter(g=>this.selectedGroups.includes(g.id));if(chosen.length<2)return;if(new Set(chosen.map(g=>g.oil)).size!==1){this.error='只能合并同一种油品。';return;}const price=this.unit||chosen[0].unit_price;if(!/^\d+(\.\d{1,2})?$/.test(price)||Number(price)>=1000){this.error='请填写有效单价，最多两位小数。';return;}this.change(doc=>{doc.groups=doc.groups.filter(g=>!this.selectedGroups.includes(g.id));doc.groups.push({id:'g-'+api.newSaveRequestId(),oil:chosen[0].oil,unit_price:price,order_ids:chosen.flatMap(g=>g.order_ids),adjustment:chosen.reduce((n,g)=>plus(n,g.adjustment),'0'),note:chosen.map(g=>g.note).filter(Boolean).join('；')});return doc;});this.selectedGroups=[];},
    inspectGroup(g){this.groupDetail=this.groupDetail===g.id?'':g.id;if(this.groupDetail)this.inspect();},
    splitGroup(g){this.state=g.id;this.oil='';this.method='';this.channel='';this.low='';this.high='';this.from='';this.to='';this.selected=[];this.advancedOpen=true;},
    async previewTarget(){this.error='';if(this.dirty)await this.save();if(this.dirty||this.error)return;await this.prepare();},
    targetFingerprint(data,target){return JSON.stringify(Object.fromEntries(reportFields[target].map(k=>[k,data?.[k]])));},
    rememberTarget(){if(this.prepared)this.targetSessions[this.prepared.target]={prepared:copy(this.prepared),frames:copy(this.targetFrames),cursor:this.targetCursor,baseline:this.targetBaseline};},
    show(v){return v==null?'未提供':v;},
    async permissions(){if(!this.server)return;const scope=this.scope;try{const p=await api.request(`/api/business-days/${this.businessDate}/mutation-permissions`,{stationName:this.station});if(scope===this.scope)this.server.mutation_permissions=p;}catch{}},
    beforeUnload(e){if(this.dirty||this.targetDirty||this.busy){e.preventDefault();e.returnValue='';}},
    guard(){if(this.toolOpen){this.error='请先应用或取消工具中的修改。';return false;}if(this.busy)return false;if((this.dirty||this.targetDirty)&&!window.confirm('整理或报表草稿尚未保存，放弃并离开？'))return false;return true;},
    close(){if(this.guard())this.$emit('close');},
    async request(path='',body=null,method='POST'){
      return api.request(`/api/business-days/${encodeURIComponent(this.businessDate)}/sales-workbench${path}`,{stationName:this.station,method:body?method:'GET',...(body?{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})});
    },
    async task(fn){if(this.busy)return;const epoch=this.epoch,scope=this.scope;this.busy=true;this.error='';try{await fn(()=>epoch===this.epoch&&scope===this.scope);}catch(e){if(epoch===this.epoch)this.error=e.message;}finally{if(epoch===this.epoch)this.busy=false;}},
    async load(){const epoch=++this.epoch;this.server=null;this.doc=null;this.prepared=null;this.targetSessions={};this.selected=[];this.error='';this.busy=true;
      try{const value=await this.request();if(epoch!==this.epoch)return;this.server=value;this.doc=copy(value.document);this.baseline=JSON.stringify(this.doc);this.frames=[copy(this.doc)];this.cursor=0;this.calculation=value.calculation;
        this.trial=value.price_config?copy(value.price_config):{oils:['92#','95#','0#'].filter(oil=>value.orders.some(o=>o.oil===oil)).map(oil=>({oil,prices:[],listed_price:value.original_prices[oil]?.listed_price||null}))};
        this.target=this.targetReport||'sales';this.stage=2;this.toolOpen=false;this.selectedGroups=[];
      }catch(e){if(epoch===this.epoch)this.error=e.message;}finally{if(epoch===this.epoch){this.busy=false;if(this.doc&&!this.server.stale&&!this.server.revision&&!this.doc.groups.length)this.useReference();}}
    },
    reload(){if(this.guard())this.load();},
    restart(){if(this.busy||dateReadOnly(this.server?.mutation_permissions))return;if(!window.confirm('按当前原始订单重新整理？旧整理保留在修订记录，已保存报表不变。'))return;
      this.server.stale=false;this.change(()=>({source_bindings:this.server.source_bindings,groups:[],excluded:{},rule:'sales-workbench-v1'}));
    },
    change(fn){if(this.unavailable)return;const next=fn(copy(this.doc));if(!next)return;this.doc=next;this.frames=this.frames.slice(0,this.cursor+1);this.frames.push(copy(next));this.cursor++;this.calculation=null;this.notice='';},
    undo(){if(this.unavailable||this.cursor===0)return;this.doc=copy(this.frames[--this.cursor]);this.calculation=null;this.notice='';this.selectedGroups=[];},
    redo(){if(this.unavailable||this.cursor>=this.frames.length-1)return;this.doc=copy(this.frames[++this.cursor]);this.calculation=null;this.notice='';this.selectedGroups=[];},
    toggle(id){this.selected=this.selected.includes(id)?this.selected.filter(x=>x!==id):[...this.selected,id];},
    selectAll(pageOnly=false){this.selected=[...new Set([...this.selected,...(pageOnly?this.pageRows:this.filtered).map(o=>o.id)])];},
    group(){const rows=this.selectedRows;if(!rows.length){this.error='请先选择订单。';return;}if(new Set(rows.map(o=>o.oil)).size!==1){this.error='请选择同一油品订单。';return;}
      if(this.moveTo&&this.doc.groups.find(g=>g.id===this.moveTo)?.oil!==rows[0].oil){this.error='目标档油品不同。';return;}
      if(!this.moveTo&&this.unit&&!/^\d+(\.\d{1,2})?$/.test(this.unit)){this.error='请填写采用价位，最多两位小数。';return;}
      if(rows.some(o=>this.memberships[o.id]||this.doc.excluded[o.id])&&!window.confirm('选中订单将移出原分组或排除区，加入目标档。确认移档？'))return;
      const ids=new Set(this.selected);this.change(doc=>{
        for(const g of doc.groups){g.order_ids=g.order_ids.filter(id=>!ids.has(id));if(g.order_ids.length!==this.doc.groups.find(x=>x.id===g.id).order_ids.length)delete g.channels;}
        for(const id of ids)delete doc.excluded[id];
        let target=doc.groups.find(g=>g.id===this.moveTo);
        if(!target){target={id:'g-'+api.newSaveRequestId(),oil:rows[0].oil,unit_price:this.unit,order_ids:[],adjustment:'0',note:''};doc.groups.push(target);}
        target.order_ids.push(...ids);delete target.channels;doc.groups=doc.groups.filter(g=>g.order_ids.length||Number(g.adjustment));return doc;
      });this.selected=[];this.moveTo='';
    },
    exclude(){if(!this.selected.length||!this.reason.trim()){this.error='请选择订单并填写排除原因。';return;}const ids=new Set(this.selected);this.change(doc=>{
      for(const g of doc.groups){if(g.order_ids.some(id=>ids.has(id)))delete g.channels;g.order_ids=g.order_ids.filter(id=>!ids.has(id));}
      doc.groups=doc.groups.filter(g=>g.order_ids.length||Number(g.adjustment));for(const id of ids)doc.excluded[id]=this.reason.trim();return doc;
    });this.selected=[];},
    release(){const ids=new Set(this.selected);this.change(doc=>{for(const g of doc.groups){if(g.order_ids.some(id=>ids.has(id)))delete g.channels;g.order_ids=g.order_ids.filter(id=>!ids.has(id));}for(const id of ids)delete doc.excluded[id];doc.groups=doc.groups.filter(g=>g.order_ids.length||Number(g.adjustment));return doc;});this.selected=[];},
    dissolve(g){if(!window.confirm('解散此档？订单回到未分组，人工调整一并移除，可撤销。'))return;this.change(doc=>{doc.groups=doc.groups.filter(x=>x.id!==g.id);return doc;});},
    edit(id,key,value){const calculation=this.calculation;this.change(doc=>{const g=doc.groups.find(g=>g.id===id);g[key]=value;if(key==='adjustment')delete g.channels;return doc;});if(key==='unit_price'||key==='note')this.calculation=calculation;},
    manual(){const oil=this.oil||'92#';this.change(doc=>{doc.groups.push({id:'g-'+api.newSaveRequestId(),oil,unit_price:this.unit||'',order_ids:[],adjustment:'0',note:'人工补录'});return doc;});},
    channelEdit(g){const values=window.prompt('渠道升数：现金, IC卡, 银行卡, 第三方（合计须等于最终升数）',Object.values(g.channels||this.calculation?.rows.find(r=>r.id===g.id)?.report_channels||{cash:0,member:0,bank:0,third_party:0}).join(','));if(values==null)return;const parts=values.split(/[,，]/).map(x=>x.trim());if(parts.length!==4){this.error='请填写四个数，以逗号分隔。';return;}this.edit(g.id,'channels',Object.fromEntries(Object.keys(channels).map((key,i)=>[key,parts[i]])));},
    inspect(){return this.task(async current=>{const result=await this.request('/preview',{document:this.doc});if(current()){this.calculation=result;this.notice='已核对订单归属和合计。';}});},
    mean(id,kind){const row=this.calculation?.rows.find(r=>r.id===id);if(!row||row[kind]==null){this.error='请先点击“核对与均价”，缺失金额或升数时不能计算均价。';return;}this.edit(id,'unit_price',row[kind]);},
    trialRun(){return this.task(async current=>{const config=copy(this.trial);for(const r of config.oils){r.prices=Array.isArray(r.prices)?r.prices:String(r.prices).split(/[,，\s]+/).filter(Boolean);r.listed_price ||= null;}
      const result=await this.request('/preview',{config});if(!current())return;
      if(!window.confirm(`试分组生成 ${result.rows.length} 档，共 ${result.summary.final_liters} 升。采用后替换整理草稿（含人工调整与排除），可撤销；报表不变。`))return;
      this.busy=false;this.change(()=>result.document);this.calculation=result;
    });},
    save(){return this.task(async current=>{const sent=copy(this.doc),value=await this.request('',{document:sent,expected_revision:this.server.revision},'PUT');if(!current())return;this.server=value;this.baseline=JSON.stringify(sent);this.calculation=value.calculation;this.notice='整理已保存，报表尚未改变。';if(!this.embedded)todayState.viewedWorkflowStep=3;await bridge.refreshBusinessDay?.(this.businessDate,{preserveWorkflowStep:!this.embedded});});},
    prepare(){if(this.dirty){this.error='请先保存整理结果，再写入报表。';return;}if(this.targetDirty&&!window.confirm('放弃当前未保存的报表草稿并重新准备？'))return;
      return this.task(async current=>{const result=await this.request('/prepare',{target:this.target,expected_revision:this.server.revision});if(!current())return;
        const key=this.target==='sales'?'sales_price_rows':'price_tiers';const old=result.before[key]||[];
        const identity=r=>r.oil+' '+r.unit_price;const oldKeys=new Set(old.map(identity)),newKeys=new Set(result.data[key].map(identity));const added=[...newKeys].filter(k=>!oldKeys.has(k)),removed=[...oldKeys].filter(k=>!newKeys.has(k));const delta=decimalDifference(sum(result.data[key].map(r=>r.net_liters)),sum(old.map(r=>r.net_liters)));
        const extra=result.unmatched_previous.length?`另有 ${result.unmatched_previous.length} 项手填前日量无法对应，新草稿将去掉这些手填覆盖。`:'';
        result.replacement={oldCount:old.length,newCount:result.data[key].length,oldLiters:sum(old.map(r=>r.net_liters)),newLiters:sum(result.data[key].map(r=>r.net_liters)),added,removed,delta,extra};
        if(this.embedded){this.$emit('adopt',result);this.notice='已写入当前报表草稿，请在报表顶部保存修改。';return;}
        this.rememberTarget();const previous=this.targetSessions[result.target];this.prepared=result;this.targetFrames=previous?previous.frames.slice(0,previous.cursor+1):[];if(!previous||this.targetFingerprint(this.targetFrames[this.targetFrames.length-1],result.target)!==this.targetFingerprint(result.before,result.target))this.targetFrames.push(copy(result.before));this.targetFrames.push(copy(result.data));this.targetCursor=this.targetFrames.length-1;this.targetBaseline=this.targetFingerprint(result.before,result.target);
      });
    },
    saveTarget(){if(!this.prepared||!this.targetDirty)return;return this.task(async current=>{const result=await this.request('/save-report',{target:this.prepared.target,data:this.targetData,expected_revision:this.prepared.revision,workbench_revision:this.prepared.workbench_revision,source_bindings:this.prepared.source_bindings});if(!current())return;this.prepared.revision=result.revision;for(const state of Object.values(this.targetSessions))state.prepared.revision=result.revision;this.targetBaseline=this.targetFingerprint(this.targetData,this.prepared.target);this.rememberTarget();this.notice='该报表已保存；另一张报表不变。';this.$emit('report-saved');await bridge.refreshBusinessDay?.(this.businessDate,{preserveWorkflowStep:!this.embedded});});},
  },
  template:`<section class="sales-workbench preparation" aria-label="销售明细整理">
 <header class="sales-workbench-toolbar"><span>{{station}} · {{businessDate}}</span><span class="preparation-save-state">{{busy?'处理中…':dirty?'有未保存调整':server?.revision?'整理已保存':'尚未开始整理'}}</span><button :disabled="toolOpen||unavailable||cursor===0" @click="undo">撤销</button><button :disabled="toolOpen||unavailable||cursor>=frames.length-1" @click="redo">恢复</button><button :disabled="toolOpen||unavailable||!dirty" @click="save">保存进度</button><button :disabled="busy||toolOpen" @click="reload">重新读取</button></header>
 <p>选择表格中的分组，打开工具调整。表格实时预览，应用后可保存；原始订单不变。</p>
 <div class="preparation-actions"><button :disabled="unavailable||toolOpen" @click="openTools">打开调整工具</button><button :disabled="toolOpen" @click="stage=stage===3?2:3">{{stage===3?'返回数据表':'写入报表'}}</button></div>
 <p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p>
 <p v-if="server?.stale" role="alert">原始资料已变化。<button @click="restart">按当前来源重新整理</button>已保存报表不会改变。</p>
 <p v-if="server?.mutation_permissions&&!server.mutation_permissions.can_modify">该业务日只读，可查看，不能修改。</p>
 <template v-if="doc&&server">
 <section v-show="stage===1" aria-label="参考分组"><h2>先看看原始订单如何分组</h2><p>按油品和订单里的原始优惠价汇总，仅作参考。下一步可以合并、拆分或改价。</p><p class="preparation-total">{{stats.count}} 笔订单 · {{stats.total}} 升 · {{referenceGroups.length}} 个参考分组</p>
 <div class="sales-workbench-scroll"><table><thead><tr><th>油品</th><th>原始优惠价（元/升）</th><th>订单笔数</th><th>订单升数</th><th>实付金额（元）</th></tr></thead><tbody><tr v-for="g in referenceGroups"><td>{{g.oil}}</td><td>{{g.unit_price||'未提供，需填写'}}</td><td>{{g.order_ids.length}}</td><td>{{sum(g.volumes)}}</td><td>{{sum(g.payments)}}</td></tr></tbody></table></div>
 <div class="preparation-actions"><button class="primary-button" :disabled="unavailable||!referenceGroups.length" @click="useReference">使用这些分组，开始调整</button><button v-if="doc.groups.length" @click="stage=2">继续已有整理</button></div></section>
 <section v-show="stage===2" aria-label="调整销售分组" :class="{'workbench-with-tools':toolOpen}"><h2>{{toolOpen?'调整预览':'销售明细数据表'}}</h2><p>{{rows.length}} 个分组 · 已选 {{selectedGroups.length}} 个 <span v-if="toolOpen"> · 尚未应用，可随时取消</span></p>
 <div class="sales-workbench-scroll preparation-results"><table><thead><tr><th>选择</th><th>油品</th><th>销售单价（元/升）</th><th>订单笔数</th><th>最终升数</th><th>实收金额</th><th>操作</th></tr></thead><tbody><template v-for="g in rows" :key="g.id"><tr :class="{'workbench-row-changed':toolOpen&&JSON.stringify(doc.groups.find(r=>r.id===g.id))!==JSON.stringify(toolBefore.groups.find(r=>r.id===g.id))}"><td><input type="checkbox" v-model="selectedGroups" :value="g.id" :disabled="unavailable" :aria-label="'选择分组 '+g.oil+' '+g.unit_price"></td><td>{{g.oil}}</td><td><input :disabled="unavailable||!toolOpen" :value="g.unit_price" @change="edit(g.id,'unit_price',$event.target.value)" :aria-label="g.oil+'销售单价'"></td><td>{{g.count}}</td><td>{{g.net_liters}}</td><td>{{g.paid??'未提供'}}</td><td><button @click="openTools();splitGroup(g)">查看订单／拆分</button><button @click="openTools();inspectGroup(g)">均价与更多调整</button></td></tr>
</template></tbody></table></div>
 <p class="preparation-total">已分组 {{stats.grouped}} 升<span v-if="stats.unassigned"> · 还有 {{stats.unassigned}} 笔未分组</span><span v-if="Object.keys(doc.excluded).length"> · 已排除 {{Object.keys(doc.excluded).length}} 笔</span></p>
 <aside v-if="toolOpen" class="workbench-tool-drawer" role="region" aria-label="调整工具" @keydown.esc="cancelTools"><header><h2>调整工具</h2><button :disabled="busy" @click="cancelTools">取消</button><button :disabled="unavailable" @click="applyTools">应用修改</button></header><p>左侧高亮显示变化；取消会还原本次全部调整。</p><label>合并采用价位<input v-model="unit" placeholder="留空采用第一行价位"></label><button :disabled="unavailable||selectedGroups.length<2" @click="mergeGroups">合并选中分组</button>
 <div v-for="g in rows.filter(r=>selectedGroups.includes(r.id))"><strong>{{g.oil}} · {{g.count}} 笔</strong><label>采用价位<input :value="g.unit_price" :disabled="unavailable" @input="edit(g.id,'unit_price',$event.target.value)"></label><label>调整升数<input :value="g.adjustment" :disabled="unavailable" @input="edit(g.id,'adjustment',$event.target.value)"></label><label>调整依据<input :value="g.note" :disabled="unavailable" @input="edit(g.id,'note',$event.target.value)"></label></div>
 <section v-for="g in rows.filter(r=>r.id===groupDetail)"><div class="preparation-group-detail"><span>原订单 {{g.order_liters}} 升 · 实付 {{g.paid??'未提供'}} 元</span><label>调整升数<input :disabled="unavailable" :value="g.adjustment" @change="edit(g.id,'adjustment',$event.target.value)"></label><label>调整依据<input :disabled="unavailable" :value="g.note" @change="edit(g.id,'note',$event.target.value)"></label><button :disabled="unavailable" @click="mean(g.id,'arithmetic_price')">采用逐笔均价 {{calculation?.rows.find(r=>r.id===g.id)?.arithmetic_price??'不可算'}}</button><button :disabled="unavailable" @click="mean(g.id,'weighted_price')">采用金额÷升数 {{calculation?.rows.find(r=>r.id===g.id)?.weighted_price??'不可算'}}</button><button :disabled="unavailable" @click="channelEdit(g)">调整渠道分量</button><button :disabled="unavailable" @click="dissolve(g)">解散分组</button></div></section> <details :open="advancedOpen" @toggle="advancedOpen=$event.target.open"><summary>更多操作：筛选原始订单、拆分、排除和人工补录</summary>      <div class="sales-workbench-filters">
        <label>油品<select v-model="oil"><option value="">全部</option><option>92#</option><option>95#</option><option>0#</option></select></label>
        <label>支付方式<select v-model="method"><option value="">全部</option><option v-for="m in methods" :key="m">{{m}}</option></select></label>
        <label>收款渠道<select v-model="channel"><option value="">全部</option><option value="cash">现金</option><option value="member">IC卡</option><option value="bank">银行卡</option><option value="third_party">第三方</option></select></label>
        <label>状态<select v-model="state"><option value="all">全部</option><option value="unassigned">未分组</option><option value="assigned">已分组</option><option value="excluded">已排除</option><option v-for="g in doc.groups" :value="g.id">{{g.oil}} · {{g.unit_price}} 档</option></select></label>
        <label>价格字段<select v-model="priceField"><option value="actual_price">实付÷升数</option><option value="discount_price">原始优惠价</option></select></label>
        <label>最低价（含）<input v-model="low" inputmode="decimal"></label><label>最高价（含）<input v-model="high" inputmode="decimal"></label>
        <label>开始时间<input type="datetime-local" v-model="from"></label><label>结束时间<input type="datetime-local" v-model="to"></label>
      </div>
      <p>筛选 {{filtered.length}} 笔 · {{sum(filtered.map(o=>o.liters))}} 升 · 实付 {{sum(filtered.map(o=>o.paid))}} 元；已选择 {{selected.length}} 笔／{{sum(selectedRows.map(o=>o.liters))}} 升</p>
      <fieldset :disabled="unavailable" class="sales-workbench-tools"><button @click="selectAll(true)">选中本页</button><button @click="selectAll(false)">选中全部筛选结果</button><button @click="selected=[]">清空选择</button>
        <label>采用价位<input v-model="unit" inputmode="decimal" placeholder="自行填写"></label><label>目标档<select v-model="moveTo"><option value="">建立新档</option><option v-for="g in doc.groups" :value="g.id">{{g.oil}} · {{g.unit_price}}</option></select></label><button @click="group">合并／移入目标档</button>
        <label>排除原因<input v-model="reason" maxlength="500"></label><button @click="exclude">明确排除选中订单</button><button @click="release">移回未分组</button><button @click="manual">新增人工补录档</button>
      </fieldset>
<section ><h3>原始订单（只读）</h3><div class="sales-workbench-scroll"><table><thead><tr><th>选择</th><th>油品</th><th>支付方式</th><th>升数</th><th>实付</th><th>原始优惠价</th><th>实付折算价</th><th>来源</th></tr></thead><tbody><tr v-for="o in pageRows" :key="o.id"><td><input type="checkbox" :disabled="unavailable" :checked="selected.includes(o.id)" @change="toggle(o.id)" :aria-label="'选择订单 '+o.order_no"></td><td>{{o.oil}}</td><td>{{o.method||'未提供'}}</td><td>{{show(o.liters)}}</td><td>{{show(o.paid)}}</td><td>{{show(o.discount_price)}}</td><td>{{o.actual_price==null?'不可计算':Number(o.actual_price).toFixed(6)}}</td><td><button @click="details=details===o.id?null:o.id">订单详情</button><dl v-if="details===o.id"><dt>订单号</dt><dd>{{o.order_no}}</dd><dt>时间</dt><dd>{{o.time}}</dd><dt>来源文件</dt><dd>{{o.filename}}</dd><dt>批次／记录</dt><dd>{{o.batch_id}}／{{o.record_id}}</dd><dt>排除原因</dt><dd>{{doc.excluded[o.id]||'未排除'}}</dd></dl></td></tr></tbody></table></div><p><button :disabled="page<=1" @click="page--">上一页</button> {{page}}／{{pages}} <button :disabled="page>=pages" @click="page++">下一页</button></p></section>      <details><summary>班报走字与订单核对</summary><p v-for="(r,oilName) in server.original_prices">{{oilName}} · 班报走字 {{r.gross_liters??'未提供'}} 升 · 订单 {{sum(server.orders.filter(o=>o.oil===oilName).map(o=>o.liters))}} 升。走字含回罐，差额不自动分摊。</p></details>
      <details><summary>可选：按优惠价试分组</summary><fieldset :disabled="unavailable"><div v-for="r in trial.oils"><strong>{{r.oil}}</strong><label>优惠价（逗号分隔）<input :value="Array.isArray(r.prices)?r.prices.join(','):r.prices" @input="r.prices=$event.target.value"></label><label>原价<input v-model="r.listed_price"></label></div><button @click="trialRun">试分组并查看采用提示</button></fieldset></details>
</details></aside>
 <div class="preparation-actions"><button :disabled="toolOpen||unavailable" @click="useReference">重新按原始订单分组</button><button class="primary-button" :disabled="toolOpen||unavailable||!rows.length" @click="stage=3">调整完成，选择报表</button></div></section>
 <section v-show="stage===3" aria-label="用于报表"><h2>确认这份明细用于哪张报表</h2><p>两张报表分别采用和保存。只保存整理进度，不会改变报表。</p><div class="preparation-targets"><label><input type="radio" v-model="target" value="sales" :disabled="busy">销售日报 · 快报明细</label><label><input type="radio" v-model="target" value="handover" :disabled="busy">油交接班 · 价档明细</label></div>
 <div class="sales-workbench-scroll"><table><thead><tr><th>油品</th><th>销售单价</th><th>最终升数</th></tr></thead><tbody><tr v-for="g in rows"><td>{{g.oil}}</td><td>{{g.unit_price||'待填写'}}</td><td>{{g.net_liters}}</td></tr></tbody></table></div>
 <p v-if="stats.unassigned" role="alert">还有 {{stats.unassigned}} 笔未分组，请返回处理。</p><div class="preparation-actions"><button @click="stage=2">返回调整</button><button class="primary-button" :disabled="unavailable||stats.unassigned>0||!rows.length" @click="previewTarget">保存整理并查看报表替换</button></div>
 <section v-if="prepared" aria-label="目标报表草稿" class="preparation-report-draft"><h3>{{prepared.target==='sales'?'销售快报':'油交接班'}} · {{targetDirty?'待保存的报表草稿':'已保存'}}</h3><p>确认保存后才更新这张报表。另一张报表不变。</p><p v-if="prepared.replacement">原报表 {{prepared.replacement.oldCount}} 行／{{prepared.replacement.oldLiters}} 升 → 新明细 {{prepared.replacement.newCount}} 行／{{prepared.replacement.newLiters}} 升；差额 {{prepared.replacement.delta??'待核对'}} 升。</p><p v-if="prepared.replacement?.extra" role="alert">{{prepared.replacement.extra}}</p><details v-if="prepared.replacement"><summary>查看新增和移除的价位</summary><p>新增：{{prepared.replacement.added.join('、')||'无'}}</p><p>移除：{{prepared.replacement.removed.join('、')||'无'}}</p></details><button :disabled="unavailable||targetCursor===0" @click="targetCursor--">撤销报表替换</button><button :disabled="unavailable||targetCursor>=targetFrames.length-1" @click="targetCursor++">恢复报表替换</button><button class="primary-button" :disabled="unavailable||!targetDirty" @click="saveTarget">确认保存此报表</button><table><thead><tr><th>油品</th><th>价位</th><th>净升数</th></tr></thead><tbody><tr v-for="r in targetRows"><td>{{r.oil}}</td><td>{{r.unit_price}}</td><td>{{r.net_liters}}</td></tr></tbody></table></section></section>
 </template></section>`,
};
