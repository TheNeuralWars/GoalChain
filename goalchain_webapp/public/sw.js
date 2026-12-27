/**
 * GoalChain Service Worker — sw.js
 * Cache strategy: stale-while-revalidate for assets, network-first for API.
 * Non-blocking by design — errors are logged, never throw.
 *
 * Offline contract (2026-12-27): every path through the fetch handler must
 * resolve to a real Response — a cached one, a network one, or the 503
 * offlineResponse() fallback. Never `undefined`, never a rejected promise:
 * `respondWith` receiving either turns into a hard network error instead of a
 * graceful offline answer. Only `res.ok` responses are ever cached — a cached
 * 404/5xx navigation would be served as if it were the page.
 */

const CACHE_NAME = 'goalchain-v4';
const ASSET_URLS = [
  '/',
  '/index.html',
  '/manifest.json',
  '/assets/data/players.json?v=20261123',
];

// Guaranteed non-network fallback — every offline path ends in one of these.
const offlineResponse = () =>
  new Response('Offline', {
    status: 503,
    statusText: 'Offline',
    headers: { 'Content-Type': 'text/plain; charset=utf-8' },
  });

// ─── Install: pre-cache critical assets ────────────────────────────────────
self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      // Best-effort pre-cache — don't fail SW if some assets are missing.
      return cache.addAll(ASSET_URLS).catch((err) => {
        console.warn('[SW] Pre-cache failed (non-fatal):', err);
      });
    })
  );
  // Activate immediately without waiting for old tabs to close.
  self.skipWaiting();
});

// ─── Activate: prune old caches ─────────────────────────────────────────────
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((k) => k !== CACHE_NAME)
          .map((k) => {
            console.log('[SW] Deleting old cache:', k);
            return caches.delete(k);
          })
      )
    ).then(() => {
      // Take control of all pages immediately.
      self.clients.claim();
    })
  );
});

// ─── Fetch: network-first for navigations/API, stale-while-revalidate for assets
self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);

  // Only handle GETs from same origin or known CDN domains.
  if (request.method !== 'GET') return;
  if (url.origin !== self.location.origin &&
      !url.hostname.includes('solana') &&
      !url.hostname.includes('github.com')) return;

  // Navigations: network-first. A cached index.html would reference stale
  // asset hashes after a deploy and break the first paint.
  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request)
        .then((res) => {
          // Only cache real pages — never a 404/5xx error response.
          if (res.ok) {
            const clone = res.clone();
            caches.open(CACHE_NAME)
              .then((cache) => cache.put(request, clone))
              .catch(() => {});
          }
          return res;
        })
        .catch(() =>
          caches
            .match(request)
            .then((m) => m || caches.match('/index.html'))
            .then((m) => m || offlineResponse())
        )
    );
    return;
  }

  // API calls: network-first, fall back to cache.
  if (url.pathname.startsWith('/api/')) {
    event.respondWith(
      fetch(request)
        .then((res) => {
          if (res.ok) {
            const clone = res.clone();
            caches.open(CACHE_NAME)
              .then((c) => c.put(request, clone))
              .catch(() => {});
          }
          return res;
        })
        .catch(() => caches.match(request).then((m) => m || offlineResponse()))
    );
    return;
  }

  // Static assets: stale-while-revalidate.
  event.respondWith(
    caches.open(CACHE_NAME).then(async (cache) => {
      const cached = await cache.match(request);
      const networkFetch = fetch(request).then((res) => {
        if (res.ok) cache.put(request, res.clone()).catch(() => {});
        return res;
      }).catch(() => null);

      // Return cached version immediately; update cache in background.
      if (cached) {
        networkFetch.catch(() => {}); // non-blocking background refresh
        return cached;
      }
      // No cache — wait for the network; if it fails, answer with a Response
      // (a raw `null` here would make respondWith throw a TypeError).
      return networkFetch.then((res) => res || offlineResponse());
    })
  );
});

// ─── Message: allow app to trigger cache purge ──────────────────────────────
self.addEventListener('message', (event) => {
  if (event.data === 'skipWaiting') self.skipWaiting();
});
