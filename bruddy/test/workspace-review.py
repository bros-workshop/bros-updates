"""Render a native-size synthetic workspace review with the real actor and controller."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import argparse
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).resolve().parent))
from workspace_page import BLOCK_DOWN, BLOCK_UP, HEIGHT, PROTECTED, WIDTH, page, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import actor
import desktop
import terrain
from bruddy_settings import DEFAULTS

BOUNDS = (0, 0, WIDTH, HEIGHT)
INSET_APP = (0, 0, 1100, HEIGHT)
MONITOR = {"id": 1, "width": WIDTH, "height": HEIGHT, "x": 0, "y": 0,
           "scale": 1, "name": "synthetic"}
SNAPSHOT = {"monitor": 1, "focus": 1, "windows": [{"id": 1, "box": BOUNDS, "fullscreen": True}]}
DECK = {"name": "golden-era", "motif": "ring"}
CANVAS = actor.bounds(72)
COMPOSER = (575, 614)
FPS = 20


class ReviewActor(desktop.Session):
    def draw(self, body, point, plane, facing, cache=None, sample=None):
        self.last_picture = body, point, facing


def sample(helper):
    def run(images):
        data = b"".join(im.convert("RGBA").tobytes() for im in images)
        result = subprocess.check_output([helper, "--workspace"], input=data)
        return [tuple(map(int, row.split()[:2])) for row in result.splitlines()]

    quiet, scrolling = page(), page(96, typing=True)
    start, stable = run((quiet, scrolling))
    assert start == stable
    occupied = BLOCK_UP if start[1] < 300 else BLOCK_DOWN
    _, _, end = run((quiet, scrolling, page(96, occupied, True)))
    assert start != end and min(start+end) >= 0, (start, end)
    return start, end, occupied


def encodable(im):
    buffer = BytesIO()
    im.save(buffer, format="PNG")
    return buffer.getvalue()


def pointer_at(t, target):
    staging = (1000, 222)
    if t < 3.25:
        start, end = COMPOSER, staging
        progress = max(0, (t-2.65)/.60)
    else:
        start, end = staging, target
        progress = min(1, (t-3.25)/.70)
    return tuple(a+(b-a)*progress for a, b in zip(start, end))


def review(out, mode, helper):
    if mode == "geometry":
        origin = desktop.geometry_camp(INSET_APP, [], BOUNDS, CANVAS, COMPOSER).point
        pointed = origin[0], origin[1]-CANVAS[1]/2
        arrival = desktop.geometry_camp(INSET_APP, [], BOUNDS, CANVAS, pointed, origin).point
        occupied = None
    else:
        origin, arrival, occupied = sample(helper)
        pointed = COMPOSER
    result = out / f"{mode}.apng"
    command = ["ffmpeg", "-loglevel", "error", "-y", "-framerate", str(FPS), "-f", "image2pipe",
               "-i", "-", "-plays", "1", "-f", "apng", str(result)]
    session = ReviewActor(Mock(), out / "actor")
    frames = []
    panels = {0, 42, 64, 73, 91, 153}
    cfg = dict(DEFAULTS, interactivity="camp")
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        for frame in range(194):
            t = frame/FPS
            # Condense the undisturbed wait before the normal idle timer.
            now = 100+t+(10.2 if t >= 6.8 else 0)
            blocked = t >= 3.2 and occupied
            raw = page(round(96*max(0, min(1, (t-1.15)/1.5))), blocked, typing=t >= 1.15)
            if mode == "geometry":
                ImageDraw.Draw(raw).rectangle((1100, 0, WIDTH, HEIGHT), fill="#10151e")
            pointer = pointer_at(t, pointed) if mode == "geometry" else COMPOSER
            with patch.object(desktop.time, "monotonic", return_value=now):
                if mode == "geometry":
                    desktop.follow_geometry(session, MONITOR, INSET_APP, [], BOUNDS, CANVAS, pointer,
                                            DECK, cfg, "full-send", now)
                elif frame in (0, 77):
                    point = origin if frame == 0 else arrival
                    session.follow(MONITOR, [terrain.Contact(1, *point, "overlay", facing=-1, camp=True)],
                                   [], BOUNDS, SNAPSHOT, DECK, cfg, "full-send")
                elif frame == 64:
                    session.yield_camp()
                session.tick()
            image = raw.convert("RGBA")
            model = session.last_picture
            if model:
                pose, (x, y), facing = model
                sprite = actor.draw.surface_to_pil(actor.render(DECK, 72, pose, facing=facing))
                left, top = round(x-sprite.width/2), round(y+2-sprite.height)
                l, t0, r, b = sprite.getbbox() or (0, 0, 0, 0)
                sprite_box = left+l, top+t0, left+r, top+b
                for rect in [*PROTECTED, *([blocked] if blocked else [])]:
                    assert not desktop.overlap(
                        (sprite_box[0], sprite_box[1], r-l, b-t0),
                        (rect[0], rect[1], rect[2]-rect[0], rect[3]-rect[1])), (frame, sprite_box, rect)
                image.alpha_composite(sprite, (left, top))
            px, py = pointer
            ImageDraw.Draw(image).polygon([(px, py), (px+3, py+19), (px+8, py+13), (px+14, py+14)],
                                         fill="#e9f2fc", outline="#151821")
            if frame in panels:
                frames.append((frame, image))
            encoder.stdin.write(encodable(image))
        encoder.stdin.close()
        if encoder.wait() != 0:
            raise RuntimeError("Could not encode review animation")
    strip = Image.new("RGB", (WIDTH*2, (HEIGHT+36)*3), "#151821")
    for n, (frame, image) in enumerate(frames):
        x, y = n % 2*WIDTH, n // 2*(HEIGHT+36)
        strip.paste(image, (x, y))
        text(ImageDraw.Draw(strip), x+14, y+HEIGHT+5, f"{out.name} · {mode} · frame {frame} · {frame/FPS:.2f} s")
    strip.save(out / f"{mode}-strip.png")
    print(mode, "camp", origin, "→", arrival, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("helper", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for mode in ("geometry", "sampler"):
        review(args.out, mode, args.helper)
