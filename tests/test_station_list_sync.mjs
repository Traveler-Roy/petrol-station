import assert from "node:assert/strict";
import { readFileSync } from "./frontend-fixture-source.mjs";
import vm from "node:vm";

const source = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");
const start = source.indexOf("async function loadStationList()");
const end = source.indexOf("\nasync function addStation()", start);
assert.ok(start >= 0 && end > start, "station-list loader must be present in the served app.js");

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

const responses = [deferred(), deferred()];
const requests = [...responses];
const rendered = [];
const context = vm.createContext({
  stationListRequestEpoch: 0,
  stationSettings: { active_station: "站点 A" },
  fetchJson: () => requests.shift().promise,
  el: () => ({}),
  renderStationManagement: (rows) => rendered.push(JSON.parse(JSON.stringify(rows))),
  setStationManageStatus: () => {},
});
vm.runInContext(source.slice(start, end), context);

const oldRequest = vm.runInContext("loadStationList()", context);
context.stationSettings.active_station = "站点 B";
const newRequest = vm.runInContext("loadStationList()", context);

responses[1].resolve({
  stations: [
    { station_name: "站点 A", active: true },
    { station_name: "站点 B", active: false },
  ],
});
assert.equal(await newRequest, true);

responses[0].resolve({
  stations: [
    { station_name: "站点 A", active: true },
    { station_name: "站点 B", active: false },
  ],
});
assert.equal(await oldRequest, false);

const activeStations = rendered[rendered.length - 1].filter((row) => row.active).map((row) => row.station_name);
assert.deepEqual(activeStations, ["站点 B"]);
assert.equal(rendered.length, 1, "late response from the older list request must not render");

const logStart = source.indexOf("function operationLogTitle(");
const logEnd = source.indexOf("\nfunction shiftReportDeletionStatus(", logStart);
assert.ok(logStart >= 0 && logEnd > logStart, "station audit log formatter must be present in app.js");
vm.runInContext(source.slice(logStart, logEnd), context);
const title = vm.runInContext('operationLogTitle("station_settings_saved")', context);
const detail = vm.runInContext(
  `operationLogDetail({detail: ${JSON.stringify(JSON.stringify({
    schema: "station-settings-audit/v1",
    station: "站点 B",
    changes: {
      business_day_boundary: {before: "08:00", after: "07:30"},
      "payment_mapping.微信": {before: "易宝收款", after: "微信收款"},
    },
  }))}})`,
  context,
);
assert.equal(title, "修改站点业务配置");
assert.match(detail, /业务日切点：08:00 → 07:30/);
assert.match(detail, /支付渠道映射「微信」：易宝收款 → 微信收款/);

const switchStart = source.indexOf("async function switchActiveStation(");
const switchEnd = source.indexOf("\nfunction escapeAttribute(", switchStart);
assert.ok(switchStart >= 0 && switchEnd > switchStart, "station switch handler must be present in app.js");
const guardResponses = [deferred(), deferred()];
const guards = [...guardResponses];
const putTargets = [];
let renderedSettings = null;
let serverSettings = {
  active_station: "站点 A",
  stations: ["站点 A", "站点 B", "站点 C"],
};
const navState = {};
const switchContext = vm.createContext({
  stationSettings: { ...serverSettings },
  stationSettingsSaving: false,
  rebuildBusinessDaysBusy: false,
  stationSettingsDirty: false,
  stationSettingsLoadEpoch: 0,
  stationSwitchIntentEpoch: 0,
  stationSwitchEpoch: 0,
  activeBusinessDate: "2026-09-24",
  stationSwitchInFlight: false,
  stationSwitchTarget: "",
  guardPreviewNavigation: () => guards.shift().promise,
  updateGlobalNav: (patch) => Object.assign(navState, patch),
  setStationSwitchStatus: (type, text) => Object.assign(navState, { switchStatusType: type, switchStatusText: text }),
  showToast: () => {},
  invalidateTodayPriceDetailResolution: () => {},
  fetchJson: (url, options = {}) => {
    if (options.method === "PUT") {
      const target = JSON.parse(options.body).name;
      putTargets.push(target);
      serverSettings = { ...serverSettings, active_station: target };
      return Promise.resolve({ settings: { ...serverSettings } });
    }
    return Promise.resolve({ settings: { ...serverSettings } });
  },
  renderStationSettings: (settings) => { renderedSettings = JSON.parse(JSON.stringify(settings)); },
  renderStationSwitcher: (settings) => Object.assign(navState, {
    activeStation: settings.active_station,
    stationName: settings.active_station,
  }),
  resetStationScopedUi: () => {},
  loadStationList: async () => true,
  loadOperationLogs: async () => {},
  loadCurrentDashboard: async () => true,
  prepareStationDashboard: async () => ({ days: [], payload: null }),
  analyticsActiveView: () => "",
  loadAnalyticsDashboard: () => {},
  loadCustomerAnalysisView: () => {},
  window: { PetrolSupplementEditor: {}, dispatchEvent: () => {} },
  CustomEvent: class CustomEvent {},
});
vm.runInContext(source.slice(switchStart, switchEnd), switchContext);

switchContext.rebuildBusinessDaysBusy = true;
await vm.runInContext('switchActiveStation("站点 B")', switchContext);
assert.equal(putTargets.length, 0, 'station cannot change while a re-dating write is in progress');
switchContext.rebuildBusinessDaysBusy = false;

const olderSwitch = vm.runInContext('switchActiveStation("站点 B")', switchContext);
const newerSwitch = vm.runInContext('switchActiveStation("站点 C")', switchContext);
guardResponses[1].resolve(true);
await newerSwitch;
guardResponses[0].resolve(true);
await olderSwitch;
assert.deepEqual(putTargets, ["站点 C"], "an older switch intent must not write after a newer selection");
assert.equal(renderedSettings && renderedSettings.active_station, "站点 C", JSON.stringify(navState));

// A target read failure must not persist a preference or replace this tab's station.
switchContext.stationSettings.active_station = '站点 C';
switchContext.guardPreviewNavigation = async () => true;
switchContext.prepareStationDashboard = async () => { throw new Error('target unavailable'); };
const previousWrites = putTargets.length;
await vm.runInContext('switchActiveStation("站点 B")', switchContext);
assert.equal(putTargets.length, previousWrites);
assert.equal(navState.activeStation, '站点 C');
assert.match(navState.switchStatusText, /target unavailable/);

const prepareStart = source.indexOf('async function prepareStationDashboard(');
const prepareEnd = source.indexOf('async function loadCurrentDashboard(', prepareStart);
const preloads = [];
const prepareContext = vm.createContext({ fetchJson: async (url, options) => {
  preloads.push({url, stationName: options.stationName});
  return url === '/api/business-days' ? {days:[{business_date:'2026-09-28'}]} : {business_date:'2026-09-28'};
}});
vm.runInContext(source.slice(prepareStart, prepareEnd), prepareContext);
const prepared = await vm.runInContext('prepareStationDashboard("站点 B")', prepareContext);
assert.equal(prepared.payload.business_date, '2026-09-28');
assert.equal(preloads.length, 2);
assert.ok(preloads.every(request=>request.stationName === '站点 B'));
