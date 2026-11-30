import { buildReportSaveOperations } from './report-save-operations.js';
import { parseAmount } from './report-cell-input.js';
import {createReportSession} from './report-session.js';
import {createReportSaveCoordinator} from './report-save-coordinator.js';
import {createReportEditHistory} from './report-edit-history.js';
import {createTankClosingActions} from './tank-closing-actions.js';
import { saveOutcome } from './save-outcome.js';
import { dateReadOnly } from './business-date-permissions.js';
import { requestDecision } from './decision-dialog.js';
import { PetrolAppBridge } from "./app-context.js";
import { PetrolStationAPI } from "./api.js";
import { computed, nextTick, ref, watch, onBeforeUnmount, toRaw } from "vue";
import { TabulatorFull as Tabulator } from "tabulator-tables";
import { ReportSheet } from './report-sheet.js';
import { FinancialFactEditor } from './financial-fact-editor.js';
import { reportFields, reportFactDirty, salesReferenceRows } from './report-fact-scope.js';
import "tabulator-tables/dist/css/tabulator.min.css";


const reportSaveCancelled = Symbol('report-save-cancelled');

function currentBusinessDate() {
  return PetrolAppBridge?.getBusinessDate?.() || document.getElementById("business-day-select")?.value || "";
}

function currentStationName() {
  return PetrolAppBridge?.getStationName?.() || "";
}

const SIGNATURE_LABELS = {
  handover_leader: '交班班长', takeover_leader: '接班班长',
  cashier: '收银员', bookkeeper: '记账员',
};

function isEditorMountActive(mountId) {
  const mount = document.getElementById(mountId);
  if (!mount?.isConnected) return false;
  for (let node = mount; node; node = node.parentElement) {
    if (node.hidden || node.getAttribute?.("aria-hidden") === "true") return false;
  }
  const view = mount.closest?.(".view-panel");
  return !view || view.classList.contains("active");
}

// F01：请求统一走 PetrolStationAPI（/api.js，先于本 bundle 加载）：每个标签页在本地
// 状态持有自己的站点，请求显式携带 X-Station，避免多标签切站后按全局活动站点串站。

function formatValue(value, format) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value !== "number") return String(value);
  if (format === "count") return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 }).format(value);
  return new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value);
}

const historyArrow = `<svg class="report-history-arrow" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M8 3.5 3.5 8 8 12.5M4 8h10.5a6 6 0 0 1 0 12H7"/></svg>`;

