#!/usr/bin/env python3
"""Generate the per-route Open Graph share cards served from /og/*.jpg.

Every public route of play.goalworld.fun unfurls through one shared brand card
(the goalworld.fun home art), so a shared /reader or /presskit link showed the
generic home image on X/Discord/Telegram. This script derives a 1200x630 card
per route from the canonical art in docs/assets/ (same pattern as
scripts/gen-presskit-thumbs.sh), with the brand's Outfit typography and the
Solana neon palette from the design system.

Re-run only when a source asset or the copy table changes; the outputs are
committed under public/og/ and served statically.

Copy is English-only and honest (English Max Law) — no invented figures,
dates or claims. The copy table lives here on purpose: check-route-meta.mjs
cross-checks every card against the route table in src/seo/routeMeta.json.

Requires: Python 3 + Pillow, and fonttools+brotli to derive the Outfit TTF
from public/fonts/outfit-latin.woff2 (or pass --font /path/to/outfit.ttf).

Usage: python3 scripts/gen-og-cards.py [--font out.ttf] [--check]
  --check: verify committed cards match a fresh regeneration (byte compare
           after JPEG re-encode is unstable, so compare decoded pixels).
"""
import argparse
import hashlib
import os
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
IMG_MASTERS = os.path.join(REPO_ROOT, "docs", "assets", "img")
WEBAPP_IMG = os.path.join(REPO_ROOT, "goalchain_webapp", "public", "assets", "img")
OUT_DIR = os.path.join(REPO_ROOT, "goalchain_webapp", "public", "og")
FONT_WOFF2 = os.path.join(REPO_ROOT, "goalchain_webapp", "public", "fonts", "outfit-latin.woff2")

W, H = 1200, 630
BG = (3, 3, 7)  # #030307 — brand canvas
GREEN = (20, 241, 149)  # #14f195 — Solana neon
WHITE = (255, 255, 255)
DIM = (159, 176, 188)  # muted label gray

# route -> card spec. Titles/taglines mirror the honest copy in
# src/seo/routeMeta.json (the gate cross-checks the essentials).
CARDS = {
    "home": {
        "title": "GoalWorld Play",
        "tagline": "Football Manager on Solana Devnet",
        "url": "play.goalworld.fun",
        "kind": "full",
        "art": (WEBAPP_IMG, "hero-neo-veridia.webp"),
    },
    "estadio": {
        "title": "Stadium Portal",
        "tagline": "Fixtures, live commentary & matchday picks",
        "url": "play.goalworld.fun/estadio",
        "kind": "full",
        "art": (os.path.join(IMG_MASTERS, "stadiums"), "aether_dome.jpg"),
    },
    "club": {
        "title": "My Club & Manager",
        "tagline": "Register your manager, build your squad",
        "url": "play.goalworld.fun/club",
        "kind": "inset",
        "insets": [(os.path.join(IMG_MASTERS, "cards"), "001_lionel_satoshi.webp")],
    },
    "coleccion": {
        "title": "Genesis Squad Gallery",
        "tagline": "Your player-card collection",
        "url": "play.goalworld.fun/coleccion",
        "kind": "inset",
        "insets": [
            (os.path.join(IMG_MASTERS, "cards"), "003_julian_bull-varez.webp"),
            (os.path.join(IMG_MASTERS, "cards"), "001_lionel_satoshi.webp"),
        ],
    },
    "dashboard": {
        "title": "Manager Dashboard",
        "tagline": "Squad, fixtures & matchday results",
        "url": "play.goalworld.fun/dashboard",
        "kind": "full",
        "art": (os.path.join(IMG_MASTERS, "neuralwars"), "loc_kuiper_monolith.jpg"),
    },
    "reader": {
        "title": "Fractured Code",
        "tagline": "Book 1 of The Neural Wars — read free",
        "url": "play.goalworld.fun/reader",
        "kind": "inset",
        "insets": [(os.path.join(IMG_MASTERS, "neuralwars"), "book1_cover_fractured_code.jpg")],
    },
    "presskit": {
        "title": "Clipper & Creator Kit",
        "tagline": "Logos, art & clips for creators",
        "url": "play.goalworld.fun/presskit",
        "kind": "full",
        "art": (
            os.path.join(IMG_MASTERS, "neuralwars", "04_Keyframes_and_Concept_Art"),
            "Keyframe_09_The_432Hz_Core_Pulse_Awakening_Climax.jpg",
        ),
    },
}


