/**
 * GoalWorld — The Resonance Objects Worker (Phase 0 Preview)
 *
 * Menu-vote curation & product proposals backed by Cloudflare D1.
 * Strict Phase 0 guards:
 * - Free menu vote (no prizes, no checkout, community does not set prices/canon).
 * - Anti-abuse: 1 vote per salted CF-Connecting-IP hash per candidate + atomic D1 rate limits + Turnstile.
 * - Director sign-off ("Firma de Nico") required before Printful draft creation.
 * - PRINTFUL_API_KEY optional: dry-run payload when absent, draft-only sync product when set.
 */

export const ALLOWED_PRODUCTS = {
  poster_matte: {
    type: "poster_matte",
    label: "Matte Art Poster (18×24″)",
    short_label: "Art Poster",
    provider_product_id: 1,
    provider_variant_id: 1,
    placement: "default"
  },
  tee_unisex: {
    type: "tee_unisex",
    label: "Unisex Cotton Tee",
    short_label: "Unisex Tee",
    provider_product_id: 71,
    provider_variant_id: 4017,
    placement: "front"
  },
  mug_ceramic: {
    type: "mug_ceramic",
    label: "Panoramic Ceramic Mug (11 oz)",
    short_label: "Ceramic Mug",
    provider_product_id: 19,
    provider_variant_id: 1320,
    placement: "default"
  },
  sticker_kiss_cut: {
    type: "sticker_kiss_cut",
    label: "Die-Cut Vinyl Sticker (4×4″)",
    short_label: "Vinyl Sticker",
    provider_product_id: 358,
    provider_variant_id: 10164,
    placement: "default"
  }
};

export const ALLOWED_CURRENTS = new Set([
  "europa",
  "ubuntu",
  "pacifico",
  "antartica",
  "armonia",
  "nostalgicos"
]);

const BANNED_PROPOSAL_RE = /\b(?:invest(?:ment|ments|ors?)?|revenue[- ]share|play[- ]to[- ]earn|buyback|ai voices?|neo[- ]veridia|giveaway|lottery|raffle|profits?|profitable|roi|pre[- ]?sales?|token[- ]+values?)\b/i;

export const APPROVED_ARTWORKS = Object.freeze({
  "Neo Citania Glass": "keyart_web_book2/KA01_loc_neo_citania_glass_16x9.png",
  "D6 Quartz Oak Twilight": "keyart_web_book2/KA08_cov_d6_quartz_oak_twilight_2x3.png",
  "Post Severing Dawn": "keyart_web_book2/KA10_b2_post_severing_dawn_16x9.png",
  "Kora Portrait": "vertical_keyart_9x16/VKA07_kora_portrait_9x16.png"
});

export const PUBLIC_CANDIDATE_STATES = ["voting", "winner_pending_sign", "approved_nico", "published_draft", "published_draft_dryrun"];
const PUBLIC_STATE_SQL = PUBLIC_CANDIDATE_STATES.map((state) => "'" + state + "'").join(", ");
export const MAX_BODY_BYTES = 8 * 1024;

const PUBLIC_CANDIDATE_COLUMNS = [
  "id", "title", "artwork_title", "current_key", "chapter_ref", "product_type",
  "product_label", "mockup_url", "proposer_alias", "status", "votes_count", "created_at"
];

export const CONTENT_SECURITY_POLICY = [
  "default-src 'self'",
  "base-uri 'self'",
  "object-src 'none'",
  "frame-ancestors 'none'",
  "form-action 'self' https://app.kit.com",
  "script-src 'self' https://challenges.cloudflare.com",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: https:",
  "font-src 'self' data:",
  "media-src 'self' https://goalworld.fun",
  "connect-src 'self' https://app.kit.com https://challenges.cloudflare.com",
  "frame-src https://challenges.cloudflare.com"
].join("; ");

function jsonResponse(data, status = 200, extraHeaders = {}) {
  return new Response(status === 204 ? null : JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
      ...extraHeaders
    }
  });
}

