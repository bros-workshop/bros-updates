"""Tron neon glass: the HyprBro folder family (and the places/devices tiles that share it).

Dark smoked-glass body tinted by the type color, neon edge lines with glow, an inner light-trace,
circuit traces ending in nodes, a crisp diagonal reflection and a glowing line glyph per type.
Small sizes (<= 24 px) drop to the essentials: dark body, bright outline, thick glyph.
All original artwork (MIT). 256x256 viewBox; line glyphs live in a 100x100 box.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import fitdeck  # noqa: E402

H = fitdeck.to_hex

# line glyphs, 100x100 box, stroked (miter joins); "F:" prefix = small filled accent shapes
GLYPHS = {
    "node": ["M50 34 L64 42 V58 L50 66 L36 58 V42 Z", "M20 50 H36 M64 50 H80 M50 16 V34 M50 66 V84",
             "F:M50 44 L56 50 L50 56 L44 50 Z"],
    "home": ["M16 50 L50 20 L84 50", "M26 41 V82 H74 V41", "M43 82 V60 H57 V82"],
    "documents": ["M28 14 H60 L74 28 V86 H28 Z", "M60 14 V28 H74", "M38 44 H64 M38 56 H64 M38 68 H56"],
    "download": ["M50 14 V60", "M31 43 L50 62 L69 43", "M20 70 V84 H80 V70"],
    "music": ["M40 70 V24 L76 16 V62", "M40 34 L76 26", "F:M28 70 L40 60 L52 70 L40 80 Z",
              "F:M64 62 L76 52 L88 62 L76 72 Z"],
    "pictures": ["M16 22 H84 V78 H16 Z", "M22 72 L44 46 L58 62 L67 53 L80 70", "F:M66 30 L73 37 L66 44 L59 37 Z"],
    "videos": ["M14 24 H86 V76 H14 Z", "M42 38 L64 50 L42 62 Z",
               "M14 36 H22 M14 50 H22 M14 64 H22 M78 36 H86 M78 50 H86 M78 64 H86"],
    "desktop": ["M14 20 H86 V66 H14 Z", "M42 66 L38 80 H62 L58 66", "M28 82 H72", "M22 58 H40"],
    "templates": ["D:M24 16 H76 V84 H24 Z", "M36 40 H64 M36 54 H56"],
    "share": ["M70 24 L30 50 L70 76", "F:M70 14 L80 24 L70 34 L60 24 Z", "F:M30 40 L40 50 L30 60 L20 50 Z",
              "F:M70 66 L80 76 L70 86 L60 76 Z"],
    "remote": ["M28 72 H74 A14 14 0 0 0 72 44 A20 20 0 0 0 35 38 A17 17 0 0 0 28 72 Z", "M50 46 V66 M41 58 L50 67 L59 58"],
    "code": ["M36 28 L16 50 L36 72", "M64 28 L84 50 L64 72", "M57 22 L43 78"],
    "trash": ["M20 28 H80", "M40 28 V18 H60 V28", "M28 28 L33 86 H67 L72 28", "M43 40 V74 M57 40 V74"],
    "trash-full": ["M20 34 H80", "M40 34 V26 H60 V34", "M28 34 L33 88 H67 L72 34", "M43 46 V78 M57 46 V78",
                   "M30 24 L36 8 L52 12 L48 22", "M56 24 L66 10 L78 18 L72 26"],
    "drive": ["M12 36 H88 V68 H12 Z", "M22 58 H54", "F:M72 50 L77 55 L72 60 L67 55 Z", "M12 46 H88"],
    "usb": ["M38 12 H62 V28 H38 Z", "M44 18 H48 M52 18 H56", "M30 28 H70 V88 H30 Z", "F:M50 60 L56 66 L50 72 L44 66 Z"],
    "disc": ["M50 14 A36 36 0 1 1 49.9 14 Z", "M50 40 A10 10 0 1 1 49.9 40 Z", "M50 22 A28 28 0 0 1 76 40",
             "M24 60 A28 28 0 0 0 50 78"],
    "computer": ["M14 20 H86 V66 H14 Z", "M42 66 L38 80 H62 L58 66", "M28 82 H72"],
    "network": ["M50 14 A36 36 0 1 1 49.9 14 Z", "M50 14 C32 32 32 68 50 86 C68 68 68 32 50 14", "M14 50 H86",
                "M20 32 H80 M20 68 H80"],
}


def _smoke(look):
    """The tron body is always dark smoked glass (house principle 2), even on a light deck."""
    return look.bg if fitdeck.luminance(look.bg) < 0.12 else (0.035, 0.04, 0.06)


def _neon(look, tint, L=0.74, cmax=0.27):
    return look.norm_tint(tint, L=L, cmax=cmax)


def glyph_svg(name, cx, cy, size, color, width, glow=True, small=False):
    """Line glyph centered at (cx, cy) in a size x size box."""
    k = size / 100.0
    parts = []
    for d in GLYPHS.get(name, GLYPHS["node"]):
        if d.startswith("F:"):
            parts.append(f'<path d="{d[2:]}" fill="{color}"/>')
        elif d.startswith("D:"):
            parts.append(f'<path d="{d[2:]}" fill="none" stroke="{color}" stroke-width="{width}" '
                         f'stroke-dasharray="13 8" stroke-linejoin="miter" stroke-linecap="butt"/>')
        else:
            parts.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" '
                         f'stroke-linejoin="miter" stroke-miterlimit="6" stroke-linecap="square"/>')
    inner = "".join(parts)
    g = f'<g transform="translate({cx - 50 * k:.1f} {cy - 50 * k:.1f}) scale({k:.4f})">{inner}</g>'
    if glow and not small:
        return f'<g filter="url(#tglow)">{g}</g>'
    return g


DEFS = ('<filter id="tglow" x="-30%" y="-30%" width="160%" height="160%">'
        '<feGaussianBlur in="SourceGraphic" stdDeviation="{b}" result="b"/>'
        '<feMerge><feMergeNode in="b"/><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>'
        '<filter id="tshadow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="7"/></filter>')


def _pts(p):
    return " ".join("%.1f,%.1f" % q for q in p)


def folder_svg(look, glyph, tint, small=False, open_=False):
    neon = H(_neon(look, tint))
    hot = H(_neon(look, tint, L=0.90, cmax=0.14))
    body_top = H(fitdeck.mix(_smoke(look), tint, 0.17))
    body_bot = H(fitdeck.mix(_smoke(look), tint, 0.04))
    back_c = H(fitdeck.mix(_smoke(look), tint, 0.11))
    if small:
        x0, x1, yt, yb, yf, ybot, tab, c = 8, 248, 26, 46, 80, 236, 104, 22
    else:
        x0, x1, yt, yb, yf, ybot, tab, c = 18, 238, 38, 58, 88, 222, 96, 14
    sk = 12 if open_ else 0
    back = [(x0, yt + c), (x0 + c, yt), (x0 + tab - 16, yt), (x0 + tab, yb), (x1 - c, yb), (x1, yb + c), (x1, ybot),
            (x0, ybot)]
    front = [(x0 + sk, yf + c), (x0 + sk + c, yf), (x1 - sk - c, yf), (x1 - sk, yf + c), (x1, ybot - c),
             (x1 - c, ybot), (x0 + c, ybot), (x0, ybot - c)]
    gcx, gcy = 128, (yf + ybot) / 2 + (4 if not small else 2)
    if small:
        return f'''<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
<polygon points="{_pts(back)}" fill="{back_c}" stroke="{neon}" stroke-width="14" stroke-linejoin="miter" opacity="0.95"/>
<polygon points="{_pts(front)}" fill="{body_top}" stroke="{neon}" stroke-width="18" stroke-linejoin="miter"/>
{glyph_svg(glyph, gcx, gcy, 118, hot, 15, small=True) if glyph else ""}
</svg>'''
    # circuit traces (bottom corners + top right of the front panel), nodes as small squares
    tr = [
        f"M{x0 + 10},{ybot - 34} H{x0 + 40} L{x0 + 52},{ybot - 46} H{x0 + 66}",
        f"M{x0 + 10},{ybot - 22} H{x0 + 58} L{x0 + 66},{ybot - 14}",
        f"M{x1 - 10},{ybot - 28} H{x1 - 34} L{x1 - 48},{ybot - 42} V{ybot - 58}",
        f"M{x1 - 26},{yf + 14} V{yf + 30} H{x1 - 48}",
    ]
    nodes = [(x0 + 66, ybot - 46), (x0 + 66, ybot - 14), (x1 - 48, ybot - 58), (x1 - 48, yf + 30)]
    traces = "".join(f'<path d="{d}" fill="none" stroke="{neon}" stroke-width="2.2" stroke-opacity="0.55" '
                     f'stroke-linejoin="miter"/>' for d in tr)
    traces += "".join(f'<rect x="{x - 3.5}" y="{y - 3.5}" width="7" height="7" fill="{hot}" opacity="0.9"/>'
                      for x, y in nodes)
    inset = [(x0 + sk + 8, yf + c + 3), (x0 + sk + c + 3, yf + 8), (x1 - sk - c - 3, yf + 8), (x1 - sk - 8, yf + c + 3),
             (x1 - 8, ybot - c - 3), (x1 - c - 3, ybot - 8), (x0 + c + 3, ybot - 8), (x0 + 8, ybot - c - 3)]
    refl = [(x0, yf + 64), (x0 + 64, yf), (x0 + 96, yf), (x0, yf + 96)]
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
<defs>{DEFS.format(b=4.5)}
<linearGradient id="fb" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{body_top}" stop-opacity="0.94"/><stop offset="1" stop-color="{body_bot}" stop-opacity="0.96"/></linearGradient>
<radialGradient id="fi" cx="0.5" cy="1.0" r="0.75"><stop offset="0" stop-color="{neon}" stop-opacity="0.42"/><stop offset="1" stop-color="{neon}" stop-opacity="0"/></radialGradient>
<clipPath id="fc"><polygon points="{_pts(front)}"/></clipPath>
</defs>
<polygon points="{_pts(front)}" fill="#000" opacity="0.55" filter="url(#tshadow)" transform="translate(0,6)"/>
<polygon points="{_pts(back)}" fill="{back_c}" fill-opacity="0.92"/>
<g filter="url(#tglow)"><polygon points="{_pts(back)}" fill="none" stroke="{neon}" stroke-width="2.6" stroke-opacity="0.75" stroke-linejoin="miter"/></g>
<polygon points="{_pts(front)}" fill="url(#fb)"/>
<g clip-path="url(#fc)">
<rect x="0" y="0" width="256" height="256" fill="url(#fi)"/>
{traces}
<polygon points="{_pts(refl)}" fill="#fff" opacity="0.07"/>
<path d="M{x0},{yf + 64} L{x0 + 64},{yf}" stroke="#fff" stroke-opacity="0.22" stroke-width="2"/>
<polygon points="{_pts(inset)}" fill="none" stroke="{neon}" stroke-width="1.4" stroke-opacity="0.38" stroke-linejoin="miter"/>
</g>
<g filter="url(#tglow)"><polygon points="{_pts(front)}" fill="none" stroke="{neon}" stroke-width="4" stroke-linejoin="miter"/></g>
<path d="M{x0 + sk + c + 2},{yf + 1.5} H{x1 - sk - c - 2}" stroke="{hot}" stroke-width="2" stroke-opacity="0.9"/>
{glyph_svg(glyph, gcx, gcy, 84, hot, 6.5) if glyph else ""}
</svg>'''


def tile_svg(look, glyph, tint, small=False):
    """Tron tile for places/devices: chamfered smoked-glass plate, neon edge, glowing line glyph."""
    neon = H(_neon(look, tint))
    hot = H(_neon(look, tint, L=0.90, cmax=0.14))
    top = H(fitdeck.mix(_smoke(look), tint, 0.16))
    bot = H(fitdeck.mix(_smoke(look), tint, 0.04))
    m = 8 if small else 18
    c = 34 if small else 44
    a, b = m, 256 - m
    pl = [(a + c, a), (b - c, a), (b, a + c), (b, b - c), (b - c, b), (a + c, b), (a, b - c), (a, a + c)]
    if small:
        return f'''<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
<polygon points="{_pts(pl)}" fill="{top}" stroke="{neon}" stroke-width="18" stroke-linejoin="miter"/>
{glyph_svg(glyph, 128, 128, 150, hot, 13, small=True)}
</svg>'''
    inset = [(a + c + 4, a + 10), (b - c - 4, a + 10), (b - 10, a + c + 4), (b - 10, b - c - 4), (b - c - 4, b - 10),
             (a + c + 4, b - 10), (a + 10, b - c - 4), (a + 10, a + c + 4)]
    refl = [(a, a + 70), (a + 70, a), (a + 104, a), (a, a + 104)]
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
<defs>{DEFS.format(b=4.5)}
<linearGradient id="tb" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{top}" stop-opacity="0.95"/><stop offset="1" stop-color="{bot}" stop-opacity="0.97"/></linearGradient>
<radialGradient id="ti" cx="0.5" cy="0.62" r="0.6"><stop offset="0" stop-color="{neon}" stop-opacity="0.34"/><stop offset="1" stop-color="{neon}" stop-opacity="0"/></radialGradient>
<clipPath id="tc"><polygon points="{_pts(pl)}"/></clipPath>
</defs>
<polygon points="{_pts(pl)}" fill="#000" opacity="0.55" filter="url(#tshadow)" transform="translate(0,6)"/>
<polygon points="{_pts(pl)}" fill="url(#tb)"/>
<g clip-path="url(#tc)"><rect width="256" height="256" fill="url(#ti)"/>
<polygon points="{_pts(refl)}" fill="#fff" opacity="0.07"/>
<path d="M{a},{a + 70} L{a + 70},{a}" stroke="#fff" stroke-opacity="0.22" stroke-width="2"/>
<polygon points="{_pts(inset)}" fill="none" stroke="{neon}" stroke-width="1.4" stroke-opacity="0.38"/></g>
<g filter="url(#tglow)"><polygon points="{_pts(pl)}" fill="none" stroke="{neon}" stroke-width="4" stroke-linejoin="miter"/></g>
{glyph_svg(glyph, 128, 130, 132, hot, 6.0)}
</svg>'''


# ---------------------------------------------------------------------------------------- folders v3
# Translucent tinted glass over visible "guts". The same geometry is split into layers for the Dolphin
# live-preview plugin (folderthumb/): back (plate + cavity) | content (cards: live previews or stylised
# sheets) | front (glass pane, neon, reflection, scanlines). Keep these numbers in sync with
# folderthumb/hyprbrofolderthumbnail.cpp (cards are centered at y = 0.52, glass top at y = FRONT_TOP).
V3 = {"x0": 16, "x1": 240, "tab_top": 30, "back_top": 50, "front_top": 112, "bottom": 226, "c": 14, "tab": 92}
FRONT_TOP = V3["front_top"] / 256.0


def _scanlines(size, opacity, clip):
    """House scanlines (bouncer): raised-cosine rows, pitch 3 px at the rendered size, gap rows darkened by
    `opacity` (0.30 = the approved 70 % floor). Only for >= 96 px; below that the pitch would moire."""
    if not size or size < 96:
        return ""
    pitch = 3.0 * 256.0 / size
    return (f'<pattern id="scan" width="8" height="{pitch:.3f}" patternUnits="userSpaceOnUse">'
            f'<rect width="8" height="{pitch:.3f}" fill="url(#scanprof)"/></pattern>'
            f'<linearGradient id="scanprof" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0" stop-color="#000" stop-opacity="0"/><stop offset="0.5" stop-color="#000" '
            f'stop-opacity="{opacity:.2f}"/><stop offset="1" stop-color="#000" stop-opacity="0"/></linearGradient>'
            f'<rect x="0" y="0" width="256" height="256" fill="url(#scan)" clip-path="url(#{clip})"/>')


def _v3_geom(open_=False):
    g = V3
    x0, x1, c = g["x0"], g["x1"], g["c"]
    sk = 10 if open_ else 0
    back = [(x0, g["tab_top"] + c), (x0 + c, g["tab_top"]), (x0 + g["tab"] - 16, g["tab_top"]),
            (x0 + g["tab"], g["back_top"]), (x1 - c, g["back_top"]), (x1, g["back_top"] + c), (x1, g["bottom"]),
            (x0, g["bottom"])]
    ft, fb = g["front_top"], g["bottom"]
    front = [(x0 + sk, ft + c), (x0 + sk + c, ft), (x1 - sk - c, ft), (x1 - sk, ft + c), (x1, fb - c), (x1 - c, fb),
             (x0 + c, fb), (x0, fb - c)]
    cav = [(x0 + 12, g["back_top"] + 18), (x0 + 22, g["back_top"] + 8), (x1 - 22, g["back_top"] + 8),
           (x1 - 12, g["back_top"] + 18), (x1 - 12, fb - 12), (x0 + 12, fb - 12)]
    return back, front, cav


def folder_v3_svg(look, glyph, tint, mode="full", size=256, open_=False, scan=None):
    """mode: full (the icon: back + stylised sheets + glyph + glass) | back | front (plugin layers).
    size: the pixel size this SVG will be rendered at (scanline pitch, detail level); scan=False for scalable."""
    scan_size = size if scan is not False else 0
    neon = H(_neon(look, tint))
    hot = H(_neon(look, tint, L=0.92, cmax=0.12))
    glass_hi = H(_neon(look, tint, L=0.78, cmax=0.22))
    glass_lo = H(_neon(look, tint, L=0.50, cmax=0.20))
    body_top = H(fitdeck.mix(_smoke(look), tint, 0.16))
    body_bot = H(fitdeck.mix(_smoke(look), tint, 0.04))
    cav_c = H(fitdeck.mix(_smoke(look), (0, 0, 0), 0.35))
    back, front, cav = _v3_geom(open_)
    g = V3
    x0, x1, ft, fb = g["x0"], g["x1"], g["front_top"], g["bottom"]
    defs = (DEFS.format(b=4.5) +
            f'<linearGradient id="vb" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{body_top}"/>'
            f'<stop offset="1" stop-color="{body_bot}"/></linearGradient>'
            f'<linearGradient id="vg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{glass_hi}" stop-opacity="0.34"/>'
            f'<stop offset="0.5" stop-color="{glass_lo}" stop-opacity="0.30"/><stop offset="1" stop-color="{glass_lo}" stop-opacity="0.58"/></linearGradient>'
            f'<radialGradient id="vi" cx="0.5" cy="1.05" r="0.8"><stop offset="0" stop-color="{neon}" stop-opacity="0.45"/>'
            f'<stop offset="1" stop-color="{neon}" stop-opacity="0"/></radialGradient>'
            f'<linearGradient id="vr" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0.26"/>'
            f'<stop offset="1" stop-color="#fff" stop-opacity="0.02"/></linearGradient>'
            f'<clipPath id="vfc"><polygon points="{_pts(front)}"/></clipPath>'
            f'<clipPath id="vcc"><polygon points="{_pts(cav)}"/></clipPath>')
    parts = []
    if mode in ("full", "back"):
        traces = "".join(f'<path d="{d}" fill="none" stroke="{neon}" stroke-width="1.8" stroke-opacity="0.32"/>' for d in (
            f"M{x0 + 22},{g['back_top'] + 40} H{x0 + 60} L{x0 + 72},{g['back_top'] + 28} H{x0 + 110}",
            f"M{x1 - 22},{g['back_top'] + 34} H{x1 - 70} L{x1 - 82},{g['back_top'] + 46}",
            f"M{x0 + 30},{g['back_top'] + 60} V{g['back_top'] + 84}"))
        parts.append(
            f'<polygon points="{_pts(back)}" fill="#000" opacity="0.5" filter="url(#tshadow)" transform="translate(0,6)"/>'
            f'<polygon points="{_pts(back)}" fill="url(#vb)"/>'
            f'<polygon points="{_pts(cav)}" fill="{cav_c}" opacity="0.92"/>'
            f'<g clip-path="url(#vcc)">{traces}'
            f'<rect x="0" y="{g["back_top"]}" width="256" height="40" fill="{neon}" opacity="0.06"/></g>'
            f'<polygon points="{_pts(cav)}" fill="none" stroke="#000" stroke-opacity="0.55" stroke-width="2"/>'
            f'<g filter="url(#tglow)"><polygon points="{_pts(back)}" fill="none" stroke="{neon}" stroke-width="2.6" '
            f'stroke-opacity="0.8" stroke-linejoin="miter"/></g>'
            f'<path d="M{x0 + 14},{g["tab_top"] + 1.5} H{x0 + g["tab"] - 17}" stroke="{hot}" stroke-width="1.8" stroke-opacity="0.7"/>')
    if mode == "full":
        # stylised contents: two sheets peeking out of the glass (only where there is room for them), the type
        # glyph white-hot below them, shining through the tinted glass
        sheets = ""
        for (cx, cy, ang, w, h) in (((100, 100, -9, 78, 88), (156, 96, 8, 78, 88)) if size >= 64 else ()):
            sheets += (f'<g transform="rotate({ang} {cx} {cy})"><rect x="{cx - w / 2}" y="{cy - h / 2}" width="{w}" '
                       f'height="{h}" fill="#e9eef8" fill-opacity="0.92" stroke="#05070c" stroke-width="2"/>'
                       + "".join(f'<rect x="{cx - w / 2 + 12}" y="{cy - h / 2 + 14 + k * 12}" width="{w - 24 - (k % 2) * 18}" '
                                 f'height="4" fill="{glass_lo}" opacity="0.55"/>' for k in range(4)) + '</g>')
        parts.append(sheets)
        if glyph:
            gs, gy = (64, 180) if size >= 64 else (96, 168)
            parts.append(f'<rect x="{128 - gs * 0.62}" y="{gy - gs * 0.55}" width="{gs * 1.24}" height="{gs * 1.1}" '
                         f'fill="{cav_c}" opacity="0.55" filter="url(#tshadow)"/>' if size >= 64 else "")
            parts.append(glyph_svg(glyph, 128, gy, gs, hot, 8.0 if size >= 64 else 10.0))
    if mode in ("full", "front"):
        refl = [(x0, ft + 70), (x0 + 70, ft), (x0 + 112, ft), (x0, ft + 112)]
        parts.append(
            f'<polygon points="{_pts(front)}" fill="url(#vg)"/>'
            f'<g clip-path="url(#vfc)"><rect width="256" height="256" fill="url(#vi)"/>'
            f'<polygon points="{_pts(refl)}" fill="url(#vr)"/>'
            f'<path d="M{x0},{ft + 70} L{x0 + 70},{ft}" stroke="#fff" stroke-opacity="0.34" stroke-width="2"/>'
            f'<path d="M{x0 + 40},{fb - 6} L{x1 - 50},{ft + 26}" stroke="#fff" stroke-opacity="0.07" stroke-width="10"/>'
            f'{_scanlines(scan_size, 0.22, "vfc")}</g>'
            f'<g filter="url(#tglow)"><polygon points="{_pts(front)}" fill="none" stroke="{neon}" stroke-width="4" '
            f'stroke-linejoin="miter"/></g>'
            f'<path d="M{x0 + g["c"] + 2},{ft + 1.6} H{x1 - g["c"] - 2}" stroke="{hot}" stroke-width="2.2"/>'
            f'<polygon points="{_pts([(p[0] + (6 if p[0] < 128 else -6), p[1] + (6 if p[1] < 170 else -6)) for p in front])}" '
            f'fill="none" stroke="{neon}" stroke-width="1.3" stroke-opacity="0.4"/>')
        if mode == "front" and glyph:
            # a small glyph chip so the folder type still reads over live previews
            cx, cy, r = x1 - 34, fb - 30, 21
            chip = [(cx - r + 6, cy - r), (cx + r - 6, cy - r), (cx + r, cy - r + 6), (cx + r, cy + r - 6),
                    (cx + r - 6, cy + r), (cx - r + 6, cy + r), (cx - r, cy + r - 6), (cx - r, cy - r + 6)]
            parts.append(f'<polygon points="{_pts(chip)}" fill="{body_bot}" fill-opacity="0.9" stroke="{neon}" '
                         f'stroke-width="2.2"/>' + glyph_svg(glyph, cx, cy, 30, hot, 9))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">'
            f'<defs>{defs}</defs>{"".join(parts)}</svg>')


# ---------------------------------------------------------------------------------------- folders v4
# v3's geometry, more ambitious glass, and the type glyph ETCHED into the front pane for every folder type:
#   frosted interior (blurred + lightened view of what is behind, offset by a little refraction), lit cut wall
#   bottom-right / dark cut wall top-left (an engraving lit from the top-left), soft inner shadow, a specular glint
#   across the cut. Glass: visible thickness (edge-on rim + internal reflection line), fresnel brightening at the
#   edges, a curved split specular, chromatic fringes on the hot top edge, light spilling onto plate and cards,
#   circuit traces living inside the glass (deeper, blurred), scanlines only on emissive parts.
# v4 is kept for the v4-vs-v5 comparison sheet only; the theme and the Dolphin plugin use v5 (below).
FROST_BLUR = 3.2           # stdDeviation in the 256 design grid
FROST_SLOPE, FROST_LIFT = 0.72, 0.28
REFRACT = 2.0              # design units the frosted view is shifted by (down-right)
ETCH_PLAIN = (128, 170, 80, 13.0)      # cx, cy, size, stroke width (100-box units)
ETCH_PREVIEW = (128, 196, 50, 14.0)    # smaller + lower so live cards stay readable


def _etch_geom(previews):
    return ETCH_PREVIEW if previews else ETCH_PLAIN


def folder_v4_svg(look, glyph, tint, mode="full", size=256, open_=False, scan=None, previews=False):
    """mode: full (the icon) | back | front | mask (the etch region, white on transparent) — plugin layers.
    size: pixel size this SVG is rendered at (detail, bevel width, scanline pitch); scan=False for scalable.
    previews: front/mask variant used over live preview cards (smaller, lower etch)."""
    detail = size >= 64
    scan_size = size if (scan is not False and size >= 96) else 0
    neon = H(_neon(look, tint))
    hot = H(_neon(look, tint, L=0.92, cmax=0.12))
    glass_hi = H(_neon(look, tint, L=0.80, cmax=0.22))
    glass_lo = H(_neon(look, tint, L=0.48, cmax=0.22))
    body_top = H(fitdeck.mix(_smoke(look), tint, 0.16))
    body_bot = H(fitdeck.mix(_smoke(look), tint, 0.04))
    cav_c = H(fitdeck.mix(_smoke(look), (0, 0, 0), 0.35))
    back, front, cav = _v3_geom(open_)
    g = V3
    x0, x1, ft, fb, c = g["x0"], g["x1"], g["front_top"], g["bottom"], g["c"]
    px = 256.0 / max(16, size)                 # one rendered pixel in design units
    d = min(3.2, max(1.0, 0.95 * px))          # cut-wall width
    ex, ey, es, ew = _etch_geom(previews)

    def etch(color, dx=0.0, dy=0.0, w=ew):
        if not glyph:
            return ""
        return (f'<g transform="translate({dx:.2f} {dy:.2f})">'
                + glyph_svg(glyph, ex, ey, es, color, w, glow=False, small=True) + '</g>')

    if mode == "mask":
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">'
                f'{etch("#fff") if detail else ""}</svg>')

    pitch = 3.0 * 256.0 / size if scan_size else 0
    defs = [DEFS.format(b=4.5),
            f'<linearGradient id="vb" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{body_top}"/>'
            f'<stop offset="1" stop-color="{body_bot}"/></linearGradient>',
            # glass: clearer in the middle, deeper color at the bottom, a cooler top
            f'<linearGradient id="vg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{glass_hi}" stop-opacity="0.30"/>'
            f'<stop offset="0.45" stop-color="{glass_lo}" stop-opacity="0.24"/><stop offset="1" stop-color="{glass_lo}" stop-opacity="0.62"/></linearGradient>',
            f'<radialGradient id="vi" cx="0.5" cy="1.08" r="0.85"><stop offset="0" stop-color="{neon}" stop-opacity="0.50"/>'
            f'<stop offset="1" stop-color="{neon}" stop-opacity="0"/></radialGradient>',
            f'<linearGradient id="spec" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0.42"/>'
            f'<stop offset="0.6" stop-color="#fff" stop-opacity="0.06"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>',
            f'<linearGradient id="spill" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="{neon}" stop-opacity="0.30"/>'
            f'<stop offset="1" stop-color="{neon}" stop-opacity="0"/></linearGradient>',
            f'<clipPath id="vfc"><polygon points="{_pts(front)}"/></clipPath>',
            f'<clipPath id="vbc"><polygon points="{_pts(back)}"/></clipPath>',
            f'<clipPath id="vcc"><polygon points="{_pts(cav)}"/></clipPath>',
            '<filter id="deep" x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="0.9"/></filter>',
            '<filter id="soft" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="5"/></filter>',
            f'<filter id="frost" x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="{FROST_BLUR}"/>'
            f'<feComponentTransfer><feFuncR type="linear" slope="{FROST_SLOPE}" intercept="{FROST_LIFT}"/>'
            f'<feFuncG type="linear" slope="{FROST_SLOPE}" intercept="{FROST_LIFT}"/>'
            f'<feFuncB type="linear" slope="{FROST_SLOPE}" intercept="{FROST_LIFT}"/></feComponentTransfer></filter>',
            f'<mask id="etchm">{etch("#fff")}</mask>',
            # cut walls: glyph minus itself shifted -> one rim each (engraving lit from the top-left)
            f'<mask id="rimlit">{etch("#fff")}{etch("#000", -d, -d)}</mask>',
            f'<mask id="rimdark">{etch("#fff")}{etch("#000", d, d)}</mask>',
            f'<mask id="inshadow">{etch("#fff")}{etch("#000", 2.6 * d, 2.6 * d)}</mask>']
    if scan_size:
        defs.append(f'<linearGradient id="scanprof" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff"/>'
                    f'<stop offset="0.5" stop-color="#b3b3b3"/><stop offset="1" stop-color="#fff"/></linearGradient>'
                    f'<pattern id="scanpat" width="8" height="{pitch:.3f}" patternUnits="userSpaceOnUse">'
                    f'<rect width="8" height="{pitch:.3f}" fill="url(#scanprof)"/></pattern>'
                    f'<mask id="scanm"><rect width="256" height="256" fill="url(#scanpat)"/></mask>')
    emissive_mask = ' mask="url(#scanm)"' if scan_size else ""

    # --- back plate (+ cavity, circuit traces at the back, light the glass spills onto the plate)
    back_parts = ""
    if mode in ("full", "back"):
        traces = "".join(f'<path d="{p}" fill="none" stroke="{neon}" stroke-width="1.8" stroke-opacity="0.30"/>' for p in (
            f"M{x0 + 22},{g['back_top'] + 40} H{x0 + 60} L{x0 + 72},{g['back_top'] + 28} H{x0 + 110}",
            f"M{x1 - 22},{g['back_top'] + 34} H{x1 - 70} L{x1 - 82},{g['back_top'] + 46}",
            f"M{x0 + 30},{g['back_top'] + 60} V{g['back_top'] + 84}"))
        back_parts = (
            f'<polygon points="{_pts(back)}" fill="#000" opacity="0.5" filter="url(#tshadow)" transform="translate(0,6)"/>'
            f'<polygon points="{_pts(back)}" fill="url(#vb)"/>'
            f'<polygon points="{_pts(cav)}" fill="{cav_c}" opacity="0.92"/>'
            f'<g clip-path="url(#vcc)"><g{emissive_mask}>{traces}</g>'
            f'<rect x="0" y="{ft - 46}" width="256" height="46" fill="url(#spill)"/></g>'
            f'<polygon points="{_pts(cav)}" fill="none" stroke="#000" stroke-opacity="0.55" stroke-width="2"/>'
            f'<g filter="url(#tglow)"{emissive_mask}><polygon points="{_pts(back)}" fill="none" stroke="{neon}" '
            f'stroke-width="2.6" stroke-opacity="0.8" stroke-linejoin="miter"/></g>'
            f'<path d="M{x0 + 14},{g["tab_top"] + 1.5} H{x0 + g["tab"] - 17}" stroke="{hot}" stroke-width="1.8" stroke-opacity="0.7"/>')

    sheets = ""
    if mode == "full" and detail:
        for (cx, cy, ang, w, h) in ((100, 100, -9, 78, 88), (156, 96, 8, 78, 88)):
            sheets += (f'<g transform="rotate({ang} {cx} {cy})"><rect x="{cx - w / 2}" y="{cy - h / 2}" width="{w}" '
                       f'height="{h}" fill="#e9eef8" fill-opacity="0.94" stroke="#05070c" stroke-width="2"/>'
                       + "".join(f'<rect x="{cx - w / 2 + 12}" y="{cy - h / 2 + 14 + k * 12}" width="{w - 24 - (k % 2) * 18}" '
                                 f'height="4" fill="{glass_lo}" opacity="0.6"/>' for k in range(4)) + '</g>')

    parts = []
    if mode == "full":
        defs.append(f'<g id="behind">{back_parts}{sheets}</g>')
        parts.append('<use href="#behind"/>')
    elif mode == "back":
        parts.append(back_parts)

    if mode in ("full", "front"):
        inset = [(p[0] + (7 if p[0] < 128 else -7), p[1] + (7 if p[1] < 170 else -7)) for p in front]
        # light spilling through the pane onto whatever stands above its top edge (cards, sheets)
        parts.append(f'<g clip-path="url(#vbc)"><rect x="{x0}" y="{ft - 34}" width="{x1 - x0}" height="34" '
                     f'fill="url(#spill)" opacity="0.65"/></g>')
        parts.append(f'<polygon points="{_pts(front)}" fill="url(#vg)"/>')
        # frosted etch: what is behind, blurred + lightened + refracted, only inside the cut
        if mode == "full" and glyph and detail:
            r = REFRACT
            parts.append(f'<g mask="url(#etchm)"><use href="#behind" transform="translate({r} {r})" filter="url(#frost)"/></g>')
        glass = [f'<rect width="256" height="256" fill="url(#vi)"/>']
        if detail:
            # inner pane: the glass has a back face; a second, fainter sheet at a different depth (parallax)
            glass.append(f'<polygon points="{_pts(inset)}" fill="{glass_hi}" fill-opacity="0.07" stroke="#fff" '
                         f'stroke-opacity="0.16" stroke-width="1.2"/>')
            # circuit traces INSIDE the glass: deeper (blurred), dimmer, scanlined (emissive)
            itr = "".join(f'<path d="{p}" fill="none" stroke="{neon}" stroke-width="2.2"/>' for p in (
                f"M{x0 + 12},{fb - 40} H{x0 + 44} L{x0 + 58},{fb - 54} H{x0 + 74}",
                f"M{x0 + 12},{fb - 26} H{x0 + 62} L{x0 + 70},{fb - 18}",
                f"M{x1 - 12},{fb - 32} H{x1 - 38} L{x1 - 52},{fb - 46} V{fb - 62}"))
            nodes = "".join(f'<rect x="{xx - 3.5}" y="{yy - 3.5}" width="7" height="7" fill="{hot}"/>'
                            for xx, yy in ((x0 + 74, fb - 54), (x0 + 70, fb - 18), (x1 - 52, fb - 62)))
            glass.append(f'<g filter="url(#deep)" opacity="0.55" transform="translate(2 -2)"{emissive_mask}>{itr}{nodes}</g>')
            # fresnel: brighter toward the grazing edges
            glass.append(f'<polygon points="{_pts(front)}" fill="none" stroke="#fff" stroke-opacity="0.13" '
                         f'stroke-width="30" filter="url(#soft)"/>')
            # curved, split specular
            glass.append(f'<path d="M{x0},{ft + 78} Q{x0 + 6},{ft + 8} {x0 + 92},{ft} L{x0 + 128},{ft} '
                         f'Q{x0 + 30},{ft + 16} {x0},{ft + 104} Z" fill="url(#spec)"/>')
            glass.append(f'<path d="M{x1 - 70},{ft + 5} Q{x1 - 30},{ft + 7} {x1 - 8},{ft + 26} L{x1 - 8},{ft + 34} '
                         f'Q{x1 - 34},{ft + 13} {x1 - 76},{ft + 11} Z" fill="#fff" fill-opacity="0.20"/>')
            # thickness: edge-on band under the top edge + the internal reflection line
            glass.append(f'<rect x="{x0}" y="{ft}" width="{x1 - x0}" height="6" fill="#fff" fill-opacity="0.16"/>')
            glass.append(f'<path d="M{x0 + c},{ft + 8} H{x1 - c} M{x0 + 8},{ft + c} V{fb - c}" stroke="#fff" '
                         f'stroke-opacity="0.30" stroke-width="1.1"/>')
        parts.append(f'<g clip-path="url(#vfc)">{"".join(glass)}</g>')
        if glyph:
            if detail:
                # the etch itself: frost tint, inner shadow, dark cut wall, lit cut wall, a glint across the cut
                parts.append(f'<g mask="url(#etchm)"><rect width="256" height="256" fill="#fff" fill-opacity="0.34"/>'
                             f'<rect width="256" height="256" fill="{glass_hi}" fill-opacity="0.14"/></g>')
                parts.append(f'<g mask="url(#inshadow)" filter="url(#deep)"><rect width="256" height="256" fill="#000" '
                             f'fill-opacity="0.22"/></g>')
                parts.append(f'<g mask="url(#rimdark)"><rect width="256" height="256" fill="#000" fill-opacity="0.40"/></g>')
                parts.append(f'<g mask="url(#rimlit)"><rect width="256" height="256" fill="#fff" fill-opacity="0.78"/></g>')
                gx0, gy0 = ex - es * 0.62, ey + es * 0.30
                gx1, gy1 = ex + es * 0.22, ey - es * 0.62
                parts.append(f'<g mask="url(#etchm)"><path d="M{gx0},{gy0} L{gx1},{gy1}" stroke="#fff" '
                             f'stroke-width="{max(2.2, 2.2 * px):.2f}" stroke-opacity="0.95" filter="url(#deep)"/></g>')
            else:
                # small: a clean bright glyph on the glass
                parts.append(glyph_svg(glyph, 128, 170, 84, hot, 11.0, glow=False, small=True))
        # neon edge (emissive -> scanlined), hot top edge with chromatic fringes
        parts.append(f'<g filter="url(#tglow)"{emissive_mask}><polygon points="{_pts(front)}" fill="none" '
                     f'stroke="{neon}" stroke-width="4" stroke-linejoin="miter"/></g>')
        parts.append(f'<path d="M{x0 + c + 2},{ft + 1.6} H{x1 - c - 2}" stroke="{hot}" stroke-width="2.2"/>')
        if detail:
            parts.append(f'<path d="M{x0 + c + 6},{ft + 0.2} H{x1 - c - 6}" stroke="#ff2a6a" stroke-width="0.9" stroke-opacity="0.55"/>'
                         f'<path d="M{x0 + c + 6},{ft + 3.0} H{x1 - c - 6}" stroke="#2af0ff" stroke-width="0.9" stroke-opacity="0.55"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="256" '
            f'height="256" viewBox="0 0 256 256"><defs>{"".join(defs)}</defs>{"".join(parts)}</svg>')


# ---------------------------------------------------------------------------------------- folders v5
# v4 lost its etch against busy live previews. v5 puts the glyph on a sandblasted PLAQUE on the lower pane,
# same place and size with and without previews: strong frost (heavy blur + strong lift + grain) so whatever
# is behind turns milky and calm there, the glyph cut into it (etch "cameo": milky plaque, glyph cut clear and
# dark | "intaglio": smoked plaque, glyph frosted bright), a bright bevel, and a thin deck-rainbow iridescence on
# the plaque edge. Glass body (deck fit.folder_glass): "aero" (Frutiger Aero, HyprBro edition: wet top gloss
# arc, luminous aqua depth, sky/horizon reflection, bokeh bubbles, a lens-flare glint, the back plate refracted
# through the pane, a colored shadow + caustic, a thick bottom lip) or "smoked" (v4's body).
# The Dolphin plugin mirrors V5_FROST_* / V5_REFRACT (kFrost* in folderthumb/).
V5_FROST_BLUR = 6.0
V5_FROST_LIFT = 0.56        # sRGB: c * (1 - lift) + frost_tint * lift (the plugin lifts toward the mask layer's color)
V5_REFRACT = 2.0
FOLDER_ETCH = "cameo"      # cameo: milky plaque, glyph cut clear + dark | intaglio: smoked plaque, glyph frosted bright
# plaque (x, y, w, h, chamfer) and its glyph (cx, cy, size, stroke) on the 256 design grid, from 64 px up and below
PLAQUE = ((56.0, 138.0, 144.0, 80.0, 13.0), (128.0, 178.0, 62.0, 13.0))
PLAQUE_SMALL = ((34.0, 126.0, 188.0, 94.0, 16.0), (128.0, 173.0, 82.0, 18.0))
PLAQUE_EDGELIT = (20.0, 0.62)   # stroke width, opacity of the plaque's inner rim glow (None: off)
OPEN_SKEW = 18.0           # the open folder's front pane leans back: top edge pulled in by this much per side


def _plaque_geom(size):
    return PLAQUE if size >= 64 else PLAQUE_SMALL


def _keystone(pts, open_):
    """Map points on the closed front pane onto the open (leaning) one: x pulls toward the center more near the top."""
    if not open_:
        return pts
    top, bot = V3["front_top"] + 10, V3["bottom"]
    k = 2 * OPEN_SKEW / (V3["x1"] - V3["x0"])
    out = []
    for x, y in pts:
        t = min(1.0, max(0.0, (bot - y) / (bot - top)))
        out.append((128 + (x - 128) * (1 - k * t), y))
    return out


def _plaque_pts(rect, open_=False):
    x, y, w, h, c = rect
    return _keystone([(x + c, y), (x + w - c, y), (x + w, y + c), (x + w, y + h - c), (x + w - c, y + h),
                      (x + c, y + h), (x, y + h - c), (x, y + c)], open_)


def folder_v5_svg(look, glyph, tint, mode="full", size=256, open_=False, scan=None, previews=False,
                  glass="aero", etch=None):
    """mode: full | back | front | mask (the frost region, white on transparent) — plugin layers.
    previews is accepted for API symmetry: v5 keeps the plaque identical with and without live previews."""
    import zlib
    detail = size >= 64
    tiny = size <= 24
    plaque_on = size >= 32
    etch = etch or FOLDER_ETCH
    scan_size = size if (scan is not False and size >= 96) else 0
    aero = glass == "aero"
    neon = H(_neon(look, tint))
    hot = H(_neon(look, tint, L=0.93, cmax=0.11))
    glass_hi = H(_neon(look, tint, L=0.82, cmax=0.20))
    glass_lo = H(_neon(look, tint, L=0.46, cmax=0.22))
    aqua = H(_neon(look, tint, L=0.70, cmax=0.16))
    frost_rgb = _neon(look, tint, L=0.86, cmax=0.12)    # sandblasted glass scatters light of its own color
    body_top = H(fitdeck.mix(_smoke(look), tint, 0.17))
    body_bot = H(fitdeck.mix(_smoke(look), tint, 0.04))
    cav_c = H(fitdeck.mix(_smoke(look), (0, 0, 0), 0.35))
    rb = [H(_neon(look, c, L=0.80, cmax=0.20)) for c in look.rainbow] or [neon]
    back, front, cav = _v3_geom(open_)
    if open_:   # the open state tilts the pane a little more than v3/v4 did
        sk = OPEN_SKEW
        g0 = V3
        front = [(g0["x0"] + sk, g0["front_top"] + 10 + g0["c"]), (g0["x0"] + sk + g0["c"], g0["front_top"] + 10),
                 (g0["x1"] - sk - g0["c"], g0["front_top"] + 10), (g0["x1"] - sk, g0["front_top"] + 10 + g0["c"]),
                 (g0["x1"], g0["bottom"] - g0["c"]), (g0["x1"] - g0["c"], g0["bottom"]), (g0["x0"] + g0["c"], g0["bottom"]),
                 (g0["x0"], g0["bottom"] - g0["c"])]
    g = V3
    x0, x1, c = g["x0"], g["x1"], g["c"]
    ft = min(p[1] for p in front)
    fb = g["bottom"]
    px = 256.0 / max(16, size)
    d = min(3.0, max(1.0, 0.95 * px))
    prect, (pcx, pcy, ps, pw) = _plaque_geom(size)
    if not detail:
        d = 0.8 * px
    plaque = _plaque_pts(prect, open_)
    gsy = 0.93 if open_ else 1.0     # the leaning pane foreshortens the glyph a little

    def gl(color, dx=0.0, dy=0.0):
        if not glyph:
            return ""
        return (f'<g transform="translate({dx:.2f} {dy:.2f}) translate(0 {pcy:.1f}) scale(1 {gsy}) translate(0 {-pcy:.1f})">'
                + glyph_svg(glyph, pcx, pcy, ps, color, pw, glow=False, small=True) + '</g>')

    def plq(color):
        return f'<polygon points="{_pts(plaque)}" fill="{color}"/>'

    if mode == "mask":
        if not plaque_on:
            return '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256"></svg>'
        body = plq(H(frost_rgb))   # the whole plaque is sandblasted; its color is the frost tint, the etch is in the front layer
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">{body}</svg>'

    pitch = 3.0 * 256.0 / size if scan_size else 0
    seed = zlib.crc32((glyph or "folder").encode())
    defs = [DEFS.format(b=4.5),
            f'<linearGradient id="vb" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{body_top}"/>'
            f'<stop offset="1" stop-color="{body_bot}"/></linearGradient>',
            f'<clipPath id="vfc"><polygon points="{_pts(front)}"/></clipPath>',
            f'<clipPath id="vbc"><polygon points="{_pts(back)}"/></clipPath>',
            f'<clipPath id="vcc"><polygon points="{_pts(cav)}"/></clipPath>',
            f'<clipPath id="vpc"><polygon points="{_pts(plaque)}"/></clipPath>',
            '<filter id="deep" x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="0.9"/></filter>',
            '<filter id="soft" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="5"/></filter>',
            '<filter id="vsh" x="-30%" y="-80%" width="160%" height="260%"><feGaussianBlur stdDeviation="7"/></filter>',
            f'<filter id="frost" x="-10%" y="-10%" width="120%" height="120%" color-interpolation-filters="sRGB">'
            f'<feGaussianBlur stdDeviation="{V5_FROST_BLUR}"/><feComponentTransfer>'
            + "".join(f'<feFunc{ch} type="linear" slope="{1 - V5_FROST_LIFT:.3f}" intercept="{V5_FROST_LIFT * v:.4f}"/>'
                      for ch, v in zip("RGB", frost_rgb)) + '</feComponentTransfer></filter>',
            # sandblast grain: fine noise, gray, low alpha
            '<filter id="grain" x="0" y="0" width="100%" height="100%"><feTurbulence type="fractalNoise" '
            'baseFrequency="1.6" numOctaves="2" seed="7" result="n"/><feColorMatrix type="matrix" '
            'values="0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 0 0.9 -0.35"/></filter>',
            f'<mask id="frostm">{plq("#fff")}</mask>',
            f'<mask id="glm">{gl("#fff")}</mask>',
            f'<mask id="plqm">{plq("#fff")}</mask>',
            f'<mask id="rimlit">{gl("#fff")}{gl("#000", -d, -d)}</mask>',
            f'<mask id="rimdark">{gl("#fff")}{gl("#000", d, d)}</mask>',
            f'<linearGradient id="pveil" gradientUnits="userSpaceOnUse" x1="0" y1="{prect[1]:.1f}" x2="0" y2="{prect[1] + prect[3]:.1f}">'
            '<stop offset="0" stop-color="#fff" stop-opacity="0.20"/><stop offset="1" stop-color="#fff" stop-opacity="0.04"/></linearGradient>',
            f'<linearGradient id="irid" x1="0" y1="0" x2="1" y2="0">'
            + "".join(f'<stop offset="{i / max(1, len(rb) - 1):.3f}" stop-color="{col}"/>' for i, col in enumerate(rb))
            + '</linearGradient>',
            f'<linearGradient id="spill" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="{neon}" stop-opacity="0.30"/>'
            f'<stop offset="1" stop-color="{neon}" stop-opacity="0"/></linearGradient>']
    if aero:
        defs += [
            # aqua depth: clear at the top, luminous color at the bottom
            f'<linearGradient id="vg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{glass_hi}" stop-opacity="0.22"/>'
            f'<stop offset="0.5" stop-color="{aqua}" stop-opacity="0.28"/><stop offset="1" stop-color="{glass_lo}" stop-opacity="0.62"/></linearGradient>',
            f'<radialGradient id="vi" cx="0.5" cy="1.05" r="0.75"><stop offset="0" stop-color="{aqua}" stop-opacity="0.85"/>'
            f'<stop offset="1" stop-color="{aqua}" stop-opacity="0"/></radialGradient>',
            # reflected sky: pale at the top, a faint horizon line, darker ground
            '<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#d8f0ff" stop-opacity="0.14"/>'
            '<stop offset="0.36" stop-color="#ffffff" stop-opacity="0.05"/><stop offset="0.38" stop-color="#000" stop-opacity="0.10"/>'
            '<stop offset="1" stop-color="#000" stop-opacity="0"/></linearGradient>',
            # the classic wet top gloss
            f'<linearGradient id="gloss" gradientUnits="userSpaceOnUse" x1="0" y1="{ft:.1f}" x2="0" y2="{ft + (fb - ft) * 0.52:.1f}">'
            '<stop offset="0" stop-color="#fff" stop-opacity="0.72"/><stop offset="0.5" stop-color="#fff" stop-opacity="0.30"/>'
            '<stop offset="1" stop-color="#fff" stop-opacity="0.12"/></linearGradient>',
            '<radialGradient id="bub"><stop offset="0" stop-color="#fff" stop-opacity="0.0"/><stop offset="0.65" stop-color="#fff" '
            'stop-opacity="0.10"/><stop offset="0.9" stop-color="#fff" stop-opacity="0.55"/><stop offset="1" stop-color="#fff" '
            'stop-opacity="0"/></radialGradient>',
            '<radialGradient id="bokeh"><stop offset="0" stop-color="#fff" stop-opacity="0.45"/><stop offset="1" stop-color="#fff" '
            'stop-opacity="0"/></radialGradient>',
            '<radialGradient id="flare"><stop offset="0" stop-color="#fff" stop-opacity="0.85"/><stop offset="0.25" stop-color="#fff" '
            'stop-opacity="0.25"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>',
            '<linearGradient id="lip" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0.45"/>'
            f'<stop offset="0.25" stop-color="{aqua}" stop-opacity="0.35"/><stop offset="1" stop-color="{glass_lo}" stop-opacity="0.75"/></linearGradient>']
    else:
        defs += [
            f'<linearGradient id="vg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{glass_hi}" stop-opacity="0.30"/>'
            f'<stop offset="0.45" stop-color="{glass_lo}" stop-opacity="0.24"/><stop offset="1" stop-color="{glass_lo}" stop-opacity="0.62"/></linearGradient>',
            f'<radialGradient id="vi" cx="0.5" cy="1.08" r="0.85"><stop offset="0" stop-color="{neon}" stop-opacity="0.50"/>'
            f'<stop offset="1" stop-color="{neon}" stop-opacity="0"/></radialGradient>',
            '<linearGradient id="spec" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0.42"/>'
            '<stop offset="0.6" stop-color="#fff" stop-opacity="0.06"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>']
    if scan_size:
        defs.append(f'<linearGradient id="scanprof" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff"/>'
                    f'<stop offset="0.5" stop-color="#b3b3b3"/><stop offset="1" stop-color="#fff"/></linearGradient>'
                    f'<pattern id="scanpat" width="8" height="{pitch:.3f}" patternUnits="userSpaceOnUse">'
                    f'<rect width="8" height="{pitch:.3f}" fill="url(#scanprof)"/></pattern>'
                    f'<mask id="scanm"><rect width="256" height="256" fill="url(#scanpat)"/></mask>')
    emis = ' mask="url(#scanm)"' if scan_size else ""

    # ---------------- back plate
    back_parts = ""
    if mode in ("full", "back"):
        traces = "".join(f'<path d="{p}" fill="none" stroke="{neon}" stroke-width="1.8" stroke-opacity="0.30"/>' for p in (
            f"M{x0 + 22},{g['back_top'] + 40} H{x0 + 60} L{x0 + 72},{g['back_top'] + 28} H{x0 + 110}",
            f"M{x1 - 22},{g['back_top'] + 34} H{x1 - 70} L{x1 - 82},{g['back_top'] + 46}",
            f"M{x0 + 30},{g['back_top'] + 60} V{g['back_top'] + 84}"))
        shadow = (f'<ellipse cx="128" cy="{fb + 8}" rx="108" ry="12" fill="{neon}" opacity="0.60" filter="url(#vsh)"/>'
                  f'<ellipse cx="128" cy="{fb + 7}" rx="62" ry="2.6" fill="{hot}" opacity="0.55" filter="url(#deep)"/>'
                  if aero and detail else
                  f'<polygon points="{_pts(back)}" fill="#000" opacity="0.5" filter="url(#tshadow)" transform="translate(0,6)"/>')
        back_parts = (
            shadow +
            f'<polygon points="{_pts(back)}" fill="url(#vb)"/>'
            f'<polygon points="{_pts(cav)}" fill="{cav_c}" opacity="0.92"/>'
            f'<g clip-path="url(#vcc)"><g{emis}>{traces}</g>'
            f'<rect x="0" y="{ft - 46}" width="256" height="46" fill="url(#spill)"/></g>'
            f'<polygon points="{_pts(cav)}" fill="none" stroke="#000" stroke-opacity="0.55" stroke-width="2"/>'
            f'<g filter="url(#tglow)"{emis}><polygon points="{_pts(back)}" fill="none" stroke="{neon}" '
            f'stroke-width="2.6" stroke-opacity="0.8" stroke-linejoin="miter"/></g>'
            f'<path d="M{x0 + 14},{g["tab_top"] + 1.5} H{x0 + g["tab"] - 17}" stroke="{hot}" stroke-width="1.8" stroke-opacity="0.7"/>')

    sheets = ""
    if mode == "full" and detail:
        for (cx, cy, ang, w, h) in ((100, 104, -9, 78, 88), (156, 100, 8, 78, 88)):
            sheets += (f'<g transform="rotate({ang} {cx} {cy})"><rect x="{cx - w / 2}" y="{cy - h / 2}" width="{w}" '
                       f'height="{h}" fill="#e9eef8" fill-opacity="0.94" stroke="#05070c" stroke-width="2"/>'
                       + "".join(f'<rect x="{cx - w / 2 + 12}" y="{cy - h / 2 + 14 + k * 12}" width="{w - 24 - (k % 2) * 18}" '
                                 f'height="4" fill="{glass_lo}" opacity="0.6"/>' for k in range(4)) + '</g>')

    parts = []
    if mode == "full":
        defs.append(f'<g id="behind">{back_parts}{sheets}</g>')
        parts.append('<use href="#behind"/>')
    elif mode == "back":
        parts.append(back_parts)

    if mode in ("full", "front"):
        parts.append(f'<g clip-path="url(#vbc)"><rect x="{x0}" y="{ft - 34}" width="{x1 - x0}" height="34" '
                     f'fill="url(#spill)" opacity="0.65"/></g>')
        parts.append(f'<polygon points="{_pts(front)}" fill="url(#vg)"/>')
        glass_parts = [f'<rect width="256" height="256" fill="url(#vi)"/>']
        gloss_svg = ""
        if detail:
            if aero:
                # the back plate seen through the pane, refracted (shifted + stretched a little)
                glass_parts.append(f'<g opacity="0.22" transform="translate(0 7) scale(1 1.03)">'
                                   f'<polygon points="{_pts(cav)}" fill="none" stroke="{glass_hi}" stroke-width="2"/></g>')
                glass_parts.append('<rect width="256" height="256" fill="url(#sky)" transform="translate(0 0)"/>'
                                   .replace('height="256"', f'height="{fb - ft}"').replace('<rect ', f'<rect y="{ft}" '))
                # bubbles and soft bokeh inside the glass (deterministic per type), kept off the plaque
                rnd = seed
                bubbles = []
                for i in range(14):
                    rnd = (rnd * 1103515245 + 12345) & 0x7FFFFFFF
                    bx = x0 + 14 + (rnd % 1000) / 1000.0 * (x1 - x0 - 28)
                    rnd = (rnd * 1103515245 + 12345) & 0x7FFFFFFF
                    by = ft + 14 + (rnd % 1000) / 1000.0 * (fb - ft - 28)
                    rnd = (rnd * 1103515245 + 12345) & 0x7FFFFFFF
                    br = 2.0 + (rnd % 1000) / 1000.0 * 4.0
                    if prect[0] - 6 < bx < prect[0] + prect[2] + 6 and prect[1] - 6 < by < prect[1] + prect[3] + 6:
                        continue
                    if i % 3 == 0:
                        bubbles.append(f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="{br * 2.4:.1f}" fill="url(#bokeh)" opacity="0.75"/>')
                    else:
                        bubbles.append(f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="{br:.1f}" fill="url(#bub)"/>'
                                       f'<circle cx="{bx - br * 0.35:.1f}" cy="{by - br * 0.35:.1f}" r="{max(0.5, br * 0.22):.2f}" '
                                       f'fill="#fff" fill-opacity="0.85"/>')
                glass_parts.append("".join(bubbles))
                # circuit traces inside the glass, deeper and dimmer than in "smoked"
                itr = "".join(f'<path d="{p}" fill="none" stroke="{neon}" stroke-width="2.0"/>' for p in (
                    f"M{x0 + 10},{fb - 30} H{x0 + 34} L{x0 + 44},{fb - 40}",
                    f"M{x1 - 10},{fb - 34} H{x1 - 30} L{x1 - 40},{fb - 44}"))
                glass_parts.append(f'<g filter="url(#deep)" opacity="0.40" transform="translate(2 -2)"{emis}>{itr}</g>')
                # the wet gloss arc over the top of the pane (slides right when the folder is open)
                gx = 16 if open_ else 0
                gy = ft + (fb - ft) * 0.50
                gloss_svg = (f'<path d="M{x0 - 4},{ft - 2} H{x1 + 4} V{gy - 26:.1f} Q{128 + gx},{gy + 12:.1f} {x0 - 4},{gy - 26:.1f} Z" '
                             f'fill="url(#gloss)"/>'
                             f'<path d="M{x1 + 4},{gy - 26:.1f} Q{128 + gx},{gy + 12:.1f} {x0 - 4},{gy - 26:.1f}" fill="none" '
                             f'stroke="#fff" stroke-opacity="0.34" stroke-width="1.2"/>')
                # gentle inner glow + fresnel toward the edges
                glass_parts.append(f'<polygon points="{_pts(front)}" fill="none" stroke="{aqua}" stroke-opacity="0.35" '
                                   f'stroke-width="18" filter="url(#soft)"/>')
                # thick bottom lip: the pane reads as a slab of glass
                glass_parts.append(f'<rect x="{x0}" y="{fb - 10}" width="{x1 - x0}" height="10" fill="url(#lip)"/>')
            else:
                inset = [(p[0] + (7 if p[0] < 128 else -7), p[1] + (7 if p[1] < 170 else -7)) for p in front]
                glass_parts.append(f'<polygon points="{_pts(inset)}" fill="{glass_hi}" fill-opacity="0.07" stroke="#fff" '
                                   f'stroke-opacity="0.16" stroke-width="1.2"/>')
                itr = "".join(f'<path d="{p}" fill="none" stroke="{neon}" stroke-width="2.2"/>' for p in (
                    f"M{x0 + 12},{fb - 40} H{x0 + 34} L{x0 + 44},{fb - 50}",
                    f"M{x1 - 12},{fb - 32} H{x1 - 30} L{x1 - 40},{fb - 42}"))
                glass_parts.append(f'<g filter="url(#deep)" opacity="0.55" transform="translate(2 -2)"{emis}>{itr}</g>')
                glass_parts.append(f'<polygon points="{_pts(front)}" fill="none" stroke="#fff" stroke-opacity="0.13" '
                                   f'stroke-width="30" filter="url(#soft)"/>')
                glass_parts.append(f'<path d="M{x0},{ft + 78} Q{x0 + 6},{ft + 8} {x0 + 92},{ft} L{x0 + 128},{ft} '
                                   f'Q{x0 + 30},{ft + 16} {x0},{ft + 104} Z" fill="url(#spec)"/>')
                glass_parts.append(f'<rect x="{x0}" y="{fb - 8}" width="{x1 - x0}" height="8" fill="#fff" fill-opacity="0.10"/>')
            glass_parts.append(f'<path d="M{x0 + c},{ft + 8} H{x1 - c} M{x0 + 8},{ft + c} V{fb - c}" stroke="#fff" '
                               f'stroke-opacity="0.26" stroke-width="1.1"/>')
        parts.append(f'<g clip-path="url(#vfc)">{"".join(glass_parts)}</g>')

        # ---------------- the plaque
        if plaque_on:
            grain = '<rect width="256" height="256" filter="url(#grain)" opacity="0.55"/>' if detail else ""
            bw = max(1.3, 0.9 * px)
            if mode == "full":
                r = V5_REFRACT
                parts.append(f'<g mask="url(#frostm)"><use href="#behind" transform="translate({r} {r})" filter="url(#frost)"/></g>')
            if etch == "cameo":
                # milky sandblasted field + grain; the glyph is cut clear: deep tint, darker, beveled
                parts.append(f'<g mask="url(#frostm)"><rect width="256" height="256" fill="{glass_hi}" fill-opacity="0.14"/>'
                             f'<rect width="256" height="256" fill="url(#pveil)"/>{grain}</g>')
                if PLAQUE_EDGELIT:   # edge-lit acrylic: the frost glows in the folder's color from its rim inward
                    parts.append(f'<g clip-path="url(#vpc)"><polygon points="{_pts(plaque)}" fill="none" stroke="{neon}" '
                                 f'stroke-width="{PLAQUE_EDGELIT[0]}" stroke-opacity="{PLAQUE_EDGELIT[1]}" filter="url(#soft)"/></g>')
                parts.append(f'<g mask="url(#glm)"><rect width="256" height="256" fill="{glass_lo}" fill-opacity="0.60"/>'
                             f'<rect width="256" height="256" fill="#000" fill-opacity="0.42"/></g>')
            else:
                parts.append(f'<g clip-path="url(#vpc)"><rect width="256" height="256" fill="#000" fill-opacity="0.42"/>'
                             f'<rect width="256" height="256" fill="{glass_lo}" fill-opacity="0.22"/></g>')
                parts.append(f'<g mask="url(#glm)"><rect width="256" height="256" fill="#fff" fill-opacity="0.22"/>{grain}</g>')
            parts.append(f'<g mask="url(#rimdark)"><rect width="256" height="256" fill="#000" fill-opacity="0.50"/></g>')
            parts.append(f'<g mask="url(#rimlit)"><rect width="256" height="256" fill="#fff" fill-opacity="0.95"/></g>')
            # plaque bevel: bright top/left edge, darker bottom/right, deck-rainbow iridescence along the border
            if detail:
                parts.append(f'<polygon points="{_pts(plaque)}" fill="none" stroke="url(#irid)" stroke-width="2.4" stroke-opacity="0.65"/>')
            pts = plaque
            parts.append(f'<path d="M{pts[6][0]:.1f},{pts[6][1]:.1f} L{pts[7][0]:.1f},{pts[7][1]:.1f} L{pts[0][0]:.1f},{pts[0][1]:.1f} '
                         f'L{pts[1][0]:.1f},{pts[1][1]:.1f}" fill="none" stroke="#fff" stroke-opacity="0.85" stroke-width="{bw:.2f}"/>')
            parts.append(f'<path d="M{pts[2][0]:.1f},{pts[2][1]:.1f} L{pts[3][0]:.1f},{pts[3][1]:.1f} L{pts[4][0]:.1f},{pts[4][1]:.1f} '
                         f'L{pts[5][0]:.1f},{pts[5][1]:.1f}" fill="none" stroke="#000" stroke-opacity="0.45" stroke-width="{bw:.2f}"/>')
        elif glyph and not tiny:
            parts.append(glyph_svg(glyph, 128, 172, 84, hot, 11.0, glow=False, small=True))

        if gloss_svg:   # the wet gloss is a reflection on the outer surface: over the plaque too
            parts.append(f'<g clip-path="url(#vfc)">{gloss_svg}</g>')

        # ---------------- neon edges, hot top edge, fringes, lens flare
        parts.append(f'<g filter="url(#tglow)"{emis}><polygon points="{_pts(front)}" fill="none" '
                     f'stroke="{neon}" stroke-width="4" stroke-linejoin="miter"/></g>')
        parts.append(f'<path d="M{front[1][0] + 2},{ft + 1.6} H{front[2][0] - 2}" stroke="{hot}" stroke-width="2.2"/>')
        if detail:
            parts.append(f'<path d="M{front[1][0] + 6},{ft + 0.2} H{front[2][0] - 6}" stroke="#ff2a6a" stroke-width="0.9" stroke-opacity="0.5"/>'
                         f'<path d="M{front[1][0] + 6},{ft + 3.0} H{front[2][0] - 6}" stroke="#2af0ff" stroke-width="0.9" stroke-opacity="0.5"/>')
            if aero:
                fx, fy = front[1][0] + 2, ft + 2
                parts.append(f'<circle cx="{fx}" cy="{fy}" r="16" fill="url(#flare)"/>'
                             f'<path d="M{fx - 13},{fy} L{fx},{fy - 1.1} L{fx + 13},{fy} L{fx},{fy + 1.1} Z M{fx},{fy - 9} '
                             f'L{fx + 1.0},{fy} L{fx},{fy + 9} L{fx - 1.0},{fy} Z" fill="#fff" fill-opacity="0.95"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="256" '
            f'height="256" viewBox="0 0 256 256"><defs>{"".join(defs)}</defs>{"".join(parts)}</svg>')
