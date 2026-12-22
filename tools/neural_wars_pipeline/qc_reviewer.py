#!/usr/bin/env python3
"""Local Visual QC & Contact-Sheet Reviewer Generator for The Neural Wars FILM.

Scans a directory of image/video renders (plus optional existing QC manifest
JSON and/or FILM ledger.json) and produces a self-contained static HTML/JS
contact-sheet & detail review app with zero external CDNs or backend required.

Also supports programmatic & CLI round-trip manifest merging so Nico and
Director Neural can export/import review verdicts cleanly across regeneration
cycles.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import html
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import quote

TOOL_NAME = "neural-wars-qc-reviewer"
TOOL_VERSION = "1.0.0"
SCHEMA_VERSION = "1.0.0"

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})
VIDEO_EXTENSIONS = frozenset({".mp4", ".webm", ".mov", ".m4v"})
VALID_STATUSES = frozenset({"UNREVIEWED", "PASS", "PASS_WITH_NOTES", "FAIL"})

SCENE_SHOT_RE = re.compile(
    r"(?P<scene>[A-Z]{2,4}-S\d{2}[A-Z]?)(?:[-_](?P<tail>[A-Za-z0-9_-]+))?",
    re.IGNORECASE,
)


@dataclasses.dataclass
class MediaAsset:
    id: str
    filename: str
    rel_path: str
    src: str
    media_type: str  # "image" or "video"
    ext: str
    size_bytes: int
    scene: str = ""
    shot: str = ""
    kind: str = ""
    poster_src: str = ""
    scene_title: str = ""
    resolution: str = ""
    duration_s: float | None = None
    status: str = "UNREVIEWED"
    keeper: bool = False
    notes: str = ""
    reviewer: str = ""
    updated_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def normalize_status(value: Any) -> str:
    s = str(value or "UNREVIEWED").strip().upper()
    return s if s in VALID_STATUSES else "UNREVIEWED"


def parse_scene_shot_tags(filename: str) -> tuple[str, str, str]:
    """Infer (scene, shot, kind) metadata from Neural Wars naming conventions.

    Examples:
      FC-S01-01.jpg       -> ('FC-S01', 'FC-S01-01', 'still')
      FC-S01_cut_v1.mp4   -> ('FC-S01', 'FC-S01_cut_v1', 'scene_cut')
      FC-S01_poster.jpg   -> ('FC-S01', 'FC-S01_poster', 'poster')
      Clip_03_Mileo.mp4   -> ('', 'Clip_03_Mileo', 'video')
    """
    stem = Path(filename).stem
    ext = Path(filename).suffix.lower()
    m = SCENE_SHOT_RE.search(stem)
    scene = m.group("scene").upper() if m else ""
    tail = (m.group("tail") or "").lower() if m else ""

    if "poster" in stem.lower():
        kind = "poster"
    elif "cut" in tail or "cut_v" in stem.lower():
        kind = "scene_cut"
    elif "lock" in stem.lower() or "ref" in stem.lower():
        kind = "lock_ref"
    elif ext in VIDEO_EXTENSIONS:
        kind = "clip"
    else:
        kind = "still"

    return scene, stem, kind


def _to_web_uri(target_path: Path, output_html_path: Path | None, absolute_paths: bool) -> str:
    """Compute a safe URL-encoded src URI for local HTML viewing."""
    if absolute_paths or output_html_path is None:
        return "file://" + quote(target_path.resolve().as_posix(), safe="/:")
    rel = os.path.relpath(target_path.resolve(), output_html_path.resolve().parent)
    posix_rel = Path(rel).as_posix()
    # Never leave ':' unescaped in relative URIs (prevents scheme injection like javascript:...)
    return quote(posix_rel, safe="/._-~")


def _load_ledger_index(
    ledger_path: Path | None,
    *,
    strict: bool = False,
) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """Extract scene titles and shot render specs from FILM/ledger.json."""
    scene_titles: dict[str, str] = {}
    shot_meta: dict[str, dict[str, Any]] = {}
    if ledger_path is None:
        return scene_titles, shot_meta
    if not ledger_path.is_file():
        if strict:
            raise FileNotFoundError(f"Ledger file not found: {ledger_path}")
        return scene_titles, shot_meta
    try:
        data = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        if strict:
            raise ValueError(f"Invalid ledger JSON ({ledger_path}): {exc}") from exc
        return scene_titles, shot_meta

    if not isinstance(data, dict):
        if strict:
            raise ValueError(f"Invalid ledger JSON ({ledger_path}): expected top-level object.")
        return scene_titles, shot_meta

    scenes = data.get("scenes", {})
    if not isinstance(scenes, dict):
        if strict:
            raise ValueError(f"Invalid ledger JSON ({ledger_path}): 'scenes' must be an object.")
        return scene_titles, shot_meta

    for scene_id, sc in scenes.items():
        if not isinstance(sc, dict):
            continue
        if sc.get("title"):
            scene_titles[scene_id.upper()] = str(sc["title"])
        cut = sc.get("cut")
        if isinstance(cut, dict):
            cut_path = str(cut.get("path") or "")
            if cut_path:
                shot_meta[Path(cut_path).stem.upper()] = {
                    "resolution": str(cut.get("resolution") or ""),
                    "duration_s": cut.get("duration_s"),
                }
        cut_ffprobe = sc.get("cut_ffprobe")
        if isinstance(cut_ffprobe, dict):
            shot_meta[f"{scene_id.upper()}_CUT_V1"] = {
                "resolution": str(cut_ffprobe.get("video") or ""),
                "duration_s": cut_ffprobe.get("duration_s"),
            }
        for rend in sc.get("successful_renders", []) or []:
            if isinstance(rend, dict) and rend.get("id"):
                shot_meta[str(rend["id"]).upper()] = {
                    "resolution": str(rend.get("resolution") or ""),
                    "duration_s": rend.get("duration_s"),
                }
    return scene_titles, shot_meta


def scan_media_directory(
    input_dir: Path,
    *,
    output_html_path: Path | None = None,
    recursive: bool = True,
    absolute_paths: bool = False,
    ledger_path: Path | None = None,
    strict_ledger: bool = False,
) -> list[MediaAsset]:
    """Discover image and video renders under input_dir in deterministic order.

    Skips broken symlinks and refuses to traverse symlinks resolving outside input_dir.
    """
    if not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory not found: {input_dir}")

    root_resolved = input_dir.resolve()
    scene_titles, shot_meta = _load_ledger_index(ledger_path, strict=strict_ledger)
    discovered_files: list[Path] = []
    if recursive:
        for root, dirs, files in os.walk(input_dir):
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(".") and not (Path(root) / d).is_symlink()
            )
            for fname in sorted(files):
                fpath = Path(root) / fname
                if fpath.suffix.lower() not in (IMAGE_EXTENSIONS | VIDEO_EXTENSIONS):
                    continue
                if not fpath.is_file():
                    continue
                try:
                    resolved = fpath.resolve(strict=True)
                except OSError:
                    continue
                if not resolved.is_relative_to(root_resolved):
                    continue
                discovered_files.append(fpath)
    else:
        for fpath in sorted(input_dir.iterdir()):
            if fpath.suffix.lower() not in (IMAGE_EXTENSIONS | VIDEO_EXTENSIONS):
                continue
            if not fpath.is_file():
                continue
            try:
                resolved = fpath.resolve(strict=True)
            except OSError:
                continue
            if not resolved.is_relative_to(root_resolved):
                continue
            discovered_files.append(fpath)

    # Index posters/stills so videos automatically get matching poster thumbnails
    poster_by_scene: dict[str, str] = {}
    still_by_stem: dict[str, str] = {}
    for fpath in discovered_files:
        if fpath.suffix.lower() in IMAGE_EXTENSIONS:
            uri = _to_web_uri(fpath, output_html_path, absolute_paths)
            still_by_stem[fpath.stem.upper()] = uri
            scene, _, kind = parse_scene_shot_tags(fpath.name)
            if scene and kind == "poster":
                poster_by_scene[scene] = uri
            elif scene and scene not in poster_by_scene:
                poster_by_scene[scene] = uri

    assets: list[MediaAsset] = []
    used_ids: set[str] = set()
    for fpath in discovered_files:
        ext = fpath.suffix.lower()
        media_type = "video" if ext in VIDEO_EXTENSIONS else "image"
        rel_path = fpath.resolve().relative_to(root_resolved).as_posix()
        scene, shot, kind = parse_scene_shot_tags(fpath.name)
        src = _to_web_uri(fpath, output_html_path, absolute_paths)

        poster_src = ""
        if media_type == "video":
            poster_src = still_by_stem.get(fpath.stem.upper(), "") or poster_by_scene.get(scene, "")

        meta = shot_meta.get(fpath.stem.upper(), {})
        base_id = rel_path.replace("/", "__")
        asset_id = base_id
        if asset_id in used_ids:
            suffix = hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:6]
            asset_id = f"{base_id}__{suffix}"
        used_ids.add(asset_id)
        assets.append(
            MediaAsset(
                id=asset_id,
                filename=fpath.name,
                rel_path=rel_path,
                src=src,
                media_type=media_type,
                ext=ext.lstrip("."),
                size_bytes=fpath.stat().st_size,
                scene=scene,
                shot=shot,
                kind=kind,
                poster_src=poster_src,
                scene_title=scene_titles.get(scene, ""),
                resolution=str(meta.get("resolution") or ""),
                duration_s=meta.get("duration_s"),
            )
        )

    return assets


def merge_manifests(
    assets: Sequence[MediaAsset],
    existing_manifest: dict[str, Any] | None,
    *,
    title: str = "The Neural Wars — Visual QC & Contact Sheet",
    project: str = "the_neural_wars_qc",
    manifest_id: str | None = None,
    reviewer: str | None = None,
) -> dict[str, Any]:
    """Merge freshly scanned media assets with an existing exported QC manifest.

    Preserves status, keeper flag, notes, reviewer, and updated_at for matching
    assets (matched by `id`, then `rel_path`, then `filename`). Unmatched legacy
    entries (including prior `archived_reviews`) are retained under
    `archived_reviews` so zero review work is ever lost across regen cycles.
    """
    existing_by_id: dict[str, dict[str, Any]] = {}
    existing_by_rel: dict[str, dict[str, Any]] = {}
    existing_by_name: dict[str, dict[str, Any]] = {}
    effective_reviewer = reviewer or "Nico"

    prior_entries: list[dict[str, Any]] = []
    if isinstance(existing_manifest, dict):
        if reviewer is None and existing_manifest.get("reviewer"):
            effective_reviewer = str(existing_manifest["reviewer"])
        for bucket in ("assets", "archived_reviews"):
            for entry in existing_manifest.get(bucket, []) or []:
                if not isinstance(entry, dict):
                    continue
                prior_entries.append(entry)
                if entry.get("id") and str(entry["id"]) not in existing_by_id:
                    existing_by_id[str(entry["id"])] = entry
                if entry.get("rel_path") and str(entry["rel_path"]) not in existing_by_rel:
                    existing_by_rel[str(entry["rel_path"])] = entry
                if entry.get("filename") and str(entry["filename"]) not in existing_by_name:
                    existing_by_name[str(entry["filename"])] = entry

    matched_existing_ids: set[str] = set()
    merged_assets: list[dict[str, Any]] = []
    counts = {"PASS": 0, "PASS_WITH_NOTES": 0, "FAIL": 0, "UNREVIEWED": 0, "KEEPERS": 0}

    for asset in assets:
        row = asset.to_dict()
        prev = (
            existing_by_id.get(asset.id)
            or existing_by_rel.get(asset.rel_path)
            or existing_by_name.get(asset.filename)
        )
        if prev is not None:
            if prev.get("id"):
                matched_existing_ids.add(str(prev["id"]))
            row["status"] = normalize_status(prev.get("status"))
            row["keeper"] = bool(prev.get("keeper", False))
            row["notes"] = str(prev.get("notes") or "")
            row["reviewer"] = str(prev.get("reviewer") or effective_reviewer)
            row["updated_at"] = prev.get("updated_at")
        else:
            row["status"] = normalize_status(row.get("status"))
            row["keeper"] = bool(row.get("keeper", False))
            row["notes"] = str(row.get("notes") or "")
            row["reviewer"] = row.get("reviewer") or ""

        counts[row["status"]] += 1
        if row["keeper"]:
            counts["KEEPERS"] += 1
        merged_assets.append(row)

    archived: list[dict[str, Any]] = []
    archived_seen: set[str] = set()
    for entry in prior_entries:
        eid = str(entry.get("id") or "")
        if eid and eid not in matched_existing_ids and eid not in archived_seen:
            if normalize_status(entry.get("status")) != "UNREVIEWED" or entry.get("notes") or entry.get("keeper"):
                archived.append(entry)
                archived_seen.add(eid)

    if not manifest_id:
        digest = hashlib.sha1(
            f"{project}:{title}:{len(merged_assets)}".encode("utf-8")
        ).hexdigest()[:10]
        manifest_id = f"{project}_{digest}"

    return {
        "schema_version": SCHEMA_VERSION,
        "manifest_id": manifest_id,
        "project": project,
        "title": title,
        "reviewer": effective_reviewer,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "ai_disclosure": "Made with AI — visual film drafts directed by Nico Pez",
        "summary": {
            "total": len(merged_assets),
            "pass": counts["PASS"],
            "pass_with_notes": counts["PASS_WITH_NOTES"],
            "fail": counts["FAIL"],
            "unreviewed": counts["UNREVIEWED"],
            "keepers": counts["KEEPERS"],
        },
        "assets": merged_assets,
        "archived_reviews": archived,
    }


def load_reviewer_js() -> str:
    js_path = Path(__file__).resolve().parent / "templates" / "qc_reviewer_app.js"
    return js_path.read_text(encoding="utf-8")


def _safe_json_for_script_tag(data: Any) -> str:
    """Serialize JSON safely for embedding inside an HTML <script> element."""
    raw = json.dumps(data, indent=2, ensure_ascii=False)
    return (
        raw.replace("</", "<\\/")
        .replace("<!--", "<\\!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_review_html(manifest: dict[str, Any]) -> str:
    """Render a completely self-contained static HTML/CSS/JS visual QC app."""
    title_esc = html.escape(str(manifest.get("title") or "The Neural Wars — Visual QC"))
    manifest_json = _safe_json_for_script_tag(manifest)
    app_js = load_reviewer_js().replace("</script>", "<\\/script>")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{title_esc}</title>
<style>
  :root {{
    --bg: #07080d;
    --bg-elev: #0f111a;
    --bg-card: #131623;
    --border: #24293d;
    --border-bright: #3c4666;
    --text: #eef1f8;
    --muted: #9aa3ba;
    --indigo: #3f00ff;
    --cyan: #0080ff;
    --copper: #b87333;
    --amber: #ffbf00;
    --gold: #ffd700;
    --pass: #22c55e;
    --notes: #f59e0b;
    --fail: #ef4444;
    --unrev: #64748b;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: radial-gradient(circle at top right, rgba(75,0,130,0.22), transparent 45%), var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
    line-height: 1.45;
  }}
  button, input, select, textarea {{ font: inherit; color: inherit; }}
  .topbar {{
    position: sticky; top: 0; z-index: 20;
    background: rgba(7,8,13,0.94);
    backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--border);
    padding: 0.9rem 1.4rem;
  }}
  .topbar-row {{
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.85rem;
  }}
  .brand h1 {{
    margin: 0; font-size: 1.15rem; letter-spacing: 0.02em;
  }}
  .kicker {{
    font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.14em; color: var(--amber);
    margin: 0 0 0.15rem;
  }}
  .kpis {{ display: flex; flex-wrap: wrap; gap: 0.45rem; align-items: center; }}
  .kpi {{
    font-size: 0.78rem; padding: 0.25rem 0.55rem; border-radius: 6px;
    background: var(--bg-card); border: 1px solid var(--border);
  }}
  .kpi b {{ margin-left: 0.2rem; }}
  .kpi-pass b {{ color: var(--pass); }}
  .kpi-notes b {{ color: var(--notes); }}
  .kpi-fail b {{ color: var(--fail); }}
  .kpi-keeper b {{ color: var(--gold); }}
  .toolbar-actions {{ display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; }}
  .btn {{
    background: var(--bg-card); border: 1px solid var(--border-bright);
    padding: 0.42rem 0.78rem; border-radius: 7px; cursor: pointer; font-size: 0.84rem;
    transition: border-color 0.15s, background 0.15s;
  }}
  .btn:hover {{ border-color: var(--cyan); background: #181d30; }}
  .btn-primary {{
    background: linear-gradient(135deg, #2b1475, #0057b8);
    border-color: var(--cyan); color: #fff; font-weight: 600;
  }}
  .btn-danger {{ border-color: rgba(239,68,68,0.45); color: #fca5a5; }}
  .progress-wrap {{
    margin-top: 0.7rem; display: flex; align-items: center; gap: 0.75rem;
  }}
  .progress-track {{
    flex: 1; height: 6px; background: #191d2e; border-radius: 999px; overflow: hidden;
  }}
  .progress-fill {{
    height: 100%; width: 0%; background: linear-gradient(90deg, var(--indigo), var(--cyan), var(--amber));
    transition: width 0.2s ease;
  }}
  .progress-text {{ font-size: 0.78rem; color: var(--muted); white-space: nowrap; }}
  .filters {{
    margin-top: 0.75rem; display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center;
  }}
  .pill {{
    background: var(--bg-elev); border: 1px solid var(--border); border-radius: 999px;
    padding: 0.3rem 0.72rem; font-size: 0.8rem; cursor: pointer;
    display: inline-flex; align-items: center; gap: 0.35rem;
  }}
  .pill.is-active {{ border-color: var(--cyan); background: rgba(0,128,255,0.16); color: #fff; }}
  .pill-count {{
    background: rgba(255,255,255,0.08); padding: 0.05rem 0.4rem; border-radius: 999px; font-size: 0.72rem;
  }}
  .input, .select {{
    background: var(--bg-elev); border: 1px solid var(--border); border-radius: 7px;
    padding: 0.38rem 0.65rem; font-size: 0.84rem;
  }}
  .input:focus, .select:focus, textarea:focus {{ outline: 1px solid var(--cyan); border-color: var(--cyan); }}
  .search-input {{ min-width: 220px; flex: 1; max-width: 340px; }}
  .shortcuts-bar {{
    padding: 0.45rem 1.4rem; background: #0c0e16; border-bottom: 1px solid var(--border);
    font-size: 0.76rem; color: var(--muted); display: flex; flex-wrap: wrap; gap: 1rem;
  }}
  kbd {{
    background: #1b2033; border: 1px solid var(--border-bright); border-radius: 4px;
    padding: 0.05rem 0.35rem; font-size: 0.72rem; color: var(--text);
  }}
  main {{ padding: 1.25rem 1.4rem 3rem; }}
  .qc-grid {{
    display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 1rem;
  }}
  .qc-tile {{
    background: var(--bg-card); border: 2px solid var(--border); border-radius: 10px;
    overflow: hidden; display: flex; flex-direction: column; transition: border-color 0.12s, transform 0.12s;
  }}
  .qc-tile.is-selected {{
    border-color: var(--cyan); box-shadow: 0 0 0 2px rgba(0,128,255,0.28);
  }}
  .qc-tile.status-pass {{ border-top: 3px solid var(--pass); }}
  .qc-tile.status-pass_with_notes {{ border-top: 3px solid var(--notes); }}
  .qc-tile.status-fail {{ border-top: 3px solid var(--fail); }}
  .tile-thumb {{
    position: relative; aspect-ratio: 16 / 9; background: #040508; cursor: pointer; overflow: hidden;
  }}
  .tile-media {{
    width: 100%; height: 100%; object-fit: cover; display: block;
  }}
  .status-chip {{
    position: absolute; top: 8px; left: 8px; font-size: 0.7rem; font-weight: 700;
    padding: 0.16rem 0.5rem; border-radius: 5px; background: rgba(7,8,13,0.82);
    border: 1px solid var(--border); text-transform: uppercase; letter-spacing: 0.04em;
  }}
  .status-chip.status-pass {{ color: var(--pass); border-color: var(--pass); }}
  .status-chip.status-pass_with_notes {{ color: var(--notes); border-color: var(--notes); }}
  .status-chip.status-fail {{ color: var(--fail); border-color: var(--fail); }}
  .media-badge {{
    position: absolute; bottom: 8px; left: 8px; font-size: 0.68rem; font-weight: 700;
    padding: 0.12rem 0.42rem; border-radius: 4px; background: rgba(0,128,255,0.85); color: #fff;
  }}
  .keeper-btn {{
    position: absolute; top: 8px; right: 8px; width: 30px; height: 30px; border-radius: 50%;
    border: 1px solid rgba(255,255,255,0.22); background: rgba(7,8,13,0.75);
    color: var(--muted); cursor: pointer; font-size: 1rem; line-height: 1;
  }}
  .keeper-btn.is-keeper {{ color: var(--gold); border-color: var(--gold); background: rgba(184,115,51,0.32); }}
  .tile-body {{ padding: 0.72rem; display: flex; flex-direction: column; gap: 0.5rem; flex: 1; }}
  .tile-head {{ display: flex; justify-content: space-between; align-items: baseline; gap: 0.5rem; }}
  .tile-name {{
    font-size: 0.86rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }}
  .tile-tags {{ display: flex; gap: 0.3rem; flex-shrink: 0; }}
  .tag {{
    font-size: 0.68rem; padding: 0.1rem 0.4rem; border-radius: 4px;
    background: rgba(184,115,51,0.22); color: var(--amber); border: 1px solid rgba(184,115,51,0.45);
  }}
  .tag-dim {{ background: rgba(112,128,144,0.18); color: var(--muted); border-color: var(--border); }}
  .tile-note-preview {{
    margin: 0; font-size: 0.78rem; color: #cbd5e1;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }}
  .tile-actions {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.35rem; margin-top: auto; }}
  .act {{
    background: var(--bg-elev); border: 1px solid var(--border); border-radius: 6px;
    padding: 0.32rem 0.25rem; font-size: 0.74rem; cursor: pointer;
  }}
  .act:hover {{ border-color: var(--border-bright); }}
  .act-pass.is-on {{ background: rgba(34,197,94,0.22); border-color: var(--pass); color: #86efac; font-weight: 600; }}
  .act-notes.is-on {{ background: rgba(245,158,11,0.22); border-color: var(--notes); color: #fde68a; font-weight: 600; }}
  .act-fail.is-on {{ background: rgba(239,68,68,0.22); border-color: var(--fail); color: #fca5a5; font-weight: 600; }}
  .empty-state {{
    text-align: center; padding: 4rem 1rem; color: var(--muted); border: 1px dashed var(--border);
    border-radius: 12px;
  }}
  /* Detail Modal */
  .modal-backdrop {{
    position: fixed; inset: 0; z-index: 50; background: rgba(3,4,8,0.88);
    display: flex; align-items: center; justify-content: center; padding: 1rem;
  }}
  .modal-backdrop[hidden] {{ display: none; }}
  .modal-card {{
    width: min(1160px, 96vw); max-height: 92vh; overflow: auto;
    background: var(--bg-elev); border: 1px solid var(--border-bright); border-radius: 12px;
    display: grid; grid-template-columns: minmax(0, 1.6fr) minmax(280px, 0.9fr);
  }}
  @media (max-width: 860px) {{
    .modal-card {{ grid-template-columns: 1fr; }}
  }}
  .modal-stage {{
    background: #040508; display: flex; align-items: center; justify-content: center; min-height: 360px;
  }}
  .detail-media {{ width: 100%; max-height: 82vh; object-fit: contain; display: block; }}
  .modal-side {{ padding: 1.1rem; display: flex; flex-direction: column; gap: 0.85rem; }}
  .modal-top {{ display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; }}
  .modal-title {{ margin: 0; font-size: 1rem; word-break: break-all; }}
  .modal-meta {{ font-size: 0.8rem; color: var(--muted); line-height: 1.6; }}
  .modal-notes {{
    width: 100%; min-height: 130px; resize: vertical; background: var(--bg);
    border: 1px solid var(--border-bright); border-radius: 8px; padding: 0.65rem; font-size: 0.86rem;
  }}
  .modal-nav {{ display: flex; gap: 0.5rem; align-items: center; justify-content: space-between; margin-top: auto; }}
  .toast {{
    position: fixed; bottom: 1.2rem; right: 1.2rem; z-index: 60;
    background: #171c2e; border: 1px solid var(--cyan); color: #fff;
    padding: 0.55rem 0.9rem; border-radius: 8px; font-size: 0.84rem;
    opacity: 0; transform: translateY(8px); pointer-events: none; transition: opacity 0.16s, transform 0.16s;
  }}
  .toast.is-visible {{ opacity: 1; transform: translateY(0); }}
  footer {{
    border-top: 1px solid var(--border); padding: 1rem 1.4rem; font-size: 0.76rem; color: var(--muted);
    display: flex; justify-content: space-between; flex-wrap: wrap; gap: 0.5rem;
  }}
</style>
</head>
<body>
<header class="topbar">
  <div class="topbar-row">
    <div class="brand">
      <p class="kicker">The Neural Wars &middot; Fractured Code Film QC &middot; Made with AI</p>
      <h1>{title_esc}</h1>
    </div>
    <div id="qc-stats" class="kpis"></div>
    <div class="toolbar-actions">
      <label style="font-size:0.78rem;color:var(--muted)">Reviewer:
        <input id="qc-reviewer" class="input" type="text" style="width:110px;margin-left:0.25rem" />
      </label>
      <button id="qc-export-btn" type="button" class="btn btn-primary">Export Manifest JSON</button>
      <button id="qc-import-btn" type="button" class="btn">Import Manifest</button>
      <input id="qc-import-file" type="file" accept=".json,application/json" hidden />
      <button id="qc-reset-btn" type="button" class="btn btn-danger" title="Reset localStorage edits">Reset Local</button>
    </div>
  </div>
  <div class="progress-wrap">
    <div class="progress-track"><div id="qc-progress-fill" class="progress-fill"></div></div>
    <span id="qc-progress-text" class="progress-text">0 / 0 reviewed</span>
  </div>
  <div class="filters">
    <button type="button" class="pill is-active" data-status-filter="ALL">All <span class="pill-count">0</span></button>
    <button type="button" class="pill" data-status-filter="PASS">Pass <span class="pill-count">0</span></button>
    <button type="button" class="pill" data-status-filter="PASS_WITH_NOTES">Pass w/ Notes <span class="pill-count">0</span></button>
    <button type="button" class="pill" data-status-filter="FAIL">Fail <span class="pill-count">0</span></button>
    <button type="button" class="pill" data-status-filter="UNREVIEWED">Unreviewed <span class="pill-count">0</span></button>
    <button type="button" id="qc-keepers-toggle" class="pill">★ Keepers</button>
    <select id="qc-scene-filter" class="select" aria-label="Filter by scene">
      <option value="ALL">All Scenes</option>
    </select>
    <select id="qc-media-filter" class="select" aria-label="Filter by media type">
      <option value="ALL">All Media</option>
      <option value="image">Images Only</option>
      <option value="video">Videos Only</option>
    </select>
    <input id="qc-search" class="input search-input" type="search" placeholder="Search filename, scene, shot, notes (/)" />
  </div>
</header>

<div class="shortcuts-bar">
  <span><kbd>1</kbd> Pass</span>
  <span><kbd>2</kbd> Pass w/ Notes</span>
  <span><kbd>3</kbd> Fail</span>
  <span><kbd>0</kbd> Unreviewed</span>
  <span><kbd>K</kbd> Toggle Keeper ★</span>
  <span><kbd>J</kbd>/<kbd>→</kbd> Next</span>
  <span><kbd>P</kbd>/<kbd>←</kbd> Prev</span>
  <span><kbd>Enter</kbd> Detail Inspector</span>
  <span><kbd>/</kbd> Search</span>
</div>

<main>
  <section id="qc-grid" class="qc-grid" aria-label="Visual QC contact sheet"></section>
  <div id="qc-empty" class="empty-state" hidden>No assets match the current filters.</div>
</main>

<div id="qc-modal" class="modal-backdrop" hidden role="dialog" aria-modal="true" aria-label="Asset detail inspector">
  <div class="modal-card">
    <div id="qc-modal-media" class="modal-stage"></div>
    <div class="modal-side">
      <div class="modal-top">
        <h2 id="qc-modal-title" class="modal-title"></h2>
        <button id="qc-modal-close" type="button" class="btn">Close (Esc)</button>
      </div>
      <div id="qc-modal-meta" class="modal-meta"></div>
      <div class="tile-actions">
        <button type="button" class="act act-pass" data-modal-status="PASS">1 · Pass</button>
        <button type="button" class="act act-notes" data-modal-status="PASS_WITH_NOTES">2 · Notes</button>
        <button type="button" class="act act-fail" data-modal-status="FAIL">3 · Fail</button>
      </div>
      <button id="qc-modal-keeper" type="button" class="btn">☆ Mark Keeper (K)</button>
      <label style="font-size:0.8rem;color:var(--muted)">Review Notes (auto-saved to localStorage):
        <textarea id="qc-modal-notes" class="modal-notes" placeholder="Face lock, scar side, lighting, coil wrist, regen action..."></textarea>
      </label>
      <div class="modal-nav">
        <button id="qc-modal-prev" type="button" class="btn">&larr; Prev (P)</button>
        <span id="qc-modal-counter" style="font-size:0.82rem;color:var(--muted)">1 / 1</span>
        <button id="qc-modal-next" type="button" class="btn">Next (J) &rarr;</button>
      </div>
    </div>
  </div>
</div>

<div id="qc-toast" class="toast" role="status" aria-live="polite"></div>

<footer>
  <span>Self-contained local QC reviewer &middot; Zero external CDNs &middot; Autosaves in browser localStorage</span>
  <span>Canon v7.1 &middot; Made with AI (visual drafts directed by Nico Pez)</span>
</footer>

<script id="qc-initial-manifest" type="application/json">{manifest_json}</script>
<script>
{app_js}
</script>
</body>
</html>
"""


