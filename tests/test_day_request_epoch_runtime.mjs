import assert from "node:assert/strict";
import { readFileSync } from "./frontend-fixture-source.mjs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");

function section(start, end) {
  const from = source.indexOf(start);
  const to = source.indexOf(end, from + start.length);
  assert.ok(from >= 0 && to > from, `app.js must contain ${start} before ${end}`);
  return source.slice(from, to);
}

const selectCode = section("async function selectPreviewBusinessDate", "async function showView");
const dayCode = section("async function loadDashboardDay", "function renderDashboardPayload");
const shiftCode = section("async function loadShiftForBusinessDay", "function renderReconciliation");

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

const settle = () => new Promise((resolve) => setImmediate(resolve));

function harness() {
  const requests = [];
  const renders = [];
  const navPatches = [];
  const events = [];
  const toasts = [];
  const pending = new Map();
  const select = { value: "" };
  const context = vm.createContext({
    window: {
      PetrolSupplementEditor: { guardNavigation: () => true },
      dispatchEvent: (event) => events.push(event),
    },
    CustomEvent: class CustomEvent {
      constructor(type, options) { this.type = type; this.detail = options?.detail; }
    },
    el: () => select,
    updateGlobalNav: (patch) => { navPatches.push(patch); return true; },
    guardPreviewNavigation: async () => true,
    invalidateTodayPriceDetailResolution: () => {},
    renderDashboardPayload: (payload) => {
      renders.push(payload.business_date);
      context.activeBusinessDate = payload.business_date;
    },
    renderShiftReportPanel: () => {},
    showToast: (kind, message) => toasts.push({ kind, message }),
    toastError: (prefix, error) => toasts.push({ kind: "error", message: `${prefix}${error.message}` }),
    fetchJson: (url) => {
      const request = deferred();
      requests.push({ url, ...request });
      pending.set(url, request);
      return request.promise;
    },
  });
  vm.runInContext(`
    let activeBusinessDate = null;
    let stationSwitchEpoch = 0;
    let dayRequestEpoch = 0;
    function beginDayRequestEpoch() { dayRequestEpoch += 1; return dayRequestEpoch; }
    ${selectCode}
    ${dayCode}
    ${shiftCode}
  `, context, { filename: "app.js" });
  return { context, requests, renders, navPatches, events, toasts, pending };
}

function run(context, script) {
  return vm.runInContext(script, context);
}

async function finishNewestDay(h, date) {
  const main = h.pending.get(`/api/business-days/${date}?include_analytics=false`);
  assert.ok(main, `expected main request for ${date}`);
  main.resolve({ business_date: date, upload_id: `upload-${date}` });
  await settle();
  const shift = h.pending.get(`/api/shifts/${date}`);
  assert.ok(shift, `expected shift request for ${date}`);
  shift.resolve({ business_date: date, tank_rows: [] });
}

test("late main day success or failure cannot replace the newer selected day", async () => {
  for (const rejectOld of [false, true]) {
    const h = harness();
    const first = run(h.context, 'selectPreviewBusinessDate("2026-09-18")');
    const second = run(h.context, 'selectPreviewBusinessDate("2026-09-19")');
    await settle();
    await finishNewestDay(h, "2026-09-19");
    assert.equal(await second, true);
    assert.deepEqual(h.events.map((event) => event.detail.businessDate), ["2026-09-19"]);

    const old = h.pending.get("/api/business-days/2026-09-18?include_analytics=false");
    assert.ok(old, "expected in-flight request for the older day");
    if (rejectOld) old.reject(new Error("旧日读取失败"));
    else old.resolve({ business_date: "2026-09-18", upload_id: "upload-old" });
    assert.equal(await first, false);
    await settle();
    assert.deepEqual(h.events.map((event) => event.detail.businessDate), ["2026-09-19"], "old main response must not publish a day change or start subrequests");
    assert.equal(h.toasts.length, 0);
    assert.equal(h.requests.filter((request) => request.url.includes("2026-09-18")).length, 1, "stale failure must not reload the older day");
  }
});

test("late shift subrequest success or failure cannot write into the newer selected day", async () => {
  for (const rejectOld of [false, true]) {
    const h = harness();
    const first = run(h.context, 'selectPreviewBusinessDate("2026-09-18")');
    await settle();
    h.pending.get("/api/business-days/2026-09-18?include_analytics=false")
      .resolve({ business_date: "2026-09-18", upload_id: "upload-old" });
    await settle();
    assert.ok(h.pending.get("/api/shifts/2026-09-18"), "older shift subrequest is in flight");

    const second = run(h.context, 'selectPreviewBusinessDate("2026-09-19")');
    await settle();
    await finishNewestDay(h, "2026-09-19");
    assert.equal(await second, true);
    assert.deepEqual(h.events.map((event) => event.detail.businessDate), ["2026-09-19"], "the older day must not publish before its child request finishes");

    const oldShift = h.pending.get("/api/shifts/2026-09-18");
    if (rejectOld) oldShift.reject(new Error("旧日班报读取失败"));
    else oldShift.resolve({ business_date: "2026-09-18", tank_rows: [] });
    assert.equal(await first, false);
    await settle();
    assert.deepEqual(h.events.map((event) => event.detail.businessDate), ["2026-09-19"], "old shift response must not publish or overwrite the newer day");
    assert.equal(h.toasts.length, 0);
  }
});
