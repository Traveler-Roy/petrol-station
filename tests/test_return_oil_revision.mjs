import assert from "node:assert/strict";
import { readFileSync } from "./frontend-fixture-source.mjs";
import test from "node:test";
import vm from "node:vm";

const app = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");
const preview = readFileSync(new URL("../frontend/report-preview.js", import.meta.url), "utf8");

test("report preview is the sole return-oil and tank-draft owner", () => {
  for (const retired of [
    "returnOilRevision", "saveReturnOilSupplement", "persistShiftDraft", "saveTankEntry",
    "scheduleShiftDraftSave", "renderTankEntryRows", "tankRecords", "currentShiftRevision",
  ]) {
    assert.doesNotMatch(app, new RegExp(`\\b${retired}\\b`), `${retired} must not return to app.js`);
  }

  assert.match(preview, /const returnOilRows = ref/);
  assert.match(preview, /const shiftRevision = ref/);
  assert.match(preview, /supplements\/return_oil/);
  assert.match(preview, /\/api\/shifts\/\$\{encodeURIComponent\(selectedDate\.value\)\}\/draft/);
  assert.match(preview, /expected_revision: shiftRevision\.value/);
});

// 运行时并发保护：状态迁到 frontend/report-preview.js 后，保存响应只写回发起时的
// 业务日/站点上下文。下面用 vm 直接驱动组件 setup，模拟请求的晚到与上下文切换。

const componentSource = preview
  .replace('import { computed, createApp, nextTick, ref, watch } from "vue";', "")
  .replace('import { TabulatorFull as Tabulator } from "tabulator-tables";', "")
  .replace('import "tabulator-tables/dist/css/tabulator.min.css";', "");

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

const settle = () => new Promise((resolve) => setImmediate(resolve));

function buildHarness() {
  const listeners = {};
  const puts = [];
  const server = { revisions: {}, payloads: {}, gets: [], getHandler: null };
  const decisions = [];
  let draftGuard;
  let station = "甲站";
  const window = {
    setInterval() { return 1; }, clearInterval() {},
    addEventListener(type, fn) { (listeners[type] ||= []).push(fn); },
    removeEventListener() {},
    confirm: () => true,
    PetrolAppBridge: {
      getStationName: () => station,
      getBusinessDate: () => "",
      registerDraftGuard(guard) { draftGuard = guard; return () => {}; },
      askUnsaved: async () => decisions.shift() || "cancel",
    },
    PetrolStationAPI: {
      request(url, options = {}) {
        if (options.method === "PUT") {
          const pending = deferred();
          puts.push({ url, options, body: JSON.parse(options.body), ...pending });
          return pending.promise;
        }
        const date = decodeURIComponent(String(url).split("/")[3] || "");
        server.gets.push({url, options});
        if (server.getHandler) return server.getHandler(url, options);
        return Promise.resolve({
          business_date: date,
          station_name: station,
          shift_revision: server.revisions[date] ?? 0,
          supplements: {
            return_oil: { revision: server.revisions[date] ?? 0, data: { rows: [{ oil: "92#", liters: 1 }], cash_actual: null, handover_person: "" } },
          },
          payment: {},
          sales: {},
          handover: {},
          supplement_requirements: [],
          tank_rows: [],
          latest_report: null,
          ...(server.payloads[date] || {}),
        });
      },
    },
  };
  const documentStub = {
    getElementById: () => null,
    createElement: () => ({ style: { setProperty() {} }, classList: { add() {}, remove() {}, toggle() {} }, setAttribute() {}, append() {}, appendChild() {} }),
  };
  const context = {
    FinancialFactEditor: {},
    window,
    document: documentStub,
    console,
    KeyboardEvent: class KeyboardEvent {},
    requestAnimationFrame: (fn) => setImmediate(fn),
    ref: (value) => ({ value }),
    computed: (fn) => ({ get value() { return fn(); } }),
    watch: () => {},
    onBeforeUnmount: () => {},
    nextTick: (fn) => Promise.resolve().then(() => (typeof fn === "function" ? fn() : undefined)),
    createApp: () => ({ config: {}, mount() {} }),
    Tabulator: class Tabulator {},
  };
  vm.createContext(context);
  vm.runInContext(`${componentSource}\n;globalThis.__workbench = PreviewWorkbench;`, context, { filename: "report-preview.js" });
  const instance = context.__workbench.setup({ todayMode: false });
  return {
    instance, puts, listeners, server, decisions,
    guard: () => draftGuard(),
    setStation: (name) => { station = name; },
    dispatch: (type, event = {}) => { (listeners[type] || []).slice().forEach((fn) => fn(event)); },
    load: async (date, revision, options) => {
      server.revisions[date] = revision;
      await instance.loadPreview(date, options);
      instance.revisionReason.value = "本次核对油罐与回罐原始凭证";
    },
  };
}

