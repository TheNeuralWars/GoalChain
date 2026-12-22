import test from 'node:test';
import assert from 'node:assert/strict';
import {
  BoundedAntiReplayNonceStore,
  LeaderboardVerifierError,
  assertNoFinancialReturnLanguage,
  assertStrictDevnetCluster,
  assertStrictDevnetRpcUrl,
  createAchievementReceipt,
  replayLeaderboard,
  scanFinancialReturnLanguage,
  verifyAchievementReceipt,
  verifyLeaderboardSnapshot,
} from '../goalchain-sdk/dist/leaderboardVerifier.js';

const HMAC_SECRET = 'devnet-sandbox-hmac-secret-v1-test-only';
const BASE_TS = 1_766_400_000_000;

function makeProof(overrides = {}) {
  return {
    cluster: 'devnet',
    rpcUrl: 'https://api.devnet.solana.com',
    seasonId: 'season-2027-devnet-1',
    playerId: 'player_alpha',
    achievementId: 'ach_hat_trick_01',
    title: 'Matchday Hat-Trick Badge (Devnet Sandbox)',
    score: 250,
    achievedAtMs: BASE_TS,
    nonce: 'nonce-alpha-0001',
    metadata: { arena: 'verona_sandbox', mode: 'arcade' },
    ...overrides,
  };
}

test('deterministic receipt creation & verification (SHA-256 + HMAC-SHA256)', () => {
  const proof = makeProof();
  const r1 = createAchievementReceipt(proof, { hmacSecret: HMAC_SECRET });
  const r2 = createAchievementReceipt(proof, { hmacSecret: HMAC_SECRET });
  assert.equal(r1.receiptDigest, r2.receiptDigest);
  assert.equal(r1.authTag, r2.authTag);
  assert.equal(r1.cluster, 'devnet');

  const ok = verifyAchievementReceipt(r1, {
    hmacSecret: HMAC_SECRET,
    requireHmac: true,
    nowMs: BASE_TS + 1_000,
  });
  assert.equal(ok.valid, true);
  assert.equal(ok.reason, 'verified');
  assert.equal(ok.hmacVerified, true);
});

test('tampered score, playerId, timestamp, achievementId, or authTag fail closed', () => {
  const r = createAchievementReceipt(makeProof(), { hmacSecret: HMAC_SECRET });

  for (const [field, badVal] of [
    ['score', 999],
    ['playerId', 'player_evil'],
    ['achievedAtMs', BASE_TS + 500],
    ['achievementId', 'ach_other'],
    ['title', 'Tampered Title'],
  ]) {
    const tampered = { ...r, [field]: badVal };
    const res = verifyAchievementReceipt(tampered, {
      hmacSecret: HMAC_SECRET,
      requireHmac: true,
      nowMs: BASE_TS + 2_000,
    });
    assert.equal(res.valid, false, `tampered ${field} must fail`);
    assert.equal(res.reason, 'digest_mismatch');
  }

  const badHmac = { ...r, authTag: '0'.repeat(64) };
  const hmacRes = verifyAchievementReceipt(badHmac, {
    hmacSecret: HMAC_SECRET,
    requireHmac: true,
    nowMs: BASE_TS + 1_000,
  });
  assert.equal(hmacRes.valid, false);
  assert.equal(hmacRes.reason, 'hmac_mismatch');
});

