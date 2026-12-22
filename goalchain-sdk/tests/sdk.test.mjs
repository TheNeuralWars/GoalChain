import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import { Keypair, PublicKey } from '@solana/web3.js';
import {
  PROGRAM_ID,
  SEEDS,
  idl,
  DevnetGuardrailError,
  ValidationError,
  RequestTimeoutError,
  SOLANA_GENESIS_HASHES,
  assertDevnetCluster,
  assertSandboxGenesisHash,
  verifyDevnetConnection,
  validateDevnetRpcUrl,
  validateDevnetBlockEngineUrl,
  validatePublicKey,
  isMainnetEndpoint,
  isLoopbackUrl,
  buildDevnetExplorerUrl,
  resolveGoalchainEnv,
  getConnection,
  resetConnectionForTesting,
  isRetryableError,
  computeBackoffDelay,
  retryWithBackoff,
  fetchWithTimeout,
  fetchWithTimeoutAndRetry,
  createFetchWithDefaultTimeout,
  REPLAY_PROOF_VERSION,
  REPLAY_PROOF_DOMAIN,
  MAX_REPORTED_ROOT_PREVIEW,
  DEFAULT_REPLAY_CONFIG,
  normalizeReplaySeed,
  normalizeReplayConfig,
  resolveEffectiveReplayConfig,
  deriveReplayScore,
  resolveCanonicalEventTick,
  formatCanonicalEventLine,
  buildCanonicalEventTranscript,
  hexToBytes32,
  isValidReplayRoot,
  constantTimeEqualHex,
  sha256Hex,
  computeReplayRoot,
  createReplayProofCommitment,
  verifyReplayProof,
  SESSION_SEED,
  DEVNET_SANDBOX_HUD_BADGE,
  MIN_SESSION_TTL_SECONDS,
  MAX_SESSION_TTL_SECONDS,
  SESSION_ACTION_BITS,
  ALLOWED_GAMEPLAY_MASK,
  SessionKeyError,
  SessionNonceTracker,
  assertValidGameplayMask,
  assertValidSingleActionBit,
  assertValidSessionTtl,
  decodeActionMask,
  deriveSessionGrantPda,
  createSessionGrant,
  signSessionGrant,
  verifySessionGrantSignature,
  validateSessionGrant,
  canExecuteAction,
  isSessionExpired,
  getSessionRemainingTtlSeconds,
  revokeSessionGrant,
  createActionEnvelope,
  signActionEnvelope,
  verifyActionEnvelope,
  constantTimeEqualStrings,
} from '../dist/index.js';

test('SDK exports valid PROGRAM_ID, SEEDS, and IDL aligned to devnet program', () => {
  assert.equal(PROGRAM_ID.toBase58(), 'FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg');
  assert.equal(SEEDS.CONFIG, 'config');
  assert.equal(SEEDS.LIVE_STATE, 'live_state');
  assert.equal(idl.address, PROGRAM_ID.toBase58());
  assert.ok(Array.isArray(idl.instructions) && idl.instructions.length > 0);
});

test('assertDevnetCluster permits devnet and localnet and blocks mainnet/testnet/unknown', () => {
  assert.equal(assertDevnetCluster(undefined), 'devnet');
  assert.equal(assertDevnetCluster(''), 'devnet');
  assert.equal(assertDevnetCluster('devnet'), 'devnet');
  assert.equal(assertDevnetCluster('  DEVNET '), 'devnet');
  assert.equal(assertDevnetCluster('localnet'), 'localnet');

  for (const disallowed of ['mainnet', 'mainnet-beta', 'MAINNET', 'testnet', 'prod']) {
    assert.throws(
      () => assertDevnetCluster(disallowed),
      (err) => err instanceof DevnetGuardrailError && err.code === 'DEVNET_GUARDRAIL_VIOLATION',
      `expected ${disallowed} to be blocked`,
    );
  }
});

test('validateDevnetRpcUrl allows devnet & loopback and blocks mainnet, http remote, credentials, and bad protocols', () => {
  assert.equal(
    validateDevnetRpcUrl('https://api.devnet.solana.com'),
    'https://api.devnet.solana.com',
  );
  assert.equal(
    validateDevnetRpcUrl('https://devnet.helius-rpc.com/?api-key=demo'),
    'https://devnet.helius-rpc.com/?api-key=demo',
  );
  assert.equal(validateDevnetRpcUrl('http://127.0.0.1:8899'), 'http://127.0.0.1:8899');
  assert.equal(validateDevnetRpcUrl('http://localhost:8899'), 'http://localhost:8899');

  // Must accurately distinguish Helius devnet vs Helius mainnet (fixing vault_crank bug)
  assert.equal(isMainnetEndpoint('https://devnet.helius-rpc.com/?api-key=demo'), false);
  assert.equal(isMainnetEndpoint('https://mainnet.helius-rpc.com/?api-key=demo'), true);
  assert.equal(isMainnetEndpoint('https://api.mainnet-beta.solana.com'), true);
  assert.equal(isMainnetEndpoint('https://solana-mainnet.g.alchemy.com/v2/demo'), true);
  assert.equal(isLoopbackUrl('http://127.0.0.1:8899'), true);
  assert.equal(isLoopbackUrl('https://api.devnet.solana.com'), false);

  const blockedUrls = [
    '',
    'not-a-url',
    'file:///etc/passwd',
    'javascript:alert(1)',
    'http://api.devnet.solana.com', // non-HTTPS remote
    'https://user:pass@api.devnet.solana.com', // embedded credentials
    'https://api.mainnet-beta.solana.com',
    'https://mainnet.helius-rpc.com/?api-key=demo',
    'https://rpc.example.com/solana-mainnet',
    'https://rpc.example.com/?cluster=mainnet-beta',
  ];

  for (const url of blockedUrls) {
    assert.throws(
      () => validateDevnetRpcUrl(url),
      DevnetGuardrailError,
      `expected RPC URL "${url}" to be rejected`,
    );
  }
});

test('validateDevnetBlockEngineUrl allows testnet/devnet/loopback and blocks mainnet block engines', () => {
  assert.equal(
    validateDevnetBlockEngineUrl('https://testnet.block-engine.jito.wtf'),
    'https://testnet.block-engine.jito.wtf',
  );
  assert.equal(validateDevnetBlockEngineUrl('http://127.0.0.1:8899'), 'http://127.0.0.1:8899');

  assert.throws(
    () => validateDevnetBlockEngineUrl('https://mainnet.block-engine.jito.wtf'),
    DevnetGuardrailError,
  );
  assert.throws(
    () => validateDevnetBlockEngineUrl('https://ny.block-engine.jito.wtf'),
    DevnetGuardrailError,
  );
});

test('validatePublicKey accepts valid Solana pubkeys and rejects malformed inputs', () => {
  const pk = validatePublicKey('FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg', 'programId');
  assert.equal(pk.toBase58(), 'FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg');

  for (const bad of ['', null, 123, 'short', '0OIl' + '1'.repeat(40), 'not-base58!']) {
    assert.throws(
      () => validatePublicKey(bad, 'wallet'),
      (err) => err instanceof ValidationError && err.field === 'wallet',
    );
  }
});

test('buildDevnetExplorerUrl always produces devnet or custom localnet URLs (never mainnet)', () => {
  assert.equal(
    buildDevnetExplorerUrl('tx', '5abc', 'https://api.devnet.solana.com'),
    'https://explorer.solana.com/tx/5abc?cluster=devnet',
  );
  // Custom devnet RPC without substring "devnet" must still default to devnet, NOT mainnet
  assert.equal(
    buildDevnetExplorerUrl('address', 'FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg', 'https://rpc.example.com'),
    'https://explorer.solana.com/address/FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg?cluster=devnet',
  );
  const localUrl = buildDevnetExplorerUrl('tx', '5abc', 'http://127.0.0.1:8899');
  assert.ok(localUrl.includes('cluster=custom'));
  assert.ok(!localUrl.includes('mainnet'));
});

test('resolveGoalchainEnv resolves dynamically and enforces devnet guardrails', () => {
  const devEnv = resolveGoalchainEnv({});
  assert.equal(devEnv.cluster, 'devnet');
  assert.equal(devEnv.rpcUrl, 'https://api.devnet.solana.com');

  const localEnv = resolveGoalchainEnv({ GOALCHAIN_CLUSTER: 'localnet' });
  assert.equal(localEnv.cluster, 'localnet');
  assert.equal(localEnv.rpcUrl, 'http://127.0.0.1:8899');

  assert.throws(
    () => resolveGoalchainEnv({ GOALCHAIN_CLUSTER: 'mainnet' }),
    DevnetGuardrailError,
  );
  assert.throws(
    () => resolveGoalchainEnv({ RPC_URL: 'https://api.mainnet-beta.solana.com' }),
    DevnetGuardrailError,
  );

  resetConnectionForTesting();
  const c1 = getConnection('confirmed', 'https://api.devnet.solana.com');
  const c2 = getConnection('confirmed', 'https://api.devnet.solana.com');
  const c3 = getConnection('finalized', 'https://api.devnet.solana.com');
  assert.strictEqual(c1, c2);
  assert.notStrictEqual(c1, c3);
  assert.throws(
    () => getConnection('confirmed', 'https://api.mainnet-beta.solana.com'),
    DevnetGuardrailError,
  );
  resetConnectionForTesting();
});

