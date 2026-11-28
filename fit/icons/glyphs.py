"""Original HyprBro glyphs (all drawn here, MIT). 256x256 box, center (128,128), content ~64..192.

Each glyph is f(c) -> SVG markup, where c is a dict of colors:
  c["g"]   main glyph paint (a url(#...) gradient or a color)
  c["a"]   accent color (hex)          c["a2"]  second accent
  c["ink"] dark detail color          c["rb"]  list of rainbow hex colors (deck)
"""
import math


def _arc_path(cx, cy, r, a0, a1):
    """SVG arc from angle a0 to a1 (degrees, 0 = 3 o'clock, clockwise)."""
    x0, y0 = cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0))
    x1, y1 = cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1))
    large = 1 if (a1 - a0) % 360 > 180 else 0
    return f"M{x0:.1f},{y0:.1f} A{r},{r} 0 {large} 1 {x1:.1f},{y1:.1f}"


def terminal(c):
    return (f'<path d="M76,90 L120,128 L76,166" fill="none" stroke="{c["g"]}" stroke-width="22" '
            f'stroke-linecap="round" stroke-linejoin="round"/>'
            f'<rect x="134" y="150" width="54" height="20" rx="10" fill="{c["a"]}"/>')


def folder_glyph(c):
    return (f'<path d="M62,82 a10,10 0 0 1 10,-10 h40 l14,14 h58 a10,10 0 0 1 10,10 v76 a10,10 0 0 1 -10,10 '
            f'h-112 a10,10 0 0 1 -10,-10 z" fill="{c["g"]}" opacity="0.55"/>'
            f'<path d="M58,112 a10,10 0 0 1 10,-10 h120 a10,10 0 0 1 10,10 l-6,60 a10,10 0 0 1 -10,9 h-108 '
            f'a10,10 0 0 1 -10,-9 z" fill="{c["g"]}"/>'
            f'<rect x="100" y="132" width="56" height="10" rx="5" fill="{c["a"]}"/>')


def globe(c):
    g = c["g"]
    return (f'<circle cx="128" cy="128" r="62" fill="none" stroke="{g}" stroke-width="13"/>'
            f'<ellipse cx="128" cy="128" rx="26" ry="62" fill="none" stroke="{g}" stroke-width="10"/>'
            f'<path d="M66,128 H190" stroke="{g}" stroke-width="10"/>'
            f'<path d="M78,98 Q128,112 178,98 M78,158 Q128,144 178,158" fill="none" stroke="{g}" stroke-width="9"/>'
            f'<circle cx="170" cy="86" r="13" fill="{c["a"]}"/>')


def gear(c, teeth=8, ro=66, ri=50, hole=22):
    pts = []
    n = teeth * 4
    for i in range(n):
        a = 2 * math.pi * i / n - math.pi / 2
        r = ro if (i % 4) in (0, 1) else ri
        # widen tooth tops a bit by offsetting angles
        off = (math.pi / n) * (0.35 if (i % 4) == 0 else (-0.35 if (i % 4) == 1 else 0))
        pts.append((128 + r * math.cos(a + off), 128 + r * math.sin(a + off)))
    d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + " Z"
    return (f'<path d="{d}" fill="{c["g"]}" stroke="{c["g"]}" stroke-width="6" stroke-linejoin="round"/>'
            f'<circle cx="128" cy="128" r="{hole + 9}" fill="{c["a"]}"/>'
            f'<circle cx="128" cy="128" r="{hole - 4}" fill="{c["ink"]}"/>')


def app_grid(c):
    out = []
    rb = c["rb"]
    k = 0
    for j in range(3):
        for i in range(3):
            col = rb[k % len(rb)]
            out.append(f'<rect x="{70 + i * 42}" y="{70 + j * 42}" width="32" height="32" rx="10" fill="{col}"/>')
            k += 1
    return "".join(out)


def rainbow_ring(c):
    rb = c["rb"]
    n = max(len(rb), 1)
    out = []
    for i in range(n):
        a0 = -90 + 360 * i / n
        a1 = -90 + 360 * (i + 1) / n + 0.8
        out.append(f'<path d="{_arc_path(128, 128, 52, a0, a1)}" fill="none" stroke="{rb[i]}" stroke-width="24"/>')
    out.append(f'<circle cx="128" cy="128" r="22" fill="{c["g"]}"/>')
    return "".join(out)


