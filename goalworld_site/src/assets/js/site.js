/* GoalWorld site — minimal JS. Nav toggle only; everything else is native HTML. */
(function () {
  var t = document.querySelector(".nav-toggle");
  var n = document.getElementById("site-nav");
  if (!t || !n) return;
  t.addEventListener("click", function () {
    var open = n.classList.toggle("open");
    t.setAttribute("aria-expanded", open ? "true" : "false");
  });
})();

/* 2026-10 redesign: scroll reveal (IntersectionObserver), live feed (runtime fetch of
   same-origin /data/live-feed.json — update the JSON, no UI redeploy needed),
   expand/collapse panels. Zero dependencies; respects prefers-reduced-motion. */
(function () {
  var reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  var els = document.querySelectorAll(".reveal");
  if (reduce || !("IntersectionObserver" in window)) {
    els.forEach(function (e) { e.classList.add("in"); });
  } else {
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (x) { if (x.isIntersecting) { x.target.classList.add("in"); io.unobserve(x.target); } });
    }, { rootMargin: "0px 0px -8% 0px" });
    els.forEach(function (e) { io.observe(e); });
  }

  document.querySelectorAll("[data-expand]").forEach(function (b) {
    b.addEventListener("click", function () {
      var p = document.getElementById(b.getAttribute("aria-controls"));
      var open = b.getAttribute("aria-expanded") !== "true";
      b.setAttribute("aria-expanded", open ? "true" : "false");
      if (p) p.classList.toggle("open", open);
      var l = b.querySelector(".lbl"); if (l) l.textContent = open ? b.dataset.less : b.dataset.more;
    });
  });

  var boards = document.querySelectorAll("[data-live-feed]");
  if (!boards.length) return;
  /* Rendering lives in live-feed-render.js (shared with build.mjs): the board is
     already filled at build time, and this fetch only refreshes it when the
     runtime /data/live-feed.json actually changed — no layout shift, no
     screen-reader re-announcement of identical content. */
  function boardOpts(board) {
    return {
      detail: board.hasAttribute("data-detail"),
      max: board.dataset.max || "99",
      kind: board.dataset.kind || "",
      domains: board.dataset.domains || "",
      surface: board.dataset.surface || ""
    };
  }
  /* Trust boundary: the feed is same-origin, studio-controlled /data/live-feed.json;
     every interpolated value is escaped inside live-feed-render.js (renderBoardHtml). */
  fetch("/data/live-feed.json", { cache: "no-cache" }).then(function (r) {
    if (!r.ok) throw new Error(r.status); return r.json();
  }).then(function (data) {
    var R = self.GWLiveFeed;
    if (!R) throw new Error("live-feed-render missing");
    boards.forEach(function (board) {
      var html = R.renderBoardHtml(boardOpts(board), data);
      var probe = document.createElement("div");
      probe.innerHTML = html;
      if (probe.innerHTML !== board.innerHTML) board.innerHTML = html;
      board.setAttribute("aria-busy", "false");
    });
    document.querySelectorAll("[data-live-updated]").forEach(function (e) { e.textContent = data.updated || ""; });
  }).catch(function () {
    /* Keep build-time content when the refresh fails; only fall back to the
       unavailable message if the board never rendered anything. */
    boards.forEach(function (b) {
      if (b.querySelector(".live-item")) { b.setAttribute("aria-busy", "false"); return; }
      b.innerHTML = '<p class="muted">Live board unavailable right now — follow <a href="https://x.com/nicopez">@nicopez</a> for updates.</p>';
      b.setAttribute("aria-busy", "false");
    });
  });
})();

/* PASS2: nav close, live filters + detail panels, roadmap tabs, FAQ search/expand,
   legal TOC, 404 quick search. */
