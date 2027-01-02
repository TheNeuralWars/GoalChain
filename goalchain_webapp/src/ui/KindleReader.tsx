import React, { useState, useEffect, useRef } from 'react';
import { THE_NEURAL_WARS_BOOKS, BookData, ChapterData, LoadedChapter } from './booksData';
import { loadChapterContent, prefetchChapterContent } from './booksContent';
import { prefetchOnIdle } from './routeChunk';
import { Link } from 'react-router-dom';
import { useTranslation } from '../i18n/index';
import type { InlineNode } from './readerMarkdown';
import {
  parseBlocks,
  parseInline,
  isHardBreak,
  isSpeakable,
  blockPlainText,
} from './readerMarkdown';
import {
  loadReadState,
  saveReadState,
  markChapterRead,
  isChapterRead,
  readCount,
  ReadState,
  READ_SCROLL_THRESHOLD,
} from './readerProgress';
import { parseChapterParam, chapterSharePath } from './readerShare';

export type ReaderTheme = 'dark' | 'sepia' | 'light' | 'cosmic';
export type ReaderFont = 'serif' | 'sans' | 'mono';

// Puter.js powers the optional AI neural voice (puter.ai.txt2speech). It weighs
// ~175 KB and is only needed if the listener picks the AI engine, so it is loaded
// on demand and at most once per page: a single <script data-gw-puter> tag shared
// by every mount (the reader can mount twice — route + portal tab — and two live
// tags make puter.js re-run customElements.define('puter-dialog') and throw).
let puterScriptPromise: Promise<boolean> | null = null;

function loadPuterScript(timeoutMs = 6000): Promise<boolean> {
  if (typeof window === 'undefined') return Promise.resolve(false);
  if ((window as any).puter) return Promise.resolve(true);
  if (puterScriptPromise) return puterScriptPromise;
  puterScriptPromise = new Promise<boolean>((resolve) => {
    const head =
      document.head || document.getElementsByTagName('head')[0] || document.documentElement;
    const existing = head.querySelector<HTMLScriptElement>('script[data-gw-puter]');
    const timer = window.setTimeout(() => settle(Boolean((window as any).puter)), timeoutMs);
    function settle(ok: boolean) {
      window.clearTimeout(timer);
      if (!ok) puterScriptPromise = null; // allow a later retry
      resolve(ok);
    }
    const onLoad = () => settle(Boolean((window as any).puter));
    const onError = () => {
      existing?.remove();
      settle(false);
    };
    if (existing) {
      // Another mount already injected the tag; wait for it instead of adding a copy.
      existing.addEventListener('load', onLoad, { once: true });
      existing.addEventListener('error', onError, { once: true });
    } else {
      const script = document.createElement('script');
      script.src = 'https://js.puter.com/v2/';
      script.async = true;
      script.dataset.gwPuter = '1';
      script.addEventListener('load', onLoad, { once: true });
      script.addEventListener('error', onError, { once: true });
      head.appendChild(script);
    }
  });
  return puterScriptPromise;
}

// Reading-position memory (auto-improve 2026-12-29): the reader used to forget
// where the visitor left off — every visit restarted at Book 1, Chapter 1. The
// last-read place (book, chapter, reading language, scroll progress) is kept
// under one localStorage key and offered back through a resume card. All values
// are validated/clamped on load so a stale or corrupted entry can never crash
// the reader or point past a book's last chapter.
interface ReaderPosition {
  bookId: string;
  chapterIndex: number;
  lang: 'es' | 'en';
  progress: number;
}

const READER_POS_KEY = 'gc_reader_pos';

function loadReaderPosition(): ReaderPosition | null {
  try {
    const raw = typeof localStorage !== 'undefined' ? localStorage.getItem(READER_POS_KEY) : null;
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<ReaderPosition> | null;
    if (!parsed || typeof parsed !== 'object') return null;
    const book = THE_NEURAL_WARS_BOOKS.find((b) => b.id === parsed.bookId);
    if (!book) return null;
    if (typeof parsed.chapterIndex !== 'number' || !Number.isFinite(parsed.chapterIndex)) return null;
    const lang: 'es' | 'en' = parsed.lang === 'en' ? 'en' : 'es';
    const chapters = book.chapters[lang] || book.chapters.es;
    const chapterIndex = Math.min(Math.max(0, Math.floor(parsed.chapterIndex)), chapters.length - 1);
    const progress =
      typeof parsed.progress === 'number' && Number.isFinite(parsed.progress)
        ? Math.min(100, Math.max(0, parsed.progress))
        : 0;
    return { bookId: book.id, chapterIndex, lang, progress };
  } catch {
    return null;
  }
}

function saveReaderPosition(pos: ReaderPosition): void {
  try {
    if (typeof localStorage !== 'undefined') localStorage.setItem(READER_POS_KEY, JSON.stringify(pos));
  } catch {
    // Storage unavailable (private mode / quota) — the resume card is best-effort.
  }
}

// Reading-progress memory (auto-improve 2027-01-01): chapter counts per book
// for validating the persisted read-state on load. ES/EN chapter lists are id-
// and index-aligned in booksData, so the larger of the two is the safe bound.
const LIBRARY_CHAPTER_COUNTS: Record<string, number> = Object.fromEntries(
  THE_NEURAL_WARS_BOOKS.map((b) => [b.id, Math.max(b.chapters.es.length, b.chapters.en.length)]),
);

interface KindleReaderProps {
  initialBookId?: string;
  // Raw `:chapter` URL segment (1-based). Present = explicit chapter deep link:
  // the reader mounts on that chapter and the resume card yields to it.
  initialChapterParam?: string;
  // Keep the address bar on the shareable /reader/:bookId/:chapter link while
  // reading (standalone route mount only — the portal tab mount passes nothing).
  syncAddressBar?: boolean;
  onBackToPortal?: () => void;
}

