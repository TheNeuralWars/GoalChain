import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  SimEngine,
  MAX_REPORTED_ROOT_PREVIEW,
  buildCanonicalEventTranscript,
  computeReplayRoot,
  normalizeReplayConfig,
  resolveEffectiveReplayConfig,
  verifyReplayProof,
} from '../src/workers/sim-engine.ts';
import { Keypair } from '@solana/web3.js';
import {
  DevnetGuardrailError,
  SessionKeyError,
  buildCanonicalEventTranscript as sdkBuildCanonicalEventTranscript,
  computeReplayRoot as sdkComputeReplayRoot,
  verifyReplayProof as sdkVerifyReplayProof,
  verifySessionGrantSignature,
  verifyActionEnvelope,
} from '@goalchain/sdk';
import { explorerTxUrl, explorerProgramUrl } from '../src/lib/explorerLinks.ts';
import {
  ArcadeSessionManager,
  ARCADE_ONBOARDING_TARGET_MS,
  ALLOWED_GAMEPLAY_MASK,
  DEVNET_SANDBOX_HUD_BADGE,
  MAX_SESSION_TTL_SECONDS,
  SESSION_ACTION_BITS,
  createArcadeSessionManager,
} from '../src/wallet/ephemeralSession.ts';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEBAPP_ROOT = path.resolve(__dirname, '..');

function makeTeam(id, name, baseSpeed) {
  return {
    id,
    name,
    formation: '4-3-3',
    players: [
      {
        playerId: `${id}_1`,
        name: `${name} GK`,
        speed: baseSpeed - 20,
        shotPower: 80,
        stamina: 230,
        nationId: 1,
        isEliminated: false,
        winStreak: 0,
        hasShieldJersey: false,
      },
      {
        playerId: `${id}_9`,
        name: `${name} FWD`,
        speed: baseSpeed,
        shotPower: 215,
        stamina: 240,
        nationId: 1,
        isEliminated: false,
        winStreak: 2,
        hasShieldJersey: false,
      },
      {
        playerId: `${id}_10`,
        name: `${name} MID`,
        speed: baseSpeed + 5,
        shotPower: 185,
        stamina: 245,
        nationId: 1,
        isEliminated: false,
        winStreak: 1,
        hasShieldJersey: true,
      },
    ],
  };
}

test('SimEngine produces deterministic replays and identical digests for identical seeds', () => {
  const config = {
    matchDuration: 45,
    tickRate: 1000,
    eventProbability: 30,
    commentaryInterval: 0,
    seed: 20261221,
  };
  const home = makeTeam('home', 'Neo-Citania FC', 200);
  const away = makeTeam('away', 'Solaris United', 190);

  const runA = new SimEngine(config, home, away);
  const runB = new SimEngine({ ...config, commentaryInterval: 999999 }, home, away);

  for (let i = 0; i < 600; i++) {
    runA.step();
    runB.step();
  }

  assert.equal(runA.getSeed(), 20261221);
  assert.equal(runA.getReplayDigest(), runB.getReplayDigest());
  assert.deepEqual(runA.getState().eventLog, runB.getState().eventLog);
  assert.equal(runA.getState().homeScore, runB.getState().homeScore);
  assert.equal(runA.getState().awayScore, runB.getState().awayScore);

  // reset() restores identical replay
  const digestBeforeReset = runA.getReplayDigest();
  runA.reset();
  for (let i = 0; i < 600; i++) runA.step();
  assert.equal(runA.getReplayDigest(), digestBeforeReset);

  // Different seed produces different digest
  const runC = new SimEngine({ ...config, seed: 99999999 }, home, away);
  for (let i = 0; i < 600; i++) runC.step();
  assert.notEqual(runA.getReplayDigest(), runC.getReplayDigest());
});

test('explorerLinks always produces devnet or custom localnet URLs (never mainnet)', () => {
  const devConn = { rpcEndpoint: 'https://api.devnet.solana.com' };
  const customConn = { rpcEndpoint: 'https://rpc.custom-devnet-provider.example' };
  const localConn = { rpcEndpoint: 'http://127.0.0.1:8899' };

  assert.equal(
    explorerTxUrl('sig123', devConn),
    'https://explorer.solana.com/tx/sig123?cluster=devnet',
  );
  assert.equal(
    explorerProgramUrl('FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg', customConn),
    'https://explorer.solana.com/address/FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg?cluster=devnet',
  );
  const localUrl = explorerTxUrl('sig123', localConn);
  assert.ok(localUrl.includes('cluster=custom'));
  assert.ok(!localUrl.includes('mainnet'));
});

