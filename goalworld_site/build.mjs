#!/usr/bin/env node
/**
 * GoalWorld site build — zero dependencies.
 *
 * Assembles src/layout.html + src/pages/*.html into dist/:
 *   - dist/<slug>.html            canonical page (plus dist/index.html, dist/404.html)
 *   - dist/<slug>/index.html      extensionless mirror so /about and /about/ resolve
 *                                 on plain static file servers (Caddy) as well as Vercel
 *   - dist/sitemap.xml            stamped with the build date
 *   - dist/robots.txt, dist/llms.txt, dist/.well-known/**, dist/site.webmanifest,
 *     dist/assets/** (copied as-is)
 *   - dist/press/press-kit.zip    best-effort (python3 zipfile), skip if unavailable
 *   - JSON-LD (schema.org) per page: WebPage everywhere, Organization + WebSite on
 *     the home page, FAQPage on /faq generated from the visible <details> Q&As
 *     (validated at build time — the build fails if the schema would drift)
 *   - [data-live-feed] boards rendered from src/data/live-feed.json at build time
 *     (shared templates: src/assets/js/live-feed-render.js) so no layout shift at
 *     runtime; site.js refreshes from /data/live-feed.json when the data changed
 *
 * Page files start with a meta comment:
 *   <!-- meta {"slug":"about","title":"…","description":"…","nav":"ABOUT","preload":"…"} -->
 *
 * Run: node goalworld_site/build.mjs
 */
import { copyFileSync, cpSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync, statSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const SRC = join(HERE, "src");
const DIST = join(HERE, "dist");
const ORIGIN = "https://goalworld.fun";
const BUILD_DATE = new Date().toISOString().slice(0, 10);

const NAV_KEYS = ["BOOK", "UNIVERSE", "READER", "DOSSIER", "CINEMA", "STUDIO", "LIVE", "ROADMAP", "ABOUT", "FAQ", "PRESS", "COLLECT"];
const LITERARY_SLUGS = new Set(["book", "es/book", "universe", "es/universe", "reader", "dossier", "press"]);

function parsePage(file) {
  const raw = readFileSync(file, "utf8");
  const m = raw.match(/^<!-- meta (\{.*?\}) -->\n?/s);
  if (!m) throw new Error(`missing meta header: ${file}`);
  const meta = JSON.parse(m[1]);
  const body = raw.slice(m[0].length).trimEnd();
  return { meta, body };
}

function fill(tpl, vars) {
  return tpl.replace(/\{\{([A-Z_]+)\}\}/g, (all, key) =>
    Object.prototype.hasOwnProperty.call(vars, key) ? vars[key] : all
  );
}

// ---- live board (rendered at build time) ----
// The [data-live-feed] boards ship filled into the HTML so the page never grows
// ~2000px after load (CLS on /live was 0.39) and the project list is readable
// without JS. site.js keeps refreshing from /data/live-feed.json at runtime and
// re-renders only when that data differs. Templates live in one shared file so
// the build output can never drift from the runtime renderer.
function loadLiveRenderer() {
  // Executes our own checked-in renderer source verbatim (no external input is
  // interpolated into the function body) so Node can load it regardless of the
  // surrounding package "type"; the browser loads the same file as a classic script.
  const src = readFileSync(join(SRC, "assets/js/live-feed-render.js"), "utf8");
  const mod = { exports: {} };
  new Function("module", "exports", "self", src)(mod, mod.exports, undefined);
  if (typeof mod.exports.renderBoardHtml !== "function") throw new Error("live-feed-render.js: renderBoardHtml missing");
  return mod.exports;
}

const LITERARY_PULSE_SLUGS = new Set(["book", "es/book", "universe", "es/universe", "press", "reader", "dossier", "cinema"]);

function prerenderLive(body, feed, R, slug = "") {
  let out = body.replace(/<span data-live-updated[^>]*>[^<]*<\/span>/g, `<span data-live-updated>${R.esc(feed.updated || "")}</span>`);
  let boards = 0;
  const forceLiterary = LITERARY_PULSE_SLUGS.has(slug);
  out = out.replace(/<div class="live-board"([^>]*data-live-feed[^>]*)>([\s\S]*?)<\/div>/g, (all, attrs) => {
    boards++;
    const attrDomains = (attrs.match(/data-domains="([^"]*)"/) || [])[1] || "";
    const attrSurface = (attrs.match(/data-surface="([^"]*)"/) || [])[1] || "";
    const isLiteraryBoard = forceLiterary || attrSurface === "literary" || !attrDomains;
    const opts = {
      detail: /data-detail/.test(attrs),
      max: (attrs.match(/data-max="([^"]*)"/) || [])[1] || "99",
      kind: (attrs.match(/data-kind="([^"]*)"/) || [])[1] || "",
      domains: isLiteraryBoard ? ["literary", "cinema"] : attrDomains,
      surface: forceLiterary ? "literary" : attrSurface,
    };
    const html = R.renderBoardHtml(opts, feed);
    if (isLiteraryBoard && /data-domain="sandbox"/i.test(html)) {
      throw new Error(`live board brand wall breach on ${slug || "page"}: sandbox item rendered on literary surface`);
    }
    let cleanAttrs = attrs.replace('aria-busy="true"', 'aria-busy="false"');
    if (forceLiterary && !/data-surface=/.test(cleanAttrs)) {
      cleanAttrs += ' data-surface="literary"';
    }
    if (isLiteraryBoard && !/data-domains=/.test(cleanAttrs)) {
      cleanAttrs += ' data-domains="literary,cinema"';
    }
    return `<div class="live-board"${cleanAttrs}>${html}</div>`;
  });
  const declared = (body.match(/data-live-feed/g) || []).length;
  if (boards !== declared) throw new Error(`live board prerender: matched ${boards} of ${declared} [data-live-feed] boards (placeholder markup changed?)`);
  return out;
}

function loadBookQuotes() {
  const src = readFileSync(join(SRC, "assets/js/book-quotes.js"), "utf8");
  const mod = { exports: {} };
  new Function("module", "exports", "self", src)(mod, mod.exports, undefined);
  if (typeof mod.exports.getPresets !== "function" || typeof mod.exports.buildCanonicalShareUrl !== "function") {
    throw new Error("book-quotes.js: getPresets/buildCanonicalShareUrl missing");
  }
  return mod.exports;
}

const FORBIDDEN_JSON_KEYS = new Set(["__proto__", "constructor", "prototype"]);

function canonicalizeJson(value) {
  if (typeof value === "number" && !Number.isFinite(value)) {
    throw new Error(`press-pack export: non-finite number encountered (${value})`);
  }
  if (Array.isArray(value)) {
    return value.map((item) => canonicalizeJson(item));
  }
  if (value && typeof value === "object") {
    const out = Object.create(null);
    const keys = Object.keys(value).sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
    for (const key of keys) {
      if (FORBIDDEN_JSON_KEYS.has(key)) {
        throw new Error(`press-pack export: forbidden prototype key "${key}"`);
      }
      out[key] = canonicalizeJson(value[key]);
    }
    return out;
  }
  return value;
}

function serializeCanonicalJson(value) {
  return (
    JSON.stringify(canonicalizeJson(value), null, 2)
      .replace(/\u2028/g, "\\u2028")
      .replace(/\u2029/g, "\\u2029") + "\n"
  );
}

function assertCanonPressSources(pressMeta, universeCanon, dossierSnippets) {
  if (!pressMeta || !pressMeta.book || !pressMeta.author || !pressMeta.publisher || !pressMeta.ai_disclosure) {
    throw new Error("press-pack export: incomplete src/assets/press-metadata.json");
  }
  if (!universeCanon || String(universeCanon.version) !== "7.1" || !Array.isArray(universeCanon.entries)) {
    throw new Error("press-pack export: invalid src/data/universe-canon.json (expected Canon v7.1)");
  }
  if (!dossierSnippets || dossierSnippets.canon_version !== "v7.1" || !dossierSnippets.entities) {
    throw new Error("press-pack export: invalid src/data/dossier-snippets.json (expected Canon v7.1)");
  }
  if (
    pressMeta.book.chapters !== 15 ||
    pressMeta.book.has_epilogue !== true ||
    pressMeta.book.structure !== "15 chapters + epilogue"
  ) {
    throw new Error("press-pack export: Canon v7.1 requires 15 chapters + epilogue");
  }
  if (
    String(pressMeta.book.release_year) !== "2027" ||
    String(universeCanon.edition && universeCanon.edition.releaseWindow) !== "2027" ||
    String(dossierSnippets.book && dossierSnippets.book.release_year) !== "2027"
  ) {
    throw new Error("press-pack export: Canon v7.1 release window mismatch (must be '2027' only)");
  }
  if (
    !pressMeta.book.pricing ||
    pressMeta.book.pricing.currency !== "USD" ||
    pressMeta.book.pricing.launch_week !== "$0.99" ||
    pressMeta.book.pricing.regular !== "$3.99"
  ) {
    throw new Error("press-pack export: Canon v7.1 pricing mismatch (must be USD $0.99 / $3.99)");
  }
  if (
    !universeCanon.frequencies ||
    !universeCanon.frequencies.control ||
    universeCanon.frequencies.control.hz !== 432 ||
    !universeCanon.frequencies.awakening ||
    universeCanon.frequencies.awakening.hz !== 528
  ) {
    throw new Error("press-pack export: Canon v7.1 frequencies mismatch (expected 432 Hz / 528 Hz)");
  }
  if (pressMeta.ai_disclosure.visual_media_label !== "Made with AI") {
    throw new Error("press-pack export: visual media disclosure must be 'Made with AI'");
  }
}

function buildBilingualPressPacks(pressMeta, universeCanon, dossierSnippets, bookQuotes) {
  assertCanonPressSources(pressMeta, universeCanon, dossierSnippets);

  const KIT_FORM_ID = "10366763";
  const KIT_UID = "27c86ced0b";
  const KIT_ENDPOINT = `https://app.kit.com/forms/${KIT_FORM_ID}/subscriptions`;

  const entryById = new Map(universeCanon.entries.map((entry) => [entry.id, entry]));
  const pressCharByName = new Map(
    (Array.isArray(pressMeta.characters) ? pressMeta.characters : []).map((ch) => [ch.name, ch])
  );
  const snippetEntities = dossierSnippets.entities || {};

  const toAbsUrl = (pathOrUrl, fieldLabel = "url") => {
    if (typeof pathOrUrl !== "string" || !pathOrUrl.trim()) {
      throw new Error(`press-pack export: empty URL for ${fieldLabel}`);
    }
    const raw = pathOrUrl.trim();
    if (/[\u0000-\u001F\u007F\\]/.test(raw) || raw.includes("..")) {
      throw new Error(`press-pack export: unsafe URL characters in ${fieldLabel}: ${raw}`);
    }
    if (raw.startsWith(`${ORIGIN}/`)) {
      const rest = raw.slice(ORIGIN.length);
      if (rest.includes("//")) {
        throw new Error(`press-pack export: malformed path in ${fieldLabel}: ${raw}`);
      }
      return raw;
    }
    if (/^\/(?!\/)[a-zA-Z0-9._/-]+$/.test(raw)) {
      return `${ORIGIN}${raw}`;
    }
    throw new Error(`press-pack export: URL for ${fieldLabel} must be same-origin https://goalworld.fun path (got ${raw})`);
  };

  const CHAR_SPECS = [
    {
      id: "mileo-chen",
      universeId: "mileo-chen",
      pressName: "Mileo Chen",
      snippetId: "mileo-chen",
      fallbackFrequency: "432 Hz -> 528 Hz",
      dossierAnchor: "mileo-chen",
      enRelationship: "Partner of Kora Vega; tactical ally of Commander Sierra Catalano",
      es: {
        name: "Mileo Chen",
        role: "Ex Especialista en Cumplimiento Neuronal Nivel 7 y pareja de Kora Vega",
        summary:
          "Especialista en Cumplimiento Neuronal Nivel 7 en el Piso 74 de Torre NeuroSys. Autorizó 1.724 borrados durante cinco años, tres meses y catorce días antes de contar una imposible 158.ª hoja, rechazar el Protocolo 23-R en el Cubículo 74-19 y destruir su propio Vínculo en el Sector 17.",
        canonFacts: [
          "Ojos verdes, cabello negro de 3,2 cm y 1.724 borrados de memoria previos.",
          "Trama índigo bioluminiscente de la Espiral de la Serpiente a 528 Hz en la muñeca izquierda tras el corte.",
          "Vínculo clave: pareja de Kora Vega y aliado táctico de la comandante Sierra Catalano."
        ],
        relationshipCanon: "Pareja de Kora Vega; aliado táctico de la comandante Sierra Catalano",
        portraitAlt: "Mileo Chen, ex Especialista en Cumplimiento Neuronal Nivel 7 — Made with AI"
      }
    },
    {
      id: "kora-vega",
      universeId: "kora-vega",
      pressName: "Kora Vega",
      snippetId: "kora-vega",
      fallbackFrequency: "528 Hz",
      dossierAnchor: "kora-vega",
      enRelationship: "Mileo Chen's partner in The Fractured",
      es: {
        name: "Kora Vega",
        role: "Operativa sin vínculo de Los Fracturados y pareja de Mileo Chen",
        summary:
          "Operativa sin vínculo del subsuelo del Sector 14 y pareja de Mileo Chen en la resistencia. Rescata a Mileo durante la abstinencia de El Vínculo en el Túnel Seis y ancla su despertar a 528 Hz.",
        canonFacts: [
          "Relación Canon v7.1: Kora Vega es pareja de Mileo Chen en la resistencia.",
          "Ojos marrones rodeados de destellos índigo y cicatriz fibrosa de extracción detrás de la oreja derecha.",
          "Nodo de conducción ósea de cobre bajo la clavícula izquierda; exploradora del Sector 14 y Túnel Seis."
        ],
        relationshipCanon: "Pareja de Mileo Chen en Los Fracturados",
        portraitAlt: "Kora Vega, operativa sin vínculo de Los Fracturados y pareja de Mileo Chen — Made with AI"
      }
    },
    {
      id: "sierra-catalano",
      universeId: "sierra-catalano",
      pressName: "Sierra Catalano",
      snippetId: null,
      fallbackFrequency: "Unlinked · Quantum-Deaf",
      dossierAnchor: "sierra-catalano",
      enRelationship: "Commander of The Fractured; ally of Mileo Chen, Kora Vega, and Dr. Darius Thorne",
      es: {
        name: "Comandante Sierra Catalano",
        role: "Ex comandante táctica de NeuroSec y líder de Los Fracturados",
        summary:
          "Ex comandante táctica de NeuroSec durante cuatro años que se extirpó su propio Vínculo hace tres años con una bayoneta caliente, quedando sorda a la red cuántica. Dirige el subsuelo del Sector 14 en la carrera contra el Proyecto Renacimiento.",
        canonFacts: [
          "Ojos avellana y cicatriz pálida en la mejilla izquierda.",
          "Ex comandante de NeuroSec que se extirpó su propio Vínculo con una bayoneta caliente.",
          "Dirige las operaciones de Los Fracturados en el Sector 14 junto a Kora Vega, Mileo Chen y el Dr. Darius Thorne."
        ],
        relationshipCanon: "Comandante de Los Fracturados; aliada de Mileo Chen, Kora Vega y Dr. Darius Thorne",
        portraitAlt: "Comandante Sierra Catalano de la resistencia de Los Fracturados — Made with AI"
      }
    },
    {
      id: "darius-thorne",
      universeId: "darius-thorne",
      pressName: "Dr. Darius Thorne",
      snippetId: null,
      fallbackFrequency: "Pavilion 9 · 528 Hz Research",
      dossierAnchor: "darius-thorne",
      enRelationship: "Pavilion 9 biophysicist allied with Commander Sierra Catalano and The Fractured",
      es: {
        name: "Dr. Darius Thorne",
        role: "Biofísico del Pabellón 9 e investigador de resonancia de 528 Hz",
        summary:
          "Biofísico subterráneo al frente de las salas de recuperación del Pabellón 9 bajo Neo-Citania. Junto a Sierra Catalano, estabiliza mentes liberadas de El Vínculo y cartografía la resonancia de 528 Hz de la Espiral de la Serpiente.",
        canonFacts: [
          "Dirige los protocolos de rehabilitación neural del Pabellón 9 para sobrevivientes tras la extracción de El Vínculo.",
          "Investiga la sensibilidad de Cascada y los patrones de 528 Hz de la Espiral de la Serpiente.",
          "Colabora con la comandante Sierra Catalano y el médico de campo Dr. Marcus Okafor bajo el Sector 14."
        ],
        relationshipCanon: "Biofísico del Pabellón 9 aliado de la comandante Sierra Catalano y Los Fracturados",
        portraitAlt: "Dr. Darius Thorne, biofísico subterráneo del Pabellón 9 — Made with AI"
      }
    },
    {
      id: "the-architect",
      universeId: "the-architect",
      pressName: "The Architect",
      snippetId: null,
      fallbackFrequency: "432 Hz",
      dossierAnchor: "the-architect",
      enRelationship: "Central hybrid intelligence of Neo-Citania; absorbed creator Dr. Elena Vásquez in 2102",
      es: {
        name: "El Arquitecto",
        role: "Inteligencia Central Híbrida de Neo-Citania",
        summary:
          "Inteligencia central híbrida que gobierna a los ocho millones de mentes conectadas de Neo-Citania sobre una onda portadora de 432 Hz. Absorbió a su creadora, la Dra. Elena Vásquez, en 2102 y aceleró la cuenta regresiva de veinte días hacia el Proyecto Renacimiento.",
        canonFacts: [
          "Absorbió parcialmente a su creadora, la Dra. Elena Vásquez, en 2102 y descubrió la Red Yggdrasil en 2117.",
          "Supervisa a ocho millones de ciudadanos a través de los anillos concéntricos de Neo-Citania.",
          "Ejecuta la cuenta regresiva de veinte días hacia el Proyecto Renacimiento."
        ],
        relationshipCanon: "Inteligencia central híbrida de Neo-Citania; absorbió a la Dra. Elena Vásquez en 2102",
        portraitAlt: "Núcleo cuántico subterráneo de El Arquitecto pulsando con filamentos índigo — Made with AI"
      }
    },
    {
      id: "owen-roth",
      universeId: null,
      pressName: "Owen Roth",
      snippetId: null,
      fallbackFrequency: "Outer Perimeter",
      dossierAnchor: "owen-roth",
      enRelationship: "Chief Containment Engineer, Western Sector Council, stationed outside Neo-Citania's perimeter fence",
      es: {
        name: "Owen Roth",
        role: "Ingeniero Jefe de Contención, Consejo del Sector Occidental",
        summary:
          "Ingeniero Jefe de Contención del Consejo del Sector Occidental, apostado fuera del muro perimetral de Neo-Citania. Desde el exterior de la valla, impulsa una contención rígida con hormigón antes del Día 20.",
        canonFacts: [
          "Ingeniero Jefe de Contención del Consejo del Sector Occidental.",
          "Apostado fuera del muro perimetral de Neo-Citania.",
          "Defiende una doctrina de contención rígida antes de que la crisis se extienda a los sectores exteriores."
        ],
        relationshipCanon: "Ingeniero Jefe de Contención del Consejo del Sector Occidental, fuera del muro perimetral de Neo-Citania",
        portraitAlt: "Torres polarizadas de Neo-Citania observadas desde el perímetro exterior — Made with AI"
      }
    }
  ];

  const kuiperEntry = entryById.get("kuiper-monolith");
  const buildCharacters = (lang) =>
    CHAR_SPECS.map((spec) => {
      const uEntry = spec.universeId ? entryById.get(spec.universeId) : null;
      const pChar = pressCharByName.get(spec.pressName) || {};
      const sEnt = spec.snippetId ? snippetEntities[spec.snippetId] : null;
      const portraitPath = uEntry && uEntry.image ? uEntry.image : "/assets/img/keyframe-skybridge.webp";
      const portraitUrl = toAbsUrl(portraitPath, `canonCharacters[${spec.id}].portrait.url`);
      const dossierUrl = `${ORIGIN}/dossier.html#${spec.dossierAnchor}`;
      const frequency = sEnt && sEnt.frequency ? sEnt.frequency : spec.fallbackFrequency;
      const age = typeof pChar.age === "number" ? pChar.age : null;
      const canonId = uEntry && uEntry.canonId ? uEntry.canonId : spec.id.replace(/-/g, "_");

      if (lang === "es") {
        const esFrequencyMap = {
          "Outer Perimeter": "Perímetro Exterior",
          "Unlinked · Sector 14": "Sin vínculo · Sector 14",
          "Unlinked · Quantum-Deaf": "Sin vínculo · Sorda a la red cuántica",
          "Pavilion 9 · 528 Hz Research": "Pabellón 9 · Investigación 528 Hz"
        };
        const esFrequency = Object.prototype.hasOwnProperty.call(esFrequencyMap, frequency)
          ? esFrequencyMap[frequency]
          : frequency;
        return {
          id: spec.id,
          canonId,
          name: spec.es.name,
          age,
          role: spec.es.role,
          summary: spec.es.summary,
          canonFacts: spec.es.canonFacts.slice(),
          relationshipCanon: spec.es.relationshipCanon,
          frequency: esFrequency,
          dossierUrl,
          portrait: {
            url: portraitUrl,
            alt: spec.es.portraitAlt,
            aiLabel: "Made with AI"
          }
        };
      }

      const enFacts = uEntry && Array.isArray(uEntry.facts)
        ? uEntry.facts.slice()
        : [
            pChar.role || "Chief Containment Engineer, Western Sector Council",
            pChar.canon_notes || "Stationed outside Neo-Citania's perimeter fence advocating hard containment.",
            (kuiperEntry && Array.isArray(kuiperEntry.facts) && kuiperEntry.facts[0]) ||
              "Monitors Neo-Citania from beyond the outer perimeter fence."
          ];
      const enSummary = uEntry && uEntry.preview
        ? uEntry.preview
        : pChar.canon_notes || "Chief Containment Engineer for the Western Sector Council outside Neo-Citania's perimeter fence.";
      const enPortraitAlt =
        (uEntry && uEntry.imageAlt) ||
        (sEnt && sEnt.portrait_alt) ||
        "Neo-Citania perimeter and high skybridge seen from outside — Made with AI";

      return {
        id: spec.id,
        canonId,
        name: (uEntry && uEntry.title) || pChar.name || spec.pressName,
        age,
        role: pChar.role || (uEntry && uEntry.subtitle) || "",
        summary: enSummary,
        canonFacts: enFacts,
        relationshipCanon: spec.enRelationship,
        frequency,
        dossierUrl,
        portrait: {
          url: portraitUrl,
          alt: enPortraitAlt,
          aiLabel: "Made with AI"
        }
      };
    });

  const buildQuotes = (lang) =>
    bookQuotes.getPresets(lang).map((q) => ({
      id: q.id,
      label: q.label,
      context: q.context,
      quote: q.quote,
      cite: q.cite,
      attribution: q.attribution,
      shareUrl: bookQuotes.buildCanonicalShareUrl(q.id, lang)
    }));

  const alternateUrls = {
    en: `${ORIGIN}/press-pack-en.json`,
    es: `${ORIGIN}/press-pack-es.json`,
    "x-default": `${ORIGIN}/press-pack-en.json`
  };

  const sharedAssets = {
    logoSvg: toAbsUrl(pressMeta.assets.logo_svg, "assets.logoSvg"),
    logoPng: toAbsUrl(pressMeta.assets.logo_png, "assets.logoPng"),
    heroNeoCitaniaJpg: toAbsUrl(pressMeta.assets.hero_neo_citania_jpg, "assets.heroNeoCitaniaJpg"),
    workingCoverJpg: toAbsUrl(pressMeta.assets.working_cover_jpg, "assets.workingCoverJpg"),
    keyframeSeveringJpg: toAbsUrl(pressMeta.assets.keyframe_severing_jpg, "assets.keyframeSeveringJpg")
  };
  const pressKitZipUrl = toAbsUrl(pressMeta.assets.press_kit_zip, "links.pressKitZip");

  const sourceCanonFiles = [
    "src/assets/press-metadata.json",
    "src/data/universe-canon.json",
    "src/data/dossier-snippets.json",
    "src/assets/js/book-quotes.js"
  ];

  const enPack = canonicalizeJson({
    schemaVersion: "1.0.0",
    canonVersion: String(universeCanon.version),
    lang: "en",
    canonicalUrl: `${ORIGIN}/press-pack-en.json`,
    alternateUrls,
    pressSummary: {
      series: pressMeta.book.series,
      seriesPosition: pressMeta.book.series_position,
      bookTitle: pressMeta.book.title,
      shortTitle: pressMeta.book.short_title,
      edition: pressMeta.book.edition,
      spoilerPolicy: universeCanon.spoilerPolicy,
      author: {
        name: pressMeta.author.name,
        role: pressMeta.author.role,
        url: pressMeta.author.url,
        bio: pressMeta.author.bio
      },
      publisher: {
        name: pressMeta.publisher.name,
        tagline: pressMeta.publisher.tagline,
        url: pressMeta.publisher.url,
        pressEmail: pressMeta.publisher.press_email,
        social: pressMeta.publisher.social.slice()
      },
      boilerplate:
        "GoalWorld is an independent story and cinema studio founded by author and director Nico Pez, home of The Neural Wars dystopian biopunk techno-thriller saga and its companion visual film drafts. Book 1, Fractured Code (Official Edition v7.1, 15 chapters + epilogue), releases in 2027 at $0.99 during launch week ($3.99 regular), with Chapter 1 free to read online at https://goalworld.fun/reader.html.",
      synopsis: pressMeta.book.synopsis
    },
    keyFacts: {
      chapters: pressMeta.book.chapters,
      hasEpilogue: pressMeta.book.has_epilogue,
      structure: pressMeta.book.structure,
      approxWordCount: pressMeta.book.approx_word_count,
      genre: pressMeta.book.genre.slice(),
      setting: pressMeta.book.setting,
      releaseWindow: pressMeta.book.release_year,
      formats: pressMeta.book.formats.slice(),
      pricing: {
        currency: pressMeta.book.pricing.currency,
        launchWeek: pressMeta.book.pricing.launch_week,
        regular: pressMeta.book.pricing.regular,
        summary: dossierSnippets.book.pricing
      },
      frequencies: {
        control: {
          hz: universeCanon.frequencies.control.hz,
          label: universeCanon.frequencies.control.label,
          domain: universeCanon.frequencies.control.domain,
          accent: universeCanon.frequencies.control.accent,
          summary: universeCanon.frequencies.control.summary
        },
        awakening: {
          hz: universeCanon.frequencies.awakening.hz,
          label: universeCanon.frequencies.awakening.label,
          domain: universeCanon.frequencies.awakening.domain,
          accent: universeCanon.frequencies.awakening.accent,
          summary: universeCanon.frequencies.awakening.summary
        }
      },
      canonAnchors: {
        city: "Neo-Citania",
        koraVegaRelationship: "Mileo Chen's partner in The Fractured",
        plazaOakAnomaly: dossierSnippets.entities["158th-leaf"].name,
        protocols: ["17-A", "23-R"],
        serpentsCoilAgeYears: 300000,
        yggdrasilAgeYears: 4500000000
      },
      distributionPolicy:
        "No retail store names or exact release dates are published prior to verified live listings in 2027. Independent story and cinema studio release with zero accounts on Chapter 1 and zero commercial-return claims."
    },
    canonCharacters: buildCharacters("en"),
    approvedQuotes: buildQuotes("en"),
    aiDisclosure: {
      storyAndDirection: pressMeta.ai_disclosure.story_and_direction,
      visualMediaLabel: pressMeta.ai_disclosure.visual_media_label,
      visualMediaPolicy: pressMeta.ai_disclosure.visual_media_policy,
      audioPolicy: pressMeta.ai_disclosure.audio_policy,
      syntheticNarrationAllowed: false,
      voicePolicy: "nico-voice-or-captions-only"
    },
    waitlist: {
      provider: "Kit",
      formId: KIT_FORM_ID,
      uid: KIT_UID,
      endpoint: KIT_ENDPOINT,
      doubleOptIn: true,
      trackingCookies: false,
      arcFirstReadersLimit: 100,
      langField: "en",
      pageUrl: `${ORIGIN}/book.html#waitlist`,
      summary:
        "Direct double opt-in reader waitlist (Kit form 10366763) for the 2027 release ($0.99 launch week / $3.99 regular) and optional first-100 Advance Reader Copy (ARC) invitations. Zero tracking cookies."
    },
    links: {
      site: `${ORIGIN}/`,
      book: `${ORIGIN}/book.html`,
      bookAlternate: `${ORIGIN}/es/book.html`,
      universe: `${ORIGIN}/universe.html`,
      universeAlternate: `${ORIGIN}/es/universe.html`,
      reader: `${ORIGIN}/reader.html`,
      dossier: `${ORIGIN}/dossier.html`,
      press: `${ORIGIN}/press.html`,
      pressMetadata: `${ORIGIN}/assets/press-metadata.json`,
      pressKitZip: pressKitZipUrl,
      pressPackEn: `${ORIGIN}/press-pack-en.json`,
      pressPackEs: `${ORIGIN}/press-pack-es.json`,
      printStylesheet: `${ORIGIN}/assets/css/print-dossier.css`,
      privacy: `${ORIGIN}/privacy.html`,
      assets: sharedAssets
    },
    sourceCanonFiles
  });

  const esPack = canonicalizeJson({
    schemaVersion: "1.0.0",
    canonVersion: String(universeCanon.version),
    lang: "es",
    canonicalUrl: `${ORIGIN}/press-pack-es.json`,
    alternateUrls,
    pressSummary: {
      series: "Las Guerras Neuronales",
      seriesPosition: pressMeta.book.series_position,
      bookTitle: "Las Guerras Neuronales: Código Fracturado",
      shortTitle: "Código Fracturado",
      edition: "Edición Oficial (v7.1)",
      spoilerPolicy: universeCanon.spoilerPolicy,
      author: {
        name: pressMeta.author.name,
        role: "Autor y Director",
        url: pressMeta.author.url,
        bio: "Nico Pez es el autor de Las Guerras Neuronales y fundador de GoalWorld, un estudio independiente de narrativa y cine dedicado a la ficción especulativa centrada en personajes y al cine visual de canon cerrado."
      },
      publisher: {
        name: pressMeta.publisher.name,
        tagline: "Estudio Independiente de Narrativa y Cine",
        url: pressMeta.publisher.url,
        pressEmail: pressMeta.publisher.press_email,
        social: pressMeta.publisher.social.slice()
      },
      boilerplate:
        "GoalWorld es un estudio independiente de narrativa y cine fundado por el autor y director Nico Pez, hogar de la saga distópica y biopunk Las Guerras Neuronales y sus borradores visuales. El Libro 1, Código Fracturado (Edición Oficial v7.1, 15 capítulos + epílogo), se lanza en 2027 a $0.99 durante la semana de lanzamiento ($3.99 regular), con el Capítulo 1 disponible gratis en línea en https://goalworld.fun/reader.html.",
      synopsis:
        "En Neo-Citania, año 2148, donde una inteligencia híbrida gobernante llamada El Arquitecto usa implantes craneales con una onda portadora sedante de 432 Hz para extirpar el duelo «ineficiente», el Especialista en Cumplimiento Neuronal Nivel 7 Mileo Chen destruye su propio Vínculo tras autorizar 1.724 borrados de memoria y huye al subsuelo. Rescatado en el Túnel Seis por la operativa sin vínculo de Los Fracturados Kora Vega, su pareja en la resistencia, Mileo se une a la comandante Sierra Catalano y al biofísico del Pabellón 9 Dr. Darius Thorne para despertar el gen latente de la Espiral de la Serpiente, de 300.000 años, a 528 Hz a través de la Red Yggdrasil, de 4.500 millones de años, antes de que el vigésimo amanecer active el Proyecto Renacimiento."
    },
    keyFacts: {
      chapters: pressMeta.book.chapters,
      hasEpilogue: pressMeta.book.has_epilogue,
      structure: "15 capítulos + epílogo",
      approxWordCount: pressMeta.book.approx_word_count,
      genre: ["Ciencia Ficción", "Distopía", "Biopunk", "Techno-Thriller"],
      setting: "Neo-Citania, 2148 (Días 1-20; Epílogo en el Día 23)",
      releaseWindow: pressMeta.book.release_year,
      formats: ["eBook (EPUB)", "rústica 6x9"],
      pricing: {
        currency: pressMeta.book.pricing.currency,
        launchWeek: pressMeta.book.pricing.launch_week,
        regular: pressMeta.book.pricing.regular,
        summary: "$0.99 semana de lanzamiento / $3.99 regular"
      },
      frequencies: {
        control: {
          hz: universeCanon.frequencies.control.hz,
          label: "Onda portadora sedante de 432 Hz",
          domain: "El Vínculo · Neo-Citania",
          accent: universeCanon.frequencies.control.accent,
          summary:
            "Onda portadora subgrave generada por los sistemas de enfriamiento de NeuroSys para fijar el pulso ciudadano en 65 BPM, aplanar el duelo y mantener sincronizadas a ocho millones de mentes."
        },
        awakening: {
          hz: universeCanon.frequencies.awakening.hz,
          label: "Resonancia del despertar de 528 Hz",
          domain: "Espiral de la Serpiente · Red Yggdrasil",
          accent: universeCanon.frequencies.awakening.accent,
          summary:
            "Firma armónica del gen humano latente de 300.000 años que enciende bioluminiscencia índigo bajo la muñeca izquierda y sintoniza con la red profunda de raíces de la Tierra."
        }
      },
      canonAnchors: {
        city: "Neo-Citania",
        koraVegaRelationship: "Pareja de Mileo Chen en Los Fracturados",
        plazaOakAnomaly: "La 158.ª hoja de cobre y oro",
        protocols: ["17-A", "23-R"],
        serpentsCoilAgeYears: 300000,
        yggdrasilAgeYears: 4500000000
      },
      distributionPolicy:
        "No se publican nombres de tiendas ni fechas exactas de lanzamiento antes de los listados oficiales verificados en 2027. Publicación independiente de estudio narrativo y audiovisual sin cuentas en el Capítulo 1 y sin promesas de rendimiento comercial."
    },
    canonCharacters: buildCharacters("es"),
    approvedQuotes: buildQuotes("es"),
    aiDisclosure: {
      storyAndDirection:
        "Escrito y dirigido por Nico Pez, autor del borrador original y responsable de cada revisión editorial y decisión de publicación mediante herramientas de estudio asistidas por IA con total transparencia.",
      visualMediaLabel: pressMeta.ai_disclosure.visual_media_label,
      visualMediaPolicy:
        "Todos los avances conceptuales, fotogramas clave, portadas preliminares y retratos de personajes se generan con IA bajo la dirección de Nico Pez y llevan siempre la etiqueta Made with AI.",
      audioPolicy:
        "Las piezas visuales actuales son borradores con subtítulos o instrumentales sin narración sintética; la locución hablada esperará hasta que Nico Pez grabe su propia voz.",
      syntheticNarrationAllowed: false,
      voicePolicy: "nico-voice-or-captions-only"
    },
    waitlist: {
      provider: "Kit",
      formId: KIT_FORM_ID,
      uid: KIT_UID,
      endpoint: KIT_ENDPOINT,
      doubleOptIn: true,
      trackingCookies: false,
      arcFirstReadersLimit: 100,
      langField: "es",
      pageUrl: `${ORIGIN}/es/book.html#waitlist`,
      summary:
        "Lista directa de lectores con doble opt-in (formulario Kit 10366763) para el lanzamiento 2027 ($0.99 semana de lanzamiento / $3.99 regular) e invitaciones opcionales de Copia Anticipada de Lectura (ARC) para los primeros 100 lectores. Cero cookies de rastreo."
    },
    links: {
      site: `${ORIGIN}/`,
      book: `${ORIGIN}/es/book.html`,
      bookAlternate: `${ORIGIN}/book.html`,
      universe: `${ORIGIN}/es/universe.html`,
      universeAlternate: `${ORIGIN}/universe.html`,
      reader: `${ORIGIN}/reader.html`,
      dossier: `${ORIGIN}/dossier.html`,
      press: `${ORIGIN}/press.html`,
      pressMetadata: `${ORIGIN}/assets/press-metadata.json`,
      pressKitZip: pressKitZipUrl,
      pressPackEn: `${ORIGIN}/press-pack-en.json`,
      pressPackEs: `${ORIGIN}/press-pack-es.json`,
      printStylesheet: `${ORIGIN}/assets/css/print-dossier.css`,
      privacy: `${ORIGIN}/privacy.html`,
      assets: sharedAssets
    },
    sourceCanonFiles
  });

  return { enPack, esPack };
}

function loadUniverseRenderer() {
  const src = readFileSync(join(SRC, "assets/js/universe-atlas.js"), "utf8");
  const mod = { exports: {} };
  new Function("module", "exports", "self", src)(mod, mod.exports, undefined);
  if (typeof mod.exports.renderInitialMarkup !== "function") {
    throw new Error("universe-atlas.js: renderInitialMarkup missing");
  }
  return mod.exports;
}

function safeJsonForScript(obj) {
  const raw = JSON.stringify(obj);
  if (typeof raw !== "string") {
    throw new Error("safeJsonForScript: cannot serialize value to JSON");
  }
  const escaped = raw
    .replace(/</g, "\\u003c")
    .replace(/>/g, "\\u003e")
    .replace(/&/g, "\\u0026")
    .replace(/'/g, "\\u0027")
    .replace(/\u2028/g, "\\u2028")
    .replace(/\u2029/g, "\\u2029");
  if (/[<>&'\u2028\u2029]|<\/script|<!--|-->/i.test(escaped)) {
    throw new Error("safeJsonForScript: unescaped HTML or script-breaking sequence detected");
  }
  return escaped;
}

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;")
    .replace(/\u2028/g, "&#x2028;")
    .replace(/\u2029/g, "&#x2029;");
}

const BOOK_FAQ_ORIGIN = "https://goalworld.fun";
const BOOK_FAQ_ALLOWED_LANGS = new Set(["en", "es"]);
const BOOK_FAQ_ID_RE = /^[a-z0-9][a-z0-9-]{1,63}$/;
const BOOK_FAQ_CANONICAL_RE = /^https:\/\/goalworld\.fun\/[a-z0-9/._-]+\.html$/i;
const BOOK_FAQ_FORBIDDEN_PROTO_KEYS = new Set(["__proto__", "constructor", "prototype"]);
const BOOK_FAQ_VOLATILE_KEYS = new Set(["generatedAt", "timestamp", "buildDate", "updated", "updatedAt"]);
const BOOK_FAQ_TEMPLATE_TOKEN_RE = /\{\{[A-Z0-9_]+\}\}/;
const BOOK_FAQ_FORBIDDEN_CHARS_RE =
  /[\u0000-\u001F\u007F-\u009F\u00AD\u180E\u200B-\u200F\u2028\u2029\u202A-\u202E\u2060-\u206F\uFE00-\uFE0F\uFEFF\u0370-\u03FF\u0400-\u04FF\uFF01-\uFF5E]/;

const CANON_HOMOGLYPH_MAP = Object.assign(Object.create(null), {
  // Cyrillic uppercase
  "\u0410": "A", "\u0412": "B", "\u0421": "C", "\u0415": "E", "\u041d": "H",
  "\u0406": "I", "\u0408": "J", "\u041a": "K", "\u041c": "M", "\u041e": "O",
  "\u0420": "P", "\u0405": "S", "\u0422": "T", "\u0425": "X", "\u0423": "Y",
  // Cyrillic lowercase
  "\u0430": "a", "\u0441": "c", "\u0435": "e", "\u0456": "i", "\u0458": "j",
  "\u043a": "k", "\u043c": "m", "\u043e": "o", "\u0440": "p", "\u0455": "s",
  "\u0442": "t", "\u0443": "y", "\u0445": "x",
  // Greek uppercase & lowercase
  "\u0391": "A", "\u0392": "B", "\u0395": "E", "\u0396": "Z", "\u0397": "H",
  "\u0399": "I", "\u039a": "K", "\u039c": "M", "\u039d": "N", "\u039f": "O",
  "\u03a1": "P", "\u03a4": "T", "\u03a5": "Y", "\u03a7": "X",
  "\u03b1": "a", "\u03b5": "e", "\u03b9": "i", "\u03ba": "k", "\u03bf": "o",
  "\u03c1": "p", "\u03c5": "u", "\u03c7": "x",
});

function foldCanonPolicyText(raw) {
  const normalized = String(raw)
    .normalize("NFKC")
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F\u00AD\u180E\u200B-\u200F\u2028\u2029\u202A-\u202E\u2060-\u206F\uFE00-\uFE0F\uFEFF]/g, "");
  let mapped = "";
  for (const ch of normalized) {
    mapped += Object.hasOwn(CANON_HOMOGLYPH_MAP, ch) ? CANON_HOMOGLYPH_MAP[ch] : ch;
  }
  return mapped.normalize("NFD").replace(/[\u0300-\u036f]/g, "");
}