test('anti-replay nonce store rejects duplicates, evicts oldest, and tombstones stale timestamps', () => {
  const store = new BoundedAntiReplayNonceStore({ maxNonces: 2 });

  const d1 = store.consume('n1', BASE_TS + 100);
  assert.equal(d1.accepted, true);
  const dup = store.consume('n1', BASE_TS + 100);
  assert.equal(dup.accepted, false);
  assert.equal(dup.reason, 'nonce_replay');

  const d2 = store.consume('n2', BASE_TS + 200);
  assert.equal(d2.accepted, true);

  // Inserting n3 at BASE_TS + 300 evicts n1 (ts=BASE_TS+100) and advances watermark
  const d3 = store.consume('n3', BASE_TS + 300);
  assert.equal(d3.accepted, true);
  assert.equal(d3.evictedNonce, 'n1');
  assert.equal(d3.evictedWatermarkMs, BASE_TS + 100);
  assert.equal(d3.activeCount, 2);

  // Replaying evicted n1 at its old timestamp is permanently rejected by watermark tombstone
  const replayEvicted = store.consume('n1', BASE_TS + 100);
  assert.equal(replayEvicted.accepted, false);
  assert.equal(replayEvicted.reason, 'nonce_stale_tombstone');

  // Even a brand new nonce with timestamp <= watermark is rejected fail-closed
  const staleNew = store.consume('n_stale', BASE_TS + 50);
  assert.equal(staleNew.accepted, false);
  assert.equal(staleNew.reason, 'nonce_stale_tombstone');
});

test('leaderboard replay is order-invariant with deterministic total-order tie-breaking & snapshot verification', () => {
  const rA1 = createAchievementReceipt(makeProof({
    playerId: 'zeta_player',
    achievementId: 'ach_1',
    score: 100,
    achievedAtMs: BASE_TS + 100,
    nonce: 'n-z1',
  }), { hmacSecret: HMAC_SECRET });
  const rA2 = createAchievementReceipt(makeProof({
    playerId: 'zeta_player',
    achievementId: 'ach_2',
    score: 100,
    achievedAtMs: BASE_TS + 200,
    nonce: 'n-z2',
  }), { hmacSecret: HMAC_SECRET });
  // Same total score (200) but only 1 verifiedCount -> loses tie-break to zeta_player (2 verifiedCount)
  const rB1 = createAchievementReceipt(makeProof({
    playerId: 'alpha_player',
    achievementId: 'ach_1',
    score: 200,
    achievedAtMs: BASE_TS + 50,
    nonce: 'n-a1',
  }), { hmacSecret: HMAC_SECRET });
  // Same score (200), same verifiedCount (1), same earliestAchievedAtMs (BASE_TS+50) -> lexicographical playerId tie-break
  const rC1 = createAchievementReceipt(makeProof({
    playerId: 'beta_player',
    achievementId: 'ach_1',
    score: 200,
    achievedAtMs: BASE_TS + 50,
    nonce: 'n-b1',
  }), { hmacSecret: HMAC_SECRET });

  const forward = [rA1, rA2, rB1, rC1];
  const shuffled = [rC1, rA2, rB1, rA1];

  const opts = { hmacSecret: HMAC_SECRET, requireHmac: true, nowMs: BASE_TS + 1_000 };
  const snap1 = replayLeaderboard(forward, opts);
  const snap2 = replayLeaderboard(shuffled, opts);

  assert.equal(snap1.valid, true);
  assert.equal(snap1.acceptedCount, 4);
  assert.equal(snap1.rejectedCount, 0);
  assert.deepEqual(
    snap1.entries.map((e) => e.playerId),
    ['zeta_player', 'alpha_player', 'beta_player']
  );
  assert.equal(snap1.merkleRoot, snap2.merkleRoot);
  assert.equal(snap1.receiptsMerkleRoot, snap2.receiptsMerkleRoot);
  assert.equal(snap1.snapshotDigest, snap2.snapshotDigest);

  const verified = verifyLeaderboardSnapshot(snap1, shuffled, opts);
  assert.equal(verified.valid, true);
  assert.equal(verified.reason, 'verified');

  // Tampered snapshot digest fails closed
  const badSnap = { ...snap1, snapshotDigest: 'f'.repeat(64) };
  const badVerified = verifyLeaderboardSnapshot(badSnap, shuffled, opts);
  assert.equal(badVerified.valid, false);
  assert.equal(badVerified.reason, 'snapshot_digest_mismatch');
});

