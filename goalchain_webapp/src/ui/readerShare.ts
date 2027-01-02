// readerShare.ts — chapter deep-link helpers for the free-book reader
// (auto-improve 2027-01-02). Pure and dependency-free (erasable TS) so plain
// Node can import it for unit checks, like readerMarkdown.ts / readerProgress.ts.
//
// The reader is shareable per chapter: `/reader/:bookId/:chapter` where
// `:chapter` is the 1-based chapter number as shown in the reader chrome
// (`{currentChapterIndex + 1}/{chapters.length}`) — stable across reading
// languages, unlike chapter title slugs. The address bar is kept on that
// shareable form while reading, so the URL itself is always copyable.

/**
 * Parse the `:chapter` URL segment (1-based) into a 0-based, in-range index.
 * Anything that is not a positive integer (missing, `0`, `-3`, `1.5`, `abc`,
 * empty) falls back to the first chapter; numbers past the book's end clamp to
 * the last chapter (a stale share link never dead-ends).
 */
export function parseChapterParam(raw: string | undefined, chapterCount: number): number {
  const count = Number.isFinite(chapterCount) && chapterCount >= 1 ? Math.floor(chapterCount) : 1;
  if (raw === undefined) return 0;
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return 0;
  const n = Number.parseInt(trimmed, 10);
  if (!Number.isFinite(n) || n < 1) return 0;
  return Math.min(n, count) - 1;
}

/**
 * Canonical shareable path for a chapter. `chapterIndex` is 0-based (the
 * reader's internal form); the URL carries the 1-based chapter number.
 */
export function chapterSharePath(bookId: string, chapterIndex: number): string {
  const idx = Number.isFinite(chapterIndex) && chapterIndex > 0 ? Math.floor(chapterIndex) : 0;
  return `/reader/${bookId}/${idx + 1}`;
}