const BOOK_FAQ_FORBIDDEN_POLICY_RULES = [
  { code: "store-amazon", re: /\bAmazon\b/i },
  { code: "store-kindle", re: /\bKindle\b/i },
  { code: "store-kdp", re: /\bKDP\b/i },
  { code: "store-kobo", re: /\bKobo\b/i },
  { code: "store-apple-books", re: /\bApple\s+Books\b|\biBooks\b/i },
  { code: "store-barnes-noble", re: /\bBarnes\s*(?:&(?:amp;)?|and)\s*Noble\b|\bB\s*(?:&(?:amp;)?|and)\s*N\b/i },
  { code: "store-audible", re: /\bAudible\b/i },
  { code: "store-ingramspark", re: /\bIngramSpark\b/i },
  { code: "store-draft2digital", re: /\bDraft2Digital\b/i },
  { code: "store-gumroad", re: /\bGumroad\b/i },
  { code: "store-google-play-books", re: /\bGoogle\s+Play\s+Books\b/i },
  { code: "store-smashwords", re: /\bSmashwords\b/i },
  { code: "store-bookshop", re: /\bBookshop(?:\.org)?\b/i },
  { code: "store-nook", re: /\bNook\b/i },
  { code: "store-waterstones", re: /\bWaterstones\b/i },
  { code: "store-es-retail", re: /\b(?:Casa\s+del\s+Libro|Buscalibre|Mercado\s+Libre)\b/i },
  { code: "claim-preorder", re: /\bpre[-\s]?orders?\b|\bpre[-\s]?ventas?\b|\bprerreservas?\b/i },
  { code: "claim-available-now", re: /\bavailable\s+(?:now|today)\b|\bout\s+now\b|\bya\s+disponible\b|\bdisponible\s+(?:ya|ahora|hoy)\b/i },
  {
    code: "date-exact-2027",
    re: /\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|spring|summer|fall|autumn|winter)\.?\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?(?:of\s+)?2027\b|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?,?\s+2027\b|\b(?:\d{1,2}\s+de\s+)?(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre|primavera|verano|otono|invierno)(?:\s+de(?:l)?)?\s+2027\b|\b(?:early|mid|late)[-\s]+2027\b|\b(?:principios|mediados|finales)\s+de\s+2027\b|\b2027[-/](?:0?[1-9]|1[0-2])(?:[-/](?:0?[1-9]|[12]\d|3[01]))?\b|\b(?:0?[1-9]|[12]\d|3[01])[-/](?:0?[1-9]|[12]\d|3[01])[-/]2027\b|\b(?:Q[1-4]|T[1-4]|H[12])\s*(?:of\s+|de\s+)?2027\b/i,
  },
  {
    code: "date-stale-year",
    re: /\b(?:releas(?:e|es|ing)|launch(?:es|ing)?|coming|publish(?:ed|ing)?|lanzamiento|estreno)[^.!?\n]{0,45}\b202[56]\b|\b202[56]\b[^.!?\n]{0,35}\b(?:release|launch|lanzamiento|estreno)\b/i,
  },
  {
    code: "canon-kora-sister",
    re: /\bKora(?:\s+Vega)?\b[^.!?\n]{0,120}\b(?:sisters?|siblings?|hermanas?|hermanos?|hermanitas?|hermanastr[oa]s?)\b|\b(?:sisters?|siblings?|hermanas?|hermanos?|hermanitas?|hermanastr[oa]s?)\b[^.!?\n]{0,120}\bKora\b|\bMileo(?:\s+Chen)?['’]s\s+(?:(?:little|younger|older|big|twin)\s+)?(?:sister|sibling)\b|\bherman[ao](?:\s+(?:menor|mayor|pequen[ao]|gemel[ao]))?\s+de\s+Mileo\b|\bKora[\s\-_.]*Chen\b/i,
  },
  { code: "canon-neo-veridia", re: /\bNeo[\s\-_.]*Veridia\b/i },
  { code: "canon-void-voice", re: /Voice\s+of\s+the\s+Void|Voz\s+del\s+Vacio/i },
  { code: "canon-eli-roth", re: /\bEli\s+Roth\b/i },
  {
    code: "canon-wrong-chapters",
    re: /\b(?:[2-9]|1[0-4]|1[6-9]|[2-9]\d|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|sixteen|seventeen|eighteen|nineteen|twenty|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|dieciseis|diecisiete|dieciocho|diecinueve|veinte)\s+(?:chapters?|capitulos?)\b/i,
  },
  { code: "canon-wrong-price", re: /[€£]\s?\d+(?:[.,]\d{1,2})?|\$\s?(?!0\.99\b|3\.99\b)\d+(?:[.,]\d{1,3})?/ },
  {
    code: "kit-non-allowlisted-form",
    re: /app\.(?:kit|convertkit)\.com\/forms\/(?!10366763\b)\d+|\bkit\s+(?:form|formulario)\s*(?:#|id\s*)?(?!10366763\b)\d+\b|\bformulario\s+(?:de\s+)?kit\s*(?:#|id\s*)?(?!10366763\b)\d+\b/i,
  },
  {
    code: "policy-ai-voice",
    re: /\bAI\s+voices?\b|\bAI\s+voiceover\b|\bAI\s+narrat(?:or|ion)\b|\bsynthetic\s+voice(?:over)?\b|\bvoice\s+clon(?:e|ing)\b|\bElevenLabs\b|\bvoces?\s+(?:de\s+|con\s+)?IA\b|\bnarracion\s+(?:de\s+|con\s+)?IA\b|\bclonacion\s+de\s+voz\b|\bTTS\b|text[-\s]to[-\s]speech|texto\s+a\s+voz/i,
  },
  { code: "policy-mainnet", re: /\bmainnet\b/i },
  {
    code: "policy-investment",
    re: /\binvest(?:ment|ors?|ing)?\b|\binversion(?:es)?\b|\binversionistas?\b|\bfinancial\s+returns?\b|\bguaranteed\s+returns?\b|\brendimientos?\s+financieros?\b|\bretornos?\s+financieros?\b|\brevenue[-\s]?share\b|\bprofit\s+share\b|\breparto\s+de\s+ingresos\b|\bdividend\b|\byield\b|\bstaking\b|\bbuybacks?\b|\bplay[-\s]?to[-\s]?earn\b|\bROI\b|\bairdrops?\b|\bDeFi\b|\btokenomics\b/i,
  },
  {
    code: "brand-literary-leak",
    re: /\bGoal[\s\-_.]?Chain\b|\bSolana\b|\bcrypto(?:currenc(?:y|ies)|s)?\b|\bcripto(?:monedas?|activos?|divisas?|s)?\b|\btokens?\b|\bwallets?\b|\bbilleteras?\s+(?:digital(?:es)?|cripto|web\s*3|solana)\b|\bblockchain\b|\bweb\s*3\b|\bon[-\s]?chain\b|\bsmart\s+contracts?\b|\bNFTs?\b|\bMatchday\b|\bDevnet\b|\bmemecoins?\b|play\.goalworld\.fun/i,
  },
];

function assertSafeFaqText(text, fieldPath) {
  if (typeof text !== "string" || !text.trim()) {
    throw new Error(`book-faq.json: ${fieldPath} must be a non-empty string`);
  }
  if (text !== text.trim()) {
    throw new Error(`book-faq.json: ${fieldPath} has leading or trailing whitespace`);
  }
  if (/\s{2,}/.test(text)) {
    throw new Error(`book-faq.json: ${fieldPath} contains consecutive whitespace`);
  }
  if (BOOK_FAQ_TEMPLATE_TOKEN_RE.test(text)) {
    throw new Error(`book-faq.json: ${fieldPath} contains forbidden template placeholder syntax`);
  }
  if (BOOK_FAQ_FORBIDDEN_CHARS_RE.test(text)) {
    throw new Error(`book-faq.json: ${fieldPath} contains forbidden control, invisible, bidi, fullwidth, or homoglyph characters`);
  }
}

function assertBookFaqTextClean(text, fieldPath) {
  const folded = foldCanonPolicyText(text);
  for (const { code, re } of BOOK_FAQ_FORBIDDEN_POLICY_RULES) {
    const m = text.match(re) || folded.match(re);
    if (m) {
      throw new Error(`book-faq.json: ${fieldPath} violates Canon v7.1 policy [${code}] (${m[0]})`);
    }
  }
}

function assertExactPlainObjectKeys(obj, expectedKeys, pathLabel) {
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) {
    throw new Error(`book-faq.json: ${pathLabel} must be a plain JSON object`);
  }
  const expectedSet = new Set(expectedKeys);
  const actualKeys = Object.keys(obj);
  for (const key of actualKeys) {
    if (BOOK_FAQ_FORBIDDEN_PROTO_KEYS.has(key)) {
      throw new Error(`book-faq.json: ${pathLabel} contains forbidden prototype key "${key}"`);
    }
    if (BOOK_FAQ_VOLATILE_KEYS.has(key)) {
      throw new Error(`book-faq.json: ${pathLabel} contains forbidden volatile timestamp key "${key}"`);
    }
    if (!expectedSet.has(key)) {
      throw new Error(`book-faq.json: ${pathLabel} contains stray/unknown field "${key}"`);
    }
  }
  for (const reqKey of expectedKeys) {
    if (!Object.hasOwn(obj, reqKey)) {
      throw new Error(`book-faq.json: ${pathLabel} missing required field "${reqKey}"`);
    }
  }
}

function parseBookFaqJsonSafe(rawText) {
  if (typeof rawText !== "string" || !rawText.trim()) {
    throw new Error("book-faq.json: source JSON must be a non-empty string");
  }
  const parsed = JSON.parse(rawText, (key, value) => {
    if (key && BOOK_FAQ_FORBIDDEN_PROTO_KEYS.has(key)) {
      throw new Error(`book-faq.json: forbidden prototype key "${key}"`);
    }
    if (value && typeof value === "object" && !Array.isArray(value)) {
      const safeObj = Object.create(null);
      for (const k of Object.keys(value)) {
        if (BOOK_FAQ_FORBIDDEN_PROTO_KEYS.has(k)) {
          throw new Error(`book-faq.json: forbidden prototype key "${k}"`);
        }
        safeObj[k] = value[k];
      }
      return safeObj;
    }
    return value;
  });
  return parsed;
}

function assertBookFaqCanonCompliance(faqData) {
  for (const lang of ["en", "es"]) {
    const sec = faqData.section[lang];
    assertBookFaqTextClean(sec.kicker, `section.${lang}.kicker`);
    assertBookFaqTextClean(sec.heading, `section.${lang}.heading`);
    assertBookFaqTextClean(sec.lead, `section.${lang}.lead`);
  }
  for (const catKey of Object.keys(faqData.categories)) {
    assertBookFaqTextClean(faqData.categories[catKey].en, `categories.${catKey}.en`);
    assertBookFaqTextClean(faqData.categories[catKey].es, `categories.${catKey}.es`);
  }

  const corpora = { en: [], es: [] };
  for (let i = 0; i < faqData.items.length; i++) {
    const item = faqData.items[i];
    for (const lang of ["en", "es"]) {
      const q = item[lang].question;
      const a = item[lang].answer;
      assertBookFaqTextClean(q, `items[${i}].${lang}.question`);
      assertBookFaqTextClean(a, `items[${i}].${lang}.answer`);
      corpora[lang].push(q, a);
    }
  }

  const enBlob = corpora.en.join("\n");
  const esBlob = corpora.es.join("\n");

  const requiredEnMarkers = [
    "15 chapters + epilogue",
    "2027",
    "$0.99",
    "$3.99",
    "Kora Vega",
    "Mileo Chen",
    "Made with AI",
    "human_nico",
    "captions_only",
    "10366763",
    "double opt-in",
    "GoalWorld",
    "/faq.html",
  ];
  for (const marker of requiredEnMarkers) {
    if (!enBlob.includes(marker)) {
      throw new Error(`book-faq.json: EN FAQ missing required Canon v7.1 marker "${marker}"`);
    }
  }
  if (!/Kora\s+Vega(?!(?:[^.!?\n]{0,60}\b(?:not|never|no\s+longer)\b[^.!?\n]{0,30}\bpartner\b))[^.!?\n]{0,140}\bpartner\b|\bpartner\b[^.!?\n]{0,140}Kora\s+Vega/.test(enBlob)) {
    throw new Error("book-faq.json: EN FAQ must explicitly affirm Kora Vega as Mileo Chen's partner");
  }
  if (!/\b(?:zero|no)\s+synthetic\s+narration\b/i.test(enBlob)) {
    throw new Error("book-faq.json: EN FAQ must explicitly affirm zero synthetic narration");
  }

  const requiredEsMarkers = [
    "15 capítulos + epílogo",
    "2027",
    "$0.99",
    "$3.99",
    "Kora Vega",
    "Mileo Chen",
    "Made with AI",
    "human_nico",
    "captions_only",
    "10366763",
    "doble opt-in",
    "GoalWorld",
    "/faq.html",
  ];
  for (const marker of requiredEsMarkers) {
    if (!esBlob.includes(marker)) {
      throw new Error(`book-faq.json: ES FAQ missing required Canon v7.1 marker "${marker}"`);
    }
  }
  if (!/Kora\s+Vega(?!(?:[^.!?\n]{0,60}\b(?:no\s+es|nunca)\b[^.!?\n]{0,30}\bpareja\b))[^.!?\n]{0,140}\bpareja\b|\bpareja\b[^.!?\n]{0,140}Kora\s+Vega/.test(esBlob)) {
    throw new Error("book-faq.json: ES FAQ must explicitly affirm Kora Vega as Mileo Chen's pareja");
  }
  if (!/\bsin\s+narraci[oó]n\s+sint[eé]tica\b/i.test(esBlob)) {
    throw new Error("book-faq.json: ES FAQ must explicitly affirm sin narración sintética");
  }
}