def _atomic_write_text(dest: Path, content: str) -> None:
    """Write UTF-8 text atomically via a temporary sibling file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".qc_tmp_", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_path, dest)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def generate_qc_review(
    input_dir: Path,
    output_html: Path,
    *,
    existing_manifest_path: Path | None = None,
    ledger_path: Path | None = None,
    export_manifest_path: Path | None = None,
    title: str = "The Neural Wars — Visual QC & Contact Sheet",
    project: str = "the_neural_wars_qc",
    reviewer: str | None = None,
    recursive: bool = True,
    absolute_paths: bool = False,
    overwrite: bool = False,
    strict_ledger: bool = False,
) -> dict[str, Any]:
    """Scan renders, merge optional manifest, and write self-contained HTML (+ optional JSON)."""
    if output_html.is_dir():
        raise ValueError(f"Output HTML path is a directory: {output_html}")
    if output_html.exists() and not overwrite:
        raise FileExistsError(
            f"Output HTML already exists (pass --overwrite to replace): {output_html}"
        )
    if export_manifest_path is not None:
        if export_manifest_path.is_dir():
            raise ValueError(f"Export manifest path is a directory: {export_manifest_path}")
        if export_manifest_path.resolve() == output_html.resolve():
            raise ValueError("--output and --export-manifest cannot point to the same file.")
        if export_manifest_path.exists() and not overwrite:
            raise FileExistsError(
                f"Export manifest already exists (pass --overwrite to replace): {export_manifest_path}"
            )
    if ledger_path is not None:
        ledger_res = ledger_path.resolve()
        if output_html.resolve() == ledger_res or (
            export_manifest_path is not None and export_manifest_path.resolve() == ledger_res
        ):
            raise ValueError("Output path cannot overwrite --ledger file.")

    existing_manifest: dict[str, Any] | None = None
    if existing_manifest_path is not None:
        if not existing_manifest_path.is_file():
            raise FileNotFoundError(f"Manifest file not found: {existing_manifest_path}")
        try:
            raw_manifest = json.loads(existing_manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid manifest JSON ({existing_manifest_path}): {exc}") from exc
        if not isinstance(raw_manifest, dict):
            raise ValueError(
                f"Invalid manifest JSON ({existing_manifest_path}): expected top-level object."
            )
        if "assets" in raw_manifest and not isinstance(raw_manifest["assets"], list):
            raise ValueError(
                f"Invalid manifest JSON ({existing_manifest_path}): 'assets' must be a list."
            )
        existing_manifest = raw_manifest

    assets = scan_media_directory(
        input_dir,
        output_html_path=output_html,
        recursive=recursive,
        absolute_paths=absolute_paths,
        ledger_path=ledger_path,
        strict_ledger=strict_ledger,
    )
    manifest = merge_manifests(
        assets,
        existing_manifest,
        title=title,
        project=project,
        reviewer=reviewer,
    )

    _atomic_write_text(output_html, render_review_html(manifest))

    if export_manifest_path is not None:
        _atomic_write_text(
            export_manifest_path,
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        )

    return manifest


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qc_reviewer",
        description="Generate a self-contained static HTML/JS Visual QC & Contact-Sheet Reviewer.",
    )
    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"{TOOL_NAME} {TOOL_VERSION}",
    )
    parser.add_argument(
        "--input-dir",
        "-i",
        type=Path,
        required=True,
        help="Directory containing image/video renders to review.",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        required=True,
        help="Output path for the generated self-contained HTML review app.",
    )
    parser.add_argument(
        "--manifest",
        "-m",
        type=Path,
        default=None,
        help="Optional existing QC manifest JSON to pre-load and merge verdicts/notes.",
    )
    parser.add_argument(
        "--export-manifest",
        type=Path,
        default=None,
        help="Optional path to also write the merged manifest JSON.",
    )
    parser.add_argument(
        "--ledger",
        type=Path,
        default=None,
        help="Optional path to FILM/ledger.json to enrich scene titles & render specs.",
    )
    parser.add_argument(
        "--title",
        default="The Neural Wars — Visual QC & Contact Sheet",
        help="Header title displayed in the generated review app.",
    )
    parser.add_argument(
        "--project",
        default="the_neural_wars_qc",
        help="Project identifier (scopes browser localStorage key).",
    )
    parser.add_argument(
        "--reviewer",
        default=None,
        help="Default reviewer name (inherits existing --manifest reviewer or 'Nico' if omitted).",
    )
    parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only scan top-level files inside --input-dir.",
    )
    parser.add_argument(
        "--absolute-paths",
        action="store_true",
        help="Emit file:// absolute media URIs instead of paths relative to the output HTML.",
    )
    parser.add_argument(
        "--overwrite",
        "-f",
        action="store_true",
        help="Allow overwriting existing --output or --export-manifest files.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return 0 if code == 0 else 2

    if not args.input_dir.is_dir():
        print(f"Error: input directory not found: {args.input_dir}", file=sys.stderr)
        return 2
    if args.manifest is not None and not args.manifest.is_file():
        print(f"Error: manifest file not found: {args.manifest}", file=sys.stderr)
        return 2
    if args.ledger is not None and not args.ledger.is_file():
        print(f"Error: ledger file not found: {args.ledger}", file=sys.stderr)
        return 2

    try:
        manifest = generate_qc_review(
            input_dir=args.input_dir,
            output_html=args.output,
            existing_manifest_path=args.manifest,
            ledger_path=args.ledger,
            export_manifest_path=args.export_manifest,
            title=args.title,
            project=args.project,
            reviewer=args.reviewer,
            recursive=not args.no_recursive,
            absolute_paths=args.absolute_paths,
            overwrite=args.overwrite,
            strict_ledger=args.ledger is not None,
        )
    except (FileNotFoundError, FileExistsError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    summary = manifest["summary"]
    if summary["total"] == 0:
        print(f"Warning: no image/video assets found under {args.input_dir}", file=sys.stderr)
    print(
        f"Generated QC reviewer: {args.output} "
        f"(assets={summary['total']}, pass={summary['pass']}, "
        f"notes={summary['pass_with_notes']}, fail={summary['fail']}, "
        f"unreviewed={summary['unreviewed']}, keepers={summary['keepers']})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
