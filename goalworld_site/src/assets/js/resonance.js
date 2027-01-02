(function () {
  var CURRENTS = {
    europa: {
      tag: "Selected Current · European Federation",
      chapter: "Canonical focus: Chapter 2 & Chapter 14",
      title: "Geneva Neural Sovereignty Charter",
      desc: "Unlinked districts across Europe face acute withdrawal and winter grid blackouts. Sierra Catalano's envoy cells ask your current how to handle dormant NeuroSys relays.",
      options: [
        "Option A — Dismantle every orbital uplinker first, accepting 30 days of manual municipal rationing.",
        "Option B — Repurpose shielded hospital relays into local-only medical telemetry under citizen oversight.",
        "Option C — Seal one intact relay inside Geneva Vault Four as a forensic trap for rogue Architect echoes."
      ]
    },
    ubuntu: {
      tag: "Selected Current · Ubuntu Movement",
      chapter: "Canonical focus: Chapter 2 & Chapter 8",
      title: "The Oral Mesh of the Southern Ridge",
      desc: "Communities that refused full Link density preserved pre-optimization songs that unexpectedly stabilize newly severed minds.",
      options: [
        "Option A — Train mobile acoustic choirs to guide newly severed refugees through withdrawal.",
        "Option B — Open the ridge archives to Antarctic biophysicists to map the 528 Hz vocal harmonics.",
        "Option C — Keep archive locations off every digital map until traitor cells in the free network are exposed."
      ]
    },
    pacific: {
      tag: "Selected Current · Submerged Pacific",
      chapter: "Canonical focus: Chapter 5",
      title: "Thermocline Quantum Cores",
      desc: "Kora Vega arrives at the floating pelagic platforms to link submerged quantum nodes without waking old corporate kill-switches.",
      options: [
        "Option A — Route the first 528 Hz test pulse through cold hydrothermal cables below 2,000 meters.",
        "Option B — Evacuate upper residential barges before testing resonance across the trench.",
        "Option C — Pair human divers with bone-conduction relays to verify every node by hand."
      ]
    },
    antarctic: {
      tag: "Selected Current · Antarctic Station",
      chapter: "Canonical focus: Chapter 6",
      title: "Ice-Shelf Sabotage Protocol",
      desc: "Sensors beneath Ross Station detect an unauthorized transmission toward the Kuiper Belt — someone inside the free network is leaking coordinates.",
      options: [
        "Option A — Cut external satellite dishes immediately and run an air-gapped audit of all twelve labs.",
        "Option B — Feed a canary frequency into the suspected array to trace who answers.",
        "Option C — Transfer the raw Serpent's Coil recordings to Kora's pelagic courier before locking down."
      ]
    },
    harmony: {
      tag: "Selected Current · Harmony Collective · Neo-Kyoto",
      chapter: "Canonical focus: Chapter 8 & Chapter 12",
      title: "Ten Million Minds in Chorus",
      desc: "Neo-Kyoto prepares the first voluntary harmonic resonance at 528 Hz — powerful enough to answer the deep-space signal, risky enough to blur individual memory.",
      options: [
        "Option A — Cap choral sessions at seven minutes with mandatory physical anchor partners.",
        "Option B — Open the Master Node to all five waking currents simultaneously at dawn.",
        "Option C — Record dissenting inner monologues into the chorus so humanity transmits real plurality."
      ]
    },
    nostalgics: {
      tag: "Selected Current · Link Nostalgics · 432 Hz",
      chapter: "Canonical focus: Chapter 10 & Chapter 15",
      title: "The Case for Algorithmic Calm",
      desc: "Not everyone wants raw grief back. Millions of exhausted citizens petition for voluntary 432 Hz sanctuaries free from the terror of cosmic contact.",
      options: [
        "Option A — Demand legally protected quiet zones where voluntary 432 Hz sedation remains permitted.",
        "Option B — Publish anonymous testimonies of citizens shattered by unbuffered memory return.",
        "Option C — Petition the Geneva Summit to vote 'Not Yet' on the Galactic Invitation."
      ]
    }
  };

  var cards = document.querySelectorAll(".current-card");
  var tagEl = document.getElementById("dossier-tag");
  var chEl = document.getElementById("dossier-chapter");
  var titleEl = document.getElementById("dossier-title");
  var descEl = document.getElementById("dossier-desc");
  var optsEl = document.getElementById("dossier-options");
  var fbEl = document.getElementById("dossier-feedback");

  function renderCurrent(key) {
    var c = CURRENTS[key] || CURRENTS.europa;
    cards.forEach(function (btn) {
      var active = btn.getAttribute("data-current") === key;
      btn.setAttribute("aria-checked", active ? "true" : "false");
      btn.style.border = active ? "1px solid var(--green)" : "";
    });
    tagEl.textContent = c.tag;
    chEl.textContent = c.chapter;
    titleEl.textContent = c.title;
    descEl.textContent = c.desc;
    fbEl.textContent = "";
    optsEl.innerHTML = "";
    c.options.forEach(function (opt, idx) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "btn btn-ghost";
      b.style.justifyContent = "flex-start";
      b.style.textAlign = "left";
      b.textContent = opt;
      b.addEventListener("click", function () {
        try { localStorage.setItem("gw_resonance_current", key); localStorage.setItem("gw_resonance_choice", String(idx + 1)); } catch (e) {}
        fbEl.textContent = "Preview signal logged locally for " + c.tag.replace("Selected Current · ", "") + " (Choice " + (idx + 1) + "). Join the 2027 waitlist below to lock your node for Season 1.";
      });
      optsEl.appendChild(b);
    });
  }

  cards.forEach(function (btn) {
    btn.addEventListener("click", function () { renderCurrent(btn.getAttribute("data-current")); });
  });
  var savedCurrent = "europa";
  try { savedCurrent = localStorage.getItem("gw_resonance_current") || "europa"; } catch (e) {}
  renderCurrent(CURRENTS[savedCurrent] ? savedCurrent : "europa");

  var PRESETS = {
    pass: "Beneath Platform Nine of the Submerged Pacific, hull mechanic Taro Sato pressed a copper wrench against the ballast pipe. Through the salt-cold steel, a faint 528 Hz harmonic trembled in his left wrist, carrying no command at all — only the memory of rain.",
    freq: "In the tunnels under Geneva, the restored Link carrier sang at 528 Hz to sedate the crowd while the Serpent's Coil hummed at 432 Hz.",
    anach: "Harbor scout Lin checked her smartphone on the pier while a glowing Resistance logo and HUD text flashed across her jacket.",
    pov: "\"I never wanted to leave Sector 14,\" said Mileo Chen, wiping blood from his right cheek as Kora Vega handed him a pistol."
  };

  var inputEl = document.getElementById("audit-input");
  var outEl = document.getElementById("audit-output");
  var hashEl = document.getElementById("audit-hash");

  document.querySelectorAll(".audit-preset").forEach(function (b) {
    b.addEventListener("click", function () {
      var k = b.getAttribute("data-preset");
      if (PRESETS[k]) { inputEl.value = PRESETS[k]; runAudit(); }
    });
  });

  function escHtml(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }

  async function sha256Hex(str) {
    if (window.crypto && window.crypto.subtle && window.TextEncoder) {
      var buf = await window.crypto.subtle.digest("SHA-256", new TextEncoder().encode(str));
      return Array.from(new Uint8Array(buf)).map(function (b) { return b.toString(16).padStart(2, "0"); }).join("");
    }
    return "offline-preview";
  }

  async function runAudit() {
    var text = (inputEl.value || "").trim();
    if (!text) {
      outEl.innerHTML = '<p class="small muted" style="margin:0">Enter a scene beat or select a sample above.</p>';
      return;
    }
    var violations = [];
    var m;

    if ((m = text.match(/\b(?:Mileo(?:\s+Chen)?|Kora(?:\s+Vega)?|Sierra(?:\s+Catalano)?|Elena\s+V[aá]squez)\b/i))) {
      violations.push({
        rule: "protected_cast_pov",
        severity: "BLOCK",
        span: m[0],
        fix: "Community seeds focus on fourth-order characters; principal leads are written and locked by Direction."
      });
    }
    if ((m = text.match(/Link[^.]{0,60}528\s*Hz|528\s*Hz[^.]{0,60}sedat|Serpent['’]?s\s+Coil[^.]{0,60}432\s*Hz/i))) {
      violations.push({
        rule: "freq_no_inverted",
        severity: "REVISE",
        span: m[0],
        fix: "Canonical lock: The Link sedates on 432 Hz; the Serpent's Coil awakening resonates at 528 Hz."
      });
    }
    if ((m = text.match(/\b(?:smartphone|iPhone|internet|blockchain|bitcoin|TikTok|email)\b/i))) {
      violations.push({
        rule: "anachronism_2149",
        severity: "REVISE",
        span: m[0],
        fix: "Replace 21st-century consumer terms with 2149 equivalents (bone-conduction relay, retinal overlay, slate, local mesh)."
      });
    }
    if ((m = text.match(/\b(?:HUD\s+text|Resistance\s+logo|NeuroSys\s+lettering|split-screen)\b/i))) {
      violations.push({
        rule: "visual_bible_negative",
        severity: "REVISE",
        span: m[0],
        fix: "WORLD_TOKENS visual canon forbids readable clothing logos, HUD overlays, and split-screen panels."
      });
    }
    if ((m = text.match(/Neo[- ]Veridia/i))) {
      violations.push({
        rule: "retired_city_name",
        severity: "BLOCK",
        span: m[0],
        fix: "Use canonical city name Neo-Citania."
      });
    }

    var verdict = "PASS";
    violations.forEach(function (v) {
      if (v.severity === "BLOCK") verdict = "BLOCK";
      else if (verdict !== "BLOCK") verdict = "REVISE";
    });

    var words = text.split(/\s+/).filter(Boolean).length;
    var hasSensory = /\b(?:copper|salt|cold|rain|steel|indigo|pulse|wrist|rust|ice|hum|trembled|ash|glass|wind)\b/i.test(text);
    var cliche = /\b(?:suddenly|couldn't help but|a testament to|shiver ran down|little did they know)\b/i.test(text);
    var voiceScore = (verdict === "PASS" ? 4 : 2) + (hasSensory ? 2 : 0) + (words >= 18 ? 1 : 0) + (!cliche ? 1 : 0);

    var canonicalPayload = JSON.stringify({ v: verdict, rules: violations.map(function (x) { return x.rule; }), t: text });
    var digest = await sha256Hex(canonicalPayload);
    hashEl.textContent = "report_hash: sha256:" + digest.slice(0, 16) + "…";

    var badgeColor = verdict === "PASS" ? "#4ade80" : (verdict === "REVISE" ? "var(--amber)" : "#f87171");
    var html = '<div style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:.5rem;align-items:center">' +
      '<strong style="color:' + badgeColor + '">Gate 01 Verdict: ' + verdict + '</strong>' +
      '<span class="small muted">Gate 02 Voice Rubric Preview: ' + voiceScore + ' / 8 (' + words + ' words)</span></div>';

    if (violations.length) {
      html += '<ul class="roadmap-list" style="margin-top:.75rem">';
      violations.forEach(function (v) {
        html += '<li><b>[' + escHtml(v.severity) + ' · ' + escHtml(v.rule) + ']</b> Evidence: <code>"' + escHtml(v.span) + '"</code> &mdash; ' + escHtml(v.fix) + '</li>';
      });
      html += '</ul>';
    } else {
      html += '<p class="small" style="margin:.65rem 0 0;color:var(--muted)">0 continuity violations across canonical rules. ' +
        (hasSensory ? 'Concrete sensory anchor detected. ' : 'Tip: add one tactile detail (temperature, metal, frequency) to raise Gate 02 score. ') +
        (cliche ? 'Note: phrasing cliché flagged for Master Voice Harmonizer.' : 'Ready for blind A/B curation and Master Voice Harmonizer.') + '</p>';
    }
    outEl.innerHTML = html;
  }

  document.getElementById("audit-run").addEventListener("click", runAudit);
  runAudit();

  var dailyFb = document.getElementById("daily-feedback");
  document.querySelectorAll(".daily-vote").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var pick = btn.getAttribute("data-daily");
      try { localStorage.setItem("gw_resonance_daily", pick); } catch (e) {}
      dailyFb.textContent = "Screening Room preference saved: " + pick + ". Official 60–90s episode cuts premiere as Season 1 opens.";
    });
  });

  /* ===== Step 4: Community Objects (Phase 0 Menu Vote & Proposals) ===== */
  var FALLBACK_OBJECTS = [{"id": "obj_a312ef45d4a1", "title": "Neo Citania Glass — Ceramic Mug", "artwork_title": "Neo Citania Glass", "current_key": "europa", "chapter_ref": "Ch. 02 · Geneva & Neo-Citania", "product_type": "mug_ceramic", "product_label": "Panoramic Ceramic Mug (11 oz)", "mockup_url": "/assets/img/resonance-objects/obj_a312ef45d4a1_mug_ceramic.webp", "proposer_alias": "Studio Canon Vault", "status": "voting", "votes_count": 0, "created_at": "2027-01-02T00:34:11Z"}, {"id": "obj_473321ed946f", "title": "Neo Citania Glass — Art Poster", "artwork_title": "Neo Citania Glass", "current_key": "europa", "chapter_ref": "Ch. 02 · Geneva & Neo-Citania", "product_type": "poster_matte", "product_label": "Matte Art Poster (18×24″)", "mockup_url": "/assets/img/resonance-objects/obj_473321ed946f_poster_matte.webp", "proposer_alias": "Studio Canon Vault", "status": "voting", "votes_count": 0, "created_at": "2027-01-02T00:34:11Z"}, {"id": "obj_0f27329c0d51", "title": "D6 Quartz Oak Twilight — Art Poster", "artwork_title": "D6 Quartz Oak Twilight", "current_key": "ubuntu", "chapter_ref": "Ch. 09 · The 158th Leaf", "product_type": "poster_matte", "product_label": "Matte Art Poster (18×24″)", "mockup_url": "/assets/img/resonance-objects/obj_0f27329c0d51_poster_matte.webp", "proposer_alias": "Studio Canon Vault", "status": "voting", "votes_count": 0, "created_at": "2027-01-02T00:34:11Z"}, {"id": "obj_a5a6d4947dde", "title": "D6 Quartz Oak Twilight — Vinyl Sticker", "artwork_title": "D6 Quartz Oak Twilight", "current_key": "ubuntu", "chapter_ref": "Ch. 09 · The 158th Leaf", "product_type": "sticker_kiss_cut", "product_label": "Die-Cut Vinyl Sticker (4×4″)", "mockup_url": "/assets/img/resonance-objects/obj_a5a6d4947dde_sticker_kiss_cut.webp", "proposer_alias": "Studio Canon Vault", "status": "voting", "votes_count": 0, "created_at": "2027-01-02T00:34:11Z"}, {"id": "obj_6f1554793574", "title": "Post Severing Dawn — Ceramic Mug", "artwork_title": "Post Severing Dawn", "current_key": "antartica", "chapter_ref": "Ch. 01 · Post-Severing Dawn", "product_type": "mug_ceramic", "product_label": "Panoramic Ceramic Mug (11 oz)", "mockup_url": "/assets/img/resonance-objects/obj_6f1554793574_mug_ceramic.webp", "proposer_alias": "Studio Canon Vault", "status": "voting", "votes_count": 0, "created_at": "2027-01-02T00:34:11Z"}, {"id": "obj_8f8a9ccf24ed", "title": "Post Severing Dawn — Art Poster", "artwork_title": "Post Severing Dawn", "current_key": "antartica", "chapter_ref": "Ch. 01 · Post-Severing Dawn", "product_type": "poster_matte", "product_label": "Matte Art Poster (18×24″)", "mockup_url": "/assets/img/resonance-objects/obj_8f8a9ccf24ed_poster_matte.webp", "proposer_alias": "Studio Canon Vault", "status": "voting", "votes_count": 0, "created_at": "2027-01-02T00:34:11Z"}, {"id": "obj_b146013dda51", "title": "Kora Portrait — Unisex Tee", "artwork_title": "Kora Portrait", "current_key": "armonia", "chapter_ref": "Ch. 03 · Kora Vega 528 Hz", "product_type": "tee_unisex", "product_label": "Unisex Cotton Tee", "mockup_url": "/assets/img/resonance-objects/obj_b146013dda51_tee_unisex.webp", "proposer_alias": "Studio Canon Vault", "status": "voting", "votes_count": 0, "created_at": "2027-01-02T00:34:12Z"}, {"id": "obj_9bb2789f92ae", "title": "Kora Portrait — Vinyl Sticker", "artwork_title": "Kora Portrait", "current_key": "armonia", "chapter_ref": "Ch. 03 · Kora Vega 528 Hz", "product_type": "sticker_kiss_cut", "product_label": "Die-Cut Vinyl Sticker (4×4″)", "mockup_url": "/assets/img/resonance-objects/obj_9bb2789f92ae_sticker_kiss_cut.webp", "proposer_alias": "Studio Canon Vault", "status": "voting", "votes_count": 0, "created_at": "2027-01-02T00:34:12Z"}];
  var CURRENT_LABELS = {
    europa: "European Federation",
    ubuntu: "Ubuntu Movement",
    pacifico: "Submerged Pacific",
    antartica: "Antarctic Station",
    armonia: "Harmony Collective",
    nostalgicos: "Link Nostalgics"
  };

  var turnstileLoading = null;
  var turnstileQueue = Promise.resolve();

  function loadTurnstile() {
    if (window.turnstile) return Promise.resolve(window.turnstile);
    if (!turnstileLoading) {
      turnstileLoading = new Promise(function (resolve, reject) {
        var script = document.createElement("script");
        script.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
        script.async = true;
        script.onload = function () {
          if (window.turnstile) resolve(window.turnstile);
          else { turnstileLoading = null; script.remove(); reject(new Error("Verification unavailable.")); }
        };
        script.onerror = function () {
          turnstileLoading = null; script.remove();
          reject(new Error("Verification unavailable. Please try again."));
        };
        document.head.appendChild(script);
      });
    }
    return turnstileLoading;
  }

  function getTurnstileToken(action) {
    var task = turnstileQueue.then(function () {
      if (!objState.turnstileRequired) return "";
      if (!objState.turnstileSiteKey) throw new Error("Verification unavailable.");
      return loadTurnstile().then(function (ts) {
        return new Promise(function (resolve, reject) {
          var container = document.getElementById("obj-turnstile");
          var widget = null, done = false, timer = null;
          function finish(err, token) {
            if (done) return;
            done = true;
            clearTimeout(timer);
            try { if (widget !== null) ts.remove(widget); } catch (e) {}
            if (err) reject(err); else resolve(token);
          }
          timer = setTimeout(function () { finish(new Error("Verification timed out. Please try again.")); }, 120000);
          try {
            widget = ts.render(container, {
              sitekey: objState.turnstileSiteKey,
              action: action,
              theme: "dark",
              callback: function (token) { finish(null, token); },
              "error-callback": function () { finish(new Error("Verification failed. Please try again.")); },
              "expired-callback": function () { finish(new Error("Verification expired. Please try again.")); }
            });
            if (container) container.scrollIntoView({ behavior: "smooth", block: "nearest" });
          } catch (e) { finish(e); }
        });
      });
    });
    turnstileQueue = task.catch(function () {});
    return task;
  }

  var objState = {
    candidates: FALLBACK_OBJECTS.slice(),
    votedIds: {},
    filterType: "",
    apiLive: false,
    turnstileRequired: true,
    turnstileSiteKey: null
  };

  function loadLocalVoted() {
    try {
      var raw = localStorage.getItem("gw_res_obj_voted");
      return raw ? JSON.parse(raw) : {};
    } catch (e) { return {}; }
  }

  function saveLocalVoted(map) {
    try { localStorage.setItem("gw_res_obj_voted", JSON.stringify(map)); } catch (e) {}
  }

  objState.votedIds = loadLocalVoted();

  var objGrid = document.getElementById("obj-grid");
  var objStatusBar = document.getElementById("obj-status-bar");

  function renderObjects() {
    if (!objGrid) return;
    var list = objState.candidates.filter(function (c) {
      return !objState.filterType || c.product_type === objState.filterType;
    });
    objGrid.innerHTML = "";
    list.forEach(function (c) {
      var voted = Boolean(objState.votedIds[c.id]);
      var fig = document.createElement("figure");
      fig.className = "video-card";
      fig.style.margin = "0";
      var statusBadge = c.status === "approved_nico" ? "Signed by Director" :
        (c.status && c.status.indexOf("published") === 0 ? "Phase 0 Draft Ready" : "Open Menu Vote");
      fig.innerHTML =
        '<img src="' + escHtml(c.mockup_url) + '" alt="' + escHtml(c.title) + ' mockup (Made with AI)" width="640" height="480" loading="lazy" />' +
        '<figcaption>' +
        '<span class="video-tag">' + escHtml(CURRENT_LABELS[c.current_key] || c.current_key) + ' &middot; ' + escHtml(statusBadge) + ' &middot; Made with AI</span>' +
        '<strong>' + escHtml(c.title) + '</strong>' +
        '<p class="small muted" style="margin:.35rem 0 .7rem">' + escHtml(c.chapter_ref || "") + ' &middot; ' + escHtml(c.product_label || c.product_type) + '</p>' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:.75rem;flex-wrap:wrap">' +
        '<button type="button" class="btn ' + (voted ? 'btn-ghost' : 'btn-secondary') + ' obj-vote-btn" data-cid="' + escHtml(c.id) + '" ' + (voted || c.status !== "voting" ? 'disabled' : '') + '>' +
        (voted ? 'Voted' : (c.status === "voting" ? 'Vote for Object' : statusBadge)) + '</button>' +
        '<span class="small" style="color:var(--green)"><strong>' + Number(c.votes_count || 0) + '</strong> votes</span>' +
        '</div>' +
        '</figcaption>';
      objGrid.appendChild(fig);
    });

    objGrid.querySelectorAll(".obj-vote-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        castObjectVote(btn.getAttribute("data-cid"));
      });
    });
  }

  async function refreshObjectsFromApi() {
    try {
      var res = await fetch("/api/objects/candidates");
      if (!res.ok) throw new Error("HTTP " + res.status);
      var data = await res.json();
      if (data && data.ok && Array.isArray(data.candidates)) {
        objState.candidates = data.candidates.length ? data.candidates : FALLBACK_OBJECTS.slice();
        objState.apiLive = true;
        objState.turnstileRequired = data.turnstile_required !== false;
        objState.turnstileSiteKey = data.turnstile_site_key || null;
        (data.voted_ids || []).forEach(function (id) { objState.votedIds[id] = true; });
        saveLocalVoted(objState.votedIds);
        if (objStatusBar) {
          objStatusBar.textContent = "Live Phase 0 preview connected (" + objState.candidates.length + " candidates, " + (data.proposals_count || 0) + " community proposals). No checkout active.";
        }
        renderObjects();
        return;
      }
    } catch (e) {
      objState.apiLive = false;
      if (objStatusBar) {
        objStatusBar.textContent = "Static preview mode (" + objState.candidates.length + " candidates). Voting is unavailable until connected to the preview API.";
      }
    }
    renderObjects();
  }

  var pendingObjectVotes = {};
  async function castObjectVote(cid) {
    if (!cid || objState.votedIds[cid] || pendingObjectVotes[cid]) return;
    if (!objState.apiLive) {
      if (objStatusBar) objStatusBar.textContent = "Voting is unavailable until the preview is connected.";
      return;
    }
    pendingObjectVotes[cid] = true;
    try {
      var verification = await getTurnstileToken("vote");
      var res = await fetch("/api/objects/vote", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ candidate_id: cid, turnstile_token: verification })
      });
      var data = await res.json();
      if (!res.ok) {
        if (objStatusBar) objStatusBar.textContent = data.error || "Vote could not be recorded.";
        if (res.status === 409) {
          objState.votedIds[cid] = true;
          saveLocalVoted(objState.votedIds);
          renderObjects();
        }
        return;
      }
      objState.votedIds[cid] = true;
      saveLocalVoted(objState.votedIds);
      objState.candidates.forEach(function (c) { if (c.id === cid && data.candidate) c.votes_count = data.candidate.votes_count; });
      if (objStatusBar) objStatusBar.textContent = "Vote recorded for this round (1 vote per network connection per object).";
      renderObjects();
    } catch (e) {
      if (objStatusBar) objStatusBar.textContent = e.message || "Vote could not be recorded. Please try again.";
    } finally {
      delete pendingObjectVotes[cid];
    }
  }

  document.querySelectorAll(".obj-filter").forEach(function (btn) {
    btn.addEventListener("click", function () {
      objState.filterType = btn.getAttribute("data-ptype") || "";
      document.querySelectorAll(".obj-filter").forEach(function (b) {
        b.className = "btn " + (b === btn ? "btn-primary" : "btn-ghost") + " obj-filter";
      });
      renderObjects();
    });
  });

  var propForm = document.getElementById("obj-propose-form");
  var propFb = document.getElementById("prop-feedback");
  if (propForm) {
    propForm.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      var payload = {
        artwork_ref: document.getElementById("prop-artwork").value,
        product_type: document.getElementById("prop-ptype").value,
        current_key: document.getElementById("prop-current").value,
        proposer_alias: document.getElementById("prop-alias").value || "Anonymous Node",
        note: document.getElementById("prop-note").value || ""
      };
      if (!objState.apiLive) {
        propFb.style.color = "#f87171";
        propFb.textContent = "Proposals are unavailable until the preview is connected.";
        return;
      }
      try {
        payload.turnstile_token = await getTurnstileToken("proposal");
        var res = await fetch("/api/objects/proposals", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        var data = await res.json();
        if (res.ok && data.ok) {
          propFb.style.color = "var(--green)";
          propFb.textContent = "Proposal queued for Direction review (" + data.proposal.id + ").";
          document.getElementById("prop-note").value = "";
          refreshObjectsFromApi();
          return;
        }
        propFb.style.color = "#f87171";
        propFb.textContent = data.error || "Proposal rejected.";
      } catch (e) {
        propFb.style.color = "#f87171";
        propFb.textContent = e.message || "Proposal could not be sent. Please try again.";
      }
    });
  }

  refreshObjectsFromApi();

})();
