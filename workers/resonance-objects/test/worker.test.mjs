import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import worker, { handleApiRequest, validateProposal, buildPrintfulPayload, checkRateLimit, APPROVED_ARTWORKS } from "../src/index.mjs";

const schema = readFileSync(new URL("../schema.sql", import.meta.url), "utf8");
const migration = readFileSync(new URL("../migrations/0001_neutral_provider_column.sql", import.meta.url), "utf8");

const SAMPLE = {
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
  provider_sync_id: null,
  nico_signed_at: null,
  created_at: "2027-01-02T00:00:00Z"
};

/** D1 adapter backed by SQLite so tests execute the actual SQL. */
function makeDB(rows = [SAMPLE]) {
  const sqlite = new DatabaseSync(":memory:");
  sqlite.exec(schema);
  for (const row of rows) {
    const keys = Object.keys(row);
    sqlite.prepare("INSERT INTO candidates (" + keys.join(",") + ") VALUES (" + keys.map(() => "?").join(",") + ")").run(...Object.values(row));
  }
  function execute(sql, args) {
    return sqlite.prepare(sql).all(...args);
  }
  const db = {
    sqlite,
    batches: 0,
    failOn: null,
    prepare(sql) {
      return {
        args: [],
        bind(...args) { this.args = args; return this; },
        async first() { return execute(sql, this.args)[0] || null; },
        async all() { return { results: execute(sql, this.args) }; },
        async run() {
          if (db.failOn && sql.startsWith(db.failOn)) throw new Error("simulated database failure");
          const result = sqlite.prepare(sql).run(...this.args);
          return { success: true, meta: { changes: Number(result.changes) } };
        }
      };
    },
    candidate(id = SAMPLE.id) {
      return sqlite.prepare("SELECT * FROM candidates WHERE id = ?").get(id);
    },
    setStatus(status, id = SAMPLE.id) {
      sqlite.prepare("UPDATE candidates SET status = ? WHERE id = ?").run(status, id);
    },
  };
  return db;
}

// D1 batch returns rows for SELECT statements and metadata for writes.
function adaptBatch(db) {
  const originalPrepare = db.prepare;
  db.prepare = function (sql) {
    const st = originalPrepare(sql);
    st.sql = sql;
    return st;
  };
  db.batch = async function (statements) {
    db.batches++;
    db.sqlite.exec("BEGIN");
    try {
      const out = [];
      for (const st of statements) {
        if (db.failOn && st.sql.startsWith(db.failOn)) throw new Error("simulated database failure");
        if (st.sql.startsWith("SELECT")) out.push(await st.all());
        else out.push(await st.run());
      }
      db.sqlite.exec("COMMIT");
      return out;
    } catch (e) {
      db.sqlite.exec("ROLLBACK");
      throw e;
    }
  };
  return db;
}

function setup(overrides = {}, rows = [SAMPLE]) {
  const db = adaptBatch(makeDB(rows));
  return { db, env: { DB: db, VOTER_SALT: "test-only-salt", ADMIN_TOKEN: "secret-admin-test", PHASE_0_NO_CHECKOUT: "true", ...overrides } };
}

function req(path, body, { ip = "1.2.3.4", headers = {}, method } = {}) {
  const h = { ...headers };
  if (ip !== null) h["CF-Connecting-IP"] = ip;
  if (body !== undefined) h["Content-Type"] = "application/json";
  return new Request("https://preview.workers.dev" + path, {
    method: method || (body === undefined ? "GET" : "POST"),
    headers: h,
    body: body === undefined ? undefined : JSON.stringify(body)
  });
}

const vote = (env, extra = {}, opts = {}, fetchImpl = fetch) =>
  handleApiRequest(req("/api/objects/vote", { candidate_id: SAMPLE.id, ...extra }, opts), env, fetchImpl);
const admin = { Authorization: "Bearer secret-admin-test" };
const adminReq = (action, body = {}) =>
  req("/api/objects/admin/" + action, { candidate_id: SAMPLE.id, ...body }, { headers: admin });
const proposal = {
  artwork_ref: "Neo Citania Glass",
  product_type: "poster_matte",
  current_key: "europa",
  proposer_alias: "@lector01",
  note: "Matte poster for study"
};

test("health reports Phase 0 without exposing configuration", async () => {
  const res = await handleApiRequest(req("/api/objects/health"), { DB: makeDB(), PHASE_0_NO_CHECKOUT: "false", PRINTFUL_API_KEY: "dummy" });
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.deepEqual(body, { ok: true, phase: "phase0_no_checkout", round_id: "round-00-preview" });
});

