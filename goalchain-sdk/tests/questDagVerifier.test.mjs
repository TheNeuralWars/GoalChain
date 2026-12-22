import test from 'node:test';
import assert from 'node:assert/strict';

import {
  QUEST_DAG_SCHEMA_VERSION,
  QUEST_DAG_MAX_U64,
  QuestDagError,
  validateQuestDag,
  computeQuestDagDigest,
  computeUnlockClaimDigest,
  verifyQuestUnlocks,
  parseQuestU64,
} from '../dist/index.js';

function makeValidDagInput() {
  return {
    schemaVersion: QUEST_DAG_SCHEMA_VERSION,
    dagId: 'goalworld-devnet-act1',
    cluster: 'devnet',
    rpcUrl: 'https://api.devnet.solana.com',
    genesisHash: 'EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG',
    title: 'Fractured Code Devnet Practice Quests',
    description: 'Return to the Cyber Security Arena and share your Devnet matchday replay.',
    quests: [
      {
        id: 'quest-merge',
        title: 'Complete Arena Finals Drill',
        description: 'Finish both wing drills and complete the final Devnet match simulation.',
        milestoneTier: 'tier-2-finals',
        points: 500n,
        prerequisites: ['quest-branch-b', 'quest-branch-a'],
      },
      {
        id: 'quest-branch-b',
        title: 'Right Wing Precision Pass',
        description: 'Land 10 consecutive tactical passes in practice mode.',
        milestoneTier: 'tier-1-core',
        points: 250n,
        prerequisites: ['quest-root'],
      },
      {
        id: 'quest-root',
        title: 'Devnet Kickoff Calibration',
        description: 'Connect your Devnet sandbox profile and complete warm-up controls.',
        milestoneTier: 'tier-0-kickoff',
        points: 100n,
        prerequisites: [],
      },
      {
        id: 'quest-branch-a',
        title: 'Left Wing Tactical Intercept',
        description: 'Complete 5 defensive intercepts in solo arena mode.',
        milestoneTier: 'tier-1-core',
        points: 200n,
        prerequisites: ['quest-root'],
      },
    ],
  };
}

function makeSignedClaim(dag, overrides) {
  const base = {
    playerId: 'player-alpha-01',
    questId: 'quest-root',
    nonce: 'nonce-001',
    points: 100n,
    unlockedAtMs: 1798000000000n,
    slot: 350000001n,
    ...overrides,
  };
  const claimDigestSha256 = computeUnlockClaimDigest({
    cluster: dag.cluster,
    dagId: dag.dagId,
    dagDigestSha256: dag.dagDigestSha256,
    playerId: base.playerId,
    questId: base.questId,
    nonce: base.nonce,
    points: base.points,
    unlockedAtMs: base.unlockedAtMs,
    slot: base.slot,
  });
  return { ...base, claimDigestSha256 };
}

test('questDagVerifier: order-independent valid DAG produces identical topological order and SHA-256 digest', () => {
  const inputA = makeValidDagInput();
  const inputB = makeValidDagInput();
  inputB.quests = [
    inputB.quests[2], // quest-root
    inputB.quests[3], // quest-branch-a
    inputB.quests[1], // quest-branch-b
    { ...inputB.quests[0], prerequisites: ['quest-branch-a', 'quest-branch-b'] },
  ];

  const dagA = validateQuestDag(inputA);
  const dagB = validateQuestDag(inputB);

  assert.deepEqual(dagA.topologicalOrder, [
    'quest-root',
    'quest-branch-a',
    'quest-branch-b',
    'quest-merge',
  ]);
  assert.deepEqual(dagA.topologicalOrder, dagB.topologicalOrder);
  assert.equal(dagA.dagDigestSha256, dagB.dagDigestSha256);
  assert.match(dagA.dagDigestSha256, /^[0-9a-f]{64}$/);
  assert.equal(computeQuestDagDigest(inputA), dagA.dagDigestSha256);
  assert.equal(computeQuestDagDigest(dagB), dagA.dagDigestSha256);
  assert.equal(dagA.totalPossiblePoints, 1050n);
  assert.deepEqual(dagA.milestoneTiers, ['tier-0-kickoff', 'tier-1-core', 'tier-2-finals']);

  // localnet cluster is also permitted
  const localInput = makeValidDagInput();
  localInput.cluster = 'localnet';
  localInput.rpcUrl = 'http://127.0.0.1:8899';
  const localDag = validateQuestDag(localInput);
  assert.equal(localDag.cluster, 'localnet');
  assert.notEqual(localDag.dagDigestSha256, dagA.dagDigestSha256);
});

