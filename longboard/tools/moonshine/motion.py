"""How the wings move in the picture: motion.py bottle|moon OUT.png PROOF.png

Takes the moth's own points of light, lifts and lowers the wings, and writes where each spot of the 3840 x 2160 picture goes.
The living wallpaper (rain/scenes/moonshine.hpp) bends the Deck's own picture with it, so it needs no other pictures.
Two maps side by side, one pixel for every CELL pixels of the picture: left, what a lift of 1 radian moves (red across,
green down, 128 = nothing) and how much of the moth is here (blue); right, the part that goes with the lift squared."""
import sys

import numpy as np
from PIL import Image

import acts
import bottle
import glab
import moth
from glab import Prog, Tex

CELL, SPAN = 16, {"flat": 1300., "bent": 1000.}  # 127 steps are this many picture pixels per radian
SIDE = 2048


def places(n, first, **kw):
    """Where photon number i lands on the picture, in picture pixels."""
    end = " gl_Position=vec4(sc,0,1); gl_PointSize=1.;"
    assert end in moth.VS
    vs = moth.VS.replace(end, f" uint at=uint(gl_VertexID); gl_Position=vec4((vec2(at%{SIDE}u,at/{SIDE}u)+.5)/{SIDE // 2}.-1.,0,1); gl_PointSize=1.;")
    vs = vs[:vs.rindex(" col=")] + " col=vec3(sc,bright*k*k);\n}"
    keep, moth._prog = moth._prog, Prog(moth.FS, vs)
    t = Tex(SIDE, SIDE)
    # points() counts vertices from zero and adds `base` itself, so the grid place is the plain index
    moth.photons(t, n, first=first, chunk=n, **kw)
    moth._prog = keep
    a = t.get().reshape(-1, 4)[:n]
    t.free()
    return np.stack([(a[:, 0] * .5 + .5) * 3840, (.5 - a[:, 1] * .5) * 2160], 1), a[:, 2]


def lifted(pose, b):
    l, (x, y, z) = pose["lift"], pose["at"]
    return {**pose, "at": (x, y - .05 * b, z), "lift": (l[0] + b, l[1] + b, l[2] + .7 * b, l[3] + .7 * b)}


def blur(a, r):
    k = np.exp(-.5 * (np.arange(-3 * r, 3 * r + 1) / r) ** 2)
    k /= k.sum()
    for ax in (0, 1):
        a = np.apply_along_axis(lambda v: np.convolve(np.pad(v, 3 * int(r), "edge"), k, "valid"), ax, a)
    return a


def field(pose, mouth, ground):
    gw, gh = 3840 // CELL, 2160 // CELL
    sums = np.zeros((5, gh, gw))
    n = SIDE * SIDE
    # the photon program's own aspect comes from its target; ours is square, so say what the picture is
    real = moth.photons.__globals__["points"]
    moth.photons.__globals__["points"] = lambda p, to, c, clear, base=0, **u: real(p, to, c, clear, base=base, **{**u, "aspect": 16 / 9})
    try:
        for turn in range(3):
            kw = dict(bottle=mouth, ground=ground, most=.985)
            (p, w), (up, _), (down, _) = [places(n, turn * n, **kw, **lifted(pose, b)) for b in (0., .25, -.25)]
            v, q = (up - down) / .5, (up + down - 2 * p) / .125
            c = (p // CELL).astype(int)
            ok = (c[:, 0] >= 0) & (c[:, 0] < gw) & (c[:, 1] >= 0) & (c[:, 1] < gh) & np.isfinite(v).all(1)
            i = c[ok, 1] * gw + c[ok, 0]
            for s, x in zip(sums, (w[ok], v[ok, 0] * w[ok], v[ok, 1] * w[ok], q[ok, 0] * w[ok], q[ok, 1] * w[ok])):
                s += np.bincount(i, x, gw * gh).reshape(gh, gw)
    finally:
        moth.photons.__globals__["points"] = real
    # where there is no moth the motion is carried outward, as far as a wing can travel, and then dies away
    near, wide, far = [blur(s, 1) for s in sums], [blur(s, 5) for s in sums], [blur(s, 14) for s in sums]
    keep = near[0] / (near[0] + np.percentile(near[0][near[0] > 0], 12))
    held = wide[0] / (wide[0] + np.percentile(wide[0][sums[0] > 0], 5))
    out = [keep * a / np.maximum(near[0], 1e-9) + (1 - keep) * (held * b / np.maximum(wide[0], 1e-9) + (1 - held) * c / np.maximum(far[0], 1e-9))
           for a, b, c in zip(near[1:], wide[1:], far[1:])]
    reach = np.clip(blur((blur(sums[0], 2) > np.percentile(sums[0][sums[0] > 0], 10)).astype(float), 7) * 4, 0, 1)
    reach = reach * reach * (3 - 2 * reach)
    here = np.clip(wide[0] / np.percentile(wide[0][sums[0] > 0], 25), 0, 1)
    here = here * here * (3 - 2 * here)
    return [blur(o * reach, 1) for o in out], here, reach


if __name__ == "__main__":
    glab.start()
    what, path, proof = sys.argv[1:4]
    pose, mouth, ground = (bottle.POSE, (1.33, .085 + .3 * .8, .10), .085) if what == "bottle" else \
        (acts.AWAY, (acts.AWAY["at"][0] + .16, acts.AWAY["at"][1] - .60, -.2), .150)
    (vx, vy, qx, qy), here, reach = field(pose, mouth, ground)
    ys, xs = np.where(reach > .004)
    x0, x1, y0, y1 = max(xs.min() - 1, 0), min(xs.max() + 2, 240), max(ys.min() - 1, 0), min(ys.max() + 2, 135)
    print("cells", x0, y0, x1 - x0, y1 - y0, "picture", x0 * CELL, y0 * CELL, (x1 - x0) * CELL, (y1 - y0) * CELL, "largest", *[round(float(np.abs(a).max())) for a in (vx, vy, qx, qy)])
    code = lambda a, s: np.clip(128 + a[y0:y1, x0:x1] / s * 127, 1, 255).round().astype(np.uint8)
    m = (np.clip(here[y0:y1, x0:x1], 0, 1) * 255).round().astype(np.uint8)
    left, right = np.stack([code(vx, SPAN["flat"]), code(vy, SPAN["flat"]), m], -1), np.stack([code(qx, SPAN["bent"]), code(qy, SPAN["bent"]), m], -1)
    im = Image.fromarray(np.concatenate([left, right], 1))
    im.save(path, optimize=True)
    im.resize((im.width * 6, im.height * 6), 0).save(proof)
