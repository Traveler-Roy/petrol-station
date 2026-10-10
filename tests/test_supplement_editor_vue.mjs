import { dateReadOnly, effectivePermissions } from '../frontend/history-protection.js';
import assert from "node:assert/strict";
import { readFileSync } from "./frontend-fixture-source.mjs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../frontend/supplement-editor.js", import.meta.url), "utf8");
const appSource = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

function fixture({ reset = true } = {}) {
  const requests = [];
  const toasts = [];
  const confirmations = [];
  const listeners = new Map();
  const target = { textContent: "" };
  let station = "甲站";
  let component;
  const document = {
    body: { appendChild() {} },
    getElementById(id) { return id === "supplement-editor-app" ? target : null; },
    createElement() {
      const item = {
        children: [], classList: { add() {} }, setAttribute() {}, remove() {},
        appendChild(child) { this.children.push(child); },
        querySelector() { return { set textContent(value) { toasts.push(value); } }; },
        set innerHTML(value) { this.html = value; },
      };
      return item;
    },
  };
  const window = {
    PetrolVue: {
      reactive: (value) => value,
      createApp(definition) {
        component = definition;
        return { mount(element) { element.__vue_app__ = this; return definition.data(); } };
      },
    },
    PetrolStationAPI: {
      currentStationName: () => station,
      isAbortError: (error) => error?.name === "AbortError",
      request(url, options = {}) {
        const pending = deferred();
        requests.push({ url, options, ...pending });
        return pending.promise;
      },
    },
    setTimeout() {},
    addEventListener(name, listener) { listeners.set(name, listener); },
    PetrolAppBridge: {
      registerDraftGuard(guard) { listeners.set("draftGuard", guard); return () => listeners.delete("draftGuard"); },
      askUnsaved() { confirmations.push("unsaved supplement"); return decisions.shift() ?? "cancel"; },
    },
  };
  const decisions = [];
  const context = { window, document, AbortController, showToast: (type, text) => toasts.push(text) };
  vm.createContext(Object.assign(context, { dateReadOnly, effectivePermissions }));
  vm.runInContext(source + "\nglobalThis.component = SupplementEditor; SupplementEditor.mounted.call(SupplementEditor.data());", context);
  component = context.component;
  const api = window.PetrolSupplementEditor;
  if (reset) api.resetForStation(station);
  const methods = Object.fromEntries(Object.entries(component.methods).map(([name, fn]) => [name, fn.bind(component.data())]));
  return { api, component, context, state: component.data().state, methods, requests, toasts, confirmations, decisions, listeners, setStation(value) { station = value; } };
}

function loaded(nonOilRevision = 2, priceRevision = 3) {
  return { supplements: {
    non_oil: { revision: nonOilRevision, data: { cash_amount: 91.5, payment_method: "富友" }, recorded_by: "张三", reason: "班结单", updated_at: "10:00" },
    price_detail: { revision: priceRevision, data: { rows: [{ oil: "95#", unit_price: 7.5, today_volume: 10, previous_volume: 9, traffic_count: 3, cumulative_tons: 2 }] }, recorded_by: "李四", reason: "快报", updated_at: "11:00" },
  } };
}

const settle = () => new Promise((resolve) => setImmediate(resolve));
const get = (fixture, index) => fixture.requests[index];

async function open(f, date = "2026-09-18") {
  f.api.selectDate(date);
  get(f, f.requests.length - 1).resolve(loaded());
  await settle();
  assert.equal(f.api.getState().canSave, true);
}

test("Vue mounts once, date change loads GET, and rows and status reflect the loaded record", async () => {
  const f = fixture();
  assert.equal(f.api.mounted, true);
  assert.equal(typeof f.component.beforeUnmount, "function");
  assert.equal(f.api.getState().canSave, false);
  f.methods.onDateChange({ target: { value: "2026-09-18" } });
  assert.match(get(f, 0).url, /\/api\/business-days\/2026-09-18\/supplements$/);
  assert.equal(f.api.getState().loading, true);
  assert.equal(f.component.computed.canSave(), false);
  assert.match(f.component.computed.nonOilStatus(), /正在读取/);
  get(f, 0).resolve(loaded());
  await settle();
  assert.equal(f.api.getState().loadedDate, "2026-09-18");
  assert.equal(f.api.getState().revisions.non_oil, 2);
  assert.equal(f.api.getState().nonOil.cash_amount, 91.5);
  assert.equal(f.api.getState().priceDetailRows, 1);
  assert.match(f.component.computed.priceDetailStatus(), /已保存 1 条/);
  f.methods.addRow();
  assert.equal(f.api.getState().priceDetailRows, 2);
  assert.equal(f.state.priceDetail.rows[1].oil, "92#");
  f.methods.removeRow(0);
  assert.equal(f.api.getState().priceDetailRows, 1);
});

