import { reactive } from 'vue';
import { PetrolStationAPI as api } from './api.js';
import { requestDecision } from './decision-dialog.js';

export const historyProtection = reactive({ enabled: true, revision: null, allowed_from: '', allowed_to: '', busy: false, error: '', loadError: '', notice: '', backup_path: '' });
const endpoint = '/api/system/history-protection';
let monitoring = false;

export function acceptProtection(value) {
  if (!value || typeof value.enabled !== 'boolean' || !Number.isInteger(value.revision)) return;
  if (historyProtection.revision !== null && (value.revision < historyProtection.revision || (value.revision === historyProtection.revision && value.allowed_to < historyProtection.allowed_to))) return;
  Object.assign(historyProtection, value);
}
export function effectivePermissions(permissions) {
  if (!permissions?.business_date || historyProtection.revision === null || permissions.protection_revision > historyProtection.revision || (permissions.protection_revision === historyProtection.revision && permissions.allowed_to > historyProtection.allowed_to)) return permissions;
  const future = permissions.business_date > historyProtection.allowed_to;
  const old = historyProtection.enabled && permissions.business_date < historyProtection.allowed_from;
  return { ...permissions, can_modify: !future && !old, allowed_from: historyProtection.allowed_from,
    allowed_to: historyProtection.allowed_to, read_only_reason: future ? 'future_business_date' : old ? 'outside_30_day_window' : '' };
}
export function dateReadOnly(permissions) {
  const day = effectivePermissions(permissions);
  return day?.can_modify === false && day.read_only_reason !== 'outside_30_day_window';
}

export async function refreshProtection() {
  try { acceptProtection(await api.request(endpoint, { cache: 'no-store' })); historyProtection.loadError = ''; }
  catch (error) { historyProtection.loadError = `保护状态读取失败：${error.message}`; }
}
export function monitorProtection() {
  if (monitoring) return;
  monitoring = true;
  api.setHistoryUnlockHandler(async (dates, current) => {
    await refreshProtection();
    if (historyProtection.loadError) throw new api.ApiError(historyProtection.loadError, { status: 409 });
    if (!current()) return false;
    if (!historyProtection.enabled) return true;
    const changed = await changeProtection(false, dates, current);
    if (!changed && historyProtection.error) throw new api.ApiError(historyProtection.error, { status: 409 });
    return changed;
  });
  let inFlight = false;
  async function refreshVisible() {
    if (document.hidden || inFlight) return;
    inFlight = true;
    try { await refreshProtection(); } finally { inFlight = false; }
  }
  refreshVisible();
  document.addEventListener('visibilitychange', refreshVisible);
  window.addEventListener('focus', refreshVisible);
  window.addEventListener('storage', event => {
    if (!document.hidden && event.key === 'petrol-history-protection-change') refreshProtection();
  });
  window.setInterval(refreshVisible, 5000);
}
export async function changeProtection(enabled, dates = [], current = () => true) {
  if (historyProtection.busy || historyProtection.revision === null) return false;
  historyProtection.busy = true;
  historyProtection.error = ''; historyProtection.notice = '';
  try {
    const revision = historyProtection.revision;
    if (!enabled) {
      const answer = await requestDecision({ title: dates.length ? '关闭历史保护并继续本次操作？' : '关闭历史数据修改保护？',
        text: (dates.length ? dates.join('、') + ' 超出最近30天范围。' : '') + '关闭后，本机全部站点均可修改历史资料。',
        note: '系统会先备份并校验数据。可随时恢复保护，下次启动程序也会自动恢复。',
        cancel: false, className: 'workflow-price-detail-dialog', actionsClass: 'workflow-price-detail-actions',
        buttons: [{ label: '取消', value: false, className: 'ghost-button' }, { label: dates.length ? '关闭保护并继续' : '备份并关闭保护', value: true, className: 'danger-button' }],
      }).promise;
      if (!answer || !current()) return false;
    }
    const response = await api.request(endpoint, { method: 'PUT', timeout: 300000,
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled, expected_revision: revision,
        confirmed: !enabled, reason: enabled ? '恢复历史数据修改保护' : '确认完整备份后开放历史资料纠错' }) });
    acceptProtection(response);
    historyProtection.notice = enabled ? '已恢复日期限制，已经完成的修改已保留。' : '完整备份已校验，保护已关闭。';
    try { window.localStorage.setItem('petrol-history-protection-change', String(Date.now())); } catch { /* Server polling also refreshes other tabs. */ }
    return true;
  } catch (error) {
    historyProtection.error = error.message;
    await refreshProtection();
    return false;
  } finally { historyProtection.busy = false; }
}
export const HistoryProtectionControl = {
  setup: () => ({ state: historyProtection, changeProtection }),
  template: `<section class="module-card settings-card history-protection-settings">
    <div class="panel-heading"><h2>历史数据修改保护</h2></div>
    <p>作用范围：本机全部站点，切换站点不改变此设置。每次启动程序自动开启保护。</p>
    <label><input type="checkbox" role="switch" aria-label="历史数据修改保护" :checked="state.enabled" :disabled="state.busy || state.revision === null" @change="$event.target.checked = state.enabled; changeProtection(!state.enabled)">历史数据修改保护（{{ state.enabled ? '已开启' : '已关闭' }}）</label>
    <p>默认开启，仅最近30天（含今天）可修改。关闭后可纠正更早的历史资料；未来日期始终禁止修改。导入或修改更早日期时，可在原操作中确认关闭保护。</p>
    <p>关闭前需确认并自动创建完整备份（数据库、各站点上传来源和已生成报表）；备份失败不得关闭。重新开启保留已经完成的修改。删除来源只需确认，无需填写原因。</p>
    <p v-if="state.busy" role="status">正在处理保护设置；关闭时正在创建并校验完整备份，请稍候…</p>
    <p v-if="state.backup_path">最近关闭前完整备份：{{ state.backup_path }}</p>
    <p v-if="state.notice" role="status">{{ state.notice }}</p><p v-if="state.error || state.loadError" role="alert">{{ state.error || state.loadError }}</p>
  </section>`,
};
export const HistoryProtectionBanner = {
  setup: () => ({ state: historyProtection, changeProtection }),
  template: `<aside v-if="state.revision !== null && !state.enabled" class="history-protection-banner" role="status">
    <strong>历史数据保护已关闭</strong><span>本机全部站点可修订历史资料，下次启动程序自动恢复保护。</span>
    <button type="button" class="secondary-button" :disabled="state.busy" @click="changeProtection(true)">恢复历史数据保护</button>
    <span v-if="state.error" role="alert">{{ state.error }}</span>
  </aside>`,
};
