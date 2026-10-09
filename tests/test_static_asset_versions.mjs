import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { assetVersion, stampAssetUrls } from '../scripts/stamp-static-assets.mjs';

test('changing asset bytes changes its version URL', () => {
  const dir = mkdtempSync(join(tmpdir(), 'petrol-assets-'));
  try {
    const template = '<script src="/report-preview.js?v=old"></script>';
    writeFileSync(join(dir, 'report-preview.js'), 'first');
    const first = stampAssetUrls(template, dir);
    writeFileSync(join(dir, 'report-preview.js'), 'second');
    const second = stampAssetUrls(template, dir);
    assert.notEqual(first, second);
    assert.equal(stampAssetUrls(second, dir), second);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('asset version check rejects a stale index until it is stamped', () => {
  const dir = mkdtempSync(join(tmpdir(), 'petrol-assets-check-'));
  try {
    writeFileSync(join(dir, 'index.html'), '<script src="/report-preview.js?v=old"></script>');
    writeFileSync(join(dir, 'report-preview.js'), 'new content');
    const script = new URL('../scripts/stamp-static-assets.mjs', import.meta.url);
    const run = (...args) => spawnSync(process.execPath, [script.pathname, dir, ...args], { encoding: 'utf8' });
    assert.notEqual(run('--check').status, 0);
    assert.equal(run().status, 0);
    assert.equal(run('--check').status, 0);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('every bundled JS and CSS reference carries its content version', () => {
  const dir = new URL('../src/petrol_station_app/static/', import.meta.url);
  const html = readFileSync(new URL('index.html', dir), 'utf8');
  const references = [...html.matchAll(/(?:src|href)="(\/[A-Za-z0-9._/-]+\.(?:js|css))\?v=([a-f0-9]{12})"/g)];
  const allAssets = [...html.matchAll(/(?:src|href)="(\/[A-Za-z0-9._/-]+\.(?:js|css))(?:\?[^\"]*)?"/g)];
  assert.equal(references.length, 3);
  assert.equal(references.length, allAssets.length, 'every local JS/CSS reference is versioned');
  for (const [, path, version] of references) {
    assert.equal(version, assetVersion(readFileSync(new URL(path.slice(1), dir))), path);
  }
});