test('Regression: goalchainClient decodes Anchor camelCase LiveMatchState fields', () => {
  const src = fs.readFileSync(path.join(WEBAPP_ROOT, 'src/lib/goalchainClient.ts'), 'utf8');
  assert.ok(src.includes('live.scoreA ?? live.score_a'), 'must support Anchor camelCase scoreA');
  assert.ok(src.includes('live.scoreB ?? live.score_b'), 'must support Anchor camelCase scoreB');
  assert.ok(src.includes('live.isFt ?? live.is_ft'), 'must support Anchor camelCase isFt');
  assert.ok(src.includes('live.isHt ?? live.is_ht'), 'must support Anchor camelCase isHt');
});

test('Regression: YieldCalculator cleans up requestAnimationFrame without displayValues loop', () => {
  const src = fs.readFileSync(path.join(WEBAPP_ROOT, 'src/components/YieldCalculator.tsx'), 'utf8');
  assert.ok(src.includes('cancelAnimationFrame'), 'must cancel pending rAF on unmount/re-run');
  assert.ok(
    !/\},\s*\[[^\]]*displayValues[^\]]*\]\)/.test(src),
    'displayValues must NOT be in useEffect dependency array (causes infinite rAF loop)',
  );
});

test('Regression: goalchainClient enforces devnet guardrail before Anchor calls or wallet signing', () => {
  const src = fs.readFileSync(path.join(WEBAPP_ROOT, 'src/lib/goalchainClient.ts'), 'utf8');
  assert.ok(
    src.includes('validateDevnetRpcUrl(connection.rpcEndpoint)'),
    'createProgram must validate connection.rpcEndpoint via validateDevnetRpcUrl',
  );
  assert.ok(
    src.includes('address: PROGRAM_ID.toBase58()'),
    'createProgram must bind effective IDL address to PROGRAM_ID',
  );
});

test('SimEngine handles zero/NaN tickRate and zero-speed rosters safely without NaN state', () => {
  const zeroTeamA = makeTeam('home', 'Zero A', 20);
  zeroTeamA.players.forEach((p) => { p.speed = 0; });
  const zeroTeamB = makeTeam('away', 'Zero B', 20);
  zeroTeamB.players.forEach((p) => { p.speed = 0; });

  const engine = new SimEngine(
    {
      matchDuration: 45,
      tickRate: 0,
      eventProbability: 50,
      commentaryInterval: 0,
      seed: 42,
    },
    zeroTeamA,
    zeroTeamB,
  );
  for (let i = 0; i < 50; i++) {
    const out = engine.step();
    assert.ok(Number.isFinite(out.state.ballPosition.x));
    assert.ok(Number.isFinite(out.state.ballPosition.y));
    assert.ok(Number.isFinite(out.state.minute));
  }
});

