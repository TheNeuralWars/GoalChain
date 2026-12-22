/* GoalWorld Studio Pulse renderer — shared by build.mjs (build-time render) and
   site.js (runtime refresh). Enforces domain partitioning so literary surfaces
   render ONLY literary and cinema milestones (never sandbox entries).
   Dual environment: window.GWLiveFeed in the browser, module.exports under Node. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.GWLiveFeed = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var LABEL = { wip: "In progress", submitted: "Submitted", shipped: "Live", hold: "On hold" };
  var LITERARY_DOMAINS = ["literary", "cinema"];
  var VALID_DOMAINS = ["literary", "cinema", "sandbox"];

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "\u0026amp;", "<": "\u0026lt;", ">": "\u0026gt;", '"': "\u0026quot;" }[c];
    });
  }

  function fmtDeadline(d) {
    if (!d) return "";
    try {
      return new Date(d).toLocaleString("en-GB", { timeZone: "Europe/Rome", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) + " Rome";
    } catch (e) {
      return d;
    }
  }

  function resolveDomains(opts) {
    opts = opts || {};
    /* Hard brand wall: literary surfaces NEVER display sandbox entries. */
    if (opts.surface === "literary") return LITERARY_DOMAINS.slice();

    var raw = opts.domains != null && opts.domains !== "" ? opts.domains : opts.domain;
    if (raw != null && raw !== "") {
      var list = Array.isArray(raw) ? raw : String(raw).split(",");
      var out = [];
      for (var k = 0; k < list.length; k++) {
        var d = String(list[k] || "").trim().toLowerCase();
        if (d === "all" || d === "*") return VALID_DOMAINS.slice();
        if (VALID_DOMAINS.indexOf(d) !== -1 && out.indexOf(d) === -1) out.push(d);
      }
      if (out.length) return out;
    }

    if (opts.includeSandbox === true) return VALID_DOMAINS.slice();
    /* Fail-closed default: literary + cinema only. */
    return LITERARY_DOMAINS.slice();
  }

  function itemsFor(data, opts) {
    opts = opts || {};
    var order = { wip: 0, submitted: 1, shipped: 2, hold: 3 };
    var allowedDomains = resolveDomains(opts);
    var items = (data && Array.isArray(data.items) ? data.items : []).slice().sort(function (a, b) {
      return (order[a.status] - order[b.status]) || String(b.updated).localeCompare(String(a.updated));
    });
    var max = parseInt(opts.max || "99", 10);
    return items
      .filter(function (i) {
        if (!i || typeof i.domain !== "string") return false;
        if (allowedDomains.indexOf(i.domain) === -1) return false;
        return !opts.kind || i.kind === opts.kind;
      })
      .slice(0, max);
  }

  function detailItem(i) {
    return '<details class="live-item status-' + esc(i.status) + '" data-kind="' + esc(i.kind) + '" data-status="' + esc(i.status) + '" data-domain="' + esc(i.domain) + '"><summary>' +
      '<div class="live-meta"><span class="live-dot"></span>' + esc(LABEL[i.status] || i.status) + ' · <span class="live-kind">' + esc(i.kind) + "</span>" + (i.provisional ? ' · <span class="faint">provisional</span>' : "") + "</div>" +
      "<h3>" + esc(i.title) + "</h3><p>" + esc(i.blurb) + '</p><p class="more">Details <span class="chev" aria-hidden="true">\u0026#9662;</span></p></summary><div class="live-body">' +
      (i.deadline ? '<p class="live-deadline">Deadline: ' + esc(fmtDeadline(i.deadline)) + "</p>" : "") +
      '<p class="live-upd">Updated ' + esc(i.updated) + (i.provisional ? " · provisional, may change" : "") + "</p>" +
      (i.url ? '<p style="margin-top:.6rem"><a href="' + esc(i.url) + '" rel="noopener">Open project \u0026rarr;</a></p>' : '<p class="faint" style="margin-top:.6rem">No public link yet.</p>') +
      "</div></details>";
  }

  function compactItem(i) {
    var tag = i.url ? "a" : "div";
    var href = i.url ? ' href="' + esc(i.url) + '"' : "";
    return "<" + tag + ' class="live-item reveal in status-' + esc(i.status) + '" data-kind="' + esc(i.kind) + '" data-status="' + esc(i.status) + '" data-domain="' + esc(i.domain) + '"' + href + ">" +
      '<div class="live-meta"><span class="live-dot"></span>' + esc(LABEL[i.status] || i.status) +
      ' · <span class="live-kind">' + esc(i.kind) + "</span>" + (i.provisional ? ' · <span class="faint">provisional</span>' : "") + "</div>" +
      "<h3>" + esc(i.title) + "</h3><p>" + esc(i.blurb) + "</p>" +
      (i.deadline ? '<p class="live-deadline">Deadline: ' + esc(fmtDeadline(i.deadline)) + "</p>" : "") +
      '<p class="live-upd">Updated ' + esc(i.updated) + "</p></" + tag + ">";
  }

  /* opts: { detail: bool, max: number|string, kind: string, domains: string|string[], surface: string }
     Mirrors the data-detail / data-max / data-kind / data-domains / data-surface attributes. */
  function renderBoardHtml(opts, data) {
    var list = itemsFor(data, opts || {});
    return list.map(opts && opts.detail ? detailItem : compactItem).join("");
  }

  return {
    LABEL: LABEL,
    LITERARY_DOMAINS: LITERARY_DOMAINS,
    VALID_DOMAINS: VALID_DOMAINS,
    esc: esc,
    fmtDeadline: fmtDeadline,
    resolveDomains: resolveDomains,
    itemsFor: itemsFor,
    renderBoardHtml: renderBoardHtml
  };
});
