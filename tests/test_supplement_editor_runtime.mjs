import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { build } from "esbuild";
import { createServer } from "node:http";
import { networkInterfaces } from "node:os";
import { resolve } from "node:path";
import test from "node:test";

const staticDir = resolve(new URL("../src/petrol_station_app/static", import.meta.url).pathname);
const chrome = process.env.PETROL_CHROMIUM || process.env.CHROMIUM_PATH || "";
const requireBrowser = process.env.PETROL_REQUIRE_BROWSER_TEST === "1";

function firstExternalIpv4() {
  return Object.values(networkInterfaces()).flat().find((entry) => entry && entry.family === "IPv4" && !entry.internal)?.address || "127.0.0.1";
}

const fixture = `<!doctype html><meta charset="utf-8"><title>Supplement editor runtime regression</title>
<div id="app"></div><pre id="regression-result"></pre>
<script>
window.__diagnostics = [];
window.addEventListener('error', event => window.__diagnostics.push('pageerror: ' + event.message));
window.addEventListener('unhandledrejection', event => window.__diagnostics.push('unhandledrejection: ' + event.reason));
['error', 'warn'].forEach(level => {
  const original = console[level];
  console[level] = function() {
    window.__diagnostics.push('console ' + level + ': ' + Array.from(arguments).join(' '));
    original.apply(console, arguments);
  };
});
window.__requests = [];
window.__station = '甲站';
window.PetrolStationAPI = {
  currentStationName: () => window.__station,
  isAbortError: error => error && error.name === 'AbortError',
  request(url, options = {}) {
    let resolve, reject;
    const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
    window.__requests.push({ url, options, resolve, reject });
    return promise;
  },
};
</script>
<script src="/fixture.js"></script>
<script>
setTimeout(async () => {
  const snapshots = {};
  const editor = window.PetrolSupplementEditor;
  const requests = window.__requests;
  const byId = id => document.getElementById(id);
  const settle = () => new Promise(resolve => setTimeout(resolve, 0));
  const changeDate = async date => {
    const input = byId('supplement-business-date');
    input.value = date;
    input.dispatchEvent(new Event('change', { bubbles: true }));
    await settle();
  };
  snapshots.confirmations = [];
  snapshots.decisions = [];
  window.PetrolAppBridge = {
    askUnsaved() { snapshots.confirmations.push('unsaved supplement'); return snapshots.decisions.shift() ?? 'cancel'; },
    registerDraftGuard(guard) { window.__draftGuard = guard; return () => { window.__draftGuard = null; }; },
  };
  window.dispatchEvent(new Event('petrol:app-bridge-ready'));
  const view = () => ({
    date: byId('supplement-business-date').value,
    amount: byId('non-oil-cash-amount').value,
    payment: byId('non-oil-payment-method').value,
    rows: Array.from(document.querySelectorAll('#price-detail-rows .price-detail-row')).map(row =>
      Array.from(row.querySelectorAll('select, input')).map(input => input.value)),
    nonOilStatus: byId('non-oil-supplement-status').textContent.trim(),
    priceStatus: byId('price-detail-supplement-status').textContent.trim(),
    nonOilDisabled: byId('save-non-oil-supplement').disabled,
    priceDisabled: byId('save-price-detail-supplement').disabled,
    state: editor.getState(),
  });
  const loaded = (amount, revision) => ({ supplements: {
    non_oil: { revision, data: { cash_amount: amount, payment_method: '富友' }, recorded_by: '张三', updated_at: '10:00' },
    price_detail: { revision: 3, data: { rows: [{ oil: '95#', unit_price: 7.5, today_volume: 10, previous_volume: 9, traffic_count: 3, cumulative_tons: 2 }] }, recorded_by: '李四', updated_at: '11:00' },
  } });
  try {
    editor.resetForStation('甲站');
    await settle();
    snapshots.initial = view();
    await changeDate('2026-09-16');
    snapshots.loading = view();
    requests[0].resolve(loaded(16, 1));
    await settle();
    snapshots.loaded = view();

    await changeDate('2026-09-17');
    snapshots.failureLoading = view();
    requests[1].reject(new Error('读取超时'));
    await settle();
    snapshots.failed = view();
    editor.refreshCurrent();
    await settle();
    snapshots.retryLoading = view();
    requests[2].resolve(loaded(17, 2));
    await settle();
    snapshots.retried = view();

    await changeDate('2026-09-18');
    await changeDate('2026-09-19');
    snapshots.fastLoading = view();
    snapshots.oldGetAborted = requests[3].options.signal.aborted;
    requests[4].resolve(loaded(19, 8));
    await settle();
    requests[3].resolve(loaded(999, 99));
    await settle();
    snapshots.fastLoaded = view();

    const amount = byId('non-oil-cash-amount');
    amount.value = '42.50';
    amount.dispatchEvent(new Event('input', { bubbles: true }));
    await settle();
    byId('save-non-oil-supplement').click();
    await settle();
    snapshots.savePending = view();
    snapshots.put = { url: requests[5].url, method: requests[5].options.method, body: JSON.parse(requests[5].options.body) };
    byId('save-price-detail-supplement').click();
    snapshots.requestsDuringSave = requests.length;
    await changeDate('2026-09-20');
    snapshots.navigationBlocked = view();
    snapshots.requestsDuringBlockedNavigation = requests.length;
    requests[5].resolve({ supplement: loaded(19, 9).supplements.non_oil });
    await settle();
    snapshots.afterSave = view();

    amount.value = '43';
    amount.dispatchEvent(new Event('input', { bubbles: true }));
    await settle();
    snapshots.decisions.push('cancel');
    await changeDate('2026-09-20');
    snapshots.dirtyCancel = view();
    snapshots.decisions.push('discard');
    await changeDate('2026-09-20');
    snapshots.discardLoading = view();
    requests[6].resolve(loaded(20, 10));
    await settle();
    snapshots.discardLoaded = view();

    window.__station = '乙站';
    editor.resetForStation('乙站');
    await settle();
    snapshots.stationReset = view();
    editor.setMainBusinessDate('2026-09-20', true);
    await settle();
    snapshots.newStationLoading = view();
    requests[7].resolve(loaded(88, 1));
    await settle();
    snapshots.newStationLoaded = view();
    amount.value = '89';
    amount.dispatchEvent(new Event('input', { bubbles: true }));
    await settle();
    snapshots.decisions.push('save');
    await changeDate('2026-09-21');
    snapshots.dirtySavePending = view();
    requests[8].resolve({ supplement: loaded(89, 2).supplements.non_oil });
    await settle();
    snapshots.afterDirtySave = view();
    if (requests[9]) {
      requests[9].resolve(loaded(21, 1));
      await settle();
    }
    snapshots.afterDirtySaveNavigation = view();
    byId('save-non-oil-supplement').click();
    await settle();
    requests[10].reject(new Error('409 修订号冲突'));
    await settle();
    snapshots.conflict = view();
    byId('supplement-retry').click();
    await settle();
    requests[11].resolve(loaded(22, 2));
    await settle();
    snapshots.conflictRecovered = view();
    snapshots.requests = requests.map(request => ({ url: request.url, method: request.options.method || 'GET' }));
    snapshots.toasts = Array.from(document.querySelectorAll('#toast-root .toast-text')).map(node => node.textContent);
  } catch (error) {
    snapshots.fixtureError = error.stack || String(error);
  }
  snapshots.mounted = editor && editor.mounted;
  snapshots.diagnostics = window.__diagnostics;
  byId('regression-result').textContent = JSON.stringify(snapshots);
}, 50);
</script>`;