test('isRetryableError respects custom retryableStatusCodes and distinguishes TimeoutError vs AbortError', () => {
  assert.equal(isRetryableError({ status: 429 }), true);
  assert.equal(isRetryableError({ status: 400 }), false);
  assert.equal(isRetryableError({ status: 418 }, [418]), true);
  assert.equal(isRetryableError({ status: 429 }, [503]), false);
  assert.equal(isRetryableError(new RequestTimeoutError(1000)), true);
  assert.equal(isRetryableError(new DOMException('cancelled', 'AbortError')), false);
  assert.equal(isRetryableError({ code: 'ECONNRESET' }), true);
  assert.equal(isRetryableError({ cause: { code: 'ETIMEDOUT' } }), true);
});

test('retryWithBackoff retries custom status codes with fast bounded backoff and skips non-retryable errors', async () => {
  let attempts = 0;
  const retries = [];
  const result = await retryWithBackoff(
    async () => {
      attempts++;
      if (attempts < 3) {
        const err = new Error('custom transient');
        err.status = 425;
        throw err;
      }
      return 'ok';
    },
    {
      maxRetries: 3,
      baseDelayMs: 5,
      maxDelayMs: 25,
      retryableStatusCodes: [425],
      onRetry: (attempt) => retries.push(attempt),
    },
  );
  assert.equal(result, 'ok');
  assert.equal(attempts, 3);
  assert.deepEqual(retries, [1, 2]);

  // Non-retryable error fails on first attempt without sleeping
  let nonRetryAttempts = 0;
  await assert.rejects(
    () =>
      retryWithBackoff(
        async () => {
          nonRetryAttempts++;
          const err = new Error('bad request');
          err.status = 400;
          throw err;
        },
        { maxRetries: 3, baseDelayMs: 5 },
      ),
    /bad request/,
  );
  assert.equal(nonRetryAttempts, 1);
});

