"""Checks one run of test/nested_welcome.sh: the welcome on screen is the art drawn once, at the final size.

    welcome_check.py OUT NAME PIECE TRACE LINGO      -> prints findings, exit 0 when the run is clean
    welcome_check.py --shots OUT DST PREFIX          -> window crops of every run as small WebPs in DST
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
import re
import sys

MON_X, MON_Y, SCALE = 3000, 0, 1.5
TEXT_PIECES = {"motif", "sunset", "cube"}


def crop(png, geom):
    from PIL import Image
    im = Image.open(png).convert("RGB")
    x, y, w, h = geom
    box = (round((x - MON_X) * SCALE), round((y - MON_Y) * SCALE), round((x - MON_X + w) * SCALE),
           round((y - MON_Y + h) * SCALE))
    return im.crop(box)


def lines_of(path):
    try:
        ls = open(path, encoding="utf-8", errors="replace").read().split("\n")
    except OSError:
        return []
    return [x.rstrip() for x in ls]


def trace_block(trace, name):
    out, on = [], False
    for line in lines_of(trace):
        if line.startswith("=== "):
            on = line == "=== " + name
            continue
        if on and line:
            out.append(line)
    return out


def kv(line):
    return dict(m.groups() for m in re.finditer(r"(\w+)=(\S*)", line))


def check(out, name, piece, trace, lingo):
    bad = []
    geom = [float(v) for v in open(os.path.join(out, name + ".geom")).read().split()]
    cols, rows, reserve = (int(v) for v in open(os.path.join(out, name + ".size")).read().split())
    avail = rows - reserve
    print(f"window {int(geom[2])}x{int(geom[3])} logical = {cols}x{rows} cells, prompt {reserve} line(s)")
    scr = lines_of(os.path.join(out, name + ".txt"))
    ref = lines_of(os.path.join(out, name + ".ref.txt"))
    while scr and not scr[-1]:
        scr.pop()
    # the art and the tip sentence: the clean draw's first `avail` rows (its own prompt never came: `sleep`)
    want = ref[:avail]
    got = scr[:avail]
    if True:  # image pieces too: their caption and the tip sentence are text
        if got != want:
            diff = [i for i in range(max(len(got), len(want)))
                    if (got[i] if i < len(got) else None) != (want[i] if i < len(want) else None)]
            bad.append(f"screen text differs from one clean draw in {len(diff)} of {avail} rows (first: row {diff[0]})")
            # a shifted copy: the screen's rows equal the clean draw's rows one or more lines off
            for k in (1, 2, 3):
                if len(diff) > 2 and got[k:k + 8] == want[:8] and any(want[:8]):
                    bad.append(f"  the art on screen starts {k} row(s) above where it was drawn (the screen scrolled)")
                if len(diff) > 2 and got[:8] == want[k:k + 8] and any(want[:8]):
                    bad.append(f"  the art on screen starts {k} row(s) below the clean draw")
        if want and want.count(want[0]) == 1 and want[0] and scr.count(want[0]) != 1:
            bad.append(f"the art's first row appears {scr.count(want[0])} times on screen")
    tail = [x for x in scr[avail:] if x.strip()]
    if not tail or not tail[-1].lstrip().startswith(("❯", ">", "$")):
        bad.append(f"the prompt is not under the art: {tail[-2:]!r}")
    # pixels: the art rows of the window against the clean draw
    try:
        from PIL import ImageChops
        a, b = crop(os.path.join(out, name + ".png"), geom), crop(os.path.join(out, name + ".ref.png"), geom)
        h = int(a.height * (avail - 1) / rows) - 4
        if h > 8:
            box = (0, 0, a.width, h)
            d = ImageChops.difference(a.crop(box), b.crop(box)).convert("L").point(lambda v: 255 if v > 48 else 0)
            frac = sum(1 for v in d.tobytes() if v) / (a.width * h)
            print(f"pixels differing from one clean draw (art rows): {frac * 100:.2f} %")
            if frac > 0.004:
                bad.append(f"the window shows {frac * 100:.1f} % different pixels than a single clean draw")
    except (OSError, ImportError) as e:
        bad.append(f"no pixel comparison: {e}")
    # the trace: every placement carries lingo's id, the sweep never sends one, transient sizes aren't cached
    tb = trace_block(trace, name)
    if not tb:
        bad.append("no trace (LINGO_WELCOME_TRACE): this build doesn't write one")
    for line in tb:
        d = kv(line)
        if int(d.get("gfx", 0)) and d.get("ids") in (None, "", "none"):
            bad.append(f"a graphics placement without lingo's image id: {line}")
        if d.get("ev") == "sweep" and int(d.get("gfx", 0)):
            bad.append(f"the sweep re-sent a graphics placement: {line}")
        if d.get("ev") in ("show", "cat", "redraw"):
            print("trace:", line)
    draws = [kv(x) for x in tb if kv(x).get("ev") in ("show", "cat", "redraw")]
    if draws:
        last = draws[-1]
        if (int(last.get("cols", 0)), int(last.get("rows", 0))) != (cols, rows):
            bad.append(f"the last draw was for {last.get('cols')}x{last.get('rows')}, the window is {cols}x{rows}")
    for x in bad:
        print("FAIL:", x)
    return 0 if not bad else 1


def shots(out, dst, prefix):
    import glob
    for f in sorted(glob.glob(os.path.join(out, "*.geom"))):
        name = os.path.basename(f)[:-5]
        png = os.path.join(out, name + ".png")
        if not os.path.exists(png):
            continue
        geom = [float(v) for v in open(f).read().split()]
        im = crop(png, geom)
        im.thumbnail((960, 960))
        im.save(os.path.join(dst, f"{prefix}-welcome-{name}.webp"), quality=84)


if __name__ == "__main__":
    if sys.argv[1] == "--shots":
        shots(*sys.argv[2:5])
        sys.exit(0)
    sys.exit(check(*sys.argv[1:6]))
