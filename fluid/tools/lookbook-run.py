#!/usr/bin/env python3
"""Render every plasma look headless (tools/lookbook: the real simulation, EGL surfaceless, no compositor) along
the same cursor stroke, composite it over a deck wallpaper (blurred and dimmed: the desktop out of focus) and write:

    previews/<look>.jpg          Welcome's still for the look (960x540, the moment just after the stroke)
    shots/looks-<look>.webp      a short animation (480x270, 20 fps: the stroke and the fade)
    shots/looks-contact.jpg      the contact sheet: every look at three moments, labeled

    lookbook-run.py [--looks a,b] [--wall JPG] [--deck DECK_JSON] [--cost] [--no-anim] [--sheet-only] [--out DIR]

Every run happens in a throwaway home under $TMPDIR (env -i: no Wayland, no Hyprland, no real ~/.config). The
config chain is the same as on a machine: config.default as your config, plus the config.look `bro plasma set look`
would write (fluid/lib/plasma.py render()), so what you see is what the command gives."""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
REPO = HERE.parent
sys.path.insert(0, str(HERE / "lib"))
import plasma  # noqa: E402

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

W, H = 1280, 720
STILL = 104          # the frame Welcome shows: just after the 96-frame stroke, the swirl developing
MOMENTS = [(60, "mid-stroke"), (STILL, "just after"), (STILL + 90, "+1.5 s")]
ANIM = range(0, 300, 3)   # 5 s at 20 fps
SEED = 99            # brush colors: a seed whose random hues show classic fairly (12345 happens to be all green)


def font(size, bold=False):
    for name in (["Inter:bold", "DejaVuSans-Bold"] if bold else ["Inter", "DejaVuSans"]):
        try:
            f = subprocess.run(["fc-match", "-f", "%{file}", name], capture_output=True, text=True).stdout
            if f:
                return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default()


def sandbox(root: Path, look: str, deck: Path) -> dict:
    home = root / look / "home"
    if home.exists():
        shutil.rmtree(home)
    cf = home / ".config" / "cursor-fluid"
    cf.mkdir(parents=True)
    shutil.copy(HERE / "config.default", cf / "config")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
           "XDG_STATE_HOME": str(home / ".local/state"), "XDG_DATA_HOME": str(home / ".local/share"),
           "XDG_CACHE_HOME": str(home / ".cache"), "XDG_RUNTIME_DIR": str(root / "run"),
           "HYPRBRO_DECK": str(deck), "HYPRBRO_NO_LIVE": "1"}
    (root / "run").mkdir(exist_ok=True, mode=0o700)
    old = dict(os.environ)
    os.environ.clear()
    os.environ.update(env)
    try:
        looks = plasma.load_looks()
        text = plasma.render(look, {}, looks)
        if text:
            (cf / "config.look").write_text(text)
    finally:
        os.environ.clear()
        os.environ.update(old)
    return env


def run_look(root: Path, look: str, deck: Path, frames: list[int], cost: bool) -> tuple[dict, Path]:
    env = sandbox(root, look, deck)
    out = root / look / "frames"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    every = 1
    args = [str(HERE / "tools" / "lookbook"), str(out), "--frames", str(max(frames) + 1), "--every", str(every),
            "--seed", str(SEED)]
    if cost:
        args.append("--cost")
    r = subprocess.run(["nice", "-n", "10"] + args, env=env, capture_output=True, text=True, timeout=600)
    if r.returncode:
        sys.exit(f"lookbook failed for {look}: {r.stderr.strip()}")
    info = dict(kv.split("=", 1) for kv in r.stdout.split())
    keep = set(frames)
    for f in out.glob("f*.rgba"):
        if int(f.stem[1:]) not in keep:
            f.unlink()
    return info, out


