import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import http from 'node:http';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const security = require('../dist/security.js');
const { app } = require('../dist/index.js');

const VALID_PUBKEY_A = 'FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg';
const VALID_PUBKEY_B = 'So11111111111111111111111111111111111111112';

test('sanitizeRunId and resolveSafeChildPath block path traversal attempts', () => {
  assert.equal(security.sanitizeRunId('run_2026_12_21-01'), 'run_2026_12_21-01');
  assert.equal(security.sanitizeRunId('../etc/passwd'), null);
  assert.equal(security.sanitizeRunId('..'), null);
  assert.equal(security.sanitizeRunId('foo/bar'), null);
  assert.equal(security.sanitizeRunId('foo\\bar'), null);
  assert.equal(security.sanitizeRunId('foo..bar'), null);
  assert.equal(security.sanitizeRunId(''), null);
  assert.equal(security.sanitizeRunId(null), null);

  const base = '/tmp/goalchain-logs';
  assert.equal(
    security.resolveSafeChildPath(base, 'run_01.log'),
    path.resolve(base, 'run_01.log'),
  );
  assert.equal(security.resolveSafeChildPath(base, '../../etc/passwd'), null);
  assert.equal(security.resolveSafeChildPath(base, '/etc/passwd'), null);
  assert.equal(security.resolveSafeChildPath(base, 'run\0.log'), null);
});

test('verifyHmacSha256Signature fails closed and never crashes on length mismatch', () => {
  const payload = security.canonicalJson({ b: 2, a: 1 });
  assert.equal(payload, '{"a":1,"b":2}');

  // Missing secret -> fail closed by default
  const noSecret = security.verifyHmacSha256Signature(payload, 'deadbeef', undefined);
  assert.equal(noSecret.valid, false);
  assert.equal(noSecret.reason, 'webhook_secret_not_configured');

  // Short / wrong-length signature must NOT throw RangeError from timingSafeEqual
  const shortSig = security.verifyHmacSha256Signature(payload, 'abc', 'super-secret');
  assert.equal(shortSig.valid, false);
  assert.equal(shortSig.reason, 'malformed_signature');

  // Valid signature succeeds (with or without sha256= prefix)
  const expected = crypto.createHmac('sha256', 'super-secret').update(payload, 'utf8').digest('hex');
  assert.equal(security.verifyHmacSha256Signature(payload, expected, 'super-secret').valid, true);
  assert.equal(security.verifyHmacSha256Signature(payload, `sha256=${expected}`, 'super-secret').valid, true);

  // Wrong 64-hex signature fails
  const wrong = '0'.repeat(64);
  const mismatch = security.verifyHmacSha256Signature(payload, wrong, 'super-secret');
  assert.equal(mismatch.valid, false);
  assert.equal(mismatch.reason, 'signature_mismatch');
});

test('payload validators enforce Solana pubkeys, bounds, and types', () => {
  assert.equal(security.validateWhitelistPayload({ wallet: VALID_PUBKEY_A, email: 'test@example.com' }).ok, true);
  assert.equal(security.validateWhitelistPayload({ wallet: 'not-a-pubkey' }).ok, false);
  assert.equal(security.validateWhitelistPayload({ wallet: VALID_PUBKEY_A, email: 'bad-email' }).ok, false);

  assert.equal(security.validateCoachChatPayload({ userText: 'How is my stamina?' }).ok, true);
  assert.equal(security.validateCoachChatPayload({ userText: ['not', 'a', 'string'] }).ok, false);
  assert.equal(security.validateCoachChatPayload({ userText: '   ' }).ok, false);

  assert.equal(
    security.validateJupiterQuotePayload({
      inputMint: VALID_PUBKEY_B,
      outputMint: VALID_PUBKEY_A,
      amount: 1000000,
      slippageBps: 50,
    }).ok,
    true,
  );
  assert.equal(
    security.validateJupiterQuotePayload({
      inputMint: VALID_PUBKEY_A,
      outputMint: VALID_PUBKEY_A,
      amount: 1000,
    }).ok,
    false,
  );
  assert.equal(
    security.validateJupiterQuotePayload({
      inputMint: VALID_PUBKEY_B,
      outputMint: VALID_PUBKEY_A,
      amount: -5,
    }).ok,
    false,
  );
  assert.equal(
    security.validateJupiterQuotePayload({
      inputMint: VALID_PUBKEY_B,
      outputMint: VALID_PUBKEY_A,
      amount: 1000,
      slippageBps: 99999,
    }).ok,
    false,
  );
});

