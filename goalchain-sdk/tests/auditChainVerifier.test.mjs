import test from 'node:test';
import assert from 'node:assert/strict';

import {
  AUDIT_CHAIN_SCHEMA_VERSION,
  AUDIT_CHAIN_NETWORK,
  AUDIT_CHAIN_MAX_U64,
  AUDIT_CHAIN_MAX_PAYLOAD_DEPTH,
  AUDIT_CHAIN_MAX_PAYLOAD_NODES,
  AuditChainError,
  computeAuditGenesisHash,
  computeAuditEntryHash,
  buildAuditChain,
  verifyAuditChain,
  exportAuditChainDigest,
  parseAuditU64,
  assertAuditDevnetNetwork,
} from '../dist/index.js';

function makeValidChainInput() {
  return {
    schemaVersion: AUDIT_CHAIN_SCHEMA_VERSION,
    network: AUDIT_CHAIN_NETWORK,
    chainId: 'goalchain-devnet-arcade-01',
    genesisSeed: 'season-2027-devnet-matchday-1',
    rpcUrl: 'https://api.devnet.solana.com',
    entries: [
      {
        timestampMs: 1_798_000_000_000,
        eventType: 'SESSION_GRANTED',
        actor: 'player-alpha-01',
        payload: {
          mode: 'arcade-solo',
          ttlSeconds: 3600,
          note: 'Return to arena calibration complete',
          flags: ['devnet', 'play-credits-only'],
        },
      },
      {
        timestampMs: 1_798_000_005_000,
        eventType: 'MATCH_SETTLED',
        actor: 'relayer-devnet-01',
        amountLamports: 1_500_000n,
        payload: {
          matchId: 'match-0042',
          homeGoals: 3,
          awayGoals: 1,
          note: 'Fastest Net Pass Accuracy 94%',
          metrics: { passes: 42, intercepts: 7 },
        },
      },
      {
        timestampMs: 1_798_000_005_000, // equal timestamp is monotonically non-decreasing
        eventType: 'QUEST_UNLOCKED',
        actor: 'player-alpha-01',
        amountLamports: '0',
        payload: {
          questId: 'quest-kickoff',
          milestoneTier: 'tier-0-kickoff',
          verified: true,
        },
      },
      {
        timestampMs: 1_798_000_012_500,
        eventType: 'BADGE_MINTED',
        actor: 'FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg',
        amountLamports: 250_000,
        payload: {
          badgeId: 'badge-finisher-01',
          slot: 350_000_123n,
          replayVerified: true,
        },
      },
    ],
  };
}

function cloneMutableChain(chain) {
  return {
    schemaVersion: chain.schemaVersion,
    network: chain.network,
    chainId: chain.chainId,
    ...(chain.genesisSeed !== undefined ? { genesisSeed: chain.genesisSeed } : {}),
    ...(chain.rpcUrl !== undefined ? { rpcUrl: chain.rpcUrl } : {}),
    entryCount: chain.entryCount,
    genesisHash: chain.genesisHash,
    headHash: chain.headHash,
    totalAmountLamports: chain.totalAmountLamports,
    chainDigestSha256: chain.chainDigestSha256,
    entries: chain.entries.map((e) => ({
      network: e.network,
      chainId: e.chainId,
      seq: e.seq,
      timestampMs: e.timestampMs,
      prevHash: e.prevHash,
      eventType: e.eventType,
      actor: e.actor,
      ...(e.amountLamports !== undefined ? { amountLamports: e.amountLamports } : {}),
      payload: structuredClone(e.payload),
      entryHash: e.entryHash,
    })),
  };
}

function hasFinding(report, code) {
  return report.findings.some((f) => f.code === code);
}

test('auditChainVerifier: builds, verifies, and exports byte-identical deterministic devnet audit chains', () => {
  const inputA = makeValidChainInput();
  const inputB = makeValidChainInput();
  // Permute payload key order in inputB to prove canonical determinism
  inputB.entries[1].payload = {
    metrics: { intercepts: 7, passes: 42 },
    note: 'Fastest Net Pass Accuracy 94%',
    awayGoals: 1,
    homeGoals: 3,
    matchId: 'match-0042',
  };

  const chainA = buildAuditChain(inputA);
  const chainB = buildAuditChain(inputB);

  assert.equal(chainA.network, 'devnet');
  assert.equal(chainA.entryCount, 4);
  assert.equal(chainA.totalAmountLamports, 1_750_000n);
  assert.match(chainA.genesisHash, /^[0-9a-f]{64}$/);
  assert.match(chainA.headHash, /^[0-9a-f]{64}$/);
  assert.match(chainA.chainDigestSha256, /^[0-9a-f]{64}$/);

  assert.equal(chainA.genesisHash, chainB.genesisHash);
  assert.equal(chainA.headHash, chainB.headHash);
  assert.equal(chainA.chainDigestSha256, chainB.chainDigestSha256);
  assert.equal(
    computeAuditGenesisHash({
      network: 'devnet',
      chainId: inputA.chainId,
      genesisSeed: inputA.genesisSeed,
    }),
    chainA.genesisHash,
  );

  // Verify linkage & computeAuditEntryHash parity for every entry
  for (let i = 0; i < chainA.entries.length; i++) {
    const entry = chainA.entries[i];
    assert.equal(entry.seq, i);
    assert.equal(entry.prevHash, i === 0 ? chainA.genesisHash : chainA.entries[i - 1].entryHash);
    assert.equal(computeAuditEntryHash(entry), entry.entryHash);
  }

  // Verify PASS report
  const report = verifyAuditChain(chainA, {
    expectedChainId: inputA.chainId,
    expectedGenesisHash: chainA.genesisHash,
    minTimestampMs: 1_798_000_000_000,
    maxTimestampMs: 1_798_000_020_000,
    maxDriftMs: 10_000,
  });
  assert.equal(report.ok, true);
  assert.equal(report.verdict, 'PASS');
  assert.equal(report.network, 'devnet');
  assert.equal(report.entryCount, 4);
  assert.equal(report.genesisHash, chainA.genesisHash);
  assert.equal(report.headHash, chainA.headHash);
  assert.equal(report.chainDigestSha256, chainA.chainDigestSha256);
  assert.equal(report.totalAmountLamports, 1_750_000n);
  assert.deepEqual(report.findings, []);

  // Byte-identical canonical JSON digest export with strictly sorted keys
  const digestJsonA = exportAuditChainDigest(chainA);
  const digestJsonB = exportAuditChainDigest(chainB);
  assert.equal(digestJsonA, digestJsonB);
  const parsed = JSON.parse(digestJsonA);
  const keys = Object.keys(parsed);
  assert.deepEqual(keys, [...keys].sort());
  assert.equal(parsed.network, 'devnet');
  assert.equal(parsed.entryCount, 4);
  assert.equal(parsed.totalAmountLamports, '1750000');
  assert.equal(parsed.chainDigestSha256, chainA.chainDigestSha256);
  assert.equal(parsed.entryHashes.length, 4);

  // Collision-freedom between undefined vs 0n amountLamports and 1n vs 1 vs "1" in payload
  const baseEntry = {
    network: 'devnet',
    chainId: 'collision-check-01',
    seq: 0,
    timestampMs: 1_798_000_000_000,
    prevHash: chainA.genesisHash,
    eventType: 'CHECK',
    actor: 'actor-01',
    payload: {},
  };
  const hNoAmount = computeAuditEntryHash(baseEntry);
  const hZeroAmount = computeAuditEntryHash({ ...baseEntry, amountLamports: 0n });
  assert.notEqual(hNoAmount, hZeroAmount);

  const hBigIntPayload = computeAuditEntryHash({ ...baseEntry, payload: { v: 1n } });
  const hNumPayload = computeAuditEntryHash({ ...baseEntry, payload: { v: 1 } });
  const hStrPayload = computeAuditEntryHash({ ...baseEntry, payload: { v: '1' } });
  assert.notEqual(hBigIntPayload, hNumPayload);
  assert.notEqual(hBigIntPayload, hStrPayload);
  assert.notEqual(hNumPayload, hStrPayload);

  // JSON-deserialized chain (with decimal string lamports) verifies cleanly
  const jsonRoundTripped = cloneMutableChain(chainA);
  jsonRoundTripped.totalAmountLamports = chainA.totalAmountLamports.toString(10);
  jsonRoundTripped.entries[1].amountLamports = '1500000';
  jsonRoundTripped.entries[2].amountLamports = '0';
  jsonRoundTripped.entries[3].amountLamports = '250000';
  const jsonReport = verifyAuditChain(jsonRoundTripped);
  assert.equal(jsonReport.ok, true);
  assert.equal(jsonReport.verdict, 'PASS');
  assert.equal(jsonReport.chainDigestSha256, chainA.chainDigestSha256);

  // Empty chain builds, verifies, and exports cleanly
  const emptyChain = buildAuditChain({
    chainId: 'goalchain-devnet-empty',
    entries: [],
  });
  assert.equal(emptyChain.entryCount, 0);
  assert.equal(emptyChain.headHash, emptyChain.genesisHash);
  const emptyReport = verifyAuditChain(emptyChain);
  assert.equal(emptyReport.ok, true);
  assert.equal(emptyReport.verdict, 'PASS');
  assert.equal(JSON.parse(exportAuditChainDigest(emptyChain)).firstTimestampMs, null);

  // Chains longer than payload array limit (> 128 entries) verify cleanly
  const largeEntries = Array.from({ length: 150 }, (_, idx) => ({
    timestampMs: 1_798_000_000_000 + idx * 100,
    eventType: 'TICK',
    actor: 'relayer-devnet-01',
    amountLamports: BigInt(idx),
    payload: { step: idx },
  }));
  const largeChain = buildAuditChain({ chainId: 'goalchain-devnet-150', entries: largeEntries });
  const largeReport = verifyAuditChain(largeChain);
  assert.equal(largeReport.ok, true);
  assert.equal(largeReport.entryCount, 150);
});

