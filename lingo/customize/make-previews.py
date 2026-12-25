#!/usr/bin/env python3
"""Draw one Pink value for the Terminal page where its live terminal can't run (a login shell other than fish).

Use --pink VALUE --output PNG: the rainbow text on the golden-era palette. The page's tiles are pictures of the
real terminal. Requires Pillow and the fonts used by tools/ansi2png.py.
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

LINGO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(LINGO / "lib"), str(LINGO.parent / "core/lib")]
from lingo import prefs, term  # noqa: E402

W, H = 480, 270


def sgr(hexc: str) -> str:
    r, g, b = (int(hexc[i:i + 2], 16) for i in (1, 3, 5))
    return f"\x1b[38;2;{r};{g};{b}m"


def grad(s: str, colors: list[str], bold: bool = False) -> str:
    vis = [c for c in s if c != " "]
    n, out, k = max(1, len(vis) - 1), [], 0
    for ch in s:
        if ch == " ":
            out.append(ch)
            continue
        out.append(sgr(term.along(colors, k / n)) + ("\x1b[1m" if bold else "") + ch)
        k += 1
    return "".join(out) + "\x1b[0m"


def text_frame(bias: float) -> Image.Image:
    cols = prefs.text_gradient(term.GOLDEN, "rainbow", bias)
    lines = ["", "  " + grad("bro make wallpapers infinite", cols, True), "",
             "  " + grad("◆ golden-era ▶ full-send", cols), "", "  " + grad("━" * 28, cols), ""]
    with tempfile.TemporaryDirectory() as td:
        src, png = Path(td) / "frame.txt", Path(td) / "frame.png"
        src.write_text("\n".join(lines) + "\n", encoding="utf-8")
        subprocess.run([sys.executable, "-I", str(LINGO / "tools" / "ansi2png.py"), str(src), str(png),
                        "--cols", "32", "--size", "22", "--alpha", "0.62"], check=True)
        with Image.open(png) as source:
            im = source.convert("RGB")
    canvas = Image.new("RGB", (W, H), im.getpixel((2, 2)))
    im.thumbnail((W, H), Image.LANCZOS)
    canvas.paste(im, ((W - im.width) // 2, (H - im.height) // 2))
    return canvas


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pink", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 0 <= args.pink <= 1:
        parser.error("--pink takes 0 to 1")
    text_frame(args.pink).save(args.output, format="PNG")


if __name__ == "__main__":
    main()