export async function sha256Hex(input) {
  const bytes = new TextEncoder().encode(input);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

async function timingSafeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string") return false;
  const enc = new TextEncoder();
  const [ha, hb] = await Promise.all([
    crypto.subtle.digest("SHA-256", enc.encode(a)),
    crypto.subtle.digest("SHA-256", enc.encode(b))
  ]);
  const x = new Uint8Array(ha), y = new Uint8Array(hb);
  let diff = 0;
  for (let i = 0; i < x.length; i++) diff |= x[i] ^ y[i];
  return diff === 0;
}

function canonicalArtwork(ref) {
  for (const [title, path] of Object.entries(APPROVED_ARTWORKS)) {
    if (ref === title || ref === path) return title;
  }
  return null;
}

export function validateProposal(body) {
  if (!body || typeof body !== "object") {
    return { ok: false, error: "Invalid JSON payload." };
  }
  const artworkRef = String(body.artwork_ref || "").trim();
  const productType = String(body.product_type || "").trim();
  const currentKey = String(body.current_key || "europa").trim().toLowerCase();
  const alias = String(body.proposer_alias || "Anonymous Node").trim().slice(0, 40) || "Anonymous Node";
  const note = String(body.note || "").trim();

  if (typeof body.artwork_ref !== "string" || !artworkRef || artworkRef.length > 120) {
    return { ok: false, error: "Choose an approved artwork reference (1–120 chars)." };
  }
  if (!Object.hasOwn(ALLOWED_PRODUCTS, productType)) {
    return { ok: false, error: "Product type must be chosen from the approved v0 menu." };
  }
  if (!ALLOWED_CURRENTS.has(currentKey)) {
    return { ok: false, error: "Current key must be one of the 6 canonical currents." };
  }
  if (note.length > 240) {
    return { ok: false, error: "Note must be 240 characters or fewer." };
  }
  const combined = artworkRef + " " + alias + " " + note;
  if (BANNED_PROPOSAL_RE.test(combined)) {
    return { ok: false, error: "Proposal contains restricted canon or policy language." };
  }
  const approvedArtwork = canonicalArtwork(artworkRef);
  if (!approvedArtwork) {
    return { ok: false, error: "Choose an approved artwork reference." };
  }
  return {
    ok: true,
    clean: {
      artwork_ref: approvedArtwork,
      product_type: productType,
      current_key: currentKey,
      proposer_alias: alias,
      note
    }
  };
}

export async function checkRateLimit(db, bucketKey, maxRequests, windowSeconds, nowSec = Math.floor(Date.now() / 1000)) {
  const row = await db.prepare(
    "INSERT INTO rate_limits (bucket_key, window_start, count) VALUES (?, ?, 1) " +
    "ON CONFLICT(bucket_key) DO UPDATE SET " +
    "count = CASE WHEN ? - rate_limits.window_start >= ? THEN 1 ELSE MIN(rate_limits.count + 1, ?) END, " +
    "window_start = CASE WHEN ? - rate_limits.window_start >= ? THEN ? ELSE rate_limits.window_start END " +
    "RETURNING window_start, count"
  ).bind(bucketKey, nowSec, nowSec, windowSeconds, maxRequests + 1, nowSec, windowSeconds, nowSec).first();

  const count = Number(row.count);
  if (count > maxRequests) {
    return { allowed: false, remaining: 0, retry_after: Math.max(1, windowSeconds - (nowSec - Number(row.window_start))) };
  }
  return { allowed: true, remaining: maxRequests - count };
}

export function buildPrintfulPayload(candidate) {
  const product = ALLOWED_PRODUCTS[candidate.product_type];
  if (!product) {
    throw new Error("Unsupported product_type: " + candidate.product_type);
  }
  return {
    sync_product: {
      external_id: candidate.id,
      name: candidate.title + " (Made with AI)",
      thumbnail: candidate.mockup_url,
      is_ignored: true
    },
    sync_variants: [
      {
        external_id: candidate.id + "_v1",
        variant_id: product.provider_variant_id,
        retail_price: "0.00",
        is_ignored: true,
        files: [
          {
            type: product.placement,
            url: candidate.mockup_url
          }
        ]
      }
    ]
  };
}

async function checkAdminAuth(request, env) {
  if (!env.ADMIN_TOKEN) {
    return { ok: false, status: 503, error: "Director sign-off token (ADMIN_TOKEN) is not configured on this preview." };
  }
  const auth = request.headers.get("Authorization") || "";
  const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
  if (!await timingSafeEqual(token, String(env.ADMIN_TOKEN))) {
    return { ok: false, status: 401, error: "Unauthorized director sign-off token." };
  }
  return { ok: true };
}

