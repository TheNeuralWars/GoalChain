/* GoalWorld Reader, Dossier & Press interactive controls — zero dependencies.
   Namespace-safe IIFE: no global const/let declarations. */
(function () {
  var STORAGE_KEY = "gw_reader_prefs_v1";
  var DEPTH_DISMISS_KEY = "gw_depth_callout_dismissed_v1";
  var DEFAULTS = { size: "md", leading: "standard", theme: "obsidian", ambient: "on" };
  var VALID_SIZES = { sm: true, md: true, lg: true };
  var VALID_LEADINGS = { standard: true, relaxed: true };
  var VALID_THEMES = { obsidian: true, terminal: true, sepia: true };
  var VALID_AMBIENT = { on: true, off: true };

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

  function getDocLang() {
    var docLang = document.documentElement && document.documentElement.lang;
    return typeof docLang === "string" && /^es(?:$|[-_])/i.test(docLang.trim()) ? "es" : "en";
  }

  function applyLiveLang(el, lang) {
    if (!el) return;
    if (lang && lang !== getDocLang()) {
      el.setAttribute("lang", lang);
    } else {
      el.removeAttribute("lang");
    }
  }

  function announceSr(message, lang) {
    var el = getSrAnnouncer();
    applyLiveLang(el, lang);
    el.textContent = "";
    window.requestAnimationFrame(function () {
      el.textContent = message;
    });
  }

  function showToast(message, lang) {
    var el = getToastEl();
    applyLiveLang(el, lang);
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

  // Pre-mount live regions on pages that use copy, quote export, lore drawer, or dossier controls so AT registers them before first click.
  if (
    document.querySelector("[data-copy-quote], [data-copy-target], [data-quote-card], [data-quote-card-export]")
  ) {
    getToastEl();
  }
  if (
    document.querySelector("[data-dossier-tabs], [data-lore-drawer], [data-reader-ambient], [data-quote-lang-toggle]")
  ) {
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

  // ---- 1. Reader Typography, Theme & Ambient Resonance Controls (with safe localStorage) ----
  function loadPrefs() {
    var prefs = {
      size: DEFAULTS.size,
      leading: DEFAULTS.leading,
      theme: DEFAULTS.theme,
      ambient: prefersReducedMotion() ? "off" : DEFAULTS.ambient
    };
    try {
      var raw = window.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        var parsed = JSON.parse(raw);
        if (parsed && VALID_SIZES[parsed.size]) prefs.size = parsed.size;
        if (parsed && VALID_LEADINGS[parsed.leading]) prefs.leading = parsed.leading;
        if (parsed && VALID_THEMES[parsed.theme]) prefs.theme = parsed.theme;
        if (parsed && VALID_AMBIENT[parsed.ambient]) prefs.ambient = parsed.ambient;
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
  var progressBar = document.querySelector(".reading-progress[data-ambient-shift]");
  var resonanceReadout = document.querySelector("[data-resonance-readout]");
  var resonanceLabel = document.querySelector("[data-resonance-label]");
  var readerPrefs = null;
  var syncResonanceNow = function () {};

  if (surfaces.length || controlBars.length) {
    readerPrefs = loadPrefs();

    var isAmbientActive = function () {
      return readerPrefs.ambient === "on" && !prefersReducedMotion();
    };

    var applyPrefs = function () {
      var ambientMode = isAmbientActive() ? "on" : "off";
      surfaces.forEach(function (surf) {
        surf.setAttribute("data-size", readerPrefs.size);
        surf.setAttribute("data-leading", readerPrefs.leading);
        surf.setAttribute("data-theme", readerPrefs.theme);
        if (surf.hasAttribute("data-ambient-shift")) {
          surf.setAttribute("data-ambient-shift", ambientMode);
        }
      });
      if (progressBar) {
        progressBar.setAttribute("data-ambient-shift", ambientMode);
      }
      controlBars.forEach(function (bar) {
        bar.querySelectorAll("[data-reader-size]").forEach(function (btn) {
          btn.setAttribute("aria-pressed", btn.getAttribute("data-reader-size") === readerPrefs.size ? "true" : "false");
        });
        bar.querySelectorAll("[data-reader-theme]").forEach(function (btn) {
          btn.setAttribute("aria-pressed", btn.getAttribute("data-reader-theme") === readerPrefs.theme ? "true" : "false");
        });
        bar.querySelectorAll("[data-reader-leading]").forEach(function (btn) {
          var relaxed = readerPrefs.leading === "relaxed";
          btn.setAttribute("aria-pressed", relaxed ? "true" : "false");
          var stateLbl = btn.querySelector("[data-leading-state]");
          if (stateLbl) stateLbl.textContent = relaxed ? "Relaxed" : "Standard";
        });
        bar.querySelectorAll("[data-reader-ambient]").forEach(function (btn) {
          var active = ambientMode === "on";
          btn.setAttribute("aria-pressed", active ? "true" : "false");
          var ambLbl = btn.querySelector("[data-ambient-state]");
          if (ambLbl) ambLbl.textContent = active ? "On" : "Off";
        });
      });
      syncResonanceNow();
      notifyReaderLayout();
    };

    controlBars.forEach(function (bar) {
      bar.querySelectorAll("[data-reader-size]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          var next = btn.getAttribute("data-reader-size");
          if (!VALID_SIZES[next]) return;
          readerPrefs.size = next;
          savePrefs(readerPrefs);
          applyPrefs();
        });
      });

      bar.querySelectorAll("[data-reader-theme]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          var next = btn.getAttribute("data-reader-theme");
          if (!VALID_THEMES[next]) return;
          readerPrefs.theme = next;
          savePrefs(readerPrefs);
          applyPrefs();
        });
      });

      bar.querySelectorAll("[data-reader-leading]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          readerPrefs.leading = readerPrefs.leading === "relaxed" ? "standard" : "relaxed";
          savePrefs(readerPrefs);
          applyPrefs();
        });
      });

      bar.querySelectorAll("[data-reader-ambient]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          if (prefersReducedMotion()) {
            readerPrefs.ambient = "off";
            savePrefs(readerPrefs);
            applyPrefs();
            showToast("Ambient shift stays off while reduced motion is enabled.");
            return;
          }
          readerPrefs.ambient = readerPrefs.ambient === "on" ? "off" : "on";
          savePrefs(readerPrefs);
          applyPrefs();
          announceSr("Ambient resonance shift " + (readerPrefs.ambient === "on" ? "enabled." : "disabled."));
        });
      });
    });

    if (window.matchMedia) {
      var rmQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
      if (typeof rmQuery.addEventListener === "function") {
        rmQuery.addEventListener("change", applyPrefs);
      }
    }

    applyPrefs();
  }

  // ---- 2. Copy-to-Clipboard (Pull Quotes + Press Boilerplate & Factsheet) ----
  function isSpanishElement(el) {
    var cur = el;
    while (cur && cur.getAttribute) {
      var explicit = cur.getAttribute("data-quote-lang") || cur.getAttribute("data-quote-preset") || cur.getAttribute("lang");
      if (explicit) return /^es(?:$|[-_])/i.test(explicit.trim());
      cur = cur.parentNode;
    }
    var docLang = document.documentElement && document.documentElement.lang;
    return typeof docLang === "string" && /^es(?:$|[-_])/i.test(docLang.trim());
  }

  function bindCopyButton(btn, getPayload, toastMsg) {
    var origHtml = btn.innerHTML;
    var resetTimer = 0;
    btn.addEventListener("click", function () {
      var payload = getPayload();
      if (!payload) return;
      var es = isSpanishElement(btn);
      copyText(payload)
        .then(function () {
          btn.setAttribute("data-copied", "true");
          var lbl = btn.querySelector("[data-copy-label]");
          var doneLabel = btn.getAttribute("data-copied-label") || (es ? "Copiada" : "Copied");
          if (lbl) lbl.textContent = doneLabel;
          else btn.textContent = doneLabel;
          showToast(toastMsg || (es ? "Copiado al portapapeles." : "Copied to clipboard."), es ? "es" : "en");
          if (resetTimer) window.clearTimeout(resetTimer);
          resetTimer = window.setTimeout(function () {
            btn.removeAttribute("data-copied");
            btn.innerHTML = origHtml;
          }, 2000);
        })
        .catch(function () {
          showToast(
            es
              ? "No se pudo acceder al portapapeles: selecciona y copia manualmente."
              : "Could not access clipboard — select and copy manually.",
            es ? "es" : "en"
          );
        });
    });
  }

  document.querySelectorAll("[data-copy-quote]").forEach(function (btn) {
    var es = isSpanishElement(btn);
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
      btn.getAttribute("data-copy-toast") || (es ? "Cita copiada al portapapeles." : "Quote copied to clipboard.")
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

  // ---- 4. Diegetic 432 Hz -> 528 Hz Resonance Shift & >=90% Read-Depth Callout ----
  var primarySurface = document.querySelector("[data-reader-surface][data-ambient-shift]");
  var depthCallout = document.querySelector("[data-depth-callout]");
  var waitlistSection = document.getElementById("waitlist");

  function lerp(a, b, t) {
    return Math.round(a + (b - a) * t);
  }

  function toHex2(n) {
    var h = Math.max(0, Math.min(255, n)).toString(16);
    return h.length === 1 ? "0" + h : h;
  }

  function resonancePalette(phase) {
    // Anchor stops: Neo-Citania slate #708090 -> copper-gold #B87333 -> 528 Hz indigo #4B0082
    var p = Math.max(0, Math.min(1, phase));
    var r, g, b;
    if (p <= 0.5) {
      var t1 = p * 2;
      r = lerp(112, 184, t1);
      g = lerp(128, 115, t1);
      b = lerp(144, 51, t1);
    } else {
      var t2 = (p - 0.5) * 2;
      r = lerp(184, 75, t2);
      g = lerp(115, 0, t2);
      b = lerp(51, 130, t2);
    }
    var hex = "#" + toHex2(r) + toHex2(g) + toHex2(b);
    var glowAlpha = (0.16 + p * 0.16).toFixed(2);
    var edgeAlpha = (0.34 + p * 0.22).toFixed(2);
    var barGrad =
      p < 0.3
        ? "linear-gradient(90deg, #708090, " + hex + ")"
        : p < 0.7
          ? "linear-gradient(90deg, #708090 0%, #b87333 60%, " + hex + " 100%)"
          : "linear-gradient(90deg, #708090 0%, #b87333 48%, #4b0082 84%, #8b7cf6 100%)";
    return {
      hex: hex,
      edge: "rgba(" + r + ", " + g + ", " + b + ", " + edgeAlpha + ")",
      glow: "rgba(" + r + ", " + g + ", " + b + ", " + glowAlpha + ")",
      bar: barGrad
    };
  }

  function isDepthCalloutDismissed() {
    try {
      return window.sessionStorage.getItem(DEPTH_DISMISS_KEY) === "1";
    } catch (_) {
      return false;
    }
  }

  function markDepthCalloutDismissed() {
    try {
      window.sessionStorage.setItem(DEPTH_DISMISS_KEY, "1");
    } catch (_) {
      // sessionStorage unavailable
    }
  }

  if (primarySurface || depthCallout) {
    var resonanceRaf = 0;
    var depthDismissed = isDepthCalloutDismissed();
    var depthReached = false;

    var computePhase = function () {
      if (!primarySurface) return 0;
      var rect = primarySurface.getBoundingClientRect();
      var vh = window.innerHeight || document.documentElement.clientHeight || 1;
      var headerOffset = 110;
      var totalScrollable = Math.max(1, primarySurface.offsetHeight - vh * 0.55);
      var scrolled = headerOffset - rect.top;
      if (rect.bottom <= vh + 40 && scrolled > 0) return 1;
      return Math.max(0, Math.min(1, scrolled / totalScrollable));
    };

    var updateDiegeticState = function () {
      resonanceRaf = 0;
      var phase = computePhase();
      var pct = Math.round(phase * 100);
      if (pct >= 90) depthReached = true;

      var ambientEnabled = !!(readerPrefs && readerPrefs.ambient === "on" && !prefersReducedMotion());
      var targets = [];
      if (primarySurface) targets.push(primarySurface);
      if (progressBar) targets.push(progressBar);

      if (ambientEnabled) {
        var pal = resonancePalette(phase);
        var phaseStr = phase.toFixed(3);
        targets.forEach(function (node) {
          node.style.setProperty("--resonance-phase", phaseStr);
          node.style.setProperty("--resonance-accent", pal.hex);
          node.style.setProperty("--resonance-edge", pal.edge);
          node.style.setProperty("--resonance-glow", pal.glow);
          node.style.setProperty("--resonance-bar", pal.bar);
        });
        if (resonanceReadout && resonanceLabel) {
          if (phase < 0.3) {
            resonanceReadout.setAttribute("data-resonance-stage", "slate");
            resonanceLabel.textContent = "432 Hz · Compliance Grid";
          } else if (phase < 0.7) {
            resonanceReadout.setAttribute("data-resonance-stage", "copper");
            resonanceLabel.textContent = "158th Leaf · Copper Anomaly";
          } else {
            resonanceReadout.setAttribute("data-resonance-stage", "indigo");
            resonanceLabel.textContent = "528 Hz · Serpent’s Coil";
          }
        }
      } else {
        targets.forEach(function (node) {
          node.style.setProperty("--resonance-phase", "0");
          node.style.removeProperty("--resonance-accent");
          node.style.removeProperty("--resonance-edge");
          node.style.removeProperty("--resonance-glow");
          node.style.removeProperty("--resonance-bar");
        });
        if (resonanceReadout && resonanceLabel) {
          resonanceReadout.setAttribute("data-resonance-stage", "slate");
          resonanceLabel.textContent = "Static mode";
        }
      }

      if (depthCallout) {
        var waitlistVisible = false;
        if (waitlistSection) {
          var wRect = waitlistSection.getBoundingClientRect();
          var vhNow = window.innerHeight || document.documentElement.clientHeight || 1;
          waitlistVisible = wRect.top < vhNow * 0.85 && wRect.bottom > 80;
        }
        var shouldShow = depthReached && !depthDismissed && !waitlistVisible;
        if (shouldShow) {
          depthCallout.removeAttribute("hidden");
        } else {
          depthCallout.setAttribute("hidden", "");
        }
      }
    };

    var scheduleDiegeticUpdate = function () {
      if (!resonanceRaf) resonanceRaf = window.requestAnimationFrame(updateDiegeticState);
    };

    syncResonanceNow = updateDiegeticState;

    if (depthCallout) {
      var dismissBtn = depthCallout.querySelector("[data-depth-dismiss]");
      var ctaLink = depthCallout.querySelector("[data-depth-cta]");
      if (dismissBtn) {
        dismissBtn.addEventListener("click", function () {
          depthDismissed = true;
          markDepthCalloutDismissed();
          depthCallout.setAttribute("hidden", "");
          announceSr("Waitlist notice dismissed.");
        });
      }
      if (ctaLink) {
        ctaLink.addEventListener("click", function () {
          depthDismissed = true;
          markDepthCalloutDismissed();
          depthCallout.setAttribute("hidden", "");
          var emailInput = document.getElementById("waitlist-email");
          if (emailInput) {
            window.setTimeout(function () {
              safeFocus(emailInput);
            }, 350);
          }
        });
      }
    }

    window.addEventListener("scroll", scheduleDiegeticUpdate, { passive: true });
    window.addEventListener("resize", scheduleDiegeticUpdate, { passive: true });
    window.addEventListener("gw:reader-layout", scheduleDiegeticUpdate);
    updateDiegeticState();
  }

  // ---- 5. Accessible Inline Dossier Slide-Over Lens (Safe DOM APIs only) ----
  var loreDrawer = document.querySelector("[data-lore-drawer]");
  var loreTriggers = [].slice.call(document.querySelectorAll(".lore-trigger[data-lore-id]"));

  if (loreDrawer && loreTriggers.length) {
    var loreCloseBtn = loreDrawer.querySelector("[data-lore-close]");
    var loreFreqEl = loreDrawer.querySelector("[data-lore-freq]");
    var loreCatEl = loreDrawer.querySelector("[data-lore-category]");
    var loreMediaEl = loreDrawer.querySelector("[data-lore-media]");
    var loreTitleEl = loreDrawer.querySelector("[data-lore-title]");
    var loreSummaryEl = loreDrawer.querySelector("[data-lore-summary]");
    var loreFactsEl = loreDrawer.querySelector("[data-lore-facts]");
    var loreLinkEl = loreDrawer.querySelector("[data-lore-link]");
    var lastLoreTrigger = null;
    var loreDataPromise = null;

    function loadLoreSnippets() {
      if (loreDataPromise) return loreDataPromise;
      loreDataPromise = fetch("/data/dossier-snippets.json", { cache: "default" })
        .then(function (res) {
          if (!res.ok) throw new Error("HTTP " + res.status);
          return res.json();
        })
        .catch(function (err) {
          loreDataPromise = null;
          throw err;
        });
      return loreDataPromise;
    }

    function clearNode(node) {
      if (!node) return;
      while (node.firstChild) {
        node.removeChild(node.firstChild);
      }
    }

    function safeDossierHref(rawHref) {
      if (typeof rawHref === "string" && /^\/dossier\.html(?:#[a-z0-9-]+)?$/i.test(rawHref)) {
        return rawHref;
      }
      return "/dossier.html";
    }

    function safePortraitPath(rawSrc) {
      if (typeof rawSrc === "string" && /^\/assets\/img\/[a-z0-9._-]+\.(?:webp|png|jpe?g)$/i.test(rawSrc)) {
        return rawSrc;
      }
      return "";
    }

    function renderLoreCard(entity) {
      var accent = entity.accent === "slate" || entity.accent === "indigo" ? entity.accent : "copper";
      loreDrawer.setAttribute("data-lore-accent", accent);
      if (loreFreqEl) loreFreqEl.textContent = entity.frequency || "Canon v7.1";
      if (loreCatEl) loreCatEl.textContent = entity.category || "Chapter 1 Dossier";
      if (loreTitleEl) loreTitleEl.textContent = entity.name || "Field Dossier";
      if (loreSummaryEl) loreSummaryEl.textContent = entity.summary || "";

      if (loreMediaEl) {
        clearNode(loreMediaEl);
        var imgSrc = safePortraitPath(entity.portrait);
        if (imgSrc) {
          var img = document.createElement("img");
          img.setAttribute("src", imgSrc);
          img.setAttribute("alt", entity.portrait_alt || (entity.name + " — concept art, Made with AI"));
          img.setAttribute("width", "400");
          img.setAttribute("height", "250");
          img.setAttribute("loading", "lazy");
          loreMediaEl.appendChild(img);

          var pill = document.createElement("span");
          pill.className = "ai-pill";
          pill.textContent = entity.ai_label || "Made with AI";
          loreMediaEl.appendChild(pill);
          loreMediaEl.removeAttribute("hidden");
        } else {
          loreMediaEl.setAttribute("hidden", "");
        }
      }

      if (loreFactsEl) {
        clearNode(loreFactsEl);
        var facts = Array.isArray(entity.facts) ? entity.facts : [];
        facts.forEach(function (item) {
          if (!item || !item.label || !item.value) return;
          var row = document.createElement("div");
          row.className = "lore-fact-row";
          var dt = document.createElement("dt");
          dt.textContent = String(item.label);
          var dd = document.createElement("dd");
          dd.textContent = String(item.value);
          row.appendChild(dt);
          row.appendChild(dd);
          loreFactsEl.appendChild(row);
        });
      }

      if (loreLinkEl) {
        loreLinkEl.setAttribute("href", safeDossierHref(entity.dossier_href));
        loreLinkEl.textContent = "Full dossier: " + (entity.name || "View all") + " \u2192";
      }
    }

    function renderLoreFallback(labelText) {
      loreDrawer.setAttribute("data-lore-accent", "slate");
      if (loreFreqEl) loreFreqEl.textContent = "Canon v7.1";
      if (loreCatEl) loreCatEl.textContent = "Offline Dossier Reference";
      if (loreTitleEl) loreTitleEl.textContent = labelText || "Field Dossier";
      if (loreSummaryEl) {
        loreSummaryEl.textContent = "Inline dossier data could not be loaded right now. Open the full Character & World Dossier page below.";
      }
      if (loreMediaEl) {
        clearNode(loreMediaEl);
        loreMediaEl.setAttribute("hidden", "");
      }
      if (loreFactsEl) clearNode(loreFactsEl);
      if (loreLinkEl) {
        loreLinkEl.setAttribute("href", "/dossier.html");
        loreLinkEl.textContent = "Open full dossier \u2192";
      }
    }

    function closeLoreDrawer(returnFocus) {
      if (loreDrawer.hasAttribute("hidden")) return;
      loreDrawer.setAttribute("hidden", "");
      loreTriggers.forEach(function (btn) {
        btn.setAttribute("aria-expanded", "false");
      });
      if (returnFocus && lastLoreTrigger) {
        safeFocus(lastLoreTrigger);
      }
    }

    function openLoreDrawer(loreId, triggerBtn) {
      lastLoreTrigger = triggerBtn;
      loreTriggers.forEach(function (btn) {
        btn.setAttribute("aria-expanded", btn === triggerBtn ? "true" : "false");
      });
      var fallbackName = triggerBtn ? triggerBtn.textContent.replace(/\s+/g, " ").trim() : "Field Dossier";
      loadLoreSnippets()
        .then(function (data) {
          var entity = data && data.entities && data.entities[loreId];
          if (entity) {
            renderLoreCard(entity);
            announceSr("Opened dossier card for " + entity.name + ". Press Escape to close.");
          } else {
            renderLoreFallback(fallbackName);
          }
          loreDrawer.removeAttribute("hidden");
          safeFocus(loreCloseBtn || loreTitleEl);
        })
        .catch(function () {
          renderLoreFallback(fallbackName);
          loreDrawer.removeAttribute("hidden");
          safeFocus(loreCloseBtn || loreTitleEl);
        });
    }

    loreTriggers.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var loreId = btn.getAttribute("data-lore-id");
        if (!loreId) return;
        var isSameOpen = !loreDrawer.hasAttribute("hidden") && lastLoreTrigger === btn;
        if (isSameOpen) {
          closeLoreDrawer(true);
          return;
        }
        openLoreDrawer(loreId, btn);
      });
    });

    if (loreCloseBtn) {
      loreCloseBtn.addEventListener("click", function () {
        closeLoreDrawer(true);
      });
    }

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !loreDrawer.hasAttribute("hidden")) {
        e.preventDefault();
        closeLoreDrawer(true);
      }
    });

    document.addEventListener("click", function (e) {
      if (loreDrawer.hasAttribute("hidden")) return;
      if (loreDrawer.contains(e.target)) return;
      if (e.target && typeof e.target.closest === "function" && e.target.closest(".lore-trigger")) return;
      closeLoreDrawer(false);
    });
  }

  // ---- 6. Zero-Server HTML5 Canvas Quote-Card Studio (1080x1350 Dark-Obsidian PNG) ----
  var QUOTE_CARD_PULL_QUOTES = {
    en: [
      {
        id: "en-grief-receipt",
        topic: "432 Hz \u2192 528 Hz Refusal",
        quote: "\u201CGrief wasn\u2019t a system error. Grief was the receipt for love\u2014and a world that deleted the receipt had bankrupted its own soul.\u201D",
        cite: "Mileo Chen \u00b7 Ch. 1",
        copy: "\u201CGrief wasn't a system error. Grief was the receipt for love\u2014and a world that deleted the receipt had bankrupted its own soul.\u201D \u2014 Nico Pez, Fractured Code (The Neural Wars, Book 1)",
        preset: "en",
        watermark: "goalworld.fun/reader"
      },
      {
        id: "en-copper-taste",
        topic: "1: Threshold",
        quote: "\u201CThe taste of copper was bright, jagged, and entirely his.\u201D",
        cite: "1: Threshold \u00b7 Ch. 1",
        copy: "\u201CThe taste of copper was bright, jagged, and entirely his.\u201D \u2014 Nico Pez, Fractured Code (The Neural Wars, Book 1)",
        preset: "en",
        watermark: "goalworld.fun/reader"
      },
      {
        id: "en-emma-lockhart",
        topic: "Emma Lockhart",
        quote: "\u201CIf you cut her out of my head, where does she go? Who keeps her if I don\u2019t?\u201D",
        cite: "Emma Lockhart \u00b7 Ch. 1",
        copy: "\u201CIf you cut her out of my head, where does she go? Who keeps her if I don't?\u201D \u2014 Nico Pez, Fractured Code (The Neural Wars, Book 1)",
        preset: "en",
        watermark: "goalworld.fun/reader"
      }
    ],
    es: [
      {
        id: "es-neo-citania-2148",
        topic: "Neo-Citania, 2148",
        quote: "\u00ABEn Neo-Citania, a\u00f1o 2148, la lluvia ca\u00eda en surcos de siete mil\u00edmetros y ocho millones de mentes ard\u00edan sin parpadeo bajo El V\u00ednculo.\u00BB",
        cite: "Neo-Citania, 2148 \u00b7 C\u00f3digo Fracturado",
        copy: "\u00ABEn Neo-Citania, a\u00f1o 2148, la lluvia ca\u00eda en surcos de siete mil\u00edmetros y ocho millones de mentes ard\u00edan sin parpadeo bajo El V\u00ednculo.\u00BB \u2014 Nico Pez, C\u00f3digo Fracturado (Las Guerras Neuronales, Libro 1 \u00b7 2027)",
        preset: "es",
        watermark: "goalworld.fun/es/book"
      },
      {
        id: "es-158-hoja",
        topic: "La 158.\u00aa hoja",
        quote: "\u00ABCada roble de la plaza sosten\u00eda exactamente ciento cincuenta y siete hojas, hasta que una imposible 158.\u00aa hoja de cobre quebr\u00f3 el algoritmo.\u00BB",
        cite: "La 158.\u00aa hoja \u00b7 Cap. 1: Umbral",
        copy: "\u00ABCada roble de la plaza sosten\u00eda exactamente ciento cincuenta y siete hojas, hasta que una imposible 158.\u00aa hoja de cobre quebr\u00f3 el algoritmo.\u00BB \u2014 Nico Pez, C\u00f3digo Fracturado (Las Guerras Neuronales, Libro 1 \u00b7 2027)",
        preset: "es",
        watermark: "goalworld.fun/es/book"
      },
      {
        id: "es-kora-vega-pareja",
        topic: "Kora Vega \u00b7 Pareja de Mileo Chen",
        quote: "\u00ABEn la penumbra del T\u00fanel Seis, Kora Vega \u2014operativa sin v\u00ednculo de Los Fracturados y pareja de Mileo Chen\u2014 lo arranc\u00f3 de la red hacia el despertar.\u00BB",
        cite: "Kora Vega y Mileo Chen \u00b7 C\u00f3digo Fracturado",
        copy: "\u00ABEn la penumbra del T\u00fanel Seis, Kora Vega \u2014operativa sin v\u00ednculo de Los Fracturados y pareja de Mileo Chen\u2014 lo arranc\u00f3 de la red hacia el despertar.\u00BB \u2014 Nico Pez, C\u00f3digo Fracturado (Las Guerras Neuronales, Libro 1 \u00b7 2027)",
        preset: "es",
        watermark: "goalworld.fun/es/book"
      },
      {
        id: "es-432-528-negativa",
        topic: "432 Hz \u2192 528 Hz \u00b7 Negativa",
        quote: "\u00ABNo lo har\u00e9. Ante la onda sedante de 432 Hz del Protocolo 23-R, el duelo fue el recibo del amor y la Espiral de la Serpiente despert\u00f3 a 528 Hz.\u00BB",
        cite: "432 Hz \u2192 528 Hz \u00b7 Negativa de Mileo Chen",
        copy: "\u00ABNo lo har\u00e9. Ante la onda sedante de 432 Hz del Protocolo 23-R, el duelo fue el recibo del amor y la Espiral de la Serpiente despert\u00f3 a 528 Hz.\u00BB \u2014 Nico Pez, C\u00f3digo Fracturado (Las Guerras Neuronales, Libro 1 \u00b7 2027)",
        preset: "es",
        watermark: "goalworld.fun/es/book"
      }
    ]
  };

  var QUOTE_CARD_PRESETS = {
    en: {
      id: "en",
      lang: "en",
      kicker: "THE NEURAL WARS  \u00b7  CHAPTER 1: THRESHOLD",
      freq: "432 Hz \u2192 528 Hz",
      openQuote: "\u201C",
      titleLine: "Fractured Code \u00b7 Nico Pez \u00b7 2027",
      metaLine: "15 Chapters + Epilogue  \u00b7  Neo-Citania, 2148",
      watermark: "goalworld.fun/reader",
      filePrefix: "fractured-code-",
      btnIdle: "Save image card",
      btnSaved: "Card saved",
      btnAria: "Save image card (1080x1350 PNG)",
      toastSaved: "Saved 1080\u00d71350 quote card PNG.",
      toastNoCanvas: "Could not initialize quote card canvas in this browser.",
      toastFail: "Could not export PNG quote card.",
      studioKicker: "Shareable lines \u00b7 Zero trackers",
      studioHeading: "Pull-quotes from Chapter 1",
      studioSub: "One-click plain-text copy or local 1080\u00d71350 PNG quote card \u2014 zero servers or trackers.",
      studioFooter: "PNG card footer: Fractured Code \u00b7 Nico Pez \u00b7 2027 \u00b7 goalworld.fun/reader",
      quotes: QUOTE_CARD_PULL_QUOTES.en
    },
    es: {
      id: "es",
      lang: "es",
      kicker: "LAS GUERRAS NEURONALES  \u00b7  CAP\u00cdTULO 1: UMBRAL",
      freq: "432 Hz \u2192 528 Hz",
      openQuote: "\u00AB",
      titleLine: "C\u00f3digo Fracturado \u00b7 Nico Pez \u00b7 2027",
      metaLine: "15 cap\u00edtulos + ep\u00edlogo  \u00b7  Neo-Citania, 2148",
      watermark: "goalworld.fun/es/book",
      filePrefix: "codigo-fracturado-",
      btnIdle: "Guardar tarjeta PNG",
      btnSaved: "Tarjeta guardada",
      btnAria: "Guardar tarjeta de cita (1080x1350 PNG)",
      toastSaved: "Tarjeta de cita 1080\u00d71350 PNG guardada.",
      toastNoCanvas: "No se pudo inicializar el lienzo de la tarjeta en este navegador.",
      toastFail: "No se pudo exportar la tarjeta de cita PNG.",
      studioKicker: "L\u00edneas compartibles \u00b7 C\u00f3digo Fracturado \u00b7 Sin rastreadores",
      studioHeading: "Citas de C\u00f3digo Fracturado (ES)",
      studioSub: "Copia en texto plano o tarjeta PNG local de 1080\u00d71350 \u2014 sin servidores ni rastreadores.",
      studioFooter: "Pie de tarjeta PNG: C\u00f3digo Fracturado \u00b7 Nico Pez \u00b7 2027 \u00b7 goalworld.fun/es/book",
      quotes: QUOTE_CARD_PULL_QUOTES.es
    },
    "es-universe": {
      id: "es-universe",
      lang: "es",
      kicker: "LAS GUERRAS NEURONALES  \u00b7  ATLAS CAN\u00d3NICO v7.1",
      freq: "432 Hz \u2192 528 Hz",
      openQuote: "\u00AB",
      titleLine: "C\u00f3digo Fracturado \u00b7 Nico Pez \u00b7 2027",
      metaLine: "15 cap\u00edtulos + ep\u00edlogo  \u00b7  Neo-Citania, 2148",
      watermark: "goalworld.fun/es/universe",
      filePrefix: "codigo-fracturado-universo-",
      btnIdle: "Guardar tarjeta PNG",
      btnSaved: "Tarjeta guardada",
      btnAria: "Guardar tarjeta de cita (1080x1350 PNG)",
      toastSaved: "Tarjeta de cita 1080\u00d71350 PNG guardada.",
      toastNoCanvas: "No se pudo inicializar el lienzo de la tarjeta en este navegador.",
      toastFail: "No se pudo exportar la tarjeta de cita PNG."
    }
  };

  if (typeof window !== "undefined") {
    window.GWQuoteCardPresets = QUOTE_CARD_PRESETS;
    window.GWQuoteCardPullQuotes = QUOTE_CARD_PULL_QUOTES;
  }

  function resolveQuoteCardPreset(card) {
    if (card && card.getAttribute) {
      var presetKey = (card.getAttribute("data-quote-preset") || "").trim().toLowerCase();
      if (presetKey && Object.prototype.hasOwnProperty.call(QUOTE_CARD_PRESETS, presetKey)) {
        return QUOTE_CARD_PRESETS[presetKey];
      }
      var explicitLang = (card.getAttribute("data-quote-lang") || card.getAttribute("lang") || "").trim();
      if (explicitLang) {
        return /^es(?:$|[-_])/i.test(explicitLang) ? QUOTE_CARD_PRESETS.es : QUOTE_CARD_PRESETS.en;
      }
      if (typeof card.closest === "function") {
        var studio = card.closest("[data-quote-studio]");
        var studioLang = studio && studio.getAttribute ? (studio.getAttribute("data-active-quote-lang") || "").trim() : "";
        if (studioLang) {
          return /^es(?:$|[-_])/i.test(studioLang) ? QUOTE_CARD_PRESETS.es : QUOTE_CARD_PRESETS.en;
        }
      }
    }
    var docLang = document.documentElement && document.documentElement.lang;
    if (typeof docLang === "string" && /^es(?:$|[-_])/i.test(docLang.trim())) {
      return QUOTE_CARD_PRESETS.es;
    }
    return QUOTE_CARD_PRESETS.en;
  }

  function normalizeCanvasText(text) {
    var out = String(text || "");
    if (typeof out.normalize === "function") {
      out = out.normalize("NFC");
    }
    return out.replace(/\s+/g, " ").trim();
  }

  function splitByCodePoints(str) {
    if (typeof Array.from === "function") return Array.from(str);
    return str.split("");
  }

  function splitAtDelimiters(word) {
    var parts = [];
    var buf = "";
    var chars = splitByCodePoints(word);
    for (var i = 0; i < chars.length; i++) {
      var ch = chars[i];
      buf += ch;
      if (ch === "\u2014" || ch === "\u2013" || ch === "-" || ch === "/") {
        parts.push(buf);
        buf = "";
      }
    }
    if (buf) parts.push(buf);
    return parts;
  }

  function splitOversizedCanvasWord(ctx, word, maxWidth) {
    if (ctx.measureText(word).width <= maxWidth) return [word];
    var parts = splitAtDelimiters(word);
    var chunks = [];
    var current = "";
    for (var i = 0; i < parts.length; i++) {
      var part = parts[i];
      if (ctx.measureText(current + part).width <= maxWidth) {
        current += part;
      } else {
        if (current) {
          chunks.push(current);
          current = "";
        }
        if (ctx.measureText(part).width <= maxWidth) {
          current = part;
        } else {
          var chars = splitByCodePoints(part);
          for (var j = 0; j < chars.length; j++) {
            var ch = chars[j];
            if (current && ctx.measureText(current + ch).width > maxWidth) {
              chunks.push(current);
              current = ch;
            } else {
              current += ch;
            }
          }
        }
      }
    }
    if (current) chunks.push(current);
    return chunks.length ? chunks : [word];
  }

  function wrapCanvasLines(ctx, text, maxWidth) {
    var words = normalizeCanvasText(text).split(/\s+/).filter(Boolean);
    var lines = [];
    var current = "";
    for (var i = 0; i < words.length; i++) {
      var wordChunks = splitOversizedCanvasWord(ctx, words[i], maxWidth);
      for (var j = 0; j < wordChunks.length; j++) {
        var piece = wordChunks[j];
        var joiner = current && j === 0 ? " " : "";
        var candidate = current + joiner + piece;
        if (!current || ctx.measureText(candidate).width <= maxWidth) {
          current = candidate;
        } else {
          lines.push(current);
          current = piece;
        }
      }
    }
    if (current) lines.push(current);
    return lines;
  }

  function clampCanvasLines(ctx, lines, maxLines, maxWidth, closingMark) {
    if (lines.length <= maxLines) return lines;
    var suffix = "\u2026" + (closingMark || "");
    var out = lines.slice(0, maxLines);
    var last = out[maxLines - 1].replace(/[\s.,;:\u2014\u2013\u00BB\u201D"]+$/, "");
    var chars = splitByCodePoints(last);
    while (chars.length > 1 && ctx.measureText(chars.join("") + suffix).width > maxWidth) {
      chars.pop();
    }
    var trimmed = chars.join("").replace(/[\s.,;:\u2014\u2013]+$/, "");
    out[maxLines - 1] = (trimmed || chars.join("")) + suffix;
    return out;
  }

  function renderQuoteCardCanvas(quoteText, citeText, preset) {
    var p = preset || QUOTE_CARD_PRESETS.en;
    var WIDTH = 1080;
    var HEIGHT = 1350;
    var FOOTER_DIVIDER_Y = 1120;
    var canvas = document.createElement("canvas");
    canvas.width = WIDTH;
    canvas.height = HEIGHT;
    var ctx = canvas.getContext("2d");
    if (!ctx) return null;

    var SERIF_STACK = '"Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif';
    var SANS_STACK = 'system-ui, -apple-system, "Segoe UI", sans-serif';
    var MONO_STACK = 'ui-monospace, "SF Mono", Menlo, Consolas, monospace';

    // 1. Dark-obsidian base + restrained copper-gold & 528 Hz indigo atmospheric washes
    ctx.fillStyle = "#0a0b0e";
    ctx.fillRect(0, 0, WIDTH, HEIGHT);

    var copperGlow = ctx.createRadialGradient(WIDTH * 0.86, HEIGHT * 0.14, 24, WIDTH * 0.86, HEIGHT * 0.14, 560);
    copperGlow.addColorStop(0, "rgba(184, 115, 51, 0.22)");
    copperGlow.addColorStop(0.55, "rgba(184, 115, 51, 0.06)");
    copperGlow.addColorStop(1, "rgba(10, 11, 14, 0)");
    ctx.fillStyle = copperGlow;
    ctx.fillRect(0, 0, WIDTH, HEIGHT);

    var indigoGlow = ctx.createRadialGradient(WIDTH * 0.16, HEIGHT * 0.84, 30, WIDTH * 0.16, HEIGHT * 0.84, 620);
    indigoGlow.addColorStop(0, "rgba(75, 0, 130, 0.28)");
    indigoGlow.addColorStop(0.55, "rgba(75, 0, 130, 0.09)");
    indigoGlow.addColorStop(1, "rgba(10, 11, 14, 0)");
    ctx.fillStyle = indigoGlow;
    ctx.fillRect(0, 0, WIDTH, HEIGHT);

    // 2. Crisp hairline editorial frame
    ctx.strokeStyle = "rgba(255, 255, 255, 0.1)";
    ctx.lineWidth = 2;
    ctx.strokeRect(48, 48, WIDTH - 96, HEIGHT - 96);

    // 3. Top resonance accent strip & chapter kicker
    var topBar = ctx.createLinearGradient(96, 108, 320, 108);
    topBar.addColorStop(0, "#708090");
    topBar.addColorStop(0.55, "#b87333");
    topBar.addColorStop(1, "#e5a93c");
    ctx.fillStyle = topBar;
    ctx.fillRect(96, 104, 156, 6);

    ctx.textBaseline = "top";
    ctx.fillStyle = "rgba(240, 240, 245, 0.62)";
    ctx.font = "600 20px " + MONO_STACK;
    var freqW = Math.min(260, ctx.measureText(p.freq).width);
    ctx.textAlign = "right";
    ctx.fillText(p.freq, WIDTH - 96, 134, 260);
    ctx.textAlign = "left";

    ctx.fillStyle = "#e5a93c";
    ctx.font = "700 22px " + MONO_STACK;
    var kickerMaxW = Math.max(240, WIDTH - 192 - freqW - 24);
    ctx.fillText(p.kicker, 96, 132, kickerMaxW);

    // 4. Adaptive typography layout with vertical overflow & line-clamping guards
    var cleanQuote = normalizeCanvasText(quoteText);
    var cleanCite = normalizeCanvasText(citeText);
    var quoteX = 142;
    var maxQuoteW = WIDTH - quoteX - 104;
    var zoneTop = 260;
    var zoneBottom = FOOTER_DIVIDER_Y - 76; // 1044px: >=76px above divider (1120) & >=134px above watermark (1178)
    var maxZoneH = zoneBottom - zoneTop;

    var citeLines = [];
    var citeGap = 24;
    var citeLineHeight = 36;
    if (cleanCite) {
      ctx.font = "italic 500 28px " + SERIF_STACK;
      citeLines = wrapCanvasLines(ctx, "\u2014 " + cleanCite, maxQuoteW);
      if (citeLines.length > 2) {
        citeLines = clampCanvasLines(ctx, citeLines, 2, maxQuoteW, "");
      }
    }
    var citeBlockH = citeLines.length ? citeGap + citeLines.length * citeLineHeight : 0;

    var FONT_STEPS = [60, 52, 46, 40, 36, 32];
    var startStep =
      cleanQuote.length <= 72 ? 0 :
      cleanQuote.length <= 125 ? 1 :
      cleanQuote.length <= 210 ? 2 :
      cleanQuote.length <= 320 ? 3 : 4;
    var fontSize = FONT_STEPS[startStep];
    var lineHeight = Math.round(fontSize * 1.42);
    var lines = [];
    var textBlockH = 0;

    for (var s = startStep; s < FONT_STEPS.length; s++) {
      fontSize = FONT_STEPS[s];
      lineHeight = Math.round(fontSize * 1.42);
      ctx.font = "600 " + fontSize + "px " + SERIF_STACK;
      lines = wrapCanvasLines(ctx, cleanQuote, maxQuoteW);
      textBlockH = lines.length * lineHeight;
      if (textBlockH + citeBlockH <= maxZoneH) break;
    }

    var maxQuoteLines = Math.max(1, Math.floor((maxZoneH - citeBlockH) / lineHeight));
    if (lines.length > maxQuoteLines) {
      var closingMark = "";
      if (cleanQuote.slice(-1) === "\u00BB") closingMark = "\u00BB";
      else if (cleanQuote.slice(-1) === "\u201D") closingMark = "\u201D";
      else if (cleanQuote.slice(-1) === '"') closingMark = '"';
      ctx.font = "600 " + fontSize + "px " + SERIF_STACK;
      lines = clampCanvasLines(ctx, lines, maxQuoteLines, maxQuoteW, closingMark);
      textBlockH = lines.length * lineHeight;
    }

    var startY = Math.max(zoneTop, Math.round(zoneTop + (maxZoneH - (textBlockH + citeBlockH)) / 2));

    // Decorative oversized opening quote mark
    ctx.fillStyle = "rgba(184, 115, 51, 0.24)";
    ctx.font = "700 160px " + SERIF_STACK;
    ctx.fillText(p.openQuote, 88, Math.max(192, startY - 118));

    // Vertical copper-gold accent bar clamped strictly inside the quote zone
    var barTop = startY + 6;
    var rawBarH = textBlockH + (citeLines.length ? citeBlockH - 12 : 0);
    var barH = Math.min(zoneBottom - barTop, Math.max(96, rawBarH - 8));
    var sideBar = ctx.createLinearGradient(96, startY, 96, barTop + Math.max(24, barH));
    sideBar.addColorStop(0, "#e5a93c");
    sideBar.addColorStop(0.65, "#b87333");
    sideBar.addColorStop(1, "#4b0082");
    ctx.fillStyle = sideBar;
    ctx.fillRect(96, barTop, 8, Math.max(24, barH));

    // Wrapped verbatim quote lines
    ctx.fillStyle = "#f4f4f6";
    ctx.font = "600 " + fontSize + "px " + SERIF_STACK;
    for (var i = 0; i < lines.length; i++) {
      ctx.fillText(lines[i], quoteX, startY + i * lineHeight, maxQuoteW);
    }

    // Speaker / chapter cite line(s)
    if (citeLines.length) {
      ctx.fillStyle = "rgba(240, 240, 245, 0.78)";
      ctx.font = "italic 500 28px " + SERIF_STACK;
      for (var c = 0; c < citeLines.length; c++) {
        ctx.fillText(citeLines[c], quoteX, startY + textBlockH + citeGap + c * citeLineHeight, maxQuoteW);
      }
    }

    // 5. Bottom editorial divider, book attribution & surface watermark (non-overlapping)
    ctx.fillStyle = "rgba(255, 255, 255, 0.14)";
    ctx.fillRect(96, FOOTER_DIVIDER_Y, WIDTH - 192, 1);

    ctx.fillStyle = "#e5a93c";
    ctx.font = "700 24px " + MONO_STACK;
    var watermarkW = Math.min(420, ctx.measureText(p.watermark).width);
    ctx.textAlign = "right";
    ctx.fillText(p.watermark, WIDTH - 96, 1178, 420);
    ctx.textAlign = "left";

    var footerLeftMaxW = Math.max(260, WIDTH - 192 - watermarkW - 28);
    ctx.fillStyle = "#f4f4f6";
    ctx.font = "700 30px " + SANS_STACK;
    ctx.fillText(p.titleLine, 96, 1158, footerLeftMaxW);

    ctx.fillStyle = "rgba(240, 240, 245, 0.68)";
    ctx.font = "500 22px " + SANS_STACK;
    ctx.fillText(p.metaLine, 96, 1204, footerLeftMaxW);

    return canvas;
  }

  function makeQuoteSlug(citeText, idx, preset) {
    var p = preset || QUOTE_CARD_PRESETS.en;
    var raw = citeText || (p.lang === "es" ? "cita-" : "quote-") + (idx + 1);
    if (typeof raw.normalize === "function") {
      raw = raw.normalize("NFD").replace(/[\u0300-\u036f]/g, "");
    }
    var base = raw
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "")
      .slice(0, 32);
    return p.filePrefix + (base || (p.lang === "es" ? "cita-" : "quote-") + (idx + 1)) + ".png";
  }

  function triggerBlobDownload(blob, filename) {
    var url = URL.createObjectURL(blob);
    var link = document.createElement("a");
    link.setAttribute("href", url);
    link.setAttribute("download", filename);
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 1500);
  }

  function bindQuoteCardExport(card, btn, idx, preset) {
    if (!btn || btn.getAttribute("data-export-bound") === "true") return;
    btn.setAttribute("data-export-bound", "true");
    var p = preset || resolveQuoteCardPreset(card);
    var resetTimer = 0;

    btn.addEventListener("click", function () {
      var qEl = card.querySelector("blockquote");
      var cEl = card.querySelector("cite");
      var quoteText = qEl ? qEl.textContent.replace(/\s+/g, " ").trim() : "";
      var citeText = cEl ? cEl.textContent.replace(/\s+/g, " ").trim() : "";
      if (!quoteText) return;

      var activePreset = resolveQuoteCardPreset(card) || p;
      var canvas = renderQuoteCardCanvas(quoteText, citeText, activePreset);
      if (!canvas) {
        showToast(activePreset.toastNoCanvas, activePreset.lang);
        return;
      }

      var filename = makeQuoteSlug(citeText, idx, activePreset);
      var markDone = function () {
        btn.setAttribute("data-exported", "true");
        var lbl = btn.querySelector("[data-export-label]");
        if (lbl) lbl.textContent = activePreset.btnSaved;
        else btn.textContent = activePreset.btnSaved;
        showToast(activePreset.toastSaved, activePreset.lang);
        if (resetTimer) window.clearTimeout(resetTimer);
        resetTimer = window.setTimeout(function () {
          btn.removeAttribute("data-exported");
          if (lbl) lbl.textContent = activePreset.btnIdle;
          else btn.textContent = activePreset.btnIdle;
        }, 2000);
      };

      if (typeof canvas.toBlob === "function") {
        canvas.toBlob(function (blob) {
          if (!blob) {
            showToast(activePreset.toastFail, activePreset.lang);
            return;
          }
          triggerBlobDownload(blob, filename);
          markDone();
        }, "image/png");
      } else {
        try {
          var dataUrl = canvas.toDataURL("image/png");
          var a = document.createElement("a");
          a.setAttribute("href", dataUrl);
          a.setAttribute("download", filename);
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
          markDone();
        } catch (_) {
          showToast(activePreset.toastFail, activePreset.lang);
        }
      }
    });
  }

  var quoteCards = [].slice.call(document.querySelectorAll("[data-quote-card]"));
  quoteCards.forEach(function (card, idx) {
    var preset = resolveQuoteCardPreset(card);
    var exportBtn = card.querySelector("[data-quote-card-export]");
    if (!exportBtn) {
      var foot = card.querySelector(".quote-card-foot");
      if (!foot) return;
      var actions = foot.querySelector(".quote-card-actions");
      if (!actions) {
        actions = document.createElement("div");
        actions.className = "quote-card-actions";
        var copyBtn = foot.querySelector("[data-copy-quote]");
        if (copyBtn) {
          foot.replaceChild(actions, copyBtn);
          actions.appendChild(copyBtn);
        } else {
          foot.appendChild(actions);
        }
      }
      exportBtn = document.createElement("button");
      exportBtn.type = "button";
      exportBtn.className = "copy-btn quote-export-btn";
      exportBtn.setAttribute("data-quote-card-export", "");
      exportBtn.setAttribute("aria-label", preset.btnAria);
      var span = document.createElement("span");
      span.setAttribute("data-export-label", "");
      span.textContent = preset.btnIdle;
      exportBtn.appendChild(span);
      actions.appendChild(exportBtn);
    }
    bindQuoteCardExport(card, exportBtn, idx, preset);
  });

  // ---- 7. Accessible EN | ES Preset Language Toggle in Quote-Card Studio ----
  var quoteStudios = [].slice.call(document.querySelectorAll("[data-quote-studio]"));
  quoteStudios.forEach(function (studio) {
    var langButtons = [].slice.call(studio.querySelectorAll("[data-quote-lang-switch]"));
    var panels = [].slice.call(studio.querySelectorAll("[data-quote-preset-panel]"));
    if (!langButtons.length || !panels.length) return;

    var kickerEl = studio.querySelector("[data-quote-studio-kicker]");
    var headingEl = studio.querySelector("[data-quote-studio-heading]");
    var subEl = studio.querySelector("[data-quote-studio-sub]");
    var footerEl = studio.querySelector("[data-quote-studio-footer]");
    var statusEl = studio.querySelector("[data-quote-lang-status]");
    var statusRaf = 0;

    function setLocalizedText(el, text, lang) {
      if (!el || !text) return;
      el.textContent = text;
      if (lang && lang !== getDocLang()) el.setAttribute("lang", lang);
      else el.removeAttribute("lang");
    }

    function announceStudioLang(message, lang) {
      if (statusEl) {
        if (statusRaf) window.cancelAnimationFrame(statusRaf);
        applyLiveLang(statusEl, lang);
        statusEl.textContent = "";
        statusRaf = window.requestAnimationFrame(function () {
          statusRaf = 0;
          statusEl.textContent = message;
        });
        return;
      }
      announceSr(message, lang);
    }

    function applyStudioLang(rawLang, announce) {
      var lang = rawLang === "es" ? "es" : "en";
      var preset = QUOTE_CARD_PRESETS[lang] || QUOTE_CARD_PRESETS.en;
      studio.setAttribute("data-active-quote-lang", lang);

      langButtons.forEach(function (btn) {
        var btnLang = btn.getAttribute("data-quote-lang-switch") === "es" ? "es" : "en";
        btn.setAttribute("aria-pressed", btnLang === lang ? "true" : "false");
      });

      panels.forEach(function (panel) {
        var panelLang = panel.getAttribute("data-quote-preset-panel") === "es" ? "es" : "en";
        if (panelLang === lang) panel.removeAttribute("hidden");
        else panel.setAttribute("hidden", "");
      });

      setLocalizedText(kickerEl, preset.studioKicker, lang);
      setLocalizedText(headingEl, preset.studioHeading, lang);
      setLocalizedText(subEl, preset.studioSub, lang);
      setLocalizedText(footerEl, preset.studioFooter, lang);

      if (announce) {
        announceStudioLang(
          lang === "es"
            ? "Quote-Card Studio switched to Spanish presets (C\u00f3digo Fracturado \u00b7 goalworld.fun/es/book)."
            : "Quote-Card Studio switched to English presets (Fractured Code \u00b7 goalworld.fun/reader).",
          "en"
        );
      }
    }

    langButtons.forEach(function (btn, idx) {
      btn.addEventListener("click", function () {
        var nextLang = btn.getAttribute("data-quote-lang-switch") === "es" ? "es" : "en";
        if (studio.getAttribute("data-active-quote-lang") === nextLang) return;
        applyStudioLang(nextLang, true);
      });

      btn.addEventListener("keydown", function (e) {
        var nextIdx = -1;
        if (e.key === "ArrowRight") nextIdx = (idx + 1) % langButtons.length;
        else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + langButtons.length) % langButtons.length;
        else if (e.key === "Home") nextIdx = 0;
        else if (e.key === "End") nextIdx = langButtons.length - 1;
        if (nextIdx >= 0) {
          e.preventDefault();
          var targetBtn = langButtons[nextIdx];
          var nextLang = targetBtn.getAttribute("data-quote-lang-switch") === "es" ? "es" : "en";
          var changed = studio.getAttribute("data-active-quote-lang") !== nextLang;
          applyStudioLang(nextLang, changed);
          safeFocus(targetBtn);
        }
      });
    });

    var initialLang = studio.getAttribute("data-active-quote-lang") === "es" ? "es" : "en";
    applyStudioLang(initialLang, false);
  });
})();
