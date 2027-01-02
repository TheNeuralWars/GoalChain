// check-reader-deeplink.mjs — guards the reader's chapter deep links + share
// (auto-improve 2027-01-02). Run via `npm run check:reader-deeplink`.
//
// Bug class guarded: `/reader/:bookId` deep links existed but the router
// dropped the chapter — there was no `/reader/:bookId/:chapter` permalink, so a
// reader could not share a favorite scene; and every `/reader/*` deep link
// unfurled with the HOME page head (vercel.json rewrote `/reader/(.*)` to
// /index.html), so even a book link previewed as the homepage. The fix:
//   1. Pure helpers in src/ui/readerShare.ts (unit-tested below): the 1-based
//      `:chapter` URL segment parses/clamps to a 0-based in-range index (stale
//      or garbage segments can never crash or dead-end the reader), and
//      chapterSharePath() is the single canonical `/reader/:bookId/:chapter`
//      form used by the address bar and the copy button.
//   2. Route + mount: `/reader/:bookId/:chapter` mounts the reader on that
//      chapter; an explicit chapter deep link IS the chosen destination — the
//      resume card yields to it (book-level and plain mounts keep the card).
//   3. Share affordance: the chapter footer copies the canonical chapter URL
//      (built from state, never a stale address bar) and acknowledges
//      copy success/failure inline (aria-live), all labels through app i18n
//      (reader_share_* in en + es + TranslationKeys).
//   4. Address bar: on route mounts (syncAddressBar) the URL is kept on the
//      shareable form via history.replaceState as the visible chapter changes
//      — no router navigation, no history spam; the portal tab mount is exempt.
//   5. Unfurl: `/reader/(.*)` must rewrite to `/reader.html` so deep links
//      carry the reader head meta (title/description/OG) instead of home meta.
//
// Usage: node scripts/check-reader-deeplink.mjs   (from goalchain_webapp/)
// Exit 0 = all checks pass.

import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const WEBAPP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const SRC = join(WEBAPP_ROOT, 'src');
const READER = join(SRC, 'ui/KindleReader.tsx');
const APP = join(SRC, 'ui/App.tsx');
const MODULE = join(SRC, 'ui/readerShare.ts');
const ROUTE_SEO = join(SRC, 'seo/routeSeo.ts');
const VERCEL = join(WEBAPP_ROOT, 'vercel.json');

const en = JSON.parse(readFileSync(join(SRC, 'i18n/locales/en.json'), 'utf8'));
const es = JSON.parse(readFileSync(join(SRC, 'i18n/locales/es.json'), 'utf8'));
const translations = readFileSync(join(SRC, 'i18n/translations.ts'), 'utf8');
const vercel = JSON.parse(readFileSync(VERCEL, 'utf8'));

const problems = [];
let checks = 0;
const ok = (cond, msg) => {
  checks += 1;
  if (!cond) problems.push(msg);
};

const stripComments = (raw) => raw.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1');
const readerRaw = readFileSync(READER, 'utf8');
const code = stripComments(readerRaw);
const appCode = stripComments(readFileSync(APP, 'utf8'));
const seoCode = stripComments(readFileSync(ROUTE_SEO, 'utf8'));

const bodyOf = (text, startMarker, endMarker) => {
  const start = text.indexOf(startMarker);
  if (start === -1) return '';
  const end = text.indexOf(endMarker, start + startMarker.length);
  return text.slice(start, end === -1 ? undefined : end);
};

// ---- 0. the shared module must exist and import (plain Node type-stripping) --
let mod = null;
try {
  mod = await import(pathToFileURL(MODULE).href);
  ok(true, 'readerShare.ts imports under plain Node type-stripping');
} catch (e) {
  ok(false, `readerShare.ts missing or unimportable: ${e.message}`);
}

