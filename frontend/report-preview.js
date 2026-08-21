import { computed, createApp, nextTick, ref, watch } from "vue";

const mount = document.getElementById("report-preview-app");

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
  template: `
    <div class="preview-shell" :class="{ 'actions-open': actionsOpen }">
      <header class="preview-topbar">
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
          <nav class="preview-tabs" role="tablist" aria-label="报表类型">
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

          <div v-if="notice" class="preview-notice" role="status">⚠ {{ notice }}</div>
          <div v-if="loading" class="report-preview-loading"><strong>正在生成所见即所得预览…</strong><span>数据不会离开本机</span></div>
          <div v-else-if="error" class="preview-error"><strong>暂时无法显示预览</strong><span>{{ error }}</span><button type="button" @click="loadPreview">重新读取</button></div>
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
            <section v-if="activeReport === 'handover' && activeSection === 'classified' && classifiedCaliber" class="preview-classified-caliber" aria-label="客户分类口径操作区">
              <div class="preview-classified-heading">
                <div><span :class="['preview-caliber-status', classifiedCaliber.status]">{{ classifiedCaliber.status === 'confirmed' ? '已确认' : '待确认' }}</span><strong>{{ classifiedCaliber.source }}</strong></div>
                <p>{{ classifiedCaliber.status === 'confirmed' ? '本表为报表最终口径；修改并保存即可更新。' : '当前黄底数据来自订单推导，请核对、调整后保存为客户最终口径。' }}</p>
              </div>
              <dl class="preview-classified-facts">
                <div><dt>泵码毛走字</dt><dd>{{ display(classifiedCaliber.meter_volume, 'volume') }} L</dd></div>
                <div><dt>客户表走字</dt><dd>{{ display(classifiedCaliber.walk_volume, 'volume') }} L</dd></div>
                <div><dt>回罐</dt><dd>{{ display(classifiedCaliber.returned, 'volume') }} L</dd></div>
                <div><dt>与泵码差异</dt><dd :class="{ warning: Math.abs(classifiedCaliber.meter_delta) > 0.01 }">{{ classifiedCaliber.meter_delta > 0 ? '+' : '' }}{{ display(classifiedCaliber.meter_delta, 'volume') }} L</dd></div>
                <div><dt>与订单净销量差异</dt><dd :class="{ warning: Math.abs(classifiedCaliber.order_delta) > 0.01 }">{{ classifiedCaliber.order_delta > 0 ? '+' : '' }}{{ display(classifiedCaliber.order_delta, 'volume') }} L</dd></div>
              </dl>
              <div class="preview-classified-actions">
                <span>黄底格可编辑；净销量、走字数和金额自动计算。</span>
                <button type="button" @click="addClassifiedRow">新增价档</button>
                <button type="button" :disabled="classifiedSelectedRow < 0" @click="removeClassifiedRow">删除选中行</button>
                <button type="button" class="primary" :disabled="busy" @click="saveClassifiedCaliber">{{ classifiedCaliber.status === 'confirmed' ? '保存客户口径' : '确认并采用当前口径' }}</button>
              </div>
            </section>
            <section v-if="activeBlock" :key="activeBlock.title" class="preview-sheet-block">
              <header>{{ activeBlock.title }}</header>
              <div v-if="activeSection === 'split'" class="preview-cell-legend"><b>黄底虚线格 = 可直接修改</b>；白底格为系统派生值；修改后合计与差额即时联动。</div>
              <div v-if="activeReport === 'handover' && activeSection === 'classified'" class="preview-cell-legend"><b>油品、单价、回罐与各渠道升数可编辑</b>；白底走字、净销量及金额由系统联动计算。</div>
              <div class="preview-hot-scroll"><div :data-block-title="activeBlock.title" :ref="setActiveHotContainer" class="preview-hot"></div></div>
            </section>
          </template>
        </main>

        <aside v-if="actionsOpen" class="preview-actions-drawer" @click.stop>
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
              <header><strong>{{ req.label }}</strong><small>{{ req.value_summary }}</small></header>
              <p v-if="req.impact" class="preview-req-impact">{{ req.impact }}</p>
              <template v-if="['payment_review', 'non_oil'].includes(req.key)">
                <button type="button" class="preview-req-jump" @click="jumpToSplit">去拆分表黄底格直接修改</button>
              </template>
              <template v-else-if="req.key === 'classified_sales'">
                <button type="button" class="preview-req-jump" @click="jumpToClassified">去客户分类口径表核对并确认</button>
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
        <button v-else class="preview-actions-rail" type="button" @click.stop="actionsOpen = true" aria-label="展开修改与操作">
          <span>{{ changes.length }}</span><b>修改与操作</b><i>◀</i>
        </button>
      </div>
    </div>
  `,
  setup() {
    const actionsOpen = ref(false);
    const loading = ref(false);
    const error = ref("");
    const selectedDate = ref("");
    const stationName = ref("");
    const businessDays = ref([]);
    const payload = ref(null);
    const model = ref(null);
    const activeReport = ref("payment");
    const notice = ref("");
    const successNotice = ref("");
    const missingCount = ref(0);
    const busy = ref(false);
    const changes = ref([]);
    const returnOilRows = ref([{ oil: "92#", liters: "" }, { oil: "95#", liters: "" }, { oil: "0#", liters: "" }]);
    const shiftCashInput = ref("");
    const handoverPerson = ref("");
    const tankRows = ref([]);
    const priceRows = ref([]);
    const classifiedSelectedRow = ref(-1);
    const activeSection = ref("summary");
    const hotContainers = new Map();
    const hotInstances = new Map();
    const baselineValues = new Map();

    const REPORT_DEFS = [
      { key: "sales", title: "销售日报" },
      { key: "payment", title: "班结收款明细" },
      { key: "handover", title: "油交接班表" },
    ];
    const reportTabs = REPORT_DEFS;
    const reportModel = computed(() => payload.value?.[activeReport.value] || null);
    const activeReportModel = computed(() => reportModel.value);
    const volumeCaliber = computed(() => payload.value?.sales?.volume_caliber || null);
    const classifiedCaliber = computed(() => payload.value?.handover?.classified_caliber || null);
    const REPORT_SECTIONS = {
      sales: [{ key: "summary", blockKey: "summary_block" }, { key: "comparison", blockKey: "comparison_block" }, { key: "price", blockKey: "price_block" }],
      payment: [{ key: "summary", blockKey: "summary_block" }, { key: "split", blockKey: "split_block" }, { key: "store", blockKey: "store_block" }, { key: "pending", blockKey: "pending_block" }],
      handover: [{ key: "guns", blockKey: "gun_block" }, { key: "classified", blockKey: "classified_block" }, { key: "classified_reference", blockKey: "classified_reference_block" }, { key: "tanks", blockKey: "tank_block" }, { key: "reference", blockKey: "reference_block" }],
    };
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
      activeSection.value = sectionKey;
      await nextTick();
      renderBlocks();
    }

    const blocks = computed(() => activeReportModel.value
      ? sections.value.map((section) => activeReportModel.value[section.blockKey]).filter(Boolean)
      : []);
    async function switchReport(reportKey) {
      activeReport.value = reportKey;
      activeSection.value = REPORT_SECTIONS[reportKey]?.[0]?.key || "summary";
      await nextTick();
      renderBlocks();
    }
    const canGenerateFormal = computed(() => Boolean(selectedDate.value));
    const missingRequirements = computed(() =>
      (payload.value?.supplement_requirements || []).filter((item) => item.status === "missing"));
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
        entries.push({ key: "classified_sales", label: "油交接班表 · 客户分类口径", before: "订单推导参考", after: `客户已确认 ${classifiedRows.length} 个价档` });
      }
      return entries;
    });
    const formalBlockedText = computed(() => missingCount.value
      ? `还有 ${missingCount.value} 项待补录；可先生成，报表对应位置会标注"待录入"，补齐后可再次生成`
      : "");
    function jumpToSplit() { switchSection("split"); }
    async function jumpToClassified() {
      activeReport.value = "handover";
      await switchSection("classified");
      actionsOpen.value = false;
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
        derived(0), editable("returned", values.returned ?? 0), derived(0),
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
      const fields = ["oil", "unit_price", null, "returned", null, "cash", "ic_card", "bank_card", "third_party", "other"];
      rows.forEach((row, index) => fields.forEach((field, col) => {
        if (field && row[col]) row[col].key = `classified.${index}.${field}`;
      }));
    }
    function markClassifiedStructureChange(label) {
      const key = "classified.structure";
      const entry = { key, label: "客户分类口径 · 价档行", before: "原表结构", after: label };
      const index = changes.value.findIndex((item) => item.key === key);
      if (index >= 0) changes.value.splice(index, 1, entry);
      else changes.value.unshift(entry);
    }
    async function addClassifiedRow() {
      const block = payload.value?.handover?.classified_block;
      if (!block) return;
      block.rows.push(classifiedRowDescriptor(block.rows.length));
      reindexClassifiedRows();
      markClassifiedStructureChange("已新增价档");
      recomputeClassifiedModel();
      await nextTick();
      renderBlocks();
    }
    async function removeClassifiedRow() {
      const block = payload.value?.handover?.classified_block;
      const row = classifiedSelectedRow.value;
      if (!block || row < 0 || row >= block.rows.length) return;
      if (block.rows.length <= 1) { error.value = "客户分类口径至少需要保留一行。"; return; }
      block.rows.splice(row, 1);
      classifiedSelectedRow.value = -1;
      reindexClassifiedRows();
      markClassifiedStructureChange("已删除价档");
      recomputeClassifiedModel();
      await nextTick();
      renderBlocks();
    }
    function classifiedRowsPayload() {
      const rows = payload.value?.handover?.classified_block?.rows || [];
      return rows.map((row, index) => {
        const oil = String(row[0]?.value || "").trim();
        const values = row.slice(1, 10).map((cell) => parseAmount(cell?.value));
        if (!oil) throw new Error(`客户分类口径第 ${index + 1} 行缺少油品。`);
        if (values[0] === null || values[0] <= 0) throw new Error(`客户分类口径第 ${index + 1} 行单价需为正数。`);
        if (values.slice(2).some((value) => value === null)) throw new Error(`客户分类口径第 ${index + 1} 行存在无效升数。`);
        return {
          oil, unit_price: values[0], returned: values[2], cash: values[4], ic_card: values[5],
          bank_card: values[6], third_party: values[7], other: values[8],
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
        successNotice.value = "客户分类口径已保存；预览和 Excel 将优先采用该口径。";
      } catch (caught) {
        error.value = caught?.message || "客户分类口径保存失败。";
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
      if (key === "classified.structure") { loadPreview(selectedDate.value); return; }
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
      if (changes.value.some((change) => change.key === "classified.structure")) { loadPreview(selectedDate.value); return; }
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
        const reviewChanged = ["split.油品销售.现金", "split.油品销售.富友收款", "split.会员充值.现金", "split.会员充值.富友收款"].some((key) => changedKeys.has(key));
        const nonOilChanged = [...changedKeys].some((key) => key.startsWith("split.非油品销售."));
        if (reviewChanged) {
          const split = editableValues(["split."]);
          await putJson(`/api/business-days/${date}/supplements/payment_review`, {
            fuel_cash: split["split.油品销售.现金"],
            fuel_fuyou: split["split.油品销售.富友收款"],
            recharge_cash: split["split.会员充值.现金"],
            recharge_fuyou: split["split.会员充值.富友收款"],
            confirmed_without_changes: false,
          });
        }
        if (nonOilChanged) {
          const split = editableValues(["split."]);
          const amounts = {};
          [["现金", "split.非油品销售.现金"], ["富友", "split.非油品销售.富友收款"], ["易宝", "split.非油品销售.易宝收款"], ["会员卡", "split.非油品销售.本站会员卡消费"], ["电汇", "split.非油品销售.电汇"]].forEach(([name, key]) => {
            if (Number(split[key]) > 0) amounts[name] = Number(split[key]);
          });
          await putJson(`/api/business-days/${date}/supplements/non_oil`, { amounts, cash_amount: Object.values(amounts).reduce((sum, value) => sum + value, 0), payment_method: "分项" });
        }
        if (changes.value.some((item) => item.key === "shift_cash")) {
          const cash = editableValues(["shift_cash"]).shift_cash;
          if (cash === undefined) throw new Error("交班表现金金额无效，请重新输入。");
          const existing = payload.value?.supplements?.return_oil?.data || {};
          await putJson(`/api/business-days/${date}/supplements/return_oil`, { ...existing, cash_actual: cash });
        }
        if (changes.value.some((item) => item.key.startsWith("tank."))) {
          const response = await fetch(`/api/shifts/${date}/draft`, {
            method: "PUT", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ payload: { tank_rows: tankRows.value } }),
          });
          if (!response.ok) throw new Error("油罐库存保存失败。");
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
      } catch (caught) {
        error.value = caught?.message || "保存修改失败。";
        throw caught;
      } finally {
        busy.value = false;
      }
    }
    async function saveChanges() {
      if (!selectedDate.value || !changes.value.length) return;
      if (!window.confirm(`将保存 ${changes.value.length} 处修改，并写入对应补录记录。`)) return;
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
      const lines = ["请确认所有修改已核对完毕，即将生成正式报表。"];
      if (unsaved) lines.push(`有 ${unsaved} 处修改尚未保存，将先自动保存再生成。`);
      if (missingCount.value) lines.push(`有 ${missingCount.value} 项待补录未完成，报表对应位置会标注"待录入"。`);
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
        successNotice.value = `正式报表已生成并开始下载（${(body.files || []).length} 个文件）；如需调整，修改保存后可再次生成。`;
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
    function updateChange(descriptor, label, nextValue) {
      if (!descriptor?.key) return;
      const baseline = baselineValues.get(descriptor.key);
      const isText = descriptor.format === "text";
      const normalized = isText ? String(nextValue ?? "").trim() : parseAmount(nextValue);
      if ((!isText && normalized === null) || (isText && !normalized)) return; // 非法/空输入不产生草稿
      const index = changes.value.findIndex((item) => item.key === descriptor.key);
      const baselineIsManual = descriptor.key === "shift_cash"
        ? baselineValues.get(`${descriptor.key}:dirty`) === true
        : isText ? normalized === String(baseline ?? "") : normalized === Number(baseline);
      const hadPendingPlaceholder = descriptor.pending;
      if (baselineIsManual && normalized === Number(baseline) && !hadPendingPlaceholder) {
        if (index >= 0) changes.value.splice(index, 1);
        descriptor.dirty = baselineValues.get(`${descriptor.key}:dirty`) === true;
      } else if (baselineIsManual && !hadPendingPlaceholder) {
        if (index >= 0) changes.value.splice(index, 1);
        descriptor.dirty = baselineValues.get(`${descriptor.key}:dirty`) === true;
      } else {
        const before = hadPendingPlaceholder && normalized === Number(baseline) ? "待录入" : baseline;
        const entry = { key: descriptor.key, label, before, after: normalized };
        if (index >= 0) changes.value.splice(index, 1, entry);
        else changes.value.unshift(entry);
        descriptor.dirty = true;
      }
    }
    function recomputeClassifiedModel() {
      const handover = payload.value?.handover;
      const block = handover?.classified_block;
      if (!block) return;
      const numeric = (cell) => parseAmount(cell?.value) ?? 0;
      block.rows.forEach((row) => {
        const price = numeric(row[1]);
        const returned = numeric(row[3]);
        const volumes = row.slice(5, 10).map(numeric);
        const net = Math.round(volumes.reduce((sum, value) => sum + value, 0) * 100) / 100;
        row[4].value = net;
        row[2].value = Math.round((net + returned) * 100) / 100;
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
        [...block.rows, ...(block.total_row ? [block.total_row] : [])].forEach((row, rowIndex) => row.forEach((cell, colIndex) => {
          hot.setDataAtCell(rowIndex, colIndex, cell.value, "recompute");
        }));
      }
    }
    function recomputePaymentModel() {
      const payment = payload.value?.payment;
      if (!payment || activeReport.value !== "payment") return;
      const splitRows = payment.split_block.rows || [];
      const summaryRows = payment.summary_block.rows || [];
      splitRows.forEach((splitRow, index) => {
        const total = splitRow.slice(1).reduce((sum, cell) => sum + (Number(cell.value) || 0), 0);
        if (summaryRows[index]) {
          summaryRows[index][5].value = Math.round(total * 100) / 100;
          summaryRows[index][6].value = Math.round(((Number(summaryRows[index][4].value) || 0) - total) * 100) / 100;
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
      payment.meta.fuel_amount_delta = summaryRows[0]?.[6]?.value || 0;
      notice.value = buildNotice({ ...payload.value, payment });
      const summaryHot = hotInstances.get(payment.summary_block.title);
      if (summaryHot) {
        [...summaryRows, totalRow].forEach((row, rowIndex) => row.forEach((cell, colIndex) => {
          summaryHot.setDataAtCell(rowIndex, colIndex, cell.value, "recompute");
        }));
      }
      const splitHot = hotInstances.get(payment.split_block.title);
      if (splitHot && splitTotal) {
        splitTotal.forEach((cell, colIndex) => {
          splitHot.setDataAtCell(splitRows.length, colIndex, cell.value, "recompute");
        });
      }
    }
    function renderBlocks() {
      hotInstances.forEach((instance) => instance.destroy());
      hotInstances.clear();
      if (!activeReportModel.value || !window.Handsontable) return;
      // 一次只渲染当前区块：一屏一张关键表，避免信息过载
      const block = activeBlock.value;
      if (!block) return;
      [block].forEach((block) => {
        const container = hotContainers.get(block.title);
        if (!container) return;
        const cells = [...(block.rows || []), ...(block.total_row ? [block.total_row] : [])];
        cells.flat().forEach((cell) => {
          if (!cell?.key || baselineValues.has(cell.key)) return;
          baselineValues.set(cell.key, cell.value);
          baselineValues.set(`${cell.key}:dirty`, Boolean(cell.dirty));
        });
        const data = cells.map((row) => row.map((cell) => cell.value));
        const totalIndex = block.total_row ? data.length - 1 : -1;
        const hot = new window.Handsontable(container, {
          data,
          dataSchema: cells[0]?.map((cell) => cell.value ?? null),
          colHeaders: block.headers,
          rowHeaders: false,
          width: "100%",
          // 行高 64px + 表头约 65px；超出 720px 由表格自身滚动
          height: Math.min(720, 66 + data.length * 65),
          stretchH: "all",
          fixedColumnsLeft: 1,
          manualColumnResize: true,
          licenseKey: "non-commercial-and-evaluation",
          cells(row, col) {
            const descriptor = cells[row]?.[col] || {};
            return {
              readOnly: !descriptor.editable,
              className: `${cellClass(descriptor, row === totalIndex ? -1 : row)} ${descriptor.format !== "text" ? "htRight" : ""}`,
              numericFormat: descriptor.format !== "text" ? { pattern: descriptor.format === "count" ? "0,0" : "0,0.00" } : undefined,
              // 数值型只读格（合计行等）也用 numeric 类型，千分位格式才会生效
              type: descriptor.format !== "text" && (descriptor.editable || typeof descriptor.value === "number") ? "numeric" : undefined,
              validator(value, callback) {
                if (descriptor.format === "text") { callback(Boolean(String(value ?? "").trim())); return; }
                // 空值允许（撤销到空），非空必须是非负数字；千分位字符串也算合法
                if (value === "" || value === null || value === undefined) { callback(true); return; }
                callback(parseAmount(value, descriptor.allow_negative) !== null);
              },
            };
          },
          afterChange(changeList, source) {
            if (!changeList || source === "loadData" || source === "recompute") return;
            let changed = false;
            changeList.forEach(([row, col, oldValue, newValue]) => {
              const descriptor = cells[row]?.[col];
              if (!descriptor?.editable) return;
              const isText = descriptor.format === "text";
              const parsed = isText ? String(newValue ?? "").trim() : parseAmount(newValue, descriptor.allow_negative);
              if ((!isText && parsed === null) || (isText && !parsed)) return; // 非法/空输入不落模型
              if (oldValue === newValue || (!isText && parseAmount(oldValue) === parsed && !descriptor.pending)) return;
              descriptor.value = parsed;
              descriptor.pending = false;
              if (descriptor.key?.startsWith("tank.")) {
                const match = descriptor.key.match(/^tank\.([^\.]+)\.(.+)\.(.+)$/);
                if (match) {
                  const tank = tankRows.value.find((item) => String(item.tank_no) === match[1] && String(item.oil) === match[2]);
                  if (tank) tank[match[3]] = parsed;
                }
              }
              updateChange(descriptor, descriptorLabel(block, row, col), parsed);
              changed = true;
            });
            if (changed) {
              recomputePaymentModel();
              if (activeReport.value === "handover" && activeSection.value === "classified") recomputeClassifiedModel();
              hot.render();
            }
          },
          afterSelectionEnd(row) {
            if (activeReport.value === "handover" && activeSection.value === "classified" && row < (block.rows || []).length) {
              classifiedSelectedRow.value = row;
            }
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
        payload.value = nextPayload;
        model.value = nextPayload.payment;
        activeReport.value = activeReport.value || "payment";
        activeSection.value = REPORT_SECTIONS[activeReport.value]?.[0]?.key || "summary";
        baselineValues.clear();
        stationName.value = nextPayload.station_name || stationName.value;
        missingCount.value = (nextPayload.supplement_requirements || []).filter((item) => item.status === "missing").length;
        notice.value = buildNotice(nextPayload);
        changes.value = [];
        classifiedSelectedRow.value = -1;
        successNotice.value = "";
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
        model.value = null;
        error.value = caught?.message || "无法读取预览数据。";
      } finally {
        loading.value = false;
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
    window.addEventListener("petrol:report-preview-activate", activate);
    window.addEventListener("petrol:business-day-changed", (event) => loadPreview(event.detail?.businessDate));
    // 侧栏开合会改变表格可用宽度，Handsontable 需要显式重算尺寸才能正确拉伸/出滚动条
    watch(actionsOpen, async () => {
      await nextTick();
      hotInstances.forEach((instance) => instance?.refreshDimensions?.());
    });
    window.addEventListener("resize", () => {
      hotInstances.forEach((instance) => instance?.refreshDimensions?.());
    });
    window.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      actionsOpen.value = false;
    });
    // 离开页面前有未保存草稿时提醒，避免误以为已生效
    window.addEventListener("beforeunload", (event) => {
      if (!changes.value.length) return;
      event.preventDefault();
      event.returnValue = "";
    });
    return {
      actionsOpen, activeBlock, activeReport, activeReportModel, activeSection, addClassifiedRow, blocks, businessDays, busy, canGenerateFormal, changeBusinessDate, changes,
      classifiedCaliber, classifiedSelectedRow, display, downloadPreview, error, formalBlockedText, generateFormal, goTo, handoverPerson, jumpToClassified, jumpToSplit, loadPreview, loading, missingCount,
      missingRequirements, model, notice, openGlobalNav, priceRows, returnOilRows, saveChanges, savedChanges, saveHandoverRequirement, savePriceDetail,
      removeClassifiedRow, saveClassifiedCaliber, saveTankReadings, sectionChangeCount, sections, selectedDate, setActiveHotContainer, shiftCashInput, stationName, successNotice,
      reportTabs, switchReport, switchSection, tankRows, undoAll, undoChange, volumeCaliber,
    };
  },
};

if (mount) {
  const app = createApp(PreviewWorkbench);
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
