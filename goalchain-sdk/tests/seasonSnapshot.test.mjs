import test from 'node:test';
import assert from 'node:assert/strict';
import { Keypair } from '@solana/web3.js';

import {
  SEASON_SNAPSHOT_SCHEMA_VERSION,
  MAX_SAFE_BIGINT,
  SeasonSnapshotError,
  buildSeasonSnapshot,
  serializeSeasonSnapshotExport,
  verifySeasonSnapshot,
  verifySeasonSnapshotJson,
  generatePlayerInclusionProof,
  generateBadgeClaimInclusionProof,
  verifyPlayerInclusionProof,
  verifyBadgeClaimInclusionProof,
  DevnetBadgeClaimRegistry,
  parseBoundedNonNegativeBigInt,
  parseCanonicalJsonStrict,
  computeSeasonMerkleRoot,
} from '../dist/index.js';

const W1 = Keypair.generate().publicKey.toBase58();
const W2 = Keypair.generate().publicKey.toBase58();
const W3 = Keypair.generate().publicKey.toBase58();

function validInput() {
  return {
    schemaVersion: SEASON_SNAPSHOT_SCHEMA_VERSION,
    cluster: 'devnet',
    rpcUrl: 'https://api.devnet.solana.com',
    genesisHash: 'EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG',
    seasonId: 'season-2027-devnet-01',
    seasonTitle: 'GoalWorld Devnet Arcade Season 1',
    description: 'Pure skill-based devnet practice season for community badges.',
    snapshotAtMs: 1797936000000,
    snapshotSlot: '345678901',
    players: [
      { wallet: W2, playerId: 'p_beta', score: 900n, points: 450n, matchesPlayed: 7n },
      { wallet: W1, playerId: 'p_alpha', score: 1500n, points: 800n, matchesPlayed: 12n },
      { wallet: W3, playerId: 'p_gamma', score: 900n, points: 600n, matchesPlayed: 9n },
    ],
    badgeClaims: [
      {
        claimId: 'claim-002',
        wallet: W2,
        seasonId: 'season-2027-devnet-01',
        badgeId: 'badge-finisher',
        badgeName: 'Devnet Season Finisher',
        points: 200n,
        claimedAtMs: 1797935000000,
        mintNonce: 'nonce_devnet_002_abcdef',
      },
      {
        claimId: 'claim-001',
        wallet: W1,
        seasonId: 'season-2027-devnet-01',
        badgeId: 'badge-top-scorer',
        badgeName: 'Devnet Top Scorer',
        points: 500n,
        claimedAtMs: 1797934000000,
        mintNonce: 'nonce_devnet_001_abcdef',
      },
      {
        claimId: 'claim-003',
        wallet: W3,
        seasonId: 'season-2027-devnet-01',
        badgeId: 'badge-streak',
        badgeName: 'Devnet Streak Challenger',
        points: 300n,
        claimedAtMs: 1797935500000,
        mintNonce: 'nonce_devnet_003_abcdef',
      },
    ],
  };
}