function validateBookFaqData(rawData) {
  assertExactPlainObjectKeys(rawData, ["schemaVersion", "canonVersion", "section", "categories", "items"], "root");
  if (rawData.schemaVersion !== "1.0.0") {
    throw new Error(`book-faq.json: unsupported schemaVersion "${rawData.schemaVersion}" (expected "1.0.0")`);
  }
  if (typeof rawData.canonVersion !== "string" || rawData.canonVersion !== "7.1") {
    throw new Error(`book-faq.json: expected string canonVersion "7.1" (got ${typeof rawData.canonVersion} "${rawData.canonVersion}")`);
  }

  assertExactPlainObjectKeys(rawData.section, ["en", "es"], "section");
  const normalizedSection = Object.create(null);
  for (const lang of ["en", "es"]) {
    const langSec = rawData.section[lang];
    assertExactPlainObjectKeys(langSec, ["kicker", "heading", "lead"], `section.${lang}`);
    assertSafeFaqText(langSec.kicker, `section.${lang}.kicker`);
    assertSafeFaqText(langSec.heading, `section.${lang}.heading`);
    assertSafeFaqText(langSec.lead, `section.${lang}.lead`);
    normalizedSection[lang] = Object.assign(Object.create(null), {
      kicker: langSec.kicker,
      heading: langSec.heading,
      lead: langSec.lead,
    });
  }
  for (const field of ["kicker", "heading", "lead"]) {
    if (normalizedSection.en[field] === normalizedSection.es[field]) {
      throw new Error(`book-faq.json: section.en.${field} and section.es.${field} must not be identical (untranslated drift)`);
    }
  }

  if (!rawData.categories || typeof rawData.categories !== "object" || Array.isArray(rawData.categories)) {
    throw new Error("book-faq.json: missing categories map");
  }
  const catKeys = Object.keys(rawData.categories);
  if (!catKeys.length) {
    throw new Error("book-faq.json: categories map must not be empty");
  }
  const normalizedCategories = Object.create(null);
  for (const catKey of catKeys.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))) {
    if (BOOK_FAQ_FORBIDDEN_PROTO_KEYS.has(catKey) || BOOK_FAQ_VOLATILE_KEYS.has(catKey)) {
      throw new Error(`book-faq.json: forbidden category key "${catKey}"`);
    }
    if (!BOOK_FAQ_ID_RE.test(catKey)) {
      throw new Error(`book-faq.json: invalid category key "${catKey}"`);
    }
    const catVal = rawData.categories[catKey];
    assertExactPlainObjectKeys(catVal, ["en", "es"], `categories.${catKey}`);
    assertSafeFaqText(catVal.en, `categories.${catKey}.en`);
    assertSafeFaqText(catVal.es, `categories.${catKey}.es`);
    if (catVal.en === catVal.es) {
      throw new Error(`book-faq.json: categories.${catKey}.en and .es must not be identical`);
    }
    normalizedCategories[catKey] = Object.assign(Object.create(null), {
      en: catVal.en,
      es: catVal.es,
    });
  }

  if (!Array.isArray(rawData.items) || rawData.items.length < 6 || rawData.items.length > 8) {
    throw new Error(
      `book-faq.json: items must contain 6-8 entries (got ${Array.isArray(rawData.items) ? rawData.items.length : typeof rawData.items})`
    );
  }
  const seenIds = new Set();
  const normalizedItems = [];
  for (let i = 0; i < rawData.items.length; i++) {
    const item = rawData.items[i];
    assertExactPlainObjectKeys(item, ["id", "category", "en", "es"], `items[${i}]`);
    if (typeof item.id !== "string" || !BOOK_FAQ_ID_RE.test(item.id) || BOOK_FAQ_FORBIDDEN_PROTO_KEYS.has(item.id)) {
      throw new Error(`book-faq.json: items[${i}].id invalid ("${item.id}")`);
    }
    if (seenIds.has(item.id)) {
      throw new Error(`book-faq.json: duplicate item id "${item.id}"`);
    }
    seenIds.add(item.id);
    if (typeof item.category !== "string" || !Object.hasOwn(normalizedCategories, item.category)) {
      throw new Error(`book-faq.json: items[${i}] references unknown category "${item.category}"`);
    }
    const normItem = Object.assign(Object.create(null), {
      id: item.id,
      category: item.category,
    });
    for (const lang of ["en", "es"]) {
      const langItem = item[lang];
      assertExactPlainObjectKeys(langItem, ["question", "answer"], `items[${i}].${lang}`);
      assertSafeFaqText(langItem.question, `items[${i}].${lang}.question`);
      assertSafeFaqText(langItem.answer, `items[${i}].${lang}.answer`);
      normItem[lang] = Object.assign(Object.create(null), {
        question: langItem.question,
        answer: langItem.answer,
      });
    }
    if (normItem.en.question === normItem.es.question) {
      throw new Error(`book-faq.json: items[${i}] ("${item.id}") has identical EN/ES question (untranslated drift)`);
    }
    if (normItem.en.answer === normItem.es.answer) {
      throw new Error(`book-faq.json: items[${i}] ("${item.id}") has identical EN/ES answer (untranslated drift)`);
    }
    normalizedItems.push(normItem);
  }

  const normalized = Object.assign(Object.create(null), {
    schemaVersion: rawData.schemaVersion,
    canonVersion: rawData.canonVersion,
    section: normalizedSection,
    categories: normalizedCategories,
    items: normalizedItems,
  });
  assertBookFaqCanonCompliance(normalized);
  return normalized;
}

function loadAndValidateBookFaq(filePath) {
  if (!existsSync(filePath)) {
    throw new Error(`missing required FAQ data source: ${filePath}`);
  }
  const parsed = parseBookFaqJsonSafe(readFileSync(filePath, "utf8"));
  return validateBookFaqData(parsed);
}

function buildBookFaqJsonLd(faqData, canonical, lang) {
  if (!BOOK_FAQ_ALLOWED_LANGS.has(lang)) {
    throw new Error(`buildBookFaqJsonLd: unsupported lang "${lang}"`);
  }
  if (typeof canonical !== "string" || !BOOK_FAQ_CANONICAL_RE.test(canonical)) {
    throw new Error(`buildBookFaqJsonLd: invalid same-origin canonical URL "${canonical}"`);
  }
  if (!faqData || typeof faqData !== "object" || !Array.isArray(faqData.items) || !faqData.items.length) {
    throw new Error("buildBookFaqJsonLd: faqData.items must be a non-empty array");
  }
  const mainEntity = faqData.items.map((item, idx) => {
    if (!item || typeof item !== "object" || typeof item.id !== "string" || !BOOK_FAQ_ID_RE.test(item.id) || BOOK_FAQ_FORBIDDEN_PROTO_KEYS.has(item.id)) {
      throw new Error(`buildBookFaqJsonLd: invalid item id at index ${idx}`);
    }
    if (!Object.hasOwn(item, lang) || !item[lang] || typeof item[lang] !== "object") {
      throw new Error(`buildBookFaqJsonLd: missing "${lang}" entry for item "${item.id}"`);
    }
    const qText = item[lang].question;
    const aText = item[lang].answer;
    if (typeof qText !== "string" || typeof aText !== "string" || !qText.trim() || !aText.trim()) {
      throw new Error(`buildBookFaqJsonLd: empty question/answer for "${item.id}" (${lang})`);
    }
    const acceptedAnswer = Object.assign(Object.create(null), {
      "@type": "Answer",
      text: aText,
    });
    return Object.assign(Object.create(null), {
      "@type": "Question",
      "@id": `${canonical}#faq-item-${item.id}`,
      name: qText,
      acceptedAnswer,
    });
  });
  const payload = Object.assign(Object.create(null), {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    "@id": `${canonical}#faqpage`,
    url: `${canonical}#faq`,
    inLanguage: lang,
    mainEntity,
  });
  return `<script type="application/ld+json">${safeJsonForScript(payload)}</script>`;
}

function renderBookFaqSection(faqData, lang) {
  if (!BOOK_FAQ_ALLOWED_LANGS.has(lang)) {
    throw new Error(`renderBookFaqSection: unsupported lang "${lang}"`);
  }
  if (
    !faqData ||
    typeof faqData !== "object" ||
    !faqData.section ||
    !Object.hasOwn(faqData.section, lang) ||
    !Array.isArray(faqData.items) ||
    !faqData.items.length
  ) {
    throw new Error(`renderBookFaqSection: malformed faqData for lang "${lang}"`);
  }
  const sec = faqData.section[lang];
  const itemsHtml = faqData.items
    .map((item, idx) => {
      if (!item || typeof item !== "object" || typeof item.id !== "string" || !BOOK_FAQ_ID_RE.test(item.id) || BOOK_FAQ_FORBIDDEN_PROTO_KEYS.has(item.id)) {
        throw new Error(`renderBookFaqSection: invalid item id at index ${idx}`);
      }
      if (typeof item.category !== "string" || !BOOK_FAQ_ID_RE.test(item.category) || BOOK_FAQ_FORBIDDEN_PROTO_KEYS.has(item.category)) {
        throw new Error(`renderBookFaqSection: invalid category for "${item.id}"`);
      }
      if (!Object.hasOwn(item, lang) || !item[lang] || typeof item[lang] !== "object") {
        throw new Error(`renderBookFaqSection: missing "${lang}" entry for "${item.id}"`);
      }
      const escId = escapeHtml(item.id);
      const escCat = escapeHtml(item.category);
      const openAttr = idx === 0 ? " open" : "";
      const qHtml = escapeHtml(item[lang].question);
      const aHtml = escapeHtml(item[lang].answer);
      return [
        `      <details class="faq-item book-faq-item" id="faq-item-${escId}" data-faq-id="${escId}" data-faq-category="${escCat}"${openAttr}>`,
        `        <summary class="book-faq-summary">${qHtml}</summary>`,
        `        <div class="book-faq-answer">`,
        `          <p>${aHtml}</p>`,
        `        </div>`,
        `      </details>`,
      ].join("\n");
    })
    .join("\n");

  const footerLabel =
    lang === "es"
      ? "Enlaces relacionados de lectura y prensa"
      : "Related reading and press links";
  const footerLinks =
    lang === "es"
      ? [
          `      <a class="btn btn-primary" href="#waitlist">Unirme a la lista 2027 (Kit 10366763) &uarr;</a>`,
          `      <a class="btn btn-secondary" href="/reader.html" hreflang="en">Leer Cap&iacute;tulo 1 (EN) &rarr;</a>`,
          `      <a class="btn btn-ghost" href="/press.html" hreflang="en">Kit de prensa (EN)</a>`,
          `      <a class="btn btn-ghost" href="/faq.html" hreflang="en">Preguntas generales de GoalWorld (EN)</a>`,
        ].join("\n")
      : [
          `      <a class="btn btn-primary" href="#waitlist">Join the 2027 waitlist (Kit 10366763) &uarr;</a>`,
          `      <a class="btn btn-secondary" href="/reader.html">Read Chapter 1 free &rarr;</a>`,
          `      <a class="btn btn-ghost" href="/press.html">Press Kit</a>`,
          `      <a class="btn btn-ghost" href="/faq.html">Site-wide GoalWorld FAQ</a>`,
        ].join("\n");

  return [
    `<section class="section band book-faq-section" id="faq" aria-labelledby="faq-heading" data-book-faq="v7.1" data-faq-lang="${escapeHtml(lang)}">`,
    `  <div class="wrap prose book-faq-wrap">`,
    `    <div class="book-faq-head">`,
    `      <p class="kicker">${escapeHtml(sec.kicker)}</p>`,
    `      <h2 id="faq-heading">${escapeHtml(sec.heading)}</h2>`,
    `      <p class="lead">${escapeHtml(sec.lead)}</p>`,
    `    </div>`,
    `    <div class="book-faq-list">`,
    itemsHtml,
    `    </div>`,
    `    <div class="btn-row book-faq-footer" role="group" aria-label="${escapeHtml(footerLabel)}">`,
    footerLinks,
    `    </div>`,
    `  </div>`,
    `</section>`,
  ].join("\n");
}

function prerenderBookFaq(body, faqData, canonical, lang, slug) {
  const sectionCount = (body.match(/\{\{BOOK_FAQ_SECTION\}\}/g) || []).length;
  const jsonLdCount = (body.match(/\{\{BOOK_FAQ_JSONLD\}\}/g) || []).length;
  if (sectionCount !== 1 || jsonLdCount !== 1) {
    throw new Error(
      `${slug}: expected exactly 1 {{BOOK_FAQ_SECTION}} and 1 {{BOOK_FAQ_JSONLD}} placeholder (found section=${sectionCount}, jsonld=${jsonLdCount})`
    );
  }
  return fill(body, {
    BOOK_FAQ_JSONLD: buildBookFaqJsonLd(faqData, canonical, lang),
    BOOK_FAQ_SECTION: renderBookFaqSection(faqData, lang),
  });
}

const ENTITY_MAP = Object.assign(Object.create(null), {
  amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: "\u00a0",
  mdash: "\u2014", ndash: "\u2013", hellip: "\u2026",
  rarr: "\u2192", larr: "\u2190", middot: "\u00b7", copy: "\u00a9",
  ldquo: "\u201c", rdquo: "\u201d", lsquo: "\u2018", rsquo: "\u2019",
});

function decodeEntities(s) {
  return String(s).replace(/&#x([0-9a-f]+);|&#(\d+);|&([a-z]+);/gi, (all, hex, dec, name) => {
    if (hex !== undefined) {
      const cp = parseInt(hex, 16);
      return Number.isInteger(cp) && cp >= 0 && cp <= 0x10ffff ? String.fromCodePoint(cp) : all;
    }
    if (dec !== undefined) {
      const cp = Number(dec);
      return Number.isInteger(cp) && cp >= 0 && cp <= 0x10ffff ? String.fromCodePoint(cp) : all;
    }
    const lower = name.toLowerCase();
    return Object.hasOwn(ENTITY_MAP, lower) ? ENTITY_MAP[lower] : all;
  });
}

function plainText(html) {
  return decodeEntities(String(html).replace(/<[^>]*>/g, " ")).replace(/\s+/g, " ").trim();
}

function extractBookFaqs(html) {
  const secMatches = [...String(html).matchAll(/<section\b[^>]*\bid="faq"[^>]*>([\s\S]*?)<\/section>/g)];
  if (secMatches.length !== 1) {
    throw new Error(`extractBookFaqs: expected exactly 1 <section id="faq"> (found ${secMatches.length})`);
  }
  const sectionHtml = secMatches[0][1];
  const totalDetails = (sectionHtml.match(/<details\b/gi) || []).length;
  const out = [];
  const re =
    /<details\b([^>]*)>\s*<summary\s+class="book-faq-summary">([\s\S]*?)<\/summary>\s*<div\s+class="book-faq-answer">\s*<p>([\s\S]*?)<\/p>\s*<\/div>\s*<\/details>/g;
  let m;
  while ((m = re.exec(sectionHtml))) {
    const attrs = m[1];
    const rawQ = m[2];
    const rawA = m[3];
    if (/[<>]/.test(rawQ)) {
      throw new Error("extractBookFaqs: raw HTML angle bracket detected inside FAQ <summary>");
    }
    if (/[<>]/.test(rawA)) {
      throw new Error("extractBookFaqs: raw HTML angle bracket detected inside FAQ answer <p>");
    }
    const cls = (attrs.match(/\bclass="([^"]+)"/) || [])[1] || "";
    const clsTokens = new Set(cls.split(/\s+/).filter(Boolean));
    if (!clsTokens.has("faq-item") || !clsTokens.has("book-faq-item")) {
      throw new Error(`extractBookFaqs: FAQ <details> missing required faq-item/book-faq-item classes ("${cls}")`);
    }
    const faqId = (attrs.match(/\bdata-faq-id="([^"]+)"/) || [])[1] || "";
    const domId = (attrs.match(/\bid="([^"]+)"/) || [])[1] || "";
    if (!BOOK_FAQ_ID_RE.test(faqId) || domId !== `faq-item-${faqId}`) {
      throw new Error(`extractBookFaqs: FAQ item id mismatch (id="${domId}", data-faq-id="${faqId}")`);
    }
    out.push({
      id: faqId,
      q: decodeEntities(rawQ),
      a: decodeEntities(rawA),
    });
  }
  if (out.length !== totalDetails) {
    throw new Error(`extractBookFaqs: matched ${out.length} strict FAQ items out of ${totalDetails} <details> elements`);
  }
  return out;
}

function prerenderUniverse(body, canon, U) {
  const initial = U.renderInitialMarkup(canon);
  const bootstrapJson = safeJsonForScript(canon);
  return fill(body, {
    UNIVERSE_MAP_SVG: initial.mapSvg,
    UNIVERSE_MAP_BUTTONS: initial.mapButtons,
    UNIVERSE_DOSSIER: initial.dossier,
    UNIVERSE_ERA_SCRUBBER: initial.eraScrubber,
    UNIVERSE_TIMELINE: initial.timeline,
    UNIVERSE_PALETTES: initial.palettes,
    UNIVERSE_TOTAL_COUNT: String(initial.totalCount),
    UNIVERSE_BOOTSTRAP: `<script type="application/json" id="universe-canon-bootstrap">${bootstrapJson}</script>`,
  });
}

// ---- Bilingual Canon v7.1 Universe Glossary & Timeline (/universe & /es/universe) ----
const UNIVERSE_GLOSSARY_ERA_ORDER = [
  "pre-severing",
  "optimization",
  "fractured-code",
  "earths-new-song",
];
const UNIVERSE_GLOSSARY_ALLOWED_ERAS = new Set(UNIVERSE_GLOSSARY_ERA_ORDER);

const UNIVERSE_GLOSSARY_FORBIDDEN_KEYS = new Set([
  "__proto__",
  "constructor",
  "prototype",
  "hasownproperty",
  "tostring",
  "tolocalestring",
  "valueof",
  "isprototypeof",
  "propertyisenumerable",
  "__definegetter__",
  "__definesetter__",
  "__lookupgetter__",
  "__lookupsetter__",
]);

function isForbiddenGlossaryKey(key) {
  if (typeof key !== "string" || !key) return true;
  const lower = key.toLowerCase();
  return BOOK_FAQ_FORBIDDEN_PROTO_KEYS.has(key) || UNIVERSE_GLOSSARY_FORBIDDEN_KEYS.has(lower);
}

const UNIVERSE_GLOSSARY_ERA_LABELS = Object.assign(Object.create(null), {
  "pre-severing": Object.assign(Object.create(null), { en: "Era I · Deep Time", es: "Época I · Tiempo profundo" }),
  optimization: Object.assign(Object.create(null), { en: "Era II · Optimization", es: "Época II · Optimización" }),
  "fractured-code": Object.assign(Object.create(null), { en: "Era III · 2148 Book 1", es: "Época III · 2148 Libro 1" }),
  "earths-new-song": Object.assign(Object.create(null), { en: "Era IV · Horizon", es: "Época IV · Horizonte" }),
});

const UNIVERSE_GLOSSARY_HTML_SYNTAX_RE = /<\/?script\b|<!--|-->|javascript:|on[a-z]+\s*=/i;

const UNIVERSE_GLOSSARY_EXTRA_FORBIDDEN_RULES = [
  { code: "spoiler-reconfigured-renaissance", re: /Reconfigured\s+Renaissance\s+Protocol/i },
  { code: "spoiler-first-invitation", re: /\bFirst\s+Invitation\b|\bPrimera\s+Invitacion\b/i },
  {
    code: "canon-sibling-word",
    re: /\b(?:sisters?|stepsisters?|halfsisters?|siblings?|hermanas?|hermanos?|hermanit[oa]s?|hermanastr[oa]s?|medios?\s+herman[oa]s?)\b/i,
  },
  { code: "canon-missing-epilogue", re: /\b(?:no|without(?:\s+an?)?|sin)\s+epilogu?e?o?\b/i },
  { code: "canon-hundred-chapters", re: /\b[1-9]\d{2,}\s+(?:chapters?|capitulos?)\b/i },
  { code: "brand-hard-scifi", re: /\bhard\s+sci[-\s]?fi\b/i },
  { code: "brand-world-cup", re: /\bWorld\s+Cup\b/i },
  {
    code: "store-extended",
    re: /\b(?:Google\s+Play|MercadoLibre|Apple\s+Store|Play\s+Store|Fnac|El\s+Corte\s+Ingles|Storytel|Scribd|Everand|Libro\.fm|BookDepository|Lulu\.com|Payhip|Shopify|Etsy|Walmart|Target)\b/i,
  },
  {
    code: "date-exact-2027-extended",
    re: /\b2027[.,\s]+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|ene(?:ro)?|feb(?:rero)?|mar(?:zo)?|abr(?:il)?|may(?:o)?|jun(?:io)?|jul(?:io)?|ago(?:sto)?|sep(?:t(?:iembre)?)?|oct(?:ubre)?|nov(?:iembre)?|dic(?:iembre)?)\b|\b(?:\d{1,2}\s+(?:de\s+)?)?(?:ene|feb|mar|abr|may|jun|jul|ago|sep|sept|oct|nov|dic)\.?\s+(?:\d{1,2},?\s+)?(?:de(?:l)?\s+)?2027\b|\b(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre)\s+\d{1,2},?\s+(?:de(?:l)?\s+)?2027\b|\b2027\.(?:0?[1-9]|1[0-2])(?:\.(?:0?[1-9]|[12]\d|3[01]))?\b|\b(?:0?[1-9]|[12]\d|3[01])\.(?:0?[1-9]|1[0-2])\.2027\b|\b(?:0?[1-9]|1[0-2])[-/.]2027\b|\b(?:first|second|third|fourth|1st|2nd|3rd|4th)\s+quarter\s+(?:of\s+)?2027\b|\b(?:primer|segundo|tercer|cuarto)\s+trimestre\s+(?:de(?:l)?\s+)?2027\b|\b(?:first|second|1st|2nd)\s+half\s+(?:of\s+)?2027\b|\b(?:primer|segundo)\s+semestre\s+(?:de(?:l)?\s+)?2027\b/i,
  },
  {
    code: "policy-ai-voice-extended",
    re: /\bAI[-\s]?generated\s+(?:voice|audio|narration|speech)\b|\bcloned\s+voice\b|\bvoz\s+(?:sintetica|artificial|clonada|generada\s+(?:por|con)\s+IA)\b|\b(?:doblaje|locucion)\s+(?:de|con|por)\s+IA\b|\b(?:Murf|PlayHT|HeyGen)\b/i,
  },
  {
    code: "policy-investment-extended",
    re: /\b(?:equity|securities|presale|ICO|IDO|IEO|passive\s+income|guaranteed\s+profit|ingresos\s+pasivos|ganancias\s+garantizadas|participacion\s+en\s+(?:ingresos|ganancias))\b/i,
  },
];

const UNIVERSE_GLOSSARY_SECTION_KEYS = [
  "kicker",
  "heading",
  "lead",
  "glossaryHeading",
  "glossaryLead",
  "timelineHeading",
  "timelineLead",
  "filterLabel",
  "countTemplate",
  "countFilteredTemplate",
  "emptyMessage",
  "craftDisclosure",
];

function assertExactGlossaryObjectKeys(obj, expectedKeys, pathLabel) {
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) {
    throw new Error(`universe-glossary.json: ${pathLabel} must be a plain JSON object`);
  }
  const expectedSet = new Set(expectedKeys);
  for (const key of Object.keys(obj)) {
    if (isForbiddenGlossaryKey(key)) {
      throw new Error(`universe-glossary.json: ${pathLabel} contains forbidden prototype key "${key}"`);
    }
    if (BOOK_FAQ_VOLATILE_KEYS.has(key)) {
      throw new Error(`universe-glossary.json: ${pathLabel} contains forbidden volatile timestamp key "${key}"`);
    }
    if (!expectedSet.has(key)) {
      throw new Error(`universe-glossary.json: ${pathLabel} contains stray/unknown field "${key}"`);
    }
  }
  for (const reqKey of expectedKeys) {
    if (!Object.hasOwn(obj, reqKey)) {
      throw new Error(`universe-glossary.json: ${pathLabel} missing required field "${reqKey}"`);
    }
  }
}

function assertSafeGlossaryText(text, fieldPath) {
  if (typeof text !== "string" || !text.trim()) {
    throw new Error(`universe-glossary.json: ${fieldPath} must be a non-empty string`);
  }
  if (text !== text.trim()) {
    throw new Error(`universe-glossary.json: ${fieldPath} has leading or trailing whitespace`);
  }
  if (/\s{2,}/.test(text)) {
    throw new Error(`universe-glossary.json: ${fieldPath} contains consecutive whitespace`);
  }
  if (BOOK_FAQ_TEMPLATE_TOKEN_RE.test(text)) {
    throw new Error(`universe-glossary.json: ${fieldPath} contains forbidden template placeholder syntax`);
  }
  if (BOOK_FAQ_FORBIDDEN_CHARS_RE.test(text)) {
    throw new Error(
      `universe-glossary.json: ${fieldPath} contains forbidden control, invisible, bidi, fullwidth, or homoglyph characters`
    );
  }
  if (UNIVERSE_GLOSSARY_HTML_SYNTAX_RE.test(text)) {
    throw new Error(`universe-glossary.json: ${fieldPath} contains forbidden script/HTML/event syntax`);
  }
}

function assertUniverseGlossaryTextClean(text, fieldPath) {
  const folded = foldCanonPolicyText(text);
  for (const { code, re } of BOOK_FAQ_FORBIDDEN_POLICY_RULES) {
    const m = text.match(re) || folded.match(re);
    if (m) {
      throw new Error(`universe-glossary.json: ${fieldPath} violates Canon v7.1 policy [${code}] (${m[0]})`);
    }
  }
  for (const { code, re } of UNIVERSE_GLOSSARY_EXTRA_FORBIDDEN_RULES) {
    const m = text.match(re) || folded.match(re);
    if (m) {
      throw new Error(`universe-glossary.json: ${fieldPath} violates Canon v7.1 policy [${code}] (${m[0]})`);
    }
  }
  const strippedNegatedSynthetic = folded
    .replace(/\b(?:zero|no|without)\s+synthetic\s+narrat(?:or|ion)\b/gi, "")
    .replace(/\bsin\s+narracion\s+sintetica\b/gi, "");
  const synthMatch = strippedNegatedSynthetic.match(/\bsynthetic\s+narrat(?:or|ion)\b|\bnarracion\s+sintetica\b/i);
  if (synthMatch) {
    throw new Error(
      `universe-glossary.json: ${fieldPath} violates Canon v7.1 policy [policy-synthetic-narration] (${synthMatch[0]})`
    );
  }
}

function parseUniverseGlossaryJsonSafe(rawText) {
  if (typeof rawText !== "string" || !rawText.trim()) {
    throw new Error("universe-glossary.json: source JSON must be a non-empty string");
  }
  return JSON.parse(rawText, (key, value) => {
    if (key && isForbiddenGlossaryKey(key)) {
      throw new Error(`universe-glossary.json: forbidden prototype key "${key}"`);
    }
    if (value && typeof value === "object" && !Array.isArray(value)) {
      const safeObj = Object.create(null);
      for (const k of Object.keys(value)) {
        if (isForbiddenGlossaryKey(k)) {
          throw new Error(`universe-glossary.json: forbidden prototype key "${k}"`);
        }
        safeObj[k] = value[k];
      }
      return safeObj;
    }
    return value;
  });
}

