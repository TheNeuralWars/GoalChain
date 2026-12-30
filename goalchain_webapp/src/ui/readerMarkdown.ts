// readerMarkdown.ts — shared markdown-subset parser for the free-book reader
// (auto-improve 2026-12-30). One source of truth for how chapter text becomes
// blocks and inline nodes, used by BOTH the rendered chapter body
// (KindleReader.renderChapterContent) and the audiobook paragraph list
// (KindleReader.startAudiobook), so the spoken-paragraph highlight can never
// drift from the rendered blocks again.
//
// Bug class guarded: the reader used to render chapter text raw — literal
// `**bold**`, `*italic*` and `` `code` `` markers leaked into the page, `> `
// prefixes leaked inside blockquotes after the first line, adjacent ATX
// headings merged into a single heading carrying a literal `##`, and markdown
// hard breaks (two trailing spaces) were squashed into one paragraph.
//
// Rules:
//   1. Blocks are parsed line-wise: every ATX heading line (#{1,3}) starts its
//      own block, so stacked headings never merge and a heading never swallows
//      following prose.
//   2. Inline emphasis covers **strong**, *em* and `code`; any marker the
//      parser does not match stays literal text. Nothing is ever dropped:
//      reconstructInline(parseInline(src)) === src (the gate asserts it).
//   3. Hard breaks (a line ending in two+ spaces, or a trailing backslash)
//      keep their line break; soft-wrapped lines join with a single space.
//   4. Blockquote lines lose exactly one leading `>` + one optional space and
//      keep their inner line structure (hard breaks preserved).
//   5. "Speakable" blocks (paragraph + quote) define the audiobook paragraph
//      list AND the rendered paragraph counter — one predicate, one order.
//
// Syntax is kept erasable (types only, no enums) so plain Node can import this
// file for the `check:reader-markup` gate via type stripping.

export type InlineNode =
  | { type: 'text'; text: string }
  | { type: 'code'; text: string }
  | { type: 'strong'; children: InlineNode[] }
  | { type: 'em'; children: InlineNode[] };

export type Block =
  | { type: 'heading'; level: number; lines: string[] }
  | { type: 'hr' }
  | { type: 'quote'; lines: string[] }
  | { type: 'code'; lines: string[] }
  | { type: 'paragraph'; lines: string[] };

const isSpace = (ch: string | undefined) => ch === ' ' || ch === '\t' || ch === '\n';

/**
 * Parse one line/block of inline markup into nodes. Unmatched markers remain
 * literal `text` nodes; `reconstructInline` round-trips the source exactly.
 */
export function parseInline(src: string): InlineNode[] {
  const nodes: InlineNode[] = [];
  let text = '';
  const flush = () => {
    if (text) {
      nodes.push({ type: 'text', text });
      text = '';
    }
  };
  let i = 0;
  while (i < src.length) {
    const ch = src[i];
    if (ch === '`') {
      const end = src.indexOf('`', i + 1);
      if (end !== -1) {
        flush();
        nodes.push({ type: 'code', text: src.slice(i + 1, end) });
        i = end + 1;
        continue;
      }
    } else if (ch === '*') {
      const triple = src[i + 1] === '*' && src[i + 2] === '*';
      const double = triple || src[i + 1] === '*';
      const marker = triple ? '***' : double ? '**' : '*';
      const openOk = !isSpace(src[i + marker.length]);
      if (openOk) {
        let j = i + marker.length;
        let closed = false;
        while (j < src.length) {
          const atMarker = triple
            ? src[j] === '*' && src[j + 1] === '*' && src[j + 2] === '*'
            : src[j] === '*' && (double ? src[j + 1] === '*' : src[j + 1] !== '*');
          if (atMarker) {
            const closeOk = !isSpace(src[j - 1]);
            if (closeOk) {
              flush();
              const inner = src.slice(i + marker.length, j);
              // ***x*** = strong > em; **x** = strong; *x* = em.
              const children: InlineNode[] = triple
                ? [{ type: 'em', children: parseInline(inner) }]
                : parseInline(inner);
              nodes.push(double ? { type: 'strong', children } : { type: 'em', children });
              i = j + marker.length;
              closed = true;
              break;
            }
          }
          j += 1;
        }
        if (closed) continue;
      }
    }
    text += ch;
    i += 1;
  }
  flush();
  return nodes;
}