def power(c):
    return (f'<path d="{_arc_path(128, 134, 54, -55, 235)}" fill="none" stroke="{c["g"]}" stroke-width="20" '
            f'stroke-linecap="round"/>'
            f'<path d="M128,68 V128" stroke="{c["a"]}" stroke-width="20" stroke-linecap="round"/>')


def reboot(c):
    return (f'<path d="{_arc_path(128, 128, 56, -40, 260)}" fill="none" stroke="{c["g"]}" stroke-width="20" '
            f'stroke-linecap="round"/>'
            f'<path d="M150,58 L190,82 L150,106 Z" fill="{c["a"]}" stroke="{c["a"]}" stroke-width="8" '
            f'stroke-linejoin="round" transform="rotate(8 170 82)"/>')


def logout(c):
    return (f'<path d="M120,70 H84 a12,12 0 0 0 -12,12 v92 a12,12 0 0 0 12,12 h36" fill="none" stroke="{c["g"]}" '
            f'stroke-width="18" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<path d="M110,128 H180 M154,100 L184,128 L154,156" fill="none" stroke="{c["a"]}" stroke-width="18" '
            f'stroke-linecap="round" stroke-linejoin="round"/>')


def moon(c):
    return (f'<path d="M150,66 A64,64 0 1 0 190,150 A52,52 0 0 1 150,66 Z" fill="{c["g"]}"/>'
            f'<circle cx="176" cy="88" r="7" fill="{c["a"]}"/><circle cx="196" cy="114" r="4.5" fill="{c["a"]}"/>')


def padlock(c):
    return (f'<path d="M94,118 V96 a34,34 0 0 1 68,0 V118" fill="none" stroke="{c["g"]}" stroke-width="18"/>'
            f'<rect x="72" y="112" width="112" height="82" rx="18" fill="{c["g"]}"/>'
            f'<circle cx="128" cy="146" r="11" fill="{c["a"]}"/><rect x="122" y="150" width="12" height="24" rx="6" '
            f'fill="{c["a"]}"/>')


def text_editor(c):
    return (f'<rect x="70" y="62" width="100" height="132" rx="14" fill="{c["g"]}"/>'
            + "".join(f'<rect x="88" y="{88 + i * 20}" width="{64 - (i % 2) * 18}" height="9" rx="4.5" '
                      f'fill="{c["ink"]}" opacity="0.55"/>' for i in range(4))
            + f'<g transform="rotate(40 168 150)"><rect x="156" y="82" width="26" height="92" rx="6" '
              f'fill="{c["a"]}"/><path d="M156,174 h26 l-13,24 z" fill="{c["a2"]}"/></g>')


def calculator(c):
    out = [f'<rect x="76" y="58" width="104" height="140" rx="18" fill="{c["g"]}"/>',
           f'<rect x="90" y="72" width="76" height="30" rx="8" fill="{c["ink"]}" opacity="0.75"/>',
           f'<rect x="132" y="82" width="26" height="10" rx="5" fill="{c["a"]}"/>']
    for j in range(3):
        for i in range(3):
            col = c["a"] if (i == 2 and j == 2) else c["ink"]
            op = "1" if col == c["a"] else "0.45"
            out.append(f'<rect x="{90 + i * 27}" y="{114 + j * 27}" width="20" height="20" rx="6" fill="{col}" '
                       f'opacity="{op}"/>')
    return "".join(out)


def pulse(c):
    return (f'<rect x="62" y="70" width="132" height="116" rx="20" fill="none" stroke="{c["g"]}" stroke-width="12"/>'
            f'<path d="M70,132 H98 L112,100 L132,162 L148,118 L158,132 H186" fill="none" stroke="{c["a"]}" '
            f'stroke-width="12" stroke-linecap="round" stroke-linejoin="round"/>')


def note(c, fill=None):
    f = fill or c["g"]
    return (f'<path d="M104,74 L176,60 V162" fill="none" stroke="{f}" stroke-width="13" stroke-linejoin="round"/>'
            f'<path d="M104,74 V178" stroke="{f}" stroke-width="13"/>'
            f'<ellipse cx="88" cy="180" rx="22" ry="17" fill="{f}" transform="rotate(-18 88 180)"/>'
            f'<ellipse cx="160" cy="164" rx="22" ry="17" fill="{f}" transform="rotate(-18 160 164)"/>'
            f'<path d="M104,92 L176,78" stroke="{c["a"]}" stroke-width="10"/>')


