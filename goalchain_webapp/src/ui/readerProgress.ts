/*
 * Reading-progress memory (auto-improve 2027-01-01): which chapters the reader
 * has actually finished, per book, under one localStorage key. Surfaced in the
 * table of contents as read markers + a per-book progress line, so a returning
 * reader sees how far they are and what is left — the goal-gradient counterpart
 * of the resume card's "where you left off" (auto-improve 2026-12-29).
 *
 * Pure erasable TS (no imports, no DOM): plain Node can import it for the
 * `check:reader-progress` gate's unit tests, same as readerMarkdown.ts.
 *
 * Storage contract (`gc_reader_read`):
 *   { "<bookId>": [chapterIndex, ...] } — chapter indices shared by the ES/EN
 *   chapter lists (booksData keeps them id- and index-aligned).
 * Everything is validated on load (unknown books, non-integer and out-of-range
 * indices are dropped; duplicates collapse) so a stale or corrupted entry can
 * never crash the reader or reference a chapter past a book's end. Writes are
 * best-effort (private mode / quota never throws).
 */

export const READER_READ_KEY = 'gc_reader_read';

/** Scroll fraction (percent) at which a chapter counts as read. */
export const READ_SCROLL_THRESHOLD = 90;

export interface ReadState {
  [bookId: string]: number[];
}

/** How many chapters each library book has (max across languages). */
export type ChapterCounts = Record<string, number>;

export function loadReadState(chaptersPerBook: ChapterCounts): ReadState {
  try {
    const raw = typeof localStorage !== 'undefined' ? localStorage.getItem(READER_READ_KEY) : null;
    if (!raw) return {};
    const parsed = JSON.parse(raw) as Partial<Record<string, unknown>> | null;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const state: ReadState = {};
    for (const [bookId, value] of Object.entries(parsed)) {
      const count = chaptersPerBook[bookId];
      if (!count || !Array.isArray(value)) continue;
      const seen = new Set<number>();
      for (const entry of value) {
        if (typeof entry !== 'number' || !Number.isInteger(entry)) continue;
        const idx = entry;
        if (idx < 0 || idx >= count) continue;
        seen.add(idx);
      }
      if (seen.size > 0) state[bookId] = [...seen].sort((a, b) => a - b);
    }
    return state;
  } catch {
    return {};
  }
}

export function saveReadState(state: ReadState): void {
  try {
    if (typeof localStorage !== 'undefined') localStorage.setItem(READER_READ_KEY, JSON.stringify(state));
  } catch {
    // Storage unavailable (private mode / quota) — progress tracking is best-effort.
  }
}

/**
 * Return `state` with `chapterIndex` marked read for `bookId` — or the SAME
 * reference when nothing changes (already read / invalid index), so callers can
 * skip re-renders and persistence writes.
 */
export function markChapterRead(
  state: ReadState,
  bookId: string,
  chapterIndex: number,
  chapterCount: number,
): ReadState {
  if (typeof chapterIndex !== 'number' || !Number.isFinite(chapterIndex)) return state;
  const idx = Math.floor(chapterIndex);
  if (idx < 0 || idx >= chapterCount) return state;
  const read = state[bookId];
  if (read && read.includes(idx)) return state;
  return {
    ...state,
    [bookId]: [...(read || []), idx].sort((a, b) => a - b),
  };
}

export function isChapterRead(state: ReadState, bookId: string, chapterIndex: number): boolean {
  const read = state[bookId];
  return Array.isArray(read) && read.includes(chapterIndex);
}

export function readCount(state: ReadState, bookId: string, chapterCount: number): number {
  const read = state[bookId];
  if (!Array.isArray(read)) return 0;
  const valid = new Set<number>();
  for (const idx of read) {
    if (typeof idx === 'number' && Number.isFinite(idx) && idx >= 0 && idx < chapterCount) valid.add(idx);
  }
  return valid.size;
}
