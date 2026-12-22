/* Neural Wars Local Visual QC & Contact-Sheet Reviewer App (Zero-CDN, Self-Contained) */
(function () {
  "use strict";

  var VALID_STATUSES = ["UNREVIEWED", "PASS", "PASS_WITH_NOTES", "FAIL"];
  var STATUS_LABELS = {
    UNREVIEWED: "Unreviewed",
    PASS: "Pass",
    PASS_WITH_NOTES: "Pass w/ Notes",
    FAIL: "Fail"
  };

  function getInitialPayload() {
    var el = document.getElementById("qc-initial-manifest");
    if (!el) {
      return {
        schema_version: "1.0.0",
        project: "the_neural_wars_qc",
        title: "The Neural Wars — Visual QC",
        generated_at: new Date().toISOString(),
        assets: []
      };
    }
    try {
      return JSON.parse(el.textContent || "{}");
    } catch (err) {
      console.error("Failed to parse embedded QC manifest:", err);
      return { schema_version: "1.0.0", project: "the_neural_wars_qc", assets: [] };
    }
  }

  function storageKey(payload) {
    return "nw_qc_state_v1::" + (payload.manifest_id || payload.project || "default");
  }

  function loadSavedState(key) {
    try {
      var raw = window.localStorage.getItem(key);
      if (!raw) return null;
      return JSON.parse(raw);
    } catch (_err) {
      return null;
    }
  }

  function saveState(key, reviewsById, reviewerName) {
    try {
      window.localStorage.setItem(
        key,
        JSON.stringify({
          saved_at: new Date().toISOString(),
          reviewer: reviewerName || "",
          reviews: reviewsById
        })
      );
    } catch (_err) {
      /* localStorage unavailable in restricted mode */
    }
  }

  function normalizeStatus(status) {
    var upper = String(status || "UNREVIEWED").toUpperCase();
    return VALID_STATUSES.indexOf(upper) !== -1 ? upper : "UNREVIEWED";
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatBytes(bytes) {
    var n = Number(bytes || 0);
    if (!isFinite(n) || n <= 0) return "—";
    if (n < 1024) return n + " B";
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
    return (n / (1024 * 1024)).toFixed(2) + " MB";
  }

  function isEditableTarget(target) {
    if (!target) return false;
    var tag = (target.tagName || "").toUpperCase();
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
  }

  function initApp() {
    var payload = getInitialPayload();
    var lsKey = storageKey(payload);
    var saved = loadSavedState(lsKey);

    var assets = Array.isArray(payload.assets) ? payload.assets.slice() : [];
    var reviews = Object.create(null);
    var reviewerName = (saved && saved.reviewer) || payload.reviewer || "Nico";

    function hasOwn(obj, key) {
      return Object.prototype.hasOwnProperty.call(obj, key);
    }

    // Seed from embedded manifest first
    assets.forEach(function (asset) {
      reviews[asset.id] = {
        status: normalizeStatus(asset.status),
        keeper: Boolean(asset.keeper),
        notes: String(asset.notes || ""),
        updated_at: asset.updated_at || null
      };
    });

    // Overlay localStorage state when newer or present
    if (saved && saved.reviews && typeof saved.reviews === "object") {
      Object.keys(saved.reviews).forEach(function (id) {
        if (!hasOwn(reviews, id)) return;
        var entry = saved.reviews[id];
        if (!entry || typeof entry !== "object") return;
        reviews[id] = {
          status: normalizeStatus(entry.status),
          keeper: Boolean(entry.keeper),
          notes: String(entry.notes || ""),
          updated_at: entry.updated_at || reviews[id].updated_at
        };
      });
    }

    var state = {
      statusFilter: "ALL",
      keepersOnly: false,
      sceneFilter: "ALL",
      mediaFilter: "ALL",
      searchQuery: "",
      selectedIndex: 0,
      detailOpen: false,
      filteredAssets: []
    };

    // DOM refs
    var gridEl = document.getElementById("qc-grid");
    var emptyEl = document.getElementById("qc-empty");
    var statsEl = document.getElementById("qc-stats");
    var progressFillEl = document.getElementById("qc-progress-fill");
    var progressTextEl = document.getElementById("qc-progress-text");
    var searchInput = document.getElementById("qc-search");
    var sceneSelect = document.getElementById("qc-scene-filter");
    var mediaSelect = document.getElementById("qc-media-filter");
    var keepersBtn = document.getElementById("qc-keepers-toggle");
    var reviewerInput = document.getElementById("qc-reviewer");
    var exportBtn = document.getElementById("qc-export-btn");
    var importBtn = document.getElementById("qc-import-btn");
    var importFileInput = document.getElementById("qc-import-file");
    var resetBtn = document.getElementById("qc-reset-btn");
    var toastEl = document.getElementById("qc-toast");

    // Lightbox / Detail Inspector refs
    var modalEl = document.getElementById("qc-modal");
    var modalMediaEl = document.getElementById("qc-modal-media");
    var modalTitleEl = document.getElementById("qc-modal-title");
    var modalMetaEl = document.getElementById("qc-modal-meta");
    var modalNotesEl = document.getElementById("qc-modal-notes");
    var modalKeeperBtn = document.getElementById("qc-modal-keeper");
    var modalCloseBtn = document.getElementById("qc-modal-close");
    var modalPrevBtn = document.getElementById("qc-modal-prev");
    var modalNextBtn = document.getElementById("qc-modal-next");
    var modalCounterEl = document.getElementById("qc-modal-counter");

    if (reviewerInput) {
      reviewerInput.value = reviewerName;
      reviewerInput.addEventListener("input", function () {
        reviewerName = reviewerInput.value.trim() || "Nico";
        saveState(lsKey, reviews, reviewerName);
      });
    }

    // Populate scenes dropdown
    if (sceneSelect) {
      var seenScenes = Object.create(null);
      assets.forEach(function (a) {
        if (a.scene) seenScenes[a.scene] = true;
      });
      Object.keys(seenScenes)
        .sort()
        .forEach(function (sc) {
          var opt = document.createElement("option");
          opt.value = sc;
          opt.textContent = sc;
          sceneSelect.appendChild(opt);
        });
    }

    var toastTimer = null;
    function showToast(msg) {
      if (!toastEl) return;
      toastEl.textContent = msg;
      toastEl.classList.add("is-visible");
      if (toastTimer) window.clearTimeout(toastTimer);
      toastTimer = window.setTimeout(function () {
        toastEl.classList.remove("is-visible");
      }, 2200);
    }

    function getReview(assetId) {
      return reviews[assetId] || { status: "UNREVIEWED", keeper: false, notes: "", updated_at: null };
    }

    function setAssetStatus(assetId, newStatus) {
      if (!reviews[assetId]) return;
      reviews[assetId].status = normalizeStatus(newStatus);
      reviews[assetId].updated_at = new Date().toISOString();
      saveState(lsKey, reviews, reviewerName);
      render();
      showToast(assetId + " → " + STATUS_LABELS[reviews[assetId].status]);
    }

    function toggleKeeper(assetId) {
      if (!reviews[assetId]) return;
      reviews[assetId].keeper = !reviews[assetId].keeper;
      reviews[assetId].updated_at = new Date().toISOString();
      saveState(lsKey, reviews, reviewerName);
      render();
      showToast(assetId + (reviews[assetId].keeper ? " ★ Keeper" : " ☆ Keeper removed"));
    }

    function setNotes(assetId, text) {
      if (!reviews[assetId]) return;
      reviews[assetId].notes = text;
      reviews[assetId].updated_at = new Date().toISOString();
      saveState(lsKey, reviews, reviewerName);
    }

    function computeFilteredAssets() {
      var q = state.searchQuery.trim().toLowerCase();
      return assets.filter(function (asset) {
        var rev = getReview(asset.id);
        if (state.statusFilter !== "ALL" && rev.status !== state.statusFilter) return false;
        if (state.keepersOnly && !rev.keeper) return false;
        if (state.sceneFilter !== "ALL" && (asset.scene || "") !== state.sceneFilter) return false;
        if (state.mediaFilter !== "ALL" && asset.media_type !== state.mediaFilter) return false;
        if (q) {
          var hay = [
            asset.id,
            asset.filename,
            asset.scene,
            asset.shot,
            asset.kind,
            asset.scene_title,
            rev.notes
          ]
            .join(" ")
            .toLowerCase();
          if (hay.indexOf(q) === -1) return false;
        }
        return true;
      });
    }

    function renderStats() {
      var counts = {
        ALL: assets.length,
        PASS: 0,
        PASS_WITH_NOTES: 0,
        FAIL: 0,
        UNREVIEWED: 0,
        KEEPERS: 0
      };
      assets.forEach(function (a) {
        var r = getReview(a.id);
        counts[r.status] = (counts[r.status] || 0) + 1;
        if (r.keeper) counts.KEEPERS += 1;
      });

      var reviewed = counts.ALL - counts.UNREVIEWED;
      var pct = counts.ALL > 0 ? Math.round((reviewed / counts.ALL) * 100) : 0;
      if (progressFillEl) progressFillEl.style.width = pct + "%";
      if (progressTextEl) {
        progressTextEl.textContent =
          reviewed + " / " + counts.ALL + " reviewed (" + pct + "%) · " + counts.KEEPERS + " ★ keepers";
      }

      if (statsEl) {
        statsEl.innerHTML =
          '<span class="kpi kpi-pass">PASS <b>' + counts.PASS + "</b></span>" +
          '<span class="kpi kpi-notes">NOTES <b>' + counts.PASS_WITH_NOTES + "</b></span>" +
          '<span class="kpi kpi-fail">FAIL <b>' + counts.FAIL + "</b></span>" +
          '<span class="kpi kpi-unrev">OPEN <b>' + counts.UNREVIEWED + "</b></span>" +
          '<span class="kpi kpi-keeper">★ <b>' + counts.KEEPERS + "</b></span>";
      }

      // Sync filter pill active states & counts
      var pills = document.querySelectorAll("[data-status-filter]");
      pills.forEach(function (btn) {
        var st = btn.getAttribute("data-status-filter");
        btn.classList.toggle("is-active", st === state.statusFilter);
        var countSpan = btn.querySelector(".pill-count");
        if (countSpan && typeof counts[st] === "number") {
          countSpan.textContent = String(counts[st]);
        }
      });

      if (keepersBtn) {
        keepersBtn.classList.toggle("is-active", state.keepersOnly);
      }
    }

    function renderGrid() {
      state.filteredAssets = computeFilteredAssets();
      if (state.selectedIndex >= state.filteredAssets.length) {
        state.selectedIndex = Math.max(0, state.filteredAssets.length - 1);
      }

      if (!gridEl) return;
      if (state.filteredAssets.length === 0) {
        gridEl.innerHTML = "";
        if (emptyEl) emptyEl.hidden = false;
        return;
      }
      if (emptyEl) emptyEl.hidden = true;

      var html = state.filteredAssets
        .map(function (asset, idx) {
          var rev = getReview(asset.id);
          var isSelected = idx === state.selectedIndex;
          var statusClass = "status-" + rev.status.toLowerCase();
          var mediaHtml = "";
          if (asset.media_type === "video") {
            var posterAttr = asset.poster_src ? ' poster="' + escapeHtml(asset.poster_src) + '"' : "";
            var mediaExt = escapeHtml((asset.ext || "VID").toUpperCase());
            mediaHtml =
              '<video class="tile-media" muted loop playsinline preload="metadata"' +
              posterAttr +
              ' src="' +
              escapeHtml(asset.src) +
              '"></video>' +
              '<span class="media-badge">' +
              mediaExt +
              "</span>";
          } else {
            mediaHtml =
              '<img class="tile-media" loading="lazy" alt="' +
              escapeHtml(asset.filename) +
              '" src="' +
              escapeHtml(asset.src) +
              '" />';
          }

          var notePreview = rev.notes
            ? '<p class="tile-note-preview" title="' + escapeHtml(rev.notes) + '">' + escapeHtml(rev.notes) + "</p>"
            : "";

          return (
            '<article class="qc-tile ' +
            statusClass +
            (isSelected ? " is-selected" : "") +
            '" data-index="' +
            idx +
            '" data-id="' +
            escapeHtml(asset.id) +
            '" tabindex="0">' +
            '  <div class="tile-thumb" data-action="open-detail" data-index="' +
            idx +
            '">' +
            mediaHtml +
            '    <span class="status-chip ' +
            statusClass +
            '">' +
            escapeHtml(STATUS_LABELS[rev.status]) +
            "</span>" +
            '    <button type="button" class="keeper-btn' +
            (rev.keeper ? " is-keeper" : "") +
            '" data-action="toggle-keeper" data-id="' +
            escapeHtml(asset.id) +
            '" title="Toggle Keeper (K)">' +
            (rev.keeper ? "★" : "☆") +
            "</button>" +
            "  </div>" +
            '  <div class="tile-body">' +
            '    <div class="tile-head">' +
            '      <strong class="tile-name" title="' +
            escapeHtml(asset.filename) +
            '">' +
            escapeHtml(asset.filename) +
            "</strong>" +
            '      <span class="tile-tags">' +
            (asset.scene ? '<span class="tag">' + escapeHtml(asset.scene) + "</span>" : "") +
            (asset.kind ? '<span class="tag tag-dim">' + escapeHtml(asset.kind) + "</span>" : "") +
            "      </span>" +
            "    </div>" +
            notePreview +
            '    <div class="tile-actions">' +
            '      <button type="button" class="act act-pass' +
            (rev.status === "PASS" ? " is-on" : "") +
            '" data-action="set-status" data-status="PASS" data-id="' +
            escapeHtml(asset.id) +
            '">1 · Pass</button>' +
            '      <button type="button" class="act act-notes' +
            (rev.status === "PASS_WITH_NOTES" ? " is-on" : "") +
            '" data-action="set-status" data-status="PASS_WITH_NOTES" data-id="' +
            escapeHtml(asset.id) +
            '">2 · Notes</button>' +
            '      <button type="button" class="act act-fail' +
            (rev.status === "FAIL" ? " is-on" : "") +
            '" data-action="set-status" data-status="FAIL" data-id="' +
            escapeHtml(asset.id) +
            '">3 · Fail</button>' +
            "    </div>" +
            "  </div>" +
            "</article>"
          );
        })
        .join("\n");

      gridEl.innerHTML = html;

      // Hover autoplay for muted looping video previews
      gridEl.querySelectorAll("video.tile-media").forEach(function (vid) {
        var tile = vid.closest(".qc-tile");
        if (!tile) return;
        tile.addEventListener("mouseenter", function () {
          var p = vid.play();
          if (p && typeof p.catch === "function") p.catch(function () {});
        });
        tile.addEventListener("mouseleave", function () {
          vid.pause();
        });
      });
    }

    function renderModal() {
      if (!modalEl) return;
      if (!state.detailOpen || state.filteredAssets.length === 0) {
        modalEl.hidden = true;
        if (modalMediaEl) {
          modalMediaEl.innerHTML = "";
          modalMediaEl.removeAttribute("data-current-id");
        }
        return;
      }

      var asset = state.filteredAssets[state.selectedIndex];
      if (!asset) {
        modalEl.hidden = true;
        if (modalMediaEl) {
          modalMediaEl.innerHTML = "";
          modalMediaEl.removeAttribute("data-current-id");
        }
        return;
      }

      var rev = getReview(asset.id);
      modalEl.hidden = false;

      if (modalTitleEl) {
        modalTitleEl.textContent = asset.filename;
      }
      if (modalCounterEl) {
        modalCounterEl.textContent =
          state.selectedIndex + 1 + " / " + state.filteredAssets.length;
      }

      if (modalMediaEl) {
        var currentSrc = modalMediaEl.getAttribute("data-current-id");
        if (currentSrc !== asset.id) {
          modalMediaEl.setAttribute("data-current-id", asset.id);
          if (asset.media_type === "video") {
            var posterAttr = asset.poster_src ? ' poster="' + escapeHtml(asset.poster_src) + '"' : "";
            modalMediaEl.innerHTML =
              '<video class="detail-media" controls autoplay muted loop playsinline' +
              posterAttr +
              ' src="' +
              escapeHtml(asset.src) +
              '"></video>';
          } else {
            modalMediaEl.innerHTML =
              '<img class="detail-media" alt="' +
              escapeHtml(asset.filename) +
              '" src="' +
              escapeHtml(asset.src) +
              '" />';
          }
        }
      }

      if (modalMetaEl) {
        var metaBits = [
          "<b>ID:</b> " + escapeHtml(asset.id),
          "<b>Scene:</b> " + escapeHtml(asset.scene || "—"),
          "<b>Shot:</b> " + escapeHtml(asset.shot || "—"),
          "<b>Kind:</b> " + escapeHtml(asset.kind || "—"),
          "<b>Size:</b> " + formatBytes(asset.size_bytes)
        ];
        if (asset.scene_title) metaBits.push("<b>Title:</b> " + escapeHtml(asset.scene_title));
        if (asset.resolution) metaBits.push("<b>Res:</b> " + escapeHtml(asset.resolution));
        if (asset.duration_s) metaBits.push("<b>Dur:</b> " + Number(asset.duration_s).toFixed(1) + "s");
        modalMetaEl.innerHTML = metaBits.join(" &middot; ");
      }

      if (modalKeeperBtn) {
        modalKeeperBtn.classList.toggle("is-keeper", rev.keeper);
        modalKeeperBtn.textContent = rev.keeper ? "★ Keeper" : "☆ Mark Keeper (K)";
      }

      document.querySelectorAll("[data-modal-status]").forEach(function (btn) {
        var st = btn.getAttribute("data-modal-status");
        btn.classList.toggle("is-on", st === rev.status);
      });

      if (modalNotesEl && document.activeElement !== modalNotesEl) {
        modalNotesEl.value = rev.notes || "";
      }
    }

    function render() {
      renderStats();
      renderGrid();
      renderModal();
    }

    function buildExportManifest() {
      var counts = { PASS: 0, PASS_WITH_NOTES: 0, FAIL: 0, UNREVIEWED: 0, KEEPERS: 0 };
      var exportedAssets = assets.map(function (asset) {
        var rev = getReview(asset.id);
        counts[rev.status] = (counts[rev.status] || 0) + 1;
        if (rev.keeper) counts.KEEPERS += 1;
        return Object.assign({}, asset, {
          status: rev.status,
          keeper: rev.keeper,
          notes: rev.notes,
          reviewer: reviewerName,
          updated_at: rev.updated_at
        });
      });

      return {
        schema_version: payload.schema_version || "1.0.0",
        manifest_id: payload.manifest_id || payload.project || "neural_wars_qc",
        project: payload.project || "the_neural_wars_qc",
        title: payload.title || "The Neural Wars — Visual QC",
        reviewer: reviewerName,
        exported_at: new Date().toISOString(),
        ai_disclosure: "Made with AI — visual film drafts directed by Nico Pez",
        summary: {
          total: exportedAssets.length,
          pass: counts.PASS,
          pass_with_notes: counts.PASS_WITH_NOTES,
          fail: counts.FAIL,
          unreviewed: counts.UNREVIEWED,
          keepers: counts.KEEPERS
        },
        assets: exportedAssets
      };
    }

    function exportManifestJson() {
      var data = buildExportManifest();
      var blob = new Blob([JSON.stringify(data, null, 2) + "\n"], {
        type: "application/json"
      });
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a");
      var stamp = new Date().toISOString().slice(0, 10);
      a.href = url;
      a.download = "qc_manifest_" + (data.manifest_id || "review") + "_" + stamp + ".json";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      showToast("Exported QC manifest JSON (" + data.assets.length + " assets)");
    }

    function importManifestObject(imported) {
      if (!imported || typeof imported !== "object") {
        showToast("Invalid manifest JSON");
        return;
      }
      var list = Array.isArray(imported.assets) ? imported.assets : [];
      var updated = 0;
      list.forEach(function (entry) {
        if (!entry || typeof entry !== "object") return;
        var key = entry.id && hasOwn(reviews, entry.id) ? entry.id : null;
        if (!key && entry.rel_path) {
          var byRel = assets.find(function (a) {
            return a.rel_path === entry.rel_path;
          });
          if (byRel) key = byRel.id;
        }
        if (!key && entry.filename) {
          var byName = assets.find(function (a) {
            return a.filename === entry.filename;
          });
          if (byName) key = byName.id;
        }
        if (key && hasOwn(reviews, key)) {
          reviews[key] = {
            status: normalizeStatus(entry.status),
            keeper: Boolean(entry.keeper),
            notes: String(entry.notes || ""),
            updated_at: entry.updated_at || new Date().toISOString()
          };
          updated += 1;
        }
      });
      if (imported.reviewer && reviewerInput) {
        reviewerName = String(imported.reviewer);
        reviewerInput.value = reviewerName;
      }
      saveState(lsKey, reviews, reviewerName);
      render();
      showToast("Imported " + updated + " asset review(s)");
    }

    // Event bindings: filters
    document.querySelectorAll("[data-status-filter]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.statusFilter = btn.getAttribute("data-status-filter") || "ALL";
        state.selectedIndex = 0;
        render();
      });
    });

    if (keepersBtn) {
      keepersBtn.addEventListener("click", function () {
        state.keepersOnly = !state.keepersOnly;
        state.selectedIndex = 0;
        render();
      });
    }

    if (sceneSelect) {
      sceneSelect.addEventListener("change", function () {
        state.sceneFilter = sceneSelect.value || "ALL";
        state.selectedIndex = 0;
        render();
      });
    }

    if (mediaSelect) {
      mediaSelect.addEventListener("change", function () {
        state.mediaFilter = mediaSelect.value || "ALL";
        state.selectedIndex = 0;
        render();
      });
    }

    if (searchInput) {
      searchInput.addEventListener("input", function () {
        state.searchQuery = searchInput.value || "";
        state.selectedIndex = 0;
        render();
      });
    }

    // Event delegation on grid
    if (gridEl) {
      gridEl.addEventListener("click", function (ev) {
        var actionEl = ev.target.closest("[data-action]");
        if (actionEl) {
          ev.stopPropagation();
          var act = actionEl.getAttribute("data-action");
          if (act === "set-status") {
            setAssetStatus(actionEl.getAttribute("data-id"), actionEl.getAttribute("data-status"));
            return;
          }
          if (act === "toggle-keeper") {
            toggleKeeper(actionEl.getAttribute("data-id"));
            return;
          }
          if (act === "open-detail") {
            state.selectedIndex = Number(actionEl.getAttribute("data-index") || 0);
            state.detailOpen = true;
            render();
            return;
          }
        }
        var tile = ev.target.closest(".qc-tile");
        if (tile) {
          state.selectedIndex = Number(tile.getAttribute("data-index") || 0);
          render();
        }
      });
    }

    // Modal controls
    if (modalCloseBtn) {
      modalCloseBtn.addEventListener("click", function () {
        state.detailOpen = false;
        renderModal();
      });
    }
    if (modalEl) {
      modalEl.addEventListener("click", function (ev) {
        if (ev.target === modalEl) {
          state.detailOpen = false;
          renderModal();
        }
      });
    }
    if (modalPrevBtn) {
      modalPrevBtn.addEventListener("click", function () {
        if (state.filteredAssets.length === 0) return;
        state.selectedIndex =
          (state.selectedIndex - 1 + state.filteredAssets.length) % state.filteredAssets.length;
        render();
      });
    }
    if (modalNextBtn) {
      modalNextBtn.addEventListener("click", function () {
        if (state.filteredAssets.length === 0) return;
        state.selectedIndex = (state.selectedIndex + 1) % state.filteredAssets.length;
        render();
      });
    }
    if (modalKeeperBtn) {
      modalKeeperBtn.addEventListener("click", function () {
        var asset = state.filteredAssets[state.selectedIndex];
        if (asset) toggleKeeper(asset.id);
      });
    }
    document.querySelectorAll("[data-modal-status]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var asset = state.filteredAssets[state.selectedIndex];
        if (asset) setAssetStatus(asset.id, btn.getAttribute("data-modal-status"));
      });
    });
    if (modalNotesEl) {
      modalNotesEl.addEventListener("input", function () {
        var asset = state.filteredAssets[state.selectedIndex];
        if (asset) {
          setNotes(asset.id, modalNotesEl.value);
          renderGrid();
        }
      });
    }

    // Export / Import / Reset
    if (exportBtn) exportBtn.addEventListener("click", exportManifestJson);
    if (importBtn && importFileInput) {
      importBtn.addEventListener("click", function () {
        importFileInput.value = "";
        importFileInput.click();
      });
      importFileInput.addEventListener("change", function () {
        var file = importFileInput.files && importFileInput.files[0];
        if (!file) return;
        var reader = new FileReader();
        reader.onload = function () {
          try {
            importManifestObject(JSON.parse(String(reader.result || "{}")));
          } catch (_err) {
            showToast("Failed to parse imported JSON");
          }
        };
        reader.readAsText(file);
      });
    }
    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        if (!window.confirm("Reset local browser review edits back to the embedded manifest?")) {
          return;
        }
        try {
          window.localStorage.removeItem(lsKey);
        } catch (_err) {
          /* ignore */
        }
        assets.forEach(function (asset) {
          reviews[asset.id] = {
            status: normalizeStatus(asset.status),
            keeper: Boolean(asset.keeper),
            notes: String(asset.notes || ""),
            updated_at: asset.updated_at || null
          };
        });
        render();
        showToast("Local review state reset");
      });
    }

    // Keyboard shortcuts
    document.addEventListener("keydown", function (ev) {
      if (isEditableTarget(ev.target)) {
        if (ev.key === "Escape") ev.target.blur();
        return;
      }

      if (ev.key === "/") {
        if (searchInput) {
          ev.preventDefault();
          searchInput.focus();
        }
        return;
      }

      if (ev.key === "Escape" && state.detailOpen) {
        ev.preventDefault();
        state.detailOpen = false;
        renderModal();
        return;
      }

      var list = state.filteredAssets;
      if (list.length === 0) return;

      var current = list[state.selectedIndex];
      var key = ev.key;

      if (key === "1") {
        ev.preventDefault();
        setAssetStatus(current.id, "PASS");
      } else if (key === "2") {
        ev.preventDefault();
        setAssetStatus(current.id, "PASS_WITH_NOTES");
      } else if (key === "3") {
        ev.preventDefault();
        setAssetStatus(current.id, "FAIL");
      } else if (key === "0") {
        ev.preventDefault();
        setAssetStatus(current.id, "UNREVIEWED");
      } else if (key === "k" || key === "K") {
        ev.preventDefault();
        toggleKeeper(current.id);
      } else if (key === "j" || key === "J" || key === "ArrowRight" || key === "ArrowDown") {
        ev.preventDefault();
        state.selectedIndex = (state.selectedIndex + 1) % list.length;
        render();
        scrollSelectedIntoView();
      } else if (key === "p" || key === "P" || key === "ArrowLeft" || key === "ArrowUp") {
        ev.preventDefault();
        state.selectedIndex = (state.selectedIndex - 1 + list.length) % list.length;
        render();
        scrollSelectedIntoView();
      } else if (key === "Enter") {
        ev.preventDefault();
        state.detailOpen = !state.detailOpen;
        renderModal();
      }
    });

    function scrollSelectedIntoView() {
      if (state.detailOpen || !gridEl) return;
      var sel = gridEl.querySelector('.qc-tile[data-index="' + state.selectedIndex + '"]');
      if (sel && typeof sel.scrollIntoView === "function") {
        sel.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    }

    render();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initApp);
  } else {
    initApp();
  }
})();