def die(msg):
    print(f"gen-og-cards: FAIL — {msg}", file=sys.stderr)
    sys.exit(1)


def load_font_path(explicit):
    if explicit:
        if not os.path.exists(explicit):
            die(f"--font {explicit} not found")
        return explicit
    # Derive a TTF from the committed Outfit woff2 via fonttools (scratch temp).
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        die("fonttools not installed — pip install fonttools brotli, or pass --font outift.ttf")
    if not os.path.exists(FONT_WOFF2):
        die(f"{FONT_WOFF2} not found")
    out = os.path.join(tempfile.gettempdir(), "gen-og-cards-outfit.ttf")
    f = TTFont(FONT_WOFF2)
    f.flavor = None
    f.save(out)
    return out


def font(path, size, weight):
    f = ImageFont.truetype(path, size)
    try:
        f.set_variation_by_axes([weight])
    except Exception:
        pass  # non-variable fallback: render at default weight
    return f


def text_width(f, s):
    return f.getlength(s)


def fit_font(path, size, weight, text, max_w):
    while size > 18 and text_width(font(path, size, weight), text) > max_w:
        size -= 2
    return font(path, size, weight)


def draw_line(draw, xy, f, s, fill, shadow=True):
    x, y = xy
    if shadow:
        draw.text((x, y + 2), s, font=f, fill=(0, 0, 0, 160))
    draw.text((x, y), s, font=f, fill=fill)


def left_scrim():
    """Dark left-to-right scrim so the text block keeps >4.5:1 contrast."""
    scrim = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    px = scrim.load()
    for x in range(W):
        if x <= 780:
            a = int(212 - (212 - 40) * (x / 780) ** 1.25)
        else:
            a = int(40 * (1 - (x - 780) / (W - 780)))
        for y in range(H):
            px[x, y] = (0, 0, 0, a)
    return scrim


def bottom_vignette():
    v = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(v)
    for y in range(H - 140, H):
        a = int(90 * (y - (H - 140)) / 140)
        d.line([(0, y), (W, y)], fill=(0, 0, 0, a))
    return v


def text_block(img, spec, font_path, max_text_w):
    draw = ImageDraw.Draw(img, "RGBA")
    x = 70
    brand = font(font_path, 30, 600)
    title_f = fit_font(font_path, 62, 800, spec["title"], max_text_w)
    tag_f = fit_font(font_path, 31, 600, spec["tagline"], max_text_w)
    url_f = font(font_path, 24, 500)

    # Heights via ascent boxes for even rhythm.
    def h(f, s):
        box = f.getbbox(s)
        return box[3] - box[1]

    gap_brand, gap_title, gap_tag = 20, 14, 30
    # Skip the brand chip when the title already carries the wordmark (home).
    show_brand = spec["title"] != "GoalWorld Play"
    brand_h = h(brand, "GoalWorld Play") + gap_brand if show_brand else 0
    block_h = brand_h + h(title_f, spec["title"]) + gap_title + h(tag_f, spec["tagline"]) + gap_tag + h(url_f, spec["url"])
    y = (H - block_h) // 2

    if show_brand:
        # Brand: "GoalWorld" white + "Play" green.
        draw_line(draw, (x, y), brand, "GoalWorld", WHITE + (235,))
        draw_line(draw, (x + text_width(brand, "GoalWorld "), y), brand, "Play", GREEN + (255,))
        y += brand_h
    draw_line(draw, (x, y), title_f, spec["title"], WHITE + (255,))
    y += h(title_f, spec["title"]) + gap_title
    draw_line(draw, (x, y), tag_f, spec["tagline"], GREEN + (255,))
    y += h(tag_f, spec["tagline"]) + gap_tag
    draw_line(draw, (x, y), url_f, spec["url"], DIM + (255,))


