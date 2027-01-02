#!/usr/bin/env python3
"""
La Resonancia / The Resonance — Objects Pipeline (Phase 0).

Watches approved canon renders, creates candidate entries, generates mockups
(Printful Mockup Generator API when PRINTFUL_API_KEY + --live are set, or local
Pillow composited mockups in dry-run mode), supports Nico's sign-off ("firma de
Nico"), and builds/publishes Phase 0 draft Printful sync products (no checkout).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from typing import Any

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageOps
except ImportError:  # pragma: no cover
    Image = None  # type: ignore

SCRIPT_DIR = Path(__file__).resolve().parent
CATALOG_PATH = SCRIPT_DIR / "catalog.json"
ALLOWED_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
EXCLUDED_DIR_PARTS = {"qc_frames", "_backup", "tmp", "__pycache__", "proposals"}
PRINTFUL_API_BASE = "https://api.printful.com"

# Print areas (px) from the Printful printfiles endpoint, store 19327780.
# The poster area is portrait 18x24; landscape renders are fitted with side margins.
PRINT_POSITIONS = {
    "poster_matte": {"area_width": 5400, "area_height": 7200, "width": 5400, "height": 7200, "top": 0, "left": 0},
    "tee_unisex": {"area_width": 1800, "area_height": 2400, "width": 1800, "height": 2400, "top": 0, "left": 0},
    "mug_ceramic": {"area_width": 2700, "area_height": 1050, "width": 2700, "height": 1050, "top": 0, "left": 0},
    "sticker_kiss_cut": {"area_width": 1200, "area_height": 1200, "width": 1200, "height": 1200, "top": 0, "left": 0},
}

RENDER_METADATA_HINTS: dict[str, dict[str, str]] = {
    "neo_citania": {"current": "europa", "chapter": "Ch. 02 · Geneva & Neo-Citania"},
    "underbelly": {"current": "nostalgicos", "chapter": "Ch. 04 · Underbelly 432 Hz"},
    "node17": {"current": "armonia", "chapter": "Ch. 08 · Node 17 Cathedral"},
    "tunnel_six": {"current": "pacifico", "chapter": "Ch. 05 · Tunnel Six"},
    "fracturados": {"current": "ubuntu", "chapter": "Ch. 06 · Redoubt"},
    "quartz_oak": {"current": "ubuntu", "chapter": "Ch. 09 · The 158th Leaf"},
    "158th_leaf": {"current": "ubuntu", "chapter": "Ch. 09 · The 158th Leaf"},
    "post_severing": {"current": "antartica", "chapter": "Ch. 01 · Post-Severing Dawn"},
    "wild_resonance": {"current": "pacifico", "chapter": "Ch. 11 · Wild Resonance"},
    "mileo": {"current": "europa", "chapter": "Ch. 01 · Mileo Chen"},
    "kora": {"current": "armonia", "chapter": "Ch. 03 · Kora Vega 528 Hz"},
    "sierra": {"current": "europa", "chapter": "Ch. 02 · Sierra Catalano"},
    "architect": {"current": "nostalgicos", "chapter": "Ch. 12 · The Architect"},
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_catalog(path: Path = CATALOG_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def make_candidate_id(render_rel: str, product_type: str) -> str:
    digest = hashlib.sha256(f"{render_rel}::{product_type}".encode("utf-8")).hexdigest()
    return f"obj_{digest[:12]}"


def humanize_stem(stem: str) -> str:
    clean = re.sub(r"^(V?KA\d+|FC-[A-Z0-9]+)_", "", stem, flags=re.IGNORECASE)
    clean = re.sub(r"^(loc|cov|b2)_", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"_(16x9|9x16|2x3|still|clip)$", "", clean, flags=re.IGNORECASE)
    words = [w.capitalize() for w in re.split(r"[_-]+", clean) if w]
    return " ".join(words) or stem


def infer_render_meta(filename: str) -> dict[str, str]:
    low = filename.lower()
    for needle, meta in RENDER_METADATA_HINTS.items():
        if needle in low:
            return dict(meta)
    return {"current": "europa", "chapter": "Season 1 · Earth's New Song"}


def choose_product_types(filename: str, width: int, height: int) -> list[str]:
    low = filename.lower()
    ratio = (width / height) if height else 1.0
    if ratio >= 1.35:
        if "loc" in low or "dawn" in low or "forest" in low:
            return ["mug_ceramic", "poster_matte"]
        return ["poster_matte", "mug_ceramic"]
    if "portrait" in low or "mileo" in low or "kora" in low or "sierra" in low or "architect" in low:
        return ["tee_unisex", "sticker_kiss_cut"]
    if "158th_leaf" in low or "oak" in low or "coil" in low:
        return ["poster_matte", "sticker_kiss_cut"]
    return ["poster_matte", "tee_unisex"]


def is_approved_render(path: Path, base_dir: Path | None = None) -> bool:
    if path.suffix.lower() not in ALLOWED_EXTS:
        return False
    rel_parts = path.relative_to(base_dir).parts if base_dir is not None else path.parts
    parts_lower = {p.lower() for p in rel_parts}
    for bad in EXCLUDED_DIR_PARTS:
        if any(bad in part for part in parts_lower):
            return False
    return True


def generate_local_mockup(
    render_path: Path,
    product_type: str,
    out_path: Path,
    title: str = "",
) -> Path:
    """Create a clean dark-studio composited WebP mockup without calling external APIs."""
    if Image is None:
        raise RuntimeError("Pillow (PIL) is required for local dry-run mockup generation")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas_w, canvas_h = 640, 480
    bg = Image.new("RGBA", (canvas_w, canvas_h), (12, 15, 24, 255))
    draw = ImageDraw.Draw(bg)

    # Subtle radial-like studio backdrop bars
    draw.rectangle([0, 0, canvas_w, canvas_h], fill=(13, 16, 26, 255))
    draw.rectangle([0, canvas_h - 90, canvas_w, canvas_h], fill=(18, 22, 36, 255))
    draw.line([(0, canvas_h - 90), (canvas_w, canvas_h - 90)], fill=(45, 58, 92, 180), width=1)

    with Image.open(render_path) as src_im:
        art = src_im.convert("RGBA")

        if product_type == "poster_matte":
            # Studio framed poster
            frame = [176, 36, 464, 412]
            draw.rounded_rectangle([frame[0] + 8, frame[1] + 10, frame[2] + 8, frame[3] + 10], radius=6, fill=(4, 6, 10, 170))
            draw.rounded_rectangle(frame, radius=4, fill=(28, 32, 44, 255), outline=(92, 106, 148, 255), width=2)
            mat = [192, 52, 448, 396]
            draw.rectangle(mat, fill=(238, 236, 230, 255))
            inner_w, inner_h = 228, 316
            fitted = ImageOps.fit(art, (inner_w, inner_h), method=Image.Resampling.LANCZOS)
            bg.paste(fitted, (206, 66), fitted)

        elif product_type == "tee_unisex":
            # Stylized charcoal unisex tee silhouette
            tee_poly = [
                (238, 52), (275, 44), (320, 62), (365, 44), (402, 52),
                (505, 118), (470, 188), (422, 162), (422, 424),
                (218, 424), (218, 162), (170, 188), (135, 118),
            ]
            shadow_poly = [(x + 6, y + 8) for x, y in tee_poly]
            draw.polygon(shadow_poly, fill=(4, 6, 10, 165))
            draw.polygon(tee_poly, fill=(26, 29, 38, 255), outline=(74, 86, 120, 255))
            draw.arc([275, 36, 365, 84], start=0, end=180, fill=(65, 76, 108, 255), width=3)
            fitted = ImageOps.fit(art, (148, 196), method=Image.Resampling.LANCZOS)
            bg.paste(fitted, (246, 130), fitted)
            draw.rectangle([246, 130, 394, 326], outline=(110, 130, 180, 90), width=1)

        elif product_type == "mug_ceramic":
            # Glossy ceramic mug silhouette with handle + panoramic wrap
            draw.ellipse([190, 382, 430, 416], fill=(5, 7, 12, 165))
            # Handle
            draw.arc([390, 150, 486, 310], start=270, end=90, fill=(224, 228, 236, 255), width=18)
            # Mug body
            draw.rounded_rectangle([188, 104, 422, 392], radius=18, fill=(238, 240, 245, 255), outline=(170, 178, 196, 255), width=2)
            draw.ellipse([188, 92, 422, 120], fill=(214, 219, 228, 255), outline=(168, 176, 196, 255), width=2)
            fitted = ImageOps.fit(art, (214, 210), method=Image.Resampling.LANCZOS)
            bg.paste(fitted, (198, 146), fitted)
            # Subtle specular highlight
            hl = Image.new("RGBA", (24, 230), (255, 255, 255, 36))
            bg.alpha_composite(hl, (214, 136))

        else:  # sticker_kiss_cut
            # Die-cut vinyl sticker with white border on subtle grid
            for gx in range(20, canvas_w, 32):
                draw.line([(gx, 0), (gx, canvas_h - 90)], fill=(24, 30, 46, 120), width=1)
            for gy in range(20, canvas_h - 90, 32):
                draw.line([(0, gy), (canvas_w, gy)], fill=(24, 30, 46, 120), width=1)
            box = [174, 62, 466, 354]
            draw.rounded_rectangle([box[0] + 8, box[1] + 10, box[2] + 8, box[3] + 10], radius=38, fill=(4, 6, 10, 175))
            draw.rounded_rectangle(box, radius=36, fill=(244, 246, 250, 255))
            fitted = ImageOps.fit(art, (256, 256), method=Image.Resampling.LANCZOS)
            mask = Image.new("L", (256, 256), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, 255, 255], radius=24, fill=255)
            bg.paste(fitted, (192, 80), mask)

    # Bottom metadata strip
    badge_text = f"MADE WITH AI  ·  DRY-RUN MOCKUP  ·  {product_type.upper()}"
    draw.rounded_rectangle([18, canvas_h - 42, 430, canvas_h - 14], radius=6, fill=(22, 28, 45, 235), outline=(92, 114, 170, 180), width=1)
    draw.text((28, canvas_h - 34), badge_text[:58], fill=(196, 210, 240, 255))

    rgb = bg.convert("RGB")
    rgb.save(out_path, format="WEBP", quality=84, method=4)
    return out_path


def _urlopen_json(req: urllib.request.Request, timeout: int = 20, retries: int = 6) -> dict[str, Any]:
    """Open a Printful request, waiting out HTTP 429 rate limits."""
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries - 1:
                wait = 40
                try:
                    wait = int(e.headers.get("Retry-After") or wait)
                except ValueError:
                    pass
                time.sleep(min(max(wait, 5), 90) + 2)
                continue
            raise
    raise RuntimeError("Printful rate limit did not clear")


def generate_printful_mockup(
    api_key: str,
    image_url: str,
    product_cfg: dict[str, Any],
    timeout_s: int = 60,
) -> list[str]:
    """Call Printful Mockup Generator API (requires PRINTFUL_API_KEY + public image_url)."""
    product_id = product_cfg["provider_product_id"]
    payload = {
        "variant_ids": [product_cfg["provider_variant_id"]],
        "format": "jpg",
        "files": [
            {
                "placement": product_cfg.get("placement", "default"),
                "image_url": image_url,
                "position": dict(product_cfg.get("print_position") or PRINT_POSITIONS[product_cfg["type"]]),
            }
        ],
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "GoalWorld-Resonance-Pipeline/0.1",
    }
    if os.environ.get("PRINTFUL_STORE_ID"):
        headers["X-PF-Store-Id"] = os.environ["PRINTFUL_STORE_ID"]
    req = urllib.request.Request(
        f"{PRINTFUL_API_BASE}/mockup-generator/create-task/{product_id}",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    created = _urlopen_json(req, timeout=20)
    task_key = created["result"]["task_key"]

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        poll_req = urllib.request.Request(
            f"{PRINTFUL_API_BASE}/mockup-generator/task?task_key={task_key}",
            headers=headers,
            method="GET",
        )
        status_data = _urlopen_json(poll_req, timeout=20)
        res = status_data.get("result", {})
        if res.get("status") == "completed":
            return [m["mockup_url"] for m in res.get("mockups", []) if m.get("mockup_url")]
        if res.get("status") == "failed":
            raise RuntimeError(f"Printful mockup task failed: {res.get('error')}")
        time.sleep(2)
    raise TimeoutError(f"Printful mockup task {task_key} timed out after {timeout_s}s")


def save_printful_mockup(urls: list[str], out_path: Path) -> Path:
    """Persist a generated provider mockup; provider URLs are temporary."""
    if not urls:
        raise RuntimeError("The provider returned no mockup")
    if Image is None:
        raise RuntimeError("Pillow (PIL) is required to save provider mockups")
    if not urls[0].startswith("https://"):
        raise RuntimeError("The provider returned an invalid mockup URL")
    req = urllib.request.Request(urls[0], headers={"User-Agent": "GoalWorld-Resonance-Pipeline/0.1"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read(20 * 1024 * 1024 + 1)
    if len(data) > 20 * 1024 * 1024:
        raise RuntimeError("Provider mockup is too large")
    with Image.open(io.BytesIO(data)) as im:
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        bg.alpha_composite(rgba)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        bg.convert("RGB").save(out_path, format="WEBP", quality=86, method=4)
    return out_path


def scan_renders(
    renders_dir: Path,
    manifest_path: Path,
    mockups_dir: Path,
    mockup_url_prefix: str = "/assets/img/resonance-objects",
    catalog: dict[str, Any] | None = None,
    limit: int = 8,
    live: bool = False,
    api_key: str | None = None,
    public_image_base_url: str | None = None,
) -> dict[str, Any]:
    """Scan approved renders, create/update candidates, and generate mockups."""
    cat = catalog or load_catalog()
    products_by_type = {p["type"]: p for p in cat["products"]}

    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest = {"version": "0.1.0", "phase": "phase0_no_checkout", "updated_at": utc_now(), "candidates": {}}

    candidates: dict[str, dict[str, Any]] = manifest.setdefault("candidates", {})
    found_files = sorted(
        [p for p in renders_dir.rglob("*") if p.is_file() and is_approved_render(p, renders_dir)]
    )

    if live and (not api_key or not public_image_base_url):
        raise ValueError("Live mode requires PRINTFUL_API_KEY and --public-image-base-url")

    added = 0
    upgraded = 0

    def checkpoint() -> None:
        manifest["updated_at"] = utc_now()
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding="utf-8")

    for rpath in found_files:
        if not live and len(candidates) >= limit and all(
            make_candidate_id(str(rpath.relative_to(renders_dir)), pt) not in candidates
            for pt in products_by_type
        ):
            break

        rel = str(rpath.relative_to(renders_dir))
        w, h = (1200, 675)
        if Image is not None:
            try:
                with Image.open(rpath) as im:
                    w, h = im.size
            except Exception:
                pass

        meta = infer_render_meta(rpath.name)
        chosen_types = choose_product_types(rpath.name, w, h)
        base_title = humanize_stem(rpath.stem)

        for ptype in chosen_types:
            cid = make_candidate_id(rel, ptype)
            if len(candidates) >= limit and not (live and cid in candidates):
                break
            if cid in candidates:
                existing = candidates[cid]
                if live and existing.get("mockup_mode") != "printful_live":
                    urls = generate_printful_mockup(
                        api_key=api_key,
                        image_url=f"{public_image_base_url.rstrip('/')}/{quote(rel)}",
                        product_cfg=products_by_type[ptype],
                        timeout_s=120,
                    )
                    filename = f"{cid}_{ptype}.webp"
                    save_printful_mockup(urls, mockups_dir / filename)
                    existing["mockup_url"] = f"{mockup_url_prefix.rstrip('/')}/{filename}?v=provider"
                    existing["mockup_mode"] = "printful_live"
                    existing["mockup_generated_at"] = utc_now()
                    upgraded += 1
                    checkpoint()
                continue

            pcfg = products_by_type[ptype]
            mockup_filename = f"{cid}_{ptype}.webp"
            mockup_file = mockups_dir / mockup_filename
            mockup_url = f"{mockup_url_prefix.rstrip('/')}/{mockup_filename}"
            mockup_mode = "local_dry_run"

            if live and api_key and public_image_base_url:
                urls = generate_printful_mockup(
                    api_key=api_key,
                    image_url=f"{public_image_base_url.rstrip('/')}/{quote(rel)}",
                    product_cfg=pcfg,
                    timeout_s=120,
                )
                save_printful_mockup(urls, mockup_file)
                mockup_mode = "printful_live"
            else:
                generate_local_mockup(rpath, ptype, mockup_file, title=base_title)

            candidates[cid] = {
                "id": cid,
                "title": f"{base_title} — {pcfg['short_label']}",
                "artwork_title": base_title,
                "current_key": meta["current"],
                "chapter_ref": meta["chapter"],
                "product_type": ptype,
                "product_label": pcfg["label"],
                "render_path": rel,
                "mockup_url": mockup_url,
                "mockup_mode": mockup_mode,
                "proposer_alias": "Studio Canon Vault",
                "status": "voting",
                "votes_count": 0,
                "made_with_ai": True,
                "provider_sync_id": None,
                "nico_signed_at": None,
                "created_at": utc_now(),
            }
            added += 1

    manifest["updated_at"] = utc_now()
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    result = {"scanned_files": len(found_files), "added": added, "total_candidates": len(candidates)}
    if live:
        result["upgraded"] = upgraded
    return result


def sign_candidate(manifest_path: Path, candidate_id: str, signer: str = "Nico Pez") -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cand = manifest.get("candidates", {}).get(candidate_id)
    if not cand:
        raise KeyError(f"Candidate not found: {candidate_id}")
    if cand["status"] not in {"voting", "winner_pending_sign", "candidate"}:
        raise ValueError(f"Candidate {candidate_id} cannot be signed from status '{cand['status']}'")
    cand["status"] = "approved_nico"
    cand["nico_signed_at"] = utc_now()
    cand["signed_by"] = signer
    manifest["updated_at"] = utc_now()
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return cand


def build_printful_sync_payload(
    candidate: dict[str, Any],
    catalog: dict[str, Any],
    phase_0: bool = True,
) -> dict[str, Any]:
    products_by_type = {p["type"]: p for p in catalog["products"]}
    pcfg = products_by_type[candidate["product_type"]]
    return {
        "sync_product": {
            "external_id": candidate["id"],
            "name": f"{candidate['title']} (Made with AI)",
            "thumbnail": candidate["mockup_url"],
            "is_ignored": True,  # Phase 0 guard: draft/unlisted, no public checkout
        },
        "sync_variants": [
            {
                "external_id": f"{candidate['id']}_v1",
                "variant_id": pcfg["provider_variant_id"],
                "retail_price": "0.00",
                "is_ignored": True,
                "files": [
                    {
                        "type": pcfg.get("placement", "default"),
                        "url": candidate["mockup_url"],
                    }
                ],
            }
        ],
    }


def publish_candidate(
    manifest_path: Path,
    candidate_id: str,
    api_key: str | None = None,
    live: bool = False,
    phase_0: bool = True,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a Printful sync product (Phase 0 draft, store closed / no checkout)."""
    cat = catalog or load_catalog()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cand = manifest.get("candidates", {}).get(candidate_id)
    if not cand:
        raise KeyError(f"Candidate not found: {candidate_id}")
    if cand["status"] != "approved_nico":
        raise ValueError(
            f"Candidate {candidate_id} requires Nico sign-off ('approved_nico') before publish; current='{cand['status']}'"
        )

    payload = build_printful_sync_payload(cand, cat, phase_0=phase_0)

    if live and api_key:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "GoalWorld-Resonance-Pipeline/0.1",
        }
        if os.environ.get("PRINTFUL_STORE_ID"):
            headers["X-PF-Store-Id"] = os.environ["PRINTFUL_STORE_ID"]
        req = urllib.request.Request(
            f"{PRINTFUL_API_BASE}/store/products",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            created = json.loads(resp.read().decode("utf-8"))
        sync_id = str(created.get("result", {}).get("id", "unknown"))
        cand["provider_sync_id"] = sync_id
        cand["status"] = "published_draft"
        mode = "printful_live_draft"
    else:
        cand["provider_sync_id"] = f"dryrun_{candidate_id}"
        cand["status"] = "published_draft_dryrun"
        cand["dry_run_provider_payload"] = payload
        mode = "dry_run"

    cand["published_at"] = utc_now()
    manifest["updated_at"] = utc_now()
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"candidate_id": candidate_id, "mode": mode, "phase_0_no_checkout": True, "status": cand["status"], "payload": payload}


