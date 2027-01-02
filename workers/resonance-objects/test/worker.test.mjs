import test from "node:test";
import assert from "node:assert/strict";
import { handleApiRequest, validateProposal, buildPrintfulPayload } from "../src/index.mjs";

/** Minimal in-memory D1 stub covering the Worker's exact prepared statements. */
function makeMockD1(initialCandidates = []) {
  const candidates = new Map(initialCandidates.map((c) => [c.id, { ...c }]));
  const votes = new Set(); // "candidate_id::voter_hash"
  const proposals = [];
  const rateLimits = new Map();

  return {
    _state: { candidates, votes, proposals, rateLimits },
    prepare(sql) {
      const q = sql.trim();
      return {
        bind(...args) {
          return {
            async first() {
              if (q.startsWith("SELECT window_start, count FROM rate_limits")) {
                return rateLimits.get(args[0]) || null;
              }
              if (q.startsWith("SELECT COUNT(*) AS cnt FROM proposals")) {
                return { cnt: proposals.length };
              }
              if (q.startsWith("SELECT") && q.includes("FROM candidates WHERE id = ?")) {
                return candidates.get(args[0]) || null;
              }
              return null;
            },
            async all() {
              if (q.startsWith("SELECT * FROM candidates")) {
                let rows = Array.from(candidates.values());
                let idx = 0;
                if (q.includes("AND current_key = ?")) {
                  const cur = args[idx++];
                  rows = rows.filter((r) => r.current_key === cur);
                }
                if (q.includes("AND product_type = ?")) {
                  const pt = args[idx++];
                  rows = rows.filter((r) => r.product_type === pt);
                }
                rows.sort((a, b) => b.votes_count - a.votes_count);
                return { results: rows };
              }
              if (q.startsWith("SELECT candidate_id FROM votes WHERE voter_hash = ?")) {
                const vh = args[0];
                const res = [];
                for (const key of votes) {
                  const [cid, v] = key.split("::");
                  if (v === vh) res.push({ candidate_id: cid });
                }
                return { results: res };
              }
              return { results: [] };
            },
            async run() {
              if (q.startsWith("INSERT OR REPLACE INTO rate_limits")) {
                rateLimits.set(args[0], { window_start: args[1], count: 1 });
                return { success: true };
              }
              if (q.startsWith("UPDATE rate_limits SET count = ?")) {
                const cur = rateLimits.get(args[1]);
                if (cur) cur.count = args[0];
                return { success: true };
              }
              if (q.startsWith("INSERT INTO votes")) {
                const key = args[0] + "::" + args[1];
                if (votes.has(key)) throw new Error("UNIQUE constraint failed: votes.candidate_id, votes.voter_hash");
                votes.add(key);
                return { success: true };
              }
              if (q.startsWith("UPDATE candidates SET votes_count = votes_count + 1")) {
                const c = candidates.get(args[0]);
                if (c) c.votes_count += 1;
                return { success: true };
              }
              if (q.startsWith("INSERT INTO proposals")) {
                proposals.push({ id: args[0], artwork_ref: args[1], product_type: args[2], current_key: args[3], proposer_alias: args[4], note: args[5], status: "pending_review" });
                return { success: true };
              }
              if (q.startsWith("UPDATE candidates SET status = 'approved_nico'")) {
                const c = candidates.get(args[1]);
                if (c) {
                  c.status = "approved_nico";
                  c.nico_signed_at = args[0];
                }
                return { success: true };
              }
              if (q.startsWith("UPDATE candidates SET status = ?, printful_sync_id = ?")) {
                const c = candidates.get(args[2]);
                if (c) {
                  c.status = args[0];
                  c.printful_sync_id = args[1];
                }
                return { success: true };
              }
              if (q.startsWith("UPDATE candidates SET status = 'published_draft_dryrun'")) {
                const c = candidates.get(args[1]);
                if (c) {
                  c.status = "published_draft_dryrun";
                  c.printful_sync_id = args[0];
                }
                return { success: true };
              }
              return { success: true };
            }
          };
        }
      };
    }
  };
}

const SAMPLE_CANDIDATES = [
  {
    id: "obj_aaa111",
    title: "Neo Citania Glass — Ceramic Mug",
    artwork_title: "Neo Citania Glass",
    current_key: "europa",
    chapter_ref: "Ch. 02 · Geneva & Neo-Citania",
    product_type: "mug_ceramic",
    product_label: "Panoramic Ceramic Mug (11 oz)",
    render_path: "keyart_web_book2/KA01_loc_neo_citania_glass_16x9.png",
    mockup_url: "/assets/img/resonance-objects/obj_aaa111_mug_ceramic.webp",
    proposer_alias: "Studio Canon Vault",
    status: "voting",
    votes_count: 3,
    printful_sync_id: null,
    nico_signed_at: null,
    created_at: "2027-01-02T00:00:00Z"
  }
];

test("health reports Phase 0 no checkout and key status", async () => {
  const req = new Request("https://preview.workers.dev/api/objects/health");
  const res = await handleApiRequest(req, { DB: makeMockD1(), PHASE_0_NO_CHECKOUT: "true" });
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.phase, "phase0_no_checkout");
  assert.equal(body.printful_configured, false);
});