test('questDagVerifier: detects self-loop cycle, 3-node cycle, and dangling prerequisites', () => {
  // Self-loop
  const selfLoop = makeValidDagInput();
  selfLoop.quests.push({
    id: 'quest-self',
    title: 'Loop Quest',
    description: 'Depends on itself.',
    milestoneTier: 'tier-loop',
    points: 10n,
    prerequisites: ['quest-self'],
  });
  assert.throws(
    () => validateQuestDag(selfLoop),
    (err) => err instanceof QuestDagError && err.code === 'CYCLE_DETECTED',
  );

  // 3-node cycle attached to an acyclic root
  const threeCycle = {
    dagId: 'dag-cycle-3',
    cluster: 'devnet',
    quests: [
      {
        id: 'q-entry',
        title: 'Entry',
        description: 'Acyclic root quest.',
        milestoneTier: 'tier-0',
        points: 50n,
        prerequisites: [],
      },
      {
        id: 'q-a',
        title: 'Cycle Node A',
        description: 'Depends on C and entry.',
        milestoneTier: 'tier-1',
        points: 50n,
        prerequisites: ['q-entry', 'q-c'],
      },
      {
        id: 'q-b',
        title: 'Cycle Node B',
        description: 'Depends on A.',
        milestoneTier: 'tier-1',
        points: 50n,
        prerequisites: ['q-a'],
      },
      {
        id: 'q-c',
        title: 'Cycle Node C',
        description: 'Depends on B.',
        milestoneTier: 'tier-1',
        points: 50n,
        prerequisites: ['q-b'],
      },
    ],
  };
  assert.throws(
    () => validateQuestDag(threeCycle),
    (err) =>
      err instanceof QuestDagError &&
      err.code === 'CYCLE_DETECTED' &&
      Array.isArray(err.details?.cycleParticipantIds) &&
      err.details.cycleParticipantIds.length === 3,
  );

  // Dangling prerequisite
  const dangling = makeValidDagInput();
  dangling.quests[0].prerequisites = ['quest-nonexistent'];
  assert.throws(
    () => validateQuestDag(dangling),
    (err) => err instanceof QuestDagError && err.code === 'DANGLING_PREREQUISITE',
  );
});

test('questDagVerifier: rejects missing or out-of-order prerequisite unlocks, causal time regression, and bad digests', () => {
  const dag = validateQuestDag(makeValidDagInput());

  // Missing prerequisite (attempting quest-branch-a before quest-root)
  const missingPrereqClaim = makeSignedClaim(dag, {
    questId: 'quest-branch-a',
    nonce: 'nonce-a',
    points: 200n,
    unlockedAtMs: 1798000001000n,
    slot: 350000010n,
  });
  assert.throws(
    () => verifyQuestUnlocks({ dag, playerId: 'player-alpha-01', claims: [missingPrereqClaim] }),
    (err) => err instanceof QuestDagError && err.code === 'MISSING_PREREQUISITE_UNLOCK',
  );

  // Out-of-order submission ([quest-branch-a, quest-root])
  const rootClaim = makeSignedClaim(dag, {
    questId: 'quest-root',
    nonce: 'nonce-root',
    points: 100n,
    unlockedAtMs: 1798000000000n,
    slot: 350000001n,
  });
  assert.throws(
    () =>
      verifyQuestUnlocks({
        dag,
        playerId: 'player-alpha-01',
        claims: [missingPrereqClaim, rootClaim],
      }),
    (err) => err instanceof QuestDagError && err.code === 'MISSING_PREREQUISITE_UNLOCK',
  );

  // Dependent unlocked at an earlier slot than its prerequisite
  const earlyBranchClaim = makeSignedClaim(dag, {
    questId: 'quest-branch-a',
    nonce: 'nonce-a-early',
    points: 200n,
    unlockedAtMs: 1798000005000n,
    slot: 350000000n, // strictly less than root slot 350000001n
  });
  assert.throws(
    () =>
      verifyQuestUnlocks({
        dag,
        playerId: 'player-alpha-01',
        claims: [rootClaim, earlyBranchClaim],
      }),
    (err) => err instanceof QuestDagError && err.code === 'UNLOCK_ORDER_VIOLATION',
  );

  // Tampered claim digest
  const badDigestClaim = {
    ...rootClaim,
    claimDigestSha256: '0'.repeat(64),
  };
  assert.throws(
    () => verifyQuestUnlocks({ dag, playerId: 'player-alpha-01', claims: [badDigestClaim] }),
    (err) => err instanceof QuestDagError && err.code === 'INVALID_CLAIM_DIGEST',
  );

  // Tampered points (inflated claim points)
  const inflatedPointsClaim = makeSignedClaim(dag, {
    questId: 'quest-root',
    nonce: 'nonce-inflated',
    points: 999n,
  });
  assert.throws(
    () => verifyQuestUnlocks({ dag, playerId: 'player-alpha-01', claims: [inflatedPointsClaim] }),
    (err) => err instanceof QuestDagError && err.code === 'POINTS_MISMATCH',
  );
});

