#!/usr/bin/env python3
"""Preview cards for decks: a mock desktop on the deck's wallpaper (bar, an active window with the deck's
border gradient, inner glow, rounding power, opacity over blurred wallpaper, two inactive windows) plus
title, blurb and palette chips. Writes decks/<name>/preview.webp (1200x750).

    preview.py DECK|all [--out FILE] [--home DIR]   (resolves the deck exactly like `bro deck`)
"""
import argparse
import math
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

LB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LB / "lib"))
from longboard import deck as deckmod  # noqa: E402

W, H = 1200, 750
SS = 2  # supersampling for the window shapes


def font(names, size):
    for n in names:
        for d in ("/usr/share/fonts/noto", "/usr/share/fonts/TTF", "/usr/share/fonts/noto-cjk"):
            p = Path(d) / n
            if p.is_file():
                try:
                    return ImageFont.truetype(str(p), size)
                except OSError:
                    pass
    return ImageFont.load_default()


SANS_B = ["NotoSans-Bold.ttf", "DejaVuSans-Bold.ttf"]
SANS = ["NotoSans-Regular.ttf", "DejaVuSans.ttf"]
SANS_SB = ["NotoSans-SemiBold.ttf", "NotoSans-Medium.ttf", "NotoSans-Bold.ttf"]
MONO = ["NotoSansMono-Regular.ttf", "DejaVuSansMono.ttf"]
MONO_B = ["NotoSansMono-Bold.ttf", "DejaVuSansMono-Bold.ttf"]


def rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgba(h):
    h = h.lstrip("#")
    a = int(h[6:8], 16) if len(h) == 8 else 255
    return rgb(h[:6]) + (a,)


def lerp_cols(cols, t):
    """t in [0,1] array -> (N,3) float colors along the gradient stops."""
    c = np.array([rgb(x) for x in cols], dtype=np.float32)
    if len(c) == 1:
        return np.broadcast_to(c[0], t.shape + (3,)).copy()
    pos = np.clip(t, 0, 1) * (len(c) - 1)
    i0 = np.clip(pos.astype(int), 0, len(c) - 2)
    f = (pos - i0)[..., None]
    return c[i0] * (1 - f) + c[i0 + 1] * f


def sdf_box(w, h, x0, y0, x1, y1, r, p):
    """p-norm rounded box SDF in pixels (negative inside)."""
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32) + 0.5
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    hx, hy = (x1 - x0) / 2, (y1 - y0) / 2
    r = min(r, hx, hy)
    qx = np.abs(xs - cx) - (hx - r)
    qy = np.abs(ys - cy) - (hy - r)
    mx, my = np.maximum(qx, 0), np.maximum(qy, 0)
    p = max(1.0, p)
    corner = (mx ** p + my ** p) ** (1 / p) if r > 0 else np.maximum(mx, my)
    return corner + np.minimum(np.maximum(qx, qy), 0) - r, xs, ys