test('auditChainVerifier: detects tampered payload, actor, amount, entryHash, genesisHash, headHash, entryCount, and chainDigest', () => {
  const validChain = buildAuditChain(makeValidChainInput());

  // 1. Tampered payload
  const tamperedPayload = cloneMutableChain(validChain);
  tamperedPayload.entries[1].payload.homeGoals = 99;
  const rPayload = verifyAuditChain(tamperedPayload);
  assert.equal(rPayload.ok, false);
  assert.equal(rPayload.verdict, 'FAIL');
  assert.equal(rPayload.chainDigestSha256, null);
  assert.ok(hasFinding(rPayload, 'ENTRY_HASH_MISMATCH'));
  assert.throws(() => exportAuditChainDigest(tamperedPayload), AuditChainError);

  // 2. Tampered actor
  const tamperedActor = cloneMutableChain(validChain);
  tamperedActor.entries[0].actor = 'player-spoofed-99';
  const rActor = verifyAuditChain(tamperedActor);
  assert.equal(rActor.ok, false);
  assert.equal(rActor.verdict, 'FAIL');
  assert.ok(hasFinding(rActor, 'ENTRY_HASH_MISMATCH'));

  // 3. Tampered amountLamports
  const tamperedAmount = cloneMutableChain(validChain);
  tamperedAmount.entries[1].amountLamports = 1_500_001n;
  const rAmount = verifyAuditChain(tamperedAmount);
  assert.equal(rAmount.ok, false);
  assert.ok(hasFinding(rAmount, 'ENTRY_HASH_MISMATCH'));
  assert.ok(hasFinding(rAmount, 'TOTAL_AMOUNT_MISMATCH'));

  // 4. Tampered entryHash
  const tamperedHash = cloneMutableChain(validChain);
  tamperedHash.entries[1].entryHash = 'a'.repeat(64);
  const rHash = verifyAuditChain(tamperedHash);
  assert.equal(rHash.ok, false);
  assert.ok(hasFinding(rHash, 'ENTRY_HASH_MISMATCH'));
  assert.ok(hasFinding(rHash, 'PREV_HASH_CONTINUITY_BROKEN'));

  // 5. Tampered genesisHash
  const tamperedGenesis = cloneMutableChain(validChain);
  tamperedGenesis.genesisHash = 'b'.repeat(64);
  const rGenesis = verifyAuditChain(tamperedGenesis);
  assert.equal(rGenesis.ok, false);
  assert.ok(hasFinding(rGenesis, 'GENESIS_HASH_MISMATCH'));

  // 6. Tampered headHash
  const tamperedHead = cloneMutableChain(validChain);
  tamperedHead.headHash = validChain.entries[0].entryHash;
  const rHead = verifyAuditChain(tamperedHead);
  assert.equal(rHead.ok, false);
  assert.ok(hasFinding(rHead, 'HEAD_HASH_MISMATCH'));

  // 7. Tampered entryCount
  const tamperedCount = cloneMutableChain(validChain);
  tamperedCount.entryCount = 99;
  const rCount = verifyAuditChain(tamperedCount);
  assert.equal(rCount.ok, false);
  assert.ok(hasFinding(rCount, 'ENTRY_COUNT_MISMATCH'));

  // 8. Tampered chainDigestSha256
  const tamperedDigest = cloneMutableChain(validChain);
  tamperedDigest.chainDigestSha256 = 'f'.repeat(64);
  const rDigest = verifyAuditChain(tamperedDigest);
  assert.equal(rDigest.ok, false);
  assert.ok(hasFinding(rDigest, 'CHAIN_DIGEST_MISMATCH'));
});

test('auditChainVerifier: detects sequence gaps, duplicate seq, rollbacks, out-of-order timestamps, drift, and forks', () => {
  const validChain = buildAuditChain(makeValidChainInput());

  // 1. Gap via dropped middle entry (seq 0 -> 2, broken continuity)
  const droppedEntry = cloneMutableChain(validChain);
  droppedEntry.entries.splice(1, 1);
  droppedEntry.entryCount = droppedEntry.entries.length;
  const rDropped = verifyAuditChain(droppedEntry);
  assert.equal(rDropped.ok, false);
  assert.ok(hasFinding(rDropped, 'SEQUENCE_GAP'));
  assert.ok(hasFinding(rDropped, 'PREV_HASH_CONTINUITY_BROKEN'));

  // 2. Gap with re-linked & re-hashed entry (seq 0 -> 2, valid hashes, still caught!)
  const relinkedGap = cloneMutableChain(validChain);
  relinkedGap.entries = [relinkedGap.entries[0], relinkedGap.entries[2]];
  relinkedGap.entries[1].prevHash = relinkedGap.entries[0].entryHash;
  relinkedGap.entries[1].entryHash = computeAuditEntryHash(relinkedGap.entries[1]);
  relinkedGap.entryCount = 2;
  relinkedGap.headHash = relinkedGap.entries[1].entryHash;
  const rRelinkedGap = verifyAuditChain(relinkedGap);
  assert.equal(rRelinkedGap.ok, false);
  assert.ok(hasFinding(rRelinkedGap, 'SEQUENCE_GAP'));

  // 3. Duplicate seq (0, 1, 1) with recomputed hashes
  const dupSeq = cloneMutableChain(validChain);
  dupSeq.entries = dupSeq.entries.slice(0, 3);
  dupSeq.entries[2].seq = 1;
  dupSeq.entries[2].prevHash = dupSeq.entries[1].entryHash;
  dupSeq.entries[2].entryHash = computeAuditEntryHash(dupSeq.entries[2]);
  dupSeq.entryCount = 3;
  dupSeq.headHash = dupSeq.entries[2].entryHash;
  const rDupSeq = verifyAuditChain(dupSeq);
  assert.equal(rDupSeq.ok, false);
  assert.ok(hasFinding(rDupSeq, 'SEQUENCE_DUPLICATE'));

  // 4. Sequence rollback (0, 2, 1)
  const rollbackSeq = cloneMutableChain(validChain);
  rollbackSeq.entries = rollbackSeq.entries.slice(0, 3);
  rollbackSeq.entries[1].seq = 2;
  rollbackSeq.entries[2].seq = 1;
  const rRollback = verifyAuditChain(rollbackSeq);
  assert.equal(rRollback.ok, false);
  assert.ok(hasFinding(rRollback, 'SEQUENCE_GAP'));
  assert.ok(hasFinding(rRollback, 'SEQUENCE_ROLLBACK'));

  // 5. Out-of-order timestamp rejected by both buildAuditChain and verifyAuditChain
  const badTsInput = makeValidChainInput();
  badTsInput.entries[1].timestampMs = badTsInput.entries[0].timestampMs - 1;
  assert.throws(
    () => buildAuditChain(badTsInput),
    (err) => err instanceof AuditChainError && err.code === 'TIMESTAMP_REGRESSION',
  );

  const tamperedTs = cloneMutableChain(validChain);
  tamperedTs.entries[2].timestampMs = tamperedTs.entries[1].timestampMs - 10;
  tamperedTs.entries[2].entryHash = computeAuditEntryHash(tamperedTs.entries[2]);
  const rTs = verifyAuditChain(tamperedTs);
  assert.equal(rTs.ok, false);
  assert.ok(hasFinding(rTs, 'TIMESTAMP_REGRESSION'));

  // 6. Timestamp drift & window bounds options
  const rStepDrift = verifyAuditChain(validChain, { maxDriftMs: 1_000 });
  assert.equal(rStepDrift.ok, false);
  assert.ok(hasFinding(rStepDrift, 'TIMESTAMP_DRIFT_EXCEEDED'));

  const rRefDrift = verifyAuditChain(validChain, {
    referenceNowMs: 1_798_000_005_000,
    maxDriftMs: 1_000,
  });
  assert.equal(rRefDrift.ok, false);
  assert.ok(hasFinding(rRefDrift, 'TIMESTAMP_DRIFT_EXCEEDED'));

  const rOutOfBounds = verifyAuditChain(validChain, {
    minTimestampMs: 1_798_000_001_000,
  });
  assert.equal(rOutOfBounds.ok, false);
  assert.ok(hasFinding(rOutOfBounds, 'TIMESTAMP_OUT_OF_BOUNDS'));

  // 7. Fork attack A: entries[2].prevHash branches back to entries[0].entryHash
  const forkedChain = cloneMutableChain(validChain);
  forkedChain.entries[2].prevHash = forkedChain.entries[0].entryHash;
  forkedChain.entries[2].entryHash = computeAuditEntryHash(forkedChain.entries[2]);
  forkedChain.entries[3].prevHash = forkedChain.entries[2].entryHash;
  forkedChain.entries[3].entryHash = computeAuditEntryHash(forkedChain.entries[3]);
  forkedChain.headHash = forkedChain.entries[3].entryHash;
  const rFork = verifyAuditChain(forkedChain);
  assert.equal(rFork.ok, false);
  assert.ok(hasFinding(rFork, 'FORK_DETECTED'));
  assert.ok(hasFinding(rFork, 'PREV_HASH_CONTINUITY_BROKEN'));

  // 8. Fork attack B: entries[1].prevHash re-branches off genesisHash
  const genesisFork = cloneMutableChain(validChain);
  genesisFork.entries[1].prevHash = genesisFork.genesisHash;
  genesisFork.entries[1].entryHash = computeAuditEntryHash(genesisFork.entries[1]);
  const rGenesisFork = verifyAuditChain(genesisFork);
  assert.equal(rGenesisFork.ok, false);
  assert.ok(hasFinding(rGenesisFork, 'FORK_DETECTED'));
  assert.ok(hasFinding(rGenesisFork, 'PREV_HASH_CONTINUITY_BROKEN'));
});