test('questDagVerifier: handles exact duplicate unlock replays idempotently and rejects conflicting replays', () => {
  const dag = validateQuestDag(makeValidDagInput());
  const cRoot = makeSignedClaim(dag, {
    questId: 'quest-root',
    nonce: 'nonce-root-1',
    points: 100n,
    unlockedAtMs: 1798000000000n,
    slot: 350000001n,
  });
  const cBranchA = makeSignedClaim(dag, {
    questId: 'quest-branch-a',
    nonce: 'nonce-branch-a-1',
    points: 200n,
    unlockedAtMs: 1798000002000n,
    slot: 350000010n,
  });
  const cBranchB = makeSignedClaim(dag, {
    questId: 'quest-branch-b',
    nonce: 'nonce-branch-b-1',
    points: 250n,
    unlockedAtMs: 1798000003000n,
    slot: 350000020n,
  });

  // Clean run without duplicates
  const cleanResult = verifyQuestUnlocks({
    dag,
    playerId: 'player-alpha-01',
    claims: [cRoot, cBranchA, cBranchB],
  });
  assert.deepEqual(cleanResult.unlockedQuestIds, ['quest-root', 'quest-branch-a', 'quest-branch-b']);
  assert.equal(cleanResult.totalPoints, 550n);
  assert.deepEqual(cleanResult.milestonesReached, ['tier-0-kickoff', 'tier-1-core']);
  assert.equal(cleanResult.duplicateReplays.length, 0);
  assert.match(cleanResult.stateRootSha256, /^[0-9a-f]{64}$/);

  // Exact duplicate replay (same receipt submitted again) -> idempotent, no double-count, identical stateRootSha256
  const replayResult = verifyQuestUnlocks({
    dag,
    playerId: 'player-alpha-01',
    claims: [cRoot, { ...cRoot }, cBranchA, cBranchB, { ...cBranchA }],
  });
  assert.deepEqual(replayResult.unlockedQuestIds, cleanResult.unlockedQuestIds);
  assert.equal(replayResult.totalPoints, 550n);
  assert.deepEqual(replayResult.milestonesReached, cleanResult.milestonesReached);
  assert.equal(replayResult.stateRootSha256, cleanResult.stateRootSha256);
  assert.equal(replayResult.duplicateReplays.length, 2);
  assert.equal(replayResult.duplicateReplays[0].questId, 'quest-root');
  assert.equal(replayResult.duplicateReplays[0].claimIndex, 1);
  assert.equal(replayResult.duplicateReplays[1].questId, 'quest-branch-a');
  assert.equal(replayResult.duplicateReplays[1].claimIndex, 4);

  // Conflicting replay: different nonce for already-unlocked quest -> FAIL
  const conflictingNonce = makeSignedClaim(dag, {
    questId: 'quest-root',
    nonce: 'nonce-root-DIFFERENT',
    points: 100n,
    unlockedAtMs: 1798000000000n,
    slot: 350000001n,
  });
  assert.throws(
    () =>
      verifyQuestUnlocks({
        dag,
        playerId: 'player-alpha-01',
        claims: [cRoot, conflictingNonce],
      }),
    (err) => err instanceof QuestDagError && err.code === 'CONFLICTING_UNLOCK_REPLAY',
  );

  // Conflicting replay: different slot for already-unlocked quest -> FAIL
  const conflictingSlot = makeSignedClaim(dag, {
    questId: 'quest-root',
    nonce: 'nonce-root-1',
    points: 100n,
    unlockedAtMs: 1798000000000n,
    slot: 350000999n,
  });
  assert.throws(
    () =>
      verifyQuestUnlocks({
        dag,
        playerId: 'player-alpha-01',
        claims: [cRoot, conflictingSlot],
      }),
    (err) => err instanceof QuestDagError && err.code === 'CONFLICTING_UNLOCK_REPLAY',
  );

  // Conflicting replay: different proof digest -> FAIL
  assert.throws(
    () =>
      verifyQuestUnlocks({
        dag,
        playerId: 'player-alpha-01',
        claims: [cRoot, { ...cRoot, claimDigestSha256: 'f'.repeat(64) }],
      }),
    (err) => err instanceof QuestDagError && err.code === 'CONFLICTING_UNLOCK_REPLAY',
  );

  // Cross-quest nonce reuse -> FAIL
  const reusedNonceBranch = makeSignedClaim(dag, {
    questId: 'quest-branch-a',
    nonce: 'nonce-root-1',
    points: 200n,
    unlockedAtMs: 1798000005000n,
    slot: 350000015n,
  });
  assert.throws(
    () =>
      verifyQuestUnlocks({
        dag,
        playerId: 'player-alpha-01',
        claims: [cRoot, reusedNonceBranch],
      }),
    (err) => err instanceof QuestDagError && err.code === 'CONFLICTING_UNLOCK_REPLAY',
  );
});

