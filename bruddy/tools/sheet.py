#!/usr/bin/env python3
"""Round-3 character sheet: the body (front / 3-4 / profile), the face language,
all seven heads in three emotional states (calm, excited, sleepy) at 96 and 64 px
on each deck's wallpaper, light and dark window edges, the Business alternative,
and the Zalgo glitch hiccup. usage: sheet.py [OUT.png]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa
import common

BG = (10, 9, 16, 255)
DIM = (0.6, 0.65, 0.75, 1)
S64 = 64 / 96   # 96 px = top of the head effect at default size; 64 px is two thirds


def stand(t=0.8, **kw):
    p = rig.full_pose(rig.POSES["stand"])
    p.update(kw)
    p["_time"] = t
    return p


def sit(t=0.8, **kw):
    p = rig.full_pose(rig.POSES["sit_edge"])
    p.update(kw)
    p["_time"] = t
    return p


def put(sheet, img, xy):
    sheet.alpha_composite(img, (int(xy[0]), int(xy[1])))


def text(sheet, s, x, y, size=12, color=DIM, bold=False, align="left"):
    sf, ctx = common.ctx_on(sheet)
    common.label(ctx, s, x, y, size, color=color, weight=cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL,
                 align=align)
    return draw.surface_to_pil(sf)


def cell(deck, w, h, pose, scale, where, ledge=None, opts=None):
    img = common.wallpaper(deck, w, h, where)
    s, ctx = common.ctx_on(img)
    base = h - 10
    if ledge is not None:
        base = h - 30
        common.window_edge(ctx, deck, 6, base, w - 12, 60, light=ledge, scale=0.75)
    draw.draw_bruddy(ctx, pose, deck, w / 2 - (5 * scale if ledge is not None else 0), base, scale=scale, head_opts=opts)
    return draw.surface_to_pil(s)


STATES = [("calm", {"eyes": "open"}),
          ("excited", {"eyes": "happy", "fx_excite": 1.0, "mouth": "smile"}),
          ("sleepy", {"eyes": "half", "fx_sleep": 0.7})]


def main(out):
    rig.set_body()
    W = 1900
    sheet = Image.new("RGBA", (W, 3000), BG)
    sheet = text(sheet, "Little Bro  ·  character sheet  ·  round 4", 30, 46, 26, (0.93, 0.94, 0.97, 1), True)
    sheet = text(sheet, "chubby 0.2 (the house default; see bodies.webp for 0..1). Heads ARE the deck effect, and the face is made of it. "
                 "96 px = feet to the top of the effect at 1x.", 30, 72, 13)
    # A body
    y = 100
    sheet = text(sheet, "A  body", 30, y + 20, 18, (0.93, 0.94, 0.97, 1), True)
    panel = Image.new("RGBA", (900, 330), (16, 14, 26, 255))
    for i, turn in enumerate((0.0, 0.5, 1.0)):
        ps, pctx = common.ctx_on(panel)
        draw.draw_bruddy(pctx, stand(turn=turn, gaze_x=0.0 if turn == 0 else 0.3), "golden-era", 150 + i * 300, 300, scale=2.6)
        panel = draw.surface_to_pil(ps)
        panel = text(panel, ("front", "three-quarter", "profile")[i], 150 + i * 300, 322, 12, align="center")
    put(sheet, panel, (30, y + 34))
    notes = ["chubby is a slider 0..1; 0.2 is the house default: a slim figure that keeps",
             "  with round 2's lessons in thin form: mitten hands, round feet, soft shading,",
             "  a torso capsule that squashes and stretches (torso_sq)",
             "mitten hands (r 3.6), rounded oval feet: planted feet read at 64 px",
             "lavender shade under a white light pass, dark outline: reads on any wallpaper",
             "head: a stable center and radius for every deck; the effect streams beyond it",
             "every clip, IK target and prop adapts to the body (rig.adapt):",
             "  one set of clip data drives chubby 0 through 1",
             "joint limits: knees [-160, 6], elbows [-6, 165] when turned > 0.45"]
    for i, n in enumerate(notes):
        sheet = text(sheet, n, 960, y + 70 + i * 22, 13, (0.9, 0.91, 0.95, 1))
    for i, (sc, lab) in enumerate(((1.0, "96 px"), (S64, "64 px"))):
        put(sheet, cell("hellfire", 120, 130, stand(), sc, (0.3, 0.3)), (960 + i * 130, y + 270))
        sheet = text(sheet, lab, 1020 + i * 130, y + 415, 11, align="center")
    c = cell("hellfire", 70, 90, stand(), S64, (0.3, 0.3))
    put(sheet, c.resize((140, 180), Image.NEAREST), (1230, y + 250))
    sheet = text(sheet, "64 px, 2x nearest", 1300, y + 445, 11, align="center")

    # B face
    y = 570
    sheet = text(sheet, "B  face language", 30, y + 20, 18, (0.93, 0.94, 0.97, 1), True)
    sheet = text(sheet, "the eyes do most of the acting; a mouth appears only for a smile, an 'o', a yawn or speech", 230, y + 20, 13)
    faces = [("open", "open", {}), ("half", "half: bored, composed, dry", {}), ("closed", "closed: content, asleep", {}),
             ("happy", "happy", {}), ("wide", "wide: surprised", {}), ("squint", "> <  impact, effort", {}),
             ("focus", "focus: locked in", {}), ("flat", "the flat look", {}), ("suave", "suave", {}),
             ("open", "glance", {"gaze_x": -0.9}), ("happy", "chuckle", {"mouth": "smile"}), ("dizzy", "dizzy", {})]
    for i, (e, lab, ex) in enumerate(faces):
        c = Image.new("RGBA", (146, 120), (16, 14, 26, 255))
        cs, cctx = common.ctx_on(c)
        p = stand(turn=0.2, eyes=e, **{"gaze_x": 0.0, **ex})
        heads.draw(cctx, "business", (73, 62), 44, 0, 0.6, (0, 0), 1, 0.2, p, parts=("live",), opts={"style": "tie"})
        put(sheet, draw.surface_to_pil(cs), (30 + i * 152, y + 34))
        sheet = text(sheet, lab, 30 + i * 152 + 73, y + 170, 10, align="center")

    # C heads x states
    y = 760
    sheet = text(sheet, "C  seven heads, three emotional states each", 30, y + 20, 18, (0.93, 0.94, 0.97, 1), True)
    cols = []
    x = 250
    for st, _ in STATES:
        cols.append((x, st))
        x += 150 + 110 + 10
    x_win = x
    for cx, st in cols:
        sheet = text(sheet, st + ": 96 | 64", cx + 120, y + 44, 12, (0.85, 0.87, 0.93, 1), align="center")
    sheet = text(sheet, "on a light | dark window (96)", x_win + 170, y + 44, 12, (0.85, 0.87, 0.93, 1), align="center")
    rowh = 196
    notes = {"golden-era": "smoked glass (the backdrop, blurred and tinted) in a neon ring, Plasma billowing around; eyes are neon light in the glass",
             "hellfire": "the torch as a head; the flame parts around two dark hollows that licks cross; asleep, two ember glows in the coal",
             "hyperborea": "Dry Ice as a head; the eyes are clearings in the fog, rims lit by the aurora, strands drifting across",
             "hackerman": "Hackerman as a head (the reference): the eyes are lit glyph pixels of the same code; races when excited; types thoughts",
             "vaporwave": "the ADHD sun: banded, slices scrolling; awake the eyes are sun through a dark visor band, sleepy they sit on the cap",
             "business": "the one solid head: dark ball, crisp side part, the party in the back",
             "zalgo": "prism glass: the backdrop split into color planes; block eyes split, drop a frame and re-form; never scary"}
    for r_, deck in enumerate(DECK_ORDER):
        yy = y + 56 + r_ * rowh
        pal = heads.palette(deck)
        sheet = text(sheet, pal["_title"], 30, yy + 40, 15, (0.93, 0.94, 0.97, 1), True)
        sheet = text(sheet, heads.style_for(deck)["style"], 30, yy + 58, 11)
        words, line, ly = notes[deck].split(), "", yy + 80
        for wd in words:
            if len(line) + len(wd) > 30:
                sheet = text(sheet, line, 30, ly, 10)
                line, ly = "", ly + 14
            line += wd + " "
        sheet = text(sheet, line, 30, ly, 10)
        for k, (cx, (st, fx)) in enumerate(zip([c[0] for c in cols], STATES)):
            t = 0.3 + 0.37 * r_ + 0.11 * k
            p = stand(t, turn=0.4, gaze_x=0.25, **fx)
            if deck == "hackerman" and st == "excited":
                p.update({"fx_text": "nice."})
            put(sheet, cell(deck, 150, 186, p, 1.0, (0.25 + 0.2 * k, 0.35)), (cx, yy))
            put(sheet, cell(deck, 110, 186, p, S64, (0.25 + 0.2 * k, 0.35)), (cx + 152, yy))
        p = sit(0.5 + 0.3 * r_, gaze_x=0.3)
        put(sheet, cell(deck, 170, 186, p, 1.0, (0.5, 0.5), ledge=True), (x_win, yy))
        put(sheet, cell(deck, 170, 186, p, 1.0, (0.5, 0.5), ledge=False), (x_win + 174, yy))

    # D alternatives and the hiccup
    y = 760 + 56 + 7 * rowh + 20
    sheet = text(sheet, "D  alternatives and moments", 30, y + 20, 18, (0.93, 0.94, 0.97, 1), True)
    items = [("hellfire", {"eyes_style": "core"}, stand(turn=0.4, gaze_x=0.2), "Hellfire alt: hot-core eyes"),
             ("zalgo", {"style": "zalgo_blocks"}, stand(turn=0.4, gaze_x=0.2), "Zalgo B: macroblocks"),
             ("business", {"style": "mullet_glint"}, stand(turn=0.4, gaze_x=0.2), "Business alt: glints"),
             ("zalgo", None, stand(turn=0.4, gaze_x=0.2, fx_glitch=1.0, eyes="wide"), "Zalgo hiccup (fx_glitch 1)"),
             ("zalgo", None, stand(turn=0.6, gaze_x=-0.9, eyes="half"), "...and checking nobody saw"),
             ("hellfire", None, stand(turn=0.4, fx_sleep=1.0, eyes="closed"), "Hellfire asleep: coal + pilot"),
             ("hyperborea", None, stand(turn=0.4, fx_impact=1.0, eyes="squint"), "Dry Ice puffing on impact"),
             ("hackerman", None, stand(turn=0.4, fx_think=1.0, fx_text="hmm...", fx_type=0.7), "Hackerman typing a thought"),
             ("golden-era", None, stand(turn=0.4, fx_impact=1.0, squash=0.82, eyes="squint"), "Neon ring squashed on impact")]
    for i, (deck, opts, p, lab) in enumerate(items):
        put(sheet, cell(deck, 170, 190, p, 1.25, (0.4, 0.4), opts=opts), (30 + i * 185, y + 34))
        sheet = text(sheet, lab, 30 + i * 185 + 85, y + 240, 10, align="center")
    sheet = sheet.crop((0, 0, W, y + 260))
    sheet.convert("RGB").save(out, quality=90, method=6) if out.endswith(".webp") else sheet.convert("RGB").save(out)
    print(out, sheet.size)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(SHOTS, "character-sheet.webp"))
