#!/usr/bin/env node
// Generates per-route HTML shells after `vite build`.
//
// The SPA serves every public route through the same dist/index.html bundle
// bootstrap, so without this step every shared link (X, Discord, Slack,
// Telegram — none of which execute JavaScript) unfurls with the home-page
// title and description. This script reuses the built shell and rewrites only
// the head metadata per route (src/seo/routeMeta.json), emitting
// dist/<route>.html. vercel.json maps `/reader` -> `/reader.html` etc. (the
// filesystem serves those files directly at the `.html` twin URLs), and
// scripts/serve-dist.mjs emulates the same routing for local QA.
//
// Fails hard (non-zero exit) when the source shell or the route table drifts —
// a missing shell on a live route would 404 the funnel.
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const webappRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const distDir = path.join(webappRoot, 'dist');
const metaPath = path.join(webappRoot, 'src', 'seo', 'routeMeta.json');

function fail(msg) {
  console.error(`gen-route-shells: FAIL — ${msg}`);
  process.exit(1);
}

if (!existsSync(path.join(distDir, 'index.html'))) {
  fail('dist/index.html not found — run this after `vite build`');
}
const indexHtml = readFileSync(path.join(distDir, 'index.html'), 'utf8');
const meta = JSON.parse(readFileSync(metaPath, 'utf8'));

if (!Array.isArray(meta.routes) || meta.routes.length === 0) {
  fail('routeMeta.json has no routes');
}

function replaceTag(html, pattern, replacement, label, routePath) {
  const re = new RegExp(pattern);
  if (!re.test(html)) {
    fail(`could not find ${label} in the built index.html (route ${routePath})`);
  }
  return html.replace(re, replacement);
}

function buildShell(entry) {
  const canonical =
    entry.path === '/' ? `${meta.siteUrl}/` : `${meta.siteUrl}${entry.path}`;
  let html = indexHtml;

  html = replaceTag(
    html,
    '<title>[^<]*</title>',
    `<title>${entry.title}</title>`,
    '<title>',
    entry.path,
  );
  html = replaceTag(
    html,
    '<meta name="description" content="[^"]*"\\s*/>',
    `<meta name="description" content="${entry.description}" />`,
    'meta description',
    entry.path,
  );
  html = replaceTag(
    html,
    '<meta property="og:url" content="[^"]*"\\s*/>',
    `<meta property="og:url" content="${canonical}" />`,
    'og:url',
    entry.path,
  );
  html = replaceTag(
    html,
    '<meta property="og:title" content="[^"]*"\\s*/>',
    `<meta property="og:title" content="${entry.title}" />`,
    'og:title',
    entry.path,
  );
  html = replaceTag(
    html,
    '<meta property="og:description" content="[^"]*"\\s*/>',
    `<meta property="og:description" content="${entry.description}" />`,
    'og:description',
    entry.path,
  );
  html = replaceTag(
    html,
    '<meta name="twitter:title" content="[^"]*"\\s*/>',
    `<meta name="twitter:title" content="${entry.title}" />`,
    'twitter:title',
    entry.path,
  );
  html = replaceTag(
    html,
    '<meta name="twitter:description" content="[^"]*"\\s*/>',
    `<meta name="twitter:description" content="${entry.description}" />`,
    'twitter:description',
    entry.path,
  );

  const canonicalTag = `<link rel="canonical" href="${canonical}" />`;
  if (!/<link rel="canonical"/.test(html)) {
    // Anchor on the closing head tag so the canonical sits with the rest of
    // the metadata regardless of element order in index.html.
    html = replaceTag(
      html,
      '</head>',
      `    ${canonicalTag}\n  </head>`,
      '</head>',
      entry.path,
    );
  } else {
    html = replaceTag(
      html,
      '<link rel="canonical" href="[^"]*"\\s*/>',
      canonicalTag,
      'canonical link',
      entry.path,
    );
  }

  // Per-route share card (public/og/<route>.jpg, 1200x630) + alt text, so a
  // shared /reader or /presskit link unfurls with its own art instead of the
  // generic home card.
  html = replaceTag(
    html,
    '<meta property="og:image" content="[^"]*"\\s*/>',
    `<meta property="og:image" content="${meta.siteUrl}${entry.ogImage}" />\n    <meta property="og:image:alt" content="${entry.ogImageAlt}" />`,
    'og:image',
    entry.path,
  );
  html = replaceTag(
    html,
    '<meta name="twitter:image" content="[^"]*"\\s*/>',
    `<meta name="twitter:image" content="${meta.siteUrl}${entry.ogImage}" />\n    <meta name="twitter:image:alt" content="${entry.ogImageAlt}" />`,
    'twitter:image',
    entry.path,
  );

  // JSON-LD structured data (WebSite + this route's page node). Copy lives in
  // routeMeta.json — honest fields only, never invented dates or figures.
  html = replaceTag(
    html,
    '</head>',
    `    ${jsonLdTag(entry)}\n  </head>`,
    '</head>',
    entry.path,
  );
  return html;
}

