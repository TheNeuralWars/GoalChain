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
  return JSON.stringify(obj)
    .replace(/</g, "\\u003c")
    .replace(/>/g, "\\u003e")
    .replace(/&/g, "\\u0026")
    .replace(/\u2028/g, "\\u2028")
    .replace(/\u2029/g, "\\u2029");
}

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

const BOOK_FAQ_ID_RE = /^[a-z0-9][a-z0-9-]{1,63}$/;
const BOOK_FAQ_FORBIDDEN_CHARS_RE = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F\u00AD\u200B-\u200F\u2028\u2029\u202A-\u202E\u2060-\u206F\uFEFF\u0370-\u03FF\u0400-\u04FF]/;

function assertSafeFaqText(text, fieldPath) {
  if (typeof text !== "string" || !text.trim()) {
    throw new Error(`book-faq.json: ${fieldPath} must be a non-empty string`);
  }
  if (text !== text.trim()) {
    throw new Error(`book-faq.json: ${fieldPath} has leading or trailing whitespace`);
  }
  if (BOOK_FAQ_FORBIDDEN_CHARS_RE.test(text)) {
    throw new Error(`book-faq.json: ${fieldPath} contains forbidden control, invisible, bidi, or homoglyph characters`);
  }
}

function loadAndValidateBookFaq(filePath) {
  if (!existsSync(filePath)) {
    throw new Error(`missing required FAQ data source: ${filePath}`);
  }
  const parsed = canonicalizeJson(JSON.parse(readFileSync(filePath, "utf8")));
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error("book-faq.json: root must be a JSON object");
  }
  if (parsed.schemaVersion !== "1.0.0") {
    throw new Error(`book-faq.json: unsupported schemaVersion "${parsed.schemaVersion}" (expected "1.0.0")`);
  }
  if (String(parsed.canonVersion) !== "7.1") {
    throw new Error(`book-faq.json: expected canonVersion "7.1" (got "${parsed.canonVersion}")`);
  }
  if (!parsed.section || !parsed.section.en || !parsed.section.es) {
    throw new Error("book-faq.json: missing section.en or section.es metadata");
  }
  for (const lang of ["en", "es"]) {
    assertSafeFaqText(parsed.section[lang].kicker, `section.${lang}.kicker`);
    assertSafeFaqText(parsed.section[lang].heading, `section.${lang}.heading`);
    assertSafeFaqText(parsed.section[lang].lead, `section.${lang}.lead`);
  }
  if (!parsed.categories || typeof parsed.categories !== "object" || Array.isArray(parsed.categories)) {
    throw new Error("book-faq.json: missing categories map");
  }
  for (const [catKey, catVal] of Object.entries(parsed.categories)) {
    if (!BOOK_FAQ_ID_RE.test(catKey)) {
      throw new Error(`book-faq.json: invalid category key "${catKey}"`);
    }
    if (!catVal || typeof catVal !== "object") {
      throw new Error(`book-faq.json: invalid category entry "${catKey}"`);
    }
    assertSafeFaqText(catVal.en, `categories.${catKey}.en`);
    assertSafeFaqText(catVal.es, `categories.${catKey}.es`);
  }
  if (!Array.isArray(parsed.items) || parsed.items.length < 6 || parsed.items.length > 8) {
    throw new Error(
      `book-faq.json: items must contain 6-8 entries (got ${Array.isArray(parsed.items) ? parsed.items.length : typeof parsed.items})`
    );
  }
  const seenIds = new Set();
  for (let i = 0; i < parsed.items.length; i++) {
    const item = parsed.items[i];
    if (!item || typeof item !== "object" || Array.isArray(item)) {
      throw new Error(`book-faq.json: items[${i}] must be an object`);
    }
    if (typeof item.id !== "string" || !BOOK_FAQ_ID_RE.test(item.id)) {
      throw new Error(`book-faq.json: items[${i}].id invalid ("${item.id}")`);
    }
    if (seenIds.has(item.id)) {
      throw new Error(`book-faq.json: duplicate item id "${item.id}"`);
    }
    seenIds.add(item.id);
    if (typeof item.category !== "string" || !Object.prototype.hasOwnProperty.call(parsed.categories, item.category)) {
      throw new Error(`book-faq.json: items[${i}] references unknown category "${item.category}"`);
    }
    for (const lang of ["en", "es"]) {
      if (!item[lang] || typeof item[lang] !== "object") {
        throw new Error(`book-faq.json: items[${i}].${lang} missing`);
      }
      assertSafeFaqText(item[lang].question, `items[${i}].${lang}.question`);
      assertSafeFaqText(item[lang].answer, `items[${i}].${lang}.answer`);
    }
  }
  return parsed;
}

