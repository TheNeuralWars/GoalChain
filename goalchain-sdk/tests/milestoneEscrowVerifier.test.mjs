import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import { PublicKey } from '@solana/web3.js';

import {
  MILESTONE_ESCROW_SCHEMA_VERSION,
  MILESTONE_ESCROW_CLUSTER,
  MILESTONE_ESCROW_MAX_U64,
  MILESTONE_ESCROW_STATES,
  MILESTONE_ESCROW_TERMINAL_STATES,
  MilestoneEscrowError,
  assertMilestoneDevnetCluster,
  parseMilestoneU64,
  validateMilestonePubkey,
  isAllowedMilestoneTransition,
  computeMilestoneEscrowDigest,
  verifyMilestoneEscrowLedger,
  exportMilestoneEscrowSummary,
  SOLANA_GENESIS_HASHES,
} from '../dist/index.js';

// Deterministic valid 32-byte Solana Base58 pubkeys (offline, zero Keypair randomness)
function makeDeterministicPubkey(seedByte) {
  const bytes = Uint8Array.from({ length: 32 }, (_, idx) => (seedByte + idx * 7) & 0xff);
  return new PublicKey(bytes).toBase58();
}

const ESCROW_PUBKEY = makeDeterministicPubkey(11);
const AUTHORITY_PUBKEY = makeDeterministicPubkey(23);
const VERIFIER_PUBKEY = makeDeterministicPubkey(37);
const CLAIMANT_A_PUBKEY = makeDeterministicPubkey(53);
const CLAIMANT_B_PUBKEY = makeDeterministicPubkey(71);

function sha256(label) {
  return crypto.createHash('sha256').update(label, 'utf8').digest('hex');
}

const PROOF_MS1 = sha256('goalchain:devnet:proof:ms-01');
const PROOF_MS3 = sha256('goalchain:devnet:proof:ms-03');
const CLAIM_PROOF_MS1 = sha256('goalchain:devnet:claim-proof:ms-01');

function makeValidLedgerInput() {
  return {
    schemaVersion: MILESTONE_ESCROW_SCHEMA_VERSION,
    ledgerId: 'goalchain-devnet-escrow-season-01',
    cluster: MILESTONE_ESCROW_CLUSTER,
    network: MILESTONE_ESCROW_CLUSTER,
    rpcUrl: 'https://api.devnet.solana.com',
    escrowPubkey: ESCROW_PUBKEY,
    authorityPubkey: AUTHORITY_PUBKEY,
    title: 'Devnet Season 1 Achievement Milestone Escrow',
    description: 'Deterministic devnet play-credits escrow verification. Return to arena after each match.',
    milestones: [
      {
        milestoneId: 'ms-01-hat-trick',
        title: 'Hat Trick Striker',
        description: 'Score 3 goals in a devnet arcade match. Fastest Net finish bonus.',
        achievementKey: 'achievement:hat-trick:v1',
        rewardLamports: 1_500_000n,
        createdAtMs: 1_800_000_000_000,
        expiresAtMs: 1_800_086_400_000,
        claimantPubkey: CLAIMANT_A_PUBKEY,
        proofCommitmentSha256: PROOF_MS1,
        initialState: 'pending',
        metadata: {
          mode: 'arcade-solo',
          securityCheck: 'passed',
          matchNumber: 42,
          tags: ['devnet', 'play-credits-only'],
        },
      },
      {
        milestoneId: 'ms-02-clean-sheet',
        title: 'Clean Sheet Keeper',
        description: 'Finish a devnet match with zero goals conceded.',
        rewardLamports: 500_000,
        createdAtMs: 1_800_000_000_000,
        expiresAtMs: 1_800_010_000_000,
      },
      {
        milestoneId: 'ms-03-playmaker',
        title: 'Playmaker Assist Streak',
        description: 'Log 5 assists across verified devnet fixtures.',
        rewardLamports: '750000',
        createdAtMs: 1_800_000_000_000,
        expiresAtMs: 1_800_020_000_000,
      },
      {
        milestoneId: 'ms-04-kickoff-open',
        title: 'Kickoff Warmup',
        rewardLamports: 250_000n,
        createdAtMs: 1_800_000_000_000,
        expiresAtMs: 1_800_099_000_000,
      },
    ],
    transitions: [
      {
        idempotencyKey: 'idem-ms01-verify-001',
        milestoneId: 'ms-01-hat-trick',
        fromState: 'pending',
        toState: 'verified',
        timestampMs: 1_800_000_005_000,
        proofHashSha256: PROOF_MS1,
        verifierPubkey: VERIFIER_PUBKEY,
        verifierRef: 'oracle-devnet-01',
        metadata: { replaySeed: 9001, verifiedGoals: 3 },
      },
      {
        idempotencyKey: 'idem-ms01-claim-002',
        milestoneId: 'ms-01-hat-trick',
        fromState: 'verified',
        toState: 'claimed',
        timestampMs: 1_800_086_400_000, // exact boundary timestampMs === expiresAtMs is valid
        claimantPubkey: CLAIMANT_A_PUBKEY,
        rewardLamports: 1_500_000n,
        claimProofSha256: CLAIM_PROOF_MS1,
        metadata: { slot: 350_000_123n },
      },
      {
        idempotencyKey: 'idem-ms02-expire-003',
        milestoneId: 'ms-02-clean-sheet',
        fromState: 'pending',
        toState: 'expired',
        timestampMs: 1_800_010_000_000, // exact boundary timestampMs === expiresAtMs is valid
        reason: 'Milestone claim window elapsed on devnet.',
      },
      {
        idempotencyKey: 'idem-ms03-verify-004',
        milestoneId: 'ms-03-playmaker',
        fromState: 'pending',
        toState: 'verified',
        timestampMs: 1_800_000_005_000,
        proofHashSha256: PROOF_MS3,
        verifierRef: 'replay-verifier-02',
      },
      {
        idempotencyKey: 'idem-ms03-expire-005',
        milestoneId: 'ms-03-playmaker',
        fromState: 'verified',
        toState: 'expired',
        timestampMs: 1_800_025_000_000, // > expiresAtMs
        reason: 'Verified milestone was not claimed before expiry window.',
      },
    ],
  };
}

function hasFinding(report, code) {
  return report.findings.some((f) => f.code === code);
}

function assertKeysSortedDeep(value) {
  if (Array.isArray(value)) {
    for (const item of value) {
      assertKeysSortedDeep(item);
    }
    return;
  }
  if (value !== null && typeof value === 'object') {
    const keys = Object.keys(value);
    assert.deepEqual(keys, [...keys].sort());
    for (const key of keys) {
      assertKeysSortedDeep(value[key]);
    }
  }
}