test("startup GET before station settings cannot commit into the resolved station without resetForStation", async () => {
  for (const settingsFirst of [false, true]) {
    const f = fixture({ reset: false });
    f.setStation("");
    f.api.setMainBusinessDate("2026-09-18", true);
    assert.equal(f.requests.length, 1);
    if (!settingsFirst) {
      get(f, 0).resolve(loaded(99, 99));
      await settle();
    }
    assert.equal(f.api.getState().canSave, false, "unknown station cannot enable saving");
    f.setStation("乙站");
    f.api.syncInitialStation("乙站");
    assert.equal(f.requests.length, 2, "resolved station must fetch even when the date string is unchanged");
    assert.equal(f.api.getState().stationKey, "乙站");
    assert.equal(f.api.getState().canSave, false);
    if (settingsFirst) {
      get(f, 0).resolve(loaded(99, 99));
      await settle();
      assert.equal(f.api.getState().loadedDate, "");
      assert.equal(f.api.getState().revisions.non_oil, 0);
    }
    get(f, 1).resolve(loaded(8, 9));
    await settle();
    assert.equal(f.api.getState().loadedDate, "2026-09-18");
    assert.equal(f.api.getState().revisions.non_oil, 8);
    assert.equal(f.api.getState().canSave, true);
  }
});

test("late startup response restarts with the confirmed station even without a station-sync callback", async () => {
  const f = fixture({ reset: false });
  f.setStation("");
  f.api.setMainBusinessDate("2026-09-18", true);
  f.setStation("乙站");
  get(f, 0).resolve(loaded(99, 99));
  await settle();
  assert.equal(f.requests.length, 2);
  assert.equal(f.api.getState().loading, true);
  get(f, 1).resolve(loaded(8, 9));
  await settle();
  assert.equal(f.api.getState().loadedDate, "2026-09-18");
  assert.equal(f.api.getState().revisions.non_oil, 8);
  assert.equal(f.api.getState().canSave, true);
});

test("late GET success or failure after a date change cannot replace the newer date", async () => {
  for (const rejectOld of [false, true]) {
    const f = fixture();
    f.api.selectDate("2026-09-17");
    f.api.selectDate("2026-09-18");
    assert.equal(get(f, 0).options.signal.aborted, true);
    get(f, 1).resolve(loaded(8, 9));
    await settle();
    if (rejectOld) get(f, 0).reject(new Error("旧日读取失败"));
    else get(f, 0).resolve(loaded(1, 1));
    await settle();
    assert.equal(f.api.getState().selectedDate, "2026-09-18");
    assert.equal(f.api.getState().loadedDate, "2026-09-18");
    assert.equal(f.api.getState().revisions.non_oil, 8);
    assert.equal(f.api.getState().loadError, "");
    assert.equal(f.api.getState().canSave, true);
  }
});

test("GET failure clears previous date data and blocks saves until retry succeeds", async () => {
  const f = fixture();
  await open(f);
  f.api.selectDate("2026-09-19");
  assert.equal(f.api.getState().canSave, false);
  get(f, 1).reject(new Error("读取超时"));
  await settle();
  assert.equal(f.api.getState().loadedDate, "");
  assert.equal(f.api.getState().nonOil.cash_amount, "");
  assert.equal(f.api.getState().revisions.non_oil, 0);
  assert.match(f.api.getState().loadError, /读取超时/);
  assert.match(f.component.computed.nonOilStatus(), /读取超时/);
  f.methods.saveNonOil();
  assert.equal(f.requests.length, 2);
  f.api.refreshCurrent();
  get(f, 2).resolve(loaded());
  await settle();
  assert.equal(f.api.getState().canSave, true);
  assert.equal(f.api.getState().loadError, "");
});

