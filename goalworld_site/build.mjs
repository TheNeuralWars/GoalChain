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

const NAV_KEYS = ["BOOK", "UNIVERSE", "CINEMA", "STUDIO", "LIVE", "ROADMAP", "ABOUT", "FAQ", "PRESS", "COLLECT"];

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

const LITERARY_PULSE_SLUGS = new Set(["book", "universe", "press", "reader", "dossier", "cinema"]);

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
  const graph = [
    {
      "@type": "WebPage",
      "@id": `${canonical}#webpage`,
      url: canonical,
      name: meta.title,
      description: meta.description,
      inLanguage: "en",
      isPartOf: { "@id": SITE_ID },
    },
  ];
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
  // Escape HTML/script-breaking characters so the payload can never terminate <script> early.
  return safeJsonForScript({ "@context": "https://schema.org", "@graph": graph });
}

function build() {
  rmSync(DIST, { recursive: true, force: true });
  mkdirSync(DIST, { recursive: true });

  const layout = readFileSync(join(SRC, "layout.html"), "utf8");
  const pageFiles = readdirSync(join(SRC, "pages")).filter((f) => f.endsWith(".html"));
  const pages = pageFiles.map((f) => parsePage(join(SRC, "pages", f)));

  const feedPath = join(SRC, "data/live-feed.json");
  const feed = existsSync(feedPath) ? JSON.parse(readFileSync(feedPath, "utf8")) : null;
  const liveR = feed ? loadLiveRenderer() : null;

  const universePath = join(SRC, "data/universe-canon.json");
  const universeCanon = existsSync(universePath) ? JSON.parse(readFileSync(universePath, "utf8")) : null;
  const universeR = universeCanon ? loadUniverseRenderer() : null;

  const sitemap = [];
  for (const { meta, body } of pages) {
    const slug = meta.slug;
    const isHome = slug === "index";
    const isReaderSurface = slug === "book" || slug === "universe";
    const canonical = isHome ? `${ORIGIN}/` : `${ORIGIN}/${slug}.html`;
    const nav = Object.fromEntries(NAV_KEYS.map((k) => [`NAV_${k}`, meta.nav === k ? ' aria-current="page"' : ""]));
    const jsonLd = buildJsonLd(slug, canonical, meta, body);
    let bodyOut = feed ? prerenderLive(body, feed, liveR, slug) : body;
    if (slug === "universe" && universeCanon && universeR) {
      bodyOut = prerenderUniverse(bodyOut, universeCanon, universeR);
    }
    const stickyCta =
      slug === "book"
        ? '<div class="sticky-cta" aria-hidden="false"><a class="btn btn-primary" href="#sample">Read Ch. 1 free</a><a class="btn btn-secondary" href="#waitlist">Join waitlist</a></div>'
        : slug === "universe"
        ? '<div class="sticky-cta" aria-hidden="false"><a class="btn btn-primary" href="/book.html#sample">Read Ch. 1 free</a><a class="btn btn-secondary" href="/book.html#waitlist">Join waitlist</a></div>'
        : '<div class="sticky-cta" aria-hidden="false"><a class="btn btn-primary" href="/book.html#sample">Read Book 1 free</a><a class="btn btn-secondary" href="https://play.goalworld.fun/">Play</a></div>';
    const ogImageAlt =
      slug === "book"
        ? "The Neural Wars: Fractured Code by Nico Pez — GoalWorld Story &amp; Cinema Studio."
        : slug === "universe"
        ? "The Neural Wars Universe Atlas &amp; Timeline — GoalWorld Story &amp; Cinema Studio."
        : "GoalWorld — World of Achievements. The Neural Wars saga, Matchday and AI Cinema.";
    const footerExploreExtra = isReaderSurface
      ? ""
      : '\n              <li><a href="https://play.goalworld.fun/">Matchday Lab (Devnet) &#8599;</a></li>';
    const footerCommunityExtra = isReaderSurface
      ? ""
      : '\n              <li><a href="https://github.com/TheNeuralWars/GoalChain">GitHub</a></li>';
    const extraScripts = Array.isArray(meta.scripts)
      ? meta.scripts.map((src) => `<script src="${src}" defer></script>`).join("\n    ")
      : "";
    const html = fill(layout, {
      TITLE: meta.title,
      DESC: meta.description,
      CANONICAL: canonical,
      OG_IMAGE_ALT: ogImageAlt,
      PRELOAD: meta.preload || "",
      JSONLD: jsonLd ? `<script type="application/ld+json">${jsonLd}</script>` : "",
      EXTRA_SCRIPTS: extraScripts,
      BODY: bodyOut,
      STICKY_CTA: stickyCta,
      FOOTER_EXPLORE_EXTRA: footerExploreExtra,
      FOOTER_COMMUNITY_EXTRA: footerCommunityExtra,
      ...nav,
    });

    const outFile = join(DIST, `${slug}.html`);
    writeFileSync(outFile, html);
    if (!isHome && slug !== "404") {
      mkdirSync(join(DIST, slug), { recursive: true });
      writeFileSync(join(DIST, slug, "index.html"), html);
    }
    if (slug !== "404") sitemap.push({ loc: canonical, priority: isHome ? "1.0" : "0.7" });
    console.log(`  page  ${slug}.html${!isHome && slug !== "404" ? ` + ${slug}/` : ""}  (${(html.length / 1024).toFixed(1)} KB)`);
  }

  // static files
  copyFileSync(join(SRC, "robots.txt"), join(DIST, "robots.txt"));
  copyFileSync(join(SRC, "site.webmanifest"), join(DIST, "site.webmanifest"));
  copyFileSync(join(SRC, "llms.txt"), join(DIST, "llms.txt"));
  cpSync(join(SRC, ".well-known"), join(DIST, ".well-known"), { recursive: true });
  cpSync(join(SRC, "assets"), join(DIST, "assets"), { recursive: true });
  // live feed: editable data, served same-origin at /data/live-feed.json (fetched at runtime)
  if (existsSync(join(SRC, "data"))) cpSync(join(SRC, "data"), join(DIST, "data"), { recursive: true });

  // sitemap
  const urls = sitemap
    .map((u) => `  <url>\n    <loc>${u.loc}</loc>\n    <lastmod>${BUILD_DATE}</lastmod>\n    <priority>${u.priority}</priority>\n  </url>`)
    .join("\n");
  writeFileSync(
    join(DIST, "sitemap.xml"),
    `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls}\n</urlset>\n`
  );
  console.log(`  sitemap.xml  (${sitemap.length} urls, lastmod ${BUILD_DATE})`);

  // best-effort press zip (not required for the site to work)
  try {
    const pressDir = join(DIST, "assets/img/press");
    execFileSync("python3", [join(HERE, "tools/make_press_zip.py"), pressDir], { stdio: "pipe" });
    const zSize = statSync(join(pressDir, "press-kit.zip")).size;
    console.log(`  press-kit.zip  (${(zSize / 1024).toFixed(0)} KB)`);
  } catch {
    console.log("  press-kit.zip  SKIPPED (python3 unavailable) — individual files still served");
  }

  // sanity: no unresolved placeholders
  for (const f of readdirSync(DIST)) {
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
    if (f === "index.html") {
      for (const t of ["Organization", "WebSite"]) {
        if (!graph.some((n) => n["@type"] === t)) throw new Error(`index.html missing ${t} node`);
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

  // banned-claims contract: fail build if output contains unverified/banned claims
  const BANNED_ALLOWLIST = [/\bno\s+yield\b/gi];
  const BANNED_CLAIMS = [
    { label: "pre-order", re: /\bpre-order\b/i },
    { label: "preorder", re: /\bpreorder\b/i },
    { label: "prerreserva", re: /\bprerreserva\b/i },
    { label: "available on Kindle", re: /available\s+on\s+kindle/i },
    { label: "KDP", re: /\bKDP\b/i },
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
  for (const file of checkedFiles) {
    let text = readFileSync(file, "utf8");
    for (const allowRe of BANNED_ALLOWLIST) {
      text = text.replace(allowRe, "");
    }
    for (const { label, re } of BANNED_CLAIMS) {
      const m = text.match(re);
      if (m) {
        throw new Error(`banned claim "${label}" (${m[0]}) found in dist/${relative(DIST, file)}`);
      }
    }
  }
  console.log(`  banned-claims check OK — 0 violations across ${checkedFiles.length} output files`);
  console.log(`  sanity OK — ${pageFiles.length} pages built into ${DIST}`);
}

build();
