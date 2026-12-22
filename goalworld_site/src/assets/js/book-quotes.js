/* GoalWorld — XSS-Safe Shareable Canon v7.1 Quote Deep-Links (EN & ES).
   Zero external dependencies, zero cookies, zero browser storage.
   Strictly XSS-safe & prototype-pollution-resistant:
     - Validates ?quote=<id> strictly against a frozen Map allowlist + ^[a-z0-9-]+$
       and an explicit dangerous-key blocklist (__proto__, constructor, prototype, etc.).
     - Unknown, malformed, or hostile inputs always fall back safely to the default
       Canon v7.1 quote without ever reflecting untrusted input into the DOM or URL.
     - Renders all dynamic text exclusively via textContent / safe DOM APIs
       (zero HTML-string sinks or dynamic code execution). */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    if (root) {
      root.GWBookQuotes = api;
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

  var ORIGIN = "https://goalworld.fun";
  var CANON_ANCHOR = "#canon-quotes";
  var DEFAULT_QUOTE_ID = "grief-receipt";
  var QUOTE_ID_RE = /^[a-z0-9-]+$/;
  var SAFE_REF_RE = /^[a-z0-9][a-z0-9_-]{0,47}$/;
  var SAFE_PATHNAME_RE = /^\/(?:[a-z0-9_-]+\/)*[a-z0-9_-]*(?:\.html)?$/i;
  var MAX_ID_LENGTH = 48;
  var MAX_RAW_ID_INPUT = 96;
  var MAX_PATHNAME_LENGTH = 128;
  var MAX_SEARCH_LENGTH = 512;
  var MAX_QUERY_PAIRS = 16;

  var DANGEROUS_KEYS = Object.create(null);
  DANGEROUS_KEYS.__proto__ = true;
  DANGEROUS_KEYS.constructor = true;
  DANGEROUS_KEYS.prototype = true;
  DANGEROUS_KEYS.toString = true;
  DANGEROUS_KEYS.toLocaleString = true;
  DANGEROUS_KEYS.valueOf = true;
  DANGEROUS_KEYS.hasOwnProperty = true;
  DANGEROUS_KEYS.isPrototypeOf = true;
  DANGEROUS_KEYS.propertyIsEnumerable = true;
  DANGEROUS_KEYS.__defineGetter__ = true;
  DANGEROUS_KEYS.__defineSetter__ = true;
  DANGEROUS_KEYS.__lookupGetter__ = true;
  DANGEROUS_KEYS.__lookupSetter__ = true;
  Object.freeze(DANGEROUS_KEYS);

  var PRESET_IDS = Object.freeze([
    "grief-receipt",
    "copper-taste",
    "emma-lockhart",
    "158th-leaf",
    "neo-citania-rain"
  ]);

  /* Verified Canon v7.1 quotes sourced strictly from book.html, es-book.html, and reader.html. */
  var RAW_PRESETS = Object.create(null);
  RAW_PRESETS.en = Object.freeze([
      Object.freeze({
        id: "grief-receipt",
        label: "Grief & Love",
        context: "432 Hz \u2192 528 Hz \u00b7 Protocol 23-R",
        quote: "\u201CGrief wasn\u2019t a system error. Grief was the receipt for love\u2014and a world that deleted the receipt had bankrupted its own soul.\u201D",
        cite: "Mileo Chen \u00b7 Chapter 1: Threshold",
        attribution: "Nico Pez, Fractured Code (The Neural Wars, Book 1 \u00b7 2027)"
      }),
      Object.freeze({
        id: "copper-taste",
        label: "Taste of Copper",
        context: "Neo-Citania, 2148 \u00b7 Awakening",
        quote: "\u201CThe taste of copper was bright, jagged, and entirely his.\u201D",
        cite: "Mileo Chen \u00b7 Chapter 1: Threshold",
        attribution: "Nico Pez, Fractured Code (The Neural Wars, Book 1 \u00b7 2027)"
      }),
      Object.freeze({
        id: "emma-lockhart",
        label: "Emma Lockhart",
        context: "Holding Cell 09-South \u00b7 Protocol 23-R",
        quote: "\u201CIf you cut her out of my head, where does she go? Who keeps her if I don\u2019t?\u201D",
        cite: "Emma Lockhart \u00b7 Chapter 1: Threshold",
        attribution: "Nico Pez, Fractured Code (The Neural Wars, Book 1 \u00b7 2027)"
      }),
      Object.freeze({
        id: "158th-leaf",
        label: "The 158th Leaf",
        context: "Central Station Plaza \u00b7 Copper Anomaly",
        quote: "\u201CA single rogue leaf had uncurled near the lower fork of the third tree from the turnstile\u2014smaller than the others, its serrated edge twisted toward the afternoon sun, burned a defiant copper-gold at the tip while the rest of the canopy remained regulation green.\u201D",
        cite: "The 158th Leaf \u00b7 Chapter 1: Threshold",
        attribution: "Nico Pez, Fractured Code (The Neural Wars, Book 1 \u00b7 2027)"
      }),
      Object.freeze({
        id: "neo-citania-rain",
        label: "Neo-Citania, 2148",
        context: "Floor 74 \u00b7 432 Hz Compliance Grid",
        quote: "\u201CThe rain fell against the seventy-fourth-floor bay window with military discipline: identical, spherical droplets tracing parallel furrows separated by seven exact millimeters of reinforced glass.\u201D",
        cite: "Neo-Citania, 2148 \u00b7 Chapter 1: Threshold",
        attribution: "Nico Pez, Fractured Code (The Neural Wars, Book 1 \u00b7 2027)"
      })
    ]);
  RAW_PRESETS.es = Object.freeze([
      Object.freeze({
        id: "grief-receipt",
        label: "Duelo y amor",
        context: "432 Hz \u2192 528 Hz \u00b7 Protocolo 23-R",
        quote: "\u00ABEl duelo no era un error del sistema. El duelo era el recibo del amor \u2014y un mundo que borraba el recibo hab\u00eda llevado a la quiebra a su propia alma.\u00BB",
        cite: "Mileo Chen \u00b7 Cap\u00edtulo 1: Umbral",
        attribution: "Nico Pez, C\u00f3digo Fracturado (Las Guerras Neuronales, Libro 1 \u00b7 2027)"
      }),
      Object.freeze({
        id: "copper-taste",
        label: "Sabor a cobre",
        context: "Neo-Citania, 2148 \u00b7 Despertar",
        quote: "\u00ABEl sabor a cobre era vivo, cortante y enteramente suyo.\u00BB",
        cite: "Mileo Chen \u00b7 Cap\u00edtulo 1: Umbral",
        attribution: "Nico Pez, C\u00f3digo Fracturado (Las Guerras Neuronales, Libro 1 \u00b7 2027)"
      }),
      Object.freeze({
        id: "emma-lockhart",
        label: "Emma Lockhart",
        context: "Celda 09-Sur \u00b7 Protocolo 23-R",
        quote: "\u00ABSi la sacan de mi cabeza, \u00bfad\u00f3nde va? \u00bfQui\u00e9n la guarda si yo no la guardo?\u00BB",
        cite: "Emma Lockhart \u00b7 Cap\u00edtulo 1: Umbral",
        attribution: "Nico Pez, C\u00f3digo Fracturado (Las Guerras Neuronales, Libro 1 \u00b7 2027)"
      }),
      Object.freeze({
        id: "158th-leaf",
        label: "La 158.\u00aa hoja",
        context: "Plaza de la Estaci\u00f3n Central \u00b7 Anomal\u00eda de cobre",
        quote: "\u00ABCada roble de la plaza sosten\u00eda exactamente ciento cincuenta y siete hojas, hasta que una imposible 158.\u00aa hoja de cobre quebr\u00f3 el algoritmo.\u00BB",
        cite: "La 158.\u00aa hoja \u00b7 Cap\u00edtulo 1: Umbral",
        attribution: "Nico Pez, C\u00f3digo Fracturado (Las Guerras Neuronales, Libro 1 \u00b7 2027)"
      }),
      Object.freeze({
        id: "neo-citania-rain",
        label: "Neo-Citania, 2148",
        context: "Piso 74 \u00b7 Red de Cumplimiento 432 Hz",
        quote: "\u00ABEn Neo-Citania, a\u00f1o 2148, la lluvia ca\u00eda en surcos de siete mil\u00edmetros y ocho millones de mentes ard\u00edan sin parpadeo bajo El V\u00ednculo.\u00BB",
        cite: "Neo-Citania, 2148 \u00b7 C\u00f3digo Fracturado",
        attribution: "Nico Pez, C\u00f3digo Fracturado (Las Guerras Neuronales, Libro 1 \u00b7 2027)"
      })
    ]);
  Object.freeze(RAW_PRESETS);

  var UI_COPY = Object.create(null);
  UI_COPY.en = Object.freeze({
    copyLinkIdle: "Copy quote link",
    copyLinkDone: "Link copied",
    copyTextIdle: "Copy quote text",
    copyTextDone: "Quote copied",
    selectedStatus: "Selected Canon v7.1 quote: {label}.",
    deepLinkedStatus: "Loaded shared Canon v7.1 quote: {label}.",
    linkCopiedStatus: "Copied canonical share link for {label}.",
    textCopiedStatus: "Copied Canon v7.1 quote ({label}) to clipboard.",
    copyFailedStatus: "Could not access clipboard. Copy the canonical link shown below manually."
  });
  UI_COPY.es = Object.freeze({
    copyLinkIdle: "Copiar enlace de cita",
    copyLinkDone: "Enlace copiado",
    copyTextIdle: "Copiar texto de cita",
    copyTextDone: "Cita copiada",
    selectedStatus: "Cita del Canon v7.1 seleccionada: {label}.",
    deepLinkedStatus: "Cita compartida del Canon v7.1 cargada: {label}.",
    linkCopiedStatus: "Enlace can\u00f3nico de cita copiado para {label}.",
    textCopiedStatus: "Cita del Canon v7.1 ({label}) copiada al portapapeles.",
    copyFailedStatus: "No se pudo acceder al portapapeles. Copia manualmente el enlace can\u00f3nico mostrado abajo."
  });
  Object.freeze(UI_COPY);

  function buildPresetMap(list) {
    var map = new Map();
    for (var i = 0; i < list.length; i++) {
      map.set(list[i].id, list[i]);
    }
    return map;
  }

  var PRESET_MAPS = Object.create(null);
  PRESET_MAPS.en = buildPresetMap(RAW_PRESETS.en);
  PRESET_MAPS.es = buildPresetMap(RAW_PRESETS.es);
  Object.freeze(PRESET_MAPS);

  function safeString(value) {
    return typeof value === "string" ? value : "";
  }

  function normalizeLang(rawLang) {
    if (typeof rawLang !== "string") return "en";
    var cleaned = rawLang.trim().toLowerCase();
    return /^es(?:$|[-_](?:[a-z]{2}|[0-9]{3}))$/.test(cleaned) ? "es" : "en";
  }

  function isSafeIdKey(value) {
    return (
      typeof value === "string" &&
      value.length > 0 &&
      value.length <= MAX_ID_LENGTH &&
      !DANGEROUS_KEYS[value] &&
      QUOTE_ID_RE.test(value)
    );
  }

  function validateQuoteId(rawValue, lang, allowedSet) {
    if (typeof rawValue !== "string" || rawValue.length === 0 || rawValue.length > MAX_RAW_ID_INPUT) return null;
    var cleaned = rawValue.trim().toLowerCase();
    if (!isSafeIdKey(cleaned)) return null;
    var safeLang = normalizeLang(lang);
    var map = PRESET_MAPS[safeLang];
    if (!map || !map.has(cleaned)) return null;
    if (allowedSet && typeof allowedSet.has === "function" && !allowedSet.has(cleaned)) {
      return null;
    }
    return cleaned;
  }

  function resolveQuoteId(rawValue, lang, allowedSet) {
    var valid = validateQuoteId(rawValue, lang, allowedSet);
    if (valid) return valid;
    if (allowedSet && typeof allowedSet.has === "function" && !allowedSet.has(DEFAULT_QUOTE_ID)) {
      for (var i = 0; i < PRESET_IDS.length; i++) {
        var candidate = PRESET_IDS[i];
        if (allowedSet.has(candidate) && validateQuoteId(candidate, lang)) {
          return candidate;
        }
      }
    }
    return DEFAULT_QUOTE_ID;
  }

  function getPresets(lang) {
    var safeLang = normalizeLang(lang);
    return RAW_PRESETS[safeLang].slice();
  }

  function getPreset(rawId, lang, allowedSet) {
    var safeLang = normalizeLang(lang);
    var resolvedId = resolveQuoteId(rawId, safeLang, allowedSet);
    return PRESET_MAPS[safeLang].get(resolvedId) || PRESET_MAPS[safeLang].get(DEFAULT_QUOTE_ID);
  }

  function extractRawQueryParam(searchStr, paramName) {
    if (typeof searchStr !== "string" || !searchStr) {
      return { present: false, value: "" };
    }
    var trimmed = searchStr.charAt(0) === "?" ? searchStr.slice(1) : searchStr;
    var hashIdx = trimmed.indexOf("#");
    if (hashIdx >= 0) {
      trimmed = trimmed.slice(0, hashIdx);
    }
    if (!trimmed) return { present: false, value: "" };
    if (trimmed.length > MAX_SEARCH_LENGTH) {
      trimmed = trimmed.slice(0, MAX_SEARCH_LENGTH);
    }
    var pairs = trimmed.split("&");
    var limit = pairs.length < MAX_QUERY_PAIRS ? pairs.length : MAX_QUERY_PAIRS;
    for (var i = 0; i < limit; i++) {
      var pair = pairs[i];
      if (!pair) continue;
      var eq = pair.indexOf("=");
      var rawKey = eq >= 0 ? pair.slice(0, eq) : pair;
      var rawVal = eq >= 0 ? pair.slice(eq + 1) : "";
      var key = "";
      try {
        key = decodeURIComponent(rawKey.replace(/\+/g, " ")).trim().toLowerCase();
      } catch (_) {
        continue;
      }
      if (key === paramName) {
        var val = "";
        try {
          val = decodeURIComponent(rawVal.replace(/\+/g, " "));
        } catch (_) {
          return { present: true, value: "" };
        }
        return { present: true, value: val };
      }
    }
    return { present: false, value: "" };
  }

  function parseQuoteParamFromSearch(searchStr, lang, allowedSet) {
    var safeLang = normalizeLang(lang);
    var extracted = extractRawQueryParam(searchStr, "quote");
    if (!extracted.present) {
      return {
        hasParam: false,
        valid: false,
        quoteId: resolveQuoteId(DEFAULT_QUOTE_ID, safeLang, allowedSet)
      };
    }
    var validated = validateQuoteId(extracted.value, safeLang, allowedSet);
    if (validated) {
      return {
        hasParam: true,
        valid: true,
        quoteId: validated
      };
    }
    return {
      hasParam: true,
      valid: false,
      quoteId: resolveQuoteId(DEFAULT_QUOTE_ID, safeLang, allowedSet)
    };
  }

  function buildCanonicalShareUrl(rawId, lang) {
    var safeLang = normalizeLang(lang);
    var validId = resolveQuoteId(rawId, safeLang);
    var path = safeLang === "es" ? "/es/book.html" : "/book.html";
    return ORIGIN + path + "?quote=" + validId + CANON_ANCHOR;
  }

  function buildCopyableQuoteText(rawId, lang) {
    var safeLang = normalizeLang(lang);
    var preset = getPreset(rawId, safeLang);
    var shareUrl = buildCanonicalShareUrl(preset.id, safeLang);
    return preset.quote + " \u2014 " + preset.attribution + " \u00b7 " + shareUrl;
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

  function parseQuoteParamFromHash(hashStr, lang, allowedSet) {
    var safeLang = normalizeLang(lang);
    var fallbackId = resolveQuoteId(DEFAULT_QUOTE_ID, safeLang, allowedSet);
    if (typeof hashStr !== "string" || !hashStr) {
      return { hasParam: false, valid: false, quoteId: fallbackId };
    }
    var trimmed = hashStr.charAt(0) === "#" ? hashStr.slice(1) : hashStr;
    if (!trimmed) {
      return { hasParam: false, valid: false, quoteId: fallbackId };
    }
    if (trimmed.length > MAX_SEARCH_LENGTH) {
      trimmed = trimmed.slice(0, MAX_SEARCH_LENGTH);
    }
    var lower = trimmed.toLowerCase();
    var rawCandidate = null;
    if (lower.indexOf("quote-") === 0) {
      rawCandidate = trimmed.slice(6);
    } else if (lower.indexOf("quote=") === 0) {
      rawCandidate = trimmed.slice(6);
    } else {
      return { hasParam: false, valid: false, quoteId: fallbackId };
    }
    var decoded = "";
    try {
      decoded = decodeURIComponent(rawCandidate.replace(/\+/g, " "));
    } catch (_) {
      return { hasParam: true, valid: false, quoteId: fallbackId };
    }
    var validated = validateQuoteId(decoded, safeLang, allowedSet);
    if (validated) {
      return { hasParam: true, valid: true, quoteId: validated };
    }
    return { hasParam: true, valid: false, quoteId: fallbackId };
  }

  function parseQuoteFromLocation(searchStr, hashStr, lang, allowedSet) {
    var searchParsed = parseQuoteParamFromSearch(searchStr, lang, allowedSet);
    if (searchParsed.hasParam) {
      return searchParsed;
    }
    return parseQuoteParamFromHash(hashStr, lang, allowedSet);
  }

  function sanitizePathname(rawPathname, lang) {
    var safeLang = normalizeLang(lang);
    var fallback = safeLang === "es" ? "/es/book.html" : "/book.html";
    if (typeof rawPathname !== "string" || !rawPathname || rawPathname.length > MAX_PATHNAME_LENGTH) {
      return fallback;
    }
    if (
      rawPathname.indexOf("..") >= 0 ||
      rawPathname.indexOf("//") >= 0 ||
      rawPathname.indexOf("\\") >= 0 ||
      !SAFE_PATHNAME_RE.test(rawPathname)
    ) {
      return fallback;
    }
    return rawPathname;
  }

  function formatStatusMessage(template, label) {
    var safeLabel = safeString(label);
    return safeString(template).replace(/\{label\}/g, function () {
      return safeLabel;
    });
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

  function fallbackCopyText(text) {
    return new Promise(function (resolve, reject) {
      if (typeof document === "undefined" || !document.body || typeof document.createElement !== "function") {
        reject(new Error("clipboard unavailable"));
        return;
      }
      var prevFocus = document.activeElement;
      var ta = document.createElement("textarea");
      ta.value = safeString(text);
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
      var ok = false;
      var err = null;
      document.body.appendChild(ta);
      try {
        focusSafely(ta);
        if (typeof ta.select === "function") ta.select();
        if (typeof ta.setSelectionRange === "function") {
          try {
            ta.setSelectionRange(0, ta.value.length);
          } catch (_) {
            // ignore if unsupported
          }
        }
        ok = typeof document.execCommand === "function" && document.execCommand("copy");
      } catch (e) {
        err = e;
      } finally {
        if (ta.parentNode) ta.parentNode.removeChild(ta);
        focusSafely(prevFocus);
      }
      if (err) reject(err);
      else if (ok) resolve();
      else reject(new Error("copy failed"));
    });
  }

  function copyTextToClipboard(text, customClipboard) {
    var payload = safeString(text);
    var clip = customClipboard || (typeof navigator !== "undefined" ? navigator.clipboard : null);
    if (clip && typeof clip.writeText === "function") {
      try {
        return Promise.resolve(clip.writeText(payload)).catch(function () {
          return fallbackCopyText(payload);
        });
      } catch (_) {
        return fallbackCopyText(payload);
      }
    }
    return fallbackCopyText(payload);
  }

  function syncBrowserHistory(quoteId, locationObj, historyObj, lang) {
    if (!locationObj || !historyObj || typeof historyObj.replaceState !== "function") return;
    var proto = typeof locationObj.protocol === "string" ? locationObj.protocol : "";
    if (proto !== "http:" && proto !== "https:") return;
    var safeLang = normalizeLang(lang);
    var validQuoteId = validateQuoteId(quoteId, safeLang);
    if (!validQuoteId) return;
    var pathname = sanitizePathname(locationObj.pathname, safeLang);
    var refParam = extractRawQueryParam(typeof locationObj.search === "string" ? locationObj.search : "", "ref");
    var cleanRef = refParam.present ? refParam.value.trim().toLowerCase() : "";
    var isSafeRef = cleanRef.length > 0 && !DANGEROUS_KEYS[cleanRef] && SAFE_REF_RE.test(cleanRef);
    var query = isSafeRef
      ? "?ref=" + cleanRef + "&quote=" + validQuoteId
      : "?quote=" + validQuoteId;
    try {
      historyObj.replaceState(null, "", pathname + query + CANON_ANCHOR);
    } catch (_) {
      // graceful no-op in restricted history environments
    }
  }

  function mountWidget(sectionEl, mountOpts) {
    if (!sectionEl || sectionEl.getAttribute("data-quotes-mounted") === "true") {
      return null;
    }
    sectionEl.setAttribute("data-quotes-mounted", "true");

    var opts = mountOpts && typeof mountOpts === "object" ? mountOpts : {};
    var docLang = typeof document !== "undefined" && document.documentElement ? document.documentElement.lang : "en";
    var lang = normalizeLang(sectionEl.getAttribute("data-quotes-lang") || docLang || "en");
    var copy = UI_COPY[lang];

    var selectButtons = [].slice.call(sectionEl.querySelectorAll("[data-quote-select]"));
    var textEl = sectionEl.querySelector("[data-quote-text]");
    var citeEl = sectionEl.querySelector("[data-quote-cite]");
    var contextEl = sectionEl.querySelector("[data-quote-context]");
    var urlPreviewEl = sectionEl.querySelector("[data-quote-url-preview]");
    var copyLinkBtn = sectionEl.querySelector("[data-quote-copy-link]");
    var copyTextBtn = sectionEl.querySelector("[data-quote-copy-text]");
    var statusEl = sectionEl.querySelector("[data-quote-status]");

    var allowedSet = new Set();
    for (var i = 0; i < selectButtons.length; i++) {
      var btnId = validateQuoteId(selectButtons[i].getAttribute("data-quote-select") || "", lang);
      if (btnId) allowedSet.add(btnId);
    }
    if (!allowedSet.size) {
      for (var p = 0; p < PRESET_IDS.length; p++) {
        allowedSet.add(PRESET_IDS[p]);
      }
    }

    var activeId = resolveQuoteId(DEFAULT_QUOTE_ID, lang, allowedSet);
    var statusRaf = 0;
    var linkResetTimer = 0;
    var textResetTimer = 0;

    function announceStatus(message) {
      if (!statusEl) return;
      var msg = safeString(message);
      if (opts.syncAnnouncements || typeof window === "undefined" || typeof window.requestAnimationFrame !== "function") {
        statusEl.textContent = msg;
        return;
      }
      if (statusRaf && typeof window.cancelAnimationFrame === "function") {
        window.cancelAnimationFrame(statusRaf);
      }
      statusEl.textContent = "";
      statusRaf = window.requestAnimationFrame(function () {
        statusRaf = 0;
        statusEl.textContent = msg;
      });
    }

    function resetCopyButtonVisual(btn, labelSelector, idleText, presetLabel) {
      if (!btn) return;
      btn.removeAttribute("data-copied");
      var lbl = typeof btn.querySelector === "function" ? btn.querySelector(labelSelector) : null;
      if (lbl) lbl.textContent = idleText;
      else btn.textContent = idleText;
      btn.setAttribute("aria-label", idleText + ": " + presetLabel);
    }

    function clearPendingCopyFeedback(presetLabel) {
      var clearFn = typeof clearTimeout === "function" ? clearTimeout : null;
      if (linkResetTimer && clearFn) {
        clearFn(linkResetTimer);
        linkResetTimer = 0;
      }
      if (textResetTimer && clearFn) {
        clearFn(textResetTimer);
        textResetTimer = 0;
      }
      resetCopyButtonVisual(copyLinkBtn, "[data-copy-link-label]", copy.copyLinkIdle, presetLabel);
      resetCopyButtonVisual(copyTextBtn, "[data-copy-text-label]", copy.copyTextIdle, presetLabel);
    }

    function setGroupRovingTabindex(focusIdx) {
      if (!selectButtons.length) return;
      var targetIdx = focusIdx >= 0 && focusIdx < selectButtons.length ? focusIdx : 0;
      for (var j = 0; j < selectButtons.length; j++) {
        selectButtons[j].setAttribute("tabindex", j === targetIdx ? "0" : "-1");
      }
    }

    function renderActiveQuote(rawId, renderOpts) {
      var rOpts = renderOpts && typeof renderOpts === "object" ? renderOpts : {};
      var preset = getPreset(rawId, lang, allowedSet);
      activeId = preset.id;

      var shareUrl = buildCanonicalShareUrl(activeId, lang);
      sectionEl.setAttribute("data-active-quote", activeId);

      if (textEl) textEl.textContent = preset.quote;
      if (citeEl) citeEl.textContent = preset.cite;
      if (contextEl) contextEl.textContent = preset.context;
      if (urlPreviewEl) urlPreviewEl.textContent = shareUrl;
      clearPendingCopyFeedback(preset.label);

      var activeIdx = 0;
      for (var k = 0; k < selectButtons.length; k++) {
        var btn = selectButtons[k];
        var btnKey = (btn.getAttribute("data-quote-select") || "").trim().toLowerCase();
        var isSelected = btnKey === activeId;
        if (isSelected) activeIdx = k;
        btn.setAttribute("aria-pressed", isSelected ? "true" : "false");
        if (btn.classList) {
          btn.classList.toggle("is-active", isSelected);
        }
      }
      setGroupRovingTabindex(activeIdx);

      if (rOpts.updateHistory) {
        var loc = opts.location || (typeof window !== "undefined" ? window.location : null);
        var hist = opts.history || (typeof window !== "undefined" ? window.history : null);
        syncBrowserHistory(activeId, loc, hist, lang);
      }

      if (rOpts.announce === "deep-link") {
        announceStatus(formatStatusMessage(copy.deepLinkedStatus, preset.label));
      } else if (rOpts.announce === "select") {
        announceStatus(formatStatusMessage(copy.selectedStatus, preset.label));
      }

      return preset;
    }

    function flashButtonState(btn, labelSelector, doneText, idleText, kind, presetLabel) {
      if (!btn) return;
      btn.setAttribute("data-copied", "true");
      var lbl = typeof btn.querySelector === "function" ? btn.querySelector(labelSelector) : null;
      if (lbl) lbl.textContent = doneText;
      else btn.textContent = doneText;
      btn.setAttribute("aria-label", doneText + ": " + presetLabel);

      var clearFn = typeof clearTimeout === "function" ? clearTimeout : null;
      var setFn = typeof setTimeout === "function" ? setTimeout : null;
      if (kind === "link" && linkResetTimer && clearFn) clearFn(linkResetTimer);
      if (kind === "text" && textResetTimer && clearFn) clearFn(textResetTimer);

      if (setFn) {
        var timerId = setFn(function () {
          if (kind === "link") linkResetTimer = 0;
          else textResetTimer = 0;
          var currentPreset = getPreset(activeId, lang, allowedSet);
          resetCopyButtonVisual(btn, labelSelector, idleText, currentPreset.label);
        }, 2000);
        if (kind === "link") linkResetTimer = timerId;
        else textResetTimer = timerId;
      }
    }

    for (var b = 0; b < selectButtons.length; b++) {
      (function (btn, idx) {
        btn.addEventListener("click", function () {
          var nextId = btn.getAttribute("data-quote-select") || "";
          renderActiveQuote(nextId, { updateHistory: true, announce: "select" });
        });

        btn.addEventListener("keydown", function (event) {
          if (!event || event.altKey || event.ctrlKey || event.metaKey) return;
          var key = event.key;
          if (key === "Enter" || key === " " || key === "Spacebar") {
            event.preventDefault();
            renderActiveQuote(btn.getAttribute("data-quote-select") || "", { updateHistory: true, announce: "select" });
            return;
          }
          var nextIdx = computeNextIndex(idx, key, selectButtons.length);
          if (nextIdx >= 0 && nextIdx !== idx) {
            event.preventDefault();
            setGroupRovingTabindex(nextIdx);
            focusSafely(selectButtons[nextIdx]);
          }
        });
      })(selectButtons[b], b);
    }

    if (copyLinkBtn) {
      copyLinkBtn.addEventListener("click", function () {
        var preset = getPreset(activeId, lang, allowedSet);
        var shareUrl = buildCanonicalShareUrl(preset.id, lang);
        copyTextToClipboard(shareUrl, opts.clipboard)
          .then(function () {
            flashButtonState(copyLinkBtn, "[data-copy-link-label]", copy.copyLinkDone, copy.copyLinkIdle, "link", preset.label);
            announceStatus(formatStatusMessage(copy.linkCopiedStatus, preset.label));
          })
          .catch(function () {
            announceStatus(copy.copyFailedStatus);
          });
      });
    }

    if (copyTextBtn) {
      copyTextBtn.addEventListener("click", function () {
        var preset = getPreset(activeId, lang, allowedSet);
        var payload = buildCopyableQuoteText(preset.id, lang);
        copyTextToClipboard(payload, opts.clipboard)
          .then(function () {
            flashButtonState(copyTextBtn, "[data-copy-text-label]", copy.copyTextDone, copy.copyTextIdle, "text", preset.label);
            announceStatus(formatStatusMessage(copy.textCopiedStatus, preset.label));
          })
          .catch(function () {
            announceStatus(copy.copyFailedStatus);
          });
      });
    }

    var locInit = opts.location || (typeof window !== "undefined" ? window.location : null);
    var initialSearch = locInit && typeof locInit.search === "string" ? locInit.search : "";
    var initialHash = locInit && typeof locInit.hash === "string" ? locInit.hash : "";
    var parsed = parseQuoteFromLocation(initialSearch, initialHash, lang, allowedSet);

    if (sectionEl.classList) {
      sectionEl.classList.add("is-enhanced");
    }

    renderActiveQuote(parsed.quoteId, {
      updateHistory: false,
      announce: parsed.hasParam && parsed.valid ? "deep-link" : null
    });

    if (typeof window !== "undefined" && typeof window.addEventListener === "function" && !opts.location) {
      window.addEventListener("popstate", function () {
        var currentSearch = window.location && typeof window.location.search === "string" ? window.location.search : "";
        var currentHash = window.location && typeof window.location.hash === "string" ? window.location.hash : "";
        var updated = parseQuoteFromLocation(currentSearch, currentHash, lang, allowedSet);
        renderActiveQuote(updated.quoteId, {
          updateHistory: false,
          announce: updated.hasParam && updated.valid ? "deep-link" : null
        });
      });

      window.addEventListener("hashchange", function () {
        var currentHash = window.location && typeof window.location.hash === "string" ? window.location.hash : "";
        var hashParsed = parseQuoteParamFromHash(currentHash, lang, allowedSet);
        if (!hashParsed.hasParam) return;
        renderActiveQuote(hashParsed.quoteId, {
          updateHistory: false,
          announce: hashParsed.valid ? "deep-link" : null
        });
      });
    }

    return {
      getLang: function () {
        return lang;
      },
      getActiveQuoteId: function () {
        return activeId;
      },
      getActivePreset: function () {
        return getPreset(activeId, lang, allowedSet);
      },
      getShareUrl: function () {
        return buildCanonicalShareUrl(activeId, lang);
      },
      selectQuote: function (nextId, selectOpts) {
        return renderActiveQuote(nextId, selectOpts || { updateHistory: false, announce: "select" });
      },
      applySearch: function (searchStr, hashStr) {
        var reparsed = parseQuoteFromLocation(searchStr, hashStr || "", lang, allowedSet);
        return renderActiveQuote(reparsed.quoteId, {
          updateHistory: false,
          announce: reparsed.hasParam && reparsed.valid ? "deep-link" : null
        });
      }
    };
  }

  function mount(rootNode, mountOpts) {
    var scope = rootNode || (typeof document !== "undefined" ? document : null);
    if (!scope || typeof scope.querySelectorAll !== "function") return [];
    var sections = [].slice.call(scope.querySelectorAll("[data-canon-quotes]"));
    var controllers = [];
    for (var i = 0; i < sections.length; i++) {
      var ctrl = mountWidget(sections[i], mountOpts);
      if (ctrl) controllers.push(ctrl);
    }
    return controllers;
  }

  return {
    ORIGIN: ORIGIN,
    CANON_ANCHOR: CANON_ANCHOR,
    DEFAULT_QUOTE_ID: DEFAULT_QUOTE_ID,
    PRESET_IDS: PRESET_IDS,
    QUOTE_ID_RE: QUOTE_ID_RE,
    normalizeLang: normalizeLang,
    validateQuoteId: validateQuoteId,
    resolveQuoteId: resolveQuoteId,
    getPresets: getPresets,
    getPreset: getPreset,
    parseQuoteParamFromSearch: parseQuoteParamFromSearch,
    parseQuoteParamFromHash: parseQuoteParamFromHash,
    parseQuoteFromLocation: parseQuoteFromLocation,
    sanitizePathname: sanitizePathname,
    buildCanonicalShareUrl: buildCanonicalShareUrl,
    buildCopyableQuoteText: buildCopyableQuoteText,
    computeNextIndex: computeNextIndex,
    copyTextToClipboard: copyTextToClipboard,
    mountWidget: mountWidget,
    mount: mount
  };
});