test("saves are disabled without a loaded matching date, including cleared date and pending GET", async () => {
  const f = fixture();
  f.methods.saveNonOil();
  f.methods.savePriceDetail();
  assert.equal(f.requests.length, 0);
  f.api.selectDate("2026-09-18");
  f.methods.saveNonOil();
  assert.equal(f.requests.length, 1);
  f.api.selectDate("");
  assert.equal(get(f, 0).options.signal.aborted, true);
  get(f, 0).resolve(loaded());
  await settle();
  assert.equal(f.api.getState().selectedDate, "");
  assert.equal(f.api.getState().loadedDate, "");
  assert.equal(f.api.getState().canSave, false);
  f.methods.savePriceDetail();
  assert.equal(f.requests.length, 1);
});

test("station reset invalidates late GET and clears data before a new station loads", async () => {
  for (const rejectOld of [false, true]) {
    const f = fixture();
    f.api.selectDate("2026-09-17");
    f.setStation("乙站");
    f.api.resetForStation("乙站");
    assert.equal(get(f, 0).options.signal.aborted, true);
    assert.equal(f.api.getState().stationKey, "乙站");
    assert.equal(f.api.getState().selectedDate, "");
    f.api.setMainBusinessDate("2026-09-18", true);
    get(f, 1).resolve(loaded(8, 9));
    await settle();
    if (rejectOld) get(f, 0).reject(new Error("旧站错误"));
    else get(f, 0).resolve(loaded(1, 1));
    await settle();
    assert.equal(f.api.getState().loadedDate, "2026-09-18");
    assert.equal(f.api.getState().revisions.non_oil, 8);
    assert.equal(f.api.getState().loadError, "");
    assert.equal(f.api.getState().canSave, true);
  }
});

test("old station GET cannot populate the new station when both select the same date", async () => {
  const f = fixture();
  f.api.selectDate("2026-09-18");
  f.setStation("乙站");
  f.api.resetForStation("乙站");
  f.api.setMainBusinessDate("2026-09-18", false);
  assert.equal(f.requests.length, 2, "same business-day string after a station switch must reload the new station");
  get(f, 0).resolve(loaded(99, 99));
  await settle();
  assert.equal(f.api.getState().loadedDate, "");
  assert.equal(f.api.getState().revisions.non_oil, 0);
  assert.equal(f.api.getState().canSave, false);
  get(f, 1).resolve(loaded(8, 9));
  await settle();
  assert.equal(f.api.getState().revisions.non_oil, 8);
});

test("main-date change and clear invalidate prior GET; same-day refresh respects a historical selection", async () => {
  const f = fixture();
  f.api.setMainBusinessDate("2026-09-18", true);
  f.api.setMainBusinessDate("", true);
  get(f, 0).resolve(loaded());
  await settle();
  assert.equal(f.api.getState().loadedDate, "");
  assert.equal(f.api.getState().canSave, false);
  await open(f, "2026-09-16");
  f.api.setMainBusinessDate("2026-09-18", false);
  assert.equal(f.requests.length, 2);
  assert.equal(f.api.getState().selectedDate, "2026-09-16");
  f.api.setMainBusinessDate("2026-09-18", true);
  assert.equal(f.api.getState().selectedDate, "2026-09-18");
  assert.equal(f.api.getState().canSave, false);
  get(f, 2).resolve(loaded());
  await settle();
  assert.equal(f.api.getState().canSave, true);
  f.api.setMainBusinessDate("2026-09-18", false);
  assert.equal(f.requests.length, 4);
  assert.equal(f.api.getState().canSave, false);
  get(f, 3).resolve(loaded(4, 5));
  await settle();
  assert.equal(f.api.getState().revisions.non_oil, 4);
  f.state.nonOil.cash_amount = "51";
  f.methods.edited({ target: { id: "non-oil-cash-amount" } });
  f.api.setMainBusinessDate("2026-09-18", false);
  assert.equal(f.requests.length, 4);
  assert.equal(f.api.getState().nonOil.cash_amount, "51");
  assert.equal(f.api.getState().dirty, true);
});