async function startFixtureServer() {
  const result = await build({
    stdin: { contents: `import { createApp } from 'vue';
      import { SupplementEditor, PetrolSupplementEditor } from './supplement-editor.js';
      createApp({ components: { SupplementEditor }, template: '<div id="supplement-editor-app"><SupplementEditor /></div>' }).mount('#app'); window.PetrolSupplementEditor = PetrolSupplementEditor;`,
      resolveDir: resolve(staticDir, '../../../frontend') },
    bundle: true, write: false, format: 'iife', target: 'es2017',
    alias: { vue: 'vue/dist/vue.esm-bundler.js' },
    define: { __VUE_OPTIONS_API__: 'true', __VUE_PROD_DEVTOOLS__: 'false', __VUE_PROD_HYDRATION_MISMATCH_DETAILS__: 'false' },
    plugins: [{ name: 'isolated-api-fixture', setup(builder) {
      builder.onLoad({ filter: /frontend\/api\.js$/ }, () => ({ contents: 'export const PetrolStationAPI = window.PetrolStationAPI;' }));
      builder.onLoad({ filter: /frontend\/app-context\.js$/ }, () => ({ contents: 'export const PetrolAppBridge = new Proxy({}, {get: (_, key) => window.PetrolAppBridge?.[key]});' }));
      builder.onLoad({ filter: /shell\.html$/ }, () => ({ contents: '<div id="supplement-editor-app"></div>', loader: 'text' }));
    }}],
  });
  const server = createServer((request, response) => {
    if (request.url === "/") {
      response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
      response.end(fixture);
      return;
    }
    if (request.url !== "/fixture.js") {
      response.writeHead(404);
      response.end();
      return;
    }
    response.writeHead(200, { "content-type": "application/javascript; charset=utf-8" });
    response.end(result.outputFiles[0].contents);
  });
  return new Promise((done, fail) => {
    server.once("error", fail);
    server.listen(0, "0.0.0.0", () => done(server));
  });
}

