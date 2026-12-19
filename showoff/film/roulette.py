"""Sample the installed House renderer on the film clock. No desktop worker."""
import os
import struct
import sys
from pathlib import Path

import cairo

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bruddy/src"))
from figure import Renderer
from figure.heads import DECK_HEADS

W, H = 336, 300


def bitmap():
    # Qt's BITMAPV4 decoder supports an alpha mask and top-down rows.
    fd = os.memfd_create("showoff")
    buf = bytearray(122)
    struct.pack_into("<2sI4xIIiiHHII", buf, 0, b"BM", 122+4*W*H, 122, 108, W, -H, 1, 32, 3, 4*W*H)
    struct.pack_into("<5I", buf, 54, 0xff0000, 0xff00, 0xff, 0xff000000, 0x73524742)
    os.write(fd, buf)
    return fd


def draw(actor, ctx, t, name):
    pose = {}
    y = 265
    if t < 6:
        # Enter on the windup to the .82 s kick, land the 1.86 s catch
        # before the wipe, then rejoin the original clip at the two-second cut.
        move, local = "sack", .68 + .66*t if t < 2 else t
    elif t < 11:
        move, local = "board", t-6
    elif t < 13:
        move, local = "edge_pull_up", t-11
        u = min(1, local/1.35)
        pose["_beat"] = (move, local, {"reveal": u})
        y += 96*(1-u)
    else:
        move, local = "peek_around", t-13
        pose["_beat"] = (move, local, {"reveal": min(1, local/.55), "look": (.5, .3), "inset": 8})
    return actor.frame(ctx, pose, None, (move, local, 0),
                       ("house", DECK_HEADS[name], False), -1 if move == "peek_around" else 1, 150, y, 2, 1, None)


def main(name):
    actor = Renderer()
    actor.open()
    ctx = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H))
    files = [bitmap(), bitmap()]
    draw(actor, ctx, 0., name)
    print("ready", flush=True)
    for i, line in enumerate(sys.stdin):
        img = draw(actor, ctx, float(line), name)
        if img is None:
            return 1
        fd = files[i % 2]
        os.pwrite(fd, img.get_data(), 122)
        print(f"frame /proc/{os.getpid()}/fd/{fd}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