def window(canvas, blurred, box, d, active, content_fn=None, *, opacity=None):
    """Composite one mock window (RGBA float canvas, HxWx3) at box=(x0,y0,x1,y1) in card pixels."""
    win, pal = d["window"], d["palette"]
    x0, y0, x1, y1 = box
    sc = 0.75  # card scale vs. a 1080p desktop
    r = win["rounding"] * sc
    bw = max(1.0, win["border"] * sc)
    sd, xs, ys = sdf_box(W, H, x0, y0, x1, y1, r, win["rounding_power"])
    aa = lambda v: np.clip(0.5 - v, 0, 1)  # noqa: E731
    inside = aa(sd)
    # shadow (outside)
    if win["shadow"]:
        sr = max(1.0, win["shadow_range"] * sc)
        sh = np.clip(1 - np.clip(sd, 0, None) / sr, 0, 1) ** win["shadow_power"] * (sd > -1)
        sc_ = rgba(win["shadow_color"])
        a = sh * (sc_[3] / 255) * (1 - inside)
        canvas[:] = canvas * (1 - a[..., None]) + np.array(sc_[:3], np.float32) * a[..., None]
    # body: blurred wallpaper under the client's own background, window opacity
    op = win["opacity_active"] if active else win["opacity_inactive"]
    if opacity is not None:
        op = opacity
    body = blurred if win["blur"] else canvas.copy()
    client = np.broadcast_to(np.array(rgb(pal["bg"]), np.float32), canvas.shape).copy()
    tint = ((win.get("blur_tuning") or {}).get("acrylic") or {}).get("tint")
    if win["blur"] and win["blur_variant"] == "acrylic" and tint:
        tr, tg, tb, ta = rgba(tint)
        body = body * (1 - ta / 255) + np.array([tr, tg, tb], np.float32) * (ta / 255)
    if content_fn:
        client = content_fn(client, box)
    mixed = body * (1 - op) + client * op
    canvas[:] = canvas * (1 - inside[..., None]) + mixed * inside[..., None]
    # inner glow (active only, unless glow_inactive has alpha)
    eff = deckmod.effective_colors(d)
    ang = math.radians(win["border_angle"])
    tproj = ((xs - x0) * math.cos(ang) + (ys - y0) * math.sin(ang)) / max(1, abs((x1 - x0) * math.cos(ang)) + abs((y1 - y0) * math.sin(ang)))
    if win["glow"] and active:
        gr = max(1.0, win["glow_range"] * sc)
        g = np.clip(1 + sd / gr, 0, 1) ** win["glow_power"] * inside
        gc = lerp_cols(eff["glow"], tproj)
        a = g * 0.9 * op
        canvas[:] = canvas * (1 - a[..., None]) + gc * a[..., None]
    # border band (inside the edge)
    band = aa(sd) * aa(-(sd + bw))
    if active:
        bc = lerp_cols(eff["border"], tproj)
    else:
        bc = np.broadcast_to(np.array(rgb(win["border_inactive"][:7]), np.float32), canvas.shape)
    a = band * (op if op < 1 else 1.0)
    canvas[:] = canvas * (1 - a[..., None]) + bc * a[..., None]


def term_content(d, title_font, mono, mono_b):
    pal = d["palette"]

    def fn(client, box):
        x0, y0, x1, y1 = [int(v) for v in box]
        img = Image.fromarray(np.clip(client, 0, 255).astype(np.uint8))
        dr = ImageDraw.Draw(img)
        x, y = x0 + 22, y0 + 20
        dr.text((x, y), "~/hyprbro", font=mono_b, fill=rgb(pal["accent"]))
        spoken = {"gamergirl": "gamer girl", "golden-era": "golden era"}.get(d["name"], d["name"])
        dr.text((x + 98, y), "$ bro ride " + spoken, font=mono, fill=rgb(pal["fg"]))
        y += 28
        lines = [("🛹 riding ", pal["muted"]), (d["title"], pal["fg"])]
        dr.text((x, y), "riding " + d["title"], font=mono, fill=rgb(pal["muted"]))
        y += 22
        dr.text((x, y), "longboard: window look → applied live", font=mono, fill=rgb(pal["good"]))
        y += 22
        dr.text((x, y), "send: hyprland at full-send → applied live", font=mono, fill=rgb(pal["good"]))
        y += 34
        dr.text((x, y), "~/hyprbro", font=mono_b, fill=rgb(pal["accent"]))
        dr.text((x + 98, y), "$ bro send why", font=mono, fill=rgb(pal["fg"]))
        y += 28
        for label, val, c in (("power", "AC", pal["good"]), ("game", "none", pal["muted"]), ("level", "full-send", pal["accent2"])):
            dr.text((x, y), f"{label:<9}", font=mono, fill=rgb(pal["muted"]))
            dr.text((x + 96, y), val, font=mono_b, fill=rgb(c))
            y += 22
        y += 12
        # a row of color blocks like a terminal palette test
        bx = x
        for c in d["palette"]["rainbow"][:8]:
            dr.rounded_rectangle((bx, y, bx + 34, y + 16), radius=3, fill=rgb(c))
            bx += 40
        y += 30
        if d["name"] == "gamergirl":
            warn, bad = pal["warn"], pal["bad"]
            dr.polygon([(x + 7, y + 1), (x + 14, y + 14), (x, y + 14)], fill=warn)
            dr.text((x + 22, y), "Warning: disk 91%", font=mono_b, fill=warn)
            ex = x + 210
            dr.line([(ex, y + 3), (ex + 10, y + 13)], fill=bad, width=2)
            dr.line([(ex + 10, y + 3), (ex, y + 13)], fill=bad, width=2)
            dr.text((ex + 19, y), "Error: sync failed", font=mono_b, fill=bad)
        else:
            dr.text((x, y), "warn: disk 91%", font=mono, fill=rgb(pal["warn"]))
            dr.text((x + 170, y), "error: none, bro", font=mono, fill=rgb(pal["bad"]))
        return np.asarray(img, dtype=np.float32)
    return fn


