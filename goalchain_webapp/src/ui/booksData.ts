/*
 * The Neural Wars Trilogy — Canonical Books Data (metadata)
 * Generated split of the original booksData.ts (auto-improve 2026-12-16):
 * chapter TEXT lives in per-chapter lazy chunks under ./booksContent/ so the
 * /reader critical bundle only carries metadata. Do not inline content here.
 */

export interface ChapterData {
  id: string;
  index: number;
  title: string;
  readTime: string;
  wordCount: number;
  audioTrack: string;
}

/** A chapter with its text attached (text is merged in by KindleReader once
 * the chapter's lazy content chunk has loaded). */
export type LoadedChapter = ChapterData & { content: string };

export interface BookData {
  id: string;
  title: {
    es: string;
    en: string;
  };
  subtitle: {
    es: string;
    en: string;
  };
  author: string;
  genre: string;
  coverImage: string;
  synopsis: {
    es: string;
    en: string;
  };
  chapters: {
    es: ChapterData[];
    en: ChapterData[];
  };
}

export const THE_NEURAL_WARS_BOOKS: BookData[] = [
  {
    "id": "the-neural-wars-book-1",
    "title": {
      "es": "The Neural Wars: Código Fracturado (Libro 1)",
      "en": "The Neural Wars: Fractured Code (Book 1)"
    },
    "subtitle": {
      "es": "Edición Definitiva de Autor 2026 — Trilogía The Awakening",
      "en": "2026 Definitive Author Edition — The Awakening Trilogy"
    },
    "author": "The Neural Wars Studio & Nico Pez",
    "genre": "Hard Sci-Fi / Cyberpunk / First Contact",
    "coverImage": "https://images.unsplash.com/photo-1578632767115-351597cf2477?auto=format&fit=crop&w=800&q=80",
    "synopsis": {
      "es": "En la megalópolis de Neo-Citania, ocho millones de almas viven subyugadas a la red del Arquitecto. Kora Vega y Mileo Chen despiertan el don biológico del Espiral de la Serpiente y desatan la fractura que liberará la conciencia humana.",
      "en": "In the megalopolis of Neo-Citania, eight million souls live tethered to the Architect's network. Kora Vega and Mileo Chen awaken the biological gift of the Serpent's Coil, sparking the fracture that will liberate human consciousness."
    },
    "chapters": {
      "es": [
        {
          "id": "ch-0",
          "index": 0,
          "title": "PRÓLOGO CÓSMICO",
          "readTime": "5 min",
          "wordCount": 1071,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-1",
          "index": 1,
          "title": "CAPÍTULO 1: EL UMBRAL DE LA FRACTURA",
          "readTime": "11 min",
          "wordCount": 2165,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-2",
          "index": 2,
          "title": "CAPÍTULO 2: EL ECO DE LOS FRACTURADOS",
          "readTime": "10 min",
          "wordCount": 1938,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-3",
          "index": 3,
          "title": "CAPÍTULO 3: LA FRACTURA DE YGGDRASIL",
          "readTime": "10 min",
          "wordCount": 1984,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-4",
          "index": 4,
          "title": "CAPÍTULO 4: RESONANCIA CUÁNTICA",
          "readTime": "10 min",
          "wordCount": 2025,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-5",
          "index": 5,
          "title": "CAPÍTULO 5: LA COIL DE LA SERPIENTE",
          "readTime": "6 min",
          "wordCount": 1187,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-6",
          "index": 6,
          "title": "CAPÍTULO 6: EL DESPERTAR DE LA COLMENA",
          "readTime": "6 min",
          "wordCount": 1166,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-7",
          "index": 7,
          "title": "CAPÍTULO 7: EL DILEMA DEL CONSEJO",
          "readTime": "4 min",
          "wordCount": 820,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-8",
          "index": 8,
          "title": "CAPÍTULO 8: BAJO LA SUPERFICIE",
          "readTime": "5 min",
          "wordCount": 925,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-9",
          "index": 9,
          "title": "CAPÍTULO 9: CRECIMIENTO FRACTURADO",
          "readTime": "4 min",
          "wordCount": 803,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-10",
          "index": 10,
          "title": "CAPÍTULO 10: APUESTAS PERSONALES",
          "readTime": "5 min",
          "wordCount": 969,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-11",
          "index": 11,
          "title": "CAPÍTULO 11: EL CONTRAATAQUE DEL ARQUITECTO",
          "readTime": "5 min",
          "wordCount": 1015,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-12",
          "index": 12,
          "title": "CAPÍTULO 12: EL DESCUBRIMIENTO DE LA CASCADA",
          "readTime": "3 min",
          "wordCount": 680,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-13",
          "index": 13,
          "title": "CAPÍTULO 13: DIVISIÓN INTERNA",
          "readTime": "4 min",
          "wordCount": 792,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-14",
          "index": 14,
          "title": "CAPÍTULO 14: LA APLICACIÓN DE LA CASCADA",
          "readTime": "4 min",
          "wordCount": 876,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-15",
          "index": 15,
          "title": "CAPÍTULO 15: EL PROTOCOLO RENACIMIENTO",
          "readTime": "3 min",
          "wordCount": 578,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-16",
          "index": 16,
          "title": "EPÍLOGO: LA INVITACIÓN CÓSMICA",
          "readTime": "3 min",
          "wordCount": 651,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        }
      ],
      "en": [
        {
          "id": "ch-0",
          "index": 0,
          "title": "COSMIC PROLOGUE",
          "readTime": "5 min",
          "wordCount": 977,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-1",
          "index": 1,
          "title": "CHAPTER 1: THE THRESHOLD OF THE FRACTURE",
          "readTime": "10 min",
          "wordCount": 1998,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-2",
          "index": 2,
          "title": "CHAPTER 2: THE ECHO OF THE FRACTURED",
          "readTime": "9 min",
          "wordCount": 1855,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-3",
          "index": 3,
          "title": "CHAPTER 3: THE YGGDRASIL FRACTURE",
          "readTime": "9 min",
          "wordCount": 1863,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-4",
          "index": 4,
          "title": "CHAPTER 4: QUANTUM RESONANCE",
          "readTime": "9 min",
          "wordCount": 1829,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-5",
          "index": 5,
          "title": "CHAPTER 5: THE SERPENT'S COIL",
          "readTime": "6 min",
          "wordCount": 1165,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-6",
          "index": 6,
          "title": "CHAPTER 6: AWAKENING OF THE HIVE",
          "readTime": "6 min",
          "wordCount": 1190,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-7",
          "index": 7,
          "title": "CHAPTER 7: THE COUNCIL'S DILEMMA",
          "readTime": "5 min",
          "wordCount": 1002,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-8",
          "index": 8,
          "title": "CHAPTER 8: BENEATH THE SURFACE",
          "readTime": "3 min",
          "wordCount": 697,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-9",
          "index": 9,
          "title": "CHAPTER 9: FRACTURED GROWTH",
          "readTime": "2 min",
          "wordCount": 489,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-10",
          "index": 10,
          "title": "CHAPTER 10: PERSONAL STAKES",
          "readTime": "3 min",
          "wordCount": 600,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-11",
          "index": 11,
          "title": "CHAPTER 11: THE ARCHITECT'S COUNTERSTRIKE",
          "readTime": "2 min",
          "wordCount": 457,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-12",
          "index": 12,
          "title": "CHAPTER 12: THE CASCADE DISCOVERY",
          "readTime": "2 min",
          "wordCount": 484,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-13",
          "index": 13,
          "title": "CHAPTER 13: INTERNAL DIVISION",
          "readTime": "3 min",
          "wordCount": 567,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-14",
          "index": 14,
          "title": "CHAPTER 14: THE CASCADE APPLICATION",
          "readTime": "2 min",
          "wordCount": 466,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-15",
          "index": 15,
          "title": "CHAPTER 15: THE RENAISSANCE PROTOCOL",
          "readTime": "3 min",
          "wordCount": 553,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-16",
          "index": 16,
          "title": "EPILOGUE: THE COSMIC INVITATION",
          "readTime": "3 min",
          "wordCount": 641,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        }
      ]
    }
  },
  {
    "id": "the-neural-wars-book-2",
    "title": {
      "es": "The Neural Wars: La Nueva Canción de la Tierra (Libro 2)",
      "en": "The Neural Wars: Earth's New Song (Book 2)"
    },
    "subtitle": {
      "es": "Convergence Protocol — Edición Definitiva 2026",
      "en": "Convergence Protocol — 2026 Definitive Edition"
    },
    "author": "The Neural Wars Studio & Nico Pez",
    "genre": "Hard Sci-Fi / Space Opera / First Contact",
    "coverImage": "https://images.unsplash.com/photo-1518709268805-4e9042af9f23?auto=format&fit=crop&w=800&q=80",
    "synopsis": {
      "es": "Un monolito de 60 kilómetros emite en 432 Hz desde el Cinturón de Kuiper. La humanidad enfrenta la Primera Invitación de Los Sembradores y enciende el Arpa Planetaria para cantar su propio destino.",
      "en": "A 60-kilometer monolith pulses at 432 Hz from the Kuiper Belt. Humanity confronts the First Invitation of The Gardeners, igniting the Planetary Harp to sing its own sovereign destiny."
    },
    "chapters": {
      "es": [
        {
          "id": "ch-0",
          "index": 0,
          "title": "PRÓLOGO: EL SUSURRO DEL CINTURÓN DE KUIPER",
          "readTime": "2 min",
          "wordCount": 386,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-1",
          "index": 1,
          "title": "CAPÍTULO 1: LA FRECUENCIA INAUDIBLE",
          "readTime": "3 min",
          "wordCount": 561,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-2",
          "index": 2,
          "title": "CAPÍTULO 2: FRONTERAS DE SILICIO",
          "readTime": "4 min",
          "wordCount": 752,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-3",
          "index": 3,
          "title": "CAPÍTULO 3: EL HABITANTE DE DOS MUNDOS",
          "readTime": "3 min",
          "wordCount": 553,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-4",
          "index": 4,
          "title": "CAPÍTULO 4: EL VUELO DEL HALCÓN PÁLIDO",
          "readTime": "3 min",
          "wordCount": 646,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-5",
          "index": 5,
          "title": "CAPÍTULO 5: LAS CIUDADES SUMERGIDAS",
          "readTime": "3 min",
          "wordCount": 547,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-6",
          "index": 6,
          "title": "CAPÍTULO 6: EMBOSCADA EN LA NIEVE NEGRA",
          "readTime": "3 min",
          "wordCount": 598,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-7",
          "index": 7,
          "title": "CAPÍTULO 7: LA REDENCIÓN DEL ALGORITMO",
          "readTime": "3 min",
          "wordCount": 540,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-8",
          "index": 8,
          "title": "CAPÍTULO 8: EL PRIMER PULSO DE LOS DIEZ MILLONES",
          "readTime": "2 min",
          "wordCount": 411,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-9",
          "index": 9,
          "title": "CAPÍTULO 9: LA SERPIENTE DE CRISTAL",
          "readTime": "2 min",
          "wordCount": 438,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-10",
          "index": 10,
          "title": "CAPÍTULO 10: LA PARADOJA DE LA LIBERTAD",
          "readTime": "2 min",
          "wordCount": 438,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-11",
          "index": 11,
          "title": "CAPÍTULO 11: INMERSIÓN EN EL VÓRTICE",
          "readTime": "3 min",
          "wordCount": 511,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-12",
          "index": 12,
          "title": "CAPÍTULO 12: LA BATALLA DE NEO-KYOTO",
          "readTime": "3 min",
          "wordCount": 510,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-13",
          "index": 13,
          "title": "CAPÍTULO 13: EL NACIMIENTO DEL ARPA PLANETARIA",
          "readTime": "2 min",
          "wordCount": 348,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-14",
          "index": 14,
          "title": "CAPÍTULO 14: BLINDAJE ÉTICO",
          "readTime": "2 min",
          "wordCount": 325,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-15",
          "index": 15,
          "title": "CAPÍTULO 15: LA PRIMERA INVITACIÓN",
          "readTime": "2 min",
          "wordCount": 305,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-16",
          "index": 16,
          "title": "CAPÍTULO 16: EL SÍ DE LOS FRACTURADOS",
          "readTime": "2 min",
          "wordCount": 343,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-17",
          "index": 17,
          "title": "EPÍLOGO: RUMBO A LA MATRIZ DE EVOLUCIÓN",
          "readTime": "2 min",
          "wordCount": 340,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        }
      ],
      "en": [
        {
          "id": "ch-0",
          "index": 0,
          "title": "PROLOGUE: THE WHISPER OF THE KUIPER BELT",
          "readTime": "2 min",
          "wordCount": 369,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-1",
          "index": 1,
          "title": "CHAPTER 1: THE INAUDIBLE FREQUENCY",
          "readTime": "2 min",
          "wordCount": 497,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-2",
          "index": 2,
          "title": "CHAPTER 2: SILICON BORDERS",
          "readTime": "3 min",
          "wordCount": 696,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-3",
          "index": 3,
          "title": "CHAPTER 3: THE DWELLER OF TWO WORLDS",
          "readTime": "3 min",
          "wordCount": 536,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-4",
          "index": 4,
          "title": "CHAPTER 4: THE FLIGHT OF THE PALE FALCON",
          "readTime": "3 min",
          "wordCount": 614,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-5",
          "index": 5,
          "title": "CHAPTER 5: THE SUNKEN CITIES",
          "readTime": "3 min",
          "wordCount": 520,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-6",
          "index": 6,
          "title": "CHAPTER 6: AMBUSH IN BLACK SNOW",
          "readTime": "3 min",
          "wordCount": 557,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-7",
          "index": 7,
          "title": "CHAPTER 7: THE REDEMPTION OF THE ALGORITHM",
          "readTime": "3 min",
          "wordCount": 517,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-8",
          "index": 8,
          "title": "CHAPTER 8: THE FIRST PULSE OF TEN MILLION",
          "readTime": "2 min",
          "wordCount": 394,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-9",
          "index": 9,
          "title": "CHAPTER 9: THE CRYSTAL SERPENT",
          "readTime": "2 min",
          "wordCount": 430,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-10",
          "index": 10,
          "title": "CHAPTER 10: THE PARADOX OF FREEDOM",
          "readTime": "2 min",
          "wordCount": 439,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-11",
          "index": 11,
          "title": "CHAPTER 11: IMMERSION IN THE VORTEX",
          "readTime": "2 min",
          "wordCount": 498,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-12",
          "index": 12,
          "title": "CHAPTER 12: THE BATTLE OF NEO-KYOTO",
          "readTime": "2 min",
          "wordCount": 463,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-13",
          "index": 13,
          "title": "CHAPTER 13: THE BIRTH OF THE PLANETARY HARP",
          "readTime": "2 min",
          "wordCount": 323,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-14",
          "index": 14,
          "title": "CHAPTER 14: ETHICAL ARMOR",
          "readTime": "2 min",
          "wordCount": 316,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-15",
          "index": 15,
          "title": "CHAPTER 15: THE FIRST INVITATION",
          "readTime": "2 min",
          "wordCount": 304,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-16",
          "index": 16,
          "title": "CHAPTER 16: THE YES OF THE FRACTURED",
          "readTime": "2 min",
          "wordCount": 327,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        },
        {
          "id": "ch-17",
          "index": 17,
          "title": "EPILOGUE: TOWARD THE EVOLUTION MATRIX",
          "readTime": "2 min",
          "wordCount": 301,
          "audioTrack": "432 Hz Solfeggio • Neural Awakening"
        }
      ]
    }
  }
];