const dayA = "2026-09-18";
const dayB = "2026-09-19";

test("same-day refresh cannot overwrite the in-flight revision and duplicate save is ignored", async () => {
  const h = buildHarness();
  await h.load(dayA, 5);
  const save = h.instance.saveTankReadings();
  await settle();
  assert.equal(h.instance.busy.value, true);
  assert.equal(h.puts.length, 1);
  assert.equal(h.puts[0].body.expected_revision, 5);
  assert.equal(h.puts[0].body.payload.reason, "本次核对油罐与回罐原始凭证");

  // 保存飞行中，同业务日刷新被丢弃：修订基础保持 5，保存态不被解锁。
  h.server.revisions[dayA] = 99;
  await h.instance.loadPreview(dayA);
  await settle();
  assert.equal(h.instance.shiftRevision.value, 5, "in-flight revision basis must survive a same-day refresh");
  assert.equal(h.instance.busy.value, true, "refresh must not unlock a pending save");
  assert.equal(h.instance.payload.value.shift_revision, 5);

  h.instance.saveTankReadings();
  await settle();
  await settle();
  assert.equal(h.puts.length, 1, "duplicate save during flight must be ignored");

  h.server.revisions[dayA] = 6;
  h.puts[0].resolve({ revision: 6 });
  await save;
  assert.equal(h.instance.shiftRevision.value, 6);
  assert.equal(h.instance.busy.value, false);
  assert.equal(h.instance.error.value, "");
  assert.equal(h.instance.revisionReason.value, "", "a successful save must not reuse the previous reason");
});

test("saved tank and return-oil data reject empty reasons without sending a write", async () => {
  const h = buildHarness();
  await h.load(dayA, 5);
  h.instance.revisionReason.value = " ";
  await h.instance.saveTankReadings();
  assert.equal(h.puts.length, 0);
  assert.match(h.instance.error.value, /必须填写本次修改原因/);
  await h.instance.saveHandoverRequirement("return_oil");
  assert.equal(h.puts.length, 0);
  assert.match(h.instance.error.value, /必须填写本次修改原因/);
  assert.equal(h.instance.shiftRevision.value, 5);
  assert.equal(h.instance.busy.value, false);
});

test("a late save from day A cannot pollute day B", async () => {
  const h = buildHarness();
  await h.load(dayA, 5);
  const save = h.instance.saveTankReadings();
  await settle();
  assert.equal(h.puts.length, 1);
  assert.equal(h.puts[0].body.expected_revision, 5);

  await h.load(dayB, 8);
  assert.equal(h.instance.busy.value, false, "switching days must release the orphaned save lock");
  assert.equal(h.instance.shiftRevision.value, 8);

  h.puts[0].resolve({ revision: 90 });
  await save;
  assert.equal(h.instance.shiftRevision.value, 8, "late day-A revision must not overwrite day B");
  assert.equal(h.instance.payload.value.business_date, dayB);
  assert.equal(h.instance.busy.value, false);
  assert.equal(h.instance.error.value, "");
});

test("station A→B→A does not accept the first A save response", async () => {
  const h = buildHarness();
  await h.load(dayA, 5);
  const save = h.instance.saveTankReadings();
  await settle();
  assert.equal(h.puts.length, 1);

  h.setStation("乙站");
  h.dispatch("petrol:station-changed");
  await h.load(dayA, 7);
  h.setStation("甲站");
  h.dispatch("petrol:station-changed");
  await h.load(dayA, 15);
  assert.equal(h.instance.shiftRevision.value, 15);

  const saveAgain = h.instance.saveTankReadings();
  await settle();
  assert.equal(h.puts.length, 2);
  assert.equal(h.puts[1].body.expected_revision, 15);

  h.puts[0].resolve({ revision: 99 });
  await save;
  assert.equal(h.instance.shiftRevision.value, 15, "first A response must not pollute the returned A context");
  assert.equal(h.instance.busy.value, true, "late old save must not unlock the newer save");

  h.server.revisions[dayA] = 16;
  h.puts[1].resolve({ revision: 16 });
  await saveAgain;
  assert.equal(h.instance.shiftRevision.value, 16);
  assert.equal(h.instance.busy.value, false);
});

test("duplicate tank save is rejected while one save is in flight", async () => {
  const h = buildHarness();
  await h.load(dayA, 5);
  const first = h.instance.saveTankReadings();
  const second = h.instance.saveTankReadings();
  await second;
  await settle();
  assert.equal(h.instance.busy.value, true, "first save keeps the save lock");
  assert.equal(h.puts.length, 1, "second save must be ignored while the first is pending");
  h.server.revisions[dayA] = 6;
  h.puts[0].resolve({ revision: 6 });
  await first;
  assert.equal(h.instance.shiftRevision.value, 6);
  assert.equal(h.instance.busy.value, false);
});

