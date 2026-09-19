import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");

function section(start, end) {
  const from = source.indexOf(start);
  const to = source.indexOf(end, from + start.length);
  assert.ok(from >= 0 && to > from, `app.js must contain ${start} before ${end}`);
  return source.slice(from, to);
}

const revisionCode = section("const returnOilRevision =", "let latestSummary =");
const dashboardCode = section("function renderDashboardPayload(payload) {", "function formatNumber(value) {");
const saveCode = section("async function saveReturnOilSupplement() {", "async function persistShiftDraft() {");

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

function harness() {
  const requests = [];
  const reloads = [];
  const toasts = [];
  const operations = [];
  const editor = { date: "", revision: 0, calls: [], setMainBusinessDate(date, changed) {
    this.calls.push({ date, changed });
    if (changed) this.date = date;
  } };
  const fields = new Map(Object.entries({
    "return-oil-save-feedback": { className: "", textContent: "" },
    "save-return-oil-supplement": { disabled: false },
    "return-oil-92": { value: "12.5" },
    "return-oil-95": { value: "" },
    "return-oil-0": { value: "0" },
    "shift-cash-actual": { value: "99" },
    "shift-handover-person": { value: "  交班员  " },
    "shift-handover-note": { value: "  备注  " },
    "return-oil-recorded-by": { value: "  记录员  " },
  }));
  let station = "A";
  const window = {
    PetrolAppBridge: { getStationName: () => station },
    PetrolSupplementEditor: editor,
    PetrolStationAPI: { request(url, options) {
      const pending = deferred();
      requests.push({ station, url, options, body: JSON.parse(options.body), ...pending });
      return pending.promise;
    } },
  };
  const context = vm.createContext({
    window,
    document: { getElementById: (id) => fields.get(id) || null },
    el: (id) => fields.get(id) || null,
    nullableNumber: (value) => value === "" || value == null ? null : Number(value),
    showToast: (...args) => toasts.push(args),
    logOperation: (...args) => operations.push(args),
    loadDashboardDay: async (date) => { reloads.push(date); },
    renderShiftReportPanel: () => {},
    renderTodayWorkspace: () => {},
    setMessage: () => {},
    updateGlobalNav: () => {},
  });
  vm.runInContext(`let uploadId = null; let activeBusinessDate = null;
    let latestSummary = null; let latestBusinessDayPayload = null;
    ${revisionCode}\n${dashboardCode}\n${saveCode}`, context, { filename: "app.js" });
  const state = () => JSON.parse(vm.runInContext("JSON.stringify({ ...returnOilRevision, activeBusinessDate })", context));
  const render = (date, revision) => {
    context.payload = date ? { business_date: date, upload_id: "upload", summary: {}, supplements: { return_oil: { revision } } } : null;
    vm.runInContext("renderDashboardPayload(payload)", context);
  };
  return {
    requests, reloads, toasts, operations, editor, fields, state, render,
    save: () => vm.runInContext("saveReturnOilSupplement()", context),
    setStation: (name) => { station = name; },
    feedback: () => fields.get("return-oil-save-feedback"),
    button: () => fields.get("save-return-oil-supplement"),
  };
}

const dayA = "2026-09-18";
const dayB = "2026-09-19";

function assertPut(request, station, date, revision) {
  assert.equal(request.station, station);
  assert.equal(request.url, `/api/business-days/${date}/supplements/return_oil`);
  assert.equal(request.options.method, "PUT");
  assert.equal(request.body.expected_revision, revision);
  assert.deepEqual(JSON.parse(JSON.stringify(request.body.data.rows)), [
    { oil: "92#", liters: 12.5 }, { oil: "0#", liters: 0 },
  ]);
  assert.equal(request.body.data.cash_actual, 99);
  assert.equal(request.body.data.handover_person, "交班员");
  assert.equal(request.body.data.note, "备注");
  assert.equal(request.body.recorded_by, "记录员");
}

test("historical supplement editor cannot overwrite main-day return-oil revision", async () => {
  const app = harness();
  app.render(dayA, 4);
  app.editor.date = "2026-09-01";
  app.editor.revision = 91;
  app.render(dayA, 5);
  assert.equal(app.editor.date, "2026-09-01", "same-day dashboard refresh retains historical editor date");
  assert.equal(app.state().revision, 5);
  const save = app.save();
  assertPut(app.requests[0], "A", dayA, 5);
  app.requests[0].resolve({ supplement: { revision: 6 } });
  await save;
  assert.equal(app.state().revision, 6);
  assert.deepEqual(app.reloads, [dayA]);
  assert.equal(app.feedback().textContent, "已保存");
});

