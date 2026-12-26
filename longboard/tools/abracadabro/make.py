#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Abracadabro's pictures, drawn by code: three wallpapers, the lock picture, and the living rabbit's cut-outs.

    make.py WORK [walls] [lock] [rabbit]      everything without a name; about ten minutes on integrated graphics

WORK is a folder for the renders (about 600 MB in half floats). A render that is already there is used again, so delete
the one you changed. Pictures land in the Deck and in rain/scenes/rabbit/. The numbers `rabbit` prints are the places in
rain/scenes/rabbit.hpp."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
from wallgen import Canvas, finish, tonemap  # noqa: E402

WARM = {"cA": "1.0,.235,.015", "cB": "0.0,.12,.52"}
FLIPPED = {"cA": ".02,.20,.85", "cB": "1.0,.235,.015"}
# The three acts. The tip of the wand stays in one place, so the windows' silk finds it on every desktop.
ACTS = {
    1: {"tilt": .12, "wink": 1.9, "spark": 1, "lookx": -.012, "looky": -.012, **WARM},
    2: {"tilt": .10, "wink": 0, "spark": 1.2, "at": "-.02,-.72,.05,0", "pawR": .6, "pawL": .6, **WARM},
    3: {"tilt": -.14, "wink": 0, "spark": 1, "lookx": -.012, "looky": -.028, "at": "-.02,.09,-.62,.12", **FLIPPED},
}
LOCK = {"tilt": .12, "wink": 0, "spark": 1, "at": "0,-.3675,0,0", "pawL": .3675, "wandY": -.3675, **WARM}
GONE, UP = {"at": "-.02,-3,.05,0"}, {"at": "-.02,-.24,.05,0"}
QUIET = {"spark": 0, "matte": -1}    # without the wand's light and the dust, which don't move with him


class Renders:
    def __init__(self, work: Path):
        self.work = work
        work.mkdir(parents=True, exist_ok=True)
        self.tool = work / "glr"
        if not self.tool.exists():
            subprocess.run(["g++", "-std=c++20", "-O2", "-o", self.tool, HERE / "glr.cpp", "-lEGL", "-lGL"], check=True)

    def get(self, name, act, width=1920, samples=40, rect=None, **values):
        """Linear light, height x width x 3. With `rect` only that part is drawn and the rest is black."""
        height, raw = width * 9 // 16, self.work / f"{name}.raw"
        if not raw.exists():
            made = {"peek": 1, "blink": 0, "shut": 0, "matte": 0, "lookx": 0, "looky": 0, "at": "0,0,0,0", "pawR": 0, "pawL": 0,
                    "wandY": 0, **act, **values}
            part = raw.with_suffix(".part")
            subprocess.run([self.tool, HERE / "hat.frag", str(width), str(height), str(samples), part, "--tile", "128",
                            *(["--rect", ",".join(map(str, rect))] if rect else []),
                            *(x for k, v in made.items() for x in ("--u", f"{k}={v}"))], check=True)
            part.rename(raw)
        return np.fromfile(raw, np.float16).reshape(height, width, 3)[::-1].astype(np.float32)

    def within(self, whole, rect, name, act, **values):
        """`whole` with one part of it drawn differently."""
        x, y, w, h = rect
        out = whole.copy()
        out[y:y + h, x:x + w] = self.get(name, act, whole.shape[1], rect=rect, **values)[y:y + h, x:x + w]
        return out


def grade(light, grain=.010, bloom=.5):
    h, w, _ = light.shape
    cv = Canvas(w, h, 7)
    a = np.minimum(np.nan_to_num(light, nan=0, posinf=50), 60)
    hot = np.minimum(a, 12)
    glow = sum(k * cv.blur(hot, s) for s, k in ((.0022, .34), (.008, .28), (.026, .18), (.075, .075), (.2, .022)))
    a = np.maximum(a * (1 - .35 * bloom) + glow * bloom - .006, 0)
    gray = a.mean(-1, keepdims=True)
    return finish(cv, tonemap(np.maximum(gray + (a - gray) * 1.18, 0), 1.0), grain=grain, vignette=.3).convert("RGB")