test("409 and ordinary refresh preserve the revision; only an explicit reread permits retry with a new version", async () => {
  const h = buildHarness();
  await h.load(dayA, 5);
  const save = h.instance.saveHandoverRequirement("return_oil");
  await settle();
  assert.equal(h.puts.length, 1);
  assert.equal(h.puts[0].body.expected_revision, 5);
  assert.equal(h.puts[0].url, `/api/business-days/${dayA}/supplements/return_oil`);
  assert.equal(h.puts[0].body.reason, "本次核对油罐与回罐原始凭证");

  h.puts[0].reject(Object.assign(new Error("记录已被其他会话修改"), { status: 409 }));
  await save;
  assert.match(h.instance.error.value, /记录已被其他会话修改/);
  assert.equal(h.instance.shiftRevision.value, 5, "409 must not replace the local revision");
  assert.equal(h.instance.busy.value, false, "retry stays unlocked after a rejected save");

  await h.load(dayA, 6);
  assert.equal(h.instance.shiftRevision.value, 5, "ordinary refresh must not silently rebase a retained draft");
  await h.load(dayA, 6, { discardDrafts: true });
  const retry = h.instance.saveHandoverRequirement("return_oil");
  await settle();
  assert.equal(h.puts.length, 2);
  assert.equal(h.puts[1].body.expected_revision, 6, "retry must carry the refreshed revision");
  h.server.revisions[dayA] = 7;
  h.puts[1].resolve({ supplement: { revision: 7, data: { rows: [{ oil: "92#", liters: 1 }] } } });
  await retry;
  assert.equal(h.instance.payload.value.supplements.return_oil.revision, 7);
  assert.equal(h.instance.error.value, "");
  assert.equal(h.instance.busy.value, false);
});

test("a late save success or failure cannot unlock another context's in-flight save", async () => {
  const h = buildHarness();
  await h.load(dayA, 5);
  const saveA = h.instance.saveTankReadings();
  await settle();
  assert.equal(h.instance.busy.value, true);

  h.setStation("乙站");
  h.dispatch("petrol:station-changed");
  await h.load(dayA, 7);
  const saveB = h.instance.saveTankReadings();
  await settle();
  assert.equal(h.instance.busy.value, true);
  assert.equal(h.puts.length, 2);
  assert.equal(h.puts[1].body.expected_revision, 7);

  // A 的晚到成功不能解锁 B 的保存：B 仍在飞行，保存态必须保持。
  h.puts[0].resolve({ revision: 90 });
  await saveA;
  assert.equal(h.instance.busy.value, true, "late success from another context must not unlock the current save");
  assert.equal(h.instance.shiftRevision.value, 7);

  // 同理，B 保存期间再发起的保存也被忽略，且只有 B 的响应对保存态有决定权。
  const saveC = h.instance.saveTankReadings();
  await saveC;
  await settle();
  assert.equal(h.puts.length, 2, "save C is ignored while save B is pending");
  h.server.revisions[dayA] = 8;
  h.puts[1].resolve({ revision: 8 });
  await saveB;
  assert.equal(h.instance.busy.value, false);
  assert.equal(h.instance.shiftRevision.value, 8);
});