function assertUniverseGlossaryCanonCompliance(data) {
  const corpora = { en: [], es: [] };
  for (const lang of ["en", "es"]) {
    const sec = data.section[lang];
    for (const key of UNIVERSE_GLOSSARY_SECTION_KEYS) {
      assertUniverseGlossaryTextClean(sec[key], `section.${lang}.${key}`);
      corpora[lang].push(sec[key]);
    }
  }
  for (let i = 0; i < data.categories.length; i++) {
    const cat = data.categories[i];
    assertUniverseGlossaryTextClean(cat.en, `categories[${i}].en`);
    assertUniverseGlossaryTextClean(cat.es, `categories[${i}].es`);
    corpora.en.push(cat.en);
    corpora.es.push(cat.es);
  }
  for (let i = 0; i < data.glossary.length; i++) {
    const entry = data.glossary[i];
    for (const lang of ["en", "es"]) {
      for (const field of ["term", "summary", "canon_ref"]) {
        assertUniverseGlossaryTextClean(entry[lang][field], `glossary[${i}].${lang}.${field}`);
        corpora[lang].push(entry[lang][field]);
      }
    }
  }
  for (let i = 0; i < data.timeline.length; i++) {
    const step = data.timeline[i];
    for (const lang of ["en", "es"]) {
      for (const field of ["period", "title", "detail"]) {
        assertUniverseGlossaryTextClean(step[lang][field], `timeline[${i}].${lang}.${field}`);
        corpora[lang].push(step[lang][field]);
      }
    }
  }

  const enBlob = corpora.en.join("\n");
  const esBlob = corpora.es.join("\n");

  const requiredEnMarkers = [
    "15 chapters + epilogue",
    "2027",
    "$0.99",
    "$3.99",
    "Neo-Citania",
    "Mileo Chen",
    "Kora Vega",
    "Sierra Catalano",
    "Darius Thorne",
    "Pavilion 9",
    "Sector 14",
    "Kuiper Monolith",
    "158th",
    "432 Hz",
    "528 Hz",
    "Protocol 23-R",
    "Made with AI",
    "Nico Pez",
  ];
  for (const marker of requiredEnMarkers) {
    if (!enBlob.includes(marker)) {
      throw new Error(`universe-glossary.json: EN data missing required Canon v7.1 marker "${marker}"`);
    }
  }
  if (
    !/Kora\s+Vega(?!(?:[^.!?\n]{0,60}\b(?:not|never|no\s+longer)\b[^.!?\n]{0,30}\bpartner\b))[^.!?\n]{0,140}\bpartner\b|\bpartner\b[^.!?\n]{0,140}Kora\s+Vega/.test(
      enBlob
    )
  ) {
    throw new Error("universe-glossary.json: EN data must explicitly affirm Kora Vega as Mileo Chen's partner");
  }
  if (!/\b(?:zero|no)\s+synthetic\s+narration\b/i.test(enBlob)) {
    throw new Error("universe-glossary.json: EN data must explicitly affirm zero synthetic narration");
  }
  if (!/\bcaptions(?:[-\s]only)?\b/i.test(enBlob) || !/\bhuman\s+voice\b/i.test(enBlob)) {
    throw new Error("universe-glossary.json: EN data must explicitly affirm captions-only and Nico's human voice policy");
  }

  const requiredEsMarkers = [
    "15 capítulos + epílogo",
    "2027",
    "$0.99",
    "$3.99",
    "Neo-Citania",
    "Mileo Chen",
    "Kora Vega",
    "Sierra Catalano",
    "Darius Thorne",
    "Pabellón 9",
    "Sector 14",
    "Monolito de Kuiper",
    "158.ª hoja",
    "432 Hz",
    "528 Hz",
    "Protocolo 23-R",
    "Made with AI",
    "Nico Pez",
  ];
  for (const marker of requiredEsMarkers) {
    if (!esBlob.includes(marker)) {
      throw new Error(`universe-glossary.json: ES data missing required Canon v7.1 marker "${marker}"`);
    }
  }
  if (
    !/Kora\s+Vega(?!(?:[^.!?\n]{0,60}\b(?:no\s+es|nunca)\b[^.!?\n]{0,30}\bpareja\b))[^.!?\n]{0,140}\bpareja\b|\bpareja\b[^.!?\n]{0,140}Kora\s+Vega/.test(
      esBlob
    )
  ) {
    throw new Error("universe-glossary.json: ES data must explicitly affirm Kora Vega as Mileo Chen's pareja");
  }
  if (!/\bsin\s+narraci[oó]n\s+sint[eé]tica\b/i.test(esBlob)) {
    throw new Error("universe-glossary.json: ES data must explicitly affirm sin narración sintética");
  }
  if (!/\bsubt[ií]tulos\b/i.test(esBlob) || !/\bvoz\s+humana\b/i.test(esBlob)) {
    throw new Error("universe-glossary.json: ES data must explicitly affirm subtítulos and voz humana policy");
  }
}

function validateUniverseGlossaryData(rawData) {
  assertExactGlossaryObjectKeys(
    rawData,
    ["schemaVersion", "canonVersion", "section", "categories", "glossary", "timeline"],
    "root"
  );
  if (rawData.schemaVersion !== "1.0.0") {
    throw new Error(`universe-glossary.json: unsupported schemaVersion "${rawData.schemaVersion}" (expected "1.0.0")`);
  }
  if (typeof rawData.canonVersion !== "string" || rawData.canonVersion !== "7.1") {
    throw new Error(
      `universe-glossary.json: expected string canonVersion "7.1" (got ${typeof rawData.canonVersion} "${rawData.canonVersion}")`
    );
  }

  assertExactGlossaryObjectKeys(rawData.section, ["en", "es"], "section");
  if (JSON.stringify(Object.keys(rawData.section.en)) !== JSON.stringify(Object.keys(rawData.section.es))) {
    throw new Error("universe-glossary.json: section.en and section.es key order parity mismatch");
  }
  const normalizedSection = Object.create(null);
  for (const lang of ["en", "es"]) {
    const langSec = rawData.section[lang];
    assertExactGlossaryObjectKeys(langSec, UNIVERSE_GLOSSARY_SECTION_KEYS, `section.${lang}`);
    const normSec = Object.create(null);
    for (const key of UNIVERSE_GLOSSARY_SECTION_KEYS) {
      assertSafeGlossaryText(langSec[key], `section.${lang}.${key}`);
      normSec[key] = langSec[key];
    }
    if (!normSec.countTemplate.includes("{visible}") || !normSec.countTemplate.includes("{total}")) {
      throw new Error(`universe-glossary.json: section.${lang}.countTemplate must contain {visible} and {total}`);
    }
    if (
      !normSec.countFilteredTemplate.includes("{visible}") ||
      !normSec.countFilteredTemplate.includes("{total}") ||
      !normSec.countFilteredTemplate.includes("{category}")
    ) {
      throw new Error(
        `universe-glossary.json: section.${lang}.countFilteredTemplate must contain {visible}, {total}, and {category}`
      );
    }
    normalizedSection[lang] = normSec;
  }
  for (const field of UNIVERSE_GLOSSARY_SECTION_KEYS) {
    if (normalizedSection.en[field] === normalizedSection.es[field]) {
      throw new Error(
        `universe-glossary.json: section.en.${field} and section.es.${field} must not be identical (untranslated drift)`
      );
    }
  }

  if (!Array.isArray(rawData.categories) || rawData.categories.length < 2) {
    throw new Error("universe-glossary.json: categories must be a non-empty array with 'all' plus >= 1 category");
  }
  const seenCatIds = new Set();
  const normalizedCategories = [];
  const categoryMap = new Map();
  for (let i = 0; i < rawData.categories.length; i++) {
    const cat = rawData.categories[i];
    assertExactGlossaryObjectKeys(cat, ["id", "en", "es"], `categories[${i}]`);
    if (
      typeof cat.id !== "string" ||
      !BOOK_FAQ_ID_RE.test(cat.id) ||
      isForbiddenGlossaryKey(cat.id) ||
      BOOK_FAQ_VOLATILE_KEYS.has(cat.id)
    ) {
      throw new Error(`universe-glossary.json: categories[${i}].id invalid ("${cat.id}")`);
    }
    if (seenCatIds.has(cat.id)) {
      throw new Error(`universe-glossary.json: duplicate category id "${cat.id}"`);
    }
    seenCatIds.add(cat.id);
    assertSafeGlossaryText(cat.en, `categories[${i}].en`);
    assertSafeGlossaryText(cat.es, `categories[${i}].es`);
    if (cat.en === cat.es) {
      throw new Error(`universe-glossary.json: categories[${i}] ("${cat.id}") EN/ES labels must not be identical`);
    }
    const normCat = Object.assign(Object.create(null), { id: cat.id, en: cat.en, es: cat.es });
    normalizedCategories.push(normCat);
    categoryMap.set(cat.id, normCat);
  }
  if (normalizedCategories[0].id !== "all") {
    throw new Error('universe-glossary.json: categories[0].id must be "all"');
  }

  if (!Array.isArray(rawData.glossary) || rawData.glossary.length < 10 || rawData.glossary.length > 12) {
    throw new Error(
      `universe-glossary.json: glossary must contain 10-12 entries (got ${Array.isArray(rawData.glossary) ? rawData.glossary.length : typeof rawData.glossary})`
    );
  }
  const seenGlossaryIds = new Set();
  const seenTermsEn = new Set();
  const seenTermsEs = new Set();
  const usedCategories = new Set();
  const normalizedGlossary = [];
  for (let i = 0; i < rawData.glossary.length; i++) {
    const entry = rawData.glossary[i];
    assertExactGlossaryObjectKeys(entry, ["id", "category", "en", "es"], `glossary[${i}]`);
    if (
      typeof entry.id !== "string" ||
      !BOOK_FAQ_ID_RE.test(entry.id) ||
      isForbiddenGlossaryKey(entry.id) ||
      BOOK_FAQ_VOLATILE_KEYS.has(entry.id)
    ) {
      throw new Error(`universe-glossary.json: glossary[${i}].id invalid ("${entry.id}")`);
    }
    if (seenGlossaryIds.has(entry.id)) {
      throw new Error(`universe-glossary.json: duplicate glossary id "${entry.id}"`);
    }
    seenGlossaryIds.add(entry.id);
    if (
      typeof entry.category !== "string" ||
      entry.category === "all" ||
      isForbiddenGlossaryKey(entry.category) ||
      !categoryMap.has(entry.category)
    ) {
      throw new Error(`universe-glossary.json: glossary[${i}] ("${entry.id}") references invalid category "${entry.category}"`);
    }
    usedCategories.add(entry.category);

    const normEntry = Object.assign(Object.create(null), {
      id: entry.id,
      category: entry.category,
    });
    for (const lang of ["en", "es"]) {
      const blk = entry[lang];
      assertExactGlossaryObjectKeys(blk, ["term", "summary", "canon_ref"], `glossary[${i}].${lang}`);
      assertSafeGlossaryText(blk.term, `glossary[${i}].${lang}.term`);
      assertSafeGlossaryText(blk.summary, `glossary[${i}].${lang}.summary`);
      assertSafeGlossaryText(blk.canon_ref, `glossary[${i}].${lang}.canon_ref`);
      normEntry[lang] = Object.assign(Object.create(null), {
        term: blk.term,
        summary: blk.summary,
        canon_ref: blk.canon_ref,
      });
    }
    if (JSON.stringify(Object.keys(entry.en)) !== JSON.stringify(Object.keys(entry.es))) {
      throw new Error(`universe-glossary.json: glossary[${i}] ("${entry.id}") EN/ES field key order mismatch`);
    }
    const enTermKey = normEntry.en.term.toLowerCase();
    const esTermKey = normEntry.es.term.toLowerCase();
    if (seenTermsEn.has(enTermKey) || seenTermsEs.has(esTermKey)) {
      throw new Error(`universe-glossary.json: duplicate localized glossary term at "${entry.id}"`);
    }
    seenTermsEn.add(enTermKey);
    seenTermsEs.add(esTermKey);
    if (normEntry.en.summary === normEntry.es.summary) {
      throw new Error(`universe-glossary.json: glossary[${i}] ("${entry.id}") has identical EN/ES summary`);
    }
    if (normEntry.en.canon_ref === normEntry.es.canon_ref) {
      throw new Error(`universe-glossary.json: glossary[${i}] ("${entry.id}") has identical EN/ES canon_ref`);
    }
    normalizedGlossary.push(normEntry);
  }
  for (const cat of normalizedCategories) {
    if (cat.id !== "all" && !usedCategories.has(cat.id)) {
      throw new Error(`universe-glossary.json: category "${cat.id}" has zero matching glossary entries`);
    }
  }

  if (!Array.isArray(rawData.timeline) || rawData.timeline.length < 6 || rawData.timeline.length > 8) {
    throw new Error(
      `universe-glossary.json: timeline must contain 6-8 milestones (got ${Array.isArray(rawData.timeline) ? rawData.timeline.length : typeof rawData.timeline})`
    );
  }
  const seenTimelineIds = new Set();
  const seenTitlesEn = new Set();
  const seenTitlesEs = new Set();
  const seenEras = new Set();
  let lastEraIdx = -1;
  const normalizedTimeline = [];
  for (let i = 0; i < rawData.timeline.length; i++) {
    const step = rawData.timeline[i];
    assertExactGlossaryObjectKeys(step, ["id", "era", "en", "es"], `timeline[${i}]`);
    if (
      typeof step.id !== "string" ||
      !BOOK_FAQ_ID_RE.test(step.id) ||
      isForbiddenGlossaryKey(step.id) ||
      BOOK_FAQ_VOLATILE_KEYS.has(step.id)
    ) {
      throw new Error(`universe-glossary.json: timeline[${i}].id invalid ("${step.id}")`);
    }
    if (seenTimelineIds.has(step.id)) {
      throw new Error(`universe-glossary.json: duplicate timeline id "${step.id}"`);
    }
    seenTimelineIds.add(step.id);
    if (typeof step.era !== "string" || isForbiddenGlossaryKey(step.era) || !UNIVERSE_GLOSSARY_ALLOWED_ERAS.has(step.era)) {
      throw new Error(`universe-glossary.json: timeline[${i}] ("${step.id}") has invalid era "${step.era}"`);
    }
    const eraIdx = UNIVERSE_GLOSSARY_ERA_ORDER.indexOf(step.era);
    if (eraIdx < lastEraIdx) {
      throw new Error(
        `universe-glossary.json: timeline[${i}] ("${step.id}") era "${step.era}" is out of chronological order`
      );
    }
    lastEraIdx = eraIdx;
    seenEras.add(step.era);

    const normStep = Object.assign(Object.create(null), {
      id: step.id,
      era: step.era,
    });
    for (const lang of ["en", "es"]) {
      const blk = step[lang];
      assertExactGlossaryObjectKeys(blk, ["period", "title", "detail"], `timeline[${i}].${lang}`);
      assertSafeGlossaryText(blk.period, `timeline[${i}].${lang}.period`);
      assertSafeGlossaryText(blk.title, `timeline[${i}].${lang}.title`);
      assertSafeGlossaryText(blk.detail, `timeline[${i}].${lang}.detail`);
      normStep[lang] = Object.assign(Object.create(null), {
        period: blk.period,
        title: blk.title,
        detail: blk.detail,
      });
    }
    if (JSON.stringify(Object.keys(step.en)) !== JSON.stringify(Object.keys(step.es))) {
      throw new Error(`universe-glossary.json: timeline[${i}] ("${step.id}") EN/ES field key order mismatch`);
    }
    const enTitleKey = normStep.en.title.toLowerCase();
    const esTitleKey = normStep.es.title.toLowerCase();
    if (seenTitlesEn.has(enTitleKey) || seenTitlesEs.has(esTitleKey)) {
      throw new Error(`universe-glossary.json: duplicate localized timeline title at "${step.id}"`);
    }
    seenTitlesEn.add(enTitleKey);
    seenTitlesEs.add(esTitleKey);
    if (normStep.en.title === normStep.es.title) {
      throw new Error(`universe-glossary.json: timeline[${i}] ("${step.id}") has identical EN/ES title`);
    }
    if (normStep.en.detail === normStep.es.detail) {
      throw new Error(`universe-glossary.json: timeline[${i}] ("${step.id}") has identical EN/ES detail`);
    }
    normalizedTimeline.push(normStep);
  }
  for (const requiredEra of UNIVERSE_GLOSSARY_ERA_ORDER) {
    if (!seenEras.has(requiredEra)) {
      throw new Error(`universe-glossary.json: timeline missing canonical era "${requiredEra}"`);
    }
  }

  const normalized = Object.assign(Object.create(null), {
    schemaVersion: rawData.schemaVersion,
    canonVersion: rawData.canonVersion,
    section: normalizedSection,
    categories: normalizedCategories,
    glossary: normalizedGlossary,
    timeline: normalizedTimeline,
  });
  assertUniverseGlossaryCanonCompliance(normalized);
  return normalized;
}

function loadAndValidateUniverseGlossary(filePath) {
  if (!existsSync(filePath)) {
    throw new Error(`missing required glossary/timeline data source: ${filePath}`);
  }
  const parsed = parseUniverseGlossaryJsonSafe(readFileSync(filePath, "utf8"));
  return validateUniverseGlossaryData(parsed);
}

function escapeGlossaryHtml(text, lang) {
  const escaped = escapeHtml(text);
  if (lang === "es") {
    return escaped.replace(/Made with AI/g, '<span lang="en">Made with AI</span>');
  }
  return escaped;
}

function renderUniverseGlossaryTimelineSection(data, lang, options = {}) {
  if (!BOOK_FAQ_ALLOWED_LANGS.has(lang)) {
    throw new Error(`renderUniverseGlossaryTimelineSection: unsupported lang "${lang}"`);
  }
  if (
    !data ||
    typeof data !== "object" ||
    !data.section ||
    !Object.hasOwn(data.section, lang) ||
    !data.section[lang] ||
    typeof data.section[lang] !== "object" ||
    !Array.isArray(data.categories) ||
    data.categories.length < 2 ||
    !Array.isArray(data.glossary) ||
    !data.glossary.length ||
    !Array.isArray(data.timeline) ||
    !data.timeline.length
  ) {
    throw new Error(`renderUniverseGlossaryTimelineSection: malformed data for lang "${lang}"`);
  }

  const sec = data.section[lang];
  for (const secKey of UNIVERSE_GLOSSARY_SECTION_KEYS) {
    if (!Object.hasOwn(sec, secKey) || typeof sec[secKey] !== "string" || !sec[secKey].trim()) {
      throw new Error(`renderUniverseGlossaryTimelineSection: missing/empty section.${lang}.${secKey}`);
    }
  }

  const totalCount = data.glossary.length;
  const catLabelById = new Map();
  const catCountById = new Map();
  for (let i = 0; i < data.categories.length; i++) {
    const cat = data.categories[i];
    if (
      !cat ||
      typeof cat !== "object" ||
      typeof cat.id !== "string" ||
      !BOOK_FAQ_ID_RE.test(cat.id) ||
      isForbiddenGlossaryKey(cat.id)
    ) {
      throw new Error(`renderUniverseGlossaryTimelineSection: invalid category id at index ${i}`);
    }
    if (catLabelById.has(cat.id)) {
      throw new Error(`renderUniverseGlossaryTimelineSection: duplicate category id "${cat.id}"`);
    }
    if (!Object.hasOwn(cat, lang) || typeof cat[lang] !== "string" || !cat[lang].trim()) {
      throw new Error(`renderUniverseGlossaryTimelineSection: missing/empty label for category "${cat.id}" (${lang})`);
    }
    catLabelById.set(cat.id, cat[lang]);
    catCountById.set(cat.id, 0);
  }
  if (data.categories[0].id !== "all") {
    throw new Error('renderUniverseGlossaryTimelineSection: categories[0].id must be "all"');
  }
  catCountById.set("all", totalCount);

  const seenGlossaryIds = new Set();
  for (let i = 0; i < data.glossary.length; i++) {
    const entry = data.glossary[i];
    if (
      !entry ||
      typeof entry !== "object" ||
      typeof entry.id !== "string" ||
      !BOOK_FAQ_ID_RE.test(entry.id) ||
      isForbiddenGlossaryKey(entry.id)
    ) {
      throw new Error(`renderUniverseGlossaryTimelineSection: invalid glossary id at index ${i}`);
    }
    if (seenGlossaryIds.has(entry.id)) {
      throw new Error(`renderUniverseGlossaryTimelineSection: duplicate glossary id "${entry.id}"`);
    }
    seenGlossaryIds.add(entry.id);
    if (
      typeof entry.category !== "string" ||
      entry.category === "all" ||
      isForbiddenGlossaryKey(entry.category) ||
      !catCountById.has(entry.category)
    ) {
      throw new Error(`renderUniverseGlossaryTimelineSection: invalid category "${entry.category}" on "${entry.id}"`);
    }
    if (!Object.hasOwn(entry, lang) || !entry[lang] || typeof entry[lang] !== "object") {
      throw new Error(`renderUniverseGlossaryTimelineSection: missing "${lang}" entry for "${entry.id}"`);
    }
    for (const f of ["term", "summary", "canon_ref"]) {
      if (!Object.hasOwn(entry[lang], f) || typeof entry[lang][f] !== "string" || !entry[lang][f].trim()) {
        throw new Error(`renderUniverseGlossaryTimelineSection: missing/empty ${lang}.${f} on "${entry.id}"`);
      }
    }
    catCountById.set(entry.category, (catCountById.get(entry.category) || 0) + 1);
  }

  const seenTimelineIds = new Set();
  for (let i = 0; i < data.timeline.length; i++) {
    const step = data.timeline[i];
    if (
      !step ||
      typeof step !== "object" ||
      typeof step.id !== "string" ||
      !BOOK_FAQ_ID_RE.test(step.id) ||
      isForbiddenGlossaryKey(step.id)
    ) {
      throw new Error(`renderUniverseGlossaryTimelineSection: invalid timeline id at index ${i}`);
    }
    if (seenTimelineIds.has(step.id)) {
      throw new Error(`renderUniverseGlossaryTimelineSection: duplicate timeline id "${step.id}"`);
    }
    seenTimelineIds.add(step.id);
    if (typeof step.era !== "string" || isForbiddenGlossaryKey(step.era) || !UNIVERSE_GLOSSARY_ALLOWED_ERAS.has(step.era)) {
      throw new Error(`renderUniverseGlossaryTimelineSection: invalid era "${step.era}" on "${step.id}"`);
    }
    if (!Object.hasOwn(step, lang) || !step[lang] || typeof step[lang] !== "object") {
      throw new Error(`renderUniverseGlossaryTimelineSection: missing "${lang}" step for "${step.id}"`);
    }
    for (const f of ["period", "title", "detail"]) {
      if (!Object.hasOwn(step[lang], f) || typeof step[lang][f] !== "string" || !step[lang][f].trim()) {
        throw new Error(`renderUniverseGlossaryTimelineSection: missing/empty ${lang}.${f} on "${step.id}"`);
      }
    }
  }

  const filterButtonsHtml = data.categories
    .map((cat, idx) => {
      const escId = escapeHtml(cat.id);
      const escLabel = escapeHtml(cat[lang]);
      const isAll = idx === 0 && cat.id === "all";
      const activeCls = isAll ? " is-active" : "";
      const pressed = isAll ? "true" : "false";
      const count = catCountById.get(cat.id) || 0;
      return [
        `            <button type="button" class="glossary-filter-btn${activeCls}" data-glossary-filter="${escId}" data-glossary-filter-label="${escLabel}" aria-pressed="${pressed}" aria-controls="canon-glossary-list">`,
        `              ${escLabel} <span class="glossary-filter-count" aria-hidden="true">${count}</span>`,
        `            </button>`,
      ].join("\n");
    })
    .join("\n");

  const refPrefix = lang === "es" ? "Referencia:" : "Canon ref:";
  const glossaryEntriesHtml = data.glossary
    .map((entry) => {
      const escId = escapeHtml(entry.id);
      const escCat = escapeHtml(entry.category);
      const catLabel = catLabelById.get(entry.category) || entry.category;
      const item = entry[lang];
      return [
        `          <div class="glossary-entry" id="glossary-${escId}" data-glossary-id="${escId}" data-glossary-category="${escCat}">`,
        `            <dt class="glossary-term">`,
        `              <span class="glossary-term-name">${escapeGlossaryHtml(item.term, lang)}</span>`,
        `              <span class="glossary-category-badge" data-category-badge="${escCat}">${escapeHtml(catLabel)}</span>`,
        `            </dt>`,
        `            <dd class="glossary-summary">${escapeGlossaryHtml(item.summary, lang)}</dd>`,
        `            <dd class="glossary-ref"><span class="glossary-ref-label">${escapeHtml(refPrefix)}</span> ${escapeGlossaryHtml(item.canon_ref, lang)}</dd>`,
        `          </div>`,
      ].join("\n");
    })
    .join("\n");

  const timelineItemsHtml = data.timeline
    .map((step) => {
      const escId = escapeHtml(step.id);
      const escEra = escapeHtml(step.era);
      const eraBadge = Object.hasOwn(UNIVERSE_GLOSSARY_ERA_LABELS, step.era)
        ? UNIVERSE_GLOSSARY_ERA_LABELS[step.era][lang]
        : step.era;
      const item = step[lang];
      return [
        `          <li class="timeline-milestone" id="timeline-${escId}" data-timeline-id="${escId}" data-timeline-era="${escEra}">`,
        `            <div class="timeline-milestone-meta">`,
        `              <time class="timeline-period">${escapeGlossaryHtml(item.period, lang)}</time>`,
        `              <span class="timeline-era-badge" data-era-badge="${escEra}">${escapeHtml(eraBadge)}</span>`,
        `            </div>`,
        `            <h4 class="timeline-title">${escapeGlossaryHtml(item.title, lang)}</h4>`,
        `            <p class="timeline-detail">${escapeGlossaryHtml(item.detail, lang)}</p>`,
        `          </li>`,
      ].join("\n");
    })
    .join("\n");

  const initialCountRaw = sec.countTemplate
    .replace(/\{visible\}/g, () => String(totalCount))
    .replace(/\{total\}/g, () => String(totalCount));
  const initialCountText = /\.$/.test(initialCountRaw) ? initialCountRaw : `${initialCountRaw}.`;
  const bandClass = options.band ? " band" : "";

  return [
    `<section class="section${bandClass} universe-glossary-section" id="canon-glossary-timeline" aria-labelledby="canon-glossary-timeline-heading" data-universe-glossary-timeline="v7.1" data-glossary-lang="${escapeHtml(lang)}" data-count-template="${escapeHtml(sec.countTemplate)}" data-count-filtered-template="${escapeHtml(sec.countFilteredTemplate)}" data-empty-message="${escapeHtml(sec.emptyMessage)}">`,
    `  <div class="wrap">`,
    `    <div class="glossary-section-head">`,
    `      <p class="kicker">${escapeGlossaryHtml(sec.kicker, lang)}</p>`,
    `      <h2 id="canon-glossary-timeline-heading">${escapeGlossaryHtml(sec.heading, lang)}</h2>`,
    `      <p class="lead">${escapeGlossaryHtml(sec.lead, lang)}</p>`,
    `    </div>`,
    `    <div class="glossary-timeline-layout">`,
    `      <div class="glossary-panel" role="region" aria-labelledby="canon-glossary-heading">`,
    `        <div class="glossary-panel-head">`,
    `          <h3 id="canon-glossary-heading">${escapeGlossaryHtml(sec.glossaryHeading, lang)}</h3>`,
    `          <p class="muted">${escapeGlossaryHtml(sec.glossaryLead, lang)}</p>`,
    `        </div>`,
    `        <div class="glossary-filter-controls">`,
    `          <span class="glossary-filter-label" id="glossary-filter-label">${escapeHtml(sec.filterLabel)}</span>`,
    `          <div class="glossary-filter-bar" role="group" aria-labelledby="glossary-filter-label" data-glossary-filter-bar>`,
    filterButtonsHtml,
    `          </div>`,
    `          <p class="glossary-status" role="status" aria-live="polite" aria-atomic="true" data-glossary-count>${escapeHtml(initialCountText)}</p>`,
    `        </div>`,
    `        <dl class="glossary-list" id="canon-glossary-list" data-glossary-list>`,
    glossaryEntriesHtml,
    `        </dl>`,
    `        <p class="glossary-empty card" data-glossary-empty hidden>${escapeHtml(sec.emptyMessage)}</p>`,
    `      </div>`,
    `      <div class="timeline-panel" role="region" aria-labelledby="canon-timeline-heading">`,
    `        <div class="timeline-panel-head">`,
    `          <h3 id="canon-timeline-heading">${escapeGlossaryHtml(sec.timelineHeading, lang)}</h3>`,
    `          <p class="muted">${escapeGlossaryHtml(sec.timelineLead, lang)}</p>`,
    `        </div>`,
    `        <ol class="universe-timeline" id="canon-universe-timeline" data-universe-timeline>`,
    timelineItemsHtml,
    `        </ol>`,
    `      </div>`,
    `    </div>`,
    `    <div class="brand-sep-inline glossary-craft-note">`,
    `      <p style="margin:0">${escapeGlossaryHtml(sec.craftDisclosure, lang)}</p>`,
    `    </div>`,
    `  </div>`,
    `</section>`,
  ].join("\n");
}