test('milestoneEscrowVerifier: happy path multi-milestone lifecycle and byte-identical canonical digest', () => {
  assert.deepEqual(MILESTONE_ESCROW_STATES, ['pending', 'verified', 'claimed', 'expired']);
  assert.deepEqual(MILESTONE_ESCROW_TERMINAL_STATES, ['claimed', 'expired']);

  assert.equal(isAllowedMilestoneTransition('pending', 'verified'), true);
  assert.equal(isAllowedMilestoneTransition('verified', 'claimed'), true);
  assert.equal(isAllowedMilestoneTransition('pending', 'expired'), true);
  assert.equal(isAllowedMilestoneTransition('verified', 'expired'), true);
  assert.equal(isAllowedMilestoneTransition('pending', 'claimed'), false);
  assert.equal(isAllowedMilestoneTransition('verified', 'pending'), false);
  assert.equal(isAllowedMilestoneTransition('claimed', 'verified'), false);
  assert.equal(isAllowedMilestoneTransition('claimed', 'expired'), false);
  assert.equal(isAllowedMilestoneTransition('expired', 'claimed'), false);

  const ledgerA = makeValidLedgerInput();
  const digestA = computeMilestoneEscrowDigest(ledgerA);
  assert.match(digestA, /^[0-9a-f]{64}$/);

  // Permute milestone declaration order, top-level key order, nested metadata key order,
  // and omit redundant `network` (using only `cluster: 'devnet'`) with stringified lamports
  const ledgerB = {
    transitions: ledgerA.transitions.map((t) => ({ ...t })),
    milestones: [...ledgerA.milestones].reverse(),
    authorityPubkey: ledgerA.authorityPubkey,
    escrowPubkey: ledgerA.escrowPubkey,
    description: ledgerA.description,
    title: ledgerA.title,
    rpcUrl: ledgerA.rpcUrl,
    cluster: 'devnet',
    ledgerId: ledgerA.ledgerId,
    schemaVersion: ledgerA.schemaVersion,
  };
  ledgerB.milestones[3] = {
    ...ledgerA.milestones[0],
    rewardLamports: '1500000',
    metadata: {
      tags: ['devnet', 'play-credits-only'],
      matchNumber: 42,
      securityCheck: 'passed',
      mode: 'arcade-solo',
    },
  };
  ledgerB.transitions[1] = {
    ...ledgerA.transitions[1],
    rewardLamports: '1500000',
  };

  const digestB = computeMilestoneEscrowDigest(ledgerB);
  assert.equal(digestA, digestB);

  // Also verify with only `network: 'devnet'` (omitting `cluster`)
  const ledgerC = { ...ledgerA };
  delete ledgerC.cluster;
  assert.equal(computeMilestoneEscrowDigest(ledgerC), digestA);

  // Full verification report + options
  const sealedLedger = { ...ledgerA, ledgerDigestSha256: digestA };
  const report = verifyMilestoneEscrowLedger(sealedLedger, {
    expectedLedgerId: ledgerA.ledgerId,
    expectedEscrowPubkey: ESCROW_PUBKEY,
    expectedAuthorityPubkey: AUTHORITY_PUBKEY,
    expectedLedgerDigestSha256: digestA,
    minTimestampMs: 1_799_000_000_000,
    maxTimestampMs: 1_801_000_000_000,
  });

  assert.equal(report.ok, true);
  assert.equal(report.verdict, 'PASS');
  assert.equal(report.cluster, 'devnet');
  assert.equal(report.network, 'devnet');
  assert.equal(report.milestoneCount, 4);
  assert.equal(report.transitionCount, 5);
  assert.deepEqual(report.finalStates, {
    'ms-01-hat-trick': 'claimed',
    'ms-02-clean-sheet': 'expired',
    'ms-03-playmaker': 'expired',
    'ms-04-kickoff-open': 'pending',
  });
  assert.equal(report.totalEscrowLamports, 3_000_000n);
  assert.equal(report.totalClaimedLamports, 1_500_000n);
  assert.equal(report.totalExpiredLamports, 1_250_000n);
  assert.equal(report.ledgerDigestSha256, digestA);
  assert.deepEqual(report.findings, []);

  // Deterministic sorted-key JSON summary export (byte-identical across permutations)
  const summaryJsonA = exportMilestoneEscrowSummary(ledgerA);
  const summaryJsonB = exportMilestoneEscrowSummary(ledgerB);
  assert.equal(summaryJsonA, summaryJsonB);

  const parsedSummary = JSON.parse(summaryJsonA);
  assertKeysSortedDeep(parsedSummary);
  assert.equal(parsedSummary.ok, true);
  assert.equal(parsedSummary.verdict, 'PASS');
  assert.equal(parsedSummary.cluster, 'devnet');
  assert.equal(parsedSummary.milestoneCount, 4);
  assert.equal(parsedSummary.transitionCount, 5);
  assert.deepEqual(parsedSummary.finalStates, {
    'ms-01-hat-trick': 'claimed',
    'ms-02-clean-sheet': 'expired',
    'ms-03-playmaker': 'expired',
    'ms-04-kickoff-open': 'pending',
  });
  assert.equal(parsedSummary.totalEscrowLamports, '3000000');
  assert.equal(parsedSummary.totalClaimedLamports, '1500000');
  assert.equal(parsedSummary.totalExpiredLamports, '1250000');
  assert.equal(parsedSummary.ledgerDigestSha256, digestA);
  assert.deepEqual(parsedSummary.findings, []);

  // Tampered declared ledgerDigestSha256 is detected
  const tamperedDigest = { ...ledgerA, ledgerDigestSha256: sha256('wrong-digest') };
  const tamperedReport = verifyMilestoneEscrowLedger(tamperedDigest);
  assert.equal(tamperedReport.ok, false);
  assert.equal(tamperedReport.verdict, 'FAIL');
  assert.equal(tamperedReport.ledgerDigestSha256, null);
  assert.equal(hasFinding(tamperedReport, 'LEDGER_DIGEST_MISMATCH'), true);

  // Type-tagged collision freedom in metadata (1n vs 1 vs "1")
  const mBig = makeValidLedgerInput();
  mBig.milestones[0].metadata = { v: 1n };
  const mNum = makeValidLedgerInput();
  mNum.milestones[0].metadata = { v: 1 };
  const mStr = makeValidLedgerInput();
  mStr.milestones[0].metadata = { v: '1' };
  const dBig = computeMilestoneEscrowDigest(mBig);
  const dNum = computeMilestoneEscrowDigest(mNum);
  const dStr = computeMilestoneEscrowDigest(mStr);
  assert.notEqual(dBig, dNum);
  assert.notEqual(dBig, dStr);
  assert.notEqual(dNum, dStr);

  // Empty ledger is valid and deterministic
  const emptyLedger = {
    cluster: 'devnet',
    ledgerId: 'empty-devnet-escrow',
    escrowPubkey: ESCROW_PUBKEY,
    authorityPubkey: AUTHORITY_PUBKEY,
    milestones: [],
    transitions: [],
  };
  const emptyReport = verifyMilestoneEscrowLedger(emptyLedger);
  assert.equal(emptyReport.ok, true);
  assert.equal(emptyReport.verdict, 'PASS');
  assert.equal(emptyReport.milestoneCount, 0);
  assert.equal(emptyReport.transitionCount, 0);
  assert.deepEqual(emptyReport.finalStates, {});
  assert.match(emptyReport.ledgerDigestSha256, /^[0-9a-f]{64}$/);
});

test('milestoneEscrowVerifier: rejects invalid state transitions, rollbacks, premature expiry, and terminal escapes', () => {
  // 1. Skipping pending -> claimed directly
  const skipClaim = makeValidLedgerInput();
  skipClaim.transitions = [
    {
      idempotencyKey: 'idem-skip-claim',
      milestoneId: 'ms-04-kickoff-open',
      fromState: 'pending',
      toState: 'claimed',
      timestampMs: 1_800_000_010_000,
      claimantPubkey: CLAIMANT_B_PUBKEY,
      rewardLamports: 250_000n,
    },
  ];
  const rSkip = verifyMilestoneEscrowLedger(skipClaim);
  assert.equal(rSkip.ok, false);
  assert.equal(rSkip.verdict, 'FAIL');
  assert.equal(rSkip.ledgerDigestSha256, null);
  assert.equal(hasFinding(rSkip, 'INVALID_STATE_TRANSITION'), true);
  assert.throws(() => computeMilestoneEscrowDigest(skipClaim), MilestoneEscrowError);

  // 2. Rollback verified -> pending
  const rollbackVerified = makeValidLedgerInput();
  rollbackVerified.transitions = [
    {
      idempotencyKey: 'idem-v1',
      milestoneId: 'ms-04-kickoff-open',
      fromState: 'pending',
      toState: 'verified',
      timestampMs: 1_800_000_005_000,
      proofHashSha256: PROOF_MS3,
      verifierRef: 'oracle-01',
    },
    {
      idempotencyKey: 'idem-rollback-v-p',
      milestoneId: 'ms-04-kickoff-open',
      fromState: 'verified',
      toState: 'pending',
      timestampMs: 1_800_000_006_000,
    },
  ];
  const rRollback = verifyMilestoneEscrowLedger(rollbackVerified);
  assert.equal(rRollback.ok, false);
  assert.equal(hasFinding(rRollback, 'INVALID_STATE_TRANSITION'), true);

  // 3. Rollback out of terminal claimed -> verified
  const claimedToVerified = makeValidLedgerInput();
  claimedToVerified.transitions.push({
    idempotencyKey: 'idem-claimed-rollback',
    milestoneId: 'ms-01-hat-trick',
    fromState: 'claimed',
    toState: 'verified',
    timestampMs: 1_800_086_400_001,
  });
  const rClaimRollback = verifyMilestoneEscrowLedger(claimedToVerified);
  assert.equal(rClaimRollback.ok, false);
  assert.equal(hasFinding(rClaimRollback, 'TERMINAL_STATE_TRANSITION'), true);

  // 4. Expire after terminal claimed
  const claimedToExpired = makeValidLedgerInput();
  claimedToExpired.transitions.push({
    idempotencyKey: 'idem-claimed-expire',
    milestoneId: 'ms-01-hat-trick',
    fromState: 'claimed',
    toState: 'expired',
    timestampMs: 1_800_090_000_000,
  });
  const rClaimExpire = verifyMilestoneEscrowLedger(claimedToExpired);
  assert.equal(rClaimExpire.ok, false);
  assert.equal(hasFinding(rClaimExpire, 'TERMINAL_STATE_TRANSITION'), true);

  // 5. Claim after terminal expired
  const expiredToClaimed = makeValidLedgerInput();
  expiredToClaimed.transitions.push({
    idempotencyKey: 'idem-expired-claim',
    milestoneId: 'ms-03-playmaker',
    fromState: 'expired',
    toState: 'claimed',
    timestampMs: 1_800_026_000_000,
    claimantPubkey: CLAIMANT_B_PUBKEY,
    rewardLamports: 750_000n,
  });
  const rExpiredClaim = verifyMilestoneEscrowLedger(expiredToClaimed);
  assert.equal(rExpiredClaim.ok, false);
  assert.equal(hasFinding(rExpiredClaim, 'TERMINAL_STATE_TRANSITION'), true);

  // 6. Premature expiry (pending -> expired before expiresAtMs)
  const prematurePendingExpire = makeValidLedgerInput();
  prematurePendingExpire.transitions = [
    {
      idempotencyKey: 'idem-early-expire-pending',
      milestoneId: 'ms-02-clean-sheet',
      fromState: 'pending',
      toState: 'expired',
      timestampMs: 1_800_009_999_999, // 1ms before expiresAtMs
    },
  ];
  const rEarlyPending = verifyMilestoneEscrowLedger(prematurePendingExpire);
  assert.equal(rEarlyPending.ok, false);
  assert.equal(hasFinding(rEarlyPending, 'PREMATURE_EXPIRY'), true);

  // 7. Premature expiry (verified -> expired before expiresAtMs)
  const prematureVerifiedExpire = makeValidLedgerInput();
  prematureVerifiedExpire.transitions = [
    {
      idempotencyKey: 'idem-v-ms03',
      milestoneId: 'ms-03-playmaker',
      fromState: 'pending',
      toState: 'verified',
      timestampMs: 1_800_000_005_000,
      proofHashSha256: PROOF_MS3,
      verifierRef: 'oracle-01',
    },
    {
      idempotencyKey: 'idem-early-expire-verified',
      milestoneId: 'ms-03-playmaker',
      fromState: 'verified',
      toState: 'expired',
      timestampMs: 1_800_019_999_999, // 1ms before expiresAtMs
    },
  ];
  const rEarlyVerified = verifyMilestoneEscrowLedger(prematureVerifiedExpire);
  assert.equal(rEarlyVerified.ok, false);
  assert.equal(hasFinding(rEarlyVerified, 'PREMATURE_EXPIRY'), true);

  // 8. Claim after expiresAtMs (verified -> claimed at expiresAtMs + 1)
  const lateClaim = makeValidLedgerInput();
  lateClaim.transitions[1].timestampMs = 1_800_086_400_001;
  const rLateClaim = verifyMilestoneEscrowLedger(lateClaim);
  assert.equal(rLateClaim.ok, false);
  assert.equal(hasFinding(rLateClaim, 'CLAIM_AFTER_EXPIRY'), true);

  // 9. Verify after expiresAtMs
  const lateVerify = makeValidLedgerInput();
  lateVerify.transitions = [
    {
      idempotencyKey: 'idem-late-verify',
      milestoneId: 'ms-02-clean-sheet',
      fromState: 'pending',
      toState: 'verified',
      timestampMs: 1_800_010_000_001,
      proofHashSha256: PROOF_MS3,
      verifierRef: 'oracle-01',
    },
  ];
  const rLateVerify = verifyMilestoneEscrowLedger(lateVerify);
  assert.equal(rLateVerify.ok, false);
  assert.equal(hasFinding(rLateVerify, 'VERIFY_AFTER_EXPIRY'), true);

  // 10. Missing verifier ref, proof hash mismatch, claimant mismatch, zero reward, non-pending initialState
  const missingVerifier = makeValidLedgerInput();
  delete missingVerifier.transitions[0].verifierPubkey;
  delete missingVerifier.transitions[0].verifierRef;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(missingVerifier), 'MISSING_VERIFIER_REFERENCE'), true);

  const badProofCommitment = makeValidLedgerInput();
  badProofCommitment.transitions[0].proofHashSha256 = sha256('different-proof');
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(badProofCommitment), 'PROOF_HASH_MISMATCH'), true);

  const wrongClaimant = makeValidLedgerInput();
  wrongClaimant.transitions[1].claimantPubkey = CLAIMANT_B_PUBKEY;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(wrongClaimant), 'CLAIMANT_PUBKEY_MISMATCH'), true);

  const zeroRewardClaim = makeValidLedgerInput();
  zeroRewardClaim.milestones[0].rewardLamports = 0n;
  zeroRewardClaim.transitions[1].rewardLamports = 0n;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(zeroRewardClaim), 'ZERO_REWARD_LAMPORTS'), true);

  const rewardMismatch = makeValidLedgerInput();
  rewardMismatch.transitions[1].rewardLamports = 9_999_999n;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(rewardMismatch), 'REWARD_LAMPORTS_MISMATCH'), true);

  const badInitState = makeValidLedgerInput();
  badInitState.milestones[3].initialState = 'verified';
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(badInitState), 'INVALID_INITIAL_STATE'), true);
});