test("historical GET in flight survives an unrelated same-main-day refresh", async () => {
  const f = fixture();
  f.api.setMainBusinessDate("2026-09-18", true);
  get(f, 0).resolve(loaded());
  await settle();
  f.api.selectDate("2026-09-16");
  f.api.setMainBusinessDate("2026-09-18", false);
  assert.equal(f.requests.length, 2);
  assert.equal(get(f, 1).options.signal.aborted, false);
  assert.equal(f.api.getState().loading, true);
  get(f, 1).resolve(loaded(7, 9));
  await settle();
  assert.equal(f.api.getState().selectedDate, "2026-09-16");
  assert.equal(f.api.getState().loadedDate, "2026-09-16");
  assert.equal(f.api.getState().revisions.non_oil, 7);
  assert.equal(f.api.getState().loading, false);
});

test("duplicate saves are ignored during PUT; successful response updates revision and invokes hook once", async () => {
  const f = fixture();
  await open(f);
  const saved = [];
  f.api.setOnSaved((date) => saved.push(date));
  f.state.nonOil.cash_amount = "42.50";
  f.state.nonOil.recorded_by = "  王五  ";
  f.state.nonOil.reason = "  票据  ";
  f.methods.saveNonOil();
  f.methods.saveNonOil();
  f.methods.savePriceDetail();
  assert.equal(f.requests.length, 2);
  const put = get(f, 1);
  assert.equal(put.options.method, "PUT");
  assert.match(put.url, /\/2026-09-18\/supplements\/non_oil$/);
  assert.equal(JSON.parse(put.options.body).expected_revision, 2);
  assert.equal(JSON.parse(put.options.body).data.cash_amount, 42.5);
  assert.equal(JSON.parse(put.options.body).recorded_by, "王五");
  assert.equal(f.api.getState().saving, true);
  assert.equal(f.api.getState().canSave, false);
  put.resolve({ supplement: loaded(3).supplements.non_oil });
  await settle();
  assert.equal(f.api.getState().saving, false);
  assert.equal(f.api.getState().revisions.non_oil, 3);
  assert.equal(saved.length, 1);
  assert.equal(saved[0], "2026-09-18");
  assert.equal(f.toasts.length, 1);
});

test("price-detail PUT serializes rows and 409 retains revision and allows a retry", async () => {
  const f = fixture();
  await open(f);
  f.methods.savePriceDetail();
  const put = get(f, 1);
  assert.equal(JSON.parse(put.options.body).expected_revision, 3);
  assert.equal(JSON.parse(put.options.body).data.rows[0].unit_price, 7.5);
  put.reject(new Error("409 修订冲突"));
  await settle();
  assert.equal(f.api.getState().revisions.price_detail, 3);
  assert.equal(f.api.getState().saving, false);
  assert.equal(f.api.getState().canSave, true);
  assert.match(f.toasts.at(-1), /409 修订冲突/);
  assert.match(f.api.getState().saveError, /409 修订冲突/);
  f.methods.retry();
  assert.equal(f.requests.length, 3);
  get(f, 2).resolve(loaded(2, 4));
  await settle();
  assert.equal(f.api.getState().saveError, "");
  f.methods.savePriceDetail();
  assert.equal(JSON.parse(get(f, 3).options.body).expected_revision, 4);
  get(f, 3).resolve({ supplement: loaded(2, 5).supplements.price_detail });
  await settle();
  assert.equal(f.api.getState().revisions.price_detail, 5);
});

test("dirty internal date selection can cancel, discard or save before leaving", async () => {
  for (const action of ["cancel", "discard", "save"]) {
    const f = fixture();
    await open(f);
    f.state.nonOil.cash_amount = "42";
    f.methods.edited({ target: { id: "non-oil-cash-amount" } });
    assert.equal(f.api.getState().dirty, true);
    f.decisions.push(action);
    const input = { value: "2026-09-19" };
    f.methods.onDateChange({ target: input });
    await settle();
    if (action === "cancel") {
      assert.equal(f.requests.length, 1);
      assert.equal(f.api.getState().selectedDate, "2026-09-18");
      assert.equal(input.value, "2026-09-18", "cancel restores the visible date picker");
      assert.equal(f.api.getState().nonOil.cash_amount, "42");
      assert.equal(f.api.getState().dirty, true);
    } else {
      if (action === "save") {
        assert.equal(get(f, 1).options.method, "PUT", "save must finish before loading another date");
        assert.equal(f.api.getState().selectedDate, "2026-09-18");
        get(f, 1).resolve({ supplement: loaded(3).supplements.non_oil });
        await settle();
      }
      const next = get(f, f.requests.length - 1);
      assert.match(next.url, /2026-09-19\/supplements$/);
      next.resolve(loaded(8, 9));
      await settle();
      assert.equal(f.api.getState().selectedDate, "2026-09-19");
      assert.equal(f.api.getState().nonOil.cash_amount, 91.5);
      assert.equal(f.api.getState().dirty, false);
    }
  }
});