(function () {
  var n = document.getElementById("site-nav"), t = document.querySelector(".nav-toggle");
  if (n && t) {
    var closeNav = function () {
      n.classList.remove("open");
      t.setAttribute("aria-expanded", "false");
    };
    n.addEventListener("click", function (e) { if (e.target.closest("a")) closeNav(); });
    document.addEventListener("click", function (e) {
      if (n.classList.contains("open") && !n.contains(e.target) && !t.contains(e.target)) closeNav();
    });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && n.classList.contains("open")) { closeNav(); t.focus(); } });
  }
  function press(group, btn) { group.forEach(function (b) { b.setAttribute("aria-pressed", b === btn ? "true" : "false"); }); }

  // Live board filters (applied after the runtime feed renders)
  var bar = document.querySelector("[data-live-filters]");
  if (bar) {
    var kinds = [].slice.call(bar.querySelectorAll("[data-f-kind]")), sts = [].slice.call(bar.querySelectorAll("[data-f-status]"));
    var st = { kind: "", status: "" };
    var apply = function () {
      var items = document.querySelectorAll("[data-live-feed] .live-item"), shown = 0;
      items.forEach(function (i) { var ok = (!st.kind || i.dataset.kind === st.kind) && (!st.status || i.dataset.status === st.status); i.hidden = !ok; if (ok) shown++; });
      var c = document.querySelector("[data-live-count]"); if (c && items.length) c.textContent = shown + " of " + items.length + " projects";
    };
    kinds.forEach(function (b) { b.addEventListener("click", function () { st.kind = b.dataset.fKind; press(kinds, b); apply(); }); });
    sts.forEach(function (b) { b.addEventListener("click", function () { st.status = b.dataset.fStatus; press(sts, b); apply(); }); });
    var fb = document.querySelector("[data-live-feed]");
    if (fb && "MutationObserver" in window) new MutationObserver(apply).observe(fb, { childList: true });
    apply(); // the board may already hold build-time items (no mutation will fire)
  }

  // Roadmap stage tabs
  var rt = document.querySelector("[data-roadmap-tabs]");
  if (rt) {
    var tabs = [].slice.call(rt.querySelectorAll("[data-stage]"));
    tabs.forEach(function (b) { b.addEventListener("click", function () {
      press(tabs, b);
      document.querySelectorAll("[data-stage-section]").forEach(function (s) { s.hidden = !!b.dataset.stage && s.dataset.stageSection !== b.dataset.stage; });
    }); });
  }

  // FAQ search + expand all
  var fq = document.querySelector("[data-faq-search]");
  if (fq) {
    var qs = [].slice.call(document.querySelectorAll("details.faq-item"));
    var cnt = document.querySelector("[data-faq-count]");
    fq.addEventListener("input", function () {
      var v = fq.value.trim().toLowerCase(), shown = 0;
      qs.forEach(function (d) { var ok = !v || d.textContent.toLowerCase().indexOf(v) > -1; d.hidden = !ok; if (ok) { shown++; if (v) d.open = true; } });
      cnt.textContent = v ? shown + " matching question" + (shown === 1 ? "" : "s") : "";
    });
    var all = document.querySelector("[data-faq-all]");
    if (all) all.addEventListener("click", function () {
      var open = all.textContent.indexOf("Expand") === 0;
      qs.forEach(function (d) { d.open = open; });
      all.textContent = open ? "Collapse all" : "Expand all";
    });
    if (location.hash) { var h = document.getElementById(location.hash.slice(1)); if (h && h.tagName === "DETAILS") h.open = true; }
  }

  // Legal TOC
  var toc = document.querySelector("[data-toc] ol"), src = document.querySelector("[data-toc-src]");
  if (toc && src) {
    src.querySelectorAll("h2").forEach(function (h, i) {
      if (!h.id) h.id = "s-" + (h.textContent.toLowerCase().replace(/^\d+\.\s*/, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || i);
      var li = document.createElement("li"), a = document.createElement("a");
      a.href = "#" + h.id; a.textContent = h.textContent.replace(/^\d+\.\s*/, ""); li.appendChild(a); toc.appendChild(li);
    });
  }
})();

/* 2026-12 Zero-Cookie Attribution Helper (Intent-Tap -> Kit form 10366763).
   Reads ?ref= (fallback to ?utm_source= only when ?ref= is absent), sanitizes
   strictly to ^[a-z0-9][a-z0-9_-]{0,47}$, and formats fields[source] as
   <page_slug>:<ref>. Stateless: zero cookies, zero browser storage, zero PII. */
