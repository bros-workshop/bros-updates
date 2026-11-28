#!/usr/bin/env python3
"""Render the Zalgo slider proposal over Bouncer's real lock screen.

Requires make -C bouncer build/bouncer and Pillow/NumPy. Writes an animated
WebP and, with --frames, its full-size frames for flashcheck.py.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
DECK = ROOT / "longboard/decks/zalgo/deck.json"
FPS = 30
FRAMES = 81
# Coordinates in the 1280x720 offscreen HUD. The suffix starts beyond the right edge.
WORD = (544, 644, 650, 691)
MARKED = (644, 649, 711, 683)
MARKED_X, MARKED_Y = 578 - WORD[0], MARKED[1] - WORD[1]
# Two fields roll past a shared slot: each shifts the same glyph bands in a different direction.
BAND_SHIFTS = (-18, 23, -31, 14, -23, 25, -32, 12, -16, 24, -10, 21)


def render_plates(work: Path, marked_word: str) -> list[np.ndarray]:
    env = {
        "HOME": str(work / "home"), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
        "XDG_CONFIG_HOME": str(work / "config"), "XDG_DATA_HOME": str(work / "data"),
        "XDG_STATE_HOME": str(work / "state"), "XDG_CACHE_HOME": str(work / "cache"),
        "XDG_RUNTIME_DIR": str(work / "run"), "TMPDIR": str(work / "tmp"),
        "HYPRBRO_NO_LIVE": "1", "HYPRBRO_DECK": str(DECK), "BOUNCER_CONFIG": "/dev/null",
        "EGL_PLATFORM": "surfaceless", "LP_NUM_THREADS": "2",
    }
    for key, path in env.items():
        if key.startswith("XDG_") or key in ("HOME", "TMPDIR"):
            Path(path).mkdir(mode=0o700)
    plates = []
    for name, label in (("blank", " "), ("clean", "slide to unlock"), ("marked", marked_word)):
        subprocess.run(
            ["nice", "-n", "10", str(ROOT / "bouncer/build/bouncer"), "render-test",
             "--size", "1280x720", "--scale", "1", "--out", str(work / "plates"),
             "--background", "prism", "--only", "hud", "--name", name, "--text.slide", label],
            env=env, check=True,
        )
        with Image.open(work / "plates" / f"{name}.png") as im:
            plates.append(np.asarray(im.convert("RGB")).astype(np.float32))
    return plates


def smooth(a: float, b: float, t: float) -> float:
    x = min(1, max(0, (t - a) / (b - a)))
    return x * x * (3 - 2 * x)


def shift(row: np.ndarray, dx: int) -> np.ndarray:
    """Translate within the slot with transparent edges."""
    moved = np.zeros_like(row)
    if dx >= 0:
        moved[dx:] = row[:len(row) - dx]
    else:
        moved[:dx] = row[-dx:]
    return moved


def tear(mask: np.ndarray, amount: float, phase: float, direction: int,
         cyan: np.ndarray, magenta: np.ndarray) -> np.ndarray:
    layer = np.zeros((*mask.shape, 3), dtype=np.float32)
    roll = 1 - abs(phase * 2 - 1)
    for y, row in enumerate(mask):
        band = y // 4
        lead = smooth(0, 0.42, phase * 1.4 - y / len(mask))
        offset = round(amount * direction * (BAND_SHIFTS[band] * (0.75 + 0.25 * lead)
                                             + roll * 7 * math.sin(y * 0.34)))
        signal = shift(row, offset)
        split = round(amount * (2 + 4 * lead))
        even = y % 2 == 0
        carrier = (0.44 if even else 0.25) * (0.45 if band % 4 == 0 else 1)
        layer[y] = (signal[:, None] * carrier * 185
                    + shift(signal, split)[:, None] * cyan * (0.30 if even else 0.18)
                    + shift(signal, -split)[:, None] * magenta * (0.26 if even else 0.34))
        if y % 4 == 0:
            # Drag a faint strip of the previous register behind the torn edge.
            layer[y] += shift(signal, -direction * 11)[:, None] * magenta * 0.12
    return layer


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--frames", type=Path)
    args = parser.parse_args()
    deck = json.loads(DECK.read_text())
    marked_word = deck["bouncer"]["slide_text"].removesuffix(" to unlock")
    with tempfile.TemporaryDirectory(prefix="zalgo-slide-") as tmp:
        blank, clean, marked = render_plates(Path(tmp), marked_word)
    x0, y0, x1, y1 = WORD
    mx0, my0, mx1, my1 = MARKED
    native = marked[my0:my1, mx0:mx1] - blank[my0:my1, mx0:mx1]
    ink = np.clip((native.max(axis=2) - 4) / 142, 0, 1)
    slot = np.zeros((y1 - y0, x1 - x0), dtype=np.float32)
    slot[MARKED_Y:MARKED_Y + ink.shape[0], MARKED_X:MARKED_X + ink.shape[1]] = ink
    cyan, magenta = (np.array(list(bytes.fromhex(deck["palette"][key][1:])), dtype=np.float32)
                     for key in ("accent", "accent2"))
    rest = blank[y0:y1, x0:x1]
    clean_word = clean[y0:y1, x0:x1]
    render = clean.astype(np.uint8)
    frames = []
    if args.frames:
        args.frames.mkdir(parents=True, exist_ok=True)
    for i in range(FRAMES):
        t = i / FPS
        first = t < 1.06
        corruption = 1 - smooth(0.69, 0.96, t) if first else smooth(1.20, 1.47, t)
        phase = smooth(0.08, 0.82, t) if first else smooth(1.21, 2.13, t)
        damaged = rest + tear(slot, corruption, phase, 1 if first else -1, cyan, magenta)
        render[y0:y1, x0:x1] = np.rint(np.clip(clean_word * (1 - corruption) + damaged * corruption, 0, 255))
        frame = Image.fromarray(render)
        if args.frames:
            frame.save(args.frames / f"{i:03}.png")
        # Show the full HUD and a synchronized crop large enough to see the scanlines.
        hud = frame.resize((680, 382), Image.Resampling.LANCZOS)
        crop = frame.crop((340, 619, 940, 713)).resize((1020, 160), Image.Resampling.LANCZOS)
        preview = Image.new("RGB", (1020, 554), "#07060b")
        preview.paste(hud, (170, 0))
        preview.paste(crop, (0, 394))
        frames.append(preview)
    durations = [round((i + 1) * 1000 / FPS) - round(i * 1000 / FPS) for i in range(FRAMES)]
    frames[0].save(args.output, save_all=True, append_images=frames[1:], duration=durations,
                   loop=0, quality=86, method=4)


if __name__ == "__main__":
    main()
