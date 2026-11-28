"""SVG builders for the HyprBro icon look: squircle tiles (Hyprland rounding_power corners), glass plate,
gloss, rim light and soft shadow. Everything is in a 256x256 viewBox; callers render with librsvg.

Two looks (deck fit.icon_style):
  glass  dark deck-tinted glass plate, the app's own color as a backglow, subtle gloss (default)
  candy  saturated gradient tile in the app color, strong golden-era gloss
"""
import base64
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import fitdeck  # noqa: E402

VB = 256.0


def squircle_path(x, y, w, h, r, power=4.0, steps=18):
    """Rectangle with superellipse corners |dx|^p + |dy|^p = r^p (Hyprland's rounding_power)."""
    r = min(r, w / 2, h / 2)
    p = max(1.5, float(power))
    pts = []
    corners = [(x + w - r, y + r, 0), (x + w - r, y + h - r, 1), (x + r, y + h - r, 2), (x + r, y + r, 3)]
    for cx, cy, q in corners:
        for i in range(steps + 1):
            t = (q * 90 - 90 + 90 * i / steps) * math.pi / 180.0
            c, s = math.cos(t), math.sin(t)
            dx = math.copysign(abs(c) ** (2.0 / p), c) * r
            dy = math.copysign(abs(s) ** (2.0 / p), s) * r
            pts.append((cx + dx, cy + dy))
    return "M" + " L".join("%.2f,%.2f" % pt for pt in pts) + " Z"


def hexc(c):
    return fitdeck.to_hex(c)


class Look:
    """Colors and geometry shared by every tile of one theme build."""

    def __init__(self, deck):
        pal = deck["palette"]
        self.deck = deck
        self.style = fitdeck.get(deck, "fit.icon_style", "glass")
        if self.style not in ("glass", "candy"):
            self.style = "glass"
        self.folder_glass = fitdeck.get(deck, "fit.folder_glass", "aero")
        if self.folder_glass not in ("aero", "smoked"):
            self.folder_glass = "aero"
        self.power = float(fitdeck.get(deck, "window.rounding_power", 4) or 4)
        self.bg = fitdeck.rgb(pal["bg"])
        self.surface = fitdeck.rgb(pal["surface"])
        self.fg = fitdeck.rgb(pal["fg"])
        self.accent = fitdeck.rgb(pal["accent"])
        self.accent2 = fitdeck.rgb(pal["accent2"])
        self.rainbow = [fitdeck.rgb(c) for c in pal["rainbow"]]

    def rb(self, i):
        """i-th rainbow color, cycling (decks may have 1-8 stops)."""
        return self.rainbow[i % len(self.rainbow)]

    def norm_tint(self, c, L=0.68, cmax=0.17):
        import numpy as np
        lab = fitdeck.rgb_to_oklab(np.array(c, dtype=float))
        C = math.hypot(lab[1], lab[2])
        if C < 1e-4:
            return tuple(fitdeck.oklab_to_rgb(np.array([L, 0, 0])).tolist())
        k = min(cmax, max(0.09, C)) / C
        return tuple(fitdeck.oklab_to_rgb(np.array([L, lab[1] * k, lab[2] * k])).tolist())


# ---------------------------------------------------------------------------------------- tile
def tile_svg(look, tint, inner, small=False, mask_mode=False, plate=None, glow_scale=1.0):
    """Full icon SVG: tile + inner content (SVG fragment in the 256 box) + gloss/rim/shadow.

    tint: app color (rgb floats). inner: SVG markup drawn clipped to the tile.
    plate: optional (top, bottom) colors overriding the style's plate gradient (originals use it).
    """
    m = 7.0 if small else 14.0
    T = VB - 2 * m
    r = T * (0.30 if look.power >= 3 else 0.235)
    sq = squircle_path(m, m, T, T, r, look.power)
    tint_n = look.norm_tint(tint)
    if plate is not None:
        top, bot = plate
    elif look.style == "candy":
        top = look.norm_tint(tint, L=0.74, cmax=0.24)      # round 2: more vibrant candy
        bot = look.norm_tint(tint, L=0.46, cmax=0.22)
    else:
        top = fitdeck.mix(fitdeck.lighten(look.surface, 0.07), tint_n, 0.26)
        bot = fitdeck.mix(look.bg, tint_n, 0.10)
    glow_a = 0.0 if (look.style == "candy" or mask_mode) else 0.62 * glow_scale
    gloss_top, gloss_bot = (0.46, 0.07) if look.style == "candy" else (0.22, 0.025)
    rim_col = hexc(fitdeck.mix((1, 1, 1), tint_n, 0.25))
    shadow = "" if small else (
        '<path d="%s" fill="#000" opacity="0.55" filter="url(#sh)" transform="translate(0,6)"/>' % sq)
    filt = "" if small else (
        '<filter id="sh" x="-20%%" y="-20%%" width="140%%" height="140%%">'
        '<feGaussianBlur stdDeviation="%.1f"/></filter>' % 7.0)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="256" height="256" viewBox="0 0 256 256">
