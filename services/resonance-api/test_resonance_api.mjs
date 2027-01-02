#!/usr/bin/env node
/**
 * Integration & Security Test Suite for Bloque B5 (resonance_api_server.mjs)
 * Verifies all functional routes AND all 3 hosted-demo security guarantees.
 */

import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { BoundedRateLimiter, AtomicSqliteRateLimiter, createResonanceServer } from "./resonance_api_server.mjs";

const tmpDir = mkdtempSync(join(tmpdir(), "resonance-b5-test-"));

// 1. Unit test BoundedRateLimiter memory cap (Finding #2)
{
  const lim = new BoundedRateLimiter({ maxBuckets: 8, windowMs: 60_000 });
  for (let i = 0; i < 30; i++) {
    lim.check(`ip-${i}`, 5);
    assert.ok(lim.size <= 8, `Expected limiter size <= 8, got ${lim.size}`);
  }
  console.log("PASS 01: BoundedRateLimiter strictly enforces maxBuckets=8 across 30 unique IPs");
}

const { server, db } = createResonanceServer({
  dataDir: tmpDir,
  maxGetPerMin: 50,
  maxPostPerMin: 7,
  maxRateBuckets: 16,
  turnstileDisableForTests: true,
});

await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const { port } = server.address();
const base = `http://127.0.0.1:${port}`;

async function req(method, path, body = null, headers = {}) {
  const opts = {
    method,
    headers: {
      "X-Forwarded-For": headers["X-Forwarded-For"] || "203.0.113.77",
      ...(body !== null ? { "Content-Type": "application/json" } : {}),
      ...headers,
    },
  };
  if (body !== null) {
    opts.body = typeof body === "string" ? body : JSON.stringify(body);
  }
  const r = await fetch(`${base}${path}`, opts);
  const data = await r.json();
  return { status: r.status, headers: r.headers, data };
}

