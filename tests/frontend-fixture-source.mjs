// Evaluate controller functions against the existing isolated dependency fixtures.
// Production uses ESM imports and page-owned reactive objects. Unit harnesses
// inject those dependencies as lexical names; browser tests cover real wiring.
import { readFileSync as read, existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { resolve, basename } from 'node:path';
const root = fileURLToPath(new URL('../', import.meta.url));
export function readFileSync(input, encoding) {
  const file = input instanceof URL ? fileURLToPath(input) : String(input);
  if (file.endsWith('/static/index.html')) return read(file, encoding).replace('<div id="app"></div>', read(resolve(root,'frontend/shell.html'),'utf8'));
  if (file.endsWith('/static/app.js')) {
    const names=['shell','imports','settings','today','history','analysis'];
    return names.map(name=>fixture(read(resolve(root,`frontend/controllers/${name}.js`),'utf8'), true)).join('\n')+'\n'+fixture(read(resolve(root,'frontend/application.js'),'utf8'),true);
  }
  const frontendFile = file.includes('/static/') && existsSync(resolve(root,'frontend',basename(file))) ? resolve(root,'frontend',basename(file)) : file;
  const source=read(frontendFile,encoding);
  if (/\/(analytics-ui|workflow-state)\.js$/.test(frontendFile)) return source.replace(/export const (\w+) =/, "globalThis.$1 =");
  return frontendFile.includes('/frontend/') && frontendFile.endsWith('.js') ? fixture(source,false) : source;
}
function fixture(source, controller) {
  source=source.replace(/^import .*?;\n/gm,'').replace(/^export \{[^}]+\};?\n/gm,'').replace(/^export /gm,'');
  source=source.replace(/\nObject\.assign\((?:analysis|settings|imports)Actions,[\s\S]*$/, '');
  source=source.replace(/\b(?:shell|settings|today|history|analysis|imports)State\./g,'');
  source=source.replace(/^const \w+State = reactive\(\{\}\);\n/gm,'');
  if(controller) source=source.replace(/^(\w+) = (null|false|true|0|""|\[\]|\{\});$/gm,'var $1 = $2;');
  source=source.replace(/\bcreateWidget\b/g,'createApp').replace(/__petrolWidget/g,'__vue_app__');
  // Existing component fixtures provide a minimal Vue adapter and public APIs.
  if(!controller && /uiActionMixin/.test(source)) source='const uiActionMixin = { methods: {} };\n'+source;
  if(!controller && /createApp|reactive\(/.test(source)) source='const { createApp, reactive = (value) => value } = window.PetrolVue || {};\n'+source;
  source=source.replace(/\bPetrol[A-Z]\w*/g,name=>'window.'+name).replace(/(?:window\.){2}/g,'window.');
  source=source.replace(/const window\.(\w+) =/g,'window.$1 =');
  return source.replace(/window\.PetrolAnalyticsUI/g, 'globalThis.PetrolAnalyticsUI');
}
