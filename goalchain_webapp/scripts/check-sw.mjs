#!/usr/bin/env node
/**
 * Service worker offline/cache-correctness gate — `npm run check:sw`.
 *
 * Guards the 2026-12-27 fix for the three sw.js bugs reported by the 2026-12-25
 * auto-improve run:
 *
 *   1. DUPLICATE `activate` LISTENER — two handlers pruned old caches twice.
 *   2. NON-OK RESPONSES CACHED — navigations/API stored 404/5xx responses
 *      unconditionally, so a cached error page could be served as the page.
 *   3. BROKEN OFFLINE FALLBACKS — `return networkFetch || new Response(...)`
 *      always returned the promise (never the fallback): when the fetch
 *      rejected, respondWith resolved to `null` and threw a TypeError instead
 *      of answering offline; the API branch's `caches.match(request)` could
 *      resolve to `undefined` the same way.
 *
 * Enforced invariants:
 *   - exactly one listener per SW event (install/activate/fetch/message);
 *   - every `cache.put(` is preceded by an `res.ok` guard in its handler;
 *   - a shared 503 `offlineResponse()` fallback exists and terminates all three
 *     offline paths (navigations, API, assets);
 *   - no truthy-promise `networkFetch ||` fallback pattern; the uncached asset
 *     path awaits the network promise before falling back.
 *
 * Usage: node scripts/check-sw.mjs   (from goalchain_webapp/)
 * Env:   SW_PATH — override the sw.js location (used by the negative test).
 */
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';

const WEBAPP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const SW_PATH = process.env.SW_PATH || join(WEBAPP_ROOT, 'public', 'sw.js');

const sw = readFileSync(SW_PATH, 'utf8');
const problems = [];
const ok = (cond, label) => {
  if (cond) console.log(`  PASS  ${label}`);
  else problems.push(label);
};

console.log(`sw.js gate (${SW_PATH}):`);

// ---- 0. syntax -------------------------------------------------------------
let parses = true;
try {
  execFileSync(process.execPath, ['--check', SW_PATH], { stdio: 'pipe' });
} catch {
  parses = false;
}
ok(parses, 'sw.js parses as plain service-worker script (node --check)');

// ---- 1. one listener per event ---------------------------------------------
const count = (ev) => (sw.match(new RegExp(`self\\.addEventListener\\(\\s*['"]${ev}['"]`, 'g')) || []).length;
for (const ev of ['install', 'activate', 'fetch', 'message']) {
  ok(count(ev) === 1, `exactly one '${ev}' listener (found ${count(ev)})`);
}

// ---- 2. every cache write is guarded by res.ok ------------------------------
// Match Cache-API write sites by their target arg (`x.put(request, …)`) so a
// renamed cache variable can't hide a write from the gate.
const putSpots = [...sw.matchAll(/\.put\(\s*request/g)].map((m) => m.index);
ok(putSpots.length > 0, `cache writes exist (found ${putSpots.length} x.put(request, …))`);
for (const idx of putSpots) {
  const window = sw.slice(Math.max(0, idx - 260), idx);
  ok(/res\.ok/.test(window), `cache write at char ${idx} is guarded by an res.ok check`);
}

// ---- 3. offline fallbacks always terminate in a Response --------------------
ok(
  /const\s+offlineResponse\s*=\s*\(\)\s*=>\s*new\s+Response\(/.test(sw),
  'offlineResponse() helper constructs a Response fallback',
);
ok(
  /offlineResponse\s*=\s*\(\)\s*=>\s*new\s+Response\([\s\S]{0,200}?status:\s*503/.test(sw),
  'offlineResponse() answers with status 503',
);
// Count fallback uses in code only (comment mentions don't count).
const codeLines = sw.split('\n').filter((l) => !/^\s*(\/\/|\*)/.test(l)).join('\n');
const fallbackUses = (codeLines.match(/offlineResponse\(\)/g) || []).length;
ok(fallbackUses >= 3, `offline fallback terminates every offline path (nav/API/asset) — ${fallbackUses} uses`);

// ---- 4. no truthy-promise fallback bug -------------------------------------
ok(!/networkFetch\s*\|\|/.test(sw), 'no truthy-promise `networkFetch ||` fallback (always returned the promise)');
ok(
  /return\s+networkFetch\.then\(\s*\(res\)\s*=>\s*res\s*\|\|\s*offlineResponse\(\)/.test(sw),
  'uncached asset path awaits the network promise, then falls back to offlineResponse()',
);
ok(
  /catch\(\(\)\s*=>\s*caches\.match\(request\)\.then\(\s*\(m\)\s*=>\s*m\s*\|\|\s*offlineResponse\(\)\s*\)/.test(sw),
  'API offline path falls back to offlineResponse() when nothing is cached',
);
ok(
  /\.then\(\s*\(m\)\s*=>\s*m\s*\|\|\s*caches\.match\('\/index\.html'\)\s*\)\s*\.then\(\s*\(m\)\s*=>\s*m\s*\|\|\s*offlineResponse\(\)/.test(sw),
  'navigation offline path ends in index.html or offlineResponse()',
);

// ---- 5. regression guards on the surrounding SW contract -------------------
ok(/self\.skipWaiting\(\)/.test(sw), 'skipWaiting still activates without waiting for tab close');
ok(/self\.clients\.claim\(\)/.test(sw), 'clients.claim still takes control immediately');
ok(/cache\.addAll\(ASSET_URLS\)\.catch\(/.test(sw), 'install pre-cache stays best-effort (addAll().catch)');
ok(
  /url\.origin\s*(===|!==)\s*self\.location\.origin/.test(sw) &&
    !/url\.origin\.startsWith\(/.test(sw),
  'same-origin check is exact (=== / !==, not startsWith)',
);

// ---- verdict ----------------------------------------------------------------
if (problems.length) {
  console.log(`\nFAIL — ${problems.length} problem(s):`);
  for (const p of problems) console.log(`  - ${p}`);
  process.exit(1);
}
console.log('\nPASS — all checks green.');
