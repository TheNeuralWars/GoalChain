#!/usr/bin/env node
// Durable gate for the per-route head-metadata shells (src/seo/routeMeta.json +
// scripts/gen-route-shells.mjs + vercel.json rewrites) and the real-404
// routing (public/404.html + the explicit SPA route whitelist). Run after
// `npm run build`.
//
// Encodes the threat model of the change: a shared link to a public route must
// unfurl with that route's own honest title/description, the routing in
// vercel.json must actually serve the shell at the clean URL, every SPA route
// must stay reachable (whitelist drift = user-facing 404s), and unknown paths
// must return a genuine HTTP 404 with the static 404 page instead of the old
// soft-200 home shell (which made every typo/stale link a duplicate of `/`).
// Also guards the share/structured-data surface: per-route og:image cards
// (public/og/*.jpg, 1200x630) and the per-route JSON-LD graph (honest copy
// only — the invention guard forbids date/commercial keys).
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
const appSource = readFileSync(path.join(webappRoot, 'src', 'ui', 'App.tsx'), 'utf8');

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
check(
  rewrites[0] && rewrites[0].source === '/classic-dashboard.html',
  'classic-dashboard self-rewrite preserved first',
);
// No catch-all may come back: the only regex-shaped sources allowed are the
// explicit `(/.*)` deep-link prefixes, and every source is exactly one of the
// two supported shapes (exact path or `/prefix/(.*)`). A deep-link prefix
// serves the SPA; when the prefix's own route has a head shell (`/reader`), the
// deep links must serve THAT shell so crawlers and link unfurlers see the
// route's meta instead of the home page (auto-improve 2027-01-02).
const regexRewrites = rewrites.filter((r) => r.source.includes('('));
const deepLinkDestination = (source) => {
  const prefix = source.slice(0, -'/(.*)'.length);
  const shell = meta.routes.find((r) => r.path === prefix);
  return shell ? `/${prefix.replace(/^\//, '')}.html` : '/index.html';
};
check(
  rewrites.every(
    (r) =>
      !r.source.includes('(') ||
      (/^\/[a-z0-9-./]*\/\(\.\*\)$/i.test(r.source) &&
        r.source !== '/(.*)' &&
        r.destination === deepLinkDestination(r.source)),
  ),
  'regex rewrite sources are explicit /prefix/(.*) deep links serving the prefix route shell (or index.html)',
);
check(
  rewrites.some((w) => w.source === '/reader/(.*)' && w.destination === '/reader.html'),
  'reader deep links serve the reader shell (unfurl carries reader meta, not home meta)',
);
for (const r of meta.routes) {
  if (r.path === '/') continue;
  const name = r.path.replace(/^\//, '');
  const idx = rewrites.findIndex(
    (w) => w.source === r.path && w.destination === `/${name}.html`,
  );
  const firstRegexIdx = rewrites.findIndex((w) => w.source.includes('('));
  check(idx !== -1 && idx < firstRegexIdx, `rewrite ${r.path} -> /${name}.html before regex rewrites`);
}

// ── 5b. Every SPA route in App.tsx is covered by the rewrite whitelist ──
// (whitelist drift would turn a real route into a user-facing 404)
const appRoutePaths = [...appSource.matchAll(/path="([^"]+)"/g)].map((m) => m[1]);
check(appRoutePaths.includes('*'), 'App.tsx still has its own catch-all NotFound route');
for (const p of appRoutePaths) {
  if (p === '*' || p === '/') continue;
  if (p.includes(':')) {
    // Parameterized route `/x/:y` ↔ rewrite source `/x/(.*)`, serving the
    // prefix's shell when it has one (reader deep links) or index.html.
    const prefix = `/${p.split('/')[1]}/(.*)`;
    check(
      rewrites.some((w) => w.source === prefix && w.destination === deepLinkDestination(prefix)),
      `param route ${p} covered by rewrite ${prefix}`,
    );
    continue;
  }
  const shell = meta.routes.find((r) => r.path === p);
  const expected = shell ? `/${p.replace(/^\//, '')}.html` : '/index.html';
  check(
    rewrites.some((w) => w.source === p && w.destination === expected),
    `route ${p} covered by rewrite -> ${expected}`,
  );
}
check(regexRewrites.length === 2, `exactly 2 deep-link rewrite prefixes (${regexRewrites.length})`);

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

// ── 6b. Per-route share cards (public/og/*.jpg + og:image wiring) ───────
// A shared link must unfurl with its own art: every route's og:image /
// twitter:image point at its own 1200x630 card, alt text is present and
// English, and the committed card matches the route table.
function jpegSize(buf) {
  // Minimal JPEG SOF parser (SOF0-SOF15 minus DHT/JPG/DAC markers).
  let pos = 2;
  while (pos + 9 < buf.length) {
    if (buf[pos] !== 0xff) {
      pos += 1;
      continue;
    }
    const marker = buf[pos + 1];
    if (marker >= 0xc0 && marker <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(marker)) {
      return { height: buf.readUInt16BE(pos + 5), width: buf.readUInt16BE(pos + 7) };
    }
    pos += 2 + buf.readUInt16BE(pos + 2);
  }
  return null;
}

for (const r of meta.routes) {
  const canonical = r.path === '/' ? `${meta.siteUrl}/` : `${meta.siteUrl}${r.path}`;
  check(/^\/og\/[a-z]+\.jpg$/.test(r.ogImage || ''), `ogImage path shape (${r.path}: ${r.ogImage})`);
  check(typeof r.ogImageAlt === 'string' && r.ogImageAlt.length > 0, `ogImageAlt set (${r.path})`);
  check(!spanishChars.test(r.ogImageAlt || ''), `ogImageAlt English-only (${r.path})`);
  const ogSrc = path.join(webappRoot, 'public', r.ogImage || '');
  const ogDist = path.join(distDir, r.ogImage || '');
  if (existsSync(ogSrc)) {
    const buf = readFileSync(ogSrc);
    const size = jpegSize(buf);
    check(!!size && size.width === 1200 && size.height === 630, `og card is 1200x630 (${r.ogImage}: ${size ? `${size.width}x${size.height}` : 'unreadable'})`);
    check(buf.length < 300_000, `og card < 300 KB (${r.ogImage}: ${buf.length} B)`);
  } else {
    check(false, `og card committed at public${r.ogImage}`);
  }
  check(existsSync(ogDist), `og card copied to dist${r.ogImage}`);
  const file = r.path === '/' ? path.join(distDir, 'index.html') : path.join(distDir, `${r.path.replace(/^\//, '')}.html`);
  const html = existsSync(file) ? readFileSync(file, 'utf8') : '';
  check(html.includes(`<meta property="og:image" content="${meta.siteUrl}${r.ogImage}" />`), `shell og:image (${r.path})`);
  check(html.includes(`<meta property="og:image:alt" content="${r.ogImageAlt}" />`), `shell og:image:alt (${r.path})`);
  check(html.includes(`<meta name="twitter:image" content="${meta.siteUrl}${r.ogImage}" />`), `shell twitter:image (${r.path})`);
  check(html.includes(`<meta name="twitter:image:alt" content="${r.ogImageAlt}" />`), `shell twitter:image:alt (${r.path})`);
  check(html.includes('<meta property="og:image:width" content="1200" />'), `shell og:image:width (${r.path})`);
  check(html.includes('<meta property="og:image:height" content="630" />'), `shell og:image:height (${r.path})`);
  check(!html.includes('goalworld.fun/assets/img/og-image.jpg'), `shell no longer points at the shared home card (${r.path})`);
}
const homeMeta = meta.routes.find((x) => x.path === '/');
check(indexSource.includes(`<meta property="og:image" content="${meta.siteUrl}${homeMeta.ogImage}" />`), 'index.html source og:image == table home card');

// ── 6c. JSON-LD structured data ─────────────────────────────────────────
// Every shell carries one honest schema.org graph (WebSite + the route's page
// node; /reader adds the Book). Invention guard: no date or commercial keys
// may appear in any graph — dates, prices and store claims are not verified.
const FORBIDDEN_KEYS = ['datePublished', 'dateCreated', 'dateModified', 'startDate', 'endDate', 'productionCompany', 'numberOfPages', 'offers', 'price', 'isbn'];
function collectKeys(obj, out) {
  if (Array.isArray(obj)) {
    for (const v of obj) collectKeys(v, out);
  } else if (obj && typeof obj === 'object') {
    for (const [k, v] of Object.entries(obj)) {
      out.push(k);
      collectKeys(v, out);
    }
  }
}
function collectStrings(obj, out) {
  if (typeof obj === 'string') {
    out.push(obj);
  } else if (Array.isArray(obj)) {
    for (const v of obj) collectStrings(v, out);
  } else if (obj && typeof obj === 'object') {
    for (const v of Object.values(obj)) collectStrings(v, out);
  }
}

let booksSeen = 0;
for (const r of meta.routes) {
  const canonical = r.path === '/' ? `${meta.siteUrl}/` : `${meta.siteUrl}${r.path}`;
  const file = r.path === '/' ? path.join(distDir, 'index.html') : path.join(distDir, `${r.path.replace(/^\//, '')}.html`);
  const html = existsSync(file) ? readFileSync(file, 'utf8') : '';
  const openTag = '<script type="application/ld+json">';
  const openCount = html.split(openTag).length - 1;
  const closeTag = '</' + 'script>';
  check(openCount === 1, `exactly one JSON-LD block (${r.path}: ${openCount})`);
  let graph = null;
  try {
    const raw = html.split(openTag)[1].split(closeTag)[0];
    const parsed = JSON.parse(raw);
    check(parsed['@context'] === 'https://schema.org', `JSON-LD @context (${r.path})`);
    graph = parsed['@graph'];
    check(Array.isArray(graph), `JSON-LD @graph is an array (${r.path})`);
  } catch (e) {
    check(false, `JSON-LD parses (${r.path}: ${e.message})`);
  }
  if (!Array.isArray(graph)) continue;

  const website = graph.find((n) => n['@type'] === 'WebSite');
  check(!!website && website['@id'] === `${meta.siteUrl}/#website`, `WebSite node @id (${r.path})`);
  check(!!website && website.url === `${meta.siteUrl}/`, `WebSite node url (${r.path})`);
  const page = graph.find((n) => n['@id'] === `${canonical}#webpage`);
  check(!!page, `page node @id (${r.path})`);
  if (page) {
    check(page['@type'] === (r.schemaType || 'WebPage'), `page node @type (${r.path}: ${page['@type']})`);
    check(page.url === canonical && page.name === r.title && page.description === r.description, `page node copy == route table (${r.path})`);
    check(page.inLanguage === 'en', `page node inLanguage (${r.path})`);
    check(page.isPartOf && page.isPartOf['@id'] === `${meta.siteUrl}/#website`, `page node isPartOf website (${r.path})`);
    check(page.primaryImageOfPage === `${meta.siteUrl}${r.ogImage}`, `page node primaryImageOfPage (${r.path})`);
  }
  const book = graph.find((n) => n['@type'] === 'Book');
  if (r.path === '/reader') {
    check(!!book && book['@id'] === `${canonical}#book`, 'Book node on /reader');
    if (book) {
      booksSeen += 1;
      check(book.name === 'Fractured Code', 'Book name is Fractured Code');
      check(book.author && book.author.name === 'Nico Pez', 'Book author is the pen name Nico Pez');
      check(book.isPartOfSeries && book.isPartOfSeries.name === 'The Neural Wars', 'Book series is The Neural Wars');
      check(page && page.mainEntity && page.mainEntity['@id'] === book['@id'], '/reader page mainEntity links the Book');
    }
  } else {
    check(!book, `no Book node outside /reader (${r.path})`);
  }

  const keys = [];
  collectKeys(graph, keys);
  const bad = keys.filter((k) => FORBIDDEN_KEYS.includes(k) || /^date/i.test(k));
  check(bad.length === 0, `no invented date/commercial keys (${r.path}${bad.length ? `: ${bad.join(',')}` : ''})`);
  const strings = [];
  collectStrings(graph, strings);
  check(!spanishChars.test(strings.join(' ')), `JSON-LD copy English-only (${r.path})`);
}
check(booksSeen === 1, `exactly one Book node across the site (${booksSeen})`);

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

// Static assets and the classic page keep resolving; unknown paths and
// missing assets return a genuine HTTP 404 with the static 404 page (the old
// soft-200 home shell made every typo or stale shared link a duplicate of
// `/`), while SPA deep-link parameterized routes keep serving the app shell.
{
  const classic = await fetchPath('/classic-dashboard.html');
  check(classic.status === 200 && classic.body.includes('<html'), 'GET /classic-dashboard.html -> 200');
  const missing = await fetchPath('/no-such-page');
  check(missing.status === 404, `GET /no-such-page -> 404 (was soft-200; got ${missing.status})`);
  check(
    missing.body.includes('<title>Page not found') && !missing.body.includes('<div id="root">'),
    'GET /no-such-page serves the static 404 page (not the SPA shell)',
  );
  const missingAsset = await fetchPath('/assets/nope.js');
  check(missingAsset.status === 404, `GET /assets/nope.js -> 404 (was soft-200 HTML; got ${missingAsset.status})`);
  const deep = await fetchPath('/reader/some-book');
  check(deep.status === 200 && deep.body.includes('<div id="root">'), 'GET /reader/:bookId -> SPA shell (param route)');
  const profile = await fetchPath('/perfil/someone');
  check(profile.status === 200 && profile.body.includes('<div id="root">'), 'GET /perfil/:username -> SPA shell (param route)');
  // Every non-shell SPA route stays reachable through its exact rewrite.
  for (const p of appRoutePaths) {
    if (p === '*' || p === '/' || p.includes(':') || meta.routes.some((r) => r.path === p)) continue;
    const { status, body } = await fetchPath(p);
    check(status === 200 && body.includes('<div id="root">'), `GET ${p} -> SPA shell (whitelist rewrite)`);
  }
}
// Share cards must serve as real JPEGs (unfetchers/scraper bots 404 on HTML).
for (const r of meta.routes) {
  const res = await fetch(base + r.ogImage);
  const ct = res.headers.get('content-type') || '';
  check(res.status === 200 && ct.includes('image/jpeg'), `GET ${r.ogImage} -> 200 image/jpeg (${res.status} ${ct})`);
}
server.close();

// ── 8. The static 404 page itself ───────────────────────────────────────
{
  const src404 = readFileSync(path.join(webappRoot, 'public', '404.html'), 'utf8');
  const dist404 = existsSync(path.join(distDir, '404.html'))
    ? readFileSync(path.join(distDir, '404.html'), 'utf8')
    : '';
  check(dist404 === src404 && dist404.length > 0, 'dist/404.html is the built copy of public/404.html');
  check(src404.includes('<meta name="robots" content="noindex" />'), '404 page is noindex');
  check(src404.includes('<title>Page not found — GoalWorld Play</title>'), '404 page title');
  check(src404.includes('lang="en"'), '404 page is lang="en"');
  check(!src404.includes('<div id="root">'), '404 page is standalone (no SPA bootstrap)');
  for (const href of ['href="/"', 'href="/reader"', 'href="/presskit"', 'href="/estadio"']) {
    check(src404.includes(href), `404 page links ${href}`);
  }
  check(/No real\s+funds/i.test(src404), '404 page keeps the honest Devnet/no-real-funds note');
  check(!spanishChars.test(src404), '404 page copy is English-only');
  check(src404.length < 10240, `404 page stays tiny (${src404.length} B)`);
}

console.log(`\ncheck-route-meta: ${pass} passed, ${failCount} failed`);
process.exit(failCount === 0 ? 0 : 1);