test('milestoneEscrowVerifier: rejects duplicate idempotencyKey replays and duplicate milestone claims', () => {
  // 1. Duplicate idempotencyKey across two different milestones
  const dupIdem = makeValidLedgerInput();
  dupIdem.transitions[2].idempotencyKey = dupIdem.transitions[0].idempotencyKey;
  const rDupIdem = verifyMilestoneEscrowLedger(dupIdem);
  assert.equal(rDupIdem.ok, false);
  assert.equal(rDupIdem.verdict, 'FAIL');
  assert.equal(rDupIdem.ledgerDigestSha256, null);
  assert.equal(hasFinding(rDupIdem, 'DUPLICATE_IDEMPOTENCY_KEY'), true);

  // 2. Duplicate claim on same milestone with fresh idempotencyKey (forged fromState: "verified")
  const dupClaimForged = makeValidLedgerInput();
  dupClaimForged.transitions.push({
    idempotencyKey: 'idem-ms01-double-claim-forged',
    milestoneId: 'ms-01-hat-trick',
    fromState: 'verified',
    toState: 'claimed',
    timestampMs: 1_800_086_400_000,
    claimantPubkey: CLAIMANT_A_PUBKEY,
    rewardLamports: 1_500_000n,
  });
  const rDupClaimForged = verifyMilestoneEscrowLedger(dupClaimForged);
  assert.equal(rDupClaimForged.ok, false);
  assert.equal(hasFinding(rDupClaimForged, 'DUPLICATE_CLAIM_REJECTED'), true);

  // 3. Duplicate claim on same milestone with fromState: "claimed"
  const dupClaimSameState = makeValidLedgerInput();
  dupClaimSameState.transitions.push({
    idempotencyKey: 'idem-ms01-double-claim-same',
    milestoneId: 'ms-01-hat-trick',
    fromState: 'claimed',
    toState: 'claimed',
    timestampMs: 1_800_086_400_000,
    claimantPubkey: CLAIMANT_A_PUBKEY,
    rewardLamports: 1_500_000n,
  });
  const rDupClaimSame = verifyMilestoneEscrowLedger(dupClaimSameState);
  assert.equal(rDupClaimSame.ok, false);
  assert.equal(hasFinding(rDupClaimSame, 'DUPLICATE_CLAIM_REJECTED'), true);

  // 4. Invalid / missing / padded / overly long idempotencyKey
  for (const badKey of [undefined, '', '   ', ' idem-01', 'idem 01', 'a'.repeat(129), 'idem\u200B01']) {
    const ledger = makeValidLedgerInput();
    ledger.transitions[0].idempotencyKey = badKey;
    const r = verifyMilestoneEscrowLedger(ledger);
    assert.equal(r.ok, false, `Expected failure for idempotencyKey=${String(badKey)}`);
    assert.equal(hasFinding(r, 'INVALID_IDEMPOTENCY_KEY'), true);
  }

  // 5. Fail-closed JSON summary on FAIL includes verdict "FAIL", ledgerDigestSha256: null, and findings
  const failSummaryStr = exportMilestoneEscrowSummary(dupIdem);
  const failSummary = JSON.parse(failSummaryStr);
  assertKeysSortedDeep(failSummary);
  assert.equal(failSummary.ok, false);
  assert.equal(failSummary.verdict, 'FAIL');
  assert.equal(failSummary.ledgerDigestSha256, null);
  assert.ok(failSummary.findings.some((f) => f.code === 'DUPLICATE_IDEMPOTENCY_KEY'));
});

