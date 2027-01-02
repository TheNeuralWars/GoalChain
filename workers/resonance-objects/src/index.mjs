/**
 * GoalWorld — The Resonance Objects Worker (Phase 0 Preview)
 *
 * Menu-vote curation & product proposals backed by Cloudflare D1.
 * Strict Phase 0 guards:
 * - Free menu vote (no prizes, no checkout, community does not set prices/canon).
 * - Anti-abuse: 1 vote per device/session hash per candidate + D1 sliding rate limit.
 * - Director sign-off ("Firma de Nico") required before Printful draft creation.
 * - PRINTFUL_API_KEY optional: dry-run payload when absent, draft-only sync product when set.
 */

export const ALLOWED_PRODUCTS = {
  poster_matte: {
    type: "poster_matte",
    label: "Matte Art Poster (18×24″)",
    short_label: "Art Poster",
    printful_product_id: 1,
    printful_variant_id: 1349,
    placement: "default"
  },
  tee_unisex: {
    type: "tee_unisex",
    label: "Unisex Cotton Tee",
    short_label: "Unisex Tee",
    printful_product_id: 71,
    printful_variant_id: 4017,
    placement: "front"
  },
  mug_ceramic: {
    type: "mug_ceramic",
    label: "Panoramic Ceramic Mug (11 oz)",
    short_label: "Ceramic Mug",
    printful_product_id: 19,
    printful_variant_id: 1320,
    placement: "default"
  },
  sticker_kiss_cut: {
    type: "sticker_kiss_cut",
    label: "Die-Cut Vinyl Sticker (4×4″)",
    short_label: "Vinyl Sticker",
    printful_product_id: 358,
    printful_variant_id: 10164,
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

const BANNED_PROPOSAL_RE = /\b(?:invest(?:ment|ors?)?|revenue[- ]share|play[- ]to[- ]earn|buyback|ai voices?|neo[- ]veridia|giveaway|lottery|raffle)\b/i;

function jsonResponse(data, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization, X-Device-Id",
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

function timingSafeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string") return false;
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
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

  if (!artworkRef || artworkRef.length > 120) {
    return { ok: false, error: "Choose an approved artwork reference (1–120 chars)." };
  }
  if (!ALLOWED_PRODUCTS[productType]) {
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
  return {
    ok: true,
    clean: {
      artwork_ref: artworkRef,
      product_type: productType,
      current_key: currentKey,
      proposer_alias: alias,
      note
    }
  };
}

export async function checkRateLimit(db, bucketKey, maxRequests, windowSeconds, nowSec = Math.floor(Date.now() / 1000)) {
  const row = await db
    .prepare("SELECT window_start, count FROM rate_limits WHERE bucket_key = ?")
    .bind(bucketKey)
    .first();

  if (!row || nowSec - Number(row.window_start) >= windowSeconds) {
    await db
      .prepare("INSERT OR REPLACE INTO rate_limits (bucket_key, window_start, count) VALUES (?, ?, 1)")
      .bind(bucketKey, nowSec)
      .run();
    return { allowed: true, remaining: maxRequests - 1 };
  }

  const nextCount = Number(row.count) + 1;
  if (nextCount > maxRequests) {
    return { allowed: false, remaining: 0, retry_after: windowSeconds - (nowSec - Number(row.window_start)) };
  }

  await db
    .prepare("UPDATE rate_limits SET count = ? WHERE bucket_key = ?")
    .bind(nextCount, bucketKey)
    .run();
  return { allowed: true, remaining: maxRequests - nextCount };
}

export function buildPrintfulPayload(candidate, phase0 = true) {
  const product = ALLOWED_PRODUCTS[candidate.product_type];
  if (!product) {
    throw new Error("Unsupported product_type: " + candidate.product_type);
  }
  return {
    sync_product: {
      external_id: candidate.id,
      name: candidate.title + " (Made with AI)",
      thumbnail: candidate.mockup_url,
      is_ignored: Boolean(phase0)
    },
    sync_variants: [
      {
        external_id: candidate.id + "_v1",
        variant_id: product.printful_variant_id,
        retail_price: phase0 ? "0.00" : "24.00",
        is_ignored: Boolean(phase0),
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

function checkAdminAuth(request, env) {
  if (!env.ADMIN_TOKEN) {
    return { ok: false, status: 503, error: "Director sign-off token (ADMIN_TOKEN) is not configured on this preview." };
  }
  const auth = request.headers.get("Authorization") || "";
  const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
  if (!timingSafeEqual(token, String(env.ADMIN_TOKEN))) {
    return { ok: false, status: 401, error: "Unauthorized director sign-off token." };
  }
  return { ok: true };
}

async function getVoterIdentity(request, env, bodyDeviceId = "") {
  const ip = request.headers.get("CF-Connecting-IP") || request.headers.get("X-Forwarded-For") || "local";
  const deviceId = String(bodyDeviceId || request.headers.get("X-Device-Id") || "").trim().slice(0, 80);
  const salt = String(env.VOTER_SALT || "goalworld-resonance-phase0");
  const ipHash = await sha256Hex("ip:" + ip + ":" + salt);
  const voterHash = await sha256Hex("voter:" + (deviceId || ip) + ":" + ip + ":" + salt);
  return { ipHash: ipHash.slice(0, 24), voterHash: voterHash.slice(0, 32) };
}

export async function handleApiRequest(request, env, fetchImpl = fetch) {
  const url = new URL(request.url);
  const path = url.pathname;
  const method = request.method.toUpperCase();

  if (method === "OPTIONS") {
    return jsonResponse({ ok: true }, 204);
  }

  const phase0 = String(env.PHASE_0_NO_CHECKOUT ?? "true").toLowerCase() !== "false";

  if (method === "GET" && path === "/api/objects/health") {
    return jsonResponse({
      ok: true,
      phase: phase0 ? "phase0_no_checkout" : "phase1_commerce",
      round_id: env.ROUND_ID || "round-00-preview",
      printful_configured: Boolean(env.PRINTFUL_API_KEY),
      admin_configured: Boolean(env.ADMIN_TOKEN)
    });
  }

  if (!env.DB) {
    return jsonResponse({ ok: false, error: "D1 database binding (DB) not configured." }, 500);
  }

  if (method === "GET" && path === "/api/objects/candidates") {
    const current = url.searchParams.get("current") || "";
    const productType = url.searchParams.get("product_type") || "";
    const { voterHash } = await getVoterIdentity(request, env);

    let sql = "SELECT * FROM candidates WHERE 1=1";
    const params = [];
    if (current && ALLOWED_CURRENTS.has(current)) {
      sql += " AND current_key = ?";
      params.push(current);
    }
    if (productType && ALLOWED_PRODUCTS[productType]) {
      sql += " AND product_type = ?";
      params.push(productType);
    }
    sql += " ORDER BY votes_count DESC, created_at ASC";

    const listRes = await env.DB.prepare(sql).bind(...params).all();
    const votedRes = await env.DB.prepare("SELECT candidate_id FROM votes WHERE voter_hash = ?").bind(voterHash).all();
    const proposalsRes = await env.DB.prepare("SELECT COUNT(*) AS cnt FROM proposals").first();

    return jsonResponse({
      ok: true,
      phase: phase0 ? "phase0_no_checkout" : "phase1_commerce",
      round_id: env.ROUND_ID || "round-00-preview",
      catalog: Object.values(ALLOWED_PRODUCTS),
      candidates: listRes.results || [],
      voted_ids: (votedRes.results || []).map((r) => r.candidate_id),
      proposals_count: Number(proposalsRes?.cnt || 0)
    });
  }

  if (method === "POST" && path === "/api/objects/vote") {
    let body;
    try {
      body = await request.json();
    } catch {
      return jsonResponse({ ok: false, error: "Invalid JSON body." }, 400);
    }
    const candidateId = String(body?.candidate_id || "").trim();
    if (!candidateId) {
      return jsonResponse({ ok: false, error: "candidate_id is required." }, 400);
    }

    const { ipHash, voterHash } = await getVoterIdentity(request, env, body?.device_id);
    const rl = await checkRateLimit(env.DB, "vote:" + ipHash, 15, 600);
    if (!rl.allowed) {
      return jsonResponse({ ok: false, error: "Rate limit exceeded. Try again shortly.", retry_after: rl.retry_after }, 429);
    }

    const cand = await env.DB.prepare("SELECT id, status, votes_count FROM candidates WHERE id = ?").bind(candidateId).first();
    if (!cand) {
      return jsonResponse({ ok: false, error: "Candidate not found." }, 404);
    }
    if (cand.status !== "voting") {
      return jsonResponse({ ok: false, error: "Voting is closed for this candidate (status: " + cand.status + ")." }, 409);
    }

    const nowIso = new Date().toISOString();
    try {
      await env.DB.prepare("INSERT INTO votes (candidate_id, voter_hash, created_at) VALUES (?, ?, ?)")
        .bind(candidateId, voterHash, nowIso)
        .run();
    } catch (err) {
      if (/UNIQUE|constraint/i.test(String(err))) {
        return jsonResponse({ ok: false, error: "You already voted for this candidate in this round." }, 409);
      }
      throw err;
    }

    await env.DB.prepare("UPDATE candidates SET votes_count = votes_count + 1 WHERE id = ?")
      .bind(candidateId)
      .run();

    const updated = await env.DB.prepare("SELECT id, votes_count, status FROM candidates WHERE id = ?").bind(candidateId).first();
    return jsonResponse({ ok: true, candidate: updated });
  }

  if (method === "POST" && path === "/api/objects/proposals") {
    let body;
    try {
      body = await request.json();
    } catch {
      return jsonResponse({ ok: false, error: "Invalid JSON body." }, 400);
    }

    const check = validateProposal(body);
    if (!check.ok) {
      return jsonResponse({ ok: false, error: check.error }, 400);
    }

    const { ipHash, voterHash } = await getVoterIdentity(request, env, body?.device_id);
    const rl = await checkRateLimit(env.DB, "prop:" + ipHash, 5, 3600);
    if (!rl.allowed) {
      return jsonResponse({ ok: false, error: "Proposal limit reached for this hour.", retry_after: rl.retry_after }, 429);
    }

    const pid = "prop_" + (await sha256Hex(voterHash + ":" + Date.now() + ":" + check.clean.artwork_ref)).slice(0, 12);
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

  if (method === "POST" && path === "/api/objects/admin/sign") {
    const auth = checkAdminAuth(request, env);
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
    const auth = checkAdminAuth(request, env);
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

    const payload = buildPrintfulPayload(cand, phase0);

    if (env.PRINTFUL_API_KEY) {
      const resp = await fetchImpl("https://api.printful.com/store/products", {
        method: "POST",
        headers: {
          "Authorization": "Bearer " + env.PRINTFUL_API_KEY,
          "Content-Type": "application/json",
          "User-Agent": "GoalWorld-Resonance-Worker/0.1"
        },
        body: JSON.stringify(payload)
      });
      const data = await resp.json();
      if (!resp.ok) {
        return jsonResponse({ ok: false, error: "Printful API error", details: data }, 502);
      }
      const syncId = String(data?.result?.id || "printful_draft");
      const nextStatus = phase0 ? "published_draft" : "live_for_sale";
      await env.DB.prepare("UPDATE candidates SET status = ?, printful_sync_id = ? WHERE id = ?")
        .bind(nextStatus, syncId, candidateId)
        .run();
      return jsonResponse({
        ok: true,
        mode: phase0 ? "printful_live_draft" : "printful_live",
        phase_0_no_checkout: phase0,
        candidate_id: candidateId,
        printful_sync_id: syncId,
        status: nextStatus
      });
    }

    const drySyncId = "dryrun_" + candidateId;
    await env.DB.prepare("UPDATE candidates SET status = 'published_draft_dryrun', printful_sync_id = ? WHERE id = ?")
      .bind(drySyncId, candidateId)
      .run();

    return jsonResponse({
      ok: true,
      mode: "dry_run",
      phase_0_no_checkout: phase0,
      candidate_id: candidateId,
      printful_sync_id: drySyncId,
      status: "published_draft_dryrun",
      payload
    });
  }

  return jsonResponse({ ok: false, error: "Not found" }, 404);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname.startsWith("/api/objects")) {
      return handleApiRequest(request, env);
    }
    if (env.ASSETS) {
      return env.ASSETS.fetch(request);
    }
    return new Response("Not found", { status: 404 });
  }
};