test('Opus+Neon webapp hardening: runtime genesis proof on signing paths, u64 cap, SimEngine NaN duration, opsClient scheme guard, YieldCalculator guards', () => {
  // 1. goalchainClient verifies genesis hash before every wallet signing path and caps amounts at u64::MAX
  const clientSrc = fs.readFileSync(path.join(WEBAPP_ROOT, 'src/lib/goalchainClient.ts'), 'utf8');
  const genesisChecks = clientSrc.match(/await verifyDevnetConnection\(connection\);/g) || [];
  assert.equal(
    genesisChecks.length,
    3,
    'placeFixtureBet, claimFixturePayout, and refundFixtureBet must each call verifyDevnetConnection(connection)',
  );
  assert.ok(clientSrc.includes('MAX_U64_BN'), 'parseAmountToBaseUnits must enforce Solana u64::MAX bound');

  // 2. opsClient validates HTTP(S) origin scheme for VITE_API_BASE_URL
  const opsSrc = fs.readFileSync(path.join(WEBAPP_ROOT, 'src/lib/opsClient.ts'), 'utf8');
  assert.ok(opsSrc.includes('isHttpOriginBase'), 'opsClient must validate http/https scheme for API base URL');

  // 3. YieldCalculator guards against empty strategies and NaN partial inputs (e.g. ".")
  const yieldSrc = fs.readFileSync(path.join(WEBAPP_ROOT, 'src/components/YieldCalculator.tsx'), 'utf8');
  assert.ok(yieldSrc.includes('if (!strategy) return;'), 'YieldCalculator must guard empty strategies');
  assert.ok(yieldSrc.includes('Number.isFinite(parsed)'), 'YieldCalculator must guard NaN parseFloat(".")');

  // 4. SimEngine handles NaN matchDuration/eventProbability/commentaryInterval and negative GK stamina safely
  const home = makeTeam('home', 'Test Home', 180);
  const away = makeTeam('away', 'Test Away', 180);
  away.players[0].stamina = -250; // forces raw gkDefVal <= 0 edge case
  const engine = new SimEngine(
    {
      matchDuration: Number.NaN,
      tickRate: 1000,
      eventProbability: Number.NaN,
      commentaryInterval: Number.NaN,
      seed: 12345,
    },
    home,
    away,
  );
  for (let i = 0; i < 6000; i++) {
    const out = engine.step();
    assert.ok(Number.isFinite(out.state.homeScore));
    assert.ok(Number.isFinite(out.state.awayScore));
    if (out.event?.type === 'FULLTIME') break;
  }
  assert.ok(
    engine.getState().eventLog.some((e) => e.type === 'FULLTIME'),
    'NaN matchDuration must fall back to 45 and still reach FULLTIME',
  );
});

test('Proof-of-Matchday: SimEngine SHA-256 replay root matches @goalchain/sdk and node:crypto byte-for-byte', async () => {
  const config = {
    matchDuration: 45,
    tickRate: 1000,
    eventProbability: 30,
    commentaryInterval: 0,
    seed: 20261222,
  };
  const home = makeTeam('home', 'Neo-Citania FC', 200);
  const away = makeTeam('away', 'Solaris United', 190);

  const runA = new SimEngine(config, home, away);
  const runB = new SimEngine({ ...config, commentaryInterval: 999999 }, home, away);

  for (let i = 0; i < 900; i++) {
    runA.step();
    runB.step();
  }

  const rootA = await runA.computeReplayRoot();
  const rootB = await runB.computeReplayRoot();
  const snapshot = await runA.exportReplayProof();

  assert.match(rootA, /^[0-9a-f]{64}$/);
  assert.equal(rootA, rootB, 'commentaryInterval must not alter SHA-256 replay root');
  assert.equal(snapshot.replayRoot, rootA);
  assert.equal(snapshot.algorithm, 'SHA-256');
  assert.equal(snapshot.domain, 'goalchain:proof-of-matchday:v1');
  assert.ok(snapshot.eventCount > 0, 'match run must generate events');

  // Exact byte-for-byte canonical transcript and SHA-256 parity across webapp, @goalchain/sdk, and node:crypto
  const webCanonical = runA.buildCanonicalTranscript();
  const sdkCanonical = sdkBuildCanonicalEventTranscript({
    seed: snapshot.seed,
    config: snapshot.config,
    events: snapshot.events,
  });
  assert.equal(webCanonical.transcript, sdkCanonical.transcript);
  assert.equal(webCanonical.transcriptBytes, sdkCanonical.transcriptBytes);

  const sdkRoot = await sdkComputeReplayRoot({
    seed: snapshot.seed,
    config: snapshot.config,
    events: snapshot.events,
  });
  const nodeSha256 = crypto
    .createHash('sha256')
    .update(webCanonical.transcript, 'utf8')
    .digest('hex');

  assert.equal(rootA, sdkRoot, 'webapp SimEngine root must equal @goalchain/sdk computeReplayRoot');
  assert.equal(rootA, nodeSha256, 'webapp SimEngine root must equal node:crypto SHA-256');
  assert.equal(
    await computeReplayRoot({ seed: snapshot.seed, config: snapshot.config, events: snapshot.events }),
    rootA,
  );
  assert.equal(
    buildCanonicalEventTranscript({ seed: snapshot.seed, config: snapshot.config, events: snapshot.events }).transcript,
    webCanonical.transcript,
  );

  // reset() reproduces the exact same SHA-256 replay root; distinct seed produces a distinct root
  runA.reset();
  for (let i = 0; i < 900; i++) runA.step();
  assert.equal(await runA.computeReplayRoot(), rootA);

  const otherSeedRun = new SimEngine({ ...config, seed: 20261223 }, home, away);
  for (let i = 0; i < 900; i++) otherSeedRun.step();
  assert.notEqual(await otherSeedRun.computeReplayRoot(), rootA);
});

