#!/usr/bin/env python3
"""Render the Welcome tile previews with the component renderers.

    python3 -I welcome/tools/make-previews.py [--only fx|plasma]   -> welcome/assets/anim/*.webp (+ the peak still as .jpg)

- open/close effects and fire colors: Drip's offscreen harness (`drip/build/hypr-drip`'s own shaders, `drip/build/harness`;
  build it with `make -C drip harness` if it's missing), a real window (Drip's test captures of kitty / a document) on
  the golden-era deck wallpaper, 1920x1080 at scale 1.5, cropped around the window, 24 frames, the last frame held.
- lock screen: Bouncer's own renderer offscreen (`bouncer preview --shot`, nothing locks): every scene, vibe, CRT
  level (a magnified band corner, so the scanlines read at tile size), clock type and other-screen scene, with the
  HUD and the CRT exactly as the lock screen draws them; written over the cut stills in welcome/assets/.
- plasma looks: Fluid's own renders of the five looks (make -C fluid lookbook to build the renderer), re-encoded.
Outputs go to welcome/assets. Requires ImageMagick, NumPy and Pillow."""
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = HERE.parent / "assets" / "anim"
W, H = 480, 270
CROP = (248, 180, 248 + 1424, 180 + 801)          # around the window box at 1920x1080 (16:9)
FX = [  # name, effect, window, seed, extra args, hold the end (ms)
    ("fx-stardust", "stardust", "terminal", 0.37, [], 900),
    ("fx-liquid", "liquid", "contract", 0.62, [], 900),
    ("fx-portal", "portal", "terminal", 0.37, [], 900),
    ("fx-glitch", "glitch", "terminal", 0.37, [], 900),
    ("fx-burn", "burn", "contract", 0.37, [], 500),
    ("fx-scatter", "scatter", "contract", 0.5, [], 500),
    ("fx-glitch-out", "glitch-out", "contract", 0.5, [], 500),
    ("fire-inferno", "burn", "contract", 0.37, ["--fire", "inferno"], 500),
    ("fire-spirit", "burn", "contract", 0.37, ["--fire", "spirit"], 500),
    ("fire-hellfire", "burn", "contract", 0.37, ["--fire", "hellfire"], 500),
    ("fire-palette", "burn", "contract", 0.37, ["--fire", "palette"], 500),
]
FRAMES = 24


def rgba(src: Path, dst: Path, size: str | None = None) -> None:
    args = ["magick", str(src)]
    if size:
        args += ["-resize", size + "^", "-gravity", "center", "-extent", size]
    subprocess.run(args + ["-depth", "8", f"rgba:{dst}"], check=True)


