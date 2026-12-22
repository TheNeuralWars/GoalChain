/* GoalWorld — Interactive Neural Wars Universe Timeline, Lore Atlas & Connection Map.
   Zero external dependencies. Dual environment:
     - Node (module.exports) for build-time prerendering in build.mjs (zero CLS, SEO-complete)
     - Browser (window.GWUniverseAtlas) for instant hydration, filtering, search, spoiler toggle & SVG graph */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.GWUniverseAtlas = api;
    if (typeof document !== "undefined") {
      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", function () { api.mount(); });
      } else {
        api.mount();
      }
    }
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var CATEGORY_META = {
    all: { label: "All", badge: "All" },
    event: { label: "Key Events", badge: "Key Event" },
    character: { label: "Characters", badge: "Character" },
    location: { label: "Locations", badge: "Location" },
    tech: { label: "Tech & Neural Grid", badge: "Tech & Grid" }
  };

  var NODE_KIND_LABELS = {
    character: "Character",
    antagonist: "System Antagonist",
    location: "Location",
    cosmic: "Cosmic Substrate"
  };

  var EDGE_EMPHASIS_ALLOWED = {
    bond: true,
    conflict: true,
    path: true,
    alliance: true,
    science: true,
    cosmic: true
  };

  var HEX_COLOR_RE = /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/;
  var ASSET_URL_RE = /^\/assets\/[A-Za-z0-9._\/-]+$/;
  var VIEWBOX_RE = /^\s*-?\d+(?:\.\d+)?(?:\s+-?\d+(?:\.\d+)?){3}\s*$/;

  function esc(str) {
    return String(str == null ? "" : str).replace(/[&<>"']/g, function (c) {
      return {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
      }[c];
    });
  }

  function safeColor(val, fallback) {
    var fb = typeof fallback === "string" && HEX_COLOR_RE.test(fallback) ? fallback : "#e5a93c";
    if (typeof val !== "string") return fb;
    var trimmed = val.trim();
    return HEX_COLOR_RE.test(trimmed) ? trimmed : fb;
  }

  function safeAssetUrl(val) {
    if (typeof val !== "string") return "";
    var trimmed = val.trim();
    if (!ASSET_URL_RE.test(trimmed)) return "";
    if (trimmed.indexOf("..") !== -1 || trimmed.indexOf("//") !== -1) return "";
    return trimmed;
  }

  function safeNum(val, fallback) {
    var n = typeof val === "number" ? val : Number(val);
    return Number.isFinite(n) ? n : (typeof fallback === "number" ? fallback : 0);
  }

  function safeViewBox(val) {
    if (typeof val !== "string") return "0 0 960 540";
    var trimmed = val.trim();
    return VIEWBOX_RE.test(trimmed) ? trimmed : "0 0 960 540";
  }

  function safeToken(val, allowedMap, fallback) {
    if (typeof val === "string" && Object.prototype.hasOwnProperty.call(allowedMap, val)) {
      return val;
    }
    return fallback;
  }

  function safeSlug(val) {
    return String(val == null ? "" : val).replace(/[^A-Za-z0-9_-]/g, "");
  }

  function prefersReducedMotion() {
    return typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function scrollBehavior() {
    return prefersReducedMotion() ? "auto" : "smooth";
  }

  function findByDataAttr(container, attr, value) {
    if (!container || typeof container.querySelectorAll !== "function") return null;
    var els = container.querySelectorAll("[" + attr + "]");
    for (var i = 0; i < els.length; i++) {
      if (els[i].getAttribute(attr) === value) return els[i];
    }
    return null;
  }

  function focusSafely(el) {
    if (!el || typeof el.focus !== "function") return;
    try { el.focus({ preventScroll: true }); } catch (_) { el.focus(); }
  }

  function byId(list) {
    var map = Object.create(null);
    (list || []).forEach(function (item) {
      if (item && item.id) map[item.id] = item;
    });
    return map;
  }

  function getConnectedEdges(edges, nodeId) {
    return (edges || []).filter(function (e) {
      return e.from === nodeId || e.to === nodeId;
    });
  }

  function getNeighborSet(edges, nodeId) {
    var set = Object.create(null);
    set[nodeId] = true;
    getConnectedEdges(edges, nodeId).forEach(function (e) {
      set[e.from] = true;
      set[e.to] = true;
    });
    return set;
  }

  function filterEntries(entries, state) {
    var era = (state && state.era) || "all";
    var category = (state && state.category) || "all";
    var query = ((state && state.query) || "").trim().toLowerCase();
    var terms = query ? query.split(/\s+/).filter(Boolean) : [];

    return (entries || []).filter(function (item) {
      if (era !== "all" && item.era !== era) return false;
      if (category !== "all" && item.category !== category) return false;
      if (!terms.length) return true;
      var haystack = [
        item.title,
        item.subtitle,
        item.date,
        item.preview,
        item.deepLore,
        item.canonId,
        item.category,
        (item.facts || []).join(" ")
      ].join(" ").toLowerCase();
      for (var i = 0; i < terms.length; i++) {
        if (haystack.indexOf(terms[i]) === -1) return false;
      }
      return true;
    });
  }

  function renderSwatchesHtml(hexList) {
    if (!hexList || !hexList.length) return "";
    return '<div class="canon-swatches" aria-label="Locked visual canon color palette">' +
      hexList.map(function (hex) {
        var color = safeColor(hex, "#e5a93c");
        return '<span class="canon-swatch"><span class="canon-swatch-dot" style="background:' + color + '" aria-hidden="true"></span><code>' + esc(color) + "</code></span>";
      }).join("") +
      "</div>";
  }

  function curvePath(a, b, idx) {
    var ax = safeNum(a && a.x, 0);
    var ay = safeNum(a && a.y, 0);
    var bx = safeNum(b && b.x, 0);
    var by = safeNum(b && b.y, 0);
    var mx = (ax + bx) / 2;
    var my = (ay + by) / 2;
    var dx = bx - ax;
    var dy = by - ay;
    var len = Math.sqrt(dx * dx + dy * dy) || 1;
    var bend = (idx % 2 === 0 ? 1 : -1) * Math.min(28, len * 0.11);
    var cx = mx + (-dy / len) * bend;
    var cy = my + (dx / len) * bend;
    return "M " + ax + " " + ay + " Q " + cx.toFixed(1) + " " + cy.toFixed(1) + " " + bx + " " + by;
  }

  function renderMapSvg(data, selectedId) {
    var map = (data && data.map) || { viewBox: "0 0 960 540", nodes: [], edges: [] };
    var nodes = Array.isArray(map.nodes) ? map.nodes : [];
    var edges = Array.isArray(map.edges) ? map.edges : [];
    var nodeMap = byId(nodes);
    var activeId = nodeMap[selectedId] ? selectedId : (nodes[0] ? nodes[0].id : "");
    var connected = getNeighborSet(edges, activeId);
    var viewBox = safeViewBox(map.viewBox);

    var svg = [];
    svg.push('<svg class="atlas-map-svg" viewBox="' + viewBox + '" role="group" aria-label="Interactive Neural Wars Universe Connection Map showing canonical relationships between characters, factions, locations, and cosmic architecture">');
    svg.push('<title>The Neural Wars Universe Connection Map</title>');
    svg.push('<desc>Interactive graph of verified Canon v7.1 characters, locations, system antagonist, and cosmic substrate. Use Arrow, Home, or End keys to navigate nodes.</desc>');
    svg.push("<defs>");
    svg.push('<radialGradient id="atlas-bg-glow" cx="46%" cy="50%" r="58%">');
    svg.push('<stop offset="0%" stop-color="#3F00FF" stop-opacity="0.16" />');
    svg.push('<stop offset="52%" stop-color="#e5a93c" stop-opacity="0.06" />');
    svg.push('<stop offset="100%" stop-color="#0a0b0e" stop-opacity="0" />');
    svg.push("</radialGradient>");
    svg.push('<filter id="atlas-node-glow" x="-40%" y="-40%" width="180%" height="180%">');
    svg.push('<feGaussianBlur stdDeviation="4" result="blur" />');
    svg.push('<feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>');
    svg.push("</filter>");
    svg.push("</defs>");

    // Atmospheric background rings & depth strata
    svg.push('<g class="atlas-map-grid" aria-hidden="true">');
    svg.push('<rect x="0" y="0" width="960" height="540" fill="url(#atlas-bg-glow)" />');
    svg.push('<circle cx="480" cy="270" r="145" fill="none" stroke="rgba(255,255,255,0.05)" stroke-dasharray="3 7" />');
    svg.push('<circle cx="480" cy="270" r="265" fill="none" stroke="rgba(255,255,255,0.045)" stroke-dasharray="4 9" />');
    svg.push('<circle cx="480" cy="270" r="395" fill="none" stroke="rgba(63,0,255,0.12)" stroke-dasharray="2 10" />');
    svg.push('<line x1="28" y1="185" x2="932" y2="185" stroke="rgba(255,255,255,0.05)" stroke-dasharray="6 8" />');
    svg.push('<text x="34" y="28" class="atlas-strata-label">SURFACE GRID · 432 HZ COMPLIANCE</text>');
    svg.push('<text x="34" y="204" class="atlas-strata-label">UNDERBELLY &amp; SUB-GRID · 528 HZ AWAKENING</text>');
    svg.push('<text x="720" y="516" class="atlas-strata-label">OUTER SOLAR HORIZON</text>');
    svg.push("</g>");

    // Edges
    svg.push('<g class="atlas-edges">');
    edges.forEach(function (edge, idx) {
      var a = nodeMap[edge.from];
      var b = nodeMap[edge.to];
      if (!a || !b) return;
      var isActive = edge.from === activeId || edge.to === activeId;
      var emphasis = safeToken(edge.emphasis, EDGE_EMPHASIS_ALLOWED, "path");
      var cls = "atlas-edge edge-" + emphasis + (isActive ? " is-active" : " is-dim");
      svg.push('<path class="' + cls + '" d="' + curvePath(a, b, idx) + '" data-edge-from="' + esc(edge.from) + '" data-edge-to="' + esc(edge.to) + '"><title>' + esc(a.label + " ↔ " + b.label + ": " + edge.relation) + "</title></path>");
    });
    svg.push("</g>");

    // Nodes (roving tabindex: active node gets tabindex="0", others tabindex="-1")
    svg.push('<g class="atlas-nodes">');
    nodes.forEach(function (node) {
      var isSelected = node.id === activeId;
      var isNeighbor = !isSelected && !!connected[node.id];
      var kind = safeToken(node.kind, NODE_KIND_LABELS, "location");
      var accent = safeColor(node.accent, "#e5a93c");
      var nx = safeNum(node.x, 0);
      var ny = safeNum(node.y, 0);
      var cls = "atlas-node kind-" + kind +
        (isSelected ? " is-selected" : (isNeighbor ? " is-neighbor" : " is-dim"));
      var r = isSelected ? 22 : (isNeighbor ? 18 : 16);
      var placeAbove = ny < 150 || ny > 410;
      var labelY = placeAbove ? -34 : 36;
      var subY = placeAbove ? -20 : 50;

      svg.push('<g class="' + cls + '" transform="translate(' + nx + ',' + ny + ')" role="button" tabindex="' + (isSelected ? "0" : "-1") + '" data-map-node="' + esc(node.id) + '" aria-pressed="' + (isSelected ? "true" : "false") + '" aria-label="' + esc(node.label + " — " + node.sublabel) + '">');
      svg.push('<circle class="atlas-node-hit" r="30" fill="transparent" />');
      svg.push('<circle class="atlas-node-focus" r="' + (r + 10) + '" fill="none" stroke="#ffffff" stroke-width="2.6" stroke-dasharray="4 3" />');
      if (isSelected) {
        svg.push('<circle class="atlas-node-pulse" r="32" fill="none" stroke="' + accent + '" stroke-width="1.6" />');
      }
      svg.push('<circle class="atlas-node-halo" r="' + (r + 6) + '" fill="' + accent + '" fill-opacity="' + (isSelected ? "0.24" : (isNeighbor ? "0.14" : "0.06")) + '" />');
      svg.push('<circle class="atlas-node-ring" r="' + r + '" fill="#10121a" stroke="' + accent + '" stroke-width="' + (isSelected ? "2.8" : "1.8") + '"' + (isSelected ? ' filter="url(#atlas-node-glow)"' : "") + " />");
      svg.push('<circle class="atlas-node-core" r="' + (isSelected ? 7.5 : 5.5) + '" fill="' + accent + '" />');
      svg.push('<text class="atlas-node-label" x="0" y="' + labelY + '" text-anchor="middle">' + esc(node.label) + "</text>");
      svg.push('<text class="atlas-node-sublabel" x="0" y="' + subY + '" text-anchor="middle">' + esc(node.sublabel) + "</text>");
      svg.push("</g>");
    });
    svg.push("</g>");
    svg.push("</svg>");
    return svg.join("");
  }

  function renderMapNodeButtons(data, selectedId) {
    var nodes = (data && data.map && Array.isArray(data.map.nodes)) ? data.map.nodes : [];
    var activeId = selectedId || (nodes[0] ? nodes[0].id : "");
    return nodes.map(function (n) {
      var active = n.id === activeId;
      var accent = safeColor(n.accent, "#e5a93c");
      return '<button type="button" class="chip map-node-chip" data-map-select="' + esc(n.id) + '" aria-pressed="' + (active ? "true" : "false") + '">' +
        '<span class="map-chip-dot" style="background:' + accent + '" aria-hidden="true"></span>' +
        esc(n.label) +
        "</button>";
    }).join("");
  }

  function renderDossierHtml(data, selectedId, deepLore) {
    var map = (data && data.map) || { nodes: [], edges: [] };
    var nodeMap = byId(map.nodes);
    var entryMap = byId(data && data.entries);
    var node = nodeMap[selectedId] || (map.nodes && map.nodes[0]);
    if (!node) return '<p class="muted">Select a node on the map to inspect its canon dossier.</p>';

    var entry = entryMap[node.entryId];
    var edges = getConnectedEdges(map.edges, node.id);
    var kindLabel = NODE_KIND_LABELS[node.kind] || "Canon Node";
    var nodeAccent = safeColor(node.accent, "#e5a93c");
    var imgSrc = entry ? safeAssetUrl(entry.image) : "";

    var html = [];
    html.push('<div class="dossier-head">');
    if (imgSrc) {
      html.push('<figure class="dossier-thumb">');
      html.push('<img src="' + esc(imgSrc) + '" alt="' + esc(entry.imageAlt || node.label) + '" width="240" height="160" loading="lazy" />');
      html.push('<figcaption class="dossier-ai-badge">Made with AI</figcaption>');
      html.push("</figure>");
    }
    html.push('<div class="dossier-meta">');
    html.push('<div class="dossier-badges">');
    html.push('<span class="atlas-badge" style="--badge-accent:' + nodeAccent + '">' + esc(kindLabel) + "</span>");
    if (entry && entry.date) {
      html.push('<span class="atlas-date">' + esc(entry.date) + "</span>");
    }
    html.push("</div>");
    html.push("<h3>" + esc(entry ? entry.title : node.label) + "</h3>");
    if (entry && entry.subtitle) {
      html.push('<p class="dossier-sub">' + esc(entry.subtitle) + "</p>");
    }
    html.push("</div></div>");

    if (entry) {
      html.push('<p class="dossier-preview">' + esc(entry.preview) + "</p>");
      if (entry.facts && entry.facts.length) {
        html.push('<ul class="dossier-facts">');
        entry.facts.forEach(function (f) {
          html.push("<li>" + esc(f) + "</li>");
        });
        html.push("</ul>");
      }

      if (deepLore) {
        html.push('<div class="deep-lore-box">');
        html.push('<div class="deep-lore-head"><span class="deep-lore-pill">Deep Lore Notes</span><span class="spoiler-safe-tag">No Book 1 ending spoilers</span></div>');
        html.push("<p>" + esc(entry.deepLore) + "</p>");
        html.push(renderSwatchesHtml(entry.palette));
        html.push("</div>");
      } else {
        html.push('<div class="deep-lore-locked">');
        html.push('<span><strong>Spoiler-Free Preview active.</strong> Deep canon &amp; visual lock specs hidden.</span>');
        html.push('<button type="button" class="btn-inline-toggle" data-set-deep-lore="true">Reveal Deep Lore Notes</button>');
        html.push("</div>");
      }
    }

    if (edges.length) {
      html.push('<div class="dossier-links">');
      html.push('<p class="eyebrow">Connected Canon Nodes (' + edges.length + ")</p>");
      html.push('<ul class="dossier-edge-list">');
      edges.forEach(function (edge) {
        var otherId = edge.from === node.id ? edge.to : edge.from;
        var other = nodeMap[otherId];
        if (!other) return;
        var otherAccent = safeColor(other.accent, "#e5a93c");
        html.push('<li><button type="button" class="dossier-edge-btn" data-map-select="' + esc(other.id) + '" data-map-origin="dossier">');
        html.push('<span class="dossier-edge-target"><span class="map-chip-dot" style="background:' + otherAccent + '" aria-hidden="true"></span><strong>' + esc(other.label) + "</strong></span>");
        html.push('<span class="dossier-edge-rel">' + esc(edge.relation) + "</span>");
        html.push("</button></li>");
      });
      html.push("</ul></div>");
    }

    if (entry) {
      html.push('<div class="dossier-actions">');
      html.push('<button type="button" class="btn btn-secondary" data-jump-entry="' + esc(entry.id) + '">Open in Timeline &amp; Atlas &darr;</button>');
      html.push("</div>");
    }

    return html.join("");
  }

  function renderEntryCard(entry, eraMap, entryMap, state) {
    var era = eraMap[entry.era] || { numeral: "", label: entry.era, accent: "#e5a93c" };
    var eraAccent = safeColor(era.accent, "#e5a93c");
    var catMeta = CATEGORY_META[entry.category] || { badge: entry.category };
    var expandedMap = (state && state.expanded) || {};
    var isOpen = !!expandedMap[entry.id];
    var deepLore = !!(state && state.deepLore);
    var entrySlug = safeSlug(entry.id);
    var detailId = "atlas-detail-" + entrySlug;
    var imgSrc = safeAssetUrl(entry.image);

    var out = [];
    out.push('<article class="atlas-card" id="entry-' + entrySlug + '" data-entry-id="' + esc(entry.id) + '" data-era="' + esc(entry.era) + '" data-category="' + esc(entry.category) + '">');
    out.push('<div class="atlas-card-rail" style="--era-accent:' + eraAccent + '" aria-hidden="true"></div>');

    out.push('<div class="atlas-card-top">');
    if (imgSrc) {
      out.push('<figure class="atlas-card-thumb">');
      out.push('<img src="' + esc(imgSrc) + '" alt="' + esc(entry.imageAlt || entry.title) + '" width="320" height="200" loading="lazy" />');
      out.push('<figcaption>Made with AI</figcaption>');
      out.push("</figure>");
    }
    out.push('<div class="atlas-card-main">');
    out.push('<div class="atlas-card-meta">');
    out.push('<span class="atlas-badge" style="--badge-accent:' + eraAccent + '">' + esc(catMeta.badge) + "</span>");
    out.push('<span class="atlas-era-pill">' + esc(era.numeral) + "</span>");
    out.push('<span class="atlas-date">' + esc(entry.date) + "</span>");
    out.push("</div>");
    out.push("<h3>" + esc(entry.title) + "</h3>");
    out.push('<p class="atlas-subtitle">' + esc(entry.subtitle) + "</p>");
    out.push('<p class="atlas-preview">' + esc(entry.preview) + "</p>");

    out.push('<div class="atlas-card-controls">');
    out.push('<button type="button" class="expand-btn atlas-expand-btn" data-entry-toggle="' + esc(entry.id) + '" aria-expanded="' + (isOpen ? "true" : "false") + '" aria-controls="' + detailId + '">');
    out.push('<span class="lbl">' + (isOpen ? "Hide canon dossier" : "Expand canon dossier") + '</span> <span class="chev" aria-hidden="true">&#9662;</span>');
    out.push("</button>");
    if (entry.mapNodeId) {
      out.push('<button type="button" class="btn-inline-map" data-focus-map="' + esc(entry.mapNodeId) + '">Locate on Map &uarr;</button>');
    }
    out.push("</div>");
    out.push("</div></div>");

    out.push('<div class="expand-panel' + (isOpen ? " open" : "") + '" id="' + detailId + '"' + (isOpen ? "" : ' aria-hidden="true" inert') + "><div>");
    out.push('<div class="atlas-detail-body">');

    out.push('<div class="atlas-detail-col">');
    out.push('<p class="eyebrow">Verified Canon v7.1 Facts</p>');
    out.push('<ul class="atlas-fact-list">');
    (entry.facts || []).forEach(function (f) {
      out.push("<li>" + esc(f) + "</li>");
    });
    out.push("</ul>");
    if (entry.canonId) {
      out.push('<p class="atlas-canon-id">Canon reference ID: <code>' + esc(entry.canonId) + "</code></p>");
    }
    out.push("</div>");

    out.push('<div class="atlas-detail-col">');
    if (deepLore) {
      out.push('<div class="deep-lore-box">');
      out.push('<div class="deep-lore-head"><span class="deep-lore-pill">Deep Lore Notes</span><span class="spoiler-safe-tag">Spoiler-safe of Book 1 ending</span></div>');
      out.push("<p>" + esc(entry.deepLore) + "</p>");
      out.push(renderSwatchesHtml(entry.palette));
      out.push("</div>");
    } else {
      out.push('<div class="deep-lore-locked">');
      out.push('<span><strong>Spoiler-Free Preview mode.</strong> Enable <em>Deep Lore Notes</em> to unlock visual canon locks, hex palettes, and technical architecture notes (zero Book 1 ending spoilers).</span>');
      out.push('<button type="button" class="btn-inline-toggle" data-set-deep-lore="true">Unlock Deep Lore Notes</button>');
      out.push("</div>");
    }

    if (entry.related && entry.related.length) {
      var relButtons = entry.related.map(function (rid) {
        var rel = entryMap[rid];
        if (!rel) return "";
        return '<button type="button" class="chip atlas-rel-chip" data-jump-entry="' + esc(rel.id) + '">' + esc(rel.title) + "</button>";
      }).filter(Boolean);
      if (relButtons.length) {
        out.push('<div class="atlas-related"><p class="eyebrow">Cross-References</p><div class="atlas-rel-row">' + relButtons.join("") + "</div></div>");
      }
    }
    out.push("</div>");

    out.push("</div></div></div>");
    out.push("</article>");
    return out.join("");
  }

  function renderTimelineHtml(data, state) {
    var eras = (data && Array.isArray(data.eras)) ? data.eras : [];
    var entries = (data && Array.isArray(data.entries)) ? data.entries : [];
    var eraMap = byId(eras);
    var entryMap = byId(entries);
    var filtered = filterEntries(entries, state);

    if (!filtered.length) {
      return '<div class="atlas-empty card">' +
        '<h3>No canon entries match those filters.</h3>' +
        '<p class="muted">Try clearing your search query or switching back to all eras and categories.</p>' +
        '<button type="button" class="btn btn-secondary" data-atlas-reset>Reset filters</button>' +
        "</div>";
    }

    var byEra = Object.create(null);
    filtered.forEach(function (item) {
      if (!byEra[item.era]) byEra[item.era] = [];
      byEra[item.era].push(item);
    });

    var chunks = [];
    eras.forEach(function (era) {
      var list = byEra[era.id];
      if (!list || !list.length) return;
      var eraAccent = safeColor(era.accent, "#e5a93c");
      chunks.push('<div class="atlas-era-group" data-era-group="' + esc(era.id) + '">');
      chunks.push('<header class="atlas-era-head" style="--era-accent:' + eraAccent + '">');
      chunks.push('<div class="atlas-era-head-meta"><span class="atlas-era-numeral">' + esc(era.numeral) + '</span><span class="atlas-era-span">' + esc(era.span) + "</span></div>");
      chunks.push("<h3>" + esc(era.label) + "</h3>");
      chunks.push('<p class="muted">' + esc(era.summary) + "</p>");
      chunks.push("</header>");
      chunks.push('<div class="atlas-timeline-list">');
      list.forEach(function (entry) {
        chunks.push(renderEntryCard(entry, eraMap, entryMap, state));
      });
      chunks.push("</div></div>");
    });

    return chunks.join("");
  }

  function renderEraScrubberHtml(data, selectedEra) {
    var eras = (data && Array.isArray(data.eras)) ? data.eras : [];
    var active = selectedEra || "all";
    var out = [];
    out.push('<button type="button" class="era-tab" data-era-filter="all" aria-pressed="' + (active === "all" ? "true" : "false") + '">');
    out.push('<span class="era-tab-num">All Eras</span><strong>4.5B BCE &rarr; 2155+</strong><span class="era-tab-sub">Complete timeline</span>');
    out.push("</button>");
    eras.forEach(function (era) {
      var isOn = active === era.id;
      var eraAccent = safeColor(era.accent, "#e5a93c");
      out.push('<button type="button" class="era-tab" data-era-filter="' + esc(era.id) + '" aria-pressed="' + (isOn ? "true" : "false") + '" style="--era-accent:' + eraAccent + '">');
      out.push('<span class="era-tab-num">' + esc(era.numeral) + "</span><strong>" + esc(era.span) + '</strong><span class="era-tab-sub">' + esc(era.label) + "</span>");
      out.push("</button>");
    });
    return out.join("");
  }

  function renderPaletteStripHtml(data) {
    var palettes = (data && data.palettes) || [];
    return palettes.map(function (p) {
      return '<div class="card palette-card">' +
        "<h3>" + esc(p.name) + "</h3>" +
        '<p class="small muted">' + esc(p.role) + "</p>" +
        renderSwatchesHtml(p.hex) +
        "</div>";
    }).join("");
  }

  function renderInitialMarkup(data) {
    var defaultNode = "mileo-chen";
    var initialState = {
      era: "all",
      category: "all",
      query: "",
      deepLore: false,
      expanded: { "day-1-158th-leaf": true }
    };
    return {
      mapSvg: renderMapSvg(data, defaultNode),
      mapButtons: renderMapNodeButtons(data, defaultNode),
      dossier: renderDossierHtml(data, defaultNode, false),
      eraScrubber: renderEraScrubberHtml(data, "all"),
      timeline: renderTimelineHtml(data, initialState),
      palettes: renderPaletteStripHtml(data),
      totalCount: (data && data.entries ? data.entries.length : 0)
    };
  }

  // ---- Interactive browser controller ----
  function mount() {
    var rootEl = document.querySelector("[data-universe-atlas]");
    if (!rootEl) return;

    var bootstrapEl = document.getElementById("universe-canon-bootstrap");
    var data = null;
    if (bootstrapEl && bootstrapEl.textContent) {
      try {
        data = JSON.parse(bootstrapEl.textContent);
      } catch (_) {
        data = null;
      }
    }

    var state = {
      selectedNode: "mileo-chen",
      era: "all",
      category: "all",
      query: "",
      deepLore: false,
      expanded: { "day-1-158th-leaf": true }
    };

    var mapStage = rootEl.querySelector("[data-map-stage]");
    var mapBar = rootEl.querySelector("[data-map-node-bar]");
    var mapLiveEl = rootEl.querySelector("[data-map-live]");
    var dossierEl = rootEl.querySelector("[data-map-dossier]");
    var eraRail = rootEl.querySelector("[data-era-scrubber]");
    var timelineEl = rootEl.querySelector("[data-atlas-timeline]");
    var countEl = rootEl.querySelector("[data-atlas-count]");
    var searchEl = rootEl.querySelector("[data-atlas-search]");
    var clearSearchBtn = rootEl.querySelector("[data-atlas-search-clear]");
    var spoilerBanner = rootEl.querySelector("[data-spoiler-note]");
    var expandAllBtn = rootEl.querySelector("[data-atlas-expand-all]");
    var catBtns = [].slice.call(rootEl.querySelectorAll("[data-cat-filter]"));
    var spoilerBtns = [].slice.call(rootEl.querySelectorAll("[data-spoiler-mode]"));

    function syncSpoilerUi() {
      spoilerBtns.forEach(function (btn) {
        var isDeep = btn.getAttribute("data-spoiler-mode") === "deep";
        btn.setAttribute("aria-pressed", isDeep === state.deepLore ? "true" : "false");
      });
      if (spoilerBanner) {
        spoilerBanner.textContent = state.deepLore
          ? "Deep Lore Notes active: visual canon locks, hex palettes, and technical architecture unlocked — zero Book 1 ending spoilers."
          : "Spoiler-Free Preview active: curated canon introductions ideal before reading Chapter 1.";
      }
    }

    function syncCategoryUi() {
      catBtns.forEach(function (btn) {
        var on = btn.getAttribute("data-cat-filter") === state.category;
        btn.setAttribute("aria-pressed", on ? "true" : "false");
      });
    }

    function syncEraUi() {
      if (!eraRail) return;
      eraRail.querySelectorAll("[data-era-filter]").forEach(function (btn) {
        var on = btn.getAttribute("data-era-filter") === state.era;
        btn.setAttribute("aria-pressed", on ? "true" : "false");
      });
    }

    function renderMap() {
      if (!data) return;
      if (mapStage) mapStage.innerHTML = renderMapSvg(data, state.selectedNode);
      if (mapBar) mapBar.innerHTML = renderMapNodeButtons(data, state.selectedNode);
      if (dossierEl) dossierEl.innerHTML = renderDossierHtml(data, state.selectedNode, state.deepLore);
    }

    function renderTimeline() {
      if (!data) return;
      var filtered = filterEntries(data.entries, state);
      if (timelineEl) timelineEl.innerHTML = renderTimelineHtml(data, state);
      if (countEl) {
        var total = data.entries.length;
        countEl.textContent = "Showing " + filtered.length + " of " + total + " canon " + (total === 1 ? "entry" : "entries") +
          (state.query.trim() ? ' matching "' + state.query.trim() + '"' : "");
      }
      if (clearSearchBtn) {
        clearSearchBtn.hidden = !state.query.trim();
      }
      if (expandAllBtn) {
        var allOpen = filtered.length > 0 && filtered.every(function (e) { return !!state.expanded[e.id]; });
        expandAllBtn.textContent = allOpen ? "Collapse all" : "Expand all";
        expandAllBtn.setAttribute("aria-pressed", allOpen ? "true" : "false");
      }
    }

    function renderAll() {
      syncSpoilerUi();
      syncCategoryUi();
      syncEraUi();
      renderMap();
      renderTimeline();
    }

    function centerSelectedNodeInStage(nodeId) {
      if (!mapStage || !data || !data.map || !Array.isArray(data.map.nodes)) return;
      if (mapStage.scrollWidth <= mapStage.clientWidth + 2) return;
      var node = byId(data.map.nodes)[nodeId];
      if (!node) return;
      var vbParts = safeViewBox(data.map.viewBox).split(/\s+/);
      var vbWidth = safeNum(vbParts[2], 960) || 960;
      var targetX = (safeNum(node.x, 480) / vbWidth) * mapStage.scrollWidth;
      var nextLeft = Math.max(0, Math.min(mapStage.scrollWidth - mapStage.clientWidth, targetX - mapStage.clientWidth / 2));
      if (typeof mapStage.scrollTo === "function") {
        mapStage.scrollTo({ left: nextLeft, behavior: scrollBehavior() });
      } else {
        mapStage.scrollLeft = nextLeft;
      }
    }

    function announceMapSelection(nodeId) {
      if (!mapLiveEl || !data || !data.map) return;
      var node = byId(data.map.nodes)[nodeId];
      if (!node) return;
      var edgeCount = getConnectedEdges(data.map.edges, node.id).length;
      mapLiveEl.textContent = "Selected " + node.label + " — " + node.sublabel + ". " +
        edgeCount + " connected canon " + (edgeCount === 1 ? "node" : "nodes") + ".";
    }

    function selectMapNode(nodeId, focusTarget, announce) {
      if (!data || !data.map || !Array.isArray(data.map.nodes)) return;
      var exists = data.map.nodes.some(function (n) { return n.id === nodeId; });
      if (!exists) return;
      var changed = state.selectedNode !== nodeId;
      state.selectedNode = nodeId;
      if (changed) {
        renderMap();
        centerSelectedNodeInStage(nodeId);
        if (announce !== false) announceMapSelection(nodeId);
      }
      if (focusTarget === "svg" && mapStage) {
        focusSafely(findByDataAttr(mapStage, "data-map-node", nodeId));
      } else if (focusTarget === "bar" && mapBar) {
        focusSafely(findByDataAttr(mapBar, "data-map-select", nodeId));
      } else if (focusTarget === "dossier" && dossierEl) {
        focusSafely(dossierEl);
      }
    }

    function jumpToEntry(entryId) {
      if (!data || !Array.isArray(data.entries)) return;
      var visible = filterEntries(data.entries, state).some(function (e) { return e.id === entryId; });
      if (!visible) {
        state.era = "all";
        state.category = "all";
        state.query = "";
        if (searchEl) searchEl.value = "";
        syncCategoryUi();
        syncEraUi();
      }
      state.expanded[entryId] = true;
      renderTimeline();
      var card = document.getElementById("entry-" + safeSlug(entryId));
      if (card) {
        card.scrollIntoView({ behavior: scrollBehavior(), block: "center" });
        card.classList.add("is-flash");
        window.setTimeout(function () { card.classList.remove("is-flash"); }, 1400);
        var toggle = card.querySelector("[data-entry-toggle]");
        focusSafely(toggle || card);
      }
    }

    function applyHash() {
      if (!data || !location.hash) return;
      var h = location.hash.slice(1);
      var decoded = "";
      try {
        if (h.indexOf("node=") === 0) {
          decoded = decodeURIComponent(h.slice(5));
          if (data.map && Array.isArray(data.map.nodes) && data.map.nodes.some(function (n) { return n.id === decoded; })) {
            state.selectedNode = decoded;
          }
        } else if (h.indexOf("entry=") === 0) {
          decoded = decodeURIComponent(h.slice(6));
          if (Array.isArray(data.entries) && data.entries.some(function (e) { return e.id === decoded; })) {
            state.expanded[decoded] = true;
          }
        }
      } catch (_) {
        /* Ignore malformed percent-encoding in URL hash */
      }
    }

    // Delegated click interactions inside rootEl
    rootEl.addEventListener("click", function (e) {
      var nodeEl = e.target.closest("[data-map-node]");
      if (nodeEl) {
        selectMapNode(nodeEl.getAttribute("data-map-node"), "svg", true);
        return;
      }
      var selBtn = e.target.closest("[data-map-select]");
      if (selBtn) {
        var origin = selBtn.getAttribute("data-map-origin") === "dossier" ? "dossier" : "bar";
        selectMapNode(selBtn.getAttribute("data-map-select"), origin, true);
        return;
      }
      var focusMapBtn = e.target.closest("[data-focus-map]");
      if (focusMapBtn) {
        var nid = focusMapBtn.getAttribute("data-focus-map");
        selectMapNode(nid, "svg", true);
        var mapSec = document.getElementById("connection-map");
        if (mapSec) mapSec.scrollIntoView({ behavior: scrollBehavior(), block: "start" });
        return;
      }
      var jumpBtn = e.target.closest("[data-jump-entry]");
      if (jumpBtn) {
        jumpToEntry(jumpBtn.getAttribute("data-jump-entry"));
        return;
      }
      var eraBtn = e.target.closest("[data-era-filter]");
      if (eraBtn) {
        state.era = eraBtn.getAttribute("data-era-filter") || "all";
        syncEraUi();
        renderTimeline();
        return;
      }
      var catBtn = e.target.closest("[data-cat-filter]");
      if (catBtn) {
        state.category = catBtn.getAttribute("data-cat-filter") || "all";
        syncCategoryUi();
        renderTimeline();
        return;
      }
      var spoilerBtn = e.target.closest("[data-spoiler-mode]");
      if (spoilerBtn) {
        state.deepLore = spoilerBtn.getAttribute("data-spoiler-mode") === "deep";
        syncSpoilerUi();
        renderMap();
        renderTimeline();
        return;
      }
      var deepInline = e.target.closest("[data-set-deep-lore]");
      if (deepInline) {
        var inDossier = !!(dossierEl && dossierEl.contains(deepInline));
        var parentCard = deepInline.closest("[data-entry-id]");
        var parentEntryId = parentCard ? parentCard.getAttribute("data-entry-id") : "";
        state.deepLore = deepInline.getAttribute("data-set-deep-lore") === "true";
        syncSpoilerUi();
        renderMap();
        renderTimeline();
        if (inDossier && dossierEl) {
          focusSafely(dossierEl);
        } else if (parentEntryId) {
          var refreshedCard = document.getElementById("entry-" + safeSlug(parentEntryId));
          focusSafely(refreshedCard ? refreshedCard.querySelector("[data-entry-toggle]") : null);
        }
        return;
      }
      var toggleBtn = e.target.closest("[data-entry-toggle]");
      if (toggleBtn) {
        var eid = toggleBtn.getAttribute("data-entry-toggle");
        state.expanded[eid] = !state.expanded[eid];
        var isOpen = !!state.expanded[eid];
        toggleBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
        var lbl = toggleBtn.querySelector(".lbl");
        if (lbl) lbl.textContent = isOpen ? "Hide canon dossier" : "Expand canon dossier";
        var panel = document.getElementById("atlas-detail-" + safeSlug(eid));
        if (panel) {
          panel.classList.toggle("open", isOpen);
          if (isOpen) {
            panel.removeAttribute("aria-hidden");
            panel.removeAttribute("inert");
            panel.inert = false;
          } else {
            panel.setAttribute("aria-hidden", "true");
            panel.setAttribute("inert", "");
            panel.inert = true;
          }
        }
        return;
      }
      if (e.target.closest("[data-atlas-reset]")) {
        state.era = "all";
        state.category = "all";
        state.query = "";
        if (searchEl) searchEl.value = "";
        renderAll();
        if (searchEl) focusSafely(searchEl);
        return;
      }
      if (e.target.closest("[data-atlas-expand-all]")) {
        if (!data) return;
        var visible = filterEntries(data.entries, state);
        var shouldOpen = !visible.every(function (item) { return !!state.expanded[item.id]; });
        visible.forEach(function (item) { state.expanded[item.id] = shouldOpen; });
        renderTimeline();
        return;
      }
    });

    // Roving-tabindex keyboard navigation on SVG map nodes
    if (mapStage) {
      mapStage.addEventListener("keydown", function (e) {
        var nodeEl = e.target.closest("[data-map-node]");
        if (!nodeEl || !data || !data.map || !Array.isArray(data.map.nodes) || !data.map.nodes.length) return;
        var nodes = data.map.nodes;
        var curId = nodeEl.getAttribute("data-map-node");
        var idx = -1;
        for (var i = 0; i < nodes.length; i++) {
          if (nodes[i].id === curId) { idx = i; break; }
        }
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          selectMapNode(curId, "svg", true);
        } else if ((e.key === "ArrowRight" || e.key === "ArrowDown") && idx >= 0) {
          e.preventDefault();
          selectMapNode(nodes[(idx + 1) % nodes.length].id, "svg", true);
        } else if ((e.key === "ArrowLeft" || e.key === "ArrowUp") && idx >= 0) {
          e.preventDefault();
          selectMapNode(nodes[(idx - 1 + nodes.length) % nodes.length].id, "svg", true);
        } else if (e.key === "Home") {
          e.preventDefault();
          selectMapNode(nodes[0].id, "svg", true);
        } else if (e.key === "End") {
          e.preventDefault();
          selectMapNode(nodes[nodes.length - 1].id, "svg", true);
        }
      });
    }

    // Instant keyboard-accessible search
    if (searchEl) {
      searchEl.addEventListener("input", function () {
        state.query = searchEl.value;
        renderTimeline();
      });
      searchEl.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && searchEl.value) {
          e.preventDefault();
          searchEl.value = "";
          state.query = "";
          renderTimeline();
        }
      });
    }
    if (clearSearchBtn) {
      clearSearchBtn.addEventListener("click", function () {
        if (searchEl) {
          searchEl.value = "";
          searchEl.focus();
        }
        state.query = "";
        renderTimeline();
      });
    }

    // "/" quick-focus shortcut for search
    document.addEventListener("keydown", function (e) {
      if (e.key !== "/" || !searchEl) return;
      var tag = (document.activeElement && document.activeElement.tagName) || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      e.preventDefault();
      searchEl.focus();
      searchEl.select();
    });

    if (data) {
      applyHash();
      renderAll();
    }

    // Live refresh from same-origin JSON (keeps data editable without rebuilding JS)
    if (typeof fetch === "function") {
      fetch("/data/universe-canon.json", { cache: "no-cache" })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (fresh) {
          if (!fresh || !Array.isArray(fresh.entries) || !fresh.map || !Array.isArray(fresh.map.nodes)) return;
          var prevJson = data ? JSON.stringify(data) : "";
          if (JSON.stringify(fresh) !== prevJson) {
            data = fresh;
            applyHash();
            renderAll();
          }
        })
        .catch(function () {
          /* Keep build-time prerendered & bootstrapped canon data cleanly on offline/file:// */
        });
    }
  }

  return {
    CATEGORY_META: CATEGORY_META,
    esc: esc,
    safeColor: safeColor,
    safeAssetUrl: safeAssetUrl,
    safeNum: safeNum,
    safeViewBox: safeViewBox,
    filterEntries: filterEntries,
    renderMapSvg: renderMapSvg,
    renderMapNodeButtons: renderMapNodeButtons,
    renderDossierHtml: renderDossierHtml,
    renderEraScrubberHtml: renderEraScrubberHtml,
    renderTimelineHtml: renderTimelineHtml,
    renderPaletteStripHtml: renderPaletteStripHtml,
    renderInitialMarkup: renderInitialMarkup,
    mount: mount
  };
});