test('Proof-of-Matchday: 1-byte tamper detection in webapp SimEngine verifier and worker re-exports', async () => {
  const config = {
    matchDuration: 45,
    tickRate: 1000,
    eventProbability: 35,
    commentaryInterval: 0,
    seed: 7772026,
  };
  const engine = new SimEngine(
    config,
    makeTeam('home', 'Citania Prime', 205),
    makeTeam('away', 'Aether FC', 195),
  );
  for (let i = 0; i < 800; i++) engine.step();

  const proof = await engine.exportReplayProof();
  assert.ok(proof.events.length >= 5, 'need enough events for tamper assertions');

  // Baseline verifies cleanly in both webapp and SDK verifiers
  const basePayload = {
    seed: proof.seed,
    config: proof.config,
    events: proof.events,
    expectedRoot: proof.replayRoot,
  };
  const webOk = await verifyReplayProof(basePayload);
  const sdkOk = await sdkVerifyReplayProof(basePayload);
  assert.equal(webOk.valid, true);
  assert.equal(webOk.reason, 'verified');
  assert.equal(sdkOk.valid, true);
  assert.equal(sdkOk.reason, 'verified');

  const flippedRoot =
    proof.replayRoot.slice(0, 63) + (proof.replayRoot[63] === 'a' ? 'b' : 'a');

  const targetIdx = Math.min(2, proof.events.length - 1);
  const targetEvent = proof.events[targetIdx];

  const tamperVectors = [
    { name: '1-byte expectedRoot flip', payload: { ...basePayload, expectedRoot: flippedRoot } },
    { name: 'seed + 1', payload: { ...basePayload, seed: proof.seed + 1 } },
    {
      name: 'config.eventProbability + 1',
      payload: { ...basePayload, config: { ...proof.config, eventProbability: proof.config.eventProbability + 1 } },
    },
    {
      name: 'event clock second tamper',
      payload: {
        ...basePayload,
        events: proof.events.map((e, i) =>
          i === targetIdx ? { ...e, second: (e.second + 1) % 60 } : e,
        ),
      },
    },
    {
      name: 'event type tamper',
      payload: {
        ...basePayload,
        events: proof.events.map((e, i) =>
          i === targetIdx ? { ...e, type: e.type === 'GOAL' ? 'SHOT' : 'GOAL' } : e,
        ),
      },
    },
    {
      name: 'event team flip',
      payload: {
        ...basePayload,
        events: proof.events.map((e, i) =>
          i === targetIdx ? { ...e, team: e.team === 'home' ? 'away' : 'home' } : e,
        ),
      },
    },
    {
      name: 'event playerId 1-char tamper',
      payload: {
        ...basePayload,
        events: proof.events.map((e, i) =>
          i === targetIdx ? { ...e, playerId: `${targetEvent.playerId ?? 'p'}_x` } : e,
        ),
      },
    },
    {
      name: 'dropped final event',
      payload: { ...basePayload, events: proof.events.slice(0, -1) },
    },
  ];

  for (const vec of tamperVectors) {
    const webRes = await verifyReplayProof(vec.payload);
    const sdkRes = await sdkVerifyReplayProof(vec.payload);
    assert.equal(webRes.valid, false, `webapp verifier must reject ${vec.name}`);
    assert.equal(webRes.reason, 'root_mismatch', `webapp verifier reason for ${vec.name}`);
    assert.equal(sdkRes.valid, false, `SDK verifier must reject ${vec.name}`);
    assert.equal(sdkRes.reason, 'root_mismatch', `SDK verifier reason for ${vec.name}`);
    assert.equal(
      webRes.computedRoot,
      sdkRes.computedRoot,
      `webapp and SDK must compute identical root for ${vec.name}`,
    );
  }

  // Malformed expectedRoot fails cleanly without throwing
  const malformed = await verifyReplayProof({ ...basePayload, expectedRoot: 'xyz' });
  assert.equal(malformed.valid, false);
  assert.equal(malformed.reason, 'invalid_expected_root');

  // Verify Web Worker entry point exports the canonical Proof-of-Matchday verifier helpers
  const workerSrc = fs.readFileSync(path.join(WEBAPP_ROOT, 'src/workers/match-sim.worker.ts'), 'utf8');
  assert.ok(workerSrc.includes('buildCanonicalEventTranscript'));
  assert.ok(workerSrc.includes('computeReplayRoot'));
  assert.ok(workerSrc.includes('verifyReplayProof'));
});

