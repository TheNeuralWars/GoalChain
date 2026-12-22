/* GoalWorld — Interactive Canon v7.1 Character & Faction Explorer (EN & ES).
   Zero external dependencies. Strictly XSS-safe: uses pure DOM APIs and textContent only
   (zero HTML-string injection, selector interpolation, or dynamic code execution).
   Progressive enhancement: all canon cards render in static HTML without JS;
   this module hydrates accessible faction/role filtering, diacritic-insensitive search,
   true roving tabindex arrow-key navigation, modifier-safe shortcuts, safe URL query/hash
   state validation against canonical allowlists, and deduped polite aria-live announcements. */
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

  var FILTER_FACTION_KEYS = Object.freeze(["all", "fractured", "neurosys", "outer-perimeter"]);
  var FILTER_ROLE_KEYS = Object.freeze(["all", "character", "antagonist", "faction"]);
  var ENTITY_SLUG_RE = /^[a-z0-9-]+$/;
  var MAX_QUERY_LENGTH = 120;
  var MAX_URL_LENGTH = 512;
  var MAX_URL_PAIRS = 16;
  var DEFAULT_SEARCH_DEBOUNCE_MS = 120;

  var DANGEROUS_KEYS = Object.create(null);
  DANGEROUS_KEYS.__proto__ = true;
  DANGEROUS_KEYS.constructor = true;
  DANGEROUS_KEYS.prototype = true;

  var DEFAULT_MESSAGES = Object.freeze({
    en: Object.freeze({
      showing: "Showing {visible} of {total} verified Canon v7.1 profiles",
      zero: "No verified Canon v7.1 profiles match this filter combination ({total} total available).",
      factionPrefix: "Faction",
      rolePrefix: "Role",
      searchPrefix: "Search"
    }),
    es: Object.freeze({
      showing: "Mostrando {visible} de {total} perfiles verificados del Canon v7.1",
      zero: "Ning\u00fan perfil verificado del Canon v7.1 coincide con esta combinaci\u00f3n ({total} disponibles en total).",
      factionPrefix: "Facci\u00f3n",
      rolePrefix: "Rol",
      searchPrefix: "B\u00fasqueda"
    })
  });

  function isSafeKey(value) {
    return typeof value === "string" && value.length > 0 && !DANGEROUS_KEYS[value];
  }

  function normalizeFilterKey(value, allowedList) {
    if (typeof value !== "string" || !Array.isArray(allowedList)) return "all";
    var cleaned = value.trim().toLowerCase();
    if (!isSafeKey(cleaned)) return "all";
    for (var i = 0; i < allowedList.length; i++) {
      var candidate = allowedList[i];
      if (isSafeKey(candidate) && candidate === cleaned) return cleaned;
    }
    return "all";
  }

  function intersectAllowedKeys(buttons, canonicalKeys) {
    if (!buttons || !buttons.length) return canonicalKeys.slice();
    var allowed = [];
    var seen = Object.create(null);
    for (var i = 0; i < buttons.length; i++) {
      var rawKey = (buttons[i].getAttribute("data-filter-key") || "").trim().toLowerCase();
      var valid = normalizeFilterKey(rawKey, canonicalKeys);
      if (valid === rawKey && !seen[valid]) {
        seen[valid] = true;
        allowed.push(valid);
      }
    }
    if (!seen.all) {
      allowed.unshift("all");
    }
    return allowed.length ? allowed : canonicalKeys.slice();
  }

  function sanitizeSearchQuery(value) {
    if (typeof value !== "string") return "";
    var cleaned = value
      .replace(/[\u0000-\u001F\u007F]/g, " ")
      .replace(/[\u200B-\u200F\u202A-\u202E\u2060\uFEFF]/g, "")
      .replace(/[<>]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    if (cleaned.length > MAX_QUERY_LENGTH) {
      cleaned = cleaned.slice(0, MAX_QUERY_LENGTH).trim();
    }
    return cleaned;
  }

  function foldDiacritics(value) {
    var str = sanitizeSearchQuery(typeof value === "string" ? value : String(value == null ? "" : value));
    if (!str) return "";
    if (typeof str.normalize === "function") {
      str = str.normalize("NFD").replace(/[\u0300-\u036f]/g, "");
    }
    return str.toLowerCase().replace(/\s+/g, " ").trim();
  }

  function buildEntityAllowlist(cards) {
    var map = Object.create(null);
    if (!cards || !cards.length) return map;
    for (var i = 0; i < cards.length; i++) {
      var slug = (cards[i].getAttribute("data-canon-entity") || "").trim().toLowerCase();
      if (isSafeKey(slug) && ENTITY_SLUG_RE.test(slug)) {
        map[slug] = true;
      }
    }
    return map;
  }

  function normalizeEntitySlug(value, entityAllowlist) {
    if (typeof value !== "string" || !entityAllowlist) return "";
    var cleaned = value.trim().toLowerCase();
    if (!isSafeKey(cleaned) || !ENTITY_SLUG_RE.test(cleaned)) return "";
    return entityAllowlist[cleaned] ? cleaned : "";
  }

  function parseKvSegment(rawSegment, isQueryString, allowedFactions, allowedRoles, entityAllowlist) {
    var result = {
      hasExplorerParams: false,
      hasReset: false,
      hasFaction: false,
      hasRole: false,
      hasQuery: false,
      hasEntity: false,
      faction: "all",
      role: "all",
      query: "",
      entity: ""
    };
    if (typeof rawSegment !== "string" || !rawSegment) return result;
    var trimmed = rawSegment.length > MAX_URL_LENGTH ? rawSegment.slice(0, MAX_URL_LENGTH) : rawSegment;
    if (!isQueryString && trimmed === "explorer-reset") {
      result.hasExplorerParams = true;
      result.hasReset = true;
      return result;
    }

    var pairs = trimmed.split("&");
    var limit = pairs.length < MAX_URL_PAIRS ? pairs.length : MAX_URL_PAIRS;
    for (var i = 0; i < limit; i++) {
      var pair = pairs[i];
      if (!pair) continue;
      var eq = pair.indexOf("=");
      if (eq <= 0) continue;
      var rawKey = pair.slice(0, eq).trim().toLowerCase();
      if (
        rawKey !== "explorer-faction" &&
        rawKey !== "explorer-role" &&
        rawKey !== "explorer-q" &&
        rawKey !== "explorer-entity"
      ) {
        continue;
      }
      var rawVal = pair.slice(eq + 1);
      if (isQueryString) {
        rawVal = rawVal.replace(/\+/g, " ");
      }
      var decoded = "";
      try {
        decoded = decodeURIComponent(rawVal);
      } catch (_) {
        decoded = "";
      }

      result.hasExplorerParams = true;
      if (rawKey === "explorer-faction") {
        result.hasFaction = true;
        result.faction = normalizeFilterKey(decoded, allowedFactions);
      } else if (rawKey === "explorer-role") {
        result.hasRole = true;
        result.role = normalizeFilterKey(decoded, allowedRoles);
      } else if (rawKey === "explorer-q") {
        result.hasQuery = true;
        result.query = sanitizeSearchQuery(decoded);
      } else if (rawKey === "explorer-entity") {
        result.hasEntity = true;
        result.entity = normalizeEntitySlug(decoded, entityAllowlist);
      }
    }
    return result;
  }

  function parseUrlFilterState(searchStr, hashStr, allowedFactions, allowedRoles, entityAllowlist) {
    var factions = Array.isArray(allowedFactions) ? allowedFactions : FILTER_FACTION_KEYS;
    var roles = Array.isArray(allowedRoles) ? allowedRoles : FILTER_ROLE_KEYS;
    var out = {
      hasExplorerParams: false,
      hasReset: false,
      faction: "all",
      role: "all",
      query: "",
      entity: ""
    };

    var cleanSearch = typeof searchStr === "string" ? searchStr.replace(/^\?/, "") : "";
    if (cleanSearch) {
      var sParsed = parseKvSegment(cleanSearch, true, factions, roles, entityAllowlist);
      if (sParsed.hasExplorerParams) {
        out.hasExplorerParams = true;
        if (sParsed.hasFaction) out.faction = sParsed.faction;
        if (sParsed.hasRole) out.role = sParsed.role;
        if (sParsed.hasQuery) out.query = sParsed.query;
        if (sParsed.hasEntity) out.entity = sParsed.entity;
      }
    }

    var cleanHash = typeof hashStr === "string" ? hashStr.replace(/^#/, "") : "";
    if (cleanHash) {
      var hashKv = cleanHash;
      var qIdx = cleanHash.indexOf("?");
      if (qIdx >= 0) {
        hashKv = cleanHash.slice(qIdx + 1);
      }
      if (hashKv.indexOf("explorer-") === 0 || qIdx >= 0) {
        var hParsed = parseKvSegment(hashKv, qIdx >= 0, factions, roles, entityAllowlist);
        if (hParsed.hasExplorerParams) {
          out.hasExplorerParams = true;
          if (hParsed.hasReset) {
            out.hasReset = true;
            out.faction = "all";
            out.role = "all";
            out.query = "";
            out.entity = "";
          } else {
            if (hParsed.hasFaction) out.faction = hParsed.faction;
            if (hParsed.hasRole) out.role = hParsed.role;
            if (hParsed.hasQuery) out.query = hParsed.query;
            if (hParsed.hasEntity) out.entity = hParsed.entity;
          }
        }
      }
    }

    return out;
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
    var activeEntity = (state && typeof state.entity === "string") ? state.entity.trim().toLowerCase() : "";
    var activeQuery = state && typeof state.query === "string" ? foldDiacritics(state.query) : "";

    var cardFaction = (cardMeta.faction || "").trim().toLowerCase();
    var cardRole = (cardMeta.role || "").trim().toLowerCase();
    var cardEntity = (cardMeta.entity || "").trim().toLowerCase();

    if (activeFaction !== "all" && cardFaction !== activeFaction) {
      return false;
    }
    if (activeRole !== "all" && cardRole !== activeRole) {
      return false;
    }
    if (activeEntity && cardEntity !== activeEntity) {
      return false;
    }
    if (activeQuery) {
      var haystack = typeof cardMeta.searchIndex === "string"
        ? cardMeta.searchIndex
        : foldDiacritics(cardMeta.searchText || "");
      if (!haystack) return false;
      var terms = activeQuery.split(" ");
      for (var i = 0; i < terms.length; i++) {
        if (terms[i] && haystack.indexOf(terms[i]) === -1) {
          return false;
        }
      }
    }
    return true;
  }

  function interpolateCounts(template, visible, total) {
    var safeVisible = Number.isFinite(visible) ? Math.max(0, Math.floor(visible)) : 0;
    var safeTotal = Number.isFinite(total) ? Math.max(0, Math.floor(total)) : 0;
    return String(template || "")
      .replace(/\{visible\}/g, String(safeVisible))
      .replace(/\{total\}/g, String(safeTotal));
  }

  function formatStatusText(opts) {
    var lang = opts && opts.lang === "es" ? "es" : "en";
    var fallback = DEFAULT_MESSAGES[lang];
    var visible = Number.isFinite(opts && opts.visible) ? Math.max(0, Math.floor(opts.visible)) : 0;
    var total = Number.isFinite(opts && opts.total) ? Math.max(0, Math.floor(opts.total)) : 0;

    var qualifiers = [];
    var factionPrefix = (opts && opts.factionPrefix) || fallback.factionPrefix;
    var rolePrefix = (opts && opts.rolePrefix) || fallback.rolePrefix;
    var searchPrefix = (opts && opts.searchPrefix) || fallback.searchPrefix;
    var cleanQuery = sanitizeSearchQuery((opts && opts.query) || "");

    if (opts && opts.faction && opts.faction !== "all" && opts.factionLabel) {
      qualifiers.push(factionPrefix + ": " + opts.factionLabel);
    }
    if (opts && opts.role && opts.role !== "all" && opts.roleLabel) {
      qualifiers.push(rolePrefix + ": " + opts.roleLabel);
    }
    if (cleanQuery) {
      qualifiers.push(searchPrefix + ': "' + cleanQuery + '"');
    }

    if (visible === 0) {
      var zeroTpl = (opts && opts.zeroTemplate) || fallback.zero;
      var zeroText = interpolateCounts(zeroTpl, 0, total);
      if (qualifiers.length) {
        return zeroText.replace(/\.$/, "") + " (" + qualifiers.join(" \u00b7 ") + ").";
      }
      return zeroText;
    }

    var baseTpl = (opts && opts.showingTemplate) || fallback.showing;
    var base = interpolateCounts(baseTpl, visible, total);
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

  function normalizeWhitespace(text) {
    return String(text == null ? "" : text).replace(/\s+/g, " ").trim();
  }

  function mountExplorer(sectionEl, mountOpts) {
    if (!sectionEl || sectionEl.getAttribute("data-explorer-mounted") === "true") {
      return null;
    }
    sectionEl.setAttribute("data-explorer-mounted", "true");

    var opts = mountOpts && typeof mountOpts === "object" ? mountOpts : {};
    var searchDebounceMs = typeof opts.searchDebounceMs === "number" && opts.searchDebounceMs >= 0
      ? opts.searchDebounceMs
      : DEFAULT_SEARCH_DEBOUNCE_MS;

    var lang = sectionEl.getAttribute("data-explorer-lang") === "es" ? "es" : "en";
    var factionButtons = [].slice.call(sectionEl.querySelectorAll('[data-filter-group="faction"][data-filter-key]'));
    var roleButtons = [].slice.call(sectionEl.querySelectorAll('[data-filter-group="role"][data-filter-key]'));
    var cards = [].slice.call(sectionEl.querySelectorAll("[data-canon-card]"));
    var statusEl = sectionEl.querySelector("[data-explorer-status]");
    var emptyEl = sectionEl.querySelector("[data-explorer-empty]");
    var resetButtons = [].slice.call(sectionEl.querySelectorAll("[data-explorer-reset]"));
    var searchInput = typeof sectionEl.querySelector === "function"
      ? sectionEl.querySelector("[data-explorer-search]")
      : null;
    var searchClearBtn = typeof sectionEl.querySelector === "function"
      ? sectionEl.querySelector("[data-explorer-search-clear]")
      : null;

    if (!cards.length) {
      return null;
    }

    var allowedFactions = intersectAllowedKeys(factionButtons, FILTER_FACTION_KEYS);
    var allowedRoles = intersectAllowedKeys(roleButtons, FILTER_ROLE_KEYS);
    var entityAllowlist = buildEntityAllowlist(cards);

    // Pre-index each card once for fast, diacritic-insensitive matching without DOM thrashing
    var cardRecords = cards.map(function (card) {
      var entity = (card.getAttribute("data-canon-entity") || "").trim().toLowerCase();
      var faction = (card.getAttribute("data-faction") || "").trim().toLowerCase();
      var role = (card.getAttribute("data-role") || "").trim().toLowerCase();
      var rawText = [card.textContent || "", entity, faction, role].join(" ");
      return {
        el: card,
        entity: entity,
        faction: faction,
        role: role,
        searchIndex: foldDiacritics(rawText)
      };
    });

    var state = {
      faction: "all",
      role: "all",
      query: "",
      entity: ""
    };

    var statusTimerId = null;

    var templates = {
      showing: sectionEl.getAttribute("data-msg-showing") || DEFAULT_MESSAGES[lang].showing,
      zero: sectionEl.getAttribute("data-msg-zero") || DEFAULT_MESSAGES[lang].zero,
      factionPrefix: sectionEl.getAttribute("data-msg-faction-prefix") || DEFAULT_MESSAGES[lang].factionPrefix,
      rolePrefix: sectionEl.getAttribute("data-msg-role-prefix") || DEFAULT_MESSAGES[lang].rolePrefix,
      searchPrefix: sectionEl.getAttribute("data-msg-search-prefix") || DEFAULT_MESSAGES[lang].searchPrefix
    };

    function findButton(buttons, key) {
      for (var i = 0; i < buttons.length; i++) {
        if ((buttons[i].getAttribute("data-filter-key") || "").trim().toLowerCase() === key) {
          return buttons[i];
        }
      }
      return null;
    }

    function setGroupRovingTabindex(buttons, focusIdx) {
      if (!buttons.length) return;
      var targetIdx = focusIdx >= 0 && focusIdx < buttons.length ? focusIdx : 0;
      for (var i = 0; i < buttons.length; i++) {
        buttons[i].setAttribute("tabindex", i === targetIdx ? "0" : "-1");
      }
    }

    function syncGroupButtons(buttons, activeKey) {
      var activeIdx = 0;
      for (var i = 0; i < buttons.length; i++) {
        var btn = buttons[i];
        var key = (btn.getAttribute("data-filter-key") || "").trim().toLowerCase();
        var active = key === activeKey;
        if (active) activeIdx = i;
        btn.setAttribute("aria-pressed", active ? "true" : "false");
        if (btn.classList) {
          btn.classList.toggle("is-active", active);
        }
      }
      setGroupRovingTabindex(buttons, activeIdx);
    }

    function cancelPendingStatusTimer() {
      if (statusTimerId !== null && typeof clearTimeout === "function") {
        clearTimeout(statusTimerId);
        statusTimerId = null;
      }
    }

    function updateStatusAnnouncement(visibleCount) {
      if (!statusEl) return;
      var activeFactionBtn = findButton(factionButtons, state.faction);
      var activeRoleBtn = findButton(roleButtons, state.role);
      var nextText = formatStatusText({
        lang: lang,
        visible: visibleCount,
        total: cards.length,
        faction: state.faction,
        role: state.role,
        query: state.query,
        factionLabel: getButtonLabel(activeFactionBtn),
        roleLabel: getButtonLabel(activeRoleBtn),
        showingTemplate: templates.showing,
        zeroTemplate: templates.zero,
        factionPrefix: templates.factionPrefix,
        rolePrefix: templates.rolePrefix,
        searchPrefix: templates.searchPrefix
      });
      // Avoid redundant live-region writes (e.g. initial page load or no-op re-click)
      if (normalizeWhitespace(statusEl.textContent) !== nextText) {
        statusEl.textContent = nextText;
      }
    }

    function syncSearchControls() {
      if (searchClearBtn && searchInput) {
        searchClearBtn.hidden = String(searchInput.value || "").length === 0;
      } else if (searchClearBtn) {
        searchClearBtn.hidden = !state.query;
      }
    }

    function applyFilters(applyOpts) {
      var deferStatus = !!(applyOpts && applyOpts.deferStatus && searchDebounceMs > 0 && typeof setTimeout === "function");

      syncGroupButtons(factionButtons, state.faction);
      syncGroupButtons(roleButtons, state.role);
      syncSearchControls();

      var visibleCount = 0;
      for (var i = 0; i < cardRecords.length; i++) {
        var rec = cardRecords[i];
        var match = matchesCardFilters(rec, state);
        rec.el.hidden = !match;
        if (match) {
          visibleCount++;
        }
      }

      if (emptyEl) {
        emptyEl.hidden = visibleCount > 0;
      }

      var hasActiveFilter = state.faction !== "all" || state.role !== "all" || state.query !== "" || state.entity !== "";
      for (var r = 0; r < resetButtons.length; r++) {
        var rBtn = resetButtons[r];
        if (rBtn.getAttribute("data-reset-inline") === "true") {
          rBtn.hidden = !hasActiveFilter;
        }
      }

      cancelPendingStatusTimer();
      if (deferStatus) {
        statusTimerId = setTimeout(function () {
          statusTimerId = null;
          updateStatusAnnouncement(visibleCount);
        }, searchDebounceMs);
      } else {
        updateStatusAnnouncement(visibleCount);
      }

      return visibleCount;
    }

    function setFilter(groupName, key) {
      state.entity = "";
      if (groupName === "faction") {
        state.faction = normalizeFilterKey(key, allowedFactions);
      } else if (groupName === "role") {
        state.role = normalizeFilterKey(key, allowedRoles);
      }
      return applyFilters();
    }

    function setQuery(rawQuery, queryOpts) {
      state.entity = "";
      state.query = sanitizeSearchQuery(rawQuery);
      if (searchInput && (!queryOpts || queryOpts.syncInput !== false)) {
        searchInput.value = state.query;
      }
      return applyFilters(queryOpts);
    }

    function resetAll(focusTarget) {
      state.faction = "all";
      state.role = "all";
      state.query = "";
      state.entity = "";
      if (searchInput) {
        searchInput.value = "";
      }
      var visible = applyFilters();
      if (focusTarget === "search" && searchInput) {
        focusSafely(searchInput);
      } else if (focusTarget === "default") {
        var defaultBtn = findButton(factionButtons, "all") || factionButtons[0];
        focusSafely(defaultBtn);
      }
      return visible;
    }

    function applyUrlState(searchStr, hashStr) {
      var parsed = parseUrlFilterState(searchStr, hashStr, allowedFactions, allowedRoles, entityAllowlist);
      if (!parsed.hasExplorerParams) {
        return false;
      }
      state.faction = parsed.faction;
      state.role = parsed.role;
      state.query = parsed.query;
      state.entity = parsed.entity;
      if (searchInput) {
        searchInput.value = state.query;
      }
      return true;
    }

    function bindFilterGroup(buttons, groupName) {
      for (var i = 0; i < buttons.length; i++) {
        (function (btn, index) {
          btn.addEventListener("click", function () {
            setFilter(groupName, btn.getAttribute("data-filter-key") || "all");
          });

          btn.addEventListener("keydown", function (event) {
            if (!event || event.altKey || event.ctrlKey || event.metaKey) {
              return;
            }
            var key = event.key;
            if (key === "Enter" || key === " " || key === "Spacebar") {
              event.preventDefault();
              setFilter(groupName, btn.getAttribute("data-filter-key") || "all");
              return;
            }
            var nextIdx = computeNextIndex(index, key, buttons.length);
            if (nextIdx >= 0 && nextIdx !== index) {
              event.preventDefault();
              setGroupRovingTabindex(buttons, nextIdx);
              focusSafely(buttons[nextIdx]);
            }
          });
        })(buttons[i], i);
      }
    }

    bindFilterGroup(factionButtons, "faction");
    bindFilterGroup(roleButtons, "role");

    if (searchInput) {
      searchInput.addEventListener("input", function () {
        state.entity = "";
        state.query = sanitizeSearchQuery(searchInput.value || "");
        applyFilters({ deferStatus: true });
      });

      searchInput.addEventListener("keydown", function (event) {
        if (!event || event.altKey || event.ctrlKey || event.metaKey) {
          return;
        }
        if (event.key === "Escape" && (searchInput.value || state.query)) {
          event.preventDefault();
          searchInput.value = "";
          state.query = "";
          state.entity = "";
          applyFilters();
          focusSafely(searchInput);
        } else if (event.key === "Enter") {
          event.preventDefault();
          state.query = sanitizeSearchQuery(searchInput.value || "");
          applyFilters();
        }
      });
    }

    if (searchClearBtn) {
      searchClearBtn.addEventListener("click", function () {
        if (searchInput) {
          searchInput.value = "";
        }
        state.query = "";
        state.entity = "";
        applyFilters();
        if (searchInput) {
          focusSafely(searchInput);
        }
      });
    }

    for (var j = 0; j < resetButtons.length; j++) {
      resetButtons[j].addEventListener("click", function () {
        resetAll("default");
      });
    }

    // Optional safe deep-link via URL query (?explorer-...) or hash (#explorer-...)
    if (typeof window !== "undefined" && window.location) {
      applyUrlState(
        typeof window.location.search === "string" ? window.location.search : "",
        typeof window.location.hash === "string" ? window.location.hash : ""
      );
      if (typeof window.addEventListener === "function") {
        window.addEventListener("hashchange", function () {
          if (!window.location || typeof window.location.hash !== "string") return;
          if (applyUrlState("", window.location.hash)) {
            applyFilters();
          }
        });
      }
    }

    if (sectionEl.classList) {
      sectionEl.classList.add("is-enhanced");
    }
    applyFilters();

    return {
      getState: function () {
        if (!searchInput && !state.query && !state.entity) {
          return { faction: state.faction, role: state.role };
        }
        var snapshot = { faction: state.faction, role: state.role, query: state.query };
        if (state.entity) snapshot.entity = state.entity;
        return snapshot;
      },
      getFullState: function () {
        return {
          faction: state.faction,
          role: state.role,
          query: state.query,
          entity: state.entity
        };
      },
      setFilter: setFilter,
      setQuery: setQuery,
      applyUrlState: function (searchStr, hashStr) {
        if (applyUrlState(searchStr, hashStr)) {
          return applyFilters();
        }
        return cards.filter(function (c) { return !c.hidden; }).length;
      },
      reset: function () {
        return resetAll(null);
      }
    };
  }

  function mount(rootNode, mountOpts) {
    var scope = rootNode || (typeof document !== "undefined" ? document : null);
    if (!scope || typeof scope.querySelectorAll !== "function") return [];
    var sections = [].slice.call(scope.querySelectorAll("[data-canon-explorer]"));
    var controllers = [];
    for (var i = 0; i < sections.length; i++) {
      var ctrl = mountExplorer(sections[i], mountOpts);
      if (ctrl) controllers.push(ctrl);
    }
    return controllers;
  }

  return {
    FILTER_FACTION_KEYS: FILTER_FACTION_KEYS,
    FILTER_ROLE_KEYS: FILTER_ROLE_KEYS,
    normalizeFilterKey: normalizeFilterKey,
    sanitizeSearchQuery: sanitizeSearchQuery,
    foldDiacritics: foldDiacritics,
    parseUrlFilterState: parseUrlFilterState,
    computeNextIndex: computeNextIndex,
    matchesCardFilters: matchesCardFilters,
    formatStatusText: formatStatusText,
    mountExplorer: mountExplorer,
    mount: mount
  };
});
