#!/usr/bin/env python3
"""Build peaceout/assets/glyphs.png: the power-menu icon atlas.

Five glyphs come from Fit's icon set (fit/icons/glyphs.py: power, reboot, logout, moon, padlock), four are
drawn here in the same style (firmware chip, other OS window, boot menu, soft restart). Each cell is 192x192; channels are
masks, not colors: R = main paint, G = accent paint, A = coverage. The menu tints them (main -> fg, accent ->
the item's ring hue). Needs rsvg-convert. Usage: tools/glyphs.py [OUT.png]
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "fit", "icons"))
import glyphs as G  # noqa: E402  (Fit's originals, MIT)
from PIL import Image  # noqa: E402

CELL = 192
C = {"g": "#ff0000", "a": "#00ff00", "a2": "#00ff00", "ink": "#000000", "rb": ["#ff0000"]}


def chip(c):
    pins = "".join(f'<rect x="{x}" y="50" width="10" height="22" rx="5" fill="{c["g"]}"/>'
                   f'<rect x="{x}" y="184" width="10" height="22" rx="5" fill="{c["g"]}"/>'
                   f'<rect x="50" y="{x}" width="22" height="10" rx="5" fill="{c["g"]}"/>'
                   f'<rect x="184" y="{x}" width="22" height="10" rx="5" fill="{c["g"]}"/>' for x in (92, 123, 154))
    return (f'<rect x="72" y="72" width="112" height="112" rx="18" fill="none" stroke="{c["g"]}" stroke-width="16"/>'
            + pins + f'<rect x="106" y="106" width="44" height="44" rx="8" fill="{c["a"]}"/>')


def window(c):
    return (f'<rect x="58" y="70" width="140" height="116" rx="16" fill="none" stroke="{c["g"]}" stroke-width="16"/>'
            f'<path d="M58,104 H198" stroke="{c["g"]}" stroke-width="14"/>'
            f'<path d="M104,148 L128,128 L152,148" fill="none" stroke="{c["a"]}" stroke-width="15" stroke-linecap="round" '
            f'stroke-linejoin="round"/>')


def bootmenu(c):
    return (f'<path d="M92,82 H190 M92,128 H190 M92,174 H190" stroke="{c["g"]}" stroke-width="16" stroke-linecap="round"/>'
            f'<path d="M58,114 L78,128 L58,142 Z" fill="{c["a"]}" stroke="{c["a"]}" stroke-width="8" stroke-linejoin="round"/>')


def soft(c):
    return (f'<path d="M67 115a63 63 0 0 1 111-26l10 15m0-33v33h-33 M189 141a63 63 0 0 1-111 26l-10-15m0 33v-33h33" '
            f'fill="none" stroke="{c["g"]}" stroke-width="16" stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle cx="128" cy="128" r="14" fill="{c["a"]}"/>')


ORDER = [("shutdown", G.power), ("reboot", G.reboot), ("logout", G.logout), ("sleep", G.moon),
         ("lock", G.padlock), ("firmware", chip), ("windows", window), ("bootmenu", bootmenu), ("soft", soft)]


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "assets", "glyphs.png")
    atlas = Image.new("RGBA", (CELL * len(ORDER), CELL), (0, 0, 0, 0))
    with tempfile.TemporaryDirectory() as td:
        for i, (name, fn) in enumerate(ORDER):
            svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="{CELL}" height="{CELL}">{fn(C)}</svg>'
            sp, pp = os.path.join(td, name + ".svg"), os.path.join(td, name + ".png")
            with open(sp, "w") as f:
                f.write(svg)
            subprocess.run(["rsvg-convert", "-w", str(CELL), "-h", str(CELL), "-o", pp, sp], check=True)
            im = Image.open(pp).convert("RGBA")
            # un-premultiply-safe: rsvg gives straight alpha; masks = channel * alpha
            px = im.load()
            cell = Image.new("RGBA", (CELL, CELL))
            q = cell.load()
            for y in range(CELL):
                for x in range(CELL):
                    r, g, b, a = px[x, y]
                    tot = max(r + g, 1)
                    q[x, y] = (a * r // tot, a * g // tot, 0, a)
            atlas.paste(cell, (i * CELL, 0))
    atlas.save(out, optimize=True)
    print("glyphs:", out, ", ".join(n for n, _ in ORDER))


if __name__ == "__main__":
    main()