def film(c, fill=None):
    f = fill or c["g"]
    holes = "".join(f'<rect x="{x}" y="{y}" width="12" height="10" rx="2" fill="{c["ink"]}" opacity="0.6"/>'
                    for x in (70, 174) for y in (82, 106, 130, 154))
    return (f'<rect x="60" y="70" width="136" height="116" rx="16" fill="{f}"/>{holes}'
            f'<path d="M114,100 L152,128 L114,156 Z" fill="{c["a"]}" stroke="{c["a"]}" stroke-width="8" '
            f'stroke-linejoin="round"/>')


def picture(c, fill=None):
    f = fill or c["g"]
    return (f'<rect x="58" y="70" width="140" height="116" rx="16" fill="{f}"/>'
            f'<circle cx="156" cy="104" r="14" fill="{c["a2"]}"/>'
            f'<path d="M70,172 L112,118 L142,152 L158,136 L186,172 Z" fill="{c["a"]}" stroke="{c["a"]}" '
            f'stroke-width="6" stroke-linejoin="round"/>')


def screenshot(c):
    g = c["g"]
    s = 'fill="none" stroke="%s" stroke-width="14" stroke-linecap="round" stroke-linejoin="round"' % g
    return (f'<path d="M66,98 V74 h24 M190,98 V74 h-24 M66,158 v24 h24 M190,158 v24 h-24" {s}/>'
            f'<circle cx="128" cy="128" r="28" fill="none" stroke="{c["a"]}" stroke-width="12"/>'
            f'<circle cx="128" cy="128" r="9" fill="{c["a"]}"/>')


def calendar(c):
    dots = "".join(f'<rect x="{82 + i * 26}" y="{124 + j * 24}" width="16" height="14" rx="4" '
                   f'fill="{c["a"] if (i, j) == (2, 1) else c["ink"]}" '
                   f'opacity="{1 if (i, j) == (2, 1) else 0.4}"/>' for j in range(3) for i in range(4))
    return (f'<rect x="64" y="70" width="128" height="124" rx="18" fill="{c["g"]}"/>'
            f'<path d="M64,104 V88 a18,18 0 0 1 18,-18 h92 a18,18 0 0 1 18,18 V104 Z" fill="{c["a2"]}"/>'
            f'<rect x="92" y="56" width="12" height="28" rx="6" fill="{c["g"]}"/>'
            f'<rect x="152" y="56" width="12" height="28" rx="6" fill="{c["g"]}"/>{dots}')


def rainbow_arc(c):
    rb = c["rb"]
    out = []
    n = len(rb)
    w = 66.0 / max(n, 1)
    for i, col in enumerate(rb):
        r = 74 - i * w
        out.append(f'<path d="{_arc_path(128, 168, r - w / 2, 180, 360)}" fill="none" stroke="{col}" '
                   f'stroke-width="{w + 0.6:.1f}"/>')
    out.append(f'<g transform="rotate(-35 150 150)"><rect x="142" y="60" width="18" height="70" rx="8" '
               f'fill="{c["g"]}"/><path d="M136,128 h30 l-6,34 q-9,12 -18,0 z" fill="{c["a"]}"/></g>')
    return "".join(out)


def wallpaper(c):
    rb = c["rb"]
    hills = "".join(f'<path d="M58,{186 - i * 6} Q{98 + i * 8},{120 + i * 12} 128,{160 - i * 2} T198,{150 + i * 4} '
                    f'V186 H58 Z" fill="{rb[(i * 2) % len(rb)]}" opacity="0.9"/>' for i in range(3))
    return (f'<clipPath id="wp"><rect x="58" y="70" width="140" height="116" rx="16"/></clipPath>'
            f'<rect x="58" y="70" width="140" height="116" rx="16" fill="{c["g"]}"/>'
            f'<g clip-path="url(#wp)">{hills}</g><circle cx="158" cy="100" r="13" fill="{c["a2"]}"/>')


def question(c):
    return (f'<path d="M98,100 a30,30 0 1 1 46,25 c-10,6 -16,12 -16,26" fill="none" stroke="{c["g"]}" '
            f'stroke-width="22" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<circle cx="128" cy="182" r="13" fill="{c["a"]}"/>')


