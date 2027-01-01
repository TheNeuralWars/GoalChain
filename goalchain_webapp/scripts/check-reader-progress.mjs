// check-reader-progress.mjs — guards the reader's reading-progress memory
// (auto-improve 2027-01-01). Run via `npm run check:reader-progress`.
//
// Bug class guarded: /reader had no notion of which chapters the reader has
// finished — the TOC could not show progress and a returning reader could not
// see how far they are. The fix persists finished chapter indices per book
// under one localStorage key (`gc_reader_read`, src/ui/readerProgress.ts) and
// surfaces them in the TOC drawer (read markers + a per-book progress line).
// Rules:
//   1. All read-state handling lives in src/ui/readerProgress.ts (pure, unit-
//      tested below): load validates/clamps/dedupes every entry so a stale or
//      corrupted entry cannot crash the reader or reference a chapter past a
//      book's end; save is best-effort (private mode / quota never throws);
//      markChapterRead is idempotent and returns the same reference when
//      nothing changes (no re-render, no persistence write).
//   2. A chapter is marked read ONLY by real reading signals: reaching
//      READ_SCROLL_THRESHOLD in the reading pane, or the explicit forward
//      navigation (Next button / ArrowRight = finished). TOC jumps and
//      backward moves (goToChapter) never mark — browsing is not reading.
//   3. The read-state is read synchronously at mount (the TOC progress must be
//      right at first open) and persisted only when the state really changes —
//      a passive visit writes nothing.
//   4. TOC progress/markers show computed data only (readCount/isChapterRead
//      over the stored state — no hardcoded figures) and every label goes
//      through the app i18n (reader_toc_read_progress + reader_chapter_read in
//      en + es + TranslationKeys).
//
// Usage: node scripts/check-reader-progress.mjs   (from goalchain_webapp/)
// Exit 0 = all checks pass.

import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const WEBAPP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const SRC = join(WEBAPP_ROOT, 'src');
const READER = join(SRC, 'ui/KindleReader.tsx');
const MODULE = join(SRC, 'ui/readerProgress.ts');

const en = JSON.parse(readFileSync(join(SRC, 'i18n/locales/en.json'), 'utf8'));
const es = JSON.parse(readFileSync(join(SRC, 'i18n/locales/es.json'), 'utf8'));
const translations = readFileSync(join(SRC, 'i18n/translations.ts'), 'utf8');

const problems = [];
let checks = 0;
const ok = (cond, msg) => {
  checks += 1;
  if (!cond) problems.push(msg);
};

const raw = readFileSync(READER, 'utf8');
// Strip comments so explanatory prose cannot satisfy a wiring check.
const code = raw.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1');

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
  ok(true, 'readerProgress.ts imports under plain Node type-stripping');
} catch (e) {
  ok(false, `readerProgress.ts missing or unimportable: ${e.message}`);
}

