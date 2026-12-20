#!/usr/bin/env node
// Local static server that emulates the production Vercel routing for the
// built webapp: static files first, then the vercel.json `rewrites` in order
// (per-route meta shells, the classic-dashboard self-map, and the SPA
// catch-all). Used for pre-merge runtime QA and Lighthouse runs so the
// per-route shells are exercised through the same URLs production serves
// (`/reader` -> dist/reader.html, unknown paths -> dist/index.html).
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

function resolveFile(urlPath) {
  const clean = path.posix.normalize(urlPath).replace(/^\/+/, '');
  if (clean.startsWith('..')) return null;
  const direct = path.join(distDir, clean);
  if (clean !== '' && existsSync(direct) && statSync(direct).isFile()) return direct;
  const indexInDir = path.join(direct, 'index.html');
  if (clean !== '' && existsSync(indexInDir) && statSync(indexInDir).isFile()) return indexInDir;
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
        if (rule.source === urlPath || rule.source === `${urlPath}/`) {
          file = resolveFile(rule.destination);
          break;
        }
      }
    }
    if (!file) {
      // Production Vercel injects /_vercel/insights/script.js into the served
      // HTML; the local build has no such asset. Serve a no-op JS stub so the
      // preview behaves like production (real script, no error) instead of
      // letting the SPA catch-all return HTML for a <script> request (the
      // "Unexpected token '<'" artifact documented in the 2026-12 runs).
      if (urlPath.startsWith('/_vercel/')) {
        res.writeHead(200, { 'content-type': 'text/javascript' });
        res.end('/* local preview stub: production Vercel serves the real script */');
        return;
      }
      // Catch-all rewrite (`/((?!classic-dashboard.html).*)`) — same fallback
      // order as production: a non-matching source falls to the SPA shell.
      for (const rule of rewrites) {
        if (rule.source.startsWith('/(') || rule.source.includes('(')) {
          if (urlPath === '/classic-dashboard.html') continue;
          file = resolveFile(rule.destination);
          break;
        }
      }
    }
    if (!file) {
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