def bag(c):
    return (f'<path d="M100,96 v-10 a28,28 0 0 1 56,0 v10" fill="none" stroke="{c["g"]}" stroke-width="13"/>'
            f'<path d="M70,96 h116 l-8,90 a14,14 0 0 1 -14,12 h-72 a14,14 0 0 1 -14,-12 z" fill="{c["g"]}"/>'
            f'<path d="M128,118 v44 M108,144 l20,20 l20,-20" fill="none" stroke="{c["a"]}" stroke-width="12" '
            f'stroke-linecap="round" stroke-linejoin="round"/>')


def envelope(c):
    return (f'<rect x="60" y="78" width="136" height="100" rx="16" fill="{c["g"]}"/>'
            f'<path d="M66,88 L128,136 L190,88" fill="none" stroke="{c["a"]}" stroke-width="12" '
            f'stroke-linecap="round" stroke-linejoin="round"/>')


def trash(c, full=False):
    papers = ""
    if full:
        papers = (f'<rect x="88" y="56" width="40" height="50" rx="6" fill="{c["a2"]}" transform="rotate(-14 108 80)"/>'
                  f'<rect x="124" y="52" width="40" height="52" rx="6" fill="{c["a"]}" transform="rotate(12 144 78)"/>')
    return (papers +
            f'<rect x="66" y="84" width="124" height="16" rx="8" fill="{c["g"]}"/>'
            f'<path d="M110,84 v-8 a6,6 0 0 1 6,-6 h24 a6,6 0 0 1 6,6 v8" fill="none" stroke="{c["g"]}" '
            f'stroke-width="9"/>'
            f'<path d="M78,108 h100 l-8,78 a12,12 0 0 1 -12,10 h-60 a12,12 0 0 1 -12,-10 z" fill="{c["g"]}"/>'
            + "".join(f'<rect x="{x}" y="122" width="9" height="58" rx="4.5" fill="{c["ink"]}" opacity="0.35"/>'
                      for x in (104, 124, 144)))


def home(c, fill=None):
    f = fill or c["g"]
    return (f'<path d="M128,62 L196,122 H178 V190 H78 V122 H60 Z" fill="{f}" stroke="{f}" stroke-width="8" '
            f'stroke-linejoin="round"/>'
            f'<rect x="112" y="146" width="32" height="44" rx="6" fill="{c["a"]}"/>')


def desktop(c, fill=None):
    f = fill or c["g"]
    return (f'<rect x="56" y="66" width="144" height="98" rx="14" fill="{f}"/>'
            f'<rect x="68" y="78" width="120" height="74" rx="6" fill="{c["a"]}" opacity="0.9"/>'
            f'<path d="M110,164 l-6,22 h48 l-6,-22 z" fill="{f}"/><rect x="92" y="184" width="72" height="10" rx="5" '
            f'fill="{f}"/>')


def download(c, fill=None):
    f = fill or c["g"]
    return (f'<path d="M128,62 V140 M94,108 L128,142 L162,108" fill="none" stroke="{f}" stroke-width="20" '
            f'stroke-linecap="round" stroke-linejoin="round"/>'
            f'<path d="M66,150 v20 a14,14 0 0 0 14,14 h96 a14,14 0 0 0 14,-14 v-20" fill="none" stroke="{c["a"]}" '
            f'stroke-width="16" stroke-linecap="round"/>')


def document(c, fill=None):
    f = fill or c["g"]
    return (f'<path d="M78,60 h66 l34,34 v94 a10,10 0 0 1 -10,10 h-90 a10,10 0 0 1 -10,-10 v-118 a10,10 0 0 1 '
            f'10,-10 z" fill="{f}"/>'
            + "".join(f'<rect x="92" y="{110 + i * 18}" width="{72 - (i % 2) * 20}" height="8" rx="4" '
                      f'fill="{c["a"]}"/>' for i in range(4)))


def template(c, fill=None):
    f = fill or c["g"]
    return (f'<rect x="70" y="62" width="116" height="132" rx="14" fill="none" stroke="{f}" stroke-width="12" '
            f'stroke-dasharray="20 12"/>'
            f'<rect x="96" y="96" width="64" height="12" rx="6" fill="{c["a"]}"/>'
            f'<rect x="96" y="122" width="44" height="12" rx="6" fill="{c["a"]}"/>')


def share(c, fill=None):
    f = fill or c["g"]
    return (f'<circle cx="168" cy="82" r="20" fill="{f}"/><circle cx="88" cy="128" r="20" fill="{f}"/>'
            f'<circle cx="168" cy="174" r="20" fill="{f}"/>'
            f'<path d="M168,82 L88,128 L168,174" fill="none" stroke="{c["a"]}" stroke-width="12"/>')


