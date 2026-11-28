"""Encode captures from nested-test.sh studio studio_poses studio_motion.

Pass the nested harness output root. All scenes come from the plugin.
"""
import json
import re
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

root = Path(sys.argv[1])
scene = root / "studio"
poses = root / "studio_poses"
motion = root / "studio_motion"
page = Path(__file__).resolve().parents[1] / "customize/kickflip.json"
output = page.parent / "previews"
font = ImageFont.truetype("DejaVuSans.ttf", 17)


def frame(path, size=(576, 324)):
    with Image.open(path) as image:
        return image.convert("RGB").resize(size, Image.Resampling.LANCZOS)


def comparison(images, captions):
    sheet = Image.new("RGB", (640, 205), "#12151b")
    draw = ImageDraw.Draw(sheet)
    for i, (im, caption) in enumerate(zip(images, captions)):
        sheet.paste(im.resize((320, 180), Image.Resampling.LANCZOS), (320*i, 0))
        draw.text((320*i+8, 182), caption, font=font, fill="white")
    return sheet


def save(name, frames, durations):
    frames[0].save(output / f"{name}.webp", save_all=True, append_images=frames[1:],
                   duration=durations, loop=0, quality=61, method=4)


def transition(location, name):
    raw = sorted((location / "frames" / name).glob("*.ppm"))
    if len(raw) < 3:
        raise ValueError(f"Incomplete capture: {name}")
    return [frame(path) for path in raw[::3]] + [frame(location / f"{name}-end.png")]


# Each flick starts on workspace 1. The log reports zero-based target faces.
releases = re.findall(r"swipe released .*? -> face (\d+)", (scene / "hyprland.log").read_text())
if len(releases) < 6:
    raise ValueError("Missing flick outcomes in the nested compositor log")
targets = iter(int(face) + 1 for face in releases[-6:])
for name in ("current", "calmer", "calmest"):
    legs = [transition(scene, f"{name}-240:{ms}") for ms in (160, 114)]
    captions = [f"240 units / {ms} ms   →   WS {next(targets)}" for ms in (160, 114)]
    frames = [comparison([leg[min(i, len(leg)-1)] for leg in legs], captions)
              for i in range(max(map(len, legs)))]
    frames[-1].save(output / f"flick-{name}.jpg", quality=86)
    save(f"flick-{name}", frames, [50]*(len(frames)-1)+[900])

for name in ("tight", "soft", "pop"):
    frames = transition(scene, name+"-240:160")
    frames[4].save(output / f"settle-{name}.jpg", quality=86)
    save(f"settle-{name}", frames, [50]*(len(frames)-1)+[750])

for name in ("fixed", "ride", "starfield", "grid", "embers", "aurora", "rain", "wallpaper", "solid"):
    frames = [frame(path) for path in sorted(poses.glob(f"{name}-*.png"))]
    if name in ("fixed", "ride"):
        prefix = "bar"
        frames[4].save(output / f"bar-{name}.jpg", quality=86)
    else:
        prefix = "backdrop"
    save(f"{prefix}-{name}", frames + frames[-2:0:-1], 85)

for section in json.loads(page.read_text())["sections"]:
    for row in section["options"]:
        key = row["key"]
        if row["type"] != "number" or key in ("hold_fingers", "swipe_distance"):
            continue
        bounds = [f"{row[field]:g}" for field in ("min", "max")]
        labels = [f"{row['label']}  {v}{row.get('unit', '')}" for v in bounds]
        if key == "spin_speed":
            legs = [transition(motion, f"spin_speed-{v}") for v in bounds]
        elif key == "rays_ambient":
            legs = [[frame(p) for p in sorted(motion.glob(f"ambient-{v}-*.png"))] for v in bounds]
        else:
            legs = [[frame(scene / f"{key}-{v}.png")] for v in bounds]
        frames = [comparison([leg[min(i, len(leg)-1)] for leg in legs], labels)
                  for i in range(max(map(len, legs)))]
        frames[len(frames)//2].save(output / f"{key}.jpg", quality=88)
        if len(frames) > 1:
            delay = 50 if key == "spin_speed" else 100
            save(key, frames, [delay]*(len(frames)-1)+[500])
