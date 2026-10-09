import assert from "node:assert/strict";
import { readFileSync } from "./frontend-fixture-source.mjs";
import test from "node:test";

const app = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");
const html = readFileSync(new URL("../src/petrol_station_app/static/index.html", import.meta.url), "utf8");

test("retired dashboard chart drawer has no native renderer or event bindings", () => {
  for (const name of ["showChartDetail", "renderChartDetail", "renderDonutSvg", "renderLegend", "activeSegment"]) {
    assert.equal(app.includes(name), false, `${name} must stay retired`);
  }
  for (const selector of ["chart-detail-drawer", "chart-detail-backdrop", "data-chart-detail", "data-trend-series"]) {
    assert.equal(html.includes(selector), false, `${selector} must not regain a legacy entry point`);
  }
});