def cloud(c, fill=None):
    f = fill or c["g"]
    return (f'<path d="M86,176 a34,34 0 0 1 -4,-68 a46,46 0 0 1 88,-12 a38,38 0 0 1 8,80 z" fill="{f}"/>'
            f'<path d="M128,112 v48 M110,142 l18,18 l18,-18" fill="none" stroke="{c["a"]}" stroke-width="12" '
            f'stroke-linecap="round" stroke-linejoin="round"/>')


def code(c, fill=None):
    f = fill or c["g"]
    return (f'<path d="M100,82 L62,128 L100,174 M156,82 L194,128 L156,174" fill="none" stroke="{f}" '
            f'stroke-width="18" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<path d="M140,76 L116,180" stroke="{c["a"]}" stroke-width="14" stroke-linecap="round"/>')


def play(c, fill=None):
    f = fill or c["g"]
    return (f'<path d="M96,70 L184,128 L96,186 Z" fill="{f}" stroke="{f}" stroke-width="18" '
            f'stroke-linejoin="round"/>')


def archive(c, fill=None):
    f = fill or c["g"]
    return (f'<rect x="66" y="66" width="124" height="124" rx="16" fill="{f}"/>'
            + "".join(f'<rect x="{120 if i % 2 else 128}" y="{72 + i * 12}" width="10" height="8" rx="2" '
                      f'fill="{c["ink"]}" opacity="0.6"/>' for i in range(6))
            + f'<rect x="112" y="142" width="32" height="34" rx="6" fill="{c["a"]}"/>')


def letters(c, text, size=64, fill=None):
    f = fill or c["g"]
    return (f'<text x="128" y="{128 + size * 0.36:.0f}" text-anchor="middle" font-family="Inter, Adwaita Sans, '
            f'Cantarell, DejaVu Sans, sans-serif" font-weight="800" font-size="{size}" fill="{f}" '
            f'letter-spacing="-2">{text}</text>')


def chart_bars(c, fill=None):
    f = fill or c["g"]
    rb = c["rb"]
    return "".join(f'<rect x="{72 + i * 30}" y="{180 - h}" width="22" height="{h}" rx="6" '
                   f'fill="{rb[(i * 2 + 3) % len(rb)]}"/>' for i, h in enumerate((54, 92, 70, 114))) + \
        f'<rect x="64" y="182" width="128" height="10" rx="5" fill="{f}"/>'


def slides(c, fill=None):
    f = fill or c["g"]
    return (f'<rect x="58" y="70" width="140" height="96" rx="12" fill="{f}"/>'
            f'<path d="M128,166 v22 M104,192 h48" stroke="{f}" stroke-width="10" stroke-linecap="round"/>'
            f'<path d="M128,90 v28 h28 a28,28 0 1 1 -28,-28 z" fill="{c["a"]}"/>')


def font_glyph(c, fill=None):
    return letters(c, "Aa", 92, fill)


def drive(c):
    return (f'<rect x="54" y="96" width="148" height="76" rx="18" fill="{c["g"]}"/>'
            f'<rect x="66" y="150" width="70" height="8" rx="4" fill="{c["ink"]}" opacity="0.35"/>'
            f'<circle cx="178" cy="134" r="8" fill="{c["a"]}"/>')


def usb(c):
    return (f'<rect x="96" y="54" width="64" height="40" rx="6" fill="{c["ink"]}" opacity="0.45"/>'
            f'<rect x="110" y="64" width="12" height="10" fill="{c["g"]}"/><rect x="134" y="64" width="12" height="10" '
            f'fill="{c["g"]}"/>'
            f'<rect x="84" y="90" width="88" height="110" rx="18" fill="{c["g"]}"/>'
            f'<circle cx="128" cy="160" r="10" fill="{c["a"]}"/>')


def disc(c):
    rb = c["rb"]
    n = len(rb)
    seg = "".join(f'<path d="{_arc_path(128, 128, 44, -90 + 360 * i / n, -90 + 360 * (i + 1) / n + 0.8)}" '
                  f'fill="none" stroke="{rb[i]}" stroke-width="34" opacity="0.55"/>' for i in range(n))
    return (f'<circle cx="128" cy="128" r="66" fill="{c["g"]}"/>{seg}'
            f'<circle cx="128" cy="128" r="18" fill="{c["ink"]}" opacity="0.6"/>'
            f'<circle cx="128" cy="128" r="66" fill="none" stroke="{c["ink"]}" stroke-opacity="0.25" stroke-width="2"/>')


