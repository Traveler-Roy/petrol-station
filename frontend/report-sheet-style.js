import { toRaw } from 'vue';

// Server style records are immutable within one preview. A CSS string lets
// Vue skip unchanged declarations, rather than rewriting every td on each key.
const cache = new WeakMap();
let scratch;
export function reportCellStyle(style) {
  if (!style) return '';
  const raw = toRaw(style);
  if (cache.has(raw)) return cache.get(raw);
  scratch ||= document.createElement('span').style;
  scratch.cssText = '';
  for (const [key, value] of Object.entries(raw)) {
    if (key.startsWith('--')) scratch.setProperty(key, value);
    else scratch[key] = value;
  }
  const text = scratch.cssText;
  cache.set(raw, text);
  return text;
}