test('fetchWithTimeout throws RequestTimeoutError on timeout and AbortError on external signal without leaking listeners', async () => {
  const originalFetch = globalThis.fetch;
  try {
    globalThis.fetch = (_url, init) =>
      new Promise((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          reject(init.signal.reason ?? new DOMException('Aborted', 'AbortError'));
        });
      });

    // Timeout case -> RequestTimeoutError (retryable)
    await assert.rejects(
      () => fetchWithTimeout('https://api.devnet.solana.com', { timeoutMs: 25 }),
      (err) => err instanceof RequestTimeoutError && err.code === 'ETIMEDOUT' && isRetryableError(err),
    );

    // Pre-aborted external signal -> AbortError (non-retryable)
    const preAborted = new AbortController();
    preAborted.abort();
    await assert.rejects(
      () => fetchWithTimeout('https://api.devnet.solana.com', { timeoutMs: 500, signal: preAborted.signal }),
      (err) => err.name === 'AbortError' && !isRetryableError(err),
    );

    // Invalid timeoutMs rejected immediately
    await assert.rejects(
      () => fetchWithTimeout('https://api.devnet.solana.com', { timeoutMs: 0 }),
      RangeError,
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('fetchWithTimeoutAndRetry actually retries HTTP 429/503 responses and succeeds on recovery', async () => {
  const originalFetch = globalThis.fetch;
  let calls = 0;
  try {
    globalThis.fetch = async () => {
      calls++;
      if (calls === 1) return new Response('rate limited', { status: 429 });
      if (calls === 2) return new Response('unavailable', { status: 503 });
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    };

    const res = await fetchWithTimeoutAndRetry(
      'https://api.devnet.solana.com',
      { timeoutMs: 1000 },
      { maxRetries: 3, baseDelayMs: 5, maxDelayMs: 20 },
    );
    assert.equal(res.status, 200);
    assert.equal(calls, 3);

    // Exhausted retries returns final retryable Response instead of losing status
    calls = 0;
    globalThis.fetch = async () => {
      calls++;
      return new Response('still 503', { status: 503 });
    };
    const exhausted = await fetchWithTimeoutAndRetry(
      'https://api.devnet.solana.com',
      { timeoutMs: 1000 },
      { maxRetries: 2, baseDelayMs: 5, maxDelayMs: 15 },
    );
    assert.equal(exhausted.status, 503);
    assert.equal(calls, 3);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('Adversarial guardrail bypasses: uppercase, trailing dots/slashes, custom mainnet RPCs, IPv4/IPv6, userinfo@, percent-encoding, wss://', () => {
  // Legitimate devnet & localnet variants must remain allowed
  const allowedUrls = [
    'https://api.devnet.solana.com',
    'HTTPS://API.DEVNET.SOLANA.COM/',
    'https://devnet.helius-rpc.com/?api-key=demo',
    'https://rpc-devnet.helius.xyz/?api-key=demo',
    'https://my-node.solana-devnet.quiknode.pro/abc123/',
    'https://solana-devnet.g.alchemy.com/v2/demo',
    'https://rpc.ankr.com/solana_devnet',
    'https://devnet-rpc.shyft.to/?api_key=demo',
    'http://127.0.0.1:8899',
    'http://localhost:8899/',
    'HTTP://LOCALHOST.:8899/',
    'http://[::1]:8899',
    'http://[::ffff:127.0.0.1]:8899',
  ];
  for (const url of allowedUrls) {
    assert.doesNotThrow(
      () => validateDevnetRpcUrl(url),
      `expected legitimate sandbox URL "${url}" to be allowed`,
    );
    assert.equal(isMainnetEndpoint(url), false, `expected isMainnetEndpoint("${url}") === false`);
  }

  // Adversarial bypass payloads must ALL be blocked
  const blockedUrls = [
    '',
    '   ',
    '\t\n',
    'HTTPS://API.MAINNET-BETA.SOLANA.COM/',
    'https://api.mainnet-beta.solana.com.',
    'https://api.mainnet.solana.com',
    'https://api.solana.com',
    'https://api.metaplex.solana.com',
    'https://ny.block-engine.jito.wtf.',
    'https://slc.block-engine.jito.wtf',
    'https://london.block-engine.jito.wtf',
    'https://block-engine.jito.wtf',
    'https://rpc.helius.xyz/?api-key=demo',
    'https://helius-rpc.com/?api-key=demo',
    'https://mainnet.helius-rpc.com/?api-key=demo',
    'https://my-node.quiknode.pro/secret-token/',
    'https://my-node.solana-mainnet.quiknode.pro/secret-token/',
    'https://solana.g.alchemy.com/v2/demo',
    'https://solana-mainnet.g.alchemy.com/v2/demo',
    'https://rpc.ankr.com/solana',
    'https://rpc.ankr.com/solana/my-key',
    'https://rpc.shyft.to/?api_key=demo',
    'https://solana-api.projectserum.com',
    'https://solana-rpc.publicnode.com',
    'https://solana.public-rpc.com',
    'https://solana.llamarpc.com',
    'https://ssc-dao.genesysgo.net',
    'https://free.rpcpool.com',
    'https://rpc.triton.one',
    'https://solana.drpc.org',
    // Percent-encoded and hash bypasses
    'https://rpc.example.com/%6d%61%69%6e%6e%65%74',
    'https://rpc.example.com/%256d%2561%2569%256e%256e%2565%2574',
    'https://rpc.example.com/?cluster=%6d%61%69%6e%6e%65%74-beta',
    'https://rpc.example.com/#mainnet-beta',
    // Raw IPv4 / IPv6 remote addresses
    'https://139.178.65.155/',
    'https://2343715227/',
    'https://0x8bb2419b/',
    'https://[2606:4700::1]/',
    'http://0.0.0.0:8899',
    // Userinfo / authority @ / backslash / control-char parser differentials
    'https://@api.devnet.solana.com',
    'https://:@api.devnet.solana.com',
    'https://devnet.solana.com@api.mainnet-beta.solana.com',
    'https://api.devnet.solana.com\\@api.mainnet-beta.solana.com',
    'https://api.dev\nnet.solana.com',
    'https://api.dev\rnet.solana.com',
    // WebSocket URLs blocked by default
    'wss://api.mainnet-beta.solana.com',
    'wss://api.devnet.solana.com',
    'ws://127.0.0.1:8900',
  ];

  for (const url of blockedUrls) {
    assert.throws(
      () => validateDevnetRpcUrl(url),
      DevnetGuardrailError,
      `expected adversarial URL "${JSON.stringify(url)}" to be rejected`,
    );
  }

  // WebSocket opt-in allows devnet wss:// & loopback ws:// while still blocking ALL mainnet wss://
  assert.equal(
    validateDevnetRpcUrl('wss://api.devnet.solana.com', { allowWebSocket: true }),
    'wss://api.devnet.solana.com',
  );
  assert.equal(
    validateDevnetRpcUrl('ws://127.0.0.1:8900', { allowWebSocket: true }),
    'ws://127.0.0.1:8900',
  );
  for (const badWs of [
    'ws://api.devnet.solana.com',
    'wss://api.mainnet-beta.solana.com',
    'wss://rpc.helius.xyz/?api-key=demo',
    'wss://mainnet.helius-rpc.com/?api-key=demo',
  ]) {
    assert.throws(
      () => validateDevnetRpcUrl(badWs, { allowWebSocket: true }),
      DevnetGuardrailError,
      `expected WS URL "${badWs}" to be rejected`,
    );
  }

  // Block engine label spoofing & trailing dots
  assert.equal(
    validateDevnetBlockEngineUrl('https://ny.testnet.block-engine.jito.wtf/'),
    'https://ny.testnet.block-engine.jito.wtf/',
  );
  for (const badEngine of [
    'https://eviltestnet.com',
    'https://not-testnet.block-engine.jito.wtf',
    'https://ny.block-engine.jito.wtf.',
    'https://slc.block-engine.jito.wtf',
  ]) {
    assert.throws(() => validateDevnetBlockEngineUrl(badEngine), DevnetGuardrailError);
  }

  // isLoopbackUrl must reject non-HTTP(S)/WS(S) protocols and credentials
  assert.equal(isLoopbackUrl('ftp://127.0.0.1/file'), false);
  assert.equal(isLoopbackUrl('http://user:pass@127.0.0.1:8899'), false);
  assert.equal(isLoopbackUrl('http://[::1]:8899'), true);

  // Explicit empty string override to getConnection must fail closed (never silently fallback)
  resetConnectionForTesting();
  assert.throws(() => getConnection('confirmed', ''), DevnetGuardrailError);
  assert.throws(() => getConnection('confirmed', '   '), DevnetGuardrailError);
  resetConnectionForTesting();
});

test('Retry edge cases: NaN/negative/zero/overflow delays, circular cause graph, AbortSignal during backoff', async () => {
  // computeBackoffDelay invariants under adversarial inputs
  assert.equal(computeBackoffDelay(0, 0, 0), 0);
  assert.equal(computeBackoffDelay(2000, 0, 1000), 0); // avoids 0 * Infinity = NaN
  assert.equal(computeBackoffDelay(0, -100, -50), 0);
  assert.ok(Number.isFinite(computeBackoffDelay(0, Number.NaN, 10)));
  assert.ok(computeBackoffDelay(0, Number.NaN, 10) <= 10);
  assert.ok(computeBackoffDelay(500, 1000, 5000) <= 5000);
  assert.ok(computeBackoffDelay(0, 500, 50) <= 50); // honors explicit maxDelayMs ceiling
  assert.ok(computeBackoffDelay(0, Number.POSITIVE_INFINITY, Number.POSITIVE_INFINITY) <= 2_147_483_647);

  // maxRetries: NaN still runs attempt 0 and rethrows the real error (never throws undefined)
  let nanAttempts = 0;
  await assert.rejects(
    () =>
      retryWithBackoff(
        async () => {
          nanAttempts++;
          const err = new Error('transient-503');
          err.status = 503;
          throw err;
        },
        { maxRetries: Number.NaN, baseDelayMs: Number.NaN, maxDelayMs: Number.NaN },
      ),
    /transient-503/,
  );
  assert.equal(nanAttempts, 1);

  // Zero and negative delays retry cleanly without NaN or stall
  let zeroDelayCalls = 0;
  const zeroRes = await retryWithBackoff(
    async () => {
      zeroDelayCalls++;
      if (zeroDelayCalls < 3) {
        const err = new Error('retry-me');
        err.status = 503;
        throw err;
      }
      return 'recovered';
    },
    { maxRetries: 3, baseDelayMs: -50, maxDelayMs: 0 },
  );
  assert.equal(zeroRes, 'recovered');
  assert.equal(zeroDelayCalls, 3);

  // Circular error.cause graph must not overflow call stack
  const errA = new Error('a');
  const errB = new Error('b');
  errA.cause = errB;
  errB.cause = errA;
  assert.equal(isRetryableError(errA), false);

  // Timeout overflow & createFetchWithDefaultTimeout validation
  await assert.rejects(
    () => fetchWithTimeout('https://api.devnet.solana.com', { timeoutMs: 3_000_000_000 }),
    RangeError,
  );
  assert.throws(() => createFetchWithDefaultTimeout(Number.NaN), RangeError);
  assert.throws(() => createFetchWithDefaultTimeout(-5), RangeError);
  assert.throws(() => createFetchWithDefaultTimeout(3_000_000_000), RangeError);

  // AbortSignal cancels during backoff sleep immediately (without waiting 10s)
  const originalFetch = globalThis.fetch;
  try {
    let calls = 0;
    globalThis.fetch = async () => {
      calls++;
      return new Response('rate limited', { status: 429 });
    };
    const ac = new AbortController();
    const start = Date.now();
    setTimeout(() => ac.abort(new DOMException('caller cancelled', 'AbortError')), 25);
    await assert.rejects(
      () =>
        fetchWithTimeoutAndRetry(
          'https://api.devnet.solana.com',
          { timeoutMs: 1000, signal: ac.signal },
          { maxRetries: 3, baseDelayMs: 10_000, maxDelayMs: 10_000 },
        ),
      (err) => err.name === 'AbortError',
    );
    assert.ok(Date.now() - start < 1000, 'backoff sleep must abort promptly on signal');
    assert.equal(calls, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('Opus+Neon hardening: Unicode invisibles, punycode homoglyphs, non-string clusters, and runtime genesis-hash proof', async () => {
  // 1. Invisible Unicode format chars and C1 controls rejected everywhere
  for (const invisibleUrl of [
    'https://api.dev\u200Bnet.solana.com',
    'https://api.dev\u00ADnet.solana.com',
    'https://api.\u202Edevnet.solana.com',
    'https://\uFEFFapi.devnet.solana.com',
    'https://api.dev\u0085net.solana.com',
    'http://127.0.0.1\u200B:8899',
  ]) {
    assert.throws(
      () => validateDevnetRpcUrl(invisibleUrl),
      DevnetGuardrailError,
      `expected invisible-char URL ${JSON.stringify(invisibleUrl)} to be rejected`,
    );
    assert.equal(isLoopbackUrl(invisibleUrl), false);
  }

  // 2. Punycode / IDN homoglyph hosts rejected (even if A-label contains -devnet-)
  for (const idnUrl of [
    'https://devn\u0435t.helius-rpc.com/?api-key=demo', // Cyrillic 'е'
    'https://xn--devnet--abc.helius-rpc.com/?api-key=demo',
    'https://xn--bcher-kva.example/',
  ]) {
    assert.throws(
      () => validateDevnetRpcUrl(idnUrl),
      DevnetGuardrailError,
      `expected IDN/punycode URL ${JSON.stringify(idnUrl)} to be rejected`,
    );
  }
  assert.equal(isMainnetEndpoint('https://devn\u0435t.helius-rpc.com/?api-key=demo'), true);
  assert.equal(isMainnetEndpoint('https://xn--devnet--abc.helius-rpc.com/?api-key=demo'), true);

  // 3. Untyped non-string cluster values throw DevnetGuardrailError (never TypeError)
  for (const badCluster of [123, true, {}, ['devnet']]) {
    assert.throws(
      () => assertDevnetCluster(badCluster),
      (err) => err instanceof DevnetGuardrailError && err.code === 'DEVNET_GUARDRAIL_VIOLATION',
    );
  }

  // 4. assertSandboxGenesisHash & SOLANA_GENESIS_HASHES
  assert.equal(Object.isFrozen(SOLANA_GENESIS_HASHES), true);
  assert.equal(
    assertSandboxGenesisHash(SOLANA_GENESIS_HASHES.devnet, 'https://rpc.neutral-proxy.example'),
    'devnet',
  );
  assert.equal(
    assertSandboxGenesisHash(SOLANA_GENESIS_HASHES.testnet, 'https://rpc.neutral-proxy.example'),
    'testnet',
  );
  // Random local validator genesis accepted ONLY for loopback
  const localRandomGenesis = '9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin';
  assert.equal(
    assertSandboxGenesisHash(localRandomGenesis, 'http://127.0.0.1:8899'),
    'localnet',
  );
  // Mainnet genesis ALWAYS blocked — even behind loopback SSH tunnel!
  assert.throws(
    () => assertSandboxGenesisHash(SOLANA_GENESIS_HASHES.mainnetBeta, 'http://127.0.0.1:8899'),
    DevnetGuardrailError,
  );
  assert.throws(
    () => assertSandboxGenesisHash(SOLANA_GENESIS_HASHES.mainnetBeta, 'https://rpc.neutral-proxy.example'),
    DevnetGuardrailError,
  );
  // Unknown genesis blocked for remote URLs; malformed/missing genesis always blocked
  assert.throws(
    () => assertSandboxGenesisHash(localRandomGenesis, 'https://rpc.neutral-proxy.example'),
    DevnetGuardrailError,
  );
  for (const malformed of [null, undefined, '', 'short', '0OIl' + '1'.repeat(35)]) {
    assert.throws(
      () => assertSandboxGenesisHash(malformed, 'http://127.0.0.1:8899'),
      DevnetGuardrailError,
    );
  }

  // 5. verifyDevnetConnection
  assert.equal(
    await verifyDevnetConnection({
      rpcEndpoint: 'https://rpc.neutral-proxy.example',
      getGenesisHash: async () => SOLANA_GENESIS_HASHES.devnet,
    }),
    'devnet',
  );
  await assert.rejects(
    () =>
      verifyDevnetConnection({
        rpcEndpoint: 'https://rpc.neutral-proxy.example',
        getGenesisHash: async () => SOLANA_GENESIS_HASHES.mainnetBeta,
      }),
    DevnetGuardrailError,
  );
  let calledOnMainnetUrl = false;
  await assert.rejects(
    () =>
      verifyDevnetConnection({
        rpcEndpoint: 'https://api.mainnet-beta.solana.com',
        getGenesisHash: async () => {
          calledOnMainnetUrl = true;
          return SOLANA_GENESIS_HASHES.devnet;
        },
      }),
    DevnetGuardrailError,
  );
  assert.equal(calledOnMainnetUrl, false, 'URL check must reject before dialing getGenesisHash');
  await assert.rejects(() => verifyDevnetConnection(null), DevnetGuardrailError);
});

test('Opus+Neon retry hardening: untyped status codes, throwing shouldRetry/onRetry hooks, and body.cancel() errors', async () => {
  // String "429" must NOT coerce into substring matching (e.g. status 42 or 4)
  assert.equal(isRetryableError({ status: 42 }, '429'), false);
  assert.equal(isRetryableError({ status: 429 }, '429'), true); // falls back to defaults
  assert.equal(isRetryableError({ status: 429 }, []), false); // explicit empty disables HTTP status retry
  assert.equal(isRetryableError({ status: 99 }, [99, 600, Number.NaN, '503']), false);

  // Throwing shouldRetry must surface the ORIGINAL error, never mask it
  await assert.rejects(
    () =>
      retryWithBackoff(
        async () => {
          throw new Error('original-root-cause');
        },
        {
          maxRetries: 3,
          baseDelayMs: 1,
          shouldRetry: () => {
            throw new Error('predicate-bug');
          },
        },
      ),
    /original-root-cause/,
  );

  // Throwing onRetry observability hook must NOT abort the retry loop
  let attempts = 0;
  const recovered = await retryWithBackoff(
    async () => {
      attempts++;
      if (attempts < 3) {
        const err = new Error('transient');
        err.status = 503;
        throw err;
      }
      return 'ok-after-hook-throw';
    },
    {
      maxRetries: 3,
      baseDelayMs: 1,
      maxDelayMs: 5,
      onRetry: () => {
        throw new Error('logger-crash');
      },
    },
  );
  assert.equal(recovered, 'ok-after-hook-throw');
  assert.equal(attempts, 3);

  // Throwing response.body.cancel() during retry cleanup must not break retry recovery
  const originalFetch = globalThis.fetch;
  let fetchCalls = 0;
  try {
    globalThis.fetch = async () => {
      fetchCalls++;
      if (fetchCalls === 1) {
        return {
          ok: false,
          status: 503,
          statusText: 'Service Unavailable',
          body: {
            cancel() {
              throw new Error('stream already locked');
            },
          },
        };
      }
      return new Response('ok', { status: 200 });
    };
    const res = await fetchWithTimeoutAndRetry(
      'https://api.devnet.solana.com',
      { timeoutMs: 1000 },
      { maxRetries: 2, baseDelayMs: 1, maxDelayMs: 5 },
    );
    assert.equal(res.status, 200);
    assert.equal(fetchCalls, 2);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('Proof-of-Matchday: canonical transcript, deterministic SHA-256 parity (WebCrypto vs node:crypto), and 32-byte commitment', async () => {
  assert.equal(REPLAY_PROOF_VERSION, 1);
  assert.equal(REPLAY_PROOF_DOMAIN, 'goalchain:proof-of-matchday:v1');

  const eventsWithClock = [
    { id: 1, minute: 0, second: 10, type: 'KICKOFF', team: 'home', playerId: 'home_10' },
    { id: 2, minute: 1, second: 15, type: 'PASS', team: 'home', playerId: 'home_9' },
    { id: 3, minute: 12, second: 40, type: 'GOAL', team: 'away', playerId: 'away_9' },
    { id: 4, minute: 45, second: 0, type: 'HALFTIME', team: 'home', playerId: null },
  ];
  const eventsWithTicks = [
    { id: 1, tick: 10, type: 'KICKOFF', team: 'home', playerId: 'home_10' },
    { id: 2, tick: 75, type: 'PASS', team: 'home', playerId: 'home_9' },
    { id: 3, tick: 760, type: 'GOAL', team: 'away', playerId: 'away_9' },
    { id: 4, tick: 2700, type: 'HALFTIME', team: 'home' },
  ];

  const baseConfig = {
    matchDuration: 45,
    tickRate: 1000,
    eventProbability: 30,
    commentaryInterval: 0,
  };

  const canonicalA = buildCanonicalEventTranscript({
    seed: 20261222,
    config: baseConfig,
    events: eventsWithClock,
  });
  // Changing UI-only commentaryInterval and using tick form must yield byte-identical transcript
  const canonicalB = buildCanonicalEventTranscript({
    seed: 20261222,
    config: { ...baseConfig, commentaryInterval: 999999 },
    events: eventsWithTicks,
  });

  assert.equal(canonicalA.transcript, canonicalB.transcript);
  assert.equal(canonicalA.transcriptBytes, canonicalB.transcriptBytes);
  assert.deepEqual(canonicalA.lines, [
    '1:10:KICKOFF:home:home_10',
    '2:75:PASS:home:home_9',
    '3:760:GOAL:away:away_9',
    '4:2700:HALFTIME:home:',
  ]);
  assert.equal(
    canonicalA.transcript,
    [
      'goalchain:proof-of-matchday:v1',
      'seed=20261222',
      'cfg=45:1000:30',
      'events=4',
      '1:10:KICKOFF:home:home_10',
      '2:75:PASS:home:home_9',
      '3:760:GOAL:away:away_9',
      '4:2700:HALFTIME:home:',
    ].join('\n'),
  );

  // SHA-256 parity between isomorphic sha256Hex/computeReplayRoot (WebCrypto) and node:crypto
  const expectedNodeSha = crypto
    .createHash('sha256')
    .update(canonicalA.transcript, 'utf8')
    .digest('hex');

  const rootA = await computeReplayRoot({
    seed: 20261222,
    config: baseConfig,
    events: eventsWithClock,
  });
  const rootB = await computeReplayRoot({
    seed: 20261222,
    config: { ...baseConfig, commentaryInterval: 999999 },
    events: eventsWithTicks,
  });

  assert.equal(isValidReplayRoot(rootA), true);
  assert.equal(rootA, expectedNodeSha);
  assert.equal(rootB, expectedNodeSha);
  assert.equal(await sha256Hex(canonicalA.transcript), expectedNodeSha);
  assert.equal(constantTimeEqualHex(rootA, expectedNodeSha), true);

  // Full 32-byte commitment and case-insensitive root verification
  const commitment = await createReplayProofCommitment({
    seed: 20261222,
    config: baseConfig,
    events: eventsWithClock,
  });
  assert.equal(commitment.algorithm, 'SHA-256');
  assert.equal(commitment.replayRoot, expectedNodeSha);
  assert.equal(commitment.replayRootBytes.length, 32);
  assert.equal(Buffer.from(commitment.replayRootBytes).toString('hex'), expectedNodeSha);
  assert.deepEqual(hexToBytes32(expectedNodeSha.toUpperCase()), commitment.replayRootBytes);

  const verifiedLower = await verifyReplayProof({
    seed: 20261222,
    config: baseConfig,
    events: eventsWithClock,
    expectedRoot: expectedNodeSha,
  });
  const verifiedUpper = await verifyReplayProof({
    seed: 20261222,
    config: baseConfig,
    events: eventsWithTicks,
    expectedRoot: expectedNodeSha.toUpperCase(),
  });
  assert.equal(verifiedLower.valid, true);
  assert.equal(verifiedLower.reason, 'verified');
  assert.equal(verifiedLower.computedRoot, expectedNodeSha);
  assert.equal(verifiedUpper.valid, true);
  assert.equal(verifiedUpper.reason, 'verified');
});

test('Proof-of-Matchday: 1-byte tamper detection across seed, config, events, delimiter injection, and invalid inputs', async () => {
  const baseInput = {
    seed: 20261222,
    config: { matchDuration: 45, tickRate: 1000, eventProbability: 30 },
    events: [
      { id: 1, minute: 0, second: 10, type: 'PASS', team: 'home', playerId: 'home_10' },
      { id: 2, minute: 4, second: 20, type: 'SHOT', team: 'home', playerId: 'home_9' },
      { id: 3, minute: 9, second: 50, type: 'SAVE', team: 'away', playerId: 'away_9' },
      { id: 4, minute: 18, second: 30, type: 'GOAL', team: 'home', playerId: 'home_9' },
    ],
  };

  const validRoot = await computeReplayRoot(baseInput);
  const flippedLastNibble =
    validRoot.slice(0, 63) + (validRoot[63] === '0' ? '1' : '0');

  // 1. 1-byte tamper on expectedRoot itself
  const rootTamper = await verifyReplayProof({
    ...baseInput,
    expectedRoot: flippedLastNibble,
  });
  assert.equal(rootTamper.valid, false);
  assert.equal(rootTamper.reason, 'root_mismatch');
  assert.equal(rootTamper.computedRoot, validRoot);

  // 2. 1-byte/1-unit tampers across every single commitment field
  const tamperedCases = [
    { label: 'seed + 1', payload: { ...baseInput, seed: baseInput.seed + 1 } },
    {
      label: 'config.eventProbability + 1',
      payload: { ...baseInput, config: { ...baseInput.config, eventProbability: 31 } },
    },
    {
      label: 'config.matchDuration + 1',
      payload: { ...baseInput, config: { ...baseInput.config, matchDuration: 46 } },
    },
    {
      label: 'event second + 1',
      payload: {
        ...baseInput,
        events: baseInput.events.map((e, i) => (i === 1 ? { ...e, second: e.second + 1 } : e)),
      },
    },
    {
      label: 'event type SHOT -> GOAL',
      payload: {
        ...baseInput,
        events: baseInput.events.map((e, i) => (i === 1 ? { ...e, type: 'GOAL' } : e)),
      },
    },
    {
      label: 'event team home -> away',
      payload: {
        ...baseInput,
        events: baseInput.events.map((e, i) => (i === 3 ? { ...e, team: 'away' } : e)),
      },
    },
    {
      label: 'event playerId home_9 -> home_8',
      payload: {
        ...baseInput,
        events: baseInput.events.map((e, i) => (i === 3 ? { ...e, playerId: 'home_8' } : e)),
      },
    },
    {
      label: 'dropped 1 event',
      payload: { ...baseInput, events: baseInput.events.slice(0, 3) },
    },
    {
      label: 'swapped event order',
      payload: {
        ...baseInput,
        events: [baseInput.events[0], baseInput.events[2], baseInput.events[1], baseInput.events[3]],
      },
    },
  ];

  for (const tc of tamperedCases) {
    const res = await verifyReplayProof({ ...tc.payload, expectedRoot: validRoot });
    assert.equal(res.valid, false, `expected tamper "${tc.label}" to fail verification`);
    assert.equal(res.reason, 'root_mismatch', `expected root_mismatch for "${tc.label}"`);
    assert.notEqual(res.computedRoot, validRoot);
  }

  // 3. Delimiter/newline injection resistance (percent-encoding prevents second-preimage forgery)
  const injectedEventLine = formatCanonicalEventLine({
    id: 1,
    tick: 10,
    type: 'PASS',
    team: 'home',
    playerId: 'home_9\n2:20:GOAL:home:forged',
  });
  assert.ok(!injectedEventLine.includes('\n'), 'canonical line must escape embedded newlines');
  assert.ok(injectedEventLine.includes('%0A') && injectedEventLine.includes('%3A'));

  const injectedRoot = await computeReplayRoot({
    seed: 7,
    config: baseInput.config,
    events: [
      { id: 1, tick: 10, type: 'PASS', team: 'home', playerId: 'home_9\n2:20:GOAL:home:forged' },
    ],
  });
  const splitRoot = await computeReplayRoot({
    seed: 7,
    config: baseInput.config,
    events: [
      { id: 1, tick: 10, type: 'PASS', team: 'home', playerId: 'home_9' },
      { id: 2, tick: 20, type: 'GOAL', team: 'home', playerId: 'forged' },
    ],
  });
  assert.notEqual(injectedRoot, splitRoot);

  // 4. Malformed inputs return structured diagnostics without throwing
  const badRootRes = await verifyReplayProof({ ...baseInput, expectedRoot: 'not-a-sha256' });
  assert.equal(badRootRes.valid, false);
  assert.equal(badRootRes.reason, 'invalid_expected_root');

  const badSeedRes = await verifyReplayProof({ ...baseInput, seed: -1, expectedRoot: validRoot });
  assert.equal(badSeedRes.valid, false);
  assert.equal(badSeedRes.reason, 'invalid_input');

  const mismatchTickRes = await verifyReplayProof({
    ...baseInput,
    events: [{ id: 1, tick: 99, minute: 1, second: 0, type: 'PASS', team: 'home' }],
    expectedRoot: validRoot,
  });
  assert.equal(mismatchTickRes.valid, false);
  assert.equal(mismatchTickRes.reason, 'invalid_input');

  assert.throws(() => normalizeReplaySeed(0x1_0000_0000), RangeError);
  assert.throws(() => normalizeReplayConfig(['bad']), TypeError);
  assert.throws(() => resolveCanonicalEventTick({ id: 1, minute: 1, second: 60, type: 'PASS', team: 'home' }), RangeError);
});

test('Opus+Neon Proof-of-Matchday hardening: strict config aliasing, lone surrogates, TOCTOU getters, reflection cap, and score binding', async () => {
  const baseEvents = [
    { id: 1, tick: 10, type: 'PASS', team: 'home', playerId: 'home_10' },
    { id: 2, tick: 75, type: 'GOAL', team: 'home', playerId: 'home_9' },
    { id: 3, tick: 210, type: 'GOAL', team: 'away', playerId: 'away_9' },
    { id: 4, tick: 420, type: 'GOAL', team: 'home', playerId: 'home_9' },
  ];
  const validRoot = await computeReplayRoot({
    seed: 20261222,
    config: DEFAULT_REPLAY_CONFIG,
    events: baseEvents,
  });

  // 1. Strict normalizeReplayConfig rejects invalid/out-of-range fields (blocks config aliasing)
  for (const badCfg of [
    { matchDuration: -5 },
    { matchDuration: 0 },
    { matchDuration: Number.NaN },
    { tickRate: Number.POSITIVE_INFINITY },
    { eventProbability: 150 },
    { eventProbability: -1 },
    { eventProbability: '30' },
  ]) {
    assert.throws(() => normalizeReplayConfig(badCfg), RangeError);
    const res = await verifyReplayProof({
      seed: 20261222,
      config: badCfg,
      events: baseEvents,
      expectedRoot: validRoot,
    });
    assert.equal(res.valid, false);
    assert.equal(res.reason, 'invalid_input');
  }
  // Lenient resolveEffectiveReplayConfig maps sloppy runtime config into valid canonical defaults
  assert.deepEqual(
    resolveEffectiveReplayConfig({ matchDuration: -5, tickRate: Number.NaN, eventProbability: 150 }),
    { matchDuration: 45, tickRate: 1000, eventProbability: 100 },
  );
  // Own-property-only config reads ignore inherited prototype fields
  const inheritedCfg = Object.create({ matchDuration: 99, tickRate: 500, eventProbability: 99 });
  assert.deepEqual(normalizeReplayConfig(inheritedCfg), DEFAULT_REPLAY_CONFIG);

  // 2. Unpaired UTF-16 surrogates rejected (prevents TextEncoder U+FFFD canonicalization collision)
  for (const badStr of ['p\uD800', '\uDC00p', 'home_\uD83D_9']) {
    assert.throws(
      () =>
        formatCanonicalEventLine({
          id: 1,
          tick: 10,
          type: 'PASS',
          team: 'home',
          playerId: badStr,
        }),
      RangeError,
    );
    const res = await verifyReplayProof({
      seed: 1,
      events: [{ id: 1, tick: 10, type: badStr, team: 'home' }],
      expectedRoot: validRoot,
    });
    assert.equal(res.valid, false);
    assert.equal(res.reason, 'invalid_input');
  }
  // Valid surrogate pair (emoji) remains accepted
  assert.doesNotThrow(() =>
    formatCanonicalEventLine({
      id: 1,
      tick: 10,
      type: 'GOAL',
      team: 'home',
      playerId: 'hero_\uD83D\uDD25',
    }),
  );

  // 3. Single-read TOCTOU defense against flipping Proxy/getter fields & outer never-throw guard
  let typeReads = 0;
  const flippingEvent = {
    id: 1,
    tick: 10,
    team: 'home',
    get type() {
      typeReads++;
      return typeReads === 1 ? 'PASS' : 'PASS\n2:20:GOAL:home:forged';
    },
  };
  const canonicalLine = formatCanonicalEventLine(flippingEvent);
  assert.equal(typeReads, 1, 'formatCanonicalEventLine must read each field at most once');
  assert.equal(canonicalLine, '1:10:PASS:home:');

  const throwingPayload = {
    get expectedRoot() {
      throw new Error('hostile getter');
    },
  };
  const aborted = await verifyReplayProof(throwingPayload);
  assert.equal(aborted.valid, false);
  assert.equal(aborted.reason, 'invalid_input');
  assert.match(aborted.error ?? '', /Verification aborted/);

  // 4. Oversized malformed expectedRoot truncated to MAX_REPORTED_ROOT_PREVIEW (reflection cap)
  const hugeBadRoot = 'z'.repeat(10_000);
  const capped = await verifyReplayProof({
    seed: 20261222,
    config: DEFAULT_REPLAY_CONFIG,
    events: baseEvents,
    expectedRoot: hugeBadRoot,
  });
  assert.equal(capped.valid, false);
  assert.equal(capped.reason, 'invalid_expected_root');
  assert.equal(capped.expectedRoot?.length, MAX_REPORTED_ROOT_PREVIEW);

  // 5. Out-of-band score forgery rejected with score_mismatch + derivedScore exposed
  assert.deepEqual(deriveReplayScore(baseEvents), { home: 2, away: 1 });
  const okWithScore = await verifyReplayProof({
    seed: 20261222,
    config: DEFAULT_REPLAY_CONFIG,
    events: baseEvents,
    expectedRoot: validRoot,
    expectedScore: { home: 2, away: 1 },
  });
  assert.equal(okWithScore.valid, true);
  assert.deepEqual(okWithScore.derivedScore, { home: 2, away: 1 });

  const forgedScore = await verifyReplayProof({
    seed: 20261222,
    config: DEFAULT_REPLAY_CONFIG,
    events: baseEvents,
    expectedRoot: validRoot,
    expectedScore: { home: 99, away: 0 },
  });
  assert.equal(forgedScore.valid, false);
  assert.equal(forgedScore.reason, 'score_mismatch');
  assert.deepEqual(forgedScore.derivedScore, { home: 2, away: 1 });

  const badScoreShape = await verifyReplayProof({
    seed: 20261222,
    config: DEFAULT_REPLAY_CONFIG,
    events: baseEvents,
    expectedRoot: validRoot,
    expectedScore: { home: -1, away: 0 },
  });
  assert.equal(badScoreShape.valid, false);
  assert.equal(badScoreShape.reason, 'invalid_input');
});

// ─── Devnet Ephemeral Session Keys & Gameplay Action Bitmask Tests ───────────

test('SessionKey bitmask enforces gameplay-only actions (0b1111) and rejects zero/privileged bits', () => {
  assert.equal(SEEDS.SESSION, 'session');
  assert.equal(SESSION_SEED, 'session');
  assert.equal(DEVNET_SANDBOX_HUD_BADGE, 'Devnet Sandbox Session · Play Credits Only · Zero Real Funds');
  assert.equal(SESSION_ACTION_BITS.FEED_POTION, 1 << 0);
  assert.equal(SESSION_ACTION_BITS.EQUIP_LOCKER_ITEM, 1 << 1);
  assert.equal(SESSION_ACTION_BITS.PICK_SANDBOX_FIXTURE, 1 << 2);
  assert.equal(SESSION_ACTION_BITS.CLAIM_DAILY_PLAY_CREDITS, 1 << 3);
  assert.equal(ALLOWED_GAMEPLAY_MASK, 0b1111);

  assert.equal(assertValidGameplayMask(ALLOWED_GAMEPLAY_MASK), 15);
  assert.deepEqual(decodeActionMask(SESSION_ACTION_BITS.FEED_POTION | SESSION_ACTION_BITS.CLAIM_DAILY_PLAY_CREDITS), [
    'FEED_POTION',
    'CLAIM_DAILY_PLAY_CREDITS',
  ]);

  const manager = Keypair.generate().publicKey.toBase58();
  const sessionKey = Keypair.generate().publicKey.toBase58();

  for (const badMask of [0, -1, 1 << 4, 0b10000, 0b11111, 0x100, 0xffff, 1.5, Number.NaN, '15', null]) {
    assert.throws(
      () => assertValidGameplayMask(badMask),
      (err) => err instanceof SessionKeyError && err.code === 'INVALID_ACTION_MASK',
      `expected mask ${String(badMask)} to be rejected`,
    );
    assert.throws(
      () => createSessionGrant({ manager, sessionKey, actionMask: badMask }),
      (err) => err instanceof SessionKeyError && err.code === 'INVALID_ACTION_MASK',
    );
  }

  for (const badBit of [0, 3, 1 << 4, 0b1111, -1, 1.5]) {
    assert.throws(
      () => assertValidSingleActionBit(badBit),
      (err) => err instanceof SessionKeyError && err.code === 'INVALID_ACTION_BIT',
    );
  }
});

test('SessionKey enforces hard TTL bounds [60, 86400] and strict Devnet/Localnet guardrails', () => {
  assert.equal(MIN_SESSION_TTL_SECONDS, 60);
  assert.equal(MAX_SESSION_TTL_SECONDS, 86_400);

  const manager = Keypair.generate().publicKey.toBase58();
  const sessionKey = Keypair.generate().publicKey.toBase58();
  const nowSec = 1_800_000_000;

  assert.equal(assertValidSessionTtl(60), 60);
  assert.equal(assertValidSessionTtl(86_400), 86_400);

  for (const badTtl of [0, -60, 59, 86_401, 100_000, 60.5, Number.NaN, Number.POSITIVE_INFINITY]) {
    assert.throws(
      () => createSessionGrant({ manager, sessionKey, ttlSeconds: badTtl, issuedAt: nowSec }),
      (err) => err instanceof SessionKeyError && err.code === 'INVALID_TTL',
      `expected TTL ${String(badTtl)} to be rejected`,
    );
  }

  // Mainnet cluster & mainnet RPC URL must throw DevnetGuardrailError
  for (const badCluster of ['mainnet', 'mainnet-beta', 'testnet', 'prod']) {
    assert.throws(
      () => createSessionGrant({ manager, sessionKey, cluster: badCluster, issuedAt: nowSec }),
      (err) => err instanceof DevnetGuardrailError && err.code === 'DEVNET_GUARDRAIL_VIOLATION',
    );
  }
  for (const badRpc of [
    'https://api.mainnet-beta.solana.com',
    'https://mainnet.helius-rpc.com/?api-key=demo',
    'http://api.devnet.solana.com',
  ]) {
    assert.throws(
      () => createSessionGrant({ manager, sessionKey, rpcUrl: badRpc, issuedAt: nowSec }),
      (err) => err instanceof DevnetGuardrailError && err.code === 'DEVNET_GUARDRAIL_VIOLATION',
    );
  }

  // Valid devnet & localnet grants succeed with deterministic PDA
  const devGrant = createSessionGrant({
    manager,
    sessionKey,
    cluster: 'devnet',
    rpcUrl: 'https://api.devnet.solana.com',
    ttlSeconds: 86_400,
    issuedAt: nowSec,
  });
  const localGrant = createSessionGrant({
    manager,
    sessionKey,
    cluster: 'localnet',
    rpcUrl: 'http://127.0.0.1:8899',
    ttlSeconds: 60,
    issuedAt: nowSec,
  });

  assert.equal(devGrant.cluster, 'devnet');
  assert.equal(devGrant.hudBadge, DEVNET_SANDBOX_HUD_BADGE);
  assert.equal(localGrant.cluster, 'localnet');
  assert.equal(isSessionExpired(localGrant, nowSec + 59), false);
  assert.equal(isSessionExpired(localGrant, nowSec + 60), true);
  assert.equal(getSessionRemainingTtlSeconds(localGrant, nowSec + 45), 15);
  assert.equal(getSessionRemainingTtlSeconds(localGrant, nowSec + 60), 0);

  // Deterministic PDA derivation matches ['session', manager, sessionKey]
  const derived = deriveSessionGrantPda(manager, sessionKey, PROGRAM_ID);
  const [expectedPda, expectedBump] = PublicKey.findProgramAddressSync(
    [
      new TextEncoder().encode('session'),
      new PublicKey(manager).toBytes(),
      new PublicKey(sessionKey).toBytes(),
    ],
    PROGRAM_ID,
  );
  assert.equal(derived.pdaBase58, expectedPda.toBase58());
  assert.equal(derived.bump, expectedBump);
  assert.equal(devGrant.pda, derived.pdaBase58);
  assert.equal(devGrant.pdaBump, derived.bump);
});

test('SessionKey Ed25519 & HMAC signing, action permissions, revocation, and nonce anti-replay', async () => {
  const managerKp = Keypair.generate();
  const sessionKp = Keypair.generate();
  const attackerKp = Keypair.generate();
  const nowSec = 1_800_000_000;
  const hmacSecret = 'devnet-sandbox-hmac-test-secret';

  const scopedMask = SESSION_ACTION_BITS.FEED_POTION | SESSION_ACTION_BITS.PICK_SANDBOX_FIXTURE;
  const unsignedGrant = createSessionGrant({
    manager: managerKp.publicKey,
    sessionKey: sessionKp.publicKey,
    actionMask: scopedMask,
    ttlSeconds: 3_600,
    issuedAt: nowSec,
  });

  // Ed25519 grant sign & verify
  const edGrant = await signSessionGrant(unsignedGrant, {
    scheme: 'ed25519',
    secretKey: managerKp.secretKey,
  });
  assert.equal(await verifySessionGrantSignature(edGrant, { scheme: 'ed25519' }), true);
  assert.equal(
    await verifySessionGrantSignature(edGrant, { scheme: 'ed25519', publicKey: attackerKp.publicKey }),
    false,
  );
  assert.equal(
    await verifySessionGrantSignature({ ...edGrant, actionMask: ALLOWED_GAMEPLAY_MASK }, { scheme: 'ed25519' }),
    false,
  );

  // HMAC-SHA256 grant sign & verify (sync via createSessionGrant + validateSessionGrant)
  const hmacGrant = createSessionGrant({
    manager: managerKp.publicKey,
    sessionKey: sessionKp.publicKey,
    actionMask: scopedMask,
    ttlSeconds: 3_600,
    issuedAt: nowSec,
    hmacSecret,
  });
  assert.equal(validateSessionGrant(hmacGrant, { nowSec: nowSec + 10, hmacSecret }).valid, true);
  assert.equal(validateSessionGrant(hmacGrant, { nowSec: nowSec + 10, hmacSecret: 'wrong-secret' }).valid, false);
  assert.equal(validateSessionGrant({ ...hmacGrant, hudBadge: 'Fake Badge' }, { nowSec }).reason, 'invalid_hud_badge');

  // Action permission enforcement
  assert.equal(canExecuteAction(edGrant, SESSION_ACTION_BITS.FEED_POTION, nowSec + 10), true);
  assert.equal(canExecuteAction(edGrant, SESSION_ACTION_BITS.PICK_SANDBOX_FIXTURE, nowSec + 10), true);
  assert.equal(canExecuteAction(edGrant, SESSION_ACTION_BITS.EQUIP_LOCKER_ITEM, nowSec + 10), false);
  assert.equal(canExecuteAction(edGrant, 1 << 4, nowSec + 10), false);
  assert.equal(canExecuteAction(edGrant, SESSION_ACTION_BITS.FEED_POTION, nowSec + 3_600), false);

  // Action envelope signing (Ed25519 & HMAC)
  const envelope = createActionEnvelope({
    grant: edGrant,
    actionBit: SESSION_ACTION_BITS.FEED_POTION,
    nonce: 1,
    payload: { playerId: 'home_9', potion: 'stamina_boost' },
    issuedAt: nowSec + 5,
  });
  const signedEdEnv = await signActionEnvelope(envelope, {
    scheme: 'ed25519',
    secretKey: sessionKp.secretKey,
  });
  assert.equal(await verifyActionEnvelope(signedEdEnv, edGrant, { scheme: 'ed25519' }, nowSec + 10), true);
  assert.equal(
    await verifyActionEnvelope({ ...signedEdEnv, nonce: 2 }, edGrant, { scheme: 'ed25519' }, nowSec + 10),
    false,
  );
  const signedHmacEnv = await signActionEnvelope(envelope, { scheme: 'hmac-sha256', secret: hmacSecret });
  assert.equal(
    await verifyActionEnvelope(signedHmacEnv, edGrant, { scheme: 'hmac-sha256', secret: hmacSecret }, nowSec + 10),
    true,
  );

  // Revocation is immutable and immediately disables execution & validation
  const revoked = revokeSessionGrant(edGrant, 'player_clicked_end_session', nowSec + 20);
  assert.equal(edGrant.revoked, false, 'revokeSessionGrant must not mutate original grant');
  assert.equal(revoked.revoked, true);
  assert.equal(revoked.revocationReason, 'player_clicked_end_session');
  assert.equal(canExecuteAction(revoked, SESSION_ACTION_BITS.FEED_POTION, nowSec + 25), false);
  assert.equal(validateSessionGrant(revoked, { nowSec: nowSec + 25 }).reason, 'revoked');
  assert.equal(await verifyActionEnvelope(signedEdEnv, revoked, { scheme: 'ed25519' }, nowSec + 25), false);

  // Explicit Nonce / Replay Tracker
  const tracker = new SessionNonceTracker({ maxSessions: 2, maxStringNoncesPerSession: 2 });
  assert.equal(tracker.consume(edGrant.sessionId, 1).accepted, true);
  assert.equal(tracker.consume(edGrant.sessionId, 3).accepted, true);
  assert.equal(tracker.consume(edGrant.sessionId, 3).reason, 'nonce_replay');
  assert.equal(tracker.consume(edGrant.sessionId, 2).reason, 'nonce_not_monotonic');
  assert.equal(tracker.consume(edGrant.sessionId, 0).reason, 'invalid_nonce');
  assert.equal(tracker.consume(edGrant.sessionId, 'str-1').accepted, true);
  assert.equal(tracker.consume(edGrant.sessionId, 'str-1').reason, 'nonce_replay');
  assert.equal(tracker.consume(edGrant.sessionId, 'str-2').accepted, true);
  assert.equal(tracker.consume(edGrant.sessionId, 'str-3').reason, 'nonce_capacity_exceeded');
});

test('Peer-review hardening (SDK): non-integer/negative/NaN/Infinity mask & TTL, backward timestamp drift, and timingSafeEqual HMAC checks', async () => {
  const managerKp = Keypair.generate();
  const sessionKp = Keypair.generate();
  const nowSec = 1_800_000_000;
  const hmacSecret = 'peer-review-constant-time-secret';

  // 1. Non-integer / negative / NaN / ±Infinity actionMask & ttlSeconds rejected
  for (const badMask of [-0, -1, -15, 1.25, Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY]) {
    assert.throws(
      () => assertValidGameplayMask(badMask),
      (err) => err instanceof SessionKeyError && err.code === 'INVALID_ACTION_MASK',
    );
    assert.throws(
      () => assertValidSingleActionBit(badMask),
      (err) => err instanceof SessionKeyError && err.code === 'INVALID_ACTION_BIT',
    );
  }
  for (const badTtl of [-0, -60, 60.1, Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY]) {
    assert.throws(
      () => assertValidSessionTtl(badTtl),
      (err) => err instanceof SessionKeyError && err.code === 'INVALID_TTL',
    );
  }

  // 2. issuedAt/expiresAt cannot drift backward or exceed MAX_SESSION_TTL_SECONDS
  assert.throws(
    () => createSessionGrant({ manager: managerKp.publicKey, sessionKey: sessionKp.publicKey, issuedAt: nowSec, expiresAt: nowSec - 10 }),
    (err) => err instanceof SessionKeyError && err.code === 'INVALID_TIMESTAMP',
  );
  assert.throws(
    () => createSessionGrant({ manager: managerKp.publicKey, sessionKey: sessionKp.publicKey, issuedAt: nowSec, expiresAt: nowSec }),
    (err) => err instanceof SessionKeyError && err.code === 'INVALID_TIMESTAMP',
  );
  assert.throws(
    () =>
      createSessionGrant({
        manager: managerKp.publicKey,
        sessionKey: sessionKp.publicKey,
        issuedAt: nowSec,
        expiresAt: nowSec + MAX_SESSION_TTL_SECONDS + 1,
      }),
    (err) => err instanceof SessionKeyError && err.code === 'INVALID_TTL',
  );
  assert.throws(
    () =>
      createSessionGrant({
        manager: managerKp.publicKey,
        sessionKey: sessionKp.publicKey,
        issuedAt: Number.MAX_SAFE_INTEGER,
        ttlSeconds: 60,
      }),
    (err) => err instanceof SessionKeyError && err.code === 'INVALID_TIMESTAMP',
  );

  const grant = createSessionGrant({
    manager: managerKp.publicKey,
    sessionKey: sessionKp.publicKey,
    actionMask: ALLOWED_GAMEPLAY_MASK,
    ttlSeconds: MAX_SESSION_TTL_SECONDS,
    issuedAt: nowSec,
    hmacSecret,
  });
  // Backward clock drift (nowSec < grant.issuedAt) must fail closed & never yield remaining > MAX_SESSION_TTL_SECONDS
  assert.equal(isSessionExpired(grant, nowSec - 1), true);
  assert.equal(getSessionRemainingTtlSeconds(grant, nowSec - 100), 0);
  assert.equal(canExecuteAction(grant, SESSION_ACTION_BITS.FEED_POTION, nowSec - 1), false);
  assert.equal(validateSessionGrant(grant, { nowSec: nowSec - 1, hmacSecret }).valid, false);
  assert.equal(validateSessionGrant(grant, { nowSec: nowSec - 1, hmacSecret }).reason, 'invalid_ttl');
  assert.throws(
    () => createActionEnvelope({ grant, actionBit: SESSION_ACTION_BITS.FEED_POTION, nonce: 1, issuedAt: nowSec - 5 }),
    (err) => err instanceof SessionKeyError && err.code === 'INVALID_TIMESTAMP',
  );

  // 3. Constant-time comparison (crypto.timingSafeEqual) handles equal, mismatched, and differing-length signatures safely
  assert.equal(constantTimeEqualStrings(grant.signature, grant.signature), true);
  assert.equal(constantTimeEqualStrings(grant.signature, '0'.repeat(64)), false);
  assert.equal(constantTimeEqualStrings(grant.signature, 'short'), false);
  assert.equal(constantTimeEqualStrings(grant.signature, null), false);
  assert.equal(await verifySessionGrantSignature(grant, { scheme: 'hmac-sha256', secret: hmacSecret }), true);
  const flipped = `${grant.signature.slice(0, 63)}${grant.signature[63] === '0' ? '1' : '0'}`;
  assert.equal(await verifySessionGrantSignature({ ...grant, signature: flipped }, { scheme: 'hmac-sha256', secret: hmacSecret }), false);
  assert.equal(validateSessionGrant({ ...grant, signature: 'abc' }, { nowSec, hmacSecret }).reason, 'invalid_signature');
});

test('Cross-account hardening (SDK): exact issuedAt/expiresAt boundaries, cross-type nonce replay defense, and fail-closed mainnet rejection across all entrypoints', async () => {
  const managerKp = Keypair.generate();
  const sessionKp = Keypair.generate();
  const issuedAt = 1_800_000_000;
  const ttlSeconds = 60;
  const expiresAt = issuedAt + ttlSeconds;
  const hmacSecret = 'cross-account-boundary-secret';

  const grant = await signSessionGrant(
    createSessionGrant({
      manager: managerKp.publicKey,
      sessionKey: sessionKp.publicKey,
      actionMask: ALLOWED_GAMEPLAY_MASK,
      ttlSeconds,
      issuedAt,
    }),
    { scheme: 'ed25519', secretKey: managerKp.secretKey },
  );

  // 1. Exact boundary semantics: nowSec === issuedAt is valid; nowSec === expiresAt - 1 is valid; nowSec === expiresAt is expired/rejected
  assert.equal(isSessionExpired(grant, issuedAt), false);
  assert.equal(getSessionRemainingTtlSeconds(grant, issuedAt), ttlSeconds);
  assert.equal(canExecuteAction(grant, SESSION_ACTION_BITS.FEED_POTION, issuedAt), true);
  assert.equal(validateSessionGrant(grant, { nowSec: issuedAt }).valid, true);
  assert.equal(isSessionExpired(grant, expiresAt - 1), false);
  assert.equal(getSessionRemainingTtlSeconds(grant, expiresAt - 1), 1);

  assert.equal(isSessionExpired(grant, expiresAt), true);
  assert.equal(getSessionRemainingTtlSeconds(grant, expiresAt), 0);
  assert.equal(canExecuteAction(grant, SESSION_ACTION_BITS.FEED_POTION, expiresAt), false);
  assert.equal(validateSessionGrant(grant, { nowSec: expiresAt }).reason, 'expired');
  assert.throws(
    () => createActionEnvelope({ grant, actionBit: SESSION_ACTION_BITS.FEED_POTION, nonce: 1, issuedAt: expiresAt }),
    (err) => err instanceof SessionKeyError && err.code === 'SESSION_EXPIRED',
  );

  // 2. Cross-type numeric vs string nonce domain separation & anti-replay
  const envAtStart = createActionEnvelope({
    grant,
    actionBit: SESSION_ACTION_BITS.FEED_POTION,
    nonce: 1,
    issuedAt,
  });
  const signedNum = await signActionEnvelope(envAtStart, { scheme: 'ed25519', secretKey: sessionKp.secretKey });
  assert.equal(await verifyActionEnvelope(signedNum, grant, { scheme: 'ed25519' }, issuedAt), true);
  assert.equal(await verifyActionEnvelope(signedNum, grant, { scheme: 'ed25519' }, expiresAt), false);
  assert.equal(
    await verifyActionEnvelope({ ...signedNum, nonce: '1' }, grant, { scheme: 'ed25519' }, issuedAt),
    false,
    'signature over numeric nonce 1 must never verify for string nonce "1"',
  );

  const tracker = new SessionNonceTracker();
  assert.equal(tracker.consume(grant.sessionId, 1).accepted, true);
  assert.equal(tracker.peek(grant.sessionId, '1').reason, 'nonce_replay');
  assert.equal(tracker.consume(grant.sessionId, '1').reason, 'nonce_replay');
  assert.equal(tracker.consume(grant.sessionId, 5).accepted, true);
  assert.equal(tracker.consume(grant.sessionId, '3').reason, 'nonce_not_monotonic');
  assert.equal(tracker.consume(grant.sessionId, '9').accepted, true);
  assert.equal(tracker.peek(grant.sessionId, 9).reason, 'nonce_replay');
  assert.equal(tracker.consume(grant.sessionId, 9).reason, 'nonce_replay');

  // 3. Fail-closed assertDevnetCluster / validateDevnetRpcUrl across every public entrypoint
  const customMainnetUrl = 'https://my-node.quiknode.pro/secret-token/';
  const forgedMainnetGrant = { ...grant, cluster: 'mainnet-beta' };
  const forgedMainnetRpcGrant = { ...grant, rpcUrl: customMainnetUrl };
  const forgedMainnetEnv = { ...signedNum, cluster: 'mainnet-beta' };

  await assert.rejects(
    () => signSessionGrant(forgedMainnetGrant, { scheme: 'hmac-sha256', secret: hmacSecret }),
    DevnetGuardrailError,
  );
  await assert.rejects(
    () => signSessionGrant(forgedMainnetRpcGrant, { scheme: 'hmac-sha256', secret: hmacSecret }),
    DevnetGuardrailError,
  );
  assert.equal(await verifySessionGrantSignature(forgedMainnetGrant, { scheme: 'ed25519' }), false);
  assert.equal(await verifySessionGrantSignature(forgedMainnetRpcGrant, { scheme: 'ed25519' }), false);
  assert.throws(() => revokeSessionGrant(forgedMainnetGrant), DevnetGuardrailError);
  assert.throws(() => revokeSessionGrant(forgedMainnetRpcGrant), DevnetGuardrailError);
  assert.throws(
    () => createActionEnvelope({ grant: forgedMainnetGrant, actionBit: SESSION_ACTION_BITS.FEED_POTION, nonce: 2, issuedAt }),
    DevnetGuardrailError,
  );
  assert.throws(
    () => createActionEnvelope({ grant: forgedMainnetRpcGrant, actionBit: SESSION_ACTION_BITS.FEED_POTION, nonce: 2, issuedAt }),
    DevnetGuardrailError,
  );
  await assert.rejects(
    () => signActionEnvelope(forgedMainnetEnv, { scheme: 'ed25519', secretKey: sessionKp.secretKey }),
    DevnetGuardrailError,
  );
  assert.equal(await verifyActionEnvelope(forgedMainnetEnv, forgedMainnetGrant, { scheme: 'ed25519' }, issuedAt), false);
});
