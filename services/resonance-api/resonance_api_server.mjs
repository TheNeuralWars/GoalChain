#!/usr/bin/env node
/**
 * Bloque B5 — The Resonance Public Pulse, Blind A/B Elo Duels & Brier Forecast API
 *
 * Security & resource guarantees (closes hosted-demo findings #1, #2, #3):
 *  1. No open faucet (/v1/test/fund does not exist) and $0 LLM spend on public endpoints.
 *  2. Strictly bounded RAM: BoundedRateLimiter evicts via LRU cap (maxBuckets) + TTL;
 *     request bodies abort at MAX_BODY_BYTES (16 KiB -> HTTP 413); persistent state lives
 *     in SQLite WAL on disk.
 *  3. Sliding-window rate limiting on all GET and POST routes (HTTP 429 + Retry-After).
 *  4. GDPR-clean privacy: raw IP addresses are never stored on disk — only HMAC-SHA256
 *     voter fingerprints keyed with a 0600 local random salt.
 */

import http from "node:http";
import { createHmac, randomBytes } from "node:crypto";
import { chmodSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { ERAS, loadAuditorCanon, auditSubmission } from "./master_voice_auditor.mjs";
import { loadCompilerContext, compileShotCard } from "./compile_shot_card.mjs";

export const MAX_BODY_BYTES = 16 * 1024;

export const CURRENTS_META = {
  europa: { name: "European Federation", act: "Act I", options: 3 },
  ubuntu: { name: "Ubuntu Movement", act: "Act I", options: 3 },
  pacific: { name: "Submerged Pacific", act: "Act II", options: 3 },
  antarctic: { name: "Antarctic Station", act: "Act II", options: 3 },
  harmony: { name: "Harmony Collective · Neo-Kyoto", act: "Act II–III", options: 3 },
  nostalgics: { name: "Link Nostalgics · 432 Hz", act: "Dissent", options: 3 },
};

const SEED_DUEL_ITEMS = [
  {
    id: "seed-ep0-01",
    era: "book1_2148",
    current_id: "ubuntu",
    kind: "epigraph",
    author_alias: "Archive_S14_A",
    text: "In Sector 14 we kept broken iron watches because they lost two seconds every winter—proof that time still belonged to bone and rust, not to the 432 Hz tower.",
  },
  {
    id: "seed-ep0-02",
    era: "book2_2149",
    current_id: "pacific",
    kind: "epigraph",
    author_alias: "Pelagic_09",
    text: "Two thousand meters below Platform Nine, salt water blocks every corporate satellite, yet the 528 Hz chord still climbs the copper ballast pipes like warm rain.",
  },
  {
    id: "seed-ep0-03",
    era: "book2_2149",
    current_id: "europa",
    kind: "epigraph",
    author_alias: "Geneva_Clerk",
    text: "When the Geneva relays went dark, eight thousand citizens sat in the snow outside the clinic—not asking for food, only begging someone to name the grief they finally felt.",
  },
  {
    id: "seed-ep0-04",
    era: "book2_2149",
    current_id: "nostalgics",
    kind: "epigraph",
    author_alias: "Quiet_432",
    text: "You call 528 Hz freedom because your dead stay silent; try surviving one unbuffered night inside a skull that remembers every mistake in sharp, bleeding color.",
  },
  {
    id: "seed-ep0-05",
    era: "book2_2149",
    current_id: "antarctic",
    kind: "epigraph",
    author_alias: "Ross_Lab_04",
    text: "Ice cores drilled forty meters under Ross Station began humming before our instruments did; the quartz lattice answered the deep-space pulse three hours ahead of dawn.",
  },
  {
    id: "seed-ep0-06",
    era: "book3_2150",
    current_id: "harmony",
    kind: "epigraph",
    author_alias: "Kyoto_Chorus",
    text: "Ten million waking minds do not sound like a machine; they sound like wind crossing wet cedar—each voice slightly off-pitch, refusing to dissolve into one.",
  },
];

const SEED_FORECAST_QUESTIONS = [
  {
    id: "q1_sector14_share",
    category: "World Territory",
    prompt: "In Season 0 curation, will more accepted reader chronicles be set in Sector 14's undercity than in Neo-Citania's Residential Rings?",
    resolution_note: "Resolved by official Table 1 count.",
  },
  {
    id: "q2_canonkit_first_pass",
    category: "Continuity Rigor",
    prompt: "Of the first 20 community submissions checked by canon-kit, will at least 40% pass deterministic continuity on the first try without REVISE?",
    resolution_note: "Resolved by public report_hash log of the first 20 entries.",
  },
  {
    id: "q3_lorekeeper_vs_chronicler",
    category: "Company Roles",
    prompt: "When rotating roles open, will more participants apply as Lorekeepers (continuity auditors) than as Chroniclers (scene authors)?",
    resolution_note: "Resolved by role sign-up tally at Horizon 0 close.",
  },
  {
    id: "q4_harmony_vs_nostalgics",
    category: "Global Currents",
    prompt: "Across Episode 0 Pulse votes, will the dissenting Link Nostalgics (432 Hz) attract at least 15% of total faction alignments?",
    resolution_note: "Resolved by live Episode 0 Pulse tally at Season 1 launch.",
  },
  {
    id: "q5_dailies_528_lead",
    category: "Screening Room",
    prompt: "In the Episode 0 Screening Room vote, will Daily B (528 Hz Harmonic Listening) finish ahead of Daily A (432 Hz Cold Severance)?",
    resolution_note: "Resolved by Episode 0 Screening Room cut lock.",
  },
];

export class BoundedRateLimiter {
  constructor({ maxBuckets = 4096, windowMs = 60_000 } = {}) {
    this.maxBuckets = maxBuckets;
    this.windowMs = windowMs;
    this.buckets = new Map();
  }

  get size() {
    return this.buckets.size;
  }

  sweep(now = Date.now()) {
    for (const [key, entry] of this.buckets) {
      if (now >= entry.resetAt) this.buckets.delete(key);
    }
  }

  check(key, limit, now = Date.now()) {
    let entry = this.buckets.get(key);
    if (entry && now >= entry.resetAt) {
      this.buckets.delete(key);
      entry = undefined;
    }
    if (!entry) {
      if (this.buckets.size >= this.maxBuckets) {
        this.sweep(now);
        while (this.buckets.size >= this.maxBuckets) {
          const oldestKey = this.buckets.keys().next().value;
          if (oldestKey === undefined) break;
          this.buckets.delete(oldestKey);
        }
      }
      entry = { count: 0, resetAt: now + this.windowMs };
    } else {
      // Refresh LRU position
      this.buckets.delete(key);
    }
    entry.count += 1;
    this.buckets.set(key, entry);
    const remaining = Math.max(0, limit - entry.count);
    const retryAfterSec = Math.max(1, Math.ceil((entry.resetAt - now) / 1000));
    return {
      allowed: entry.count <= limit,
      remaining,
      retryAfterSec,
    };
  }
}

function loadOrCreateSalt(saltPath) {
  mkdirSync(dirname(saltPath), { recursive: true, mode: 0o700 });
  if (existsSync(saltPath)) {
    return readFileSync(saltPath);
  }
  const salt = randomBytes(32);
  writeFileSync(saltPath, salt, { mode: 0o600 });
  try {
    chmodSync(saltPath, 0o600);
  } catch {}
  return salt;
}

export function computeBrierPoints(probPct) {
  const p = Math.max(0, Math.min(100, Number(probPct))) / 100;
  return {
    if_yes_pr: Math.max(0, Math.round(25 * (1 - Math.pow(1 - p, 2)))),
    if_no_pr: Math.max(0, Math.round(25 * (1 - Math.pow(0 - p, 2)))),
  };
}

function initDb(dbPath) {
  mkdirSync(dirname(dbPath), { recursive: true, mode: 0o700 });
  const db = new DatabaseSync(dbPath);
  db.exec(`
    PRAGMA journal_mode = WAL;
    PRAGMA synchronous = NORMAL;
    PRAGMA busy_timeout = 3000;
    PRAGMA foreign_keys = ON;

    CREATE TABLE IF NOT EXISTS pulse_votes (
      voter_hash TEXT NOT NULL,
      episode_id TEXT NOT NULL DEFAULT 'ep0',
      current_id TEXT NOT NULL,
      menu_option INTEGER NOT NULL,
      updated_at TEXT NOT NULL,
      PRIMARY KEY (voter_hash, episode_id)
    );

    CREATE TABLE IF NOT EXISTS seed_items (
      id TEXT PRIMARY KEY,
      era TEXT NOT NULL,
      current_id TEXT NOT NULL,
      kind TEXT NOT NULL,
      author_alias TEXT NOT NULL,
      text TEXT NOT NULL,
      elo REAL NOT NULL DEFAULT 1200.0,
      matches INTEGER NOT NULL DEFAULT 0,
      wins INTEGER NOT NULL DEFAULT 0
    );

    CREATE TABLE IF NOT EXISTS duel_votes (
      voter_hash TEXT NOT NULL,
      pair_key TEXT NOT NULL,
      item_a_id TEXT NOT NULL,
      item_b_id TEXT NOT NULL,
      winner_id TEXT NOT NULL,
      created_at TEXT NOT NULL,
      PRIMARY KEY (voter_hash, pair_key)
    );

    CREATE TABLE IF NOT EXISTS forecast_questions (
      id TEXT PRIMARY KEY,
      category TEXT NOT NULL,
      prompt TEXT NOT NULL,
      resolution_note TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS forecast_predictions (
      voter_hash TEXT NOT NULL,
      question_id TEXT NOT NULL,
      probability INTEGER NOT NULL CHECK (probability >= 0 AND probability <= 100),
      updated_at TEXT NOT NULL,
      PRIMARY KEY (voter_hash, question_id)
    );

    CREATE TABLE IF NOT EXISTS dailies_votes (
      voter_hash TEXT NOT NULL,
      episode_id TEXT NOT NULL DEFAULT 'ep0',
      choice TEXT NOT NULL CHECK (choice IN ('A', 'B')),
      updated_at TEXT NOT NULL,
      PRIMARY KEY (voter_hash, episode_id)
    );

    CREATE TABLE IF NOT EXISTS rate_limits (
      bucket_key TEXT PRIMARY KEY,
      window_start INTEGER NOT NULL,
      count INTEGER NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_rate_limits_window ON rate_limits (window_start);
  `);

  const insertSeed = db.prepare(`
    INSERT OR IGNORE INTO seed_items (id, era, current_id, kind, author_alias, text, elo, matches, wins)
    VALUES (?, ?, ?, ?, ?, ?, 1200.0, 0, 0)
  `);
  for (const item of SEED_DUEL_ITEMS) {
    insertSeed.run(item.id, item.era, item.current_id, item.kind, item.author_alias, item.text);
  }

  const insertQ = db.prepare(`
    INSERT OR REPLACE INTO forecast_questions (id, category, prompt, resolution_note)
    VALUES (?, ?, ?, ?)
  `);
  for (const q of SEED_FORECAST_QUESTIONS) {
    insertQ.run(q.id, q.category, q.prompt, q.resolution_note);
  }

  return db;
}

function readJsonBody(req, maxBytes = MAX_BODY_BYTES) {
  return new Promise((resolve, reject) => {
    const contentLength = Number(req.headers?.["content-length"] || 0);
    if (Number.isFinite(contentLength) && contentLength > maxBytes) {
      const err = new Error("Payload exceeds 16 KiB limit");
      err.statusCode = 413;
      req.pause();
      reject(err);
      return;
    }
    const chunks = [];
    let total = 0;
    let aborted = false;
    req.on("data", (chunk) => {
      if (aborted) return;
      total += chunk.length;
      if (total > maxBytes) {
        aborted = true;
        const err = new Error("Payload exceeds 16 KiB limit");
        err.statusCode = 413;
        req.pause();
        reject(err);
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      if (aborted) return;
      try {
        const raw = Buffer.concat(chunks).toString("utf8").trim();
        const parsed = raw ? JSON.parse(raw) : {};
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          const err = new Error("JSON body must be an object");
          err.statusCode = 400;
          reject(err);
          return;
        }
        resolve(parsed);
      } catch {
        const err = new Error("Invalid JSON body");
        err.statusCode = 400;
        reject(err);
      }
    });
    req.on("error", (e) => {
      if (!aborted) reject(e);
    });
  });
}

export class AtomicSqliteRateLimiter {
  constructor(db, { windowMs = 60_000, maxRows = 16_384 } = {}) {
    this.db = db;
    this.windowSec = Math.max(1, Math.ceil(windowMs / 1000));
    this.maxRows = Math.max(16, maxRows);
    this._checks = 0;
    this._upsertStmt = db.prepare(`
      INSERT INTO rate_limits (bucket_key, window_start, count) VALUES (?, ?, 1)
      ON CONFLICT(bucket_key) DO UPDATE SET
        count = CASE WHEN ? - rate_limits.window_start >= ? THEN 1 ELSE MIN(rate_limits.count + 1, ?) END,
        window_start = CASE WHEN ? - rate_limits.window_start >= ? THEN ? ELSE rate_limits.window_start END
      RETURNING window_start, count
    `);
    this._pruneExpiredStmt = db.prepare(`DELETE FROM rate_limits WHERE ? - window_start >= ?`);
    this._countStmt = db.prepare(`SELECT COUNT(*) AS c FROM rate_limits`);
    this._pruneLowestStmt = db.prepare(`
      DELETE FROM rate_limits WHERE bucket_key IN (
        SELECT bucket_key FROM rate_limits ORDER BY count ASC, window_start ASC LIMIT ?
      )
    `);
  }

  check(bucketKey, limit, nowMs = Date.now()) {
    const nowSec = Math.floor(nowMs / 1000);
    const row = this._upsertStmt.get(
      bucketKey,
      nowSec,
      nowSec,
      this.windowSec,
      limit + 1,
      nowSec,
      this.windowSec,
      nowSec
    );
    const count = Number(row.count);
    const windowStart = Number(row.window_start);
    this._checks += 1;
    if (count === 1 || this._checks % 64 === 0) {
      this.prune(nowSec);
    }
    const remaining = Math.max(0, limit - count);
    const retryAfterSec = Math.max(1, windowStart + this.windowSec - nowSec);
    return {
      allowed: count <= limit,
      remaining,
      retryAfterSec,
    };
  }

  prune(nowSec = Math.floor(Date.now() / 1000)) {
    this._pruneExpiredStmt.run(nowSec, this.windowSec);
    const total = Number(this._countStmt.get().c);
    if (total > this.maxRows) {
      this._pruneLowestStmt.run(total - this.maxRows);
    }
  }
}

export const TURNSTILE_POST_ACTIONS = {
  "/v1/pulse/vote": "pulse_vote",
  "/v1/duels/vote": "duel_vote",
  "/v1/forecasts/predict": "forecast_predict",
  "/v1/dailies/vote": "daily_vote",
  "/v1/canon/audit": "canon_audit",
  "/v1/shot-cards/compile": "shot_compile",
};

export function createResonanceServer(opts = {}) {
  const dataDir = opts.dataDir || "/data/shared-memory/fractured-code/resonance/data";
  const dbPath = opts.dbPath || join(dataDir, "resonance.sqlite");
  const saltPath = opts.saltPath || join(dataDir, ".voter_hmac_salt");
  const maxGetPerMin = opts.maxGetPerMin ?? 60;
  const maxPostPerMin = opts.maxPostPerMin ?? 20;
  const rateWindowMs = opts.rateWindowMs ?? 60_000;
  const limiter = new BoundedRateLimiter({
    maxBuckets: opts.maxRateBuckets ?? 4096,
    windowMs: rateWindowMs,
  });

  const turnstileDisableForTests =
    opts.turnstileDisableForTests === true ||
    (opts.turnstileDisableForTests !== false && process.env.TURNSTILE_DISABLE_FOR_TESTS === "true");
  const turnstileRequired = !turnstileDisableForTests;
  const turnstileSecretKey = opts.turnstileSecretKey ?? process.env.TURNSTILE_SECRET_KEY ?? "";
  const turnstileSiteKey = opts.turnstileSiteKey ?? process.env.TURNSTILE_SITE_KEY ?? "";
  const turnstileExpectedHostname = opts.turnstileExpectedHostname ?? process.env.TURNSTILE_HOSTNAME ?? "";
  const fetchImpl = opts.fetchImpl || globalThis.fetch;

  const salt = loadOrCreateSalt(saltPath);
  const db = initDb(dbPath);
  const sqliteLimiter = new AtomicSqliteRateLimiter(db, {
    windowMs: rateWindowMs,
    maxRows: opts.maxRateLimitRows ?? 16_384,
  });
  const auditorCanon = loadAuditorCanon(opts.canonPath);
  const compilerCtx = loadCompilerContext();

  async function verifyTurnstile(body, action, clientIp) {
    if (!turnstileRequired) return null;
    if (!turnstileSecretKey || !turnstileSiteKey) {
      return { status: 503, payload: { ok: false, error: "turnstile_unavailable", message: "Verification is temporarily unavailable." } };
    }
    const token = body?.turnstile_token;
    if (typeof token !== "string" || !token || token.length > 2048) {
      return { status: 403, payload: { ok: false, error: "turnstile_required", message: "Complete the verification and try again." } };
    }
    try {
      const form = new URLSearchParams({
        secret: turnstileSecretKey,
        response: token,
        remoteip: clientIp,
      });
      const resp = await fetchImpl("https://challenges.cloudflare.com/turnstile/v0/siteverify", {
        method: "POST",
        body: form,
        signal: AbortSignal.timeout(5000),
      });
      const data = await resp.json();
      const hostOk = !turnstileExpectedHostname || data?.hostname === turnstileExpectedHostname;
      const actionOk = data?.action === action;
      if (!resp.ok || data?.success !== true || !hostOk || !actionOk) {
        return { status: 403, payload: { ok: false, error: "turnstile_failed", message: "Verification failed. Please try again." } };
      }
      return null;
    } catch {
      return { status: 503, payload: { ok: false, error: "turnstile_unavailable", message: "Verification is temporarily unavailable." } };
    }
  }

  function hashIpOnly(ip) {
    return createHmac("sha256", salt).update(`ip:${ip}`).digest("hex").slice(0, 32);
  }

  function hashVoter(ip, clientToken = "") {
    const cleanToken = String(clientToken || "").replace(/[^a-zA-Z0-9_-]/g, "").slice(0, 48);
    return createHmac("sha256", salt).update(`v1:${ip}|${cleanToken}`).digest("hex");
  }

  function isTrustedProxyIp(remoteAddr) {
    if (!remoteAddr) return false;
    const addr = remoteAddr.replace(/^::ffff:/, "");
    return (
      addr === "127.0.0.1" ||
      addr === "::1" ||
      addr.startsWith("10.") ||
      addr.startsWith("172.18.") ||
      addr.startsWith("172.17.") ||
      addr.startsWith("192.168.")
    );
  }

  function extractClientIp(req) {
    const remoteAddr = req.socket?.remoteAddress || "127.0.0.1";
    const trustProxy = opts.trustProxy ?? (process.env.TRUST_PROXY !== "0" && isTrustedProxyIp(remoteAddr));
    if (trustProxy) {
      const cf = req.headers["cf-connecting-ip"];
      if (typeof cf === "string" && cf.trim()) return cf.trim();
      const xff = req.headers["x-forwarded-for"];
      if (typeof xff === "string" && xff.trim()) return xff.split(",")[0].trim();
    }
    return remoteAddr;
  }

  function getPulseSummary() {
    const rows = db.prepare(`
      SELECT current_id, menu_option, COUNT(*) AS cnt
      FROM pulse_votes WHERE episode_id = 'ep0'
      GROUP BY current_id, menu_option
    `).all();
    const currents = {};
    let totalVotes = 0;
    for (const [cid, meta] of Object.entries(CURRENTS_META)) {
      currents[cid] = { name: meta.name, act: meta.act, total: 0, options: [0, 0, 0] };
    }
    for (const r of rows) {
      if (currents[r.current_id] && r.menu_option >= 0 && r.menu_option < 3) {
        const n = Number(r.cnt);
        currents[r.current_id].options[r.menu_option] += n;
        currents[r.current_id].total += n;
        totalVotes += n;
      }
    }
    return { total_votes: totalVotes, currents };
  }

  function pickBlindDuelPair(voterHash = "") {
    const allItems = db.prepare(`
      SELECT id, era, current_id, kind, text, matches
      FROM seed_items
      ORDER BY matches ASC, id ASC
    `).all();
    if (allItems.length < 2) return null;

    let votedPairs = new Set();
    if (voterHash) {
      const seen = db.prepare(`SELECT pair_key FROM duel_votes WHERE voter_hash = ?`).all(voterHash);
      votedPairs = new Set(seen.map((r) => r.pair_key));
    }

    for (let i = 0; i < allItems.length; i++) {
      for (let j = i + 1; j < allItems.length; j++) {
        const a = allItems[i];
        const b = allItems[j];
        const pairKey = [a.id, b.id].sort().join("::");
        if (!votedPairs.has(pairKey)) {
          return {
            pair_key: pairKey,
            option_a: { id: a.id, era: a.era, current_id: a.current_id, kind: a.kind, text: a.text },
            option_b: { id: b.id, era: b.era, current_id: b.current_id, kind: b.kind, text: b.text },
          };
        }
      }
    }
    const [a, b] = allItems;
    return {
      pair_key: [a.id, b.id].sort().join("::"),
      all_pairs_voted: true,
      option_a: { id: a.id, era: a.era, current_id: a.current_id, kind: a.kind, text: a.text },
      option_b: { id: b.id, era: b.era, current_id: b.current_id, kind: b.kind, text: b.text },
    };
  }

  function getDuelsMeta(voterHash = "") {
    const totalDuels = Number(db.prepare(`SELECT COUNT(*) AS c FROM duel_votes`).get().c);
    const topItems = db.prepare(`
      SELECT id, era, current_id, ROUND(elo, 1) AS elo, matches
      FROM seed_items ORDER BY elo DESC, matches DESC LIMIT 3
    `).all();
    return {
      total_duels: totalDuels,
      top_standings_blind: topItems,
      next_pair: pickBlindDuelPair(voterHash),
    };
  }

  function getForecastsSummary() {
    const qs = db.prepare(`SELECT id, category, prompt, resolution_note FROM forecast_questions ORDER BY id ASC`).all();
    const aggRows = db.prepare(`
      SELECT question_id, COUNT(*) AS cnt, ROUND(AVG(probability), 1) AS avg_prob
      FROM forecast_predictions GROUP BY question_id
    `).all();
    const byQ = Object.fromEntries(aggRows.map((r) => [r.question_id, r]));
    return qs.map((q) => {
      const st = byQ[q.id];
      return {
        id: q.id,
        category: q.category,
        prompt: q.prompt,
        resolution_note: q.resolution_note,
        predictions_count: st ? Number(st.cnt) : 0,
        community_mean_pct: st ? Number(st.avg_prob) : 50,
      };
    });
  }

  function getDailiesSummary() {
    const rows = db.prepare(`
      SELECT choice, COUNT(*) AS cnt FROM dailies_votes WHERE episode_id = 'ep0' GROUP BY choice
    `).all();
    let countA = 0;
    let countB = 0;
    for (const r of rows) {
      if (r.choice === "A") countA = Number(r.cnt);
      if (r.choice === "B") countB = Number(r.cnt);
    }
    const total = countA + countB;
    return {
      total_votes: total,
      daily_a: { count: countA, pct: total ? Math.round((countA * 100) / total) : 50 },
      daily_b: { count: countB, pct: total ? 100 - Math.round((countA * 100) / total) : 50 },
    };
  }

  function sendJson(res, status, payload, extraHeaders = {}) {
    const body = JSON.stringify(payload);
    res.writeHead(status, {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      ...extraHeaders,
    });
    res.end(body);
  }

  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url || "/", "http://localhost");
    const path = url.pathname.replace(/^\/api\/resonance/, "") || "/";
    const method = (req.method || "GET").toUpperCase();

    if (method === "OPTIONS") {
      res.writeHead(204, {
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type",
        "Max-Age": "86400",
      });
      res.end();
      return;
    }

    const clientIp = extractClientIp(req);
    const ipBucketKey = `${method === "GET" ? "G" : "P"}:${hashIpOnly(clientIp)}`;
    const limit = method === "GET" ? maxGetPerMin : maxPostPerMin;
    let rlHeaders = {};
    try {
      const ramRl = limiter.check(ipBucketKey, limit);
      if (!ramRl.allowed) {
        sendJson(
          res,
          429,
          { ok: false, error: "rate_limit_exceeded", retry_after_seconds: ramRl.retryAfterSec },
          { "Retry-After": String(ramRl.retryAfterSec), "X-RateLimit-Remaining": "0" }
        );
        return;
      }
      const sqlRl = sqliteLimiter.check(ipBucketKey, limit);
      if (!sqlRl.allowed) {
        sendJson(
          res,
          429,
          { ok: false, error: "rate_limit_exceeded", retry_after_seconds: sqlRl.retryAfterSec },
          { "Retry-After": String(sqlRl.retryAfterSec), "X-RateLimit-Remaining": "0" }
        );
        return;
      }
      rlHeaders = { "X-RateLimit-Remaining": String(Math.min(ramRl.remaining, sqlRl.remaining)) };
      if (method === "GET" && (path === "/health" || path === "/v1/health")) {
        const pulse = Number(db.prepare(`SELECT COUNT(*) AS c FROM pulse_votes`).get().c);
        const duels = Number(db.prepare(`SELECT COUNT(*) AS c FROM duel_votes`).get().c);
        const forecasts = Number(db.prepare(`SELECT COUNT(*) AS c FROM forecast_predictions`).get().c);
        const dailies = Number(db.prepare(`SELECT COUNT(*) AS c FROM dailies_votes`).get().c);
        const rlRows = Number(db.prepare(`SELECT COUNT(*) AS c FROM rate_limits`).get().c);
        sendJson(res, 200, {
          ok: true,
          service: "resonance-api",
          version: "0.2.0",
          canon_id: auditorCanon.raw.id,
          canon_version: auditorCanon.raw.version,
          eras: Object.keys(ERAS),
          turnstile_required: turnstileRequired,
          turnstile_configured: Boolean(turnstileSecretKey && turnstileSiteKey),
          rate_limit_backend: "sqlite_atomic+lru_ram",
          rate_limiter_buckets: limiter.size,
          rate_limiter_sqlite_rows: rlRows,
          stats: { pulse_votes: pulse, duel_votes: duels, forecast_predictions: forecasts, dailies_votes: dailies },
        }, rlHeaders);
        return;
      }

      if (method === "GET" && path === "/v1/state") {
        const token = url.searchParams.get("client_token") || "";
        const voterHash = hashVoter(clientIp, token);
        sendJson(res, 200, {
          ok: true,
          episode: "ep0",
          eras: ERAS,
          turnstile_required: turnstileRequired,
          turnstile_site_key: turnstileSiteKey || null,
          pulse: getPulseSummary(),
          duels: getDuelsMeta(voterHash),
          forecasts: getForecastsSummary(),
          dailies: getDailiesSummary(),
        }, rlHeaders);
        return;
      }

      let body = null;
      if (method === "POST" && TURNSTILE_POST_ACTIONS[path]) {
        body = await readJsonBody(req);
        const tsErr = await verifyTurnstile(body, TURNSTILE_POST_ACTIONS[path], clientIp);
        if (tsErr) {
          sendJson(res, tsErr.status, tsErr.payload, rlHeaders);
          return;
        }
      }

      if (method === "POST" && path === "/v1/pulse/vote") {
        const currentId = String(body.current_id || "");
        const menuOption = Number(body.menu_option);
        if (!CURRENTS_META[currentId] || !Number.isInteger(menuOption) || menuOption < 0 || menuOption > 2) {
          sendJson(res, 400, { ok: false, error: "invalid_pulse_vote", message: "Expected valid current_id and menu_option 0..2" }, rlHeaders);
          return;
        }
        const voterHash = hashVoter(clientIp, body.client_token);
        db.prepare(`
          INSERT INTO pulse_votes (voter_hash, episode_id, current_id, menu_option, updated_at)
          VALUES (?, 'ep0', ?, ?, ?)
          ON CONFLICT(voter_hash, episode_id) DO UPDATE SET
            current_id = excluded.current_id,
            menu_option = excluded.menu_option,
            updated_at = excluded.updated_at
        `).run(voterHash, currentId, menuOption, new Date().toISOString());

        sendJson(res, 200, {
          ok: true,
          recorded: { current_id: currentId, menu_option: menuOption },
          pulse: getPulseSummary(),
        }, rlHeaders);
        return;
      }

      if (method === "POST" && path === "/v1/duels/vote") {
        const idA = String(body.item_a_id || "");
        const idB = String(body.item_b_id || "");
        const winnerId = String(body.winner_id || "");
        if (!idA || !idB || idA === idB || (winnerId !== idA && winnerId !== idB)) {
          sendJson(res, 400, { ok: false, error: "invalid_duel_vote" }, rlHeaders);
          return;
        }
        const voterHash = hashVoter(clientIp, body.client_token);
        const pairKey = [idA, idB].sort().join("::");

        let duplicateVote = false;
        let newEloA = 0;
        let newEloB = 0;
        db.exec("BEGIN IMMEDIATE");
        try {
          const existing = db.prepare(`SELECT 1 FROM duel_votes WHERE voter_hash = ? AND pair_key = ?`).get(voterHash, pairKey);
          if (existing) {
            duplicateVote = true;
            db.exec("ROLLBACK");
          } else {
            const itemA = db.prepare(`SELECT id, elo FROM seed_items WHERE id = ?`).get(idA);
            const itemB = db.prepare(`SELECT id, elo FROM seed_items WHERE id = ?`).get(idB);
            if (!itemA || !itemB) {
              db.exec("ROLLBACK");
              sendJson(res, 404, { ok: false, error: "seed_item_not_found" }, rlHeaders);
              return;
            }
            const K = 24;
            const expectedA = 1 / (1 + Math.pow(10, (Number(itemB.elo) - Number(itemA.elo)) / 400));
            const expectedB = 1 - expectedA;
            const scoreA = winnerId === idA ? 1 : 0;
            const scoreB = 1 - scoreA;
            newEloA = Number((Number(itemA.elo) + K * (scoreA - expectedA)).toFixed(2));
            newEloB = Number((Number(itemB.elo) + K * (scoreB - expectedB)).toFixed(2));
            db.prepare(`
              INSERT INTO duel_votes (voter_hash, pair_key, item_a_id, item_b_id, winner_id, created_at)
              VALUES (?, ?, ?, ?, ?, ?)
            `).run(voterHash, pairKey, idA, idB, winnerId, new Date().toISOString());
            db.prepare(`UPDATE seed_items SET elo = ?, matches = matches + 1, wins = wins + ? WHERE id = ?`).run(newEloA, scoreA, idA);
            db.prepare(`UPDATE seed_items SET elo = ?, matches = matches + 1, wins = wins + ? WHERE id = ?`).run(newEloB, scoreB, idB);
            db.exec("COMMIT");
          }
        } catch (txErr) {
          try { db.exec("ROLLBACK"); } catch {}
          throw txErr;
        }

        if (duplicateVote) {
          sendJson(res, 409, { ok: false, error: "already_voted_pair", duels: getDuelsMeta(voterHash) }, rlHeaders);
          return;
        }

        sendJson(res, 200, {
          ok: true,
          updated_elo: { [idA]: newEloA, [idB]: newEloB },
          duels: getDuelsMeta(voterHash),
        }, rlHeaders);
        return;
      }

      if (method === "POST" && path === "/v1/forecasts/predict") {
        const qId = String(body.question_id || "");
        const prob = Number(body.probability);
        if (!Number.isInteger(prob) || prob < 0 || prob > 100) {
          sendJson(res, 400, { ok: false, error: "invalid_probability", message: "Probability must be an integer 0..100" }, rlHeaders);
          return;
        }
        const qExists = db.prepare(`SELECT id FROM forecast_questions WHERE id = ?`).get(qId);
        if (!qExists) {
          sendJson(res, 404, { ok: false, error: "question_not_found" }, rlHeaders);
          return;
        }
        const voterHash = hashVoter(clientIp, body.client_token);
        db.prepare(`
          INSERT INTO forecast_predictions (voter_hash, question_id, probability, updated_at)
          VALUES (?, ?, ?, ?)
          ON CONFLICT(voter_hash, question_id) DO UPDATE SET
            probability = excluded.probability,
            updated_at = excluded.updated_at
        `).run(voterHash, qId, prob, new Date().toISOString());

        sendJson(res, 200, {
          ok: true,
          recorded: { question_id: qId, probability: prob, brier_preview: computeBrierPoints(prob) },
          forecasts: getForecastsSummary(),
        }, rlHeaders);
        return;
      }

      if (method === "POST" && path === "/v1/dailies/vote") {
        const choice = String(body.choice || "").toUpperCase();
        if (choice !== "A" && choice !== "B") {
          sendJson(res, 400, { ok: false, error: "invalid_daily_choice", message: "Expected 'A' or 'B'" }, rlHeaders);
          return;
        }
        const voterHash = hashVoter(clientIp, body.client_token);
        db.prepare(`
          INSERT INTO dailies_votes (voter_hash, episode_id, choice, updated_at)
          VALUES (?, 'ep0', ?, ?)
          ON CONFLICT(voter_hash, episode_id) DO UPDATE SET
            choice = excluded.choice,
            updated_at = excluded.updated_at
        `).run(voterHash, choice, new Date().toISOString());

        sendJson(res, 200, {
          ok: true,
          recorded: { choice },
          dailies: getDailiesSummary(),
        }, rlHeaders);
        return;
      }

      if (method === "POST" && path === "/v1/canon/audit") {
        const text = String(body.text || "").trim();
        const era = String(body.era || "book2_2149");
        if (!text || text.length > 6000) {
          sendJson(res, 400, { ok: false, error: "invalid_text_length", message: "Text required (1..6000 chars)" }, rlHeaders);
          return;
        }
        // Public unauthenticated audit ALWAYS forces allowLlm: false ($0 spend guarantee!)
        const report = await auditSubmission(
          { era, text, ai_assisted: Boolean(body.ai_assisted) },
          { allowLlm: false, canon: auditorCanon }
        );
        sendJson(res, report.ok ? 200 : 400, report, rlHeaders);
        return;
      }

      if (method === "POST" && path === "/v1/shot-cards/compile") {
        const result = compileShotCard(body, compilerCtx);
        sendJson(res, result.ok ? 200 : 422, result, rlHeaders);
        return;
      }

      sendJson(res, 404, { ok: false, error: "not_found", path }, rlHeaders);
    } catch (err) {
      const code = err?.statusCode || 500;
      const extraHeaders = code === 413 ? { ...rlHeaders, Connection: "close" } : rlHeaders;
      if (code === 413) {
        res.once("finish", () => {
          try { req.socket?.destroy(); } catch {}
        });
      }
      sendJson(res, code, { ok: false, error: code === 413 ? "payload_too_large" : (code === 400 ? "bad_request" : "internal_error"), message: err?.message || "Error" }, extraHeaders);
    }
  });

  return { server, db, limiter, sqliteLimiter };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const host = process.env.HOST || "172.18.0.1";
  const port = Number(process.env.PORT || "8790");
  const { server } = createResonanceServer();
  server.listen(port, host, () => {
    console.log(`resonance-api v0.1.0 listening on http://${host}:${port}`);
  });
}
