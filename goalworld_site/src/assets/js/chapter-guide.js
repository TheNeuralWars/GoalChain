/* GoalWorld — Bilingual EN/ES Spoiler-Free 15-Chapter + Epilogue Companion Index (/book & /es/book).
   Zero external dependencies. Cookie-free, zero network calls, strictly XSS-safe, and
   prototype-pollution-resistant:
     - Progressive enhancement only: all 15 chapters + epilogue render visibly in static HTML
       without JavaScript.
     - Reading bookmarks persist exclusively in browser localStorage wrapped in try/catch,
       validated against the strict 16-entry canonical allowlist Set (ch-01..ch-15 + epilogue)
       with explicit prototype-pollution key rejection and graceful fallback under disabled
       localStorage (SecurityError), QuotaExceededError, corrupted/wrong-type/oversized payloads.
     - Optional URL query/hash act filter & chapter anchor hydration strictly validated against
       allowlists, falling back safely to showing all 16 entries on invalid/unknown inputs.
     - Uses textContent, dataset, getAttribute/setAttribute, Map, Set, and Object.create(null)
       only — zero HTML string sinks, zero dynamic code execution. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    if (root) {
      root.GWChapterGuide = api;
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

  var STORAGE_KEY = "gw_fc_v71_chapter_bookmarks";
  var MAX_STORAGE_BYTES = 2048;
  var MAX_STORED_ITEMS = 64;
  var MAX_RAW_KEY_LENGTH = 64;
  var MAX_URL_LENGTH = 512;
  var MAX_URL_PAIRS = 16;
  var URL_ACT_PARAM_KEYS = new Set(["act", "chapter-act", "chapter-filter"]);

  var CANONICAL_CHAPTER_LIST = Object.freeze([
    "ch-01",
    "ch-02",
    "ch-03",
    "ch-04",
    "ch-05",
    "ch-06",
    "ch-07",
    "ch-08",
    "ch-09",
    "ch-10",
    "ch-11",
    "ch-12",
    "ch-13",
    "ch-14",
    "ch-15",
    "epilogue"
  ]);
  var CANONICAL_CHAPTER_SET = new Set(CANONICAL_CHAPTER_LIST);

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
  var SAFE_SLUG_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;

  var DEFAULT_COPY = Object.create(null);
  DEFAULT_COPY.en = Object.freeze({
    count: "Showing {visible} of {total} Canon v7.1 entries \u00b7 {bookmarked} bookmarked locally (cookie-free)",
    countFiltered: "Showing {visible} of {total} Canon v7.1 entries ({act}) \u00b7 {bookmarked} bookmarked locally",
    countBookmarked: "Showing {visible} of {total} bookmarked entries ({act}) \u00b7 {bookmarked} saved locally",
    empty: "No entries match the current act filter and bookmark view.",
    cleared: "Cleared all local reading bookmarks.",
    bookmarksOnlyLabel: "Bookmarked only",
    bookmarkAdd: "Bookmark",
    bookmarkSaved: "Bookmarked",
    bookmarkAriaAdd: "Bookmark {label}: {title}",
    bookmarkAriaRemove: "Remove bookmark for {label}: {title}",
    allActLabel: "All 16"
  });
  DEFAULT_COPY.es = Object.freeze({
    count: "Mostrando {visible} de {total} entradas del Canon v7.1 \u00b7 {bookmarked} guardadas en local (sin cookies)",
    countFiltered: "Mostrando {visible} de {total} entradas del Canon v7.1 ({act}) \u00b7 {bookmarked} guardadas en local",
    countBookmarked: "Mostrando {visible} de {total} entradas guardadas ({act}) \u00b7 {bookmarked} en local",
    empty: "Ninguna entrada coincide con el filtro de acto y vista de guardados actual.",
    cleared: "Se borraron todos los marcadores locales de lectura.",
    bookmarksOnlyLabel: "Solo guardados",
    bookmarkAdd: "Guardar",
    bookmarkSaved: "Guardado",
    bookmarkAriaAdd: "Guardar {label}: {title}",
    bookmarkAriaRemove: "Quitar marcador de {label}: {title}",
    allActLabel: "Los 16"
  });
  Object.freeze(DEFAULT_COPY);

  function hasOwn(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
  }

  function isSafeKey(value) {
    if (typeof value !== "string" || value.length === 0 || value.length > MAX_RAW_KEY_LENGTH) {
      return false;
    }
    var trimmed = value.trim();
    if (!trimmed || FORBIDDEN_KEYS.has(trimmed)) {
      return false;
    }
    var lowered = trimmed.toLowerCase();
    return lowered.length > 0 && SAFE_SLUG_RE.test(lowered) && !FORBIDDEN_KEYS.has(lowered);
  }

  function isCanonicalChapterId(value) {
    if (!isSafeKey(value)) return false;
    var lowered = value.trim().toLowerCase();
    return CANONICAL_CHAPTER_SET.has(lowered);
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

  function normalizeWhitespace(value) {
    if (typeof value !== "string") return "";
    return value.replace(/\s+/g, " ").trim();
  }

  function extractActParamFromKv(rawSegment, isQueryString) {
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
      if (!URL_ACT_PARAM_KEYS.has(key)) continue;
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

  function parseUrlActFilter(searchStr, hashStr, allowedSet) {
    var result = {
      hasParam: false,
      valid: false,
      act: "all",
      chapterAnchorId: ""
    };

    var cleanSearch = typeof searchStr === "string" ? searchStr.replace(/^\?/, "") : "";
    var qHashIdx = cleanSearch.indexOf("#");
    if (qHashIdx >= 0) {
      cleanSearch = cleanSearch.slice(0, qHashIdx);
    }
    if (cleanSearch) {
      var fromSearch = extractActParamFromKv(cleanSearch, true);
      if (fromSearch.hasParam) {
        result.hasParam = true;
        var searchValid = isSafeKey(fromSearch.rawValue) &&
          (!allowedSet || typeof allowedSet.has !== "function" || allowedSet.has(fromSearch.rawValue.trim().toLowerCase()));
        result.valid = searchValid;
        result.act = normalizeAct(fromSearch.rawValue, allowedSet);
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
      var fromHash = extractActParamFromKv(hashKv, hashQIdx >= 0);
      if (fromHash.hasParam) {
        result.hasParam = true;
        var hashValid = isSafeKey(fromHash.rawValue) &&
          (!allowedSet || typeof allowedSet.has !== "function" || allowedSet.has(fromHash.rawValue.trim().toLowerCase()));
        result.valid = hashValid;
        result.act = normalizeAct(fromHash.rawValue, allowedSet);
      } else if (cleanHash.toLowerCase().indexOf("companion-") === 0 && cleanHash.indexOf("=") === -1) {
        var anchorSlug = cleanHash.slice(10);
        if (isCanonicalChapterId(anchorSlug)) {
          result.chapterAnchorId = anchorSlug.trim().toLowerCase();
        }
      }
    }

    return result;
  }

  function buildAllowedActSet(buttons) {
    var allowed = new Set();
    allowed.add("all");
    if (!buttons || !buttons.length) return allowed;
    for (var i = 0; i < buttons.length; i++) {
      var raw = readDataAttr(buttons[i], "chapterAct", "data-chapter-act");
      if (isSafeKey(raw)) {
        allowed.add(raw.trim().toLowerCase());
      }
    }
    return allowed;
  }

  function normalizeAct(value, allowedSet) {
    if (!isSafeKey(value)) return "all";
    var cleaned = value.trim().toLowerCase();
    if (allowedSet && typeof allowedSet.has === "function") {
      return allowedSet.has(cleaned) ? cleaned : "all";
    }
    return cleaned;
  }

  function orderCanonicalIds(idIterable) {
    var picked = new Set();
    if (idIterable && typeof idIterable.forEach === "function") {
      idIterable.forEach(function (item) {
        if (isCanonicalChapterId(item)) {
          picked.add(item.trim().toLowerCase());
        }
      });
    } else if (Array.isArray(idIterable)) {
      for (var i = 0; i < idIterable.length; i++) {
        if (isCanonicalChapterId(idIterable[i])) {
          picked.add(idIterable[i].trim().toLowerCase());
        }
      }
    }
    var ordered = [];
    for (var j = 0; j < CANONICAL_CHAPTER_LIST.length; j++) {
      if (picked.has(CANONICAL_CHAPTER_LIST[j])) {
        ordered.push(CANONICAL_CHAPTER_LIST[j]);
      }
    }
    return ordered;
  }

  function parseStoredBookmarks(rawJson) {
    var result = new Set();
    if (typeof rawJson !== "string" || rawJson.length === 0 || rawJson.length > MAX_STORAGE_BYTES || !rawJson.trim()) {
      return result;
    }
    var parsed;
    try {
      parsed = JSON.parse(rawJson, function (key, value) {
        if (key && (FORBIDDEN_KEYS.has(key) || FORBIDDEN_KEYS.has(String(key).toLowerCase()))) {
          return undefined;
        }
        return value;
      });
    } catch (_) {
      return result;
    }
    if (!Array.isArray(parsed)) {
      return result;
    }
    var limit = parsed.length < MAX_STORED_ITEMS ? parsed.length : MAX_STORED_ITEMS;
    for (var i = 0; i < limit; i++) {
      var candidate = parsed[i];
      if (isCanonicalChapterId(candidate)) {
        result.add(candidate.trim().toLowerCase());
      }
    }
    return new Set(orderCanonicalIds(result));
  }

  function getBrowserStorage(overrideStorage) {
    if (overrideStorage !== undefined) {
      return overrideStorage;
    }
    try {
      if (typeof window !== "undefined" && window.localStorage) {
        return window.localStorage;
      }
    } catch (_) {
      return null;
    }
    return null;
  }

  function readBookmarksFromStorageSafe(storage) {
    if (!storage) {
      return { ok: false, bookmarks: new Set() };
    }
    try {
      if (typeof storage.getItem !== "function") {
        return { ok: false, bookmarks: new Set() };
      }
      var raw = storage.getItem(STORAGE_KEY);
      return { ok: true, bookmarks: parseStoredBookmarks(raw) };
    } catch (_) {
      return { ok: false, bookmarks: new Set() };
    }
  }

  function readBookmarksFromStorage(storage) {
    return readBookmarksFromStorageSafe(storage).bookmarks;
  }

  function writeBookmarksToStorage(storage, bookmarkSet) {
    if (!storage) return false;
    var ordered = orderCanonicalIds(bookmarkSet);
    try {
      if (ordered.length === 0) {
        if (typeof storage.removeItem === "function") {
          try {
            storage.removeItem(STORAGE_KEY);
            return true;
          } catch (_) {
            // Fall back to overwriting with empty array if removeItem is blocked
          }
        }
        if (typeof storage.setItem === "function") {
          storage.setItem(STORAGE_KEY, "[]");
          return true;
        }
        return false;
      }
      if (typeof storage.setItem === "function") {
        storage.setItem(STORAGE_KEY, JSON.stringify(ordered));
        return true;
      }
    } catch (_) {
      return false;
    }
    return false;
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

  function formatStatusText(opts) {
    var lang = opts && opts.lang === "es" ? "es" : "en";
    var fallback = DEFAULT_COPY[lang];
    var visible = Number.isFinite(opts && opts.visible) ? Math.max(0, Math.floor(opts.visible)) : 0;
    var total = Number.isFinite(opts && opts.total) ? Math.max(0, Math.floor(opts.total)) : 0;
    var bookmarked = Number.isFinite(opts && opts.bookmarked) ? Math.max(0, Math.floor(opts.bookmarked)) : 0;
    var activeAct = isSafeKey(opts && opts.act) ? opts.act.trim().toLowerCase() : "all";
    var actLabel = (opts && typeof opts.actLabel === "string" && opts.actLabel.trim())
      ? opts.actLabel.trim()
      : fallback.allActLabel;
    var bookmarkedOnly = Boolean(opts && opts.bookmarkedOnly);

    var tpl;
    if (bookmarkedOnly) {
      tpl = (opts && typeof opts.countBookmarkedTemplate === "string" && opts.countBookmarkedTemplate.trim())
        ? opts.countBookmarkedTemplate.trim()
        : fallback.countBookmarked;
    } else if (activeAct !== "all") {
      tpl = (opts && typeof opts.countFilteredTemplate === "string" && opts.countFilteredTemplate.trim())
        ? opts.countFilteredTemplate.trim()
        : fallback.countFiltered;
    } else {
      tpl = (opts && typeof opts.countTemplate === "string" && opts.countTemplate.trim())
        ? opts.countTemplate.trim()
        : fallback.count;
    }

    var rendered = String(tpl)
      .replace(/\{visible\}/g, function () { return String(visible); })
      .replace(/\{total\}/g, function () { return String(total); })
      .replace(/\{bookmarked\}/g, function () { return String(bookmarked); })
      .replace(/\{act\}/g, function () { return actLabel; });

    return /\.$/.test(rendered) ? rendered : rendered + ".";
  }

  function formatBookmarkAria(template, label, title) {
    var safeTpl = typeof template === "string" ? template : "";
    var safeLabel = typeof label === "string" ? label : "";
    var safeTitle = typeof title === "string" ? title : "";
    return safeTpl
      .replace(/\{label\}/g, function () { return safeLabel; })
      .replace(/\{title\}/g, function () { return safeTitle; });
  }

  function focusSafely(el) {
    if (!el || typeof el.focus !== "function") return;
    try {
      el.focus({ preventScroll: true });
    } catch (_) {
      try {
        el.focus();
      } catch (__) {
        // ignore focus failures on detached nodes
      }
    }
  }

  function mountChapterGuide(sectionEl, mountOpts) {
    if (!sectionEl || readDataAttr(sectionEl, "chapterMounted", "data-chapter-mounted") === "true") {
      return null;
    }

    var opts = mountOpts && typeof mountOpts === "object" ? mountOpts : {};
    var lang = readDataAttr(sectionEl, "chapterLang", "data-chapter-lang") === "es" ? "es" : "en";
    var copy = DEFAULT_COPY[lang];

    var actButtons = [].slice.call(sectionEl.querySelectorAll("[data-chapter-act]")).filter(function (el) {
      return !el.tagName || String(el.tagName).toUpperCase() === "BUTTON";
    });
    var cards = [].slice.call(sectionEl.querySelectorAll("[data-chapter-id]"));
    var bookmarkButtons = [].slice.call(sectionEl.querySelectorAll("[data-chapter-bookmark]"));
    var bookmarkedOnlyBtn = sectionEl.querySelector("[data-chapter-bookmarked-only]");
    var bookmarkCountPill = sectionEl.querySelector("[data-chapter-bookmark-count]");
    var clearBtn = sectionEl.querySelector("[data-chapter-clear-bookmarks]");
    var statusEl = sectionEl.querySelector("[data-chapter-status]");
    var emptyEl = sectionEl.querySelector("[data-chapter-empty]");

    if (!actButtons.length || !cards.length) {
      return null;
    }

    if (typeof sectionEl.setAttribute === "function") {
      sectionEl.setAttribute("data-chapter-mounted", "true");
    }
    if (sectionEl.dataset) {
      sectionEl.dataset.chapterMounted = "true";
    }

    var storage = getBrowserStorage(opts.storage);
    var allowedActs = buildAllowedActSet(actButtons);
    var labelByAct = new Map();
    var allBtnIndex = 0;

    for (var b = 0; b < actButtons.length; b++) {
      var rawAct = readDataAttr(actButtons[b], "chapterAct", "data-chapter-act");
      if (isSafeKey(rawAct)) {
        var actKey = rawAct.trim().toLowerCase();
        if (actKey === "all") allBtnIndex = b;
        var actLbl = readDataAttr(actButtons[b], "chapterActLabel", "data-chapter-act-label").trim();
        labelByAct.set(actKey, actLbl || normalizeWhitespace(actButtons[b].textContent));
      }
    }

    var cardById = new Map();
    for (var c = 0; c < cards.length; c++) {
      var rawCid = readDataAttr(cards[c], "chapterId", "data-chapter-id");
      if (isCanonicalChapterId(rawCid)) {
        cardById.set(rawCid.trim().toLowerCase(), cards[c]);
      }
    }

    var countTemplate = readDataAttr(sectionEl, "countTemplate", "data-count-template") || copy.count;
    var countFilteredTemplate = readDataAttr(sectionEl, "countFilteredTemplate", "data-count-filtered-template") || copy.countFiltered;
    var countBookmarkedTemplate = readDataAttr(sectionEl, "countBookmarkedTemplate", "data-count-bookmarked-template") || copy.countBookmarked;
    var clearedMessage = readDataAttr(sectionEl, "clearedMessage", "data-cleared-message") || copy.cleared;
    var bookmarksOnlyLabel =
      (bookmarkedOnlyBtn && readDataAttr(bookmarkedOnlyBtn, "bookmarksOnlyLabel", "data-bookmarks-only-label")) ||
      copy.bookmarksOnlyLabel;
    var bookmarkAddLabel = readDataAttr(sectionEl, "bookmarkAddLabel", "data-bookmark-add-label") || copy.bookmarkAdd;
    var bookmarkSavedLabel = readDataAttr(sectionEl, "bookmarkSavedLabel", "data-bookmark-saved-label") || copy.bookmarkSaved;
    var bookmarkAriaAdd = readDataAttr(sectionEl, "bookmarkAriaAdd", "data-bookmark-aria-add") || copy.bookmarkAriaAdd;
    var bookmarkAriaRemove = readDataAttr(sectionEl, "bookmarkAriaRemove", "data-bookmark-aria-remove") || copy.bookmarkAriaRemove;

    var activeAct = "all";
    var bookmarkedOnly = false;
    var bookmarks = readBookmarksFromStorage(storage);

    function setRovingTabindex(focusIdx) {
      var targetIdx = focusIdx >= 0 && focusIdx < actButtons.length ? focusIdx : 0;
      for (var i = 0; i < actButtons.length; i++) {
        actButtons[i].setAttribute("tabindex", i === targetIdx ? "0" : "-1");
      }
    }

    function syncActButtons() {
      var activeIdx = allBtnIndex;
      for (var i = 0; i < actButtons.length; i++) {
        var btn = actButtons[i];
        var raw = readDataAttr(btn, "chapterAct", "data-chapter-act");
        var key = isSafeKey(raw) ? raw.trim().toLowerCase() : "";
        var active = key !== "" && key === activeAct;
        if (active) activeIdx = i;
        btn.setAttribute("aria-pressed", active ? "true" : "false");
        if (btn.classList) {
          btn.classList.toggle("is-active", active);
        }
      }
      setRovingTabindex(activeIdx);
    }

    function syncBookmarkButtons() {
      for (var i = 0; i < bookmarkButtons.length; i++) {
        var btn = bookmarkButtons[i];
        var rawId = readDataAttr(btn, "chapterBookmark", "data-chapter-bookmark");
        if (!isCanonicalChapterId(rawId)) continue;
        var cid = rawId.trim().toLowerCase();
        var saved = bookmarks.has(cid);
        btn.setAttribute("aria-pressed", saved ? "true" : "false");
        if (btn.classList) {
          btn.classList.toggle("is-bookmarked", saved);
        }
        var itemLabel = readDataAttr(btn, "chapterLabel", "data-chapter-label") || cid;
        var itemTitle = readDataAttr(btn, "chapterTitle", "data-chapter-title") || "";
        btn.setAttribute(
          "aria-label",
          formatBookmarkAria(saved ? bookmarkAriaRemove : bookmarkAriaAdd, itemLabel, itemTitle)
        );
        var labelSpan = typeof btn.querySelector === "function" ? btn.querySelector("[data-bookmark-btn-label]") : null;
        if (labelSpan) {
          labelSpan.textContent = saved ? bookmarkSavedLabel : bookmarkAddLabel;
        }
        var iconSpan = typeof btn.querySelector === "function" ? btn.querySelector(".chapter-bookmark-icon") : null;
        if (iconSpan) {
          iconSpan.textContent = saved ? "\u2605" : "\u2606";
        }
        var card = cardById.get(cid);
        if (card && card.classList) {
          card.classList.toggle("is-bookmarked", saved);
        }
      }

      if (bookmarkedOnlyBtn) {
        bookmarkedOnlyBtn.setAttribute("aria-pressed", bookmarkedOnly ? "true" : "false");
        bookmarkedOnlyBtn.setAttribute("aria-label", bookmarksOnlyLabel + " (" + String(bookmarks.size) + ")");
        if (bookmarkedOnlyBtn.classList) {
          bookmarkedOnlyBtn.classList.toggle("is-active", bookmarkedOnly);
        }
      }
      if (bookmarkCountPill) {
        bookmarkCountPill.textContent = String(bookmarks.size);
      }
      if (clearBtn) {
        clearBtn.disabled = bookmarks.size === 0;
        if (typeof clearBtn.setAttribute === "function" && typeof clearBtn.removeAttribute === "function") {
          if (bookmarks.size === 0) {
            clearBtn.setAttribute("disabled", "");
          } else {
            clearBtn.removeAttribute("disabled");
          }
        }
      }
    }

    function render(customPrefix) {
      syncActButtons();
      syncBookmarkButtons();

      var visibleCount = 0;
      for (var i = 0; i < cards.length; i++) {
        var card = cards[i];
        var rawCid = readDataAttr(card, "chapterId", "data-chapter-id");
        var cid = isCanonicalChapterId(rawCid) ? rawCid.trim().toLowerCase() : "";
        var rawCardAct = readDataAttr(card, "chapterAct", "data-chapter-act");
        var cardAct = isSafeKey(rawCardAct) ? rawCardAct.trim().toLowerCase() : "";

        var actMatch = activeAct === "all" || (cardAct !== "" && cardAct === activeAct);
        var bookmarkMatch = !bookmarkedOnly || (cid !== "" && bookmarks.has(cid));
        var show = actMatch && bookmarkMatch;
        card.hidden = !show;
        if (show) {
          visibleCount += 1;
        }
      }

      if (emptyEl) {
        emptyEl.hidden = visibleCount > 0;
      }

      if (statusEl) {
        var actLabel = labelByAct.has(activeAct) ? labelByAct.get(activeAct) : copy.allActLabel;
        var summaryText = formatStatusText({
          lang: lang,
          visible: visibleCount,
          total: cards.length,
          bookmarked: bookmarks.size,
          act: activeAct,
          actLabel: actLabel,
          bookmarkedOnly: bookmarkedOnly,
          countTemplate: countTemplate,
          countFilteredTemplate: countFilteredTemplate,
          countBookmarkedTemplate: countBookmarkedTemplate
        });
        var finalText = customPrefix ? customPrefix + " " + summaryText : summaryText;
        if (normalizeWhitespace(statusEl.textContent) !== finalText) {
          statusEl.textContent = finalText;
        }
      }

      return visibleCount;
    }

    function setAct(rawAct) {
      activeAct = normalizeAct(rawAct, allowedActs);
      return render("");
    }

    function toggleBookmark(rawId) {
      if (!isCanonicalChapterId(rawId)) return false;
      var cid = rawId.trim().toLowerCase();
      var added = false;
      if (bookmarks.has(cid)) {
        bookmarks.delete(cid);
      } else {
        bookmarks.add(cid);
        added = true;
      }
      bookmarks = new Set(orderCanonicalIds(bookmarks));
      writeBookmarksToStorage(storage, bookmarks);
      render("");
      return added;
    }

    function setBookmarkedOnly(nextVal) {
      bookmarkedOnly = Boolean(nextVal);
      return render("");
    }

    function applyUrlFilter(searchStr, hashStr) {
      var parsed = parseUrlActFilter(searchStr, hashStr, allowedActs);
      if (parsed.hasParam) {
        activeAct = parsed.act;
        if (parsed.chapterAnchorId && cardById.has(parsed.chapterAnchorId)) {
          var anchorCard = cardById.get(parsed.chapterAnchorId);
          var anchorActRaw = readDataAttr(anchorCard, "chapterAct", "data-chapter-act");
          var anchorAct = isSafeKey(anchorActRaw) ? anchorActRaw.trim().toLowerCase() : "";
          if (activeAct !== "all" && anchorAct !== activeAct) {
            activeAct = "all";
          }
          if (bookmarkedOnly && !bookmarks.has(parsed.chapterAnchorId)) {
            bookmarkedOnly = false;
          }
        }
        return render("");
      }
      if (parsed.chapterAnchorId && cardById.has(parsed.chapterAnchorId)) {
        var cardForAnchor = cardById.get(parsed.chapterAnchorId);
        var cardActRaw = readDataAttr(cardForAnchor, "chapterAct", "data-chapter-act");
        var cardAct = isSafeKey(cardActRaw) ? cardActRaw.trim().toLowerCase() : "";
        var needsActReset = activeAct !== "all" && cardAct !== activeAct;
        var needsBmReset = bookmarkedOnly && !bookmarks.has(parsed.chapterAnchorId);
        if (needsActReset || needsBmReset) {
          if (needsActReset) activeAct = "all";
          if (needsBmReset) bookmarkedOnly = false;
          return render("");
        }
      }
      return cards.filter(function (item) { return !item.hidden; }).length;
    }

    function clearBookmarks() {
      var hadAny = bookmarks.size > 0;
      bookmarks = new Set();
      bookmarkedOnly = false;
      writeBookmarksToStorage(storage, bookmarks);
      return render(hadAny ? clearedMessage : "");
    }

    for (var i = 0; i < actButtons.length; i++) {
      (function (btn, idx) {
        btn.addEventListener("click", function () {
          setAct(readDataAttr(btn, "chapterAct", "data-chapter-act"));
        });
        btn.addEventListener("keydown", function (event) {
          if (!event || event.altKey || event.ctrlKey || event.metaKey) {
            return;
          }
          var key = event.key;
          if (key === "Enter" || key === " " || key === "Spacebar") {
            event.preventDefault();
            setAct(readDataAttr(btn, "chapterAct", "data-chapter-act"));
            return;
          }
          if (key === "Escape" && (activeAct !== "all" || bookmarkedOnly)) {
            event.preventDefault();
            bookmarkedOnly = false;
            setAct("all");
            focusSafely(actButtons[allBtnIndex]);
            return;
          }
          var nextIdx = computeNextIndex(idx, key, actButtons.length);
          if (nextIdx >= 0 && nextIdx !== idx) {
            event.preventDefault();
            setRovingTabindex(nextIdx);
            focusSafely(actButtons[nextIdx]);
          }
        });
      })(actButtons[i], i);
    }

    for (var j = 0; j < bookmarkButtons.length; j++) {
      (function (btn) {
        btn.addEventListener("click", function () {
          toggleBookmark(readDataAttr(btn, "chapterBookmark", "data-chapter-bookmark"));
        });
      })(bookmarkButtons[j]);
    }

    if (bookmarkedOnlyBtn) {
      bookmarkedOnlyBtn.addEventListener("click", function () {
        setBookmarkedOnly(!bookmarkedOnly);
      });
      bookmarkedOnlyBtn.addEventListener("keydown", function (event) {
        if (!event || event.altKey || event.ctrlKey || event.metaKey) {
          return;
        }
        if (event.key === "Escape" && (activeAct !== "all" || bookmarkedOnly)) {
          event.preventDefault();
          bookmarkedOnly = false;
          setAct("all");
          focusSafely(actButtons[allBtnIndex]);
        }
      });
    }

    if (clearBtn) {
      clearBtn.addEventListener("click", function () {
        clearBookmarks();
        if (clearBtn.disabled) {
          focusSafely(bookmarkedOnlyBtn || actButtons[allBtnIndex]);
        }
      });
    }

    if (storage && typeof window !== "undefined" && typeof window.addEventListener === "function" && opts.storage === undefined) {
      window.addEventListener("storage", function (ev) {
        if (!ev || ev.key === null || ev.key === STORAGE_KEY) {
          var refreshed = readBookmarksFromStorageSafe(storage);
          if (refreshed.ok) {
            bookmarks = refreshed.bookmarks;
            render("");
          }
        }
      });
    }

    if (sectionEl.classList) {
      sectionEl.classList.add("is-enhanced");
    }

    var loc = opts.location || (typeof window !== "undefined" ? window.location : null);
    var initialSearch = loc && typeof loc.search === "string" ? loc.search : "";
    var initialHash = loc && typeof loc.hash === "string" ? loc.hash : "";
    var initialParsed = parseUrlActFilter(initialSearch, initialHash, allowedActs);
    activeAct = initialParsed.hasParam ? initialParsed.act : "all";
    if (initialParsed.chapterAnchorId && cardById.has(initialParsed.chapterAnchorId)) {
      var initAnchorCard = cardById.get(initialParsed.chapterAnchorId);
      var initAnchorActRaw = readDataAttr(initAnchorCard, "chapterAct", "data-chapter-act");
      var initAnchorAct = isSafeKey(initAnchorActRaw) ? initAnchorActRaw.trim().toLowerCase() : "";
      if (activeAct !== "all" && initAnchorAct !== activeAct) {
        activeAct = "all";
      }
    }

    render("");

    if (typeof window !== "undefined" && typeof window.addEventListener === "function" && !opts.location) {
      window.addEventListener("hashchange", function () {
        var curHash = window.location && typeof window.location.hash === "string" ? window.location.hash : "";
        applyUrlFilter("", curHash);
      });
    }

    return {
      getActiveAct: function () { return activeAct; },
      setAct: setAct,
      applyUrlFilter: applyUrlFilter,
      isBookmarkedOnly: function () { return bookmarkedOnly; },
      setBookmarkedOnly: setBookmarkedOnly,
      getBookmarks: function () { return orderCanonicalIds(bookmarks); },
      toggleBookmark: toggleBookmark,
      clearBookmarks: clearBookmarks,
      getAllowedActs: function () { return Array.from(allowedActs); }
    };
  }

  function mount(rootNode, mountOpts) {
    var scope = rootNode || (typeof document !== "undefined" ? document : null);
    if (!scope || typeof scope.querySelectorAll !== "function") return [];
    var sections = [].slice.call(scope.querySelectorAll("[data-chapter-companion]"));
    var controllers = [];
    for (var i = 0; i < sections.length; i++) {
      var ctrl = mountChapterGuide(sections[i], mountOpts);
      if (ctrl) controllers.push(ctrl);
    }
    return controllers;
  }

  return Object.freeze({
    STORAGE_KEY: STORAGE_KEY,
    CANONICAL_CHAPTER_IDS: CANONICAL_CHAPTER_LIST,
    isSafeKey: isSafeKey,
    isCanonicalChapterId: isCanonicalChapterId,
    buildAllowedActSet: buildAllowedActSet,
    normalizeAct: normalizeAct,
    parseUrlActFilter: parseUrlActFilter,
    parseStoredBookmarks: parseStoredBookmarks,
    computeNextIndex: computeNextIndex,
    formatStatusText: formatStatusText,
    formatBookmarkAria: formatBookmarkAria,
    mountChapterGuide: mountChapterGuide,
    mount: mount
  });
});
