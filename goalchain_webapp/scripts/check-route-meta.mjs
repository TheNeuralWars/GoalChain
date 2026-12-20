#!/usr/bin/env node
// Durable gate for the per-route head-metadata shells (src/seo/routeMeta.json +
// scripts/gen-route-shells.mjs + vercel.json rewrites). Run after `npm run build`.
//
// Encodes the threat model of the change: a shared link to a public route must
// unfurl with that route's own honest title/description, the routing in
// vercel.json must actually serve the shell at the clean URL, and nothing may
// drift between the table, the SPA source shell, and the built output.
//
// Usage: node scripts/check-route-meta.mjs   (needs dist/ from `npm run build`)
import { readFileSync, existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createDistServer } from './serve-dist.mjs';

const webappRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const distDir = path.join(webappRoot, 'dist');
const meta = JSON.parse(readFileSync(path.join(webappRoot, 'src/seo/routeMeta.json'), 'utf8'));
const indexSource = readFileSync(path.join(webappRoot, 'index.html'), 'utf8');
const vercel = JSON.parse(readFileSync(path.join(webappRoot, 'vercel.json'), 'utf8'));
const sitemap = readFileSync(path.join(webappRoot, 'public', 'sitemap.xml'), 'utf8');

let pass = 0;
let failCount = 0;
function check(ok, label) {
  if (ok) {
    pass += 1;
    console.log(`  ok  ${label}`);
  } else {
    failCount += 1;
    console.log(`FAIL  ${label}`);
  }
}

// ── 1. Route table sanity ────────────────────────────────────────────────
check(meta.siteUrl === 'https://play.goalworld.fun', 'siteUrl is the live app origin');
check(typeof meta.defaultTitle === 'string' && meta.defaultTitle.length > 0, 'defaultTitle set');
check(Array.isArray(meta.routes) && meta.routes.length === 7, `routes table has 7 entries (${meta.routes?.length})`);

const paths = meta.routes.map((r) => r.path);
check(new Set(paths).size === paths.length, 'route paths unique');
check(paths[0] === '/', 'home route is first');

// ── 2. Table matches the public sitemap exactly ─────────────────────────
const sitemapLocs = [...sitemap.matchAll(/<loc>([^<]+)<\/loc>/g)].map((m) =>
  m[1].replace(meta.siteUrl, ''),
);
check(
  sitemapLocs.length === meta.routes.length &&
    sitemapLocs.every((p) => paths.includes(p === '' ? '/' : p)),
  `table routes == sitemap locs (${sitemapLocs.join(' ')})`,
);

// ── 3. Copy constraints (English Max Law + snippet budgets) ─────────────
const spanishChars = /[¿¡ñáéíóúüÁÉÍÓÚÑÜ]/;
for (const r of meta.routes) {
  check(r.title.length > 0 && r.title.length <= 70, `title length ≤ 70 (${r.path}: ${r.title.length})`);
  check(r.description.length > 0 && r.description.length <= 160, `description length ≤ 160 (${r.path}: ${r.description.length})`);
  check(!spanishChars.test(r.title + r.description), `English-only copy (${r.path})`);
}

// ── 4. Source shell (index.html) home meta == table home entry ──────────
const home = meta.routes.find((r) => r.path === '/');
check(
  indexSource.includes(`<title>${home.title}</title>`),
  'index.html title == table home title',
);
check(
  indexSource.includes(`<meta name="description" content="${home.description}" />`),
  'index.html description == table home description',
);
check(
  indexSource.includes(`<meta property="og:url" content="${meta.siteUrl}/" />`),
  'index.html og:url is the home canonical',
);

