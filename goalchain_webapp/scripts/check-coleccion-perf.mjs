#!/usr/bin/env node
/**
 * Genesis collection gallery performance gate — `npm run check:coleccion-perf`.
 *
 * Guards the 2026-12-26 fix for the /coleccion first-load disaster: the gallery
 * rendered all 528 LayeredNftCards at once (23.6 MB / 554 requests, TBT 56.8 s,
 * Lighthouse perf 38). Two invariants caused it and both are enforced here:
 *
 *   1. WINDOWED RENDERING — the gallery must only put GALLERY_PAGE_SIZE cards in
 *      the DOM at a time (`filtered.slice(0, visibleCount)`), grow the window on
 *      demand (Load more button + IntersectionObserver sentinel) and reset the
 *      window whenever the result set changes.
 *   2. LAZY MEDIA — every <img> in LayeredNftCard must be loading="lazy" +
 *      decoding="async" (two stadium backgrounds used to be eager per card) and
 *      every hover <video> must stay preload="none" (never fetched off-hover).
 *
 * Also guards the i18n wiring of the new control string (en/es/TranslationKeys
 * parity, mirroring check:i18n so a missing key can never render as a raw id).
 *
 * Usage: node scripts/check-coleccion-perf.mjs   (from goalchain_webapp/)
 */

import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const WEBAPP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const SRC = join(WEBAPP_ROOT, 'src');

const gallery = readFileSync(join(SRC, 'ui/GenesisCollectionGallery.tsx'), 'utf8');
const card = readFileSync(join(SRC, 'ui/LayeredNftCard.tsx'), 'utf8');
const en = JSON.parse(readFileSync(join(SRC, 'i18n/locales/en.json'), 'utf8'));
const es = JSON.parse(readFileSync(join(SRC, 'i18n/locales/es.json'), 'utf8'));
const translationsTs = readFileSync(join(SRC, 'i18n/translations.ts'), 'utf8');

const problems = [];
const ok = (cond, label) => {
  if (cond) console.log(`  PASS  ${label}`);
  else problems.push(label);
};

// ---- 1. windowed rendering --------------------------------------------------
console.log('GenesisCollectionGallery windowing:');
const pageSizeMatch = gallery.match(/GALLERY_PAGE_SIZE\s*=\s*(\d+)/);
const pageSize = pageSizeMatch ? Number(pageSizeMatch[1]) : NaN;
ok(pageSizeMatch !== null, 'GALLERY_PAGE_SIZE constant is defined');
ok(
  Number.isFinite(pageSize) && pageSize >= 8 && pageSize <= 48,
  `GALLERY_PAGE_SIZE is a sane window (8-48), got ${pageSize}`,
);
ok(
  gallery.includes('filtered.slice(0, visibleCount)'),
  'grid renders a window: filtered.slice(0, visibleCount)',
);
ok(
  !/filtered\.map\(/.test(gallery),
  'no unwindowed filtered.map( render of the full result set',
);
ok(
  /useState<\s*number\s*>\(\s*GALLERY_PAGE_SIZE\s*\)/.test(gallery),
  'visibleCount state initializes to GALLERY_PAGE_SIZE',
);
ok(
  /useEffect\(\s*\(\)\s*=>\s*\{\s*setVisibleCount\(GALLERY_PAGE_SIZE\);?\s*\},\s*\[\s*rarity\s*,\s*showOnlyFavs\s*,\s*q\s*,\s*players\s*\]\s*\)/s.test(
    gallery,
  ),
  'window resets on filter/search/data change ([rarity, showOnlyFavs, q, players])',
);
ok(gallery.includes('new IntersectionObserver('), 'scroll sentinel uses IntersectionObserver');
ok(/ref=\{sentinelRef\}/.test(gallery), 'sentinel element is mounted (ref={sentinelRef})');
ok(
  /<button[\s\S]{0,600}?t\('collection_load_more'\)[\s\S]{0,200}?<\/button>/.test(gallery),
  "explicit Load more button rendered with t('collection_load_more')",
);
ok(gallery.includes("import { useTranslation } from '../i18n/index'"), 'gallery wires useTranslation');
ok(
  /visibleCount < filtered\.length/.test(gallery),
  'Load more control only shows while more results remain',
);

// ---- 2. lazy media in the card ---------------------------------------------
console.log('LayeredNftCard media policy:');
const imgBlocks = [...card.matchAll(/<img\s[\s\S]*?\/>/g)].map((m) => m[0]);
const videoBlocks = [...card.matchAll(/<video\s[\s\S]*?(?:\/>|<\/video>)/g)].map((m) => m[0]);
ok(imgBlocks.length === 3, `exactly 3 <img> tags (front bg, player, back bg) — found ${imgBlocks.length}`);
ok(
  imgBlocks.every((b) => /loading="lazy"/.test(b)),
  'every <img> is loading="lazy"',
);
ok(
  imgBlocks.every((b) => /decoding="async"/.test(b)),
  'every <img> is decoding="async"',
);
ok(videoBlocks.length === 2, `exactly 2 <video> tags (front/back hover) — found ${videoBlocks.length}`);
ok(
  videoBlocks.every((b) => /preload="none"/.test(b)),
  'every hover <video> stays preload="none" (never fetched off-hover)',
);

// ---- 3. i18n wiring for the new control string ------------------------------
console.log('i18n wiring:');
for (const [label, dict] of [['en.json', en], ['es.json', es]]) {
  ok(
    typeof dict.collection_load_more === 'string' && dict.collection_load_more.trim().length > 0,
    `collection_load_more present and non-empty in ${label}`,
  );
}
ok(
  /collection_load_more:\s*string;/.test(translationsTs),
  'collection_load_more declared in TranslationKeys (translations.ts)',
);

// ---- verdict ----------------------------------------------------------------
if (problems.length) {
  console.log(`\nFAIL — ${problems.length} problem(s):`);
  for (const p of problems) console.log(`  - ${p}`);
  process.exit(1);
}
console.log('\nPASS — all checks green.');