test("voting enforces 1 vote per device/session and increments count", async () => {
  const db = makeMockD1(SAMPLE_CANDIDATES);
  const env = { DB: db, PHASE_0_NO_CHECKOUT: "true" };

  const voteReq = () => new Request("https://preview.workers.dev/api/objects/vote", {
    method: "POST",
    headers: { "Content-Type": "application/json", "CF-Connecting-IP": "1.2.3.4", "X-Device-Id": "dev-1" },
    body: JSON.stringify({ candidate_id: "obj_aaa111", device_id: "dev-1" })
  });

  const r1 = await handleApiRequest(voteReq(), env);
  assert.equal(r1.status, 200);
  const b1 = await r1.json();
  assert.equal(b1.candidate.votes_count, 4);

  // Duplicate vote from same device/IP blocked
  const r2 = await handleApiRequest(voteReq(), env);
  assert.equal(r2.status, 409);
});

test("proposal validation enforces menu vote and blocks banned terms", async () => {
  assert.equal(validateProposal({ artwork_ref: "KA01", product_type: "hoodie_invalid", current_key: "europa" }).ok, false);
  assert.equal(validateProposal({ artwork_ref: "KA01", product_type: "poster_matte", current_key: "europa", note: "great investment revenue-share" }).ok, false);
  assert.equal(validateProposal({ artwork_ref: "KA01", product_type: "poster_matte", current_key: "europa", note: "Would look great framed" }).ok, true);

  const db = makeMockD1(SAMPLE_CANDIDATES);
  const req = new Request("https://preview.workers.dev/api/objects/proposals", {
    method: "POST",
    headers: { "Content-Type": "application/json", "CF-Connecting-IP": "5.6.7.8" },
    body: JSON.stringify({ artwork_ref: "Neo Citania Glass", product_type: "poster_matte", current_key: "europa", proposer_alias: "@lector01", note: "Matte poster for study" })
  });
  const res = await handleApiRequest(req, { DB: db });
  assert.equal(res.status, 201);
  const body = await res.json();
  assert.equal(body.proposal.status, "pending_review");
});

test("admin sign-off gate and dry-run vs mocked live Printful publish", async () => {
  const db = makeMockD1(SAMPLE_CANDIDATES);
  const env = { DB: db, ADMIN_TOKEN: "secret-admin-test", PHASE_0_NO_CHECKOUT: "true" };

  // Unauthenticated sign rejected
  const unauth = await handleApiRequest(new Request("https://preview.workers.dev/api/objects/admin/sign", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ candidate_id: "obj_aaa111" })
  }), env);
  assert.equal(unauth.status, 401);

  // Publish before sign-off rejected
  const prePub = await handleApiRequest(new Request("https://preview.workers.dev/api/objects/admin/publish", {
    method: "POST",
    headers: { "Content-Type": "application/json", "Authorization": "Bearer secret-admin-test" },
    body: JSON.stringify({ candidate_id: "obj_aaa111" })
  }), env);
  assert.equal(prePub.status, 409);

  // Director sign-off ("Firma de Nico")
  const signRes = await handleApiRequest(new Request("https://preview.workers.dev/api/objects/admin/sign", {
    method: "POST",
    headers: { "Content-Type": "application/json", "Authorization": "Bearer secret-admin-test" },
    body: JSON.stringify({ candidate_id: "obj_aaa111" })
  }), env);
  assert.equal(signRes.status, 200);
  assert.equal((await signRes.json()).status, "approved_nico");

  // Dry-run publish (no PRINTFUL_API_KEY)
  const dryPub = await handleApiRequest(new Request("https://preview.workers.dev/api/objects/admin/publish", {
    method: "POST",
    headers: { "Content-Type": "application/json", "Authorization": "Bearer secret-admin-test" },
    body: JSON.stringify({ candidate_id: "obj_aaa111" })
  }), env);
  assert.equal(dryPub.status, 200);
  const dryBody = await dryPub.json();
  assert.equal(dryBody.mode, "dry_run");
  assert.equal(dryBody.phase_0_no_checkout, true);
  assert.equal(dryBody.payload.sync_product.is_ignored, true);

  // Mocked live Printful publish (with PRINTFUL_API_KEY, still Phase 0 draft)
  db._state.candidates.get("obj_aaa111").status = "approved_nico";
  let calledUrl = "";
  const mockFetch = async (u) => {
    calledUrl = String(u);
    return new Response(JSON.stringify({ code: 200, result: { id: 554433 } }), { status: 200 });
  };
  const livePub = await handleApiRequest(new Request("https://preview.workers.dev/api/objects/admin/publish", {
    method: "POST",
    headers: { "Content-Type": "application/json", "Authorization": "Bearer secret-admin-test" },
    body: JSON.stringify({ candidate_id: "obj_aaa111" })
  }), { ...env, PRINTFUL_API_KEY: "pf_dummy_key" }, mockFetch);
  assert.equal(livePub.status, 200);
  const liveBody = await livePub.json();
  assert.equal(liveBody.mode, "printful_live_draft");
  assert.equal(liveBody.printful_sync_id, "554433");
  assert.equal(calledUrl, "https://api.printful.com/store/products");
});

test("buildPrintfulPayload enforces Phase 0 draft flags", () => {
  const payload = buildPrintfulPayload(SAMPLE_CANDIDATES[0], true);
  assert.equal(payload.sync_product.is_ignored, true);
  assert.equal(payload.sync_variants[0].retail_price, "0.00");
});