def inset_panel(canvas, art_path, box_h, cx, cy, rot=0):
    """Paste art as a standing panel with a soft drop shadow."""
    art = Image.open(art_path).convert("RGB")
    scale = box_h / art.height
    panel = art.resize((max(1, int(art.width * scale)), box_h), Image.LANCZOS)
    if rot:
        panel = panel.rotate(rot, expand=True, resample=Image.BICUBIC)
    # shadow
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sh = Image.new("RGBA", panel.size, (0, 0, 0, 200))
    shadow.paste(sh, (cx - panel.width // 2 + 6, cy - panel.height // 2 + 10))
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    canvas.alpha_composite(shadow)
    canvas.alpha_composite(panel.convert("RGBA"), (cx - panel.width // 2, cy - panel.height // 2))


def build_card(spec, font_path):
    if spec["kind"] == "full":
        src_dir, name = spec["art"]
        art = Image.open(os.path.join(src_dir, name)).convert("RGB")
        bg = ImageOps.fit(art, (W, H), Image.LANCZOS, centering=(0.5, 0.45))
        # Gentle overall darken; the scrim carries the text contrast.
        bg = Image.eval(bg, lambda v: int(v * 0.72))
        canvas = bg.convert("RGBA")
        canvas.alpha_composite(left_scrim())
        canvas.alpha_composite(bottom_vignette())
        text_block(canvas, spec, font_path, max_text_w=620)
    else:
        canvas = Image.new("RGBA", (W, H), BG + (255,))
        # subtle neon glow behind the art side
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        g = ImageDraw.Draw(glow)
        g.ellipse([640, -220, 1420, 520], fill=GREEN + (26,))
        g.ellipse([520, 240, 1180, 900], fill=(153, 69, 255, 22))  # #9945ff
        glow = glow.filter(ImageFilter.GaussianBlur(90))
        canvas.alpha_composite(glow)
        insets = spec["insets"]
        if len(insets) == 1:
            inset_panel(canvas, os.path.join(*insets[0]), 520, 905, H // 2, rot=0)
        else:
            inset_panel(canvas, os.path.join(*insets[0]), 470, 852, H // 2 + 16, rot=-4)
            inset_panel(canvas, os.path.join(*insets[1]), 470, 1010, H // 2 - 10, rot=3)
        text_block(canvas, spec, font_path, max_text_w=560)
    return canvas.convert("RGB")


def pixel_digest(img):
    return hashlib.sha256(img.tobytes()).hexdigest()[:16]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--font", help="Outfit TTF path (else derived from the committed woff2)")
    ap.add_argument("--check", action="store_true", help="verify committed cards match a fresh build")
    args = ap.parse_args()

    font_path = load_font_path(args.font)
    os.makedirs(OUT_DIR, exist_ok=True)
    check_failures = 0
    for route, spec in CARDS.items():
        for d, n in ([spec["art"]] if spec.get("art") else spec.get("insets", [])):
            if not os.path.exists(os.path.join(d, n)):
                die(f"source art missing: {os.path.join(d, n)}")
        img = build_card(spec, font_path)
        out_path = os.path.join(OUT_DIR, f"{route}.jpg")
        # Encode once here so --check compares like with like: decoded JPEG
        # pixels vs decoded JPEG pixels (a raw pre-encode compare would always
        # differ — JPEG is lossy).
        import io

        encoded = io.BytesIO()
        img.save(encoded, "JPEG", quality=80, optimize=True, progressive=True)
        if args.check:
            if not os.path.exists(out_path):
                print(f"FAIL {route}.jpg missing")
                check_failures += 1
                continue
            committed = Image.open(out_path).convert("RGB")
            fresh = Image.open(io.BytesIO(encoded.getvalue())).convert("RGB")
            if committed.size != (W, H):
                print(f"FAIL {route}.jpg size {committed.size} != {(W, H)}")
                check_failures += 1
            elif pixel_digest(committed) != pixel_digest(fresh):
                print(f"FAIL {route}.jpg differs from a fresh generation")
                check_failures += 1
            else:
                print(f"  ok {route}.jpg matches fresh generation")
            continue
        with open(out_path, "wb") as fh:
            fh.write(encoded.getvalue())
        size = os.path.getsize(out_path)
        if size >= 300_000:
            die(f"{route}.jpg is {size} bytes — keep committed images < 300 KB")
        print(f"wrote {out_path} ({size//1024} KB)")

    if args.check:
        if check_failures:
            die(f"{check_failures} card(s) out of sync — re-run without --check and commit")
        print("gen-og-cards --check: OK — all cards match a fresh generation")
    else:
        print(f"gen-og-cards: OK — {len(CARDS)} cards in {OUT_DIR}")


if __name__ == "__main__":
    main()