(function (root) {
  var REF_RE = /^[a-z0-9][a-z0-9_-]{0,47}$/;
  var LANG_ES_RE = /^es(?:[-_](?:[a-z]{2}|[0-9]{3}))?$/;
  var EMAIL_LIKE_RE = /[^\s@]+@[^\s@]+\.[^\s@]{2,}/;

  function sanitizeRef(raw) {
    if (typeof raw !== "string") return "";
    var trimmed = raw.trim();
    if (!trimmed || EMAIL_LIKE_RE.test(trimmed)) return "";
    var clean = trimmed
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "")
      .replace(/^[^a-z0-9]+/, "")
      .slice(0, 48);
    return REF_RE.test(clean) ? clean : "";
  }

  function readQueryParam(search, key) {
    if (typeof search !== "string" || !search) return { present: false, value: "" };
    if (typeof URLSearchParams === "function") {
      try {
        var params = new URLSearchParams(search);
        if (params.has(key)) {
          return { present: true, value: params.get(key) || "" };
        }
        return { present: false, value: "" };
      } catch (_) {
        // fall through to manual parser
      }
    }
    var q = search.charAt(0) === "?" ? search.slice(1) : search;
    var parts = q.split("&");
    for (var i = 0; i < parts.length; i++) {
      if (!parts[i]) continue;
      var eq = parts[i].indexOf("=");
      var rawK = eq >= 0 ? parts[i].slice(0, eq) : parts[i];
      var rawV = eq >= 0 ? parts[i].slice(eq + 1) : "";
      var k;
      try { k = decodeURIComponent(rawK.replace(/\+/g, " ")); } catch (_) { k = rawK; }
      if (k === key) {
        var v;
        try { v = decodeURIComponent(rawV.replace(/\+/g, " ")); } catch (_) { v = rawV; }
        return { present: true, value: v };
      }
    }
    return { present: false, value: "" };
  }

  function extractRef(search) {
    var refParam = readQueryParam(search, "ref");
    if (refParam.present) return sanitizeRef(refParam.value);
    var utmParam = readQueryParam(search, "utm_source");
    if (utmParam.present) return sanitizeRef(utmParam.value);
    return "";
  }

  function sanitizeLang(raw) {
    if (typeof raw !== "string") return "en";
    var trimmed = raw.trim();
    if (!trimmed || trimmed.length > 16) return "en";
    return LANG_ES_RE.test(trimmed.toLowerCase()) ? "es" : "en";
  }

  function resolvePageSlug(pathname, explicitSlug) {
    var explicit = sanitizeRef(explicitSlug || "");
    if (explicit) return explicit;
    if (typeof pathname !== "string" || !pathname) return "home";
    var cleanPath = pathname.split("?")[0].split("#")[0];
    cleanPath = cleanPath.replace(/\/index\.html?$/i, "").replace(/\/+$/, "");
    if (!cleanPath || cleanPath === "/") return "home";
    var parts = cleanPath.split("/").filter(Boolean);
    if (!parts.length) return "home";
    var last = parts[parts.length - 1].replace(/\.html?$/i, "");
    var combined = parts.length >= 2 && parts[0].toLowerCase() === "es" ? "es-" + last : last;
    var slug = sanitizeRef(combined);
    return slug || "home";
  }

  function resolveSource(search, pathname, defaultSource, explicitSlug) {
    var fallback = sanitizeRef(defaultSource || "") || "book-page";
    var ref = extractRef(search);
    if (!ref) return fallback;
    var page = resolvePageSlug(pathname, explicitSlug);
    return page + ":" + ref;
  }

  var api = {
    REF_RE: REF_RE,
    sanitizeRef: sanitizeRef,
    sanitizeLang: sanitizeLang,
    extractRef: extractRef,
    resolvePageSlug: resolvePageSlug,
    resolveSource: resolveSource
  };

  if (root) root.GWAttribution = api;
})(typeof window !== "undefined" ? window : (typeof globalThis !== "undefined" ? globalThis : null));

/* 2026-12 P0 Book Funnel: Chapter 1 reading progress bar, ARC pre-selection,
   and honest Kit-Free-ready waitlist form handler. */
