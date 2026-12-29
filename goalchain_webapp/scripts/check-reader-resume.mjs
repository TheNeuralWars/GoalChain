// check-reader-resume.mjs — guards the reader's reading-position memory
// (auto-improve 2026-12-29). Run via `npm run check:reader-resume`.
//
// Bug class guarded: /reader silently restarted every visit at Book 1, Chapter
// 1, losing the reader's place. The fix persists {bookId, chapterIndex, lang,
// progress} under one localStorage key and offers it back through a resume
// card. Rules:
//   1. One storage key, read and written only through the two helpers, both
//      hardened (try/catch; the load validates/clamps every field so a stale
//      or corrupted entry cannot crash the reader or point past a book's end).
//   2. The saved place is read synchronously at mount (the resume card must be
//      in the FIRST paint — a late mount would shift the page).
//   3. Position writes are interaction-armed and never run while the resume
//      card awaits a decision: a passive visit or a dismissed card can never
//      overwrite the saved place with the chapter-1 start.
//   4. The resume CTA restores book + chapter + reading language (+ the saved
//      in-chapter scroll fraction once the text lands) and takes ownership of
//      the reading language; "Not now" hides the card without writing.
//   5. Every resume label goes through the app i18n (reader_resume_* keys in
//      en + es + TranslationKeys) — no hardcoded user-facing strings.
//
// Usage: node scripts/check-reader-resume.mjs   (from goalchain_webapp/)
// Exit 0 = all checks pass.

import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const WEBAPP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const SRC = join(WEBAPP_ROOT, 'src');
const READER = join(SRC, 'ui/KindleReader.tsx');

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

const bodyOf = (startMarker, endMarker) => {
  const start = code.indexOf(startMarker);
  if (start === -1) return '';
  const end = code.indexOf(endMarker, start + startMarker.length);
  return code.slice(start, end === -1 ? undefined : end);
};
const sliceBetween = (startMarker, endMarker) => {
  const start = code.indexOf(startMarker);
  const end = code.indexOf(endMarker);
  return start !== -1 && end !== -1 && end > start ? code.slice(start, end) : '';
};

// ---- 1. single hardened storage helpers -----------------------------------
ok(/const READER_POS_KEY = 'gc_reader_pos';/.test(code), "READER_POS_KEY constant pinned to 'gc_reader_pos'");
ok((code.match(/READER_POS_KEY/g) || []).length >= 3, 'READER_POS_KEY is the single key used by both helpers');
ok(/function loadReaderPosition\(\): ReaderPosition \| null/.test(code), 'loadReaderPosition helper exists');
ok(/localStorage\.getItem\(READER_POS_KEY\)/.test(code), 'load reads the position key');
ok(/function saveReaderPosition\(pos: ReaderPosition\): void/.test(code), 'saveReaderPosition helper exists');
ok(/localStorage\.setItem\(READER_POS_KEY, JSON\.stringify\(pos\)\)/.test(code), 'save writes the position key');

