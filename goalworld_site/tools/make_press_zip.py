#!/usr/bin/env python3
"""Bundle goalworld_site/dist/assets/img/press/* (and optional press-metadata.json) into press-kit.zip."""
import os
import sys
import zipfile

LEGACY_EXCLUDES = {"press-kit.zip", "press-hero-neo-veridia.jpg"}

d = sys.argv[1]
meta_path = sys.argv[2] if len(sys.argv) > 2 else None
out = os.path.join(d, "press-kit.zip")
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted(os.listdir(d)):
        if f in LEGACY_EXCLUDES:
            continue
        z.write(os.path.join(d, f), "press-kit/" + f)
    if meta_path and os.path.isfile(meta_path):
        z.write(meta_path, "press-kit/press-metadata.json")
print(out)