test("built supplement editor renders real Vue DOM and isolates asynchronous navigation", { timeout: 30000 }, async (t) => {
  if (!chrome) {
    if (requireBrowser) assert.fail("PETROL_REQUIRE_BROWSER_TEST=1 requires PETROL_CHROMIUM or CHROMIUM_PATH");
    t.skip("set PETROL_CHROMIUM or CHROMIUM_PATH to run the Chromium regression");
    return;
  }
  assert.ok(existsSync(chrome), `Configured Chromium executable was not found: ${chrome}`);
  const server = await startFixtureServer();
  t.after(() => server.close());
  const browser = spawn(chrome, ["--headless=new", "--no-sandbox", "--no-first-run", "--disable-gpu", "--virtual-time-budget=3000", "--dump-dom", `http://${firstExternalIpv4()}:${server.address().port}/`], { stdio: ["ignore", "pipe", "pipe"] });
  const output = [];
  const errors = [];
  browser.stdout.on("data", chunk => output.push(chunk));
  browser.stderr.on("data", chunk => errors.push(chunk));
  const exit = await new Promise((done, fail) => { browser.on("error", fail); browser.on("exit", done); });
  assert.equal(exit, 0, `Chromium must finish: ${Buffer.concat(errors).toString("utf8")}`);
  const dom = Buffer.concat(output).toString("utf8");
  const match = dom.match(/<pre id="regression-result">([\s\S]*?)<\/pre>/);
  assert.ok(match?.[1], `fixture must publish the rendered DOM checks: ${dom.slice(-1200)}`);
  const s = JSON.parse(match[1].replace(/&quot;/g, '"').replace(/&amp;/g, "&").replace(/&lt;/g, "<"));
  assert.equal(s.fixtureError, undefined, JSON.stringify(s));
  assert.equal(s.mounted, true);
  assert.deepEqual(s.diagnostics, [], "no Vue warnings, console errors, page errors, or unhandled rejections");
  assert.equal(s.initial.nonOilDisabled, true);
  assert.equal(s.initial.priceDisabled, true);
  for (const step of ["loading", "failureLoading", "failed", "retryLoading", "fastLoading", "savePending", "navigationBlocked", "discardLoading", "dirtySavePending"]) {
    assert.equal(s[step].nonOilDisabled, true, `${step}: non-oil save disabled`);
    assert.equal(s[step].priceDisabled, true, `${step}: price save disabled`);
  }
  assert.match(s.loading.nonOilStatus, /正在读取/);
  assert.equal(s.loaded.amount, "16");
  assert.equal(s.loaded.payment, "富友");
  assert.deepEqual(s.loaded.rows, [["95#", "7.5", "10", "9", "3"]]);
  assert.match(s.loaded.nonOilStatus, /已保存/);
  assert.match(s.loaded.priceStatus, /已保存 1 条/);
  assert.equal(s.loaded.nonOilDisabled, false);
  assert.equal(s.failureLoading.amount, "");
  assert.deepEqual(s.failureLoading.rows, []);
  assert.equal(s.failed.state.loadedDate, "");
  assert.equal(s.failed.state.revisions.non_oil, 0);
  assert.match(s.failed.nonOilStatus, /读取超时/);
  assert.match(s.failed.priceStatus, /读取超时/);
  assert.match(s.retryLoading.nonOilStatus, /正在读取/);
  assert.equal(s.retried.amount, "17");
  assert.equal(s.retried.state.loadError, "");
  assert.equal(s.retried.nonOilDisabled, false);
  assert.equal(s.oldGetAborted, true);
  assert.equal(s.fastLoaded.date, "2026-09-19");
  assert.equal(s.fastLoaded.amount, "19");
  assert.equal(s.fastLoaded.state.revisions.non_oil, 8);
  assert.equal(s.fastLoaded.nonOilDisabled, false);
  assert.equal(s.savePending.state.saving, true);
  assert.equal(s.put.url, "/api/business-days/2026-09-19/supplements/non_oil");
  assert.equal(s.put.method, "PUT");
  assert.equal(s.put.body.expected_revision, 8);
  assert.equal(s.put.body.data.cash_amount, 42.5);
  assert.equal(s.requestsDuringSave, 6, "second save is ignored during pending PUT");
  assert.equal(s.requestsDuringBlockedNavigation, 6, "date change while PUT is pending must not start a GET");
  assert.equal(s.navigationBlocked.date, "2026-09-19", "saving restores the date picker");
  assert.equal(s.navigationBlocked.state.saving, true);
  assert.equal(s.afterSave.state.revisions.non_oil, 9);
  assert.equal(s.dirtyCancel.date, "2026-09-19", "cancel restores the DOM input");
  assert.equal(s.dirtyCancel.amount, "43", "cancel retains unsaved form edits");
  assert.equal(s.dirtyCancel.state.dirty, true);
  assert.equal(s.discardLoading.date, "2026-09-20");
  assert.equal(s.discardLoaded.amount, "20");
  assert.equal(s.discardLoaded.state.dirty, false);
  assert.equal(s.confirmations.length >= 2, true);
  assert.equal(s.stationReset.date, "");
  assert.equal(s.stationReset.state.stationKey, "乙站");
  assert.equal(s.stationReset.nonOilDisabled, true);
  assert.equal(s.newStationLoading.state.loading, true);
  assert.equal(s.newStationLoaded.date, "2026-09-20");
  assert.equal(s.newStationLoaded.amount, "88");
  assert.equal(s.newStationLoaded.state.revisions.non_oil, 1);
  assert.equal(s.dirtySavePending.date, "2026-09-20", "dirty save finishes before navigating");
  assert.equal(s.dirtySavePending.state.saving, true);
  assert.equal(s.afterDirtySaveNavigation.date, "2026-09-21");
  assert.equal(s.afterDirtySaveNavigation.amount, "21");
  assert.match(s.conflict.state.saveError, /409 修订号冲突/);
  assert.equal(s.conflict.state.revisions.non_oil, 1);
  assert.equal(s.conflict.nonOilDisabled, false);
  assert.equal(s.conflictRecovered.state.saveError, "");
  assert.equal(s.conflictRecovered.state.revisions.non_oil, 2);
  assert.equal(s.conflictRecovered.amount, "22");
  assert.deepEqual(s.requests.map(request => request.method), ["GET", "GET", "GET", "GET", "GET", "PUT", "GET", "GET", "PUT", "GET", "PUT", "GET"]);
});