if (mod) {
  const { loadReadState, saveReadState, markChapterRead, isChapterRead, readCount, READER_READ_KEY, READ_SCROLL_THRESHOLD } = mod;
  ok(READER_READ_KEY === 'gc_reader_read', "READER_READ_KEY pinned to 'gc_reader_read'");
  ok(READ_SCROLL_THRESHOLD === 90, 'READ_SCROLL_THRESHOLD pinned to 90');

  // ---- 1. load: everything validated/clamped/deduped ------------------------
  const counts = { 'book-a': 5, 'book-b': 2 };
  globalThis.localStorage = {
    _data: {},
    getItem(k) { return Object.prototype.hasOwnProperty.call(this._data, k) ? this._data[k] : null; },
    setItem(k, v) { this._data[k] = String(v); },
    removeItem(k) { delete this._data[k]; },
  };

  const loadWith = (rawValue) => {
    globalThis.localStorage._data = {};
    if (rawValue !== null) globalThis.localStorage.setItem(READER_READ_KEY, rawValue);
    return loadReadState(counts);
  };

  ok(JSON.stringify(loadWith(null)) === '{}', 'load: missing key -> empty state');
  ok(JSON.stringify(loadWith('{corrupt')) === '{}', 'load: corrupt JSON -> empty state (never throws)');
  ok(JSON.stringify(loadWith('[1,2]')) === '{}', 'load: top-level array -> empty state');
  ok(JSON.stringify(loadWith('"str"')) === '{}', 'load: top-level string -> empty state');
  ok(JSON.stringify(loadWith('{"book-a":"nope"}')) === '{}', 'load: non-array book value dropped');
  ok(JSON.stringify(loadWith('{"unknown-book":[0]}')) === '{}', 'load: unknown book id dropped');
  ok(JSON.stringify(loadWith('{"book-a":[0,2,4]}')) === JSON.stringify({ 'book-a': [0, 2, 4] }), 'load: valid indices kept');
  ok(JSON.stringify(loadWith('{"book-a":[4,2,0,2,2]}')) === JSON.stringify({ 'book-a': [0, 2, 4] }), 'load: deduped and sorted');
  ok(JSON.stringify(loadWith('{"book-a":[0,0,99,-1,1.5,"x",null,2]}')) === JSON.stringify({ 'book-a': [0, 2] }), 'load: out-of-range / non-integer / non-number entries dropped');
  ok(JSON.stringify(loadWith('{"book-b":[0,1,5]}')) === JSON.stringify({ 'book-b': [0, 1] }), 'load: clamps to the per-book chapter count');

  // ---- 2. mark: idempotent, range-checked, same-reference no-ops -----------
  const s0 = {};
  const s1 = markChapterRead(s0, 'book-a', 2, 5);
  ok(JSON.stringify(s1) === JSON.stringify({ 'book-a': [2] }), 'mark: adds the chapter');
  ok(s1 !== s0, 'mark: returns a new state object on change');
  ok(markChapterRead(s1, 'book-a', 2, 5) === s1, 'mark: re-marking is a same-reference no-op');
  ok(markChapterRead(s1, 'book-a', 9, 5) === s1, 'mark: index >= chapterCount is a no-op');
  ok(markChapterRead(s1, 'book-a', -1, 5) === s1, 'mark: negative index is a no-op');
  ok(markChapterRead(s1, 'book-a', NaN, 5) === s1, 'mark: non-finite index is a no-op');
  const s2 = markChapterRead(s1, 'book-a', 0, 5);
  ok(JSON.stringify(s2) === JSON.stringify({ 'book-a': [0, 2] }), 'mark: multiple chapters accumulate sorted');

  // ---- 3. queries ----------------------------------------------------------
  ok(isChapterRead(s2, 'book-a', 2) === true, 'isChapterRead: true for a read chapter');
  ok(isChapterRead(s2, 'book-a', 1) === false, 'isChapterRead: false for an unread chapter');
  ok(isChapterRead(s2, 'unknown', 0) === false, 'isChapterRead: false for an unknown book');
  ok(readCount(s2, 'book-a', 5) === 2, 'readCount: counts read chapters');
  ok(readCount({}, 'book-a', 5) === 0, 'readCount: 0 for empty state');
  ok(readCount({ 'book-a': [0, 0, 99, -3] }, 'book-a', 5) === 1, 'readCount: ignores invalid entries');

  // ---- 4. save: hardened, writes the one key -------------------------------
  ok(typeof saveReadState === 'function', 'saveReadState helper exists');
  globalThis.localStorage._data = {};
  saveReadState({ 'book-a': [1] });
  ok(globalThis.localStorage.getItem(READER_READ_KEY) === JSON.stringify({ 'book-a': [1] }), 'save: writes the read key');
  const brokenStorage = {
    getItem() { throw new Error('denied'); },
    setItem() { throw new Error('denied'); },
  };
  globalThis.localStorage = brokenStorage;
  let threw = false;
  try { saveReadState({ 'book-a': [1] }); loadReadState(counts); } catch { threw = true; }
  ok(!threw, 'save/load: throwing storage (private mode) never propagates');
}

// ---- 5. KindleReader wiring -------------------------------------------------
ok(code.includes("from './readerProgress'"), 'KindleReader imports the shared read-state module');
ok(
  /const LIBRARY_CHAPTER_COUNTS: Record<string, number> = Object\.fromEntries\(\s*THE_NEURAL_WARS_BOOKS\.map\(\(b\) => \[b\.id, Math\.max\(b\.chapters\.es\.length, b\.chapters\.en\.length\)\]\)/.test(code),
  'chapter counts per book derived from booksData (max across languages) — no hardcoded totals',
);
ok(
  /const \[readState, setReadState\] = useState<ReadState>\(\(\) => loadReadState\(LIBRARY_CHAPTER_COUNTS\)\)/.test(code),
  'read-state read synchronously in a useState initializer (first TOC open is already correct)',
);

const persistBody = bodyOf(code, 'readStateInitialized', 'setCurrentLang(language)');
ok(/if \(!readStateInitialized\.current\) \{[\s\S]*readStateInitialized\.current = true;[\s\S]*return;[\s\S]*\}/.test(persistBody), 'persistence skips the first run (a passive visit writes nothing)');
ok(/saveReadState\(readState\);/.test(persistBody) && /\}, \[readState\]\)/.test(persistBody), 'read-state persisted via saveReadState on real changes only');