test('strict devnet-only enforcement fails closed on mainnet, testnet, and non-devnet RPC URLs', () => {
  assert.equal(assertStrictDevnetCluster('devnet'), 'devnet');
  assert.equal(assertStrictDevnetRpcUrl('https://api.devnet.solana.com'), 'https://api.devnet.solana.com');

  for (const badCluster of ['mainnet', 'mainnet-beta', 'testnet', 'localnet', '']) {
    assert.throws(() => assertStrictDevnetCluster(badCluster));
    assert.throws(() => createAchievementReceipt(makeProof({ cluster: badCluster })));
  }

  for (const badUrl of [
    'https://api.mainnet-beta.solana.com',
    'https://api.testnet.solana.com',
    'http://127.0.0.1:8899',
    'https://rpc.example.com',
  ]) {
    assert.throws(() => assertStrictDevnetRpcUrl(badUrl));
  }
});

test('zero-investment & financial-return language fails closed including Unicode/ZWSP/homoglyph evasion', () => {
  const clean = scanFinancialReturnLanguage('Devnet Sandbox Arcade Matchday Badge — Play Credits Only');
  assert.equal(clean.clean, true);

  for (const badText of [
    'Guaranteed 20% APY reward badge',
    'Earn passive income & ROI on chain',
    'P​r​o​fit share dividend tier',
    'Yіeld farming bonus', // Cyrillic i homoglyph
    'Financial advice for token sale',
  ]) {
    const res = scanFinancialReturnLanguage(badText);
    assert.equal(res.clean, false, `expected violation for: ${badText}`);
    assert.throws(
      () => assertNoFinancialReturnLanguage(badText),
      (err) => err instanceof LeaderboardVerifierError && err.code === 'FINANCIAL_LANGUAGE_VIOLATION'
    );
    assert.throws(() => createAchievementReceipt(makeProof({ title: badText })));
  }
});

test('rejects prototype pollution keys, unsafe integers, NaN/Infinity, and future clock drift', () => {
  // Prototype pollution via JSON.parse so __proto__ is an own enumerable property
  const evilMeta = JSON.parse('{"__proto__":{"polluted":true}}');
  assert.throws(
    () => createAchievementReceipt(makeProof({ metadata: evilMeta })),
    (err) => err instanceof LeaderboardVerifierError && err.code === 'PROTOTYPE_POLLUTION_KEY'
  );

  for (const badScore of [Number.NaN, Number.POSITIVE_INFINITY, Number.MAX_SAFE_INTEGER + 1, -1, 1.5]) {
    assert.throws(() => createAchievementReceipt(makeProof({ score: badScore })));
  }

  // Future clock drift rejection
  const r = createAchievementReceipt(makeProof({ achievedAtMs: BASE_TS + 120_000 }), { hmacSecret: HMAC_SECRET });
  const driftRes = verifyAchievementReceipt(r, {
    hmacSecret: HMAC_SECRET,
    requireHmac: true,
    nowMs: BASE_TS,
    maxFutureDriftMs: 60_000,
  });
  assert.equal(driftRes.valid, false);
  assert.equal(driftRes.reason, 'clock_drift_future');
});

test('peer-review: rejects constructor/prototype metadata keys, BigInt values, and negative clock skew bounds', () => {
  for (const key of ['constructor', 'prototype']) {
    const meta = Object.create(null);
    meta[key] = 'evil';
    assert.throws(
      () => createAchievementReceipt(makeProof({ metadata: meta })),
      (err) => err instanceof LeaderboardVerifierError && err.code === 'PROTOTYPE_POLLUTION_KEY'
    );
  }
  assert.throws(
    () => createAchievementReceipt(makeProof({ metadata: { raw: 10n } })),
    (err) => err instanceof LeaderboardVerifierError
  );
  // Boundary check: exact maxFutureDriftMs passes, +1ms fails
  const r = createAchievementReceipt(makeProof({ achievedAtMs: BASE_TS + 60_000 }), { hmacSecret: HMAC_SECRET });
  assert.equal(
    verifyAchievementReceipt(r, { hmacSecret: HMAC_SECRET, requireHmac: true, nowMs: BASE_TS, maxFutureDriftMs: 60_000 }).valid,
    true
  );
  assert.equal(
    verifyAchievementReceipt(r, { hmacSecret: HMAC_SECRET, requireHmac: true, nowMs: BASE_TS, maxFutureDriftMs: 59_999 }).valid,
    false
  );
});