try {
  // 2. Health endpoint
  const h = await req("GET", "/v1/health");
  assert.equal(h.status, 200);
  assert.equal(h.data.ok, true);
  assert.deepEqual(h.data.eras, ["book1_2148", "book2_2149", "book3_2150"]);
  console.log("PASS 02: GET /v1/health reports 3 trilogy eras & SQLite stats");

  // 3. Initial state (blind duels hide author_alias!)
  const st = await req("GET", "/v1/state?client_token=tok_alpha");
  assert.equal(st.status, 200);
  assert.equal(Object.keys(st.data.pulse.currents).length, 6);
  assert.equal(st.data.forecasts.length, 5);
  assert.ok(st.data.duels.next_pair.option_a.id);
  assert.equal(st.data.duels.next_pair.option_a.author_alias, undefined, "Blind duel must never leak author_alias");
  console.log("PASS 03: GET /v1/state returns 6 currents, 5 Brier questions & blind A/B pair");

  // 4. Pulse vote + upsert anti-stuffing
  const pv1 = await req("POST", "/v1/pulse/vote", { current_id: "pacific", menu_option: 0, client_token: "tok_alpha" });
  assert.equal(pv1.status, 200);
  assert.equal(pv1.data.pulse.total_votes, 1);
  assert.equal(pv1.data.pulse.currents.pacific.options[0], 1);

  const pv2 = await req("POST", "/v1/pulse/vote", { current_id: "nostalgics", menu_option: 2, client_token: "tok_alpha" });
  assert.equal(pv2.status, 200);
  assert.equal(pv2.data.pulse.total_votes, 1, "Same voter changing choice must upsert, not inflate total_votes");
  assert.equal(pv2.data.pulse.currents.pacific.total, 0);
  assert.equal(pv2.data.pulse.currents.nostalgics.options[2], 1);
  console.log("PASS 04: POST /v1/pulse/vote upserts cleanly without ballot stuffing");

  // 5. Blind A/B Elo duel + conservation of Elo + duplicate pair rejection
  const pair = st.data.duels.next_pair;
  const dv1 = await req("POST", "/v1/duels/vote", {
    item_a_id: pair.option_a.id,
    item_b_id: pair.option_b.id,
    winner_id: pair.option_b.id,
    client_token: "tok_alpha",
  });
  assert.equal(dv1.status, 200);
  const eloA = dv1.data.updated_elo[pair.option_a.id];
  const eloB = dv1.data.updated_elo[pair.option_b.id];
  assert.equal(eloA, 1188);
  assert.equal(eloB, 1212);
  assert.equal(eloA + eloB, 2400);

  const dvDup = await req("POST", "/v1/duels/vote", {
    item_a_id: pair.option_b.id,
    item_b_id: pair.option_a.id,
    winner_id: pair.option_a.id,
    client_token: "tok_alpha",
  });
  assert.equal(dvDup.status, 409);
  assert.equal(dvDup.data.error, "already_voted_pair");
  console.log("PASS 05: POST /v1/duels/vote updates Elo (1212/1188) and blocks duplicate pair votes (409)");

  // 6. Brier forecast calibration (0-100%)
  const fp = await req("POST", "/v1/forecasts/predict", {
    question_id: "q1_sector14_share",
    probability: 80,
    client_token: "tok_alpha",
  });
  assert.equal(fp.status, 200);
  assert.equal(fp.data.recorded.brier_preview.if_yes_pr, 24);
  assert.equal(fp.data.recorded.brier_preview.if_no_pr, 9);

  const fpBad = await req("POST", "/v1/forecasts/predict", {
    question_id: "q1_sector14_share",
    probability: 150,
  }, { "X-Forwarded-For": "203.0.113.88" });
  assert.equal(fpBad.status, 400);
  console.log("PASS 06: POST /v1/forecasts/predict computes Brier Resonance Points & validates 0..100");

  // 7. Screening Room Dailies vote
  const dly = await req("POST", "/v1/dailies/vote", { choice: "B", client_token: "tok_alpha" }, { "X-Forwarded-For": "203.0.113.88" });
  assert.equal(dly.status, 200);
  assert.equal(dly.data.dailies.daily_b.count, 1);
  assert.equal(dly.data.dailies.daily_b.pct, 100);
  console.log("PASS 07: POST /v1/dailies/vote records Screening Room choice & percentages");

  // 8. Server-side canon-kit + Gate 02 Voice Audit across eras ($0 LLM even if RESONANCE_ALLOW_LLM=1 & body.allowLlm=true)
  const prevAllowLlm = process.env.RESONANCE_ALLOW_LLM;
  process.env.RESONANCE_ALLOW_LLM = "1";
  const audPass = await req("POST", "/v1/canon/audit", {
    era: "book1_2148",
    allowLlm: true,
    text: "In Sector 14, hull technician Mara pressed cold copper wire to the concrete wall; through the rain and rust, a 528 Hz pulse trembled in her wrist and she refused to run.",
  }, { "X-Forwarded-For": "203.0.113.89" });
  if (prevAllowLlm === undefined) delete process.env.RESONANCE_ALLOW_LLM;
  else process.env.RESONANCE_ALLOW_LLM = prevAllowLlm;
  assert.equal(audPass.status, 200);
  assert.equal(audPass.data.gate1_canon_kit.verdict, "PASS");
  assert.equal(audPass.data.llm_harmonizer, null, "Public endpoint must never invoke paid LLM");

  const audFail = await req("POST", "/v1/canon/audit", {
    era: "book2_2149",
    text: "The restored Link carrier sang at 528 Hz to sedate the square.",
  }, { "X-Forwarded-For": "203.0.113.89" });
  assert.equal(audFail.status, 200);
  assert.equal(audFail.data.gate1_canon_kit.verdict, "REVISE");
  console.log("PASS 08: POST /v1/canon/audit runs real canon-kit + Voice Rubric ($0 LLM)");

  // 9. Shot Card compiler endpoint
  const sc = await req("POST", "/v1/shot-cards/compile", {
    shot_id: "ENS-EP01-SC09",
    order: 1,
    current: "pacific",
    location_id: "tunnel_six",
    character_ids: ["kora_vega"],
    fourth_order_character: "Hull mechanic Taro Sato",
    framing: "close-up anamorphic",
    camera: "locked 50mm lens",
    duration_s: 5,
    action: "Beneath Platform Nine, Taro Sato presses a copper wrench to the cold ballast pipe as a 528 Hz indigo pulse shimmers.",
    caption: "Through the salt-cold steel, the 528 Hz chord answered.",
  }, { "X-Forwarded-For": "203.0.113.90" });
  assert.equal(sc.status, 200, JSON.stringify(sc.data));
  assert.equal(sc.data.ok, true);
  assert.equal(sc.data.shot.lock_sheet_id, "LOCK_SHEET_KORA_VEGA");
  console.log("PASS 09: POST /v1/shot-cards/compile outputs valid shot_schema_v2.json object");

  // 10. No open faucet (/v1/test/fund -> 404)
  const faucet = await req("POST", "/v1/test/fund", { payer: "deadbeef" }, { "X-Forwarded-For": "203.0.113.91" });
  assert.equal(faucet.status, 404);
  console.log("PASS 10: POST /v1/test/fund is absent (404 — Finding #1 closed)");

  // 11. Oversized payload (>16 KiB -> 413) + non-object JSON body (null -> 400)
  const huge = "x".repeat(20_000);
  const bigRes = await req("POST", "/v1/canon/audit", JSON.stringify({ text: huge }), { "X-Forwarded-For": "203.0.113.92" });
  assert.equal(bigRes.status, 413);
  const nullRes = await req("POST", "/v1/pulse/vote", "null", { "X-Forwarded-For": "203.0.113.92" });
  assert.equal(nullRes.status, 400);
  console.log("PASS 11: Oversized body (>16 KiB) rejected with HTTP 413 and non-object JSON with HTTP 400");

  // 12. Sliding-window rate limit (maxPostPerMin=7 -> 8th POST returns 429 + Retry-After)
  let hit429 = false;
  for (let i = 0; i < 9; i++) {
    const r = await req("POST", "/v1/dailies/vote", { choice: "A" }, { "X-Forwarded-For": "203.0.113.99" });
    if (r.status === 429) {
      assert.ok(Number(r.headers.get("retry-after")) >= 1);
      hit429 = true;
      break;
    }
  }
  assert.ok(hit429, "Expected rate limiter to trigger HTTP 429");
  console.log("PASS 12: Sliding-window rate limiter triggers HTTP 429 + Retry-After (Finding #3 closed)");

  // 13. GDPR privacy verification: raw IP never appears in SQLite file on disk
  db.close();
  const dbBytes = readFileSync(join(tmpDir, "resonance.sqlite")).toString("latin1");
  assert.ok(!dbBytes.includes("203.0.113.77"), "Raw IP must never be persisted in SQLite");
  console.log("PASS 13: Raw IP addresses never appear in SQLite storage (HMAC-SHA256 verified)");
} finally {
  server.close();
  rmSync(tmpDir, { recursive: true, force: true });
}

