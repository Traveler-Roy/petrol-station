

import { analysisState, analysisActions } from "./analysis-state.js";
export const CustomerOperationsHeader = {
  setup: () => ({ analysis: analysisState, analysisActions }),
  template: `<header class="customer-analysis-header"><div><h1>客户运营</h1><p>识别重点客户，安排跟进并查看消费依据</p></div><div class="customer-header-tools"><button id="customer-phone-lookup-open" @click="analysisActions.openCustomerLookup($event)" class="secondary-button" type="button">客户查询</button><button id="customer-platform-entry" @click="analysisActions.loadCustomerPlatformAccounts($event)" class="customer-platform-entry" type="button">疑似平台账户 <strong>{{ analysis.platformCount }}</strong></button></div></header>`,
};