function buildBookFaqJsonLd(faqData, canonical, lang) {
  const payload = {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    "@id": `${canonical}#faqpage`,
    url: `${canonical}#faq`,
    inLanguage: lang,
    mainEntity: faqData.items.map((item) => ({
      "@type": "Question",
      "@id": `${canonical}#faq-item-${item.id}`,
      name: item[lang].question,
      acceptedAnswer: {
        "@type": "Answer",
        text: item[lang].answer,
      },
    })),
  };
  return `<script type="application/ld+json">${safeJsonForScript(payload)}</script>`;
}

function renderBookFaqSection(faqData, lang) {
  const sec = faqData.section[lang];
  const itemsHtml = faqData.items
    .map((item, idx) => {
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
    `    <div class="btn-row book-faq-footer">`,
    footerLinks,
    `    </div>`,
    `  </div>`,
    `</section>`,
  ].join("\n");
}

function prerenderBookFaq(body, faqData, canonical, lang, slug) {
  if (!body.includes("{{BOOK_FAQ_SECTION}}") || !body.includes("{{BOOK_FAQ_JSONLD}}")) {
    throw new Error(`${slug}: missing required {{BOOK_FAQ_SECTION}} or {{BOOK_FAQ_JSONLD}} placeholder`);
  }
  return fill(body, {
    BOOK_FAQ_JSONLD: buildBookFaqJsonLd(faqData, canonical, lang),
    BOOK_FAQ_SECTION: renderBookFaqSection(faqData, lang),
  });
}

function extractBookFaqs(html) {
  const out = [];
  const re = /<details[^>]*class="[^"]*\bbook-faq-item\b[^"]*"[^>]*data-faq-id="([^"]+)"[^>]*>\s*<summary[^>]*>([\s\S]*?)<\/summary>([\s\S]*?)<\/details>/g;
  let m;
  while ((m = re.exec(html))) {
    out.push({
      id: m[1],
      q: plainText(m[2]),
      a: plainText(m[3]),
    });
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

// ---- JSON-LD structured data (schema.org) ----
// Generated from the same page source as the visible HTML so the markup can never
// drift from what visitors read (search engines require FAQ answers to be visible).

const SITE_ID = `${ORIGIN}/#website`;
const ORG_ID = `${ORIGIN}/#organization`;

const ENTITY_MAP = {
  amp: "&", lt: "<", gt: ">", quot: '"', nbsp: "\u00a0",
  mdash: "\u2014", ndash: "\u2013", hellip: "\u2026",
  rarr: "\u2192", larr: "\u2190", middot: "\u00b7", copy: "\u00a9",
  ldquo: "\u201c", rdquo: "\u201d", lsquo: "\u2018", rsquo: "\u2019",
};

function decodeEntities(s) {
  return s
    .replace(/&#x([0-9a-f]+);/gi, (all, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#(\d+);/g, (all, d) => String.fromCodePoint(Number(d)))
    .replace(/&([a-z]+);/gi, (all, name) => ENTITY_MAP[name] ?? all);
}

function plainText(html) {
  return decodeEntities(html.replace(/<[^>]*>/g, " ")).replace(/\s+/g, " ").trim();
}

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
    if (slug === "book" || slug === "es/book") {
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
      if (!/data-launch-roadmap="v7\.1"/.test(html)) {
        throw new Error(`book.html missing 2027 Launch Roadmap markup`);
      }
      const bookFaqNode = graph.find((n) => n["@type"] === "FAQPage");
      const visibleBookFaqs = extractBookFaqs(html);
      if (
        !bookFaqNode ||
        bookFaqNode.inLanguage !== "en" ||
        !Array.isArray(bookFaqNode.mainEntity) ||
        bookFaqNode.mainEntity.length !== bookFaq.items.length ||
        visibleBookFaqs.length !== bookFaq.items.length
      ) {
        throw new Error(`book.html FAQPage JSON-LD or rendered FAQ count mismatch`);
      }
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
      if (!/data-launch-roadmap="v7\.1"/.test(html)) {
        throw new Error(`es/book.html missing 2027 Launch Roadmap markup`);
      }
      const esFaqNode = graph.find((n) => n["@type"] === "FAQPage");
      const visibleEsFaqs = extractBookFaqs(html);
      if (
        !esFaqNode ||
        esFaqNode.inLanguage !== "es" ||
        !Array.isArray(esFaqNode.mainEntity) ||
        esFaqNode.mainEntity.length !== bookFaq.items.length ||
        visibleEsFaqs.length !== bookFaq.items.length
      ) {
        throw new Error(`es/book.html FAQPage JSON-LD or rendered FAQ count mismatch`);
      }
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
    }
  }

  // EN/ES Canon Explorer entity parity check between dist/universe.html and dist/es/universe.html
  if (existsSync(join(DIST, "universe.html")) && existsSync(join(DIST, "es/universe.html"))) {
    const extractEntities = (filePath) =>
      [...readFileSync(filePath, "utf8").matchAll(/data-canon-entity="([^"]+)"/g)].map((m) => m[1]).sort();
    const enEntities = extractEntities(join(DIST, "universe.html"));
    const esEntities = extractEntities(join(DIST, "es/universe.html"));
    if (!enEntities.length || JSON.stringify(enEntities) !== JSON.stringify(esEntities)) {
      throw new Error(
        `Canon Explorer entity parity drift: EN=${JSON.stringify(enEntities)} vs ES=${JSON.stringify(esEntities)}`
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
  const foldPolicyText = (raw) =>
    String(raw)
      .normalize("NFKC")
      .replace(/[\u200B-\u200F\u202A-\u202E\u2060\u00AD\uFEFF]/g, "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
  const BANNED_ALLOWLIST = [/\bno\s+yield\b/gi];
  const BANNED_CLAIMS = [
    { label: "pre-order", re: /\bpre[-\s]?orders?\b/i },
    { label: "preventa", re: /\bpre[-\s]?ventas?\b/i },
    { label: "prerreserva", re: /\bprerreservas?\b/i },
    { label: "available now", re: /\b(?:available\s+(?:now|today)|out\s+now|ya\s+disponible|disponible\s+(?:ya|ahora|hoy))\b/i },
    { label: "Amazon", re: /\bAmazon\b/i },
    { label: "Kindle", re: /\bKindle\b/i },
    { label: "KDP", re: /\bKDP\b/i },
    { label: "Barnes & Noble", re: /\bBarnes\s*(?:&(?:amp;)?|and)\s*Noble\b/i },
    { label: "Apple Books", re: /\bApple\s+Books\b/i },
    { label: "Gumroad", re: /\bGumroad\b/i },
    { label: "Kobo", re: /\bKobo\b/i },
    { label: "Audible", re: /\bAudible\b/i },
    { label: "IngramSpark", re: /\bIngramSpark\b/i },
    { label: "Draft2Digital", re: /\bDraft2Digital\b/i },
    { label: "Google Play Books", re: /\bGoogle\s+Play\s+Books\b/i },
    { label: "Smashwords", re: /\bSmashwords\b/i },
    { label: "Bookshop.org", re: /\bBookshop(?:\.org)?\b/i },
    { label: "Nook", re: /\bNook\b/i },
    { label: "Spanish retail store", re: /\b(?:Casa\s+del\s+Libro|Buscalibre|Mercado\s+Libre)\b/i },
    { label: "AI voice / TTS", re: /\bAI\s+voices?\b|\bvoces?\s+(?:de\s+|con\s+)?IA\b|\bTTS\b/i },
    { label: "exact 2027 launch date", re: /\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?2027\b|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?,?\s+2027\b|\b(?:\d{1,2}\s+de\s+)?(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre)(?:\s+de|\s+del)?\s+2027\b|\b2027-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?\b|\b(?:Q|T)[1-4]\s*(?:of\s+|de\s+)?2027\b/i },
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
  for (const jsRel of ["assets/js/canon-explorer.js", "assets/js/book-quotes.js"]) {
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
    "data/dossier-snippets.json",
    "data/intent-queue-2027.json",
    "data/intent-queue-es-2027.json",
    "data/universe-canon.json",
    "site.webmanifest",
    "assets/js/site.js",
    "assets/js/reader-ui.js",
    "assets/js/live-feed-render.js",
    "assets/js/canon-explorer.js",
    "assets/js/book-quotes.js",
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