def card(name: str, out: Path) -> Path:
    d = deckmod.resolve(name)
    pal, win = d["palette"], d["window"]
    gamer_girl = d["name"] == "gamergirl"
    wp = d.get("wallpaper")
    if gamer_girl:
        variants = (d.get("wallpapers") or {}).get("variants", [])
        wp = next((f for f in variants if Path(f).name == "wallpaper-2.jpg"), wp)
    if wp and Path(wp).is_file():
        bg = Image.open(wp).convert("RGB")
        s = max(W / bg.width, H / bg.height)
        bg = bg.resize((math.ceil(bg.width * s), math.ceil(bg.height * s)), Image.LANCZOS)
        bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    else:
        bg = Image.new("RGB", (W, H), rgb(pal["bg"]))
    canvas = np.asarray(bg, dtype=np.float32).copy()
    blur_r = (win["blur_size"] * max(1, win["blur_passes"])) * 0.75 if win["blur"] else 0
    blurred = np.asarray(bg.filter(ImageFilter.GaussianBlur(max(0.1, blur_r))), dtype=np.float32)
    if win["blur"] and win.get("blur_vibrancy", 0):
        g = blurred.mean(axis=-1, keepdims=True)
        blurred = np.clip(g + (blurred - g) * (1 + win["blur_vibrancy"]), 0, 255)

    title_f = font(SANS_B, 46)
    blurb_f = font(SANS, 19)
    mono = font(MONO, 15)
    mono_b = font(MONO_B, 15)
    small = font(SANS_SB, 13)

    # inactive windows first, then the active one
    pane_backdrop, pane_opacity = blurred, None
    if gamer_girl:
        # Empty gallery panes reveal the garden. The terminal uses the actual deck settings.
        pane_backdrop = np.asarray(bg.filter(ImageFilter.GaussianBlur(2.4)), dtype=np.float32)
        pane_opacity = .40
    window(canvas, pane_backdrop, (800, 62, 1150, 300), d, False, opacity=pane_opacity)
    window(canvas, pane_backdrop, (800, 318, 1150, 520), d, False, opacity=pane_opacity)
    window(canvas, blurred, (50, 62, 780, 520), d, True, term_content(d, title_f, mono, mono_b))

    img = Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8)).convert("RGBA")
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    if gamer_girl:
        alternate = Path(wp).with_name("neon-headset.jpg") if wp else None
        if alternate and alternate.is_file():
            with Image.open(alternate) as source:
                focus = source.crop((source.width * .46, source.height * .04,
                                     source.width * .94, source.height * .86))
                inset = ImageOps.contain(focus.convert("RGB"), (140, 83), Image.Resampling.LANCZOS)
            chip_x, chip_y = 898, 357
            dr.rounded_rectangle((chip_x, chip_y, chip_x + 155, chip_y + 124), radius=9,
                                 fill=rgb(pal["bg"]) + (203,), outline=rgb(pal["muted"]) + (132,))
            ov.paste(inset, (chip_x + (155 - inset.width) // 2, chip_y + 7))
            label = "Neon desk"
            label_x = chip_x + (155 - dr.textlength(label, font=small)) / 2
            dr.text((label_x, chip_y + 96), label, font=small, fill=pal["fg"])
    # bar
    sr = rgb(pal["surface"])
    dr.rounded_rectangle((0, -14, W, 40), radius=14, fill=sr + (225,))
    dr.text((18, 12), "", font=small, fill=rgb(pal["accent"]))
    for i in range(5):
        cx = W // 2 - 60 + i * 30
        if i == 1:
            dr.rounded_rectangle((cx - 12, 14, cx + 12, 26), radius=6, fill=rgb(pal["accent"]))
        else:
            dr.ellipse((cx - 5, 15, cx + 5, 25), fill=rgb(pal["muted"]))
    dr.text((22, 11), "HyprBro", font=small, fill=rgb(pal["fg"]))
    dr.text((W - 120, 11), "10:42 PM", font=small, fill=rgb(pal["fg"]))
    dr.ellipse((W - 150, 15, W - 140, 25), fill=rgb(pal["good"]))
    # info panel
    panel_top = 548
    grad = np.linspace(0, 1, H - panel_top + 40)
    for i, a in enumerate(grad):
        y = panel_top - 40 + i
        dr.line((0, y, W, y), fill=rgb(pal["bg"]) + (int(min(1, a * 1.6) * 235),))
    dr.text((50, panel_top + 4), d["title"], font=title_f, fill=rgb(pal["fg"]))
    tw = dr.textlength(d["title"], font=title_f)
    label_color = rgb(pal["fg"] if gamer_girl else pal["muted"])
    dr.text((50 + tw + 18, panel_top + 26), d["name"], font=small, fill=label_color)
    # blurb, wrapped
    words, line, y = d["blurb"].split(), "", panel_top + 66
    for wd in words:
        t = (line + " " + wd).strip()
        if dr.textlength(t, font=blurb_f) > 760:
            dr.text((50, y), line, font=blurb_f, fill=rgb(pal["muted"]))
            y += 26
            line = wd
        else:
            line = t
    if line:
        dr.text((50, y), line, font=blurb_f, fill=rgb(pal["muted"]))
    # palette chips + gradient bar
    cx = 860
    chips = ["bg", "surface", "muted", "fg", "accent", "accent2", "good", "warn", "bad"]
    for i, k in enumerate(chips):
        x = cx + (i % 5) * 62
        y = panel_top + 10 + (i // 5) * 62
        dr.rounded_rectangle((x, y, x + 50, y + 40), radius=10, fill=rgb(pal[k]), outline=rgb(pal["muted"]) + (90,), width=1)
        dr.text((x + 2, y + 43), k, font=font(SANS, 11), fill=label_color)
    # the per-workspace set (opt-in), as three little desktops under the chips
    ws = d.get("wallpapers") or {}
    kind = next((k for k in ("continuation", "variants") if ws.get(k)), None)
    if kind:
        files = [Path(f) for f in ws[kind][:3] if Path(f).is_file()]
        tw, th_, gap = 92, 52, 7
        x0 = cx
        y0 = H - 10 - th_
        for i, f in enumerate(files):
            th = Image.open(f).convert("RGB")
            th.thumbnail((tw * 4, th_ * 4))
            th = th.resize((tw, th_), Image.LANCZOS)
            img_tmp = Image.new("RGBA", (tw, th_))
            img_tmp.paste(th, (0, 0))
            ov.paste(img_tmp, (x0 + i * (tw + gap), y0))
            dr.rounded_rectangle((x0 + i * (tw + gap) - 1, y0 - 1, x0 + i * (tw + gap) + tw, y0 + th_), radius=4,
                                 outline=rgb(pal["muted"]) + (140,), width=1)
        lab = font(SANS, 11)
        dr.text((x0 - 12 - dr.textlength("workspaces", font=lab), y0 + 12), "workspaces", font=lab, fill=rgb(pal["muted"]))
        dr.text((x0 - 12 - dr.textlength(kind, font=lab), y0 + 27), kind, font=lab, fill=rgb(pal["muted"]))
    eff = deckmod.effective_colors(d)
    gx0, gx1, gy = 50, 780, H - 26
    t = np.linspace(0, 1, gx1 - gx0)
    cols = lerp_cols(eff["border"], t)
    for i, c in enumerate(cols):
        dr.line((gx0 + i, gy, gx0 + i, gy + 6), fill=tuple(int(v) for v in c) + (255,))
    img = Image.alpha_composite(img, ov).convert("RGB")
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=88, method=6)
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("deck")
    p.add_argument("--out")
    a = p.parse_args(argv)
    names = [e["name"] for e in deckmod.all_decks() if e["origin"] == "builtin"] if a.deck == "all" else [a.deck]
    for n in names:
        _p, ddir, _o = deckmod.find(n)
        out = Path(a.out) if a.out and len(names) == 1 else ddir / "preview.webp"
        print(n, card(n, out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