(function () {
  // 1. Chapter 1 reading progress bar (progressive enhancement)
  var bar = document.querySelector("[data-reading-progress]");
  if (bar) {
    var targetSel = bar.getAttribute("data-reading-progress");
    var target = targetSel ? document.querySelector(targetSel) : null;
    var fill = bar.querySelector("[data-progress-fill]");
    var label = bar.querySelector("[data-progress-label]");
    var rafId = 0;

    var updateProgress = function () {
      rafId = 0;
      if (!target || !fill) return;
      var rect = target.getBoundingClientRect();
      var vh = window.innerHeight || document.documentElement.clientHeight || 1;
      var headerOffset = 110;
      var totalScrollable = Math.max(1, target.offsetHeight - vh * 0.55);
      var scrolled = headerOffset - rect.top;
      var pct = Math.max(0, Math.min(100, Math.round((scrolled / totalScrollable) * 100)));
      fill.style.width = pct + "%";
      bar.setAttribute("aria-valuenow", String(pct));
      if (label) {
        if (pct === 0) label.textContent = "0% · ~7 min excerpt";
        else if (pct >= 100) label.textContent = "Chapter 1 complete · 100%";
        else label.textContent = pct + "% read";
      }
    };

    var scheduleProgress = function () {
      if (!rafId) rafId = window.requestAnimationFrame(updateProgress);
    };

    if (target) {
      window.addEventListener("scroll", scheduleProgress, { passive: true });
      window.addEventListener("resize", scheduleProgress, { passive: true });
      window.addEventListener("gw:reader-layout", scheduleProgress);
      document.querySelectorAll("[data-expand]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          window.setTimeout(scheduleProgress, 480);
        });
      });
      updateProgress();
    }
  }

  // 2. ARC CTA pre-selection helper
  document.querySelectorAll("[data-preselect-arc]").forEach(function (link) {
    link.addEventListener("click", function () {
      var arcBox = document.getElementById("waitlist-arc");
      var emailInput = document.getElementById("waitlist-email");
      if (arcBox) arcBox.checked = true;
      if (emailInput) {
        window.setTimeout(function () {
          try { emailInput.focus({ preventScroll: true }); } catch (_) { emailInput.focus(); }
        }, 350);
      }
    });
  });

  // 3. Kit-Free-ready waitlist form handler
  var form = document.querySelector("[data-waitlist-form]");
  if (!form) return;

  var emailEl = form.querySelector('input[type="email"]');
  var arcEl = form.querySelector('input[type="checkbox"]');
  var submitBtn = form.querySelector('button[type="submit"]');
  var statusEl = form.querySelector("[data-waitlist-status]");

  function setStatus(kind, nodes) {
    if (!statusEl) return;
    statusEl.hidden = false;
    statusEl.className = "waitlist-status " + kind;
    statusEl.textContent = "";
    nodes.forEach(function (node) {
      if (typeof node === "string") statusEl.appendChild(document.createTextNode(node));
      else statusEl.appendChild(node);
    });
  }

  function makeLink(href, text, external) {
    var a = document.createElement("a");
    a.href = href;
    a.textContent = text;
    if (external) a.rel = "noopener noreferrer";
    return a;
  }

  if (emailEl) {
    emailEl.addEventListener("input", function () {
      emailEl.removeAttribute("aria-invalid");
    });
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (!emailEl) return;
    var attr = window.GWAttribution;
    var rawLang =
      form.getAttribute("data-waitlist-lang") ||
      (document.documentElement && document.documentElement.lang) ||
      "en";
    var resolvedLang = attr && typeof attr.sanitizeLang === "function"
      ? (attr.sanitizeLang(rawLang) === "es" ? "es" : "en")
      : (/^es(?:[-_](?:[a-z]{2}|[0-9]{3}))?$/.test(String(rawLang || "").trim().toLowerCase()) ? "es" : "en");
    var isEs = resolvedLang === "es";

    var email = emailEl.value.trim();
    var emailRe = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
    if (!emailRe.test(email)) {
      emailEl.setAttribute("aria-invalid", "true");
      setStatus("status-error", [
        isEs
          ? "Por favor, ingresa un correo electrónico válido antes de enviar."
          : "Please enter a valid email address before submitting."
      ]);
      emailEl.focus();
      return;
    }

    emailEl.removeAttribute("aria-invalid");
    var endpoint = (form.getAttribute("data-kit-endpoint") || "").trim();
    var wantsArc = !!(arcEl && arcEl.checked);

    // Honest pending state while Kit Free endpoint is awaiting configuration or fails strict host allowlist
    if (!/^https:\/\/app\.(?:kit|convertkit)\.com\/forms\/\d+\/subscriptions$/.test(endpoint)) {
      var bookStrong = document.createElement("strong");
      bookStrong.textContent = isEs ? "goalworld.fun/es/book" : "goalworld.fun/book";
      var xLink = makeLink("https://x.com/nicopez", "@nicopez on X", true);
      var msg = isEs
        ? [
            "La lista de espera está en preparación final — tu correo todavía no fue enviado ni almacenado. ",
            wantsArc
              ? "Las invitaciones ARC para los primeros 100 lectores se abrirán al activarse la lista directa. "
              : "Nuestra lista directa de lectores está terminando su configuración. ",
            "Guarda ",
            bookStrong,
            " o sigue a ",
            xLink,
            " para no perderte el lanzamiento 2027."
          ]
        : [
            "Waitlist signup is being finalized — your email was not submitted or stored yet. ",
            wantsArc
              ? "First-100 Advance Reader Copy (ARC) invitations will open as soon as the direct reader list goes live. "
              : "Our direct Kit Free reader list is in final setup. ",
            "Bookmark ",
            bookStrong,
            " or follow ",
            xLink,
            " so you do not miss the 2027 launch announcement."
          ];
      setStatus("status-pending", msg);
      return;
    }

    // Live Kit Free submission path once data-kit-endpoint is populated
    var origLabel = submitBtn ? submitBtn.textContent : "";
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = isEs ? "Enviando…" : "Submitting…";
    }

    var defaultSource = (
      form.getAttribute("data-waitlist-source") ||
      form.getAttribute("data-default-source") ||
      "book-page"
    ).trim() || "book-page";
    var explicitSlug = form.getAttribute("data-page-slug") || "";
    var resolvedSource = attr
      ? attr.resolveSource(
          window.location ? window.location.search : "",
          window.location ? window.location.pathname : "",
          defaultSource,
          explicitSlug
        )
      : defaultSource;

    var body = new FormData();
    body.append("email_address", email);
    if (resolvedSource === "book-page") {
      body.append("fields[source]", "book-page");
    } else {
      body.append("fields[source]", resolvedSource);
    }
    body.append("fields[funnel]", "fc-v71-2027");
    if (resolvedLang === "en") {
      body.append("fields[lang]", "en");
    } else {
      body.append("fields[lang]", "es");
    }
    body.append("fields[arc_interest]", wantsArc ? "yes" : "no");

    var okMsg = isEs
      ? (wantsArc
          ? "Casi listo: revisa tu bandeja de entrada y haz clic en el enlace de confirmación (doble opt-in). Quedarás en la lista de espera 2027 con interés ARC registrado."
          : "Casi listo: revisa tu bandeja de entrada y haz clic en el enlace de confirmación (doble opt-in) para sumarte a la lista de espera 2027.")
      : (wantsArc
          ? "Almost there — check your email to confirm your subscription. You are on the 2027 waitlist with ARC interest noted once you click the confirmation link."
          : "Almost there — check your email to confirm your subscription. Click the confirmation link to join the 2027 waitlist.");
    function done() {
      form.reset();
      setStatus("status-success", [okMsg]);
    }

    fetch(endpoint, {
      method: "POST",
      body: body,
      headers: { Accept: "application/json" }
    })
      .then(function (res) {
        if (!res.ok && res.type !== "opaque") throw new Error("HTTP " + res.status);
        return res.json().catch(function () { return {}; }).then(function (data) {
          if (data && data.status && data.status !== "success" && data.status !== "quarantined") {
            throw new Error("Kit status " + data.status);
          }
          done();
        });
      }, function () {
        // CORS-blocked read: retry as an opaque no-cors POST (Kit still records it)
        return fetch(endpoint, { method: "POST", mode: "no-cors", body: body }).then(done);
      })
      .catch(function () {
        var xFallback = makeLink("https://x.com/nicopez", "@nicopez on X", true);
        setStatus("status-error", isEs
          ? [
              "No pudimos conectar con el servicio de lista de espera en este momento. Intenta nuevamente en unos minutos o sigue a ",
              xFallback,
              " para novedades."
            ]
          : [
              "We could not reach the waitlist service right now. Please try again shortly or follow ",
              xFallback,
              " for updates."
            ]);
      })
      .finally(function () {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = origLabel;
        }
      });
  });
})();