test('auditChainVerifier: defeats TOCTOU getters, Symbol-key injection, prototype-pollution (incl. ZWSP/homoglyphs), and BigInt u64 bounds', () => {
  const validChain = buildAuditChain(makeValidChainInput());

  // 1. TOCTOU getter on top-level chain.network (must reject WITHOUT invoking getter!)
  const getterChain = cloneMutableChain(validChain);
  let getterInvocations = 0;
  Object.defineProperty(getterChain, 'network', {
    enumerable: true,
    get() {
      getterInvocations += 1;
      return getterInvocations === 1 ? 'devnet' : 'mainnet-beta';
    },
  });
  const rGetterTop = verifyAuditChain(getterChain);
  assert.equal(rGetterTop.ok, false);
  assert.equal(rGetterTop.verdict, 'FAIL');
  assert.ok(hasFinding(rGetterTop, 'ACCESSOR_PROPERTY_REJECTED'));
  assert.equal(getterInvocations, 0, 'TOCTOU getter must never be executed');

  // 2. TOCTOU getter nested inside entry.payload & on options & on buildAuditChain
  const nestedGetter = cloneMutableChain(validChain);
  Object.defineProperty(nestedGetter.entries[1].payload, 'note', {
    enumerable: true,
    get() {
      return 'Guaranteed 100% APY';
    },
  });
  const rGetterNested = verifyAuditChain(nestedGetter);
  assert.equal(rGetterNested.ok, false);
  assert.ok(hasFinding(rGetterNested, 'ACCESSOR_PROPERTY_REJECTED'));

  const getterOpts = {};
  Object.defineProperty(getterOpts, 'maxDriftMs', {
    enumerable: true,
    get() {
      return 60_000;
    },
  });
  const rGetterOpts = verifyAuditChain(validChain, getterOpts);
  assert.equal(rGetterOpts.ok, false);
  assert.ok(hasFinding(rGetterOpts, 'ACCESSOR_PROPERTY_REJECTED'));

  const getterBuild = makeValidChainInput();
  Object.defineProperty(getterBuild.entries[0], 'actor', {
    enumerable: true,
    get() {
      return 'player-alpha-01';
    },
  });
  assert.throws(
    () => buildAuditChain(getterBuild),
    (err) => err instanceof AuditChainError && err.code === 'ACCESSOR_PROPERTY_REJECTED',
  );

  // 3. Symbol-key injection (top-level, array, entry, payload, options)
  const symChain = cloneMutableChain(validChain);
  symChain[Symbol('sneaky')] = 'mainnet';
  const rSymTop = verifyAuditChain(symChain);
  assert.equal(rSymTop.ok, false);
  assert.ok(hasFinding(rSymTop, 'SYMBOL_KEY_REJECTED'));

  const symPayload = cloneMutableChain(validChain);
  symPayload.entries[0].payload[Symbol('hidden')] = 'APY';
  const rSymPayload = verifyAuditChain(symPayload);
  assert.equal(rSymPayload.ok, false);
  assert.ok(hasFinding(rSymPayload, 'SYMBOL_KEY_REJECTED'));

  const symArray = cloneMutableChain(validChain);
  symArray.entries[Symbol('arrSym')] = true;
  const rSymArray = verifyAuditChain(symArray);
  assert.equal(rSymArray.ok, false);
  assert.ok(hasFinding(rSymArray, 'SYMBOL_KEY_REJECTED'));

  // 4. Prototype-pollution keys (direct JSON __proto__, constructor, ZWSP __pro\u200bto__, Cyrillic/Armenian/small-cap)
  const rawProtoChain = JSON.parse(
    '{"__proto__":{"polluted":true},"schemaVersion":"1.0.0","network":"devnet","chainId":"c1","entries":[]}',
  );
  const rRawProto = verifyAuditChain(rawProtoChain);
  assert.equal(rRawProto.ok, false);
  assert.ok(hasFinding(rRawProto, 'PROTOTYPE_POLLUTION_REJECTED'));

  const protoVariants = [
    '__pro\u200bto__',
    '\u200b__PROTO__',
    '__pr\u043eto__', // Cyrillic o
    'constructor',
    'c\u1D0Fnstructor', // small-cap o
    'pr\u0585totype', // Armenian o
  ];
  for (const badKey of protoVariants) {
    const polluted = cloneMutableChain(validChain);
    Object.defineProperty(polluted.entries[0].payload, badKey, {
      value: { admin: true },
      enumerable: true,
    });
    const rep = verifyAuditChain(polluted);
    assert.equal(rep.ok, false, `expected FAIL for proto key ${JSON.stringify(badKey)}`);
    assert.ok(
      hasFinding(rep, 'PROTOTYPE_POLLUTION_REJECTED'),
      `expected PROTOTYPE_POLLUTION_REJECTED for ${JSON.stringify(badKey)}`,
    );
  }

  // Prototype-pollution identifier value
  const badActorId = makeValidChainInput();
  badActorId.entries[0].actor = '__proto__';
  assert.throws(
    () => buildAuditChain(badActorId),
    (err) => err instanceof AuditChainError && err.code === 'PROTOTYPE_POLLUTION_REJECTED',
  );

  // Custom prototype chain
  const customProto = Object.create({ evil: true });
  Object.assign(customProto, cloneMutableChain(validChain));
  const rCustomProto = verifyAuditChain(customProto);
  assert.equal(rCustomProto.ok, false);
  assert.ok(hasFinding(rCustomProto, 'PROTOTYPE_POLLUTION_REJECTED'));

  // 5. BigInt u64 bounds & rejection of booleans / NaN / Infinity / negatives / overflow
  assert.equal(parseAuditU64(0n, 'amountLamports'), 0n);
  assert.equal(parseAuditU64(AUDIT_CHAIN_MAX_U64, 'amountLamports'), AUDIT_CHAIN_MAX_U64);
  assert.equal(parseAuditU64('18446744073709551615', 'amountLamports'), AUDIT_CHAIN_MAX_U64);

  const badU64Values = [
    -1n,
    AUDIT_CHAIN_MAX_U64 + 1n,
    '18446744073709551616',
    '-1',
    '01',
    ' 10',
    true,
    false,
    Number.NaN,
    Number.POSITIVE_INFINITY,
    Number.NEGATIVE_INFINITY,
    -0,
    1.5,
    Number.MAX_SAFE_INTEGER + 1,
    null,
  ];
  for (const badVal of badU64Values) {
    assert.throws(
      () => parseAuditU64(badVal, 'amountLamports'),
      (err) => err instanceof AuditChainError && err.code === 'BIGINT_BOUNDS_VIOLATION',
      `expected BIGINT_BOUNDS_VIOLATION for ${String(badVal)}`,
    );

    const badChain = cloneMutableChain(validChain);
    badChain.entries[1].amountLamports = badVal;
    const rep = verifyAuditChain(badChain);
    assert.equal(rep.ok, false);
    assert.ok(
      hasFinding(rep, 'BIGINT_BOUNDS_VIOLATION'),
      `expected verifyAuditChain BIGINT_BOUNDS_VIOLATION for ${String(badVal)}`,
    );
  }

  // Cumulative u64 overflow across entries
  const overflowInput = {
    chainId: 'goalchain-devnet-overflow',
    entries: [
      {
        timestampMs: 1_798_000_000_000,
        eventType: 'EVENT_A',
        actor: 'actor-1',
        amountLamports: AUDIT_CHAIN_MAX_U64,
        payload: {},
      },
      {
        timestampMs: 1_798_000_001_000,
        eventType: 'EVENT_B',
        actor: 'actor-1',
        amountLamports: 1n,
        payload: {},
      },
    ],
  };
  assert.throws(
    () => buildAuditChain(overflowInput),
    (err) => err instanceof AuditChainError && err.code === 'AMOUNT_OVERFLOW',
  );

  // NaN / Infinity inside payload rejected
  const nanPayload = cloneMutableChain(validChain);
  nanPayload.entries[0].payload.badNum = Number.NaN;
  const rNanPayload = verifyAuditChain(nanPayload);
  assert.equal(rNanPayload.ok, false);
  assert.ok(hasFinding(rNanPayload, 'BIGINT_BOUNDS_VIOLATION'));

  // Boolean seq / timestampMs rejected
  const boolSeq = cloneMutableChain(validChain);
  boolSeq.entries[0].seq = true;
  const rBoolSeq = verifyAuditChain(boolSeq);
  assert.equal(rBoolSeq.ok, false);
  assert.ok(hasFinding(rBoolSeq, 'INVALID_SEQUENCE'));
});

