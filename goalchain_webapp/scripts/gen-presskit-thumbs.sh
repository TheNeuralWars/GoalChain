#!/usr/bin/env bash
# Generate the small press-kit preview assets served from /assets/presskit/.
#
# The /presskit page renders every gallery preview in a ~140 px-tall card, but
# previously downloaded the full-resolution originals (864x1152 player PNGs,
# 1024x1024 logo, multi-MB background MP4s) from raw.githubusercontent.com on
# every page load — ~17 MB of eager media. This script derives small same-origin
# thumbnails (transparent players/logos) and video poster frames from the
# canonical sources in docs/assets/, so the page loads a few hundred KB total.
# Download buttons keep linking to the full-resolution originals.
#
# Requires: ffmpeg, Python 3 + Pillow. Re-run only when a source asset changes.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SRC_IMG="$REPO_ROOT/docs/assets/img"
OUT="$REPO_ROOT/goalchain_webapp/public/assets/presskit"
mkdir -p "$OUT"

python3 - "$SRC_IMG" "$OUT" <<'PY'
import sys
from PIL import Image
src_img, out = sys.argv[1], sys.argv[2]

# Transparent player renders -> 240x320 webp (card shows them at ~105x140 CSS px)
players = {
    "nfts/transparent/001_Lionel_Satoshi.png": "player-001-lionel-satoshi.webp",
    "nfts/transparent/067_Cristiano_Siu-toshi.png": "player-067-cristiano-siu-toshi.webp",
    "nfts/transparent/002_Dibu_DeFi.png": "player-002-dibu-defi.webp",
    "nfts/transparent/046_Pedri_Liquidity.png": "player-046-pedri-liquidity.webp",
    "nfts/transparent/034_Neymar_NFT.png": "player-034-neymar-nft.webp",
    "nfts/transparent/006_Lautaro_Liquidity.png": "player-006-lautaro-liquidity.webp",
}
logos = {
    "logo_3d_clean.png": "logo-3d-clean-thumb.webp",
    "solana_logo.png": "solana-logo-thumb.webp",
}

def shrink(src, dst, max_w, max_h):
    im = Image.open(src)
    im.thumbnail((max_w, max_h), Image.LANCZOS)
    im.save(dst, "WEBP", quality=82, method=6)
    print(f"{dst}: {im.size[0]}x{im.size[1]}")

for rel, name in players.items():
    shrink(f"{src_img}/{rel}", f"{out}/{name}", 240, 320)
for rel, name in logos.items():
    shrink(f"{src_img}/{rel}", f"{out}/{name}", 256, 256)
PY

cp "$SRC_IMG/logo.svg" "$OUT/logo.svg"

# Video posters: one representative frame per loop, 720x360 cover crop.
poster() {
  local src="$1" dst="$2"
  ffmpeg -loglevel error -y -ss 1 -i "$src" -frames:v 1 \
    -vf "scale=720:360:force_original_aspect_ratio=increase,crop=720:360" \
    -quality 82 "$OUT/$dst"
  echo "$OUT/$dst"
}
poster "$SRC_IMG/nfts/bg/bg_mythic_lunar.mp4"           "poster-bg-mythic-lunar.webp"
poster "$SRC_IMG/nfts/bg/bg_legendary_hologram.mp4"     "poster-bg-legendary-hologram.webp"
poster "$SRC_IMG/nfts/bg/bg_epic_aurora.mp4"            "poster-bg-epic-aurora.webp"
poster "$SRC_IMG/nfts/bg/bg_rare_sunset.mp4"            "poster-bg-rare-sunset.webp"
poster "$REPO_ROOT/docs/assets/video/stadiums/dome_kronos_vertical.mp4"  "poster-stadium-dome-kronos-vertical.webp"
poster "$REPO_ROOT/docs/assets/video/stadiums/neo_olympus_vertical.mp4"  "poster-stadium-neo-olympus-vertical.webp"

echo "Done. Preview assets in $OUT:"
ls -la "$OUT"