def picture(light, path, size=None):
    im = grade(light)
    if size:
        im = im.resize(size, Image.LANCZOS)
    for quality in (93, 91, 89, 87, 85, 82, 80):
        im.save(path, quality=quality, optimize=True, progressive=True, subsampling=0 if quality > 88 else 1)
        if path.stat().st_size < 1.75e6:
            break
    print(f"{path.relative_to(ROOT)}  {path.stat().st_size // 1024} KB")


def flat(light):
    return np.asarray(grade(light, grain=0), np.float32)


def smooth(a, s):
    r = int(3 * s) + 1
    k = np.exp(-np.arange(-r, r + 1) ** 2 / (2 * s * s))
    for axis in (0, 1):
        q = np.pad(a, [(r, r) if x == axis else (0, 0) for x in range(2)], mode="edge")
        a = sum(w * np.take(q, range(i, i + a.shape[axis]), axis=axis) for i, w in enumerate(k / k.sum()))
    return a.astype(np.float32)


def calm(light):
    """A glow without the render's noise, which would triple the file. What is bright keeps its edges."""
    even = np.dstack([smooth(light[..., i], 3) for i in range(3)])
    core = np.clip((smooth(light.max(-1), 1.5)[..., None] - 90) / 50, 0, 1)
    light = even * (1 - core) + light * core
    return np.where(light < 1.2, 0, light)


def soft_edge(h, w, margin):
    y, x = (np.minimum(np.arange(n), np.arange(n)[::-1]) for n in (h, w))
    t = np.clip(np.minimum(y[:, None], x[None]) / margin, 0, 1)
    return t * t * (3 - 2 * t)


def changed(a, b, least, spread, floor, gain):
    """How much of each pixel is covered by what differs between two pictures."""
    return np.clip((smooth((smooth(np.abs(a - b).max(-1), 2) > least).astype(np.float32), spread) - floor) * gain, 0, 1)