test('auditChainVerifier: fails closed on non-devnet networks and investment/ROI/yield claims (including Cyrillic/Greek/Armenian/small-caps/ZWSP evasion)', () => {
  const validChain = buildAuditChain(makeValidChainInput());

  // 1. Strict devnet-only network enforcement
  const blockedNetworks = [
    'mainnet',
    'mainnet-beta',
    'MAINNET-BETA',
    'testnet',
    'localnet',
    'DEVNET',
    'devnet ',
    'devn\u0435t', // Cyrillic e
    'd\u200bevnet', // ZWSP
    '',
    123,
    null,
  ];
  for (const net of blockedNetworks) {
    assert.throws(
      () => assertAuditDevnetNetwork(net),
      (err) => err instanceof AuditChainError && err.code === 'NON_DEVNET_NETWORK',
      `expected assertAuditDevnetNetwork(${JSON.stringify(net)}) to fail`,
    );

    const badBuild = makeValidChainInput();
    badBuild.network = net;
    assert.throws(
      () => buildAuditChain(badBuild),
      (err) => err instanceof AuditChainError && err.code === 'NON_DEVNET_NETWORK',
      `expected buildAuditChain to reject network ${JSON.stringify(net)}`,
    );

    const badVerify = cloneMutableChain(validChain);
    badVerify.network = net;
    const rep = verifyAuditChain(badVerify);
    assert.equal(rep.ok, false);
    assert.equal(rep.verdict, 'FAIL');
    assert.ok(hasFinding(rep, 'NON_DEVNET_NETWORK'));
  }

  // Non-devnet RPC URL & obfuscated mainnet markers in payload
  const mainnetRpc = makeValidChainInput();
  mainnetRpc.rpcUrl = 'https://api.mainnet-beta.solana.com';
  assert.throws(
    () => buildAuditChain(mainnetRpc),
    (err) => err instanceof AuditChainError && err.code === 'NON_DEVNET_NETWORK',
  );

  const obfuscatedMainnetMarkers = [
    'Bridge replay to m\u200b\u0430innet-beta', // ZWSP + Cyrillic a
    'Settle on m\u03b1innet today', // Greek alpha
    'Sync main\u0578et ledger', // Armenian vo
    'Export to m\u0251\u0269\u0578\u0578\u1D07\u1D1B', // IPA/Armenian/small-caps
    '\uFF4D\uFF41\uFF49\uFF4E\uFF4E\uFF45\uFF54 release', // fullwidth mainnet
    'Genesis 5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d', // mainnet-beta genesis hash
  ];
  for (const marker of obfuscatedMainnetMarkers) {
    const badChain = cloneMutableChain(validChain);
    badChain.entries[0].payload.note = marker;
    const rep = verifyAuditChain(badChain);
    assert.equal(rep.ok, false, `expected FAIL for mainnet marker ${marker}`);
    assert.ok(hasFinding(rep, 'NON_DEVNET_NETWORK'));
  }

  // 2. Zero-investment / financial-return / ROI / yield / APY / profit / token-sale claims
  const forbiddenFinancialPayloads = [
    'Earn 25% APY on every match settled',
    'Guaranteed R.O.I. for active devnet players',
    'High y\u0456\u200beld farming reward', // Cyrillic i + ZWSP
    'Weekly \u0440\u200brofit and p\u0430ssive \u0456ncome', // Cyrillic p/a/i + ZWSP
    'Exclusive tok\u200ben s\u0430le whitelist', // ZWSP + Cyrillic a
    'Combining mark p\u0301r\u0308ofit boost', // NFD combining marks
    '\uFF21\uFF30\uFF39 \uFF06 \uFF39\uFF29\uFF25\uFF2C\uFF24', // fullwidth APY & YIELD
    'Math bold \uD835\uDC11\uD835\uDC0E\uD835\uDC08 bonus', // NFKC math bold ROI
    'Greek \u03c1r\u03bffit and \u03b1py', // Greek rho/omicron/alpha
    'Armenian r\u0585\u0269 and pr\u0585fit', // Armenian oh + IPA iota
    'Small-cap \u028F\u026A\u1D07\u029F\u1D05 and \u1D1B\u1D0Fken \uA731\u1D00le', // small-caps yield + token sale
    'Unlock revenue share dividend pool',
  ];

  for (const phrase of forbiddenFinancialPayloads) {
    // Reject in buildAuditChain payload string value
    const badBuild = makeValidChainInput();
    badBuild.entries[0].payload.note = phrase;
    assert.throws(
      () => buildAuditChain(badBuild),
      (err) => err instanceof AuditChainError && err.code === 'FINANCIAL_LANGUAGE_VIOLATION',
      `expected buildAuditChain FINANCIAL_LANGUAGE_VIOLATION for "${phrase}"`,
    );

    // Reject in verifyAuditChain (fail-closed, non-throwing)
    const badVerify = cloneMutableChain(validChain);
    badVerify.entries[0].payload.note = phrase;
    const rep = verifyAuditChain(badVerify);
    assert.equal(rep.ok, false, `expected verifyAuditChain FAIL for "${phrase}"`);
    assert.equal(rep.verdict, 'FAIL');
    assert.ok(
      hasFinding(rep, 'FINANCIAL_LANGUAGE_VIOLATION'),
      `expected FINANCIAL_LANGUAGE_VIOLATION for "${phrase}"`,
    );
  }

  // Also reject financial language hidden in payload object key, eventType, and actor
  const badKeyBuild = makeValidChainInput();
  badKeyBuild.entries[0].payload['r\u0585\u0269_rate'] = 12;
  assert.throws(
    () => buildAuditChain(badKeyBuild),
    (err) => err instanceof AuditChainError && err.code === 'FINANCIAL_LANGUAGE_VIOLATION',
  );

  const badEventType = makeValidChainInput();
  badEventType.entries[0].eventType = 'TOKEN_SALE_OPEN';
  assert.throws(
    () => buildAuditChain(badEventType),
    (err) => err instanceof AuditChainError && err.code === 'FINANCIAL_LANGUAGE_VIOLATION',
  );
});

