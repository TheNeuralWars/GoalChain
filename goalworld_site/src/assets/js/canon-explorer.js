/* GoalWorld — Interactive Canon v7.1 Character & Faction Explorer (EN & ES).
   Zero external dependencies. Strictly XSS-safe: uses pure DOM APIs and textContent only
   (zero HTML-string injection or dynamic code execution).
   Progressive enhancement: all canon cards render in static HTML without JS;
   this module hydrates accessible faction/role filtering, roving arrow-key navigation,
   Enter/Space activation, and polite aria-live status announcements. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.GWCanonExplorer = api;
    if (typeof document !== "undefined") {
      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", function () {
          api.mount();
        });
      } else {
        api.mount();
      }
    }
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var FILTER_FACTION_KEYS = ["all", "fractured", "neurosys", "outer-perimeter"];
  var FILTER_ROLE_KEYS = ["all", "character", "antagonist", "faction"];

  var DEFAULT_MESSAGES = {
    en: {
      showing: "Showing {visible} of {total} verified Canon v7.1 profiles",
      zero: "No verified Canon v7.1 profiles match this filter combination ({total} total available).",
      factionPrefix: "Faction",
      rolePrefix: "Role"
    },
    es: {
      showing: "Mostrando {visible} de {total} perfiles verificados del Canon v7.1",
      zero: "Ning\u00fan perfil verificado del Canon v7.1 coincide con esta combinaci\u00f3n ({total} disponibles en total).",
      factionPrefix: "Facci\u00f3n",
      rolePrefix: "Rol"
    }
  };

  function normalizeFilterKey(value, allowedList) {
    if (typeof value !== "string") return "all";
    var cleaned = value.trim().toLowerCase();
    for (var i = 0; i < allowedList.length; i++) {
      if (allowedList[i] === cleaned) return cleaned;
    }
    return "all";
  }

  function computeNextIndex(currentIndex, key, totalCount) {
    if (!Number.isInteger(totalCount) || totalCount <= 0) return -1;
    var cur = Number.isInteger(currentIndex) && currentIndex >= 0 && currentIndex < totalCount ? currentIndex : 0;
    if (key === "ArrowRight" || key === "ArrowDown") {
      return (cur + 1) % totalCount;
    }
    if (key === "ArrowLeft" || key === "ArrowUp") {
      return (cur - 1 + totalCount) % totalCount;
    }
    if (key === "Home") {
      return 0;
    }
    if (key === "End") {
      return totalCount - 1;
    }
    return -1;
  }

  function matchesCardFilters(cardMeta, state) {
    if (!cardMeta) return false;
    var activeFaction = (state && state.faction) || "all";
    var activeRole = (state && state.role) || "all";
    var cardFaction = (cardMeta.faction || "").trim().toLowerCase();
    var cardRole = (cardMeta.role || "").trim().toLowerCase();

    if (activeFaction !== "all" && cardFaction !== activeFaction) {
      return false;
    }
    if (activeRole !== "all" && cardRole !== activeRole) {
      return false;
    }
    return true;
  }

  function interpolateCounts(template, visible, total) {
    return String(template || "")
      .replace(/\{visible\}/g, String(visible))
      .replace(/\{total\}/g, String(total));
  }

  function formatStatusText(opts) {
    var lang = opts && opts.lang === "es" ? "es" : "en";
    var fallback = DEFAULT_MESSAGES[lang];
    var visible = Number.isFinite(opts && opts.visible) ? opts.visible : 0;
    var total = Number.isFinite(opts && opts.total) ? opts.total : 0;

    if (visible === 0) {
      var zeroTpl = (opts && opts.zeroTemplate) || fallback.zero;
      return interpolateCounts(zeroTpl, 0, total);
    }

    var baseTpl = (opts && opts.showingTemplate) || fallback.showing;
    var base = interpolateCounts(baseTpl, visible, total);
    var qualifiers = [];
    var factionPrefix = (opts && opts.factionPrefix) || fallback.factionPrefix;
    var rolePrefix = (opts && opts.rolePrefix) || fallback.rolePrefix;

    if (opts && opts.faction && opts.faction !== "all" && opts.factionLabel) {
      qualifiers.push(factionPrefix + ": " + opts.factionLabel);
    }
    if (opts && opts.role && opts.role !== "all" && opts.roleLabel) {
      qualifiers.push(rolePrefix + ": " + opts.roleLabel);
    }
    return qualifiers.length ? base + " (" + qualifiers.join(" \u00b7 ") + ")." : base + ".";
  }

  function getButtonLabel(btn) {
    if (!btn) return "";
    var explicit = btn.getAttribute("data-filter-label");
    if (explicit && explicit.trim()) return explicit.trim();
    return (btn.textContent || "").replace(/\s+/g, " ").trim();
  }

  function focusSafely(el) {
    if (!el || typeof el.focus !== "function") return;
    try {
      el.focus({ preventScroll: true });
    } catch (_) {
      el.focus();
    }
  }

  function mountExplorer(sectionEl) {
    if (!sectionEl || sectionEl.getAttribute("data-explorer-mounted") === "true") {
      return null;
    }
    sectionEl.setAttribute("data-explorer-mounted", "true");

    var lang = sectionEl.getAttribute("data-explorer-lang") === "es" ? "es" : "en";
    var factionButtons = [].slice.call(sectionEl.querySelectorAll('[data-filter-group="faction"][data-filter-key]'));
    var roleButtons = [].slice.call(sectionEl.querySelectorAll('[data-filter-group="role"][data-filter-key]'));
    var cards = [].slice.call(sectionEl.querySelectorAll("[data-canon-card]"));
    var statusEl = sectionEl.querySelector("[data-explorer-status]");
    var emptyEl = sectionEl.querySelector("[data-explorer-empty]");
    var resetButtons = [].slice.call(sectionEl.querySelectorAll("[data-explorer-reset]"));

    if (!cards.length) {
      return null;
    }

    var allowedFactions = factionButtons.length
      ? factionButtons.map(function (b) { return (b.getAttribute("data-filter-key") || "").trim().toLowerCase(); })
      : FILTER_FACTION_KEYS.slice();
    var allowedRoles = roleButtons.length
      ? roleButtons.map(function (b) { return (b.getAttribute("data-filter-key") || "").trim().toLowerCase(); })
      : FILTER_ROLE_KEYS.slice();

    var state = {
      faction: "all",
      role: "all"
    };

    var templates = {
      showing: sectionEl.getAttribute("data-msg-showing") || DEFAULT_MESSAGES[lang].showing,
      zero: sectionEl.getAttribute("data-msg-zero") || DEFAULT_MESSAGES[lang].zero,
      factionPrefix: sectionEl.getAttribute("data-msg-faction-prefix") || DEFAULT_MESSAGES[lang].factionPrefix,
      rolePrefix: sectionEl.getAttribute("data-msg-role-prefix") || DEFAULT_MESSAGES[lang].rolePrefix
    };

    function findButton(buttons, key) {
      for (var i = 0; i < buttons.length; i++) {
        if ((buttons[i].getAttribute("data-filter-key") || "").trim().toLowerCase() === key) {
          return buttons[i];
        }
      }
      return null;
    }

    function syncGroupButtons(buttons, activeKey) {
      for (var i = 0; i < buttons.length; i++) {
        var btn = buttons[i];
        var key = (btn.getAttribute("data-filter-key") || "").trim().toLowerCase();
        var active = key === activeKey;
        btn.setAttribute("aria-pressed", active ? "true" : "false");
        if (btn.classList) {
          btn.classList.toggle("is-active", active);
        }
      }
    }

    function applyFilters() {
      syncGroupButtons(factionButtons, state.faction);
      syncGroupButtons(roleButtons, state.role);

      var visibleCount = 0;
      for (var i = 0; i < cards.length; i++) {
        var card = cards[i];
        var match = matchesCardFilters(
          {
            faction: card.getAttribute("data-faction"),
            role: card.getAttribute("data-role")
          },
          state
        );
        card.hidden = !match;
        if (match) {
          visibleCount++;
        }
      }

      if (emptyEl) {
        emptyEl.hidden = visibleCount > 0;
      }

      var hasActiveFilter = state.faction !== "all" || state.role !== "all";
      for (var r = 0; r < resetButtons.length; r++) {
        var rBtn = resetButtons[r];
        if (rBtn.getAttribute("data-reset-inline") === "true") {
          rBtn.hidden = !hasActiveFilter;
        }
      }

      if (statusEl) {
        var activeFactionBtn = findButton(factionButtons, state.faction);
        var activeRoleBtn = findButton(roleButtons, state.role);
        statusEl.textContent = formatStatusText({
          lang: lang,
          visible: visibleCount,
          total: cards.length,
          faction: state.faction,
          role: state.role,
          factionLabel: getButtonLabel(activeFactionBtn),
          roleLabel: getButtonLabel(activeRoleBtn),
          showingTemplate: templates.showing,
          zeroTemplate: templates.zero,
          factionPrefix: templates.factionPrefix,
          rolePrefix: templates.rolePrefix
        });
      }

      return visibleCount;
    }

    function setFilter(groupName, key) {
      if (groupName === "faction") {
        state.faction = normalizeFilterKey(key, allowedFactions);
      } else if (groupName === "role") {
        state.role = normalizeFilterKey(key, allowedRoles);
      }
      return applyFilters();
    }

    function bindFilterGroup(buttons, groupName) {
      for (var i = 0; i < buttons.length; i++) {
        (function (btn, index) {
          btn.addEventListener("click", function () {
            setFilter(groupName, btn.getAttribute("data-filter-key") || "all");
          });

          btn.addEventListener("keydown", function (event) {
            var key = event.key;
            if (key === "Enter" || key === " " || key === "Spacebar") {
              event.preventDefault();
              setFilter(groupName, btn.getAttribute("data-filter-key") || "all");
              return;
            }
            var nextIdx = computeNextIndex(index, key, buttons.length);
            if (nextIdx >= 0 && nextIdx !== index) {
              event.preventDefault();
              focusSafely(buttons[nextIdx]);
            }
          });
        })(buttons[i], i);
      }
    }

    bindFilterGroup(factionButtons, "faction");
    bindFilterGroup(roleButtons, "role");

    for (var j = 0; j < resetButtons.length; j++) {
      resetButtons[j].addEventListener("click", function () {
        state.faction = "all";
        state.role = "all";
        applyFilters();
        var defaultBtn = findButton(factionButtons, "all") || factionButtons[0];
        focusSafely(defaultBtn);
      });
    }

    // Optional safe deep-link via URL hash (#explorer-faction=... or #explorer-role=...)
    if (typeof window !== "undefined" && window.location && typeof window.location.hash === "string") {
      var rawHash = window.location.hash.replace(/^#/, "");
      if (rawHash.indexOf("explorer-") === 0) {
        var pairs = rawHash.split("&");
        for (var p = 0; p < pairs.length; p++) {
          var eq = pairs[p].indexOf("=");
          if (eq <= 0) continue;
          var hKey = pairs[p].slice(0, eq);
          var hVal = "";
          try {
            hVal = decodeURIComponent(pairs[p].slice(eq + 1));
          } catch (_) {
            hVal = "";
          }
          if (hKey === "explorer-faction") {
            state.faction = normalizeFilterKey(hVal, allowedFactions);
          } else if (hKey === "explorer-role") {
            state.role = normalizeFilterKey(hVal, allowedRoles);
          }
        }
      }
    }

    if (sectionEl.classList) {
      sectionEl.classList.add("is-enhanced");
    }
    applyFilters();

    return {
      getState: function () {
        return { faction: state.faction, role: state.role };
      },
      setFilter: setFilter,
      reset: function () {
        state.faction = "all";
        state.role = "all";
        return applyFilters();
      }
    };
  }

  function mount(rootNode) {
    var scope = rootNode || (typeof document !== "undefined" ? document : null);
    if (!scope || typeof scope.querySelectorAll !== "function") return [];
    var sections = [].slice.call(scope.querySelectorAll("[data-canon-explorer]"));
    var controllers = [];
    for (var i = 0; i < sections.length; i++) {
      var ctrl = mountExplorer(sections[i]);
      if (ctrl) controllers.push(ctrl);
    }
    return controllers;
  }

  return {
    FILTER_FACTION_KEYS: FILTER_FACTION_KEYS,
    FILTER_ROLE_KEYS: FILTER_ROLE_KEYS,
    normalizeFilterKey: normalizeFilterKey,
    computeNextIndex: computeNextIndex,
    matchesCardFilters: matchesCardFilters,
    formatStatusText: formatStatusText,
    mountExplorer: mountExplorer,
    mount: mount
  };
});
