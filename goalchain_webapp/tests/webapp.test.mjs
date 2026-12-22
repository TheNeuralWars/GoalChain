import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { SimEngine } from '../src/workers/sim-engine.ts';
import { explorerTxUrl, explorerProgramUrl } from '../src/lib/explorerLinks.ts';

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
