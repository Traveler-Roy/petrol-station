import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { parse } from 'acorn';
const root = new URL('../', import.meta.url);
const read = path => readFileSync(new URL(path, root), 'utf8');

test('the delivered application has one script entry and ES2017 syntax', () => {
  const index = read('src/petrol_station_app/static/index.html');
  assert.deepEqual([...index.matchAll(/<script[^>]+src="([^"?]+)/g)].map(m=>m[1]), ['/app.js']);
  assert.equal([...index.matchAll(/id="app"/g)].length, 1);
  parse(read('src/petrol_station_app/static/app.js'), { ecmaVersion: 2017 });
  const scripts = readdirSync(new URL('src/petrol_station_app/static/', root)).filter(name=>name.endsWith('.js'));
  assert.deepEqual(scripts, ['app.js']);
});

test('only the component host owns a Vue application and controllers use explicit module imports', () => {
  const files = readdirSync(new URL('frontend/', root), {recursive:true}).filter(name=>name.endsWith('.js'));
  const roots=[];
  for (const name of files) {
    const source=read('frontend/'+name);
    if (/\bcreateApp\(/.test(source)) roots.push(name);
    assert.doesNotMatch(source, /window\.Petrol[A-Z]|window\[name\]/, name);
    if(name === 'desktop-session.js') {
      // Only the pagehide lease-release beacon fallback may bypass JSON API handling.
      assert.equal([...source.matchAll(/\bfetch\(/g)].length, 1);
      assert.match(source, /if \(!navigator\.sendBeacon\(url\)\) fetch\(url, \{ method: "POST", keepalive: true \}\)/);
      assert.match(source, /const url = "\/api\/desktop\/session\/" \+ clientId \+ "\/close"/);
    } else if(name !== 'api.js') assert.doesNotMatch(source, /\bfetch\(/, name);
  }
  assert.deepEqual(roots,['component-host.js']);
  const host=read('frontend/component-host.js');
  assert.doesNotMatch(host, /createWidget|Teleport|createElement/);
  for (const name of files) assert.doesNotMatch(read('frontend/'+name), /createWidget|__petrolWidget/, name);
  for (const name of ['analysis','today','history','settings','imports']) {
    assert.doesNotMatch(read('frontend/controllers/'+name+'.js'), /createElement|innerHTML|textContent\s*=|\.hidden\s*=/, name);
  }
  assert.doesNotMatch(read('frontend/controllers/shell.js'), /document\.addEventListener\(["'](?:click|input|change)/);
  const scripts=JSON.parse(read('package.json')).scripts;
  assert.deepEqual(Object.keys(scripts).sort(),['build:frontend','build:stamp']);
});