test('validateAlertWebhookUrl blocks SSRF metadata hosts, http remote, and embedded creds', () => {
  assert.equal(security.validateAlertWebhookUrl('https://hooks.example.com/alert').ok, true);
  assert.equal(security.validateAlertWebhookUrl('http://127.0.0.1:9999/hook').ok, true);
  assert.equal(security.validateAlertWebhookUrl('http://169.254.169.254/latest/meta-data/').ok, false);
  assert.equal(security.validateAlertWebhookUrl('https://metadata.google.internal/computeMetadata/v1').ok, false);
  assert.equal(security.validateAlertWebhookUrl('http://hooks.example.com/alert').ok, false);
  assert.equal(security.validateAlertWebhookUrl('https://user:pass@hooks.example.com/alert').ok, false);
  assert.equal(security.validateAlertWebhookUrl('file:///etc/passwd').ok, false);
});

test('isAuthorizedOpsRequest enforces API key and fails closed in production', () => {
  // With configured key
  const envWithKey = { GOALCHAIN_OPS_API_KEY: 'top-secret-key', NODE_ENV: 'production' };
  assert.equal(security.isAuthorizedOpsRequest({}, '127.0.0.1', envWithKey).authorized, false);
  assert.equal(
    security.isAuthorizedOpsRequest({ 'x-api-key': 'wrong' }, '127.0.0.1', envWithKey).authorized,
    false,
  );
  assert.equal(
    security.isAuthorizedOpsRequest({ 'x-api-key': 'top-secret-key' }, '10.0.0.5', envWithKey).authorized,
    true,
  );
  assert.equal(
    security.isAuthorizedOpsRequest({ authorization: 'Bearer top-secret-key' }, '10.0.0.5', envWithKey).authorized,
    true,
  );

  // Without configured key: prod fails closed, dev allows only loopback
  assert.equal(
    security.isAuthorizedOpsRequest({}, '127.0.0.1', { NODE_ENV: 'production' }).authorized,
    false,
  );
  assert.equal(
    security.isAuthorizedOpsRequest({}, '127.0.0.1', { NODE_ENV: 'development' }).authorized,
    true,
  );
  assert.equal(
    security.isAuthorizedOpsRequest({}, '203.0.113.10', { NODE_ENV: 'development' }).authorized,
    false,
  );
});