// ── 5. vercel.json rewrite wiring ───────────────────────────────────────
const rewrites = vercel.rewrites || [];
const catchAllIdx = rewrites.findIndex((r) => r.source.includes('('));
check(catchAllIdx === rewrites.length - 1, 'SPA catch-all rewrite is last');
check(
  rewrites[0] && rewrites[0].source === '/classic-dashboard.html',
  'classic-dashboard self-rewrite preserved first',
);
for (const r of meta.routes) {
  if (r.path === '/') continue;
  const name = r.path.replace(/^\//, '');
  const idx = rewrites.findIndex(
    (w) => w.source === r.path && w.destination === `/${name}.html`,
  );
  check(idx !== -1 && idx < catchAllIdx, `rewrite ${r.path} -> /${name}.html before catch-all`);
}

// ── 6. Built shells carry their own head metadata ───────────────────────
for (const r of meta.routes) {
  const canonical = r.path === '/' ? `${meta.siteUrl}/` : `${meta.siteUrl}${r.path}`;
  const file =
    r.path === '/'
      ? path.join(distDir, 'index.html')
      : path.join(distDir, `${r.path.replace(/^\//, '')}.html`);
  if (!existsSync(file)) {
    check(false, `built shell exists (${r.path})`);
    continue;
  }
  const html = readFileSync(file, 'utf8');
  check(html.includes(`<title>${r.title}</title>`), `shell title (${r.path})`);
  check(html.includes(`<meta name="description" content="${r.description}" />`), `shell description (${r.path})`);
  check(html.includes(`content="${canonical}"`), `shell og:url (${r.path})`);
  check(html.includes(`<link rel="canonical" href="${canonical}" />`), `shell canonical (${r.path})`);
  check(html.includes(`<meta property="og:title" content="${r.title}" />`), `shell og:title (${r.path})`);
  check(html.includes(`<meta name="twitter:title" content="${r.title}" />`), `shell twitter:title (${r.path})`);
  // Body must be the untouched SPA bootstrap — only the head differs.
  const body = html.slice(html.indexOf('<body'));
  const refBody = readFileSync(path.join(distDir, 'index.html'), 'utf8');
  check(body === refBody.slice(refBody.indexOf('<body')), `shell body == SPA bootstrap (${r.path})`);
}

// ── 7. Runtime: production-equivalent routing serves the right shell ────
const server = createDistServer();
await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
const base = `http://127.0.0.1:${server.address().port}`;

async function fetchPath(p) {
  const res = await fetch(base + p);
  return { status: res.status, body: await res.text() };
}

for (const r of meta.routes) {
  const canonical = r.path === '/' ? `${meta.siteUrl}/` : `${meta.siteUrl}${r.path}`;
  const { status, body } = await fetchPath(r.path === '/' ? '/' : r.path);
  check(status === 200, `GET ${r.path} -> 200`);
  check(body.includes(`content="${canonical}"`), `GET ${r.path} serves og:url ${canonical}`);
  check(body.includes(`<title>${r.title}</title>`), `GET ${r.path} serves its own <title>`);
}

// `.html` twin URLs serve the same shell (the SPA redirects them client-side).
for (const r of meta.routes) {
  if (r.path === '/') continue;
  const { status, body } = await fetchPath(`${r.path}.html`);
  check(status === 200, `GET ${r.path}.html -> 200`);
  check(body.includes(`<title>${r.title}</title>`), `GET ${r.path}.html serves its own <title>`);
}

// Static assets and the classic page keep resolving; unknown paths keep
// falling through to the SPA shell (200 + NotFound route), matching today.
{
  const classic = await fetchPath('/classic-dashboard.html');
  check(classic.status === 200 && classic.body.includes('<html'), 'GET /classic-dashboard.html -> 200');
  const missing = await fetchPath('/no-such-page');
  check(missing.status === 200 && missing.body.includes('<div id="root">'), 'GET /no-such-page -> SPA shell (unchanged soft-200 behavior)');
  const deep = await fetchPath('/reader/some-book');
  check(deep.status === 200 && deep.body.includes('<div id="root">'), 'GET /reader/:bookId -> SPA shell (param route, generic meta)');
}
server.close();

console.log(`\ncheck-route-meta: ${pass} passed, ${failCount} failed`);
process.exit(failCount === 0 ? 0 : 1);
