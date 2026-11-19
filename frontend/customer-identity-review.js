import { PetrolStationAPI as api } from './api.js';
import { analysisActions } from './analysis-state.js';
import { settingsState } from './settings-state.js';

export const CustomerIdentityReview = {
  data: () => ({ busy: false, error: '', message: '', station: '', query: '', identities: [], followups: [], anomalies: [] }),
  computed: { currentStation() { return settingsState.stationSettings?.active_station || ""; } },
  watch: { currentStation() { this.identities = []; this.followups = []; this.anomalies = []; this.station = ''; this.query = ''; this.$refs.dialog?.close(); this.error = ''; this.message = ''; } },
  methods: {
    async load() {
      if (this.busy) return;
      this.busy = true; this.error = ''; this.message = '';
      const station = this.currentStation;
      try {
        const data = await api.request(`/api/customer-identities/pending?q=${encodeURIComponent(this.query)}`, { stationName: station });
        if (this.currentStation !== station) return;
        this.station = station;
        this.identities = (data.all_identities || []).map(row => ({ ...row, reason: '', manually_excluded: Boolean(row.manually_excluded), suspected_platform: Boolean(row.suspected_platform), identity_verified: Boolean(row.identity_verified) }));
        this.followups = (data.followups || []).map(row => ({ ...row, selectedKey: '', reason: '' }));
        this.anomalies = data.orders || [];
      } catch (error) { this.error = error.message; } finally { this.busy = false; }
    },
    async save(row, followup = false) {
      if (this.busy) return;
      if (this.station !== this.currentStation) { this.error = '站点已切换，请刷新身份资料。'; return; }
      if (!String(row.reason || '').trim()) { this.error = '请填写本次修改原因。'; return; }
      if (followup && !row.selectedKey) { this.error = '请明确选择一个客户身份。'; return; }
      this.busy = true; this.error = ''; this.message = '';
      const station = this.station;
      const path = followup ? `/api/customer-identities/followups/${row.id}/link` : `/api/customer-identities/${row.customer_key}/flags`;
      const body = followup ? { customer_key: row.selectedKey, revision: row.identity_revision, reason: row.reason } : { revision: row.revision, reason: row.reason, manually_excluded: row.manually_excluded, suspected_platform: row.suspected_platform, identity_verified: row.identity_verified };
      try {
        await api.request(path, { method: followup ? 'POST' : 'PUT', stationName: station, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        if (this.currentStation !== station) return;
        this.message = '已保存，修改原因及前后值已记录。';
        this.busy = false;
        await this.load();
        this.message = '已保存，修改原因及前后值已记录。';
        if (analysisActions.reloadCustomers) analysisActions.reloadCustomers();
      } catch (error) { this.error = error.message; } finally { this.busy = false; }
    },
    show() {
      this.$refs.dialog.showModal();
      if (!this.station) this.load();
    },
  },
  template: `<dialog ref="dialog" class="customer-identity-review" aria-labelledby="customer-identity-title">
    <div class="identity-review-heading"><h2 id="customer-identity-title">身份核对与待确认跟进</h2><button type="button" autofocus @click="$refs.dialog.close()">关闭</button></div>
    <p>手机号与子编号共同识别客户。同号或同编号冲突需逐一核实后进入个人分析；排除个人分析不会删除经营交易。</p>
    <form @submit.prevent="load"><label>手机号或子编号 <input v-model="query" placeholder="筛选客户身份" /></label> <button type="submit" :disabled="busy">刷新身份资料</button></form>
    <p v-if="station">当前资料：{{ station }} · 每次最多显示200条，可输入手机号或子编号缩小范围。</p>
    <p v-if="error" role="alert">{{ error }}</p><p v-if="message" role="status">{{ message }}</p>
    <ul class="customer-identity-items"><li v-for="row in identities" :key="row.customer_key">
      <strong>{{ row.phone }} · 子编号 {{ row.customer_id }}</strong>
      <div><label><input type="checkbox" v-model="row.identity_verified" />已逐一核对身份</label> <label><input type="checkbox" v-model="row.manually_excluded" />人工排除个人分析</label> <label><input type="checkbox" v-model="row.suspected_platform" />疑似平台账户</label></div>
      <p v-if="row.exclusion_reason || row.platform_reason || row.verification_reason">已有原因：{{ row.exclusion_reason || row.platform_reason || row.verification_reason }}</p>
      <label>修改原因 <input v-model="row.reason" maxlength="500" /></label> <button type="button" :disabled="busy" @click="save(row)">保存身份标记</button>
    </li></ul>
    <p v-if="!identities.length && station">没有匹配的完整客户身份。</p>
    <h3>待确认旧跟进</h3><div v-for="row in followups" :key="row.id"><p>原子编号 {{ row.customer_id }} · {{ row.note }}</p>
      <label>关联身份 <select v-model="row.selectedKey"><option value="">请选择一个身份</option><option v-for="identity in identities" :key="identity.customer_key" :value="identity.customer_key">{{ identity.phone }} · {{ identity.customer_id }}</option></select></label>
      <label>关联原因 <input v-model="row.reason" maxlength="500" /></label> <button type="button" :disabled="busy" @click="save(row, true)">关联原跟进</button>
    </div><p v-if="!followups.length">没有待确认旧跟进。</p>
    <h3>缺少身份字段的订单</h3><ul><li v-for="row in anomalies" :key="row.order_record_id">订单记录 {{ row.order_record_id }}：手机号 {{ row.phone || '缺失' }} · 子编号 {{ row.customer_id || '缺失' }}</li></ul>
  </dialog>`,
};