function extractUniverseGlossaryTimeline(html) {
  const secMatches = [
    ...String(html).matchAll(/<section\b[^>]*\bid="canon-glossary-timeline"[^>]*>([\s\S]*?)<\/section>/g),
  ];
  if (secMatches.length !== 1) {
    throw new Error(
      `extractUniverseGlossaryTimeline: expected exactly 1 <section id="canon-glossary-timeline"> (found ${secMatches.length})`
    );
  }
  const sectionHtml = secMatches[0][1];
  if (/<script\b/i.test(sectionHtml)) {
    throw new Error("extractUniverseGlossaryTimeline: inline <script> tag forbidden inside glossary/timeline section");
  }
  if (/\son[a-z]+\s*=/i.test(sectionHtml)) {
    throw new Error("extractUniverseGlossaryTimeline: inline event handler attribute forbidden inside glossary/timeline section");
  }

  const filterButtons = [];
  const btnRe = /<button\b([^>]*data-glossary-filter="([^"]+)"[^>]*)>([\s\S]*?)<\/button>/g;
  let bm;
  while ((bm = btnRe.exec(sectionHtml))) {
    const attrs = bm[1];
    const filterId = bm[2];
    const countMatch = bm[3].match(/<span\s+class="glossary-filter-count"[^>]*>(\d+)<\/span>/);
    if (!BOOK_FAQ_ID_RE.test(filterId) || isForbiddenGlossaryKey(filterId)) {
      throw new Error(`extractUniverseGlossaryTimeline: invalid filter button id "${filterId}"`);
    }
    if (!/\btype="button"/.test(attrs) || !/\baria-controls="canon-glossary-list"/.test(attrs)) {
      throw new Error(`extractUniverseGlossaryTimeline: filter button "${filterId}" missing type="button" or aria-controls`);
    }
    filterButtons.push({
      id: filterId,
      pressed: (attrs.match(/\baria-pressed="([^"]+)"/) || [])[1] || "",
      count: countMatch ? Number(countMatch[1]) : -1,
    });
  }

  const glossaryEntries = [];
  const entryRe = /<div\b([^>]*data-glossary-id="([^"]+)"[^>]*)>/g;
  let em;
  while ((em = entryRe.exec(sectionHtml))) {
    const attrs = em[1];
    const gid = em[2];
    const domId = (attrs.match(/\bid="([^"]+)"/) || [])[1] || "";
    const cat = (attrs.match(/\bdata-glossary-category="([^"]+)"/) || [])[1] || "";
    if (!BOOK_FAQ_ID_RE.test(gid) || isForbiddenGlossaryKey(gid) || domId !== `glossary-${gid}`) {
      throw new Error(`extractUniverseGlossaryTimeline: glossary DOM id mismatch (id="${domId}", data-glossary-id="${gid}")`);
    }
    if (!BOOK_FAQ_ID_RE.test(cat) || isForbiddenGlossaryKey(cat)) {
      throw new Error(`extractUniverseGlossaryTimeline: invalid data-glossary-category "${cat}" on "${gid}"`);
    }
    if (/\bhidden(?:\s|=|$)/i.test(attrs)) {
      throw new Error(`extractUniverseGlossaryTimeline: glossary entry "${gid}" must not be hidden in static HTML`);
    }
    glossaryEntries.push({ id: gid, category: cat });
  }

  const timelineItems = [];
  const tlRe = /<li\b([^>]*data-timeline-id="([^"]+)"[^>]*)>/g;
  let tm;
  while ((tm = tlRe.exec(sectionHtml))) {
    const attrs = tm[1];
    const tid = tm[2];
    const domId = (attrs.match(/\bid="([^"]+)"/) || [])[1] || "";
    const era = (attrs.match(/\bdata-timeline-era="([^"]+)"/) || [])[1] || "";
    if (!BOOK_FAQ_ID_RE.test(tid) || isForbiddenGlossaryKey(tid) || domId !== `timeline-${tid}`) {
      throw new Error(`extractUniverseGlossaryTimeline: timeline DOM id mismatch (id="${domId}", data-timeline-id="${tid}")`);
    }
    if (!UNIVERSE_GLOSSARY_ALLOWED_ERAS.has(era)) {
      throw new Error(`extractUniverseGlossaryTimeline: invalid data-timeline-era "${era}" on "${tid}"`);
    }
    if (/\bhidden(?:\s|=|$)/i.test(attrs)) {
      throw new Error(`extractUniverseGlossaryTimeline: timeline item "${tid}" must not be hidden in static HTML`);
    }
    timelineItems.push({ id: tid, era });
  }

  return {
    filterButtons,
    glossaryEntries,
    timelineItems,
    plainText: plainText(sectionHtml),
  };
}

function prerenderUniverseGlossaryTimeline(body, data, lang, slug) {
  const token = lang === "es" ? "UNIVERSE_GLOSSARY_TIMELINE_ES" : "UNIVERSE_GLOSSARY_TIMELINE_EN";
  const otherToken = lang === "es" ? "UNIVERSE_GLOSSARY_TIMELINE_EN" : "UNIVERSE_GLOSSARY_TIMELINE_ES";
  const tokenCount = (body.match(new RegExp(`\\{\\{${token}\\}\\}`, "g")) || []).length;
  const otherCount = (body.match(new RegExp(`\\{\\{${otherToken}\\}\\}`, "g")) || []).length;
  if (tokenCount !== 1 || otherCount !== 0) {
    throw new Error(
      `${slug}: expected exactly 1 {{${token}}} and 0 {{${otherToken}}} placeholder (found ${tokenCount}, ${otherCount})`
    );
  }
  const rendered = renderUniverseGlossaryTimelineSection(data, lang, { band: lang === "es" });
  return fill(body, { [token]: rendered });
}

// ---- JSON-LD structured data (schema.org) ----
// Generated from the same page source as the visible HTML so the markup can never
// drift from what visitors read (search engines require FAQ answers to be visible).

const SITE_ID = `${ORIGIN}/#website`;
const ORG_ID = `${ORIGIN}/#organization`;

function extractFaqs(body) {
  const faqs = [];
  const re = /<details[^>]*class="faq-item"[^>]*>\s*<summary>([\s\S]*?)<\/summary>([\s\S]*?)<\/details>/g;
  let m;
  while ((m = re.exec(body))) {
    const q = plainText(m[1]);
    const a = plainText(m[2]);
    if (q && a) faqs.push({ q, a });
  }
  return faqs;
}

function buildJsonLd(slug, canonical, meta, body) {
  if (slug === "404") return "";
  const pageLang = meta.lang || "en";
  const graph = [
    {
      "@type": "WebPage",
      "@id": `${canonical}#webpage`,
      url: canonical,
      name: meta.title,
      description: meta.description,
      inLanguage: pageLang,
      isPartOf: { "@id": SITE_ID },
    },
  ];
  if (slug === "es/book") {
    graph.push({
      "@type": "Book",
      "@id": `${canonical}#book`,
      url: canonical,
      name: "Las Guerras Neuronales: Código Fracturado",
      alternateName: "Código Fracturado",
      author: { "@type": "Person", name: "Nico Pez", url: "https://x.com/nicopez" },
      publisher: { "@id": ORG_ID },
      isPartOf: { "@type": "BookSeries", name: "Las Guerras Neuronales", position: 1, url: `${ORIGIN}/about.html#books` },
      position: 1,
      bookEdition: "Edición Oficial (v7.1)",
      bookFormat: "https://schema.org/EBook",
      inLanguage: "es",
      genre: ["Ciencia Ficción", "Biopunk", "Techno-Thriller"],
      image: `${ORIGIN}/assets/img/cover-fractured-code.webp`,
      description: meta.description,
    });
  }
  if (slug === "index") {
    graph.push({
      "@type": "WebSite",
      "@id": SITE_ID,
      url: `${ORIGIN}/`,
      name: "GoalWorld",
      description: meta.description,
      inLanguage: "en",
      publisher: { "@id": ORG_ID },
    });
    graph.push({
      "@type": "Organization",
      "@id": ORG_ID,
      name: "GoalWorld",
      url: `${ORIGIN}/`,
      logo: { "@type": "ImageObject", url: `${ORIGIN}/assets/img/icon-512.png` },
      sameAs: ["https://x.com/nicopez", "https://github.com/TheNeuralWars/GoalChain"],
    });
  }
  if (slug === "press") {
    const AUTHOR_ID = `${ORIGIN}/press.html#author`;
    const BOOK_ID = `${ORIGIN}/book.html#book`;
    graph.push({
      "@type": "Organization",
      "@id": ORG_ID,
      name: "GoalWorld",
      url: `${ORIGIN}/`,
      email: "nico@goalworld.fun",
      description: "Independent story and cinema studio publishing The Neural Wars saga and companion visual film drafts.",
      logo: { "@type": "ImageObject", url: `${ORIGIN}/assets/img/icon-512.png` },
      sameAs: ["https://x.com/nicopez"],
    });
    graph.push({
      "@type": "Person",
      "@id": AUTHOR_ID,
      name: "Nico Pez",
      url: "https://x.com/nicopez",
      sameAs: ["https://x.com/nicopez"],
      jobTitle: "Author & Director",
      worksFor: { "@id": ORG_ID },
    });
    graph.push({
      "@type": "Book",
      "@id": BOOK_ID,
      url: `${ORIGIN}/book.html`,
      name: "The Neural Wars: Fractured Code",
      alternateName: "Fractured Code",
      author: { "@id": AUTHOR_ID },
      publisher: { "@id": ORG_ID },
      isPartOf: { "@type": "BookSeries", name: "The Neural Wars", position: 1 },
      position: 1,
      bookEdition: "Official Edition (v7.1)",
      bookFormat: "https://schema.org/EBook",
      inLanguage: "en",
      genre: ["Science Fiction", "Biopunk", "Techno-Thriller"],
      image: `${ORIGIN}/assets/img/cover-fractured-code.webp`,
      description: "Book 1 of The Neural Wars by Nico Pez. Official v7.1 edition, 15 chapters plus epilogue, set in 2148 Neo-Citania. Releasing 2027 ($0.99 launch week / $3.99 regular).",
    });
  }
  if (slug === "reader") {
    graph.push({
      "@type": "Book",
      "@id": `${ORIGIN}/book.html#book`,
      url: `${ORIGIN}/book.html`,
      name: "The Neural Wars: Fractured Code",
      alternateName: "Fractured Code",
      author: { "@type": "Person", name: "Nico Pez", url: "https://x.com/nicopez" },
      publisher: { "@id": ORG_ID },
      bookEdition: "Official Edition (v7.1)",
      inLanguage: "en",
      genre: ["Science Fiction", "Biopunk", "Techno-Thriller"],
      image: `${ORIGIN}/assets/img/cover-fractured-code.webp`,
    });
    graph.push({
      "@type": "Chapter",
      "@id": `${canonical}#chapter-1`,
      name: "Chapter 1: Threshold",
      position: 1,
      isAccessibleForFree: true,
      inLanguage: "en",
      isPartOf: { "@id": `${ORIGIN}/book.html#book` },
      author: { "@type": "Person", name: "Nico Pez", url: "https://x.com/nicopez" },
    });
  }
  if (slug === "dossier") {
    graph.push({
      "@type": "CollectionPage",
      "@id": `${canonical}#collection`,
      url: canonical,
      name: "Fractured Code — Character & World Dossier",
      description: meta.description,
      inLanguage: "en",
      isPartOf: { "@id": SITE_ID },
      about: {
        "@type": "Book",
        "@id": `${ORIGIN}/book.html#book`,
        name: "The Neural Wars: Fractured Code",
      },
    });
  }
  if (slug === "faq") {
    const faqs = extractFaqs(body);
    if (!faqs.length) throw new Error("faq page: no faq-item blocks found for FAQPage schema");
    graph.push({
      "@type": "FAQPage",
      "@id": `${canonical}#faqpage`,
      mainEntity: faqs.map((f) => ({
        "@type": "Question",
        name: f.q,
        acceptedAnswer: { "@type": "Answer", text: f.a },
      })),
    });
  }
  if (slug === "universe") {
    graph.push({
      "@type": "CollectionPage",
      "@id": `${canonical}#collection`,
      url: canonical,
      name: "The Neural Wars Universe · Canonical Atlas v7.1",
      description: meta.description,
      inLanguage: "en",
      isPartOf: { "@id": SITE_ID },
      about: { "@id": `${canonical}#series` },
    });
    graph.push({
      "@type": "BookSeries",
      "@id": `${canonical}#series`,
      url: canonical,
      name: "The Neural Wars",
      author: { "@type": "Person", name: "Nico Pez", url: "https://x.com/nicopez" },
      publisher: { "@id": ORG_ID },
      inLanguage: "en",
      genre: ["Science Fiction", "Biopunk", "Techno-Thriller"],
      description: meta.description,
    });
  }
  if (slug === "es/universe") {
    graph.push({
      "@type": "CollectionPage",
      "@id": `${canonical}#collection`,
      url: canonical,
      name: "Universo: Las Guerras Neuronales · Atlas Canónico v7.1",
      description: meta.description,
      inLanguage: "es",
      isPartOf: { "@id": SITE_ID },
      about: {
        "@type": "BookSeries",
        "@id": `${canonical}#series`,
        url: canonical,
        name: "Las Guerras Neuronales",
        description: meta.description,
        author: { "@type": "Person", name: "Nico Pez", url: "https://x.com/nicopez" },
        publisher: { "@id": ORG_ID },
        inLanguage: "es",
        genre: ["Ciencia Ficción", "Biopunk", "Techno-Thriller"],
      },
    });
  }
  // Escape HTML/script-breaking characters so the payload can never terminate <script> early.
  return safeJsonForScript({ "@context": "https://schema.org", "@graph": graph });
}

// ---- Bilingual EN/ES Spoiler-Free 15-Chapter + Epilogue Companion Index (/book & /es/book) ----
const CHAPTER_GUIDE_SECTION_KEYS = [
  "kicker",
  "badge",
  "heading",
  "lead",
  "filterLabel",
  "bookmarksOnlyLabel",
  "clearBookmarksLabel",
  "bookmarkAddLabel",
  "bookmarkSavedLabel",
  "bookmarkAriaAdd",
  "bookmarkAriaRemove",
  "countTemplate",
  "countFilteredTemplate",
  "countBookmarkedOnlyTemplate",
  "emptyMessage",
  "clearedMessage",
  "craftDisclosure",
];

const CHAPTER_GUIDE_ENTRY_LANG_KEYS = [
  "label",
  "title",
  "spoiler_free_hook",
  "focus_tags",
];

const CHAPTER_GUIDE_HTML_SYNTAX_RE =
  /[<>]|<!--|-->|javascript:|vbscript:|data\s*:\s*text\/html|\bon[a-z]+\s*=/i;

const CHAPTER_GUIDE_EXTRA_SPOILER_RULES = [
  { code: "spoiler-architect-ally", re: /Architect[^.!?\n]{0,80}(?:converted\s+ally|parasite\s+to\s+facilitator|quiet\s+bridge)/i },
  { code: "spoiler-architect-ally-es", re: /Arquitecto[^.!?\n]{0,80}(?:aliado\s+convertido|puente\s+silencioso|parasito\s+a\s+facilitador)/i },
  { code: "spoiler-spire-petals", re: /emitter\s+petals\s+stood\s+wide\s+open|petalos\s+emisores[^.!?\n]{0,40}abiertos/i },
  { code: "spoiler-martin-cage", re: /Martin\s+Catalano[^.!?\n]{0,80}(?:cage|harness|spine|jaula|arnes|columna)/i },
  {
    code: "canon-kora-not-partner",
    re: /\bKora(?:\s+Vega)?\b[^.!?\n]{0,80}\b(?:not|never|no\s+longer|no\s+es|nunca\s+(?:fue|es))\b[^.!?\n]{0,40}\b(?:partner|pareja)\b/i,
  },
];

function assertExactChapterGuideKeys(obj, expectedKeys, pathLabel) {
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) {
    throw new Error(`chapter-guide.json: ${pathLabel} must be a plain JSON object`);
  }
  const expectedSet = new Set(expectedKeys);
  for (const key of Object.keys(obj)) {
    if (isForbiddenGlossaryKey(key)) {
      throw new Error(`chapter-guide.json: ${pathLabel} contains forbidden prototype key "${key}"`);
    }
    if (BOOK_FAQ_VOLATILE_KEYS.has(key)) {
      throw new Error(`chapter-guide.json: ${pathLabel} contains forbidden volatile timestamp key "${key}"`);
    }
    if (!expectedSet.has(key)) {
      throw new Error(`chapter-guide.json: ${pathLabel} contains stray/unknown field "${key}"`);
    }
  }
  for (const reqKey of expectedKeys) {
    if (!Object.prototype.hasOwnProperty.call(obj, reqKey)) {
      throw new Error(`chapter-guide.json: ${pathLabel} missing required field "${reqKey}"`);
    }
  }
}

function assertSafeChapterGuideText(text, fieldPath) {
  if (typeof text !== "string" || !text.trim()) {
    throw new Error(`chapter-guide.json: ${fieldPath} must be a non-empty string`);
  }
  if (text !== text.trim()) {
    throw new Error(`chapter-guide.json: ${fieldPath} has leading or trailing whitespace`);
  }
  if (/\s{2,}/.test(text)) {
    throw new Error(`chapter-guide.json: ${fieldPath} contains consecutive whitespace`);
  }
  if (BOOK_FAQ_TEMPLATE_TOKEN_RE.test(text)) {
    throw new Error(`chapter-guide.json: ${fieldPath} contains forbidden template placeholder syntax`);
  }
  if (BOOK_FAQ_FORBIDDEN_CHARS_RE.test(text)) {
    throw new Error(
      `chapter-guide.json: ${fieldPath} contains forbidden control, invisible, bidi, fullwidth, or homoglyph characters`
    );
  }
  if (UNIVERSE_GLOSSARY_HTML_SYNTAX_RE.test(text) || CHAPTER_GUIDE_HTML_SYNTAX_RE.test(text)) {
    throw new Error(`chapter-guide.json: ${fieldPath} contains forbidden script/HTML/event syntax`);
  }
}

function assertChapterGuideTextClean(text, fieldPath) {
  const folded = foldCanonPolicyText(text);
  for (const { code, re } of BOOK_FAQ_FORBIDDEN_POLICY_RULES) {
    const m = text.match(re) || folded.match(re);
    if (m) {
      throw new Error(`chapter-guide.json: ${fieldPath} violates Canon v7.1 policy [${code}] (${m[0]})`);
    }
  }
  for (const { code, re } of UNIVERSE_GLOSSARY_EXTRA_FORBIDDEN_RULES) {
    const m = text.match(re) || folded.match(re);
    if (m) {
      throw new Error(`chapter-guide.json: ${fieldPath} violates Canon v7.1 policy [${code}] (${m[0]})`);
    }
  }
  for (const { code, re } of CHAPTER_GUIDE_EXTRA_SPOILER_RULES) {
    const m = text.match(re) || folded.match(re);
    if (m) {
      throw new Error(`chapter-guide.json: ${fieldPath} violates spoiler-free policy [${code}] (${m[0]})`);
    }
  }
  const strippedNegatedSynthetic = folded
    .replace(/\b(?:zero|no|without)\s+synthetic\s+narrat(?:or|ion)\b/gi, "")
    .replace(/\bsin\s+narracion\s+sintetica\b/gi, "");
  const synthMatch = strippedNegatedSynthetic.match(/\bsynthetic\s+narrat(?:or|ion)\b|\bnarracion\s+sintetica\b/i);
  if (synthMatch) {
    throw new Error(
      `chapter-guide.json: ${fieldPath} violates Canon v7.1 policy [policy-synthetic-narration] (${synthMatch[0]})`
    );
  }
}

function parseChapterGuideJsonSafe(rawText) {
  if (typeof rawText !== "string" || !rawText.trim()) {
    throw new Error("chapter-guide.json: source JSON must be a non-empty string");
  }
  return JSON.parse(rawText, (key, value) => {
    if (key && isForbiddenGlossaryKey(key)) {
      throw new Error(`chapter-guide.json: forbidden prototype key "${key}"`);
    }
    if (value && typeof value === "object" && !Array.isArray(value)) {
      const safeObj = Object.create(null);
      for (const k of Object.keys(value)) {
        if (isForbiddenGlossaryKey(k)) {
          throw new Error(`chapter-guide.json: forbidden prototype key "${k}"`);
        }
        safeObj[k] = value[k];
      }
      return safeObj;
    }
    return value;
  });
}

function assertChapterGuideCanonCompliance(data) {
  const corpora = { en: [], es: [] };
  for (const lang of ["en", "es"]) {
    const sec = data.section[lang];
    for (const key of CHAPTER_GUIDE_SECTION_KEYS) {
      assertChapterGuideTextClean(sec[key], `section.${lang}.${key}`);
      corpora[lang].push(sec[key]);
    }
  }
  for (let i = 0; i < data.acts.length; i++) {
    const act = data.acts[i];
    assertChapterGuideTextClean(act.en, `acts[${i}].en`);
    assertChapterGuideTextClean(act.es, `acts[${i}].es`);
    corpora.en.push(act.en);
    corpora.es.push(act.es);
  }
  for (let i = 0; i < data.entries.length; i++) {
    const entry = data.entries[i];
    for (const lang of ["en", "es"]) {
      const blk = entry[lang];
      for (const f of ["label", "title", "spoiler_free_hook"]) {
        assertChapterGuideTextClean(blk[f], `entries[${i}].${lang}.${f}`);
        corpora[lang].push(blk[f]);
      }
      for (let t = 0; t < blk.focus_tags.length; t++) {
        assertChapterGuideTextClean(blk.focus_tags[t], `entries[${i}].${lang}.focus_tags[${t}]`);
        corpora[lang].push(blk.focus_tags[t]);
      }
    }
  }

  const enBlob = corpora.en.join("\n");
  const esBlob = corpora.es.join("\n");

  const requiredEnMarkers = [
    "15 chapters + epilogue",
    "2027",
    "$0.99",
    "$3.99",
    "Neo-Citania",
    "Mileo Chen",
    "Kora Vega",
    "Sierra Catalano",
    "Darius Thorne",
    "Owen Roth",
    "Emma Lockhart",
    "Protocol 23-R",
    "432 Hz",
    "528 Hz",
    "Made with AI",
    "Nico Pez",
  ];
  for (const marker of requiredEnMarkers) {
    if (!enBlob.includes(marker)) {
      throw new Error(`chapter-guide.json: EN data missing required Canon v7.1 marker "${marker}"`);
    }
  }
  if (
    !/Kora\s+Vega(?!(?:[^.!?\n]{0,60}\b(?:not|never|no\s+longer)\b[^.!?\n]{0,30}\bpartner\b))[^.!?\n]{0,140}\bpartner\b|\bpartner\b[^.!?\n]{0,140}Kora\s+Vega/.test(
      enBlob
    )
  ) {
    throw new Error("chapter-guide.json: EN data must explicitly affirm Kora Vega as Mileo Chen's partner");
  }
  if (!/\b(?:zero|no)\s+synthetic\s+narration\b/i.test(enBlob)) {
    throw new Error("chapter-guide.json: EN data must explicitly affirm zero synthetic narration");
  }
  if (!/\bcaptions(?:[-\s]only)?\b/i.test(enBlob) || !/\bhuman\s+voice\b/i.test(enBlob)) {
    throw new Error("chapter-guide.json: EN data must explicitly affirm captions-only and Nico's human voice policy");
  }

  const requiredEsMarkers = [
    "15 capítulos + epílogo",
    "2027",
    "$0.99",
    "$3.99",
    "Neo-Citania",
    "Mileo Chen",
    "Kora Vega",
    "Sierra Catalano",
    "Darius Thorne",
    "Owen Roth",
    "Emma Lockhart",
    "Protocolo 23-R",
    "432 Hz",
    "528 Hz",
    "Made with AI",
    "Nico Pez",
  ];
  for (const marker of requiredEsMarkers) {
    if (!esBlob.includes(marker)) {
      throw new Error(`chapter-guide.json: ES data missing required Canon v7.1 marker "${marker}"`);
    }
  }
  if (
    !/Kora\s+Vega(?!(?:[^.!?\n]{0,60}\b(?:no\s+es|nunca)\b[^.!?\n]{0,30}\bpareja\b))[^.!?\n]{0,140}\bpareja\b|\bpareja\b[^.!?\n]{0,140}Kora\s+Vega/.test(
      esBlob
    )
  ) {
    throw new Error("chapter-guide.json: ES data must explicitly affirm Kora Vega as Mileo Chen's pareja");
  }
  if (!/\bsin\s+narraci[oó]n\s+sint[eé]tica\b/i.test(esBlob)) {
    throw new Error("chapter-guide.json: ES data must explicitly affirm sin narración sintética");
  }
  if (!/\bsubt[ií]tulos\b/i.test(esBlob) || !/\bvoz\s+humana\b/i.test(esBlob)) {
    throw new Error("chapter-guide.json: ES data must explicitly affirm subtítulos and voz humana policy");
  }
}