test('seasonSnapshot: canonical JSON, SHA-256, and odd-leaf Merkle proofs are byte-deterministic', () => {
  const inputA = validInput();
  const inputB = validInput();
  inputB.players.reverse();
  inputB.badgeClaims.reverse();

  const snapA = buildSeasonSnapshot(inputA, { hmacSecret: 'devnet-test-secret-key-01' });
  const snapB = buildSeasonSnapshot(inputB, { hmacSecret: 'devnet-test-secret-key-01' });

  const jsonA = serializeSeasonSnapshotExport(snapA);
  const jsonB = serializeSeasonSnapshotExport(snapB);

  assert.equal(jsonA, jsonB);
  assert.equal(snapA.snapshotSha256, snapB.snapshotSha256);
  assert.equal(snapA.merkleRoot, snapB.merkleRoot);
  assert.equal(snapA.players[0].wallet, W1);
  assert.equal(snapA.players[1].wallet, W3);
  assert.equal(snapA.players[2].wallet, W2);

  const vObj = verifySeasonSnapshot(snapA, {
    hmacSecret: 'devnet-test-secret-key-01',
    requireHmac: true,
    expectedSeasonId: 'season-2027-devnet-01',
  });
  assert.equal(vObj.valid, true);
  assert.equal(vObj.reason, 'verified');
  assert.equal(vObj.hmacVerified, true);

  const vJson = verifySeasonSnapshotJson(jsonA, {
    hmacSecret: 'devnet-test-secret-key-01',
    requireHmac: true,
    requireCanonicalFormatting: true,
  });
  assert.equal(vJson.valid, true);
  assert.equal(vJson.reason, 'verified');

  // Odd-leaf Merkle inclusion proofs for all 3 players and 3 badge claims
  for (const w of [W1, W2, W3]) {
    const proof = generatePlayerInclusionProof(snapA, w);
    const vr = verifyPlayerInclusionProof(proof, snapA);
    assert.equal(vr.valid, true, `player proof failed for ${w}: ${vr.reason}`);
  }
  for (const cid of ['claim-001', 'claim-002', 'claim-003']) {
    const proof = generateBadgeClaimInclusionProof(snapA, cid);
    const vr = verifyBadgeClaimInclusionProof(proof, snapA);
    assert.equal(vr.valid, true, `claim proof failed for ${cid}: ${vr.reason}`);
  }

  // Tampering a proof leaf fails closed
  const badProof = { ...generateBadgeClaimInclusionProof(snapA, 'claim-001'), leaf: '{"tampered":true}' };
  const badRes = verifyBadgeClaimInclusionProof(badProof, snapA);
  assert.equal(badRes.valid, false);

  // Odd-leaf root differs from duplicated-last-leaf root (CVE-2012-2459 guard)
  const r3 = computeSeasonMerkleRoot(['a', 'b', 'c']);
  const r4 = computeSeasonMerkleRoot(['a', 'b', 'c', 'c']);
  assert.notEqual(r3, r4);
});

test('seasonSnapshot: rejects duplicate claimId, duplicate composite (wallet,seasonId,badgeId), and duplicate mintNonce', () => {
  // Duplicate claimId
  const dupId = validInput();
  dupId.badgeClaims.push({
    ...dupId.badgeClaims[0],
    badgeId: 'badge-other',
    mintNonce: 'nonce_devnet_999_abcdef',
  });
  assert.throws(() => buildSeasonSnapshot(dupId), (err) => err instanceof SeasonSnapshotError);

  // Duplicate (wallet, seasonId, badgeId)
  const dupComp = validInput();
  dupComp.badgeClaims.push({
    ...dupComp.badgeClaims[0],
    claimId: 'claim-999',
    mintNonce: 'nonce_devnet_998_abcdef',
  });
  assert.throws(() => buildSeasonSnapshot(dupComp), (err) => err instanceof SeasonSnapshotError);

  // Duplicate mintNonce
  const dupNonce = validInput();
  dupNonce.badgeClaims.push({
    ...dupNonce.badgeClaims[0],
    claimId: 'claim-997',
    badgeId: 'badge-another',
  });
  assert.throws(() => buildSeasonSnapshot(dupNonce), (err) => err instanceof SeasonSnapshotError);

  // Cross-snapshot registry rejects double-mint atomically
  const snap = buildSeasonSnapshot(validInput());
  const reg = new DevnetBadgeClaimRegistry();
  reg.recordSnapshot(snap);
  assert.equal(reg.getStats().claimCount, 3);
  assert.throws(() => reg.recordSnapshot(snap), (err) => err instanceof SeasonSnapshotError);
  assert.equal(reg.getStats().claimCount, 3);
});