test("voting deduplicates changed device IDs and spoofed forwarding headers", async () => {
  const { db, env } = setup();
  const r1 = await vote(env, { device_id: "dev-1" }, { headers: { "X-Device-Id": "dev-1" } });
  assert.equal(r1.status, 200);
  assert.equal((await r1.json()).candidate.votes_count, 4);
  assert.equal(db.batches, 1);

  const r2 = await vote(env, { device_id: "dev-2" }, { headers: { "X-Device-Id": "dev-3", "X-Forwarded-For": "9.9.9.9" } });
  assert.equal(r2.status, 409);
  const r3 = await vote(env);
  assert.equal(r3.status, 409);
  const r4 = await vote(env, { device_id: "dev-4" });
  assert.equal(r4.status, 429);
  assert.equal(db.candidate().votes_count, 4);
  assert.equal(db.sqlite.prepare("SELECT COUNT(*) AS n FROM votes").get().n, 1);

  const other = await vote(env, {}, { ip: "2.3.4.5" });
  assert.equal(other.status, 200);
  assert.equal(db.candidate().votes_count, 5);

  const list = await (await handleApiRequest(req("/api/objects/candidates"), env)).json();
  assert.deepEqual(list.voted_ids, [SAMPLE.id]);
});

test("missing salt or Cloudflare client IP fails closed", async () => {
  for (const salt of [undefined, "", "   "]) {
    const { db, env } = setup({ VOTER_SALT: salt });
    assert.equal((await vote(env)).status, 503);
    assert.equal((await handleApiRequest(req("/api/objects/proposals", proposal), env)).status, 503);
    assert.equal((await handleApiRequest(req("/api/objects/candidates"), env)).status, 503);
    assert.equal(db.candidate().votes_count, 3);
  }
  const { env } = setup();
  assert.equal((await vote(env, {}, { ip: null, headers: { "X-Forwarded-For": "1.2.3.4" } })).status, 400);
});

test("rate limit uses atomic upsert and resets after the window", async () => {
  const { db } = setup();
  const results = await Promise.all(Array.from({ length: 8 }, () => checkRateLimit(db, "bucket", 3, 60, 100)));
  assert.equal(results.filter(r => r.allowed).length, 3);
  assert.equal((await checkRateLimit(db, "bucket", 3, 60, 159)).allowed, false);
  assert.deepEqual(await checkRateLimit(db, "bucket", 3, 60, 160), { allowed: true, remaining: 2 });
});

test("vote and counter are atomic", async () => {
  const { db, env } = setup();
  const concurrent = await Promise.all([vote(env), vote(env), vote(env)]);
  assert.equal(concurrent.filter(r => r.status === 200).length, 1);
  assert.equal(concurrent.filter(r => r.status === 409).length, 2);
  assert.equal(db.candidate().votes_count, 4);

  db.failOn = "UPDATE candidates SET votes_count";
  assert.equal((await vote(env, {}, { ip: "8.8.8.8" })).status, 500);
  assert.equal(db.candidate().votes_count, 4);
  assert.equal(db.sqlite.prepare("SELECT COUNT(*) AS n FROM votes").get().n, 1);
});

test("Turnstile is verified server-side for votes and proposals", async () => {
  const { db, env } = setup({ TURNSTILE_REQUIRED: "true", TURNSTILE_SITE_KEY: "site", TURNSTILE_SECRET_KEY: "test-secret" });
  assert.equal((await vote(env)).status, 403);

  const verify = (data) => async (url, init) => {
    assert.equal(String(url), "https://challenges.cloudflare.com/turnstile/v0/siteverify");
    assert.equal(init.body.get("secret"), "test-secret");
    assert.equal(init.body.get("remoteip"), "1.2.3.4");
    return Response.json(data);
  };
  assert.equal((await vote(env, { turnstile_token: "bad" }, {}, verify({ success: false }))).status, 403);
  assert.equal((await vote(env, { turnstile_token: "wrong" }, {}, verify({ success: true, hostname: "evil.example", action: "vote" }))).status, 403);
  db.sqlite.exec("DELETE FROM rate_limits");
  assert.equal((await vote(env, { turnstile_token: "wrong" }, {}, verify({ success: true, hostname: "preview.workers.dev", action: "proposal" }))).status, 403);
  assert.equal(db.candidate().votes_count, 3);
  assert.equal((await vote(env, { turnstile_token: "good" }, {}, verify({ success: true, hostname: "preview.workers.dev", action: "vote" }))).status, 200);

  assert.equal((await handleApiRequest(req("/api/objects/proposals", proposal), env)).status, 403);
  const good = await handleApiRequest(req("/api/objects/proposals", { ...proposal, turnstile_token: "good" }), env,
    verify({ success: true, hostname: "preview.workers.dev", action: "proposal" }));
  assert.equal(good.status, 201);

  const missing = setup({ TURNSTILE_REQUIRED: "true" });
  assert.equal((await vote(missing.env, { turnstile_token: "x" })).status, 503);
});

