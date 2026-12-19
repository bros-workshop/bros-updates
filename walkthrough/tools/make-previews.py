#!/usr/bin/env python3
"""Customize/Studio previews from the shots test/nested.sh and test/house.sh keep.

    python3 walkthrough/tools/make-previews.py SHOTS_DIR [SHOTS_DIR…]   -> walkthrough/customize/previews/*.jpg (640x360)
"""
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "customize", "previews")
PICK = {"house": "house-05-studio_try-trying", "all": "files-01-town", "files": "files-14-etc", "terminal": "terminal-32-pipes", "fixing": "fixing-05-lspci",
        "turns-on": "files-04-downloads-turn", "turns-off": "files-10-usr", "pace": "files-17-var",
        "voice-on": "voice-on", "voice-off": "voice-off"}


def main() -> int:
    found = {}
    for d in sys.argv[1:]:
        for n in os.listdir(d):
            for key, stem in PICK.items():
                if n == stem + ".png" and key not in found:
                    found[key] = os.path.join(d, n)
    os.makedirs(OUT, exist_ok=True)
    for key, path in sorted(found.items()):
        shot = Image.open(path).convert("RGB")
        if key.startswith("voice-"):                # the button is what differs, so these come closer to it
            shot = shot.crop((shot.width // 2, shot.height // 2, shot.width, shot.height))
        shot.resize((640, 360), Image.LANCZOS).save(os.path.join(OUT, key + ".jpg"), quality=86)
        print(f"{key}.jpg  <- {os.path.basename(path)}")
    missing = sorted(set(PICK) - set(found))      # (kept as they are: each run only has its own parts)
    if missing:
        print("missing:", ", ".join(missing))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
