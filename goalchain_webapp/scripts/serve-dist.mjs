#!/usr/bin/env node
// Local static server that emulates the production Vercel routing for the
// built webapp: static files first, then the vercel.json `rewrites` in order
// (the classic-dashboard self-map, per-route meta shells, and the explicit SPA
// route whitelist). Used for pre-merge runtime QA and Lighthouse runs so the
// per-route shells are exercised through the same URLs production serves
// (`/reader` -> dist/reader.html, unknown paths -> dist/404.html with a real
// HTTP 404 — same as Vercel serving the static 404.html for unmatched paths).
//
// Usage: node scripts/serve-dist.mjs [port]   (default 4173)
import { createServer } from 'node:http';
import { existsSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const webappRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const distDir = path.join(webappRoot, 'dist');

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript',
  '.mjs': 'text/javascript',
  '.css': 'text/css',
  '.json': 'application/json',
  '.txt': 'text/plain; charset=utf-8',
  '.xml': 'application/xml',
  '.webp': 'image/webp',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
  '.wasm': 'application/wasm',
  '.map': 'application/json',
};

function loadRewrites() {
  const raw = JSON.parse(readFileSync(path.join(webappRoot, 'vercel.json'), 'utf8'));
  return Array.isArray(raw.rewrites) ? raw.rewrites : [];
}

// Match one vercel.json rewrite `source` against a URL path. The app uses two
// shapes: exact strings (`/estadio`) and bare `(.*)` capture groups
// (`/perfil/(.*)`, `/reader/(.*)`) — the same PCRE-like shapes Vercel matches
// with optional trailing slash. Anything else is rejected loudly so a future
// source shape can't silently mis-emulate production.
function sourceMatches(source, urlPath) {
  if (!source.includes('(')) {
    return source === urlPath || `${source}/` === urlPath;
  }
  if (!/^\/[a-z0-9-./]*\/\(\.\*\)$/i.test(source)) {
    throw new Error(`serve-dist: unsupported rewrite source shape ${JSON.stringify(source)}`);
  }
  return new RegExp(`^${source}/?$`).test(urlPath);
}

function resolveFile(urlPath) {
  const clean = path.posix.normalize(urlPath).replace(/^\/+/, '');
  if (clean.startsWith('..')) return null;
  const direct = path.join(distDir, clean);
  if (clean !== '' && existsSync(direct) && statSync(direct).isFile()) return direct;
  // Directory URLs resolve to their index.html — including the root `/`
  // (Vercel serves dist/index.html for `/` as a plain filesystem hit).
  const indexInDir = path.join(direct, 'index.html');
  if (existsSync(indexInDir) && statSync(indexInDir).isFile()) return indexInDir;
  return null;
}

export function createDistServer() {
  const rewrites = loadRewrites();
  return createServer((req, res) => {
    const urlPath = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
    let file = resolveFile(urlPath);
    if (!file) {
      // Vercel: rewrites are evaluated in order after the filesystem misses.
      for (const rule of rewrites) {
        if (sourceMatches(rule.source, urlPath)) {
          file = resolveFile(rule.destination);
          break;
        }
      }
    }
    if (!file) {
      // Production Vercel injects /_vercel/insights/script.js into the served
      // HTML; the local build has no such asset. Serve a no-op JS stub so the
      // preview behaves like production (real script, no error) instead of
      // letting a missing asset 404 (the "Unexpected token '<'" artifact
      // documented in the 2026-12 runs).
      if (urlPath.startsWith('/_vercel/')) {
        res.writeHead(200, { 'content-type': 'text/javascript' });
        res.end('/* local preview stub: production Vercel serves the real script */');
        return;
      }
      // No filesystem hit and no rewrite matched → the request is a genuine
      // 404. Vercel serves the static dist/404.html with a real 404 status for
      // unmatched paths; mirror that exactly.
      const notFoundPage = path.join(distDir, '404.html');
      if (existsSync(notFoundPage)) {
        res.writeHead(404, { 'content-type': MIME['.html'] });
        res.end(readFileSync(notFoundPage));
        return;
      }
      res.writeHead(404, { 'content-type': 'text/plain' });
      res.end('not found');
      return;
    }
    res.writeHead(200, {
      'content-type': MIME[path.extname(file).toLowerCase()] || 'application/octet-stream',
    });
    res.end(readFileSync(file));
  });
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const port = Number(process.argv[2] || 4173);
  if (!existsSync(path.join(distDir, 'index.html'))) {
    console.error('serve-dist: dist/index.html missing — run `npm run build` first');
    process.exit(1);
  }
  createDistServer().listen(port, '127.0.0.1', () => {
    console.log(`serve-dist: http://127.0.0.1:${port} (dist + vercel.json rewrites)`);
  });
}