test('questDagVerifier: blocks prototype-pollution IDs and raw __proto__/constructor/prototype keys', () => {
  for (const dangerousId of ['__proto__', 'constructor', 'prototype', 'Constructor', 'PR\u041eTOTYPE']) {
    const badQuestId = makeValidDagInput();
    badQuestId.quests[2].id = dangerousId;
    assert.throws(
      () => validateQuestDag(badQuestId),
      (err) => err instanceof QuestDagError && err.code === 'PROTOTYPE_POLLUTION_REJECTED',
      `expected PROTOTYPE_POLLUTION_REJECTED for quest id ${dangerousId}`,
    );

    const badTier = makeValidDagInput();
    badTier.quests[2].milestoneTier = dangerousId;
    assert.throws(
      () => validateQuestDag(badTier),
      (err) => err instanceof QuestDagError && err.code === 'PROTOTYPE_POLLUTION_REJECTED',
      `expected PROTOTYPE_POLLUTION_REJECTED for milestoneTier ${dangerousId}`,
    );
  }

  // Raw JSON-parsed __proto__ key on DAG object
  const pollutedJsonDag = JSON.parse(
    '{"__proto__":{"polluted":true},"dagId":"d1","cluster":"devnet","quests":[]}',
  );
  assert.throws(
    () => validateQuestDag(pollutedJsonDag),
    (err) => err instanceof QuestDagError && err.code === 'PROTOTYPE_POLLUTION_REJECTED',
  );

  // Prototype-pollution playerId on unlock verification
  const dag = validateQuestDag(makeValidDagInput());
  assert.throws(
    () => verifyQuestUnlocks({ dag, playerId: '__proto__', claims: [] }),
    (err) => err instanceof QuestDagError && err.code === 'PROTOTYPE_POLLUTION_REJECTED',
  );
});