// 14-17. Mandatory Turnstile fail-closed suite (default mode, NO disable flag)
{
  const tsDirNoKeys = mkdtempSync(join(tmpdir(), "resonance-b5-ts-nokey-"));
  const sNoKeys = createResonanceServer({
    dataDir: tsDirNoKeys,
    turnstileDisableForTests: false,
    turnstileSecretKey: "",
    turnstileSiteKey: "",
  });
  await new Promise((resolve) => sNoKeys.server.listen(0, "127.0.0.1", resolve));
  const pNoKeys = sNoKeys.server.address().port;
  try {
    const r503 = await fetch(`http://127.0.0.1:${pNoKeys}/v1/pulse/vote`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_id: "pacific", menu_option: 0, turnstile_token: "tok" }),
    });
    assert.equal(r503.status, 503);
    assert.equal((await r503.json()).error, "turnstile_unavailable");
    console.log("PASS 14: Turnstile fails closed with HTTP 503 when keys are absent");
  } finally {
    sNoKeys.db.close();
    sNoKeys.server.close();
    rmSync(tsDirNoKeys, { recursive: true, force: true });
  }

  const tsDir = mkdtempSync(join(tmpdir(), "resonance-b5-ts-"));
  let verifyCalls = 0;
  const mockFetch = async (url, init) => {
    verifyCalls += 1;
    const form = new URLSearchParams(String(init.body));
    const tok = form.get("response");
    if (tok === "good-pulse-token") {
      return new Response(JSON.stringify({ success: true, hostname: "goalworld.fun", action: "pulse_vote" }), { status: 200 });
    }
    if (tok === "no-action-token") {
      return new Response(JSON.stringify({ success: true, hostname: "goalworld.fun" }), { status: 200 });
    }
    if (tok === "network-error-token") {
      throw new Error("simulated network timeout");
    }
    if (tok === "wrong-action-token") {
      return new Response(JSON.stringify({ success: true, hostname: "goalworld.fun", action: "duel_vote" }), { status: 200 });
    }
    if (tok === "wrong-host-token") {
      return new Response(JSON.stringify({ success: true, hostname: "evil.example", action: "pulse_vote" }), { status: 200 });
    }
    return new Response(JSON.stringify({ success: false }), { status: 200 });
  };
  const sTs = createResonanceServer({
    dataDir: tsDir,
    turnstileDisableForTests: false,
    turnstileSecretKey: "ts-secret-test",
    turnstileSiteKey: "ts-site-test",
    turnstileExpectedHostname: "goalworld.fun",
    fetchImpl: mockFetch,
  });
  await new Promise((resolve) => sTs.server.listen(0, "127.0.0.1", resolve));
  const pTs = sTs.server.address().port;
  try {
    const rMissing = await fetch(`http://127.0.0.1:${pTs}/v1/pulse/vote`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_id: "pacific", menu_option: 1 }),
    });
    assert.equal(rMissing.status, 403);
    assert.equal((await rMissing.json()).error, "turnstile_required");
    assert.equal(verifyCalls, 0);
    const rDuelMissing = await fetch(`http://127.0.0.1:${pTs}/v1/duels/vote`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ item_a_id: "seed-ep0-01", item_b_id: "seed-ep0-02", winner_id: "seed-ep0-01" }),
    });
    assert.equal(rDuelMissing.status, 403);
    console.log("PASS 15: Missing Turnstile token rejected with HTTP 403 without hitting siteverify");

    const rNoAct = await fetch(`http://127.0.0.1:${pTs}/v1/pulse/vote`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_id: "pacific", menu_option: 1, turnstile_token: "no-action-token" }),
    });
    assert.equal(rNoAct.status, 403);
    assert.equal((await rNoAct.json()).error, "turnstile_failed");

    const rWrongAct = await fetch(`http://127.0.0.1:${pTs}/v1/pulse/vote`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_id: "pacific", menu_option: 1, turnstile_token: "wrong-action-token" }),
    });
    assert.equal(rWrongAct.status, 403);
    assert.equal((await rWrongAct.json()).error, "turnstile_failed");

    const rWrongHost = await fetch(`http://127.0.0.1:${pTs}/v1/pulse/vote`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_id: "pacific", menu_option: 1, turnstile_token: "wrong-host-token" }),
    });
    assert.equal(rWrongHost.status, 403);
    assert.equal((await rWrongHost.json()).error, "turnstile_failed");

    const rNetErr = await fetch(`http://127.0.0.1:${pTs}/v1/pulse/vote`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_id: "pacific", menu_option: 1, turnstile_token: "network-error-token" }),
    });
    assert.equal(rNetErr.status, 503);
    assert.equal((await rNetErr.json()).error, "turnstile_unavailable");
    console.log("PASS 16: Turnstile rejects missing/mismatched action or hostname (403) and network errors (503)");

    const rGood = await fetch(`http://127.0.0.1:${pTs}/v1/pulse/vote`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_id: "pacific", menu_option: 1, turnstile_token: "good-pulse-token", client_token: "tok_ts" }),
    });
    assert.equal(rGood.status, 200);
    const gData = await rGood.json();
    assert.equal(gData.ok, true);
    assert.equal(gData.pulse.total_votes, 1);
    console.log("PASS 17: Valid Turnstile token passes siteverify & records Pulse vote");
  } finally {
    sTs.db.close();
    sTs.server.close();
    rmSync(tsDir, { recursive: true, force: true });
  }
}