test('milestoneEscrowVerifier: enforces devnet-only cluster/network and blocks financial/securities language with Unicode evasion', () => {
  // 1. Strictly "devnet" only
  assert.equal(assertMilestoneDevnetCluster('devnet'), 'devnet');
  const disallowedClusters = [
    'mainnet',
    'mainnet-beta',
    'testnet',
    'localnet',
    'DEVNET',
    ' devnet ',
    '',
    'devn\u0435t', // Cyrillic small ie
    'dev\u200Bnet', // ZWSP
    'devnet\u0301', // combining acute accent
    null,
    undefined,
    123,
    true,
  ];
  for (const badCluster of disallowedClusters) {
    assert.throws(() => assertMilestoneDevnetCluster(badCluster), MilestoneEscrowError);
    const ledger = makeValidLedgerInput();
    ledger.cluster = badCluster;
    const r = verifyMilestoneEscrowLedger(ledger);
    assert.equal(r.ok, false, `Expected NON_DEVNET_NETWORK for cluster=${String(badCluster)}`);
    assert.equal(hasFinding(r, 'NON_DEVNET_NETWORK'), true);
  }

  // Missing both cluster and network fails closed
  const missingNet = makeValidLedgerInput();
  delete missingNet.cluster;
  delete missingNet.network;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(missingNet), 'NON_DEVNET_NETWORK'), true);

  // Non-devnet markers embedded in strings (including homoglyphs & ZWSP & genesis hash)
  const nonDevnetPayloads = [
    'Deployed on mainnet-beta cluster',
    'Switch to m\u0430innet for settlement', // Cyrillic a
    'Sync with test\u200Bnet validator', // ZWSP
    'Run on local\u0301net sandbox', // combining mark
    `Genesis ${SOLANA_GENESIS_HASHES.mainnetBeta}`,
  ];
  for (const text of nonDevnetPayloads) {
    const ledger = makeValidLedgerInput();
    ledger.milestones[0].description = text;
    const r = verifyMilestoneEscrowLedger(ledger);
    assert.equal(r.ok, false, `Expected NON_DEVNET_NETWORK for text=${text}`);
    assert.equal(hasFinding(r, 'NON_DEVNET_NETWORK'), true);
  }

  // Non-devnet rpcUrl rejected
  const badRpcLedger = makeValidLedgerInput();
  badRpcLedger.rpcUrl = 'https://api.mainnet-beta.solana.com';
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(badRpcLedger), 'NON_DEVNET_NETWORK'), true);

  // 2. Zero-investment / financial-return / token-sale / ICO / IDO / presale / ROI / APY / yield / staking-profit / securities
  const financialPayloads = [
    'Guaranteed 120% APY on every milestone claim',
    'High ROI investment opportunity for early holders',
    'Join our token sale and ICO presale allocation',
    'Upcoming IDO launch with passive income',
    'Earn staking-profit and revenue share dividends',
    'Unregistered securities offering for players',
    // NFKC fullwidth evasion
    'Claim your \uFF32\uFF2F\uFF29 and \uFF21\uFF30\uFF39 bonus',
    'Join the \uFF50\uFF52\uFF45\uFF53\uFF41\uFF4C\uFF45 today',
    // ZWSP / soft-hyphen evasion
    'Earn sta\u200Bking-pro\u00ADfit from badges',
    'Private to\u200Bken sa\u200Ble round',
    // Combining marks evasion
    'Compound y\u0301ie\u0301ld and secu\u0301rities',
    // Cyrillic homoglyph evasion
    'Unlock \u0440rofit and in\u0475estment returns', // Cyrillic p, v
    'St\u0430king \u0440rofit distribution', // Cyrillic a, p
    // Greek homoglyph evasion
    'High \u0391\u03A1Y and \u03B9nvestment pool', // Greek Alpha, Rho, iota
    // Armenian homoglyph evasion
    'Exclusive t\u0585ken s\u0561le bonus', // Armenian o, a
    // Small-caps homoglyph evasion
    'Daily \u1D18\u0280\u1D0F\uA730\u026A\u1D1B payout',
    'Join \u1D1B\u1D0F\u1D0B\u1D07\u0274 \uA731\u1D00\u029F\u1D07 now',
    // CamelCase & spaced letters
    'boostedHighROIReward',
    's e c u r i t i e s claim',
  ];

  for (const text of financialPayloads) {
    const ledger = makeValidLedgerInput();
    ledger.milestones[0].title = text;
    const r = verifyMilestoneEscrowLedger(ledger);
    assert.equal(r.ok, false, `Expected FINANCIAL_LANGUAGE_VIOLATION for title="${text}"`);
    assert.equal(
      hasFinding(r, 'FINANCIAL_LANGUAGE_VIOLATION'),
      true,
      `Expected FINANCIAL_LANGUAGE_VIOLATION for "${text}", got: ${JSON.stringify(r.findings.map((f) => f.code))}`,
    );
  }

  // Also catches financial language hidden inside nested metadata KEYS and transition reason
  const metaKeyFin = makeValidLedgerInput();
  metaKeyFin.milestones[0].metadata = { guaranteedProfitBps: 500 };
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(metaKeyFin), 'FINANCIAL_LANGUAGE_VIOLATION'), true);

  const reasonFin = makeValidLedgerInput();
  reasonFin.transitions[2].reason = 'Token presale window closed';
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(reasonFin), 'FINANCIAL_LANGUAGE_VIOLATION'), true);
});

test('milestoneEscrowVerifier: enforces strict hex hash, Base58 pubkeys, timestamps, and u64 lamport bounds', () => {
  // 1. Strict 64-char lowercase hex validation
  const badHashes = [
    PROOF_MS1.toUpperCase(),
    PROOF_MS1.slice(0, 63),
    `${PROOF_MS1}0`,
    `0x${PROOF_MS1}`,
    'g'.repeat(64),
    ` ${PROOF_MS1}`,
    12345,
    null,
  ];
  for (const badHash of badHashes) {
    const ledger = makeValidLedgerInput();
    ledger.transitions[0].proofHashSha256 = badHash;
    const r = verifyMilestoneEscrowLedger(ledger);
    assert.equal(r.ok, false);
    assert.equal(hasFinding(r, 'INVALID_HASH_FORMAT'), true);
  }

  // 2. Strict Solana Base58 pubkey validation (32-44 chars, no 0/O/I/l, canonical 32 bytes)
  assert.equal(validateMilestonePubkey(ESCROW_PUBKEY, 'escrowPubkey'), ESCROW_PUBKEY);
  const badPubkeys = [
    '1'.repeat(31), // too short
    '1'.repeat(45), // too long
    `0${ESCROW_PUBKEY.slice(1)}`, // forbidden '0'
    `O${ESCROW_PUBKEY.slice(1)}`, // forbidden 'O'
    `I${ESCROW_PUBKEY.slice(1)}`, // forbidden 'I'
    `l${ESCROW_PUBKEY.slice(1)}`, // forbidden 'l'
    'A'.repeat(32), // invalid 32-byte roundtrip
    'z'.repeat(44), // overflows 32 bytes
    ` ${ESCROW_PUBKEY}`, // leading whitespace
    `${ESCROW_PUBKEY}\u200B`, // ZWSP
    '',
    42,
    null,
  ];
  for (const badPk of badPubkeys) {
    assert.throws(() => validateMilestonePubkey(badPk, 'pubkey'), MilestoneEscrowError);
  }

  for (const field of ['escrowPubkey', 'authorityPubkey']) {
    const ledger = makeValidLedgerInput();
    ledger[field] = `0${ESCROW_PUBKEY.slice(1)}`;
    const r = verifyMilestoneEscrowLedger(ledger);
    assert.equal(r.ok, false);
    assert.equal(hasFinding(r, 'INVALID_PUBKEY'), true);
  }
  const badClaimant = makeValidLedgerInput();
  badClaimant.transitions[1].claimantPubkey = `I${CLAIMANT_A_PUBKEY.slice(1)}`;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(badClaimant), 'INVALID_PUBKEY'), true);

  // Mainnet genesis hash rejected in pubkey field
  const mainnetGenesisPk = makeValidLedgerInput();
  mainnetGenesisPk.escrowPubkey = SOLANA_GENESIS_HASHES.mainnetBeta;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(mainnetGenesisPk), 'NON_DEVNET_NETWORK'), true);

  // 3. Strict finite safe non-negative integer timestamps & per-milestone monotonicity
  const badTimestamps = [
    -1,
    -0,
    1.5,
    Number.NaN,
    Number.POSITIVE_INFINITY,
    Number.NEGATIVE_INFINITY,
    Number.MAX_SAFE_INTEGER + 1,
    true,
    false,
    '1800000000000',
    1_800_000_000_000n,
    null,
  ];
  for (const badTs of badTimestamps) {
    const ledger = makeValidLedgerInput();
    ledger.transitions[0].timestampMs = badTs;
    const r = verifyMilestoneEscrowLedger(ledger);
    assert.equal(r.ok, false, `Expected INVALID_TIMESTAMP for ${String(badTs)}`);
    assert.equal(hasFinding(r, 'INVALID_TIMESTAMP'), true);
  }

  // expiresAtMs <= createdAtMs rejected
  const badWindow = makeValidLedgerInput();
  badWindow.milestones[3].expiresAtMs = badWindow.milestones[3].createdAtMs;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(badWindow), 'INVALID_EXPIRY_WINDOW'), true);

  // Transition before createdAtMs rejected
  const beforeCreate = makeValidLedgerInput();
  beforeCreate.transitions[0].timestampMs = beforeCreate.milestones[0].createdAtMs - 1;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(beforeCreate), 'TIMESTAMP_BEFORE_CREATION'), true);

  // Non-monotonic timestamp regression per milestone rejected
  const regression = makeValidLedgerInput();
  regression.transitions[1].timestampMs = regression.transitions[0].timestampMs - 1;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(regression), 'TIMESTAMP_REGRESSION'), true);

  // Global monotonic check option detects cross-milestone regression
  const globalRegReport = verifyMilestoneEscrowLedger(makeValidLedgerInput(), {
    requireGlobalMonotonicTimestamps: true,
  });
  assert.equal(globalRegReport.ok, false);
  assert.equal(hasFinding(globalRegReport, 'TIMESTAMP_REGRESSION'), true);

  // 4. Strict u64 BigInt/safe-integer rewardLamports bounds
  assert.equal(parseMilestoneU64(0n, 'v'), 0n);
  assert.equal(parseMilestoneU64(MILESTONE_ESCROW_MAX_U64, 'v'), MILESTONE_ESCROW_MAX_U64);
  assert.equal(parseMilestoneU64('18446744073709551615', 'v'), MILESTONE_ESCROW_MAX_U64);

  const badAmounts = [
    -1,
    -1n,
    '-1',
    MILESTONE_ESCROW_MAX_U64 + 1n,
    '18446744073709551616',
    1.5,
    Number.NaN,
    Number.POSITIVE_INFINITY,
    -0,
    Number.MAX_SAFE_INTEGER + 1,
    true,
    false,
    '01',
    ' 10',
    '',
    null,
  ];
  for (const badAmt of badAmounts) {
    assert.throws(() => parseMilestoneU64(badAmt, 'rewardLamports'), MilestoneEscrowError);
    const ledger = makeValidLedgerInput();
    ledger.milestones[3].rewardLamports = badAmt;
    const r = verifyMilestoneEscrowLedger(ledger);
    assert.equal(r.ok, false);
    assert.equal(hasFinding(r, 'BIGINT_BOUNDS_VIOLATION'), true);
  }

  // Max u64 single milestone succeeds, while u64 sum overflow across milestones fails
  const maxU64Ledger = makeValidLedgerInput();
  maxU64Ledger.milestones = [
    {
      milestoneId: 'ms-max-u64',
      title: 'Boundary U64 Milestone',
      rewardLamports: MILESTONE_ESCROW_MAX_U64,
      createdAtMs: 1_800_000_000_000,
      expiresAtMs: 1_800_086_400_000,
    },
  ];
  maxU64Ledger.transitions = [];
  const maxReport = verifyMilestoneEscrowLedger(maxU64Ledger);
  assert.equal(maxReport.ok, true);
  assert.equal(maxReport.totalEscrowLamports, MILESTONE_ESCROW_MAX_U64);

  const overflowLedger = makeValidLedgerInput();
  overflowLedger.milestones = [
    ...maxU64Ledger.milestones,
    {
      milestoneId: 'ms-plus-one',
      title: 'Overflow Trigger',
      rewardLamports: 1n,
      createdAtMs: 1_800_000_000_000,
      expiresAtMs: 1_800_086_400_000,
    },
  ];
  overflowLedger.transitions = [];
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(overflowLedger), 'REWARD_OVERFLOW'), true);
});

