import { computed, createApp, nextTick, ref, watch } from "vue";

const reportMount = document.getElementById("report-preview-app");
const todayMount = document.getElementById("today-handover-app");

function currentBusinessDate() {
  return window.PetrolAppBridge?.getBusinessDate?.() || document.getElementById("business-day-select")?.value || "";
}

function currentStationName() {
  return window.PetrolAppBridge?.getStationName?.() || document.getElementById("station-select")?.value || "";
}

function formatValue(value, format) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value !== "number") return String(value);
  if (format === "count") return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 }).format(value);
  return new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value);
}

const PreviewWorkbench = {
  props: { todayMode: { type: Boolean, default: false } },
  template: `
    <div class="preview-shell" :class="{ 'actions-open': actionsOpen, 'today-handover-shell': todayMode }">
      <template v-if="todayMode">
        <header class="today-handover-heading"><span class="analytics-eyebrow">今日工作 · 第 3 步</span><h2>油交接班表预览与修订</h2><p>客户手工油交接班表由油枪走字、分类收款明细、现存实体油罐库存三部分组成。油枪数据已由综合班报带入，先核对，必要时再编辑。</p></header>
      </template>
      <header v-if="!todayMode" class="preview-topbar">
        <button class="preview-menu-button" type="button" aria-label="打开主导航" @click="openGlobalNav">☰</button>
        <h1>报表预览</h1>
        <label>业务日
          <select v-model="selectedDate" @change="changeBusinessDate">
            <option v-if="!businessDays.length" value="">暂无业务日</option>
            <option v-for="day in businessDays" :key="day.business_date" :value="day.business_date">{{ day.business_date }}</option>
          </select>
        </label>
        <span class="preview-station">站点 <strong>{{ stationName || '—' }}</strong></span>
        <span class="preview-data-status" :class="{ warning: error }">● {{ error ? '数据读取失败' : loading ? '正在读取' : '数据已是最新' }}</span>
      </header>

      <div class="preview-body" @click.self="actionsOpen = false">
        <main class="preview-workspace" @click="actionsOpen = false">
          <nav v-if="!todayMode" class="preview-tabs" role="tablist" aria-label="报表类型">
            <button v-for="report in reportTabs" :key="report.key" type="button" role="tab"
              :class="{ active: activeReport === report.key }" :aria-selected="activeReport === report.key"
              @click="switchReport(report.key)">{{ report.title }}</button>
          </nav>

          <nav v-if="activeReportModel" class="preview-section-tabs" role="tablist" aria-label="当前报表区块">
            <button v-for="section in sections" :key="section.key" type="button" role="tab"
              :class="{ active: activeSection === section.key }" :aria-selected="activeSection === section.key"
              @click="switchSection(section.key)">
              {{ section.title }}<span v-if="sectionChangeCount(section.key)" class="preview-section-badge">{{ sectionChangeCount(section.key) }}</span>
            </button>
          </nav>

          <div v-if="notice && !todayMode" class="preview-notice" role="status">⚠ {{ notice }}</div>
          <div v-if="error && activeReportModel" class="preview-notice" role="alert">⚠ {{ error }}</div>
          <div v-if="loading" class="report-preview-loading"><strong>正在生成所见即所得预览…</strong><span>数据不会离开本机</span></div>
          <div v-else-if="error && !activeReportModel" class="preview-error"><strong>暂时无法显示预览</strong><span>{{ error }}</span><button type="button" @click="loadPreview">重新读取</button></div>
          <div v-else-if="!activeReportModel" class="preview-error"><strong>请选择已有订单的业务日</strong><span>导入订单后即可预览。</span></div>
          <template v-else>
            <section v-if="activeSection === 'summary'" class="preview-summary-cards" aria-label="报表摘要">
              <article v-for="card in activeReportModel.summary_cards" :key="card.label"><span>{{ card.label }}</span><strong>{{ display(card.value, card.format) }}</strong></article>
            </section>
            <section v-if="activeReport === 'sales' && activeSection === 'summary' && volumeCaliber" class="preview-volume-caliber" aria-label="销售销量口径说明">
              <div class="preview-caliber-intro">
                <strong>销售日报主表固定使用订单销量</strong>
                <span>销售额、单价档、前日对比和历史累计都保持同一订单口径。</span>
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
                <div><span :class="['preview-caliber-status', classifiedCaliber.status]">{{ classifiedCaliber.status === 'confirmed' ? '已确认' : '待确认' }}</span><strong>{{ classifiedCaliber.source }}</strong></div>
                <p>{{ classifiedCaliber.status === 'confirmed' ? '本表为报表最终口径；修改并保存即可更新。' : '价档和渠道升数已按订单推导预填，请对照客户手工交接班表逐行核对、修正后再确认。' }}</p>
              </div>
              <dl class="preview-classified-facts">
                <div><dt>泵码毛走字</dt><dd>{{ display(classifiedCaliber.meter_volume, 'volume') }} L</dd></div>
                <div><dt>客户表走字</dt><dd>{{ display(classifiedCaliber.walk_volume, 'volume') }} L</dd></div>
                <div><dt>回罐</dt><dd>{{ display(classifiedCaliber.returned, 'volume') }} L</dd></div>
                <div><dt>与泵码差异</dt><dd :class="{ warning: Math.abs(classifiedCaliber.meter_delta) > 0.01 }">{{ classifiedCaliber.meter_delta > 0 ? '+' : '' }}{{ display(classifiedCaliber.meter_delta, 'volume') }} L</dd></div>
                <div><dt>与订单净销量差异</dt><dd :class="{ warning: Math.abs(classifiedCaliber.order_delta) > 0.01 }">{{ classifiedCaliber.order_delta > 0 ? '+' : '' }}{{ display(classifiedCaliber.order_delta, 'volume') }} L</dd></div>
              </dl>
              <div class="preview-classified-actions">
                <span>每行左侧的“＋/－”可直接在该行下方插入或删除该行；黄底格可编辑，总走字数由回罐+净销量自动计算。</span>
                <button type="button" @click="addClassifiedRow">在末尾新增价档</button>
                <button type="button" :disabled="classifiedSelectedRow < 0" @click="removeClassifiedRow">删除选中行</button>
                <button type="button" class="primary" :disabled="busy" @click="saveClassifiedCaliber">{{ classifiedCaliber.status === 'confirmed' ? '保存分类明细' : '确认并采用分类明细' }}</button>
                <button v-if="classifiedCaliber.status === 'confirmed'" type="button" :disabled="busy" @click="clearClassifiedCaliber">清除已保存明细，恢复订单推导</button>
              </div>
            </section>
            <section v-if="activeBlock" :key="activeBlock.title" class="preview-sheet-block">
              <header>{{ activeBlock.title }}</header>
              <div v-if="activeSection === 'split'" class="preview-cell-legend"><b>黄底虚线格 = 可直接修改</b>；白底格为系统派生值；修改后合计与差额即时联动。</div>
              <div v-if="activeReport === 'handover' && activeSection === 'guns'" class="preview-cell-legend"><b>综合班报共 {{ activeReportModel.meta?.gun_count || activeBlock.rows.length }} 把枪</b>；数据已自动带入，黄底品种、接班/交班字码可编辑，走字数自动计算；油枪行数不与下方客户分类价档行数相等。</div>
              <div v-if="activeReport === 'handover' && activeSection === 'classified'" class="preview-cell-legend"><b>油品、单价、回罐、净销量与各渠道升数可编辑</b>；总走字数=回罐+净销量，白底只读并自动计算；未确认时为订单推导预填，逐行核对修正即可。</div>
              <div v-if="activeReport === 'handover' && activeSection === 'tanks'" class="preview-classified-actions"><span>罐号、品种和库存读数均可修订；品种从 92#、95#、0# 中选择。</span><button type="button" @click="addTankRow">新增实体罐</button><button type="button" :disabled="tankSelectedRow < 0" @click="removeTankRow">删除选中罐</button></div>
              <div v-if="cellInputError" class="preview-input-error" role="alert">{{ cellInputError }}</div>
              <div class="preview-hot-scroll"><div :data-block-title="activeBlock.title" :ref="setActiveHotContainer" class="preview-hot"></div></div>
              <div v-if="!todayMode && activeReport === 'payment' && activeSection === 'split'" class="preview-inline-savebar" :class="{ 'has-changes': changes.length }">
                <span>{{ changes.length ? '本次有 ' + changes.length + ' 处未保存修改；保存后才会更新对应待补录状态。' : '黄底格修改后，请在这里保存；非油品收款与油品/会员充值对账是两项独立口径。' }}</span>
                <button type="button" class="primary" :disabled="!changes.length || busy" @click="saveChanges">{{ busy ? '正在保存…' : '保存拆分表修改' }}</button>
              </div>
              <div v-if="todayMode && activeSection !== 'classified'" class="today-handover-savebar">
                <span>{{ changes.length ? '本次有 ' + changes.length + ' 处未保存修改' : '系统数据已带入，可直接核对；只有修改后才需要保存。' }}</span>
                <button type="button" class="primary" :disabled="!changes.length || busy" @click="saveChanges">{{ busy ? '正在保存…' : '保存本部分修改' }}</button>
              </div>
            </section>
          </template>
        </main>

        <aside v-if="actionsOpen && !todayMode" class="preview-actions-drawer" @click.stop>
          <header><h2>修改与操作</h2><button type="button" @click="actionsOpen = false" aria-label="收起修改与操作">×</button></header>
          <p class="preview-draft-title">本次修改 {{ changes.length }} 处{{ changes.length ? '（草稿 · 未保存）' : '' }}</p>
          <div v-if="!changes.length && !savedChanges.length" class="preview-actions-empty">点击表格中的黄底格开始修改。与系统初始值不同的修改会记录在这里。</div>
          <div v-for="change in changes" :key="change.key" class="preview-change-card"><small>{{ change.label }}</small><strong>{{ change.before === '待录入' ? change.before : display(change.before, 'money') }} → {{ display(change.after, 'money') }}</strong><button v-if="change.key !== 'shift_cash'" type="button" @click="undoChange(change.key)">恢复系统值</button><small v-else>人工值不可恢复为系统值，可继续修改或保存</small></div>
          <div class="preview-action-buttons"><button type="button" :disabled="!changes.length || busy" @click="undoAll">撤销全部</button><button type="button" class="primary" :disabled="!changes.length || busy" @click="saveChanges">{{ busy ? '处理中…' : '保存修改' }}</button></div>
          <template v-if="savedChanges.length">
            <hr />
            <h3>已保存的修改（{{ savedChanges.length }} 处 · 相对系统初始值）</h3>
            <div v-for="item in savedChanges" :key="'saved-' + item.key" class="preview-change-card preview-change-saved">
              <small>{{ item.label }}</small>
              <strong>{{ typeof item.before === 'number' ? display(item.before, 'money') : item.before }} → {{ typeof item.after === 'number' ? display(item.after, 'money') : item.after }}</strong>
              <small>已保存；改为其他值并保存即可更新，恢复系统值请在历史业务日清除对应补录</small>
            </div>
          </template>
          <template v-if="missingRequirements.length">
            <hr />
            <h3>待补录（{{ missingRequirements.length }} 项，在此直接填写）</h3>
            <div v-for="req in missingRequirements.filter((item) => !['tank_inventory', 'price_detail'].includes(item.key))" :key="req.key" class="preview-req-card">
              <header><strong>{{ requirementLabel(req) }}</strong><small>{{ req.value_summary }}</small></header>
              <p v-if="requirementImpact(req)" class="preview-req-impact">{{ requirementImpact(req) }}</p>
              <template v-if="['payment_review', 'non_oil'].includes(req.key)">
                <button type="button" class="preview-req-jump" @click="jumpToSplit">去拆分表黄底格直接修改</button>
                <button v-if="req.key === 'payment_review'" type="button" class="preview-req-jump" :disabled="busy" @click="confirmPaymentReview">我已核对，系统参考值正确</button>
              </template>
              <template v-else-if="req.key === 'classified_sales'">
                <button type="button" class="preview-req-jump" @click="jumpToClassified">去分类收款明细表核对并确认</button>
              </template>
              <template v-else-if="req.key === 'return_oil' || req.key === 'shift_cash'">
                <div class="preview-req-form">
                  <label v-if="req.key === 'return_oil'" v-for="oil in returnOilRows" :key="oil.oil">{{ oil.oil }} 回罐/L
                    <input type="number" min="0" step="0.01" inputmode="decimal" v-model="oil.liters" placeholder="没有回罐填 0" />
                  </label>
                  <label v-if="req.key === 'shift_cash'">交班表现金/元
                    <input type="number" min="0" step="0.01" inputmode="decimal" v-model="shiftCashInput" placeholder="按交班表实际现金填写" />
                  </label>
                  <label>交班人<input type="text" v-model="handoverPerson" placeholder="选填" /></label>
                  <button type="button" class="primary" :disabled="busy" @click="saveHandoverRequirement(req.key)">保存{{ req.label }}</button>
                </div>
              </template>
              <template v-else-if="req.key === 'tank_inventory'">
                <div class="preview-req-form">
                  <div v-for="tank in tankRows" :key="tank.tank_no + tank.oil" class="preview-tank-row">
                    <strong>{{ tank.tank_no }}号罐·{{ tank.oil }}</strong>
                    <label>接班升数<input type="number" min="0" step="0.01" inputmode="decimal" v-model="tank.opening_liters" /></label>
                    <label>交班升数<input type="number" min="0" step="0.01" inputmode="decimal" v-model="tank.closing_liters" /></label>
                  </div>
                  <button type="button" class="primary" :disabled="busy" @click="saveTankReadings">保存油罐库存</button>
                </div>
              </template>
              <template v-else-if="req.key === 'price_detail'">
                <div class="preview-req-form">
                  <div v-for="(row, i) in priceRows" :key="i" class="preview-price-row">
                    <label>油品<input type="text" v-model="row.oil" /></label>
                    <label>单价<input type="number" min="0" step="0.01" v-model="row.unit_price" /></label>
                    <label>今日销量/L<input type="number" min="0" step="0.01" v-model="row.today_volume" /></label>
                    <label>前日销量/L<input type="number" min="0" step="0.01" v-model="row.previous_volume" /></label>
                    <label>车流量<input type="number" min="0" step="1" v-model="row.traffic_count" /></label>
                    <label>累计吨数<input type="number" min="0" step="0.001" v-model="row.cumulative_tons" /></label>
                    <button type="button" class="preview-req-remove" @click="priceRows.splice(i, 1)">删除</button>
                  </div>
                  <div class="preview-req-actions">
                    <button type="button" @click="priceRows.push({ oil: '92#', unit_price: '', today_volume: '', previous_volume: '', traffic_count: '', cumulative_tons: '' })">新增一行</button>
                    <button type="button" class="primary" :disabled="busy || !priceRows.length" @click="savePriceDetail">保存快报明细</button>
                  </div>
                </div>
              </template>
            </div>
          </template>
          <hr />
          <h3>导出</h3>
          <div class="preview-action-buttons"><button type="button" :disabled="!selectedDate || busy" @click="downloadPreview">下载预览版</button><button type="button" class="primary-dark" :disabled="!canGenerateFormal || busy" @click="generateFormal">生成正式报表</button></div>
          <p v-if="missingCount" class="preview-pending">⚠ {{ formalBlockedText }}</p>
          <p v-if="successNotice" class="preview-success" role="status">✓ {{ successNotice }}</p>
          <p class="preview-hint">保存会写入对应补录；正式报表使用服务端完整口径生成并进入报表历史。生成后如发现错误，可继续修改并再次生成。</p>
        </aside>
        <button v-else-if="!todayMode" class="preview-actions-rail" type="button" @click.stop="actionsOpen = true" aria-label="展开修改与操作">
          <span>{{ changes.length }}</span><b>修改与操作</b><i>◀</i>
        </button>
      </div>
    </div>
  `,
  setup(props) {
    const todayMode = props.todayMode;
    const actionsOpen = ref(false);
    const loading = ref(false);
    const error = ref("");
    const selectedDate = ref("");
    const stationName = ref("");
    const businessDays = ref([]);
    const payload = ref(null);
    const model = ref(null);
    const activeReport = ref(todayMode ? "handover" : "payment");
    const notice = ref("");
    const successNotice = ref("");
    const cellInputError = ref("");
    const missingCount = ref(0);
    const busy = ref(false);
    const changes = ref([]);
    const returnOilRows = ref([{ oil: "92#", liters: "" }, { oil: "95#", liters: "" }, { oil: "0#", liters: "" }]);
    const shiftCashInput = ref("");
    const handoverPerson = ref("");
    const tankRows = ref([]);
    const priceRows = ref([]);
    const classifiedSelectedRow = ref(-1);
    const tankSelectedRow = ref(-1);
    const activeSection = ref(todayMode ? "guns" : "summary");
    const hotContainers = new Map();
    const hotInstances = new Map();
    const baselineValues = new Map();
    let previewRequestId = 0;

    const REPORT_DEFS = [
      { key: "sales", title: "销售日报" },
      { key: "payment", title: "班结收款明细" },
      { key: "handover", title: "油交接班表" },
    ];
    const reportTabs = REPORT_DEFS;
    const reportModel = computed(() => payload.value?.[todayMode ? "handover" : activeReport.value] || null);
    const activeReportModel = computed(() => reportModel.value);
    const volumeCaliber = computed(() => payload.value?.sales?.volume_caliber || null);
    const classifiedCaliber = computed(() => payload.value?.handover?.classified_caliber || null);
    const REPORT_SECTIONS = {
      sales: [{ key: "summary", blockKey: "summary_block" }, { key: "comparison", blockKey: "comparison_block" }, { key: "price", blockKey: "price_block" }],
      payment: [{ key: "summary", blockKey: "summary_block" }, { key: "split", blockKey: "split_block" }, { key: "store", blockKey: "store_block" }, { key: "pending", blockKey: "pending_block" }],
      handover: [{ key: "guns", blockKey: "gun_block" }, { key: "classified", blockKey: "classified_block" }, { key: "tanks", blockKey: "tank_block" }],
    };
    const TODAY_HANDOVER_SECTIONS = [
      { key: "guns", blockKey: "gun_block", title: "油枪走字" },
      { key: "classified", blockKey: "classified_block", title: "分类收款明细" },
      { key: "tanks", blockKey: "tank_block", title: "现存实体油罐库存" },
    ];
    const sections = computed(() => {
      const report = activeReportModel.value;
      if (!report) return [];
      if (todayMode) return TODAY_HANDOVER_SECTIONS.filter((def) => Boolean(report[def.blockKey]));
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
    function sectionChangeCount(sectionKey) {
      return changes.value.filter((change) => {
        if (activeReport.value === "payment" && sectionKey === "summary") return change.key === "shift_cash";
        if (activeReport.value === "payment" && sectionKey === "split") return change.key.startsWith("split.");
        if (activeReport.value === "sales" && sectionKey === "price") return change.key.startsWith("price.");
        if (activeReport.value === "handover" && sectionKey === "classified") return change.key.startsWith("classified.");
        if (activeReport.value === "handover" && sectionKey === "tanks") return change.key.startsWith("tank.");
        return false;
      }).length;
    }
    async function switchSection(sectionKey) {
      cellInputError.value = "";
      activeSection.value = sectionKey;
      await nextTick();
      renderBlocks();
    }

    const blocks = computed(() => activeReportModel.value
      ? sections.value.map((section) => activeReportModel.value[section.blockKey]).filter(Boolean)
      : []);
    async function switchReport(reportKey) {
      cellInputError.value = "";
      activeReport.value = reportKey;
      activeSection.value = (todayMode ? TODAY_HANDOVER_SECTIONS : REPORT_SECTIONS[reportKey])?.[0]?.key || "summary";
      await nextTick();
      renderBlocks();
    }
    const canGenerateFormal = computed(() => Boolean(selectedDate.value));
    const missingRequirements = computed(() =>
      (payload.value?.supplement_requirements || []).filter((item) => item.status === "missing"));
    function requirementLabel(requirement) {
      if (requirement?.key === "payment_review") return "油品销售/会员充值：现金·富友对账";
      if (requirement?.key === "non_oil") return "非油品销售：收款分项";
      return requirement?.label || "待补录项目";
    }
    function requirementImpact(requirement) {
      if (requirement?.key === "payment_review") return "仅核对油品销售与会员充值里的现金、富友金额；与非油品销售的富友收款无关。未核对时仍可生成，报表会使用系统参考值并保留提醒。";
      if (requirement?.key === "non_oil") return "在支付方式拆分的“非油品销售”行填写并保存后，此项待补录会自动完成。";
      return requirement?.impact || "";
    }
    // 已保存的人工修改：基准线是原始订单+班报算出的系统初始值（system_value），
    // 人工值与它不同即视为修改并留痕，不随"保存修改"清空。
    const savedChanges = computed(() => {
      const entries = [];
      const models = [payload.value?.payment, payload.value?.sales, payload.value?.handover];
      models.forEach((m) => {
        if (!m) return;
        Object.keys(m).filter((key) => key.endsWith("_block")).forEach((blockKey) => {
          const block = m[blockKey];
          const rows = [...(block.rows || []), ...(block.total_row ? [block.total_row] : [])];
          rows.forEach((row) => row.forEach((cell, colIndex) => {
            if (!cell?.key || !cell.dirty || cell.key.startsWith("price.") || cell.key.startsWith("classified.")) return;
            const system = cell.system_value;
            const empty = cell.value === null || cell.value === undefined || cell.value === "" || cell.value === "待录入";
            const differs = system === null || system === undefined
              ? !empty
              : Number(cell.value) !== Number(system);
            if (!differs) return;
            entries.push({
              key: cell.key,
              label: `${block.title} · ${row[0]?.value ?? ""} · ${block.headers?.[colIndex] ?? ""}`,
              before: system === null || system === undefined ? "无系统值" : system,
              after: cell.value,
            });
          }));
        });
      });
      const returnRows = payload.value?.supplements?.return_oil?.data?.rows || [];
      const returnedTotal = returnRows.reduce((sum, row) => sum + (Number(row.liters) || 0), 0);
      if (returnedTotal > 0) entries.push({ key: "return_oil", label: "回罐油修订", before: "系统班报口径 0 升", after: `${returnedTotal} 升` });
      if (payload.value?.sales?.meta?.price_detail_manual) {
        entries.push({ key: "price_detail", label: "销售日报 · 快报单价明细", before: "系统按订单单价档生成", after: "人工补录明细" });
      }
      const classifiedRows = payload.value?.supplements?.classified_sales?.data?.rows || [];
      if (classifiedRows.length) {
        entries.push({ key: "classified_sales", label: "油交接班表 · 分类收款明细", before: "订单推导参考", after: `客户已确认 ${classifiedRows.length} 个价档` });
      }
      return entries;
    });
    const formalBlockedText = computed(() => missingCount.value
      ? `还有 ${missingCount.value} 项待补录或待确认；不阻止生成，报表会保留提醒，补齐后可再次生成`
      : "");
    // 待补录卡片在任意报表页签都可见；拆分表只属于班结收款明细，
    // 必须先切到 payment 再定位 split，否则会把工作区清成空白。
    async function jumpToSplit() {
      // 先关闭抽屉，让主工作区恢复完整宽度后再创建 Handsontable；
      // 否则表格会记住抽屉打开时的窄宽度，出现右侧列被裁和大块空白。
      actionsOpen.value = false;
      await nextTick();
      if (activeReport.value !== "payment") activeReport.value = "payment";
      await switchSection("split");
    }
    async function confirmPaymentReview() {
      if (!selectedDate.value) return;
      if (!window.confirm("确认已对照富友对账单核查油品销售/会员充值，且系统参考值正确？")) return;
      busy.value = true;
      try {
        await putJson(`/api/business-days/${encodeURIComponent(selectedDate.value)}/supplements/payment_review`, { confirmed_without_changes: true });
        await loadPreview(selectedDate.value);
        successNotice.value = "已确认现金·富友对账：按系统参考值入账。";
      } catch (caught) {
        error.value = caught?.message || "对账确认失败。";
      } finally {
        busy.value = false;
      }
    }
    async function jumpToClassified() {
      actionsOpen.value = false;
      await nextTick();
      activeReport.value = "handover";
      await switchSection("classified");
    }
    async function saveHandoverRequirement(kind) {
      if (!selectedDate.value) return;
      const date = encodeURIComponent(selectedDate.value);
      const existing = payload.value?.supplements?.return_oil?.data || {};
      const data = { ...existing };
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
      busy.value = true;
      try {
        await putJson(`/api/business-days/${date}/supplements/return_oil`, data);
        await loadPreview(selectedDate.value);
      } catch (caught) {
        error.value = caught?.message || "保存失败。";
      } finally {
        busy.value = false;
      }
    }
    function tankRowDescriptor(index, values = {}) {
      const source = "客户人工录入";
      const editable = (field, value, format = "volume", allowNegative = false) => ({
        key: `tank.${index}.${field}`, value, editable: true, pending: value === "" || value == null,
        source, format, dirty: true, fill: "input", allow_negative: allowNegative, system_value: null,
      });
      const derived = (value, sourceText) => ({ key: null, value, editable: false, pending: true, source: sourceText, format: "volume", dirty: false, fill: null, allow_negative: true, system_value: null });
      return [
        editable("tank_no", values.tank_no ?? "", "count"), editable("oil", values.oil || "92#", "text"),
        editable("opening_total_height", values.opening_total_height ?? ""), editable("opening_water_height", values.opening_water_height ?? ""),
        editable("opening_liters", values.opening_liters ?? ""), editable("incoming_liters", values.incoming_liters ?? ""),
        editable("transfer_liters", values.transfer_liters ?? "", "volume", true), editable("closing_total_height", values.closing_total_height ?? ""),
        editable("closing_liters", values.closing_liters ?? ""), derived("待保存后计算", "接班+进油+调整-销量"), derived("待保存后计算", "预计-实际"),
      ];
    }
    function reindexTankRows() {
      const block = payload.value?.handover?.tank_block;
      if (!block) return;
      const fields = ["tank_no", "oil", "opening_total_height", "opening_water_height", "opening_liters", "incoming_liters", "transfer_liters", "closing_total_height", "closing_liters"];
      block.rows.forEach((row, index) => {
        if (row[0]?.value === "品种合计") return;
        fields.forEach((field, col) => { if (row[col]) row[col].key = `tank.${index}.${field}`; });
      });
    }
    function syncTankRowsFromBlock() {
      const block = payload.value?.handover?.tank_block;
      if (!block) return;
      tankRows.value = block.rows.filter((row) => row[0]?.value !== "品种合计").map((row) => ({
        tank_no: row[0]?.value, oil: row[1]?.value, opening_total_height: row[2]?.value, opening_water_height: row[3]?.value,
        opening_liters: row[4]?.value, incoming_liters: row[5]?.value, transfer_liters: row[6]?.value,
        closing_total_height: row[7]?.value, closing_liters: row[8]?.value,
      }));
    }
    async function addTankRow() {
      const block = payload.value?.handover?.tank_block;
      if (!block) return;
      const aggregateIndex = block.rows.findIndex((row) => row[0]?.value === "品种合计");
      const index = aggregateIndex < 0 ? block.rows.length : aggregateIndex;
      block.rows.splice(index, 0, tankRowDescriptor(index));
      reindexTankRows();
      syncTankRowsFromBlock();
      changes.value.unshift({ key: "tank.structure", label: "实体油罐结构", before: "原结构", after: "已新增实体罐" });
      await nextTick(); renderBlocks();
    }
    async function removeTankRow() {
      const block = payload.value?.handover?.tank_block;
      const editableRows = block?.rows?.filter((row) => row[0]?.value !== "品种合计") || [];
      if (!block || tankSelectedRow.value < 0 || block.rows[tankSelectedRow.value]?.[0]?.value === "品种合计") return;
      if (editableRows.length <= 1) { error.value = "至少需要保留一个实体油罐。"; return; }
      block.rows.splice(tankSelectedRow.value, 1);
      tankSelectedRow.value = -1;
      reindexTankRows(); syncTankRowsFromBlock();
      changes.value.unshift({ key: "tank.structure", label: "实体油罐结构", before: "原结构", after: "已删除实体罐" });
      await nextTick(); renderBlocks();
    }
    async function saveTankReadings() {
      if (!selectedDate.value) return;
      const rows = tankRows.value;
      const invalid = rows.some((row) => {
        const fields = [row.opening_liters, row.closing_liters];
        return fields.some((value) => value !== "" && value != null && !Number.isFinite(Number(value)));
      });
      if (invalid) { error.value = "油罐读数存在非法数值。"; return; }
      busy.value = true;
      try {
        const response = await fetch(`/api/shifts/${encodeURIComponent(selectedDate.value)}/draft`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ payload: { tank_rows: rows } }),
        });
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw new Error(body.detail || "油罐库存保存失败。");
        }
        await loadPreview(selectedDate.value);
      } catch (caught) {
        error.value = caught?.message || "油罐库存保存失败。";
      } finally {
        busy.value = false;
      }
    }
    async function savePriceDetail() {
      if (!selectedDate.value || !priceRows.value.length) return;
      const required = ["unit_price", "today_volume", "previous_volume", "traffic_count", "cumulative_tons"];
      const incomplete = priceRows.value.find((row) => required.some((field) => row[field] === "" || row[field] == null));
      if (incomplete) { error.value = "请完整填写每条快报明细。"; return; }
      busy.value = true;
      try {
        const rows = priceRows.value.map((row) => ({
          oil: row.oil,
          unit_price: Number(row.unit_price),
          today_volume: Number(row.today_volume),
          previous_volume: Number(row.previous_volume),
          traffic_count: Number(row.traffic_count),
          cumulative_tons: Number(row.cumulative_tons),
        }));
        await putJson(`/api/business-days/${encodeURIComponent(selectedDate.value)}/supplements/price_detail`, { rows });
        await loadPreview(selectedDate.value);
      } catch (caught) {
        error.value = caught?.message || "快报明细保存失败。";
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
        derived(0, "volume", "回罐+净销量"), editable("returned", values.returned ?? 0), editable("net_volume", values.net_volume ?? 0),
        editable("cash", values.cash ?? 0), editable("ic_card", values.ic_card ?? 0),
        editable("bank_card", values.bank_card ?? 0), editable("third_party", values.third_party ?? 0),
        editable("other", values.other ?? 0),
        derived(0, "money", "渠道升数×单价"), derived(0, "money", "渠道升数×单价"),
        derived(0, "money", "渠道升数×单价"), derived(0, "money", "渠道升数×单价"),
        derived(0, "money", "渠道升数×单价"),
      ];
    }
    function reindexClassifiedRows() {
      const rows = payload.value?.handover?.classified_block?.rows || [];
      const fields = ["oil", "unit_price", null, "returned", "net_volume", "cash", "ic_card", "bank_card", "third_party", "other"];
      rows.forEach((row, index) => fields.forEach((field, col) => {
        if (field && row[col]) row[col].key = `classified.${index}.${field}`;
      }));
    }
    function markClassifiedStructureChange(label) {
      const key = "classified.structure";
      const entry = { key, label: "分类收款明细 · 价档行", before: "原表结构", after: label };
      const index = changes.value.findIndex((item) => item.key === key);
      if (index >= 0) changes.value.splice(index, 1, entry);
      else changes.value.unshift(entry);
    }
    async function insertClassifiedRowAfter(rowIndex) {
      const block = payload.value?.handover?.classified_block;
      if (!block) return;
      const afterRow = Number.isInteger(rowIndex) && rowIndex >= 0 && rowIndex < block.rows.length
        ? rowIndex
        : block.rows.length - 1;
      const insertIndex = afterRow + 1;
      block.rows.splice(insertIndex, 0, classifiedRowDescriptor(insertIndex));
      reindexClassifiedRows();
      markClassifiedStructureChange(insertIndex < block.rows.length - 1 ? `已在第 ${afterRow + 1} 行下方插入价档` : "已在末尾新增价档");
      recomputeClassifiedModel();
      await nextTick();
      renderBlocks();
      classifiedSelectedRow.value = insertIndex;
      requestAnimationFrame(() => hotInstances.get(block.title)?.selectCell(insertIndex, 0));
    }
    function addClassifiedRow() {
      const rows = payload.value?.handover?.classified_block?.rows || [];
      return insertClassifiedRowAfter(rows.length - 1);
    }
    async function removeClassifiedRowAt(row) {
      const block = payload.value?.handover?.classified_block;
      if (!block || row < 0 || row >= block.rows.length) return;
      if (block.rows.length <= 1) { error.value = "分类收款明细至少需要保留一行。"; return; }
      block.rows.splice(row, 1);
      const nextSelected = Math.min(row, block.rows.length - 1);
      classifiedSelectedRow.value = nextSelected;
      reindexClassifiedRows();
      markClassifiedStructureChange(`已删除第 ${row + 1} 行价档`);
      recomputeClassifiedModel();
      await nextTick();
      renderBlocks();
      requestAnimationFrame(() => hotInstances.get(block.title)?.selectCell(nextSelected, 0));
    }
    function removeClassifiedRow() {
      return removeClassifiedRowAt(classifiedSelectedRow.value);
    }
    function classifiedRowsPayload() {
      const rows = payload.value?.handover?.classified_block?.rows || [];
      return rows.map((row, index) => {
        const oil = String(row[0]?.value || "").trim();
        const unitPrice = parseAmount(row[1]?.value);
        const returned = parseAmount(row[3]?.value);
        const netVolume = parseAmount(row[4]?.value);
        const channelValues = row.slice(5, 10).map((cell) => parseAmount(cell?.value));
        if (!oil) throw new Error(`分类收款明细第 ${index + 1} 行缺少油品。`);
        if (unitPrice === null || unitPrice <= 0) throw new Error(`分类收款明细第 ${index + 1} 行单价需为正数。`);
        if (!["92#", "95#", "0#"].includes(oil)) throw new Error(`分类收款明细第 ${index + 1} 行请选择 92#、95# 或 0#。`);
        if (returned === null || netVolume === null || channelValues.some((value) => value === null)) throw new Error(`分类收款明细第 ${index + 1} 行存在无效升数。`);
        return {
          oil, unit_price: unitPrice, returned, net_volume: netVolume, cash: channelValues[0], ic_card: channelValues[1],
          bank_card: channelValues[2], third_party: channelValues[3], other: channelValues[4],
        };
      });
    }
    async function saveClassifiedCaliber() {
      if (!selectedDate.value) return;
      busy.value = true;
      error.value = "";
      try {
        const rows = classifiedRowsPayload();
        await putJson(`/api/business-days/${encodeURIComponent(selectedDate.value)}/supplements/classified_sales`, { rows });
        await loadPreview(selectedDate.value);
        successNotice.value = "分类收款明细已保存；预览和 Excel 将优先采用该明细。";
      } catch (caught) {
        error.value = caught?.message || "分类收款明细保存失败。";
      } finally {
        busy.value = false;
      }
    }
    async function clearClassifiedCaliber() {
      if (!selectedDate.value) return;
      if (!window.confirm("确定清除已保存的分类收款明细吗？清除后本表恢复为订单推导预填，需要重新逐行核对并确认。")) return;
      busy.value = true;
      error.value = "";
      try {
        const response = await fetch(`/api/business-days/${encodeURIComponent(selectedDate.value)}/supplements/classified_sales`, { method: "DELETE" });
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw new Error(body.detail || "清除分类收款明细失败。");
        }
        await loadPreview(selectedDate.value);
        successNotice.value = "已清除保存的分类收款明细，本表已恢复为订单推导预填。";
      } catch (caught) {
        error.value = caught?.message || "清除分类收款明细失败。";
      } finally {
        busy.value = false;
      }
    }
    function display(value, format) { return formatValue(value, format); }
    function setHotContainer(title, node) {
      if (node) hotContainers.set(title, node);
      else hotContainers.delete(title);
    }
    function setActiveHotContainer(node) {
      // Vue 在 v-if 切换/重新加载时会以 null 再次调用旧 ref。此时
      // activeBlock 可能已不存在，不能从响应式状态读取 activeBlock.title。
      if (!node) {
        hotContainers.clear();
        return;
      }
      setHotContainer(node.dataset.blockTitle, node);
    }
    function goTo(view) {
      window.PetrolAppBridge?.showView?.(view);
    }
    function openGlobalNav() {
      window.PetrolAppBridge?.openNav?.();
    }
    async function changeBusinessDate() {
      window.PetrolAppBridge?.selectBusinessDate?.(selectedDate.value);
      await loadPreview(selectedDate.value);
    }
    function cellClass(cell, rowIndex) {
      const classes = [];
      if (cell?.format !== "text") classes.push("htRight", "preview-number-cell");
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
      for (const block of blocks.value) {
        const cells = [...(block.rows || []), ...(block.total_row ? [block.total_row] : [])];
        for (let row = 0; row < cells.length; row += 1) {
          for (let col = 0; col < cells[row].length; col += 1) {
            if (cells[row][col]?.key === key) return { block, row, col, cell: cells[row][col] };
          }
        }
      }
      return null;
    }
    function restoreChange(key) {
      if (["classified.structure", "tank.structure"].includes(key)) { loadPreview(selectedDate.value); return; }
      const found = findCell(key);
      if (!found || found.cell.key === "shift_cash") return;
      const baseline = baselineValues.get(key);
      found.cell.value = baseline;
      found.cell.dirty = baselineValues.get(`${key}:dirty`) === true;
      const index = changes.value.findIndex((item) => item.key === key);
      if (index >= 0) changes.value.splice(index, 1);
      hotInstances.get(found.block.title)?.setDataAtCell(found.row, found.col, baseline, "recompute");
      recomputePaymentModel();
    }
    function undoChange(key) { restoreChange(key); }
    function undoAll() {
      if (changes.value.length && !window.confirm(`将丢弃 ${changes.value.length} 处未保存修改。`)) return;
      if (changes.value.some((change) => ["classified.structure", "tank.structure"].includes(change.key))) { loadPreview(selectedDate.value); return; }
      [...changes.value].reverse().forEach((change) => restoreChange(change.key));
    }
    function editableValues(prefixes) {
      const values = {};
      blocks.value.forEach((block) => {
        [...(block.rows || []), ...(block.total_row ? [block.total_row] : [])].flat().forEach((cell) => {
          if (cell?.key && prefixes.some((prefix) => cell.key === prefix || cell.key.startsWith(prefix))) {
            const parsed = parseAmount(cell.value);
            if (parsed !== null) values[cell.key] = parsed;
          }
        });
      });
      return values;
    }
    async function putJson(url, data) {
      const response = await fetch(url, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ data, recorded_by: "报表预览", reason: "报表预览工作台" }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || "保存补录失败。");
      }
    }
    async function persistChanges() {
      if (!selectedDate.value || !changes.value.length) return;
      busy.value = true;
      try {
        const date = encodeURIComponent(selectedDate.value);
        const changedKeys = new Set(changes.value.map((item) => item.key));
        const reviewChanged = ["split.油品销售.现金", "split.油品销售.富友收款", "split.会员充值.现金", "split.会员充值.富友收款", "split.会员充值.充值退款"].some((key) => changedKeys.has(key));
        const nonOilChanged = [...changedKeys].some((key) => key.startsWith("split.非油品销售."));
        if (reviewChanged) {
          const split = editableValues(["split."]);
          await putJson(`/api/business-days/${date}/supplements/payment_review`, {
            fuel_cash: split["split.油品销售.现金"],
            fuel_fuyou: split["split.油品销售.富友收款"],
            recharge_cash: split["split.会员充值.现金"],
            recharge_fuyou: split["split.会员充值.富友收款"],
            recharge_refund: split["split.会员充值.充值退款"],
            confirmed_without_changes: false,
          });
        }
        if (nonOilChanged) {
          const split = editableValues(["split."]);
          const amounts = {};
          [["现金", "split.非油品销售.现金"], ["富友", "split.非油品销售.富友收款"], ["易宝", "split.非油品销售.易宝收款"], ["会员卡", "split.非油品销售.本站会员卡消费"], ["电汇", "split.非油品销售.电汇"]].forEach(([name, key]) => {
            if (split[key] !== undefined && split[key] !== "" && Number.isFinite(Number(split[key]))) amounts[name] = Number(split[key]);
          });
          await putJson(`/api/business-days/${date}/supplements/non_oil`, { amounts, cash_amount: Object.values(amounts).reduce((sum, value) => sum + value, 0), payment_method: "分项" });
        }
        if (changes.value.some((item) => item.key === "shift_cash")) {
          const cash = editableValues(["shift_cash"]).shift_cash;
          if (cash === undefined) throw new Error("交班表现金金额无效，请重新输入。");
          const existing = payload.value?.supplements?.return_oil?.data || {};
          await putJson(`/api/business-days/${date}/supplements/return_oil`, { ...existing, cash_actual: cash });
        }
        if (changes.value.some((item) => item.key.startsWith("tank.") || item.key.startsWith("gun."))) {
          syncTankRowsFromBlock();
          const gunBlock = payload.value?.handover?.gun_block;
          const gunRows = (gunBlock?.rows || []).map((row) => ({
            gun_no: row[1]?.value,
            oil: row[0]?.value,
            start_meter: Number(row[3]?.value),
            end_meter: Number(row[4]?.value),
          })).filter((row) => row.gun_no != null && Number.isFinite(row.start_meter) && Number.isFinite(row.end_meter));
          const response = await fetch(`/api/shifts/${date}/draft`, {
            method: "PUT", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ payload: { gun_rows: gunRows, tank_rows: tankRows.value } }),
          });
          if (!response.ok) throw new Error("油交接班表保存失败。");
        }
        if (changes.value.some((item) => item.key.startsWith("price."))) {
          const rows = (payload.value?.sales?.price_block?.rows || []).map((row) => ({
            oil: row[0]?.value, unit_price: Number(row[1]?.value), today_volume: Number(row[2]?.value),
            previous_volume: Number(row[4]?.value), traffic_count: Number(row[6]?.value), cumulative_tons: Number(row[7]?.value),
          }));
          if (rows.some((row) => !row.oil || Object.values(row).slice(1).some((value) => !Number.isFinite(value)))) throw new Error("快报明细存在未完成的字段。");
          await putJson(`/api/business-days/${date}/supplements/price_detail`, { rows });
        }
        if (changes.value.some((item) => item.key.startsWith("classified."))) {
          await putJson(`/api/business-days/${date}/supplements/classified_sales`, { rows: classifiedRowsPayload() });
        }
        await loadPreview(selectedDate.value);
        if (nonOilChanged) {
          const reviewStillMissing = (payload.value?.supplement_requirements || [])
            .some((item) => item.key === "payment_review" && item.status === "missing");
          successNotice.value = reviewStillMissing
            ? "非油品销售收款已保存；仍待处理的是油品销售/会员充值的现金·富友对账。"
            : "非油品销售收款已保存，待补录状态已更新。";
        } else if (reviewChanged) {
          successNotice.value = "油品销售/会员充值的现金·富友及充值退款已保存，待补录状态已更新。";
        } else {
          successNotice.value = "修改已保存。";
        }
      } catch (caught) {
        error.value = caught?.message || "保存修改失败。";
        throw caught;
      } finally {
        busy.value = false;
      }
    }
    async function saveChanges() {
      if (!selectedDate.value || !changes.value.length) return;
      if (!todayMode && !window.confirm(`将保存 ${changes.value.length} 处修改，并写入对应补录记录。`)) return;
      try {
        await persistChanges();
      } catch {
        // persistChanges 已把错误写入 error 提示区
      }
    }
    function triggerDownload(href, filename) {
      const link = document.createElement("a");
      link.href = href;
      link.download = filename || "";
      document.body.appendChild(link);
      link.click();
      link.remove();
    }
    async function postReport(mode) {
      const response = await fetch("/api/reports/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ business_date: selectedDate.value, mode }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || (mode === "formal" ? "正式报表生成失败。" : "预览报表生成失败。"));
      }
      return response.json();
    }
    async function downloadPreview() {
      if (!selectedDate.value) return;
      busy.value = true;
      try {
        const body = await postReport("preview");
        const paymentFile = (body.files || []).find((item) => item.type === "payment_detail") || (body.files || [])[0];
        if (!paymentFile?.download_url) throw new Error("预览报表没有可下载文件。");
        triggerDownload(paymentFile.download_url, paymentFile.filename);
      } catch (caught) {
        error.value = caught?.message || "下载预览版失败。";
      } finally {
        busy.value = false;
      }
    }
    async function generateFormal() {
      if (!selectedDate.value || !canGenerateFormal.value) return;
      const unsaved = changes.value.length;
      const reviewMissing = missingRequirements.value.some((item) => item.key === "payment_review");
      const otherMissing = missingRequirements.value.filter((item) => item.key !== "payment_review").length;
      const lines = ["请确认所有修改已核对完毕，即将生成正式报表。"];
      if (unsaved) lines.push(`有 ${unsaved} 处修改尚未保存，将先自动保存再生成。`);
      if (reviewMissing) {
        lines.push("油品销售/会员充值的现金·富友尚未对账：本次将按系统参考值生成，并在报表中保留提醒。");
        lines.push("已保存的非油品销售收款会正常写入，不会被系统参考值覆盖。");
      }
      if (otherMissing) lines.push(`另有 ${otherMissing} 项待补录未完成，报表对应位置会标注“待录入”。`);
      lines.push("生成后如发现错误，可继续修改并再次生成。");
      if (!window.confirm(lines.join("\n"))) return;
      busy.value = true;
      try {
        // 先落库未保存草稿，保证生成的报表与当前预览一致（WYSIWYG）
        if (unsaved) await persistChanges();
        const body = await postReport("formal");
        (body.files || []).forEach((file, index) => {
          window.setTimeout(() => triggerDownload(file.download_url, file.filename), index * 400);
        });
        await loadPreview(selectedDate.value);
        successNotice.value = (body.warnings || []).length
          ? `正式报表已生成并开始下载（${(body.files || []).length} 个文件）；油品/充值现金·富友暂按系统参考值，报表已保留未对账提醒。`
          : `正式报表已生成并开始下载（${(body.files || []).length} 个文件）；如需调整，修改保存后可再次生成。`;
      } catch (caught) {
        error.value = caught?.message || "正式报表生成失败。";
      } finally {
        busy.value = false;
      }
    }
    function parseAmount(value, allowNegative = false) {
      // HOT numericFormat 回传的可能是千分位字符串（"1,090.87"）；统一剥逗号再解析
      if (value === null || value === undefined || value === "") return null;
      const parsed = Number(String(value).replace(/,/g, ""));
      return Number.isFinite(parsed) && (allowNegative || parsed >= 0) ? parsed : null;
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
    function recomputeClassifiedModel() {
      const handover = payload.value?.handover;
      const block = handover?.classified_block;
      if (!block) return;
      const numeric = (cell) => parseAmount(cell?.value) ?? 0;
      block.rows.forEach((row) => {
        const price = numeric(row[1]);
        const returned = numeric(row[3]);
        const net = numeric(row[4]);
        const volumes = row.slice(5, 10).map(numeric);
        row[2].value = Math.round((returned + net) * 100) / 100;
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
        caliber.walk_volume = block.total_row?.[2]?.value || 0;
        caliber.returned = block.total_row?.[3]?.value || 0;
        caliber.net_volume = block.total_row?.[4]?.value || 0;
        caliber.meter_delta = Math.round(((Number(caliber.meter_volume) || 0) - caliber.walk_volume) * 100) / 100;
        caliber.order_delta = Math.round((caliber.net_volume - (Number(caliber.order_net_volume) || 0)) * 100) / 100;
      }
      const hot = hotInstances.get(block.title);
      if (hot) {
        const updates = [];
        block.rows.forEach((row, rowIndex) => {
          [2, 10, 11, 12, 13, 14].forEach((colIndex) => updates.push([rowIndex, colIndex, row[colIndex].value]));
        });
        if (block.total_row) {
          block.total_row.forEach((cell, colIndex) => updates.push([block.rows.length, colIndex, cell.value]));
        }
        if (updates.length) hot.setDataAtCell(updates, "recompute");
      }
    }
    function recomputePaymentModel() {
      const payment = payload.value?.payment;
      if (!payment || activeReport.value !== "payment") return;
      const splitRows = payment.split_block.rows || [];
      const summaryRows = payment.summary_block.rows || [];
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
      const summaryHot = hotInstances.get(payment.summary_block.title);
      if (summaryHot) {
        const updates = [];
        [...summaryRows, totalRow].forEach((row, rowIndex) => row.forEach((cell, colIndex) => updates.push([rowIndex, colIndex, cell.value])));
        if (updates.length) summaryHot.setDataAtCell(updates, "recompute");
      }
      const splitHot = hotInstances.get(payment.split_block.title);
      if (splitHot && splitTotal) {
        splitHot.setDataAtCell(splitTotal.map((cell, colIndex) => [splitRows.length, colIndex, cell.value]), "recompute");
      }
    }
    function trafficMergeRanges(blockCells, headers = []) {
      if (!blockCells?.length || !blockCells[0]?.length) return [];
      const mergeColumns = ["车流量", "累计吨数/T"]
        .map((header) => headers.indexOf(header))
        .filter((col) => col >= 0);
      if (!mergeColumns.length) return [];
      const ranges = [];
      let start = 0;
      for (let row = 1; row <= blockCells.length; row += 1) {
        const sameOil = row < blockCells.length && blockCells[row]?.[0]?.value === blockCells[start]?.[0]?.value;
        if (!sameOil) {
          if (row - start > 1) {
            mergeColumns.forEach((col) => ranges.push({ row: start, col, rowspan: row - start, colspan: 1 }));
          }
          start = row;
        }
      }
      return ranges;
    }
    function resizeHotInstances() {
      hotInstances.forEach((instance, title) => {
        const container = hotContainers.get(title);
        if (!container?.clientWidth) return;
        try {
          instance.updateSettings({ width: container.clientWidth });
          instance.refreshDimensions();
        } catch { /* 已销毁则忽略 */ }
      });
    }
    function renderBlocks() {
      // 先确认当前区块存在再销毁旧表格：跳转目标页签在当前报表下不存在时
      // （例如从销售日报点“去拆分表”），不能把工作区清成空白。
      const block = activeBlock.value;
      if (!activeReportModel.value || !window.Handsontable || !block) return;
      hotInstances.forEach((instance) => instance.destroy());
      hotInstances.clear();
      // 一次只渲染当前区块：一屏一张关键表，避免信息过载
      [block].forEach((block) => {
        const container = hotContainers.get(block.title);
        if (!container) return;
        const isClassifiedBlock = activeReport.value === "handover"
          && activeSection.value === "classified"
          && block === activeReportModel.value?.classified_block;
        const cells = [...(block.rows || []), ...(block.total_row ? [block.total_row] : [])];
        cells.flat().forEach((cell) => {
          if (!cell?.key || baselineValues.has(cell.key)) return;
          baselineValues.set(cell.key, cell.value);
          baselineValues.set(`${cell.key}:dirty`, Boolean(cell.dirty));
        });
        const data = cells.map((row) => row.map((cell) => cell.value));
        const totalIndex = block.total_row ? data.length - 1 : -1;
        // 宽表（支付方式拆分 13 列等）用紧凑字号，尽量整表放下、减少横向滚动
        const isWideBlock = (block.headers?.length || 0) > 8;
        const tableRowHeight = isWideBlock ? 54 : 64;
        container.classList.toggle("preview-hot-wide", isWideBlock);
        const hot = new window.Handsontable(container, {
          data,
          dataSchema: cells[0]?.map((cell) => cell.value ?? null),
          colHeaders: block.headers,
          rowHeaders: isClassifiedBlock,
          rowHeaderWidth: isClassifiedBlock ? 104 : 50,
          // 分类明细左侧“＋/－/序号”由 Handsontable 的固定行头叠层渲染。
          // 显式给数据区和行头共用同一行高，避免叠层按内容算成 52px、
          // 数据区按 CSS 算成 54px 后横线逐行错开。
          rowHeights: isClassifiedBlock ? tableRowHeight : undefined,
          width: "100%",
          // 行高 64px + 表头约 65px + 横向滚动条余量（否则出现横向条时会多出一条多余的纵向滚动条）；
          // 超出 720px 由表格自身滚动
          height: Math.min(720, 66 + data.length * 65 + 18),
          stretchH: "all",
          manualColumnResize: true,
          copyPaste: true,
          pasteMode: "overwrite",
          licenseKey: "non-commercial-and-evaluation",
          mergeCells: block === activeReportModel.value?.price_block ? trafficMergeRanges(cells, block.headers) : [],
          cells(row, col) {
            const descriptor = cells[row]?.[col] || {};
            return {
              readOnly: !descriptor.editable,
              className: `${cellClass(descriptor, row === totalIndex ? -1 : row)} ${descriptor.format !== "text" ? "htRight" : ""}`,
              numericFormat: descriptor.format !== "text" ? { pattern: descriptor.format === "count" ? "0,0" : "0,0.00" } : undefined,
              // 数值型只读格（合计行等）也用 numeric 类型，千分位格式才会生效
              type: descriptor.key?.endsWith(".oil") && ["classified.", "tank.", "gun."].some((prefix) => descriptor.key.startsWith(prefix))
                ? "dropdown"
                : descriptor.format !== "text" && (descriptor.editable || typeof descriptor.value === "number") ? "numeric" : undefined,
              source: descriptor.key?.endsWith(".oil") && ["classified.", "tank.", "gun."].some((prefix) => descriptor.key.startsWith(prefix)) ? ["92#", "95#", "0#"] : undefined,
              strict: descriptor.key?.endsWith(".oil") && ["classified.", "tank.", "gun."].some((prefix) => descriptor.key.startsWith(prefix)),
              allowInvalid: false,
              // 油品下拉固定展示全部三个品种；三行无需滚动，鼠标和方向键均可直接选择
              visibleRows: 3,
              validator(value, callback) {
                if (descriptor.format === "text") {
                  const valid = Boolean(String(value ?? "").trim());
                  if (!valid && !descriptor.pending) cellInputError.value = `${descriptorLabel(block, row, col)}不能为空。`;
                  callback(valid);
                  return;
                }
                // 原本待录入的空值允许保留；已有值被清空会在 beforeChange 恢复。
                if (value === "" || value === null || value === undefined) { callback(true); return; }
                const valid = parseAmount(value, descriptor.allow_negative) !== null;
                if (!valid) {
                  cellInputError.value = descriptor.allow_negative
                    ? `${descriptorLabel(block, row, col)}只能输入数字。`
                    : `${descriptorLabel(block, row, col)}只能输入大于等于 0 的数字。`;
                }
                callback(valid);
              },
            };
          },
          beforeChange(changeList, source) {
            if (!changeList || source === "loadData" || source === "recompute") return;
            let restored = false;
            changeList.forEach((change) => {
              const [row, col, oldValue, newValue] = change;
              const descriptor = cells[row]?.[col];
              const isEmpty = newValue === "" || newValue === null || newValue === undefined;
              if (!descriptor?.editable || descriptor.pending || !isEmpty) return;
              // 已有值被全选删除但没有填入新值时，退出编辑即恢复本次编辑前的值。
              change[3] = oldValue;
              restored = true;
            });
            if (restored) cellInputError.value = "";
          },
          beforePaste(pasteData) {
            pasteData.forEach((row) => row.forEach((value, index) => {
              if (typeof value === "string") row[index] = value.trim().replace(/，/g, ",");
            }));
          },
          afterChange(changeList, source) {
            if (!changeList || source === "loadData" || source === "recompute") return;
            let changed = false;
            const changedDescriptors = [];
            changeList.forEach(([row, col, oldValue, newValue]) => {
              const descriptor = cells[row]?.[col];
              if (!descriptor?.editable || oldValue === newValue) return;
              const wasPending = Boolean(descriptor.pending);
              const isText = descriptor.format === "text";
              const isEmpty = newValue === "" || newValue === null || newValue === undefined;
              const parsed = isText ? String(newValue ?? "").trim() : (isEmpty ? "" : parseAmount(newValue, descriptor.allow_negative));
              if ((!isText && parsed === null) || (isText && !parsed && !isEmpty)) return;
              descriptor.value = parsed;
              descriptor.pending = isEmpty;
              updateChange(descriptor, descriptorLabel(block, row, col), parsed, wasPending);
              changedDescriptors.push({ descriptor, row, col });
              changed = true;
            });
            if (!changed) return;
            cellInputError.value = "";
            changedDescriptors.forEach(({ descriptor, row, col }) => {
              if (descriptor.key?.startsWith("tank.")) syncTankRowsFromBlock();
              if (descriptor.key?.startsWith("gun.") && (col === 3 || col === 4)) {
                const gunRow = block.rows?.[row];
                if (gunRow) {
                  const start = parseAmount(gunRow[3]?.value) ?? 0;
                  const end = parseAmount(gunRow[4]?.value) ?? 0;
                  gunRow[5].value = Math.round((end - start) * 100) / 100;
                  hot.setDataAtCell(row, 5, gunRow[5].value, "recompute");
                }
              }
            });
            if (activeReport.value === "handover" && activeSection.value === "classified") recomputeClassifiedModel();
            if (activeReport.value === "payment") recomputePaymentModel();
            // 不在 afterChange 调用栈中同步强制重绘。旧版 Handsontable 在部分
            // Firefox/低性能机器上会因此抢走编辑器焦点，表现为数字要重复输入。
            requestAnimationFrame(() => {
              try { hot.render(); } catch { /* 表格已切换时忽略 */ }
            });
          },
          afterOnCellMouseUp(event, coords) {
            const descriptor = cells[coords.row]?.[coords.col];
            if (!descriptor?.editable || event.button !== 0) return;
            // 必须等 Handsontable 完成 mouseup/选区监听后再聚焦编辑器，否则 6.2.2
            // 会把焦点抢回隐藏的 CopyPaste textarea，造成首个或整段数字丢失。
            window.setTimeout(() => {
              try {
                hot.listen();
                const editor = hot.getActiveEditor();
                const currentValue = descriptor.value;
                // Handsontable 6.2.2 在延迟 beginEditing() 时不会自行恢复原值，
                // 编辑器会以空字符串打开；用户即使未输入，Enter/失焦也会把原值清空。
                // 某些浏览器下编辑器在此时已经打开，因此除了传入初始值，还要在
                // 非待录入单元格的编辑框为空时显式恢复，保证单击本身不修改数据。
                if (editor && !editor.isOpened()) {
                  editor.beginEditing(currentValue);
                }
                if (editor && !descriptor.pending && currentValue !== "" && currentValue !== null && currentValue !== undefined
                  && String(editor.getValue?.() ?? "") === "") {
                  editor.setValue(String(currentValue));
                }
                editor?.focus?.();
                editor?.TEXTAREA?.select?.();
              } catch { /* 快速切换页签时表格可能已经销毁 */ }
            }, 0);
          },
          afterSelectionEnd(row) {
            if (activeReport.value === "handover" && activeSection.value === "classified") {
              classifiedSelectedRow.value = row >= 0 && row < (block.rows || []).length ? row : -1;
            }
            if (activeReport.value === "handover" && activeSection.value === "tanks") {
              tankSelectedRow.value = row >= 0 && row < (block.rows || []).length && block.rows[row]?.[0]?.value !== "品种合计" ? row : -1;
            }
          },
          afterGetRowHeader(row, th) {
            if (!isClassifiedBlock || row < 0) return;
            while (th.firstChild) th.removeChild(th.firstChild);
            th.classList.add("preview-insert-row-header");
            if (row >= (block.rows || []).length) {
              th.classList.add("preview-insert-row-total");
              th.textContent = "合计";
              th.setAttribute("aria-label", "合计行");
              return;
            }
            th.classList.remove("preview-insert-row-total");
            const wrap = document.createElement("span");
            wrap.className = "preview-row-insert-wrap";
            const button = document.createElement("button");
            button.type = "button";
            button.className = "preview-row-insert-button";
            button.textContent = "+";
            button.title = `在第 ${row + 1} 行下方插入新价档`;
            button.setAttribute("aria-label", button.title);
            button.addEventListener("mousedown", (event) => {
              event.preventDefault();
              event.stopPropagation();
            });
            button.addEventListener("click", (event) => {
              event.preventDefault();
              event.stopPropagation();
              insertClassifiedRowAfter(row);
            });
            const removeButton = document.createElement("button");
            removeButton.type = "button";
            removeButton.className = "preview-row-remove-button";
            removeButton.textContent = "−";
            removeButton.disabled = block.rows.length <= 1;
            removeButton.title = removeButton.disabled ? "分类收款明细至少保留一行" : `删除第 ${row + 1} 行价档`;
            removeButton.setAttribute("aria-label", removeButton.title);
            removeButton.addEventListener("mousedown", (event) => {
              event.preventDefault();
              event.stopPropagation();
            });
            removeButton.addEventListener("click", (event) => {
              event.preventDefault();
              event.stopPropagation();
              if (!removeButton.disabled) removeClassifiedRowAt(row);
            });
            const number = document.createElement("span");
            number.className = "preview-row-number";
            number.textContent = String(row + 1);
            wrap.appendChild(button);
            wrap.appendChild(removeButton);
            wrap.appendChild(number);
            th.appendChild(wrap);
          },
          afterRenderer(td, row, col) {
            const descriptor = cells[row]?.[col];
            if (!descriptor) return;
            const editableHint = descriptor.editable ? "；可编辑，输入后按 Enter 确认" : "；系统派生值，只读";
            td.title = `${descriptor.source ? `来源：${descriptor.source}` : "来源：报表模型"}${editableHint}`;
            td.setAttribute("aria-label", `${descriptorLabel(block, row, col)}，当前值 ${descriptor.value ?? "待录入"}，${td.title}`);
            if (descriptor.pending && (td.textContent === "" || td.textContent === null || td.textContent === "待录入")) td.textContent = "待录入";
          },
        });
        hotInstances.set(block.title, hot);
        // 侧栏开合/视图切换可能让初始化时的容器宽度过期：下一帧再校准一次，
        // 避免表头与表体视口宽度不一致（表头露出、表体被裁）。
        requestAnimationFrame(() => {
          try {
            hot.updateSettings({ width: container.clientWidth });
            hot.refreshDimensions();
          } catch { /* 已销毁则忽略 */ }
        });
      });
    }
    function buildNotice(nextPayload) {
      const parts = [];
      const delta = Number(nextPayload?.payment?.meta?.fuel_amount_delta || 0);
      if (Math.abs(delta) > 0.004) parts.push(`油品销售差额 ${formatValue(delta, "money")} 元（订单实付合计与分项渠道合计差异）`);
      if ((nextPayload?.supplement_requirements || []).some((item) => item.key === "shift_cash" && item.status === "missing")) parts.push("交班表现金尚未录入");
      return parts.join("；");
    }
    async function loadPreview(date = currentBusinessDate()) {
      const requestId = ++previewRequestId;
      selectedDate.value = date || "";
      stationName.value = currentStationName();
      error.value = "";
      if (!selectedDate.value) { model.value = null; return; }
      loading.value = true;
      try {
        const response = await fetch(`/api/business-days/${encodeURIComponent(selectedDate.value)}/report-preview`);
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw new Error(body.detail || "无法读取该业务日的预览数据。");
        }
        const nextPayload = await response.json();
        if (requestId !== previewRequestId) return;
        payload.value = nextPayload;
        model.value = nextPayload.payment;
        activeReport.value = todayMode ? "handover" : (activeReport.value || "payment");
        const reportSections = (todayMode ? TODAY_HANDOVER_SECTIONS : (REPORT_SECTIONS[activeReport.value] || []))
          .filter((definition) => Boolean(nextPayload?.[activeReport.value]?.[definition.blockKey]));
        activeSection.value = todayMode
          ? "guns"
          : (reportSections.some((definition) => definition.key === activeSection.value)
            ? activeSection.value
            : (reportSections[0]?.key || "summary"));
        baselineValues.clear();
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
        // 先结束 loading 再渲染表格：v-if="loading" 为真时表格容器不在 DOM 中，
        // 直接 renderBlocks 会找不到容器静默跳过（经导航两次激活时才"碰巧"渲染成功）
        loading.value = false;
        await nextTick();
        renderBlocks();
      } catch (caught) {
        if (requestId !== previewRequestId) return;
        model.value = null;
        error.value = caught?.message || "无法读取预览数据。";
      } finally {
        if (requestId === previewRequestId) loading.value = false;
      }
    }
    async function loadDays() {
      try {
        const response = await fetch("/api/business-days");
        if (!response.ok) throw new Error();
        const body = await response.json();
        businessDays.value = body.days || [];
      } catch {
        businessDays.value = [];
      }
    }
    async function activate() {
      await loadDays();
      await loadPreview();
    }
    if (todayMode) {
      window.addEventListener("petrol:today-handover-activate", activate);
    } else {
      window.addEventListener("petrol:report-preview-activate", activate);
    }
    window.addEventListener("petrol:business-day-changed", (event) => loadPreview(event.detail?.businessDate));
    // 侧栏开合会改变表格可用宽度，Handsontable 需要显式重算尺寸才能正确拉伸/出滚动条
    watch(actionsOpen, async () => {
      await nextTick();
      requestAnimationFrame(resizeHotInstances);
    });
    window.addEventListener("resize", resizeHotInstances);
    window.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      actionsOpen.value = false;
      cellInputError.value = "";
    });
    // 离开页面前有未保存草稿时提醒，避免误以为已生效
    window.addEventListener("beforeunload", (event) => {
      if (!changes.value.length) return;
      event.preventDefault();
      event.returnValue = "";
    });
    return {
      todayMode, actionsOpen, activeBlock, activeReport, activeReportModel, activeSection, addClassifiedRow, addTankRow, blocks, businessDays, busy, canGenerateFormal, cellInputError, changeBusinessDate, changes,
      classifiedCaliber, classifiedSelectedRow, clearClassifiedCaliber, display, downloadPreview, error, formalBlockedText, generateFormal, goTo, handoverPerson, jumpToClassified, jumpToSplit, loadPreview, loading, missingCount,
      missingRequirements, model, notice, openGlobalNav, priceRows, returnOilRows, saveChanges, savedChanges, saveHandoverRequirement, savePriceDetail,
      removeClassifiedRow, removeTankRow, requirementImpact, requirementLabel, saveClassifiedCaliber, saveTankReadings, sectionChangeCount, sections, selectedDate, setActiveHotContainer, shiftCashInput, stationName, successNotice,
      reportTabs, switchReport, switchSection, tankRows, tankSelectedRow, undoAll, undoChange, volumeCaliber,
    };
  },
};

function mountWorkbench(mount, todayMode) {
  if (!mount) return;
  const app = createApp(PreviewWorkbench, { todayMode });
  app.config.errorHandler = (error) => {
    const panel = document.createElement("div");
    const title = document.createElement("strong");
    const detail = document.createElement("span");
    panel.className = "preview-error";
    title.textContent = "预览界面加载失败";
    detail.textContent = String(error?.message || error);
    panel.append(title, detail);
    mount.replaceChildren(panel);
  };
  app.mount(mount);
}

mountWorkbench(reportMount, false);
mountWorkbench(todayMount, true);