test("saved financial facts refresh only financial state while all main-table drafts and CAS remain intact", async () => {
  const h = buildHarness();
  const oldCell = {key: "manual.cell", value: "10", editable: true};
  h.server.payloads[dayA] = {
    payment: {meta:{financial_confirmed:true,document_confirmed:false},manual_block:{title:"人工数据",rows:[[oldCell]],headers:["金额"]}},
    report_readiness: {can_generate:false}, financial_snapshot:{amount:"10"},
    supplements:{return_oil:{revision:5,data:{rows:[{oil:"92#",liters:1}]}}},
  };
  await h.load(dayA, 5);
  await h.instance.openNonOilEditor(); h.instance.nonOilAmounts.value.现金 = "8.50";
  h.instance.returnOilRows.value[0].liters = "2.001";
  h.instance.priceRows.value = [{oil:"92#",unit_price:"6.25",today_volume:"10"}];
  h.instance.tankRows.value = [{tank_no:"01",oil:"92#",opening_liters:"100",closing_liters:"90"}];
  h.instance.classifiedNote.value = "未保存分类备注";
  h.instance.priceDetailReason.value = "未保存快报原因";
  h.instance.payload.value.payment.manual_block.rows[0][0].value = "17";
  h.instance.changes.value.push({key:"manual.cell",oldValue:"10",value:"17"});
  const originalModel = h.instance.model.value;
  h.server.revisions[dayA] = 9;
  h.server.payloads[dayA] = {
    payment: {meta:{financial_confirmed:true,document_confirmed:true},manual_block:{rows:[[{key:"manual.cell",value:"50"}]]}},
    sales:{meta:{document_confirmed:true}},handover:{meta:{document_confirmed:true}},
    report_readiness:{can_generate:true},financial_snapshot:{amount:"50"},
    mutation_permissions:{can_modify:false},supplements:{return_oil:{revision:9,data:{rows:[{oil:"92#",liters:7}]}}},
  };
  await h.instance.financialFactsSaved();
  assert.equal(h.instance.model.value, originalModel);
  assert.equal(h.instance.payload.value.payment.manual_block.rows[0][0].value, "17");
  assert.equal(h.instance.changes.value.length, 1);
  assert.equal(h.instance.returnOilRows.value[0].liters, "2.001");
  assert.equal(h.instance.priceRows.value[0].unit_price, "6.25");
  assert.equal(h.instance.tankRows.value[0].opening_liters, "100");
  assert.equal(h.instance.nonOilAmounts.value.现金, "8.50");
  assert.equal(h.instance.classifiedNote.value, "未保存分类备注");
  assert.equal(h.instance.priceDetailReason.value, "未保存快报原因");
  assert.equal(h.instance.shiftRevision.value, 5);
  assert.equal(h.instance.payload.value.supplements.return_oil.revision, 5);
  assert.equal(h.instance.payload.value.payment.meta.document_confirmed, true);
  assert.equal(h.instance.payload.value.financial_snapshot.amount, "50");
  assert.equal(h.instance.canGenerateFormal.value, true);
  assert.equal(h.instance.readOnly.value, true);
  assert.match(h.instance.notice.value, /主表草稿及原修订号保留/);
  assert.equal(h.server.gets.at(-1).options.stationName, "甲站");
});

test("failed financial-state GET retains the main table and all drafts", async () => {
  const h = buildHarness(); await h.load(dayA, 5);
  h.instance.returnOilRows.value[0].liters = "8";
  const originalModel = h.instance.model.value;
  h.server.getHandler = async () => {throw new Error("读取超时");};
  await h.instance.financialFactsSaved();
  assert.equal(h.instance.returnOilRows.value[0].liters, "8");
  assert.equal(h.instance.model.value, originalModel);
  assert.equal(h.instance.shiftRevision.value, 5);
  assert.match(h.instance.error.value, /读取超时/);
});

test("standalone tank drafts use the same global guard and old revision as other main-table drafts", async () => {
  const h = buildHarness(); await h.load(dayA, 5);
  h.instance.tankRows.value = [{tank_no:"01",oil:"92#",opening_liters:100,closing_liters:90}];
  assert.equal(h.instance.hasUnsaved.value, true);
  h.decisions.push("cancel"); assert.equal(await h.guard(), false);
  assert.equal(h.instance.tankRows.value[0].opening_liters, 100);
  h.server.revisions[dayA] = 7; await h.instance.financialFactsSaved();
  assert.equal(h.instance.shiftRevision.value, 5);
  h.decisions.push("save"); const saving = h.guard(); await settle();
  assert.equal(h.puts.length, 1);
  assert.equal(h.puts[0].body.expected_revision, 5);
  assert.equal(h.puts[0].body.payload.tank_rows[0].closing_liters, 90);
  h.puts[0].reject(new Error("修订冲突")); assert.equal(await saving, false);
  assert.equal(h.instance.tankRows.value[0].closing_liters, 90);
  assert.equal(h.instance.shiftRevision.value, 5);
  h.decisions.push("discard"); assert.equal(await h.guard(), true);
  assert.equal(h.instance.tankRows.value.length, 0);
  assert.equal(h.instance.shiftRevision.value, 7);
  assert.equal(h.instance.hasUnsaved.value, false);
});

test("a former station financial refresh cannot overwrite the new station main table", async () => {
  const h = buildHarness(); await h.load(dayA, 5);
  h.instance.returnOilRows.value[0].liters = "2";
  const pending = deferred(); h.server.getHandler = () => pending.promise;
  const refreshing = h.instance.financialFactsSaved(); await settle();
  h.setStation("乙站"); h.dispatch("petrol:station-changed");
  h.server.getHandler = null; await h.load(dayB, 8);
  pending.resolve({business_date:dayA,station_name:"甲站",shift_revision:99,report_readiness:{can_generate:true}});
  await refreshing;
  assert.equal(h.instance.payload.value.station_name, "乙站");
  assert.equal(h.instance.selectedDate.value, dayB);
  assert.equal(h.instance.shiftRevision.value, 8);
  assert.equal(h.instance.payload.value.report_readiness, undefined);
});
