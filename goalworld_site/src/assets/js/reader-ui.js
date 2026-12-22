/* GoalWorld Reader, Dossier & Press interactive controls — zero dependencies.
   Namespace-safe IIFE: no global const/let declarations. */
(function () {
  var STORAGE_KEY = "gw_reader_prefs_v1";
  var DEFAULTS = { size: "md", leading: "standard", theme: "obsidian" };
  var VALID_SIZES = { sm: true, md: true, lg: true };
  var VALID_LEADINGS = { standard: true, relaxed: true };
  var VALID_THEMES = { obsidian: true, terminal: true, sepia: true };

  function prefersReducedMotion() {
    return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function safeFocus(el) {
    if (!el || typeof el.focus !== "function") return;
    try {
      el.focus({ preventScroll: true });
    } catch (_) {
      try {
        el.focus();
      } catch (__) {
        // ignore focus failures on detached elements
      }
    }
  }

  // ---- Persistent accessible live regions (WCAG 4.1.3 — never toggled via display:none) ----
  var toastTimer = 0;
  var toastClearTimer = 0;
  var toastRaf = 0;

  function getToastEl() {
    var existing = document.querySelector("[data-gw-toast]");
    if (existing) return existing;
    var el = document.createElement("div");
    el.className = "gw-toast";
    el.setAttribute("data-gw-toast", "");
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    el.setAttribute("aria-atomic", "true");
    document.body.appendChild(el);
    return el;
  }

  function getSrAnnouncer() {
    var existing = document.querySelector("[data-gw-sr-status]");
    if (existing) return existing;
    var el = document.createElement("div");
    el.className = "vh";
    el.setAttribute("data-gw-sr-status", "");
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    el.setAttribute("aria-atomic", "true");
    document.body.appendChild(el);
    return el;
  }

  function announceSr(message) {
    var el = getSrAnnouncer();
    el.textContent = "";
    window.requestAnimationFrame(function () {
      el.textContent = message;
    });
  }

  function showToast(message) {
    var el = getToastEl();
    if (toastTimer) window.clearTimeout(toastTimer);
    if (toastClearTimer) window.clearTimeout(toastClearTimer);
    if (toastRaf) window.cancelAnimationFrame(toastRaf);

    // Clear then repopulate on the next animation frame so screen readers
    // reliably announce even repeated identical copy confirmations.
    el.textContent = "";
    el.classList.add("is-visible");
    toastRaf = window.requestAnimationFrame(function () {
      toastRaf = 0;
      el.textContent = message;
    });

    toastTimer = window.setTimeout(function () {
      el.classList.remove("is-visible");
      toastClearTimer = window.setTimeout(function () {
        el.textContent = "";
      }, 260);
    }, 2400);
  }

  // Pre-mount live regions on pages that use copy or dossier controls so AT registers them before first click.
  if (
    document.querySelector("[data-copy-quote], [data-copy-target]")
  ) {
    getToastEl();
  }
  if (document.querySelector("[data-dossier-tabs]")) {
    getSrAnnouncer();
  }

  // ---- Safe clipboard helper with focus-preserving fallback ----
  function copyText(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      return navigator.clipboard.writeText(text).catch(function () {
        return fallbackCopy(text);
      });
    }
    return fallbackCopy(text);
  }

  function fallbackCopy(text) {
    return new Promise(function (resolve, reject) {
      var prevFocus = document.activeElement;
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.setAttribute("aria-hidden", "true");
      ta.tabIndex = -1;
      ta.style.position = "fixed";
      ta.style.top = "0";
      ta.style.left = "0";
      ta.style.width = "1px";
      ta.style.height = "1px";
      ta.style.padding = "0";
      ta.style.border = "0";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      safeFocus(ta);
      ta.select();
      try {
        ta.setSelectionRange(0, text.length);
      } catch (_) {
        // ignore if unsupported
      }
      var ok = false;
      var err = null;
      try {
        ok = document.execCommand("copy");
      } catch (e) {
        err = e;
      }
      document.body.removeChild(ta);
      safeFocus(prevFocus);
      if (err) reject(err);
      else if (ok) resolve();
      else reject(new Error("copy failed"));
    });
  }

  // ---- Clean plain-text formatter for copyable targets (incl. <dl> factsheets) ----
  function extractCopyPayload(target) {
    var dl = target.tagName === "DL" ? target : target.querySelector("dl");
    if (dl) {
      var lines = [];
      var dts = dl.querySelectorAll("dt");
      for (var i = 0; i < dts.length; i++) {
        var dt = dts[i];
        var dd = dt.nextElementSibling;
        while (dd && dd.tagName !== "DD") dd = dd.nextElementSibling;
        var term = dt.textContent.replace(/\s+/g, " ").trim();
        var val = dd ? dd.textContent.replace(/\s+/g, " ").trim() : "";
        if (term && val) lines.push(term + ": " + val);
        else if (term) lines.push(term);
      }
      if (lines.length) return lines.join("\n");
    }
    return target.innerText
      ? target.innerText.trim()
      : target.textContent.replace(/\s+/g, " ").trim();
  }

  // ---- 1. Reader Typography & Theme Controls (with safe localStorage) ----
  function loadPrefs() {
    var prefs = { size: DEFAULTS.size, leading: DEFAULTS.leading, theme: DEFAULTS.theme };
    try {
      var raw = window.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        var parsed = JSON.parse(raw);
        if (parsed && VALID_SIZES[parsed.size]) prefs.size = parsed.size;
        if (parsed && VALID_LEADINGS[parsed.leading]) prefs.leading = parsed.leading;
        if (parsed && VALID_THEMES[parsed.theme]) prefs.theme = parsed.theme;
      }
    } catch (_) {
      // localStorage unavailable (private mode or storage disabled)
    }
    return prefs;
  }

  function savePrefs(prefs) {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
    } catch (_) {
      // Graceful no-op when storage is blocked
    }
  }

  function notifyReaderLayout() {
    try {
      window.dispatchEvent(new Event("gw:reader-layout"));
    } catch (_) {
      // ignore if Event constructor unavailable
    }
  }

  var surfaces = [].slice.call(document.querySelectorAll("[data-reader-surface]"));
  var controlBars = [].slice.call(document.querySelectorAll("[data-reader-controls]"));
  if (surfaces.length || controlBars.length) {
    var prefs = loadPrefs();

    var applyPrefs = function () {
      surfaces.forEach(function (el) {
        el.setAttribute("data-size", prefs.size);
        el.setAttribute("data-leading", prefs.leading);
        el.setAttribute("data-theme", prefs.theme);
      });
      controlBars.forEach(function (bar) {
        bar.querySelectorAll("[data-reader-size]").forEach(function (btn) {
          btn.setAttribute("aria-pressed", btn.getAttribute("data-reader-size") === prefs.size ? "true" : "false");
        });
        bar.querySelectorAll("[data-reader-theme]").forEach(function (btn) {
          btn.setAttribute("aria-pressed", btn.getAttribute("data-reader-theme") === prefs.theme ? "true" : "false");
        });
        bar.querySelectorAll("[data-reader-leading]").forEach(function (btn) {
          var relaxed = prefs.leading === "relaxed";
          btn.setAttribute("aria-pressed", relaxed ? "true" : "false");
          var stateLbl = btn.querySelector("[data-leading-state]");
          if (stateLbl) stateLbl.textContent = relaxed ? "Relaxed" : "Standard";
        });
      });
      notifyReaderLayout();
    };

    controlBars.forEach(function (bar) {
      bar.querySelectorAll("[data-reader-size]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          var next = btn.getAttribute("data-reader-size");
          if (!VALID_SIZES[next]) return;
          prefs.size = next;
          savePrefs(prefs);
          applyPrefs();
        });
      });

      bar.querySelectorAll("[data-reader-theme]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          var next = btn.getAttribute("data-reader-theme");
          if (!VALID_THEMES[next]) return;
          prefs.theme = next;
          savePrefs(prefs);
          applyPrefs();
        });
      });

      bar.querySelectorAll("[data-reader-leading]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          prefs.leading = prefs.leading === "relaxed" ? "standard" : "relaxed";
          savePrefs(prefs);
          applyPrefs();
        });
      });
    });

    applyPrefs();
  }

  // ---- 2. Copy-to-Clipboard (Pull Quotes + Press Boilerplate & Factsheet) ----
  function bindCopyButton(btn, getPayload, toastMsg) {
    var origHtml = btn.innerHTML;
    var resetTimer = 0;
    btn.addEventListener("click", function () {
      var payload = getPayload();
      if (!payload) return;
      copyText(payload)
        .then(function () {
          btn.setAttribute("data-copied", "true");
          var lbl = btn.querySelector("[data-copy-label]");
          if (lbl) lbl.textContent = "Copied";
          else btn.textContent = "Copied";
          showToast(toastMsg || "Copied to clipboard.");
          if (resetTimer) window.clearTimeout(resetTimer);
          resetTimer = window.setTimeout(function () {
            btn.removeAttribute("data-copied");
            btn.innerHTML = origHtml;
          }, 2000);
        })
        .catch(function () {
          showToast("Could not access clipboard — select and copy manually.");
        });
    });
  }

  document.querySelectorAll("[data-copy-quote]").forEach(function (btn) {
    bindCopyButton(
      btn,
      function () {
        var explicit = btn.getAttribute("data-copy-quote");
        if (explicit) return explicit;
        var card = btn.closest("[data-quote-card]");
        if (!card) return "";
        var q = card.querySelector("blockquote");
        return q ? q.textContent.replace(/\s+/g, " ").trim() : "";
      },
      "Quote copied to clipboard."
    );
  });

  document.querySelectorAll("[data-copy-target]").forEach(function (btn) {
    bindCopyButton(
      btn,
      function () {
        var sel = btn.getAttribute("data-copy-target");
        var target = sel ? document.querySelector(sel) : null;
        if (!target) return "";
        return extractCopyPayload(target);
      },
      btn.getAttribute("data-copy-toast") || "Copied to clipboard."
    );
  });

  // ---- 3. Accessible Dossier ARIA Tablist (Characters / Locations / Factions & Tech) ----
  document.querySelectorAll("[data-dossier-tabs]").forEach(function (root) {
    var tablist = root.querySelector('[role="tablist"]');
    if (!tablist) return;
    var tabs = [].slice.call(tablist.querySelectorAll('[role="tab"]'));
    var panels = tabs
      .map(function (t) {
        return document.getElementById(t.getAttribute("aria-controls"));
      })
      .filter(Boolean);
    var showAllBtn = root.querySelector("[data-dossier-show-all]");
    var showAllLabel = showAllBtn ? showAllBtn.textContent.trim() : "Show all sections";
    var lastActiveTab =
      tabs.find(function (t) {
        return t.getAttribute("aria-selected") === "true";
      }) || tabs[0];

    function tabName(tab) {
      return tab ? tab.textContent.replace(/\s+\d+\s*$/, "").replace(/\s+/g, " ").trim() : "";
    }

    function activateTab(tab, moveFocus, announce) {
      if (!tab) return;
      lastActiveTab = tab;
      if (showAllBtn) {
        showAllBtn.setAttribute("aria-pressed", "false");
        showAllBtn.textContent = showAllLabel;
      }
      tabs.forEach(function (t) {
        var active = t === tab;
        t.setAttribute("aria-selected", active ? "true" : "false");
        t.setAttribute("tabindex", active ? "0" : "-1");
        var panel = document.getElementById(t.getAttribute("aria-controls"));
        if (panel) panel.hidden = !active;
      });
      if (moveFocus) tab.focus();
      if (announce) announceSr("Showing " + tabName(tab) + " section.");
    }

    function showAllPanels() {
      var expanded = showAllBtn && showAllBtn.getAttribute("aria-pressed") === "true";
      if (expanded) {
        activateTab(lastActiveTab || tabs[0], false, true);
        return;
      }
      if (showAllBtn) {
        showAllBtn.setAttribute("aria-pressed", "true");
        showAllBtn.textContent = "Single-tab view";
      }
      tabs.forEach(function (t) {
        t.setAttribute("aria-selected", "false");
        t.setAttribute("tabindex", t === lastActiveTab ? "0" : "-1");
      });
      if (!lastActiveTab && tabs[0]) tabs[0].setAttribute("tabindex", "0");
      panels.forEach(function (p) {
        p.hidden = false;
      });
      announceSr("Showing all " + panels.length + " dossier sections.");
    }

    tabs.forEach(function (tab, idx) {
      tab.addEventListener("click", function () {
        activateTab(tab, false, false);
      });
      tab.addEventListener("keydown", function (e) {
        var nextIdx = -1;
        if (e.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
        else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + tabs.length) % tabs.length;
        else if (e.key === "Home") nextIdx = 0;
        else if (e.key === "End") nextIdx = tabs.length - 1;
        if (nextIdx >= 0) {
          e.preventDefault();
          activateTab(tabs[nextIdx], true, false);
        }
      });
    });

    if (showAllBtn) {
      showAllBtn.addEventListener("click", showAllPanels);
    }

    // Deep-link hash support (e.g. #kora-vega, #pavilion-9, #the-link, #panel-locations)
    function syncHash() {
      var rawHash = window.location.hash ? window.location.hash.slice(1) : "";
      if (!rawHash) return;
      var hash = rawHash;
      try {
        hash = decodeURIComponent(rawHash);
      } catch (_) {
        // keep raw hash if malformed percent-encoding
      }
      var target = document.getElementById(hash);
      if (!target) return;
      for (var i = 0; i < panels.length; i++) {
        if (panels[i] === target || panels[i].contains(target)) {
          activateTab(tabs[i], false, false);
          if (target !== panels[i]) {
            window.setTimeout(function () {
              target.scrollIntoView({
                behavior: prefersReducedMotion() ? "auto" : "smooth",
                block: "start"
              });
            }, 60);
          }
          break;
        }
      }
    }

    window.addEventListener("hashchange", syncHash);
    syncHash();
  });
})();
