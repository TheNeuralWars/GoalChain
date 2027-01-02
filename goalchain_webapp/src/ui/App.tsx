import React, { useEffect } from 'react';
import { BrowserRouter, Routes, Route, useParams, Link, useLocation, useNavigate } from 'react-router-dom';

import { LanguageProvider, useTranslation } from '../i18n/index';
import type { TranslationKeys } from '../i18n/translations';
import { UserProvider } from '../contexts/UserContext';
import { WalletGateProvider, WalletGateBridge, WalletRequired } from '../wallet/gate';
import { ROUTE_META, matchRouteMeta, normalizeRoutePath } from '../seo/routeSeo';

import { PlayLayout, RouteFallback } from './PlayLayout';
import { DashboardGrid } from './DashboardGrid';
import { LandingPage } from './LandingPage';
import { ClassicHub } from './ClassicHub';
import { EstadioPortal } from './EstadioPortal';
import { lazyRoute } from './routeChunk';
// Heavy route portals are lazy: each lands in an on-demand chunk so the
// first-paint JS stays small (booksData.ts lore + portal bundles stay out).
// lazyRoute keeps the chunks prefetchable — see the wallet-gated pages below.
// EstadioPortal is the deliberate exception: its wrapper chunk is ~1.5 kB and
// its own sub-panels are lazy, so bundling it into the main chunk costs almost
// nothing while removing a critical-path round trip — on direct entry the
// whole shell used to render the "Loading…" fallback until that tiny chunk
// arrived, which made the portal <h1> the late LCP element on /estadio
// (auto-improve 2026-12-23; its static imports — gate/i18n/tabMemory — are
// already in the eager bundle, so no @solana code leaks into it).
const DeFiPortal = lazyRoute(() => import('./DeFiPortal').then(m => ({ default: m.DeFiPortal })));
const ClubPortal = lazyRoute(() => import('./ClubPortal').then(m => ({ default: m.ClubPortal })));
const MarketingControlCenter = lazyRoute(() => import('./MarketingControlCenter').then(m => ({ default: m.MarketingControlCenter })));
const PressKit = lazyRoute(() => import('./PressKit').then(m => ({ default: m.PressKit })));
const GenesisCollectionGallery = lazyRoute(() => import('./GenesisCollectionGallery').then(m => ({ default: m.GenesisCollectionGallery })));
const CorporateAutopilot = lazyRoute(() => import('./CorporateAutopilot').then(m => ({ default: m.CorporateAutopilot })));
const TokenizedAgentsDashboard = lazyRoute(() => import('./TokenizedAgentsDashboard').then(m => ({ default: m.TokenizedAgentsDashboard })));
const GoalWorldPortal = lazyRoute(() => import('./GoalWorldPortal').then(m => ({ default: m.GoalWorldPortal })));
const KindleReader = lazyRoute(() => import('./KindleReader').then(m => ({ default: m.KindleReader })));
const AuthorStudio = lazyRoute(() => import('./AuthorStudio').then(m => ({ default: m.AuthorStudio })));
const StakingBurnDashboard = lazyRoute(() => import('./StakingBurnDashboard').then(m => ({ default: m.StakingBurnDashboard })));
// Wallet-gated pages are lazy: their @solana/* imports land in on-demand chunks.
const CreateUser = lazyRoute(() => import('./CreateUser').then(m => ({ default: m.CreateUser })));
const UserProfile = lazyRoute(() => import('./UserProfile').then(m => ({ default: m.UserProfile })));

function PlayPage({
  titleKey,
  children,
  align = 'center',
}: {
  titleKey: keyof TranslationKeys;
  children: React.ReactNode;
  align?: 'center' | 'left';
}) {
  const { t } = useTranslation();
  return (
    <div className="play-page play-page--grid">
      <div className="play-page-hero play-page-hero--compact">
        <h1>{t(titleKey)}</h1>
      </div>
      <main className={`play-page-main play-page-main--${align}`}>{children}</main>
    </div>
  );
}

// Wallet-gated lazy pages prefetch their chunk as soon as the page mounts —
// in parallel with the wallet stack chunk that <WalletRequired> kicks off in
// the same commit. Without this, React.lazy only renders (and thus fetches)
// after the wallet stack finishes loading, so the two chunks load strictly
// serially — the direct-entry waterfall behind the slow /perfil/:username LCP.
// Prefetching any earlier (main-chunk eval) would pull the page's @solana/*
// deps into the critical font/locale phase and cost more than it saves.
const ProfilePage = () => {
  const { username } = useParams<{ username: string }>();
  useEffect(() => {
    UserProfile.prefetch();
  }, []);
  return (
    <WalletRequired>
      <UserProfile username={username} />
    </WalletRequired>
  );
};

const CreateUserPage = () => {
  useEffect(() => {
    CreateUser.prefetch();
  }, []);
  return (
    <WalletRequired>
      <CreateUser />
    </WalletRequired>
  );
};

const ReaderPage = () => {
  const { bookId, chapter } = useParams<{ bookId?: string; chapter?: string }>();
  return (
    <KindleReader
      initialBookId={bookId || 'the-neural-wars-book-1'}
      initialChapterParam={chapter}
      syncAddressBar
    />
  );
};

// RouteFallback now lives in PlayLayout.tsx (shared with the route-content
// boundary that keeps the shell painted while lazy chunks load).