if (mod) {
  const { parseChapterParam, chapterSharePath } = mod;
  // ---- 1. parseChapterParam: 1-based URL segment -> 0-based clamped index ----
  ok(parseChapterParam(undefined, 17) === 0, 'parse: missing segment -> chapter 1 (index 0)');
  ok(parseChapterParam('5', 17) === 4, 'parse: "5" -> index 4');
  ok(parseChapterParam('1', 17) === 0, 'parse: "1" -> index 0');
  ok(parseChapterParam(' 6 ', 17) === 5, 'parse: whitespace trimmed');
  ok(parseChapterParam('05', 17) === 4, 'parse: leading zero accepted');
  ok(parseChapterParam('17', 17) === 16, 'parse: last chapter -> last index');
  ok(parseChapterParam('999', 17) === 16, 'parse: past-the-end clamps to the last chapter (stale share never dead-ends)');
  ok(parseChapterParam('0', 17) === 0, 'parse: "0" falls back to chapter 1');
  ok(parseChapterParam('-3', 17) === 0, 'parse: negative falls back to chapter 1');
  ok(parseChapterParam('abc', 17) === 0, 'parse: garbage falls back to chapter 1');
  ok(parseChapterParam('1.5', 17) === 0, 'parse: non-integer falls back to chapter 1');
  ok(parseChapterParam('', 17) === 0, 'parse: empty falls back to chapter 1');
  ok(parseChapterParam('1e2', 17) === 0, 'parse: scientific notation rejected');
  ok(parseChapterParam('5', 1) === 0, 'parse: single-chapter book always index 0');
  ok(parseChapterParam('5', 0) === 0, 'parse: degenerate chapterCount never overflows');
  ok(parseChapterParam('5', Number.NaN) === 0, 'parse: NaN chapterCount falls back safely');

  // ---- 2. chapterSharePath: the single canonical shareable form -------------
  ok(chapterSharePath('the-neural-wars-book-1', 0) === '/reader/the-neural-wars-book-1/1', 'share path: first chapter is /1');
  ok(chapterSharePath('the-neural-wars-book-1', 16) === '/reader/the-neural-wars-book-1/17', 'share path: index 16 -> /17 (1-based)');
  ok(chapterSharePath('the-neural-wars-book-2', 4.9) === '/reader/the-neural-wars-book-2/5', 'share path: fractional index floors');
  ok(chapterSharePath('the-neural-wars-book-2', -1) === '/reader/the-neural-wars-book-2/1', 'share path: negative index clamps to /1');
  ok(chapterSharePath('the-neural-wars-book-2', Number.NaN) === '/reader/the-neural-wars-book-2/1', 'share path: NaN index clamps to /1');
  ok(/^\/reader\/[a-z0-9-]+\/\d+$/.test(chapterSharePath('the-neural-wars-book-1', 3)), 'share path: shape is /reader/:bookId/:chapter');
}

// ---- 3. route + mount wiring (App.tsx) -------------------------------------
ok(
  appCode.includes('path="/reader/:bookId/:chapter"'),
  'App.tsx declares the /reader/:bookId/:chapter route',
);
ok(
  /initialChapterParam=\{chapter\}/.test(appCode),
  'ReaderPage passes the raw :chapter param into the reader',
);
ok(
  /syncAddressBar/.test(appCode),
  'ReaderPage opts the route mount into shareable address-bar sync',
);
ok(
  appCode.includes('path="/reader/:bookId"') && appCode.includes('path="/reader"'),
  'book-level and plain /reader routes preserved (resume-card semantics intact)',
);

// ---- 4. reader wiring (KindleReader.tsx) -----------------------------------
ok(
  /const hasExplicitChapter = initialChapterParam !== undefined;/.test(code),
  'hasExplicitChapter derives from the :chapter segment presence',
);
ok(
  /return parseChapterParam\(initialChapterParam, startChapters\.length\);/.test(code),
  'mount chapter index is parseChapterParam over the starting book chapter list',
);
ok(
  /visible: differs && !hasExplicitChapter/.test(code),
  'an explicit chapter deep link suppresses the resume card (the link IS the destination)',
);