test('auditChainVerifier: regression - rejects genesis/prevHash tampering, unexpected genesis keys, and malformed SHA-256 digests', () => {
  const validChain = buildAuditChain(makeValidChainInput());
  const sampleHash = validChain.genesisHash;

  // 1. computeAuditGenesisHash rejects unexpected extra properties
  assert.throws(
    () => computeAuditGenesisHash({ chainId: 'goalchain-devnet-01', extraField: 'nope' }),
    (err) => err instanceof AuditChainError && err.code === 'INVALID_INPUT',
  );

  // 2. Tampered entries[0].prevHash (re-hashed) triggers GENESIS_HASH_MISMATCH
  const badGenesisLink = cloneMutableChain(validChain);
  badGenesisLink.entries[0].prevHash = 'c'.repeat(64);
  badGenesisLink.entries[0].entryHash = computeAuditEntryHash(badGenesisLink.entries[0]);
  const rGenesisLink = verifyAuditChain(badGenesisLink);
  assert.equal(rGenesisLink.ok, false);
  assert.equal(rGenesisLink.verdict, 'FAIL');
  assert.ok(hasFinding(rGenesisLink, 'GENESIS_HASH_MISMATCH'));

  // 3. Tampered middle entry prevHash (re-hashed, non-fork) triggers PREV_HASH_CONTINUITY_BROKEN
  const badPrevLink = cloneMutableChain(validChain);
  badPrevLink.entries[2].prevHash = 'd'.repeat(64);
  badPrevLink.entries[2].entryHash = computeAuditEntryHash(badPrevLink.entries[2]);
  const rPrevLink = verifyAuditChain(badPrevLink);
  assert.equal(rPrevLink.ok, false);
  assert.ok(hasFinding(rPrevLink, 'PREV_HASH_CONTINUITY_BROKEN'));

  // 4. Malformed chain.genesisHash STILL checks options.expectedGenesisHash against expectedGenesisHash
  const malformedWithExpected = cloneMutableChain(validChain);
  malformedWithExpected.genesisHash = sampleHash.toUpperCase();
  const rMalformedExpected = verifyAuditChain(malformedWithExpected, {
    expectedGenesisHash: 'e'.repeat(64),
  });
  assert.equal(rMalformedExpected.ok, false);
  assert.ok(hasFinding(rMalformedExpected, 'INVALID_HASH_FORMAT'));
  assert.ok(hasFinding(rMalformedExpected, 'GENESIS_HASH_MISMATCH'));

  // 5. Tampered/invalid genesisSeed fails closed with null chainDigestSha256
  const badSeedChain = cloneMutableChain(validChain);
  badSeedChain.genesisSeed = 'bad\u0000seed';
  const rBadSeed = verifyAuditChain(badSeedChain);
  assert.equal(rBadSeed.ok, false);
  assert.equal(rBadSeed.chainDigestSha256, null);
  assert.ok(hasFinding(rBadSeed, 'INVALID_INPUT'));

  // 6. Strict lowercase 64-char hex SHA-256 rejection across all hash fields & entryHash helper
  const malformedHashes = [
    sampleHash.toUpperCase(), // uppercase hex
    'A' + sampleHash.slice(1), // mixed case
    sampleHash.slice(0, 63), // wrong length (63)
    sampleHash + '0', // wrong length (65)
    '0x' + sampleHash, // 0x prefix
    'g'.repeat(64), // non-hex
    ' ' + sampleHash, // leading whitespace
    sampleHash + ' ', // trailing whitespace
    sampleHash + '\n', // trailing newline
    sampleHash.slice(0, 32) + ' ' + sampleHash.slice(33), // internal whitespace
    '',
    null,
    12345,
  ];

  const baseEntryInput = {
    network: 'devnet',
    chainId: validChain.chainId,
    seq: 0,
    timestampMs: 1_798_000_000_000,
    prevHash: sampleHash,
    eventType: 'CHECK',
    actor: 'actor-01',
    payload: {},
  };

  for (const badHash of malformedHashes) {
    // computeAuditEntryHash rejects malformed prevHash and malformed optional entryHash
    assert.throws(
      () => computeAuditEntryHash({ ...baseEntryInput, prevHash: badHash }),
      (err) => err instanceof AuditChainError && err.code === 'INVALID_HASH_FORMAT',
      `expected computeAuditEntryHash prevHash INVALID_HASH_FORMAT for ${JSON.stringify(badHash)}`,
    );
    assert.throws(
      () => computeAuditEntryHash({ ...baseEntryInput, entryHash: badHash }),
      (err) => err instanceof AuditChainError && err.code === 'INVALID_HASH_FORMAT',
      `expected computeAuditEntryHash entryHash INVALID_HASH_FORMAT for ${JSON.stringify(badHash)}`,
    );

    // verifyAuditChain rejects malformed hashes in genesisHash, prevHash, entryHash, headHash, chainDigestSha256, and options
    for (const mutate of [
      (c) => { c.genesisHash = badHash; },
      (c) => { c.entries[0].prevHash = badHash; },
      (c) => { c.entries[0].entryHash = badHash; },
      (c) => { c.headHash = badHash; },
      (c) => { c.chainDigestSha256 = badHash; },
    ]) {
      const broken = cloneMutableChain(validChain);
      mutate(broken);
      const rep = verifyAuditChain(broken);
      assert.equal(rep.ok, false);
      assert.ok(
        hasFinding(rep, 'INVALID_HASH_FORMAT'),
        `expected INVALID_HASH_FORMAT for ${JSON.stringify(badHash)}`,
      );
    }

    const rOptHash = verifyAuditChain(validChain, { expectedGenesisHash: badHash });
    assert.equal(rOptHash.ok, false);
    assert.ok(
      hasFinding(rOptHash, 'INVALID_HASH_FORMAT'),
      `expected options.expectedGenesisHash INVALID_HASH_FORMAT for ${JSON.stringify(badHash)}`,
    );
  }
});

