// check-reader-markup.mjs — guards the reader's markdown rendering
// (auto-improve 2026-12-30). Run via `npm run check:reader-markup`.
//
// Bug class guarded: the free-book reader rendered chapter text raw — literal
// `**bold**`, `*italic*` and `` `code` `` markers leaked into the page, `> `
// prefixes leaked inside blockquotes after the first line, adjacent ATX
// headings merged into one heading carrying a literal `##`, and markdown hard
// breaks were squashed. Rules:
//   1. All markup handling lives in src/ui/readerMarkdown.ts and is shared by
//      the rendered chapter body AND the audiobook paragraph list (one parser,
//      one block order — the spoken highlight cannot drift).
//   2. Inline parsing is LOSSLESS: reconstructInline(parseInline(src)) === src
//      for every fixture and every line of every chapter, so markup can be
//      re-typed but never dropped, duplicated or altered.
//   3. Block parsing: every ATX heading line is its own block (stacked
//      headings never merge), `>`-prefixed runs are quote blocks with the
//      prefix stripped, exact `---`/`***` lines are rules, hard breaks
//      (two+ trailing spaces) survive, and NO source line is ever lost.
//   4. Content fidelity: the rendered plain text of every chapter equals the
//      source text minus matched markup (cross-checked against an independent
//      regex-based reference stripper).
//   5. KindleReader.tsx renders text only through the shared parser (no raw
//      `{trimmed}` text) and both TTS engines consume the shared speakable
//      block list (no `[#*`_>]` char-class stripping).
//
// Usage: node scripts/check-reader-markup.mjs   (from goalchain_webapp/)
// Exit 0 = all checks pass.