test('questDagVerifier: enforces strict BigInt / u64 / safe-integer bounds', () => {
  assert.equal(parseQuestU64(0n, 'points'), 0n);
  assert.equal(parseQuestU64(0, 'points'), 0n);
  assert.equal(parseQuestU64('0', 'points'), 0n);
  assert.equal(parseQuestU64(QUEST_DAG_MAX_U64, 'points'), QUEST_DAG_MAX_U64);
  assert.equal(parseQuestU64('18446744073709551615', 'points'), QUEST_DAG_MAX_U64);

  const badNumbers = [
    -1n,
    QUEST_DAG_MAX_U64 + 1n,
    '18446744073709551616',
    '-1',
    '1.5',
    Number.NaN,
    Number.POSITIVE_INFINITY,
    Number.NEGATIVE_INFINITY,
    1.25,
    -5,
    Number.MAX_SAFE_INTEGER + 1,
    null,
    undefined,
  ];
  for (const bad of badNumbers) {
    assert.throws(
      () => parseQuestU64(bad, 'points'),
      (err) => err instanceof QuestDagError && err.code === 'NUMERIC_BOUNDS_VIOLATION',
      `expected NUMERIC_BOUNDS_VIOLATION for ${String(bad)}`,
    );
  }

  // Cumulative u64 overflow across quests in a DAG -> FAIL
  const overflowDag = {
    dagId: 'dag-u64-overflow',
    cluster: 'devnet',
    quests: [
      {
        id: 'q1',
        title: 'Max Points Quest',
        description: 'Boundary test.',
        milestoneTier: 'tier-0',
        points: QUEST_DAG_MAX_U64,
        prerequisites: [],
      },
      {
        id: 'q2',
        title: 'Plus One Quest',
        description: 'Pushes total over u64 max.',
        milestoneTier: 'tier-0',
        points: 1n,
        prerequisites: ['q1'],
      },
    ],
  };
  assert.throws(
    () => validateQuestDag(overflowDag),
    (err) => err instanceof QuestDagError && err.code === 'NUMERIC_BOUNDS_VIOLATION',
  );
});

test('questDagVerifier: blocks mainnet clusters and investment/financial-return copy including Unicode/homoglyph/ZWSP evasion', () => {
  const blockedClusters = [
    'mainnet',
    'mainnet-beta',
    'MAINNET-BETA',
    'm\u200bainnet',
    'm\u0430innet-beta', // Cyrillic a
    '\uFF4D\uFF41\uFF49\uFF4E\uFF4E\uFF45\uFF54', // fullwidth mainnet
    'devn\u0435t', // Cyrillic e spoofing devnet
    'd\u200bevnet', // ZWSP inside devnet
    'testnet',
    '',
  ];
  for (const cluster of blockedClusters) {
    const bad = makeValidDagInput();
    bad.cluster = cluster;
    assert.throws(
      () => validateQuestDag(bad),
      (err) => err instanceof QuestDagError && err.code === 'DEVNET_GUARDRAIL_VIOLATION',
      `expected DEVNET_GUARDRAIL_VIOLATION for cluster "${cluster}"`,
    );
  }

  // Mainnet RPC URL and mainnet obfuscated text in quest description
  const badRpc = makeValidDagInput();
  badRpc.rpcUrl = 'https://api.mainnet-beta.solana.com';
  assert.throws(
    () => validateQuestDag(badRpc),
    (err) => err instanceof QuestDagError && err.code === 'DEVNET_GUARDRAIL_VIOLATION',
  );

  const mainnetCopy = makeValidDagInput();
  mainnetCopy.quests[0].description = 'Claim badge and bridge to m\u200b\u0430innet-beta.';
  assert.throws(
    () => validateQuestDag(mainnetCopy),
    (err) => err instanceof QuestDagError && err.code === 'DEVNET_GUARDRAIL_VIOLATION',
  );

  // Investment & financial-return copy (plain + Unicode/homoglyph/ZWSP/combining-mark evasion)
  const forbiddenFinancialPhrases = [
    'Earn 25% APY on every unlocked quest',
    'Guaranteed R.O.I. for active players',
    'High y\u0456\u200beld farming tier', // Cyrillic i + ZWSP
    'Weekly d\u0456vidend distributions',
    'Earn \u0440\u200brofit and p\u0430ssive \u0456ncome', // Cyrillic p/a/i + ZWSP
    'Gu\u0430ranteed r\u0435turn on \u0456nvestment', // Cyrillic a/e/i
    'Exclusive tok\u200ben s\u0430le access',
    '\uFF21\uFF30\uFF39 \uFF06 \uFF39\uFF29\uFF25\uFF2C\uFF24', // fullwidth APY & YIELD
    'Combining mark p\u0301r\u0308ofit boost',
    'Unlock revenue share tier',
  ];

  for (const phrase of forbiddenFinancialPhrases) {
    const badTitle = makeValidDagInput();
    badTitle.quests[0].title = phrase;
    assert.throws(
      () => validateQuestDag(badTitle),
      (err) => err instanceof QuestDagError && err.code === 'FINANCIAL_LANGUAGE_VIOLATION',
      `expected FINANCIAL_LANGUAGE_VIOLATION for title "${phrase}"`,
    );

    const badTier = makeValidDagInput();
    badTier.quests[1].milestoneTier = phrase.slice(0, 60);
    assert.throws(
      () => validateQuestDag(badTier),
      (err) => err instanceof QuestDagError && err.code === 'FINANCIAL_LANGUAGE_VIOLATION',
      `expected FINANCIAL_LANGUAGE_VIOLATION for milestoneTier "${phrase}"`,
    );
  }
});