async function hmacHex(secret, value) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const digest = await crypto.subtle.sign("HMAC", key, enc.encode(value));
  return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

export function normalizeVoterIp(ip) {
  if (!ip.includes(":")) return ip;
  let host;
  try {
    host = new URL("http://[" + ip + "]/").hostname.slice(1, -1);
  } catch {
    return null;
  }
  const halves = host.split("::");
  const left = halves[0] ? halves[0].split(":") : [];
  const right = halves.length > 1 && halves[1] ? halves[1].split(":") : [];
  const parts = halves.length > 1
    ? [...left, ...Array(Math.max(0, 8 - left.length - right.length)).fill("0"), ...right]
    : left;
  if (parts.length !== 8) return null;
  const nums = parts.map((part) => parseInt(part, 16));
  if (nums.some((n) => !Number.isInteger(n))) return null;
  // IPv4-mapped IPv6 addresses represent individual IPv4 clients.
  if (nums.slice(0, 5).every((n) => n === 0) && nums[5] === 0xffff) {
    return [nums[6] >> 8, nums[6] & 255, nums[7] >> 8, nums[7] & 255].join(".");
  }
  return nums.slice(0, 4).map((n) => n.toString(16)).join(":") + "::/64";
}

async function getVoterIdentity(request, env) {
  if (typeof env.VOTER_SALT !== "string" || !env.VOTER_SALT.trim()) {
    return { error: jsonResponse({ ok: false, error: "Voting is temporarily unavailable." }, 503) };
  }
  const ip = (request.headers.get("CF-Connecting-IP") || "").trim();
  const network = ip ? normalizeVoterIp(ip) : null;
  if (!network) {
    return { error: jsonResponse({ ok: false, error: "Client address is unavailable." }, 400) };
  }
  // Client-supplied device identifiers never affect voter identity.
  const ipHash = await hmacHex(env.VOTER_SALT, "ip:" + network);
  const voterHash = await hmacHex(env.VOTER_SALT, "voter:" + (env.ROUND_ID || "round-00-preview") + ":" + network);
  return { ip, ipHash, voterHash };
}

async function readPublicJson(request) {
  const tooLarge = () => ({ response: jsonResponse({ ok: false, error: "Request body is too large (maximum 8 KB)." }, 413) });
  if (Number(request.headers.get("Content-Length") || 0) > MAX_BODY_BYTES) return tooLarge();
  let text;
  try {
    if (!request.body) throw new Error("Empty body");
    const reader = request.body.getReader();
    const chunks = [];
    let size = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_BODY_BYTES) {
        try { await reader.cancel(); } catch {}
        return tooLarge();
      }
      chunks.push(value);
    }
    const bytes = new Uint8Array(size);
    let offset = 0;
    for (const chunk of chunks) {
      bytes.set(chunk, offset);
      offset += chunk.byteLength;
    }
    text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    return { body: JSON.parse(text) };
  } catch {
    return { response: jsonResponse({ ok: false, error: "Invalid JSON body." }, 400) };
  }
}

function turnstileRequired(env) {
  // Only automated tests may set this explicit flag. Never configure it in a deployed Worker.
  return env.TURNSTILE_DISABLE_FOR_TESTS !== "true";
}

async function verifyTurnstile(body, action, identity, request, env, fetchImpl) {
  if (!turnstileRequired(env)) return null;
  if (!env.TURNSTILE_SECRET_KEY || !env.TURNSTILE_SITE_KEY) {
    return jsonResponse({ ok: false, error: "Verification is temporarily unavailable." }, 503);
  }
  const token = body?.turnstile_token;
  if (typeof token !== "string" || !token || token.length > 2048) {
    return jsonResponse({ ok: false, error: "Complete the verification and try again." }, 403);
  }
  try {
    const form = new URLSearchParams({
      secret: env.TURNSTILE_SECRET_KEY,
      response: token,
      remoteip: identity.ip
    });
    const resp = await fetchImpl("https://challenges.cloudflare.com/turnstile/v0/siteverify", {
      method: "POST",
      body: form
    });
    const data = await resp.json();
    if (!resp.ok || data?.success !== true ||
        data.hostname !== new URL(request.url).hostname ||
        data.action !== action) {
      return jsonResponse({ ok: false, error: "Verification failed. Please try again." }, 403);
    }
  } catch {
    return jsonResponse({ ok: false, error: "Verification is temporarily unavailable." }, 503);
  }
  return null;
}

