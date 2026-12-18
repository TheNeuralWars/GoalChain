/**
 * Wallet warm-up route policy (auto-improve 2026-12-18).
 *
 * The wallet provider stack (`./WalletProviders`: @solana/* + wallet-adapter UI
 * + its DM Sans web font, ~160 kB gzip together) is a lazy chunk. It is warmed
 * at idle on wallet-relevant routes so the one-time full-app provider swap (see
 * `WalletGateBridge`) lands before user interaction instead of swallowing a
 * click. On wallet-free routes that warm-up only added bytes: a plain `/reader`
 * visit downloaded the whole stack (and a 37 kB Google-Fonts woff2) to serve a
 * header Connect button that is never touched during reading.
 *
 * These routes are wallet-free by construction: their content modules import no
 * wallet APIs (KindleReader, AuthorStudio, PressKit — `src/ui/`), the only
 * wallet UI is the header Connect button, and that button already preloads the
 * stack on hover/focus and queues the modal on click (`ConnectButton`).
 *
 * KEEP THIS LIST IN SYNC with the route table in `src/ui/App.tsx` (the reader /
 * studio / presskit routes). A route missing from this list keeps today's
 * behavior (warm at idle) — the safe default.
 */
export function isWalletFreeRoute(pathname: string): boolean {
  const p = pathname.length > 1 && pathname.endsWith('/') ? pathname.slice(0, -1) : pathname;
  return (
    p === '/read' || // KindleReader alias
    p === '/reader' ||
    p.startsWith('/reader/') || // /reader/:bookId deep links
    p === '/studio' || // AuthorStudio
    p === '/editorial' || // AuthorStudio alias
    p === '/presskit'
  );
}