const loadBody = bodyOf('function loadReaderPosition', 'function saveReaderPosition');
const saveBody = bodyOf('function saveReaderPosition', 'interface KindleReaderProps');
ok(/try\s*{[\s\S]*}\s*catch/.test(loadBody), 'load is wrapped in try/catch (corrupt JSON never crashes)');
ok(/JSON\.parse\(raw\)/.test(loadBody), 'load parses defensively');
ok(/THE_NEURAL_WARS_BOOKS\.find/.test(loadBody), 'load validates the saved book id against the library');
ok(/Number\.isFinite\(parsed\.chapterIndex\)/.test(loadBody), 'load rejects non-numeric chapterIndex');
ok(
  /Math\.min\(\s*Math\.max\(\s*0,\s*Math\.floor\(parsed\.chapterIndex\)\s*\)/.test(loadBody),
  'load clamps chapterIndex into the saved book range',
);
ok(
  /Math\.min\(\s*100,\s*Math\.max\(\s*0,\s*parsed\.progress\)\s*\)/.test(loadBody),
  'load clamps progress into 0..100',
);
ok(/try\s*{[\s\S]*}\s*catch/.test(saveBody), 'save is wrapped in try/catch (private mode / quota never crashes)');

// ---- 2. first-paint resume state + card ------------------------------------
ok(
  /useState<\{ pos: ReaderPosition; visible: boolean \} \| null>\(\(\) => \{\s*const p = loadReaderPosition\(\);/.test(code),
  'saved place is read synchronously in a useState initializer (first paint, no late mount)',
);
ok(/const showResumeCard = Boolean\(resume && resume\.visible\);/.test(code), 'showResumeCard derives from the resume state');
ok(
  /showResumeCard && savedPos && savedBook && savedChapterMeta && \(/.test(code),
  'resume card renders only behind showResumeCard + resolved saved place',
);
ok(/onClick=\{resumeSavedPosition\}/.test(code), 'resume CTA wired to resumeSavedPosition');
ok(/onClick=\{dismissResumeCard\}/.test(code), 'dismiss button wired to dismissResumeCard');

// ---- 3. interaction-armed writes, never while the card awaits a decision ----
ok(/if \(!posSaveArmed\.current\) return;/.test(code), 'position save is gated on posSaveArmed (passive visits never write)');
ok(/if \(resume && resume\.visible\) return;/.test(code), 'position save never runs while the resume card awaits a decision');
ok(
  /saveReaderPosition\(\{\s*bookId: selectedBook\.id,\s*chapterIndex: currentChapterIndex,\s*lang: currentLang,\s*progress: scrollProgress,?\s*\}\)/.test(code),
  'save persists bookId + chapterIndex + lang + progress in one call',
);
ok(
  (code.match(/posSaveArmed\.current = true;/g) || []).length >= 5,
  'explicit navigation arms position writes (chapter change, book switch, lang switch, continue-to-next-book, resume CTA)',
);
ok(
  /if \(!resume\) posSaveArmed\.current = true;/.test(code),
  'scroll arms writes only for visitors with no saved place (a dismissed card is never clobbered by scrolling)',
);

// ---- 4. resume semantics -----------------------------------------------------
const resumeBody = bodyOf('const resumeSavedPosition', 'const dismissResumeCard');
ok(/contentLangLocked\.current = true;/.test(resumeBody), 'resume takes ownership of the reading language');
ok(/setCurrentLang\(p\.lang\);/.test(resumeBody), 'resume restores the saved reading language');
ok(/setSelectedBook\(book\);/.test(resumeBody), 'resume restores the saved book');
ok(
  /Math\.min\(Math\.max\(0, p\.chapterIndex\), chaptersInLang\.length - 1\)/.test(resumeBody) &&
    /setCurrentChapterIndex\(chapterIndex\);/.test(resumeBody),
  'resume restores the saved chapter (clamped)',
);
ok(/pendingScrollRestore\.current = p\.progress;/.test(resumeBody), 'resume queues the saved in-chapter scroll fraction');
ok(/setResume\(\(r\) => \(r \? \{ \.\.\.r, visible: false \} : r\)\);/.test(resumeBody), 'resume CTA hides the card');

const dismissBody = sliceBetween(
  'const dismissResumeCard',
  'if (pendingScrollRestore.current === null || isContentLoading) return;',
);
ok(/setResume\(\(r\) => \(r \? \{ \.\.\.r, visible: false \} : r\)\);/.test(dismissBody), 'dismiss hides the card');
ok(!/saveReaderPosition|localStorage/.test(dismissBody), 'dismiss writes nothing (the saved place stays intact)');

const goToBody = bodyOf('const goToChapter', 'const continueToNextBook');
ok(/pendingScrollRestore\.current = null;/.test(goToBody), 'a manual chapter change cancels any pending scroll restore');

const applyBody = sliceBetween('const applyScrollRestore', 'const resumeSavedPosition');
ok(/pendingScrollRestore\.current = null;/.test(applyBody), 'the pending scroll restore clears itself after use');
ok(/el\.scrollTop = \(target \/ 100\) \* max;/.test(applyBody), 'the saved in-chapter scroll fraction is restored');
ok(/handleScroll\(\);/.test(applyBody), 'the progress bar re-syncs after the restore');

const restoreEffect = sliceBetween(
  'if (pendingScrollRestore.current === null || isContentLoading) return;',
  'const themeStyles',
);
ok(/applyScrollRestore\(\);/.test(restoreEffect), 'the content-loaded effect applies the restore');
ok(/isContentLoading/.test(restoreEffect), 'the restore waits for the chapter text to land');
ok(
  /sameChapter && !isContentLoading/.test(resumeBody) && /requestAnimationFrame/.test(resumeBody),
  'a resume onto the already-rendered chapter flushes the restore on the next frame',
);

// ---- 5. i18n parity ----------------------------------------------------------
for (const key of ['reader_resume_title', 'reader_resume_cta', 'reader_resume_dismiss']) {
  ok(typeof en[key] === 'string' && en[key].length > 0, `en.json has ${key}`);
  ok(typeof es[key] === 'string' && es[key].length > 0, `es.json has ${key}`);
  ok(new RegExp(`\\b${key}: string;`).test(translations), `TranslationKeys has ${key}`);
}
ok(/t\('reader_resume_title'\)/.test(code), 'resume card label uses t()');
ok(/savedChapterMeta\.title/.test(code), 'resume card shows the real chapter title from booksData (no invented numbering)');
ok(/t\('reader_resume_cta'\)/.test(code), 'resume CTA label uses t()');
ok(/t\('reader_resume_dismiss'\)/.test(code), 'resume dismiss label uses t()');

// ---- report ------------------------------------------------------------------
if (problems.length) {
  console.error(`check-reader-resume: FAIL — ${problems.length} problem(s) of ${checks} checks`);
  for (const p of problems) console.error('  ✗ ' + p);
  process.exit(1);
}
console.log(`check-reader-resume: OK — ${checks}/${checks} checks`);