test("saving blocks internal date selection and main-day refresh; station and day guard stale PUT", async () => {
  const f = fixture();
  await open(f);
  f.methods.saveNonOil();
  assert.equal(f.api.getState().saving, true);
  const input = { value: "2026-09-19" };
  f.methods.onDateChange({ target: input });
  f.api.selectDate("2026-09-19");
  assert.equal(await f.listeners.get("draftGuard")(), false, "global day/station navigation must stop while saving");
  assert.equal(f.requests.length, 2);
  assert.equal(f.api.getState().selectedDate, "2026-09-18");
  assert.equal(input.value, "2026-09-18");
  get(f, 1).resolve({ supplement: loaded(3).supplements.non_oil });
  await settle();
  assert.equal(f.api.getState().revisions.non_oil, 3);
  f.api.selectDate("2026-09-19");
  get(f, 2).resolve(loaded(8, 9));
  await settle();
  f.methods.saveNonOil();
  f.setStation("乙站");
  f.api.resetForStation("乙站");
  f.api.setMainBusinessDate("2026-09-19", true);
  get(f, 4).resolve(loaded(1, 1));
  await settle();
  get(f, 3).resolve({ supplement: loaded(99).supplements.non_oil });
  await settle();
  assert.equal(f.api.getState().stationKey, "乙站");
  assert.equal(f.api.getState().revisions.non_oil, 1);
});

test("beforeunload warns only on unsaved changes, not merely a pending save", async () => {
  const f = fixture();
  await open(f);
  const beforeUnload = f.listeners.get("beforeunload");
  assert.equal(typeof beforeUnload, "function");
  const fire = () => {
    let prevented = false;
    const event = { preventDefault() { prevented = true; }, returnValue: undefined };
    beforeUnload(event);
    return { prevented, returnValue: event.returnValue };
  };
  assert.equal(fire().prevented, false);
  f.state.nonOil.cash_amount = "42";
  f.methods.edited({ target: { id: "non-oil-cash-amount" } });
  assert.equal(fire().prevented, true);
  f.methods.saveNonOil();
  get(f, 1).resolve({ supplement: loaded(3).supplements.non_oil });
  await settle();
  assert.equal(fire().prevented, false);
});

test("409 preserves local edits until explicit recovery and rejected onSaved hook surfaces warning", async () => {
  const f = fixture();
  await open(f);
  f.state.nonOil.cash_amount = "42";
  f.methods.edited({ target: { id: "non-oil-cash-amount" } });
  f.methods.saveNonOil();
  get(f, 1).reject(new Error("409 修订冲突"));
  await settle();
  assert.equal(f.api.getState().dirty, true);
  assert.equal(f.api.getState().nonOil.cash_amount, "42");
  assert.equal(f.api.getState().revisions.non_oil, 2);
  assert.match(f.api.getState().saveError, /409/);
  f.api.refreshCurrent();
  get(f, 2).resolve(loaded(4, 5));
  await settle();
  assert.equal(f.api.getState().dirty, false);
  assert.equal(f.api.getState().revisions.non_oil, 4);
  f.api.setOnSaved(() => Promise.reject(new Error("刷新失败")));
  f.methods.saveNonOil();
  get(f, 3).resolve({ supplement: loaded(5).supplements.non_oil });
  await settle();
  assert.equal(f.api.getState().revisions.non_oil, 5);
  assert.match(f.toasts.at(-1), /刷新失败/);
});