test('Opus+Neon Proof-of-Matchday webapp parity: byte-for-byte SDK sync, sloppy runtime config resolution, lone surrogates, and score binding', async () => {
  // 1. Source-level byte-for-byte parity between sim-engine.ts and goalchain-sdk/src/replayProof.ts
  const marker = 'export const REPLAY_PROOF_VERSION = 1 as const;';
  const webSrc = fs.readFileSync(path.join(WEBAPP_ROOT, 'src/workers/sim-engine.ts'), 'utf8');
  const sdkSrc = fs.readFileSync(path.resolve(WEBAPP_ROOT, '../goalchain-sdk/src/replayProof.ts'), 'utf8');
  assert.equal(
    webSrc.slice(webSrc.indexOf(marker)).trimEnd(),
    sdkSrc.slice(sdkSrc.indexOf(marker)).trimEnd(),
    'sim-engine.ts Proof-of-Matchday block must match goalchain-sdk/src/replayProof.ts byte-for-byte',
  );

  // 2. Sloppy runtime SimConfig (NaN/0) resolves via resolveEffectiveReplayConfig so exported proof verifies strictly
  const sloppyEngine = new SimEngine(
    {
      matchDuration: Number.NaN,
      tickRate: 0,
      eventProbability: 150,
      commentaryInterval: 0,
      seed: 424242,
    },
    makeTeam('home', 'Sloppy Home', 195),
    makeTeam('away', 'Sloppy Away', 190),
  );
  for (let i = 0; i < 400; i++) sloppyEngine.step();
  const sloppyProof = await sloppyEngine.exportReplayProof();
  assert.deepEqual(sloppyProof.config, resolveEffectiveReplayConfig({ matchDuration: Number.NaN, tickRate: 0, eventProbability: 150 }));
  assert.deepEqual(sloppyProof.config, { matchDuration: 45, tickRate: 1000, eventProbability: 100 });

  const webVerified = await verifyReplayProof({
    seed: sloppyProof.seed,
    config: sloppyProof.config,
    events: sloppyProof.events,
    expectedRoot: sloppyProof.replayRoot,
    expectedScore: sloppyProof.score,
  });
  const sdkVerified = await sdkVerifyReplayProof({
    seed: sloppyProof.seed,
    config: sloppyProof.config,
    events: sloppyProof.events,
    expectedRoot: sloppyProof.replayRoot,
    expectedScore: sloppyProof.score,
  });
  assert.equal(webVerified.valid, true);
  assert.deepEqual(webVerified, sdkVerified);

  // 3. Out-of-band score forgery rejected with score_mismatch; strict config aliasing & lone surrogates rejected
  const forged = await verifyReplayProof({
    seed: sloppyProof.seed,
    config: sloppyProof.config,
    events: sloppyProof.events,
    expectedRoot: sloppyProof.replayRoot,
    expectedScore: { home: sloppyProof.score.home + 1, away: sloppyProof.score.away },
  });
  assert.equal(forged.valid, false);
  assert.equal(forged.reason, 'score_mismatch');

  assert.throws(() => normalizeReplayConfig({ matchDuration: -5 }), RangeError);
  const loneSurr = await verifyReplayProof({
    seed: 1,
    events: [{ id: 1, tick: 10, type: 'PASS', team: 'home', playerId: 'p\uD800' }],
    expectedRoot: sloppyProof.replayRoot,
  });
  assert.equal(loneSurr.valid, false);
  assert.equal(loneSurr.reason, 'invalid_input');

  const hugeRoot = await verifyReplayProof({
    seed: 1,
    events: [],
    expectedRoot: 'x'.repeat(5000),
  });
  assert.equal(hugeRoot.reason, 'invalid_expected_root');
  assert.equal(hugeRoot.expectedRoot?.length, MAX_REPORTED_ROOT_PREVIEW);
});

