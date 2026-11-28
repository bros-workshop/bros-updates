#!/usr/bin/env python3
"""Regenerate the fictional terminal, browser, document and dialog used by the offscreen harness."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "assets" / "window-web.png"
im = Image.new("RGB", (1100, 660), "#f7f9fc")
draw = ImageDraw.Draw(im)


def label(x, y, value, size, color="#243249", *, bold=False):
    face = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    draw.text((x, y), value, fill=color, font=ImageFont.truetype(face, size))


def box(x1, y1, x2, y2, color, *, radius=0, border=None):
    draw.rounded_rectangle((x1, y1, x2, y2), radius, fill=color, outline=border)


box(0, 0, 1100, 45, "#e1e8f2")
for x, color in [(20, "#da6f79"), (40, "#d8a551"), (60, "#70a589")]:
    draw.ellipse((x, 17, x + 10, 27), fill=color)
box(86, 8, 350, 44, "#f0f3f8", radius=9)
label(103, 18, "Field Station  /  Water records", 14)
label(328, 18, "×", 15)
label(368, 14, "+", 22)
box(0, 45, 1100, 99, "#f0f3f8")
label(24, 58, "←   →   ⟳", 20, "#55657b")
box(130, 54, 1018, 89, "#ffffff", radius=15)
label(149, 63, "field-station.example  /  reports  /  reservoir", 14, "#55657b")
label(1040, 56, "⋮", 25, "#55657b")

box(0, 99, 1100, 155, "#ffffff")
box(29, 117, 51, 139, "#246eae", radius=6)
label(34, 119, "F", 13, "#ffffff", bold=True)
label(62, 116, "Field Station", 19, bold=True)
label(731, 119, "Overview     Stations     Reports", 15, "#526982")
draw.line((0, 154, 1100, 154), fill="#dce4ee")
box(0, 155, 227, 660, "#eef3f9")
label(29, 184, "WATER RECORDS", 13, "#4a627d", bold=True)
box(16, 214, 211, 251, "#dbeaf9", radius=5)
label(29, 224, "Reservoir levels", 14, "#175589", bold=True)
for i, item in enumerate(("Stream flow", "Precipitation", "Water temperature", "Sampling notes")):
    label(29, 272 + i * 41, item, 14, "#4a627d")
label(29, 598, "North basin", 14, "#4a627d", bold=True)
label(29, 624, "Station 014", 13, "#526982")

label(265, 181, "Reports  /  North basin", 13, "#526982")
label(263, 206, "Reservoir levels", 38, bold=True)
label(265, 259, "Daily readings from the north basin monitoring station.", 17, "#526982")
for i, (title, value, detail) in enumerate((
    ("Water level", "78.4%", "of operating capacity"),
    ("Weekly change", "+2.6%", "since the last reading"),
    ("Surface temperature", "12.8 °C", "at 06:00 local time"),
)):
    x = 265 + i * 269
    box(x, 308, x + 246, 413, "#ffffff", radius=9, border="#dce4ee")
    label(x + 17, 323, title, 14, "#526982")
    label(x + 17, 346, value, 25, "#16558a", bold=True)
    label(x + 17, 383, detail, 12, "#526982")
box(265, 436, 1049, 631, "#ffffff", radius=9, border="#dce4ee")
label(283, 452, "Water level over time", 16, bold=True)
for i, tick in enumerate(("90%", "75%", "60%")):
    y = 492 + i * 42
    label(283, y - 6, tick, 12, "#627891")
    draw.line((328, y, 1029, y), fill="#dce4ee")
points = [(328, 563), (405, 559), (483, 542), (561, 548), (639, 533),
          (717, 538), (795, 523), (873, 526), (951, 513), (1029, 519)]
draw.polygon([(328, 575), *points, (1029, 575)], fill="#d5e9fb")
draw.line(points, fill="#2475bb", width=3, joint="curve")
for x, date in [(328, "Nov 16"), (548, "Nov 19"), (770, "Nov 22"), (982, "Nov 25")]:
    label(x, 594, date, 12, "#627891")

im.save(OUT, optimize=True)

im = Image.new("RGB", (1100, 660), "#e7ebf1")
draw = ImageDraw.Draw(im)
box(0, 0, 1100, 40, "#dce4ee")
label(24, 11, "Field Notes", 15, bold=True)
label(420, 11, "north-basin-week-47.pdf", 14, "#4c6178")
box(0, 40, 1100, 80, "#f5f7fb")
label(24, 51, "Page 1 / 2", 14, "#526982")
label(482, 51, "−    100%    +", 14, "#526982")
label(918, 51, "Download      Print", 14, "#526982")
box(78, 96, 1022, 659, "#ffffff", border="#dce4ee")
label(136, 145, "North Basin Field Notes", 38, "#202630", bold=True)
label(138, 200, "Week 47  /  Station 014", 17, "#5b6270")
draw.line((138, 241, 962, 241), fill="#cbd3df")
label(137, 266, "Site conditions", 22, "#202630", bold=True)
for i, value in enumerate((
    "The crew surveyed the north basin on November 25. Surface water",
    "was clear around the spillway. Water levels rose steadily after",
    "the rainfall recorded earlier in the week.",
    "",
    "Samples were taken near the north bank at 06:00. Instrument",
    "readings remained within the expected seasonal range.",
)):
    draw.text((138, 308 + 28 * i), value, fill="#343e4e",
              font=ImageFont.truetype("DejaVuSerif.ttf", 19))
label(138, 521, "Next visit", 22, "#202630", bold=True)
label(139, 560, "December 2, weather permitting.", 18)
im.save(OUT.with_name("window-document.png"), optimize=True)

im = Image.new("RGB", (600, 345), "#f4f6fa")
draw = ImageDraw.Draw(im)
box(0, 0, 600, 43, "#e5edf6")
label(19, 12, "Export readings", 15, bold=True)
label(565, 10, "×", 16)
label(25, 67, "Export reservoir readings", 23, bold=True)
label(25, 105, "Save the readings in a format you can share.", 15, "#526982")
label(26, 151, "File name", 15, bold=True)
box(25, 176, 575, 213, "#ffffff", border="#b4c4d8", radius=5)
label(37, 187, "reservoir-north-basin.csv", 14)
label(26, 230, "Format", 15, bold=True)
box(25, 253, 288, 288, "#ffffff", border="#b4c4d8", radius=5)
label(37, 263, "Comma-separated values", 13)
box(392, 296, 478, 329, "#e6edf6", radius=5)
label(409, 305, "Cancel", 13)
box(491, 296, 575, 329, "#246eae", radius=5)
label(509, 305, "Export", 13, "#ffffff", bold=True)
im.save(OUT.with_name("window-dialog.png"), optimize=True)


im = Image.new("RGB", (1100, 660), "#1e1f29")
draw = ImageDraw.Draw(im)
box(0, 0, 1100, 36, "#282a36")
label(455, 7, "Field Station  /  Console", 17, "#afbad2")
mono = ImageFont.truetype("DejaVuSansMono.ttf", 21)
rows = (
    ("$ station list --basin north", "#f4f5f7"),
    ("  Station    Water level    Last reading", "#93a6be"),
    ("  Upper      78.4%          06:00", "#e4eaf1"),
    ("  Middle     72.1%          06:10", "#e4eaf1"),
    ("  Lower      66.9%          06:20", "#e4eaf1"),
    ("", "white"),
    ("$ station plot --metric water-level", "#f4f5f7"),
    ("  80% |                        o---o", "#92d1c3"),
    ("  75% |             o------o--/", "#92d1c3"),
    ("  70% |     o------/", "#92d1c3"),
    ("  65% | o--/", "#92d1c3"),
    ("      +-----------------------------", "#93a6be"),
    ("        Mon    Tue    Wed    Thu", "#93a6be"),
    ("", "white"),
    ("$ station export --format csv", "#f4f5f7"),
    ("  Wrote 3 sample readings.", "#b9c6d8"),
    ("$ _", "#92d1c3"),
)
for i, (text, color) in enumerate(rows):
    draw.text((26, 62 + i * 28), text, fill=color, font=mono)
im.save(OUT.with_name("window-terminal.png"), optimize=True)