test('milestoneEscrowVerifier: rejects TOCTOU getters, Symbol keys, Proxies, non-plain objects, and prototype pollution', () => {
  // 1. TOCTOU getter (must be rejected BEFORE getter executes)
  let getterInvoked = false;
  const getterLedger = makeValidLedgerInput();
  Object.defineProperty(getterLedger, 'cluster', {
    enumerable: true,
    configurable: true,
    get() {
      getterInvoked = true;
      return 'devnet';
    },
  });
  const rGetter = verifyMilestoneEscrowLedger(getterLedger);
  assert.equal(rGetter.ok, false);
  assert.equal(hasFinding(rGetter, 'ACCESSOR_PROPERTY_REJECTED'), true);
  assert.equal(getterInvoked, false, 'TOCTOU getter must never be executed');

  // Getter inside nested metadata and options
  let nestedGetterInvoked = false;
  const nestedGetterLedger = makeValidLedgerInput();
  Object.defineProperty(nestedGetterLedger.milestones[0].metadata, 'trap', {
    enumerable: true,
    configurable: true,
    get() {
      nestedGetterInvoked = true;
      return 'ok';
    },
  });
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(nestedGetterLedger), 'ACCESSOR_PROPERTY_REJECTED'), true);
  assert.equal(nestedGetterInvoked, false);

  const getterOpts = {};
  Object.defineProperty(getterOpts, 'expectedLedgerId', {
    enumerable: true,
    get() {
      return 'goalchain-devnet-escrow-season-01';
    },
  });
  assert.equal(
    hasFinding(verifyMilestoneEscrowLedger(makeValidLedgerInput(), getterOpts), 'ACCESSOR_PROPERTY_REJECTED'),
    true,
  );

  // 2. Symbol keys (top-level, nested metadata, arrays, options)
  const symLedger = makeValidLedgerInput();
  symLedger[Symbol('hidden')] = 'mainnet';
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(symLedger), 'SYMBOL_KEY_REJECTED'), true);

  const symMeta = makeValidLedgerInput();
  symMeta.transitions[0].metadata[Symbol('sneaky')] = 1;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(symMeta), 'SYMBOL_KEY_REJECTED'), true);

  const symArr = makeValidLedgerInput();
  symArr.transitions[Symbol('arrSym')] = true;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(symArr), 'SYMBOL_KEY_REJECTED'), true);

  // 3. Proxy objects & Proxy arrays (even transparent zero-trap Proxies!)
  const transparentProxyLedger = new Proxy(makeValidLedgerInput(), {});
  const rProxyObj = verifyMilestoneEscrowLedger(transparentProxyLedger);
  assert.equal(rProxyObj.ok, false);
  assert.equal(hasFinding(rProxyObj, 'PROXY_OBJECT_REJECTED'), true);

  const proxyTransitionsLedger = makeValidLedgerInput();
  proxyTransitionsLedger.transitions = new Proxy(proxyTransitionsLedger.transitions, {});
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(proxyTransitionsLedger), 'PROXY_OBJECT_REJECTED'), true);

  const proxyMetaLedger = makeValidLedgerInput();
  proxyMetaLedger.milestones[0].metadata = new Proxy({ mode: 'arcade-solo' }, {});
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(proxyMetaLedger), 'PROXY_OBJECT_REJECTED'), true);

  // 4. Non-plain objects & custom prototypes & sparse arrays
  class CustomEscrowLedger {}
  const classInstance = Object.assign(new CustomEscrowLedger(), makeValidLedgerInput());
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(classInstance), 'PROTOTYPE_POLLUTION_REJECTED'), true);

  const customProtoMeta = makeValidLedgerInput();
  customProtoMeta.milestones[0].metadata = Object.create({ polluted: true });
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(customProtoMeta), 'PROTOTYPE_POLLUTION_REJECTED'), true);

  const dateMeta = makeValidLedgerInput();
  dateMeta.milestones[0].metadata = { created: new Date() };
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(dateMeta), 'PROTOTYPE_POLLUTION_REJECTED'), true);

  const sparseLedger = makeValidLedgerInput();
  const sparseArr = new Array(1); // sparse hole
  sparseLedger.transitions = sparseArr;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(sparseLedger), 'INVALID_INPUT'), true);

  // 5. Prototype-pollution keys (own __proto__, constructor, prototype, ZWSP & homoglyph variants)
  const protoPollutedMeta = JSON.parse('{"__proto__":{"isAdmin":true},"mode":"arcade"}');
  const protoLedger = makeValidLedgerInput();
  protoLedger.milestones[0].metadata = protoPollutedMeta;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(protoLedger), 'PROTOTYPE_POLLUTION_REJECTED'), true);

  const obfuscatedProtoKeys = [
    'constructor',
    'prototype',
    '__defineGetter__',
    '__\u200Bproto__', // ZWSP
    '__\u0440roto__', // Cyrillic p
    'con\u200Bstructor', // ZWSP
    'proto_type',
    'c.o.n.s.t.r.u.c.t.o.r',
  ];
  for (const key of obfuscatedProtoKeys) {
    const ledger = makeValidLedgerInput();
    const meta = Object.create(null);
    meta[key] = 'payload';
    ledger.milestones[0].metadata = meta;
    const r = verifyMilestoneEscrowLedger(ledger);
    assert.equal(r.ok, false, `Expected PROTOTYPE_POLLUTION_REJECTED for key="${key}"`);
    assert.equal(hasFinding(r, 'PROTOTYPE_POLLUTION_REJECTED'), true);
  }

  // Prototype-pollution identifier rejected as milestoneId / idempotencyKey
  const protoIdLedger = makeValidLedgerInput();
  protoIdLedger.milestones[3].milestoneId = 'constructor';
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(protoIdLedger), 'PROTOTYPE_POLLUTION_REJECTED'), true);

  // Circular reference rejected cleanly without stack overflow
  const circLedger = makeValidLedgerInput();
  const circMeta = { tag: 'devnet' };
  circMeta.self = circMeta;
  circLedger.milestones[0].metadata = circMeta;
  const rCirc = verifyMilestoneEscrowLedger(circLedger);
  assert.equal(rCirc.ok, false);
  assert.equal(hasFinding(rCirc, 'INVALID_INPUT'), true);
});