test("pending PUT cannot contaminate a different main day, including A→B→A", async () => {
  const app = harness();
  app.render(dayA, 3);
  const oldSave = app.save();
  assertPut(app.requests[0], "A", dayA, 3);
  app.render(dayB, 8);
  assert.equal(app.state().saving, false);
  assert.equal(app.button().disabled, false);
  app.render(dayA, 12);
  const newSave = app.save();
  assertPut(app.requests[1], "A", dayA, 12);
  app.requests[0].resolve({ supplement: { revision: 90 } });
  await oldSave;
  assert.equal(app.state().revision, 12);
  assert.equal(app.state().saving, true, "late old save must not unlock newer save");
  assert.equal(app.button().disabled, true);
  assert.deepEqual(app.reloads, []);
  assert.deepEqual(app.toasts, []);
  app.requests[1].resolve({ supplement: { revision: 13 } });
  await newSave;
  assert.equal(app.state().revision, 13);
  assert.deepEqual(app.reloads, [dayA]);
  assert.equal(app.button().disabled, false);
});

test("pending PUT from station A cannot change station B or A after switching back", async () => {
  const app = harness();
  app.render(dayA, 2);
  const oldSave = app.save();
  app.setStation("B");
  app.render(dayA, 7);
  assert.equal(app.state().revision, 7);
  assert.equal(app.state().saving, false);
  const bSave = app.save();
  assertPut(app.requests[1], "B", dayA, 7);
  app.requests[0].resolve({ supplement: { revision: 99 } });
  await oldSave;
  assert.equal(app.state().revision, 7);
  assert.equal(app.state().saving, true, "A's response cannot unlock B's pending save");
  assert.equal(app.button().disabled, true);
  assert.deepEqual(app.reloads, []);
  assert.deepEqual(app.toasts, []);
  app.requests[1].resolve({ supplement: { revision: 8 } });
  await bSave;
  app.setStation("A");
  app.render(dayA, 15);
  assert.equal(app.state().revision, 15);
  assert.equal(app.state().station, "A");
  assert.deepEqual(app.reloads, [dayA]);
  assert.equal(app.toasts.length, 1);
  const newSave = app.save();
  assertPut(app.requests[2], "A", dayA, 15);
  app.requests[2].resolve({ supplement: { revision: 16 } });
  await newSave;
});

test("station A→B→A does not accept the first A PUT response", async () => {
  const app = harness();
  app.render(dayA, 2);
  const oldSave = app.save();
  app.setStation("B");
  app.render(dayA, 7);
  app.setStation("A");
  app.render(dayA, 15);
  const newSave = app.save();
  assertPut(app.requests[1], "A", dayA, 15);
  app.requests[0].resolve({ supplement: { revision: 99 } });
  await oldSave;
  assert.equal(app.state().revision, 15);
  assert.equal(app.state().saving, true);
  assert.equal(app.button().disabled, true);
  assert.deepEqual(app.reloads, []);
  assert.deepEqual(app.toasts, []);
  app.requests[1].resolve({ supplement: { revision: 16 } });
  await newSave;
  assert.equal(app.state().revision, 16);
  assert.deepEqual(app.reloads, [dayA]);
});

test("same-day refresh cannot unlock or replace revision while PUT is pending; duplicate save is ignored", async () => {
  const app = harness();
  app.render(dayA, 5);
  const save = app.save();
  const generation = app.state().generation;
  app.render(dayA, 99);
  assert.equal(app.state().revision, 5);
  assert.equal(app.state().generation, generation);
  assert.equal(app.state().saving, true);
  assert.equal(app.button().disabled, true);
  await app.save();
  assert.equal(app.requests.length, 1);
  assertPut(app.requests[0], "A", dayA, 5);
  app.requests[0].resolve({ supplement: { revision: 6 } });
  await save;
  assert.equal(app.state().revision, 6);
  assert.equal(app.state().saving, false);
  assert.equal(app.button().disabled, false);
  assert.equal(app.toasts.length, 1);
  assert.equal(app.operations.length, 1);
});

test("409 conflict shows server message, keeps revision, unlocks retry after fresh dashboard revision", async () => {
  const app = harness();
  app.render(dayA, 5);
  const save = app.save();
  const conflict = Object.assign(new Error("记录已被其他会话修改"), { status: 409 });
  app.requests[0].reject(conflict);
  await save;
  assert.equal(app.feedback().className, "tank-save-feedback error");
  assert.match(app.feedback().textContent, /记录已被其他会话修改/);
  assert.equal(app.state().revision, 5);
  assert.equal(app.state().saving, false);
  assert.equal(app.button().disabled, false);
  assert.deepEqual(app.reloads, []);
  assert.deepEqual(app.toasts, []);
  app.render(dayA, 6);
  const retry = app.save();
  assertPut(app.requests[1], "A", dayA, 6);
  app.requests[1].resolve({ supplement: { revision: 7 } });
  await retry;
  assert.equal(app.state().revision, 7);
});
