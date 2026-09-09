import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const styles = readFileSync(new URL('../src/petrol_station_app/static/styles.css', import.meta.url), 'utf8');

test('preview editor relies on Tabulator cell focus border without nested input outline', () => {
  const rule = styles.match(/\.preview-grid \.tabulator-cell\.tabulator-editing input,[\s\S]*?font-size: 15px;/);
  assert.ok(rule, 'preview editor rule is present');
  assert.match(rule[0], /outline: none;/);
  assert.doesNotMatch(rule[0], /outline:\s*3px/);
});
