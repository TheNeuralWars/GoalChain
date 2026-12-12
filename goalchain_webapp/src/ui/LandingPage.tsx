import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from '../i18n/index';
import { useWalletGate } from '../wallet/gate';
import './landing.css';
// Build-time live board data (goalworld.fun serves it without CORS headers, so a
// runtime cross-origin fetch would fail). Single source: goalworld_site/src/data/.
import liveFeed from '../../../goalworld_site/src/data/live-feed.json';

const HOW_IT_WORKS = [
  {
    step: '01',
    title: 'Create your account',
    desc: 'Connect a Solana wallet (Phantom), pick your manager name, and you are in.',
    href: '/crear-usuario',
    cta: 'Create account',
  },
  {
    step: '02',
    title: 'Explore Matchday',
    desc: 'Live fixtures, predictions and a full match simulator — follow the action as it happens.',
    href: '/estadio',
    cta: 'Open Matchday',
  },
  {
    step: '03',
    title: 'Build your club',
    desc: 'Squad gallery, NFT market, trading and staking — your club, your playbook.',
    href: '/club',
    cta: 'Open Club',
  },
];

const QUICK_LINKS = [
  { label: 'Dashboard', href: '/dashboard' },
  { label: 'Matchday', href: '/estadio' },
  { label: 'Club', href: '/club' },
  { label: 'Staking', href: '/staking' },
];

/* ---- live board (mirrors goalworld_site/src/assets/js/live-feed-render.js) ---- */
type LiveFeedItem = (typeof liveFeed)['items'][number];

const LIVE_LABEL: Record<string, string> = {
  wip: 'In progress',
  submitted: 'Submitted',
  shipped: 'Live',
  hold: 'On hold',
};

const LIVE_STATUS_ORDER: Record<string, number> = {
  wip: 0,
  submitted: 1,
  shipped: 2,
  hold: 3,
};

function fmtDeadline(d: string): string {
  if (!d) return '';
  try {
    return (
      new Date(d).toLocaleString('en-GB', {
        timeZone: 'Europe/Rome',
        day: 'numeric',
        month: 'short',
        hour: '2-digit',
        minute: '2-digit',
      }) + ' Rome'
    );
  } catch {
    return d;
  }
}

function itemsFor(data: { items: LiveFeedItem[] }, max: number): LiveFeedItem[] {
  return data.items
    .slice()
    .sort(
      (a, b) =>
        LIVE_STATUS_ORDER[a.status] - LIVE_STATUS_ORDER[b.status] ||
        String(b.updated).localeCompare(String(a.updated)),
    )
    .slice(0, max);
}

// data-max="6" on the board element
const LIVE_BOARD_ITEMS = itemsFor(liveFeed, 6);

const EXPAND_MORE = 'How it works';
const EXPAND_LESS = 'Hide steps';