test("public candidates expose only public columns", async () => {
  const { db, env } = setup();
  db.sqlite.prepare("UPDATE candidates SET provider_sync_id = 'internal-id'").run();
  const res = await handleApiRequest(req("/api/objects/candidates?current=europa&product_type=mug_ceramic"), env);
  const text = await res.text();
  const body = JSON.parse(text);
  assert.equal(body.candidates.length, 1);
  assert.deepEqual(Object.keys(body.candidates[0]).sort(),
    ["id","title","artwork_title","current_key","chapter_ref","product_type","product_label","mockup_url","proposer_alias","status","votes_count","created_at"].sort());
  assert.doesNotMatch(text, /printful|provider_|internal-id/i);
  const empty = await (await handleApiRequest(req("/api/objects/candidates?product_type=poster_matte"), env)).json();
  assert.equal(empty.candidates.length, 0);
});

test("proposal validation allows only approved artwork and blocks restricted language", async () => {
  assert.equal(validateProposal({ artwork_ref: "Neo Citania Glass", product_type: "hoodie_invalid", current_key: "europa" }).ok, false);
  assert.equal(validateProposal({ artwork_ref: "Neo Citania Glass", product_type: "toString", current_key: "europa" }).ok, false);
  for (const [title, path] of Object.entries(APPROVED_ARTWORKS)) {
    for (const artwork_ref of [title, path]) {
      const result = validateProposal({ artwork_ref, product_type: "poster_matte", current_key: "europa" });
      assert.equal(result.ok, true);
      assert.equal(result.clean.artwork_ref, title);
    }
  }
  for (const artwork_ref of ["KA01", "https://example.com/image.png", "../secret.png", "toString", "__proto__"]) {
    assert.equal(validateProposal({ ...proposal, artwork_ref }).ok, false);
  }
  for (const note of ["great investment revenue-share", "profit", "profits", "ROI", "presale", "pre-sale", "token value"]) {
    assert.equal(validateProposal({ ...proposal, note }).ok, false, note);
  }
  assert.equal(validateProposal({ ...proposal, note: "Would look great framed" }).ok, true);

  const { env } = setup();
  const res = await handleApiRequest(req("/api/objects/proposals", proposal), env);
  assert.equal(res.status, 201);
  assert.equal((await res.json()).proposal.status, "pending_review");
});

test("admin sign-off gate and dry-run vs mocked live publish", async () => {
  const { db, env } = setup();
  const unauth = await handleApiRequest(req("/api/objects/admin/sign", { candidate_id: SAMPLE.id }), env);
  assert.equal(unauth.status, 401);
  assert.equal((await handleApiRequest(adminReq("publish"), env)).status, 409);

  const signRes = await handleApiRequest(adminReq("sign"), env);
  assert.equal(signRes.status, 200);
  assert.equal((await signRes.json()).status, "approved_nico");

  const dryPub = await handleApiRequest(adminReq("publish"), env);
  assert.equal(dryPub.status, 200);
  const dryBody = await dryPub.json();
  assert.equal(dryBody.mode, "dry_run");
  assert.equal(dryBody.phase_0_no_checkout, true);
  assert.equal(dryBody.payload.sync_product.is_ignored, true);

  db.setStatus("approved_nico");
  let calledUrl = "";
  const mockFetch = async (u) => {
    calledUrl = String(u);
    return Response.json({ code: 200, result: { id: 554433 } });
  };
  const livePub = await handleApiRequest(adminReq("publish"), { ...env, PRINTFUL_API_KEY: "pf_dummy_key" }, mockFetch);
  assert.equal(livePub.status, 200);
  const liveBody = await livePub.json();
  assert.equal(liveBody.mode, "provider_live_draft");
  assert.equal(liveBody.provider_sync_id, "554433");
  assert.equal(calledUrl, "https://api.printful.com/store/products");
});