def computer(c):
    return desktop(c)


def network(c):
    return globe(c)


def info(c):
    return (f'<circle cx="128" cy="82" r="14" fill="{c["a"]}"/>'
            f'<path d="M108,116 h26 v62 M106,180 h46" fill="none" stroke="{c["g"]}" stroke-width="20" '
            f'stroke-linecap="round" stroke-linejoin="round"/>')


# ---------------------------------------------------------------------------------------- round 6
def topology(c):
    """hwloc / lstopo: a machine -> packages -> cores tree."""
    g, a = c["g"], c["a"]
    out = [f'<rect x="96" y="62" width="64" height="34" rx="9" fill="{g}"/>',
           f'<path d="M128,96 V114 M78,114 H178 M78,114 V128 M128,114 V128 M178,114 V128" fill="none" stroke="{g}" '
           f'stroke-width="9" stroke-linecap="round"/>']
    for i, x in enumerate((78, 128, 178)):
        out.append(f'<rect x="{x - 22}" y="128" width="44" height="30" rx="8" fill="{c["rb"][(i * 2 + 1) % len(c["rb"])]}"/>')
        out.append(f'<path d="M{x - 10},158 V172 M{x + 10},158 V172" stroke="{g}" stroke-width="7" stroke-linecap="round"/>')
        out.append(f'<rect x="{x - 18}" y="172" width="36" height="16" rx="5" fill="{g}" opacity="0.8"/>')
    out.append(f'<circle cx="128" cy="79" r="7" fill="{a}"/>')
    return "".join(out)


def webcam(c):
    """qv4l2: a webcam on a stand with two control sliders (the V4L2 knobs)."""
    g, a = c["g"], c["a"]
    return (f'<circle cx="112" cy="106" r="44" fill="{g}"/><circle cx="112" cy="106" r="24" fill="{c["ink"]}"/>'
            f'<circle cx="112" cy="106" r="12" fill="{a}"/><circle cx="104" cy="98" r="4" fill="#fff" opacity="0.9"/>'
            f'<path d="M112,150 V170 M84,176 H140" stroke="{g}" stroke-width="12" stroke-linecap="round"/>'
            f'<path d="M172,74 V178 M196,74 V178" stroke="{g}" stroke-width="6" stroke-linecap="round" opacity="0.55"/>'
            f'<rect x="162" y="96" width="20" height="14" rx="5" fill="{a}"/>'
            f'<rect x="186" y="140" width="20" height="14" rx="5" fill="{c["a2"]}"/>')


def capture(c):
    """qvidcap: a video frame with a live (recording) dot."""
    g = c["g"]
    return (f'<rect x="58" y="78" width="122" height="100" rx="16" fill="{g}"/>'
            f'<path d="M180,110 L208,92 V164 L180,146 Z" fill="{g}"/>'
            f'<rect x="72" y="92" width="94" height="72" rx="8" fill="{c["ink"]}"/>'
            f'<path d="M106,108 L142,128 L106,148 Z" fill="{c["a"]}"/>'
            f'<circle cx="174" cy="70" r="14" fill="#ff3d5a"/><circle cx="174" cy="70" r="20" fill="none" '
            f'stroke="#ff3d5a" stroke-width="3" opacity="0.5"/>')


def theme_tag(c, tag, size=46):
    """A toolkit's theme settings (nwg-look = GTK, qt6ct = Qt): the rainbow arc + a lettered tag."""
    rb = c["rb"]
    out = []
    n = len(rb)
    w = 46.0 / max(n, 1)
    for i, col in enumerate(rb):
        r = 58 - i * w
        out.append(f'<path d="{_arc_path(128, 128, r - w / 2, 180, 360)}" fill="none" stroke="{col}" '
                   f'stroke-width="{w + 0.6:.1f}"/>')
    out.append(f'<rect x="{128 - 74}" y="138" width="148" height="58" rx="14" fill="{c["g"]}"/>')
    out.append(f'<text x="128" y="{167 + size * 0.36:.0f}" text-anchor="middle" font-family="Inter, Adwaita Sans, '
               f'Cantarell, DejaVu Sans, sans-serif" font-weight="800" font-size="{size}" fill="{c["ink"]}" '
               f'letter-spacing="-1">{tag}</text>')
    return "".join(out)