import { readFileSync, readdirSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const WEBAPP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const SRC = join(WEBAPP_ROOT, 'src');
const READER = join(SRC, 'ui/KindleReader.tsx');
const MODULE = join(SRC, 'ui/readerMarkdown.ts');
const CONTENT_DIR = join(SRC, 'ui/booksContent');

const problems = [];
let checks = 0;
const ok = (cond, msg) => {
  checks += 1;
  if (!cond) problems.push(msg);
};

// ---- 0. the shared module must exist and import (plain Node type-stripping) --
let md = null;
try {
  md = await import(pathToFileURL(MODULE).href);
} catch (e) {
  problems.push(`readerMarkdown.ts missing or unimportable: ${e.message}`);
}
const { parseInline, reconstructInline, inlinePlainText, parseBlocks, isHardBreak, isSpeakable, blockPlainText, stripInlineMarkdown } = md || {};

// ---- 1. inline unit fixtures + lossless round-trip ---------------------------
if (md) {
  const inlineFixtures = [
    ['**bold**', [['strong', 'bold']]],
    ['*italic*', [['em', 'italic']]],
    ['`code`', [['code', 'code']]],
    ['a **b** c *d* e `f` g', [['text', null], ['strong', 'b'], ['text', null], ['em', 'd'], ['text', null], ['code', 'f'], ['text', null]]],
    ['**a *b* c**', [['strong', null]]],
    ['***x***', [['strong', null]]],
    ['**bold', [['text', null]]],
    ['2 * 3 * 4', [['text', null]]],
    ['5 ** not bold', [['text', null]]],
    ['*un-dos-tres, un-dos-tres*', [['em', 'un-dos-tres, un-dos-tres']]],
    ['> **FILE:** Lockhart', [['text', null], ['strong', 'FILE:'], ['text', null]]],
    ['a `unclosed', [['text', null]]],
    ['****', [['text', null]]],
  ];
  for (const [src, shape] of inlineFixtures) {
    const nodes = parseInline(src);
    ok(reconstructInline(nodes) === src, `inline round-trip lossless: ${JSON.stringify(src)}`);
    ok(nodes.length === shape.length,
      `inline shape ${JSON.stringify(src)}: expected ${shape.length} top-level nodes, got ${nodes.length} (${JSON.stringify(nodes)})`);
    shape.forEach(([type, text], i) => {
      const n = nodes[i];
      if (!n) return;
      ok(n.type === type, `inline shape ${JSON.stringify(src)}[${i}]: expected ${type}, got ${n.type}`);
      if (text !== null) ok(inlinePlainText([n]) === text,
        `inline shape ${JSON.stringify(src)}[${i}]: expected text ${JSON.stringify(text)}, got ${JSON.stringify(inlinePlainText([n]))}`);
    });
  }
  // unmatched markers must survive as literal text (nothing dropped)
  ok(inlinePlainText(parseInline('**bold')) === '**bold', 'unmatched ** stays literal');
  ok(inlinePlainText(parseInline('2 * 3 * 4')) === '2 * 3 * 4', 'unpaired spaced * stays literal');
  ok(inlinePlainText(parseInline('The **Proyecto** and *Centros*')) === 'The Proyecto and Centros', 'mixed inline strips to plain text');
  const nested = parseInline('**a *b* c**');
  ok(nested.length === 1 && nested[0].type === 'strong'
    && nested[0].children.some((c) => c.type === 'em') && inlinePlainText(nested) === 'a b c',
    'nested *em* inside **strong** parses recursively');
  const tripleNode = parseInline('***x***');
  ok(tripleNode.length === 1 && tripleNode[0].type === 'strong'
    && tripleNode[0].children.length === 1 && tripleNode[0].children[0].type === 'em',
    '***x*** parses as strong > em');
}

// ---- 2. block unit fixtures -------------------------------------------------
if (md) {
  const blockFixtures = [
    ['# A\n## B', ['heading', 'heading'], 'stacked headings split into two blocks'],
    ['# A\ntext', ['heading', 'paragraph'], 'heading never swallows following prose'],
    ['a  \nb', ['paragraph'], 'hard-break lines stay one paragraph block'],
    ['a\nb', ['paragraph'], 'soft-wrapped lines stay one paragraph block'],
    ['> a  \n> b', ['quote'], 'quote run is one quote block'],
    ['---', ['hr'], 'exact --- is a rule'],
    ['---foo', ['paragraph'], '---foo is prose, not a rule'],
    ['p\n\n# H\n\np2', ['paragraph', 'heading', 'paragraph'], 'blank lines separate blocks'],
    ['> q\nnext', ['quote', 'paragraph'], 'a non-quote line starts a new block'],
  ];
  for (const [src, types, label] of blockFixtures) {
    const blocks = parseBlocks(src);
    ok(blocks.map((b) => b.type).join(',') === types.join(','),
      `blocks ${label}: expected ${types.join(',')} got ${blocks.map((b) => b.type).join(',')}`);
  }
  const stacked = parseBlocks('# COSMIC PROLOGUE\n## The Neural Wars: Fractured Code');
  ok(stacked.length === 2 && stacked[0].lines[0] === 'COSMIC PROLOGUE' && stacked[1].lines[0] === 'The Neural Wars: Fractured Code',
    'stacked headings: each block carries only its own text (no literal ## left)');
  const quote = parseBlocks('> **FILE:** a  \n> **AGE:** b');
  ok(quote.length === 1 && quote[0].type === 'quote' && quote[0].lines.length === 2
    && quote[0].lines.every((l) => !l.startsWith('>')), 'quote lines lose the > prefix and keep their breaks');
  ok(isHardBreak('a  ') && isHardBreak('a\\') && !isHardBreak('a ') && !isHardBreak('a'), 'hard-break detection');
  const hb = parseBlocks('—**LA RED.**  \n—**EL ESPIRAL.**  \n—**LA FRACTURA.**');
  ok(hb.length === 1 && hb[0].type === 'paragraph' && hb[0].lines.length === 3
    && isHardBreak(hb[0].lines[0]) && isHardBreak(hb[0].lines[1]) && !isHardBreak(hb[0].lines[2]),
    'verse/dialogue stack keeps its hard breaks');
  ok(blockPlainText(hb[0]) === '—LA RED.\n—EL ESPIRAL.\n—LA FRACTURA.', 'blockPlainText strips markup and keeps hard breaks');
  ok(isSpeakable({ type: 'paragraph', lines: [] }) && isSpeakable({ type: 'quote', lines: [] })
    && !isSpeakable({ type: 'heading', level: 1, lines: [] }) && !isSpeakable({ type: 'hr' })
    && !isSpeakable({ type: 'code', lines: [] }), 'speakable = paragraph + quote only');
}

// ---- 3. corpus: lossless inline + no lost lines + text fidelity -------------
if (md) {
  // Independent reference stripper (regex, not the tokenizer) — the two must
  // agree on the corpus, which is the content-fidelity cross-check.
  const refStrip = (line) => line
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/\*([^*]+)\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1');

  const files = readdirSync(CONTENT_DIR).filter((f) => f.endsWith('.ts') && f !== 'index.ts');
  ok(files.length >= 60, `corpus present: ${files.length} chapter files (expected >= 60)`);
  let roundTripFailures = 0;
  let fidelityFailures = 0;
  let lostLineFailures = 0;
  let checkedLines = 0;
  let stackedHeadingFiles = 0;
  for (const f of files) {
    const mod = await import(pathToFileURL(join(CONTENT_DIR, f)).href);
    const text = typeof mod.CONTENT === 'string' ? mod.CONTENT : '';
    ok(text.length > 0, `${f}: CONTENT exports a string`);
    if (!text) continue;
    const lines = text.split('\n');

    // 3a. inline round-trip per line (markup re-typed, never altered)
    for (const line of lines) {
      checkedLines += 1;
      if (reconstructInline(parseInline(line)) !== line) {
        roundTripFailures += 1;
        if (roundTripFailures <= 3) problems.push(`${f}: inline round-trip FAILED on line ${JSON.stringify(line.slice(0, 80))}`);
      }
    }

    // 3b. no source line lost: block accounting vs source accounting
    const blocks = parseBlocks(text);
    const headingLines = lines.filter((l) => /^(#{1,3}) +/.test(l.trim())).length;
    const hrLines = lines.filter((l) => /^ {0,3}(?:-{3,}|\*{3,}|_{3,})[ \t]*$/.test(l.trim())).length;
    const nonEmpty = lines.filter((l) => l.trim() !== '').length;
    const blockLines = blocks.reduce((n, b) => n + (b.type === 'hr' ? 0 : b.lines.length), 0);
    const headingBlocks = blocks.filter((b) => b.type === 'heading').length;
    if (blockLines + hrLines !== nonEmpty || headingBlocks !== headingLines) {
      lostLineFailures += 1;
      if (lostLineFailures <= 3) {
        problems.push(`${f}: line accounting mismatch (blocks ${blockLines}+hr ${hrLines} vs non-empty ${nonEmpty}; heading blocks ${headingBlocks} vs heading lines ${headingLines})`);
      }
    }
    // stacked headings (heading line directly after heading line) must split
    lines.forEach((l, i) => {
      if (/^#{1,3} +/.test(l.trim()) && i + 1 < lines.length && /^#{1,3} +/.test(lines[i + 1].trim())) {
        stackedHeadingFiles += 1;
      }
    });

    // 3c. text fidelity: rendered plain text === source minus matched markup
    // (compared word-by-word against the independent regex reference)
    const rendered = blocks
      .map((b) => (b.type === 'hr' ? '' : blockPlainText(b)))
      .join('\n');
    const reference = lines
      .map((l) => {
        const t = l.trim();
        if (/^ {0,3}(?:-{3,}|\*{3,}|_{3,})[ \t]*$/.test(t)) return '';
        const noPrefix = t.replace(/^(#{1,3}) +/, '').replace(/^> ?/, '');
        return refStrip(noPrefix.replace(/( {2,}|\\)$/, ''));
      })
      .join('\n');
    const words = (s) => s.split(/\s+/).filter(Boolean);
    const rw = words(rendered);
    const fw = words(reference);
    if (rw.length !== fw.length || rw.some((w, i) => w !== fw[i])) {
      fidelityFailures += 1;
      if (fidelityFailures <= 3) {
        const at = rw.findIndex((w, i) => w !== fw[i]);
        problems.push(`${f}: fidelity mismatch at word ${at} (rendered ${rw.length} vs reference ${fw.length} words): rendered=${JSON.stringify(rw.slice(Math.max(0, at - 3), at + 4))} reference=${JSON.stringify(fw.slice(Math.max(0, at - 3), at + 4))}`);
      }
    }
  }
  ok(roundTripFailures === 0, `inline round-trip lossless on all ${checkedLines} corpus lines`);
  ok(lostLineFailures === 0, 'block accounting: no source line lost or duplicated in any chapter');
  ok(fidelityFailures === 0, 'content fidelity: rendered text === source minus markup (word stream) in every chapter');
  ok(stackedHeadingFiles >= 6, `stacked-heading case present in corpus (${stackedHeadingFiles} occurrences)`);
}

// ---- 4. KindleReader wiring -------------------------------------------------
const raw = readFileSync(READER, 'utf8');
// Strip comments so explanatory prose cannot satisfy a wiring check.
const code = raw.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1');

ok(code.includes("from './readerMarkdown'"), 'KindleReader imports the shared parser');
for (const sym of ['parseBlocks', 'parseInline', 'isHardBreak', 'isSpeakable', 'blockPlainText']) {
  ok(code.includes(sym), `KindleReader uses ${sym}()`);
}
ok(!code.includes('rawParagraphs') && !code.includes(`split('\\n\\n')`),
  'no raw split(\'\\n\\n\') paragraph splitting left (blocks come from parseBlocks)');
ok(!code.includes('{trimmed}'), 'no raw {trimmed} text render (text goes through the inline renderer)');
ok(!code.includes('replace(/^>\\s*/'), 'no leftover > prefix stripping (the parser owns it)');
ok(!code.includes("[#*`_>]"), 'no char-class markup stripping left (both TTS engines use the parser output)');
ok(code.includes('renderChapterContent') && code.includes('const renderLines') && code.includes('const renderInlineNodes'),
  'renderChapterContent renders through renderLines/renderInlineNodes');
const strong = (code.match(/<strong /g) || []).length;
const em = (code.match(/<em /g) || []).length;
const codeEl = (code.match(/<code/g) || []).length;
ok(strong >= 1 && em >= 1 && codeEl >= 1, `inline renderer maps strong/em/code to elements (got ${strong}/${em}/${codeEl})`);
ok(code.includes('isHardBreak(') && code.includes('<br />'), 'hard breaks render as <br/>');
ok(code.includes('headingStyles[mdLevel]') && code.includes('lastHeadingLevel'),
  'heading styles keyed to markdown level with the heading-order clamp intact');
ok(code.includes('renderLines(block.lines, `q${idx}`)'), 'quote content renders through renderLines');
ok(code.includes('renderLines(block.lines, `p${idx}`)'), 'paragraph content renders through renderLines');
ok((code.match(/validParaCount\+\+/g) || []).length === 1, 'exactly one speakable counter increment (shared by quote + paragraph)');
const speakUses = (code.match(/isSpeakable/g) || []).length;
ok(speakUses >= 2, `isSpeakable shared by render + audiobook (got ${speakUses} uses)`);
const audiobookBody = code.slice(code.indexOf('const startAudiobook'));
ok(audiobookBody.includes('parseBlocks(currentChapter.content)') && audiobookBody.includes('.filter(isSpeakable)'),
  'audiobook paragraph list = shared speakable blocks (one order, one counter)');

console.log(`check-reader-markup: ${checks} checks, ${problems.length} problems`);
for (const p of problems) console.log('  - ' + p);
process.exit(problems.length ? 1 : 0);
