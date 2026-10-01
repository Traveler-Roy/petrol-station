import { PetrolStationAPI as api } from './api.js';
import { PetrolAppBridge } from './app-context.js';
import { navigation } from './navigation.js';
import template from './operating-analysis.html';

const copy = value => JSON.parse(JSON.stringify(value));
const blankTarget = () => ({ sales_settlement_target: '', net_liters_target: '', source: '' });
const blankTeam = day => ({ attendant: '', team_name: '', effective_from: day, effective_to: '', source: '' });
const today = () => { const value = new Date(); return `${value.getFullYear()}-${String(value.getMonth()+1).padStart(2,'0')}-${String(value.getDate()).padStart(2,'0')}`; };

export const OperatingAnalysis = {
  template,
  data: () => ({ cutoff: today(), loadedCutoff: '', station: '', busy: false, saving: false, error: '', notice: '', overview: null, comparison: null,
    currentStart: '', currentEnd: '', previousStart: '', previousEnd: '', mappingRows: [],
    target: blankTarget(), targetBaseline: '', targetRevision: 0, targetReason: '',
    team: blankTeam(today()), teamBaseline: '', teamKey: '', teamRevision: 0, teamReason: '',
    epoch: 0, unregister: null }),
  computed: {
    active() { return navigation.view === 'analytics'; },
    targetDirty() { return Boolean(this.targetBaseline && (JSON.stringify(this.target) !== this.targetBaseline || this.targetReason.trim())); },
    teamDirty() { return Boolean(this.teamBaseline && (JSON.stringify(this.team) !== this.teamBaseline || this.teamReason.trim())); },
    metrics() { return [['sales_settlement','销售结算','元'],['net_cash_inflow','资金净流入','元'],['net_liters','确认泵码净销量','升'],['fuel_receivable','优惠前油品应收','元'],['unexplained_difference','待核对差额','元']]; },
    yoy() { return this.overview?.year_over_year; },
    displayedComparison() { return this.comparison || this.yoy; },
    teamRows() { return [...(this.overview?.teams?.teams || []), { ...(this.overview?.teams?.unmatched || {}), team_name: '未匹配班组' }]; },
  },
  watch: { active(value) { if (value) this.reload(); } },
  mounted() {
    this.resetTeam();
    window.addEventListener('petrol:station-changed', this.stationChanged);
    window.addEventListener('petrol:app-bridge-ready', this.bridgeReady);
    window.addEventListener('beforeunload', this.beforeUnload);
    this.bridgeReady();
  },
  beforeUnmount() {
    this.epoch++; this.unregister?.();
    window.removeEventListener('petrol:station-changed', this.stationChanged);
    window.removeEventListener('petrol:app-bridge-ready', this.bridgeReady);
    window.removeEventListener('beforeunload', this.beforeUnload);
  },
  methods: {
    bridgeReady() {
      if (!this.unregister) this.unregister = PetrolAppBridge.registerDraftGuard?.(() => this.guard(), { owner: `operating-analysis-${this.$.uid}`, scope: 'global', isActive: () => this.active });
      if (this.active && api.currentStationName()) this.reload();
    },
    beforeUnload(event) { if (this.targetDirty || this.teamDirty || this.saving) { event.preventDefault(); event.returnValue = ''; } },
    resetTeam() { this.teamKey = ''; this.teamRevision = 0; this.team = blankTeam(this.cutoff); this.teamBaseline = JSON.stringify(this.team); this.teamReason = ''; },
    stationChanged() {
      this.epoch++; this.overview = null; this.comparison = null; this.station = api.currentStationName(); this.loadedCutoff = ''; this.target = blankTarget(); this.targetBaseline = ''; this.targetReason = ''; this.resetTeam(); this.busy = false; this.saving = false; this.error = ''; this.notice = '';
      if (this.active) this.reload();
    },
    scope(epoch, station, cutoff) { return epoch === this.epoch && station === api.currentStationName() && cutoff === this.cutoff; },
    text(value, unit = '') { if (value === null || value === undefined || value === '') return '待补录／样本不足'; return `${Number(value).toLocaleString('zh-CN',{maximumFractionDigits:2})}${unit ? ` ${unit}` : ''}`; },
    changeText(change) { if (!change || change.status === 'insufficient') return '样本不足'; if (change.status === 'new') return '新增'; if (change.status === 'zero_base') return '基期为零'; return `${this.text(change.absolute_change)}（${this.text(change.percent_change,'%')}）`; },
    async reload() {
      if (this.saving || !this.cutoff || !api.currentStationName()) return;
      if ((this.targetDirty || this.teamDirty) && !await this.guard()) { this.cutoff = this.loadedCutoff || this.cutoff; return; }
      const epoch = ++this.epoch, station = api.currentStationName(), cutoff = this.cutoff;
      this.station = station; this.busy = true; this.error = ''; this.notice = ''; this.overview = null; this.comparison = null;
      try {
        const [overview, mappings] = await Promise.all([
          api.request(`/api/analytics/operating?cutoff=${encodeURIComponent(cutoff)}`, { stationName: station }),
          api.request('/api/analytics/team-mappings', { stationName: station }),
        ]);
        if (!this.scope(epoch,station,cutoff)) return;
        this.overview = overview; this.mappingRows = mappings.mappings; this.loadedCutoff = cutoff;
        this.target = { ...blankTarget(), ...(overview.target.data ? { sales_settlement_target: overview.target.data.sales_settlement_target ?? '', net_liters_target: overview.target.data.net_liters_target ?? '', source: overview.target.data.source } : {}) };
        this.targetBaseline = JSON.stringify(this.target); this.targetRevision = overview.target.revision; this.targetReason = '';
        this.resetTeam(); this.currentStart = cutoff.slice(0,7)+'-01'; this.currentEnd = cutoff;
        this.previousStart = overview.year_over_year.previous.start; this.previousEnd = overview.year_over_year.previous.end;
      } catch (error) { if (this.scope(epoch,station,cutoff)) this.error = error.message; }
      finally { if (this.scope(epoch,station,cutoff)) this.busy = false; }
    },
    async compare() {
      if (this.busy || this.saving) return;
      const epoch = this.epoch, station = this.station, cutoff = this.cutoff;
      this.busy = true; this.error = ''; this.comparison = null;
      try {
        const params = new URLSearchParams({ start: this.currentStart, end: this.currentEnd, previous_start: this.previousStart, previous_end: this.previousEnd, cutoff });
        const result = await api.request(`/api/analytics/compare?${params}`, { stationName: station });
        if (this.scope(epoch,station,cutoff)) this.comparison = result;
      } catch (error) { if (this.scope(epoch,station,cutoff)) this.error = error.message; }
      finally { if (this.scope(epoch,station,cutoff)) this.busy = false; }
    },
    async saveTarget() {
      if (this.saving || this.busy || !this.targetBaseline) return false;
      if (!this.targetReason.trim()) { this.error = '请填写目标维护原因。'; return false; }
      const epoch = this.epoch, station = this.station, cutoff = this.cutoff;
      this.saving = true; this.error = '';
      try {
        const result = await api.request(`/api/analytics/targets/${this.loadedCutoff.slice(0,7)}`, { stationName: station, method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ data: this.target, expected_revision: this.targetRevision, reason: this.targetReason }) });
        if (!this.scope(epoch,station,cutoff)) return false;
        this.targetRevision = result.revision; this.targetBaseline = JSON.stringify(this.target); this.targetReason = ''; this.notice = '月目标已保存；刷新分析后更新完成率。'; return true;
      } catch (error) { if (this.scope(epoch,station,cutoff)) this.error = error.message; return false; }
      finally { if (this.scope(epoch,station,cutoff)) this.saving = false; }
    },
    async editTeam(row) {
      if (this.saving || this.busy || (this.teamDirty && !await this.guard())) return;
      this.team = { attendant: row.attendant, team_name: row.team_name, effective_from: row.effective_from, effective_to: row.effective_to || '', source: row.source };
      this.teamKey = row.mapping_key; this.teamRevision = row.revision; this.teamReason = ''; this.teamBaseline = JSON.stringify(this.team);
    },
    async newTeam() { if (!this.saving && !this.busy && (!this.teamDirty || await this.guard())) this.resetTeam(); },
    async saveTeam() {
      if (this.saving || this.busy) return false;
      if (!this.teamReason.trim()) { this.error = '请填写班组维护原因。'; return false; }
      const epoch = this.epoch, station = this.station, cutoff = this.cutoff;
      this.saving = true; this.error = '';
      try {
        const result = await api.request(`/api/analytics/team-mappings${this.teamKey ? '/' + encodeURIComponent(this.teamKey) : ''}`, { stationName: station, method: this.teamKey ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ data: this.team, expected_revision: this.teamRevision, reason: this.teamReason }) });
        if (!this.scope(epoch,station,cutoff)) return false;
        this.mappingRows = result.mappings; this.resetTeam(); this.notice = '班组映射已保存；刷新分析后更新班组归属。'; return true;
      } catch (error) { if (this.scope(epoch,station,cutoff)) this.error = error.message; return false; }
      finally { if (this.scope(epoch,station,cutoff)) this.saving = false; }
    },
    async guard() {
      if (this.saving) return false;
      if (!this.targetDirty && !this.teamDirty) return true;
      const choice = await PetrolAppBridge.askUnsaved?.();
      if (choice === 'save') { if (this.targetDirty && !await this.saveTarget()) return false; return !this.teamDirty || await this.saveTeam(); }
      if (choice === 'discard') { this.target = copy(JSON.parse(this.targetBaseline || '{}')); this.targetReason = ''; this.team = copy(JSON.parse(this.teamBaseline)); this.teamReason = ''; return true; }
      return false;
    },
    async openFinancial() {
      if (!await this.guard()) return;
      if (await PetrolAppBridge.selectBusinessDate?.(this.cutoff)) await PetrolAppBridge.showView?.('report-preview');
    },
  },
};