test('milestoneEscrowVerifier: validates options mismatches, duplicate/unknown milestoneIds, self-transitions, and >128-entry ledgers', () => {
  const valid = makeValidLedgerInput();
  const digest = computeMilestoneEscrowDigest(valid);

  // Options mismatch checks
  assert.equal(
    hasFinding(verifyMilestoneEscrowLedger(valid, { expectedLedgerId: 'other-ledger' }), 'LEDGER_ID_MISMATCH'),
    true,
  );
  assert.equal(
    hasFinding(verifyMilestoneEscrowLedger(valid, { expectedEscrowPubkey: CLAIMANT_B_PUBKEY }), 'ESCROW_PUBKEY_MISMATCH'),
    true,
  );
  assert.equal(
    hasFinding(verifyMilestoneEscrowLedger(valid, { expectedAuthorityPubkey: CLAIMANT_B_PUBKEY }), 'AUTHORITY_PUBKEY_MISMATCH'),
    true,
  );
  assert.equal(
    hasFinding(verifyMilestoneEscrowLedger(valid, { expectedLedgerDigestSha256: sha256('mismatch') }), 'LEDGER_DIGEST_MISMATCH'),
    true,
  );
  assert.equal(
    hasFinding(verifyMilestoneEscrowLedger(valid, { minTimestampMs: 1_800_000_000_001 }), 'TIMESTAMP_OUT_OF_BOUNDS'),
    true,
  );
  assert.equal(
    hasFinding(verifyMilestoneEscrowLedger(valid, { maxTimestampMs: 1_800_000_000_000 }), 'TIMESTAMP_OUT_OF_BOUNDS'),
    true,
  );
  assert.equal(
    hasFinding(verifyMilestoneEscrowLedger(valid, { minTimestampMs: 200, maxTimestampMs: 100 }), 'INVALID_TIMESTAMP'),
    true,
  );
  assert.equal(
    verifyMilestoneEscrowLedger(valid, { expectedLedgerDigestSha256: digest }).ok,
    true,
  );

  // Duplicate milestoneId & unknown milestoneId
  const dupMilestone = makeValidLedgerInput();
  dupMilestone.milestones.push({ ...dupMilestone.milestones[3] });
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(dupMilestone), 'DUPLICATE_MILESTONE_ID'), true);

  const unknownMs = makeValidLedgerInput();
  unknownMs.transitions.push({
    idempotencyKey: 'idem-unknown-ms',
    milestoneId: 'ms-does-not-exist',
    fromState: 'pending',
    toState: 'verified',
    timestampMs: 1_800_000_005_000,
    proofHashSha256: PROOF_MS3,
    verifierRef: 'oracle-01',
  });
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(unknownMs), 'UNKNOWN_MILESTONE_ID'), true);

  // Self-transitions and forged fromState mismatch
  const selfPending = makeValidLedgerInput();
  selfPending.transitions = [
    {
      idempotencyKey: 'idem-self-pending',
      milestoneId: 'ms-04-kickoff-open',
      fromState: 'pending',
      toState: 'pending',
      timestampMs: 1_800_000_005_000,
    },
  ];
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(selfPending), 'INVALID_STATE_TRANSITION'), true);

  const forgedFromState = makeValidLedgerInput();
  forgedFromState.transitions = [
    {
      idempotencyKey: 'idem-forged-from',
      milestoneId: 'ms-04-kickoff-open',
      fromState: 'verified', // actually pending
      toState: 'claimed',
      timestampMs: 1_800_000_005_000,
      claimantPubkey: CLAIMANT_B_PUBKEY,
      rewardLamports: 250_000n,
    },
  ];
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(forgedFromState), 'INVALID_STATE_TRANSITION'), true);

  // Scale check: >128 milestones & transitions (150 milestones, 300 transitions)
  const largeMilestones = [];
  const largeTransitions = [];
  for (let i = 0; i < 150; i++) {
    const id = `ms-scale-${String(i).padStart(3, '0')}`;
    const proof = sha256(`scale-proof-${i}`);
    largeMilestones.push({
      milestoneId: id,
      title: `Scale Devnet Milestone ${i}`,
      rewardLamports: 1_000n,
      createdAtMs: 1_800_000_000_000,
      expiresAtMs: 1_800_086_400_000,
      proofCommitmentSha256: proof,
    });
    largeTransitions.push({
      idempotencyKey: `idem-scale-v-${i}`,
      milestoneId: id,
      fromState: 'pending',
      toState: 'verified',
      timestampMs: 1_800_000_001_000 + i,
      proofHashSha256: proof,
      verifierRef: 'oracle-devnet-scale',
    });
    largeTransitions.push({
      idempotencyKey: `idem-scale-c-${i}`,
      milestoneId: id,
      fromState: 'verified',
      toState: 'claimed',
      timestampMs: 1_800_000_010_000 + i,
      claimantPubkey: CLAIMANT_A_PUBKEY,
      rewardLamports: 1_000n,
    });
  }
  const largeLedger = {
    cluster: 'devnet',
    ledgerId: 'goalchain-devnet-scale-150',
    escrowPubkey: ESCROW_PUBKEY,
    authorityPubkey: AUTHORITY_PUBKEY,
    milestones: largeMilestones,
    transitions: largeTransitions,
  };
  const largeReport = verifyMilestoneEscrowLedger(largeLedger);
  assert.equal(largeReport.ok, true);
  assert.equal(largeReport.verdict, 'PASS');
  assert.equal(largeReport.milestoneCount, 150);
  assert.equal(largeReport.transitionCount, 300);
  assert.equal(largeReport.totalEscrowLamports, 150_000n);
  assert.equal(largeReport.totalClaimedLamports, 150_000n);
  assert.match(largeReport.ledgerDigestSha256, /^[0-9a-f]{64}$/);
});

test('milestoneEscrowVerifier [regression]: blocks spoofed-prototype exotic builtins, Proxy functions, array getters, and non-enumerable properties', () => {
  // 1. Exotic built-ins with prototypes spoofed to Object.prototype or null
  const exoticFactories = [
    () => Object.setPrototypeOf(new Map([['a', 1]]), Object.prototype),
    () => Object.setPrototypeOf(new Set(['a']), null),
    () => Object.setPrototypeOf(new Date(1_800_000_000_000), Object.prototype),
    () => Object.setPrototypeOf(new Uint8Array([1, 2, 3]), Object.prototype),
    () => Object.setPrototypeOf(new String('devnet'), Object.prototype),
    () => Object.setPrototypeOf(/devnet/, null),
  ];
  for (const makeExotic of exoticFactories) {
    const ledger = makeValidLedgerInput();
    ledger.milestones[0].metadata = { exotic: makeExotic() };
    const report = verifyMilestoneEscrowLedger(ledger);
    assert.equal(report.ok, false);
    assert.equal(report.verdict, 'FAIL');
    assert.equal(hasFinding(report, 'PROTOTYPE_POLLUTION_REJECTED'), true);
    assert.throws(() => computeMilestoneEscrowDigest(ledger), MilestoneEscrowError);
  }

  // 2. Proxy-wrapped function must classify as PROXY_OBJECT_REJECTED (not generic INVALID_INPUT)
  const proxyFnLedger = makeValidLedgerInput();
  proxyFnLedger.milestones[0].metadata = { cb: new Proxy(() => 'devnet', {}) };
  const rProxyFn = verifyMilestoneEscrowLedger(proxyFnLedger);
  assert.equal(rProxyFn.ok, false);
  assert.equal(hasFinding(rProxyFn, 'PROXY_OBJECT_REJECTED'), true);

  // 3. Array-element TOCTOU getter must be rejected without executing the getter
  let arrayGetterFired = false;
  const arrayGetterLedger = makeValidLedgerInput();
  const baseFirstTransition = arrayGetterLedger.transitions[0];
  Object.defineProperty(arrayGetterLedger.transitions, '0', {
    enumerable: true,
    configurable: true,
    get() {
      arrayGetterFired = true;
      return baseFirstTransition;
    },
  });
  const rArrGetter = verifyMilestoneEscrowLedger(arrayGetterLedger);
  assert.equal(rArrGetter.ok, false);
  assert.equal(hasFinding(rArrGetter, 'ACCESSOR_PROPERTY_REJECTED'), true);
  assert.equal(arrayGetterFired, false, 'Array element getter must never execute');

  // 4. Non-enumerable properties on objects and arrays must be rejected fail-closed
  const nonEnumObjLedger = makeValidLedgerInput();
  Object.defineProperty(nonEnumObjLedger.milestones[0].metadata, 'hidden', {
    value: 'shadow',
    enumerable: false,
    configurable: true,
  });
  const rNonEnumObj = verifyMilestoneEscrowLedger(nonEnumObjLedger);
  assert.equal(rNonEnumObj.ok, false);
  assert.equal(hasFinding(rNonEnumObj, 'INVALID_INPUT'), true);

  const nonEnumArrLedger = makeValidLedgerInput();
  Object.defineProperty(nonEnumArrLedger.transitions, '0', {
    value: nonEnumArrLedger.transitions[0],
    enumerable: false,
    configurable: true,
  });
  const rNonEnumArr = verifyMilestoneEscrowLedger(nonEnumArrLedger);
  assert.equal(rNonEnumArr.ok, false);
  assert.equal(hasFinding(rNonEnumArr, 'INVALID_INPUT'), true);

  // 5. Object.prototype property name ("toString") on top-level ledger cannot hit topLevelArrayLimits
  const protoNameFieldLedger = { ...makeValidLedgerInput(), toString: ['mainnet-beta'] };
  const rProtoName = verifyMilestoneEscrowLedger(protoNameFieldLedger);
  assert.equal(rProtoName.ok, false);
  assert.equal(hasFinding(rProtoName, 'NON_DEVNET_NETWORK'), true);
  assert.equal(hasFinding(rProtoName, 'INVALID_INPUT'), true);
});