// ─── <15s Arcade Matchday Onboarding & Ephemeral Devnet Session Helper Tests ─

test('ArcadeSessionManager <15s 1-click guest bootstrap, honest HUD badge, TTL helper, and action permissions', async () => {
  const EXPECTED_HUD = 'Devnet Sandbox Session · Play Credits Only · Zero Real Funds';
  assert.equal(DEVNET_SANDBOX_HUD_BADGE, EXPECTED_HUD);
  assert.equal(ARCADE_ONBOARDING_TARGET_MS, 15_000);

  const storageMap = new Map();
  const mockStorage = {
    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
    setItem: (k, v) => storageMap.set(k, String(v)),
    removeItem: (k) => storageMap.delete(k),
  };

  let fakeNowMs = 1_800_000_000_000;
  const manager = createArcadeSessionManager({
    cluster: 'devnet',
    storage: mockStorage,
    now: () => fakeNowMs,
  });

  assert.equal(manager.hudBadge, EXPECTED_HUD);
  assert.equal(manager.isActive(), false);

  const snap = await manager.bootstrapArcadeSession({
    ttlSeconds: 3_600,
    actionMask: SESSION_ACTION_BITS.FEED_POTION | SESSION_ACTION_BITS.PICK_SANDBOX_FIXTURE,
  });

  assert.equal(snap.active, true);
  assert.equal(snap.mode, 'guest');
  assert.equal(snap.hudBadge, EXPECTED_HUD);
  assert.equal(snap.cluster, 'devnet');
  assert.equal(snap.withinOnboardingBudget, true);
  assert.ok(snap.bootstrapDurationMs < ARCADE_ONBOARDING_TARGET_MS);
  assert.equal(snap.remainingTtlSeconds, 3_600);
  assert.equal(snap.ttlPercentRemaining, 100);
  assert.ok(snap.grant !== null);
  assert.equal(snap.grant.hudBadge, EXPECTED_HUD);

  // Guest grant signature verifies via Ed25519
  assert.equal(await verifySessionGrantSignature(snap.grant, { scheme: 'ed25519' }), true);

  // Storage persists ONLY non-secret public metadata (never private keys)
  const storedRaw = [...storageMap.values()][0];
  assert.ok(typeof storedRaw === 'string' && storedRaw.includes(snap.grant.sessionId));
  assert.ok(!storedRaw.includes('secretKey'), 'ephemeral private key must never be persisted to storage');

  // Action permission checks
  assert.equal(manager.canPerform(SESSION_ACTION_BITS.FEED_POTION), true);
  assert.equal(manager.canPerform(SESSION_ACTION_BITS.PICK_SANDBOX_FIXTURE), true);
  assert.equal(manager.canPerform(SESSION_ACTION_BITS.EQUIP_LOCKER_ITEM), false);
  assert.equal(manager.canPerform(1 << 4), false);
  assert.equal(manager.canPerform(0), false);

  // TTL remaining helper advances cleanly and expires at TTL boundary
  fakeNowMs += 1_800_000; // +1800s
  assert.equal(manager.getRemainingTtlSeconds(), 1_800);
  assert.equal(manager.getTtlStatus().percentRemaining, 50);
  assert.equal(manager.isExpired(), false);

  fakeNowMs += 1_800_000; // +1800s -> expired
  assert.equal(manager.getRemainingTtlSeconds(), 0);
  assert.equal(manager.isExpired(), true);
  assert.equal(manager.canPerform(SESSION_ACTION_BITS.FEED_POTION), false);
  await assert.rejects(
    () => manager.signGameplayAction(SESSION_ACTION_BITS.FEED_POTION),
    (err) => err instanceof SessionKeyError && err.code === 'SESSION_EXPIRED',
  );
});