def save_anim(frames: list[Image.Image], name: str, delays: list[int]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{name}.webp"
    frames[0].save(p, save_all=True, append_images=frames[1:], duration=delays, loop=0, quality=55, method=6)
    print(f"{p.relative_to(ROOT)}  {len(frames)} frames  {p.stat().st_size // 1024} KB")


def fx() -> None:
    drip = ROOT / "drip"
    harness = drip / "build" / "harness"
    if not harness.exists():
        sys.exit("drip/build/harness is missing: make -C drip harness (Drip's own offscreen renderer)")
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        rgba(ROOT / "longboard" / "decks" / "golden-era" / "wallpaper.jpg", t / "bg.rgba", "1920x1080")
        for w in ("terminal", "contract"):
            rgba(drip / "assets" / f"window-{w}.png", t / f"{w}.rgba")
        sizes = {w: Image.open(drip / "assets" / f"window-{w}.png").size for w in ("terminal", "contract")}
        boxes = {"terminal": "410,300,1100,660", "contract": "460,250,1000,720"}
        for name, eff, win, seed, extra, hold in FX:
            od = t / name
            od.mkdir()
            ws = "%dx%d" % sizes[win]
            subprocess.run([str(harness), "--window", str(t / f"{win}.rgba"), "--wsize", ws, "--bg", str(t / "bg.rgba"),
                            "--fb", "1920x1080", "--box", boxes[win], "--scale", "1.5", "--seed", str(seed), "--effect", eff,
                            "--frames", str(FRAMES), "--out", str(od), *extra], check=True, capture_output=True)
            frames = []
            for i in range(FRAMES):
                raw = (od / f"frame_{i:03d}.rgba").read_bytes()
                im = Image.frombytes("RGBA", (1920, 1080), raw).convert("RGB").crop(CROP).resize((W, H), Image.LANCZOS)
                frames.append(im)
            delays = [45] * FRAMES
            delays[-1] = hold
            if eff in ("burn", "scatter", "glitch-out"):
                delays[0] = 500                                  # the window, whole, before it goes
            save_anim(frames, name, delays)
            peak = frames[int(FRAMES * (0.4 if eff in ("burn", "scatter", "glitch-out") else 0.55))]
            peak.save(OUT / f"{name}.jpg", quality=86, optimize=True, progressive=True)


def lock() -> None:
    bouncer = ROOT / "bouncer" / "build" / "bouncer"
    if not bouncer.exists():
        sys.exit("bouncer/build/bouncer is missing (make -C bouncer)")
    assets = HERE.parent / "assets"
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        for d in (".config", ".local/state", ".local/share", ".cache"):
            (t / d).mkdir(parents=True)
        env = {"PATH": "/usr/bin:/bin", "HOME": str(t), "XDG_CONFIG_HOME": str(t / ".config"), "XDG_STATE_HOME": str(t / ".local/state"),
               "XDG_DATA_HOME": str(t / ".local/share"), "XDG_CACHE_HOME": str(t / ".cache"), "XDG_RUNTIME_DIR": str(t),
               "HYPRBRO_ROOT": str(ROOT), "HYPRBRO_TEST": "1"}

        def shot(name, size, *opts):
            out = t / f"{name}.png"
            subprocess.run([str(bouncer), "preview", "--shot", str(out), "--size", size, *opts], env=env, check=True, capture_output=True)
            return Image.open(out).convert("RGB")

        def put(im, name, w=W, h=H):
            p = assets / f"{name}.jpg"
            im.resize((w, h), Image.LANCZOS).save(p, quality=86, optimize=True, progressive=True)
            print(f"{p.relative_to(ROOT)}  {p.stat().st_size // 1024} KB")

        for sc in ("monolith", "plasma", "rainglass", "oilslick", "prism"):
            put(shot(f"s-{sc}", "960x540", "--background", sc, "--crt", "medium"), f"lock-{sc}")
        # golden-era and minimal sit on the wallpaper, which `--shot` doesn't load in a sandbox (REQUESTS.md: bouncer):
        # those two stay the stills cut from Bouncer's preset render (tools/make-assets.py)
        for pr in ("neon", "terminal"):
            put(shot(f"v-{pr}", "960x540", "--preset", pr), f"lock-vibe-{pr}")
        for lv in ("off", "subtle", "medium", "full"):
            im = shot(f"c-{lv}", "1920x1080", "--background", "monolith", "--crt", lv)
            put(im.crop((0, 60, 720, 465)), f"lock-crt-{lv}")
        for fo in ("chakra-petch", "orbitron", "michroma", "share-tech-mono"):
            im = shot(f"f-{fo}", "1280x720", "--background", "monolith", "--fonts", fo, "--crt", "medium")
            put(im.crop((340, 20, 940, 207)), f"lock-font-{fo}", 480, 150)
        for am in ("shadows", "bokeh", "lavalamp"):
            put(shot(f"a-{am}", "960x540", "--background", am, "--crt", "off", "--bands", "none"), f"lock-ambient-{am}")


def plasma() -> None:
    fluid = ROOT / "fluid"
    if not (fluid / "tools" / "lookbook").is_file():
        sys.exit("Build the Fluid renderer with make -C fluid lookbook")
    for look in ("classic", "silk", "storm", "ink", "neon"):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, "-I", str(fluid / "tools" / "lookbook-run.py"),
                            "--looks", look, "--out", tmp], env={**os.environ, "TMPDIR": tmp}, check=True)
            with Image.open(Path(tmp) / "shots" / f"looks-{look}.webp") as src:
                plasma_tile(look, src)


def plasma_tile(look: str, src: Image.Image) -> None:
    frames, delays = [], []
    for i in range(0, src.n_frames, 2):                       # every other frame: half the size, same motion
        src.seek(i)
        frames.append(src.convert("RGB").resize((W, H), Image.LANCZOS))
        delays.append(int(src.info.get("duration", 33)) * 2)
    save_anim(frames, f"plasma-{look}", delays)
    frames[len(frames) // 2].save(OUT / f"plasma-{look}.jpg", quality=86, optimize=True, progressive=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["fx", "plasma", "lock"])
    a = ap.parse_args()
    if a.only in (None, "fx"):
        fx()
    if a.only in (None, "plasma"):
        plasma()
    if a.only in (None, "lock"):
        lock()
    return 0


if __name__ == "__main__":
    sys.exit(main())