test('milestoneEscrowVerifier [regression]: blocks Cherokee/squared-Latin/narrow-space/tag homoglyphs, state spoofing, and policy smuggling in unexpected fields', () => {
  // 1. Expanded Unicode financial policy evasion (Cherokee, negative-squared Latin, narrow space, Unicode Tag, Mongolian FVS, interlinear anchors, compact %/Nx/compound tokens)
  const evasiveFinancialPayloads = [
    '\u13AA\u13E2Y season bonus', // Cherokee A, P + Y -> APY
    '\u13A1\u13A4\u13A5 leaderboard boost', // Cherokee R, O, i -> ROI
    '\u{1F170}\u{1F17F}\u{1F188} reward tier', // Negative-squared APY
    '\u{1F181}\u{1F17E}\u{1F178} streak payout', // Negative-squared ROI
    'p\u2009rofit unlock', // thin space U+2009
    'y\u{E0020}ield multiplier', // Unicode Tag space U+E0020
    'pro\u180Bfit share', // Mongolian FVS1 U+180B
    'to\uFFF9ken sa\uFFFAle pass', // Interlinear annotation anchors
    'Claim 50%return on match win',
    'Unlock 10xprofit badge',
    'megaPassiveIncomeBoost',
  ];
  for (const payload of evasiveFinancialPayloads) {
    const ledger = makeValidLedgerInput();
    ledger.milestones[0].title = payload;
    const report = verifyMilestoneEscrowLedger(ledger);
    assert.equal(report.ok, false, `Expected failure for payload="${payload}"`);
    assert.equal(
      hasFinding(report, 'FINANCIAL_LANGUAGE_VIOLATION'),
      true,
      `Expected FINANCIAL_LANGUAGE_VIOLATION for "${payload}", got ${JSON.stringify(report.findings.map((f) => f.code))}`,
    );
  }

  // 2. Expanded Unicode non-devnet evasion & per-item cluster/network spoofing
  const evasiveNonDevnetTexts = [
    '\u13B7\u13AA\u13A5nnet bridge', // Cherokee M, A, i
    '\u{1F17C}\u{1F170}\u{1F178}\u{1F17D}\u{1F17D}\u{1F174}\u{1F183} deploy', // Negative-squared MAINNET
    'm\u2009ainnet relay', // thin space U+2009
    'supermainnetmode', // compact compound token
  ];
  for (const payload of evasiveNonDevnetTexts) {
    const ledger = makeValidLedgerInput();
    ledger.milestones[0].description = payload;
    const report = verifyMilestoneEscrowLedger(ledger);
    assert.equal(report.ok, false);
    assert.equal(hasFinding(report, 'NON_DEVNET_NETWORK'), true);
  }

  const perItemBadCluster = makeValidLedgerInput();
  perItemBadCluster.milestones[0].cluster = 'devn\u0435t'; // Cyrillic small ie
  perItemBadCluster.transitions[0].network = 'dev\u{E0020}net'; // Unicode Tag
  const rPerItem = verifyMilestoneEscrowLedger(perItemBadCluster);
  assert.equal(rPerItem.ok, false);
  assert.equal(rPerItem.findings.filter((f) => f.code === 'NON_DEVNET_NETWORK').length >= 2, true);

  // 3. Exotic Unicode whitespace rejected in benign text & idempotency keys
  const exoticSpaceLedger = makeValidLedgerInput();
  exoticSpaceLedger.milestones[0].title = 'Hat\u00A0Trick\u3000Striker';
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(exoticSpaceLedger), 'INVALID_INPUT'), true);

  // 4. Homoglyph/invisible/policy-smuggled state spoofing
  for (const badState of ['p\u0435nding', 'ver\u200Bified', 'claimed\u00A0', 'VERIFIED']) {
    const ledger = makeValidLedgerInput();
    ledger.transitions[0].toState = badState;
    assert.equal(hasFinding(verifyMilestoneEscrowLedger(ledger), 'INVALID_STATE'), true);
  }
  const policyStateLedger = makeValidLedgerInput();
  policyStateLedger.transitions[0].toState = 'mainnet';
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(policyStateLedger), 'NON_DEVNET_NETWORK'), true);

  // 5. Policy smuggling inside unexpected properties on ledger, milestone, transition, and options
  const smuggledLedger = {
    ...makeValidLedgerInput(),
    extraEnvelope: { nested: ['switch to mainnet-beta'] },
  };
  smuggledLedger.milestones[0] = {
    ...smuggledLedger.milestones[0],
    guaranteedProfitField: 'benign',
  };
  smuggledLedger.transitions[0] = {
    ...smuggledLedger.transitions[0],
    extraNotes: ['earn passive income daily'],
  };
  const rSmuggled = verifyMilestoneEscrowLedger(smuggledLedger);
  assert.equal(rSmuggled.ok, false);
  assert.equal(hasFinding(rSmuggled, 'NON_DEVNET_NETWORK'), true);
  assert.equal(hasFinding(rSmuggled, 'FINANCIAL_LANGUAGE_VIOLATION'), true);
  assert.equal(hasFinding(rSmuggled, 'INVALID_INPUT'), true);

  const rSmuggledOpts = verifyMilestoneEscrowLedger(makeValidLedgerInput(), {
    unexpectedOpt: 'mainnet-beta settlement',
  });
  assert.equal(rSmuggledOpts.ok, false);
  assert.equal(hasFinding(rSmuggledOpts, 'NON_DEVNET_NETWORK'), true);
});

test('milestoneEscrowVerifier [regression]: blocks case-normalized idempotency collisions, high-water-mark timestamp rollbacks, and cross-transition mismatches', () => {
  // 1. Case-insensitive idempotencyKey replay collision
  const caseDupLedger = makeValidLedgerInput();
  caseDupLedger.transitions[2].idempotencyKey = 'IDEM-MS01-VERIFY-001';
  const rCaseDup = verifyMilestoneEscrowLedger(caseDupLedger);
  assert.equal(rCaseDup.ok, false);
  assert.equal(rCaseDup.ledgerDigestSha256, null);
  const dupFinding = rCaseDup.findings.find((f) => f.code === 'DUPLICATE_IDEMPOTENCY_KEY');
  assert.ok(dupFinding, 'Expected DUPLICATE_IDEMPOTENCY_KEY finding');
  assert.equal(dupFinding.transitionIndex, 2);
  assert.equal(dupFinding.details?.firstTransitionIndex, 0);
  assert.equal(dupFinding.details?.firstIdempotencyKey, 'idem-ms01-verify-001');
  assert.equal(dupFinding.details?.idempotencyKey, 'IDEM-MS01-VERIFY-001');

  // 2. High-water-mark global timestamp rollback: t0=100, t1=50 (<100), t2=60 (>50 but still <100!)
  const hwmLedger = makeValidLedgerInput();
  hwmLedger.transitions = [
    {
      idempotencyKey: 'idem-hwm-0',
      milestoneId: 'ms-01-hat-trick',
      fromState: 'pending',
      toState: 'verified',
      timestampMs: 1_800_000_010_000,
      proofHashSha256: PROOF_MS1,
      verifierRef: 'oracle-01',
    },
    {
      idempotencyKey: 'idem-hwm-1',
      milestoneId: 'ms-03-playmaker',
      fromState: 'pending',
      toState: 'verified',
      timestampMs: 1_800_000_005_000,
      proofHashSha256: PROOF_MS3,
      verifierRef: 'oracle-01',
    },
    {
      idempotencyKey: 'idem-hwm-2',
      milestoneId: 'ms-04-kickoff-open',
      fromState: 'pending',
      toState: 'verified',
      timestampMs: 1_800_000_006_000,
      proofHashSha256: sha256('goalchain:devnet:proof:ms-04'),
      verifierRef: 'oracle-01',
    },
  ];
  const rHwm = verifyMilestoneEscrowLedger(hwmLedger, {
    requireGlobalMonotonicTimestamps: true,
  });
  assert.equal(rHwm.ok, false);
  const regIndices = rHwm.findings
    .filter((f) => f.code === 'TIMESTAMP_REGRESSION')
    .map((f) => f.transitionIndex);
  assert.deepEqual(regIndices, [1, 2]);

  // 3. Cross-transition consistency checks on verify, claim, and expiry transitions
  const badVerifyFields = makeValidLedgerInput();
  badVerifyFields.transitions[0].rewardLamports = 999n;
  badVerifyFields.transitions[0].claimantPubkey = CLAIMANT_B_PUBKEY;
  const rBadVerify = verifyMilestoneEscrowLedger(badVerifyFields);
  assert.equal(rBadVerify.ok, false);
  assert.equal(hasFinding(rBadVerify, 'REWARD_LAMPORTS_MISMATCH'), true);
  assert.equal(hasFinding(rBadVerify, 'CLAIMANT_PUBKEY_MISMATCH'), true);

  const badClaimProof = makeValidLedgerInput();
  badClaimProof.transitions[1].proofHashSha256 = sha256('tampered-claim-proof-hash');
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(badClaimProof), 'PROOF_HASH_MISMATCH'), true);

  const badExpiryFields = makeValidLedgerInput();
  badExpiryFields.milestones[2].claimantPubkey = CLAIMANT_A_PUBKEY;
  badExpiryFields.transitions[4].rewardLamports = 123n;
  badExpiryFields.transitions[4].claimantPubkey = CLAIMANT_B_PUBKEY;
  badExpiryFields.transitions[4].proofHashSha256 = sha256('tampered-expiry-proof-hash');
  const rBadExpiry = verifyMilestoneEscrowLedger(badExpiryFields);
  assert.equal(rBadExpiry.ok, false);
  assert.equal(hasFinding(rBadExpiry, 'REWARD_LAMPORTS_MISMATCH'), true);
  assert.equal(hasFinding(rBadExpiry, 'CLAIMANT_PUBKEY_MISMATCH'), true);
  assert.equal(hasFinding(rBadExpiry, 'PROOF_HASH_MISMATCH'), true);
});

