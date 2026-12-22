import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import assert from 'node:assert/strict';
import { Keypair, PublicKey, Transaction } from '@solana/web3.js';
import * as anchor from '@coral-xyz/anchor';
import { DevnetGuardrailError } from '@goalchain/sdk';

import { OracleService } from '../dist/OracleService.js';
import { KmsWallet } from '../dist/secureSigner.js';
import { getPriorityFeeEstimate, clearPriorityFeeCache } from '../dist/priorityFees.js';
import {
  BLOCK_ENGINE_URLS,
  PriorityTier,
  calculateJitoTip,
  fetchTipAccounts,
  submitBundle,
  buildVaultCrankBundle,
  executeVaultCrankBundle,
  waitForBundleConfirmation,
} from '../dist/jitoBundle.js';
import { computeVaultCrankSplit, clampShare, runVaultCrank } from '../dist/vault_crank.js';
import { ChainlinkProvider } from '../dist/scraper/providers/chainlink.js';
import { DriftProvider } from '../dist/scraper/providers/drift.js';
import {
  baseYieldForRarityName,
  tieredPotionBurnGch,
  calculateDynamicPackPrice,
  GCH_LAMPORTS,
} from '../dist/economy/rarityYield.js';
import { parseGitScoreOutput } from '../dist/contributor_epoch_hook.js';

test('OracleService boots offline on devnet using SDK IDL fallback and blocks mainnet RPCs', () => {
  const wallet = new anchor.Wallet(Keypair.generate());
  const service = new OracleService('https://api.devnet.solana.com', wallet);

  assert.equal(service.connection.rpcEndpoint, 'https://api.devnet.solana.com');
  assert.equal(service.program.programId.toBase58(), 'FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg');
  assert.ok(service.configPda instanceof PublicKey);

  // Mainnet RPC must be hard-blocked
  assert.throws(
    () => new OracleService('https://api.mainnet-beta.solana.com', wallet),
    DevnetGuardrailError,
  );
  assert.throws(
    () => new OracleService('https://mainnet.helius-rpc.com/?api-key=demo', wallet),
    DevnetGuardrailError,
  );
});

test('KmsWallet isolates raw payer keypair and delegates signing cleanly', async () => {
  const kp = Keypair.generate();
  let signedBytes = 0;
  const kms = new KmsWallet(kp.publicKey, async (msg) => {
    signedBytes = msg.length;
    return Buffer.alloc(64, 7);
  });

  assert.throws(() => kms.payer, /not accessible/i);

  const tx = new Transaction();
  tx.feePayer = kp.publicKey;
  tx.recentBlockhash = '11111111111111111111111111111111';
  const signed = await kms.signTransaction(tx);
  assert.ok(signedBytes > 0);
  assert.equal(signed.signatures.length, 1);
});

test('priorityFees does not mutate caller accountKeys and caches bounded estimates', async () => {
  clearPriorityFeeCache();
  const fakeConnection = {
    rpcEndpoint: 'https://api.devnet.solana.com',
    getRecentPrioritizationFees: async () => [
      { prioritizationFee: 12000 },
      { prioritizationFee: 25000 },
      { prioritizationFee: 40000 },
      { prioritizationFee: 50000 },
    ],
  };

  const keys = [
    Keypair.generate().publicKey.toBase58(),
    Keypair.generate().publicKey.toBase58(),
  ];
  const originalOrder = [...keys];

  const estimate1 = await getPriorityFeeEstimate(fakeConnection, keys);
  assert.deepEqual(keys, originalOrder, 'caller accountKeys array must not be mutated');
  assert.equal(estimate1, 50000);

  // Cached hit even if RPC method now throws
  const brokenConn = {
    rpcEndpoint: 'https://api.devnet.solana.com',
    getRecentPrioritizationFees: async () => {
      throw new Error('should not be called on cache hit');
    },
  };
  const estimate2 = await getPriorityFeeEstimate(brokenConn, [keys[1], keys[0]]);
  assert.equal(estimate2, 50000);
  clearPriorityFeeCache();
});

