import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const assetReference = /((?:src|href)=")(\/[A-Za-z0-9._/-]+\.(?:js|css))(?:\?v=[^"]*)?(")/g;

export function assetVersion(data) {
  return createHash('sha256').update(data).digest('hex').slice(0, 12);
}

export function stampAssetUrls(html, staticDir) {
  return html.replace(assetReference, (_match, start, url, end) => {
    const bytes = readFileSync(join(staticDir, url.slice(1)));
    return `${start}${url}?v=${assetVersion(bytes)}${end}`;
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const checkOnly = process.argv.includes('--check');
  const staticDir = process.argv.find((arg, index) => index > 1 && arg !== '--check') || 'src/petrol_station_app/static';
  const indexPath = join(staticDir, 'index.html');
  const html = readFileSync(indexPath, 'utf8');
  const stamped = stampAssetUrls(html, staticDir);
  if (checkOnly && stamped !== html) throw new Error('index.html contains stale asset versions; run npm run build:stamp');
  if (!checkOnly && stamped !== html) writeFileSync(indexPath, stamped);
}
