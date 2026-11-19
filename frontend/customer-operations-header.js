import { analysisState, analysisActions } from "./analysis-state.js";
import { CustomerIdentityReview } from "./customer-identity-review.js";

export const CustomerOperationsHeader = {
  components: { CustomerIdentityReview },
  setup: () => ({ analysis: analysisState, analysisActions }),
  template: `<header class="customer-analysis-header">
    <div><h1 id="customer-action-title">跟进名单</h1><p>按跟进目的查看客户与消费依据</p></div>
    <div class="customer-header-tools">
      <button id="customer-phone-lookup-open" type="button" class="followup-tool" @click="analysisActions.openCustomerLookup()">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="7.5"/><path d="m16 16 5 5"/></svg>客户查询
      </button>
      <div class="followup-review-tools">
        <button type="button" class="followup-tool" aria-haspopup="dialog" @click="$refs.identity.show()">
          <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="4" width="20" height="16" rx="3"/><circle cx="9" cy="10" r="2"/><path d="M5 16c.8-3.4 7.2-3.4 8 0m2-7h4m-4 4h4"/></svg>身份核对
        </button>
        <button id="customer-platform-entry" type="button" class="customer-platform-entry" aria-haspopup="dialog" @click="analysisActions.loadCustomerPlatformAccounts()">疑似平台账户 {{ analysis.analyticsOverviewPayload?.customer_intelligence?.platform_account_count ?? '—' }}</button>
      </div>
    </div>
    <CustomerIdentityReview ref="identity" />
  </header>`,
};
