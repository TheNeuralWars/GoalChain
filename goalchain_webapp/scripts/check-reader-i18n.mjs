#!/usr/bin/env node
/**
 * Reader i18n guard — run via `npm run check:reader-i18n`.
 *
 * Guards against the bug class the 2026-12-24 auto-improve run fixed: the
 * free-book reader (`/reader`, the English-marketed funnel page) rendered
 * hardcoded Spanish chrome and hardcoded its reading language to `es`,
 * ignoring the app's i18n system.
 *
 * Rules:
 *   1. KindleReader.tsx wires the app i18n: `useTranslation()` is imported and
 *      called, the reading-language state initializes from `language`, and the
 *      reader's own toggle locks it (`contentLangLocked`).
 *   2. No hardcoded user language in KindleReader.tsx: after stripping comments,
 *      no string literal or JSX text may carry Spanish diacritics or a curated
 *      Spanish-word marker (they must come from the dictionaries via t()).
 *   3. Raw literal user-facing attributes (`title="…"`, `aria-label="…"`,
 *      `placeholder="…"`, `alt="…"`) are forbidden in KindleReader.tsx — they
 *      must be `{t('…')}` expressions. Literal JSX text is allowed only when it
 *      is language-neutral (symbols/emoji/numbers only, or the small allowlist).
 *   4. Every `reader_*` key referenced anywhere in src/ exists in BOTH
 *      locales/en.json and locales/es.json (and never renders as a raw key).
 *
 * Usage: node scripts/check-reader-i18n.mjs   (from goalchain_webapp/)
 */

import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, dirname, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const WEBAPP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const SRC = join(WEBAPP_ROOT, 'src');
const READER = join(SRC, 'ui/KindleReader.tsx');

const en = JSON.parse(readFileSync(join(SRC, 'i18n/locales/en.json'), 'utf8'));
const es = JSON.parse(readFileSync(join(SRC, 'i18n/locales/es.json'), 'utf8'));

const problems = [];
let checks = 0;
const ok = (cond, msg) => {
  checks += 1;
  if (!cond) problems.push(msg);
};

const raw = readFileSync(READER, 'utf8');
// Strip comments so explanatory prose cannot trip the language rules.
const code = raw.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1');

// ---- 1. app-i18n wiring ----------------------------------------------------
ok(/import\s*{[^}]*useTranslation[^}]*}\s*from\s*'..\/i18n\/index'/.test(code),
  'KindleReader.tsx must import useTranslation from ../i18n/index');
ok(/const\s*{\s*t,\s*language\s*}\s*=\s*useTranslation\(\)/.test(code),
  "KindleReader.tsx must call `const { t, language } = useTranslation()`");
ok(/useState<'es' \| 'en'>\(language\)/.test(code),
  "reading-language state must initialize from the app language: `useState<'es' | 'en'>(language)`");
ok(!/useState<'es' \| 'en'>\('es'\)/.test(code),
  "reading-language must not hardcode 'es' as its initial value");
ok(/contentLangLocked\.current = true/.test(code),
  "the reader's ES/EN toggle must lock the reading language (contentLangLocked.current = true)");
ok(/if \(!contentLangLocked\.current\) setCurrentLang\(language\)/.test(code),
  'a language-follow effect must sync the reading language with the app language');

// ---- 2. no hardcoded Spanish ----------------------------------------------
const spanishDiacritics = /[áéíóúüñ¿¡]/i;
const spanishWords = /\b(Cap[ií]tulos?|Seleccionar|Pausar|Reanudar|Detener|Narraci[oó]n|Narrando|Velocidad|Tama[nñ]o|Tipograf[ií]a|Lectura|Salir|Tabla|Contenidos|palabras|Iniciar|Sintetizando|Activar|Arm[oó]nico|Ondas|Activo|Neuronales|Navegador|Idioma|Alternar|Audiolibro|Escuchar|Volver|Completo|Realistas|Nativa|Anterior|Siguiente|Audiolibro|Cargando|de lectura|Tema|C[oó]smico|Claro)\b/i;
const diacriticLines = [];
const wordLines = [];
code.split('\n').forEach((line, i) => {
  if (spanishDiacritics.test(line)) diacriticLines.push(`${i + 1}: ${line.trim().slice(0, 80)}`);
  if (spanishWords.test(line)) wordLines.push(`${i + 1}: ${line.trim().slice(0, 80)}`);
});
ok(diacriticLines.length === 0,
  `Spanish diacritics in KindleReader.tsx (move to dictionaries): ${diacriticLines.join(' | ')}`);
ok(wordLines.length === 0,
  `Spanish UI words in KindleReader.tsx (move to dictionaries): ${wordLines.join(' | ')}`);

// ---- 3. no raw literal user-facing strings --------------------------------
// Literal user-facing attributes are forbidden outright.
const attrLiteral = /\b(title|aria-label|placeholder|alt)=("|')(.*?)\2/g;
const badAttrs = [...code.matchAll(attrLiteral)].map((m) => `${m[1]}="${m[3]}"`);
ok(badAttrs.length === 0,
  `literal user-facing attributes in KindleReader.tsx (use {t('…')}): ${badAttrs.join(' | ')}`);

// JSX text nodes live on their own lines (e.g. `▶ Portal`). A line is a
// candidate when it carries letters but none of the code punctuation that
// would place it inside an expression, attribute or style object.
const allowlist = new Set([
  'Aa', 'A-', 'A+', '◀ Portal', '🇪🇸 ES', '🇺🇸 EN', '⤢ Zen', 'Solfeggio 432 Hz',
  'Serif', 'Sans', 'Mono',
]);
const isLanguageNeutral = (s) =>
  allowlist.has(s) || !/[A-Za-zÀ-ÿ]/.test(s);
const badText = [];
for (const line of code.split('\n')) {
  const s = line.trim();
  if (!s || !/[A-Za-zÀ-ÿ]/.test(s)) continue;
  if (/[{}<>=;:()"'`]/.test(s)) continue; // code / expressions / attributes
  if (/^[A-Za-z_$][A-Za-z0-9_$]*\s*,?$/.test(s)) continue; // bare identifier (props/args)
  if (!isLanguageNeutral(s)) badText.push(s);
}
ok(badText.length === 0,
  `hardcoded JSX text in KindleReader.tsx (use {t('…')} or extend the allowlist): ${badText.join(' | ')}`);

// ---- 4. every reader_* key exists in both locales ---------------------------
function* walk(dir) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) yield* walk(p);
    else if (/\.(ts|tsx)$/.test(entry)) yield p;
  }
}
const usedKeys = new Map(); // key -> files
for (const file of walk(SRC)) {
  const text = readFileSync(file, 'utf8');
  for (const m of text.matchAll(/'(reader_[a-z0-9_]+)'/g)) {
    if (!usedKeys.has(m[1])) usedKeys.set(m[1], new Set());
    usedKeys.get(m[1]).add(relative(WEBAPP_ROOT, file));
  }
}
checks += 1;
if (usedKeys.size === 0) problems.push('no reader_* keys referenced in src/ — KindleReader i18n wiring missing?');
for (const [key, files] of usedKeys) {
  ok(key in en, `missing from en.json: '${key}' (${[...files].join(', ')})`);
  ok(key in es, `missing from es.json: '${key}' (${[...files].join(', ')})`);
}

// ---- report ----------------------------------------------------------------
if (problems.length) {
  console.error(`check:reader-i18n FAILED — ${problems.length} problem(s):\n`);
  for (const p of problems) console.error(`  ✗ ${p}`);
  process.exit(1);
}
console.log(`check:reader-i18n OK — ${checks} checks passed`);
