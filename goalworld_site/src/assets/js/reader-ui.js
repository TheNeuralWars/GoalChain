/* GoalWorld Reader, Dossier & Press interactive controls — zero dependencies.
   Namespace-safe IIFE: no global const/let declarations. */
(function () {
  var STORAGE_KEY = "gw_reader_prefs_v1";
  var DEFAULTS = { size: "md", leading: "standard", theme: "obsidian" };
  var VALID_SIZES = { sm: true, md: true, lg: true };
  var VALID_LEADINGS = { standard: true, relaxed: true };
  var VALID_THEMES = { obsidian: true, terminal: true, sepia: true };

  // ---- Accessible confirmation toast (zero external trackers) ----
  var toastTimer = 0;
  function getToastEl() {
    var existing = document.querySelector("[data-gw-toast]");
    if (existing) return existing;
    var el = document.createElement("div");
    el.className = "gw-toast";
    el.setAttribute("data-gw-toast", "");
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    el.setAttribute("aria-atomic", "true");
    el.hidden = true;
    document.body.appendChild(el);
    return el;
  }

  function showToast(message) {
    var el = getToastEl();
    el.textContent = message;
    el.hidden = false;
    // Force reflow so transition replays cleanly
    void el.offsetWidth;
    el.classList.add("is-visible");
    if (toastTimer) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      el.classList.remove("is-visible");
      toastTimer = window.setTimeout(function () {
        el.hidden = true;
      }, 260);
    }, 2400);
  }

  // ---- Safe clipboard helper with graceful fallback ----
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
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "-9999px";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      try {
        var ok = document.execCommand("copy");
        document.body.removeChild(ta);
        if (ok) resolve();
        else reject(new Error("copy failed"));
      } catch (err) {
        document.body.removeChild(ta);
        reject(err);
      }
    });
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
        return target.innerText ? target.innerText.trim() : target.textContent.replace(/\s+/g, " ").trim();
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

    function activateTab(tab, moveFocus) {
      if (showAllBtn) showAllBtn.setAttribute("aria-pressed", "false");
      tabs.forEach(function (t) {
        var active = t === tab;
        t.setAttribute("aria-selected", active ? "true" : "false");
        t.setAttribute("tabindex", active ? "0" : "-1");
        var panel = document.getElementById(t.getAttribute("aria-controls"));
        if (panel) panel.hidden = !active;
      });
      if (moveFocus) tab.focus();
    }

    function showAllPanels() {
      var expanded = showAllBtn && showAllBtn.getAttribute("aria-pressed") === "true";
      if (expanded) {
        // Return to first selected tab (or first tab)
        var current = tabs.find(function (t) { return t.getAttribute("aria-selected") === "true"; }) || tabs[0];
        if (current) activateTab(current, false);
        return;
      }
      if (showAllBtn) showAllBtn.setAttribute("aria-pressed", "true");
      tabs.forEach(function (t) {
        t.setAttribute("aria-selected", "false");
        t.setAttribute("tabindex", "-1");
      });
      if (tabs[0]) tabs[0].setAttribute("tabindex", "0");
      panels.forEach(function (p) {
        p.hidden = false;
      });
    }

    tabs.forEach(function (tab, idx) {
      tab.addEventListener("click", function () {
        activateTab(tab, false);
      });
      tab.addEventListener("keydown", function (e) {
        var nextIdx = -1;
        if (e.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
        else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + tabs.length) % tabs.length;
        else if (e.key === "Home") nextIdx = 0;
        else if (e.key === "End") nextIdx = tabs.length - 1;
        if (nextIdx >= 0) {
          e.preventDefault();
          activateTab(tabs[nextIdx], true);
        }
      });
    });

    if (showAllBtn) {
      showAllBtn.addEventListener("click", showAllPanels);
    }

    // Deep-link hash support (e.g. #kora-vega, #pavilion-9, #panel-locations)
    function syncHash() {
      var hash = window.location.hash ? window.location.hash.slice(1) : "";
      if (!hash) return;
      var target = document.getElementById(hash);
      if (!target) return;
      for (var i = 0; i < panels.length; i++) {
        if (panels[i] === target || panels[i].contains(target)) {
          activateTab(tabs[i], false);
          if (target !== panels[i]) {
            window.setTimeout(function () {
              target.scrollIntoView({ behavior: "smooth", block: "start" });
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