test('milestoneEscrowVerifier [regression]: enforces strict hex/pubkey/u64 edge cases and lone-surrogate sanitization', () => {
  // 1. Malformed hex hash with invisible tags, lone surrogates, and policy smuggling
  const tagHashLedger = makeValidLedgerInput();
  tagHashLedger.transitions[0].proofHashSha256 = `${PROOF_MS1.slice(0, 63)}\u{E0020}a`;
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(tagHashLedger), 'INVALID_HASH_FORMAT'), true);

  const finHashLedger = makeValidLedgerInput();
  finHashLedger.transitions[0].proofHashSha256 = 'guaranteed profit payout';
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(finHashLedger), 'FINANCIAL_LANGUAGE_VIOLATION'), true);

  // 2. Strict 32-byte Base58 pubkey validation (lone surrogate, proto token, vanity mainnet, policy text)
  assert.throws(
    () => validateMilestonePubkey(`${ESCROW_PUBKEY.slice(0, 10)}\uD800${ESCROW_PUBKEY.slice(11)}`, 'pk'),
    (err) => err instanceof MilestoneEscrowError && err.code === 'INVALID_PUBKEY',
  );
  assert.throws(
    () => validateMilestonePubkey('__\u2009proto__', 'pk'),
    (err) => err instanceof MilestoneEscrowError && err.code === 'PROTOTYPE_POLLUTION_REJECTED',
  );
  assert.throws(
    () => validateMilestonePubkey('mainnet111111111111111111111111111111111', 'pk'),
    (err) => err instanceof MilestoneEscrowError && err.code === 'NON_DEVNET_NETWORK',
  );
  assert.throws(
    () => validateMilestonePubkey('1'.repeat(33), 'pk'),
    (err) => err instanceof MilestoneEscrowError && err.code === 'INVALID_PUBKEY',
  );

  // 3. Strict u64 edge cases (fullwidth digits, invisible chars, leading zeros, plus sign, underscores, bounds)
  assert.equal(parseMilestoneU64('0', 'v'), 0n);
  assert.equal(parseMilestoneU64(Number.MAX_SAFE_INTEGER, 'v'), BigInt(Number.MAX_SAFE_INTEGER));
  for (const badU64 of ['00', '+1', '1_000', '1\u200B0', '\uFF11', 1n << 64n, -1n, -0]) {
    assert.throws(
      () => parseMilestoneU64(badU64, 'rewardLamports'),
      (err) => err instanceof MilestoneEscrowError && err.code === 'BIGINT_BOUNDS_VIOLATION',
    );
  }

  // 4. Lone-surrogate and control-char inputs are sanitized cleanly in report findings and JSON summary
  const hostileSurrogateLedger = makeValidLedgerInput();
  hostileSurrogateLedger.cluster = `bad\uD800\u0000\u0007\uDC00${'x'.repeat(110)}\uD83D\uDE80`;
  hostileSurrogateLedger.milestones[0].title = 'Title\uD800with\uDC00lone\u0000surrogates';
  const rHostile = verifyMilestoneEscrowLedger(hostileSurrogateLedger);
  assert.equal(rHostile.ok, false);
  assert.equal(hasFinding(rHostile, 'NON_DEVNET_NETWORK'), true);
  const summaryJson = exportMilestoneEscrowSummary(hostileSurrogateLedger);
  const loneSurrogateRe = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;
  assert.equal(loneSurrogateRe.test(summaryJson), false, 'Exported summary must not emit unpaired surrogates');
  const parsed = JSON.parse(summaryJson);
  assert.equal(parsed.verdict, 'FAIL');
  assert.equal(parsed.ledgerDigestSha256, null);
});

test('milestoneEscrowVerifier [regression]: blocks narrow-space, Cherokee, squared-Latin, and Unicode-tag prototype-pollution keys', () => {
  const obfuscatedProtoKeys = [
    '__\u2009proto__', // thin space U+2009
    'c\u2009onstructor',
    'p\u2009roto',
    'p_r_o_t_o',
    '__\u{E0020}proto__', // Unicode Tag space
    'proto\u180Btype', // Mongolian FVS1
    '__define\uFFF9Getter__', // interlinear anchor
    '\u13DFonstructor', // Cherokee C
    '\u{1F17F}\u{1F181}\u{1F17E}\u{1F183}\u{1F17E}\u{1F183}\u{1F188}\u{1F17F}\u{1F174}', // Negative-squared PROTOTYPE
  ];

  for (const key of obfuscatedProtoKeys) {
    const ledger = makeValidLedgerInput();
    const meta = Object.create(null);
    meta[key] = 'payload';
    ledger.milestones[0].metadata = meta;
    const report = verifyMilestoneEscrowLedger(ledger);
    assert.equal(report.ok, false, `Expected rejection for key=${JSON.stringify(key)}`);
    assert.equal(
      hasFinding(report, 'PROTOTYPE_POLLUTION_REJECTED'),
      true,
      `Expected PROTOTYPE_POLLUTION_REJECTED for key=${JSON.stringify(key)}, got ${JSON.stringify(report.findings.map((f) => f.code))}`,
    );
  }

  // Prototype-pollution property attached directly onto an array & as idempotencyKey
  const arrProtoLedger = makeValidLedgerInput();
  Object.defineProperty(arrProtoLedger.transitions, '__\u2009proto__', {
    value: 'polluted',
    enumerable: true,
    configurable: true,
  });
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(arrProtoLedger), 'PROTOTYPE_POLLUTION_REJECTED'), true);

  const protoIdemLedger = makeValidLedgerInput();
  protoIdemLedger.transitions[0].idempotencyKey = '__defineGetter__';
  assert.equal(hasFinding(verifyMilestoneEscrowLedger(protoIdemLedger), 'PROTOTYPE_POLLUTION_REJECTED'), true);

  // Benign plain "proto" metadata key remains allowed (no false positive)
  const benignProtoLedger = makeValidLedgerInput();
  benignProtoLedger.milestones[0].metadata = { proto: 'goalchain-v1' };
  assert.equal(verifyMilestoneEscrowLedger(benignProtoLedger).ok, true);
});

test('milestoneEscrowVerifier [regression]: checks expectedLedgerDigestSha256 even when declared digest format is invalid and preserves deterministic digest', () => {
  const valid = makeValidLedgerInput();
  const trueDigest = computeMilestoneEscrowDigest(valid);

  // 1. Malformed declared ledgerDigestSha256 + mismatched options.expectedLedgerDigestSha256 -> BOTH findings reported
  const malformedDeclared = { ...valid, ledgerDigestSha256: trueDigest.toUpperCase() };
  const wrongExpected = sha256('wrong-expected-digest');
  const rBoth = verifyMilestoneEscrowLedger(malformedDeclared, {
    expectedLedgerDigestSha256: wrongExpected,
  });
  assert.equal(rBoth.ok, false);
  assert.equal(rBoth.verdict, 'FAIL');
  assert.equal(rBoth.ledgerDigestSha256, null);
  assert.equal(hasFinding(rBoth, 'INVALID_HASH_FORMAT'), true);
  assert.equal(hasFinding(rBoth, 'LEDGER_DIGEST_MISMATCH'), true);

  // 2. Malformed declared ledgerDigestSha256 + matching options.expectedLedgerDigestSha256 -> INVALID_HASH_FORMAT only (still FAIL)
  const rFormatOnly = verifyMilestoneEscrowLedger(malformedDeclared, {
    expectedLedgerDigestSha256: trueDigest,
  });
  assert.equal(rFormatOnly.ok, false);
  assert.equal(rFormatOnly.ledgerDigestSha256, null);
  assert.equal(hasFinding(rFormatOnly, 'INVALID_HASH_FORMAT'), true);
  assert.equal(hasFinding(rFormatOnly, 'LEDGER_DIGEST_MISMATCH'), false);
  assert.throws(
    () => computeMilestoneEscrowDigest(malformedDeclared),
    (err) => err instanceof MilestoneEscrowError && err.code === 'INVALID_HASH_FORMAT',
  );

  // 3. computeMilestoneEscrowDigest recomputes canonical digest over a valid-hex tampered declared digest
  const validHexWrongDeclared = { ...valid, ledgerDigestSha256: wrongExpected };
  assert.equal(computeMilestoneEscrowDigest(validHexWrongDeclared), trueDigest);

  // 4. Null-prototype snapshot parity & strict digest sensitivity to casing/ordering
  const nullProtoLedger = Object.assign(Object.create(null), valid);
  nullProtoLedger.milestones = valid.milestones.map((m) => {
    const copy = Object.assign(Object.create(null), m);
    if (m.metadata) {
      copy.metadata = Object.assign(Object.create(null), m.metadata);
    }
    return copy;
  });
  assert.equal(computeMilestoneEscrowDigest(nullProtoLedger), trueDigest);

  const diffCaseIdem = makeValidLedgerInput();
  diffCaseIdem.transitions[0].idempotencyKey = 'IDEM-MS01-VERIFY-001';
  assert.notEqual(computeMilestoneEscrowDigest(diffCaseIdem), trueDigest);

  const swappedTransitions = makeValidLedgerInput();
  [swappedTransitions.transitions[2], swappedTransitions.transitions[3]] = [
    swappedTransitions.transitions[3],
    swappedTransitions.transitions[2],
  ];
  assert.notEqual(computeMilestoneEscrowDigest(swappedTransitions), trueDigest);
});