def cut(name, color, cover, x, y, drawn_at):
    """Save a cut-out. `cover` is 0 to 1; None is light, which is only ever added."""
    ys, xs = np.where(cover > 1 / 255) if cover is not None else np.where(color.max(-1) > 1.5)
    box = np.s_[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    c = np.clip(color[box], 0, 255)
    if cover is not None:
        c = np.dstack([np.where(cover[box][..., None] > 1 / 255, c, 0), cover[box] * 255])
    path = ROOT / "rain/scenes/rabbit" / f"{name}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray((c + .5).clip(0, 255).astype(np.uint8)).save(path, optimize=True)
    print(f"{name:11s} at {(x + xs.min()) * drawn_at}, {(y + ys.min()) * drawn_at}, drawn at 1/{drawn_at}  {path.stat().st_size // 1024} KB")


def rabbit(r: Renders):
    # Acts one and three: his face without the eyes, and each eye with all of its glow.
    for n, part, (x, y, w, h), middle in ((1, (2360, 960, 530, 520), (2245, 907, 760, 600), 2625),
                                          (3, (2210, 1000, 640, 600), (2063, 956, 900, 700), 2513)):
        whole, box = r.get(f"act-{n}", ACTS[n], 3840), np.s_[y:y + h, x:x + w]
        blind = r.within(whole, part, f"shut-{n}", ACTS[n], shut=1)
        face = flat(blind)[box]
        half = (face[::2, ::2] + face[1::2, ::2] + face[::2, 1::2] + face[1::2, 1::2]) / 4
        cut(f"face-{n}", half, soft_edge(h // 2, w // 2, 95), x // 2, y // 2, 2)
        for side, columns in (("left", np.s_[:, :middle]), ("right", np.s_[:, middle:])):
            one = blind.copy()
            one[columns] = whole[columns]
            light = np.clip(flat(one)[box] - face, 0, 255) * soft_edge(h, w, 170)[..., None]
            cut(f"eye-{n}-{side}", calm(light), None, x, y, 1)

    # Act one: the floppy ear stands up. One shape for all of them, so one can fade into the next.
    whole, part = r.get("half-1", ACTS[1], samples=48), (1100, 50, 330, 400)
    x, y, w, h = part
    box = np.s_[y:y + h, x:x + w]
    ears = [flat(r.within(whole, part, f"ear-{i}", ACTS[1], wink=bend))[box] for i, bend in enumerate((1.55, 1.2, .85, .5, .2, 0, 2.15), 1)]
    rest = flat(whole)[box]
    cover = np.max([changed(e, rest, 9, 4, .03, 9) for e in ears], 0) * soft_edge(h, w, 8)
    for i, ear in enumerate(ears, 1):
        cut(f"ear-{i}", ear, cover, x, y, 2)

    # Act two: the stage without him, him without his eyes, and his eyes.
    whole, part = r.get("half-2", ACTS[2], samples=48), (1100, 170, 460, 690)
    x, y, w, h = part
    box = np.s_[y:y + h, x:x + w]
    empty = flat(r.within(whole, part, "empty", ACTS[2], **GONE))[box]
    rows, columns = np.mgrid[y:y + h, x:x + w] + .5
    inside = np.clip((931.4 / 2 + 3 - np.hypot(columns - 2755.5 / 2, rows - 607.7 / 2)) / 4, 0, 1)   # not the silk below the brim
    cut("empty", empty, changed(flat(whole)[box], empty, 7, 4, .05, 3) * soft_edge(h, w, 8) * inside, x, y, 2)
    shape = r.get("shape", ACTS[2], samples=32, rect=part, matte=1, **UP)[box]
    seen = np.where(shape[..., 1] > .02, np.clip(shape[..., 0] / np.maximum(shape[..., 1], .02), 0, 1), 0)
    seen = np.where(seen > .02, seen, 0)
    behind = flat(r.within(whole, part, "empty-quiet", ACTS[2], **GONE, **QUIET))[box]
    blind = r.within(whole, part, "up-shut", ACTS[2], shut=1, **UP, **QUIET)
    him = flat(blind)[box]
    own = np.clip(him - (1 - seen)[..., None] * behind, 0, 255) / np.maximum(seen, .02)[..., None]
    cut("rabbit", np.where(seen[..., None] > .02, own, 0), seen, x, y, 2)
    awake = r.within(whole, part, "up", ACTS[2], **UP, **QUIET)
    for side, columns in (("left", np.s_[:, :1305]), ("right", np.s_[:, 1305:])):
        one = blind.copy()
        one[columns] = awake[columns]
        light = np.clip(flat(one)[box] - him, 0, 255) * soft_edge(h, w, 60)[..., None]
        cut(f"eye-2-{side}", calm(light), None, x, y, 2)

    # The wand flares: what its light adds, gone before it reaches the brim.
    part = (1420, 150, 500, 560)
    light = np.clip(flat(r.within(whole, part, "flare", ACTS[2], **{**GONE, "spark": 6.5})) -
                    flat(r.within(whole, part, "calm", ACTS[2], **{**GONE, "spark": 1})), 0, 255)
    rows, columns = np.mgrid[0:1080, 0:1920]
    near = np.clip((1 - np.hypot((columns - 1709) / 250, (rows - 426) / 235)) / .6, 0, 1)
    light *= (near * near * (3 - 2 * near))[..., None]
    cut("flare", calm(light), None, 0, 0, 2)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("work", type=Path)
    p.add_argument("what", nargs="*", choices=["walls", "lock", "rabbit"], default=[])
    a = p.parse_args()
    os.nice(10)
    r, what, deck = Renders(a.work.resolve()), a.what or ["walls", "lock", "rabbit"], ROOT / "longboard/decks/abracadabro"
    if "walls" in what:
        for n, act in ACTS.items():
            picture(r.get(f"act-{n}", act, 3840), deck / ("wallpaper.jpg" if n == 1 else f"wallpaper-{n}.jpg"))
    if "lock" in what:
        picture(r.get("lock", LOCK, 3840), deck / "lock.jpg", (2560, 1440))   # the lock blurs it
    if "rabbit" in what:
        rabbit(r)


if __name__ == "__main__":
    main()
