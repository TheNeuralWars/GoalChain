#!/usr/bin/env node
/**
 * dashboard-facts checker — run via `npm run check:dashboard-facts`.
 *
 * Guards the /dashboard welcome-hero public figures (auto-improve 2026-12-28):
 * the hero used to hardcode invented stats ("1240" players/clubs/matches) on a
 * public sitemap route. The figures now come from src/config/publicFacts.ts and
 * must stay equal to their REAL data sources:
 *
 *   1. GENESIS_PLAYERS_TOTAL  == length of public/assets/data/players.json
 *      (the Genesis Squad source of truth the /coleccion gallery renders)
 *   2. SAGA_BOOKS_TOTAL       == THE_NEURAL_WARS_BOOKS.length (src/ui/booksData.ts)
 *   3. SAGA_CHAPTERS_TOTAL    == sum of per-book chapter counts (booksData.ts)
 *
 * Plus wiring guards:
 *   - every hero stat value renders a publicFacts constant (no bare numbers)
 *   - no placeholder figure (the old "1240") anywhere in src/
 *   - EconomyConfigBanner has no hardcoded user-facing strings (all i18n)
 *   - the stat links only target real public routes
 *
 * Usage: node scripts/check-dashboard-facts.mjs   (from goalchain_webapp/)
 */

import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const WEBAPP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const problems = [];
const checks = [];
const check = (name, pass, detail = '') => {
  checks.push({ name, pass: !!pass, detail });
  if (!pass) problems.push(`${name}${detail ? ` — ${detail}` : ''}`);
};

// ---- real data sources -----------------------------------------------------
const players = JSON.parse(
  readFileSync(join(WEBAPP_ROOT, 'public/assets/data/players.json'), 'utf8'),
);
const booksMod = await import(join(WEBAPP_ROOT, 'src/ui/booksData.ts'));
const books = booksMod.THE_NEURAL_WARS_BOOKS;
const realPlayers = Array.isArray(players) ? players.length : -1;
const realBooks = books.length;
const realChapters = books.reduce((n, b) => n + b.chapters.en.length, 0);

// ---- claimed facts ---------------------------------------------------------
const factsSrc = readFileSync(join(WEBAPP_ROOT, 'src/config/publicFacts.ts'), 'utf8');
const claimed = {};
for (const m of factsSrc.matchAll(/export const (\w+) = (\d+);/g)) claimed[m[1]] = Number(m[2]);

check('publicFacts exports GENESIS_PLAYERS_TOTAL', 'GENESIS_PLAYERS_TOTAL' in claimed);
check('publicFacts exports SAGA_BOOKS_TOTAL', 'SAGA_BOOKS_TOTAL' in claimed);
check('publicFacts exports SAGA_CHAPTERS_TOTAL', 'SAGA_CHAPTERS_TOTAL' in claimed);
check(
  `GENESIS_PLAYERS_TOTAL (${claimed.GENESIS_PLAYERS_TOTAL}) == players.json length (${realPlayers})`,
  claimed.GENESIS_PLAYERS_TOTAL === realPlayers,
);
check(
  `SAGA_BOOKS_TOTAL (${claimed.SAGA_BOOKS_TOTAL}) == THE_NEURAL_WARS_BOOKS.length (${realBooks})`,
  claimed.SAGA_BOOKS_TOTAL === realBooks,
);
check(
  `SAGA_CHAPTERS_TOTAL (${claimed.SAGA_CHAPTERS_TOTAL}) == booksData chapter count (${realChapters})`,
  claimed.SAGA_CHAPTERS_TOTAL === realChapters,
);

// ---- wiring guards ---------------------------------------------------------
const dashSrc = readFileSync(join(WEBAPP_ROOT, 'src/ui/DashboardGrid.tsx'), 'utf8');
for (const name of ['GENESIS_PLAYERS_TOTAL', 'SAGA_BOOKS_TOTAL', 'SAGA_CHAPTERS_TOTAL']) {
  check(`DashboardGrid renders {${name}}`, dashSrc.includes(`{${name}}`));
}
check(
  'hero-stat-val spans carry no bare numeric literals',
  !/<span className="hero-stat-val">\d/.test(dashSrc),
);

// scan every source file for the old placeholder figure
function* walk(dir) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) yield* walk(p);
    else if (/\.(ts|tsx)$/.test(entry)) yield p;
  }
}
let placeholderHits = [];
for (const f of walk(join(WEBAPP_ROOT, 'src'))) {
  const s = readFileSync(f, 'utf8');
  if (/(^|[^\d])1240([^\d]|$)/.test(s)) placeholderHits.push(f);
}
check('no 1240 placeholder figure anywhere in src/', placeholderHits.length === 0, placeholderHits.join(', '));

const bannerSrc = readFileSync(join(WEBAPP_ROOT, 'src/ui/EconomyConfigBanner.tsx'), 'utf8');
check('EconomyConfigBanner calls useTranslation', /useTranslation\(\)/.test(bannerSrc));
check(
  'EconomyConfigBanner has no hardcoded Spanish chrome',
  !/Economía|Alineada|Drift detectado|No se pudo cargar/.test(bannerSrc),
);
check(
  'EconomyConfigBanner reserves its layout slot while loading',
  /economy-banner--loading/.test(bannerSrc),
);

const appSrc = readFileSync(join(WEBAPP_ROOT, 'src/ui/App.tsx'), 'utf8');
for (const route of ['/coleccion', '/reader']) {
  check(
    `stat link target route ${route} exists`,
    new RegExp(`path="${route}"`).test(appSrc),
  );
}

// ---- report ----------------------------------------------------------------
for (const c of checks) console.log(`${c.pass ? 'PASS' : 'FAIL'}  ${c.name}`);
console.log(`\n${checks.length} checks, ${problems.length} problem(s)`);
if (problems.length) {
  console.log(problems.map((p) => ` - ${p}`).join('\n'));
  process.exit(1);
}