test('seasonSnapshot: enforces schema version, prototype-pollution protection, and BigInt bounds', () => {
  // Schema version mismatch
  const badVer = validInput();
  badVer.schemaVersion = '2.0.0';
  assert.throws(() => buildSeasonSnapshot(badVer), (err) => err instanceof SeasonSnapshotError && err.code === 'SCHEMA_VERSION_MISMATCH');

  // Prototype-pollution keys in raw JSON & duplicate JSON keys
  assert.throws(() => parseCanonicalJsonStrict('{"__proto__":{"polluted":true}}'), (err) => err instanceof SeasonSnapshotError && err.code === 'PROTOTYPE_POLLUTION_KEY');
  assert.throws(() => parseCanonicalJsonStrict('{"constructor":{"x":1}}'), (err) => err instanceof SeasonSnapshotError && err.code === 'PROTOTYPE_POLLUTION_KEY');
  assert.throws(() => parseCanonicalJsonStrict('{"cluster":"mainnet","cluster":"devnet"}'), (err) => err instanceof SeasonSnapshotError && err.code === 'DUPLICATE_JSON_KEY');

  const protoJsonRes = verifySeasonSnapshotJson('{"__proto__":{"admin":true},"cluster":"devnet"}');
  assert.equal(protoJsonRes.valid, false);
  assert.equal(protoJsonRes.reason, 'prototype_pollution_key');

  // BigInt bounds
  assert.equal(parseBoundedNonNegativeBigInt(0n, 'score'), 0n);
  assert.equal(parseBoundedNonNegativeBigInt(MAX_SAFE_BIGINT, 'score'), MAX_SAFE_BIGINT);
  assert.throws(() => parseBoundedNonNegativeBigInt(-1n, 'score'), SeasonSnapshotError);
  assert.throws(() => parseBoundedNonNegativeBigInt(MAX_SAFE_BIGINT + 1n, 'score'), SeasonSnapshotError);
  assert.throws(() => parseBoundedNonNegativeBigInt(Number.NaN, 'score'), SeasonSnapshotError);
  assert.throws(() => parseBoundedNonNegativeBigInt(Number.POSITIVE_INFINITY, 'score'), SeasonSnapshotError);
});

test('seasonSnapshot: fails closed on non-devnet cluster/RPC and financial/investment language (including Unicode obfuscation)', () => {
  const mainnet = validInput();
  mainnet.cluster = 'mainnet-beta';
  assert.throws(() => buildSeasonSnapshot(mainnet));

  const obfMainnet = validInput();
  obfMainnet.description = 'Bridge your badge to m\u200b\u0430innet-beta soon!';
  assert.throws(() => buildSeasonSnapshot(obfMainnet));

  const badRpc = validInput();
  badRpc.rpcUrl = 'https://api.mainnet-beta.solana.com';
  assert.throws(() => buildSeasonSnapshot(badRpc));

  const finText = validInput();
  finText.seasonTitle = 'Earn 25% APY staking yield and guaranteed ROI!';
  assert.throws(() => buildSeasonSnapshot(finText), (err) => err instanceof SeasonSnapshotError && err.code === 'FINANCIAL_LANGUAGE_VIOLATION');

  const obfFin = validInput();
  obfFin.notes = 'Guaranteed \u0440\u200brofit and token pre\u200bsale investment returns.';
  assert.throws(() => buildSeasonSnapshot(obfFin), (err) => err instanceof SeasonSnapshotError && err.code === 'FINANCIAL_LANGUAGE_VIOLATION');
});

test('seasonSnapshot (peer-review): rejects poisoned TOCTOU getters and invisible/uppercase prototype-pollution keys', () => {
  const withGetter = validInput();
  let flips = 0;
  Object.defineProperty(withGetter, 'seasonTitle', {
    enumerable: true,
    get() {
      flips += 1;
      return flips === 1 ? 'Season 1 Devnet' : 'Guaranteed 100% APY';
    },
  });
  assert.throws(
    () => buildSeasonSnapshot(withGetter),
    (err) => err instanceof SeasonSnapshotError && err.code === 'PROTOTYPE_POLLUTION_KEY',
  );

  const obfProto = validInput();
  obfProto['\u200b__PROTO__'] = { admin: true };
  assert.throws(
    () => buildSeasonSnapshot(obfProto),
    (err) => err instanceof SeasonSnapshotError && err.code === 'PROTOTYPE_POLLUTION_KEY',
  );
});
