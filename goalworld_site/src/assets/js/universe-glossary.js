/* GoalWorld — Bilingual EN/ES Canon v7.1 Universe Glossary Filter (/universe & /es/universe).
   Zero external dependencies. Strictly XSS-safe: uses textContent, dataset, and safe DOM
   properties only (zero HTML injection or dynamic code execution).
   Progressive enhancement: all glossary terms and timeline milestones render visibly in
   static HTML without JavaScript; this script adds accessible category filtering, roving
   tabindex keyboard navigation, and polite aria-live result counts. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.GWUniverseGlossary = api;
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

  var FORBIDDEN_KEYS = new Set(["__proto__", "constructor", "prototype"]);
  var SAFE_KEY_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;

  var DEFAULT_TEMPLATES = Object.freeze({
    en: Object.freeze({
      count: "Showing {visible} of {total} Canon v7.1 glossary terms",
      countFiltered: "Showing {visible} of {total} Canon v7.1 glossary terms ({category})",
      empty: "No Canon v7.1 glossary terms match this category."
    }),
    es: Object.freeze({
      count: "Mostrando {visible} de {total} t\u00e9rminos del glosario Canon v7.1",
      countFiltered: "Mostrando {visible} de {total} t\u00e9rminos del glosario Canon v7.1 ({category})",
      empty: "Ning\u00fan t\u00e9rmino del glosario Canon v7.1 coincide con esta categor\u00eda."
    })
  });

  function hasOwn(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
  }

  function isSafeCategoryKey(value) {
    if (typeof value !== "string") return false;
    var cleaned = value.trim().toLowerCase();
    return cleaned.length > 0 && SAFE_KEY_RE.test(cleaned) && !FORBIDDEN_KEYS.has(cleaned);
  }

  function readDataAttr(el, datasetProp, attrName) {
    if (!el) return "";
    if (el.dataset && hasOwn(el.dataset, datasetProp) && typeof el.dataset[datasetProp] === "string") {
      return el.dataset[datasetProp];
    }
    if (typeof el.getAttribute === "function") {
      var raw = el.getAttribute(attrName);
      return typeof raw === "string" ? raw : "";
    }
    return "";
  }

  function buildAllowedCategorySet(buttons) {
    var allowed = new Set();
    allowed.add("all");
    if (!buttons || !buttons.length) return allowed;
    for (var i = 0; i < buttons.length; i++) {
      var raw = readDataAttr(buttons[i], "glossaryFilter", "data-glossary-filter").trim().toLowerCase();
      if (isSafeCategoryKey(raw)) {
        allowed.add(raw);
      }
    }
    return allowed;
  }

  function normalizeCategory(value, allowedSet) {
    if (typeof value !== "string") return "all";
    var cleaned = value.trim().toLowerCase();
    if (!isSafeCategoryKey(cleaned)) return "all";
    if (allowedSet && typeof allowedSet.has === "function") {
      return allowedSet.has(cleaned) ? cleaned : "all";
    }
    return cleaned;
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
    var activeCategory = (opts && opts.category) || "all";
    var categoryLabel = (opts && typeof opts.categoryLabel === "string") ? opts.categoryLabel.trim() : "";

    if (visible === 0) {
      var emptyMsg = (opts && opts.emptyMessage) || fallback.empty;
      return emptyMsg;
    }

    var tpl = activeCategory !== "all" && categoryLabel
      ? ((opts && opts.countFilteredTemplate) || fallback.countFiltered)
      : ((opts && opts.countTemplate) || fallback.count);

    var rendered = String(tpl)
      .replace(/\{visible\}/g, String(visible))
      .replace(/\{total\}/g, String(total))
      .replace(/\{category\}/g, categoryLabel);

    return /\.$/.test(rendered) ? rendered : rendered + ".";
  }

  function focusSafely(el) {
    if (!el || typeof el.focus !== "function") return;
    try {
      el.focus({ preventScroll: true });
    } catch (_) {
      el.focus();
    }
  }

  function normalizeWhitespace(value) {
    return String(value == null ? "" : value).replace(/\s+/g, " ").trim();
  }

  function mountGlossary(sectionEl) {
    if (!sectionEl || readDataAttr(sectionEl, "glossaryMounted", "data-glossary-mounted") === "true") {
      return null;
    }
    if (sectionEl.dataset) {
      sectionEl.dataset.glossaryMounted = "true";
    } else if (typeof sectionEl.setAttribute === "function") {
      sectionEl.setAttribute("data-glossary-mounted", "true");
    }

    var lang = readDataAttr(sectionEl, "glossaryLang", "data-glossary-lang") === "es" ? "es" : "en";
    var buttons = [].slice.call(sectionEl.querySelectorAll("[data-glossary-filter]"));
    var entries = [].slice.call(sectionEl.querySelectorAll("[data-glossary-category]"));
    var countEl = sectionEl.querySelector("[data-glossary-count]");
    var emptyEl = sectionEl.querySelector("[data-glossary-empty]");

    if (!buttons.length || !entries.length) {
      return null;
    }

    var allowedCategories = buildAllowedCategorySet(buttons);
    var labelByCategory = Object.create(null);
    for (var b = 0; b < buttons.length; b++) {
      var bKey = readDataAttr(buttons[b], "glossaryFilter", "data-glossary-filter").trim().toLowerCase();
      if (isSafeCategoryKey(bKey)) {
        var bLabel = readDataAttr(buttons[b], "glossaryFilterLabel", "data-glossary-filter-label").trim();
        labelByCategory[bKey] = bLabel || normalizeWhitespace(buttons[b].textContent);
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
      var activeIdx = 0;
      for (var i = 0; i < buttons.length; i++) {
        var btn = buttons[i];
        var key = readDataAttr(btn, "glossaryFilter", "data-glossary-filter").trim().toLowerCase();
        var active = key === activeCategory;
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
        var entryCat = readDataAttr(entry, "glossaryCategory", "data-glossary-category").trim().toLowerCase();
        var show = activeCategory === "all" || (isSafeCategoryKey(entryCat) && entryCat === activeCategory);
        entry.hidden = !show;
        if (show) {
          visibleCount += 1;
        }
      }

      if (emptyEl) {
        emptyEl.hidden = visibleCount > 0;
      }

      if (countEl) {
        var catLabel = hasOwn(labelByCategory, activeCategory) ? labelByCategory[activeCategory] : "";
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
    applyFilter("all");

    return {
      getActiveCategory: function () {
        return activeCategory;
      },
      setCategory: function (cat) {
        return applyFilter(cat);
      },
      getAllowedCategories: function () {
        return Array.from(allowedCategories);
      }
    };
  }

  function mount(rootNode) {
    var scope = rootNode || (typeof document !== "undefined" ? document : null);
    if (!scope || typeof scope.querySelectorAll !== "function") return [];
    var sections = [].slice.call(scope.querySelectorAll("[data-universe-glossary-timeline]"));
    var controllers = [];
    for (var i = 0; i < sections.length; i++) {
      var ctrl = mountGlossary(sections[i]);
      if (ctrl) controllers.push(ctrl);
    }
    return controllers;
  }

  return {
    isSafeCategoryKey: isSafeCategoryKey,
    buildAllowedCategorySet: buildAllowedCategorySet,
    normalizeCategory: normalizeCategory,
    computeNextIndex: computeNextIndex,
    formatCountText: formatCountText,
    mountGlossary: mountGlossary,
    mount: mount
  };
});