test('auditChainVerifier: regression - enforces timestamp monotonicity, referenceNowMs drift, required sealed fields, and rejects invalid timestamp/seq types', () => {
  const validChain = buildAuditChain(makeValidChainInput());

  // 1. referenceNowMs WITHOUT maxDriftMs defaults effectiveDriftMs to 0 (using safe BigInt sum)
  const lastTs = validChain.entries[validChain.entries.length - 1].timestampMs;
  const rRefExact = verifyAuditChain(validChain, { referenceNowMs: lastTs });
  assert.equal(rRefExact.ok, true);
  assert.equal(rRefExact.verdict, 'PASS');

  const rRefExceeded = verifyAuditChain(validChain, { referenceNowMs: lastTs - 1 });
  assert.equal(rRefExceeded.ok, false);
  assert.ok(hasFinding(rRefExceeded, 'TIMESTAMP_DRIFT_EXCEEDED'));

  // Near MAX_SAFE_INTEGER: BigInt sum (referenceNowMs + maxDriftMs) does not lose precision or overflow
  const rRefBigSafe = verifyAuditChain(validChain, {
    referenceNowMs: Number.MAX_SAFE_INTEGER - 5,
    maxDriftMs: 100,
  });
  assert.equal(rRefBigSafe.ok, true);

  // maxStepDeltaMs & inverted min/max timestamp window
  const rStepDelta = verifyAuditChain(validChain, { maxStepDeltaMs: 4_000 });
  assert.equal(rStepDelta.ok, false);
  assert.ok(hasFinding(rStepDelta, 'TIMESTAMP_DRIFT_EXCEEDED'));

  const rInvertedWindow = verifyAuditChain(validChain, {
    minTimestampMs: 1_798_000_010_000,
    maxTimestampMs: 1_798_000_000_000,
  });
  assert.equal(rInvertedWindow.ok, false);
  assert.ok(hasFinding(rInvertedWindow, 'INVALID_TIMESTAMP'));

  // 2. Reject NaN, Infinity, -Infinity, negative, -0, fractional, boolean, string, bigint, unsafe int, null, undefined timestamps & seq
  const invalidNonNegInts = [
    Number.NaN,
    Number.POSITIVE_INFINITY,
    Number.NEGATIVE_INFINITY,
    -1,
    -0,
    1.5,
    true,
    false,
    '0',
    '1798000000000',
    0n,
    1_798_000_000_000n,
    Number.MAX_SAFE_INTEGER + 1,
    null,
    undefined,
  ];

  const baseEntry = {
    network: 'devnet',
    chainId: validChain.chainId,
    seq: 0,
    timestampMs: 1_798_000_000_000,
    prevHash: validChain.genesisHash,
    eventType: 'CHECK',
    actor: 'actor-01',
    payload: {},
  };

  for (const badVal of invalidNonNegInts) {
    // Timestamp validation in buildAuditChain, computeAuditEntryHash, and verifyAuditChain
    const badTsBuild = makeValidChainInput();
    badTsBuild.entries[0].timestampMs = badVal;
    assert.throws(
      () => buildAuditChain(badTsBuild),
      (err) => err instanceof AuditChainError && err.code === 'INVALID_TIMESTAMP',
      `expected buildAuditChain INVALID_TIMESTAMP for ${String(badVal)}`,
    );

    assert.throws(
      () => computeAuditEntryHash({ ...baseEntry, timestampMs: badVal }),
      (err) => err instanceof AuditChainError && err.code === 'INVALID_TIMESTAMP',
      `expected computeAuditEntryHash INVALID_TIMESTAMP for ${String(badVal)}`,
    );

    const badTsChain = cloneMutableChain(validChain);
    badTsChain.entries[1].timestampMs = badVal;
    const rBadTs = verifyAuditChain(badTsChain);
    assert.equal(rBadTs.ok, false);
    assert.ok(
      hasFinding(rBadTs, 'INVALID_TIMESTAMP'),
      `expected verifyAuditChain INVALID_TIMESTAMP for ${String(badVal)}`,
    );

    // Sequence index validation in computeAuditEntryHash and verifyAuditChain
    assert.throws(
      () => computeAuditEntryHash({ ...baseEntry, seq: badVal }),
      (err) => err instanceof AuditChainError && err.code === 'INVALID_SEQUENCE',
      `expected computeAuditEntryHash INVALID_SEQUENCE for ${String(badVal)}`,
    );

    const badSeqChain = cloneMutableChain(validChain);
    badSeqChain.entries[0].seq = badVal;
    const rBadSeq = verifyAuditChain(badSeqChain);
    assert.equal(rBadSeq.ok, false);
    assert.ok(
      hasFinding(rBadSeq, 'INVALID_SEQUENCE'),
      `expected verifyAuditChain INVALID_SEQUENCE for ${String(badVal)}`,
    );
  }

  // 3. Hardened sequence recovery: invalid seq at entries[0] still catches index mismatch at entries[1]
  const invalidThenGap = cloneMutableChain(validChain);
  invalidThenGap.entries[0].seq = 'bad-seq';
  invalidThenGap.entries[1].seq = 5;
  const rInvalidThenGap = verifyAuditChain(invalidThenGap);
  assert.equal(rInvalidThenGap.ok, false);
  assert.ok(hasFinding(rInvalidThenGap, 'INVALID_SEQUENCE'));
  assert.ok(hasFinding(rInvalidThenGap, 'SEQUENCE_GAP'));

  // Large safe-integer jump (prevSeq = 0 -> MAX_SAFE_INTEGER) triggers SEQUENCE_GAP without overflow
  const hugeSeqGap = cloneMutableChain(validChain);
  hugeSeqGap.entries[1].seq = Number.MAX_SAFE_INTEGER;
  const rHugeSeqGap = verifyAuditChain(hugeSeqGap);
  assert.equal(rHugeSeqGap.ok, false);
  assert.ok(hasFinding(rHugeSeqGap, 'SEQUENCE_GAP'));

  // 4. Required sealed fields: missing totalAmountLamports or missing entry.payload must fail closed
  const missingTotal = cloneMutableChain(validChain);
  delete missingTotal.totalAmountLamports;
  const rMissingTotal = verifyAuditChain(missingTotal);
  assert.equal(rMissingTotal.ok, false);
  assert.ok(hasFinding(rMissingTotal, 'BIGINT_BOUNDS_VIOLATION'));

  const missingPayload = cloneMutableChain(validChain);
  delete missingPayload.entries[0].payload;
  const rMissingPayload = verifyAuditChain(missingPayload);
  assert.equal(rMissingPayload.ok, false);
  assert.ok(hasFinding(rMissingPayload, 'INVALID_PAYLOAD'));
});