test("publish always creates a zero-price ignored draft regardless of phase flags", async () => {
  for (const flag of ["false", "FALSE", "true", "0", "", undefined]) {
    const { db, env } = setup({ PHASE_0_NO_CHECKOUT: flag });
    db.setStatus("approved_nico");
    const dry = await (await handleApiRequest(adminReq("publish", { phase0: false, PHASE_0_NO_CHECKOUT: false }), env)).json();
    assert.equal(dry.payload.sync_product.is_ignored, true);
    assert.equal(dry.payload.sync_variants[0].is_ignored, true);
    assert.equal(dry.payload.sync_variants[0].retail_price, "0.00");

    db.setStatus("approved_nico");
    let sent;
    const res = await handleApiRequest(adminReq("publish", { phase: "phase1_commerce", is_ignored: false }),
      { ...env, PRINTFUL_API_KEY: "dummy" }, async (_, init) => {
        sent = JSON.parse(init.body);
        return Response.json({ result: { id: 123 } });
      });
    assert.equal(res.status, 200);
    assert.equal(sent.sync_product.is_ignored, true);
    assert.equal(sent.sync_variants[0].is_ignored, true);
    assert.equal(sent.sync_variants[0].retail_price, "0.00");
    assert.equal(db.candidate().status, "published_draft");
  }
  const payload = buildPrintfulPayload(SAMPLE, false);
  assert.equal(payload.sync_product.is_ignored, true);
  assert.equal(payload.sync_variants[0].retail_price, "0.00");
});

test("provider errors are not returned to clients", async () => {
  const { db, env } = setup({ PRINTFUL_API_KEY: "dummy" });
  db.setStatus("approved_nico");
  for (const f of [
    async () => Response.json({ error: "private provider detail" }, { status: 400 }),
    async () => { throw new Error("private provider detail"); },
    async () => new Response("private provider detail", { status: 200 })
  ]) {
    const res = await handleApiRequest(adminReq("publish"), env, f);
    assert.equal(res.status, 502);
    assert.deepEqual(await res.json(), { ok: false, error: "Could not create the draft product." });
  }
  assert.equal(db.candidate().status, "approved_nico");
});

test("OPTIONS, admin CORS and security headers", async () => {
  const { env } = setup();
  const options = await handleApiRequest(req("/api/objects/vote", undefined, { method: "OPTIONS" }), env);
  assert.equal(options.status, 204);
  assert.equal(options.body, null);
  assert.equal(await options.text(), "");
  assert.equal(options.headers.get("Access-Control-Allow-Origin"), "*");

  for (const r of [
    req("/api/objects/admin/sign", undefined, { method: "OPTIONS" }),
    req("/api/objects/admin/sign", { candidate_id: SAMPLE.id }),
    adminReq("sign"),
    req("/admin", undefined, { method: "OPTIONS" })
  ]) {
    const res = await worker.fetch(r, env);
    for (const key of res.headers.keys()) assert.equal(key.startsWith("access-control-"), false);
  }

  const unauthorized = await handleApiRequest(req("/api/objects/admin/sign", { candidate_id: SAMPLE.id },
    { headers: { Authorization: "Bearer x" } }), env);
  assert.equal(unauthorized.status, 401);

  const assets = { fetch: async () => new Response("<html>public</html>", { headers: { "Content-Type": "text/html" } }) };
  for (const path of ["/resonance", "/admin", "/api/objects/health"]) {
    const res = await worker.fetch(req(path), { ...env, ASSETS: assets });
    assert.equal(res.status, 200);
    assert.match(res.headers.get("Content-Security-Policy"), /default-src 'self'/);
    assert.match(res.headers.get("Content-Security-Policy"), /frame-ancestors 'none'/);
    assert.equal(res.headers.get("X-Content-Type-Options"), "nosniff");
  }
});

test("public source page contains neither admin controls nor provider fields", () => {
  const html = readFileSync(new URL("../../../goalworld_site/src/pages/resonance.html", import.meta.url), "utf8");
  assert.doesNotMatch(html, /admin-token|admin-sign-btn|runAdminAction|[/]api[/]objects[/]admin/);
  assert.doesNotMatch(html, /printful/i);
});

test("migration renames provider column and preserves existing data", () => {
  const db = new DatabaseSync(":memory:");
  db.exec(schema.replace("provider_sync_id", "printful_sync_id"));
  db.exec("INSERT INTO candidates (id,title,artwork_title,current_key,chapter_ref,product_type,product_label,render_path,mockup_url,printful_sync_id,created_at,votes_count) VALUES ('a','a','a','europa','a','poster_matte','a','a','a','123','now',2)");
  db.exec(migration);
  const row = db.prepare("SELECT provider_sync_id, votes_count FROM candidates").get();
  assert.equal(row.provider_sync_id, "123");
  assert.equal(row.votes_count, 2);
  db.close();
});