<defs>
<clipPath id="tile"><path d="{sq}"/></clipPath>
<linearGradient id="plate" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{hexc(top)}"/><stop offset="1" stop-color="{hexc(bot)}"/></linearGradient>
<radialGradient id="glow" cx="0.5" cy="0.60" r="0.55"><stop offset="0" stop-color="{hexc(tint_n)}" stop-opacity="{glow_a:.2f}"/><stop offset="0.65" stop-color="{hexc(tint_n)}" stop-opacity="{glow_a * 0.25:.2f}"/><stop offset="1" stop-color="{hexc(tint_n)}" stop-opacity="0"/></radialGradient>
<linearGradient id="gloss" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="{gloss_top}"/><stop offset="1" stop-color="#fff" stop-opacity="{gloss_bot}"/></linearGradient>
<linearGradient id="rim" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{rim_col}" stop-opacity="0.75"/><stop offset="0.35" stop-color="{rim_col}" stop-opacity="0.10"/><stop offset="0.75" stop-color="#000" stop-opacity="0.0"/><stop offset="1" stop-color="#000" stop-opacity="0.35"/></linearGradient>
{filt}
</defs>
{shadow}
<path d="{sq}" fill="url(#plate)"/>
<g clip-path="url(#tile)">
<rect x="0" y="0" width="256" height="256" fill="url(#glow)"/>
{inner}
<ellipse cx="128" cy="{m - 0.40 * T:.1f}" rx="{T * 0.95:.1f}" ry="{T * 0.86:.1f}" fill="url(#gloss)"/>
<path d="{sq}" fill="none" stroke="url(#rim)" stroke-width="{6 if not small else 9}"/>
</g>
<path d="{sq}" fill="none" stroke="#000" stroke-opacity="0.38" stroke-width="{1.6 if not small else 3}"/>
</svg>'''


def image_inner(data, mime, box, shadow=True, small=False, card=False):
    """Embed an app's own icon (PNG/SVG bytes) centered in box=(x, y, w, h), with a soft drop shadow.
    card=True clips it to a rounded rectangle (for icons that are a plain square)."""
    b64 = base64.b64encode(data).decode()
    x, y, w, h = box
    img = (f'<image x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
           f'preserveAspectRatio="xMidYMid meet" xlink:href="data:{mime};base64,{b64}"/>')
    if card:
        img = (f'<clipPath id="card"><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
               f'rx="{w * 0.2:.1f}"/></clipPath><g clip-path="url(#card)">{img}</g>')
    if not shadow or small:
        return img
    return (f'<filter id="gs" x="-25%" y="-25%" width="150%" height="150%"><feGaussianBlur in="SourceAlpha" '
            f'stdDeviation="5"/><feOffset dy="5"/><feComponentTransfer><feFuncA type="linear" slope="0.45"/>'
            f'</feComponentTransfer><feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge></filter>'
            f'<g filter="url(#gs)">{img}</g>')


def glyph_box(small=False):
    """Where an app glyph goes on the tile (x, y, w, h)."""
    if small:
        s = 196.0
    else:
        s = 150.0
    return (128 - s / 2, 128 - s / 2 + (0 if small else 3), s, s)


def full_bleed_box(small=False):
    m = 7.0 if small else 14.0
    T = VB - 2 * m
    k = 1.10  # overscan so the app's own rounded corners are clipped away
    s = T * k
    return (128 - s / 2, 128 - s / 2, s, s)