export function KindleReader({
  initialBookId = 'the-neural-wars-book-1',
  initialChapterParam,
  syncAddressBar = false,
  onBackToPortal,
}: KindleReaderProps) {
  // Reader chrome strings live in the app i18n dictionaries (reader_* keys) and
  // follow the app language; the reading language (book content + TTS voice) is
  // separate and starts on the app language too (auto-improve 2026-12-24).
  const { t, language } = useTranslation();
  // Book and Chapter State
  const [selectedBook, setSelectedBook] = useState<BookData>(
    THE_NEURAL_WARS_BOOKS.find((b) => b.id === initialBookId) || THE_NEURAL_WARS_BOOKS[0]
  );
  const [currentLang, setCurrentLang] = useState<'es' | 'en'>(language);
  // Once the reader's own ES/EN toggle is used, it owns the reading language;
  // until then the app language switcher drives it.
  const contentLangLocked = useRef(false);
  // Chapter deep link (auto-improve 2027-01-02): the `:chapter` URL segment is
  // parsed/clamped at mount against the starting book's chapter list (the same
  // language formula the render uses below). No segment -> chapter 1.
  const hasExplicitChapter = initialChapterParam !== undefined;
  const [currentChapterIndex, setCurrentChapterIndex] = useState<number>(() => {
    const startBook =
      THE_NEURAL_WARS_BOOKS.find((b) => b.id === initialBookId) || THE_NEURAL_WARS_BOOKS[0];
    const startChapters = startBook.chapters[language] || startBook.chapters.es;
    return parseChapterParam(initialChapterParam, startChapters.length);
  });
  const [isTocOpen, setIsTocOpen] = useState<boolean>(false);
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);

  // Reader Customization Preferences
  const [theme, setTheme] = useState<ReaderTheme>('dark');
  const [fontFamily, setFontFamily] = useState<ReaderFont>('serif');
  const [fontSize, setFontSize] = useState<number>(18);
  const [lineHeight, setLineHeight] = useState<number>(1.85);
  const [maxWidth, setMaxWidth] = useState<string>('760px');
  const [showSettings, setShowSettings] = useState<boolean>(false);

  // Audio / Text-To-Speech State
  const [isAudioOpen, setIsAudioOpen] = useState<boolean>(false);
  const [speechState, setSpeechState] = useState<'idle' | 'playing' | 'paused'>('idle');
  const [ttsEngine, setTtsEngine] = useState<'browser' | 'ai'>('ai');
  const [availableVoices, setAvailableVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [selectedVoiceURI, setSelectedVoiceURI] = useState<string>('');
  const [speechRate, setSpeechRate] = useState<number>(1.0);
  const [speechPitch, setSpeechPitch] = useState<number>(1.0);
  const [activeParagraphIndex, setActiveParagraphIndex] = useState<number | null>(null);
  const [isTtsLoading, setIsTtsLoading] = useState<boolean>(false);

  // Solfeggio Web Audio Generator
  const [isSolfeggioActive, setIsSolfeggioActive] = useState<boolean>(false);
  const [solfeggioFreq, setSolfeggioFreq] = useState<number>(432);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const oscRef = useRef<OscillatorNode | null>(null);
  const gainRef = useRef<GainNode | null>(null);

  // Active audio elements for AI speech
  const currentAudioElementRef = useRef<HTMLAudioElement | null>(null);
  const isCanceledRef = useRef<boolean>(false);

  // Scroll and reading progress
  const contentRef = useRef<HTMLDivElement>(null);
  const [scrollProgress, setScrollProgress] = useState<number>(0);

  // Reading-position memory (auto-improve 2026-12-29): the saved place is read
  // synchronously at mount so the resume card is part of the first paint (a
  // later mount would push the chapter header down — layout shift). The card
  // only shows when the saved place is NOT where the reader mounts; a visitor
  // with no history (or already at their place) sees no card.
  const [resume, setResume] = useState<{ pos: ReaderPosition; visible: boolean } | null>(() => {
    const p = loadReaderPosition();
    if (!p) return null;
    const differs =
      p.bookId !== initialBookId ||
      p.chapterIndex !== currentChapterIndex ||
      p.lang !== language ||
      p.progress > 0;
    // An explicit chapter deep link IS the destination the visitor chose — the
    // resume card yields to it (the saved place stays intact; a plain /reader
    // visit still offers it). Book-level and plain mounts keep the card.
    return { pos: p, visible: differs && !hasExplicitChapter };
  });
  const savedPos = resume ? resume.pos : null;
  const showResumeCard = Boolean(resume && resume.visible);
  // Saved place resolved against the library (defensive: the saved lang's
  // chapter list wins, matching what the reader last saw).
  const savedBook = savedPos ? THE_NEURAL_WARS_BOOKS.find((b) => b.id === savedPos.bookId) : undefined;
  const savedChapters = savedBook && savedPos ? savedBook.chapters[savedPos.lang] || savedBook.chapters.es : undefined;
  const savedChapterMeta =
    savedChapters && savedPos ? savedChapters[Math.min(savedPos.chapterIndex, savedChapters.length - 1)] : undefined;
  // Saved positions are written only after a real reader interaction (reading
  // scroll or navigation) — a passive visit or a dismissed card never
  // overwrites the saved place with the chapter-1 start.
  const posSaveArmed = useRef<boolean>(false);
  // In-chapter scroll fraction to restore once the resumed chapter's text lands.
  const pendingScrollRestore = useRef<number | null>(null);

  // Reading-progress memory (auto-improve 2027-01-01): finished chapters per
  // book, read synchronously at mount (the TOC progress line must be right the
  // first time the drawer opens) and persisted only when the state really
  // changes — a passive visit writes nothing.
  const [readState, setReadState] = useState<ReadState>(() => loadReadState(LIBRARY_CHAPTER_COUNTS));
  const readStateInitialized = useRef(false);
  useEffect(() => {
    if (!readStateInitialized.current) {
      readStateInitialized.current = true;
      return;
    }
    saveReadState(readState);
  }, [readState]);

  // Follow the app language switcher for the reading language until the
  // reader's own ES/EN toggle has been used (see contentLangLocked).
  useEffect(() => {
    if (!contentLangLocked.current) setCurrentLang(language);
  }, [language]);

  const chapters = selectedBook.chapters[currentLang] || selectedBook.chapters.es;
  const currentChapterMeta: ChapterData = chapters[currentChapterIndex] || chapters[0];
  // Finished chapters of the current book (for the TOC progress + markers).
  const bookReadCount = readCount(readState, selectedBook.id, chapters.length);
  // Mark the chapter on screen as read. Called only from real reading signals:
  // reaching the READ_SCROLL_THRESHOLD scroll fraction, or the explicit forward
  // navigation (Next button / ArrowRight) that means the reader finished it.
  const markCurrentChapterRead = () => {
    setReadState((prev) => markChapterRead(prev, selectedBook.id, currentChapterIndex, chapters.length));
  };
  // Chapter share link (auto-improve 2027-01-02): the reader is shareable per
  // chapter. The copy button in the chapter footer copies the canonical
  // /reader/:bookId/:chapter URL for the chapter on screen (built from state —
  // never a stale address bar) and acknowledges success/failure inline.
  const [shareState, setShareState] = useState<'idle' | 'copied' | 'failed'>('idle');
  const shareTimerRef = useRef<number | null>(null);
  const copyChapterLink = async () => {
    const url = `${window.location.origin}${chapterSharePath(selectedBook.id, currentChapterIndex)}`;
    let copied = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(url);
        copied = true;
      }
    } catch {
      copied = false;
    }
    setShareState(copied ? 'copied' : 'failed');
    if (shareTimerRef.current !== null) window.clearTimeout(shareTimerRef.current);
    shareTimerRef.current = window.setTimeout(() => setShareState('idle'), 2200);
  };
  const shareLabel =
    shareState === 'copied'
      ? t('reader_share_copied')
      : shareState === 'failed'
        ? t('reader_share_failed')
        : t('reader_share_link');
  const shareIcon = shareState === 'copied' ? '✓' : '🔗';
  useEffect(
    () => () => {
      if (shareTimerRef.current !== null) window.clearTimeout(shareTimerRef.current);
    },
    [],
  );
  // Shareable address bar: keep the URL on the canonical
  // /reader/:bookId/:chapter form whenever the visible book/chapter changes
  // (history.replaceState — no router navigation, no re-render, no history
  // spam). Route mounts only; the portal tab mount passes no syncAddressBar.
  useEffect(() => {
    if (!syncAddressBar) return;
    window.history.replaceState(null, '', chapterSharePath(selectedBook.id, currentChapterIndex));
  }, [syncAddressBar, selectedBook.id, currentChapterIndex]);
  // End-of-book continuation (auto-improve 2026-12-25): the last chapter used to
  // dead-end at "End of this book!". The next volume in library order (if any)
  // gets a one-tap CTA below the chapter navigation.
  const bookIndex = THE_NEURAL_WARS_BOOKS.findIndex((b) => b.id === selectedBook.id);
  const nextBook = bookIndex >= 0 ? THE_NEURAL_WARS_BOOKS[bookIndex + 1] : undefined;
  // Chapter TEXT lives in per-chapter lazy chunks (see ./booksContent) so the
  // reader bundle itself stays tiny and paints the shell immediately; the text
  // is merged in below once its chunk has loaded.
  const [chapterContent, setChapterContent] = useState<string>('');
  const [isContentLoading, setIsContentLoading] = useState<boolean>(true);
  const currentChapter: LoadedChapter = { ...currentChapterMeta, content: chapterContent };

  // Fetch the current chapter's text whenever the book, language or chapter
  // changes. A stale response never overwrites a newer selection.
  useEffect(() => {
    let alive = true;
    setIsContentLoading(true);
    setChapterContent('');
    loadChapterContent(selectedBook.id, currentLang, currentChapterMeta.id)
      .then((text) => {
        if (!alive) return;
        setChapterContent(text);
        setIsContentLoading(false);
      })
      .catch(() => {
        if (!alive) return;
        setIsContentLoading(false);
      });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedBook.id, currentLang, currentChapterMeta.id]);

  // Warm the neighbouring chapters on idle so page turns feel instant.
  useEffect(() => {
    prefetchOnIdle(
      [-1, 1].map((delta) => {
        const neighbour = chapters[currentChapterIndex + delta];
        return {
          prefetch: () => {
            if (neighbour) prefetchChapterContent(selectedBook.id, currentLang, neighbour.id);
          },
        };
      }),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedBook.id, currentLang, currentChapterIndex, chapters]);

  // Restore preferences from localStorage
  useEffect(() => {
    const savedTheme = localStorage.getItem('gc_reader_theme') as ReaderTheme;
    if (savedTheme) setTheme(savedTheme);
    const savedFont = localStorage.getItem('gc_reader_font') as ReaderFont;
    if (savedFont) setFontFamily(savedFont);
    const savedSize = localStorage.getItem('gc_reader_size');
    if (savedSize) setFontSize(Number(savedSize));
  }, []);

  // Preload Puter.js only when the listener opens the audio panel with the AI
  // engine selected — reading a chapter never pays the 175 KB download.
  useEffect(() => {
    if (isAudioOpen && ttsEngine === 'ai') {
      void loadPuterScript();
    }
  }, [isAudioOpen, ttsEngine]);

  // Populate SpeechSynthesis Voices
  useEffect(() => {
    const updateVoices = () => {
      if (typeof window === 'undefined' || !window.speechSynthesis) return;
      const allVoices = window.speechSynthesis.getVoices();
      if (!allVoices.length) return;
      setAvailableVoices(allVoices);

      const langPrefix = currentLang === 'es' ? 'es' : 'en';
      const naturalVoice = allVoices.find(
        (v) =>
          v.lang.toLowerCase().startsWith(langPrefix) &&
          (v.name.includes('Natural') ||
            v.name.includes('Online') ||
            v.name.includes('Neural') ||
            v.name.includes('Google') ||
            v.name.includes('Microsoft') ||
            v.name.includes('Samantha') ||
            v.name.includes('Jorge') ||
            v.name.includes('Monica'))
      ) || allVoices.find((v) => v.lang.toLowerCase().startsWith(langPrefix));

      if (naturalVoice) {
        setSelectedVoiceURI(naturalVoice.voiceURI);
      }
    };

    updateVoices();
    if (typeof window !== 'undefined' && window.speechSynthesis) {
      window.speechSynthesis.onvoiceschanged = updateVoices;
    }
  }, [currentLang]);

  // Clean up speech and solfeggio on unmount or chapter change
  useEffect(() => {
    return () => {
      stopAudiobook();
      stopSolfeggio();
    };
  }, [currentChapterIndex, selectedBook, currentLang]);

  // Web Audio 432 Hz Solfeggio Generator
  const startSolfeggio = (freq = solfeggioFreq) => {
    try {
      if (!audioCtxRef.current) {
        const AudioCtx = window.AudioContext || (window as any).webkitAudioContext;
        audioCtxRef.current = new AudioCtx();
      }
      const ctx = audioCtxRef.current;
      if (ctx.state === 'suspended') {
        ctx.resume();
      }

      if (oscRef.current) {
        oscRef.current.stop();
        oscRef.current.disconnect();
      }

      const osc = ctx.createOscillator();
      const gain = ctx.createGain();

      osc.type = 'sine';
      osc.frequency.setValueAtTime(freq, ctx.currentTime);

      gain.gain.setValueAtTime(0.001, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.035, ctx.currentTime + 2.5);

      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();

      oscRef.current = osc;
      gainRef.current = gain;
      setIsSolfeggioActive(true);
    } catch (e) {
      console.warn('Web Audio Solfeggio not supported or user gesture required', e);
    }
  };

  const stopSolfeggio = () => {
    if (gainRef.current && audioCtxRef.current) {
      try {
        gainRef.current.gain.exponentialRampToValueAtTime(0.0001, audioCtxRef.current.currentTime + 1);
        setTimeout(() => {
          if (oscRef.current) {
            oscRef.current.stop();
            oscRef.current.disconnect();
            oscRef.current = null;
          }
        }, 1000);
      } catch (e) {
        if (oscRef.current) oscRef.current.stop();
      }
    }
    setIsSolfeggioActive(false);
  };

  const toggleSolfeggio = () => {
    if (isSolfeggioActive) {
      stopSolfeggio();
    } else {
      startSolfeggio(solfeggioFreq);
    }
  };

  // Audiobook Playback Engine (AI HD Neural Voices or Browser Engine)
  const startAudiobook = () => {
    isCanceledRef.current = false;
    // Same speakable blocks (paragraph + quote) as the rendered paragraph
    // counter in renderChapterContent — one parser, one order — so the spoken
    // highlight always lands on the block being read. Inline markup is stripped
    // by the shared parser (no char-class hack that could eat real text).
    const paragraphs = parseBlocks(currentChapter.content)
      .filter(isSpeakable)
      .map((b) => blockPlainText(b).replace(/\n/g, ' ').trim())
      .filter((p) => p.length > 0);

    if (!paragraphs.length) return;

    let pIdx = activeParagraphIndex ?? 0;
    if (pIdx >= paragraphs.length) pIdx = 0;

    // AI Neural Engine playback via Puter or high-grade fallback
    const playWithAI = async (index: number) => {
      if (isCanceledRef.current || index >= paragraphs.length) {
        setSpeechState('idle');
        setActiveParagraphIndex(null);
        setIsTtsLoading(false);
        return;
      }

      setActiveParagraphIndex(index);
      // paragraphs[] is already markup-free (shared parser); only the speech
      // pause normalization (em dash → space) remains.
      const cleanPara = paragraphs[index].replace(/—/g, ' ').trim();

      // AI engine: make sure Puter.js is available (it is fetched on demand) and
      // fall back to the browser engine if it cannot be loaded in time.
      const puterReady = ttsEngine === 'ai' ? await loadPuterScript() : false;
      if (isCanceledRef.current) return;
      const puterObj = (window as any).puter;
      if (puterReady && puterObj && puterObj.ai && puterObj.ai.txt2speech) {
        try {
          setIsTtsLoading(true);
          const voiceModel = currentLang === 'es' ? 'es-ES-AlvaroNeural' : 'en-US-JennyNeural';
          const audio = await puterObj.ai.txt2speech(cleanPara, {
            provider: 'aws-polly',
            voice: currentLang === 'es' ? 'Lucia' : 'Joanna',
          });

          setIsTtsLoading(false);
          if (isCanceledRef.current) return;

          currentAudioElementRef.current = audio;
          audio.playbackRate = speechRate;
          audio.onended = () => {
            if (!isCanceledRef.current) {
              playWithAI(index + 1);
            }
          };
          audio.onerror = () => {
            // Fallback to browser TTS if cloud stream fails
            playWithBrowser(index);
          };
          audio.play();
          setSpeechState('playing');
          return;
        } catch (e) {
          console.warn('AI TTS failed, falling back to Browser Neural TTS:', e);
          setIsTtsLoading(false);
        }
      }

      // Browser Fallback
      setIsTtsLoading(false);
      playWithBrowser(index);
    };

    // Native Browser TTS fallback
    const playWithBrowser = (index: number) => {
      if (isCanceledRef.current || index >= paragraphs.length) {
        setSpeechState('idle');
        setActiveParagraphIndex(null);
        return;
      }

      setActiveParagraphIndex(index);
      // paragraphs[] is already markup-free (shared parser); only the speech
      // pause normalization (em dash → space) remains.
      const cleanPara = paragraphs[index].replace(/—/g, ' ').trim();

      if (window.speechSynthesis) {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance(cleanPara);
        utterance.rate = speechRate;
        utterance.pitch = speechPitch;

        if (selectedVoiceURI) {
          const v = availableVoices.find((x) => x.voiceURI === selectedVoiceURI);
          if (v) utterance.voice = v;
        }

        utterance.onend = () => {
          if (!isCanceledRef.current) {
            playWithBrowser(index + 1);
          }
        };

        utterance.onerror = () => {
          setSpeechState('idle');
        };

        window.speechSynthesis.speak(utterance);
        setSpeechState('playing');
      }
    };

    setSpeechState('playing');
    if (ttsEngine === 'ai') {
      playWithAI(pIdx);
    } else {
      playWithBrowser(pIdx);
    }

    if (isSolfeggioActive) {
      startSolfeggio();
    }
  };

  const pauseAudiobook = () => {
    if (currentAudioElementRef.current && !currentAudioElementRef.current.paused) {
      currentAudioElementRef.current.pause();
    }
    if (typeof window !== 'undefined' && window.speechSynthesis) {
      window.speechSynthesis.pause();
    }
    setSpeechState('paused');
  };

  const resumeAudiobook = () => {
    if (currentAudioElementRef.current && currentAudioElementRef.current.paused) {
      currentAudioElementRef.current.play();
    } else if (typeof window !== 'undefined' && window.speechSynthesis && window.speechSynthesis.paused) {
      window.speechSynthesis.resume();
    } else {
      startAudiobook();
    }
    setSpeechState('playing');
  };

  const stopAudiobook = () => {
    isCanceledRef.current = true;
    if (currentAudioElementRef.current) {
      currentAudioElementRef.current.pause();
      currentAudioElementRef.current.currentTime = 0;
      currentAudioElementRef.current = null;
    }
    if (typeof window !== 'undefined' && window.speechSynthesis) {
      window.speechSynthesis.cancel();
    }
    setSpeechState('idle');
    setActiveParagraphIndex(null);
    setIsTtsLoading(false);
  };

  // Update theme in localStorage
  const handleThemeChange = (newTheme: ReaderTheme) => {
    setTheme(newTheme);
    localStorage.setItem('gc_reader_theme', newTheme);
  };

  const handleFontChange = (newFont: ReaderFont) => {
    setFontFamily(newFont);
    localStorage.setItem('gc_reader_font', newFont);
  };

  const handleSizeChange = (delta: number) => {
    setFontSize((prev) => {
      const next = Math.min(32, Math.max(14, prev + delta));
      localStorage.setItem('gc_reader_size', String(next));
      return next;
    });
  };

  // Handle Scroll Progress
  const handleScroll = () => {
    if (!contentRef.current) return;
    // Scroll arms position writes only for a visitor with no saved place; when
    // a place is saved (resume card shown or dismissed) only explicit
    // navigation re-arms, so casual scrolling can never overwrite a deeper
    // saved place with the chapter-1 start.
    if (!resume) posSaveArmed.current = true;
    const { scrollTop, scrollHeight, clientHeight } = contentRef.current;
    if (scrollHeight <= clientHeight) {
      setScrollProgress(100);
      // Reading-progress memory (auto-improve 2027-01-01): the chapter fits
      // entirely on screen — it has been seen in full.
      markCurrentChapterRead();
      return;
    }
    const progress = (scrollTop / (scrollHeight - clientHeight)) * 100;
    const pct = Math.min(100, Math.max(0, Math.round(progress)));
    setScrollProgress(pct);
    // Reading-progress memory: reaching the bottom threshold finishes the
    // chapter even without clicking on — a scroll-through is a read too.
    if (pct >= READ_SCROLL_THRESHOLD) markCurrentChapterRead();
  };

  // Persist the reading position (auto-improve 2026-12-29) whenever the reader
  // moves — but only after a real interaction (posSaveArmed) and never while the
  // resume card awaits a decision, so a passive visit can't clobber the saved
  // place with the chapter-1 start.
  useEffect(() => {
    if (!posSaveArmed.current) return;
    if (resume && resume.visible) return;
    saveReaderPosition({
      bookId: selectedBook.id,
      chapterIndex: currentChapterIndex,
      lang: currentLang,
      progress: scrollProgress,
    });
  }, [selectedBook.id, currentChapterIndex, currentLang, scrollProgress, resume]);

  // Explicit forward navigation (Next button / ArrowRight) means the reader
  // finished this chapter: mark it read before moving on (auto-improve
  // 2027-01-01). Backward moves and TOC jumps (goToChapter) never mark —
  // browsing is not reading.
  const advanceChapter = () => {
    if (currentChapterIndex >= chapters.length - 1) return;
    markCurrentChapterRead();
    goToChapter(currentChapterIndex + 1);
  };

  // Keyboard navigation
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'ArrowRight' && currentChapterIndex < chapters.length - 1) {
        advanceChapter();
      } else if (e.key === 'ArrowLeft' && currentChapterIndex > 0) {
        goToChapter(currentChapterIndex - 1);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentChapterIndex, chapters.length, selectedBook.id]);

  const goToChapter = (index: number) => {
    posSaveArmed.current = true;
    pendingScrollRestore.current = null;
    stopAudiobook();
    setCurrentChapterIndex(index);
    setIsTocOpen(false);
    if (contentRef.current) {
      contentRef.current.scrollTop = 0;
    }
  };

  // End-of-book CTA: open the next volume at its first chapter — same semantics
  // as the book dropdown (audio stopped, chapter reset) plus a scroll to top.
  const continueToNextBook = () => {
    if (!nextBook) return;
    posSaveArmed.current = true;
    pendingScrollRestore.current = null;
    stopAudiobook();
    setSelectedBook(nextBook);
    setCurrentChapterIndex(0);
    setIsTocOpen(false);
    if (contentRef.current) {
      contentRef.current.scrollTop = 0;
    }
  };

  // Restore the in-chapter scroll fraction once the chapter's text is on
  // screen. Shared by both resume paths below.
  const applyScrollRestore = () => {
    const target = pendingScrollRestore.current;
    if (target === null || !contentRef.current) return;
    pendingScrollRestore.current = null;
    const el = contentRef.current;
    const max = el.scrollHeight - el.clientHeight;
    if (max > 0) el.scrollTop = (target / 100) * max;
    handleScroll();
  };

  // Resume card (auto-improve 2026-12-29): jump back to the saved place — the
  // book/chapter/language navigation of an explicit chapter change plus the
  // in-chapter scroll fraction, restored once the chapter's text has landed.
  const resumeSavedPosition = () => {
    const p = savedPos;
    if (!p) return;
    const book = THE_NEURAL_WARS_BOOKS.find((b) => b.id === p.bookId);
    if (!book) return;
    posSaveArmed.current = true;
    stopAudiobook();
    contentLangLocked.current = true;
    setCurrentLang(p.lang);
    setSelectedBook(book);
    const chaptersInLang = book.chapters[p.lang] || book.chapters.es;
    const chapterIndex = Math.min(Math.max(0, p.chapterIndex), chaptersInLang.length - 1);
    setCurrentChapterIndex(chapterIndex);
    setIsTocOpen(false);
    if (contentRef.current) {
      contentRef.current.scrollTop = 0;
    }
    pendingScrollRestore.current = p.progress;
    setResume((r) => (r ? { ...r, visible: false } : r));
    // Resuming onto the chapter already on screen re-runs no content load, so
    // the effect below would never fire — flush the restore on the next frame
    // (post-layout) instead. When a reload IS coming the effect does it.
    const sameChapter =
      book.id === selectedBook.id && chapterIndex === currentChapterIndex && p.lang === currentLang;
    if (sameChapter && !isContentLoading) {
      window.requestAnimationFrame(() => {
        if (pendingScrollRestore.current !== null) applyScrollRestore();
      });
    }
  };

  // "Not now": keep the saved place intact (no write is armed by dismissing)
  // and hide the card for this session only.
  const dismissResumeCard = () => {
    setResume((r) => (r ? { ...r, visible: false } : r));
  };

  // Restore the in-chapter scroll fraction once the resumed chapter's text has
  // landed. A chapter change always passes through isContentLoading, so this
  // runs exactly once per resume and then clears itself.
  useEffect(() => {
    if (pendingScrollRestore.current === null || isContentLoading) return;
    applyScrollRestore();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isContentLoading, chapterContent]);

  // Theme Styles Configuration
  const themeStyles = {
    dark: {
      bg: '#0a0a10',
      contentBg: '#0f111a',
      text: '#f1f5f9',
      muted: '#94a3b8',
      border: 'rgba(255, 255, 255, 0.08)',
      headerBg: 'rgba(15, 17, 26, 0.95)',
      accent: '#a855f7',
      accentGlow: 'rgba(168, 85, 247, 0.35)',
      activeHighlight: 'rgba(168, 85, 247, 0.14)',
      panelBg: 'rgba(15, 17, 26, 0.98)',
    },
    sepia: {
      bg: '#fbf0d9',
      contentBg: '#f6ebd2',
      text: '#3b2f20',
      muted: '#7a6552',
      border: 'rgba(150, 91, 37, 0.15)',
      headerBg: 'rgba(246, 235, 210, 0.98)',
      accent: '#965b25',
      accentGlow: 'rgba(150, 91, 37, 0.3)',
      activeHighlight: 'rgba(150, 91, 37, 0.12)',
      panelBg: 'rgba(246, 235, 210, 0.98)',
    },
    light: {
      bg: '#f8fafc',
      contentBg: '#ffffff',
      text: '#0f172a',
      muted: '#64748b',
      border: 'rgba(0, 0, 0, 0.08)',
      headerBg: 'rgba(248, 250, 252, 0.98)',
      accent: '#6366f1',
      accentGlow: 'rgba(99, 102, 241, 0.3)',
      activeHighlight: 'rgba(99, 102, 241, 0.08)',
      panelBg: 'rgba(255, 255, 255, 0.98)',
    },
    cosmic: {
      bg: '#05060b',
      contentBg: '#090a14',
      text: '#ede9fe',
      muted: '#a78bfa',
      border: 'rgba(168, 85, 247, 0.25)',
      headerBg: 'rgba(10, 11, 22, 0.98)',
      accent: '#38bdf8',
      accentGlow: 'rgba(56, 189, 248, 0.4)',
      activeHighlight: 'rgba(56, 189, 248, 0.15)',
      panelBg: 'rgba(10, 11, 22, 0.98)',
    },
  };

  const activeTheme = themeStyles[theme];

  const fontStyles = {
    serif: '"Merriweather", "Georgia", "Baskerville", serif',
    sans: '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif',
    mono: '"JetBrains Mono", monospace',
  };

  // Render Markdown Chapter Content with active paragraph highlighting.
  // Blocks and inline nodes come from ./readerMarkdown (shared with the
  // audiobook paragraph list), so inline markup renders as real elements, ATX
  // headings never merge, and the spoken-paragraph counter always matches the
  // rendered blocks.
  const renderChapterContent = (markdownText: string) => {
    const blocks = parseBlocks(markdownText);
    let validParaCount = 0;
    // Heading-outline guard (a11y "heading-order"): a rendered heading may drop at
    // most one level below the previous one. Visual styles stay keyed to the
    // markdown level, so clamping never changes how the chapter looks.
    let lastHeadingLevel = 0;
    const headingStyles: Record<number, React.CSSProperties> = {
      1: {
        fontSize: `${fontSize * 1.8}px`,
        fontWeight: 900,
        color: activeTheme.accent,
        marginTop: '1em',
        marginBottom: '0.4em',
        lineHeight: 1.25,
        letterSpacing: '-0.02em',
        borderBottom: `1px solid ${activeTheme.border}`,
        paddingBottom: '0.4em',
      },
      2: {
        fontSize: `${fontSize * 1.35}px`,
        fontWeight: 700,
        color: activeTheme.text,
        marginTop: '1.4em',
        marginBottom: '0.5em',
      },
      3: {
        fontSize: `${fontSize * 1.15}px`,
        fontWeight: 600,
        color: activeTheme.muted,
        marginTop: '1em',
        marginBottom: '0.4em',
      },
    };

    // Inline nodes → React: **strong**, *em* and `code` render as real
    // elements; unmatched markers stay literal text nodes (nothing dropped).
    const renderInlineNodes = (nodes: InlineNode[], keyBase: string): React.ReactNode[] =>
      nodes.map((node, i) => {
        const key = `${keyBase}-${i}`;
        if (node.type === 'text') return <React.Fragment key={key}>{node.text}</React.Fragment>;
        if (node.type === 'code') {
          return (
            <code
              key={key}
              style={{
                fontFamily: '"JetBrains Mono", monospace',
                fontSize: '0.92em',
                background:
                  theme === 'dark' || theme === 'cosmic'
                    ? 'rgba(255,255,255,0.08)'
                    : 'rgba(0,0,0,0.06)',
                padding: '0.12em 0.4em',
                borderRadius: '5px',
              }}
            >
              {node.text}
            </code>
          );
        }
        return node.type === 'strong' ? (
          <strong key={key}>{renderInlineNodes(node.children, key)}</strong>
        ) : (
          <em key={key}>{renderInlineNodes(node.children, key)}</em>
        );
      });

    // A block's lines: markdown hard breaks (two+ trailing spaces or a
    // trailing backslash) become <br/>; soft-wrapped lines join with one space.
    const renderLines = (lines: string[], keyBase: string): React.ReactNode[] =>
      lines.map((line, li) => (
        <React.Fragment key={`${keyBase}-l${li}`}>
          {li > 0 ? (isHardBreak(lines[li - 1]) ? <br /> : ' ') : null}
          {renderInlineNodes(parseInline(line.replace(/( {2,}|\\)$/, '')), `${keyBase}-l${li}`)}
        </React.Fragment>
      ));

    return blocks.map((block, idx) => {
      if (block.type === 'heading') {
        const mdLevel = block.level;
        const level = lastHeadingLevel === 0 ? mdLevel : Math.min(mdLevel, lastHeadingLevel + 1);
        lastHeadingLevel = level;
        const HeadingTag = `h${level}` as 'h1' | 'h2' | 'h3';
        return (
          <HeadingTag key={idx} style={headingStyles[mdLevel]}>
            {renderLines(block.lines, `h${idx}`)}
          </HeadingTag>
        );
      }

      if (block.type === 'hr') {
        return (
          <div
            key={idx}
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              margin: '2.5rem 0',
              color: activeTheme.accent,
              opacity: 0.6,
              letterSpacing: '8px',
            }}
          >
            ✦ ✦ ✦
          </div>
        );
      }

      if (block.type === 'code') {
        return (
          <pre
            key={idx}
            style={{
              fontFamily: '"JetBrains Mono", monospace',
              fontSize: `${fontSize * 0.92}px`,
              lineHeight: 1.55,
              whiteSpace: 'pre-wrap',
              background:
                theme === 'dark' || theme === 'cosmic'
                  ? 'rgba(255,255,255,0.05)'
                  : 'rgba(0,0,0,0.04)',
              padding: '1rem 1.2rem',
              borderRadius: '10px',
              margin: '1.2rem 0',
              overflowX: 'auto',
            }}
          >
            {block.lines.join('\n')}
          </pre>
        );
      }

      // Speakable prose (paragraph + quote) shares one counter with the
      // audiobook paragraph list (isSpeakable), so the spoken highlight always
      // lands on the block being read aloud.
      const thisParaIdx = validParaCount++;
      const isCurrentSpoken = activeParagraphIndex === thisParaIdx;

      if (block.type === 'quote') {
        return (
          <blockquote
            key={idx}
            style={{
              borderLeft: `4px solid ${activeTheme.accent}`,
              paddingLeft: '1.25rem',
              margin: '1.4rem 0',
              fontStyle: 'italic',
              color: activeTheme.muted,
              background: isCurrentSpoken ? activeTheme.activeHighlight : theme === 'dark' || theme === 'cosmic' ? 'rgba(255,255,255,0.03)' : 'rgba(0,0,0,0.03)',
              padding: '1rem 1.4rem',
              borderRadius: '0 10px 10px 0',
              boxShadow: isCurrentSpoken ? `0 0 20px ${activeTheme.accentGlow}` : 'none',
              transition: 'background 0.3s ease',
            }}
          >
            {renderLines(block.lines, `q${idx}`)}
          </blockquote>
        );
      }

      const first = block.lines[0] ?? '';
      const isDialogue = first.startsWith('—') || first.startsWith('-');

      return (
        <p
          key={idx}
          style={{
            fontSize: `${fontSize}px`,
            lineHeight: lineHeight,
            marginBottom: '1.3em',
            textIndent: isDialogue ? '0' : '1.8em',
            color: activeTheme.text,
            textAlign: 'justify',
            hyphens: 'auto',
            background: isCurrentSpoken ? activeTheme.activeHighlight : 'transparent',
            borderRadius: '8px',
            padding: isCurrentSpoken ? '8px 12px' : '0',
            transition: 'background 0.3s ease, border-left 0.3s ease',
            borderLeft: isCurrentSpoken ? `4px solid ${activeTheme.accent}` : '4px solid transparent',
            boxShadow: isCurrentSpoken ? `0 0 20px ${activeTheme.accentGlow}` : 'none',
          }}
        >
          {renderLines(block.lines, `p${idx}`)}
        </p>
      );
    });
  };

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        height: isFullscreen ? '100vh' : '88vh',
        background: activeTheme.bg,
        color: activeTheme.text,
        fontFamily: fontStyles[fontFamily],
        position: 'relative',
        overflow: 'hidden',
        transition: 'background 0.3s ease, color 0.3s ease',
      }}
    >
      {/* 1. TOP PROGRESS BAR */}
      <div
        style={{
          height: '3px',
          width: '100%',
          background: 'rgba(255, 255, 255, 0.05)',
          position: 'relative',
          zIndex: 45,
        }}
      >
        <div
          style={{
            height: '100%',
            width: `${scrollProgress}%`,
            background: `linear-gradient(90deg, ${activeTheme.accent}, #38bdf8)`,
            boxShadow: `0 0 10px ${activeTheme.accentGlow}`,
            transition: 'width 0.15s ease-out',
          }}
        />
      </div>

      {/* 2. REFINED HEADER TOOLBAR */}
      <header
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          padding: '0.8rem 1.5rem',
          background: activeTheme.headerBg,
          borderBottom: `1px solid ${activeTheme.border}`,
          backdropFilter: 'blur(16px)',
          zIndex: 40,
        }}
      >
        {/* Left: Navigation & Book Selector */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
          {onBackToPortal && (
            <button
              onClick={onBackToPortal}
              style={{
                background: 'rgba(255, 255, 255, 0.05)',
                border: `1px solid ${activeTheme.border}`,
                color: activeTheme.muted,
                padding: '6px 12px',
                borderRadius: '8px',
                cursor: 'pointer',
                fontSize: '0.85rem',
                fontWeight: 600,
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                transition: 'all 0.2s',
              }}
              title={t('reader_back_portal_title')}
            >
              ◀ Portal
            </button>
          )}

          <button
            onClick={() => setIsTocOpen(!isTocOpen)}
            style={{
              background: isTocOpen ? activeTheme.accentGlow : 'rgba(255, 255, 255, 0.05)',
              border: isTocOpen ? `1px solid ${activeTheme.accent}` : `1px solid ${activeTheme.border}`,
              color: isTocOpen ? activeTheme.accent : activeTheme.text,
              padding: '6px 12px',
              borderRadius: '8px',
              cursor: 'pointer',
              fontSize: '0.85rem',
              fontWeight: 700,
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
              transition: 'all 0.2s',
            }}
          >
            <span>{t('reader_chapters')}</span>
            <span style={{ fontSize: '0.75rem', opacity: 0.75 }}>
              ({currentChapterIndex + 1}/{chapters.length})
            </span>
          </button>

          {/* Book Dropdown */}
          <select
            value={selectedBook.id}
            aria-label={t('reader_select_book')}
            onChange={(e) => {
              const b = THE_NEURAL_WARS_BOOKS.find((x) => x.id === e.target.value);
              if (b) {
                posSaveArmed.current = true;
                pendingScrollRestore.current = null;
                setSelectedBook(b);
                setCurrentChapterIndex(0);
                stopAudiobook();
              }
            }}
            style={{
              background: 'rgba(255, 255, 255, 0.05)',
              border: `1px solid ${activeTheme.border}`,
              color: activeTheme.text,
              padding: '6px 12px',
              borderRadius: '8px',
              fontSize: '0.82rem',
              fontWeight: 600,
              outline: 'none',
              cursor: 'pointer',
              maxWidth: '240px',
            }}
          >
            {THE_NEURAL_WARS_BOOKS.map((b) => (
              <option key={b.id} value={b.id} style={{ background: '#0f172a', color: '#fff' }}>
                {b.title[currentLang] || b.title.es}
              </option>
            ))}
          </select>
        </div>

        {/* Right Controls */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
          {/* AUDIOBOOK TOGGLE */}
          <button
            onClick={() => setIsAudioOpen(!isAudioOpen)}
            style={{
              background: isAudioOpen || speechState === 'playing' ? activeTheme.accent : 'rgba(255, 255, 255, 0.05)',
              border: `1px solid ${isAudioOpen || speechState === 'playing' ? activeTheme.accent : activeTheme.border}`,
              color: isAudioOpen || speechState === 'playing' ? '#fff' : activeTheme.text,
              padding: '6px 14px',
              borderRadius: '8px',
              cursor: 'pointer',
              fontSize: '0.82rem',
              fontWeight: 800,
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
              boxShadow: isAudioOpen || speechState === 'playing' ? `0 0 15px ${activeTheme.accentGlow}` : 'none',
              transition: 'all 0.2s',
            }}
            title={t('reader_audiobook_title')}
          >
            <span>🎧</span>
            <span>{speechState === 'playing' ? t('reader_narrating') : t('reader_audiobook')}</span>
          </button>

          {/* Language Switcher */}
          <button
            onClick={() => {
              posSaveArmed.current = true;
              contentLangLocked.current = true;
              setCurrentLang((prev) => (prev === 'es' ? 'en' : 'es'));
              stopAudiobook();
            }}
            style={{
              background: 'rgba(255, 255, 255, 0.05)',
              border: `1px solid ${activeTheme.border}`,
              color: activeTheme.text,
              padding: '6px 12px',
              borderRadius: '8px',
              cursor: 'pointer',
              fontSize: '0.8rem',
              fontWeight: 800,
              transition: 'all 0.2s',
            }}
            title={t('reader_lang_toggle_title')}
          >
            {currentLang === 'es' ? '🇪🇸 ES' : '🇺🇸 EN'}
          </button>

          {/* Settings & Appearance */}
          <button
            onClick={() => setShowSettings(!showSettings)}
            style={{
              background: showSettings ? activeTheme.accentGlow : 'rgba(255, 255, 255, 0.05)',
              border: showSettings ? `1px solid ${activeTheme.accent}` : `1px solid ${activeTheme.border}`,
              color: showSettings ? activeTheme.accent : activeTheme.text,
              padding: '6px 12px',
              borderRadius: '8px',
              cursor: 'pointer',
              fontSize: '0.85rem',
              fontWeight: 800,
              transition: 'all 0.2s',
            }}
            title={t('reader_settings_title')}
          >
            Aa
          </button>

          {/* Zen Fullscreen */}
          <button
            onClick={() => setIsFullscreen(!isFullscreen)}
            style={{
              background: 'rgba(255, 255, 255, 0.05)',
              border: `1px solid ${activeTheme.border}`,
              color: activeTheme.text,
              padding: '6px 12px',
              borderRadius: '8px',
              cursor: 'pointer',
              fontSize: '0.82rem',
              fontWeight: 600,
              transition: 'all 0.2s',
            }}
            title={t('reader_zen_title')}
          >
            {isFullscreen ? t('reader_zen_exit') : '⤢ Zen'}
          </button>
        </div>
      </header>

      {/* 3. PREMIUM AUDIOBOOK & SOLFEGGIO CONTROLS DOCK */}
      {isAudioOpen && (
        <div
          style={{
            background: activeTheme.panelBg,
            borderBottom: `1px solid ${activeTheme.border}`,
            padding: '0.85rem 1.5rem',
            display: 'flex',
            flexWrap: 'wrap',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '1rem',
            boxShadow: '0 10px 25px rgba(0,0,0,0.3)',
            zIndex: 35,
            animation: 'fadeIn 0.2s ease-out',
          }}
        >
          {/* Play, Pause, Resume, Stop Buttons */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            {speechState === 'idle' && (
              <button
                onClick={startAudiobook}
                disabled={isTtsLoading}
                style={{
                  background: 'linear-gradient(135deg, #a855f7 0%, #38bdf8 100%)',
                  border: 'none',
                  color: '#fff',
                  padding: '8px 20px',
                  borderRadius: '24px',
                  cursor: isTtsLoading ? 'wait' : 'pointer',
                  fontWeight: 800,
                  fontSize: '0.85rem',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  boxShadow: '0 4px 15px rgba(168, 85, 247, 0.4)',
                  transition: 'all 0.2s',
                }}
              >
                {isTtsLoading ? t('reader_synth_voice') : t('reader_start_narration')}
              </button>
            )}

            {speechState === 'playing' && (
              <button
                onClick={pauseAudiobook}
                style={{
                  background: 'rgba(245, 158, 11, 0.2)',
                  border: '1px solid #f59e0b',
                  color: '#f59e0b',
                  padding: '8px 18px',
                  borderRadius: '24px',
                  cursor: 'pointer',
                  fontWeight: 800,
                  fontSize: '0.85rem',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                }}
              >
                {t('reader_pause')}
              </button>
            )}

            {speechState === 'paused' && (
              <button
                onClick={resumeAudiobook}
                style={{
                  background: 'rgba(34, 197, 94, 0.2)',
                  border: '1px solid #22c55e',
                  color: '#22c55e',
                  padding: '8px 18px',
                  borderRadius: '24px',
                  cursor: 'pointer',
                  fontWeight: 800,
                  fontSize: '0.85rem',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                }}
              >
                {t('reader_resume')}
              </button>
            )}

            {/* Always visible Stop Button whenever not idle */}
            {speechState !== 'idle' && (
              <button
                onClick={stopAudiobook}
                style={{
                  background: 'rgba(239, 68, 68, 0.2)',
                  border: '1px solid #ef4444',
                  color: '#ef4444',
                  padding: '8px 16px',
                  borderRadius: '24px',
                  cursor: 'pointer',
                  fontWeight: 800,
                  fontSize: '0.85rem',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '4px',
                  transition: 'all 0.2s',
                }}
                title={t('reader_stop_title')}
              >
                {t('reader_stop')}
              </button>
            )}

            {speechState === 'playing' && (
              <div style={{ color: activeTheme.accent, fontSize: '0.9rem', letterSpacing: '3px', marginLeft: '8px' }}>
                 ▂▃▅▆▇
              </div>
            )}
          </div>

          {/* Engine, Voice, Speed, and Solfeggio Controls */}
          <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
            {/* Voice Engine Toggle */}
            <div style={{ display: 'flex', background: 'rgba(255, 255, 255, 0.05)', borderRadius: '6px', overflow: 'hidden', border: `1px solid ${activeTheme.border}` }}>
              <button
                onClick={() => {
                  stopAudiobook();
                  setTtsEngine('ai');
                }}
                style={{
                  background: ttsEngine === 'ai' ? activeTheme.accent : 'transparent',
                  color: ttsEngine === 'ai' ? '#fff' : activeTheme.muted,
                  border: 'none',
                  padding: '4px 10px',
                  fontSize: '0.75rem',
                  fontWeight: 700,
                  cursor: 'pointer',
                }}
                title={t('reader_engine_ai_title')}
              >
                {t('reader_engine_ai')}
              </button>
              <button
                onClick={() => {
                  stopAudiobook();
                  setTtsEngine('browser');
                }}
                style={{
                  background: ttsEngine === 'browser' ? activeTheme.accent : 'transparent',
                  color: ttsEngine === 'browser' ? '#fff' : activeTheme.muted,
                  border: 'none',
                  padding: '4px 10px',
                  fontSize: '0.75rem',
                  fontWeight: 700,
                  cursor: 'pointer',
                }}
                title={t('reader_engine_browser_title')}
              >
                {t('reader_engine_browser')}
              </button>
            </div>

            {/* Voice Dropdown for Browser Engine */}
            {ttsEngine === 'browser' && availableVoices.length > 0 && (
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span id="kr-voice-label" style={{ fontSize: '0.75rem', color: activeTheme.muted }}>{t('reader_voice_label')}</span>
                <select
                  value={selectedVoiceURI}
                  aria-labelledby="kr-voice-label"
                  onChange={(e) => {
                    setSelectedVoiceURI(e.target.value);
                    if (speechState === 'playing') {
                      stopAudiobook();
                      setTimeout(startAudiobook, 200);
                    }
                  }}
                  style={{
                    background: 'rgba(255, 255, 255, 0.06)',
                    border: `1px solid ${activeTheme.border}`,
                    color: activeTheme.text,
                    padding: '4px 8px',
                    borderRadius: '6px',
                    fontSize: '0.75rem',
                    maxWidth: '170px',
                  }}
                >
                  {availableVoices
                    .filter((v) => v.lang.toLowerCase().startsWith(currentLang === 'es' ? 'es' : 'en'))
                    .map((v) => (
                      <option key={v.voiceURI} value={v.voiceURI} style={{ background: '#0f172a', color: '#fff' }}>
                        {v.name}
                      </option>
                    ))}
                </select>
              </div>
            )}

            {/* Speed Multiplier */}
            <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
              <span style={{ fontSize: '0.75rem', color: activeTheme.muted }}>{t('reader_speed_label')}</span>
              {[0.8, 1.0, 1.2, 1.5].map((rate) => (
                <button
                  key={rate}
                  onClick={() => {
                    setSpeechRate(rate);
                    if (currentAudioElementRef.current) {
                      currentAudioElementRef.current.playbackRate = rate;
                    }
                  }}
                  style={{
                    background: speechRate === rate ? activeTheme.accent : 'rgba(255, 255, 255, 0.05)',
                    color: speechRate === rate ? '#fff' : activeTheme.text,
                    border: `1px solid ${activeTheme.border}`,
                    padding: '3px 8px',
                    borderRadius: '6px',
                    fontSize: '0.75rem',
                    cursor: 'pointer',
                    fontWeight: 700,
                  }}
                >
                  {rate}x
                </button>
              ))}
            </div>

            {/* 432 Hz Solfeggio Meditation Drone */}
            <button
              onClick={toggleSolfeggio}
              style={{
                background: isSolfeggioActive ? 'rgba(56, 189, 248, 0.2)' : 'rgba(255, 255, 255, 0.05)',
                border: isSolfeggioActive ? '1px solid #38bdf8' : `1px solid ${activeTheme.border}`,
                color: isSolfeggioActive ? '#38bdf8' : activeTheme.muted,
                padding: '4px 12px',
                borderRadius: '16px',
                cursor: 'pointer',
                fontSize: '0.75rem',
                fontWeight: 700,
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                boxShadow: isSolfeggioActive ? '0 0 12px rgba(56, 189, 248, 0.3)' : 'none',
              }}
              title={t('reader_solfeggio_title')}
            >
              <span>🌊</span>
              <span>{isSolfeggioActive ? t('reader_solfeggio_active') : 'Solfeggio 432 Hz'}</span>
            </button>
          </div>
        </div>
      )}

      {/* 4. SETTINGS MODAL / POPUP */}
      {showSettings && (
        <div
          style={{
            position: 'absolute',
            top: '60px',
            right: '20px',
            background: activeTheme.panelBg,
            border: `1px solid ${activeTheme.border}`,
            borderRadius: '16px',
            padding: '1.5rem',
            boxShadow: '0 25px 50px rgba(0,0,0,0.6)',
            zIndex: 50,
            width: '300px',
            display: 'flex',
            flexDirection: 'column',
            gap: '1.25rem',
            backdropFilter: 'blur(20px)',
          }}
        >
          {/* Themes */}
          <div>
            <div style={{ fontSize: '0.75rem', color: activeTheme.muted, marginBottom: '8px', fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.5px' }}>
              {t('reader_theme_heading')}
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '6px' }}>
              {[
                { id: 'dark', labelKey: 'reader_theme_dark', bg: '#0a0a10', border: '#a855f7' },
                { id: 'sepia', labelKey: 'reader_theme_sepia', bg: '#fbf0d9', border: '#965b25' },
                { id: 'light', labelKey: 'reader_theme_light', bg: '#ffffff', border: '#6366f1' },
                { id: 'cosmic', labelKey: 'reader_theme_cosmic', bg: '#090a14', border: '#38bdf8' },
              ].map((opt) => (
                <button
                  key={opt.id}
                  onClick={() => handleThemeChange(opt.id as ReaderTheme)}
                  style={{
                    background: opt.bg,
                    border: theme === opt.id ? `2px solid ${opt.border}` : '1px solid rgba(255,255,255,0.1)',
                    borderRadius: '8px',
                    padding: '10px 4px',
                    color: opt.id === 'sepia' || opt.id === 'light' ? '#000' : '#fff',
                    fontSize: '0.72rem',
                    cursor: 'pointer',
                    fontWeight: 800,
                  }}
                >
                  {t(opt.labelKey)}
                </button>
              ))}
            </div>
          </div>

          {/* Typography */}
          <div>
            <div style={{ fontSize: '0.75rem', color: activeTheme.muted, marginBottom: '8px', fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.5px' }}>
              {t('reader_typography_heading')}
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '6px' }}>
              {[
                { id: 'serif', label: 'Serif' },
                { id: 'sans', label: 'Sans' },
                { id: 'mono', label: 'Mono' },
              ].map((f) => (
                <button
                  key={f.id}
                  onClick={() => handleFontChange(f.id as ReaderFont)}
                  style={{
                    background: fontFamily === f.id ? activeTheme.accent : 'rgba(255,255,255,0.06)',
                    color: fontFamily === f.id ? '#fff' : activeTheme.text,
                    border: `1px solid ${activeTheme.border}`,
                    borderRadius: '8px',
                    padding: '8px',
                    fontSize: '0.8rem',
                    cursor: 'pointer',
                    fontWeight: 700,
                  }}
                >
                  {f.label}
                </button>
              ))}
            </div>
          </div>

          {/* Font Size */}
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span style={{ fontSize: '0.75rem', color: activeTheme.muted, fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                {t('reader_font_size_label')}
              </span>
              <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                <button
                  onClick={() => handleSizeChange(-1)}
                  style={{
                    background: 'rgba(255,255,255,0.08)',
                    border: 'none',
                    color: activeTheme.text,
                    padding: '6px 12px',
                    borderRadius: '6px',
                    cursor: 'pointer',
                    fontWeight: 800,
                  }}
                >
                  A-
                </button>
                <span style={{ fontSize: '0.9rem', fontWeight: 800, minWidth: '28px', textAlign: 'center' }}>
                  {fontSize}px
                </span>
                <button
                  onClick={() => handleSizeChange(1)}
                  style={{
                    background: 'rgba(255,255,255,0.08)',
                    border: 'none',
                    color: activeTheme.text,
                    padding: '6px 12px',
                    borderRadius: '6px',
                    cursor: 'pointer',
                    fontWeight: 800,
                  }}
                >
                  A+
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 5. TABLE OF CONTENTS DRAWER */}
      {isTocOpen && (
        <div
          style={{
            position: 'absolute',
            top: '58px',
            left: 0,
            bottom: 0,
            width: '340px',
            background: activeTheme.panelBg,
            borderRight: `1px solid ${activeTheme.border}`,
            zIndex: 45,
            overflowY: 'auto',
            padding: '1.5rem',
            boxShadow: '15px 0 40px rgba(0,0,0,0.6)',
            backdropFilter: 'blur(20px)',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.25rem' }}>
            <h3 style={{ margin: 0, fontSize: '1.1rem', fontWeight: 900, color: activeTheme.accent }}>
              {t('reader_toc_title')}
            </h3>
            <button
              onClick={() => setIsTocOpen(false)}
              style={{ background: 'none', border: 'none', color: activeTheme.muted, cursor: 'pointer', fontSize: '1.1rem' }}
            >
              ✕
            </button>
          </div>

          {/* Reading progress (auto-improve 2027-01-01): how much of this book
              is finished — real data from the read-state memory, never a
              guessed figure. */}
          <div style={{ marginBottom: '1.25rem' }}>
            <div style={{ fontSize: '0.78rem', color: activeTheme.muted, marginBottom: '6px' }}>
              {t('reader_toc_read_progress', { n: bookReadCount, total: chapters.length })}
            </div>
            <div
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={chapters.length}
              aria-valuenow={bookReadCount}
              style={{ height: '4px', borderRadius: '2px', background: activeTheme.border, overflow: 'hidden' }}
            >
              <div
                style={{
                  width: `${chapters.length > 0 ? (bookReadCount / chapters.length) * 100 : 0}%`,
                  height: '100%',
                  borderRadius: '2px',
                  background: 'linear-gradient(135deg, #a855f7 0%, #38bdf8 100%)',
                  transition: 'width 0.3s ease',
                }}
              />
            </div>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
            {chapters.map((ch, idx) => (
              <div
                key={ch.id}
                onClick={() => goToChapter(idx)}
                style={{
                  padding: '12px 14px',
                  borderRadius: '10px',
                  cursor: 'pointer',
                  background: currentChapterIndex === idx ? activeTheme.activeHighlight : 'transparent',
                  borderLeft: currentChapterIndex === idx ? `4px solid ${activeTheme.accent}` : '4px solid transparent',
                  transition: 'background 0.2s ease',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'flex-start', gap: '8px' }}>
                  <div style={{ flex: 1, fontSize: '0.88rem', fontWeight: currentChapterIndex === idx ? 800 : 500, color: currentChapterIndex === idx ? activeTheme.accent : activeTheme.text }}>
                    {ch.title}
                  </div>
                  {isChapterRead(readState, selectedBook.id, idx) && (
                    <span
                      role="img"
                      aria-label={t('reader_chapter_read')}
                      title={t('reader_chapter_read')}
                      style={{ color: activeTheme.accent, fontSize: '0.82rem', fontWeight: 800, lineHeight: 1.5, flexShrink: 0 }}
                    >
                      ✓
                    </span>
                  )}
                </div>
                <div style={{ fontSize: '0.75rem', color: activeTheme.muted, marginTop: '3px' }}>
                  {ch.readTime} • {t('reader_words', { n: ch.wordCount })}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 6. MAIN READING CONTAINER */}
      <main
        ref={contentRef}
        onScroll={handleScroll}
        style={{
          flex: 1,
          overflowY: 'auto',
          padding: '2.5rem 1.5rem 5rem',
          display: 'flex',
          justifyContent: 'center',
          background: activeTheme.contentBg,
        }}
      >
        <article
          style={{
            width: '100%',
            maxWidth: maxWidth,
            padding: '0 0.5rem',
          }}
        >
          {/* Reading-position memory (auto-improve 2026-12-29): offer the saved
              place back on the next visit instead of silently restarting at
              Book 1, Chapter 1. Book/chapter titles come from booksData (real
              data only); the chrome labels go through the app i18n. */}
          {showResumeCard && savedPos && savedBook && savedChapterMeta && (
            <div
              role="status"
              style={{
                marginBottom: '2.25rem',
                padding: '1.15rem 1.35rem',
                borderRadius: '14px',
                background: activeTheme.panelBg,
                border: `1px solid ${activeTheme.accentGlow}`,
                display: 'flex',
                flexWrap: 'wrap',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: '1rem',
              }}
            >
              <div style={{ flex: '1 1 240px', minWidth: 0 }}>
                <div
                  style={{
                    fontSize: '0.72rem',
                    textTransform: 'uppercase',
                    letterSpacing: '0.12em',
                    fontWeight: 800,
                    color: activeTheme.accent,
                    marginBottom: '5px',
                  }}
                >
                  {t('reader_resume_title')}
                </div>
                <div
                  style={{
                    fontSize: '0.95rem',
                    fontWeight: 700,
                    color: activeTheme.text,
                    overflowWrap: 'break-word',
                  }}
                >
                  {savedBook.title[savedPos.lang] || savedBook.title.es} — {savedChapterMeta.title}
                </div>
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.65rem' }}>
                <button
                  onClick={resumeSavedPosition}
                  style={{
                    background: 'linear-gradient(135deg, #a855f7 0%, #38bdf8 100%)',
                    border: 'none',
                    color: '#fff',
                    padding: '11px 22px',
                    borderRadius: '10px',
                    cursor: 'pointer',
                    fontWeight: 800,
                    fontSize: '0.88rem',
                    boxShadow: '0 4px 15px rgba(168, 85, 247, 0.4)',
                    transition: 'all 0.2s',
                  }}
                >
                  {t('reader_resume_cta')}
                </button>
                <button
                  onClick={dismissResumeCard}
                  style={{
                    background: 'rgba(255,255,255,0.06)',
                    border: `1px solid ${activeTheme.border}`,
                    color: activeTheme.text,
                    padding: '11px 20px',
                    borderRadius: '10px',
                    cursor: 'pointer',
                    fontWeight: 700,
                    fontSize: '0.88rem',
                    transition: 'all 0.2s',
                  }}
                >
                  {t('reader_resume_dismiss')}
                </button>
              </div>
            </div>
          )}

          {/* Chapter Metadata Header */}
          <div style={{ marginBottom: '2.5rem', textAlign: 'center', color: activeTheme.muted, fontSize: '0.88rem' }}>
            <div style={{ textTransform: 'uppercase', letterSpacing: '0.12em', fontWeight: 800, color: activeTheme.accent, marginBottom: '6px' }}>
              {selectedBook.title[currentLang] || selectedBook.title.es}
            </div>
            <div>
              {t('reader_reading_time', { time: currentChapter.readTime, n: currentChapter.wordCount })}
            </div>
          </div>

          {/* Render Chapter Body (text arrives in a lazy chunk per chapter) */}
          {isContentLoading ? (
            <p
              role="status"
              style={{ color: activeTheme.muted, textAlign: 'center', padding: '2rem 0' }}
            >
              {t('reader_loading_chapter')}
            </p>
          ) : (
            // Body + end navigation paint together once the chapter's content
            // chunk lands — mounting the nav before the text would push it down
            // and register a layout shift (CLS).
            <>
              {renderChapterContent(currentChapter.content)}

          {/* Chapter End Navigation Buttons */}
          <div
            style={{
              marginTop: '4.5rem',
              paddingTop: '2rem',
              borderTop: `1px solid ${activeTheme.border}`,
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: '1rem',
              flexWrap: 'wrap',
            }}
          >
            {currentChapterIndex > 0 ? (
              <button
                onClick={() => goToChapter(currentChapterIndex - 1)}
                style={{
                  background: 'rgba(255,255,255,0.06)',
                  border: `1px solid ${activeTheme.border}`,
                  color: activeTheme.text,
                  padding: '12px 20px',
                  borderRadius: '10px',
                  cursor: 'pointer',
                  fontWeight: 700,
                  fontSize: '0.88rem',
                  transition: 'all 0.2s',
                }}
              >
                {t('reader_prev_chapter')}
              </button>
            ) : <div />}

            {/* Share (auto-improve 2027-01-02): copy the canonical chapter link */}
            <button
              onClick={copyChapterLink}
              title={t('reader_share_link')}
              aria-label={t('reader_share_link')}
              style={{
                background: 'rgba(255,255,255,0.06)',
                border: `1px solid ${activeTheme.border}`,
                color: activeTheme.muted,
                padding: '12px 16px',
                borderRadius: '10px',
                cursor: 'pointer',
                fontWeight: 700,
                fontSize: '0.82rem',
                transition: 'all 0.2s',
                display: 'inline-flex',
                alignItems: 'center',
                gap: '0.45rem',
              }}
            >
              <span aria-hidden="true">{shareIcon}</span>
              <span aria-live="polite">{shareLabel}</span>
            </button>

            {currentChapterIndex < chapters.length - 1 ? (
              <button
                onClick={advanceChapter}
                style={{
                  background: 'linear-gradient(135deg, #a855f7 0%, #38bdf8 100%)',
                  border: 'none',
                  color: '#fff',
                  padding: '12px 24px',
                  borderRadius: '10px',
                  cursor: 'pointer',
                  fontWeight: 800,
                  fontSize: '0.88rem',
                  boxShadow: '0 4px 15px rgba(168, 85, 247, 0.4)',
                  transition: 'all 0.2s',
                }}
              >
                {t('reader_next_chapter')}
              </button>
            ) : (
              <div style={{ color: activeTheme.accent, fontWeight: 800, fontSize: '0.95rem' }}>
                {t('reader_book_end')}
              </div>
            )}
          </div>

          {/* End-of-book continuation (auto-improve 2026-12-25): the book end
              used to be a dead end. Offer the next volume in library order, a
              re-read, and — on the standalone /reader route — the game funnel.
              The portal tab mount keeps its own back-to-portal button instead. */}
          {currentChapterIndex === chapters.length - 1 && (
            <div
              style={{
                marginTop: '1.5rem',
                display: 'flex',
                flexWrap: 'wrap',
                gap: '0.75rem',
                justifyContent: 'center',
              }}
            >
              {nextBook && (
                <button
                  onClick={continueToNextBook}
                  style={{
                    background: 'linear-gradient(135deg, #a855f7 0%, #38bdf8 100%)',
                    border: 'none',
                    color: '#fff',
                    padding: '12px 22px',
                    borderRadius: '10px',
                    cursor: 'pointer',
                    fontWeight: 800,
                    fontSize: '0.88rem',
                    boxShadow: '0 4px 15px rgba(168, 85, 247, 0.4)',
                    transition: 'all 0.2s',
                    maxWidth: '100%',
                  }}
                >
                  {t('reader_end_continue', {
                    title: nextBook.title[currentLang] || nextBook.title.es,
                  })}
                </button>
              )}
              <button
                onClick={() => goToChapter(0)}
                style={{
                  background: 'rgba(255,255,255,0.06)',
                  border: `1px solid ${activeTheme.border}`,
                  color: activeTheme.text,
                  padding: '12px 20px',
                  borderRadius: '10px',
                  cursor: 'pointer',
                  fontWeight: 700,
                  fontSize: '0.88rem',
                  transition: 'all 0.2s',
                }}
              >
                {t('reader_end_restart')}
              </button>
              {!onBackToPortal && (
                <Link
                  to="/"
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    background: 'rgba(255,255,255,0.06)',
                    border: `1px solid ${activeTheme.border}`,
                    color: activeTheme.text,
                    padding: '12px 20px',
                    borderRadius: '10px',
                    textDecoration: 'none',
                    fontWeight: 700,
                    fontSize: '0.88rem',
                    transition: 'all 0.2s',
                  }}
                >
                  {t('reader_end_explore')}
                </Link>
              )}
            </div>
          )}
            </>
          )}
        </article>
      </main>
    </div>
  );
}