// share button + copy semantics
const shareBody = bodyOf(code, 'const copyChapterLink', 'const shareLabel');
ok(
  /const url = `\$\{window\.location\.origin\}\$\{chapterSharePath\(selectedBook\.id, currentChapterIndex\)\}`;/.test(
    shareBody,
  ),
  'copy handler builds the canonical chapter URL from state (never a stale address bar)',
);
ok(/navigator\.clipboard && navigator\.clipboard\.writeText/.test(shareBody), 'copy handler uses the clipboard API');
ok(/await navigator\.clipboard\.writeText\(url\)/.test(shareBody), 'copy handler writes the URL');
ok(/setShareState\(copied \? 'copied' : 'failed'\)/.test(shareBody), 'copy handler reports copied vs failed');
ok(/window\.setTimeout\(\(\) => setShareState\('idle'\), 2200\)/.test(shareBody), 'copy feedback resets after a timeout');
ok(/useEffect\(\s*\(\) => \(\) => \{\s*if \(shareTimerRef\.current !== null\) window\.clearTimeout/.test(code), 'share feedback timer is cleaned up on unmount');

ok(/onClick=\{copyChapterLink\}/.test(code), 'share button wired to copyChapterLink');
ok(/aria-live="polite"/.test(code), 'share feedback announces politely to screen readers');
ok(/aria-label=\{t\('reader_share_link'\)\}/.test(code), 'share button label uses t()');
ok(
  /shareState === 'copied'\s*\?\s*t\('reader_share_copied'\)[\s\S]*?t\('reader_share_failed'\)[\s\S]*?t\('reader_share_link'\)/.test(
    code,
  ),
  'share button feedback covers copied / failed / idle via t()',
);

// address-bar sync
const syncBody = bodyOf(code, 'if (!syncAddressBar) return;', 'const bookIndex');
ok(/window\.history\.replaceState\(null, '', chapterSharePath\(selectedBook\.id, currentChapterIndex\)\);/.test(syncBody), 'address bar syncs to the shareable chapter path via history.replaceState');
ok(
  /\[syncAddressBar, selectedBook\.id, currentChapterIndex\]/.test(syncBody),
  'address bar syncs whenever the visible book/chapter changes',
);
ok(
  /syncAddressBar = false,/.test(code) && /onBackToPortal/.test(code),
  'portal tab mount stays exempt from address-bar sync (opt-in flag)',
);

// ---- 5. unfurl fix (vercel.json + routeSeo) --------------------------------
const rewrites = vercel.rewrites || [];
ok(
  rewrites.some((w) => w.source === '/reader/(.*)' && w.destination === '/reader.html'),
  "vercel.json: /reader/(.*) rewrites to /reader.html (deep links carry reader meta, not home meta)",
);
ok(
  seoCode.includes("clean.startsWith('/reader/')"),
  'routeSeo shares the /reader meta with parameterized /reader/* deep links',
);

// ---- 6. i18n parity --------------------------------------------------------
for (const key of ['reader_share_link', 'reader_share_copied', 'reader_share_failed']) {
  ok(typeof en[key] === 'string' && en[key].length > 0, `en.json has ${key}`);
  ok(typeof es[key] === 'string' && es[key].length > 0, `es.json has ${key}`);
  ok(new RegExp(`\\b${key}: string;`).test(translations), `TranslationKeys has ${key}`);
  ok(readerRaw.includes(`t('${key}')`), `KindleReader uses ${key} via t()`);
}

// ---- report ----------------------------------------------------------------
if (problems.length) {
  console.error(`check-reader-deeplink: FAIL — ${problems.length} problem(s) of ${checks} checks`);
  for (const p of problems) console.error('  ✗ ' + p);
  process.exit(1);
}
console.log(`check-reader-deeplink: OK — ${checks}/${checks} checks`);