async function routeApiRequest(request, env, fetchImpl = fetch) {
  const url = new URL(request.url);
  const path = url.pathname;
  const method = request.method.toUpperCase();

  if (method === "OPTIONS") {
    return jsonResponse(null, 204);
  }

  if (method === "GET" && path === "/api/objects/health") {
    return jsonResponse({
      ok: true,
      phase: "phase0_no_checkout",
      round_id: env.ROUND_ID || "round-00-preview"
    });
  }

  if (!env.DB) {
    return jsonResponse({ ok: false, error: "D1 database binding (DB) not configured." }, 500);
  }

  if (method === "GET" && path === "/api/objects/candidates") {
    const current = url.searchParams.get("current") || "";
    const productType = url.searchParams.get("product_type") || "";
    const identity = await getVoterIdentity(request, env);
    if (identity.error) return identity.error;
    const { voterHash } = identity;

    let sql = "SELECT " + PUBLIC_CANDIDATE_COLUMNS.join(", ") + " FROM candidates WHERE status IN (" + PUBLIC_STATE_SQL + ")";
    const params = [];
    if (current && ALLOWED_CURRENTS.has(current)) {
      sql += " AND current_key = ?";
      params.push(current);
    }
    if (productType && Object.hasOwn(ALLOWED_PRODUCTS, productType)) {
      sql += " AND product_type = ?";
      params.push(productType);
    }
    sql += " ORDER BY votes_count DESC, created_at ASC";

    const listRes = await env.DB.prepare(sql).bind(...params).all();
    const votedRes = await env.DB.prepare("SELECT candidate_id FROM votes WHERE voter_hash = ? AND candidate_id IN (SELECT id FROM candidates WHERE status IN (" + PUBLIC_STATE_SQL + "))").bind(voterHash).all();
    const proposalsRes = await env.DB.prepare("SELECT COUNT(*) AS cnt FROM proposals").first();

    return jsonResponse({
      ok: true,
      phase: "phase0_no_checkout",
      round_id: env.ROUND_ID || "round-00-preview",
      catalog: Object.values(ALLOWED_PRODUCTS).map(({ type, label, short_label }) => ({ type, label, short_label })),
      candidates: (listRes.results || []).map((row) => Object.fromEntries(PUBLIC_CANDIDATE_COLUMNS.map((k) => [k, row[k]]))),
      turnstile_site_key: turnstileRequired(env) ? (env.TURNSTILE_SITE_KEY || null) : null,
      turnstile_required: turnstileRequired(env),
      voted_ids: (votedRes.results || []).map((r) => r.candidate_id),
      proposals_count: Number(proposalsRes?.cnt || 0)
    });
  }

  if (method === "POST" && path === "/api/objects/vote") {
    const parsed = await readPublicJson(request);
    if (parsed.response) return parsed.response;
    const body = parsed.body;
    const candidateId = String(body?.candidate_id || "").trim();
    if (!candidateId) {
      return jsonResponse({ ok: false, error: "candidate_id is required." }, 400);
    }

    const identity = await getVoterIdentity(request, env);
    if (identity.error) return identity.error;
    const { ipHash, voterHash } = identity;
    const verification = await verifyTurnstile(body, "vote", identity, request, env, fetchImpl);
    if (verification) return verification;

    const rl = await checkRateLimit(env.DB, "vote:" + ipHash, 15, 600);
    if (!rl.allowed) {
      return jsonResponse({ ok: false, error: "Rate limit exceeded. Try again shortly.", retry_after: rl.retry_after }, 429);
    }

    const cand = await env.DB.prepare("SELECT id, status, votes_count FROM candidates WHERE id = ?").bind(candidateId).first();
    if (!cand || !PUBLIC_CANDIDATE_STATES.includes(cand.status)) {
      return jsonResponse({ ok: false, error: "Candidate not found." }, 404);
    }
    if (cand.status !== "voting") {
      return jsonResponse({ ok: false, error: "Voting is closed for this candidate (status: " + cand.status + ")." }, 409);
    }

    const cap = await checkRateLimit(env.DB, "vote-candidate:" + ipHash + ":" + candidateId, 3, 86400);
    if (!cap.allowed) {
      return jsonResponse({ ok: false, error: "Límite de 3 intentos por objeto. / You have used your 3 attempts for this object. Try again later.", retry_after: cap.retry_after }, 429);
    }

    const existing = await env.DB.prepare("SELECT id FROM votes WHERE candidate_id = ? AND voter_hash = ?")
      .bind(candidateId, voterHash).first();
    if (existing) {
      return jsonResponse({ ok: false, error: "You already voted for this candidate in this round." }, 409);
    }

    const nowIso = new Date().toISOString();
    let results;
    try {
      // D1 executes every batch as a transaction.
      results = await env.DB.batch([
        env.DB.prepare("INSERT INTO votes (candidate_id, voter_hash, created_at) SELECT id, ?, ? FROM candidates WHERE id = ? AND status = 'voting'")
          .bind(voterHash, nowIso, candidateId),
        env.DB.prepare("UPDATE candidates SET votes_count = votes_count + 1 WHERE id = ? AND changes() = 1")
          .bind(candidateId),
        env.DB.prepare("SELECT id, votes_count, status FROM candidates WHERE id = ?")
          .bind(candidateId)
      ]);
    } catch (err) {
      if (/UNIQUE|constraint/i.test(String(err))) {
        return jsonResponse({ ok: false, error: "You already voted for this candidate in this round." }, 409);
      }
      throw err;
    }

    if (!Number(results[0]?.meta?.changes || 0)) {
      return jsonResponse({ ok: false, error: "Voting is closed for this candidate." }, 409);
    }
    return jsonResponse({ ok: true, candidate: results[2]?.results?.[0] });
  }

  if (method === "POST" && path === "/api/objects/proposals") {
    const parsed = await readPublicJson(request);
    if (parsed.response) return parsed.response;
    const body = parsed.body;

    const check = validateProposal(body);
    if (!check.ok) {
      return jsonResponse({ ok: false, error: check.error }, 400);
    }

    const identity = await getVoterIdentity(request, env);
    if (identity.error) return identity.error;
    const { ipHash, voterHash } = identity;
    const verification = await verifyTurnstile(body, "proposal", identity, request, env, fetchImpl);
    if (verification) return verification;

    const rl = await checkRateLimit(env.DB, "prop:" + ipHash, 5, 3600);
    if (!rl.allowed) {
      return jsonResponse({ ok: false, error: "Proposal limit reached for this hour.", retry_after: rl.retry_after }, 429);
    }

    const pid = "prop_" + (await sha256Hex(voterHash + ":" + Date.now() + ":" + crypto.randomUUID() + ":" + check.clean.artwork_ref)).slice(0, 12);
    const nowIso = new Date().toISOString();

    await env.DB.prepare(
      "INSERT INTO proposals (id, artwork_ref, product_type, current_key, proposer_alias, note, status, voter_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, 'pending_review', ?, ?)"
    )
      .bind(
        pid,
        check.clean.artwork_ref,
        check.clean.product_type,
        check.clean.current_key,
        check.clean.proposer_alias,
        check.clean.note,
        voterHash,
        nowIso
      )
      .run();

    return jsonResponse({
      ok: true,
      proposal: { id: pid, ...check.clean, status: "pending_review", created_at: nowIso }
    }, 201);
  }

  if (method === "GET" && path === "/api/objects/admin/candidates") {
    const auth = await checkAdminAuth(request, env);
    if (!auth.ok) return jsonResponse({ ok: false, error: auth.error }, auth.status);
    const result = await env.DB.prepare("SELECT " + PUBLIC_CANDIDATE_COLUMNS.join(", ") + " FROM candidates ORDER BY created_at ASC").all();
    return jsonResponse({ ok: true, candidates: result.results || [] });
  }

  if (method === "POST" && path === "/api/objects/admin/sign") {
    const auth = await checkAdminAuth(request, env);
    if (!auth.ok) return jsonResponse({ ok: false, error: auth.error }, auth.status);

    let body;
    try {
      body = await request.json();
    } catch {
      return jsonResponse({ ok: false, error: "Invalid JSON body." }, 400);
    }
    const candidateId = String(body?.candidate_id || "").trim();
    if (!candidateId) return jsonResponse({ ok: false, error: "candidate_id is required." }, 400);

    const cand = await env.DB.prepare("SELECT * FROM candidates WHERE id = ?").bind(candidateId).first();
    if (!cand) return jsonResponse({ ok: false, error: "Candidate not found." }, 404);
    if (!["voting", "winner_pending_sign", "candidate"].includes(cand.status)) {
      return jsonResponse({ ok: false, error: "Cannot sign candidate from status: " + cand.status }, 409);
    }

    const signedAt = new Date().toISOString();
    await env.DB.prepare("UPDATE candidates SET status = 'approved_nico', nico_signed_at = ? WHERE id = ?")
      .bind(signedAt, candidateId)
      .run();

    return jsonResponse({
      ok: true,
      candidate_id: candidateId,
      status: "approved_nico",
      nico_signed_at: signedAt
    });
  }

  if (method === "POST" && path === "/api/objects/admin/publish") {
    const auth = await checkAdminAuth(request, env);
    if (!auth.ok) return jsonResponse({ ok: false, error: auth.error }, auth.status);

    let body;
    try {
      body = await request.json();
    } catch {
      return jsonResponse({ ok: false, error: "Invalid JSON body." }, 400);
    }
    const candidateId = String(body?.candidate_id || "").trim();
    if (!candidateId) return jsonResponse({ ok: false, error: "candidate_id is required." }, 400);

    const cand = await env.DB.prepare("SELECT * FROM candidates WHERE id = ?").bind(candidateId).first();
    if (!cand) return jsonResponse({ ok: false, error: "Candidate not found." }, 404);
    if (cand.status !== "approved_nico") {
      return jsonResponse({
        ok: false,
        error: "Director sign-off ('approved_nico') is required before publish. Current status: " + cand.status
      }, 409);
    }

    const payload = buildPrintfulPayload(cand);

    if (env.PRINTFUL_API_KEY) {
      let data;
      try {
        const headers = {
          "Authorization": "Bearer " + env.PRINTFUL_API_KEY,
          "Content-Type": "application/json",
          "User-Agent": "GoalWorld-Resonance-Worker/0.1"
        };
        if (env.PRINTFUL_STORE_ID) headers["X-PF-Store-Id"] = String(env.PRINTFUL_STORE_ID);
        const resp = await fetchImpl("https://api.printful.com/store/products", {
          method: "POST",
          headers,
          body: JSON.stringify(payload)
        });
        if (!resp.ok) {
          return jsonResponse({ ok: false, error: "Could not create the draft product." }, 502);
        }
        data = await resp.json();
        if (data?.result?.id === undefined || data?.result?.id === null) {
          throw new Error("Missing product identifier");
        }
      } catch {
        return jsonResponse({ ok: false, error: "Could not create the draft product." }, 502);
      }
      const syncId = String(data.result.id);
      const nextStatus = "published_draft";
      await env.DB.prepare("UPDATE candidates SET status = ?, provider_sync_id = ? WHERE id = ?")
        .bind(nextStatus, syncId, candidateId)
        .run();
      return jsonResponse({
        ok: true,
        mode: "provider_live_draft",
        phase_0_no_checkout: true,
        candidate_id: candidateId,
        provider_sync_id: syncId,
        status: nextStatus
      });
    }

    const drySyncId = "dryrun_" + candidateId;
    await env.DB.prepare("UPDATE candidates SET status = 'published_draft_dryrun', provider_sync_id = ? WHERE id = ?")
      .bind(drySyncId, candidateId)
      .run();

    return jsonResponse({
      ok: true,
      mode: "dry_run",
      phase_0_no_checkout: true,
      candidate_id: candidateId,
      provider_sync_id: drySyncId,
      status: "published_draft_dryrun",
      payload
    });
  }

  return jsonResponse({ ok: false, error: "Not found" }, 404);
}