test('peer-review: Merkle proof single-leaf, odd-leaf (3 leaves) & tampered sibling rejection', () => {
  const r1 = createAchievementReceipt(makeProof({ nonce: 'n-m1', playerId: 'p1', score: 100 }), { hmacSecret: HMAC_SECRET });
  const r2 = createAchievementReceipt(makeProof({ nonce: 'n-m2', playerId: 'p2', score: 200 }), { hmacSecret: HMAC_SECRET });
  const r3 = createAchievementReceipt(makeProof({ nonce: 'n-m3', playerId: 'p3', score: 300 }), { hmacSecret: HMAC_SECRET });

  // Single-leaf snapshot
  const singleSnap = replayLeaderboard([r1], { hmacSecret: HMAC_SECRET, requireHmac: true, nowMs: BASE_TS });
  assert.equal(verifyLeaderboardSnapshot(singleSnap, [r1], { hmacSecret: HMAC_SECRET, requireHmac: true, nowMs: BASE_TS }).valid, true);

  // Odd-leaf (3 receipts) snapshot + tampered root fails closed
  const oddSnap = replayLeaderboard([r1, r2, r3], { hmacSecret: HMAC_SECRET, requireHmac: true, nowMs: BASE_TS });
  assert.equal(verifyLeaderboardSnapshot(oddSnap, [r3, r1, r2], { hmacSecret: HMAC_SECRET, requireHmac: true, nowMs: BASE_TS }).valid, true);
  assert.equal(
    verifyLeaderboardSnapshot({ ...oddSnap, receiptsMerkleRoot: '0'.repeat(64) }, [r1, r2, r3], { hmacSecret: HMAC_SECRET, requireHmac: true, nowMs: BASE_TS }).valid,
    false
  );
});

test('peer-review: Unicode/ZWSP/homoglyph mainnet cluster & RPC URL bypass resistance', () => {
  for (const trickyCluster of ['MAINNET', 'mainnet\u200B-beta', 'm\u0430innet', 'devnet ', ' devnet']) {
    if (trickyCluster.trim() === 'devnet') continue;
    assert.throws(() => assertStrictDevnetCluster(trickyCluster));
  }
  for (const trickyUrl of [
    'https://api.mainnet-beta.solana.com/?cluster=devnet',
    'https://api.devnet.solana.com@api.mainnet-beta.solana.com',
    'javascript:alert(1)',
    'http://api.devnet.solana.com',
  ]) {
    assert.throws(() => assertStrictDevnetRpcUrl(trickyUrl));
  }
});

test('peer-review: duplicate nonce replay & BoundedAntiReplayNonceStore eviction boundary fail closed', () => {
  const store = new BoundedAntiReplayNonceStore({ maxNonces: 2 });
  assert.equal(store.consume('n1', BASE_TS + 1000).accepted, true);
  assert.equal(store.consume('n1', BASE_TS + 1000).accepted, false);
  assert.equal(store.consume('n2', BASE_TS + 2000).accepted, true);
  assert.equal(store.consume('n3', BASE_TS + 3000).accepted, true);
  // Boundary: exact watermark timestamp (BASE_TS + 1000) is rejected fail-closed
  assert.equal(store.consume('n-eq-wm', BASE_TS + 1000).accepted, false);
  // Out-of-order duplicate nonce in replayLeaderboard rejects the duplicate cleanly
  const a = createAchievementReceipt(makeProof({ nonce: 'dup-nonce-99', playerId: 'p1', score: 150, achievedAtMs: BASE_TS + 1000 }), { hmacSecret: HMAC_SECRET });
  const b = createAchievementReceipt(makeProof({ nonce: 'dup-nonce-99', playerId: 'p1', score: 250, achievedAtMs: BASE_TS + 2000 }), { hmacSecret: HMAC_SECRET });
  const snap = replayLeaderboard([b, a], { hmacSecret: HMAC_SECRET, requireHmac: true, nowMs: BASE_TS + 5000 });
  assert.equal(snap.acceptedCount, 1);
  assert.equal(snap.rejectedCount, 1);
});