test('questDagVerifier (peer-review): diamond DAG & disconnected roots validate deterministically without false-positive cycles', () => {
  const baseInput = makeValidDagInput();
  const diamondInput = {
    ...baseInput,
    quests: [
      { id: 'root-a', title: 'Kickoff A', description: 'Root A devnet quest', milestoneTier: 'bronze', points: '100', prerequisites: [] },
      { id: 'branch-left', title: 'Left Wing', description: 'Left branch quest', milestoneTier: 'silver', points: '150', prerequisites: ['root-a'] },
      { id: 'branch-right', title: 'Right Wing', description: 'Right branch quest', milestoneTier: 'silver', points: '150', prerequisites: ['root-a'] },
      { id: 'diamond-merge', title: 'Matchday Merge', description: 'Converges both wings', milestoneTier: 'gold', points: '300', prerequisites: ['branch-left', 'branch-right'] },
      { id: 'root-b', title: 'Independent Track', description: 'Disconnected root B', milestoneTier: 'bronze', points: '50', prerequisites: [] },
      { id: 'child-b', title: 'Independent Finish', description: 'Child of disconnected root B', milestoneTier: 'silver', points: '75', prerequisites: ['root-b'] },
    ],
  };
  const reversed = { ...diamondInput, quests: [...diamondInput.quests].reverse() };
  const r1 = validateQuestDag(diamondInput);
  const r2 = validateQuestDag(reversed);
  assert.deepEqual(r1.topologicalOrder, r2.topologicalOrder);
  assert.equal(r1.dagDigest, r2.dagDigest);
  assert.ok(r1.topologicalOrder.indexOf('root-a') < r1.topologicalOrder.indexOf('branch-left'));
  assert.ok(r1.topologicalOrder.indexOf('root-a') < r1.topologicalOrder.indexOf('branch-right'));
  assert.ok(r1.topologicalOrder.indexOf('branch-left') < r1.topologicalOrder.indexOf('diamond-merge'));
  assert.ok(r1.topologicalOrder.indexOf('branch-right') < r1.topologicalOrder.indexOf('diamond-merge'));
  assert.ok(r1.topologicalOrder.indexOf('root-b') < r1.topologicalOrder.indexOf('child-b'));
});

test('questDagVerifier (peer-review): blocks poisoned getters (TOCTOU), Symbol keys, and Armenian/small-cap homoglyph evasion', () => {
  const withGetter = makeValidDagInput();
  let calls = 0;
  Object.defineProperty(withGetter.quests[0], 'title', {
    enumerable: true,
    get() {
      calls += 1;
      return calls === 1 ? 'Safe Title' : 'Guaranteed 50% APY';
    },
  });
  assert.throws(
    () => validateQuestDag(withGetter),
    (err) => err instanceof QuestDagError && err.code === 'PROTOTYPE_POLLUTION_REJECTED',
  );

  const withSym = makeValidDagInput();
  withSym[Symbol('sneaky')] = 'mainnet';
  assert.throws(
    () => validateQuestDag(withSym),
    (err) => err instanceof QuestDagError && err.code === 'INVALID_INPUT',
  );

  const smallCapMainnet = makeValidDagInput();
  smallCapMainnet.quests[0].description = 'Bridge badge to m\u0251\u0269\u0578\u0578\u1D07\u1D1B today';
  assert.throws(
    () => validateQuestDag(smallCapMainnet),
    (err) => err instanceof QuestDagError && err.code === 'DEVNET_GUARDRAIL_VIOLATION',
  );

  const armenianRoi = makeValidDagInput();
  armenianRoi.quests[0].title = 'Guaranteed r\u0585\u0269 boost';
  assert.throws(
    () => validateQuestDag(armenianRoi),
    (err) => err instanceof QuestDagError && err.code === 'FINANCIAL_LANGUAGE_VIOLATION',
  );
});