test('auditChainVerifier: regression - guarantees canonical JSON key-order stability and rejects undefined/NaN/Inf/function/Symbol/circular/depth/proto/TOCTOU traps', () => {
  const validChain = buildAuditChain(makeValidChainInput());

  // 1. Deep canonical JSON & UTF-8 codepoint key-order stability across nested objects & arrays
  const nestedA = {
    zKey: 1,
    aKey: { Z: true, a: false, B: 2, b: 3 },
    list: [
      { k2: 'two', k1: 'one' },
      { beta: 20n, Alpha: 10n },
    ],
  };
  const nestedB = {
    list: [
      { k1: 'one', k2: 'two' },
      { Alpha: 10n, beta: 20n },
    ],
    aKey: { b: 3, a: false, B: 2, Z: true },
    zKey: 1,
  };
  const chainOrderA = buildAuditChain({
    chainId: 'goalchain-devnet-order',
    entries: [{ timestampMs: 1_798_000_000_000, eventType: 'ORDER', actor: 'actor-1', payload: nestedA }],
  });
  const chainOrderB = buildAuditChain({
    chainId: 'goalchain-devnet-order',
    entries: [{ timestampMs: 1_798_000_000_000, eventType: 'ORDER', actor: 'actor-1', payload: nestedB }],
  });
  assert.equal(chainOrderA.entries[0].entryHash, chainOrderB.entries[0].entryHash);
  assert.equal(chainOrderA.chainDigestSha256, chainOrderB.chainDigestSha256);
  assert.equal(exportAuditChainDigest(chainOrderA), exportAuditChainDigest(chainOrderB));
  assert.deepEqual(Object.keys(chainOrderA.entries[0].payload.aKey), ['B', 'Z', 'a', 'b']);

  // 2. Reject undefined, NaN, Infinity, -Infinity, -0, function, and Symbol values in payload objects & arrays
  const payloadRejectCases = [
    { label: 'object undefined', payload: { ok: 1, drop: undefined }, code: 'INVALID_PAYLOAD' },
    { label: 'array undefined', payload: { items: [1, undefined] }, code: 'INVALID_PAYLOAD' },
    { label: 'NaN', payload: { n: Number.NaN }, code: 'BIGINT_BOUNDS_VIOLATION' },
    { label: '+Infinity', payload: { n: Number.POSITIVE_INFINITY }, code: 'BIGINT_BOUNDS_VIOLATION' },
    { label: '-Infinity', payload: { n: Number.NEGATIVE_INFINITY }, code: 'BIGINT_BOUNDS_VIOLATION' },
    { label: '-0', payload: { n: -0 }, code: 'BIGINT_BOUNDS_VIOLATION' },
    { label: 'array Infinity', payload: { items: [1, Number.POSITIVE_INFINITY] }, code: 'BIGINT_BOUNDS_VIOLATION' },
    { label: 'function value', payload: { fn: () => 'evil' }, code: 'INVALID_INPUT' },
    { label: 'array function', payload: { items: [() => 1] }, code: 'INVALID_INPUT' },
    { label: 'Symbol value', payload: { sym: Symbol('s') }, code: 'INVALID_INPUT' },
    { label: 'array Symbol', payload: { items: [Symbol('s')] }, code: 'INVALID_INPUT' },
  ];

  for (const tc of payloadRejectCases) {
    const badBuild = makeValidChainInput();
    badBuild.entries[0].payload = tc.payload;
    assert.throws(
      () => buildAuditChain(badBuild),
      (err) => err instanceof AuditChainError && err.code === tc.code,
      `expected buildAuditChain ${tc.code} for ${tc.label}`,
    );

    const badVerify = cloneMutableChain(validChain);
    badVerify.entries[0].payload = tc.payload;
    const rep = verifyAuditChain(badVerify);
    assert.equal(rep.ok, false, `expected verifyAuditChain FAIL for ${tc.label}`);
    assert.ok(hasFinding(rep, tc.code), `expected verifyAuditChain ${tc.code} for ${tc.label}`);
  }

  // 3. Circular object & circular array references rejected
  const circularObj = { name: 'loop' };
  circularObj.self = circularObj;
  const circObjBuild = makeValidChainInput();
  circObjBuild.entries[0].payload = circularObj;
  assert.throws(
    () => buildAuditChain(circObjBuild),
    (err) => err instanceof AuditChainError && err.code === 'INVALID_INPUT',
  );
  const circObjVerify = cloneMutableChain(validChain);
  circObjVerify.entries[0].payload = circularObj;
  assert.ok(hasFinding(verifyAuditChain(circObjVerify), 'INVALID_INPUT'));

  const circularArr = [];
  circularArr.push(circularArr);
  const circArrBuild = makeValidChainInput();
  circArrBuild.entries[0].payload = { loop: circularArr };
  assert.throws(
    () => buildAuditChain(circArrBuild),
    (err) => err instanceof AuditChainError && err.code === 'INVALID_INPUT',
  );
  const circArrVerify = cloneMutableChain(validChain);
  circArrVerify.entries[0].payload = { loop: circularArr };
  assert.ok(hasFinding(verifyAuditChain(circArrVerify), 'INVALID_INPUT'));

  // 4. Max nesting depth & per-entry payload node-budget enforcement
  function makeNestedPayload(depth) {
    let cur = 'leaf';
    for (let i = 0; i < depth; i++) {
      cur = { next: cur };
    }
    return cur;
  }

  // Exact max depth (AUDIT_CHAIN_MAX_PAYLOAD_DEPTH = 8) succeeds
  const maxValidDepthInput = makeValidChainInput();
  maxValidDepthInput.entries[0].payload = makeNestedPayload(AUDIT_CHAIN_MAX_PAYLOAD_DEPTH);
  const maxValidDepthChain = buildAuditChain(maxValidDepthInput);
  assert.equal(verifyAuditChain(maxValidDepthChain).ok, true);

  // Depth = max + 1 fails canonical payload depth check (INVALID_PAYLOAD)
  const overDepthInput = makeValidChainInput();
  overDepthInput.entries[0].payload = makeNestedPayload(AUDIT_CHAIN_MAX_PAYLOAD_DEPTH + 1);
  assert.throws(
    () => buildAuditChain(overDepthInput),
    (err) => err instanceof AuditChainError && err.code === 'INVALID_PAYLOAD',
  );
  const overDepthVerify = cloneMutableChain(validChain);
  overDepthVerify.entries[0].payload = makeNestedPayload(AUDIT_CHAIN_MAX_PAYLOAD_DEPTH + 1);
  assert.ok(hasFinding(verifyAuditChain(overDepthVerify), 'INVALID_PAYLOAD'));

  // Excessive depth beyond snapshot budget fails closed during snapshotting (INVALID_INPUT)
  const deepSnapVerify = cloneMutableChain(validChain);
  deepSnapVerify.entries[0].payload = makeNestedPayload(AUDIT_CHAIN_MAX_PAYLOAD_DEPTH + 4);
  assert.ok(hasFinding(verifyAuditChain(deepSnapVerify), 'INVALID_INPUT'));

  // Single-entry payload node flood hits per-entry payload snapshot sub-budget
  const floodPayload = {};
  for (let i = 0; i < 10; i++) {
    floodPayload[`b${i}`] = Array.from({ length: 60 }, (_, j) => j);
  }
  assert.ok(10 * 60 > AUDIT_CHAIN_MAX_PAYLOAD_NODES);
  const floodVerify = cloneMutableChain(validChain);
  floodVerify.entries[0].payload = floodPayload;
  const rFlood = verifyAuditChain(floodVerify);
  assert.equal(rFlood.ok, false);
  assert.ok(hasFinding(rFlood, 'INVALID_INPUT') || hasFinding(rFlood, 'INVALID_PAYLOAD'));

  // 5. Hardened prototype-pollution keys (punctuation/underscore obfuscated), benign "proto", exotic built-ins, sparse/mutated arrays
  const obfuscatedProtoKeys = [
    '__pro_to__',
    '__pro.to__',
    'con_structor',
    'c.o.n.s.t.r.u.c.t.o.r',
    'proto_type',
    'proto-type',
    '__define_getter__',
  ];
  for (const key of obfuscatedProtoKeys) {
    const polluted = cloneMutableChain(validChain);
    polluted.entries[0].payload[key] = 'x';
    const rep = verifyAuditChain(polluted);
    assert.equal(rep.ok, false, `expected FAIL for obfuscated proto key ${key}`);
    assert.ok(hasFinding(rep, 'PROTOTYPE_POLLUTION_REJECTED'));
  }

  // Benign literal key named "proto" is permitted (no false positive)
  const benignProtoInput = makeValidChainInput();
  benignProtoInput.entries[0].payload = { proto: 'devnet-v1' };
  const benignProtoChain = buildAuditChain(benignProtoInput);
  assert.equal(verifyAuditChain(benignProtoChain).ok, true);

  // Non-plain built-ins and prototype-spoofed exotic built-ins are rejected
  for (const nonPlain of [new Map(), new Set(), new Date()]) {
    const nonPlainChain = cloneMutableChain(validChain);
    nonPlainChain.entries[0].payload = nonPlain;
    const rep = verifyAuditChain(nonPlainChain);
    assert.equal(rep.ok, false);
    assert.ok(hasFinding(rep, 'PROTOTYPE_POLLUTION_REJECTED'));
  }

  for (const exotic of [new Date(), /abc/, new Error('exotic'), new Number(1), new String('a')]) {
    Object.setPrototypeOf(exotic, Object.prototype);
    const exoticChain = cloneMutableChain(validChain);
    exoticChain.entries[0].payload = exotic;
    const rep = verifyAuditChain(exoticChain);
    assert.equal(rep.ok, false);
    assert.ok(hasFinding(rep, 'PROTOTYPE_POLLUTION_REJECTED'));
  }

  // Mutated array prototype, sparse array hole, and non-index array property rejected
  const mutatedArr = ['devnet'];
  Object.setPrototypeOf(mutatedArr, Object.create(Array.prototype));
  const mutatedArrChain = cloneMutableChain(validChain);
  mutatedArrChain.entries[0].payload.flags = mutatedArr;
  assert.ok(hasFinding(verifyAuditChain(mutatedArrChain), 'PROTOTYPE_POLLUTION_REJECTED'));

  const sparseArr = [];
  sparseArr[0] = 'devnet';
  sparseArr[2] = 'hole';
  const sparseChain = cloneMutableChain(validChain);
  sparseChain.entries[0].payload.flags = sparseArr;
  assert.ok(hasFinding(verifyAuditChain(sparseChain), 'INVALID_INPUT'));

  const extraPropArr = ['devnet'];
  extraPropArr.extraTag = 'sneaky';
  const extraPropChain = cloneMutableChain(validChain);
  extraPropChain.entries[0].payload.flags = extraPropArr;
  assert.ok(hasFinding(verifyAuditChain(extraPropChain), 'INVALID_INPUT'));

  // 6. TOCTOU getter/setter & hostile Proxy traps (array element getter, setter-only, disappearing prop, flipping array length)
  const arrWithGetter = ['ok'];
  let arrGetterCalls = 0;
  Object.defineProperty(arrWithGetter, '0', {
    enumerable: true,
    get() {
      arrGetterCalls += 1;
      return 'mainnet';
    },
  });
  const arrGetterChain = cloneMutableChain(validChain);
  arrGetterChain.entries[0].payload.flags = arrWithGetter;
  const rArrGetter = verifyAuditChain(arrGetterChain);
  assert.equal(rArrGetter.ok, false);
  assert.ok(hasFinding(rArrGetter, 'ACCESSOR_PROPERTY_REJECTED'));
  assert.equal(arrGetterCalls, 0, 'array element TOCTOU getter must never execute');

  const setterOnlyChain = cloneMutableChain(validChain);
  Object.defineProperty(setterOnlyChain.entries[0].payload, 'note', {
    enumerable: true,
    set() {},
  });
  assert.ok(hasFinding(verifyAuditChain(setterOnlyChain), 'ACCESSOR_PROPERTY_REJECTED'));

  // Proxy whose property disappears between ownKeys and getOwnPropertyDescriptor
  const disappearingProxy = new Proxy(
    { note: 'ok' },
    {
      ownKeys() {
        return ['note', 'ghost'];
      },
      getOwnPropertyDescriptor(target, prop) {
        if (prop === 'ghost') return undefined;
        return Object.getOwnPropertyDescriptor(target, prop);
      },
    },
  );
  const ghostChain = cloneMutableChain(validChain);
  ghostChain.entries[0].payload = disappearingProxy;
  assert.ok(hasFinding(verifyAuditChain(ghostChain), 'INVALID_INPUT'));

  // Proxy on array that mutates length between initial length descriptor read and ownKeys loop
  let lengthReads = 0;
  const flippingLengthArray = new Proxy(['devnet'], {
    getOwnPropertyDescriptor(target, prop) {
      if (prop === 'length') {
        lengthReads += 1;
        return {
          value: lengthReads === 1 ? 1 : 2,
          writable: true,
          enumerable: false,
          configurable: false,
        };
      }
      return Object.getOwnPropertyDescriptor(target, prop);
    },
  });
  const flipLenChain = cloneMutableChain(validChain);
  flipLenChain.entries[0].payload.flags = flippingLengthArray;
  assert.ok(hasFinding(verifyAuditChain(flipLenChain), 'INVALID_INPUT'));

  // exportAuditChainDigest fails closed on hostile TOCTOU getter chain
  const exportGetterChain = cloneMutableChain(validChain);
  Object.defineProperty(exportGetterChain, 'headHash', {
    enumerable: true,
    get() {
      return validChain.headHash;
    },
  });
  assert.throws(
    () => exportAuditChainDigest(exportGetterChain),
    (err) => err instanceof AuditChainError && err.code === 'ACCESSOR_PROPERTY_REJECTED',
  );
});

