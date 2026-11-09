import { SalesWorkbench } from '../sales-workbench.js';
import { shellState } from '../controllers/shell.js';
import { settingsState } from '../settings-state.js';
import { workbenchRoute } from '../sales-workbench-route.js';
import { PetrolAppBridge as bridge } from '../app-context.js';
export const SalesWorkbenchView = {
 components:{SalesWorkbench},
 setup:()=>({shell:shellState,settings:settingsState,route:workbenchRoute}),
 beforeUnmount(){Object.assign(workbenchRoute,{returnView:'today',returnStep:4,target:'sales'});},
 methods:{back(){return bridge.returnFromSalesWorkbench?.();}},
 template:`<main class="sales-preparation-page" aria-label="销售明细整理页面">
 <header class="preparation-page-header"><div><p>按原始订单整理，确认后分别用于报表</p><h1>销售明细整理</h1></div><button class="secondary-button" @click="back">{{route.returnStep===4?'返回今日工作，继续回罐核对':'返回报表'}}</button></header>
 <SalesWorkbench v-if="shell.activeBusinessDate" :business-date="shell.activeBusinessDate" :station-name="settings.stationSettings?.active_station" :target-report="route.target" />
 <p v-else class="preparation-empty">请先在顶部选择业务日，或导入原始订单。</p>
 </main>`
};