// Catch-all: any URL that matches no route renders this instead of a blank
// page. Client-side navigations (and direct loads of the whitelisted SPA
// routes in vercel.json) land here for typos; direct loads of unknown URLs
// never reach the SPA at all — Vercel serves the static 404.html with a real
// HTTP 404 (see public/404.html).
function NotFound() {
  const { t } = useTranslation();
  const linkStyle: React.CSSProperties = {
    display: 'inline-block',
    padding: '0.65rem 1.35rem',
    borderRadius: '999px',
    border: '1px solid rgba(255, 255, 255, 0.14)',
    color: '#f4f4f6',
    textDecoration: 'none',
    fontWeight: 700,
    fontSize: '0.95rem',
  };
  const primaryStyle: React.CSSProperties = {
    ...linkStyle,
    background: 'linear-gradient(120deg, #f1c26b, #e5a93c 55%, #d98a3a)',
    color: '#14100a',
    border: '1px solid transparent',
  };
  return (
    <PlayPage titleKey="route_notfound_title" align="center">
      <p style={{ color: 'rgba(240, 240, 245, 0.78)', maxWidth: '46ch', margin: '0 auto 1.5rem' }}>
        {t('route_notfound_body')}
      </p>
      <nav aria-label={t('route_notfound_title')} style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem', justifyContent: 'center' }}>
        <Link to="/" style={primaryStyle}>{t('route_notfound_home')}</Link>
        <Link to="/estadio" style={linkStyle}>{t('nav_fixtures')}</Link>
        <Link to="/club" style={linkStyle}>{t('nav_myclub')}</Link>
      </nav>
    </PlayPage>
  );
}

// Keeps the running SPA consistent with the static per-route head shells
// (scripts/gen-route-shells.mjs): the tab title follows the route on
// client-side navigation, and direct loads of the shell twin URLs
// (`/reader.html`, …) redirect to the clean route so both URLs share one
// canonical path. `/classic-dashboard.html` is a real static page and is
// never touched.
function RouteSeoEffects() {
  const location = useLocation();
  const navigate = useNavigate();
  useEffect(() => {
    const { pathname, search, hash } = location;
    if (pathname.endsWith('.html') && pathname !== '/classic-dashboard.html') {
      const clean = normalizeRoutePath(pathname);
      if (matchRouteMeta(clean)) {
        navigate(clean + search + hash, { replace: true });
        return;
      }
    }
    const entry = matchRouteMeta(pathname);
    document.title = entry ? entry.title : ROUTE_META.defaultTitle;
  }, [location, navigate]);
  return null;
}

function App() {
  return (
    <LanguageProvider>
      <UserProvider>
        <WalletGateProvider>
          <BrowserRouter>
            <RouteSeoEffects />
            <WalletGateBridge>
              <React.Suspense fallback={<RouteFallback />}>
                <Routes>
                  <Route element={<PlayLayout />}>
                    <Route
                      path="/"
                      element={<LandingPage />}
                    />
                    <Route
                      path="/dashboard"
                      element={
                        <PlayPage titleKey="route_home" align="left">
                          <DashboardGrid />
                        </PlayPage>
                      }
                    />
                    <Route
                      path="/estadio"
                      element={
                        <PlayPage titleKey="route_estadio" align="left">
                          <EstadioPortal />
                        </PlayPage>
                      }
                    />
                    <Route
                      path="/defi"
                      element={
                        <PlayPage titleKey="route_defi" align="left">
                          <DeFiPortal />
                        </PlayPage>
                      }
                    />
                    <Route
                      path="/club"
                      element={
                        <PlayPage titleKey="route_club" align="left">
                          <ClubPortal />
                        </PlayPage>
                      }
                    />
                    <Route
                      path="/goalworld"
                      element={
                        <PlayPage titleKey="route_goalworld" align="left">
                          <GoalWorldPortal />
                        </PlayPage>

                      }
                    />
                    <Route
                      path="/staking"
                      element={
                        <React.Suspense fallback={<div style={{ color: '#64748b', padding: '2rem', textAlign: 'center' }}>Loading Staking Dashboard...</div>}>
                          <PlayPage titleKey="route_staking" align="left">
                            <StakingBurnDashboard />
                          </PlayPage>
                        </React.Suspense>
                      }
                    />
                    <Route
                      path="/marketing-control"
                      element={
                        <PlayPage titleKey="route_marketing" align="left">
                          <MarketingControlCenter />
                        </PlayPage>
                      }
                    />
                    <Route
                      path="/autopilot"
                      element={
                        <PlayPage titleKey="route_autopilot" align="left">
                          <CorporateAutopilot />
                        </PlayPage>
                      }
                    />
                    <Route
                      path="/agents"
                      element={
                        <PlayPage titleKey="route_agents" align="left">
                          <TokenizedAgentsDashboard />
                        </PlayPage>
                      }
                    />
                    <Route
                      path="/presskit"
                      element={
                        <PlayPage titleKey="route_presskit" align="left">
                          <PressKit />
                        </PlayPage>
                      }
                    />
                    <Route
                      path="/coleccion"
                      element={
                        <PlayPage titleKey="route_collection" align="left">
                          <GenesisCollectionGallery />
                        </PlayPage>
                      }
                    />
                    <Route path="/hub" element={<ClassicHub />} />
                    <Route path="/crear-usuario" element={<CreateUserPage />} />
                    <Route path="/perfil/:username" element={<ProfilePage />} />
                    <Route path="/reader" element={<ReaderPage />} />
                    <Route path="/reader/:bookId" element={<ReaderPage />} />
                    <Route path="/reader/:bookId/:chapter" element={<ReaderPage />} />
                    <Route path="/read" element={<ReaderPage />} />
                    <Route path="/studio" element={<AuthorStudio />} />
                    <Route path="/editorial" element={<AuthorStudio />} />
                    <Route path="*" element={<NotFound />} />
                  </Route>
                </Routes>
              </React.Suspense>
            </WalletGateBridge>
          </BrowserRouter>
        </WalletGateProvider>
      </UserProvider>
    </LanguageProvider>
  );
}

export default App;