test('auditChainVerifier: regression - enforces strict devnet-only rpcUrl/markers and catches homoglyph/ZWSP/NFKC/camelCase financial evasion', () => {
  const validChain = buildAuditChain(makeValidChainInput());

  // 1. Strict devnet-only rpcUrl validation (whitespace, loopback, HTTP, percent-encoded mainnet/financial payloads)
  const blockedRpcUrls = [
    { url: ' https://api.devnet.solana.com', code: 'NON_DEVNET_NETWORK' },
    { url: 'https://api.devnet.solana.com ', code: 'NON_DEVNET_NETWORK' },
    { url: '', code: 'NON_DEVNET_NETWORK' },
    { url: 123, code: 'NON_DEVNET_NETWORK' },
    { url: 'https://api.devnet.solana.com/\uD800', code: 'NON_DEVNET_NETWORK' },
    { url: 'http://api.devnet.solana.com', code: 'NON_DEVNET_NETWORK' },
    { url: 'https://127.0.0.1:8899', code: 'NON_DEVNET_NETWORK' },
    { url: 'https://api.testnet.solana.com', code: 'NON_DEVNET_NETWORK' },
    { url: 'https://api.solana.com', code: 'NON_DEVNET_NETWORK' },
    { url: 'https://api.devnet.solana.com/?cluster=%6d%61%69%6e%6e%65%74', code: 'NON_DEVNET_NETWORK' },
    { url: 'https://api.devnet.solana.com/?cluster=%256d%2561%2569%256e%256e%2565%2574', code: 'NON_DEVNET_NETWORK' },
    { url: 'https://api.devnet.solana.com/?promo=guaranteed%2Breturn', code: 'FINANCIAL_LANGUAGE_VIOLATION' },
    { url: 'https://api.devnet.solana.com/?tag=%70%72%6f%66%69%74', code: 'FINANCIAL_LANGUAGE_VIOLATION' },
  ];

  for (const tc of blockedRpcUrls) {
    const badBuild = makeValidChainInput();
    badBuild.rpcUrl = tc.url;
    assert.throws(
      () => buildAuditChain(badBuild),
      (err) => err instanceof AuditChainError && err.code === tc.code,
      `expected buildAuditChain ${tc.code} for rpcUrl ${JSON.stringify(tc.url)}`,
    );

    const badVerify = cloneMutableChain(validChain);
    badVerify.rpcUrl = tc.url;
    const rep = verifyAuditChain(badVerify);
    assert.equal(rep.ok, false);
    assert.equal(rep.chainDigestSha256, null);
    assert.ok(
      hasFinding(rep, tc.code),
      `expected verifyAuditChain ${tc.code} for rpcUrl ${JSON.stringify(tc.url)}`,
    );
  }

  // 2. Mainnet RPC hosts, uppercase homoglyph camelCase splits, and Variation Selector Supplement (U+E0100..U+E01EF)
  const hardenedNonDevnetMarkers = [
    'Route via https://api.solana.com',
    'Fallback https://rpc.helius.xyz/?api-key=demo',
    'Mirror https://rpc.ankr.com/solana',
    'Public https://solana-rpc.publicnode.com',
    'sync\u041C\u0430innet', // Cyrillic uppercase M + Cyrillic a (camelCase split)
    'push\u039C\u03B1innet', // Greek uppercase M + alpha (camelCase split)
    'main\uDB40\uDD00net relay', // Variation Selector Supplement U+E0100
    'test\uDB40\uDDEFnet relay', // Variation Selector Supplement U+E01EF
  ];

  for (const marker of hardenedNonDevnetMarkers) {
    const badBuild = makeValidChainInput();
    badBuild.entries[0].payload.note = marker;
    assert.throws(
      () => buildAuditChain(badBuild),
      (err) => err instanceof AuditChainError && err.code === 'NON_DEVNET_NETWORK',
      `expected buildAuditChain NON_DEVNET_NETWORK for ${JSON.stringify(marker)}`,
    );

    const badVerify = cloneMutableChain(validChain);
    badVerify.entries[0].payload.note = marker;
    const rep = verifyAuditChain(badVerify);
    assert.equal(rep.ok, false);
    assert.ok(hasFinding(rep, 'NON_DEVNET_NETWORK'));
  }

  // Benign devnet Ankr URL in payload note must NOT trigger mainnet_rpc_host false positive
  const benignAnkrInput = makeValidChainInput();
  benignAnkrInput.entries[0].payload.note = 'Devnet mirror https://rpc.ankr.com/solana_devnet';
  assert.equal(verifyAuditChain(buildAuditChain(benignAnkrInput)).ok, true);

  // 3. Hardened zero-investment language evasion: uppercase homoglyph camelCase, new homoglyphs, NFKC ligatures/math, ZWSP, VSS, new phrases
  const hardenedFinancialEvasions = [
    'earn\u0420rofit', // Cyrillic uppercase P camelCase split
    'high\u0410PY', // Cyrillic uppercase A camelCase split
    'stake\u0391pr', // Greek uppercase Alpha camelCase split
    'pr\u0275\u0192it bonus', // barred o + florin f
    'yie\u056Cd tier', // Armenian l
    'p\u0580\u0585\u0192it\u03C2', // Armenian r/o + florin f + Greek final sigma
    'in\u057Eest now', // Armenian v
    'di\u03BDidend drop', // Greek nu -> v
    'pro\uFB01t share', // NFKC fi ligature
    '\uD835\uDC29\uD835\uDC2B\uD835\uDC28\uD835\uDC1F\uD835\uDC22\uD835\uDC2D', // NFKC math bold profit
    'r\u200be\u200bi\u200bn\u200bv\u200be\u200bs\u200bt', // ZWSP-split reinvest
    'c\uDB40\uDD00a\uDB40\uDD00p\uDB40\uDD00i\uDB40\uDD00t\uDB40\uDD00a\uDB40\uDD00l gains', // Variation Selector Supplement U+E0100
    '10% return on leaderboard score',
    'Earn interest every season',
    'USDC prize payout',
    'Ganancias garantizadas en temporada',
    'capital.gains',
  ];

  for (const phrase of hardenedFinancialEvasions) {
    const badBuild = makeValidChainInput();
    badBuild.entries[0].payload.note = phrase;
    assert.throws(
      () => buildAuditChain(badBuild),
      (err) => err instanceof AuditChainError && err.code === 'FINANCIAL_LANGUAGE_VIOLATION',
      `expected buildAuditChain FINANCIAL_LANGUAGE_VIOLATION for ${JSON.stringify(phrase)}`,
    );

    const badVerify = cloneMutableChain(validChain);
    badVerify.entries[0].payload.note = phrase;
    const rep = verifyAuditChain(badVerify);
    assert.equal(rep.ok, false);
    assert.equal(rep.verdict, 'FAIL');
    assert.ok(
      hasFinding(rep, 'FINANCIAL_LANGUAGE_VIOLATION'),
      `expected verifyAuditChain FINANCIAL_LANGUAGE_VIOLATION for ${JSON.stringify(phrase)}`,
    );
  }

  // Also reject obfuscated financial language inside genesisSeed
  const badSeedFin = makeValidChainInput();
  badSeedFin.genesisSeed = 'season-earn\u0420rofit-2027';
  assert.throws(
    () => buildAuditChain(badSeedFin),
    (err) => err instanceof AuditChainError && err.code === 'FINANCIAL_LANGUAGE_VIOLATION',
  );
});