const markBody = bodyOf(code, 'const markCurrentChapterRead', 'const bookIndex = THE_NEURAL_WARS_BOOKS');
ok(/setReadState\(\(prev\) => markChapterRead\(prev, selectedBook\.id, currentChapterIndex, chapters\.length\)\)/.test(markBody), 'markCurrentChapterRead marks the chapter on screen through markChapterRead');

const scrollBody = bodyOf(code, 'const handleScroll', 'if (!posSaveArmed.current) return;');
ok(/if \(scrollHeight <= clientHeight\)/.test(scrollBody), 'scroll handler keeps the short-content branch');
ok(/markCurrentChapterRead\(\);/.test(scrollBody), 'scroll handler can mark the current chapter');
ok(/const pct = Math\.min\(100, Math\.max\(0, Math\.round\(progress\)\)\)/.test(scrollBody), 'scroll fraction is clamped/rounded before use');
ok(/if \(pct >= READ_SCROLL_THRESHOLD\) markCurrentChapterRead\(\);/.test(scrollBody), 'reaching READ_SCROLL_THRESHOLD marks the chapter read');

const advanceBody = bodyOf(code, 'const advanceChapter', 'const handleKeyDown');
ok(/markCurrentChapterRead\(\);[\s\S]*goToChapter\(currentChapterIndex \+ 1\)/.test(advanceBody), 'advanceChapter marks read, then moves forward');
ok(/if \(currentChapterIndex >= chapters\.length - 1\) return;/.test(advanceBody), 'advanceChapter refuses to move past the last chapter');

const keyBody = bodyOf(code, 'const handleKeyDown', 'const goToChapter = (index');
ok(/e\.key === 'ArrowRight'[\s\S]*advanceChapter\(\)/.test(keyBody), 'ArrowRight uses advanceChapter (marks read)');
ok(/e\.key === 'ArrowLeft'[\s\S]*goToChapter\(currentChapterIndex - 1\)/.test(keyBody), 'ArrowLeft uses goToChapter (never marks read)');

const goToBody = bodyOf(code, 'const goToChapter = (index', 'const continueToNextBook');
ok(!goToBody.includes('markCurrentChapterRead'), 'goToChapter (TOC jumps) never marks chapters read');

ok(/onClick=\{advanceChapter\}/.test(code), 'Next chapter button wired to advanceChapter');
ok(/onClick=\{\(\) => goToChapter\(idx\)\}/.test(code), 'TOC rows still jump via goToChapter');

// ---- 6. TOC progress surface -----------------------------------------------
const tocBody = bodyOf(code, 'isTocOpen && (', '<main');
ok(/t\('reader_toc_read_progress', \{ n: bookReadCount, total: chapters\.length \}\)/.test(tocBody), 'TOC progress line uses the i18n key with computed n/total');
ok(/role="progressbar"/.test(tocBody) && /aria-valuenow=\{bookReadCount\}/.test(tocBody), 'progress bar carries progressbar ARIA with the real count');
ok(/width: `\$\{chapters\.length > 0 \? \(bookReadCount \/ chapters\.length\) \* 100 : 0\}%`/.test(tocBody), 'progress bar width derived from readCount/total');
ok(/isChapterRead\(readState, selectedBook\.id, idx\)/.test(tocBody), 'TOC rows derive the read marker from the stored state');
ok(/aria-label=\{t\('reader_chapter_read'\)\}/.test(tocBody) && /title=\{t\('reader_chapter_read'\)\}/.test(tocBody), 'read marker label goes through the i18n key');
ok(/role="img"/.test(tocBody), 'read marker exposes an img role for screen readers');

// ---- 7. i18n parity ---------------------------------------------------------
for (const key of ['reader_toc_read_progress', 'reader_chapter_read']) {
  ok(typeof en[key] === 'string' && en[key].length > 0, `en.json carries ${key}`);
  ok(typeof es[key] === 'string' && es[key].length > 0, `es.json carries ${key}`);
  ok(new RegExp(`^\\s*${key}: string;`, 'm').test(translations), `TranslationKeys carries ${key}`);
}
ok(/\{n\}/.test(en.reader_toc_read_progress) && /\{total\}/.test(en.reader_toc_read_progress), 'en progress string interpolates {n} and {total}');
ok(/\{n\}/.test(es.reader_toc_read_progress) && /\{total\}/.test(es.reader_toc_read_progress), 'es progress string interpolates {n} and {total}');

// ---- report -----------------------------------------------------------------
if (problems.length > 0) {
  console.error(`check:reader-progress: FAIL — ${problems.length} problem(s)`);
  for (const p of problems) console.error(`  - ${p}`);
  process.exit(1);
}
console.log(`check:reader-progress: PASS — ${checks} checks`);