test('jitoBundle enforces devnet/testnet block engine URLs and computes priority tips accurately', async () => {
  assert.equal('mainnet' in BLOCK_ENGINE_URLS, false);
  assert.ok(BLOCK_ENGINE_URLS.devnet.includes('testnet.block-engine.jito.wtf'));

  assert.equal(calculateJitoTip(1_000_000, PriorityTier.ECONOMY), 0);
  assert.equal(calculateJitoTip(1_000_000, PriorityTier.STANDARD), 0);
  assert.equal(calculateJitoTip(2_000_000, PriorityTier.PRIORITY), 1);
  assert.equal(calculateJitoTip(1_000_000, PriorityTier.URGENT), 1000); // floor 1000 lamports

  await assert.rejects(
    () => fetchTipAccounts('https://mainnet.block-engine.jito.wtf'),
    DevnetGuardrailError,
  );
  await assert.rejects(
    () => submitBundle('https://ny.block-engine.jito.wtf', []),
    DevnetGuardrailError,
  );
});

test('vault_crank split computation validates share invariants and thresholds', () => {
  assert.equal(clampShare(1.5), 1);
  assert.equal(clampShare(-0.2), 0);
  assert.equal(clampShare(Number.NaN), 0);

  const plan = computeVaultCrankSplit({
    principalSol: 5000,
    currentSol: 5010,
    minExcessSol: 0.1,
    buybackShare: 0.6,
    jackpotShare: 0.1,
    reinvestShare: 0.3,
    solPriceUsd: 180,
    gchPriceUsd: 0.01,
  });
  assert.equal(plan.shouldExecute, true);
  assert.equal(plan.excessSol, 10);
  assert.equal(plan.buybackSol, 6);
  assert.equal(plan.jackpotSol, 1);
  assert.equal(plan.reinvestSol, 3);
  assert.equal(plan.estimatedGchBurned, 108000);

  const noop = computeVaultCrankSplit({
    principalSol: 5000,
    currentSol: 5000.05,
    minExcessSol: 0.1,
    buybackShare: 0.6,
    jackpotShare: 0.1,
    reinvestShare: 0.3,
    solPriceUsd: 180,
    gchPriceUsd: 0.01,
  });
  assert.equal(noop.shouldExecute, false);

  assert.throws(
    () =>
      computeVaultCrankSplit({
        principalSol: 100,
        currentSol: 110,
        minExcessSol: 0.1,
        buybackShare: 0.5,
        jackpotShare: 0.5,
        reinvestShare: 0.5,
        solPriceUsd: 180,
        gchPriceUsd: 0.01,
      }),
    /Invalid share split/,
  );
});

test('ChainlinkProvider and DriftProvider default to devnet and reject mainnet RPC overrides', () => {
  const baseConfig = {
    pollIntervalMs: 30_000,
    fixturePollIntervalMs: 60_000,
    maxRetries: 2,
    retryBaseDelayMs: 100,
  };

  assert.doesNotThrow(() => new ChainlinkProvider(baseConfig));
  assert.doesNotThrow(() => new DriftProvider(baseConfig));

  assert.throws(
    () => new ChainlinkProvider({ ...baseConfig, chainlinkRpcUrl: 'https://api.mainnet-beta.solana.com' }),
    DevnetGuardrailError,
  );
  assert.throws(
    () => new DriftProvider({ ...baseConfig, driftRpcUrl: 'https://mainnet.helius-rpc.com/?api-key=x' }),
    DevnetGuardrailError,
  );
});

test('rarityYield matches canonical economy constants and computes potion burn / pack price', () => {
  assert.equal(baseYieldForRarityName('rare'), 50 * GCH_LAMPORTS);
  assert.equal(baseYieldForRarityName('epic'), 250 * GCH_LAMPORTS);
  assert.equal(baseYieldForRarityName('legendary'), 1000 * GCH_LAMPORTS);
  assert.equal(baseYieldForRarityName('mythic'), 5000 * GCH_LAMPORTS);
  assert.equal(baseYieldForRarityName('unknown'), 100 * GCH_LAMPORTS);

  assert.equal(tieredPotionBurnGch(50 * GCH_LAMPORTS), 25); // minimum floor
  assert.equal(tieredPotionBurnGch(5000 * GCH_LAMPORTS), 250);
  assert.equal(calculateDynamicPackPrice([{ rarity: 'mythic' }], 0.05), 250);
  assert.equal(calculateDynamicPackPrice([]), 100);
});