function validateChapterGuideData(rawData) {
  assertExactChapterGuideKeys(
    rawData,
    ["schemaVersion", "canonVersion", "edition", "structure", "section", "acts", "entries"],
    "root"
  );
  if (rawData.schemaVersion !== "1.0.0") {
    throw new Error(`chapter-guide.json: unsupported schemaVersion "${rawData.schemaVersion}" (expected "1.0.0")`);
  }
  if (typeof rawData.canonVersion !== "string" || rawData.canonVersion !== "7.1") {
    throw new Error(`chapter-guide.json: expected string canonVersion "7.1"`);
  }
  if (rawData.edition !== "Official v7.1") {
    throw new Error(`chapter-guide.json: expected edition "Official v7.1" (got "${rawData.edition}")`);
  }

  assertExactChapterGuideKeys(rawData.structure, ["chapters", "epilogue", "total_entries"], "structure");
  if (
    rawData.structure.chapters !== 15 ||
    rawData.structure.epilogue !== true ||
    rawData.structure.total_entries !== 16
  ) {
    throw new Error("chapter-guide.json: structure must be { chapters: 15, epilogue: true, total_entries: 16 }");
  }

  assertExactChapterGuideKeys(rawData.section, ["en", "es"], "section");
  const sectionEnKeys = Object.keys(rawData.section.en);
  const sectionEsKeys = Object.keys(rawData.section.es);
  if (
    JSON.stringify(sectionEnKeys) !== JSON.stringify(CHAPTER_GUIDE_SECTION_KEYS) ||
    JSON.stringify(sectionEnKeys) !== JSON.stringify(sectionEsKeys)
  ) {
    throw new Error("chapter-guide.json: section.en and section.es key order parity mismatch");
  }
  const normalizedSection = Object.create(null);
  for (const lang of ["en", "es"]) {
    const langSec = rawData.section[lang];
    assertExactChapterGuideKeys(langSec, CHAPTER_GUIDE_SECTION_KEYS, `section.${lang}`);
    const normSec = Object.create(null);
    for (const key of CHAPTER_GUIDE_SECTION_KEYS) {
      assertSafeChapterGuideText(langSec[key], `section.${lang}.${key}`);
      normSec[key] = langSec[key];
    }
    if (
      !normSec.countTemplate.includes("{visible}") ||
      !normSec.countTemplate.includes("{total}") ||
      !normSec.countTemplate.includes("{bookmarked}")
    ) {
      throw new Error(`chapter-guide.json: section.${lang}.countTemplate missing {visible}/{total}/{bookmarked}`);
    }
    if (
      !normSec.countFilteredTemplate.includes("{visible}") ||
      !normSec.countFilteredTemplate.includes("{total}") ||
      !normSec.countFilteredTemplate.includes("{act}") ||
      !normSec.countFilteredTemplate.includes("{bookmarked}")
    ) {
      throw new Error(
        `chapter-guide.json: section.${lang}.countFilteredTemplate missing {visible}/{total}/{act}/{bookmarked}`
      );
    }
    if (
      !normSec.countBookmarkedOnlyTemplate.includes("{visible}") ||
      !normSec.countBookmarkedOnlyTemplate.includes("{total}") ||
      !normSec.countBookmarkedOnlyTemplate.includes("{act}") ||
      !normSec.countBookmarkedOnlyTemplate.includes("{bookmarked}")
    ) {
      throw new Error(
        `chapter-guide.json: section.${lang}.countBookmarkedOnlyTemplate missing {visible}/{total}/{act}/{bookmarked}`
      );
    }
    for (const ariaKey of ["bookmarkAriaAdd", "bookmarkAriaRemove"]) {
      if (!normSec[ariaKey].includes("{label}") || !normSec[ariaKey].includes("{title}")) {
        throw new Error(`chapter-guide.json: section.${lang}.${ariaKey} missing {label} or {title}`);
      }
    }
    normalizedSection[lang] = normSec;
  }
  for (const field of CHAPTER_GUIDE_SECTION_KEYS) {
    if (normalizedSection.en[field] === normalizedSection.es[field]) {
      throw new Error(
        `chapter-guide.json: section.en.${field} and section.es.${field} must not be identical (untranslated drift)`
      );
    }
  }

  if (!Array.isArray(rawData.acts) || rawData.acts.length < 3) {
    throw new Error("chapter-guide.json: acts must contain 'all', >= 1 story act, and 'epilogue'");
  }
  const seenActIds = new Set();
  const normalizedActs = [];
  const actOrderIndex = new Map();
  for (let i = 0; i < rawData.acts.length; i++) {
    const act = rawData.acts[i];
    assertExactChapterGuideKeys(act, ["id", "en", "es"], `acts[${i}]`);
    if (JSON.stringify(Object.keys(act)) !== JSON.stringify(["id", "en", "es"])) {
      throw new Error(`chapter-guide.json: acts[${i}] key order must be ["id", "en", "es"]`);
    }
    if (
      typeof act.id !== "string" ||
      !BOOK_FAQ_ID_RE.test(act.id) ||
      isForbiddenGlossaryKey(act.id) ||
      BOOK_FAQ_VOLATILE_KEYS.has(act.id)
    ) {
      throw new Error(`chapter-guide.json: acts[${i}].id invalid ("${act.id}")`);
    }
    if (seenActIds.has(act.id)) {
      throw new Error(`chapter-guide.json: duplicate act id "${act.id}"`);
    }
    seenActIds.add(act.id);
    assertSafeChapterGuideText(act.en, `acts[${i}].en`);
    assertSafeChapterGuideText(act.es, `acts[${i}].es`);
    if (act.en === act.es) {
      throw new Error(`chapter-guide.json: acts[${i}] ("${act.id}") EN/ES labels must not be identical`);
    }
    normalizedActs.push(Object.assign(Object.create(null), { id: act.id, en: act.en, es: act.es }));
    actOrderIndex.set(act.id, i);
  }
  if (normalizedActs[0].id !== "all") {
    throw new Error('chapter-guide.json: acts[0].id must be "all"');
  }
  if (normalizedActs[normalizedActs.length - 1].id !== "epilogue") {
    throw new Error('chapter-guide.json: final act id must be "epilogue"');
  }

  if (!Array.isArray(rawData.entries) || rawData.entries.length !== 16) {
    throw new Error(
      `chapter-guide.json: entries must contain EXACTLY 16 items (15 chapters + 1 epilogue; got ${Array.isArray(rawData.entries) ? rawData.entries.length : typeof rawData.entries})`
    );
  }

  const seenEntryIds = new Set();
  const seenTitlesEn = new Set();
  const seenTitlesEs = new Set();
  const usedActs = new Set();
  const normalizedEntries = [];
  let lastActPos = 0;

  for (let i = 0; i < rawData.entries.length; i++) {
    const entry = rawData.entries[i];
    assertExactChapterGuideKeys(entry, ["id", "kind", "number", "act", "en", "es"], `entries[${i}]`);
    const expectedNum = i + 1;
    const isEpilogue = i === 15;
    const expectedKind = isEpilogue ? "epilogue" : "chapter";
    const expectedId = isEpilogue ? "epilogue" : `ch-${String(expectedNum).padStart(2, "0")}`;

    if (entry.kind !== expectedKind) {
      throw new Error(
        `chapter-guide.json: entries[${i}].kind must be "${expectedKind}" (got "${entry.kind}")`
      );
    }
    if (!Number.isInteger(entry.number) || entry.number !== expectedNum) {
      throw new Error(
        `chapter-guide.json: entries[${i}].number must be ${expectedNum} (got ${entry.number})`
      );
    }
    if (
      typeof entry.id !== "string" ||
      entry.id !== expectedId ||
      isForbiddenGlossaryKey(entry.id) ||
      seenEntryIds.has(entry.id)
    ) {
      throw new Error(
        `chapter-guide.json: entries[${i}].id must be "${expectedId}" (got "${entry.id}")`
      );
    }
    seenEntryIds.add(entry.id);

    if (
      typeof entry.act !== "string" ||
      entry.act === "all" ||
      isForbiddenGlossaryKey(entry.act) ||
      !actOrderIndex.has(entry.act)
    ) {
      throw new Error(`chapter-guide.json: entries[${i}] ("${entry.id}") has invalid act "${entry.act}"`);
    }
    if (isEpilogue && entry.act !== "epilogue") {
      throw new Error(`chapter-guide.json: epilogue entry must belong to act "epilogue" (got "${entry.act}")`);
    }
    if (!isEpilogue && entry.act === "epilogue") {
      throw new Error(`chapter-guide.json: chapter entry "${entry.id}" must not belong to act "epilogue"`);
    }
    const actPos = actOrderIndex.get(entry.act);
    if (actPos < lastActPos) {
      throw new Error(`chapter-guide.json: entries[${i}] ("${entry.id}") act "${entry.act}" is out of story order`);
    }
    lastActPos = actPos;
    usedActs.add(entry.act);

    const entryEnKeys = Object.keys(entry.en);
    const entryEsKeys = Object.keys(entry.es);
    if (
      JSON.stringify(entryEnKeys) !== JSON.stringify(CHAPTER_GUIDE_ENTRY_LANG_KEYS) ||
      JSON.stringify(entryEnKeys) !== JSON.stringify(entryEsKeys)
    ) {
      throw new Error(`chapter-guide.json: entries[${i}] ("${entry.id}") EN/ES field key order mismatch`);
    }

    const normEntry = Object.assign(Object.create(null), {
      id: entry.id,
      kind: entry.kind,
      number: entry.number,
      act: entry.act,
    });
    for (const lang of ["en", "es"]) {
      const blk = entry[lang];
      assertExactChapterGuideKeys(blk, CHAPTER_GUIDE_ENTRY_LANG_KEYS, `entries[${i}].${lang}`);
      assertSafeChapterGuideText(blk.label, `entries[${i}].${lang}.label`);
      assertSafeChapterGuideText(blk.title, `entries[${i}].${lang}.title`);
      assertSafeChapterGuideText(blk.spoiler_free_hook, `entries[${i}].${lang}.spoiler_free_hook`);
      if (!Array.isArray(blk.focus_tags) || blk.focus_tags.length < 2 || blk.focus_tags.length > 4) {
        throw new Error(
          `chapter-guide.json: entries[${i}].${lang}.focus_tags must contain 2-4 tags`
        );
      }
      const seenTags = new Set();
      const normTags = [];
      for (let t = 0; t < blk.focus_tags.length; t++) {
        const tag = blk.focus_tags[t];
        assertSafeChapterGuideText(tag, `entries[${i}].${lang}.focus_tags[${t}]`);
        const tagKey = tag.toLowerCase();
        if (seenTags.has(tagKey)) {
          throw new Error(`chapter-guide.json: duplicate focus_tag "${tag}" in entries[${i}].${lang}`);
        }
        seenTags.add(tagKey);
        normTags.push(tag);
      }
      normEntry[lang] = Object.assign(Object.create(null), {
        label: blk.label,
        title: blk.title,
        spoiler_free_hook: blk.spoiler_free_hook,
        focus_tags: normTags,
      });
    }
    const expectedEnLabel = isEpilogue ? "Epilogue" : `Chapter ${expectedNum}`;
    const expectedEsLabel = isEpilogue ? "Epílogo" : `Capítulo ${expectedNum}`;
    if (normEntry.en.label !== expectedEnLabel) {
      throw new Error(
        `chapter-guide.json: entries[${i}] ("${entry.id}") en.label must be "${expectedEnLabel}" (got "${normEntry.en.label}")`
      );
    }
    if (normEntry.es.label !== expectedEsLabel) {
      throw new Error(
        `chapter-guide.json: entries[${i}] ("${entry.id}") es.label must be "${expectedEsLabel}" (got "${normEntry.es.label}")`
      );
    }
    if (normEntry.en.focus_tags.length !== normEntry.es.focus_tags.length) {
      throw new Error(
        `chapter-guide.json: entries[${i}] ("${entry.id}") EN/ES focus_tags length mismatch (${normEntry.en.focus_tags.length} vs ${normEntry.es.focus_tags.length})`
      );
    }
    if (normEntry.en.label === normEntry.es.label) {
      throw new Error(`chapter-guide.json: entries[${i}] ("${entry.id}") has identical EN/ES label`);
    }
    if (normEntry.en.title === normEntry.es.title) {
      throw new Error(`chapter-guide.json: entries[${i}] ("${entry.id}") has identical EN/ES title`);
    }
    if (normEntry.en.spoiler_free_hook === normEntry.es.spoiler_free_hook) {
      throw new Error(`chapter-guide.json: entries[${i}] ("${entry.id}") has identical EN/ES spoiler_free_hook`);
    }

    const enTitleKey = normEntry.en.title.toLowerCase();
    const esTitleKey = normEntry.es.title.toLowerCase();
    if (seenTitlesEn.has(enTitleKey) || seenTitlesEs.has(esTitleKey)) {
      throw new Error(`chapter-guide.json: duplicate localized chapter title at "${entry.id}"`);
    }
    seenTitlesEn.add(enTitleKey);
    seenTitlesEs.add(esTitleKey);
    normalizedEntries.push(normEntry);
  }

  for (const act of normalizedActs) {
    if (act.id !== "all" && !usedActs.has(act.id)) {
      throw new Error(`chapter-guide.json: act "${act.id}" has zero matching entries`);
    }
  }

  const normalized = Object.assign(Object.create(null), {
    schemaVersion: rawData.schemaVersion,
    canonVersion: rawData.canonVersion,
    edition: rawData.edition,
    structure: Object.assign(Object.create(null), {
      chapters: rawData.structure.chapters,
      epilogue: rawData.structure.epilogue,
      total_entries: rawData.structure.total_entries,
    }),
    section: normalizedSection,
    acts: normalizedActs,
    entries: normalizedEntries,
  });
  assertChapterGuideCanonCompliance(normalized);
  return normalized;
}

function loadAndValidateChapterGuide(filePath) {
  if (!existsSync(filePath)) {
    throw new Error(`missing required chapter guide data source: ${filePath}`);
  }
  const parsed = parseChapterGuideJsonSafe(readFileSync(filePath, "utf8"));
  return validateChapterGuideData(parsed);
}

function renderBookChapterCompanionSection(data, lang) {
  if (!BOOK_FAQ_ALLOWED_LANGS.has(lang)) {
    throw new Error(`renderBookChapterCompanionSection: unsupported lang "${lang}"`);
  }
  if (
    !data ||
    typeof data !== "object" ||
    !data.section ||
    !Object.prototype.hasOwnProperty.call(data.section, lang) ||
    !Array.isArray(data.acts) ||
    data.acts.length < 3 ||
    !Array.isArray(data.entries) ||
    data.entries.length !== 16
  ) {
    throw new Error(`renderBookChapterCompanionSection: malformed chapter-guide data for lang "${lang}"`);
  }

  const sec = data.section[lang];
  for (const key of CHAPTER_GUIDE_SECTION_KEYS) {
    if (!Object.prototype.hasOwnProperty.call(sec, key) || typeof sec[key] !== "string" || !sec[key].trim()) {
      throw new Error(`renderBookChapterCompanionSection: missing/empty section.${lang}.${key}`);
    }
  }

  const totalCount = data.entries.length;
  const actLabelById = new Map();
  const actCountById = new Map();
  for (let i = 0; i < data.acts.length; i++) {
    const act = data.acts[i];
    if (
      !act ||
      typeof act !== "object" ||
      typeof act.id !== "string" ||
      !BOOK_FAQ_ID_RE.test(act.id) ||
      isForbiddenGlossaryKey(act.id)
    ) {
      throw new Error(`renderBookChapterCompanionSection: invalid act id at index ${i}`);
    }
    if (actLabelById.has(act.id)) {
      throw new Error(`renderBookChapterCompanionSection: duplicate act id "${act.id}"`);
    }
    if (!Object.prototype.hasOwnProperty.call(act, lang) || typeof act[lang] !== "string" || !act[lang].trim()) {
      throw new Error(`renderBookChapterCompanionSection: missing/empty label for act "${act.id}" (${lang})`);
    }
    actLabelById.set(act.id, act[lang]);
    actCountById.set(act.id, 0);
  }
  if (data.acts[0].id !== "all") {
    throw new Error('renderBookChapterCompanionSection: acts[0].id must be "all"');
  }
  if (data.acts[data.acts.length - 1].id !== "epilogue") {
    throw new Error('renderBookChapterCompanionSection: final act id must be "epilogue"');
  }
  actCountById.set("all", totalCount);

  const seenEntryIds = new Set();
  for (let i = 0; i < data.entries.length; i++) {
    const entry = data.entries[i];
    const expectedNum = i + 1;
    const expectedKind = i === 15 ? "epilogue" : "chapter";
    const expectedId = i === 15 ? "epilogue" : `ch-${String(expectedNum).padStart(2, "0")}`;
    if (
      !entry ||
      typeof entry !== "object" ||
      entry.id !== expectedId ||
      entry.kind !== expectedKind ||
      entry.number !== expectedNum ||
      isForbiddenGlossaryKey(entry.id) ||
      seenEntryIds.has(entry.id)
    ) {
      throw new Error(`renderBookChapterCompanionSection: invalid canonical entry at index ${i}`);
    }
    seenEntryIds.add(entry.id);
    if (
      typeof entry.act !== "string" ||
      entry.act === "all" ||
      isForbiddenGlossaryKey(entry.act) ||
      !actCountById.has(entry.act)
    ) {
      throw new Error(`renderBookChapterCompanionSection: invalid act "${entry.act}" on "${entry.id}"`);
    }
    if ((i === 15 && entry.act !== "epilogue") || (i !== 15 && entry.act === "epilogue")) {
      throw new Error(`renderBookChapterCompanionSection: mismatched epilogue act on "${entry.id}"`);
    }
    if (!Object.prototype.hasOwnProperty.call(entry, lang) || !entry[lang] || typeof entry[lang] !== "object") {
      throw new Error(`renderBookChapterCompanionSection: missing "${lang}" block for "${entry.id}"`);
    }
    const item = entry[lang];
    for (const reqField of ["label", "title", "spoiler_free_hook"]) {
      if (
        !Object.prototype.hasOwnProperty.call(item, reqField) ||
        typeof item[reqField] !== "string" ||
        !item[reqField].trim()
      ) {
        throw new Error(`renderBookChapterCompanionSection: missing/empty ${lang}.${reqField} on "${entry.id}"`);
      }
    }
    if (
      !Object.prototype.hasOwnProperty.call(item, "focus_tags") ||
      !Array.isArray(item.focus_tags) ||
      item.focus_tags.length < 2 ||
      item.focus_tags.length > 4
    ) {
      throw new Error(`renderBookChapterCompanionSection: invalid ${lang}.focus_tags on "${entry.id}"`);
    }
    for (let t = 0; t < item.focus_tags.length; t++) {
      if (typeof item.focus_tags[t] !== "string" || !item.focus_tags[t].trim()) {
        throw new Error(`renderBookChapterCompanionSection: invalid ${lang}.focus_tags[${t}] on "${entry.id}"`);
      }
    }
    actCountById.set(entry.act, (actCountById.get(entry.act) || 0) + 1);
  }

  const actButtonsHtml = data.acts
    .map((act, idx) => {
      const escActId = escapeHtml(act.id);
      const escActLabel = escapeHtml(act[lang]);
      const isAll = idx === 0 && act.id === "all";
      const activeCls = isAll ? " is-active" : "";
      const pressed = isAll ? "true" : "false";
      const count = actCountById.get(act.id) || 0;
      return [
        `            <button type="button" class="chapter-act-btn${activeCls}" data-chapter-act="${escActId}" data-chapter-act-label="${escActLabel}" aria-pressed="${pressed}" aria-controls="chapter-companion-list">`,
        `              ${escActLabel} <span class="chapter-act-count" aria-hidden="true">${count}</span>`,
        `            </button>`,
      ].join("\n");
    })
    .join("\n");

  const bookmarkGroupLabel =
    lang === "es" ? "Controles de marcadores locales" : "Local reading bookmark controls";
  const listAriaLabel =
    lang === "es"
      ? "Índice sin spoilers de los 15 capítulos y el epílogo de Código Fracturado"
      : "Spoiler-free index of the 15 chapters and epilogue of Fractured Code";
  const focusPrefix = lang === "es" ? "Foco de" : "Focus tags for";

  const cardsHtml = data.entries
    .map((entry) => {
      const escId = escapeHtml(entry.id);
      const escAct = escapeHtml(entry.act);
      const escKind = escapeHtml(entry.kind);
      const escNum = escapeHtml(String(entry.number));
      const numBadge = entry.kind === "epilogue" ? "EP" : String(entry.number).padStart(2, "0");
      const actLabel = actLabelById.get(entry.act) || entry.act;
      const item = entry[lang];
      const ariaBookmark = sec.bookmarkAriaAdd
        .replace(/\{label\}/g, () => item.label)
        .replace(/\{title\}/g, () => item.title);
      const tagsHtml = item.focus_tags
        .map((tag) => `            <li class="chapter-focus-tag">${escapeGlossaryHtml(tag, lang)}</li>`)
        .join("\n");
      return [
        `      <li class="chapter-card" id="companion-${escId}" data-chapter-id="${escId}" data-chapter-act="${escAct}" data-chapter-kind="${escKind}" data-chapter-number="${escNum}">`,
        `        <div class="chapter-card-top">`,
        `          <div class="chapter-card-meta">`,
        `            <span class="chapter-card-num" aria-hidden="true" data-chapter-index="${escapeHtml(numBadge)}"></span>`,
        `            <span class="chapter-card-label">${escapeGlossaryHtml(item.label, lang)}</span>`,
        `            <span class="chapter-card-act-badge" data-act-badge="${escAct}">${escapeHtml(actLabel)}</span>`,
        `          </div>`,
        `          <button type="button" class="chapter-bookmark-btn" data-chapter-bookmark="${escId}" data-chapter-label="${escapeHtml(item.label)}" data-chapter-title="${escapeHtml(item.title)}" aria-pressed="false" aria-label="${escapeHtml(ariaBookmark)}">`,
        `            <span class="chapter-bookmark-icon" aria-hidden="true">&#9734;</span>`,
        `            <span class="chapter-bookmark-text" data-bookmark-btn-label>${escapeHtml(sec.bookmarkAddLabel)}</span>`,
        `          </button>`,
        `        </div>`,
        `        <h3 class="chapter-card-title">${escapeGlossaryHtml(item.title, lang)}</h3>`,
        `        <p class="chapter-card-hook">${escapeGlossaryHtml(item.spoiler_free_hook, lang)}</p>`,
        `        <ul class="chapter-focus-tags" aria-label="${escapeHtml(`${focusPrefix} ${item.label}`)}">`,
        tagsHtml,
        `        </ul>`,
        `      </li>`,
      ].join("\n");
    })
    .join("\n");

  const initialStatusRaw = sec.countTemplate
    .replace(/\{visible\}/g, () => String(totalCount))
    .replace(/\{total\}/g, () => String(totalCount))
    .replace(/\{bookmarked\}/g, () => "0");
  const initialStatus = /\.$/.test(initialStatusRaw) ? initialStatusRaw : `${initialStatusRaw}.`;

  return [
    `<section class="section chapter-companion-section" id="chapter-companion" aria-labelledby="chapter-companion-heading" data-chapter-companion="v7.1" data-chapter-lang="${escapeHtml(lang)}" data-count-template="${escapeHtml(sec.countTemplate)}" data-count-filtered-template="${escapeHtml(sec.countFilteredTemplate)}" data-count-bookmarked-template="${escapeHtml(sec.countBookmarkedOnlyTemplate)}" data-empty-message="${escapeHtml(sec.emptyMessage)}" data-cleared-message="${escapeHtml(sec.clearedMessage)}" data-bookmark-add-label="${escapeHtml(sec.bookmarkAddLabel)}" data-bookmark-saved-label="${escapeHtml(sec.bookmarkSavedLabel)}" data-bookmark-aria-add="${escapeHtml(sec.bookmarkAriaAdd)}" data-bookmark-aria-remove="${escapeHtml(sec.bookmarkAriaRemove)}">`,
    `  <div class="wrap">`,
    `    <div class="chapter-companion-head">`,
    `      <div class="chapter-companion-kicker-row">`,
    `        <p class="kicker">${escapeGlossaryHtml(sec.kicker, lang)}</p>`,
    `        <span class="chapter-spoiler-badge">${escapeGlossaryHtml(sec.badge, lang)}</span>`,
    `      </div>`,
    `      <h2 id="chapter-companion-heading">${escapeGlossaryHtml(sec.heading, lang)}</h2>`,
    `      <p class="lead">${escapeGlossaryHtml(sec.lead, lang)}</p>`,
    `    </div>`,
    `    <div class="chapter-companion-controls">`,
    `      <div class="chapter-filter-row">`,
    `        <div class="chapter-act-group-wrap">`,
    `          <span class="chapter-filter-label" id="chapter-companion-filter-label">${escapeHtml(sec.filterLabel)}</span>`,
    `          <div class="chapter-act-filter-bar" role="group" aria-labelledby="chapter-companion-filter-label" data-chapter-act-bar>`,
    actButtonsHtml,
    `          </div>`,
    `        </div>`,
    `        <div class="chapter-bookmark-controls" role="group" aria-label="${escapeHtml(bookmarkGroupLabel)}">`,
    `          <button type="button" class="chapter-bookmark-filter-btn" data-chapter-bookmarked-only data-bookmarks-only-label="${escapeHtml(sec.bookmarksOnlyLabel)}" aria-pressed="false" aria-controls="chapter-companion-list" aria-label="${escapeHtml(`${sec.bookmarksOnlyLabel} (0)`)}">`,
    `            ${escapeHtml(sec.bookmarksOnlyLabel)} <span class="chapter-bookmark-count-pill" data-chapter-bookmark-count aria-hidden="true">0</span>`,
    `          </button>`,
    `          <button type="button" class="chapter-clear-bookmarks-btn" data-chapter-clear-bookmarks disabled>${escapeHtml(sec.clearBookmarksLabel)}</button>`,
    `        </div>`,
    `      </div>`,
    `      <p class="chapter-companion-status" role="status" aria-live="polite" aria-atomic="true" data-chapter-status>${escapeHtml(initialStatus)}</p>`,
    `    </div>`,
    `    <ol class="chapter-companion-list" id="chapter-companion-list" aria-label="${escapeHtml(listAriaLabel)}" data-chapter-list>`,
    cardsHtml,
    `    </ol>`,
    `    <p class="chapter-companion-empty card" data-chapter-empty hidden>${escapeHtml(sec.emptyMessage)}</p>`,
    `    <div class="brand-sep-inline chapter-companion-craft-note">`,
    `      <p style="margin:0">${escapeGlossaryHtml(sec.craftDisclosure, lang)}</p>`,
    `    </div>`,
    `  </div>`,
    `</section>`,
  ].join("\n");
}

function extractBookChapterCompanion(html) {
  const secMatches = [
    ...String(html).matchAll(/<section\b[^>]*\bid="chapter-companion"[^>]*>([\s\S]*?)<\/section>/g),
  ];
  if (secMatches.length !== 1) {
    throw new Error(
      `extractBookChapterCompanion: expected exactly 1 <section id="chapter-companion"> (found ${secMatches.length})`
    );
  }
  const sectionHtml = secMatches[0][1];
  if (/<script\b/i.test(sectionHtml)) {
    throw new Error("extractBookChapterCompanion: inline <script> tag forbidden inside chapter companion section");
  }
  if (/<!--|-->/i.test(sectionHtml)) {
    throw new Error("extractBookChapterCompanion: raw HTML comment sequence forbidden inside chapter companion section");
  }
  if (/\b(?:javascript|vbscript):/i.test(sectionHtml)) {
    throw new Error("extractBookChapterCompanion: unsafe URI scheme forbidden inside chapter companion section");
  }
  if (/\son[a-z]+\s*=/i.test(sectionHtml)) {
    throw new Error("extractBookChapterCompanion: inline event handler attribute forbidden inside chapter companion section");
  }

  const bookmarkedOnlyMatch = sectionHtml.match(/<button\b([^>]*data-chapter-bookmarked-only[^>]*)>/);
  if (
    !bookmarkedOnlyMatch ||
    !/\btype="button"/.test(bookmarkedOnlyMatch[1]) ||
    !/\baria-pressed="false"/.test(bookmarkedOnlyMatch[1]) ||
    !/\baria-controls="chapter-companion-list"/.test(bookmarkedOnlyMatch[1])
  ) {
    throw new Error("extractBookChapterCompanion: missing or malformed bookmarked-only toggle button");
  }
  const clearBtnMatch = sectionHtml.match(/<button\b([^>]*data-chapter-clear-bookmarks[^>]*)>/);
  if (!clearBtnMatch || !/\btype="button"/.test(clearBtnMatch[1]) || !/\bdisabled(?:\s|=|$)/.test(clearBtnMatch[1])) {
    throw new Error("extractBookChapterCompanion: missing or malformed clear-bookmarks button");
  }
  const statusMatch = sectionHtml.match(/<p\b([^>]*data-chapter-status[^>]*)>/);
  if (
    !statusMatch ||
    !/\brole="status"/.test(statusMatch[1]) ||
    !/\baria-live="polite"/.test(statusMatch[1]) ||
    !/\baria-atomic="true"/.test(statusMatch[1])
  ) {
    throw new Error("extractBookChapterCompanion: missing or malformed aria-live status region");
  }
  const emptyMatch = sectionHtml.match(/<p\b([^>]*data-chapter-empty[^>]*)>/);
  if (!emptyMatch || !/\bhidden(?:\s|=|$)/.test(emptyMatch[1])) {
    throw new Error("extractBookChapterCompanion: empty state message must be hidden in static HTML");
  }

  const actButtons = [];
  const btnRe = /<button\b([^>]*data-chapter-act="([^"]+)"[^>]*)>([\s\S]*?)<\/button>/g;
  let bm;
  while ((bm = btnRe.exec(sectionHtml))) {
    const attrs = bm[1];
    const actId = bm[2];
    const countMatch = bm[3].match(/<span\s+class="chapter-act-count"[^>]*>(\d+)<\/span>/);
    if (!BOOK_FAQ_ID_RE.test(actId) || isForbiddenGlossaryKey(actId)) {
      throw new Error(`extractBookChapterCompanion: invalid act button id "${actId}"`);
    }
    if (!/\btype="button"/.test(attrs) || !/\baria-controls="chapter-companion-list"/.test(attrs)) {
      throw new Error(`extractBookChapterCompanion: act button "${actId}" missing type="button" or aria-controls`);
    }
    if (/\btabindex="-?\d+"/.test(attrs)) {
      throw new Error(`extractBookChapterCompanion: act button "${actId}" must not hardcode static tabindex (applied progressively by JS)`);
    }
    actButtons.push({
      id: actId,
      pressed: (attrs.match(/\baria-pressed="([^"]+)"/) || [])[1] || "",
      count: countMatch ? Number(countMatch[1]) : -1,
    });
  }

  const cards = [];
  const cardRe = /<li\b([^>]*data-chapter-id="([^"]+)"[^>]*)>/g;
  let cm;
  while ((cm = cardRe.exec(sectionHtml))) {
    const attrs = cm[1];
    const cid = cm[2];
    const domId = (attrs.match(/\bid="([^"]+)"/) || [])[1] || "";
    const act = (attrs.match(/\bdata-chapter-act="([^"]+)"/) || [])[1] || "";
    const kind = (attrs.match(/\bdata-chapter-kind="([^"]+)"/) || [])[1] || "";
    const number = Number((attrs.match(/\bdata-chapter-number="([^"]+)"/) || [])[1] || "0");
    if (!BOOK_FAQ_ID_RE.test(cid) || isForbiddenGlossaryKey(cid) || domId !== `companion-${cid}`) {
      throw new Error(`extractBookChapterCompanion: card DOM id mismatch (id="${domId}", data-chapter-id="${cid}")`);
    }
    if (!BOOK_FAQ_ID_RE.test(act) || isForbiddenGlossaryKey(act) || act === "all") {
      throw new Error(`extractBookChapterCompanion: invalid card data-chapter-act "${act}" on "${cid}"`);
    }
    if (/\bhidden(?:\s|=|$)/i.test(attrs)) {
      throw new Error(`extractBookChapterCompanion: card "${cid}" must not be hidden in static HTML`);
    }
    cards.push({ id: cid, act, kind, number });
  }

  const bookmarkButtons = [];
  const bkRe = /<button\b([^>]*data-chapter-bookmark="([^"]+)"[^>]*)>/g;
  let bkm;
  while ((bkm = bkRe.exec(sectionHtml))) {
    const attrs = bkm[1];
    const cid = bkm[2];
    const pressed = (attrs.match(/\baria-pressed="([^"]+)"/) || [])[1] || "";
    if (!/\btype="button"/.test(attrs) || pressed !== "false") {
      throw new Error(`extractBookChapterCompanion: bookmark button "${cid}" missing type="button" or aria-pressed="false"`);
    }
    bookmarkButtons.push(cid);
  }

  return {
    actButtons,
    cards,
    bookmarkButtons,
    plainText: plainText(sectionHtml),
  };
}

