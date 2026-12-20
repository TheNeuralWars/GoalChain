// Per-route head metadata for the public app routes.
//
// The Vercel SPA rewrite (plus the per-route shell rewrites in vercel.json)
// serves a static HTML shell per public route — see scripts/gen-route-shells.mjs,
// which reads the same src/seo/routeMeta.json to emit dist/<route>.html with
// route-specific <title> / description / Open Graph / Twitter / canonical tags.
// Crawlers and link unfurlers (X, Discord, Slack, Telegram) never execute the
// SPA, so those static tags are what a shared /reader or /presskit link shows.
//
// This module keeps the running SPA consistent with the shell: the tab title
// follows the route on client-side navigation, and direct loads of the shell
// twin URLs (`/reader.html`, …) redirect to the clean route so both URLs share
// one canonical path.
import routeMeta from './routeMeta.json';

export interface RouteMetaEntry {
  path: string;
  title: string;
  description: string;
}

export const ROUTE_META: {
  siteUrl: string;
  defaultTitle: string;
  routes: RouteMetaEntry[];
} = routeMeta;

/** Canonical path form for matching: no trailing slash, no `.html` twin suffix. */
export function normalizeRoutePath(pathname: string): string {
  let p = pathname.replace(/\/+$/, '');
  if (p === '') p = '/';
  if (p.length > 5 && p.endsWith('.html')) p = p.slice(0, -'.html'.length);
  return p;
}

/** Route meta for a pathname, or null when the route has no public shell. */
export function matchRouteMeta(pathname: string): RouteMetaEntry | null {
  const clean = normalizeRoutePath(pathname);
  const exact = ROUTE_META.routes.find((r) => r.path === clean);
  if (exact) return exact;
  // Parameterized reader deep links (`/reader/:bookId`) share the /reader meta.
  if (clean.startsWith('/reader/')) {
    return ROUTE_META.routes.find((r) => r.path === '/reader') ?? null;
  }
  return null;
}

/** Absolute canonical URL for a route entry. */
export function canonicalUrlFor(entry: RouteMetaEntry): string {
  return entry.path === '/'
    ? `${ROUTE_META.siteUrl}/`
    : `${ROUTE_META.siteUrl}${entry.path}`;
}
