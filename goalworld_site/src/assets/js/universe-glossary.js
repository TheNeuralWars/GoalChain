/* GoalWorld — Bilingual EN/ES Canon v7.1 Universe Glossary Filter (/universe & /es/universe).
   Zero external dependencies. Strictly XSS-safe and prototype-pollution-resistant:
     - Uses textContent, dataset, Map, Set, Object.create(null), and safe DOM APIs only
       (zero HTML injection, selector interpolation, or dynamic code execution).
     - Guards all category keys and optional URL query/hash filter parameters against
       prototype-pollution keys (__proto__, constructor, prototype, hasOwnProperty, toString,
       valueOf, etc.) and unknown/arbitrary values, always falling back safely to "all".
   Progressive enhancement: all glossary terms and timeline milestones render visibly in
   static HTML without JavaScript; this script adds accessible category filtering, roving
   tabindex keyboard navigation (Arrow/Home/End/Enter/Space/Escape), safe URL filter hydration,
   and deduped polite aria-live result counts. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    if (root) {
      root.GWUniverseGlossary = api;
    }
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
})(typeof globalThis !== "undefined" ? globalThis : (typeof self !== "undefined" ? self : this), function () {
  "use strict";

  var MAX_RAW_KEY_LENGTH = 128;
  var MAX_URL_LENGTH = 512;
  var MAX_URL_PAIRS = 16;

  var FORBIDDEN_KEYS = new Set([
    "__proto__",
    "constructor",
    "prototype",
    "hasOwnProperty",
    "hasownproperty",
    "toString",
    "tostring",
    "toLocaleString",
    "tolocalestring",
    "valueOf",
    "valueof",
    "isPrototypeOf",
    "isprototypeof",
    "propertyIsEnumerable",
    "propertyisenumerable",
    "__defineGetter__",
    "__definegetter__",
    "__defineSetter__",
    "__definesetter__",
    "__lookupGetter__",
    "__lookupgetter__",
    "__lookupSetter__",
    "__lookupsetter__"
  ]);
  var SAFE_KEY_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;
  var URL_FILTER_PARAM_KEYS = new Set(["glossary", "glossary-category", "glossary-filter"]);

  var DEFAULT_TEMPLATES = Object.create(null);
  DEFAULT_TEMPLATES.en = Object.freeze({
    count: "Showing {visible} of {total} Canon v7.1 glossary terms",
    countFiltered: "Showing {visible} of {total} Canon v7.1 glossary terms ({category})",
    empty: "No Canon v7.1 glossary terms match this category."
  });
  DEFAULT_TEMPLATES.es = Object.freeze({
    count: "Mostrando {visible} de {total} t\u00e9rminos del glosario Canon v7.1",
    countFiltered: "Mostrando {visible} de {total} t\u00e9rminos del glosario Canon v7.1 ({category})",
    empty: "Ning\u00fan t\u00e9rmino del glosario Canon v7.1 coincide con esta categor\u00eda."
  });
  Object.freeze(DEFAULT_TEMPLATES);

  function hasOwn(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
  }

  function isSafeCategoryKey(value) {
    if (typeof value !== "string" || value.length === 0 || value.length > MAX_RAW_KEY_LENGTH) {
      return false;
    }
    var trimmed = value.trim();
    if (!trimmed || FORBIDDEN_KEYS.has(trimmed)) {
      return false;
    }
    var cleaned = trimmed.toLowerCase();
    return cleaned.length > 0 && SAFE_KEY_RE.test(cleaned) && !FORBIDDEN_KEYS.has(cleaned);
  }

  function readDataAttr(el, datasetProp, attrName) {
    if (!el) return "";
    if (typeof el.getAttribute === "function") {
      var raw = el.getAttribute(attrName);
      if (typeof raw === "string") {
        return raw;
      }
    }
    if (
      el.dataset &&
      typeof datasetProp === "string" &&
      !FORBIDDEN_KEYS.has(datasetProp) &&
      hasOwn(el.dataset, datasetProp) &&
      typeof el.dataset[datasetProp] === "string"
    ) {
      return el.dataset[datasetProp];
    }
    return "";
  }

  function buildAllowedCategorySet(buttons) {
    var allowed = new Set();
    allowed.add("all");
    if (!buttons || !buttons.length) return allowed;
    for (var i = 0; i < buttons.length; i++) {
      var raw = readDataAttr(buttons[i], "glossaryFilter", "data-glossary-filter");
      if (isSafeCategoryKey(raw)) {
        allowed.add(raw.trim().toLowerCase());
      }
    }
    return allowed;
  }

  function normalizeCategory(value, allowedSet) {
    if (!isSafeCategoryKey(value)) return "all";
    var cleaned = value.trim().toLowerCase();
    if (allowedSet && typeof allowedSet.has === "function") {
      return allowedSet.has(cleaned) ? cleaned : "all";
    }
    return cleaned;
  }

  function extractFilterFromKv(rawSegment, isQueryString) {
    if (typeof rawSegment !== "string" || !rawSegment) {
      return { hasParam: false, rawValue: "" };
    }
    var trimmed = rawSegment.length > MAX_URL_LENGTH ? rawSegment.slice(0, MAX_URL_LENGTH) : rawSegment;
    var pairs = trimmed.split("&");
    var limit = pairs.length < MAX_URL_PAIRS ? pairs.length : MAX_URL_PAIRS;
    for (var i = 0; i < limit; i++) {
      var pair = pairs[i];
      if (!pair) continue;
      var eq = pair.indexOf("=");
      if (eq <= 0) continue;
      var rawKey = pair.slice(0, eq);
      var key = "";
      try {
        key = decodeURIComponent(isQueryString ? rawKey.replace(/\+/g, " ") : rawKey).trim().toLowerCase();
      } catch (_) {
        continue;
      }
      if (!URL_FILTER_PARAM_KEYS.has(key)) continue;
      var rawVal = pair.slice(eq + 1);
      if (isQueryString) {
        rawVal = rawVal.replace(/\+/g, " ");
      }
      try {
        return { hasParam: true, rawValue: decodeURIComponent(rawVal) };
      } catch (_) {
        return { hasParam: true, rawValue: "" };
      }
    }
    return { hasParam: false, rawValue: "" };
  }

  function parseUrlFilterCategory(searchStr, hashStr, allowedSet) {
    var result = {
      hasParam: false,
      valid: false,
      category: "all",
      entryAnchorId: ""
    };

    var cleanSearch = typeof searchStr === "string" ? searchStr.replace(/^\?/, "") : "";
    var qHashIdx = cleanSearch.indexOf("#");
    if (qHashIdx >= 0) {
      cleanSearch = cleanSearch.slice(0, qHashIdx);
    }
    if (cleanSearch) {
      var fromSearch = extractFilterFromKv(cleanSearch, true);
      if (fromSearch.hasParam) {
        result.hasParam = true;
        var searchValid = isSafeCategoryKey(fromSearch.rawValue) &&
          (!allowedSet || typeof allowedSet.has !== "function" || allowedSet.has(fromSearch.rawValue.trim().toLowerCase()));
        result.valid = searchValid;
        result.category = normalizeCategory(fromSearch.rawValue, allowedSet);
      }
    }

    var cleanHash = typeof hashStr === "string" ? hashStr.replace(/^#/, "") : "";
    if (cleanHash) {
      if (cleanHash.length > MAX_URL_LENGTH) {
        cleanHash = cleanHash.slice(0, MAX_URL_LENGTH);
      }
      var hashKv = cleanHash;
      var hashQIdx = cleanHash.indexOf("?");
      if (hashQIdx >= 0) {
        hashKv = cleanHash.slice(hashQIdx + 1);
      }
      var fromHash = extractFilterFromKv(hashKv, hashQIdx >= 0);
      if (fromHash.hasParam) {
        result.hasParam = true;
        var hashValid = isSafeCategoryKey(fromHash.rawValue) &&
          (!allowedSet || typeof allowedSet.has !== "function" || allowedSet.has(fromHash.rawValue.trim().toLowerCase()));
        result.valid = hashValid;
        result.category = normalizeCategory(fromHash.rawValue, allowedSet);
      } else if (cleanHash.toLowerCase().indexOf("glossary-") === 0 && cleanHash.indexOf("=") === -1) {
        var anchorSlug = cleanHash.slice(9);
        if (isSafeCategoryKey(anchorSlug)) {
          result.entryAnchorId = anchorSlug.trim().toLowerCase();
        }
      }
    }

    return result;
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

  function formatCountText(opts) {
    var lang = opts && opts.lang === "es" ? "es" : "en";
    var fallback = DEFAULT_TEMPLATES[lang];
    var visible = Number.isFinite(opts && opts.visible) ? Math.max(0, Math.floor(opts.visible)) : 0;
    var total = Number.isFinite(opts && opts.total) ? Math.max(0, Math.floor(opts.total)) : 0;
    var activeCategory = isSafeCategoryKey(opts && opts.category) ? opts.category.trim().toLowerCase() : "all";
    var categoryLabel = (opts && typeof opts.categoryLabel === "string") ? opts.categoryLabel.trim() : "";

    if (visible === 0) {
      var emptyMsg = (opts && typeof opts.emptyMessage === "string" && opts.emptyMessage.trim())
        ? opts.emptyMessage.trim()
        : fallback.empty;
      return emptyMsg;
    }

    var tpl = activeCategory !== "all" && categoryLabel
      ? ((opts && typeof opts.countFilteredTemplate === "string" && opts.countFilteredTemplate.trim())
        ? opts.countFilteredTemplate.trim()
        : fallback.countFiltered)
      : ((opts && typeof opts.countTemplate === "string" && opts.countTemplate.trim())
        ? opts.countTemplate.trim()
        : fallback.count);

    var rendered = String(tpl)
      .replace(/\{visible\}/g, function () { return String(visible); })
      .replace(/\{total\}/g, function () { return String(total); })
      .replace(/\{category\}/g, function () { return categoryLabel; });

    return /\.$/.test(rendered) ? rendered : rendered + ".";
  }

  function focusSafely(el) {
    if (!el || typeof el.focus !== "function") return;
    try {
      el.focus({ preventScroll: true });
    } catch (_) {
      try {
        el.focus();
      } catch (__) {
        // ignore focus errors on detached nodes
      }
    }
  }

  function normalizeWhitespace(value) {
    return String(value == null ? "" : value).replace(/\s+/g, " ").trim();
  }

  function mountGlossary(sectionEl, mountOpts) {
    if (!sectionEl || readDataAttr(sectionEl, "glossaryMounted", "data-glossary-mounted") === "true") {
      return null;
    }

    var opts = mountOpts && typeof mountOpts === "object" ? mountOpts : {};
    var lang = readDataAttr(sectionEl, "glossaryLang", "data-glossary-lang") === "es" ? "es" : "en";
    var buttons = [].slice.call(sectionEl.querySelectorAll("[data-glossary-filter]"));
    var entries = [].slice.call(sectionEl.querySelectorAll("[data-glossary-category]"));
    var countEl = sectionEl.querySelector("[data-glossary-count]");
    var emptyEl = sectionEl.querySelector("[data-glossary-empty]");

    if (!buttons.length || !entries.length) {
      return null;
    }

    if (typeof sectionEl.setAttribute === "function") {
      sectionEl.setAttribute("data-glossary-mounted", "true");
    }
    if (sectionEl.dataset) {
      sectionEl.dataset.glossaryMounted = "true";
    }

    var allowedCategories = buildAllowedCategorySet(buttons);
    var labelByCategory = new Map();
    var allBtnIndex = 0;
    for (var b = 0; b < buttons.length; b++) {
      var rawKey = readDataAttr(buttons[b], "glossaryFilter", "data-glossary-filter");
      if (isSafeCategoryKey(rawKey)) {
        var bKey = rawKey.trim().toLowerCase();
        if (bKey === "all") allBtnIndex = b;
        var bLabel = readDataAttr(buttons[b], "glossaryFilterLabel", "data-glossary-filter-label").trim();
        labelByCategory.set(bKey, bLabel || normalizeWhitespace(buttons[b].textContent));
      }
    }

    var entryIds = new Set();
    for (var e = 0; e < entries.length; e++) {
      var rawEid = readDataAttr(entries[e], "glossaryId", "data-glossary-id");
      if (isSafeCategoryKey(rawEid)) {
        entryIds.add(rawEid.trim().toLowerCase());
      }
    }

    var countTemplate = readDataAttr(sectionEl, "countTemplate", "data-count-template") || DEFAULT_TEMPLATES[lang].count;
    var countFilteredTemplate =
      readDataAttr(sectionEl, "countFilteredTemplate", "data-count-filtered-template") || DEFAULT_TEMPLATES[lang].countFiltered;
    var emptyMessage = readDataAttr(sectionEl, "emptyMessage", "data-empty-message") || DEFAULT_TEMPLATES[lang].empty;

    var activeCategory = "all";

    function setRovingTabindex(focusIdx) {
      var targetIdx = focusIdx >= 0 && focusIdx < buttons.length ? focusIdx : 0;
      for (var i = 0; i < buttons.length; i++) {
        buttons[i].setAttribute("tabindex", i === targetIdx ? "0" : "-1");
      }
    }

    function syncButtons() {
      var activeIdx = allBtnIndex;
      for (var i = 0; i < buttons.length; i++) {
        var btn = buttons[i];
        var raw = readDataAttr(btn, "glossaryFilter", "data-glossary-filter");
        var key = isSafeCategoryKey(raw) ? raw.trim().toLowerCase() : "";
        var active = key !== "" && key === activeCategory;
        if (active) activeIdx = i;
        btn.setAttribute("aria-pressed", active ? "true" : "false");
        if (btn.classList) {
          btn.classList.toggle("is-active", active);
        }
      }
      setRovingTabindex(activeIdx);
    }

    function applyFilter(rawCategory) {
      activeCategory = normalizeCategory(rawCategory, allowedCategories);
      syncButtons();

      var visibleCount = 0;
      for (var i = 0; i < entries.length; i++) {
        var entry = entries[i];
        var rawEntryCat = readDataAttr(entry, "glossaryCategory", "data-glossary-category");
        var entryCat = isSafeCategoryKey(rawEntryCat) ? rawEntryCat.trim().toLowerCase() : "";
        var show = activeCategory === "all" || (entryCat !== "" && entryCat === activeCategory);
        entry.hidden = !show;
        if (show) {
          visibleCount += 1;
        }
      }

      if (emptyEl) {
        emptyEl.hidden = visibleCount > 0;
      }

      if (countEl) {
        var catLabel = labelByCategory.has(activeCategory) ? labelByCategory.get(activeCategory) : "";
        var nextText = formatCountText({
          lang: lang,
          visible: visibleCount,
          total: entries.length,
          category: activeCategory,
          categoryLabel: catLabel,
          countTemplate: countTemplate,
          countFilteredTemplate: countFilteredTemplate,
          emptyMessage: emptyMessage
        });
        if (normalizeWhitespace(countEl.textContent) !== nextText) {
          countEl.textContent = nextText;
        }
      }

      return visibleCount;
    }

    function applyUrlFilter(searchStr, hashStr) {
      var parsed = parseUrlFilterCategory(searchStr, hashStr, allowedCategories);
      if (parsed.hasParam) {
        return applyFilter(parsed.category);
      }
      if (parsed.entryAnchorId && entryIds.has(parsed.entryAnchorId) && activeCategory !== "all") {
        return applyFilter("all");
      }
      return entries.filter(function (item) { return !item.hidden; }).length;
    }

    for (var i = 0; i < buttons.length; i++) {
      (function (btn, idx) {
        btn.addEventListener("click", function () {
          applyFilter(readDataAttr(btn, "glossaryFilter", "data-glossary-filter"));
        });

        btn.addEventListener("keydown", function (event) {
          if (!event || event.altKey || event.ctrlKey || event.metaKey) {
            return;
          }
          var key = event.key;
          if (key === "Enter" || key === " " || key === "Spacebar") {
            event.preventDefault();
            applyFilter(readDataAttr(btn, "glossaryFilter", "data-glossary-filter"));
            return;
          }
          if (key === "Escape" && activeCategory !== "all") {
            event.preventDefault();
            applyFilter("all");
            focusSafely(buttons[allBtnIndex]);
            return;
          }
          var nextIdx = computeNextIndex(idx, key, buttons.length);
          if (nextIdx >= 0 && nextIdx !== idx) {
            event.preventDefault();
            setRovingTabindex(nextIdx);
            focusSafely(buttons[nextIdx]);
          }
        });
      })(buttons[i], i);
    }

    if (sectionEl.classList) {
      sectionEl.classList.add("is-enhanced");
    }

    var loc = opts.location || (typeof window !== "undefined" ? window.location : null);
    var initialSearch = loc && typeof loc.search === "string" ? loc.search : "";
    var initialHash = loc && typeof loc.hash === "string" ? loc.hash : "";
    var initialParsed = parseUrlFilterCategory(initialSearch, initialHash, allowedCategories);
    applyFilter(initialParsed.hasParam ? initialParsed.category : "all");

    if (typeof window !== "undefined" && typeof window.addEventListener === "function" && !opts.location) {
      window.addEventListener("hashchange", function () {
        var curHash = window.location && typeof window.location.hash === "string" ? window.location.hash : "";
        applyUrlFilter("", curHash);
      });
    }

    return {
      getActiveCategory: function () {
        return activeCategory;
      },
      setCategory: function (cat) {
        return applyFilter(cat);
      },
      applyUrlFilter: applyUrlFilter,
      getAllowedCategories: function () {
        return Array.from(allowedCategories);
      }
    };
  }

  function mount(rootNode, mountOpts) {
    var scope = rootNode || (typeof document !== "undefined" ? document : null);
    if (!scope || typeof scope.querySelectorAll !== "function") return [];
    var sections = [].slice.call(scope.querySelectorAll("[data-universe-glossary-timeline]"));
    var controllers = [];
    for (var i = 0; i < sections.length; i++) {
      var ctrl = mountGlossary(sections[i], mountOpts);
      if (ctrl) controllers.push(ctrl);
    }
    return controllers;
  }

  return Object.freeze({
    isSafeCategoryKey: isSafeCategoryKey,
    buildAllowedCategorySet: buildAllowedCategorySet,
    normalizeCategory: normalizeCategory,
    parseUrlFilterCategory: parseUrlFilterCategory,
    computeNextIndex: computeNextIndex,
    formatCountText: formatCountText,
    mountGlossary: mountGlossary,
    mount: mount
  });
});