test('parseGitScoreOutput deterministically aggregates contributor commit scores', () => {
  const sample = [
    '@@@Alice@Example.com',
    '10\t4\tsrc/a.ts',
    '-\t-\tassets/logo.png',
    '@@@bob@example.com',
    '5\t2\tsrc/b.ts',
    '@@@alice@example.com',
    '2\t0\tsrc/c.ts',
  ].join('\n');

  const scores = parseGitScoreOutput(sample);
  // Alice: 2 commits (40) + 10 + floor(4/2)=2 + 2 = 54
  assert.equal(scores['alice@example.com'], 54);
  // Bob: 1 commit (20) + 5 + floor(2/2)=1 = 26
  assert.equal(scores['bob@example.com'], 26);
});

test('Regression: contributor_epoch_hook uses IDL account builderContributorEpoch (not undefined builderEpoch)', () => {
  const wallet = new anchor.Wallet(Keypair.generate());
  const service = new OracleService('https://api.devnet.solana.com', wallet);
  assert.equal(typeof service.program.account.builderContributorEpoch?.fetchNullable, 'function');
  assert.equal(service.program.account.builderEpoch, undefined);

  const testDir = path.dirname(fileURLToPath(import.meta.url));
  const hookSrc = fs.readFileSync(path.resolve(testDir, '../src/contributor_epoch_hook.ts'), 'utf8');
  assert.ok(hookSrc.includes('builderContributorEpoch.fetchNullable'));
  assert.ok(!hookSrc.includes('.builderEpoch.fetch'));
});

test('Adversarial oracle guardrails: jitoBundle, priorityFees, and vault_crank reject mainnet Connections and spoofed hosts', async () => {
  const mainnetConn = { rpcEndpoint: 'https://api.mainnet-beta.solana.com' };
  const heliusMainnetConn = { rpcEndpoint: 'https://rpc.helius.xyz/?api-key=demo' };
  const payer = Keypair.generate();

  // priorityFees blocks mainnet connections (including Helius mainnet without "mainnet" substring)
  clearPriorityFeeCache();
  await assert.rejects(
    () => getPriorityFeeEstimate(mainnetConn, [payer.publicKey.toBase58()]),
    DevnetGuardrailError,
  );
  await assert.rejects(
    () => getPriorityFeeEstimate(heliusMainnetConn, [payer.publicKey.toBase58()]),
    DevnetGuardrailError,
  );

  // jitoBundle blocks mainnet Connection before building/signing/polling any transaction
  await assert.rejects(
    () =>
      buildVaultCrankBundle({
        connection: mainnetConn,
        payer,
        stakingIx: null,
        buybackTx: null,
        burnTx: null,
        basePriorityFeeMicroLamports: 10000,
        priorityTier: PriorityTier.STANDARD,
        tipAccounts: [],
      }),
    DevnetGuardrailError,
  );
  await assert.rejects(
    () => executeVaultCrankBundle(heliusMainnetConn, payer, null, null, null),
    DevnetGuardrailError,
  );
  await assert.rejects(
    () => waitForBundleConfirmation(mainnetConn, 'bundle-1', BLOCK_ENGINE_URLS.devnet),
    DevnetGuardrailError,
  );
  await assert.rejects(
    () => fetchTipAccounts('https://ny.block-engine.jito.wtf.'),
    DevnetGuardrailError,
  );
  await assert.rejects(
    () => submitBundle('https://eviltestnet.com', []),
    DevnetGuardrailError,
  );

  // calculateJitoTip handles NaN/negative inputs safely
  assert.equal(calculateJitoTip(Number.NaN, PriorityTier.PRIORITY), 0);
  assert.equal(calculateJitoTip(-500, PriorityTier.URGENT), 1000);

  // vault_crank rejects mainnet RPC_URL upfront even in dry-run mode
  const prevRpc = process.env.RPC_URL;
  const prevExec = process.env.VAULT_CRANK_EXECUTE;
  try {
    process.env.VAULT_CRANK_EXECUTE = '0';
    process.env.RPC_URL = 'https://rpc.helius.xyz/?api-key=demo';
    await assert.rejects(() => runVaultCrank(), DevnetGuardrailError);
  } finally {
    if (prevRpc === undefined) delete process.env.RPC_URL;
    else process.env.RPC_URL = prevRpc;
    if (prevExec === undefined) delete process.env.VAULT_CRANK_EXECUTE;
    else process.env.VAULT_CRANK_EXECUTE = prevExec;
  }
});