function isAdminPath(path) {
  return /^\/(?:api\/objects\/)?admin(?:\/|$)/i.test(path);
}

function secureResponse(response, admin = false, nonce = null) {
  const res = new Response(response.body, response);
  res.headers.set("Content-Security-Policy", nonce
    ? CONTENT_SECURITY_POLICY.replace("script-src 'self'", "script-src 'self' 'nonce-" + nonce + "'")
    : CONTENT_SECURITY_POLICY);
  res.headers.set("X-Content-Type-Options", "nosniff");
  res.headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  res.headers.set("X-Frame-Options", "DENY");
  if (admin) {
    for (const key of [...res.headers.keys()]) {
      if (key.toLowerCase().startsWith("access-control-")) res.headers.delete(key);
    }
    res.headers.set("Cache-Control", "no-store");
    res.headers.set("X-Robots-Tag", "noindex, nofollow");
  }
  return res;
}

export async function handleApiRequest(request, env, fetchImpl = fetch) {
  const admin = isAdminPath(new URL(request.url).pathname);
  try {
    return secureResponse(await routeApiRequest(request, env, fetchImpl), admin);
  } catch {
    return secureResponse(jsonResponse({ ok: false, error: "Request could not be completed." }, 500), admin);
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/api/objects/admin" || url.pathname === "/admin" || url.pathname === "/admin/") {
      if (request.method === "GET") {
        const nonce = crypto.randomUUID().replaceAll("-", "");
        const html = ADMIN_HTML.replace("<script>", '<script nonce="' + nonce + '">');
        return secureResponse(new Response(html, {
          headers: { "Content-Type": "text/html; charset=utf-8" }
        }), true, nonce);
      }
      return secureResponse(jsonResponse(null, request.method === "OPTIONS" ? 204 : 405), true);
    }
    if (url.pathname.startsWith("/api/objects")) {
      return handleApiRequest(request, env);
    }
    if (url.pathname.startsWith("/admin")) {
      return secureResponse(jsonResponse({ ok: false, error: "Not found" }, 404), true);
    }
    if (env.ASSETS) {
      return secureResponse(await env.ASSETS.fetch(request));
    }
    return secureResponse(jsonResponse({ ok: false, error: "Not found" }, 404));
  }
};