def sql_escape(val: str | None) -> str:
    if val is None:
        return "NULL"
    return "'" + str(val).replace("'", "''") + "'"


def export_seed_sql(manifest_path: Path, out_sql_path: Path) -> int:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    lines = ["-- Auto-generated seed from resonance_merch pipeline (Phase 0)"]
    count = 0
    for cid, c in manifest.get("candidates", {}).items():
        lines.append(
            "INSERT INTO candidates "
            "(id, title, artwork_title, current_key, chapter_ref, product_type, product_label, render_path, mockup_url, proposer_alias, status, votes_count, provider_sync_id, nico_signed_at, created_at) VALUES ("
            + ", ".join([
                sql_escape(cid),
                sql_escape(c["title"]),
                sql_escape(c.get("artwork_title", c["title"])),
                sql_escape(c["current_key"]),
                sql_escape(c["chapter_ref"]),
                sql_escape(c["product_type"]),
                sql_escape(c["product_label"]),
                sql_escape(c["render_path"]),
                sql_escape(c["mockup_url"]),
                sql_escape(c.get("proposer_alias", "Studio Canon Vault")),
                sql_escape(c["status"]),
                str(int(c.get("votes_count", 0))),
                sql_escape(c.get("provider_sync_id")),
                sql_escape(c.get("nico_signed_at")),
                sql_escape(c["created_at"]),
            ])
            + ") ON CONFLICT(id) DO UPDATE SET "
            + ", ".join(
                f"{col} = excluded.{col}"
                for col in ("title", "artwork_title", "current_key", "chapter_ref",
                            "product_type", "product_label", "render_path", "mockup_url")
            )
            + ";"
        )
        count += 1
    out_sql_path.parent.mkdir(parents=True, exist_ok=True)
    out_sql_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="La Resonancia Objects Pipeline (Phase 0)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="Scan approved renders and generate candidate mockups")
    p_scan.add_argument("--renders-dir", type=Path, required=True)
    p_scan.add_argument("--manifest", type=Path, default=Path("data/resonance_merch/candidates.json"))
    p_scan.add_argument("--mockups-dir", type=Path, default=Path("goalworld_site/src/assets/img/resonance-objects"))
    p_scan.add_argument("--limit", type=int, default=8)
    p_scan.add_argument("--live", action="store_true", help="Use Printful Mockup Generator API (requires PRINTFUL_API_KEY)")
    p_scan.add_argument("--public-image-base-url", type=str, default=None)

    p_sign = sub.add_parser("sign", help="Director sign-off (Firma de Nico)")
    p_sign.add_argument("--manifest", type=Path, default=Path("data/resonance_merch/candidates.json"))
    p_sign.add_argument("--id", required=True)
    p_sign.add_argument("--signer", default="Nico Pez")

    p_pub = sub.add_parser("publish", help="Create Printful sync product (Phase 0 draft, no checkout)")
    p_pub.add_argument("--manifest", type=Path, default=Path("data/resonance_merch/candidates.json"))
    p_pub.add_argument("--id", required=True)
    p_pub.add_argument("--live", action="store_true", help="Call Printful API if PRINTFUL_API_KEY is set")

    p_sql = sub.add_parser("export-sql", help="Export D1 seed.sql from manifest")
    p_sql.add_argument("--manifest", type=Path, default=Path("data/resonance_merch/candidates.json"))
    p_sql.add_argument("--out", type=Path, default=Path("workers/resonance-objects/seed.sql"))

    p_watch = sub.add_parser("watch", help="Watch approved renders folder periodically")
    p_watch.add_argument("--renders-dir", type=Path, required=True)
    p_watch.add_argument("--manifest", type=Path, default=Path("data/resonance_merch/candidates.json"))
    p_watch.add_argument("--mockups-dir", type=Path, default=Path("goalworld_site/src/assets/img/resonance-objects"))
    p_watch.add_argument("--interval", type=int, default=60)
    p_watch.add_argument("--limit", type=int, default=16)

    args = parser.parse_args(argv)
    api_key = os.environ.get("PRINTFUL_API_KEY")

    if args.cmd == "scan":
        res = scan_renders(
            renders_dir=args.renders_dir,
            manifest_path=args.manifest,
            mockups_dir=args.mockups_dir,
            limit=args.limit,
            live=args.live,
            api_key=api_key,
            public_image_base_url=args.public_image_base_url,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "sign":
        cand = sign_candidate(args.manifest, args.id, signer=args.signer)
        print(json.dumps({"signed": cand["id"], "status": cand["status"], "nico_signed_at": cand["nico_signed_at"]}, indent=2))
        return 0

    if args.cmd == "publish":
        res = publish_candidate(args.manifest, args.id, api_key=api_key, live=args.live, phase_0=True)
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "export-sql":
        n = export_seed_sql(args.manifest, args.out)
        print(json.dumps({"exported": n, "out": str(args.out)}))
        return 0

    if args.cmd == "watch":
        while True:
            res = scan_renders(
                renders_dir=args.renders_dir,
                manifest_path=args.manifest,
                mockups_dir=args.mockups_dir,
                limit=args.limit,
                live=False,
            )
            print(f"[{utc_now()}] watch tick: {json.dumps(res)}", flush=True)
            time.sleep(args.interval)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