export const PreviewWorkbench = {
  components: { FinancialFactEditor, ReportSheet },
  props: { todayMode: { type: Boolean, default: false } },
  template: `
    <div class="preview-shell" style="overflow-anchor:none" :class="{ 'today-handover-shell': todayMode, 'payment-preview-shell': reviewWorkspace, 'payment-print-mode': reviewWorkspace && printPreview, 'worksheet-review-shell': reviewWorkspace && activeReport !== 'payment' }" @keydown="historyKeydown">
      <p v-if="readOnly" class="preview-status-message" role="status">未来业务日只读。可查询、下载和按已保存资料重新生成。</p>
      <template v-if="todayMode">
        <header class="today-handover-heading"><span class="analytics-eyebrow">报表资料</span><h2>在报表中补录与核对</h2><p>切换三张报表，点击黄色格填写走字、回罐、单价和实际收款。生成前自动保存；资料未齐也可出报，缺项另行提醒。</p></header>
      </template>
      <div class="preview-sticky-header">
        <header v-if="!reviewWorkspace" class="preview-context-bar">
          <h1>报表预览</h1>
          <span class="preview-data-status" :class="{ warning: error }">● {{ reportStateLabel }}</span>
          <div class="preview-top-actions" role="group" aria-label="报表操作">
            <button class="report-history-button report-history-undo" type="button" :disabled="!canUndo || readOnly || loading || busy || formalActionPending || financialEditor?.actionBusy" title="Ctrl+Z" @click="undoLastChange">${historyArrow}撤销上一步修改</button>
            <button class="report-history-button report-history-redo" type="button" :disabled="!canRedo || readOnly || loading || busy || formalActionPending || financialEditor?.actionBusy" title="Ctrl+Y / Ctrl+Shift+Z" @click="redoLastChange">${historyArrow}恢复上一步修改</button>
            <button type="button" :disabled="!canUndoAll || readOnly || reviewLocked" @click="undoAll">撤销全部修改</button>
            <button v-if="todayMode" type="button" class="preview-save-button" :disabled="!canSaveChanges" @click="saveChanges">保存修改</button>
            <button type="button" class="primary" :disabled="!selectedDate || busy || formalActionPending || financialEditor?.actionBusy" @click="generateFormal($event)">{{ formalActionPending ? '正在生成…' : '生成报表' }}</button>
          </div>
        </header>
        <div class="preview-navigation">
          <nav class="preview-tabs" role="tablist" aria-label="报表类型">
            <button v-for="report in reportTabs" :key="report.key" type="button" role="tab"
              :class="{ active: activeReport === report.key }" :aria-selected="activeReport === report.key" :disabled="busy || loading || formalActionPending || financialEditor?.actionBusy"
              :title="dirtyReports.includes(report.key) ? '有未保存修改' : null" :aria-label="report.title"
              @click="switchReport(report.key)">{{ report.title }}<span v-if="dirtyReports.includes(report.key)" class="preview-section-badge" aria-hidden="true">未保存</span></button>
          </nav>

          <div v-if="reviewWorkspace" class="payment-mode-switch" role="group" aria-label="报表视图">
            <button type="button" :aria-pressed="!printPreview" :disabled="reviewLocked" @click="setPrintPreview(false)">数据核对</button>
            <button type="button" :aria-pressed="printPreview" :disabled="reviewLocked" @click="setPrintPreview(true)">打印预览</button>
          </div>
          <nav v-if="activeReportModel && !payload?.printable_sheets" class="preview-section-tabs" role="tablist" aria-label="当前报表区块">
            <button v-for="section in sections" :key="section.key" type="button" role="tab"
              :class="{ active: activeSection === section.key }" :aria-selected="activeSection === section.key"
              @click="switchSection(section.key)">
              {{ section.title }}<span v-if="sectionChangeCount(section.key)" class="preview-section-badge">{{ sectionChangeCount(section.key) }}</span>
            </button>
          </nav>
        </div>
      </div>

      <div v-if="activeReport === 'handover' && payload && !reviewWorkspace" class="preview-tank-shortcut">
        <button type="button" @click="jumpToTankActions">油罐接班 / 交班操作 <span aria-hidden="true">↓</span></button>
      </div>

      <div class="preview-body">
        <main class="preview-workspace">
          <div v-if="reviewWorkspace && !printPreview" class="payment-toolbar">
            <div class="payment-legend" role="group" aria-label="单元格标记">
              <span><i class="payment-edit-key" aria-hidden="true"></i>可编辑</span>
              <span><i class="sheet-marker-example sheet-marker-manual" aria-hidden="true"></i>手动修改</span>
              <span><i class="sheet-marker-example sheet-marker-auto" aria-hidden="true"></i>联动计算</span>
            </div>
            <div class="payment-tools preview-top-actions" role="group" aria-label="编辑和报表操作">
              <button class="report-history-button report-history-undo" type="button" title="Ctrl+Z" aria-label="撤销上一步修改" :disabled="reviewLocked || readOnly || !canUndo" @click="undoLastChange">${historyArrow}撤销</button>
              <button class="report-history-button report-history-redo" type="button" title="Ctrl+Y / Ctrl+Shift+Z" aria-label="恢复上一步修改" :disabled="reviewLocked || readOnly || !canRedo" @click="redoLastChange">${historyArrow}重做</button>
              <button type="button" :disabled="loading || !reportSheet" @click="reportSheet?.openReview(null)">变更记录</button>
              <details class="payment-more">
                <summary><svg viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="currentColor"><circle cx="4" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="20" cy="12" r="1.8"/></svg>更多</summary>
                <div @click="$event.currentTarget.parentElement.open=false">
                  <button type="button" :disabled="reviewLocked || readOnly || !canUndoAll" @click="undoAll">撤销全部修改</button>
                  <button type="button" :disabled="reviewLocked" @click="downloadPreview">下载预览版</button>
                </div>
              </details>
            </div>
          </div>
          <nav v-if="activeReport === 'handover' && reportSheet?.worksheetReview && reportSheet.sheets[0]?.screen_sections?.length"
            class="handover-section-nav" aria-label="交接班核对分区">
            <button v-for="part in reportSheet.sheets[0].screen_sections" :key="part.key" type="button"
              :aria-pressed="reportSheet.handoverTab === part.key" @click="selectHandoverSection(part.key, $event.currentTarget)">{{ part.label }}</button>
            <button v-if="reportSheet.handoverTab === 'tanks'" type="button" class="worksheet-download" :disabled="reviewLocked" @click="downloadPreview">下载预览版</button>
          </nav>
      <FinancialFactEditor ref="financialEditor" :key="financialEditorKey" managed report-inline :handover-draft-tiers="parkedDrafts.get('handover')?.frame.facts.price_tiers" :initial-view="payload.financial_view" :active-report="activeReport" @loaded="financialFactsLoaded" @draft-change="scheduleFactPreview" @entry-applied="revealFactGroup" :external-busy="busy || formalActionPending || printPreview" v-if="payload && selectedDate" :business-date="payload.business_date || selectedDate" :station-name="payload.station_name" :managed-permissions="payload.mutation_permissions" @saved="financialFactsSaved" />
          <nav v-if="false" class="today-work-tabs" role="tablist" aria-label="班结录入项目">
            <button v-for="tab in todayWorkflowTabs" :key="tab.key" type="button" role="tab"
              :class="{ active: activeReport === tab.report && activeSection === tab.section }"
              :aria-selected="activeReport === tab.report && activeSection === tab.section"
              @click="switchTodayWorkTab(tab)">
              {{ tab.title }}<span v-if="sectionChangeCount(tab.section, tab.report)" class="preview-section-badge">{{ sectionChangeCount(tab.section, tab.report) }}</span>
            </button>
          </nav>

          <section v-if="!reviewWorkspace && (reviewPending || reviewConfirmed)" class="report-review-confirm">
            <p>确认原综合班报与订单差异已逐项核对。</p>
            <button type="button" :disabled="!canConfirmReview" @click="confirmReportReview">{{ reviewActionLabel }}</button>
          </section>
          <p v-if="factPreviewError" role="alert">计算结果暂未更新：{{ factPreviewError }} <button type="button" @click="scheduleFactPreview">重试计算</button></p>
          <div v-if="activeReportModel?.meta?.price_detail_stale" class="preview-notice" role="alert"><strong>人工快报明细需复核</strong>：订单、分类、密度或历史依据变化；已保留人工值，请核对后重新保存。</div>
          <div v-if="error && activeReportModel" class="preview-notice" role="alert">⚠ {{ error }} <button type="button" @click="exportSaveDiagnostics">导出诊断信息</button> <button v-if="errorStage === 'reload'" type="button" :disabled="busy || loading" @click="retrySavedRefresh">重试刷新</button> <button v-if="hasPendingSave" type="button" :disabled="busy || loading" @click="recoverPendingSave">核对上次保存并重新读取</button></div>
          <div v-if="loading && !refreshing" class="report-preview-loading"><strong>正在生成所见即所得预览…</strong><span>数据不会离开本机</span></div>
          <div v-else-if="error && !activeReportModel" class="preview-error"><strong>暂时无法显示预览</strong><span>{{ error }}</span><button type="button" @click="loadPreview()">重新读取</button></div>
          <div v-else-if="!activeReportModel" class="preview-error"><strong>请选择已有订单的业务日</strong><span>导入订单后即可预览。</span></div>
          <ReportSheet @locate-input="locateSheetInput" @edit-state="settleFactPreview" @interaction-state="settleFactPreview" @structure-change="refreshSheetStructure" v-else-if="payload?.printable_sheets" ref="reportSheet" :merge-toolbar-host="mergeToolbarHost" :key="JSON.stringify([stationName,selectedDate,activeReport])" :payment-review="reviewWorkspace && activeReport === 'payment' && !printPreview" :worksheet-review="reviewWorkspace && activeReport !== 'payment' && !printPreview" :print-preview="reviewWorkspace && printPreview" :sheets="payload.printable_sheets[activeReport]" :sheet-tabs="activeReport==='sales'" :editor="financialEditor" :apply-legacy="applySheetLegacy" :resolve-legacy-key="sheetLegacyKey" :legacy-row-action="changeSheetTankRow" :legacy-changes="changes" :missing-legacy-keys="tankValidationShown ? tankClosingMissing.map(item=>item.key) : []" :read-only="readOnly || (reviewWorkspace && printPreview)" :calculating="factPreviewBusy"  :busy="busy || loading || factPreviewStructurePending || formalActionPending || financialEditor?.actionBusy">
            <template #worksheet-tools><button type="button" class="worksheet-download" :disabled="reviewLocked" @click="downloadPreview">下载预览版</button></template>
            <template #section-actions="{ section }">
              <div v-if="activeReport === 'handover' && section.key === 'tanks' && !printPreview" class="preview-tank-tools" role="group" aria-label="油罐接班与交班操作" tabindex="-1">
                <div class="tank-action-item">
                  <div><strong>接班时</strong><span>只填本日接班栏，不需要确认本日交班</span></div>
                  <button type="button" class="tank-action-read" :disabled="busy || loading || readOnly || factPreviewBusy || factPreviewStructurePending || formalActionPending || financialEditor?.actionBusy" @click="readPreviousTankClosing"><span aria-hidden="true">↓</span> 读取前日交班</button>
                </div>
                <div class="tank-action-item">
                  <div><strong>交班后</strong><span>填齐并保存本日交班油高、升数后确认，供明天接班使用</span></div>
                  <button type="button" class="tank-action-confirm" :disabled="busy || loading || readOnly || factPreviewBusy || factPreviewStructurePending || formalActionPending || financialEditor?.actionBusy" @click="confirmTankClosing"><span aria-hidden="true">✓</span> 确认本日交班读数</button>
                </div>
                <p v-if="tankReadNotice" class="tank-operation-notice" role="status">{{ tankReadNotice }}<span v-if="tankReadNotice.startsWith('前日交班数据已填入')">{{ hasUnsaved ? ' 请核对后保存。' : ' 接班栏无待保存修改。' }}</span></p>
                <div v-if="tankValidationShown" class="tank-confirm-guidance" role="status">
                  <strong>{{ tankClosingMissing.length ? '尚不能确认：请先填写并保存本日交班读数。' : hasUnsaved ? '交班读数已填齐，请先保存修改，再确认本日交班。' : '交班读数已填齐并保存，可以确认本日交班。' }}</strong>
                  <span v-if="tankClosingMissing.length">缺少以下读数，点击可定位补填（实际为零请填写0）：</span>
                  <div class="tank-missing-links"><button v-for="item in tankClosingMissing" :key="item.key" type="button" :disabled="busy || loading" @click="locateTankClosing(item.key)">{{ item.label }}</button></div>
                </div>
                <p v-if="tankConfirmNotice" class="tank-operation-notice" :class="{'tank-confirm-guidance': tankConfirmProblem}" :role="tankConfirmProblem ? 'alert' : 'status'">{{ tankConfirmNotice }}</p>
              </div>
            </template>
          </ReportSheet>
          <template v-else>
            <section v-if="activeSection === 'summary'" class="preview-summary-cards" aria-label="报表摘要">
              <article v-for="card in activeReportModel.summary_cards" :key="card.label"><span>{{ card.label }}</span><strong>{{ display(card.value, card.format) }}</strong></article>
            </section>
            <section v-if="showTodayPriceDetailEditor" class="today-price-detail-editor" aria-label="快报单价明细录入">
              <header class="today-price-detail-heading">
                <div>
                  <span :class="['preview-caliber-status', priceDetailRequirement?.status === 'missing' ? 'missing' : 'confirmed']">{{ priceDetailRequirement?.status === 'missing' ? '待录入' : '已保存' }}</span>
                  <strong>快报单价明细</strong>
                  <p>按油交接班记录逐条填写单价档和销量。吨数、增减和车流量由系统计算；这里是当天的正式录入入口。</p>
                </div>
                <button type="button" :disabled="busy || readOnly" @click="addPriceDetailRow">新增价档</button>
                <button v-if="activeReportModel.price_reference_block?.rows?.length" type="button" :disabled="busy || readOnly || priceRows.length > 0" @click="adoptPriceReference">采用参考价档作草稿</button>
              </header>
              <div v-if="priceRows.length" class="today-price-entry-table">
                <div class="today-price-entry-head"><span>油品</span><span>单价</span><span>今日销量/L</span><span>前日销量/L</span><span>车流量</span><span>吨数/T</span><span></span></div>
                <div v-for="(row, index) in priceRows" :key="'today-price-' + index" class="today-price-entry-row">
                  <label><span class="sr-only">油品</span><select v-model="row.oil" :disabled="readOnly"><option value="92#">92#</option><option value="95#">95#</option><option value="0#">0#</option></select></label>
                  <label><span class="sr-only">单价</span><input v-model="row.unit_price" type="number" min="0" step="0.01" inputmode="decimal" placeholder="单价" :disabled="readOnly" /></label>
                  <label><span class="sr-only">今日销量</span><input v-model="row.today_volume" type="number" min="0" step="0.01" inputmode="decimal" placeholder="今日销量" :disabled="readOnly" /></label>
                  <label><span class="sr-only">前日销量</span><input v-model="row.previous_volume" type="number" min="0" step="0.01" inputmode="decimal" placeholder="前日销量" :disabled="readOnly" /></label>
                  <output>{{ display(orderTrafficForOil(row.oil), 'count') }}</output>
                  <output>{{ display(priceRowTons(row), 'tons') }}</output>
                  <button type="button" class="today-price-remove" :aria-label="'删除第 ' + (index + 1) + ' 条价档'" :disabled="readOnly" @click="removePriceDetailRow(index)">删除</button>
                </div>
              </div>
              <div v-else class="today-price-entry-empty"><strong>尚未录入价档</strong><span>请依据当天油交接班记录新增首条价档。</span></div>
              <div class="today-price-detail-meta">
                <label>录入人<input v-model="priceDetailRecordedBy" type="text" placeholder="姓名或工号（选填）" :disabled="readOnly" /></label>
                <label>录入依据或修订原因<input v-model="priceDetailReason" type="text" placeholder="油交接班记录、修订说明（修改必填）" maxlength="500" :disabled="readOnly" /></label>
              </div>
              <section class="today-price-check" aria-label="快报明细销量核对">
                <header><strong>按油品核对</strong><span>差异只提示，不会自动改写人工班结数据。</span></header>
                <div class="today-price-check-head"><span>油品</span><span>价档汇总/L</span><span>订单销量/L</span><span>差异/L</span><span>订单车流量</span></div>
                <div v-for="item in priceDetailChecks" :key="item.oil" class="today-price-check-row" :class="{ warning: Math.abs(item.delta) > 0.01 }"><strong>{{ item.oil }}</strong><span>{{ display(item.detailVolume, 'volume') }}</span><span>{{ display(item.orderVolume, 'volume') }}</span><span>{{ item.delta > 0 ? '+' : '' }}{{ display(item.delta, 'volume') }}</span><span>{{ display(item.trafficCount, 'count') }}</span></div>
              </section>
              <footer class="today-price-detail-actions">
                <span>{{ priceRows.length ? '已填写 ' + priceRows.length + ' 条价档；核对并保存后才进入人工快报。财务主指标仍采用确认事实。' : '新增价档后即可保存。' }}</span>
                <button type="button" class="primary" :disabled="busy || readOnly || !priceRows.length" @click="saveTodayPriceDetail">{{ busy ? '正在保存…' : '保存快报明细' }}</button>
              </footer>
            </section>
            <section v-if="!todayMode && activeReport === 'sales' && activeSection === 'price'" class="preview-price-source" :class="{ 'is-missing': priceDetailRequirement?.status === 'missing' }" aria-label="快报明细来源说明">
              <div><strong>{{ priceDetailRequirement?.status === 'missing' ? '快报明细尚未录入' : '快报明细来自已保存的人工录入' }}</strong><p>{{ priceDetailRequirement?.status === 'missing' ? '订单价档仅作参考，不能替代油交接班记录中的人工分档。请在报表中补录并核对。' : '可在下表黄底格做少量修订；保存后会更新同一份班结录入并保留留痕。' }}</p></div>
              <button type="button" @click="openTodayPriceDetail">{{ priceDetailRequirement?.status === 'missing' ? '填写快报明细' : '调整快报明细' }}</button>
            </section>
            <section v-if="showNonOilSummaryEditor" class="preview-non-oil-editor" :class="{ 'is-missing': nonOilRequirement?.status === 'missing' }" aria-label="非油品收款补录">
              <header>
                <div>
                  <span :class="['preview-caliber-status', nonOilRequirement?.status === 'missing' ? 'missing' : 'confirmed']">{{ nonOilRequirement?.status === 'missing' ? '待补录' : '已人工补录' }}</span>
                  <strong>非油品收款</strong>
                  <p>{{ nonOilRequirement?.status === 'missing' ? '订单未提供实际非油品收款，请按实际收款渠道补录；不要将缺失数据当作零元销售。' : '本日已保存人工非油品收款；可在此按实际渠道调整。' }}</p>
                </div>
                <button v-if="!nonOilFormOpen" type="button" :disabled="busy || readOnly" @click="openNonOilEditor">{{ nonOilRequirement?.status === 'missing' ? '补录非油品收款' : '调整非油品收款' }}</button>
              </header>
              <div v-if="nonOilFormOpen" class="preview-non-oil-form">
                <div class="preview-non-oil-inputs">
                  <label v-for="channel in nonOilChannels" :key="channel.key">{{ channel.label }}/元
                    <input type="number" min="0" step="0.01" inputmode="decimal" v-model="nonOilAmounts[channel.key]" :disabled="readOnly" />
                  </label>
                </div>
                <div class="preview-non-oil-actions">
                  <p>合计 <strong>{{ display(nonOilTotal, 'money') }}</strong> 元。保存后会同步更新支付方式拆分与正式收款明细。</p>
                  <div>
                    <button type="button" @click="cancelNonOilEditor">取消</button>
                    <button type="button" :disabled="busy || readOnly || !hasNonOilDraft" class="primary" @click="saveNonOilFromSummary">{{ busy ? '正在保存…' : '保存非油品收款' }}</button>
                    <button type="button" :disabled="busy || readOnly" @click="confirmNoNonOil">确认本日无非油品销售</button>
                  </div>
                </div>
              </div>
            </section>
            <section v-if="activeReport === 'sales' && activeSection === 'summary' && volumeCaliber" class="preview-volume-caliber" aria-label="销售销量口径说明">
              <div class="preview-caliber-intro">
                <strong>{{ activeReportModel.meta?.confirmed_financial ? '销售日报主表使用确认泵码净销量' : '销售日报主表固定使用订单销量' }}</strong>
                <span>{{ activeReportModel.meta?.confirmed_financial ? '已确认毛走字减回罐；应收逐挂牌价档计算，订单量独立用于核对。' : '销售额、单价档、前日对比和历史累计都保持同一订单口径。' }}</span>
              </div>
              <dl v-if="volumeCaliber.meter_available" class="preview-caliber-facts">
                <div><dt>泵码毛走字</dt><dd>{{ display(volumeCaliber.meter_gross, 'volume') }} L</dd></div>
                <div><dt>回罐修订</dt><dd>{{ volumeCaliber.returned === null ? '待补录' : display(volumeCaliber.returned, 'volume') + ' L' }}</dd></div>
                <div><dt>泵码净销量</dt><dd>{{ volumeCaliber.meter_net === null ? '待确认' : display(volumeCaliber.meter_net, 'volume') + ' L' }}</dd></div>
                <div><dt>净差异</dt><dd :class="{ warning: volumeCaliber.status === '需核对' }">{{ volumeCaliber.net_delta === null ? '待确认' : (volumeCaliber.net_delta > 0 ? '+' : '') + display(volumeCaliber.net_delta, 'volume') + ' L' }} · {{ volumeCaliber.status }}</dd></div>
              </dl>
              <p v-else class="preview-caliber-empty">未导入综合班报，泵码口径暂不可对照。</p>
              <div class="preview-caliber-footer">
                <span>{{ volumeCaliber.note }}</span>
                <button v-if="volumeCaliber.meter_available" type="button" @click="switchSection('comparison')">查看逐油品对照</button>
              </div>
            </section>
            <section v-if="activeReport === 'handover' && activeSection === 'classified' && classifiedCaliber" class="preview-classified-caliber" aria-label="分类收款明细操作区">
              <div class="preview-classified-heading">
                <div><span :class="['preview-caliber-status', classifiedCaliber.status]">{{ classifiedCaliber.status === 'confirmed' ? '已确认' : classifiedCaliber.status === 'draft' ? '已暂存 · 未确认' : '待确认' }}</span><strong>{{ classifiedCaliber.source }}</strong></div>
                <details class="preview-help-details"><summary>口径与编辑说明</summary><p>{{ classifiedCaliber.status === 'confirmed' ? '本表为报表最终口径；修改并保存即可更新。' : '价档和渠道升数已按订单推导预填，请对照客户手工交接班表逐行核对、修正后再确认。' }}</p><p>未确认金额采用订单实付；修改草稿中的金额按渠道升数×单价试算，保存确认后采用。矩形粘贴不能跨越只读或合计格。</p></details>
              </div>
              <dl class="preview-classified-facts">
                <div><dt>泵码毛走字</dt><dd>{{ display(classifiedCaliber.meter_volume, 'volume') }} L</dd></div>
                <div><dt>客户表走字</dt><dd>{{ display(classifiedCaliber.walk_volume, 'volume') }} L</dd></div>
                <div><dt>回罐</dt><dd>{{ display(classifiedCaliber.returned, 'volume') }} L</dd></div>
                <div><dt>与泵码差异</dt><dd :class="{ warning: Math.abs(classifiedCaliber.meter_delta) > 0.01 }">{{ classifiedCaliber.meter_delta > 0 ? '+' : '' }}{{ display(classifiedCaliber.meter_delta, 'volume') }} L</dd></div>
                <div><dt>与订单净销量差异</dt><dd :class="{ warning: Math.abs(classifiedCaliber.order_delta) > 0.01 }">{{ classifiedCaliber.order_delta > 0 ? '+' : '' }}{{ display(classifiedCaliber.order_delta, 'volume') }} L</dd></div>
              </dl>
              <div class="preview-cell-legend"><b>金额来源：{{ classifiedCaliber.amount_source }}</b> · 渠道合计－净销量 {{ display(classifiedCaliber.channel_volume_delta, 'volume') }} L
                <span v-for="(delta, i) in classifiedCaliber.row_channel_deltas || []" :key="i" v-show="Math.abs(delta) > 0.01">；第 {{ i + 1 }} 行差异 {{ display(delta, 'volume') }} L</span>
              </div>
              <div class="preview-business-notes">
                <label>差异原因（不平衡确认必填）<input v-model="classifiedImbalanceNote" placeholder="渠道合计与净销量差异的业务原因" :disabled="readOnly"></label>
                <label>交接 / 回罐备注<input v-model="classifiedNote" placeholder="备注将保留到预览与 Excel" :disabled="readOnly"></label>
                <label>修订原因<input v-model="classifiedRevisionReason" placeholder="说明此次修订依据" :disabled="readOnly"></label>
              </div>
              <div class="preview-classified-actions">
                <span>每行左侧的“＋/－”可直接在该行下方插入或删除该行；黄底格可编辑，净销量由总走字数−回罐自动计算。</span>
                <button type="button" @click="addClassifiedRow">在末尾新增价档</button>
                <button type="button" :disabled="classifiedSelectedRow < 0" @click="removeClassifiedRow">删除选中行</button>
                <button type="button" :disabled="busy || readOnly" @click="saveClassifiedDraft">暂存，不采用到正式口径</button>
                <button type="button" class="primary" :disabled="busy || readOnly" @click="saveClassifiedCaliber">{{ classifiedCaliber.status === 'confirmed' ? '保存分类明细' : '确认并采用分类明细' }}</button>
                <button v-if="classifiedCaliber.status === 'confirmed'" type="button" :disabled="busy || readOnly" @click="clearClassifiedCaliber">清除已保存明细，恢复订单推导</button>
              </div>
            </section>
            <section v-if="activeBlock && !showTodayPriceDetailEditor" :key="activeBlock.title" class="preview-sheet-block">
              <header>{{ activeBlock.title }}</header>
              <div v-if="activeReport === 'payment' && activeSection === 'customer'" class="preview-cell-legend"><b>按客户班结收款明细列序展示</b>；{{ activeReportModel.meta?.confirmed_financial ? '销售数量采用确认泵码净量，应收逐挂牌价档计算。优惠栏展示有凭证的明确优惠；待核对差额在确认财务汇总单列。空白表示缺项或不适用。' : '黄底金额可修订；应收金额采用订单参考口径。' }}</div>
              <div v-if="activeSection === 'split'" class="preview-cell-legend">{{ activeReportModel.meta?.confirmed_financial ? '渠道随原始表带入，历史渠道保留。点击本表收款格修订。' : '黄底虚线格可修改，合计与差额即时联动。' }}</div>
              <div v-if="activeReport === 'handover' && activeSection === 'guns'" class="preview-cell-legend"><b>综合班报共 {{ activeReportModel.meta?.gun_count || activeBlock.rows.length }} 把枪</b>；数据已自动带入，黄底品种、接班/交班字码可编辑，走字数自动计算；油枪行数不与下方客户分类价档行数相等。</div>
              <div v-if="activeReport === 'handover' && activeSection === 'guns' && activeReportModel.gun_totals" class="preview-cell-legend"><b>班报原始 {{ display(activeReportModel.gun_totals.original_volume, 'volume') }} L</b> · 修订后 {{ display(activeReportModel.gun_totals.revised_volume, 'volume') }} L · 差异 {{ display(activeReportModel.gun_totals.revision_delta, 'volume') }} L</div>
              <div v-if="activeReport === 'handover' && activeSection === 'classified' && !activeReportModel.meta?.confirmed_financial" class="preview-cell-legend"><b>油品、单价、总走字数、回罐与各渠道升数可编辑</b>；净销量=总走字数−回罐，白底只读并自动计算；未确认时为订单推导预填，可整表清空后按客户实际表手工填写。</div>
              <div v-if="activeReport === 'payment' && activeSection === 'split' && !activeReportModel.meta?.confirmed_financial" class="preview-cell-legend"><button type="button" :disabled="busy || readOnly" @click="jumpToNonOilSummary">在订单收款汇总补录非油品收款</button><button type="button" :disabled="busy || readOnly" @click="confirmNoNonOil">确认本日无非油品销售</button><span>零金额记录不代表人工确认；有销售可在订单收款汇总就地补录，保存后会同步本表。</span></div>
              <div v-if="cellInputError" class="preview-input-error" role="alert">{{ cellInputError }}</div>
              <div class="preview-grid-scroll"><div :data-block-title="activeBlock.title" :ref="setActiveGridContainer" class="preview-grid"></div></div>
              <div v-if="!todayMode && activeReport === 'payment' && activeSection === 'split' && !activeReportModel.meta?.confirmed_financial" class="preview-inline-savebar" :class="{ 'has-changes': changes.length }">
                <span>{{ changes.length ? '本次有 ' + changes.length + ' 处未保存修改；保存后才会更新对应待补录状态。' : '黄底格修改后，请在这里保存；非油品收款与油品/会员充值对账是两项独立口径。' }}</span>
                <button type="button" class="primary" :disabled="!hasUnsaved || busy || readOnly" @click="saveChanges">{{ busy ? '正在保存…' : '保存拆分表修改' }}</button>
              </div>
              <div v-if="!todayMode && activeReport === 'payment' && activeSection === 'customer' && !activeReportModel.meta?.confirmed_financial" class="preview-inline-savebar" :class="{ 'has-changes': changes.length }">
                <span>{{ changes.length ? '本次有 ' + changes.length + ' 处未保存修改；保存后重新计算客户对照页。' : '黄底金额可直接修订，差额随实收金额即时更新。' }}</span>
                <button type="button" class="primary" :disabled="!hasUnsaved || busy || readOnly" @click="saveChanges">{{ busy ? '正在保存…' : '保存收款修订' }}</button>
              </div>
              <div v-if="!todayMode && (activeReport !== 'payment' || !['customer', 'split'].includes(activeSection)) && hasUnsaved" class="preview-inline-savebar has-changes">
                <span>本次修改尚未保存。</span><button type="button" class="primary" :disabled="busy || readOnly" @click="saveChanges">{{ busy ? '正在保存…' : '保存修改' }}</button>
              </div>
              <div v-if="todayMode && activeSection !== 'classified'" class="today-handover-savebar">
                <span>{{ changes.length ? '本次有 ' + changes.length + ' 处未保存修改' : '系统数据已带入，可直接核对；只有修改后才需要保存。' }}</span>
                <button type="button" class="primary" :disabled="!hasUnsaved || busy || readOnly" @click="saveChanges">{{ busy ? '正在保存…' : '保存全部修改' }}</button>
              </div>
            </section>
          </template>
          <p v-if="cellInputError && payload?.printable_sheets" role="alert">{{cellInputError}}</p>
          <button v-if="payload?.printable_sheets && !reviewWorkspace" type="button" :disabled="!canSaveChanges" @click="saveChanges">保存修改</button>
          <details v-if="!payload?.printable_sheets && !todayMode && inlineRequirements.length" class="preview-pending-details">
            <summary>待补录与待确认（{{ inlineRequirements.length }} 项）</summary>
            <div v-for="req in inlineRequirements" :key="req.key" class="preview-req-card">
              <header><strong>{{ requirementLabel(req) }}</strong><small>{{ req.value_summary }}</small></header>
              <p v-if="requirementImpact(req)" class="preview-req-impact">{{ requirementImpact(req) }}</p>
              <template v-if="['payment_review', 'non_oil'].includes(req.key)">
                <button v-if="req.key === 'non_oil'" type="button" class="preview-req-jump" @click="jumpToNonOilSummary">在订单收款汇总补录</button>
                <button v-else type="button" class="preview-req-jump" @click="jumpToSplit">去拆分表黄底格直接修改</button>
                <button v-if="req.key === 'payment_review'" type="button" class="preview-req-jump" :disabled="busy || readOnly" @click="confirmPaymentReview">我已核对，系统参考值正确</button>
              </template>
              <template v-else-if="req.key === 'classified_sales'">
                <button type="button" class="preview-req-jump" @click="jumpToClassified">去分类收款明细表核对并确认</button>
              </template>
              <template v-else-if="req.key === 'return_oil' || req.key === 'shift_cash'">
                <div class="preview-req-form">
                  <label v-if="req.key === 'return_oil'" v-for="oil in returnOilRows" :key="oil.oil">{{ oil.oil }} 回罐/L
                    <input type="number" min="0" step="0.01" inputmode="decimal" v-model="oil.liters" placeholder="没有回罐填 0" :disabled="readOnly" />
                  </label>
                  <label v-if="req.key === 'shift_cash'">交班表现金/元
                    <input type="number" min="0" step="0.01" inputmode="decimal" v-model="shiftCashInput" placeholder="按交班表实际现金填写" :disabled="readOnly" />
                  </label>
                  <label>交班人<input type="text" v-model="handoverPerson" placeholder="选填" :disabled="readOnly" /></label>
                  <button type="button" class="primary" :disabled="busy || readOnly" @click="saveHandoverRequirement(req.key)">保存{{ req.label }}</button>
                </div>
              </template>
              <template v-else-if="req.key === 'tank_inventory'">
                <div class="preview-req-form">
                  <div v-for="tank in tankRows" :key="tank.tank_no + tank.oil" class="preview-tank-row">
                    <strong>{{ tank.tank_no }}号罐·{{ tank.oil }}</strong>
                    <label>接班升数<input type="number" min="0" step="0.01" inputmode="decimal" v-model="tank.opening_liters" :disabled="readOnly" /></label>
                    <label>交班升数<input type="number" min="0" step="0.01" inputmode="decimal" v-model="tank.closing_liters" :disabled="readOnly" /></label>
                  </div>
                  <button type="button" class="primary" :disabled="busy || readOnly" @click="saveTankReadings">保存油罐库存</button>
                </div>
              </template>
              <template v-else-if="req.key === 'price_detail'">
                <div class="preview-req-form">
                  <div v-for="(row, i) in priceRows" :key="i" class="preview-price-row">
                    <label>油品<input type="text" v-model="row.oil" :disabled="readOnly" /></label>
                    <label>单价<input type="number" min="0" step="0.01" v-model="row.unit_price" :disabled="readOnly" /></label>
                    <label>今日销量/L<input type="number" min="0" step="0.01" v-model="row.today_volume" :disabled="readOnly" /></label>
                    <label>前日销量/L<input type="number" min="0" step="0.01" v-model="row.previous_volume" :disabled="readOnly" /></label>
                    <label>车流量<input type="number" min="0" step="1" v-model="row.traffic_count" :disabled="readOnly" /></label>
                    <button type="button" class="preview-req-remove" @click="priceRows.splice(i, 1)">删除</button>
                  </div>
                  <div class="preview-req-actions">
                    <button type="button" @click="priceRows.push({ oil: '92#', unit_price: '', today_volume: '', previous_volume: '', traffic_count: '' })">新增一行</button>
                    <button type="button" class="primary" :disabled="busy || readOnly || !priceRows.length" @click="savePriceDetail">保存快报明细</button>
                  </div>
                </div>
              </template>
            </div>
          </details>
          <p v-if="!todayMode && successNotice" class="preview-success" role="status">✓ {{ successNotice }}</p>
          <div v-if="!todayMode && selectedDate && !loading && activeReportModel && !reviewWorkspace" class="preview-secondary-actions"><button type="button" :disabled="busy || formalActionPending" @click="downloadPreview">下载预览版</button><span v-if="missingCount">{{ formalBlockedText }}</span></div>
        </main>
      </div>
      <footer v-if="reviewWorkspace" class="payment-footer">
        <div ref="mergeToolbarHost" v-show="!printPreview && reportSheet?.selectedMergeCount"></div>
        <template v-if="printPreview || !reportSheet?.selectedMergeCount">
          <span v-if="dirtyReportNames.length" role="status">未保存 · {{ dirtyReportNames.join('、') }}</span>
          <span v-else-if="reviewPending">{{ activeReport === 'handover' ? '请核对油枪读数与价档明细' : '请逐项核对班报与订单差异' }}</span>
          <span v-else-if="generationState === 'stale' && !error" role="status">已保存，需重新生成</span>
          <span v-else-if="!reviewConfirmed || printPreview">{{ paymentConfirmationLabel }}</span>
        </template>
        <div class="payment-footer-actions">
          <button v-if="printPreview" type="button" :disabled="reviewLocked" @click="downloadPreview">下载预览版</button>
          <button v-if="!printPreview" type="button" :disabled="!canSaveChanges" @click="saveChanges">保存草稿</button>
          <button v-if="!printPreview && (reviewPending || reviewConfirmed)" type="button" :class="{ primary: canConfirmReview }" :disabled="!canConfirmReview" @click="confirmReportReview">{{ reviewActionLabel }}</button>
          <button type="button" :disabled="reviewLocked" @click="generateFormal($event)">{{ formalActionPending ? '正在生成…' : '生成报表' }}</button>
        </div>
      </footer>
    </div>
  `,
  setup(props) {
    const removeListeners = [];
    function listen(type, handler) {
      window.addEventListener(type, handler);
      removeListeners.push(() => window.removeEventListener(type, handler));
    }
    onBeforeUnmount(() => {
      removeListeners.forEach(remove => remove());
      unregisterDraftGuard?.();
      groupedEditor?.cancel();
      gridInstances.forEach(table => table.destroy());
    });

    const reportSheet = ref(null);
    const mergeToolbarHost = ref(null);
    const todayMode = props.todayMode;
    const loading = ref(false);
    const refreshing = ref(false);
    let viewportIntent = 0, pendingViewport = null;
    for (const event of ['wheel','touchmove','pointerdown']) listen(event, () => { viewportIntent += 1; });
    listen('keydown', event => { if (['ArrowUp','ArrowDown','PageUp','PageDown','Home','End',' '].includes(event.key)) viewportIntent += 1; });
    function captureViewport(requestId) {
      return {requestId,intent:viewportIntent,x:Number(window.scrollX||0),y:Number(window.scrollY||0),
        holders:[...(reportSheet.value?.$el?.querySelectorAll?.('.report-paper-scroll')||[])].map(node=>({node,x:node.scrollLeft,y:node.scrollTop}))};
    }
    function restoreViewport() {
      const snapshot=pendingViewport;
      if(!snapshot)return;
      requestAnimationFrame(()=>{
        if(snapshot!==pendingViewport || snapshot.requestId!==previewRequestId || snapshot.intent!==viewportIntent)return;
        for(const item of snapshot.holders)if(item.node.isConnected){item.node.scrollLeft=item.x;item.node.scrollTop=item.y;}
        window.scrollTo?.(snapshot.x,snapshot.y);
      });
    }
    async function selectHandoverSection(key, button) {
      const top = button.getBoundingClientRect().top;
      if (!reportSheet.value?.selectHandover(key)) return;
      await nextTick();
      if (!button.isConnected) return;
      const shift = button.getBoundingClientRect().top - top;
      if (Math.abs(shift) > 1) window.scrollTo(window.scrollX, window.scrollY + shift);
    }
    const error = ref("");
    const errorStage = ref(null);
    const formalActionPending = ref(false);
    const selectedDate = ref("");
    const stationName = ref("");
    const payload = ref(null);
    const supplementReasonDrafts = new Map();
    const readOnly = computed(() => dateReadOnly(payload.value?.mutation_permissions));
    const model = ref(null);
    const activeReport = ref(todayMode ? "sales" : "payment");
    const notice = ref("");
    const successNotice = ref("");
    const generationState = ref("loaded");
    const cellInputError = ref("");
    const missingCount = ref(0);
    const busy = ref(false);
    let previewDownloadPending = false;
    const changes = ref([]);
    const returnOilRows = ref([{ oil: "92#", liters: "" }, { oil: "95#", liters: "" }, { oil: "0#", liters: "" }]);
    const shiftCashInput = ref("");
    const handoverPerson = ref("");
    const signatureValues = ref({});
    let signatureBaseline = {};
    const classifiedImbalanceNote = ref("");
    const classifiedNote = ref("");
    const classifiedRevisionReason = ref("");
    const tankRows = ref([]);
    const priceRows = ref([]);
    const priceDetailRecordedBy = ref("");
    const priceDetailReason = ref("");
    const nonOilFormOpen = ref(false);
    const nonOilAmounts = ref({});
    const nonOilFormBaseline = ref("");
    const classifiedSelectedRow = ref(-1);
    const tankSelectedRow = ref(-1);
    const shiftRevision = ref(0);
    const activeSection = ref(todayMode ? "comparison" : "customer");
    const gridContainers = new Map();
    const gridInstances = new Map();
    const baselineValues = new Map();
    let groupedEditor = null;
    let previewRequestId = 0;
    let reportScopeGeneration = 0;
    let baselinePayload = null;
    let loadedDate = "";
    let loadedStation = "";
    let baselineForms = "";
    const savedReportFrames = new Map();
    const parkedDrafts = ref(new Map());
    let activeDraftContext = null;
    const resetMissingFields = ref(false);
    const reportSession = createReportSession(() => ({date:selectedDate.value, station:currentStationName()}));
    const captureSaveContext = reportSession.capture, isCurrentSaveContext = reportSession.isCurrent;
    function formValues() {
      return {
        returnOil: returnOilRows.value, cash: shiftCashInput.value, person: handoverPerson.value,
        price: priceRows.value, priceReason: priceDetailReason.value, pricePerson: priceDetailRecordedBy.value,
        classifiedImbalanceNote: classifiedImbalanceNote.value, classifiedNote: classifiedNote.value,
        classifiedRevisionReason: classifiedRevisionReason.value,
      };
    }
    function formSnapshot() { return JSON.stringify(formValues()); }
    function hasFormDraft() { return Boolean(baselineForms && baselineForms !== formSnapshot()); }
    const nonOilChannels = [
      { key: "现金", label: "现金", splitKey: "split.非油品销售.现金" },
      { key: "富友", label: "富友", splitKey: "split.非油品销售.富友收款" },
      { key: "易宝", label: "易宝", splitKey: "split.非油品销售.易宝收款" },
      { key: "会员卡", label: "会员卡", splitKey: "split.非油品销售.本站会员卡消费" },
      { key: "电汇", label: "电汇", splitKey: "split.非油品销售.电汇" },
    ];
    function nonOilSnapshot() { return JSON.stringify(nonOilAmounts.value); }
    const hasNonOilDraft = computed(() => Boolean(nonOilFormBaseline.value && nonOilFormBaseline.value !== nonOilSnapshot()));
    const nonOilTotal = computed(() => Math.round(nonOilChannels.reduce((sum, channel) => sum + (parseAmount(nonOilAmounts.value[channel.key]) ?? 0), 0) * 100) / 100);
    const financialEditor = ref(null);
    const financialEditorKey = ref(0);
    const hasUnsaved = computed(() => changes.value.length > 0 || hasFormDraft() || hasNonOilDraft.value || Boolean(financialEditor.value?.dirty) || Boolean(reportSheet.value?.draftDirty));
    const canSaveChanges = computed(() => Boolean(selectedDate.value && hasUnsaved.value && !readOnly.value && !loading.value && !busy.value && !formalActionPending.value && !financialEditor.value?.actionBusy));
    const reviewWorkspace = computed(() => !todayMode && Boolean(payload.value?.printable_sheets?.[activeReport.value]?.length));
    const printPreview = ref(false);
    const reviewLocked = computed(() => loading.value || busy.value || formalActionPending.value || financialEditor.value?.actionBusy);
    const reviewPending = computed(() => payload.value?.report_readiness?.missing_items?.some(item => item.code === 'shift_confirmation_missing'));
    const reviewConfirmationPending = ref(false);
    const reviewConfirmed = computed(() => {
      const confirmation = payload.value?.financial_view?.report_confirmation || payload.value?.report_confirmation;
      return !reviewPending.value && confirmation?.has_report && (confirmation.status === 'confirmed' || confirmation.saved_confirmed);
    });
    const canConfirmReview = computed(() => !reviewLocked.value && !readOnly.value && !reviewConfirmationPending.value
      && (reviewPending.value || (reviewConfirmed.value && hasUnsaved.value)));
    const reviewActionLabel = computed(() => reviewConfirmationPending.value ? '正在保存并核对…'
      : reviewConfirmed.value && !hasUnsaved.value ? '已确认核对' : '保存并确认核对');
    const paymentConfirmationLabel = computed(() => {
      if (reviewPending.value) return '待确认';
      if (reviewConfirmed.value) return '已确认';
      const confirmation = payload.value?.financial_view?.report_confirmation || payload.value?.report_confirmation;
      return confirmation && !confirmation.has_report ? '未上传班报' : '核对状态待更新';
    });
    async function setPrintPreview(print) {
      if (print === printPreview.value || reviewLocked.value || !(await commitActiveEditor())) return;
      printPreview.value = print;
    }
    watch([activeReport, selectedDate, stationName], () => { printPreview.value = false; });
    const reportStateLabel = computed(() => error.value
      ? ({ load: "数据读取失败", save: "本次修改未保存", pending: "保存结果待确认", reload: "修改已保存，但页面刷新失败", read: "前日交班读取失败", confirm: "交班读数确认失败", "confirm-blocked": "尚不能确认本日交班", "confirm-pending": "交班确认结果待核对" }[errorStage.value] || "操作失败")
      : loading.value ? "正在读取" : hasUnsaved.value ? "有未保存修改" : generationState.value === "generated" ? "已生成最新报表" : generationState.value === "stale" ? "已保存，需重新生成" : "已载入保存数据");
    function clearOperationError() {
      error.value = "";
      errorStage.value = null;
    }
    function showSaveError(caught, fallback) {
      if (caught === reportSaveCancelled) return;
      if (error.value && ["reload", "pending", "save"].includes(errorStage.value)) return;
      errorStage.value = "save";
      error.value = caught?.message || fallback;
    }
    const reportWarnings = computed(() => [...new Set([...(activeReportModel.value?.warnings || []), ...(activeReportModel.value?.meta?.warnings || [])])]);
    const reportNotes = computed(() => [...new Set(activeReportModel.value?.notes || [])].filter((note) => !reportWarnings.value.includes(note)));
    let nextRowId = 0;
    const rowIds = new WeakMap();
    function rowId(row) {
      const mountPrefix = todayMode ? "today-workbench" : "report-preview";
      if (!rowIds.has(row)) rowIds.set(row, `${mountPrefix}-preview-row-${++nextRowId}`);
      return rowIds.get(row);
    }
    function allBlocks() {
      return [payload.value?.payment, payload.value?.sales, payload.value?.handover]
        .flatMap((report) => Object.entries(report || {}).filter(([key]) => key.endsWith("_block")).map(([, block]) => block)).filter(Boolean);
    }
    function stopGrids() {
      groupedEditor?.cancel();
      gridInstances.forEach((instance) => instance.destroy());
      gridInstances.clear();
    }
    function activeEditorCell(table) {
      const current = table?.modules?.edit?.currentCell;
      // Tabulator clears currentCell to false, not null. Some adapters expose
      // the public CellComponent directly rather than the internal Cell.
      if (!current) return null;
      const component = typeof current.getComponent === "function" ? current.getComponent() : current;
      return component && typeof component.getElement === "function" ? component : null;
    }
    async function commitActiveEditor() {
      if (reportSheet.value && !reportSheet.value.commit()) return false;
      if (groupedEditor && !groupedEditor.commit()) {
        cellInputError.value ||= "请先完成当前单元格输入，或按 Esc 取消。";
        return false;
      }
      for (const table of gridInstances.values()) {
        const cell = activeEditorCell(table);
        if (!cell) continue;
        const input = cell.getElement().querySelector("input,textarea,select");
        if (input) input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", keyCode: 13, bubbles: true }));
        await nextTick();
        if (activeEditorCell(table)) {
          cellInputError.value ||= "请先完成当前单元格输入，或按 Esc 取消。";
          return false;
        }
      }
      return true;
    }
    async function guardNavigation() {
      if (busy.value || formalActionPending.value || financialEditor.value?.actionBusy) return false;
      const validInput = await commitActiveEditor();
      if (!hasUnsaved.value && !parkedDrafts.value.size) return validInput;
      const choice = await PetrolAppBridge?.askUnsaved?.(todayMode ? {} : { leavingPreview: true, reports: dirtyReportNames.value });
      if (choice === "save") {
        if (!validInput) return false;
        try {
          await persistOpenReports();
          return true;
        } catch (caught) {
          showSaveError(caught, "保存修改失败，请重试。");
          return false;
        }
      }
      if (choice === "discard") {
        await loadPreview(loadedDate, { discardDraft: true, discardOtherReports: true });
        return !error.value;
      }
      return false;
    }
    let registeredDraftBridge = null;
    let unregisterDraftGuard = null;
    function ensureDraftGuardRegistered() {
      const bridge = PetrolAppBridge;
      if (!bridge?.registerDraftGuard || bridge === registeredDraftBridge) return;
      unregisterDraftGuard?.();
      unregisterDraftGuard = bridge.registerDraftGuard(guardNavigation, {
        owner: todayMode ? "today-workbench" : "report-preview-workbench",
        scope: todayMode ? "today" : "report-preview",
        isActive: () => isEditorMountActive(todayMode ? "today-handover-app" : "report-preview-app"),
      });
      registeredDraftBridge = bridge;
    }
    ensureDraftGuardRegistered();

    const REPORT_DEFS = [
      { key: "sales", title: "销售日报" },
      { key: "payment", title: "班结收款明细" },
      { key: "handover", title: "油交接班表" },
    ];
    const PREVIEW_DOWNLOAD_TYPES = {
      sales: "sales_daily",
      payment: "payment_detail",
      handover: "shift_handover",
    };
    const reportTabs = REPORT_DEFS;
    const dirtyReports = computed(() => reportTabs.filter(report => report.key === activeReport.value
      ? hasUnsaved.value : parkedDrafts.value.has(report.key)).map(report => report.key));
    const dirtyReportNames = computed(() => reportTabs.filter(report => dirtyReports.value.includes(report.key)).map(report => report.title));
    const reportModel = computed(() => payload.value?.[activeReport.value] || null);
    const activeReportModel = computed(() => reportModel.value);
    const volumeCaliber = computed(() => payload.value?.sales?.volume_caliber || null);
    const classifiedCaliber = computed(() => payload.value?.handover?.classified_caliber || null);
    const REPORT_SECTIONS = {
      sales: [{ key: "summary", blockKey: "summary_block" }, { key: "comparison", blockKey: "comparison_block" }, { key: "price", blockKey: "price_block" }, { key: "price_reference", blockKey: "price_reference_block" }, { key: "order_reference", blockKey: "order_price_reference_block" }, { key: "classified_reference", blockKey: "classified_price_reference_block" }, { key: "financial", blockKey: "financial_block" }],
      payment: [{ key: "customer", blockKey: "customer_block" }, { key: "summary", blockKey: "summary_block" }, { key: "split", blockKey: "split_block" }, { key: "store", blockKey: "store_block" }, { key: "pending", blockKey: "pending_block" }, { key: "financial", blockKey: "financial_block" }],
      handover: [{ key: "guns", blockKey: "gun_block" }, { key: "classified", blockKey: "classified_block" }, { key: "tanks", blockKey: "tank_block" }, { key: "tiers", blockKey: "tier_block" }, { key: "channels", blockKey: "channel_block" }, { key: "financial", blockKey: "financial_block" }],
    };
    const TODAY_HANDOVER_SECTIONS = [
      { key: "guns", blockKey: "gun_block", title: "油枪走字" },
      { key: "classified", blockKey: "classified_block", title: "分类收款明细" },
      { key: "tanks", blockKey: "tank_block", title: "现存实体油罐库存" },
    ];
    const TODAY_PRICE_SECTIONS = [{ key: "price", blockKey: "price_block", title: "快报单价明细" }];
    const TODAY_WORK_TABS = [
      { key: "price", report: "sales", section: "price", title: "快报单价明细" },
      { key: "guns", report: "handover", section: "guns", title: "油枪走字" },
      { key: "classified", report: "handover", section: "classified", title: "分类收款明细" },
      { key: "tanks", report: "handover", section: "tanks", title: "现存实体油罐库存" },
    ];
    function todaySectionsForReport(reportKey = activeReport.value) {
      return reportKey === "sales" ? TODAY_PRICE_SECTIONS : TODAY_HANDOVER_SECTIONS;
    }
    const todayWorkflowTabs = computed(() => TODAY_WORK_TABS.filter((tab) => Boolean(payload.value?.[tab.report]?.[tab.section === "price" ? "price_block" : tab.section === "guns" ? "gun_block" : tab.section === "classified" ? "classified_block" : "tank_block"])));
    const sections = computed(() => {
      const report = activeReportModel.value;
      if (!report) return [];
      
      // 新前端连接尚未重启的旧后端时，后端可能没有新增区块。
      // 只展示真实存在的 block，避免把 classified_reference 这类内部键
      // 当成页签标题，并避免用户点进没有表格的空白页。
      return (REPORT_SECTIONS[activeReport.value] || [])
        .filter((def) => Boolean(report[def.blockKey]))
        .map((def) => ({ ...def, title: report[def.blockKey].title }));
    });
    const activeBlock = computed(() => {
      const def = sections.value.find((item) => item.key === activeSection.value);
      return def && activeReportModel.value ? activeReportModel.value[def.blockKey] : null;
    });
    function sectionChangeCount(sectionKey, reportKey = activeReport.value) {
      return changes.value.filter((change) => {
        if (reportKey === "payment" && sectionKey === "summary") return change.key === "shift_cash";
        if (reportKey === "payment" && sectionKey === "split") return change.key.startsWith("split.");
        if (reportKey === "sales" && sectionKey === "price") return change.key.startsWith("price.");
        if (reportKey === "handover" && sectionKey === "classified") return change.key.startsWith("classified.");
        if (reportKey === "handover" && sectionKey === "tanks") return change.key.startsWith("tank.");
        return false;
      }).length;
    }
    async function switchSection(sectionKey) {
      if (!(await commitActiveEditor())) return;
      cellInputError.value = "";
      activeSection.value = sectionKey;
      await nextTick();
      renderBlocks();
    }

    const blocks = computed(() => activeReportModel.value
      ? sections.value.map((section) => activeReportModel.value[section.blockKey]).filter(Boolean)
      : []);
    async function guardReportBoundary(reportKey) {
      if (busy.value || formalActionPending.value || financialEditor.value?.actionBusy) return false;
      if (!(await commitActiveEditor())) return false;
      if (reportKey===activeReport.value) return true;
      if (hasUnsaved.value) {
        const editor = financialEditor.value;
        editHistory.record();
        parkedDrafts.value.set(activeReport.value, {
          frame: captureUndoFrame(), section: activeSection.value,
          sheet: reportSheet.value?.activeSheet, handoverTab: reportSheet.value?.handoverTab,
          context: activeDraftContext || {
            financialRevision: editor?.revision, reportToken: editor?.reportTokens?.[activeReport.value],
            shiftRevision: shiftRevision.value, supplements: baselinePayload?.supplements,
            supplementRevisions: baselinePayload?.supplement_revisions,
          },
        });
      }
      rememberReportHistory();
      return true;
    }
    let reportSwitchPending = false;
    async function selectReport(reportKey, sectionKey, resumeSection = false) {
      if (reportSwitchPending) return false;
      reportSwitchPending = true;
      try {
        const changed=reportKey!==activeReport.value;
        if (!(await guardReportBoundary(reportKey))) return false;
        if (!changed) {
          await switchSection(sectionKey);
          return true;
        }
        await showReport(reportKey, sectionKey, resumeSection);
        return true;
      } finally {
        reportSwitchPending = false;
      }
    }
    async function showReport(reportKey, sectionKey, resumeSection = false) {
      editHistory.state.loading = true;
      invalidateFactPreview();
      try {
        const outgoing = savedReportFrames.get(activeReport.value);
        if (outgoing) await restoreUndoFrame(JSON.parse(JSON.stringify(outgoing)), { recalculate: false, render: false });
        const incoming = parkedDrafts.value.get(reportKey);
        parkedDrafts.value.delete(reportKey);
        activeDraftContext = incoming?.context || null;
        cellInputError.value = "";
        activeReport.value = reportKey;
        activeSection.value = resumeSection && incoming ? incoming.section : sectionKey;
        const frame = incoming?.frame || savedReportFrames.get(reportKey);
        if (frame) await restoreUndoFrame(JSON.parse(JSON.stringify(frame)), { recalculate: Boolean(incoming || (reportKey === 'sales' && parkedDrafts.value.has('handover'))) });
        else { await nextTick(); renderBlocks(); }
        if (resumeSection && incoming) {
          if (reportKey === 'sales' && incoming.sheet) reportSheet.value?.selectSheet(incoming.sheet);
          if (reportKey === 'handover' && incoming.handoverTab) reportSheet.value?.selectHandover(incoming.handoverTab);
        }
        resumeReportHistory();
      } finally {
        editHistory.state.loading = false;
      }
    }
    async function switchReport(reportKey) {
      return selectReport(reportKey, REPORT_SECTIONS[reportKey]?.[0]?.key || "summary", true);
    }
    async function switchTodayWorkTab(tab) {
      return selectReport(tab.report, tab.section);
    }
    const factPreviewBusy = ref(false);
    const factPreviewStructurePending = ref(false), factPreviewError = ref('');
    function refreshSheetStructure() { factPreviewStructurePending.value = true; scheduleFactPreview(); }
    let factPreviewTimer = null, factPreviewSequence = 0;
    let factPreviewInFlight = false, factPreviewQueued = false, pendingFactPreview = null;
    function invalidateFactPreview() {
      window.clearTimeout(factPreviewTimer); factPreviewSequence++;
      factPreviewQueued = false; pendingFactPreview = null; factPreviewBusy.value = false;
      factPreviewStructurePending.value = false; factPreviewError.value = '';
    }
    onBeforeUnmount(invalidateFactPreview);
    function scheduleFactPreview() {
      window.clearTimeout(factPreviewTimer);
      factPreviewSequence++; pendingFactPreview = null; factPreviewQueued = false; factPreviewError.value = '';
      factPreviewBusy.value = true;
      factPreviewTimer = window.setTimeout(() => { factPreviewQueued = true; void refreshFactPreview(); }, 180);
    }
    async function settleFactPreview(editing) {
      if (editing) return;
      await nextTick();
      const result = pendingFactPreview;
      if (!result || reportSheet.value?.editing || reportSheet.value?.scrolling || reportSheet.value?.pointerActive) return;
      const { sequence, scope, document, next } = result;
      pendingFactPreview = null;
      if (sequence !== factPreviewSequence || !isCurrentSaveContext(scope) ||
          document !== JSON.stringify(financialEditor.value?.document) || busy.value) return;
      // Keep the active input's DOM and descriptor stable until editing ends.
      for (const [report, keys] of Object.entries({sales:['summary_block','comparison_block','price_reference_block','financial_block'], payment:['customer_block','summary_block','split_block','store_block','financial_block'], handover:['classified_block','tier_block','channel_block','financial_block']})) {
        for (const key of keys) if (next[report]?.[key]) payload.value[report][key] = next[report][key];
        payload.value[report].summary_cards = next[report].summary_cards;
      }
      payload.value.fact_settlement = next.fact_settlement;
      payload.value.printable_sheets = next.printable_sheets;
      factPreviewStructurePending.value = false;
      await nextTick(); renderBlocks();
    }
    async function refreshFactPreview() {
      if (factPreviewInFlight || !factPreviewQueued) return;
      factPreviewQueued = false;
      const sequence = factPreviewSequence;
      const editor = financialEditor.value;
      if (!editor?.baseline || !payload.value || editor.actionBusy || busy.value) {
        if (sequence === factPreviewSequence) factPreviewBusy.value = false;
        return;
      }
      const scope = captureSaveContext(), document = JSON.stringify(editor.document);
      const handover = activeReport.value === 'sales' && editor.document.sales_follow_handover
        ? parkedDrafts.value.get('handover')?.frame.facts : null;
      factPreviewInFlight = true;
      factPreviewBusy.value = true;
      try {
        const next = await PetrolStationAPI.request(`/api/business-days/${encodeURIComponent(scope.date)}/report-draft-preview`, {
          method:'POST', stationName:scope.station, headers:{'Content-Type':'application/json'},
          body:JSON.stringify({compact:true, report_scope:activeReport.value, reset_missing_fields:resetMissingFields.value, data:editor.document, ...(handover ? {handover_preview:handover} : {}), expected_revision:editor.revision, reason:editor.reason, report_edits:{...Object.fromEntries(changes.value.map(c=>[c.key,c.key.startsWith('signature.')?signatureValues.value[c.key.slice('signature.'.length)]:findCell(c.key)?.cell.value])),...(changes.value.some(c=>c.key.startsWith('tank.'))?{tank_rows:tankRows.value}:{})}}),
        });
        if (sequence !== factPreviewSequence || !isCurrentSaveContext(scope) || document !== JSON.stringify(editor.document) || busy.value) return;
        pendingFactPreview = { sequence, scope, document, next };
        await settleFactPreview(false);
      } catch (caught) { if (sequence === factPreviewSequence && isCurrentSaveContext(scope)) factPreviewError.value = caught.message; }
      finally {
        factPreviewInFlight = false;
        if (sequence === factPreviewSequence) factPreviewBusy.value = false;
        if (factPreviewQueued) void refreshFactPreview();
      }
    }
    async function locateSheetInput({sheet,address}) {
      if(address.startsWith('@pump:')){
        if(await switchReport('handover')===false)return;
        await nextTick();
        const [,index,field]=address.split(':');
        const focused=await reportSheet.value?.focusTarget(t=>t.group==='pumps' && t.index===Number(index) && t.field===field);
        if(!focused && reviewWorkspace.value) reportSheet.value?.selectHandover('guns');
        return;
      }
      const report=Object.keys(payload.value?.printable_sheets||{}).find(key=>payload.value.printable_sheets[key].some(item=>item.name===sheet));
      if(!report)return;
      if(await switchReport(report)===false)return;await nextTick();
      const target=payload.value.printable_sheets[report].find(item=>item.name===sheet);
      if(target?.rows.some(row=>row.cells.some(cell=>cell.address===address)))await reportSheet.value?.locateReview(sheet,address);
    }
    async function revealFactGroup(group) {
      if (group === 'price_tiers') await switchSection(activeReport.value === 'sales' ? 'price_reference' : 'tiers');
      if (group === 'pumps') await switchSection(activeReport.value === 'sales' ? 'comparison' : 'classified');
    }
    async function locateMissing(item = {}) {
      const code = item.code || '';
      if (code.includes('shift_confirmation')) { document.querySelector('.report-review-confirm')?.scrollIntoView({block:'center'}); return; }
      if(code==='recharge_bonus_mismatch'){
        await switchReport('payment');await reportSheet.value?.focusTarget(t=>t.group==='report'&&t.field==='recharge_bonus_total');return;
      }
      if(/refund|discount/.test(code))return;
      const group = /received|channel|settlement/.test(code) ? 'settlements' : /price|allocation/.test(code) ? 'price_tiers' : /pump|return/.test(code) ? 'pumps' : null;
      if (group) {
        await switchReport(group==='settlements'?'payment':'handover');
        const matches=t=>t.group===group && (!item.channel_id || t.channel_id===item.channel_id) && (item.row==null || t.index===item.row) && (!item.oil || financialEditor.value?.document?.[group]?.[t.index]?.oil===item.oil);
        const required={pumps:['oil','gross_liters','returned_liters'],price_tiers:['oil','unit_price','net_liters'],settlements:['fuel_sales','non_oil_sales','recharge_principal','recharge_bonus']};
        // A missing return must focus its empty return cell, not the already
        // filled gross reading at the beginning of the same report row.
        const missing=(t,c)=>matches(t) && required[group]?.includes(t.field) && (c?.value==null || c.value==='');
        let focused=await reportSheet.value?.focusTarget(missing);
        if(!focused && group==='price_tiers')focused=await reportSheet.value?.focusTarget((t,c)=>t.group==='pumps' && ['gross_liters','returned_liters'].includes(t.field) && (!item.oil || financialEditor.value?.document?.pumps?.[t.index]?.oil===item.oil) && (c?.value==null || c.value===''));
        if(!focused)focused=await reportSheet.value?.focusTarget(matches);
        if(!focused && group==='pumps') {
          if(reviewWorkspace.value) reportSheet.value?.selectHandover('guns');
          return;
        }
        if(!focused) {
          if (reviewWorkspace.value && group==='price_tiers') {
            if (!reportSheet.value?.selectHandover('prices')) return;
            await nextTick();
          }
          const button=Array.from(reportSheet.value?.$el.querySelectorAll('.worksheet-row-actions button, .sheet-row-controls button') || []).find(node=>node.getClientRects().length);
          button?.scrollIntoView({block:'center'});button?.focus();
        }
      } else { await reportSheet.value?.focusTarget(() => true); }
    }
    async function confirmReportReview() {
      if (reviewConfirmationPending.value || reviewLocked.value || readOnly.value || !selectedDate.value) return;
      const scope = captureSaveContext();
      reviewConfirmationPending.value = true;
      try {
        await persistChanges();
        if (!isCurrentSaveContext(scope)) return;
        busy.value = true;
        const info = await PetrolStationAPI.request(`/api/business-days/${encodeURIComponent(scope.date)}`, {stationName:scope.station});
        if (!isCurrentSaveContext(scope)) return;
        await PetrolStationAPI.request(`/api/business-days/${encodeURIComponent(scope.date)}/confirm-shift-report`, {method:'POST',stationName:scope.station,headers:{'Content-Type':'application/json'},body:JSON.stringify({confirmed_by:'',reason:'',expected_revision:info.shift_report?.confirmation_revision})});
        if (!isCurrentSaveContext(scope)) return;
        await loadPreview(scope.date, {fromSave:true}); await PetrolAppBridge?.refreshBusinessDay?.(scope.date); successNotice.value = '班报核对已确认，可以生成报表；未登记财务签字。';
      } catch (caught) { if (caught !== reportSaveCancelled && isCurrentSaveContext(scope)) error.value = caught.message; }
      finally {
        reviewConfirmationPending.value = false;
        if (isCurrentSaveContext(scope)) busy.value = false;
      }
    }
    const canGenerateFormal = computed(() => Boolean(selectedDate.value) && payload.value?.report_readiness?.can_generate === true);
    async function financialFactsSaved() {
      const date = selectedDate.value, station = currentStationName();
      await loadPreview();
      if (date === selectedDate.value && station === currentStationName() && PetrolAppBridge?.getBusinessDate?.() === date) {
        await PetrolAppBridge?.refreshBusinessDay?.(date);
      }
    }
    const missingRequirements = computed(() =>
      (payload.value?.supplement_requirements || []).filter((item) => item.status === "missing"));
    const inlineRequirements = computed(() => missingRequirements.value.filter((item) => !["tank_inventory", "price_detail"].includes(item.key)));
    const nonOilRequirement = computed(() =>
      (payload.value?.supplement_requirements || []).find((item) => item.key === "non_oil") || null);
    const priceDetailRequirement = computed(() =>
      (payload.value?.supplement_requirements || []).find((item) => item.key === "price_detail") || null);
    const showTodayPriceDetailEditor = computed(() => activeReport.value === "sales" && activeSection.value === "price");
    function orderSummaryForOil(oil) {
      const reference = payload.value?.sales?.meta?.order_reference_by_oil;
      if (reference) return { volume: reference[oil]?.volume ?? null, traffic: reference[oil]?.traffic ?? null, tons: null };
      const row = (payload.value?.sales?.summary_block?.rows || []).find((item) => item?.[0]?.value === oil);
      return {
        volume: Number(row?.[1]?.value) || 0,
        traffic: Number(row?.[5]?.value) || 0,
        tons: Number(row?.[2]?.value) || 0,
      };
    }
    function orderTrafficForOil(oil) {
      return orderSummaryForOil(oil).traffic;
    }
    function priceRowTons(row) {
      const volume = parseAmount(row?.today_volume);
      if (volume === null) return null;
      if (payload.value?.sales?.meta?.confirmed_financial) {
        const density = payload.value.sales.meta.density_by_oil?.[row?.oil];
        return density === undefined || density === null ? null : Math.round(volume * Number(density) * 10) / 10000;
      }
      const order = orderSummaryForOil(row?.oil);
      const density = order.volume > 0 ? order.tons * 1000 / order.volume : (row?.oil === "0#" ? 0.835 : 0.75);
      return Math.round(volume * density / 10) / 100;
    }
    const priceDetailChecks = computed(() => ["92#", "95#", "0#"].map((oil) => {
      const detailVolume = Math.round(priceRows.value
        .filter((row) => row.oil === oil)
        .reduce((sum, row) => sum + (parseAmount(row.today_volume) ?? 0), 0) * 100) / 100;
      const order = orderSummaryForOil(oil);
      return { oil, detailVolume, orderVolume: order.volume, delta: Math.round((detailVolume - order.volume) * 100) / 100, trafficCount: order.traffic };
    }));
    const showNonOilSummaryEditor = computed(() => !todayMode && !payload.value?.payment?.meta?.confirmed_financial
      && activeReport.value === "payment"
      && activeSection.value === "summary"
      && Boolean(nonOilRequirement.value?.status === "missing" || payload.value?.supplements?.non_oil?.data));
    function requirementLabel(requirement) {
      if (requirement?.key === "payment_review") return "油品销售/会员充值：现金·富友对账";
      if (requirement?.key === "non_oil") return "非油品销售：收款分项";
      return requirement?.label || "待补录项目";
    }
    function requirementImpact(requirement) {
      if (requirement?.key === "payment_review") return "仅核对油品销售与会员充值里的现金、富友金额；与非油品销售的富友收款无关。未核对时仍可生成，报表会使用系统参考值并保留提醒。";
      if (requirement?.key === "non_oil") return "在订单收款汇总中按现金、富友、易宝、会员卡、电汇补录并保存后，会自动同步支付方式拆分。";
      return requirement?.impact || "";
    }
    const formalBlockedText = computed(() => payload.value?.report_readiness?.can_generate === false
      ? payload.value.report_readiness.message
      : missingCount.value
      ? `还有 ${missingCount.value} 项待补录或待确认；不阻止生成，报表会保留提醒，补齐后可再次生成`
      : "");
    // 待补录卡片在任意报表页签都可见；拆分表只属于班结收款明细，
    // 必须先切到 payment 再定位 split，否则会把工作区清成空白。
    async function jumpToSplit() {
      await selectReport("payment", "split");
    }
    async function jumpToNonOilSummary() {
      if (!(await selectReport("payment", "summary"))) return;
      await nextTick();
      await openNonOilEditor();
    }
    function nonOilAmountsPayload() {
      const amounts = {};
      nonOilChannels.forEach((channel) => {
        const raw = nonOilAmounts.value[channel.key];
        const parsed = raw === "" || raw === null || raw === undefined ? 0 : parseAmount(raw);
        if (parsed === null) throw new Error(`${channel.label}收款需为非负数字。`);
        amounts[channel.key] = parsed;
      });
      return amounts;
    }
    function nonOilSaleAmounts() {
      const amounts = nonOilAmountsPayload();
      if (!Object.values(amounts).some(value => value > 0)) {
        throw new Error("非油品收款合计为 0.00 元。若确认本日确无非油品销售，请使用“确认本日无非油品销售”。");
      }
      return amounts;
    }
    async function openNonOilEditor() {
      if (!(await commitActiveEditor())) return;
      const saved = payload.value?.supplements?.non_oil?.data?.amounts || {};
      const split = editableValues(["split.非油品销售."]);
      nonOilAmounts.value = Object.fromEntries(nonOilChannels.map((channel) => [
        channel.key,
        saved[channel.key] ?? split[channel.splitKey] ?? 0,
      ]));
      nonOilFormBaseline.value = nonOilSnapshot();
      nonOilFormOpen.value = true;
      error.value = "";
    }
    function cancelNonOilEditor() {
      if (nonOilFormBaseline.value) nonOilAmounts.value = JSON.parse(nonOilFormBaseline.value);
      nonOilFormOpen.value = false;
      error.value = "";
    }
    async function saveNonOilFromSummary() {
      if (!(await commitActiveEditor()) || !selectedDate.value) return;
      clearOperationError();
      try {
        await persistChanges({ nonOilAmounts: nonOilSaleAmounts() });
        nonOilFormOpen.value = false;
      } catch (caught) {
        showSaveError(caught, "非油品收款保存失败。");
      }
    }
    async function confirmPaymentReview() {
      if (!selectedDate.value) return;
      if (!window.confirm("确认已对照富友对账单核查油品销售/会员充值，且系统参考值正确？")) return;
      clearOperationError();
      try {
        await persistChanges({supplements:[{category:"payment_review",data:{confirmed_without_changes:true}}]});
        successNotice.value = "已保存现金·富友参考对账确认；正式指标仍以确认财务事实为准。";
      } catch (caught) {
        showSaveError(caught, "对账确认失败。");
      } finally {
        busy.value = false;
      }
    }
    async function jumpToClassified() {
      await selectReport("handover", "classified");
    }
    async function openTodayPriceDetail() {
      await selectReport("sales", "price");
    }
    async function saveHandoverRequirement(kind) {
      if (busy.value) return; // 保存期间忽略重复提交
      if (!(await commitActiveEditor())) return;
      if (busy.value) return; // 提交编辑器期间已有保存进入飞行态
      if (!selectedDate.value) return;
      clearOperationError();
      const data = {};
      if (kind === "return_oil") {
        const rows = returnOilRows.value.map((row) => ({ oil: row.oil, liters: Number(row.liters) }));
        if (rows.some((row) => !Number.isFinite(row.liters) || row.liters < 0)) { error.value = "回罐升数需为非负数字。"; return; }
        data.rows = rows;
      }
      if (kind === "shift_cash") {
        const cash = parseAmount(shiftCashInput.value);
        if (cash === null) { error.value = "请填写有效的交班表现金金额。"; return; }
        data.cash_actual = cash;
      }
      if (handoverPerson.value.trim()) data.handover_person = handoverPerson.value.trim();
      const saveContext = captureSaveContext();
      busy.value = true;
      try {
        reportSession.start(saveContext);
        await persistChanges({supplements:[{category:'return_oil',data}]});
      } catch (caught) {
        if (isCurrentSaveContext(saveContext)) showSaveError(caught, "保存失败。");
      } finally {
        reportSession.finish(saveContext);
        if (isCurrentSaveContext(saveContext)) busy.value = false;
      }
    }
    function syncTankRowsFromBlock() {
      const block = payload.value?.handover?.tank_block;
      if (!block) return;
      tankRows.value = block.rows.filter((row) => row[0]?.value !== "品种合计").map((row) => ({
        tank_no: parseAmount(row[0]?.value), oil: row[1]?.value, opening_total_height: parseAmount(row[2]?.value), opening_water_height: parseAmount(row[3]?.value),
        opening_liters: parseAmount(row[4]?.value), incoming_liters: parseAmount(row[5]?.value), transfer_liters: parseAmount(row[6]?.value, true),
        closing_total_height: parseAmount(row[7]?.value), closing_liters: parseAmount(row[8]?.value),
      }));
    }
    function validatedTankRows() {
      syncTankRowsFromBlock();
      const seen = new Set();
      return tankRows.value.map((row, index) => {
        if (!Number.isSafeInteger(row.tank_no) || row.tank_no <= 0) {
          throw new Error(`第 ${index + 1} 行实体油罐编号需填写正整数；请补全编号，或删除不需要的空行。本次修改仍保留在页面中。`);
        }
        if (!["92#", "95#", "0#"].includes(row.oil)) {
          throw new Error(`第 ${index + 1} 行实体油罐品种需为 92#、95# 或 0#。本次修改仍保留在页面中。`);
        }
        const key = `${row.tank_no}|${row.oil}`;
        if (seen.has(key)) throw new Error(`实体油罐 ${row.tank_no}号罐·${row.oil} 重复，请核对编号。本次修改仍保留在页面中。`);
        seen.add(key);
        return { ...row };
      });
    }
    const {
      tankReadNotice, tankConfirmNotice, tankConfirmProblem, tankValidationShown, tankClosingMissing,
      resetTankNotices, locateTankClosing, confirmTankClosing, readPreviousTankClosing,
    } = createTankClosingActions({
      tankRows, selectedDate, stationName, reportSheet, busy, readOnly, hasUnsaved, shiftRevision,
      error, errorStage, successNotice, commitActiveEditor, clearOperationError, applySheetLegacy, reportSession,
    });
    function jumpToTankActions(event) {
      const panel = event.currentTarget.closest('.preview-shell')?.querySelector('.preview-tank-tools');
      if (!panel) return;
      panel.scrollIntoView({ block: 'center', behavior: 'auto' });
      panel.focus({ preventScroll: true });
    }
    async function saveTankReadings() {
      if (busy.value) return; // 保存期间忽略重复提交
      if (!(await commitActiveEditor())) return;
      if (busy.value) return; // 提交编辑器期间已有保存进入飞行态
      if (!selectedDate.value) return;
      clearOperationError();
      if (hasUnsaved.value) { try { await persistChanges(); } catch {} return; }
      const rows = tankRows.value;
      const invalid = rows.some((row) => {
        const fields = [row.opening_liters, row.closing_liters];
        return fields.some((value) => value !== "" && value != null && !Number.isFinite(Number(value)));
      });
      if (invalid) { error.value = "油罐读数存在非法数值。"; return; }
      const saveContext = captureSaveContext();
      busy.value = true;
      try {
        reportSession.start(saveContext);
        const okBody = await PetrolStationAPI.request(`/api/shifts/${encodeURIComponent(selectedDate.value)}/draft`, {
          method: "PUT",
          headers: { "Content-Type": "application/json", "X-Station": encodeURIComponent(saveContext.station) },
          body: JSON.stringify({ payload: { tank_rows: rows, fixed_tank_report:true }, expected_revision: shiftRevision.value, reason: shiftMutationReason(saveContext) }),
          fallback: "油罐库存保存失败。",
        });
        // 上下文已切换时，晚到的修订号不属于当前业务日/站点，不能写回。
        if (okBody?.revision !== undefined && isCurrentSaveContext(saveContext)) shiftRevision.value = okBody.revision;
        if (isCurrentSaveContext(saveContext)) supplementReasonDrafts.delete(`${saveContext.station}|${selectedDate.value}|shift`);
        if (isCurrentSaveContext(saveContext)) await loadPreview(selectedDate.value, { fromSave: true });
      } catch (caught) {
        if (isCurrentSaveContext(saveContext)) showSaveError(caught, "油罐库存保存失败。");
      } finally {
        reportSession.finish(saveContext);
        if (isCurrentSaveContext(saveContext)) busy.value = false;
      }
    }
    function emptyPriceDetailRow(oil = "92#") {
      return { oil, unit_price: "", today_volume: "", previous_volume: "", traffic_count: "" };
    }
    function addPriceDetailRow() {
      if (readOnly.value) return;
      const previous = priceRows.value[priceRows.value.length - 1];
      priceRows.value.push(emptyPriceDetailRow(previous?.oil || "92#"));
    }
    function adoptPriceReference() {
      if (busy.value || readOnly.value || priceRows.value.length) return;
      const source = payload.value?.sales?.price_reference_block?.rows || [];
      priceRows.value = source.map(row => ({ oil: row[0]?.value || '', unit_price: row[1]?.value ?? '',
        today_volume: row[2]?.value ?? '', previous_volume: '', traffic_count: '' }));
      successNotice.value = '参考值已加入未保存草稿；请核对、补齐前日数量并保存确认。';
    }
    function removePriceDetailRow(index) {
      if (readOnly.value) return;
      priceRows.value.splice(index, 1);
    }
    function normalizedPriceDetailRows() {
      const required = ["unit_price", "today_volume", "previous_volume"];
      const incomplete = priceRows.value.find((row) => !row.oil || required.some((field) => parseAmount(row[field]) === null));
      if (incomplete) throw new Error("请完整填写每条快报明细的单价、今日销量和前日销量。");
      const firstRowByOil = new Set();
      return priceRows.value.map((row) => {
        const oil = row.oil;
        const traffic = firstRowByOil.has(oil) ? "" : orderTrafficForOil(oil);
        firstRowByOil.add(oil);
        return {
          oil,
          unit_price: parseAmount(row.unit_price),
          today_volume: parseAmount(row.today_volume),
          previous_volume: parseAmount(row.previous_volume),
          traffic_count: traffic,
        };
      });
    }
    async function saveTodayPriceDetail() {
      if (!(await commitActiveEditor())) return;
      if (!selectedDate.value || !priceRows.value.length) return;
      clearOperationError();
      busy.value = true;
      try {
        const rows = normalizedPriceDetailRows();
        const knownRevision = Number(payload.value?.supplements?.price_detail?.revision ?? payload.value?.supplement_revisions?.price_detail ?? 0);
        if (knownRevision && !priceDetailReason.value.trim()) throw new Error('请填写本次快报修订原因。');
        await PetrolStationAPI.request(`/api/business-days/${encodeURIComponent(selectedDate.value)}/supplements/price_detail`, {
          method: "PUT",
          headers: { "Content-Type": "application/json", "X-Station": encodeURIComponent(currentStationName()) },
          body: JSON.stringify({
            data: { rows },
            recorded_by: priceDetailRecordedBy.value.trim() || "今日工作",
            reason: priceDetailReason.value.trim() || "油交接班快报明细录入",
            expected_revision: knownRevision,
          }),
          fallback: "快报明细保存失败。",
        });
        await loadPreview(selectedDate.value, { fromSave: true });
        successNotice.value = "人工快报明细已保存；确认财务主指标继续采用泵码与挂牌价档。";
      } catch (caught) {
        showSaveError(caught, "快报明细保存失败。");
      } finally {
        busy.value = false;
      }
    }
    async function savePriceDetail() {
      if (!(await commitActiveEditor())) return;
      if (!selectedDate.value || !priceRows.value.length) return;
      clearOperationError();
      busy.value = true;
      try {
        const rows = normalizedPriceDetailRows();
        await persistChanges({supplements:[{category:'price_detail',data:{ rows }}]});
      } catch (caught) {
        showSaveError(caught, "快报明细保存失败。");
      } finally {
        busy.value = false;
      }
    }
    function classifiedRowDescriptor(index, values = {}) {
      const source = "客户人工录入";
      const editable = (field, value, format = "volume") => ({
        key: `classified.${index}.${field}`, value, editable: true, pending: false,
        source, format, dirty: true, fill: "input", allow_negative: false, system_value: null,
      });
      const derived = (value, format = "volume", derivedSource = "系统自动计算") => ({
        key: null, value, editable: false, pending: false, source: derivedSource,
        format, dirty: false, fill: null, allow_negative: false, system_value: null,
      });
      return [
        editable("oil", values.oil || "92#", "text"), editable("unit_price", values.unit_price ?? "", "price"),
        editable("walk_volume", values.walk_volume ?? 0), editable("returned", values.returned ?? 0),
        derived(0, "volume", "总走字数-回罐"),
        editable("cash", values.cash ?? 0), editable("ic_card", values.ic_card ?? 0),
        editable("bank_card", values.bank_card ?? 0), editable("third_party", values.third_party ?? 0),
        editable("other", values.other ?? 0),
        derived(0, "money", "渠道升数×单价"), derived(0, "money", "渠道升数×单价"),
        derived(0, "money", "渠道升数×单价"), derived(0, "money", "渠道升数×单价"),
        derived(0, "money", "渠道升数×单价"),
      ];
    }
    const addedClassifiedRows = new WeakSet();
    function markClassifiedStructureChange(label) {
      const key = "classified.structure";
      const entry = { key, label: "分类收款明细 · 价档行", before: "原表结构", after: label };
      const index = changes.value.findIndex((item) => item.key === key);
      if (index >= 0) changes.value.splice(index, 1, entry);
      else changes.value.unshift(entry);
    }
    function classifiedGridRecord(row, rowIndex, totalIndex) {
      const record = {
        id: rowId(row), __rowIndex: rowIndex, __total: rowIndex === totalIndex,
        __descriptors: row, __groups: {}, __added: addedClassifiedRows.has(row),
      };
      row.forEach((cell, colIndex) => { record[`c${colIndex}`] = cell.value; });
      return record;
    }
    function classifiedGridRecords(block) {
      const totalIndex = block.total_row ? block.rows.length : -1;
      const rows = block.rows.map((row, index) => classifiedGridRecord(row, index, totalIndex));
      if (block.total_row) rows.push(classifiedGridRecord(block.total_row, totalIndex, totalIndex));
      return rows;
    }
    function syncClassifiedDescriptorIndexes(block, addedRow = null) {
      const previousBaseline = new Map(baselineValues);
      const keyMappings = new Map();
      const nextBaseline = new Map([...previousBaseline].filter(([key]) => !key.startsWith("classified.")));
      block.rows.forEach((row, rowIndex) => row.forEach((descriptor) => {
        const match = descriptor?.key?.match(/^classified\.[^.]+\.(.+)$/);
        if (!match) return;
        const previousKey = descriptor.key;
        const nextKey = `classified.${rowIndex}.${match[1]}`;
        keyMappings.set(previousKey, nextKey);
        descriptor.key = nextKey;
        if (previousBaseline.has(previousKey)) {
          nextBaseline.set(nextKey, previousBaseline.get(previousKey));
          [":dirty", ":pending"].forEach((suffix) => {
            if (previousBaseline.has(`${previousKey}${suffix}`)) {
              nextBaseline.set(`${nextKey}${suffix}`, previousBaseline.get(`${previousKey}${suffix}`));
            }
          });
        } else if (row === addedRow) {
          nextBaseline.set(nextKey, descriptor.value);
          nextBaseline.set(`${nextKey}:dirty`, Boolean(descriptor.dirty));
          nextBaseline.set(`${nextKey}:pending`, Boolean(descriptor.pending));
        }
      }));
      baselineValues.clear();
      nextBaseline.forEach((value, key) => baselineValues.set(key, value));
      changes.value = changes.value.flatMap((change) => {
        if (change.key === "classified.structure" || !change.key.startsWith("classified.")) return [change];
        const nextKey = keyMappings.get(change.key);
        return nextKey ? [{ ...change, key: nextKey }] : [];
      });
    }
    function syncClassifiedRowHeaders(table) {
      table.getRows().forEach((rowComponent) => {
        const record = rowComponent.getData();
        if (record.__total) return;
        const element = classifiedRowHeaderElement(rowComponent);
        if (!element) return;
        element.classList.toggle("preview-added-row-header", Boolean(record.__added));
        if (record.__added) element.title = "新增行";
        else element.removeAttribute("title");
        const rowIndex = record.__rowIndex;
        const insertButton = element.querySelector(".preview-row-insert-button");
        const removeButton = element.querySelector(".preview-row-remove-button");
        const rowNumber = element.querySelector(".preview-row-number");
        const insertLabel = `在第 ${rowIndex + 1} 行下方插入新价档`;
        const removeLabel = blockRowCount(table) <= 1 ? "分类收款明细至少保留一行" : `删除第 ${rowIndex + 1} 行价档`;
        if (insertButton) {
          insertButton.title = insertLabel;
          insertButton.setAttribute("aria-label", insertLabel);
        }
        if (removeButton) {
          removeButton.disabled = blockRowCount(table) <= 1;
          removeButton.title = removeLabel;
          removeButton.setAttribute("aria-label", removeLabel);
        }
        if (rowNumber) rowNumber.textContent = String(rowIndex + 1);
      });
    }
    function classifiedRowHeaderElement(rowComponent) {
      const rowHeader = rowComponent.getCells?.().find((cell) => cell.getElement()?.classList.contains("preview-insert-row-header"));
      return rowHeader?.getElement?.() || rowComponent.getElement();
    }
    function focusClassifiedGrid(table, rowIndex) {
      const row = table.getRows().find((item) => item.getData()?.__rowIndex === rowIndex);
      const element = table.element;
      if (!element) return;
      const rowElement = row?.getElement();
      if (rowElement) {
        rowElement.id = row.getData().id;
        element.setAttribute("aria-activedescendant", rowElement.id);
      }
      element.setAttribute("aria-label", `分类收款明细，第 ${rowIndex + 1} 行已选中`);
      element.tabIndex = -1;
      try { element.focus({ preventScroll: true }); }
      catch { element.focus(); }
    }
    function requireClassifiedRowInGrid(table, component, message) {
      const element = component?.getElement?.();
      if (!element?.isConnected || !table.element?.contains?.(element)) throw new Error(message);
    }
    function blockRowCount(table) {
      return table.getRows().filter((row) => !row.getData().__total).length;
    }
    async function updateClassifiedGridMetadata(table, block) {
      const components = table.getRows();
      const updates = classifiedGridRecords(block).map((record) => {
        const component = components.find((item) => item.getData()?.id === record.id);
        return component ? component.update({
          __rowIndex: record.__rowIndex,
          __total: record.__total,
          __descriptors: record.__descriptors,
          __groups: record.__groups,
          __added: record.__added,
        }) : Promise.resolve();
      });
      await Promise.all(updates);
    }
    async function synchronizeClassifiedGrid(table, block) {
      const rows = classifiedGridRecords(block);
      if (typeof table.replaceData === "function") await table.replaceData(rows);
      else if (typeof table.setData === "function") await table.setData(rows);
      await updateClassifiedGridMetadata(table, block);
      syncClassifiedRowHeaders(table);
      const selectedRow = Math.max(0, Math.min(classifiedSelectedRow.value, block.rows.length - 1));
      selectGridRow(table, selectedRow);
      focusClassifiedGrid(table, selectedRow);
    }
    let classifiedRowOperationError = "";
    function setClassifiedRowOperationError(message) {
      classifiedRowOperationError = message;
      error.value = message;
    }
    function clearClassifiedRowOperationError() {
      if (classifiedRowOperationError && error.value === classifiedRowOperationError) error.value = "";
      classifiedRowOperationError = "";
    }
    function captureClassifiedStructure(block) {
      const rows = [...block.rows];
      const descriptors = [...rows, ...(block.total_row ? [block.total_row] : [])]
        .flatMap((row) => row.map((descriptor) => [descriptor, { ...descriptor }]));
      const caliber = payload.value?.handover?.classified_caliber;
      return {
        rows,
        descriptors,
        baseline: [...baselineValues],
        changes: changes.value.map((change) => ({ ...change })),
        caliber: caliber ? { target: caliber, value: { ...caliber, row_channel_deltas: [...(caliber.row_channel_deltas || [])] } } : null,
        selectedRow: classifiedSelectedRow.value,
      };
    }
    function restoreClassifiedStructure(block, snapshot) {
      block.rows.splice(0, block.rows.length, ...snapshot.rows);
      snapshot.descriptors.forEach(([descriptor, state]) => Object.assign(descriptor, state));
      baselineValues.clear();
      snapshot.baseline.forEach(([key, value]) => baselineValues.set(key, value));
      changes.value = snapshot.changes;
      if (snapshot.caliber) Object.assign(snapshot.caliber.target, snapshot.caliber.value);
      classifiedSelectedRow.value = snapshot.selectedRow;
    }
    async function rollbackClassifiedStructure(block, table, snapshot, caught) {
      restoreClassifiedStructure(block, snapshot);
      try { await synchronizeClassifiedGrid(table, block); } catch { /* 尽力恢复同一表格实例 */ }
      throw caught;
    }
    async function runClassifiedRowOperation(operation) {
      try {
        const result = await operation();
        if (!result?.completed) return;
        if (result.locationError) {
          const verb = result.kind === "add" ? "已新增，但无法定位到新行" : "已删除，但无法定位到相邻行";
          setClassifiedRowOperationError(`分类收款明细${verb}：${result.locationError?.message || "请重试定位。"}`);
          return;
        }
        clearClassifiedRowOperationError();
      } catch (caught) {
        setClassifiedRowOperationError(`分类收款明细行操作失败：${caught?.message || "请重试。"}`);
      }
    }
    async function insertClassifiedRowAfter(rowIndex) {
      const block = payload.value?.handover?.classified_block;
      const table = block && gridInstances.get(block.title);
      if (!block || !table) return;
      const scrollHolder = table.element?.querySelector?.(".tabulator-tableholder");
      const horizontalScroll = scrollHolder?.scrollLeft;
      const afterRow = Number.isInteger(rowIndex) && rowIndex >= 0 && rowIndex < block.rows.length
        ? rowIndex
        : block.rows.length - 1;
      const insertIndex = afterRow + 1;
      if (!(await commitActiveEditor())) return;
      const snapshot = captureClassifiedStructure(block);
      let insertedRow;
      try {
        block.rows.splice(insertIndex, 0, classifiedRowDescriptor(`new-${++nextRowId}`));
        // Use the row as exposed by the reactive block array so its WeakMap ID
        // matches the descriptor identity used again by later delete operations.
        insertedRow = block.rows[insertIndex];
        addedClassifiedRows.add(insertedRow);
        const referenceData = block.rows[insertIndex + 1] || block.total_row;
        const referenceRow = referenceData
          ? table.getRows().find((item) => item.getData()?.id === rowId(referenceData))
          : null;
        const newRecord = classifiedGridRecord(insertedRow, insertIndex, block.rows.length);
        if (referenceRow) await table.addRow(newRecord, true, referenceRow);
        else await table.addRow(newRecord, false);
        syncClassifiedDescriptorIndexes(block, insertedRow);
        markClassifiedStructureChange(insertIndex < block.rows.length - 1 ? `已在第 ${afterRow + 1} 行下方插入价档` : "已在末尾新增价档");
        recomputeClassifiedModel();
        await updateClassifiedGridMetadata(table, block);
        syncClassifiedRowHeaders(table);
      } catch (caught) {
        await rollbackClassifiedStructure(block, table, snapshot, caught);
      }
      classifiedSelectedRow.value = insertIndex;
      try {
        const addedComponent = table.getRows().find((item) => item.getData()?.id === rowId(insertedRow));
        if (!addedComponent) throw new Error("新行未出现在表格中。");
        if (typeof addedComponent.scrollTo !== "function") throw new Error("新行无法滚动定位。");
        selectGridRow(table, insertIndex);
        await addedComponent.scrollTo("nearest", false);
        requireClassifiedRowInGrid(table, addedComponent, "新行未出现在表格中。");
        focusClassifiedGrid(table, insertIndex);
        const currentHolder = table.element?.querySelector?.(".tabulator-tableholder");
        if (currentHolder && horizontalScroll != null) currentHolder.scrollLeft = horizontalScroll;
        return { completed: true, kind: "add" };
      } catch (locationError) {
        return { completed: true, kind: "add", locationError };
      }
    }
    function addClassifiedRow() {
      const rows = payload.value?.handover?.classified_block?.rows || [];
      return runClassifiedRowOperation(() => insertClassifiedRowAfter(rows.length - 1));
    }
    async function removeClassifiedRowAt(row) {
      if (readOnly.value) return;
      const block = payload.value?.handover?.classified_block;
      const table = block && gridInstances.get(block.title);
      if (!block || !table || row < 0 || row >= block.rows.length) return;
      const scrollHolder = table.element?.querySelector?.(".tabulator-tableholder");
      const horizontalScroll = scrollHolder?.scrollLeft;
      if (block.rows.length <= 1) { error.value = "分类收款明细至少需要保留一行。"; return; }
      if (!(await commitActiveEditor())) return;
      const snapshot = captureClassifiedStructure(block);
      const removedRow = block.rows[row];
      let nextSelected;
      try {
        await table.deleteRow(rowId(removedRow));
        block.rows.splice(row, 1);
        syncClassifiedDescriptorIndexes(block);
        nextSelected = Math.min(row, block.rows.length - 1);
        markClassifiedStructureChange(`已删除第 ${row + 1} 行价档`);
        recomputeClassifiedModel();
        await updateClassifiedGridMetadata(table, block);
        syncClassifiedRowHeaders(table);
      } catch (caught) {
        await rollbackClassifiedStructure(block, table, snapshot, caught);
      }
      classifiedSelectedRow.value = nextSelected;
      try {
        const adjacentId = rowId(block.rows[nextSelected]);
        const adjacentComponent = table.getRows().find((item) => item.getData()?.id === adjacentId);
        if (!adjacentComponent) throw new Error("相邻行未出现在表格中。");
        if (typeof adjacentComponent.scrollTo !== "function") throw new Error("相邻行无法滚动定位。");
        await adjacentComponent.scrollTo("nearest", false);
        requireClassifiedRowInGrid(table, adjacentComponent, "相邻行未出现在表格中。");
        selectGridRow(table, nextSelected);
        focusClassifiedGrid(table, nextSelected);
        const currentHolder = table.element?.querySelector?.(".tabulator-tableholder");
        if (currentHolder && horizontalScroll != null) currentHolder.scrollLeft = horizontalScroll;
        return { completed: true, kind: "remove" };
      } catch (locationError) {
        return { completed: true, kind: "remove", locationError };
      }
    }
    function removeClassifiedRow() {
      return runClassifiedRowOperation(() => removeClassifiedRowAt(classifiedSelectedRow.value));
    }
    function classifiedRowsPayload() {
      const rows = payload.value?.handover?.classified_block?.rows || [];
      return rows.map((row, index) => {
        const oil = String(row[0]?.value || "").trim();
        const unitPrice = parseAmount(row[1]?.value);
        const walkVolume = parseAmount(row[2]?.value);
        const returned = parseAmount(row[3]?.value);
        const channelValues = row.slice(5, 10).map((cell) => parseAmount(cell?.value));
        if (!oil) throw new Error(`分类收款明细第 ${index + 1} 行缺少油品。`);
        if (unitPrice === null || unitPrice <= 0) throw new Error(`分类收款明细第 ${index + 1} 行单价需为正数。`);
        if (!["92#", "95#", "0#"].includes(oil)) throw new Error(`分类收款明细第 ${index + 1} 行请选择 92#、95# 或 0#。`);
        if (walkVolume === null || returned === null || channelValues.some((value) => value === null)) throw new Error(`分类收款明细第 ${index + 1} 行存在无效升数。`);
        if (returned > walkVolume) throw new Error(`分类收款明细第 ${index + 1} 行回罐不能大于总走字数。`);
        const netVolume = Math.round((walkVolume - returned) * 100) / 100;
        return {
          oil, unit_price: unitPrice, walk_volume: walkVolume, returned, net_volume: netVolume, cash: channelValues[0], ic_card: channelValues[1],
          bank_card: channelValues[2], third_party: channelValues[3], other: channelValues[4],
        };
      });
    }
    function classifiedSaveData(confirmed = false) {
      const rows = classifiedRowsPayload();
      const unbalanced = rows.map((row, index) => ({ index, delta: Math.round((["cash", "ic_card", "bank_card", "third_party", "other"].reduce((sum, field) => sum + row[field], 0) - row.net_volume) * 100) / 100 })).filter((row) => Math.abs(row.delta) > 0.01);
      if (confirmed && unbalanced.length && !classifiedImbalanceNote.value.trim()) throw new Error(`第 ${unbalanced.map((row) => row.index + 1).join("、")} 行渠道合计与净销量不平衡；请填写差异原因，或选择暂存。`);
      return { rows, confirmed, status: confirmed ? "confirmed" : "draft", imbalance_note: classifiedImbalanceNote.value.trim(), note: classifiedNote.value.trim(), revision_reason: classifiedRevisionReason.value.trim() };
    }
    async function saveClassifiedDraft() {
      if (!(await commitActiveEditor())) return;
      clearOperationError();
      try {
        const data = classifiedSaveData(false);
        await persistChanges({supplements:[{category:'classified_sales',data:data}]});
        successNotice.value = "分类明细已暂存，尚未确认；正式报表不采用本草稿。";
      } catch (caught) { showSaveError(caught, "暂存失败。"); }
    }
    async function saveClassifiedCaliber() {
      if (!(await commitActiveEditor()) || !selectedDate.value) return;
      clearOperationError();
      try {
        const data = classifiedSaveData(true);
        if (!window.confirm("确认逐行核对分类明细并采用到报表？存在渠道差异时，将保留填写的业务原因。")) return;
        busy.value = true;
        await persistChanges({supplements:[{category:'classified_sales',data:data}]});
        successNotice.value = "分类收款明细已确认保存；需重新生成 Excel。";
      } catch (caught) { showSaveError(caught, "分类收款明细保存失败。"); }
      finally { busy.value = false; }
    }
    async function confirmNoNonOil() {
      if (!(await commitActiveEditor())) return;
      clearOperationError();
      const values = editableValues(["split.非油品销售."]);
      if (Object.values(values).some((value) => value !== 0)) { error.value = "非油品收款分项存在非零金额，不能确认无销售。"; return; }
      let summaryAmounts;
      try { summaryAmounts = nonOilFormOpen.value ? nonOilAmountsPayload() : null; }
      catch (caught) { error.value = caught?.message || "非油品收款存在无效金额。"; return; }
      if (summaryAmounts && Object.values(summaryAmounts).some((value) => value !== 0)) { error.value = "非油品收款分项存在非零金额，不能确认无销售。"; return; }
      if (!window.confirm("确认该业务日确实没有非油品销售？零元便利店记录不会自动代替人工确认。")) return;
      try {
        const zeroAmounts = { 现金: 0, 富友: 0, 易宝: 0, 会员卡: 0, 电汇: 0 };
        await persistChanges({ confirmNonOil: true, nonOilAmounts: zeroAmounts });
        nonOilFormOpen.value = false;
        successNotice.value = "已人工确认本日无非油品销售。";
      } catch (caught) { showSaveError(caught, "确认失败。"); }
    }
    async function clearClassifiedCaliber() {
      if (!selectedDate.value) return;
      if (!window.confirm("确定清除已保存的分类收款明细吗？清除后本表恢复为订单推导预填，需要重新逐行核对并确认。")) return;
      if (!(await guardNavigation())) return;
      busy.value = true;
      clearOperationError();
      try {
        const reason = window.prompt('请填写清除分类收款明细的原因（必填，最多500字）：');
        if (!reason?.trim() || reason.trim().length > 500) throw new Error('清除既有明细必须填写原因，最多500字。');
        await PetrolStationAPI.request(`/api/business-days/${encodeURIComponent(selectedDate.value)}/supplements/classified_sales`, {
          method: "DELETE", headers: { "Content-Type": "application/json", "X-Station": encodeURIComponent(currentStationName()) },
          body: JSON.stringify({reason:reason.trim(),expected_revision:Number(payload.value?.supplements?.classified_sales?.revision ?? 0)}),
          fallback: "清除分类收款明细失败。" });
        generationState.value = "stale";
        await loadPreview(selectedDate.value, { fromSave: true });
        successNotice.value = "已清除保存的分类收款明细，本表已恢复为订单推导预填。";
      } catch (caught) {
        showSaveError(caught, "清除分类收款明细失败。");
      } finally {
        busy.value = false;
      }
    }
    function display(value, format) { return formatValue(value, format); }
    function setGridContainer(title, node) {
      if (node) gridContainers.set(title, node);
      else gridContainers.delete(title);
    }
    function setActiveGridContainer(node) {
      // Vue 在 v-if 切换/重新加载时会以 null 再次调用旧 ref。此时
      // activeBlock 可能已不存在，不能从响应式状态读取 activeBlock.title。
      if (!node) {
        gridContainers.clear();
        return;
      }
      setGridContainer(node.dataset.blockTitle, node);
    }
    function goTo(view) {
      PetrolAppBridge?.showView?.(view);
    }
    function cellClass(cell, rowIndex) {
      const classes = [];
      if (cell?.format !== "text") classes.push("preview-align-right", "preview-number-cell");
      else classes.push("preview-wrap-cell");
      if (cell?.editable) classes.push("preview-editable-cell");
      if (cell?.dirty) classes.push("preview-dirty-cell");
      if (cell?.pending) classes.push("preview-pending-cell");
      if (cell?.fill === "total" || rowIndex === -1) classes.push("preview-total-cell");
      return classes.join(" ");
    }
    function descriptorLabel(block, row, col) {
      return `${block.title} · ${block.rows?.[row]?.[0]?.value || "合计"} · ${block.headers?.[col] || "数值"}`;
    }
    function findCell(key) {
      for (const block of allBlocks()) {
        const cells = [...(block.rows || []), ...(block.total_row ? [block.total_row] : [])];
        for (let row = 0; row < cells.length; row += 1) {
          for (let col = 0; col < cells[row].length; col += 1) {
            if (cells[row][col]?.key === key) return { block, row, col, cell: cells[row][col] };
          }
        }
      }
      return null;
    }
    function signatureCell(field, source = payload.value) {
      for (const sheet of source?.printable_sheets?.handover || []) {
        for (const row of sheet.rows || []) {
          const cell = row.cells.find(item=>item.descriptor?.fact_target?.field===`signature.${field}`);
          if (cell) return cell;
        }
      }
      return null;
    }
    function readSignatureValues(source) {
      return Object.fromEntries(Object.keys(SIGNATURE_LABELS).map(field=>[field,String(signatureCell(field,source)?.descriptor?.value??'')]));
    }
    async function changeSheetTankRow() { return null; }
    function sheetLegacyKey(key) {
      if(!key.startsWith('tank.'))return key;
      const [,index,field]=key.split('.');
      const row=payload.value?.handover?.tank_block?.rows.filter(r=>r[0]?.key)[Number(index)];
      return row?.find(c=>c.key?.endsWith('.'+field))?.key;
    }
    function applySheetLegacy(key,raw) {
      if(/^tank\.\d+\.(tank_no|oil|opening_water_height)$/.test(key))return false;
      key=sheetLegacyKey(key);
      if(!key)return false;
      if(key.startsWith('signature.')) {
        const field=key.slice('signature.'.length);
        if(!Object.prototype.hasOwnProperty.call(SIGNATURE_LABELS,field)||readOnly.value||busy.value)return false;
        const value=String(raw??'').trim();
        if(value.length>50||/[\x00-\x1f\x7f]/.test(value)){
          if(financialEditor.value)financialEditor.value.error='签字姓名不得超过50字，且不能包含换行或控制字符。';
          return false;
        }
        if(value===signatureValues.value[field])return true;
        signatureValues.value={...signatureValues.value,[field]:value};
        const index=changes.value.findIndex(change=>change.key===key);
        if(value===String(signatureBaseline[field]??'')){
          if(index>=0)changes.value.splice(index,1);
        }else{
          const entry={key,label:SIGNATURE_LABELS[field],before:signatureBaseline[field]||'未填写',after:value||'已清空'};
          if(index>=0)changes.value.splice(index,1,entry);
          else changes.value.unshift(entry);
        }
        if(financialEditor.value)financialEditor.value.error='';
        scheduleFactPreview();return true;
      }
      const found=findCell(key);
      if(!found?.cell.editable || readOnly.value || busy.value)return false;
      const descriptor=found.cell;const value=descriptor.format==='text'?String(raw).trim():raw===''?'':parseAmount(raw,descriptor.allow_negative);
      if(value===null){cellInputError.value='请输入有效数值。';return false;}
      const pending=descriptor.pending;descriptor.value=value;descriptor.pending=raw==='';
      updateChange(descriptor,descriptorLabel(found.block,found.row,found.col),value,pending);
      if(key.startsWith('tank.'))syncTankRowsFromBlock();
      recomputeDerived();scheduleFactPreview();return true;
    }
    function restoreChange(key) {
      if(key.startsWith('signature.')) {
        const field=key.slice('signature.'.length),value=signatureBaseline[field]||'';
        signatureValues.value={...signatureValues.value,[field]:value};
        const index=changes.value.findIndex(item=>item.key===key);
        if(index>=0)changes.value.splice(index,1);
        const cell=signatureCell(field);
        if(cell){cell.descriptor.value=value||null;cell.value=cell.display=`${cell.descriptor.display_prefix||''}${value}`;}
        scheduleFactPreview();return;
      }
      if (["classified.structure", "tank.structure"].includes(key)) {
        const prefix = key.split(".")[0];
        stopGrids();
        payload.value.handover[`${prefix}_block`] = JSON.parse(JSON.stringify(baselinePayload.handover[`${prefix}_block`]));
        changes.value = changes.value.filter((change) => !change.key.startsWith(`${prefix}.`));
        recomputeDerived(); nextTick(renderBlocks); return;
      }
      const found = findCell(key);
      if (!found) return;
      const baseline = baselineValues.get(key);
      found.cell.value = baseline;
      found.cell.pending = baselineValues.get(`${key}:pending`) === true;
      found.cell.dirty = baselineValues.get(`${key}:dirty`) === true;
      const index = changes.value.findIndex((item) => item.key === key);
      if (index >= 0) changes.value.splice(index, 1);
      updateGridCells(found.block.title, [[found.row, found.col, baseline]]);
      recomputeDerived();
    }
    async function undoChange(key) { if (await commitActiveEditor()) restoreChange(key); }
    const editHistory = createReportEditHistory({getReport:()=>activeReport.value, capture:captureUndoFrame,
      canCapture:()=>Boolean(financialEditor.value?.baseline)});
    const undoFrames=editHistory.undo, redoFrames=editHistory.redo;
    const rememberReportHistory=editHistory.remember, resumeReportHistory=editHistory.resume, clearReportHistory=editHistory.clear;
    function financialFactsLoaded() {
      // Loading a saved checkpoint is not an edit. Seed the next edit from
      // the freshly loaded document without touching either history stack.
      editHistory.state.last=captureUndoFrame();
      nextTick(restoreViewport);
    }
    const canUndo = computed(() => undoFrames.value.length>0 || Boolean(reportSheet.value?.draftDirty) || Boolean(financialEditor.value?.entry));
    const canRedo = computed(() => redoFrames.value.length>0);
    function initialLegacyEdits() {
      const legacy = payload.value?.system_report_initial?.legacy;
      if (!legacy) return [];
      if (activeReport.value === 'payment') {
        const cell = findCell('shift_cash')?.cell;
        const current = cell?.pending ? null : cell?.value;
        return cell?.editable && !ReportSheet.methods.sameValue({descriptor: cell}, legacy.shift_cash, current)
          ? [{ key: 'shift_cash', value: legacy.shift_cash }]
          : [];
      }
      if (activeReport.value !== 'handover') return [];
      const values = Object.entries(legacy.signatures).map(([field, value]) => ({
        key: 'signature.' + field, value, current: signatureValues.value[field],
      }));
      for (const sheet of payload.value.printable_sheets?.handover || []) {
        for (const cell of sheet.rows.flatMap(row => row.cells)) {
          const target = cell.descriptor.fact_target;
          if (target?.group !== 'legacy' || !/^(gun|tank)\./.test(target.field)) continue;
          const [group, index, field] = target.field.split('.');
          const original = group === 'gun'
            ? legacy.gun_rows.find(row => String(row.gun_no) === index)
            : legacy.tank_rows[Number(index)];
          if (field === 'oil' && !original?.oil) continue;
          values.push({ key: target.field, value: original?.[field], current: cell.descriptor.value });
        }
      }
      return values.filter(({ value, current }) => String(value ?? '') !== String(current ?? ''));
    }
    const canUndoAll = computed(() => {
      if (printPreview.value || !financialEditor.value?.baseline || !payload.value?.system_report_initial) return false;
      return hasUnsaved.value || reportFactDirty(
        financialEditor.value.document, payload.value.system_report_initial.facts, activeReport.value
      ) || initialLegacyEdits().length > 0;
    });
    function captureUndoFrame(report = activeReport.value) {
      return JSON.parse(JSON.stringify({report,
        payload:{[report]:toRaw(payload.value?.[report]),printable_sheets:{[report]:toRaw(payload.value?.printable_sheets?.[report])}},
        entry:financialEditor.value?.entry, changes:toRaw(changes.value), forms:JSON.parse(formSnapshot()),
        nonOil:toRaw(nonOilAmounts.value), priceReason:priceDetailReason.value, pricePerson:priceDetailRecordedBy.value,
        nonOilBaseline:nonOilFormBaseline.value, nonOilOpen:nonOilFormOpen.value,
        signatures:toRaw(signatureValues.value),
        resetMissingFields:resetMissingFields.value,
        facts:Object.fromEntries((reportFields[report]||[])
          .filter(key=>key in (financialEditor.value?.document||{}))
          .map(key=>[key,toRaw(financialEditor.value.document[key])])), factReason:financialEditor.value?.reason}));
    }
    watch(() => JSON.stringify({changes:changes.value, forms:formSnapshot(), nonOil:nonOilAmounts.value,
      priceReason:priceDetailReason.value, pricePerson:priceDetailRecordedBy.value,
      signatures:signatureValues.value,facts:financialEditor.value?.document, factReason:financialEditor.value?.reason}), () => {
      if (editHistory.state.restoring || editHistory.state.loading || !payload.value || busy.value || loading.value || !financialEditor.value?.baseline || financialEditor.value?.actionBusy) return;
      editHistory.record();
    }, {flush:'post'});
    async function undoLastChange() {
      if (busy.value || loading.value || readOnly.value || financialEditor.value?.actionBusy || formalActionPending.value) return;
      // An invalid in-cell buffer is itself the latest unsaved change. Undo must
      // be able to cancel it without first requiring it to pass validation.
      if (reportSheet.value?.editing) { reportSheet.value.cancel(); return; }
      if (!(await commitActiveEditor())) return;
      if (financialEditor.value?.entry) { financialEditor.value.entry=null; return; }
      if (undoFrames.value.length) {
        await editHistory.undoOne(restoreUndoFrame);
      } else if (financialEditor.value?.dirty) { financialEditor.value.undo(); scheduleFactPreview(); }
      else if (changes.value.length) await undoChange(changes.value[0].key);
    }
    async function redoLastChange() {
      if (busy.value || loading.value || readOnly.value || financialEditor.value?.actionBusy || formalActionPending.value || !redoFrames.value.length) return;
      if (reportSheet.value?.editing) { reportSheet.value.cancel(); return; }
      await editHistory.redoOne(restoreUndoFrame);
    }
    function rebaseRestoredChanges() {
      changes.value=[];
      const seen=new Set();
      for (const block of allBlocks()) for (const [rowIndex,row] of [...(block.rows||[]),...(block.total_row?[block.total_row]:[])].entries()) for (const [col,cell] of row.entries()) {
        if (!cell?.editable || !cell.key || seen.has(cell.key)) continue;
        seen.add(cell.key);
        const baseline=baselineValues.get(cell.key);
        if (!ReportSheet.methods.sameValue({descriptor:cell},cell.value,baseline)) changes.value.push({key:cell.key,label:descriptorLabel(block,rowIndex,col),before:baseline??'待录入',after:cell.value??'已清空'});
      }
      for (const field of Object.keys(SIGNATURE_LABELS)) if (String(signatureValues.value[field]??'')!==String(signatureBaseline[field]??'')) changes.value.push({key:'signature.'+field,label:SIGNATURE_LABELS[field],before:signatureBaseline[field]||'未填写',after:signatureValues.value[field]||'已清空'});
      if ((payload.value?.handover?.tank_block?.rows?.length||0)!==(baselinePayload?.handover?.tank_block?.rows?.length||0)) changes.value.push({key:'tank.structure',label:'实体油罐结构',before:'已保存结构',after:'已恢复结构修改'});
    }
    async function restoreUndoFrame(frame, { recalculate = true, render = true } = {}) {
        if(frame.report!==activeReport.value)return;
        invalidateFactPreview();
        editHistory.state.restoring=true;
        // A cached frame belongs to one report. Keep the current revisions,
        // other reports and shared confirmation metadata when restoring it.
        stopGrids();payload.value[frame.report]=frame.payload[frame.report];model.value=payload.value.payment;
        if(payload.value.printable_sheets && frame.payload.printable_sheets)payload.value.printable_sheets[frame.report]=frame.payload.printable_sheets[frame.report];
        const f=frame.forms;
        if(frame.report==='handover'){
          signatureValues.value=frame.signatures||{...signatureBaseline};returnOilRows.value=f.returnOil;handoverPerson.value=f.person;
          classifiedImbalanceNote.value=f.classifiedImbalanceNote;classifiedNote.value=f.classifiedNote;classifiedRevisionReason.value=f.classifiedRevisionReason;
        } else if(frame.report==='payment'){
          shiftCashInput.value=f.cash;nonOilAmounts.value=frame.nonOil;
          nonOilFormBaseline.value=frame.nonOilBaseline || "";nonOilFormOpen.value=Boolean(frame.nonOilOpen);
        } else if(frame.report==='sales'){
          priceRows.value=f.price;priceDetailReason.value=frame.priceReason;priceDetailRecordedBy.value=frame.pricePerson;
        }
        if (financialEditor.value && frame.facts) {
          const facts=JSON.parse(JSON.stringify(financialEditor.value.document));
          for(const key of reportFields[activeReport.value]||[]){if(key in frame.facts)facts[key]=frame.facts[key];else delete facts[key];}
          if (frame.report === 'sales' && facts.sales_follow_handover) {
            const handover = parkedDrafts.value.get('handover')?.frame.facts;
            if (handover) facts.sales_price_rows = salesReferenceRows(handover);
            else if (savedReportFrames.get('sales')?.facts.sales_follow_handover)
              facts.sales_price_rows = savedReportFrames.get('sales').facts.sales_price_rows;
          }
          financialEditor.value.entry = frame.entry || null;
          financialEditor.value.restoring=true;financialEditor.value.document=facts;financialEditor.value.reason=frame.factReason;financialEditor.value.restoring=false;
        }
        const savedFacts = savedReportFrames.get(frame.report)?.facts || {};
        resetMissingFields.value=Boolean(frame.resetMissingFields
          || (recalculate && frame.facts && Object.keys(savedFacts).some(field => !(field in frame.facts))));
        syncTankRowsFromBlock();
        rebaseRestoredChanges();
        await nextTick(); editHistory.state.restoring=false; editHistory.state.last=captureUndoFrame();
        if (render) renderBlocks();
        if (recalculate) {
          if (frame.report === 'sales' && parkedDrafts.value.has('handover')) refreshSheetStructure();
          else scheduleFactPreview();
        }
    }
    function historyKeydown(event) {
      if (reviewWorkspace.value && printPreview.value) return;
      if (!(event.ctrlKey||event.metaKey) || event.altKey || event.target?.closest?.('input,textarea,select,[contenteditable="true"]')) return;
      const key=event.key.toLowerCase(),redo=key==='y'||(key==='z'&&event.shiftKey),undo=key==='z'&&!event.shiftKey;
      if ((!redo&&!undo) || busy.value || readOnly.value || formalActionPending.value || financialEditor.value?.actionBusy) return;
      event.preventDefault();if(redo)redoLastChange();else undoLastChange();
    }
    async function undoAll() {
      if (!canUndoAll.value || readOnly.value || reviewLocked.value) return;
      if (!window.confirm("恢复当前报表的系统初始数据？已保存的人工修改也会还原为草稿。保存后生效，可撤销这次恢复。")) return;
      reportSheet.value?.cancel();
      groupedEditor?.cancel();
      const editor = financialEditor.value;
      editor.entry = null;
      const report = activeReport.value;
      const previous = captureUndoFrame();
      const initial = payload.value.system_report_initial.facts;
      const fromSaved = savedReportFrames.get(report);
      const facts = Object.fromEntries((reportFields[report] || []).filter(key => key in initial).map(key => [key, initial[key]]));
      const candidate = JSON.parse(JSON.stringify({ ...fromSaved, facts, resetMissingFields: true }));
      await restoreUndoFrame(candidate, { recalculate: false });
      editHistory.state.restoring = true;
      for (const { key, value } of initialLegacyEdits()) applySheetLegacy(key, value ?? '');
      await nextTick();
      editHistory.state.restoring = false;
      editHistory.state.last = previous;
      editHistory.record();
      scheduleFactPreview();
    }
    function editableValues(prefixes) {
      const values = {};
      allBlocks().forEach((block) => {
        [...(block.rows || []), ...(block.total_row ? [block.total_row] : [])].flat().forEach((cell) => {
          if (cell?.key && prefixes.some((prefix) => cell.key === prefix || cell.key.startsWith(prefix))) {
            const parsed = parseAmount(cell.value);
            if (parsed !== null) values[cell.key] = parsed;
          }
        });
      });
      return values;
    }
    function shiftMutationReason(saveContext) {
      if (!shiftRevision.value) return '首次录入交接班资料';
      const key = `${saveContext.station}|${selectedDate.value}|shift`;
      const reason = financialEditor.value?.reason?.trim() || '报表原格保存';
      if (!reason?.trim() || reason.trim().length > 500) throw new Error('修改既有交接班资料必须填写原因，最多500字。');
      supplementReasonDrafts.set(key, reason.trim());
      return reason.trim();
    }
    const saveCoordinator = createReportSaveCoordinator();
    const hasPendingSave = computed(() => saveCoordinator.hasPending(currentStationName(), selectedDate.value));
    const resolvePendingSave = saveCoordinator.resolve;
    async function recoverPendingSave() {
      if (busy.value || loading.value || !(await commitActiveEditor())) return;
      if (!window.confirm('将重试并核对原来的保存请求，然后读取服务器数据。之后尚未保存的修改将放弃，是否继续？')) return;
      await loadPreview(selectedDate.value, {discardDraft:true});
    }
    async function retrySavedRefresh() {
      if (busy.value || loading.value) return;
      const context = captureSaveContext();
      clearOperationError();
      try {
        await loadPreview(context.date);
        if (!isCurrentSaveContext(context)) return;
        if (error.value) throw new Error(error.value);
        await PetrolAppBridge?.refreshBusinessDay?.(context.date);
        if (isCurrentSaveContext(context)) clearOperationError();
      } catch (caught) {
        if (isCurrentSaveContext(context)) {
          errorStage.value = 'reload';
          error.value = '此前修改已保存，页面刷新仍未完成；当前草稿保留。原因：' + (caught?.message || '未知异常');
        }
      }
    }
    async function persistChanges(options = {}) {
      if (!(await commitActiveEditor())) throw new Error(cellInputError.value);
      if (!selectedDate.value || (!hasUnsaved.value && !options.supplements?.length && !options.nonOilAmounts)) return;
      if (financialEditor.value?.entry) throw new Error("请先应用或取消当前录入，再保存报表。");
      editHistory.record();
      const saveViewport=captureViewport(previewRequestId);
      clearOperationError();
      busy.value = true;
      const saveContext = captureSaveContext();
      const report = activeReport.value;
      let savedConfirmed = false;
      let saveRequestId = '';
      try {
        reportSession.startIfIdle(saveContext);
        if (hasNonOilDraft.value && !options.nonOilAmounts) {
          options = { ...options, nonOilAmounts: nonOilSaleAmounts() };
        }
        const operations = buildReportSaveOperations(report, {
          keys: changes.value.map(item => item.key), payload: payload.value, editor: financialEditor.value,
          baseline: baselineForms ? JSON.parse(baselineForms) : null, form: formValues(),
          signatures: signatureValues.value, shiftRevision: shiftRevision.value,
          shiftReason: () => shiftMutationReason(saveContext), validatedTankRows, normalizedPriceDetailRows,
          revisionContext: activeDraftContext, resetMissingFields: resetMissingFields.value,
          editableValues, nonOilChannels, classifiedSaveData,
        }, options);
        const savedSupplement = category => operations.some(op => op.kind === 'supplement' && op.category === category);
        if (operations.length) {
          const response = await saveCoordinator.save(saveContext, report, operations, id => { saveRequestId=id; }, async detail => {
            if (!isCurrentSaveContext(saveContext)) return false;
            const confirmed = await requestDecision({
              title: '保存正式报表的修改？',
              text: detail.message,
              cancel: false,
              className: 'workflow-price-detail-dialog',
              actionsClass: 'workflow-price-detail-actions',
              buttons: [
                { label: '取消', value: false, className: 'secondary-button' },
                { label: '保存修改', value: true, className: 'primary-button' },
              ],
            }).promise;
            return confirmed && isCurrentSaveContext(saveContext);
          });
          if (!response) throw reportSaveCancelled;
          savedConfirmed = true;
          if(!isCurrentSaveContext(saveContext))return;
          activeDraftContext = null;
          editHistory.markSaved();
          response.results.forEach((result,index)=>{
            const op=operations[index];
            if(op.kind==='shift')shiftRevision.value=result.revision;
            if(op.kind==='supplement'){
              payload.value.supplements ||= {};
              payload.value.supplements[op.category]=result.supplement;
            }
            if(op.kind==='financial' && financialEditor.value){
              financialEditor.value.revision=result.revision;
              financialEditor.value.reportTokens=result.report_tokens||{};
              // Only advance drafts based on the exact snapshot this write replaced.
              for (const [key, draft] of parkedDrafts.value) {
                if (draft.context.reportToken && draft.context.reportToken === response.previous_report_tokens?.[key] && result.report_tokens?.[key]) {
                  draft.context.reportToken = result.report_tokens[key];
                  draft.context.financialRevision = result.revision;
                }
              }
              financialEditor.value.baseline=JSON.stringify(financialEditor.value.document);
              financialEditor.value.reason='';
            }
          });
          generationState.value='stale';
        }
        // 上下文已切换时不重载、不提示，避免把旧上下文的结果写进新上下文。
        if (isCurrentSaveContext(saveContext)) {
          await loadPreview(selectedDate.value, { fromSave: true, viewport:saveViewport });
          if (savedSupplement("non_oil")) {
            const reviewStillMissing = (payload.value?.supplement_requirements || [])
              .some((item) => item.key === "payment_review" && item.status === "missing");
            successNotice.value = reviewStillMissing
              ? "非油品销售收款已保存；仍待处理的是油品销售/会员充值的现金·富友对账。"
              : "非油品销售收款已保存，待补录状态已更新。";
          } else if (savedSupplement("payment_review")) {
            successNotice.value = "油品销售/会员充值的现金·富友及充值退款已保存，待补录状态已更新。";
          } else {
            successNotice.value = "修改已保存。";
          }
          await PetrolAppBridge?.refreshBusinessDay?.(saveContext.date);
        }
      } catch (caught) {
        if (caught === reportSaveCancelled) throw caught;
        if (isCurrentSaveContext(saveContext)) {
          const pending = saveCoordinator.hasPending(saveContext.station, saveContext.date);
          const outcome=saveOutcome({committed:savedConfirmed,pending,requestId:saveRequestId || caught?.requestId || '',status:caught?.status,reasonCode:caught?.detail?.code});
          errorStage.value=outcome.stage;
          const guidance=outcome.guidance;
          PetrolStationAPI.recordDiagnostic({request_id:outcome.requestId,status:outcome.status,outcome:outcome.code});
          const browserError = caught instanceof TypeError || caught instanceof ReferenceError || caught instanceof SyntaxError;
          error.value = guidance + (browserError ? " 浏览器执行或通信异常：" : " 原因：") + (caught?.message || "未知异常") + (outcome.requestId ? `（诊断编号：${outcome.requestId}）` : "");
          console.error('[report-save]', {stage:errorStage.value, name:caught?.name, status:caught?.status || 0, browser:navigator.userAgent});
        }
        throw caught;
      } finally {
        reportSession.finish(saveContext);
        if (isCurrentSaveContext(saveContext)) { busy.value = false; editHistory.state.last=financialEditor.value?.baseline?captureUndoFrame():null; }
      }
    }
    async function persistOpenReports(reports = [...parkedDrafts.value.keys()]) {
      const scope = captureSaveContext();
      const origin = activeReport.value, section = activeSection.value;
      const sheet = reportSheet.value?.activeSheet, tab = reportSheet.value?.handoverTab;
      const saveCurrent = async () => {
        await persistChanges();
        if (!isCurrentSaveContext(scope)) throw reportSaveCancelled;
        if (hasUnsaved.value) throw new Error("当前报表还有未保存的修改，请检查后重试。");
      };
      await saveCurrent();
      for (const report of reports) {
        const draft = parkedDrafts.value.get(report);
        if (!draft) continue;
        rememberReportHistory();
        await showReport(report, draft.section, true);
        await saveCurrent();
      }
      if (activeReport.value !== origin) {
        rememberReportHistory();
        await showReport(origin, section);
        if (origin === 'sales' && sheet) reportSheet.value?.selectSheet(sheet);
        if (origin === 'handover' && tab) reportSheet.value?.selectHandover(tab);
      }
    }
    async function saveChanges() {
      if (!canSaveChanges.value || !(await commitActiveEditor())) return;
      if (!canSaveChanges.value) return;
      try {
        await persistChanges();
      } catch (caught) { showSaveError(caught, '报表保存失败。'); }
    }
    async function triggerDownload(href, filename, requestOptions = {}) {
      // 下载也必须经过统一 API 层，普通链接不会携带 X-Station。
      return PetrolStationAPI.download(href, { filename, ...requestOptions });
    }
    async function postReport(mode, businessDate = selectedDate.value, stationNameOverride, acceptVolumeDifference = false) {
      const options = {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Station": encodeURIComponent(stationNameOverride ?? currentStationName()) },
        body: JSON.stringify({ business_date: businessDate, mode, accept_volume_difference: acceptVolumeDifference, expected_source_revision: payload.value?.report_readiness?.source_revision }),
        fallback: mode === "formal" ? "报表生成失败。" : "预览报表生成失败。",
      };
      if (stationNameOverride !== undefined) options.stationName = stationNameOverride;
      return PetrolStationAPI.request("/api/reports/generate", options);
    }
    async function downloadPreview() {
      if (previewDownloadPending || busy.value || !(await commitActiveEditor())) return;
      if (previewDownloadPending || busy.value) return;
      if (!selectedDate.value) return;
      const reportKey = activeReport.value;
      const reportType = PREVIEW_DOWNLOAD_TYPES[reportKey];
      if (!reportType) {
        error.value = "当前预览标签没有对应的报表类型。";
        return;
      }
      previewDownloadPending = true;
      busy.value = true;
      try {
        const dependsOnHandover = reportKey === 'sales' && financialEditor.value?.document.sales_follow_handover && parkedDrafts.value.has('handover');
        if (hasUnsaved.value || dependsOnHandover) await persistOpenReports(dependsOnHandover ? ['handover'] : []);
        // persistChanges manages busy for its own save lifecycle and clears it in
        // its finally block. Keep the UI locked while report generation continues.
        busy.value = true;
        const body = await postReport("preview");
        if (activeReport.value !== reportKey) throw new Error("预览标签已变化，请重新下载。");
        const previewFile = (body.files || []).find((item) => item.type === reportType);
        if (!previewFile?.download_url) throw new Error("当前预览报表没有可下载文件。");
        await triggerDownload(previewFile.download_url, previewFile.filename);
      } catch (caught) {
        if (caught !== reportSaveCancelled) error.value = caught?.message || "下载预览版失败。";
      } finally {
        busy.value = false;
        previewDownloadPending = false;
      }
    }
    async function generateFormal(event) {
      if (financialEditor.value?.actionBusy || financialEditor.value?.busy || busy.value || formalActionPending.value || !selectedDate.value) return;
      const initialScope=captureSaveContext();
      if (!(await commitActiveEditor()) || !isCurrentSaveContext(initialScope) || busy.value || formalActionPending.value) return;
      const appBridge = PetrolAppBridge;
      let releaseAction = null;
      if (typeof appBridge?.beginTodayWorkflowAction === "function") {
        releaseAction = appBridge.beginTodayWorkflowAction();
        if (!releaseAction) return;
      }
      const businessDate = selectedDate.value;
      const stationName = appBridge?.getStationName?.() || "";
      const appBusinessDate = appBridge?.getBusinessDate?.();
      const capturedScopeGeneration = reportScopeGeneration;
      const isCurrentReportScope = () => reportScopeGeneration === capturedScopeGeneration
        && selectedDate.value === businessDate
        && currentStationName() === stationName
        && (typeof appBridge?.getBusinessDate !== "function" || appBridge.getBusinessDate() === appBusinessDate);
      const triggerButton = event?.currentTarget;
      const triggerWasDisabled = triggerButton ? triggerButton.disabled : false;
      if (triggerButton) triggerButton.disabled = true;
      // 独立于保存 busy，保证导航守卫仍可处理普通离开；同步禁用生成入口以防双击。
      formalActionPending.value = true;
      try {
        if (!(await commitActiveEditor())) return;
        if (!isCurrentReportScope()) return;
        if (!payload.value?.report_readiness?.generated_financial_rule_version?.startsWith('pump-settlement-') && missingRequirements.value.some((item) => item.key === "price_detail")) {
          const resolution = await appBridge?.requestTodayPriceDetailResolution?.(businessDate, "missing");
          if (resolution === "return") { await appBridge?.openTodayPriceDetail?.(); return; }
          if (resolution === "stale") return;
        }
        if (!isCurrentReportScope()) return;
        const unsaved = parkedDrafts.value.size + changes.value.length + (hasFormDraft() ? 1 : 0) + (hasNonOilDraft.value ? 1 : 0) + (financialEditor.value?.dirty ? 1 : 0);
        if (readOnly.value && unsaved) throw new Error("该业务日已只读，请先撤销未保存草稿，再按已保存资料重新生成。");
        const reviewMissing = payload.value?.report_readiness?.generated_financial_rule_version === "orders-v1"
          && missingRequirements.value.some((item) => item.key === "payment_review");
        const otherMissing = missingRequirements.value.filter((item) => item.key !== "payment_review").length;
        const lines = ["即将按当前表内资料生成报表。"];
        if (unsaved) lines.push(`有 ${unsaved} 处修改尚未保存，将先自动保存再生成。`);
        if (reviewMissing) {
          lines.push("油品销售/会员充值的现金·富友尚未对账：本次将按系统参考值生成，并在报表中保留提醒。");
          lines.push("已保存的非油品销售收款会正常写入，不会被系统参考值覆盖。");
        }
        if (otherMissing) lines.push(`另有 ${otherMissing} 项待补录未完成，表内缺失位置保留空白，报表附缺项提醒。`);
        lines.push("资料不完整时仍可生成供核对的报表；不代表已核对或财务已签字。");
        const requiresGeneralConfirmation = unsaved || !payload.value?.report_readiness?.confirmable_volume_differences?.length;
        if (requiresGeneralConfirmation && !window.confirm(lines.join("\n"))) return;
        if (!isCurrentReportScope()) return;
        busy.value = true;
        // 先落库未保存草稿，保证生成的报表与当前预览一致（WYSIWYG）
        if (unsaved) await persistOpenReports();
        if (!isCurrentReportScope()) return;
        busy.value = true;
        if (hasUnsaved.value) throw new Error("修改未能全部保存；草稿已保留，未生成报表。");
        const differences = payload.value?.report_readiness?.confirmable_volume_differences || [];
        if (differences.length) {
          const amounts = differences.map(d =>
            `${d.oil}　泵码净量 ${d.pump_net_liters} 升，价档销量 ${d.allocated_liters} 升，差额 ${d.difference_liters} 升`);
          if (!window.confirm([...amounts, '保留以上差额生成正式报表？取消可返回核对。'].join('\n'))) return;
        }
        const body = await postReport("formal", businessDate, stationName, differences.length > 0);
        // 生成 POST 属于发起时的站点/业务日；切换后的晚到响应不得落到新页面。
        if (!isCurrentReportScope()) return;
        generationState.value = "generated";
        (body.files || []).forEach((file, index) => {
          window.setTimeout(() => {
            if (!isCurrentReportScope()) return;
            triggerDownload(file.download_url, file.filename, {
              stationName,
              shouldDownload: isCurrentReportScope,
            }).catch((caught) => {
              if (isCurrentReportScope()) error.value = caught?.message || "报表下载失败。";
            });
          }, index * 400);
        });
        if (!isCurrentReportScope()) return;
        await loadPreview(businessDate);
        if (!isCurrentReportScope()) return;
        await appBridge?.refreshBusinessDay?.(businessDate);
        generationState.value = "generated";
        const reportLabel = body.mode === 'formal' ? '正式报表' : '预览版';
        successNotice.value = `${reportLabel}已生成并开始下载（${(body.files || []).length} 个文件）。`;
      } catch (caught) {
        if (caught !== reportSaveCancelled && isCurrentReportScope()) error.value = caught?.message || "报表生成失败。";
      } finally {
        busy.value = false;
        formalActionPending.value = false;
        if (triggerButton?.isConnected) triggerButton.disabled = triggerWasDisabled;
        releaseAction?.();
      }
    }
    function updateChange(descriptor, label, nextValue, wasPending = false) {
      if (!descriptor?.key) return;
      const baseline = baselineValues.get(descriptor.key);
      const isText = descriptor.format === "text";
      const isEmpty = nextValue === "" || nextValue === null || nextValue === undefined;
      const normalized = isText ? String(nextValue ?? "").trim() : (isEmpty ? "" : parseAmount(nextValue, descriptor.allow_negative));
      if ((!isText && normalized === null) || (isText && !normalized)) return;
      const index = changes.value.findIndex((item) => item.key === descriptor.key);
      const baselineValue = isText
        ? String(baseline ?? "").trim()
        : baseline === null || baseline === undefined || baseline === "待录入" ? "" : Number(baseline);
      const sameAsBaseline = normalized !== "" && normalized === baselineValue;
      if (sameAsBaseline && !wasPending) {
        if (index >= 0) changes.value.splice(index, 1);
        descriptor.dirty = baselineValues.get(`${descriptor.key}:dirty`) === true;
        return;
      }
      const entry = {
        key: descriptor.key,
        label,
        before: wasPending || baselineValue === "" ? "待录入" : baseline,
        after: normalized === "" ? "已清空" : normalized,
      };
      if (index >= 0) changes.value.splice(index, 1, entry);
      else changes.value.unshift(entry);
      descriptor.dirty = true;
    }
    function recomputeDerived() {
      recomputePaymentModel();
      if (changes.value.some((change) => change.key.startsWith("classified."))) recomputeClassifiedModel();
      else {
        const block = payload.value?.handover?.classified_block;
        const baseline = baselinePayload?.handover?.classified_block;
        if (block && baseline && block.rows.length === baseline.rows.length) {
          block.rows.forEach((row, r) => row.forEach((cell, c) => { if (!cell.editable) cell.value = baseline.rows[r][c].value; }));
          if (block.total_row) block.total_row.forEach((cell, c) => { cell.value = baseline.total_row[c].value; });
          if (baselinePayload.handover.classified_caliber) payload.value.handover.classified_caliber = JSON.parse(JSON.stringify(baselinePayload.handover.classified_caliber));
          updateGridCells(block.title, [...block.rows, ...(block.total_row ? [block.total_row] : [])].flatMap((row, r) => row.map((cell, c) => [r, c, cell.value])));
        }
      }
      const price = payload.value?.sales?.price_block;
      price?.rows.forEach((row, r) => {
        const base = baselinePayload?.sales?.price_block?.rows[r];
        const today = parseAmount(row[2]?.value), previous = parseAmount(row[4]?.value);
        if (row[5]) row[5].value = today !== null && previous !== null ? Math.round((today - previous) * 100) / 100 : base?.[5]?.value;
        const density = Number(payload.value?.sales?.meta?.density?.[row[0]?.value]);
        if (row[3]) row[3].value = density > 0 && today !== null ? Math.round(today * density / 1000 * 10000) / 10000
          : row[0]?.value === base?.[0]?.value && today === Number(base?.[2]?.value) ? base?.[3]?.value : "保存后重算";
      });
      if (price) updateGridCells(price.title, price.rows.flatMap((row, r) => [3, 5].map((c) => [r, c, row[c]?.value])));
      syncTankRowsFromBlock();
      const tanks = payload.value?.handover?.tank_block;
      if (tanks) {
        const groups = new Map();
        tanks.rows.filter((row) => row[0]?.value !== "品种合计").forEach((row) => {
          const oil = row[1]?.value === "柴油" ? "0#" : row[1]?.value;
          if (!groups.has(oil)) groups.set(oil, []);
          groups.get(oil).push(row);
        });
        tanks.rows.forEach((row) => {
          const oil = row[1]?.value === "柴油" ? "0#" : row[1]?.value;
          const rows = groups.get(oil) || [];
          const aggregate = row[0]?.value === "品种合计";
          if (!aggregate && rows.length > 1) { if (row[9]) row[9].value = "按品种汇总"; if (row[10]) row[10].value = "按品种汇总"; return; }
          const complete = rows.length && rows.every((item) => parseAmount(item[4]?.value) !== null && parseAmount(item[8]?.value) !== null);
          if (aggregate) [4, 5, 6, 8].forEach((col) => { row[col].value = complete ? Math.round(rows.reduce((sum, item) => sum + (parseAmount(item[col]?.value, col === 6) || 0), 0) * 100) / 100 : "待录入"; });
          const salesRow = payload.value?.sales?.summary_block?.rows?.find((item) => item[0]?.value === oil);
          const sales = parseAmount(salesRow?.[1]?.value);
          if (row[9]) row[9].value = complete && sales !== null ? Math.round((rows.reduce((sum, item) => sum + (parseAmount(item[4]?.value) || 0) + (parseAmount(item[5]?.value) || 0) + (parseAmount(item[6]?.value, true) || 0), 0) - sales) * 100) / 100 : "保存后重算";
          if (row[10]) row[10].value = typeof row[9]?.value === "number" ? Math.round((row[9].value - rows.reduce((sum, item) => sum + Number(item[8].value), 0)) * 100) / 100 : "待录入";
        });
        updateGridCells(tanks.title, tanks.rows.flatMap((row, r) => row.map((cell, c) => [r, c, cell.value])));
      }
      const block = payload.value?.handover?.gun_block;
      if (block) {
        block.rows.forEach((row) => { if (row[5]) row[5].value = Math.round(((parseAmount(row[4]?.value) || 0) - (parseAmount(row[3]?.value) || 0)) * 100) / 100; });
        if (block.total_row?.[5]) block.total_row[5].value = Math.round(block.rows.reduce((sum, row) => sum + (Number(row[5]?.value) || 0), 0) * 100) / 100;
        const totals = payload.value.handover.gun_totals;
        if (totals) { totals.revised_volume = block.total_row?.[5]?.value || 0; totals.revision_delta = Math.round((totals.revised_volume - totals.original_volume) * 100) / 100; }
        updateGridCells(block.title, [...block.rows, ...(block.total_row ? [block.total_row] : [])].map((row, i) => [i, 5, row[5]?.value]));
      }
    }
    function recomputeClassifiedModel() {
      const handover = payload.value?.handover;
      const block = handover?.classified_block;
      if (!block) return;
      const numeric = (cell) => parseAmount(cell?.value) ?? 0;
      block.rows.forEach((row) => {
        const price = numeric(row[1]);
        const walk = numeric(row[2]);
        const returned = numeric(row[3]);
        const volumes = row.slice(5, 10).map(numeric);
        row[4].value = Math.round((walk - returned) * 100) / 100;
        volumes.forEach((volume, index) => { row[10 + index].value = Math.round(volume * price * 100) / 100; });
      });
      if (block.total_row) {
        for (let col = 2; col < block.total_row.length; col += 1) {
          if (col === 1) continue;
          block.total_row[col].value = Math.round(block.rows.reduce((sum, row) => sum + numeric(row[col]), 0) * 100) / 100;
        }
      }
      const caliber = handover.classified_caliber;
      if (caliber) {
        caliber.amount_source = "草稿试算：渠道升数×单价（保存不等于确认）";
        caliber.row_channel_deltas = block.rows.map((row) => Math.round((row.slice(5, 10).reduce((sum, cell) => sum + numeric(cell), 0) - numeric(row[4])) * 100) / 100);
        caliber.channel_volume_delta = Math.round(caliber.row_channel_deltas.reduce((sum, delta) => sum + delta, 0) * 100) / 100;
        caliber.walk_volume = block.total_row?.[2]?.value || 0;
        caliber.returned = block.total_row?.[3]?.value || 0;
        caliber.net_volume = block.total_row?.[4]?.value || 0;
        caliber.meter_delta = Math.round(((Number(caliber.meter_volume) || 0) - caliber.walk_volume) * 100) / 100;
        caliber.order_delta = Math.round((caliber.net_volume - (Number(caliber.order_net_volume) || 0)) * 100) / 100;
      }
      if (gridInstances.has(block.title)) {
        const updates = [];
        block.rows.forEach((row, rowIndex) => {
          [4, 10, 11, 12, 13, 14].forEach((colIndex) => updates.push([rowIndex, colIndex, row[colIndex].value]));
        });
        if (block.total_row) {
          block.total_row.forEach((cell, colIndex) => updates.push([block.rows.length, colIndex, cell.value]));
        }
        if (updates.length) updateGridCells(block.title, updates);
      }
    }
    function recomputePaymentModel() {
      const payment = payload.value?.payment;
      if (payment?.meta?.confirmed_financial) return;
      if (!payment?.split_block || !payment?.summary_block) return;
      const splitRows = payment.split_block.rows || [];
      const summaryRows = payment.summary_block.rows || [];
      const customer = payment.customer_block;
      if (customer) {
        const bindings = customer.bindings || [];
        const connect = (target, summarySource, splitSource) => bindings.forEach(([source, index], column) => {
          target[column] = source === "summary" ? summarySource[index] : splitSource[index];
        });
        customer.rows.forEach((row, index) => connect(row, summaryRows[index], splitRows[index]));
        if (customer.total_row) connect(customer.total_row, payment.summary_block.total_row, payment.split_block.total_row);
      }
      const refundIndex = payment.split_block.headers?.indexOf("充值退款") ?? -1;
      splitRows.forEach((splitRow, index) => {
        const total = splitRow.slice(1).reduce((sum, cell, offset) => {
          const colIndex = offset + 1;
          const amount = Number(cell.value) || 0;
          return sum + (colIndex === refundIndex ? -amount : amount);
        }, 0);
        if (summaryRows[index]) {
          const roundedTotal = Math.round(total * 100) / 100;
          // 非油品销售来自支付方式人工补录，应收与实收使用同一补录合计。
          if (splitRow[0]?.value === "非油品销售") summaryRows[index][4].value = roundedTotal;
          summaryRows[index][5].value = roundedTotal;
          summaryRows[index][6].value = Math.round(((Number(summaryRows[index][4].value) || 0) - roundedTotal) * 100) / 100;
        }
      });
      const totalRow = payment.summary_block.total_row;
      [4, 5, 6].forEach((col) => {
        totalRow[col].value = Math.round(summaryRows.reduce((sum, row) => sum + (Number(row[col].value) || 0), 0) * 100) / 100;
      });
      // 拆分表合计行：每个支付渠道列即时求和
      const splitTotal = payment.split_block.total_row;
      if (splitTotal) {
        for (let col = 1; col < splitTotal.length; col += 1) {
          splitTotal[col].value = Math.round(splitRows.reduce((sum, row) => sum + (Number(row[col]?.value) || 0), 0) * 100) / 100;
        }
      }
      totalRow[9].value = summaryRows[0]?.[9]?.value;
      payment.summary_cards[0].value = summaryRows[0]?.[5]?.value || 0;
      payment.summary_cards[1].value = Math.round(summaryRows.reduce((sum, row) => sum + (Number(row[5].value) || 0), 0) * 100) / 100;
      payment.summary_cards[2].value = summaryRows[1]?.[5]?.value || 0;
      payment.meta.fuel_amount_delta = summaryRows[0]?.[6]?.value || 0;
      notice.value = buildNotice({ ...payload.value, payment });
      if (gridInstances.has(payment.summary_block.title)) {
        const updates = [];
        [...summaryRows, totalRow].forEach((row, rowIndex) => row.forEach((cell, colIndex) => updates.push([rowIndex, colIndex, cell.value])));
        if (updates.length) updateGridCells(payment.summary_block.title, updates);
      }
      if (gridInstances.has(payment.split_block.title) && splitTotal) {
        updateGridCells(payment.split_block.title, splitTotal.map((cell, colIndex) => [splitRows.length, colIndex, cell.value]));
      }
      if (customer && gridInstances.has(customer.title)) {
        updateGridCells(customer.title, [...customer.rows, customer.total_row].flatMap((row, rowIndex) => row.map((cell, column) => [rowIndex, column, cell.value])));
      }
    }
    function isOilDescriptor(descriptor) {
      return descriptor?.key?.endsWith(".oil")
        && ["classified.", "tank.", "gun.", "price."].some((prefix) => descriptor.key.startsWith(prefix));
    }
    function priceGroupMetadata(block) {
      const metadata = new Map();
      if (block !== activeReportModel.value?.price_block) return metadata;
      const groupColumns = ["车流量"]
        .map((header) => block.headers?.indexOf(header) ?? -1)
        .filter((col) => col >= 0);
      let start = 0;
      const rows = block.rows || [];
      for (let row = 1; row <= rows.length; row += 1) {
        const sameOil = row < rows.length && rows[row]?.[0]?.value === rows[start]?.[0]?.value;
        if (sameOil) continue;
        const rowIndexes = Array.from({ length: row - start }, (_, offset) => start + offset);
        if (rowIndexes.length > 1) {
          groupColumns.forEach((col) => rowIndexes.forEach((rowIndex, offset) => {
            metadata.set(`${rowIndex}:${col}`, {
              role: offset === 0 ? "first" : "continuation",
              span: rowIndexes.length,
              rowIndexes,
            });
          }));
        }
        start = row;
      }
      return metadata;
    }
    function updateGridCells(title, updates) {
      const table = gridInstances.get(title);
      if (!table || !updates?.length) return;
      const targetBlock = allBlocks().find((item) => item?.title === title);
      const targetCells = targetBlock
        ? [...(targetBlock.rows || []), ...(targetBlock.total_row ? [targetBlock.total_row] : [])]
        : [];
      const patches = new Map();
      updates.forEach(([row, col, value]) => {
        const id = targetCells[row] ? rowId(targetCells[row]) : null;
        const renderedRow = table.getRows().find((item) => item.getData()?.id === id);
        if (!renderedRow) return;
        if (!patches.has(id)) patches.set(id, { id });
        patches.get(id)[`c${col}`] = value;

      });
      if (patches.size) table.updateData([...patches.values()]).catch(() => { /* 切换页签时表格可能已销毁 */ });
    }
    function selectGridRow(table, rowIndex) {
      if (!table || rowIndex < 0) return;
      try {
        const row = table.getRows().find((item) => item.getData()?.__rowIndex === rowIndex);
        if (!row) return;
        table.getRows().forEach((item) => item.getElement().classList.remove("preview-grid-active-row"));
        row.getElement().classList.add("preview-grid-active-row");
      } catch { /* 切换页签时表格可能已销毁 */ }
    }
    function resizeGridInstances() {
      gridInstances.forEach((instance, title) => {
        if (!gridContainers.get(title)?.clientWidth) return;
        try { instance.redraw(true); } catch { /* 已销毁则忽略 */ }
      });
    }
    function renderBlocks() {
      // 先确认当前区块存在再销毁旧表格：跳转目标页签在当前报表下不存在时
      // （例如从销售日报点“去拆分表”），不能把工作区清成空白。
      const block = activeBlock.value;
      if (!activeReportModel.value || !block) return;
      stopGrids();
      const container = gridContainers.get(block.title);
      if (!container) return;
      const isClassifiedBlock = activeReport.value === "handover"
        && activeSection.value === "classified"
        && !activeReportModel.value?.meta?.confirmed_financial
        && block === activeReportModel.value?.classified_block;
      const cells = [...(block.rows || []), ...(block.total_row ? [block.total_row] : [])];
      cells.flat().forEach((cell) => {
        if (!cell?.key || baselineValues.has(cell.key)) return;
        baselineValues.set(cell.key, cell.value);
        baselineValues.set(`${cell.key}:dirty`, Boolean(cell.dirty));
      });
      const totalIndex = block.total_row ? cells.length - 1 : -1;
      const isWideBlock = (block.headers?.length || 0) > 8;
      const tableRowHeight = isWideBlock ? 46 : 52;
      const groupMetadata = priceGroupMetadata(block);
      const hasGroupedRows = groupMetadata.size > 0;
      container.classList.toggle("preview-grid-wide", isWideBlock);
      container.classList.toggle("preview-grid-grouped", hasGroupedRows);
      container.classList.toggle("preview-grid-classified", isClassifiedBlock);
      container.style.setProperty("--preview-grid-row-height", `${tableRowHeight}px`);
      const data = cells.map((row, rowIndex) => {
        const record = { id: rowId(row), __rowIndex: rowIndex, __total: rowIndex === totalIndex, __descriptors: row, __groups: {} };
        row.forEach((cell, colIndex) => {
          record[`c${colIndex}`] = cell.value;
          const group = groupMetadata.get(`${rowIndex}:${colIndex}`);
          if (group) record.__groups[`c${colIndex}`] = group;
        });
        return record;
      });
      const descriptorFor = (cell) => {
        const record = cell.getRow().getData();
        const col = Number(cell.getField().slice(1));
        return { descriptor: record.__descriptors?.[col] || {}, row: record.__rowIndex, col, record };
      };
      const clearCellStateClasses = (element) => {
        ["preview-number-cell", "preview-wrap-cell", "preview-editable-cell", "preview-dirty-cell", "preview-pending-cell", "preview-total-cell", "preview-align-right", "preview-group-first", "preview-group-continuation"]
          .forEach((name) => element.classList.remove(name));
      };
      const formatter = (cell) => {
        const { descriptor, row, col, record } = descriptorFor(cell);
        const element = cell.getElement();
        clearCellStateClasses(element);
        cellClass(descriptor, row === totalIndex ? -1 : row).split(" ").filter((name) => name && !(record.__added && name === "preview-dirty-cell")).forEach((name) => element.classList.add(name));
        const group = record.__groups?.[`c${col}`];
        if (group) element.classList.add(group.role === "first" ? "preview-group-first" : "preview-group-continuation");
        const editableHint = !readOnly.value && (descriptor.editable || descriptor.fact_target) && group?.role !== "continuation" ? "；可编辑，输入后按 Enter 确认" : "；系统派生值，只读";
        if (descriptor.fact_target && !readOnly.value) element.classList.add("preview-editable-cell");
        element.title = `${descriptor.source ? `来源：${descriptor.source}` : "来源：报表模型"}${editableHint}`;
        element.setAttribute("aria-label", `${descriptorLabel(block, row, col)}，当前值 ${descriptor.value ?? "待录入"}，${element.title}`);
        const currentValue = cell.getValue();
        const value = descriptor.pending && (currentValue === "" || currentValue == null || currentValue === "待录入")
          ? "待录入"
          : formatValue(currentValue, descriptor.format);
        const output = document.createElement("span");
        output.className = group?.role === "first" ? "preview-group-span" : "preview-cell-value";
        if (group?.role === "first") {
          output.style.height = `${group.span * tableRowHeight}px`;
          output.classList.toggle("preview-group-span-editable", Boolean(descriptor.editable));
          if (descriptor.editable) {
            output.tabIndex = 0;
            output.setAttribute("role", "button");
            output.setAttribute("aria-label", `${descriptorLabel(block, row, col)}，按 Enter 编辑`);
            const open = (event) => openGroupedEditor(event, cell, output, descriptor, row, col, record);
            // Tabulator starts range selection on mousedown. The grouped span
            // is an independent editor, so keep this pointer out of that flow.
            const blockRangeSelection = (event) => {
              event.stopPropagation();
            };
            output.addEventListener("pointerdown", blockRangeSelection);
            output.addEventListener("mousedown", blockRangeSelection);
            output.addEventListener("click", open);
            output.addEventListener("keydown", (event) => {
              if (event.key !== "Enter" && event.key !== " ") return;
              event.preventDefault();
              open(event);
            });
          }
        }
        if (descriptor.fact_target && !readOnly.value) {
          output.tabIndex = 0; output.setAttribute("role", "button");
          const openFact = () => financialEditor.value?.editFact(descriptor.fact_target);
          output.addEventListener("click", openFact);
          output.addEventListener("keydown", event => { if (["Enter", " "].includes(event.key)) { event.preventDefault(); openFact(); } });
        }
        output.textContent = group?.role === "continuation" ? "" : value;
        if (descriptor.fact_target && !descriptor.pending && ['reference','confirmed'].includes(descriptor.status)) {
          const badge = document.createElement('small'); badge.className = 'report-cell-status';
          badge.textContent = descriptor.status === 'reference' ? '参考／未确认' : '已确认'; output.appendChild(badge);
        }
        return output;
      };
      const validator = (cell, value) => {
        const { descriptor, row, col } = descriptorFor(cell);
        if (!descriptor.editable) return true;
        const isEmpty = value === "" || value === null || value === undefined;
        if (descriptor.format === "text") {
          const valid = Boolean(String(value ?? "").trim());
          if (!valid) cellInputError.value = `${descriptorLabel(block, row, col)}不能为空。`;
          return valid;
        }
        // 原本待录入的空值可继续留空；已有值被清空时 Tabulator 的 blocking
        // 校验会取消提交并保留原值。
        if (isEmpty) {
          if (descriptor.pending) return true;
          cellInputError.value = `${descriptorLabel(block, row, col)}不能为空，只能输入数字。`;
          return false;
        }
        const valid = parseAmount(value, descriptor.allow_negative) !== null;
        if (!valid) {
          cellInputError.value = descriptor.allow_negative
            ? `${descriptorLabel(block, row, col)}只能输入数字。`
            : `${descriptorLabel(block, row, col)}只能输入大于等于 0 的数字。`;
        }
        return valid;
      };
      const setGridEditing = (editing) => {
        container.classList.toggle("preview-grid-editing", editing);
      };
      let editScrollState = null;
      const captureEditScroll = () => {
        const holder = container.querySelector(".tabulator-tableholder");
        return {
          holder,
          holderLeft: holder?.scrollLeft || 0,
          holderTop: holder?.scrollTop || 0,
          pageLeft: Number(window.scrollX ?? window.pageXOffset ?? 0),
          pageTop: Number(window.scrollY ?? window.pageYOffset ?? 0),
        };
      };
      const restoreEditScroll = (state) => {
        if (!state) return;
        if (state.holder?.isConnected) {
          state.holder.scrollLeft = state.holderLeft;
          state.holder.scrollTop = state.holderTop;
        }
        // Tabulator's built-in input editor calls focus(), which can scroll the
        // browser viewport even when the clicked cell is already visible.
        window.scrollTo?.(state.pageLeft, state.pageTop);
      };
      const settleEditScroll = () => {
        const state = editScrollState;
        editScrollState = null;
        if (!state) return;
        // updateData/recomputeDerived may finish in the next frame, so restore
        // twice without changing the row selection or intended table position.
        requestAnimationFrame(() => {
          restoreEditScroll(state);
          requestAnimationFrame(() => restoreEditScroll(state));
        });
      };
      const setGroupedRangeOverlayHidden = (hidden) => {
        // Tabulator always keeps one active range for keyboard navigation.
        // While the custom merged editor is open, hide that unrelated marker
        // directly so its blue outline and resize handle cannot leak through.
        const overlay = container.querySelector(".tabulator-range-overlay");
        if (!overlay) return;
        overlay.hidden = hidden;
        if (hidden) overlay.setAttribute("aria-hidden", "true");
        else overlay.removeAttribute("aria-hidden");
      };
      const applyEditedValue = (descriptor, row, col, record, value) => {
        const isText = descriptor.format === "text";
        const isEmpty = value === "" || value === null || value === undefined;
        const parsed = isText ? String(value ?? "").trim() : (isEmpty ? "" : parseAmount(value, descriptor.allow_negative));
        if ((!isText && parsed === null) || (isText && !parsed) || (isEmpty && !descriptor.pending)) {
          if (!cellInputError.value) {
            cellInputError.value = descriptorLabel(block, row, col) + (isText ? "不能为空。" : "只能输入数字。");
          }
          return false;
        }
        if (descriptor.value === parsed && Boolean(descriptor.pending) === isEmpty) {
          cellInputError.value = "";
          return true;
        }
        const group = record.__groups?.[`c${col}`];
        const affectedRows = group?.role === "first" ? group.rowIndexes : [row];
        const currentRows = [...(block.rows || []), ...(block.total_row ? [block.total_row] : [])];
        affectedRows.forEach((rowIndex) => {
          const affected = currentRows[rowIndex]?.[col];
          if (!affected?.editable) return;
          const affectedWasPending = Boolean(affected.pending);
          affected.value = parsed;
          affected.pending = isEmpty;
          updateChange(affected, descriptorLabel(block, rowIndex, col), parsed, affectedWasPending);
        });
        updateGridCells(block.title, affectedRows.map((rowIndex) => [rowIndex, col, parsed]));
        cellInputError.value = "";
        if (descriptor.key?.startsWith("tank.")) syncTankRowsFromBlock();
        if (descriptor.key?.startsWith("gun.") && (col === 3 || col === 4)) {
          const gunRow = block.rows?.[row];
          if (gunRow) {
            const start = parseAmount(gunRow[3]?.value) ?? 0;
            const end = parseAmount(gunRow[4]?.value) ?? 0;
            gunRow[5].value = Math.round((end - start) * 100) / 100;
            updateGridCells(block.title, [[row, 5, gunRow[5].value]]);
          }
        }
        recomputeDerived();
        return true;
      };
      const openGroupedEditor = async (event, cell, output, descriptor, row, col, record) => {
        if (readOnly.value) return;
        event.preventDefault();
        event.stopPropagation();
        if (groupedEditor?.output === output) return;
        if (groupedEditor && !groupedEditor.commit()) return;
        if (!(await commitActiveEditor())) return;
        const input = document.createElement("input");
        input.type = "text";
        input.inputMode = "decimal";
        input.autocomplete = "off";
        input.spellcheck = false;
        input.className = "preview-group-input";
        input.value = descriptor.pending ? "" : String(cell.getValue() ?? "");
        input.setAttribute("aria-label", `${descriptorLabel(block, row, col)}，输入数值`);
        const displayValue = output.textContent;
        const host = cell.getElement();
        const cancel = () => {
          if (groupedEditor?.output !== output) return;
          groupedEditor = null;
          setGridEditing(false);
          setGroupedRangeOverlayHidden(false);
          host.classList.remove("preview-group-host-editing");
          output.classList.remove("preview-group-span-editing");
          output.replaceChildren();
          output.textContent = displayValue;
          settleEditScroll();
        };
        const commit = () => {
          if (groupedEditor?.output !== output) return true;
          if (!applyEditedValue(descriptor, row, col, record, input.value)) {
            setTimeout(() => input.focus(), 0);
            return false;
          }
          groupedEditor = null;
          setGridEditing(false);
          setGroupedRangeOverlayHidden(false);
          host.classList.remove("preview-group-host-editing");
          settleEditScroll();
          return true;
        };
        groupedEditor = { output, commit, cancel };
        setGridEditing(true);
        setGroupedRangeOverlayHidden(true);
        host.classList.add("preview-group-host-editing");
        output.classList.add("preview-group-span-editing");
        output.replaceChildren(input);
        input.addEventListener("pointerdown", (inputEvent) => inputEvent.stopPropagation());
        input.addEventListener("mousedown", (inputEvent) => inputEvent.stopPropagation());
        input.addEventListener("click", (inputEvent) => inputEvent.stopPropagation());
        input.addEventListener("keydown", (inputEvent) => {
          if (inputEvent.key === "Enter") {
            inputEvent.preventDefault();
            commit();
          } else if (inputEvent.key === "Escape") {
            inputEvent.preventDefault();
            cancel();
          }
        });
        input.addEventListener("blur", () => commit());
        requestAnimationFrame(() => {
          try { input.focus({ preventScroll: true }); }
          catch { input.focus(); }
          input.select();
          restoreEditScroll(editScrollState);
        });
      };
      const cellEdited = (cell) => {
        setGridEditing(false);
        const { descriptor, row, col, record } = descriptorFor(cell);
        if (!descriptor.editable || cell.getOldValue() === cell.getValue()) {
          settleEditScroll();
          return;
        }
        applyEditedValue(descriptor, row, col, record, cell.getValue());
        settleEditScroll();
      };
      const makeRowHeader = (cell) => {
        const record = cell.getRow().getData();
        const row = record.__rowIndex;
        const element = cell.getElement();
        element.classList.add("preview-insert-row-header");
        element.classList.toggle("preview-added-row-header", Boolean(record.__added));
        if (record.__added) element.title = "新增行";
        else element.removeAttribute("title");
        if (record.__total) {
          element.classList.add("preview-insert-row-total");
          element.setAttribute("aria-label", "合计行");
          return "合计";
        }
        element.classList.remove("preview-insert-row-total");
        const wrap = document.createElement("span");
        wrap.className = "preview-row-insert-wrap";
        const button = document.createElement("button");
        button.type = "button";
        button.className = "preview-row-insert-button";
        button.textContent = "+";
        button.disabled = readOnly.value;
        button.title = `在第 ${row + 1} 行下方插入新价档`;
        button.setAttribute("aria-label", button.title);
        // Keep focus in the editor until the click handler commits explicitly.
        // This also lets the pointer sequence finish before the row header is redrawn.
        button.addEventListener("mousedown", (event) => {
          if (event.button !== 0) return;
          event.preventDefault();
          event.stopImmediatePropagation();
        });
        button.addEventListener("click", (event) => {
          event.preventDefault();
          event.stopPropagation();
          runClassifiedRowOperation(() => insertClassifiedRowAfter(cell.getRow().getData().__rowIndex));
        });
        const removeButton = document.createElement("button");
        removeButton.type = "button";
        removeButton.className = "preview-row-remove-button";
        removeButton.textContent = "−";
        removeButton.disabled = readOnly.value || block.rows.length <= 1;
        removeButton.title = removeButton.disabled ? "分类收款明细至少保留一行" : `删除第 ${row + 1} 行价档`;
        removeButton.setAttribute("aria-label", removeButton.title);
        removeButton.addEventListener("mousedown", (event) => {
          if (event.button !== 0) return;
          event.preventDefault();
          event.stopImmediatePropagation();
        });
        removeButton.addEventListener("click", (event) => {
          event.preventDefault();
          event.stopPropagation();
          if (!removeButton.disabled) runClassifiedRowOperation(() => removeClassifiedRowAt(cell.getRow().getData().__rowIndex));
        });
        const number = document.createElement("span");
        number.className = "preview-row-number";
        number.textContent = String(row + 1);
        wrap.append(button, removeButton, number);
        return wrap;
      };
      const visualTextWidth = (value, fontSize) => Array.from(String(value ?? "")).reduce((width, character) => {
        // 中文按全角，数字/拉丁字符按约 0.56em 估算；最终仍由 Tabulator
        // 在实际字体下布局，此处只负责给出不会裁数值的安全最小宽度。
        return width + (/[^\x00-\xff]/.test(character) ? fontSize : fontSize * 0.64);
      }, 0);
      const columnMinWidth = (title, col) => {
        const fontSize = isWideBlock ? 13 : 15;
        const padding = isWideBlock ? 14 : 28;
        const descriptors = cells.map((row) => row[col]).filter(Boolean);
        const textColumn = descriptors.some((descriptor) => descriptor.format === "text");
        const headerWidth = visualTextWidth(title, fontSize) + padding;
        const contentWidth = Math.max(0, ...descriptors.map((descriptor) => visualTextWidth(
          formatValue(descriptor.value, descriptor.format), fontSize,
        ))) + padding;
        const floor = isWideBlock ? 96 : 114;
        // 长说明允许换行，避免为了极端文本把整张表撑得过宽；数值列则完整容纳
        // 当前最长格式化结果，浏览器缩放后也不会从左侧裁掉数字。
        const ceiling = textColumn ? 260 : (isWideBlock ? 148 : 180);
        return Math.round(Math.min(ceiling, Math.max(floor, headerWidth, contentWidth)));
      };
      const columns = (block.headers || []).map((title, col) => {
        const hasOilEditor = cells.some((row) => isOilDescriptor(row[col]));
        const hasTextCells = cells.some((row) => row[col]?.format === "text");
        return {
          title,
          field: `c${col}`,
          minWidth: columnMinWidth(title, col),
          widthGrow: col === 0 ? 1.25 : 1,
          headerSort: false,
          headerHozAlign: "center",
          hozAlign: cells.some((row) => row[col]?.format !== "text") ? "right" : "left",
          resizable: true,
          variableHeight: hasTextCells && !hasGroupedRows,
          formatter,
          editable: (cell) => {
            const { descriptor, record } = descriptorFor(cell);
            return Boolean(!readOnly.value && descriptor.editable && !record.__groups?.[`c${col}`]);
          },
          // 数值列使用 Tabulator 的 input editor，而不是浏览器 number 控件；
          // 这样没有突兀的上下步进箭头，合法性仍由 blocking validator 保证。
          editor: hasOilEditor ? "list" : "input",
          editorParams: hasOilEditor
            ? { values: ["92#", "95#", "0#"], autocomplete: false, clearable: false, verticalNavigation: "editor" }
            : () => {
              return {
                selectContents: true,
                elementAttributes: { inputmode: "decimal", autocomplete: "off", spellcheck: "false" },
              };
            },
          validator,
          cellEdited,
        };
      });
      const table = new Tabulator(container, {
        data,
        columns,
        ...(isClassifiedBlock ? { minHeight: 0, maxHeight: "clamp(260px, calc(100vh - 360px), 640px)" } : {}),
        index: "id",
        layout: "fitColumns",
        ...(hasGroupedRows ? { rowHeight: tableRowHeight } : {}),
        // Tabulator's basic renderer clears the scrollable body for row API
        // updates; its virtual renderer keeps the table's scroll anchor in place.
        renderVertical: isClassifiedBlock ? "virtual" : "basic",
        renderHorizontal: "basic",
        columnHeaderVertAlign: "middle",
        editTriggerEvent: "click",
        validationMode: "blocking",
        cellEditing: () => {
          const state = editScrollState ||= captureEditScroll();
          setGridEditing(true);
          requestAnimationFrame(() => restoreEditScroll(state));
        },
        cellEditCancelled: () => {
          setGridEditing(false);
          settleEditScroll();
        },
        clipboard: true,
        clipboardCopyRowRange: "all",
        clipboardPasteAction: () => {},
        // 分类表优先保证左侧逐行操作始终固定可见；Tabulator 明确不建议
        // 把自定义冻结行头和范围选择同时启用。其他表保留范围复制粘贴。
        selectableRange: isClassifiedBlock ? false : 1,
        selectableRangeClearCells: false,
        rowHeader: isClassifiedBlock ? {
          formatter: makeRowHeader,
          headerSort: false,
          frozen: true,
          width: 104,
          minWidth: 104,
          resizable: false,
          hozAlign: "center",
          cssClass: "preview-row-actions-column",
        } : false,
        rowFormatter(rowComponent) {
          rowComponent.getElement().classList.toggle("preview-grid-total-row", Boolean(rowComponent.getData().__total));
          rowComponent.getElement().classList.toggle("preview-grid-added-row", Boolean(rowComponent.getData().__added));
        },
      });
      table.on("rowClick", (event, rowComponent) => {
          const row = rowComponent.getData().__rowIndex;
          if (rowComponent.getData().__total) return;
          table.getRows().forEach((item) => item.getElement().classList.remove("preview-grid-active-row"));
          rowComponent.getElement().classList.add("preview-grid-active-row");
          if (activeReport.value === "handover" && activeSection.value === "classified") classifiedSelectedRow.value = row;
          if (activeReport.value === "handover" && activeSection.value === "tanks") {
            tankSelectedRow.value = block.rows[row]?.[0]?.value !== "品种合计" ? row : -1;
          }
      });
      const pasteController = new AbortController();
      table.on("tableDestroyed", () => pasteController.abort());
      // Editable cells may consume click while opening their editor. Select
      // the row before Tabulator handles the pointer, without cancelling edits.
      container.addEventListener("pointerdown", (event) => {
        if (event.target?.closest?.(".tabulator-cell.preview-editable-cell")) editScrollState = captureEditScroll();
        const element = event.target?.closest?.(".tabulator-row");
        if (!element) return;
        const component = table.getRows().find((item) => item.getElement() === element);
        const record = component?.getData();
        if (!record || record.__total) return;
        const row = record.__rowIndex;
        table.getRows().forEach((item) => item.getElement().classList.toggle("preview-grid-active-row", item === component));
        if (activeReport.value === "handover" && activeSection.value === "classified") classifiedSelectedRow.value = row;
        if (activeReport.value === "handover" && activeSection.value === "tanks") tankSelectedRow.value = block.rows[row]?.[0]?.value !== "品种合计" ? row : -1;
      }, { capture: true, signal: pasteController.signal });
      let pasteAnchor = null;
      table.on("cellClick", (_event, cell) => { pasteAnchor = cell; });
      // Capture TSV before Tabulator's range parser: never compress away protected
      // columns or partially apply an invalid rectangle.
      container.addEventListener("paste", (event) => {
        const text = event.clipboardData?.getData("text/plain");
        if (!text || (!text.includes("\t") && !text.includes("\n"))) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        const targetElement = event.target?.closest?.(".tabulator-cell[tabulator-field]");
        const targetRowElement = targetElement?.closest(".tabulator-row");
        const targetRow = targetRowElement ? table.getRows().find((row) => row.getElement() === targetRowElement) : null;
        const targetCell = targetRow?.getCell(targetElement.getAttribute("tabulator-field"));
        const activeCell = activeEditorCell(table);
        const anchor = activeCell || targetCell || pasteAnchor;
        if (!anchor) { cellInputError.value = "请先选择粘贴起始单元格。"; return; }
        const start = descriptorFor(anchor);
        const matrix = text.replace(/\r/g, "").replace(/\n$/, "").split("\n").map((line) => line.split("\t"));
        const patches = [];
        if (matrix.some((row) => row.length !== matrix[0].length)) { cellInputError.value = "粘贴内容必须是完整矩形。"; return; }
        for (let r = 0; r < matrix.length; r += 1) {
          for (let c = 0; c < matrix[r].length; c += 1) {
            const row = start.row + r, col = start.col + c;
            const descriptor = cells[row]?.[col];
            if (!descriptor || row === totalIndex || !descriptor.editable || groupMetadata.get(`${row}:${col}`)?.role === "continuation") {
              cellInputError.value = `粘贴第 ${row + 1} 行、第 ${col + 1} 列包含只读、合计或越界单元格；未修改任何值。`; return;
            }
            const raw = matrix[r][c].trim();
            const value = descriptor.format === "text" ? raw : parseAmount(raw, descriptor.allow_negative);
            if (value === null || value === "" || (isOilDescriptor(descriptor) && !["92#", "95#", "0#"].includes(value))) {
              cellInputError.value = `${descriptorLabel(block, row, col)}粘贴值无效；未修改任何值。`; return;
            }
            patches.push({ row, col, descriptor, value });
          }
        }
        activeCell?.cancelEdit?.();
        patches.forEach(({ row, col, descriptor, value }) => {
          const pending = descriptor.pending;
          descriptor.value = value; descriptor.pending = false;
          updateChange(descriptor, descriptorLabel(block, row, col), value, pending);
        });
        updateGridCells(block.title, patches.map(({ row, col, value }) => [row, col, value]));
        recomputeDerived();
        cellInputError.value = "";
      }, { capture: true, signal: pasteController.signal });
      gridInstances.set(block.title, table);
    }
    function buildNotice(nextPayload) {
      const parts = [];
      const delta = Number(nextPayload?.payment?.meta?.fuel_amount_delta || 0);
      if (Math.abs(delta) > 0.004) parts.push(`油品销售差额 ${formatValue(delta, "money")} 元（订单实付合计与分项渠道合计差异）`);
      if ((nextPayload?.supplement_requirements || []).some((item) => item.key === "shift_cash" && item.status === "missing")) parts.push("交班表现金尚未录入");
      return parts.join("；");
    }
    async function loadPreview(date = currentBusinessDate(), options = {}) {
      ensureDraftGuardRegistered();
      const nextDate = date || "";
      const nextStation = currentStationName();
      // A background workflow refresh must not replace a draft or silently
      // attach the latest CAS revision to values read before another save.
      const preserveDraft = () => !options.fromSave && !options.discardDraft && loadedDate === nextDate && loadedStation === nextStation && (hasUnsaved.value || parkedDrafts.value.size);
      // 被忽略的后台读取不能作废保存后正在进行的回读，否则页面会保留旧草稿。
      const saving = reportSession.inFlight;
      if (!options.fromSave && saving && saving.date === nextDate && saving.station === nextStation && isCurrentSaveContext(saving)) return;
      if (preserveDraft()) return;
      const requestId = ++previewRequestId;
      const sameDocument=Boolean(payload.value && loadedDate===nextDate && loadedStation===nextStation);
      pendingViewport=sameDocument?{...(options.viewport||captureViewport(requestId)),requestId}:null;
      refreshing.value=sameDocument;
      invalidateFactPreview();
      if (nextDate !== selectedDate.value || nextStation !== stationName.value) reportScopeGeneration += 1;
      selectedDate.value = nextDate;
      stationName.value = nextStation;
      error.value = "";
      errorStage.value = null;
      if (!selectedDate.value) { model.value = null; return; }
      loading.value = true;
      try {
        if (!options.fromSave) await resolvePendingSave(nextStation, nextDate);
        if (requestId !== previewRequestId) return;
        const nextPayload = await PetrolStationAPI.request(
          `/api/business-days/${encodeURIComponent(selectedDate.value)}/report-preview`,
          { fallback: "无法读取该业务日的预览数据。" },
        );
        if (requestId !== previewRequestId) return;
        // 保存飞行中，同上下文的刷新会覆盖修订基础并丢弃表单，直接丢弃；保存完成后会自行重载。
        if (!options.fromSave && reportSession.inFlight && isCurrentSaveContext(reportSession.inFlight)) return;
        if (preserveDraft()) return;
        // 业务日/站点相对上次载入发生变化时前进保存代次，使晚到的旧保存响应失效；
        // 旧保存被遗弃后释放 busy，新上下文不应被旧保存锁住。
        if (loadedDate !== selectedDate.value || loadedStation !== currentStationName()) {
          clearReportHistory();
          savedReportFrames.clear();
          parkedDrafts.value.clear();
          reportSession.invalidate();
          if (reportSession.inFlight && !isCurrentSaveContext(reportSession.inFlight)) busy.value = false;
          generationState.value = "loaded";
        }
        if (nextPayload.latest_report) generationState.value = nextPayload.latest_report.generated ? "generated" : "stale";
        editHistory.state.loading=true;
        editHistory.state.last=null;
        if (options.discardDraft) {
          if (options.discardOtherReports) {
            for (const report of parkedDrafts.value.keys()) editHistory.discardDraft(report);
            parkedDrafts.value.clear();
          }
          editHistory.discardDraft();
          reportSheet.value?.cancel();
          financialEditor.value?.discard();
        }
        activeDraftContext = null;
        resetMissingFields.value = false;
        // The component survives navigation and same-day workflow updates.
        // Reload its document and revision together, even when props match.
        financialEditorKey.value += 1;
        payload.value = nextPayload;
        shiftRevision.value = Number(nextPayload.shift_revision || 0);
        model.value = nextPayload.payment;
        activeReport.value = todayMode ? (activeReport.value || "sales") : (activeReport.value || "payment");
        const reportSections = (REPORT_SECTIONS[activeReport.value] || [])
          .filter((definition) => Boolean(nextPayload?.[activeReport.value]?.[definition.blockKey]));
        activeSection.value = reportSections.some((definition) => definition.key === activeSection.value)
          ? activeSection.value
          : (reportSections[0]?.key || "summary");
        baselineValues.clear();
        baselinePayload = JSON.parse(JSON.stringify(nextPayload));
        signatureValues.value=readSignatureValues(nextPayload);
        signatureBaseline={...signatureValues.value};
        // Reconnect the customer-facing cells to the same editable descriptors
        // as the detailed split table after JSON transport breaks object sharing.
        if (nextPayload.payment?.customer_block) recomputePaymentModel();
        loadedDate = selectedDate.value;
        loadedStation = currentStationName();
        allBlocks().forEach((block) => [...(block.rows || []), ...(block.total_row ? [block.total_row] : [])].flat().forEach((cell) => {
          if (!cell?.key) return;
          baselineValues.set(cell.key, cell.value);
          baselineValues.set(`${cell.key}:dirty`, Boolean(cell.dirty));
          baselineValues.set(`${cell.key}:pending`, Boolean(cell.pending));
        }));
        stationName.value = nextPayload.station_name || stationName.value;
        missingCount.value = (nextPayload.supplement_requirements || []).filter((item) => item.status === "missing").length;
        notice.value = buildNotice(nextPayload);
        changes.value = [];
        classifiedSelectedRow.value = -1;
        successNotice.value = "";
        cellInputError.value = "";
        tankRows.value = (nextPayload.tank_rows || []).map((row) => ({ ...row }));
        const returnOil = nextPayload.supplements?.return_oil?.data || {};
        shiftCashInput.value = returnOil.cash_actual ?? "";
        handoverPerson.value = returnOil.handover_person || "";
        returnOilRows.value = ["92#", "95#", "0#"].map((oil) => ({ oil, liters: (returnOil.rows || []).find((row) => row.oil === oil)?.liters ?? "" }));
        priceRows.value = (nextPayload.supplements?.price_detail?.data?.rows || []).map((row) => ({ ...row }));
        priceDetailRecordedBy.value = nextPayload.supplements?.price_detail?.recorded_by || "";
        priceDetailReason.value = nextPayload.supplements?.price_detail?.reason || "";
        const classifiedData = nextPayload.supplements?.classified_sales?.data || {};
        classifiedImbalanceNote.value = classifiedData.imbalance_note || "";
        classifiedNote.value = classifiedData.note || "";
        classifiedRevisionReason.value = classifiedData.revision_reason || "";
        nonOilFormOpen.value = false;
        nonOilAmounts.value = {};
        nonOilFormBaseline.value = "";
        baselineForms = formSnapshot();
        // 先结束 loading 再渲染表格：v-if="loading" 为真时表格容器不在 DOM 中，
        // 直接 renderBlocks 会找不到容器静默跳过（经导航两次激活时才"碰巧"渲染成功）
        loading.value = false;
        await nextTick();
        renderBlocks();
        restoreViewport();
        for (const report of Object.keys(REPORT_SECTIONS)) savedReportFrames.set(report, captureUndoFrame(report));
        if (activeReport.value === 'sales' && financialEditor.value?.document.sales_follow_handover && parkedDrafts.value.has('handover')) {
          await restoreUndoFrame(captureUndoFrame());
        }
        editHistory.state.last=financialEditor.value?.baseline?captureUndoFrame():null;
        editHistory.state.loading=false;
      } catch (caught) {
        if (requestId !== previewRequestId) return;
        if (!options.fromSave && !sameDocument) model.value = null;
        errorStage.value = options.fromSave ? "reload" : hasPendingSave.value ? "pending" : "load";
        error.value = caught?.message || "无法读取预览数据。";
        if (options.fromSave) {
          loading.value = false;
          await nextTick();
          renderBlocks();
          throw caught;
        }
      } finally {
        if (requestId === previewRequestId) {editHistory.state.loading=false;loading.value=false;refreshing.value=false;}
      }
    }
    // 站点切换是新的数据作用域：丢弃本页模型、表单和 Tabulator 编辑上下文，
    // 但不从 app.js 接收或写入任何内部 ref。新站点就绪事件再走本组件自身加载入口。
    function resetPreviewForStation() {
      invalidateFactPreview();
      clearReportHistory();
      savedReportFrames.clear();
      parkedDrafts.value.clear();
      activeDraftContext = null;
      resetMissingFields.value = false;
      resetTankNotices();
      pendingViewport=null;refreshing.value=false;
      previewRequestId += 1;
      reportScopeGeneration += 1;
      reportSession.reset();
      stopGrids();
      selectedDate.value = "";
      stationName.value = currentStationName();
      payload.value = null;
      model.value = null;
      loading.value = false;
      error.value = "";
      errorStage.value = null;
      notice.value = "";
      successNotice.value = "";
      generationState.value = "loaded";
      cellInputError.value = "";
      missingCount.value = 0;
      busy.value = false;
      changes.value = [];
      returnOilRows.value = [{ oil: "92#", liters: "" }, { oil: "95#", liters: "" }, { oil: "0#", liters: "" }];
      shiftCashInput.value = "";
      handoverPerson.value = "";
      signatureValues.value = {};
      signatureBaseline = {};
      classifiedImbalanceNote.value = "";
      classifiedNote.value = "";
      classifiedRevisionReason.value = "";
      tankRows.value = [];
      priceRows.value = [];
      priceDetailRecordedBy.value = "";
      priceDetailReason.value = "";
      nonOilFormOpen.value = false;
      nonOilAmounts.value = {};
      nonOilFormBaseline.value = "";
      classifiedSelectedRow.value = -1;
      tankSelectedRow.value = -1;
      shiftRevision.value = 0;
      activeReport.value = todayMode ? "sales" : "payment";
      activeSection.value = todayMode ? "comparison" : "customer";
      baselineValues.clear();
      baselinePayload = null;
      baselineForms = "";
      loadedDate = "";
      loadedStation = "";
    }
    const mountId = todayMode ? "today-handover-app" : "report-preview-app";
    function visibleEditor() { return isEditorMountActive(mountId); }
    async function activate(event) {
      ensureDraftGuardRegistered();
      const requestedSection = event?.detail?.section;
      if (todayMode && requestedSection) {
        const tab = requestedSection === "report" ? {report:"sales",section:"comparison"} : TODAY_WORK_TABS.find((item) => item.key === requestedSection);
        if (tab) {
          if(payload.value && loadedDate===currentBusinessDate() && loadedStation===currentStationName()){
            if(!(await switchTodayWorkTab(tab)))return;
          } else {
            activeReport.value = tab.report;
            activeSection.value = tab.section;
          }
        }
      }
      if (loadedDate === currentBusinessDate() && loadedStation === currentStationName() && hasUnsaved.value) return;
      await loadPreview();
    }
    if (todayMode) {
      listen("petrol:today-handover-activate", activate);
    } else {
      listen("petrol:report-preview-activate", activate);
    }
    listen("petrol:business-day-changed", event => {
      const date = event.detail?.businessDate;
      if (visibleEditor()) return loadPreview(date);
      // A hidden editor can outlive several day changes, including A → B → A.
      if (selectedDate.value && date !== selectedDate.value) resetPreviewForStation();
    });
    listen("petrol:station-changed", resetPreviewForStation);
    listen("petrol:station-context-ready", event => {
      if (visibleEditor()) return activate(event);
    });
    let permissionRequest = null;
    async function refreshMutationPermissions() {
      if (document.hidden || !visibleEditor() || !payload.value || !selectedDate.value || loadedDate !== selectedDate.value || loadedStation !== currentStationName()) return;
      const context = captureSaveContext();
      const { date, station } = context;
      if (permissionRequest && isCurrentSaveContext(permissionRequest)) return;
      permissionRequest = context;
      try {
        const info = await PetrolStationAPI.request(`/api/business-days/${encodeURIComponent(date)}/mutation-permissions`, { stationName: station });
        if (isCurrentSaveContext(context) && payload.value) payload.value.mutation_permissions = info;
      } catch { /* The server still rechecks every write when refresh is unavailable. */ }
      finally { if (permissionRequest === context) permissionRequest = null; }
    }
    watch(readOnly, () => {
      if (readOnly.value) groupedEditor?.cancel();
      gridInstances.forEach(table => table.getRows().forEach(row => row.reformat()));
    });
    const permissionTimer = window.setInterval(refreshMutationPermissions, 30000);
    onBeforeUnmount(() => window.clearInterval(permissionTimer));
    listen("focus", refreshMutationPermissions);
    document.addEventListener("visibilitychange", refreshMutationPermissions);
    onBeforeUnmount(() => document.removeEventListener("visibilitychange", refreshMutationPermissions));
    listen("resize", resizeGridInstances);
        listen("keydown", (event) => {
          if (event.key !== "Escape") return;
          groupedEditor?.cancel();
          cellInputError.value = "";
        });
    // 离开页面前有未保存草稿时提醒，避免误以为已生效
        listen("beforeunload", (event) => {
          const editing = Boolean(groupedEditor) || [...gridInstances.values()].some((table) => Boolean(table.modules.edit?.currentCell));
      if (!hasUnsaved.value && !parkedDrafts.value.size && !editing) return;
      event.preventDefault();
      event.returnValue = "";
    });
    return {
      mergeToolbarHost, reviewWorkspace, printPreview, setPrintPreview, reviewLocked, reviewPending, reviewConfirmed, canConfirmReview, reviewActionLabel, paymentConfirmationLabel, generationState,
      exportSaveDiagnostics: PetrolStationAPI.exportDiagnostics, tankReadNotice, tankConfirmNotice, tankConfirmProblem, tankValidationShown, tankClosingMissing, locateTankClosing, hasPendingSave, recoverPendingSave, jumpToTankActions, confirmTankClosing, readPreviousTankClosing, canUndo, canUndoAll, canRedo, redoLastChange, historyKeydown,
      errorStage, retrySavedRefresh, locateSheetInput, reportSheet, changeSheetTankRow, sheetLegacyKey, applySheetLegacy, revealFactGroup, factPreviewBusy, factPreviewStructurePending, factPreviewError, refreshSheetStructure, scheduleFactPreview, settleFactPreview, locateMissing, confirmReportReview, financialEditor, financialEditorKey, undoLastChange, financialFactsSaved, financialFactsLoaded, readOnly, reportStateLabel, reportWarnings, reportNotes, classifiedImbalanceNote, classifiedNote, classifiedRevisionReason, saveClassifiedDraft, cancelNonOilEditor, confirmNoNonOil, hasNonOilDraft, hasUnsaved, canSaveChanges, todayMode, activeBlock, activeReport, activeReportModel, activeSection, addClassifiedRow, addPriceDetailRow, adoptPriceReference, blocks, busy, formalActionPending, canGenerateFormal, cellInputError, changes,
      classifiedCaliber, classifiedSelectedRow, clearClassifiedCaliber, confirmPaymentReview, display, downloadPreview, error, formalBlockedText, generateFormal, goTo, handoverPerson, jumpToClassified, jumpToSplit, loadPreview, loading, refreshing, missingCount, payload,
      missingRequirements, inlineRequirements, model, nonOilAmounts, nonOilChannels, nonOilFormOpen, nonOilRequirement, nonOilTotal, notice, openNonOilEditor, openTodayPriceDetail, orderTrafficForOil, priceDetailChecks, priceDetailRecordedBy, priceDetailReason, priceDetailRequirement, priceRowTons, priceRows, removePriceDetailRow, returnOilRows, saveChanges, saveNonOilFromSummary, saveTodayPriceDetail, saveHandoverRequirement, savePriceDetail,
      removeClassifiedRow, requirementImpact, requirementLabel, saveClassifiedCaliber, saveTankReadings, sectionChangeCount, sections, selectedDate, setActiveGridContainer, shiftCashInput, shiftRevision, showTodayPriceDetailEditor, stationName, successNotice,
      reportTabs, parkedDrafts, dirtyReports, dirtyReportNames, showNonOilSummaryEditor, switchReport, switchSection, switchTodayWorkTab, tankRows, tankSelectedRow, todayWorkflowTabs, undoAll, undoChange, volumeCaliber, jumpToNonOilSummary, selectHandoverSection,
    };
  },
};
