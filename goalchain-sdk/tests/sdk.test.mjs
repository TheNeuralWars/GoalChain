import test from 'node:test';
import assert from 'node:assert/strict';
import {
  PROGRAM_ID,
  SEEDS,
  idl,
  DevnetGuardrailError,
  ValidationError,
  RequestTimeoutError,
  assertDevnetCluster,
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
  retryWithBackoff,
  fetchWithTimeout,
  fetchWithTimeoutAndRetry,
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
