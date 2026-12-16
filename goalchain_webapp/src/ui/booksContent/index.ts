/*
 * Lazy chapter-content loader (generated split of booksData.ts,
 * auto-improve 2026-12-16). One dynamic-import chunk per
 * (book, language, chapter); results are cached per page.
 */

type ContentModule = { CONTENT: string };

const LOADERS: Record<string, () => Promise<ContentModule>> = {
  "the-neural-wars-book-1|es|ch-0": () => import('./the-neural-wars-book-1-es-ch-0'),
  "the-neural-wars-book-1|es|ch-1": () => import('./the-neural-wars-book-1-es-ch-1'),
  "the-neural-wars-book-1|es|ch-2": () => import('./the-neural-wars-book-1-es-ch-2'),
  "the-neural-wars-book-1|es|ch-3": () => import('./the-neural-wars-book-1-es-ch-3'),
  "the-neural-wars-book-1|es|ch-4": () => import('./the-neural-wars-book-1-es-ch-4'),
  "the-neural-wars-book-1|es|ch-5": () => import('./the-neural-wars-book-1-es-ch-5'),
  "the-neural-wars-book-1|es|ch-6": () => import('./the-neural-wars-book-1-es-ch-6'),
  "the-neural-wars-book-1|es|ch-7": () => import('./the-neural-wars-book-1-es-ch-7'),
  "the-neural-wars-book-1|es|ch-8": () => import('./the-neural-wars-book-1-es-ch-8'),
  "the-neural-wars-book-1|es|ch-9": () => import('./the-neural-wars-book-1-es-ch-9'),
  "the-neural-wars-book-1|es|ch-10": () => import('./the-neural-wars-book-1-es-ch-10'),
  "the-neural-wars-book-1|es|ch-11": () => import('./the-neural-wars-book-1-es-ch-11'),
  "the-neural-wars-book-1|es|ch-12": () => import('./the-neural-wars-book-1-es-ch-12'),
  "the-neural-wars-book-1|es|ch-13": () => import('./the-neural-wars-book-1-es-ch-13'),
  "the-neural-wars-book-1|es|ch-14": () => import('./the-neural-wars-book-1-es-ch-14'),
  "the-neural-wars-book-1|es|ch-15": () => import('./the-neural-wars-book-1-es-ch-15'),
  "the-neural-wars-book-1|es|ch-16": () => import('./the-neural-wars-book-1-es-ch-16'),
  "the-neural-wars-book-1|en|ch-0": () => import('./the-neural-wars-book-1-en-ch-0'),
  "the-neural-wars-book-1|en|ch-1": () => import('./the-neural-wars-book-1-en-ch-1'),
  "the-neural-wars-book-1|en|ch-2": () => import('./the-neural-wars-book-1-en-ch-2'),
  "the-neural-wars-book-1|en|ch-3": () => import('./the-neural-wars-book-1-en-ch-3'),
  "the-neural-wars-book-1|en|ch-4": () => import('./the-neural-wars-book-1-en-ch-4'),
  "the-neural-wars-book-1|en|ch-5": () => import('./the-neural-wars-book-1-en-ch-5'),
  "the-neural-wars-book-1|en|ch-6": () => import('./the-neural-wars-book-1-en-ch-6'),
  "the-neural-wars-book-1|en|ch-7": () => import('./the-neural-wars-book-1-en-ch-7'),
  "the-neural-wars-book-1|en|ch-8": () => import('./the-neural-wars-book-1-en-ch-8'),
  "the-neural-wars-book-1|en|ch-9": () => import('./the-neural-wars-book-1-en-ch-9'),
  "the-neural-wars-book-1|en|ch-10": () => import('./the-neural-wars-book-1-en-ch-10'),
  "the-neural-wars-book-1|en|ch-11": () => import('./the-neural-wars-book-1-en-ch-11'),
  "the-neural-wars-book-1|en|ch-12": () => import('./the-neural-wars-book-1-en-ch-12'),
  "the-neural-wars-book-1|en|ch-13": () => import('./the-neural-wars-book-1-en-ch-13'),
  "the-neural-wars-book-1|en|ch-14": () => import('./the-neural-wars-book-1-en-ch-14'),
  "the-neural-wars-book-1|en|ch-15": () => import('./the-neural-wars-book-1-en-ch-15'),
  "the-neural-wars-book-1|en|ch-16": () => import('./the-neural-wars-book-1-en-ch-16'),
  "the-neural-wars-book-2|es|ch-0": () => import('./the-neural-wars-book-2-es-ch-0'),
  "the-neural-wars-book-2|es|ch-1": () => import('./the-neural-wars-book-2-es-ch-1'),
  "the-neural-wars-book-2|es|ch-2": () => import('./the-neural-wars-book-2-es-ch-2'),
  "the-neural-wars-book-2|es|ch-3": () => import('./the-neural-wars-book-2-es-ch-3'),
  "the-neural-wars-book-2|es|ch-4": () => import('./the-neural-wars-book-2-es-ch-4'),
  "the-neural-wars-book-2|es|ch-5": () => import('./the-neural-wars-book-2-es-ch-5'),
  "the-neural-wars-book-2|es|ch-6": () => import('./the-neural-wars-book-2-es-ch-6'),
  "the-neural-wars-book-2|es|ch-7": () => import('./the-neural-wars-book-2-es-ch-7'),
  "the-neural-wars-book-2|es|ch-8": () => import('./the-neural-wars-book-2-es-ch-8'),
  "the-neural-wars-book-2|es|ch-9": () => import('./the-neural-wars-book-2-es-ch-9'),
  "the-neural-wars-book-2|es|ch-10": () => import('./the-neural-wars-book-2-es-ch-10'),
  "the-neural-wars-book-2|es|ch-11": () => import('./the-neural-wars-book-2-es-ch-11'),
  "the-neural-wars-book-2|es|ch-12": () => import('./the-neural-wars-book-2-es-ch-12'),
  "the-neural-wars-book-2|es|ch-13": () => import('./the-neural-wars-book-2-es-ch-13'),
  "the-neural-wars-book-2|es|ch-14": () => import('./the-neural-wars-book-2-es-ch-14'),
  "the-neural-wars-book-2|es|ch-15": () => import('./the-neural-wars-book-2-es-ch-15'),
  "the-neural-wars-book-2|es|ch-16": () => import('./the-neural-wars-book-2-es-ch-16'),
  "the-neural-wars-book-2|es|ch-17": () => import('./the-neural-wars-book-2-es-ch-17'),
  "the-neural-wars-book-2|en|ch-0": () => import('./the-neural-wars-book-2-en-ch-0'),
  "the-neural-wars-book-2|en|ch-1": () => import('./the-neural-wars-book-2-en-ch-1'),
  "the-neural-wars-book-2|en|ch-2": () => import('./the-neural-wars-book-2-en-ch-2'),
  "the-neural-wars-book-2|en|ch-3": () => import('./the-neural-wars-book-2-en-ch-3'),
  "the-neural-wars-book-2|en|ch-4": () => import('./the-neural-wars-book-2-en-ch-4'),
  "the-neural-wars-book-2|en|ch-5": () => import('./the-neural-wars-book-2-en-ch-5'),
  "the-neural-wars-book-2|en|ch-6": () => import('./the-neural-wars-book-2-en-ch-6'),
  "the-neural-wars-book-2|en|ch-7": () => import('./the-neural-wars-book-2-en-ch-7'),
  "the-neural-wars-book-2|en|ch-8": () => import('./the-neural-wars-book-2-en-ch-8'),
  "the-neural-wars-book-2|en|ch-9": () => import('./the-neural-wars-book-2-en-ch-9'),
  "the-neural-wars-book-2|en|ch-10": () => import('./the-neural-wars-book-2-en-ch-10'),
  "the-neural-wars-book-2|en|ch-11": () => import('./the-neural-wars-book-2-en-ch-11'),
  "the-neural-wars-book-2|en|ch-12": () => import('./the-neural-wars-book-2-en-ch-12'),
  "the-neural-wars-book-2|en|ch-13": () => import('./the-neural-wars-book-2-en-ch-13'),
  "the-neural-wars-book-2|en|ch-14": () => import('./the-neural-wars-book-2-en-ch-14'),
  "the-neural-wars-book-2|en|ch-15": () => import('./the-neural-wars-book-2-en-ch-15'),
  "the-neural-wars-book-2|en|ch-16": () => import('./the-neural-wars-book-2-en-ch-16'),
  "the-neural-wars-book-2|en|ch-17": () => import('./the-neural-wars-book-2-en-ch-17'),
};

const cache = new Map<string, Promise<string>>();

/** Resolve a chapter's text from its lazy chunk. Resolves to '' when the key is
 * unknown (defensive: a metadata/content split must never hard-crash a reader). */
export function loadChapterContent(
  bookId: string,
  lang: 'es' | 'en',
  chapterId: string,
): Promise<string> {
  const key = `${bookId}|${lang}|${chapterId}`;
  let pending = cache.get(key);
  if (!pending) {
    const loader = LOADERS[key];
    if (!loader) return Promise.resolve('');
    pending = loader().then((m) => m.CONTENT);
    pending.catch(() => {
      // let a later call retry a failed fetch
      cache.delete(key);
    });
    cache.set(key, pending);
  }
  return pending;
}

/** Warm a chapter's chunk ahead of time (page turns, adjacent preloads). */
export function prefetchChapterContent(
  bookId: string,
  lang: 'es' | 'en',
  chapterId: string,
): void {
  void loadChapterContent(bookId, lang, chapterId);
}