def composite(frame: Path, wall: np.ndarray) -> Image.Image:
    a = np.fromfile(frame, dtype=np.uint8).reshape(H, W, 4).astype(np.float32) / 255.0
    out = a[..., :3] + wall * (1.0 - a[..., 3:4])
    return Image.fromarray((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--looks", default="")
    ap.add_argument("--wall", default=str(REPO / "longboard/decks/golden-era/wallpaper.jpg"))
    ap.add_argument("--deck", default=str(REPO / "longboard/decks/golden-era/deck.json"))
    ap.add_argument("--out", default=str(HERE))
    ap.add_argument("--cost", action="store_true")
    ap.add_argument("--no-anim", action="store_true")
    ap.add_argument("--sheet", default="")
    a = ap.parse_args()
    root = Path(os.environ.get("TMPDIR") or Path.home() / ".cache/hyprbro/tmp/fluid") / "lookbook"
    root.mkdir(parents=True, exist_ok=True)
    looks = plasma.load_looks()
    names = [n for n in (a.looks.split(",") if a.looks else looks)]
    out = Path(a.out)
    (out / "previews").mkdir(parents=True, exist_ok=True)
    (out / "shots").mkdir(parents=True, exist_ok=True)
    # the deck's wallpaper out of focus and dimmed, so the look reads clearly but in its real setting
    from PIL import ImageFilter, ImageEnhance
    wim = Image.open(a.wall).convert("RGB").resize((W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(5))
    backdrop = ImageEnhance.Brightness(wim).enhance(0.6)
    backdrop.resize((960, 540), Image.LANCZOS).save(out / "previews" / "off.jpg", quality=86, optimize=True)
    wall = np.asarray(backdrop).astype(np.float32) / 255.0
    frames = sorted({m for m, _ in MOMENTS} | (set() if a.no_anim else set(ANIM)))
    rows, report = [], {}
    for name in names:
        info, fdir = run_look(root, name, Path(a.deck), frames, a.cost)
        report[name] = info
        print(f"{name:<8} " + " ".join(f"{k}={v}" for k, v in info.items()), flush=True)
        still = composite(fdir / f"f{STILL:04d}.rgba", wall)
        still.resize((960, 540), Image.LANCZOS).save(out / "previews" / f"{name}.jpg", quality=86, optimize=True)
        rows.append((name, [composite(fdir / f"f{m:04d}.rgba", wall) for m, _ in MOMENTS]))
        if not a.no_anim:
            seq = [composite(fdir / f"f{m:04d}.rgba", wall).resize((480, 270), Image.LANCZOS) for m in ANIM]
            seq[0].save(out / "shots" / f"looks-{name}.webp", save_all=True, append_images=seq[1:], duration=50,
                        loop=0, quality=70, method=4)
    # contact sheet: one row per look, three moments
    tw, th, lab = 480, 270, 210
    sheet = Image.new("RGB", (lab + tw * len(MOMENTS) + 8 * len(MOMENTS), 40 + (th + 8) * len(rows)), (10, 10, 16))
    d = ImageDraw.Draw(sheet)
    f1, f2, f3 = font(30, True), font(15), font(14)
    for i, (_, cap) in enumerate(MOMENTS):
        d.text((lab + i * (tw + 8) + 8, 10), cap, font=f3, fill=(150, 150, 170))
    for r, (name, tiles) in enumerate(rows):
        y = 40 + r * (th + 8)
        spec = looks[name]
        d.text((14, y + 8), spec["title"].upper(), font=f1, fill=(240, 240, 255))
        words, line, yy = spec["blurb"].split(), "", y + 52
        for w in words:
            if d.textlength(line + " " + w, font=f2) > lab - 24:
                d.text((14, yy), line.strip(), font=f2, fill=(170, 170, 195))
                yy += 20
                line = ""
            line += " " + w
        d.text((14, yy), line.strip(), font=f2, fill=(170, 170, 195))
        info = report[name]
        d.text((14, y + th - 26), f"fades {float(info['tail_s']):.1f} s after the stroke", font=f3, fill=(56, 217, 222))
        for i, t in enumerate(tiles):
            sheet.paste(t.resize((tw, th), Image.LANCZOS), (lab + i * (tw + 8), y))
    sheet_path = Path(a.sheet) if a.sheet else out / "shots" / "looks-contact.jpg"
    sheet.save(sheet_path, quality=88, optimize=True)
    (root / "report.json").write_text(json.dumps(report, indent=1))
    print(f"sheet: {sheet_path}")


if __name__ == "__main__":
    main()