test('ArcadeSessionManager enforces mainnet rejection (DevnetGuardrailError), TTL <= 86400s, bitmask bounds, signing, and safe revokeAndWipe', async () => {
  // Mainnet cluster & mainnet RPC blocked in constructor
  assert.throws(() => new ArcadeSessionManager({ cluster: 'mainnet-beta' }), DevnetGuardrailError);
  assert.throws(
    () => new ArcadeSessionManager({ rpcUrl: 'https://api.mainnet-beta.solana.com' }),
    DevnetGuardrailError,
  );

  const storageMap = new Map();
  const mockStorage = {
    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
    setItem: (k, v) => storageMap.set(k, String(v)),
    removeItem: (k) => storageMap.delete(k),
  };

  const manager = new ArcadeSessionManager({ cluster: 'devnet', storage: mockStorage });
  const connectedWallet = Keypair.generate().publicKey;

  // Mainnet override during bootstrap throws DevnetGuardrailError
  await assert.rejects(
    () => manager.bootstrapArcadeSession({ cluster: 'mainnet' }),
    DevnetGuardrailError,
  );
  await assert.rejects(
    () => manager.bootstrapArcadeSession({ rpcUrl: 'https://mainnet.helius-rpc.com/?api-key=demo' }),
    DevnetGuardrailError,
  );

  // TTL > 86400s and privileged/zero bitmasks rejected
  await assert.rejects(
    () => manager.bootstrapArcadeSession({ ttlSeconds: MAX_SESSION_TTL_SECONDS + 1 }),
    (err) => err instanceof SessionKeyError && err.code === 'INVALID_TTL',
  );
  await assert.rejects(
    () => manager.bootstrapArcadeSession({ actionMask: 0 }),
    (err) => err instanceof SessionKeyError && err.code === 'INVALID_ACTION_MASK',
  );
  await assert.rejects(
    () => manager.bootstrapArcadeSession({ actionMask: ALLOWED_GAMEPLAY_MASK | (1 << 4) }),
    (err) => err instanceof SessionKeyError && err.code === 'INVALID_ACTION_MASK',
  );

  // Connected-wallet bootstrap + monotonic signed gameplay actions
  const snap = await manager.bootstrapArcadeSession({
    managerPublicKey: connectedWallet,
    actionMask: ALLOWED_GAMEPLAY_MASK,
    ttlSeconds: 1_800,
  });
  assert.equal(snap.mode, 'connected-wallet');
  assert.equal(snap.grant.manager, connectedWallet.toBase58());

  const env1 = await manager.signGameplayAction(SESSION_ACTION_BITS.FEED_POTION, { playerId: 'home_9' });
  const env2 = await manager.signGameplayAction(SESSION_ACTION_BITS.CLAIM_DAILY_PLAY_CREDITS, { day: 1 });
  assert.equal(env1.nonce, 1);
  assert.equal(env2.nonce, 2);
  assert.equal(await verifyActionEnvelope(env1, snap.grant, { scheme: 'ed25519' }), true);
  assert.equal(await verifyActionEnvelope(env2, snap.grant, { scheme: 'ed25519' }), true);

  // Relayer helper blocks mainnet URLs
  await assert.rejects(
    () => manager.registerWithRelayer('https://api.mainnet-beta.solana.com'),
    DevnetGuardrailError,
  );

  // Safe wipe / revoke clears storage, marks revoked, and disables all signing
  const revokedGrant = manager.revokeAndWipe('session_finished');
  assert.ok(revokedGrant !== null && revokedGrant.revoked === true);
  assert.equal(storageMap.size, 0, 'revokeAndWipe must remove stored session metadata');
  assert.equal(manager.isActive(), false);
  assert.equal(manager.getSnapshot().revoked, true);
  assert.equal(manager.canPerform(SESSION_ACTION_BITS.FEED_POTION), false);
  await assert.rejects(
    () => manager.signGameplayAction(SESSION_ACTION_BITS.FEED_POTION),
    (err) => err instanceof SessionKeyError && err.code === 'SESSION_REVOKED',
  );
});