test('Express HTTP integration: health, traversal block, Zealy fail-closed, input guards, ops auth', async () => {
  const server = http.createServer(app);
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const { port } = server.address();
  const baseUrl = `http://127.0.0.1:${port}`;

  const prevOpsKey = process.env.GOALCHAIN_OPS_API_KEY;
  const prevZealySecret = process.env.ZEALY_WEBHOOK_SECRET;

  try {
    // 1. GET /health
    const healthRes = await fetch(`${baseUrl}/health`);
    assert.equal(healthRes.status, 200);
    const healthBody = await healthRes.json();
    assert.equal(healthBody.status, 'OK');
    assert.equal(healthBody.cluster, 'devnet');
    assert.equal(healthBody.sandboxOnly, true);
    assert.equal(healthBody.programId, VALID_PUBKEY_A);

    // 2. Path traversal blocked on /api/marketing/runs/:id/log
    const traversalRes = await fetch(`${baseUrl}/api/marketing/runs/..%2F..%2Fpackage/log`);
    assert.equal(traversalRes.status, 400);

    // 3. Zealy webhook fails closed when secret unset
    delete process.env.ZEALY_WEBHOOK_SECRET;
    const zealyUnset = await fetch(`${baseUrl}/api/zealy/webhook`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ wallet: VALID_PUBKEY_A, user_id: 'u1', quest_id: 'q1' }),
    });
    assert.equal(zealyUnset.status, 401);

    // 4. Zealy webhook rejects short signature cleanly (401, NOT 500 RangeError)
    process.env.ZEALY_WEBHOOK_SECRET = 'test-webhook-secret';
    const zealyShortSig = await fetch(`${baseUrl}/api/zealy/webhook`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-zealy-signature': 'short',
      },
      body: JSON.stringify({ wallet: VALID_PUBKEY_A, user_id: 'u1', quest_id: 'q1' }),
    });
    assert.equal(zealyShortSig.status, 401);

    // 5. Zealy webhook with valid signature rejects invalid wallet pubkey (400)
    const badWalletPayload = { wallet: 'invalid-wallet', user_id: 'u1', quest_id: 'q1' };
    const badWalletSig = crypto
      .createHmac('sha256', 'test-webhook-secret')
      .update(security.canonicalJson(badWalletPayload), 'utf8')
      .digest('hex');
    const zealyBadWallet = await fetch(`${baseUrl}/api/zealy/webhook`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-zealy-signature': badWalletSig,
      },
      body: JSON.stringify(badWalletPayload),
    });
    assert.equal(zealyBadWallet.status, 400);

    // 6. Whitelist rejects malformed wallet
    const wlRes = await fetch(`${baseUrl}/api/whitelist`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ wallet: 'not-valid' }),
    });
    assert.equal(wlRes.status, 400);

    // 7. Coach chat handles type confusion safely without crashing
    const coachTypeErr = await fetch(`${baseUrl}/api/coach/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ userText: { nested: true } }),
    });
    assert.equal(coachTypeErr.status, 400);

    // 8. Jupiter quote validates mints and bounds
    const jupBad = await fetch(`${baseUrl}/api/solana/jupiter/quote`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ inputMint: 'bad', outputMint: VALID_PUBKEY_A, amount: 100 }),
    });
    assert.equal(jupBad.status, 400);

    // 9. Mutating ops endpoint requires API key when configured
    process.env.GOALCHAIN_OPS_API_KEY = 'ops-guard-token';
    const crankDenied = await fetch(`${baseUrl}/api/ops/crank`, { method: 'POST' });
    assert.equal(crankDenied.status, 401);

    // 10. Disallowed CORS origin returns clean 403 JSON (no HTML stack trace leak)
    const corsDenied = await fetch(`${baseUrl}/health`, {
      headers: { Origin: 'https://evil.example.com' },
    });
    assert.equal(corsDenied.status, 403);
    const corsBody = await corsDenied.json();
    assert.match(corsBody.error, /CORS/i);

    // 11. Malformed JSON payload returns clean 400 JSON
    const malformedJson = await fetch(`${baseUrl}/api/whitelist`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{"broken":',
    });
    assert.equal(malformedJson.status, 400);
    const malformedBody = await malformedJson.json();
    assert.match(malformedBody.error, /Malformed JSON/i);

    // 12. Proxied loopback ops request (with X-Forwarded-For) denied when ops key unset
    delete process.env.GOALCHAIN_OPS_API_KEY;
    const proxiedCrankDenied = await fetch(`${baseUrl}/api/ops/crank`, {
      method: 'POST',
      headers: { 'X-Forwarded-For': '203.0.113.55' },
    });
    assert.equal(proxiedCrankDenied.status, 401);
    const proxiedBody = await proxiedCrankDenied.json();
    assert.equal(proxiedBody.reason, 'proxied_request_requires_ops_key');
  } finally {
    if (prevOpsKey === undefined) delete process.env.GOALCHAIN_OPS_API_KEY;
    else process.env.GOALCHAIN_OPS_API_KEY = prevOpsKey;
    if (prevZealySecret === undefined) delete process.env.ZEALY_WEBHOOK_SECRET;
    else process.env.ZEALY_WEBHOOK_SECRET = prevZealySecret;
    await new Promise((resolve) => server.close(resolve));
  }
});

test('Adversarial API security: header spoofing, SSRF IPv4/IPv6 bypasses, prototype pollution, canonicalJson cycles', () => {
  // 1. Mixed-case, duplicate, conflicting auth headers & reverse-proxy loopback spoofing
  const envWithKey = { GOALCHAIN_OPS_API_KEY: 'super-secret-ops-key', NODE_ENV: 'production' };
  assert.equal(
    security.isAuthorizedOpsRequest({ 'X-API-Key': 'super-secret-ops-key' }, '10.0.0.1', envWithKey).authorized,
    true,
  );
  assert.equal(
    security.isAuthorizedOpsRequest({ 'x-api-key': ['super-secret-ops-key', 'other'] }, '127.0.0.1', envWithKey).reason,
    'ambiguous_auth_headers',
  );
  assert.equal(
    security.isAuthorizedOpsRequest(
      { 'x-api-key': 'super-secret-ops-key', authorization: 'Bearer wrong-key' },
      '127.0.0.1',
      envWithKey,
    ).reason,
    'conflicting_auth_headers',
  );
  // Reverse proxy forwarding headers MUST block dev loopback fallback
  for (const proxyHeader of [
    { 'x-forwarded-for': '203.0.113.5' },
    { 'X-Real-IP': '203.0.113.5' },
    { Forwarded: 'for=203.0.113.5' },
    { 'cf-connecting-ip': '203.0.113.5' },
  ]) {
    const res = security.isAuthorizedOpsRequest(proxyHeader, '127.0.0.1', { NODE_ENV: 'development' });
    assert.equal(res.authorized, false);
    assert.equal(res.reason, 'proxied_request_requires_ops_key');
  }
  // Spoofed X-Forwarded-For: 127.0.0.1 from remote IP must fail
  assert.equal(
    security.isAuthorizedOpsRequest({ 'x-forwarded-for': '127.0.0.1' }, '203.0.113.10', { NODE_ENV: 'development' }).authorized,
    false,
  );
  // "localhost" string as socket remoteAddress must not be accepted
  assert.equal(
    security.isAuthorizedOpsRequest({}, 'localhost', { NODE_ENV: 'development' }).authorized,
    false,
  );
  // Constant-time length-mismatch safety
  assert.equal(security.safeEqualStrings('short', 'much-longer-secret'), false);
  assert.equal(security.safeEqualStrings('same-secret', 'same-secret'), true);

  // 2. SSRF hardening: trailing dots, RFC1918, link-local, IPv4-mapped IPv6, AWS IMDSv2 IPv6
  const blockedHooks = [
    'https://169.254.169.254./latest/meta-data/',
    'https://metadata.google.internal./computeMetadata/v1',
    'https://[::ffff:169.254.169.254]/latest/meta-data/',
    'https://[fd00:ec2::254]/latest/meta-data/',
    'https://10.0.0.1/hook',
    'https://172.16.5.10/hook',
    'https://192.168.1.1/hook',
    'https://100.64.0.1/hook',
    'https://0.0.0.0/hook',
    'https://[fe80::1]/hook',
    'https://[fc00::1]/hook',
    'https://@hooks.example.com/hook',
    'https://hooks.example.com\\@169.254.169.254/hook',
    'https://hooks.example.com/\r\nhook',
  ];
  for (const url of blockedHooks) {
    assert.equal(
      security.validateAlertWebhookUrl(url).ok,
      false,
      `expected SSRF webhook URL "${JSON.stringify(url)}" to be rejected`,
    );
  }

  // 3. Prototype pollution defense & strict validator types
  const pollutedInput = JSON.parse(
    '{"userText":"check stamina","context":{"__proto__":{"isAdmin":true},"constructor":{"prototype":{"pwned":true}},"pName":"Messi","nested":{"__proto__":{"x":1},"ok":1}}}',
  );
  const coachChecked = security.validateCoachChatPayload(pollutedInput);
  assert.equal(coachChecked.ok, true);
  assert.equal(Object.prototype.hasOwnProperty.call(coachChecked.value.context, '__proto__'), false);
  assert.equal(Object.prototype.hasOwnProperty.call(coachChecked.value.context, 'constructor'), false);
  assert.equal(({}).isAdmin, undefined);
  assert.equal(({}).pwned, undefined);
  assert.equal(coachChecked.value.context.pName, 'Messi');

  // Arrays and non-decimal numeric strings rejected
  assert.equal(security.validateWhitelistPayload([]).ok, false);
  assert.equal(
    security.validateJupiterQuotePayload({
      inputMint: VALID_PUBKEY_B,
      outputMint: VALID_PUBKEY_A,
      amount: '0x10',
    }).ok,
    false,
  );
  assert.equal(
    security.validateJupiterQuotePayload({
      inputMint: VALID_PUBKEY_B,
      outputMint: VALID_PUBKEY_A,
      amount: '1e3',
    }).ok,
    false,
  );

  // canonicalJson rejects circular structures cleanly & omits function/symbol values
  const cyclic = { a: 1 };
  cyclic.self = cyclic;
  assert.throws(() => security.canonicalJson(cyclic), TypeError);
  assert.equal(security.canonicalJson({ b: 2, fn: () => {}, a: 1 }), '{"a":1,"b":2}');

  // resolveSafeChildPath blocks backslashes & non-strings
  assert.equal(security.resolveSafeChildPath('/tmp/logs', '..\\..\\etc\\passwd'), null);
  assert.equal(security.resolveSafeChildPath('/tmp/logs', null), null);

  // getAllowedCorsOrigins ignores wildcard * and null
  const origins = security.getAllowedCorsOrigins({
    CORS_ALLOWED_ORIGINS: '*, null, https://preview.goalworld.fun/, javascript:alert(1)',
  });
  assert.equal(origins.has('*'), false);
  assert.equal(origins.has('null'), false);
  assert.equal(origins.has('https://preview.goalworld.fun'), true);
});

test('Bounded rate limiter enforces quotas, prevents unbounded map memory growth, and ignores spoofed X-Forwarded-For', () => {
  let fakeNow = 1_000_000;
  const limiter = security.createBoundedRateLimiter({
    windowMs: 10_000,
    maxRequests: 3,
    maxEntries: 5,
    trustProxy: false,
    now: () => fakeNow,
  });

  // 3 allowed, 4th blocked
  assert.equal(limiter.check('198.51.100.1').allowed, true);
  assert.equal(limiter.check('198.51.100.1').allowed, true);
  assert.equal(limiter.check('198.51.100.1').allowed, true);
  const blocked = limiter.check('198.51.100.1');
  assert.equal(blocked.allowed, false);
  assert.ok(blocked.retryAfterSec >= 1);

  // Advances past window -> allowed again
  fakeNow += 10_001;
  assert.equal(limiter.check('198.51.100.1').allowed, true);

  // Flood with 100 unique IPs -> map size MUST NEVER exceed maxEntries (5)
  for (let i = 0; i < 100; i++) {
    limiter.check(`198.51.100.${i}`);
    assert.ok(limiter.size() <= 5, `rate limiter map grew beyond maxEntries: ${limiter.size()}`);
  }

  // Invalid/NaN/negative options safely fall back to finite defaults
  const sanitized = security.createBoundedRateLimiter({
    windowMs: Number.NaN,
    maxRequests: -5,
    maxEntries: Number.POSITIVE_INFINITY,
  });
  assert.equal(sanitized.windowMs, 60_000);
  assert.equal(sanitized.maxRequests, 60);
  assert.equal(sanitized.maxEntries, 2048);

  // Middleware ignores spoofed X-Forwarded-For when trustProxy=false
  const mwLimiter = security.createBoundedRateLimiter({
    windowMs: 60_000,
    maxRequests: 2,
    maxEntries: 10,
    trustProxy: false,
  });
  const invoke = (xff) => {
    let statusCode = 200;
    let nextCalled = false;
    const req = {
      headers: { 'x-forwarded-for': xff },
      socket: { remoteAddress: '203.0.113.99' },
    };
    const res = {
      setHeader() {},
      status(code) {
        statusCode = code;
        return { json() {} };
      },
    };
    mwLimiter.middleware(req, res, () => {
      nextCalled = true;
    });
    return { statusCode, nextCalled };
  };
  assert.equal(invoke('1.1.1.1').nextCalled, true);
  assert.equal(invoke('2.2.2.2').nextCalled, true);
  // 3rd call with yet another spoofed X-Forwarded-For is STILL blocked on real socket IP
  const third = invoke('3.3.3.3');
  assert.equal(third.nextCalled, false);
  assert.equal(third.statusCode, 429);
});

test('Opus+Neon API hardening: case-insensitive prod env, IPv6 /64 + mapped IP normalization, right-most XFF, NaN clock, extended SSRF', () => {
  // 1. Case/whitespace-insensitive production detection fails closed
  for (const prodVal of ['production', 'Production', '  PRODUCTION\n', 'prod', ' PROD ']) {
    assert.equal(security.isProductionEnv({ NODE_ENV: prodVal }), true);
    assert.equal(
      security.isAuthorizedOpsRequest({}, '127.0.0.1', { NODE_ENV: prodVal }).authorized,
      false,
    );
  }
  assert.equal(security.isProductionEnv({ NODE_ENV: 'development' }), false);
  assert.equal(security.isProductionEnv({}), false);

  // 2. normalizeRateLimitKey collapses dual-stack IPv4-mapped IPv6 and native IPv6 /64
  assert.equal(security.normalizeRateLimitKey('198.51.100.7'), '198.51.100.7');
  assert.equal(security.normalizeRateLimitKey('::ffff:198.51.100.7'), '198.51.100.7');
  assert.equal(security.normalizeRateLimitKey('::ffff:c633:6407'), '198.51.100.7');
  assert.equal(security.normalizeRateLimitKey('[::FFFF:198.51.100.7]'), '198.51.100.7');
  assert.equal(
    security.normalizeRateLimitKey('2001:db8:abcd:0012::1'),
    security.normalizeRateLimitKey('2001:db8:abcd:12:ffff:ffff:ffff:ffff'),
  );
  assert.equal(
    security.normalizeRateLimitKey('[2001:DB8:ABCD:12::99%eth0]'),
    '2001:db8:abcd:12::/64',
  );
  assert.equal(security.normalizeRateLimitKey(null), 'unknown');
  assert.equal(security.normalizeRateLimitKey('   '), 'unknown');

  // 3. Rate limiter shares single bucket across IPv6 /64 hosts & dual-stack IPv4-mapped forms
  let t = 5_000_000;
  const v6Limiter = security.createBoundedRateLimiter({
    windowMs: 60_000,
    maxRequests: 2,
    maxEntries: 8,
    trustProxy: true,
    now: () => t,
  });
  assert.equal(v6Limiter.check('2001:db8:cafe:1::1').allowed, true);
  assert.equal(v6Limiter.check('2001:db8:cafe:1::dead:beef').allowed, true);
  assert.equal(v6Limiter.check('2001:db8:cafe:1::9999').allowed, false);
  assert.equal(v6Limiter.size(), 1);

  assert.equal(v6Limiter.check('198.51.100.42').allowed, true);
  assert.equal(v6Limiter.check('::ffff:198.51.100.42').allowed, true);
  assert.equal(v6Limiter.check('::ffff:c633:642a').allowed, false);

  // Right-most X-Forwarded-For hop prevents client-side XFF spoofing when trustProxy=true
  const spoofReq1 = {
    headers: { 'x-forwarded-for': '1.1.1.1, 203.0.113.77' },
    socket: { remoteAddress: '127.0.0.1' },
  };
  const spoofReq2 = {
    headers: { 'x-forwarded-for': ['9.9.9.9', '8.8.8.8, 203.0.113.77'] },
    socket: { remoteAddress: '127.0.0.1' },
  };
  assert.equal(v6Limiter.resolveClientKey(spoofReq1), '203.0.113.77');
  assert.equal(v6Limiter.resolveClientKey(spoofReq2), '203.0.113.77');

  // NaN / throwing clock never disables rate limits
  const nanClockLimiter = security.createBoundedRateLimiter({
    windowMs: 60_000,
    maxRequests: 1,
    now: () => Number.NaN,
  });
  assert.equal(nanClockLimiter.check('198.51.100.88').allowed, true);
  assert.equal(nanClockLimiter.check('198.51.100.88').allowed, false);

  const throwingClockLimiter = security.createBoundedRateLimiter({
    windowMs: 60_000,
    maxRequests: 1,
    now: () => {
      throw new Error('clock fault');
    },
  });
  assert.equal(throwingClockLimiter.check('198.51.100.89').allowed, true);
  assert.equal(throwingClockLimiter.check('198.51.100.89').allowed, false);

  // 4. Extended SSRF defenses: TEST-NET, benchmarking, IPv4-compat, SIIT, NAT64, 6to4, Unicode invisibles
  for (const ssrfUrl of [
    'https://192.0.0.1/hook',
    'https://192.0.2.1/hook',
    'https://198.18.0.1/hook',
    'https://198.51.100.1/hook',
    'https://203.0.113.1/hook',
    'https://[::169.254.169.254]/latest/meta-data/',
    'https://[::ffff:0:169.254.169.254]/latest/meta-data/',
    'https://[64:ff9b::169.254.169.254]/latest/meta-data/',
    'https://[64:ff9b:1::10.0.0.1]/hook',
    'https://[2002:a9fe:a9fe::1]/latest/meta-data/',
    'https://[2002:0a00:0001::1]/hook',
    'https://hooks.ex\u200Bample.com/alert',
    'https://hooks.\u202Eexample.com/alert',
  ]) {
    assert.equal(
      security.validateAlertWebhookUrl(ssrfUrl).ok,
      false,
      `expected extended SSRF URL ${JSON.stringify(ssrfUrl)} to be rejected`,
    );
  }
});
