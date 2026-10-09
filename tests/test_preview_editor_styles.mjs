import assert from 'node:assert/strict';
import { readFileSync } from './frontend-fixture-source.mjs';
import test from 'node:test';

const styles = readFileSync(new URL('../src/petrol_station_app/static/styles.css', import.meta.url), 'utf8');

test('preview editor relies on Tabulator cell focus border without nested input outline', () => {
  const rule = styles.match(/\.preview-grid \.tabulator-cell\.tabulator-editing input,[\s\S]*?font-size: 15px;/);
  assert.ok(rule, 'preview editor rule is present');
  assert.match(rule[0], /border: 0 !important;/);
  assert.match(rule[0], /border-radius: 0 !important;/);
  assert.match(rule[0], /outline: none !important;/);
  assert.match(rule[0], /box-shadow: none !important;/);
  assert.doesNotMatch(rule[0], /outline:\s*3px/);
  assert.match(styles, /\.preview-grid\.preview-grid-editing \.tabulator-range-overlay[\s\S]*?display: none;/);
  assert.match(styles, /\.preview-grid \.tabulator-cell\.preview-editable-cell\.tabulator-editing[\s\S]*?border: 2px solid #1d6fc4 !important;/);
  assert.match(styles, /\.preview-group-span\.preview-group-span-editing[\s\S]*?border: 2px solid #1d6fc4;/);
  assert.match(styles, /\.preview-group-input[\s\S]*?height: 100%;/);
  assert.match(styles, /\.preview-group-input[\s\S]*?text-align: right;/);
  assert.match(styles, /\.preview-grid \.tabulator-cell\.preview-group-host-editing[\s\S]*?z-index: 20;/);
});

test('classified rows use a fixed row header marker and Tabulator body scrolling', () => {
  assert.match(styles, /\.preview-grid-classified \.tabulator-tableholder\s*\{[^}]*overflow-y: auto;/);
  assert.match(styles, /\.preview-grid \.tabulator-row-header\.preview-added-row-header::before\s*\{[^}]*width: 3px;/);
  assert.match(styles, /\.preview-grid \.preview-grid-added-row \.tabulator-cell\.preview-dirty-cell::before\s*\{[^}]*content: none;/);
});