test("app.js saved-hook propagates a rejected dashboard refresh to the editor", async () => {
  const f = fixture();
  await open(f);
  const start = appSource.indexOf('if (window.PetrolSupplementEditor && typeof window.PetrolSupplementEditor.setOnSaved');
  const end = appSource.indexOf('\ncheckHealth();', start);
  assert.ok(start > 0 && end > start);
  vm.runInContext(`const activeBusinessDate = "2026-09-18"; async function loadDashboardDay() { throw new Error("实际刷新拒绝"); }\n${appSource.slice(start, end)}`, f.context);
  f.methods.saveNonOil();
  get(f, 1).resolve({ supplement: loaded(3).supplements.non_oil });
  await settle();
  assert.match(f.toasts.at(-1), /补录已保存，但工作区刷新失败：实际刷新拒绝/);
});

test("global discard clears dirty without reloading the old date, even if such a GET would fail", async () => {
  const f = fixture();
  await open(f);
  f.state.nonOil.cash_amount = "42";
  f.methods.edited({ target: { id: "non-oil-cash-amount" } });
  f.decisions.push("discard");
  const guard = f.listeners.get("draftGuard");
  const allowed = guard();
  assert.equal(await allowed, true, "discard must allow navigation without another GET");
  assert.equal(f.requests.length, 1, "global discard must not reload the abandoned date");
  assert.equal(f.api.getState().dirty, false);
  assert.equal(f.api.getState().loadedDate, "");
  assert.equal(f.api.getState().canSave, false);
  assert.equal(f.api.getState().nonOil.cash_amount, "");
});

test("failed station switch after discard refreshes the original supplement context", async () => {
  const f = fixture();
  await open(f);
  f.state.nonOil.cash_amount = "42";
  f.methods.edited({ target: { id: "non-oil-cash-amount" } });
  f.decisions.push("discard");
  const guard = f.listeners.get("draftGuard");
  assert.equal(await guard(), true);
  assert.equal(f.api.getState().loadedDate, "");
  assert.equal(f.api.getState().canSave, false);

  const stationSelect = { value: "甲站", disabled: false };
  const stationStatuses = [];
  const stationRequests = [];
  f.context.__editorGuard = guard;
  f.context.__stationSelect = stationSelect;
  f.context.__stationStatuses = stationStatuses;
  f.context.__stationRequests = stationRequests;
  const switchCode = appSource.slice(
    appSource.indexOf("async function switchActiveStation(name)"),
    appSource.indexOf("function escapeAttribute(value"),
  );
  const switching = vm.runInContext(`
    let stationSettings = { active_station: "甲站", stations: ["甲站", "乙站"] };
    let stationSettingsDirty = false;
    let stationSettingsSaving = false;
    let rebuildBusinessDaysBusy = false;
    let stationSwitchInFlight = false;
    let stationSwitchTarget = "";
    let stationSwitchIntentEpoch = 0;
    let stationSwitchEpoch = 0;
    function el(id) { return id === "station-select" ? __stationSelect : null; }
    function updateGlobalNav(patch) {
      if (Object.prototype.hasOwnProperty.call(patch, "activeStation")) __stationSelect.value = patch.activeStation;
      return true;
    }
    function setStationSwitchStatus(type, text) { __stationStatuses.push({ type, text }); }
    async function guardPreviewNavigation() { return __editorGuard(); }
    function invalidateTodayPriceDetailResolution() {}
    async function prepareStationDashboard() { return { days: [], payload: null }; }
    async function fetchJson(url, options = {}) {
      __stationRequests.push({ url, method: options.method || "GET" });
      if (options.method === "PUT") throw new Error("保存失败");
      return { settings: stationSettings };
    }
    ${switchCode}
    switchActiveStation("乙站")
  `, f.context);
  await switching;
  assert.deepEqual(stationRequests.map((request) => ({ url: request.url, method: request.method })), [
    { url: "/api/settings/station", method: "GET" },
    { url: "/api/settings/active-station", method: "PUT" },
  ]);
  assert.equal(stationSelect.value, "甲站");
  assert.equal(stationSelect.disabled, false);
  assert.equal(f.requests.length, 2, "failed switch must refresh the supplement editor");
  assert.match(get(f, 1).url, /\/api\/business-days\/2026-09-18\/supplements$/);
  assert.equal(f.api.getState().loading, true);
  get(f, 1).resolve(loaded(4, 5));
  await settle();
  assert.equal(f.api.getState().loadedDate, "2026-09-18");
  assert.equal(f.api.getState().revisions.non_oil, 4);
  assert.equal(f.api.getState().canSave, true);
  assert.equal(f.api.getState().dirty, false);
});