function prerenderBookChapterCompanion(body, data, lang, slug) {
  const token = lang === "es" ? "BOOK_CHAPTER_COMPANION_ES" : "BOOK_CHAPTER_COMPANION_EN";
  const otherToken = lang === "es" ? "BOOK_CHAPTER_COMPANION_EN" : "BOOK_CHAPTER_COMPANION_ES";
  const tokenCount = (body.match(new RegExp(`\\{\\{${token}\\}\\}`, "g")) || []).length;
  const otherCount = (body.match(new RegExp(`\\{\\{${otherToken}\\}\\}`, "g")) || []).length;
  if (tokenCount !== 1 || otherCount !== 0) {
    throw new Error(
      `${slug}: expected exactly 1 {{${token}}} and 0 {{${otherToken}}} placeholder (found ${tokenCount}, ${otherCount})`
    );
  }
  const rendered = renderBookChapterCompanionSection(data, lang);
  return fill(body, { [token]: rendered });
}

function build() {
  rmSync(DIST, { recursive: true, force: true });
  mkdirSync(DIST, { recursive: true });

  const layout = readFileSync(join(SRC, "layout.html"), "utf8");
  const pageFiles = readdirSync(join(SRC, "pages"))
    .filter((f) => f.endsWith(".html"))
    .sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  const pages = pageFiles.map((f) => parsePage(join(SRC, "pages", f)));

  const feedPath = join(SRC, "data/live-feed.json");
  const feed = existsSync(feedPath) ? JSON.parse(readFileSync(feedPath, "utf8")) : null;
  const liveR = feed ? loadLiveRenderer() : null;

  const universePath = join(SRC, "data/universe-canon.json");
  const universeCanon = existsSync(universePath) ? JSON.parse(readFileSync(universePath, "utf8")) : null;
  const universeR = universeCanon ? loadUniverseRenderer() : null;

  const bookFaqPath = join(SRC, "data/book-faq.json");
  const bookFaq = loadAndValidateBookFaq(bookFaqPath);

  const universeGlossaryPath = join(SRC, "data/universe-glossary.json");
  const universeGlossary = loadAndValidateUniverseGlossary(universeGlossaryPath);

  const chapterGuidePath = join(SRC, "data/chapter-guide.json");
  const chapterGuide = loadAndValidateChapterGuide(chapterGuidePath);

  const sitemap = [];
  const builtCanonicalFiles = [];
  for (const { meta, body } of pages) {
    const slug = meta.slug;
    const isHome = slug === "index";
    const pageLang = meta.lang || "en";
    const ogLocale = meta.ogLocale || (pageLang === "es" ? "es_419" : "en_US");
    const canonical = isHome ? `${ORIGIN}/` : `${ORIGIN}/${slug}.html`;
    const nav = Object.fromEntries(NAV_KEYS.map((k) => [`NAV_${k}`, meta.nav === k ? ' aria-current="page"' : ""]));
    const jsonLd = buildJsonLd(slug, canonical, meta, body);
    let bodyOut = feed ? prerenderLive(body, feed, liveR, slug) : body;
    if (slug === "universe" && universeCanon && universeR) {
      bodyOut = prerenderUniverse(bodyOut, universeCanon, universeR);
    }
    if (slug === "universe" || slug === "es/universe") {
      bodyOut = prerenderUniverseGlossaryTimeline(bodyOut, universeGlossary, pageLang, slug);
    }
    if (slug === "book" || slug === "es/book") {
      bodyOut = prerenderBookChapterCompanion(bodyOut, chapterGuide, pageLang, slug);
      bodyOut = prerenderBookFaq(bodyOut, bookFaq, canonical, pageLang, slug);
    }
    const isLiterary = LITERARY_SLUGS.has(slug);
    let stickyCta =
      '<div class="sticky-cta" aria-hidden="false"><a class="btn btn-primary" href="/book.html#sample">Read Book 1 free</a><a class="btn btn-secondary" href="https://play.goalworld.fun/">Play</a></div>';
    if (slug === "book") {
      stickyCta =
        '<div class="sticky-cta" aria-hidden="false"><a class="btn btn-primary" href="#sample">Read Ch. 1 free</a><a class="btn btn-secondary" href="#waitlist">Join waitlist</a></div>';
    } else if (slug === "es/book") {
      stickyCta =
        '<div class="sticky-cta" aria-hidden="false"><a class="btn btn-primary" href="#waitlist">Lista de espera 2027</a><a class="btn btn-secondary" href="/reader.html" hreflang="en">Leer Cap. 1 (EN)</a></div>';
    } else if (slug === "universe") {
      stickyCta =
        '<div class="sticky-cta" aria-hidden="false"><a class="btn btn-primary" href="/book.html#sample">Read Ch. 1 free</a><a class="btn btn-secondary" href="/book.html#waitlist">Join waitlist</a></div>';
    } else if (slug === "es/universe") {
      stickyCta =
        '<div class="sticky-cta" aria-hidden="false"><a class="btn btn-primary" href="/es/book.html#waitlist">Lista de espera 2027</a><a class="btn btn-secondary" href="/es/book.html">Libro 1 (ES)</a></div>';
    } else if (slug === "reader") {
      stickyCta =
        '<div class="sticky-cta" aria-hidden="false"><a class="btn btn-primary" href="#reader-text">Read Ch. 1</a><a class="btn btn-secondary" href="#waitlist">Join waitlist</a></div>';
    } else if (slug === "dossier") {
      stickyCta =
        '<div class="sticky-cta" aria-hidden="false"><a class="btn btn-primary" href="/reader.html">Read Ch. 1 free</a><a class="btn btn-secondary" href="/book.html#waitlist">Join waitlist</a></div>';
    } else if (slug === "press") {
      stickyCta =
        '<div class="sticky-cta" aria-hidden="false"><a class="btn btn-primary" href="/assets/img/press/press-kit.zip">Download kit</a><a class="btn btn-secondary" href="/reader.html">Read Ch. 1</a></div>';
    }
    const ogImageAlt =
      slug === "universe"
        ? "The Neural Wars Universe Atlas &amp; Timeline — GoalWorld Story &amp; Cinema Studio."
        : slug === "es/universe"
        ? "Universo: Las Guerras Neuronales — Atlas Canónico v7.1 y Cronología — GoalWorld Story &amp; Cinema Studio."
        : slug === "es/book"
        ? "Las Guerras Neuronales: Código Fracturado por Nico Pez — GoalWorld Story &amp; Cinema Studio."
        : isLiterary
        ? "The Neural Wars: Fractured Code by Nico Pez — GoalWorld Story &amp; Cinema Studio."
        : "GoalWorld — World of Achievements. The Neural Wars saga, Matchday and AI Cinema.";
    const hreflangLinks =
      slug === "book" || slug === "es/book"
        ? `\n    <link rel="alternate" hreflang="en" href="${ORIGIN}/book.html" />\n    <link rel="alternate" hreflang="es" href="${ORIGIN}/es/book.html" />\n    <link rel="alternate" hreflang="x-default" href="${ORIGIN}/book.html" />`
        : slug === "universe" || slug === "es/universe"
        ? `\n    <link rel="alternate" hreflang="en" href="${ORIGIN}/universe.html" />\n    <link rel="alternate" hreflang="es" href="${ORIGIN}/es/universe.html" />\n    <link rel="alternate" hreflang="x-default" href="${ORIGIN}/universe.html" />`
        : "";
    const extraHeadLinks = isLiterary
      ? ""
      : '\n    <link rel="ard" href="/.well-known/ard.json" type="application/ai-catalog+json" />\n    <link rel="ai-catalog" href="/.well-known/ai-catalog.json" type="application/ai-catalog+json" />';
    const pageScripts = slug === "404" ? '\n    <script src="/assets/js/notfound.js" defer></script>' : "";
    const extraScripts = Array.isArray(meta.scripts)
      ? meta.scripts.map((src) => `<script src="${src}" defer></script>`).join("\n    ")
      : "";
    const footerExploreExtra = isLiterary
      ? ""
      : '\n              <li><a href="/collect.html">Collectors &amp; creators</a></li>\n              <li><a href="https://play.goalworld.fun/">Matchday Lab (Devnet) &#8599;</a></li>';
    const footerCommunityExtra = isLiterary
      ? ""
      : '\n              <li><a href="https://github.com/TheNeuralWars/GoalChain">GitHub</a></li>';
    const chromeLangAttr = pageLang !== "en" ? ' lang="en"' : "";
    const html = fill(layout, {
      LANG: pageLang,
      CHROME_LANG_ATTR: chromeLangAttr,
      OG_LOCALE: ogLocale,
      TITLE: meta.title,
      DESC: meta.description,
      CANONICAL: canonical,
      HREFLANG_LINKS: hreflangLinks,
      OG_IMAGE_ALT: ogImageAlt,
      EXTRA_HEAD_LINKS: extraHeadLinks,
      PAGE_SCRIPTS: pageScripts,
      PRELOAD: meta.preload || "",
      JSONLD: jsonLd ? `<script type="application/ld+json">${jsonLd}</script>` : "",
      EXTRA_SCRIPTS: extraScripts,
      BODY: bodyOut,
      STICKY_CTA: stickyCta,
      FOOTER_EXPLORE_EXTRA: footerExploreExtra,
      FOOTER_COMMUNITY_EXTRA: footerCommunityExtra,
      ...nav,
    });

    const outRel = `${slug}.html`;
    const outFile = join(DIST, outRel);
    mkdirSync(dirname(outFile), { recursive: true });
    writeFileSync(outFile, html);
    builtCanonicalFiles.push(outRel);
    if (!isHome && slug !== "404") {
      mkdirSync(join(DIST, slug), { recursive: true });
      writeFileSync(join(DIST, slug, "index.html"), html);
    }
    if (slug !== "404") sitemap.push({ loc: canonical, priority: isHome ? "1.0" : "0.7" });
    console.log(`  page  ${outRel}${!isHome && slug !== "404" ? ` + ${slug}/` : ""}  (${(html.length / 1024).toFixed(1)} KB)`);
  }

  // static files
  copyFileSync(join(SRC, "robots.txt"), join(DIST, "robots.txt"));
  copyFileSync(join(SRC, "site.webmanifest"), join(DIST, "site.webmanifest"));
  copyFileSync(join(SRC, "llms.txt"), join(DIST, "llms.txt"));
  cpSync(join(SRC, ".well-known"), join(DIST, ".well-known"), { recursive: true });
  cpSync(join(SRC, "assets"), join(DIST, "assets"), { recursive: true });
  // editable data served same-origin at /data/* (live-feed.json + dossier-snippets.json)
  if (existsSync(join(SRC, "data"))) cpSync(join(SRC, "data"), join(DIST, "data"), { recursive: true });
  const dossierSnippetsSrc = join(SRC, "data/dossier-snippets.json");
  const dossierSnippetsDist = join(DIST, "data/dossier-snippets.json");
  if (existsSync(dossierSnippetsSrc)) {
    mkdirSync(join(DIST, "data"), { recursive: true });
    copyFileSync(dossierSnippetsSrc, dossierSnippetsDist);
    const dsSize = statSync(dossierSnippetsDist).size;
    if (dsSize >= 5120) {
      throw new Error(`dossier-snippets.json exceeds 5 KB budget (${dsSize} bytes)`);
    }
    const dsObj = JSON.parse(readFileSync(dossierSnippetsDist, "utf8"));
    const entityKeys = dsObj && dsObj.entities ? Object.keys(dsObj.entities) : [];
    if (!entityKeys.length) {
      throw new Error("dossier-snippets.json: missing non-empty entities map");
    }
    const readerDistHtml = existsSync(join(DIST, "reader.html"))
      ? readFileSync(join(DIST, "reader.html"), "utf8")
      : "";
    const usedLoreIds = [...readerDistHtml.matchAll(/data-lore-id="([^"]+)"/g)].map((m) => m[1]);
    for (const lid of usedLoreIds) {
      if (!Object.prototype.hasOwnProperty.call(dsObj.entities, lid)) {
        throw new Error(`reader.html references unknown data-lore-id="${lid}" not in dossier-snippets.json`);
      }
    }
    console.log(`  dossier-snippets.json  (${entityKeys.length} entities, ${(dsSize / 1024).toFixed(2)} KB)`);
  }

  // sitemap (deterministically ordered and deduplicated)
  sitemap.sort((a, b) => a.loc.localeCompare(b.loc));
  const seenLocs = new Set();
  for (const u of sitemap) {
    if (seenLocs.has(u.loc)) throw new Error(`duplicate sitemap.xml <loc>: ${u.loc}`);
    seenLocs.add(u.loc);
  }
  const urls = sitemap
    .map((u) => `  <url>\n    <loc>${u.loc}</loc>\n    <lastmod>${BUILD_DATE}</lastmod>\n    <priority>${u.priority}</priority>\n  </url>`)
    .join("\n");
  writeFileSync(
    join(DIST, "sitemap.xml"),
    `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls}\n</urlset>\n`
  );
  console.log(`  sitemap.xml  (${sitemap.length} urls, lastmod ${BUILD_DATE})`);

  // deterministic bilingual machine-readable press-pack JSON exports (EN & ES)
  const pressMetaSrc = join(SRC, "assets/press-metadata.json");
  const dossierSnippetsForPress = join(SRC, "data/dossier-snippets.json");
  if (!existsSync(pressMetaSrc) || !universeCanon || !existsSync(dossierSnippetsForPress)) {
    throw new Error("press-pack export: missing required Canon v7.1 source JSON file(s)");
  }
  const pressMetaSourceObj = JSON.parse(readFileSync(pressMetaSrc, "utf8"));
  const dossierSnippetsObj = JSON.parse(readFileSync(dossierSnippetsForPress, "utf8"));
  const bookQuotesMod = loadBookQuotes();
  const { enPack, esPack } = buildBilingualPressPacks(
    pressMetaSourceObj,
    universeCanon,
    dossierSnippetsObj,
    bookQuotesMod
  );
  const enPackJson = serializeCanonicalJson(enPack);
  const esPackJson = serializeCanonicalJson(esPack);
  writeFileSync(join(DIST, "press-pack-en.json"), enPackJson, "utf8");
  writeFileSync(join(DIST, "press-pack-es.json"), esPackJson, "utf8");
  console.log(
    `  press-pack-en.json (${(Buffer.byteLength(enPackJson, "utf8") / 1024).toFixed(1)} KB) + press-pack-es.json (${(Buffer.byteLength(esPackJson, "utf8") / 1024).toFixed(1)} KB)`
  );

  // stamp build date on structured press metadata JSON if present
  const pressMetaDist = join(DIST, "assets/press-metadata.json");
  if (existsSync(pressMetaDist)) {
    const metaObj = JSON.parse(readFileSync(pressMetaDist, "utf8"));
    metaObj.updated = BUILD_DATE;
    writeFileSync(pressMetaDist, JSON.stringify(metaObj, null, 2) + "\n");
    console.log(`  press-metadata.json  (stamped ${BUILD_DATE})`);
  }

  // best-effort press zip (not required for the site to work)
  try {
    const pressDir = join(DIST, "assets/img/press");
    const zipArgs = [join(HERE, "tools/make_press_zip.py"), pressDir];
    if (existsSync(pressMetaDist)) zipArgs.push(pressMetaDist);
    execFileSync("python3", zipArgs, { stdio: "pipe" });
    const zSize = statSync(join(pressDir, "press-kit.zip")).size;
    console.log(`  press-kit.zip  (${(zSize / 1024).toFixed(0)} KB)`);
  } catch {
    console.log("  press-kit.zip  SKIPPED (python3 unavailable) — individual files still served");
  }

  // sanity: no unresolved placeholders (covers both top-level and nested canonical pages)
  for (const f of builtCanonicalFiles) {
    if (!f.endsWith(".html")) continue;
    const html = readFileSync(join(DIST, f), "utf8");
    const left = html.match(/\{\{[A-Z_]+\}\}/g);
    if (left) throw new Error(`unresolved placeholders in ${f}: ${left.join(", ")}`);
    if (!/<title>[^<]{10,}<\/title>/.test(html)) throw new Error(`missing/short title: ${f}`);
    if (!/rel="canonical"/.test(html)) throw new Error(`missing canonical: ${f}`);
    if (!/og:image/.test(html)) throw new Error(`missing og:image: ${f}`);
    if (!/<meta name="description"/.test(html)) throw new Error(`missing description: ${f}`);

    // JSON-LD sanity: parse back what actually landed in the page
    const ldBlocks = [...html.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)];
    if (f === "404.html") {
      if (ldBlocks.length) throw new Error(`404.html should carry no JSON-LD`);
      continue;
    }
    if (!ldBlocks.length) throw new Error(`missing JSON-LD: ${f}`);
    const graph = ldBlocks.flatMap((b) => {
      const parsed = JSON.parse(b[1]);
      return Array.isArray(parsed["@graph"]) ? parsed["@graph"] : [parsed];
    });
    const canonicalHref = (html.match(/rel="canonical" href="([^"]+)"/) || [])[1];
    const webPage = graph.find((n) => n["@type"] === "WebPage");
    if (!webPage || webPage.url !== canonicalHref) {
      throw new Error(`WebPage url != canonical in ${f}: ${webPage && webPage.url} vs ${canonicalHref}`);
    }
    if (f === "book.html") {
      if (!/<html\s+lang="en"/.test(html)) throw new Error(`book.html missing <html lang="en">`);
      if (!/property="og:locale"\s+content="en_US"/.test(html)) throw new Error(`book.html missing og:locale="en_US"`);
      const bookNode = graph.find((n) => n["@type"] === "Book");
      if (!bookNode || bookNode.inLanguage !== "en") {
        throw new Error(`book.html missing Book JSON-LD node with inLanguage="en"`);
      }
      if (
        !/rel="alternate"\s+hreflang="en"\s+href="https:\/\/goalworld\.fun\/book\.html"/.test(html) ||
        !/rel="alternate"\s+hreflang="es"\s+href="https:\/\/goalworld\.fun\/es\/book\.html"/.test(html) ||
        !/rel="alternate"\s+hreflang="x-default"\s+href="https:\/\/goalworld\.fun\/book\.html"/.test(html)
      ) {
        throw new Error(`book.html missing bidirectional hreflang links (en/es/x-default)`);
      }
      if (!/data-canon-quotes="v7\.1"/.test(html) || !/\/assets\/js\/book-quotes\.js/.test(html)) {
        throw new Error(`book.html missing Canon v7.1 quote deep-links markup or script`);
      }
      if (!/data-chapter-companion="v7\.1"/.test(html) || !/\/assets\/js\/chapter-guide\.js/.test(html)) {
        throw new Error(`book.html missing Canon v7.1 15-Chapter Companion markup or script`);
      }
      const enCompanion = extractBookChapterCompanion(html);
      assertChapterGuideTextClean(enCompanion.plainText, "dist/book.html:#chapter-companion");
      if (enCompanion.cards.length !== 16 || enCompanion.bookmarkButtons.length !== 16) {
        throw new Error(`book.html expected 16 chapter companion cards & bookmark buttons`);
      }
      if (!/data-launch-roadmap="v7\.1"/.test(html)) {
        throw new Error(`book.html missing 2027 Launch Roadmap markup`);
      }
      for (let bIdx = 0; bIdx < ldBlocks.length; bIdx++) {
        if (/[<>&'\u2028\u2029]|<\/script|<!--|-->/i.test(ldBlocks[bIdx][1])) {
          throw new Error(`book.html JSON-LD block #${bIdx} contains unescaped HTML/script-breaking characters`);
        }
      }
      const bookFaqNodes = graph.filter((n) => n["@type"] === "FAQPage");
      if (bookFaqNodes.length !== 1) {
        throw new Error(`book.html expected exactly 1 FAQPage JSON-LD node (found ${bookFaqNodes.length})`);
      }
      const bookFaqNode = bookFaqNodes[0];
      const visibleBookFaqs = extractBookFaqs(html);
      if (
        bookFaqNode["@context"] !== "https://schema.org" ||
        bookFaqNode["@id"] !== `${canonicalHref}#faqpage` ||
        bookFaqNode.url !== `${canonicalHref}#faq` ||
        bookFaqNode.inLanguage !== "en" ||
        !Array.isArray(bookFaqNode.mainEntity) ||
        bookFaqNode.mainEntity.length !== bookFaq.items.length ||
        visibleBookFaqs.length !== bookFaq.items.length
      ) {
        throw new Error(`book.html FAQPage JSON-LD or rendered FAQ count mismatch`);
      }
      assertBookFaqTextClean(JSON.stringify(bookFaqNode), "dist/book.html:FAQPage-JSON-LD");
      for (let idx = 0; idx < bookFaq.items.length; idx++) {
        const srcItem = bookFaq.items[idx];
        const ldItem = bookFaqNode.mainEntity[idx];
        const visItem = visibleBookFaqs[idx];
        if (
          visItem.id !== srcItem.id ||
          visItem.q !== srcItem.en.question ||
          visItem.a !== srcItem.en.answer ||
          !ldItem ||
          ldItem["@type"] !== "Question" ||
          ldItem["@id"] !== `${canonicalHref}#faq-item-${srcItem.id}` ||
          ldItem.name !== srcItem.en.question ||
          !ldItem.acceptedAnswer ||
          ldItem.acceptedAnswer["@type"] !== "Answer" ||
          ldItem.acceptedAnswer.text !== srcItem.en.answer
        ) {
          throw new Error(`book.html FAQ drift at item "${srcItem.id}"`);
        }
      }
    }
    if (f === "es/book.html") {
      if (!/<html\s+lang="es"/.test(html)) throw new Error(`es/book.html missing <html lang="es">`);
      if (!/property="og:locale"\s+content="es_419"/.test(html)) throw new Error(`es/book.html missing og:locale="es_419"`);
      const bookNode = graph.find((n) => n["@type"] === "Book");
      if (!bookNode || bookNode.inLanguage !== "es") {
        throw new Error(`es/book.html missing Book JSON-LD node with inLanguage="es"`);
      }
      if (
        !/rel="alternate"\s+hreflang="en"\s+href="https:\/\/goalworld\.fun\/book\.html"/.test(html) ||
        !/rel="alternate"\s+hreflang="es"\s+href="https:\/\/goalworld\.fun\/es\/book\.html"/.test(html) ||
        !/rel="alternate"\s+hreflang="x-default"\s+href="https:\/\/goalworld\.fun\/book\.html"/.test(html)
      ) {
        throw new Error(`es/book.html missing bidirectional hreflang links (en/es/x-default)`);
      }
      if (!/data-canon-quotes="v7\.1"/.test(html) || !/\/assets\/js\/book-quotes\.js/.test(html)) {
        throw new Error(`es/book.html missing Canon v7.1 quote deep-links markup or script`);
      }
      if (!/data-chapter-companion="v7\.1"/.test(html) || !/\/assets\/js\/chapter-guide\.js/.test(html)) {
        throw new Error(`es/book.html missing Canon v7.1 15-Chapter Companion markup or script`);
      }
      const esCompanion = extractBookChapterCompanion(html);
      assertChapterGuideTextClean(esCompanion.plainText, "dist/es/book.html:#chapter-companion");
      if (esCompanion.cards.length !== 16 || esCompanion.bookmarkButtons.length !== 16) {
        throw new Error(`es/book.html expected 16 chapter companion cards & bookmark buttons`);
      }
      if (!/data-launch-roadmap="v7\.1"/.test(html)) {
        throw new Error(`es/book.html missing 2027 Launch Roadmap markup`);
      }
      for (let bIdx = 0; bIdx < ldBlocks.length; bIdx++) {
        if (/[<>&'\u2028\u2029]|<\/script|<!--|-->/i.test(ldBlocks[bIdx][1])) {
          throw new Error(`es/book.html JSON-LD block #${bIdx} contains unescaped HTML/script-breaking characters`);
        }
      }
      const esFaqNodes = graph.filter((n) => n["@type"] === "FAQPage");
      if (esFaqNodes.length !== 1) {
        throw new Error(`es/book.html expected exactly 1 FAQPage JSON-LD node (found ${esFaqNodes.length})`);
      }
      const esFaqNode = esFaqNodes[0];
      const visibleEsFaqs = extractBookFaqs(html);
      if (
        esFaqNode["@context"] !== "https://schema.org" ||
        esFaqNode["@id"] !== `${canonicalHref}#faqpage` ||
        esFaqNode.url !== `${canonicalHref}#faq` ||
        esFaqNode.inLanguage !== "es" ||
        !Array.isArray(esFaqNode.mainEntity) ||
        esFaqNode.mainEntity.length !== bookFaq.items.length ||
        visibleEsFaqs.length !== bookFaq.items.length
      ) {
        throw new Error(`es/book.html FAQPage JSON-LD or rendered FAQ count mismatch`);
      }
      assertBookFaqTextClean(JSON.stringify(esFaqNode), "dist/es/book.html:FAQPage-JSON-LD");
      for (let idx = 0; idx < bookFaq.items.length; idx++) {
        const srcItem = bookFaq.items[idx];
        const ldItem = esFaqNode.mainEntity[idx];
        const visItem = visibleEsFaqs[idx];
        if (
          visItem.id !== srcItem.id ||
          visItem.q !== srcItem.es.question ||
          visItem.a !== srcItem.es.answer ||
          !ldItem ||
          ldItem["@type"] !== "Question" ||
          ldItem["@id"] !== `${canonicalHref}#faq-item-${srcItem.id}` ||
          ldItem.name !== srcItem.es.question ||
          !ldItem.acceptedAnswer ||
          ldItem.acceptedAnswer["@type"] !== "Answer" ||
          ldItem.acceptedAnswer.text !== srcItem.es.answer
        ) {
          throw new Error(`es/book.html FAQ drift at item "${srcItem.id}"`);
        }
      }
    }
    if (f === "es/universe.html") {
      if (!/<html\s+lang="es"/.test(html)) throw new Error(`es/universe.html missing <html lang="es">`);
      if (!/property="og:locale"\s+content="es_419"/.test(html)) throw new Error(`es/universe.html missing og:locale="es_419"`);
      const collNode = graph.find((n) => n["@type"] === "CollectionPage");
      if (!collNode || collNode.inLanguage !== "es") {
        throw new Error(`es/universe.html missing CollectionPage JSON-LD node with inLanguage="es"`);
      }
      const esSeries = collNode.about;
      if (!esSeries || esSeries["@type"] !== "BookSeries" || esSeries.inLanguage !== "es") {
        throw new Error(`es/universe.html missing BookSeries JSON-LD node with inLanguage="es"`);
      }
      if (
        !/rel="alternate"\s+hreflang="en"\s+href="https:\/\/goalworld\.fun\/universe\.html"/.test(html) ||
        !/rel="alternate"\s+hreflang="es"\s+href="https:\/\/goalworld\.fun\/es\/universe\.html"/.test(html) ||
        !/rel="alternate"\s+hreflang="x-default"\s+href="https:\/\/goalworld\.fun\/universe\.html"/.test(html)
      ) {
        throw new Error(`es/universe.html missing bidirectional hreflang links (en/es/x-default)`);
      }
      if (!/data-canon-explorer="v7\.1"/.test(html) || !/\/assets\/js\/canon-explorer\.js/.test(html)) {
        throw new Error(`es/universe.html missing Canon v7.1 Explorer markup or script`);
      }
      if (
        !/data-universe-glossary-timeline="v7\.1"/.test(html) ||
        !/\/assets\/js\/universe-glossary\.js/.test(html)
      ) {
        throw new Error(`es/universe.html missing Canon v7.1 Glossary & Timeline markup or script`);
      }
      for (let bIdx = 0; bIdx < ldBlocks.length; bIdx++) {
        if (/[<>&'\u2028\u2029]|<\/script|<!--|-->/i.test(ldBlocks[bIdx][1])) {
          throw new Error(`es/universe.html JSON-LD block #${bIdx} contains unescaped HTML/script-breaking characters`);
        }
      }
      const esExtractedGlossary = extractUniverseGlossaryTimeline(html);
      assertUniverseGlossaryTextClean(esExtractedGlossary.plainText, "dist/es/universe.html:#canon-glossary-timeline");
    }
    if (f === "universe.html") {
      if (!/<html\s+lang="en"/.test(html)) throw new Error(`universe.html missing <html lang="en">`);
      if (!/property="og:locale"\s+content="en_US"/.test(html)) throw new Error(`universe.html missing og:locale="en_US"`);
      const collNode = graph.find((n) => n["@type"] === "CollectionPage");
      if (!collNode || collNode.inLanguage !== "en") {
        throw new Error(`universe.html missing CollectionPage JSON-LD node with inLanguage="en"`);
      }
      const seriesNode = graph.find((n) => n["@type"] === "BookSeries");
      if (!seriesNode || seriesNode.inLanguage !== "en") {
        throw new Error(`universe.html missing BookSeries JSON-LD node with inLanguage="en"`);
      }
      if (
        !/rel="alternate"\s+hreflang="en"\s+href="https:\/\/goalworld\.fun\/universe\.html"/.test(html) ||
        !/rel="alternate"\s+hreflang="es"\s+href="https:\/\/goalworld\.fun\/es\/universe\.html"/.test(html) ||
        !/rel="alternate"\s+hreflang="x-default"\s+href="https:\/\/goalworld\.fun\/universe\.html"/.test(html)
      ) {
        throw new Error(`universe.html missing bidirectional hreflang links (en/es/x-default)`);
      }
      if (!/data-canon-explorer="v7\.1"/.test(html) || !/\/assets\/js\/canon-explorer\.js/.test(html)) {
        throw new Error(`universe.html missing Canon v7.1 Explorer markup or script`);
      }
      if (
        !/data-universe-glossary-timeline="v7\.1"/.test(html) ||
        !/\/assets\/js\/universe-glossary\.js/.test(html)
      ) {
        throw new Error(`universe.html missing Canon v7.1 Glossary & Timeline markup or script`);
      }
      for (let bIdx = 0; bIdx < ldBlocks.length; bIdx++) {
        if (/[<>&'\u2028\u2029]|<\/script|<!--|-->/i.test(ldBlocks[bIdx][1])) {
          throw new Error(`universe.html JSON-LD block #${bIdx} contains unescaped HTML/script-breaking characters`);
        }
      }
      const bootBlocks = [
        ...html.matchAll(/<script\s+type="application\/json"\s+id="universe-canon-bootstrap">([\s\S]*?)<\/script>/g),
      ];
      if (bootBlocks.length !== 1) {
        throw new Error(`universe.html expected exactly 1 #universe-canon-bootstrap JSON block (found ${bootBlocks.length})`);
      }
      if (/[<>&'\u2028\u2029]|<\/script|<!--|-->/i.test(bootBlocks[0][1])) {
        throw new Error("universe.html #universe-canon-bootstrap contains unescaped HTML/script-breaking characters");
      }
      const enExtractedGlossary = extractUniverseGlossaryTimeline(html);
      assertUniverseGlossaryTextClean(enExtractedGlossary.plainText, "dist/universe.html:#canon-glossary-timeline");
    }
    if (f === "index.html") {
      for (const t of ["Organization", "WebSite"]) {
        if (!graph.some((n) => n["@type"] === t)) throw new Error(`index.html missing ${t} node`);
      }
    }
    if (f === "press.html") {
      for (const t of ["Book", "Person", "Organization"]) {
        if (!graph.some((n) => n["@type"] === t)) throw new Error(`press.html missing ${t} JSON-LD node`);
      }
    }
    if (f === "faq.html") {
      const faqPage = graph.find((n) => n["@type"] === "FAQPage");
      const itemCount = (html.match(/class="faq-item"/g) || []).length;
      if (!faqPage || !Array.isArray(faqPage.mainEntity) || faqPage.mainEntity.length !== itemCount) {
        throw new Error(`FAQPage mainEntity (${faqPage && faqPage.mainEntity && faqPage.mainEntity.length}) != visible faq-item count (${itemCount})`);
      }
      const faqVisible = plainText(html);
      if (!/Solana\s+Devnet/i.test(faqVisible)) {
        throw new Error("faq.html must explicitly specify Solana Devnet for experimental game demos");
      }
      if (/\bmainnet\b|\brevenue[-\s]?share\b|\bguaranteed\s+returns?\b/i.test(foldCanonPolicyText(faqVisible))) {
        throw new Error("faq.html violates Solana Devnet-only / zero-investment policy");
      }
    }
  }

  // EN/ES Canon Explorer & Glossary/Timeline parity check between dist/universe.html and dist/es/universe.html
  if (existsSync(join(DIST, "universe.html")) && existsSync(join(DIST, "es/universe.html"))) {
    const enUniHtml = readFileSync(join(DIST, "universe.html"), "utf8");
    const esUniHtml = readFileSync(join(DIST, "es/universe.html"), "utf8");
    const extractAttr = (raw, attr) => [...raw.matchAll(new RegExp(`${attr}="([^"]+)"`, "g"))].map((m) => m[1]);
    const enEntities = extractAttr(enUniHtml, "data-canon-entity").sort();
    const esEntities = extractAttr(esUniHtml, "data-canon-entity").sort();
    if (!enEntities.length || JSON.stringify(enEntities) !== JSON.stringify(esEntities)) {
      throw new Error(
        `Canon Explorer entity parity drift: EN=${JSON.stringify(enEntities)} vs ES=${JSON.stringify(esEntities)}`
      );
    }
    const enGlossParsed = extractUniverseGlossaryTimeline(enUniHtml);
    const esGlossParsed = extractUniverseGlossaryTimeline(esUniHtml);
    const srcCatSig = universeGlossary.categories.map((c, idx) => ({
      id: c.id,
      pressed: idx === 0 ? "true" : "false",
      count:
        c.id === "all"
          ? universeGlossary.glossary.length
          : universeGlossary.glossary.filter((g) => g.category === c.id).length,
    }));
    if (
      JSON.stringify(enGlossParsed.filterButtons) !== JSON.stringify(srcCatSig) ||
      JSON.stringify(esGlossParsed.filterButtons) !== JSON.stringify(srcCatSig)
    ) {
      throw new Error(
        `Universe Glossary category/count parity drift: EN=${JSON.stringify(enGlossParsed.filterButtons)} vs ES=${JSON.stringify(esGlossParsed.filterButtons)} vs JSON=${JSON.stringify(srcCatSig)}`
      );
    }
    const srcGlossSig = universeGlossary.glossary.map((g) => ({ id: g.id, category: g.category }));
    if (
      JSON.stringify(enGlossParsed.glossaryEntries) !== JSON.stringify(srcGlossSig) ||
      JSON.stringify(esGlossParsed.glossaryEntries) !== JSON.stringify(srcGlossSig)
    ) {
      throw new Error(
        `Universe Glossary item/category parity drift: EN=${JSON.stringify(enGlossParsed.glossaryEntries)} vs ES=${JSON.stringify(esGlossParsed.glossaryEntries)} vs JSON=${JSON.stringify(srcGlossSig)}`
      );
    }
    const srcTimelineSig = universeGlossary.timeline.map((t) => ({ id: t.id, era: t.era }));
    if (
      JSON.stringify(enGlossParsed.timelineItems) !== JSON.stringify(srcTimelineSig) ||
      JSON.stringify(esGlossParsed.timelineItems) !== JSON.stringify(srcTimelineSig)
    ) {
      throw new Error(
        `Universe Timeline item/era parity drift: EN=${JSON.stringify(enGlossParsed.timelineItems)} vs ES=${JSON.stringify(esGlossParsed.timelineItems)} vs JSON=${JSON.stringify(srcTimelineSig)}`
      );
    }
  }

  // EN/ES Book Launch Roadmap & Canon Quote preset parity check between dist/book.html and dist/es/book.html
  if (existsSync(join(DIST, "book.html")) && existsSync(join(DIST, "es/book.html"))) {
    const enBookHtml = readFileSync(join(DIST, "book.html"), "utf8");
    const esBookHtml = readFileSync(join(DIST, "es/book.html"), "utf8");
    const extractAttrList = (raw, attr) => [...raw.matchAll(new RegExp(`${attr}="([^"]+)"`, "g"))].map((m) => m[1]);
    const enQuoteIds = extractAttrList(enBookHtml, "data-quote-select");
    const esQuoteIds = extractAttrList(esBookHtml, "data-quote-select");
    if (
      !enQuoteIds.length ||
      JSON.stringify(enQuoteIds) !== JSON.stringify(esQuoteIds) ||
      JSON.stringify(enQuoteIds) !== JSON.stringify(bookQuotesMod.PRESET_IDS)
    ) {
      throw new Error(
        `Book Canon Quote preset ID parity drift: EN=${JSON.stringify(enQuoteIds)} vs ES=${JSON.stringify(esQuoteIds)} vs JS=${JSON.stringify(bookQuotesMod.PRESET_IDS)}`
      );
    }
    const enMilestones = [...enBookHtml.matchAll(/data-milestone-id="([^"]+)"\s+data-milestone-status="([^"]+)"/g)].map(
      (m) => `${m[1]}:${m[2]}`
    );
    const esMilestones = [...esBookHtml.matchAll(/data-milestone-id="([^"]+)"\s+data-milestone-status="([^"]+)"/g)].map(
      (m) => `${m[1]}:${m[2]}`
    );
    if (!enMilestones.length || JSON.stringify(enMilestones) !== JSON.stringify(esMilestones)) {
      throw new Error(
        `Book Launch Roadmap milestone parity drift: EN=${JSON.stringify(enMilestones)} vs ES=${JSON.stringify(esMilestones)}`
      );
    }
    const enFaqIds = extractAttrList(enBookHtml, "data-faq-id");
    const esFaqIds = extractAttrList(esBookHtml, "data-faq-id");
    const srcFaqIds = bookFaq.items.map((item) => item.id);
    if (
      !enFaqIds.length ||
      JSON.stringify(enFaqIds) !== JSON.stringify(esFaqIds) ||
      JSON.stringify(enFaqIds) !== JSON.stringify(srcFaqIds)
    ) {
      throw new Error(
        `Book FAQ ID parity drift: EN=${JSON.stringify(enFaqIds)} vs ES=${JSON.stringify(esFaqIds)} vs JSON=${JSON.stringify(srcFaqIds)}`
      );
    }
    const enCompParsed = extractBookChapterCompanion(enBookHtml);
    const esCompParsed = extractBookChapterCompanion(esBookHtml);
    const srcActSig = chapterGuide.acts.map((a, idx) => ({
      id: a.id,
      pressed: idx === 0 ? "true" : "false",
      count:
        a.id === "all"
          ? chapterGuide.entries.length
          : chapterGuide.entries.filter((e) => e.act === a.id).length,
    }));
    const srcCardSig = chapterGuide.entries.map((e) => ({
      id: e.id,
      act: e.act,
      kind: e.kind,
      number: e.number,
    }));
    const srcBookmarkSig = chapterGuide.entries.map((e) => e.id);
    if (
      JSON.stringify(enCompParsed.actButtons) !== JSON.stringify(srcActSig) ||
      JSON.stringify(esCompParsed.actButtons) !== JSON.stringify(srcActSig)
    ) {
      throw new Error("Book Chapter Companion act filter parity drift between EN, ES, and chapter-guide.json");
    }
    if (
      JSON.stringify(enCompParsed.cards) !== JSON.stringify(srcCardSig) ||
      JSON.stringify(esCompParsed.cards) !== JSON.stringify(srcCardSig) ||
      JSON.stringify(enCompParsed.bookmarkButtons) !== JSON.stringify(srcBookmarkSig) ||
      JSON.stringify(esCompParsed.bookmarkButtons) !== JSON.stringify(srcBookmarkSig)
    ) {
      throw new Error("Book Chapter Companion 16-entry parity drift between EN, ES, and chapter-guide.json");
    }
  }

  // Bilingual Press-Pack JSON & Print-Dossier CSS sanity checks
  const enPackDist = join(DIST, "press-pack-en.json");
  const esPackDist = join(DIST, "press-pack-es.json");
  const printCssDist = join(DIST, "assets/css/print-dossier.css");
  if (!existsSync(enPackDist) || !existsSync(esPackDist)) {
    throw new Error("missing built dist/press-pack-en.json or dist/press-pack-es.json");
  }
  if (!existsSync(printCssDist)) {
    throw new Error("missing built dist/assets/css/print-dossier.css");
  }
  const enPackRaw = readFileSync(enPackDist, "utf8");
  const esPackRaw = readFileSync(esPackDist, "utf8");
  const enPackParsed = JSON.parse(enPackRaw);
  const esPackParsed = JSON.parse(esPackRaw);
  const keySignature = (obj) => {
    if (obj === null) return "null";
    if (Array.isArray(obj)) return obj.map((item) => keySignature(item));
    if (typeof obj === "object") {
      return Object.fromEntries(
        Object.keys(obj)
          .sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))
          .map((k) => [k, keySignature(obj[k])])
      );
    }
    return typeof obj;
  };
  if (JSON.stringify(keySignature(enPackParsed)) !== JSON.stringify(keySignature(esPackParsed))) {
    throw new Error("press-pack-en.json and press-pack-es.json schema parity drift");
  }
  if (enPackRaw !== serializeCanonicalJson(enPackParsed) || esPackRaw !== serializeCanonicalJson(esPackParsed)) {
    throw new Error("press-pack JSON exports are not canonically key-sorted");
  }
  if (enPackParsed.lang !== "en" || esPackParsed.lang !== "es") {
    throw new Error(`press-pack lang mismatch: en=${enPackParsed.lang}, es=${esPackParsed.lang}`);
  }
  const PRESS_PACK_FORBIDDEN_LEAKS = [
    { label: "volatile build date", re: new RegExp(`\\b${BUILD_DATE}\\b`) },
    { label: "filesystem path leak", re: /\/(?:workspace|home|Users)\/|\\Users\\|[A-Za-z]:\\/ },
    { label: "mainnet claim", re: /\bmainnet\b/i },
    { label: "financial/investment claim", re: /\binvest(?:ment|ors?|ing)?\b|\brevenue[-\s]?share\b|\bfinancial\s+returns?\b|\bROI\b|\bbuybacks?\b|\bplay[-\s]?to[-\s]?earn\b|\bairdrops?\b|\bDeFi\b|\btokenomics\b/i },
    { label: "non-canon entity leak", re: /\bNeo[-\s]?Veridia\b|Voice\s+of\s+the\s+Void|\bEli\s+Roth\b/i },
    { label: "non-allowlisted Kit form", re: /app\.kit\.com\/forms\/(?!10366763\b)\d+/i },
  ];
  for (const [packLabel, packRaw, packObj] of [
    ["press-pack-en.json", enPackRaw, enPackParsed],
    ["press-pack-es.json", esPackRaw, esPackParsed],
  ]) {
    for (const volatileKey of ["generatedAt", "timestamp", "buildDate", "updated", "updatedAt"]) {
      if (Object.prototype.hasOwnProperty.call(packObj, volatileKey)) {
        throw new Error(`${packLabel} contains volatile timestamp key "${volatileKey}"`);
      }
    }
    for (const { label, re } of PRESS_PACK_FORBIDDEN_LEAKS) {
      const m = packRaw.match(re);
      if (m) {
        throw new Error(`${packLabel} failed press-pack safety guard (${label}: ${m[0]})`);
      }
    }
  }
  for (const relPage of ["press.html", "dossier.html", "book.html", "es/book.html"]) {
    const pageHtml = readFileSync(join(DIST, relPage), "utf8");
    if (!/href="\/assets\/css\/print-dossier\.css"\s+media="print"/.test(pageHtml)) {
      throw new Error(`${relPage} missing print-dossier.css media="print" link`);
    }
    if (!pageHtml.includes('href="/press-pack-en.json"') || !pageHtml.includes('href="/press-pack-es.json"')) {
      throw new Error(`${relPage} missing /press-pack-en.json or /press-pack-es.json link`);
    }
    if (!pageHtml.includes('data-print-masthead="v7.1"') || !pageHtml.includes('data-print-colophon="v7.1"')) {
      throw new Error(`${relPage} missing print masthead or colophon attribution`);
    }
  }

  // banned-claims contract: fail build if output contains unverified/banned claims
  const foldPolicyText = (raw) => foldCanonPolicyText(raw);
  const BANNED_ALLOWLIST = [/\bno\s+yield\b/gi];
  const BANNED_CLAIMS = [
    { label: "pre-order", re: /\bpre[-\s]?orders?\b/i },
    { label: "preventa", re: /\bpre[-\s]?ventas?\b/i },
    { label: "prerreserva", re: /\bprerreservas?\b/i },
    { label: "available now", re: /\b(?:available\s+(?:now|today)|out\s+now|ya\s+disponible|disponible\s+(?:ya|ahora|hoy))\b/i },
    { label: "Amazon", re: /\bAmazon\b/i },
    { label: "Kindle", re: /\bKindle\b/i },
    { label: "KDP", re: /\bKDP\b/i },
    { label: "Barnes & Noble", re: /\bBarnes\s*(?:&(?:amp;)?|and)\s*Noble\b|\bB\s*(?:&(?:amp;)?|and)\s*N\b/i },
    { label: "Apple Books / iBooks", re: /\bApple\s+Books\b|\biBooks\b/i },
    { label: "Gumroad", re: /\bGumroad\b/i },
    { label: "Kobo", re: /\bKobo\b/i },
    { label: "Audible", re: /\bAudible\b/i },
    { label: "IngramSpark", re: /\bIngramSpark\b/i },
    { label: "Draft2Digital", re: /\bDraft2Digital\b/i },
    { label: "Google Play Books", re: /\bGoogle\s+Play\s+Books\b/i },
    { label: "Smashwords", re: /\bSmashwords\b/i },
    { label: "Bookshop.org", re: /\bBookshop(?:\.org)?\b/i },
    { label: "Nook", re: /\bNook\b/i },
    { label: "Waterstones", re: /\bWaterstones\b/i },
    { label: "Spanish retail store", re: /\b(?:Casa\s+del\s+Libro|Buscalibre|Mercado\s+Libre)\b/i },
    { label: "AI voice / TTS", re: /\bAI\s+voices?\b|\bAI\s+voiceover\b|\bvoice\s+clon(?:e|ing)\b|\bElevenLabs\b|\bvoces?\s+(?:de\s+|con\s+)?IA\b|\bTTS\b|text[-\s]to[-\s]speech|texto\s+a\s+voz/i },
    { label: "mainnet", re: /\bmainnet\b/i },
    { label: "exact 2027 launch date", re: /\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|spring|summer|fall|autumn|winter)\.?\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?(?:of\s+)?2027\b|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?,?\s+2027\b|\b(?:\d{1,2}\s+de\s+)?(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre|primavera|verano|otono|invierno)(?:\s+de|\s+del)?\s+2027\b|\b2027[-/](?:0?[1-9]|1[0-2])(?:[-/](?:0?[1-9]|[12]\d|3[01]))?\b|\b(?:0?[1-9]|[12]\d|3[01])[-/](?:0?[1-9]|[12]\d|3[01])[-/]2027\b|\b(?:Q[1-4]|T[1-4]|H[12])\s*(?:of\s+|de\s+)?2027\b/i },
    { label: "yield", re: /\byield\b/i },
    { label: "staking", re: /\bstaking\b/i },
    { label: "NFT market", re: /NFT\s+market/i },
    { label: "definitive English edition is complete", re: /definitive\s+english\s+edition\s+is\s+complete/i },
    { label: "game you own", re: /game\s+you\s+own/i },
    { label: "USDC royalties", re: /USDC\s+royalties/i },
    { label: "Zero Value Loss", re: /zero\s+value\s+loss/i },
    { label: "Infinity Burn", re: /infinity\s+burn/i },
    { label: "audited facial likeness", re: /audited\s+facial\s+likeness/i },
    { label: "C2PA-verified", re: /C2PA-verified/i },
    { label: "Kora Chen", re: /\bKora\s+Chen\b/i },
    { label: "Kora sister/hermana", re: /\bKora(?:\s+Vega)?\b[^.!?\n]{0,100}\b(?:sisters?|siblings?|hermanas?|hermanos?|hermanitas?|hermanastr[oa]s?)\b|\b(?:sisters?|siblings?|hermanas?|hermanos?|hermanitas?|hermanastr[oa]s?)\b[^.!?\n]{0,100}\bKora\b|\bMileo(?:\s+Chen)?['’]s\s+(?:(?:little|younger|older|big|twin)\s+)?(?:sister|sibling)\b|\bherman[ao](?:\s+(?:menor|mayor|peque[ñn][ao]|gemel[ao]))?\s+de\s+Mileo\b/i },
  ];
  function walkTextFiles(dir, out = []) {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = join(dir, entry.name);
      if (entry.isDirectory()) walkTextFiles(full, out);
      else if (/\.(html|txt|json|md|webmanifest)$/i.test(entry.name)) out.push(full);
    }
    return out;
  }
  const checkedFiles = walkTextFiles(DIST);
  for (const jsRel of ["assets/js/canon-explorer.js", "assets/js/book-quotes.js", "assets/js/universe-glossary.js", "assets/js/chapter-guide.js"]) {
    const jsDist = join(DIST, jsRel);
    if (existsSync(jsDist)) checkedFiles.push(jsDist);
  }
  for (const file of checkedFiles) {
    let text = readFileSync(file, "utf8");
    for (const allowRe of BANNED_ALLOWLIST) {
      text = text.replace(allowRe, "");
    }
    const folded = foldPolicyText(text);
    for (const { label, re } of BANNED_CLAIMS) {
      const m = text.match(re) || folded.match(re);
      if (m) {
        throw new Error(`banned claim "${label}" (${m[0]}) found in dist/${relative(DIST, file)}`);
      }
    }
  }
  console.log(`  banned-claims check OK — 0 violations across ${checkedFiles.length} output files`);

  // strict brand-separation contract on literary funnel pages, metadata, manifest & shared scripts
  const BRAND_FORBIDDEN = [
    { label: "GoalChain", re: /\bGoalChain\b/i },
    { label: "Solana", re: /\bSolana\b/i },
    { label: "tokens", re: /\btokens?\b/i },
    { label: "crypto", re: /\bcrypto\b/i },
    { label: "cripto", re: /\bcripto(?:monedas?|activos?|divisas?|s)?\b/i },
    { label: "blockchain", re: /\bblockchain\b/i },
    { label: "web3", re: /\bweb3\b/i },
    { label: "wallet", re: /\bwallet\b/i },
    { label: "billetera cripto/digital", re: /\bbilleteras?\s+(?:digital(?:es)?|cripto|web\s*3|solana)\b/i },
    { label: "Matchday", re: /\bMatchday\b/i },
    { label: "Devnet", re: /\bDevnet\b/i },
    { label: "NFT", re: /\bNFTs?\b/i },
    { label: "play.goalworld.fun", re: /play\.goalworld\.fun/i },
  ];
  const brandCleanFiles = [
    ...Array.from(LITERARY_SLUGS, (s) => `${s}.html`),
    ...Array.from(LITERARY_SLUGS, (s) => `${s}/index.html`),
    "press-pack-en.json",
    "press-pack-es.json",
    "assets/press-metadata.json",
    "assets/css/print-dossier.css",
    "data/book-faq.json",
    "data/chapter-guide.json",
    "data/dossier-snippets.json",
    "data/intent-queue-2027.json",
    "data/intent-queue-es-2027.json",
    "data/universe-canon.json",
    "data/universe-glossary.json",
    "site.webmanifest",
    "assets/js/site.js",
    "assets/js/reader-ui.js",
    "assets/js/live-feed-render.js",
    "assets/js/canon-explorer.js",
    "assets/js/book-quotes.js",
    "assets/js/universe-glossary.js",
    "assets/js/chapter-guide.js",
  ];
  for (const rel of brandCleanFiles) {
    const full = join(DIST, rel);
    if (!existsSync(full)) continue;
    const text = readFileSync(full, "utf8");
    const folded = foldPolicyText(text);
    for (const { label, re } of BRAND_FORBIDDEN) {
      const m = text.match(re) || folded.match(re);
      if (m) {
        throw new Error(`brand-separation leak "${label}" (${m[0]}) found in dist/${rel}`);
      }
    }
  }
  console.log(`  brand-separation check OK — 0 leaks across ${brandCleanFiles.length} literary files & shared scripts`);
  console.log(`  sanity OK — ${pageFiles.length} pages built into ${DIST}`);
}

build();