export function LandingPage() {
  const { t } = useTranslation();
  const rootRef = useRef<HTMLDivElement>(null);
  const [howOpen, setHowOpen] = useState(false);

  // Scroll reveal: .reveal elements start at opacity 0 (landing.css) — add .in
  // as they enter the viewport (site.js semantics), or immediately when the
  // user prefers reduced motion / IntersectionObserver is unavailable.
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const els = Array.from(root.querySelectorAll<HTMLElement>('.reveal'));
    const reduce =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduce || typeof IntersectionObserver === 'undefined') {
      els.forEach((el) => el.classList.add('in'));
      return;
    }
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add('in');
            io.unobserve(entry.target);
          }
        });
      },
      { rootMargin: '0px 0px -8% 0px' },
    );
    els.forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, []);

  return (
    <div className="landing-page" ref={rootRef}>
      <section className="hero">
        <div className="hero-bg" aria-hidden="true">
          <img
            src="/assets/img/hero-neo-veridia.webp"
            alt="GoalWorld — World of Achievements"
            width="1600"
            height="900"
            fetchPriority="high"
            srcSet="/assets/img/hero-neo-veridia-800.webp 800w, /assets/img/hero-neo-veridia.webp 1600w"
            sizes="100vw"
          />
        </div>
        <div className="wrap">
          <p className="eyebrow">GoalWorld Studio · Canon. Code. Cinema.</p>
          <h1 className="rise">
            One universe.<br />
            <span className="serif grad-text">Three mediums.</span>
          </h1>
          <p className="lead lead-2">
            An independent studio building <strong>The Neural Wars</strong> — a hard sci-fi
            saga you can read, a football game you can play, and an AI film you can watch
            take shape.
          </p>
          <div className="btn-row btn-row-2">
            <a className="btn btn-primary" href="https://goalworld.fun/book.html#sample">
              Read Fractured Code — free
            </a>
            <Link className="btn btn-secondary" to="/estadio">
              Play Matchday <span className="tag-mono">DEVNET</span>
            </Link>
            <a className="btn-link" href="https://goalworld.fun/cinema.html">
              ▶ Watch the trailer
            </a>
          </div>
          <p className="notify-pill rise-2">
            <strong>Coming soon:</strong> Book 2, <em>Earth's New Song</em> (in production).
            <a href="https://x.com/nicopez">Follow @nicopez on X for updates →</a>
          </p>
        </div>
      </section>

      <section className="section section-tight">
        <div className="wrap">
          <h2 className="kicker">Code · GoalChain Play</h2>
          <h2>Football you can play today.</h2>
          <p className="lead">
            Build a club, run the Arena, call the World Cup bracket. The Matchday demo
            runs on Solana Devnet — free to play, no real money, no real transactions.
          </p>
          <div className="btn-row">
            <Link className="btn btn-primary" to="/estadio">
              Play Matchday
            </Link>
            <a className="btn btn-secondary" href="https://goalworld.fun/faq.html">FAQ</a>
          </div>
          <button
            className="expand-btn"
            data-expand
            aria-expanded={howOpen}
            aria-controls="how-play"
            data-more={EXPAND_MORE}
            data-less={EXPAND_LESS}
            onClick={() => setHowOpen((open) => !open)}
          >
            <span className="lbl">{howOpen ? EXPAND_LESS : EXPAND_MORE}</span>{' '}
            <span className="chev">▾</span>
          </button>
          <div className={howOpen ? 'expand-panel open' : 'expand-panel'} id="how-play">
            <div>
              <ol className="roadmap-list" style={{ listStyle: 'decimal', paddingLeft: '1.2rem', marginTop: '1rem' }}>
                <li>
                  <b>Connect & register</b> — Phantom wallet, username, avatar,
                    role (Manager, Scout or Trader).
                </li>
                <li>
                  <b>Build your club</b> — assemble a squad from the Genesis
                    collection.
                </li>
                <li>
                  <b>Play the matches</b> — tactics, stamina, substitutions.
                </li>
                <li>
                  <b>Call the World Cup</b> — fill the bracket and save your
                    Pick'Em.
                </li>
              </ol>
            </div>
          </div>
        </div>
      </section>

      <section className="section" id="play">
        <div className="wrap feature" style={{ gridTemplateColumns: 'minmax(0,1.1fr) minmax(0,.9fr)' }}>
          <div className="reveal">
            <p className="kicker">Code · GoalChain Play</p>
            <h2>Football you can play today.</h2>
            <p className="lead">
              Build a club, run the Arena, call the World Cup bracket. The Matchday demo
              runs on Solana Devnet — free to play, no real money, no real transactions.
            </p>
          </div>
          <div className="card" style={{ padding: '0', overflow: 'hidden' }}>
            <img
              src="/assets/img/loc-kuiper-monolith.webp"
              alt="The Kuiper Monolith drifting in deep space"
              width="1200"
              height="750"
              loading="lazy"
              srcSet="/assets/img/loc-kuiper-monolith-640.webp 640w, /assets/img/loc-kuiper-monolith.webp 1200w"
              sizes="(max-width: 860px) 92vw, 30rem"
            />
          </div>
        </div>
      </section>

      <section className="section" id="live">
        <div className="wrap">
          <p className="kicker">Live from the studio</p>
          <h2>What we're shipping right now</h2>
          <p className="muted small">
            Board updated {liveFeed.updated}. Some entries are provisional.
          </p>
          <div className="live-board" data-live-feed data-max="6" aria-live="polite">
            {LIVE_BOARD_ITEMS.map((item) => (
              <div key={item.id} className={`live-item status-${item.status}`}>
                <div className="live-meta">
                  <span className="live-dot" />
                  {LIVE_LABEL[item.status] || item.status}
                  {' · '}
                  <span className="live-kind">{item.kind}</span>
                  {item.provisional ? (
                    <>
                      {' · '}
                      <span className="faint">provisional</span>
                    </>
                  ) : null}
                </div>
                <h3>
                  {item.url ? (
                    <a href={item.url} target="_blank" rel="noopener noreferrer">
                      {item.title}
                    </a>
                  ) : (
                    item.title
                  )}
                </h3>
                <p className="small muted">{item.blurb}</p>
                {item.deadline ? (
                  <p className="live-deadline">Deadline: {fmtDeadline(item.deadline)}</p>
                ) : null}
                <p className="live-upd">Updated {item.updated}</p>
              </div>
            ))}
          </div>
          <div className="btn-row" style={{ marginTop: '1.5rem' }}>
            <a className="btn btn-ghost" href="https://goalworld.fun/live.html">All projects →</a>
          </div>
        </div>
      </section>

      <section className="section" id="roadmap">
        <div className="wrap">
          <p className="kicker">Roadmap</p>
          <h2>Now, next, later</h2>
          <div className="grid grid-3" style={{ marginTop: '2rem' }}>
            <div className="card reveal">
              <span className="video-tag" style={{ color: '#4ade80' }}>
                Now · live
              </span>
              <ul className="roadmap-list">
                <li><b>Canon</b> Fractured Code (G2 signed off, Chapter 1 sample live).</li>
                <li><b>Code</b> Matchday demo on Devnet.</li>
                <li><b>Cinema</b> Trailer and first film drafts.</li>
              </ul>
            </div>
            <div className="card reveal">
              <span className="video-tag" style={{ color: 'var(--green)' }}>
                Next · in production
              </span>
              <ul className="roadmap-list">
                <li><b>Canon</b> Book 1 release preparation; Book 2 in production.</li>
                <li><b>Code</b> Matchday core-loop and UI upgrades.</li>
                <li><b>Cinema</b> Longer shorts from key chapters.</li>
              </ul>
            </div>
            <div className="card reveal">
              <span className="video-tag" style={{ color: 'var(--cyan)' }}>
                Later · exploring
              </span>
              <ul className="roadmap-list">
                <li><b>Canon</b> Lore archive and audio formats.</li>
                <li><b>Code</b> Reader milestones linked to in-game cosmetics.</li>
                <li><b>Cinema</b> Episodic AI animation and screenings.</li>
              </ul>
            </div>
          </div>
          <div className="btn-row" style={{ marginTop: '1.5rem' }}>
            <a className="btn btn-ghost" href="https://goalworld.fun/roadmap.html">Full roadmap →</a>
          </div>
        </div>
      </section>

      <section className="section" id="community">
        <div className="wrap reveal" style={{ textAlign: 'center' }}>
          <p className="kicker" style={{ justifyContent: 'center' }}>Community</p>
          <h2>Follow the build</h2>
          <p className="lead" style={{ marginInline: 'auto' }}>
            GoalWorld is built in public by Nico Pez and a crew of AI agents. Follow
            along, read the code, ask anything.
          </p>
          <div className="btn-row" style={{ justifyContent: 'center' }}>
            <a className="btn btn-primary" href="https://x.com/nicopez">
              Follow @nicopez
            </a>
            <a className="btn btn-secondary" href="https://github.com/TheNeuralWars/GoalChain">
              GitHub
            </a>
          </div>
        </div>
      </section>
    </div>
  );
}