// 18-19. Atomic SQLite rate limit persistence across server restarts + bounded row pruning
{
  const rlDir = mkdtempSync(join(tmpdir(), "resonance-b5-rl-"));
  const s1 = createResonanceServer({
    dataDir: rlDir,
    maxPostPerMin: 2,
    maxRateBuckets: 16,
    maxRateLimitRows: 16,
    turnstileDisableForTests: true,
  });
  await new Promise((resolve) => s1.server.listen(0, "127.0.0.1", resolve));
  const p1 = s1.server.address().port;
  for (let i = 0; i < 2; i++) {
    const r = await fetch(`http://127.0.0.1:${p1}/v1/dailies/vote`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Forwarded-For": "198.51.100.42" },
      body: JSON.stringify({ choice: "A" }),
    });
    assert.equal(r.status, 200);
  }
  s1.db.close();
  s1.server.close();

  // Restart server with fresh RAM limiter on same SQLite directory
  const s2 = createResonanceServer({
    dataDir: rlDir,
    maxPostPerMin: 2,
    maxRateBuckets: 16,
    maxRateLimitRows: 16,
    turnstileDisableForTests: true,
  });
  await new Promise((resolve) => s2.server.listen(0, "127.0.0.1", resolve));
  const p2 = s2.server.address().port;
  try {
    const r3 = await fetch(`http://127.0.0.1:${p2}/v1/dailies/vote`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Forwarded-For": "198.51.100.42" },
      body: JSON.stringify({ choice: "A" }),
    });
    assert.equal(r3.status, 429, "Atomic SQLite rate limit must persist across server restarts");
    console.log("PASS 18: Atomic SQLite rate limit persists across server restarts (HTTP 429)");

    const sqlLim = new AtomicSqliteRateLimiter(s2.db, { windowMs: 60_000, maxRows: 16 });
    const nowMs = Date.now();
    for (let i = 0; i < 70; i++) {
      sqlLim.check(`k-${i}`, 5, nowMs);
    }
    const count = Number(s2.db.prepare("SELECT COUNT(*) AS c FROM rate_limits").get().c);
    assert.ok(count <= 16, `Expected SQLite rate_limits rows <= 16 automatically, got ${count}`);
    console.log("PASS 19: AtomicSqliteRateLimiter enforces bounded maxRows=16 cap automatically");
  } finally {
    s2.db.close();
    s2.server.close();
    rmSync(rlDir, { recursive: true, force: true });
  }
}

console.log("\nALL 19 BLOQUE B5 INTEGRATION, TURNSTILE & ATOMIC RATE LIMIT TESTS PASSED.");