/** Leaf text of inline nodes — what the reader actually sees (markup gone). */
export function inlinePlainText(nodes: InlineNode[]): string {
  return nodes
    .map((n) =>
      n.type === 'text' || n.type === 'code' ? n.text : inlinePlainText(n.children)
    )
    .join('');
}

/** Re-type the parsed nodes back to markdown. Lossless: equals the source. */
export function reconstructInline(nodes: InlineNode[]): string {
  return nodes
    .map((n) => {
      if (n.type === 'text') return n.text;
      if (n.type === 'code') return '`' + n.text + '`';
      const inner = reconstructInline(n.children);
      return n.type === 'strong' ? '**' + inner + '**' : '*' + inner + '*';
    })
    .join('');
}

export function stripInlineMarkdown(text: string): string {
  return inlinePlainText(parseInline(text));
}

/** Hard break = markdown's two+ trailing spaces (or a trailing backslash). */
export function isHardBreak(line: string): boolean {
  return / {2,}$/.test(line) || /\\$/.test(line);
}

const HEADING_RE = /^(#{1,3}) +(.*)$/;
const HR_RE = /^ {0,3}(?:-{3,}|\*{3,}|_{3,})[ \t]*$/;
const QUOTE_RE = /^> ?(.*)$/;
const FENCE_RE = /^ {0,3}```/;

/**
 * Parse chapter markdown into blocks. Blank lines separate blocks; ATX
 * heading lines always start their own block (stacked headings split), and a
 * `>`-prefixed run of lines is one quote block with its prefix stripped.
 */
export function parseBlocks(markdown: string): Block[] {
  const blocks: Block[] = [];
  let current: Block | null = null;
  const close = () => {
    if (current) {
      blocks.push(current);
      current = null;
    }
  };
  const appendLine = (line: string) => {
    if (current && current.type !== 'hr') current.lines.push(line);
  };
  let inFence = false;

  for (const raw of markdown.split('\n')) {
    const trimmed = raw.trim();
    if (inFence) {
      if (FENCE_RE.test(trimmed)) {
        inFence = false;
        close();
        continue;
      }
      if (!current || current.type !== 'code') {
        close();
        current = { type: 'code', lines: [] };
      }
      appendLine(raw);
      continue;
    }
    if (trimmed === '') {
      close();
      continue;
    }
    if (FENCE_RE.test(trimmed)) {
      close();
      inFence = true;
      current = { type: 'code', lines: [] };
      continue;
    }
    const heading = trimmed.match(HEADING_RE);
    if (heading) {
      close();
      current = { type: 'heading', level: heading[1].length, lines: [heading[2].replace(/ +$/, '')] };
      continue;
    }
    if (HR_RE.test(trimmed)) {
      close();
      blocks.push({ type: 'hr' });
      continue;
    }
    const quote = raw.match(QUOTE_RE);
    if (quote) {
      if (!current || current.type !== 'quote') {
        close();
        current = { type: 'quote', lines: [] };
      }
      appendLine(quote[1]);
      continue;
    }
    if (!current || current.type !== 'paragraph') {
      close();
      current = { type: 'paragraph', lines: [] };
    }
    appendLine(raw);
  }
  close();
  return blocks;
}

/**
 * Blocks the audiobook reads aloud (and therefore the blocks the rendered
 * paragraph counter highlights). One predicate shared by both paths.
 */
export function isSpeakable(block: Block): boolean {
  return block.type === 'paragraph' || block.type === 'quote';
}

/**
 * Plain text of a block: inline markup removed, hard breaks kept as line
 * breaks, soft-wrapped lines joined with one space.
 */
export function blockPlainText(block: Block): string {
  if (block.type === 'hr') return '';
  const out: string[] = [];
  block.lines.forEach((line, i) => {
    const clean = stripInlineMarkdown(line.replace(/( {2,}|\\)$/, ''));
    if (i > 0) out.push(isHardBreak(block.lines[i - 1]) ? '\n' : ' ');
    out.push(clean);
  });
  return out.join('');
}