// Separate director page. Actions require the ADMIN_TOKEN bearer token.
const ADMIN_HTML = [
  '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
  '<meta name="robots" content="noindex,nofollow"><title>Director Sign-Off — GoalWorld</title>',
  '<style>body{font-family:system-ui,sans-serif;background:#0c0f18;color:#eee;max-width:42rem;margin:3rem auto;padding:0 1rem}label{display:grid;gap:.4rem;margin:1.2rem 0}input,select,button{font:inherit;padding:.7rem}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>',
  '</head><body><h1>Director Sign-Off (Phase 0)</h1>',
  '<p>Publishing creates a draft only. There is no checkout.</p>',
  '<label>Director token <input id="token" type="password" autocomplete="off"></label>',
  '<button id="load">Load candidates</button>',
  '<label>Candidate <select id="candidate"></select></label>',
  '<button id="sign">1. Director Sign-Off</button> <button id="publish">2. Create Phase 0 Draft</button>',
  '<pre id="output" aria-live="polite"></pre><script>',
  'const el=id=>document.getElementById(id);',
  'el("load").onclick=async()=>{try{const token=el("token").value;if(!token)throw new Error("Enter the director token.");const r=await fetch("/api/objects/admin/candidates",{headers:{"Authorization":"Bearer "+token}});const d=await r.json();if(!r.ok)throw new Error(d.error||"Could not load candidates.");el("candidate").replaceChildren(...d.candidates.map(c=>new Option(c.title+" ["+c.status+"]",c.id)));el("output").textContent="";}catch(e){el("output").textContent=String(e.message||e);}};',
  'async function act(action){const token=el("token").value,cid=el("candidate").value;if(!token||!cid){el("output").textContent="Enter the director token and select a candidate.";return;}try{const r=await fetch("/api/objects/admin/"+action,{method:"POST",headers:{"Content-Type":"application/json","Authorization":"Bearer "+token},body:JSON.stringify({candidate_id:cid})});el("output").textContent=JSON.stringify(await r.json(),null,2);}catch(e){el("output").textContent="Director service unavailable.";}}',
  'el("sign").onclick=()=>act("sign");el("publish").onclick=()=>act("publish");',
  '</script></body></html>'
].join("\n");