function jsonLdTag(entry) {
  const canonical =
    entry.path === '/' ? `${meta.siteUrl}/` : `${meta.siteUrl}${entry.path}`;
  const graph = [
    {
      '@type': 'WebSite',
      '@id': `${meta.siteUrl}/#website`,
      name: 'GoalWorld Play',
      url: `${meta.siteUrl}/`,
      inLanguage: 'en',
      publisher: {
        '@type': 'Organization',
        name: 'GoalWorld',
        url: 'https://goalworld.fun',
      },
    },
    {
      '@type': entry.schemaType || 'WebPage',
      '@id': `${canonical}#webpage`,
      url: canonical,
      name: entry.title,
      description: entry.description,
      inLanguage: 'en',
      isPartOf: { '@id': `${meta.siteUrl}/#website` },
      primaryImageOfPage: `${meta.siteUrl}${entry.ogImage}`,
    },
  ];
  if (entry.mainEntity) {
    graph.push({
      '@id': `${canonical}#book`,
      ...entry.mainEntity,
      url: canonical,
      image: `${meta.siteUrl}${entry.ogImage}`,
    });
    graph[1].mainEntity = { '@id': `${canonical}#book` };
  }
  const jsonLd = { '@context': 'https://schema.org', '@graph': graph };
  // Escape `<` so the JSON can never terminate the script element early.
  return `<script type="application/ld+json">${JSON.stringify(jsonLd).replace(/</g, '\\u003c')}</script>`;
}

const written = [];
for (const entry of meta.routes) {
  const shell = buildShell(entry);
  if (entry.path === '/') {
    // Home already IS dist/index.html (vite output): keep it as the shell and
    // only ensure the canonical link landed.
    writeFileSync(path.join(distDir, 'index.html'), shell);
    written.push('index.html (canonical patched)');
    continue;
  }
  const name = entry.path.replace(/^\//, '');
  if (name.includes('/')) fail(`unsupported nested route path: ${entry.path}`);
  writeFileSync(path.join(distDir, `${name}.html`), shell);
  written.push(`${name}.html`);
}

// Post-condition sanity: every shell must carry its own og:url.
for (const entry of meta.routes) {
  const canonical =
    entry.path === '/' ? `${meta.siteUrl}/` : `${meta.siteUrl}${entry.path}`;
  const file =
    entry.path === '/'
      ? path.join(distDir, 'index.html')
      : path.join(distDir, `${entry.path.replace(/^\//, '')}.html`);
  const html = readFileSync(file, 'utf8');
  if (!html.includes(`content="${canonical}"`)) {
    fail(`og:url missing for ${entry.path}`);
  }
  if (!html.includes(`href="${canonical}"`)) {
    fail(`canonical missing for ${entry.path}`);
  }
  if (!html.includes(`<title>${entry.title}</title>`)) {
    fail(`title missing for ${entry.path}`);
  }
  if (!html.includes(`content="${meta.siteUrl}${entry.ogImage}"`)) {
    fail(`og:image missing for ${entry.path}`);
  }
  if (!html.includes(`content="${entry.ogImageAlt}"`)) {
    fail(`og:image:alt missing for ${entry.path}`);
  }
  if (!html.includes('<script type="application/ld+json">')) {
    fail(`JSON-LD missing for ${entry.path}`);
  }
}

console.log(`gen-route-shells: OK — ${written.length} shells: ${written.join(', ')}`);
