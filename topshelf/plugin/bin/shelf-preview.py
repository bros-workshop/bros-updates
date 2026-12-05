#!/usr/bin/env python3
"""Render a Top Shelf candidate against a fixed desktop, without querying or changing a session."""

import argparse
import json
import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

ASSETS = Path(__file__).resolve().parents[1] / "assets/customize"
SIZE = (768, 432)
BG, PANEL, EDGE, INK, MUTED = "#101425", "#1b2034", "#414965", "#f3f3fc", "#bdc4dc"
MINT, VIOLET, SKY, GOLD = "#74ebcf", "#c09aff", "#8ecbff", "#f6c976"
RAINBOW = ["#f77083", "#ffac68", "#f2d46f", "#a0da88", "#5bdcca", "#60b6fb", "#a998fa", "#d594eb"]
HEAT = ["#72e7b1", "#93da8d", "#d0d879", "#ffcf60", "#ffa357", "#fa6c66"]
METERS = {
    "cpu": ("CPU", 0.42, "42%"),
    "gpu": ("GPU", 0.26, "26%"),
    "ram": ("RAM", 0.63, "4.0 G"),
    "swap": ("SWP", 0.12, "240 M"),
    "temp": ("TMP", 0.57, "56°"),
    "gputemp": ("GTP", 0.41, "42°"),
    "disk": ("SSD", 0.73, "73%"),
    "net": ("NET", 0.38, "550K↓"),
    "watts": ("PWR", 0.32, "10 W"),
}
EVENTS = {
    "volume": "volume",
    "brightness": "brightness",
    "media": "media",
    "charging": "plugged",
    "recording": "rec",
    "send": "send",
    "deck": "deck",
    "timer": "timer",
    "notifications": "notify",
}
OPTIONS = {
    o["key"]: o
    for section in json.loads((ASSETS / "topshelf.json").read_text())["sections"]
    for o in section["options"]
}
LAYOUT = {
    "cockpit": ("Navigation", "Island", "Meters"),
    "hud": ("System meters", "Workspaces", "I/O meters"),
    "island": ("Workspaces", "Active window", "Clock + meters"),
}


@lru_cache
def font(px, bold=False):
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", px)
    except OSError:
        return ImageFont.load_default(size=px)


@lru_cache
def atlas():
    root = ASSETS / "examples"
    return Image.open(root / "native.webp").convert("RGB"), json.loads(
        (root / "native.json").read_text()
    )


def native(name):
    sheet, coords = atlas()
    return sheet.crop(coords[name])


def event_card(name):
    card = native("event-" + name)
    outline = Image.new("L", card.size, 0)
    w, h = card.size
    ImageDraw.Draw(outline).rounded_rectangle((2, 0, w - 3, h - 1), radius=min(17, h // 2), fill=255)
    card.putalpha(outline)
    return card


def value_label(key, value):
    option = OPTIONS[key]
    return next(
        (c["label"] for c in option.get("choices", []) if value == c["value"]),
        "On" if value is True else "Off" if value is False else str(value),
    )


def number(value):
    return f"{value:g}"


class Scene:
    def __init__(self):
        self.im = Image.new("RGB", SIZE, BG)
        self.d = ImageDraw.Draw(self.im)
        # The gradients are part of the fixture wallpaper. Keep their contrast below the shell itself.
        for y in range(SIZE[1]):
            t = y / SIZE[1]
            self.d.line(
                (0, y, SIZE[0], y), fill=(round(30 - 15 * t), round(31 - 10 * t), round(54 - 17 * t))
            )
        for i in range(5):
            self.d.arc(
                (-390 + i * 17, -583 + i * 6, 1040 + i * 14, 354 + i * 17),
                0,
                88,
                fill="#282b44",
                width=1,
            )

    def text(self, x, y, content, size=18, color=INK, bold=False, anchor="lm"):
        self.d.text((x, y), str(content), fill=color, font=font(size, bold), anchor=anchor)

    def box(self, rect, fill=PANEL, edge=EDGE, radius=12):
        self.d.rounded_rectangle(rect, radius=radius, fill=fill, outline=edge, width=2 if edge else 1)

    def image(self, source, rect, enlarge=True):
        l, t, r, b = rect
        scale = min((r - l) / source.width, (b - t) / source.height)
        if not enlarge:
            scale = min(1, scale)
        size = (max(1, round(source.width * scale)), max(1, round(source.height * scale)))
        image = source.resize(size, Image.Resampling.LANCZOS)
        position = (round((l + r - size[0]) / 2), round((t + b - size[1]) / 2))
        self.im.paste(image, position, image.getchannel("A") if image.mode == "RGBA" else None)

    def header(self, subject, selected=None):
        self.text(32, 39, subject, 24, bold=True)
        if selected:
            self.text(735, 40, selected, 18, MINT, anchor="rm")

    def led(self, x, y, width, fraction, mode="deck", count=8, h=30):
        colors = {"heat": HEAT, "accent": [SKY], "deck": RAINBOW}.get(mode, RAINBOW)
        gap = 4
        for i in range(count):
            left = round(x + i * width / count)
            right = round(x + (i + 1) * width / count) - gap
            color = colors[min(len(colors) - 1, i * len(colors) // count)]
            self.d.rounded_rectangle(
                (left, y, max(left + 1, right), y + h),
                radius=3,
                fill=color if i < round(count * fraction) else "#36394f",
            )

    def context(self, name="profile-cockpit", focus=None):
        bar = native(name)
        self.box((32, 83, 736, 165), "#242740", EDGE)
        self.image(bar, (36, 88, 732, 106))
        if focus:
            lo, hi = focus
            self.d.rounded_rectangle(
                (36 + lo * 696 / 1600, 87, 36 + hi * 696 / 1600, 112), 4, outline=MINT, width=2
            )
        self.d.rounded_rectangle((102, 129, 290, 162), 6, fill="#343853")
        self.d.rounded_rectangle((350, 135, 625, 162), 6, fill="#2c304a")

    def app_icons(self, value):
        self.header("App icon colors")
        self.text(735, 40, value_label("app_icon_style", value), 18, MUTED, anchor="rm")
        with Image.open(ASSETS / "examples/app-icon-samples.webp") as sheet:
            y = 0 if value == "deck" else 128
            icons = [sheet.crop((x, y, x + 128, y + 128)) for x in (0, 128, 256)]
        self.text(52, 107, "Active window", 17, MUTED)
        self.text(556, 107, "Tray", 17, MUTED)
        self.box((42, 140, 726, 212), "#242740", EDGE, 14)
        self.image(icons[0], (58, 151, 109, 202))
        self.text(125, 176, "Browser", 22, bold=True)
        self.image(icons[1], (552, 151, 603, 202))
        self.image(icons[2], (619, 151, 670, 202))
        self.text(136, 257, "Island notification", 17, MUTED)
        self.box((124, 281, 644, 376), "#242740", EDGE, 24)
        self.image(icons[1], (143, 295, 209, 361))
        self.text(228, 314, "Chat", 17, MINT, bold=True)
        self.text(228, 345, "New message", 22, bold=True)

    def closeup(self, key, value):
        v = str(value).lower()
        name = f"{key}-{v}"
        if name not in atlas()[1]:
            name = {
                "rack_split": "profile-cockpit",
                "sparklines": "profile-cockpit",
                "power_button": "profile-cockpit",
                "battery_colors": "battery_colors-deck",
                "spark_style": "profile-cockpit",
                "net_spark": "profile-cockpit",
                "weather": "weather-false",
            }[key]
        bar = native(name)
        focus = {
            "workspaces": (112, 171),
            "meter_style": (110, 435),
            "meter_colors": (1017, 1364),
            "battery_colors": (1364, 1479),
            "battery_skin": (1364, 1480),
            "values": (1017, 1364),
            "spark_style": (1088, 1124),
            "net_spark": (1326, 1366),
            "sparklines": (1017, 1205),
            "viz": (881, 977),
            "island": (573, 1027),
            "power_button": (1553, 1597),
            "weather": (0, 277),
        }[key]
        self.header(OPTIONS[key]["label"], value_label(key, value))
        self.context(name, focus)
        self.box((42, 201, 726, 371), "#16182a")
        self.image(bar.crop((focus[0], 0, focus[1], 40)), (65, 223, 703, 348))
        if key in ("weather", "battery_colors") and value is None:
            self.text(
                384,
                397,
                "Using the shell’s weather setting" if key == "weather" else "Using the rack’s colors",
                16,
                MUTED,
                anchor="mm",
            )

    def layout(self, key, value):
        profile = value if key == "profile" else "hud" if value else "cockpit"
        self.header(OPTIONS[key]["label"], value_label(key, value))
        name = (
            f"profile-{value}" if key == "profile" else "rack_split-true" if value else "profile-cockpit"
        )
        self.context(name)
        bar = native(name)
        names = (
            LAYOUT[profile]
            if key == "profile"
            else (
                ("System meters", "Workspaces", "I/O meters")
                if value
                else ("Navigation", "Island", "Combined meters")
            )
        )
        for i, title in enumerate(names):
            x = 32 + i * 237
            self.box((x, 205, x + 228, 342), "#191d30")
            self.text(x + 14, 233, title, 16, bold=True)
            area = ((0, 350), (620, 980), (1250, 1600))[i]
            if key == "rack_split" and value and i == 0:
                area = (150, 445)
            self.image(bar.crop((area[0], 0, area[1], 40)), (x + 9, 256, x + 219, 326))
            self.d.line((x + 15, 360, x + 213, 360), fill=(SKY, VIOLET, MINT)[i], width=3)
            self.text(x + 112, 382, ("Start", "Center", "End")[i], 15, MUTED, anchor="mm")

    def widgets(self, key, value):
        lane = key.split("_")[-1]
        selected = [name for name in value if isinstance(name, str)]
        self.header(OPTIONS[key]["label"])
        self.context(focus={"start": (0, 490), "center": (555, 1045), "end": (1110, 1600)}[lane])
        n = len(selected)
        if not n:
            self.box((108, 213, 660, 337), "#171b2b")
            self.d.line((170, 275, 598, 275), fill=EDGE, width=2)
            self.text(384, 369, "No extra widgets in this lane", 17, MUTED, anchor="mm")
            return
        cols = min(n, 5)
        w = min(205, 676 / cols)
        for i, name in enumerate(selected):
            col = i % cols
            row = i // cols
            x = (768 - cols * w) / 2 + col * w
            y = 205 + row * 87 if n > 5 else 233
            self.box((x + 3, y, x + w - 3, y + 75), "#171b2b")
            if "extra_center-" + name in atlas()[1]:
                widget = native("extra_center-" + name).crop((675, 0, 925, 40))
                background = Image.new("RGB", widget.size, widget.getpixel((0, 20)))
                bounds = ImageChops.difference(widget, background).getbbox()
                if bounds:
                    widget = widget.crop(bounds)
                    self.image(widget, (x + 12, y + 10, x + w - 12, y + 40))
            self.text(x + w / 2, y + 56, value_label(key, name), 14, anchor="mm")

    def meters(self, key, value):
        order = (
            [meter for meter in value if meter in METERS]
            if key == "meters"
            else list(METERS)
            if key == "meter_color_overrides"
            else ["cpu", "gpu", "ram"]
        )
        self.header(OPTIONS[key]["label"], f"{value} LEDs" if key == "segments" else None)
        if not order:
            self.context()
            self.text(384, 295, "Rack empty", 22, MUTED, anchor="mm")
            return
        cols = 3 if len(order) > 3 else 1
        for i, meter in enumerate(order):
            label, level, readout = METERS[meter]
            x = 40 + (i % cols) * 230
            y = 98 + (i // cols) * 92
            width = 220 if cols > 1 else 688
            self.box((x, y, x + width, y + 76), "#191c2e")
            self.text(x + 13, y + 22, label, 16, bold=True)
            self.text(
                x + width - 14,
                y + 22,
                str(i + 1) if key == "meters" else readout,
                14,
                MUTED,
                anchor="rm",
            )
            self.led(
                x + 14,
                y + 43,
                width - 25,
                level,
                value.get(meter, "heat" if meter in ("temp", "gputemp", "watts") else "deck")
                if isinstance(value, dict)
                else "deck",
                value if key == "segments" else 8,
                14,
            )
        if key == "meters":
            self.text(41, 393, "Bar order  →", 15, MUTED)

    def timing(self, key, value):
        # Same sampled workload across candidates; time and samples share an axis.
        self.header(OPTIONS[key]["label"])
        if key == "island_hold_ms":
            self.context()
            self.box((42, 192, 726, 361), "#16192a")
            self.image(event_card("volume"), (162, 211, 606, 264))
            left, right = 80, 688
            t = value / 10000
            self.d.line((left, 302, right, 302), fill=EDGE, width=6)
            self.d.line((left, 302, left + (right - left) * t, 302), fill=VIOLET, width=9)
            self.text(left, 335, "Event", 15, MUTED)
            self.text(right, 335, f"Holds {number(value / 1000)} s", 17, anchor="rm")
            return
        self.box((32, 86, 736, 373), "#16192a")
        if key == "idle_seconds":
            span = 600
            self.text(54, 118, "Time without input", 17, bold=True)
            normal_until = value if value else span + 1
            for second in range(0, min(normal_until, span + 1), 2):
                x = 62 + second * 643 / span
                self.d.line((x, 230, x, 181), fill=MINT, width=1)
            for second in range(normal_until, span + 1, 15):
                x = 62 + second * 643 / span
                self.d.line((x, 230, x, 203), fill=VIOLET, width=2)
            self.text(62, 286, "Normal polling", 16, MINT)
            self.text(
                705,
                286,
                "Never slow down" if value == 0 else f"Slow polling after {value} s",
                16,
                VIOLET,
                anchor="rm",
            )
        else:
            span = 20
            interval = value / 1000 if key == "period_ms" else 2 * value
            self.text(
                54, 118, "CPU readings" if key == "period_ms" else "CPU readings in Chill", 17, bold=True
            )
            x0, x1, y0 = 62, 705, 265

            def sample(t):
                return (
                    0.42 + 0.19 * math.sin(t * 0.7) + 0.13 * math.cos(t * 1.6) + 0.08 * math.sin(t * 2.8)
                )

            points = [(x0 + (x1 - x0) * i / 160, y0 - 108 * sample(span * i / 160)) for i in range(161)]
            self.d.line(points, fill="#565977", width=2)
            prev = None
            t = 0
            while t <= span:
                x = x0 + (x1 - x0) * t / span
                y = y0 - 108 * sample(t)
                if prev:
                    self.d.line((prev[0], prev[1], x, prev[1], x, y), fill=MINT, width=3)
                self.d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=MINT)
                prev = (x, y)
                t += interval
            if prev:
                self.d.line((*prev, x1, prev[1]), fill=MINT, width=3)
            self.text(62, 291, f"One reading every {number(interval)} s", 17, MINT)
            if key == "chill_factor":
                self.text(705, 291, "Regular interval: 2 s", 15, MUTED, anchor="rm")
        self.d.line((62, 330, 705, 330), fill=EDGE, width=2)
        self.text(62, 350, "0 s", 14, MUTED)
        self.text(705, 350, f"{span} s", 14, MUTED, anchor="rm")

    def island_geometry(self, key, value):
        self.header(OPTIONS[key]["label"], f"{value} px" if value else "Follow bar")
        self.box((35, 90, 733, 367), "#252740")
        self.d.rectangle((37, 92, 731, 120), fill="#151727")
        if key == "island_width":
            w = value * 0.72
            h = 76
        else:
            w = 328
            h = max(18, (value or 34) - 4)
        l, r = 384 - w / 2, 384 + w / 2
        self.box((l, 93, r, 93 + h), "#121626", VIOLET, min(14, round(h / 2)))
        self.led(l + 15, 93 + h / 2 - 5, w - 26, 0.63, "deck", min(15, max(5, round(w / 22))), 10)
        if key == "island_width":
            line_y = 209
            self.d.line((l, line_y, r, line_y), fill=MINT, width=2)
            for x in (l, r):
                self.d.line((x, line_y - 6, x, line_y + 6), fill=MINT, width=2)
            self.text(384, 251, "Maximum island width", 17, MUTED, anchor="mm")
        else:
            self.d.line((r + 22, 93, r + 22, 93 + h), fill=MINT, width=2)
            for y in (93, 93 + h):
                self.d.line((r + 16, y, r + 28, y), fill=MINT, width=2)
            self.text(384, 268, "Island pill height", 17, MUTED, anchor="mm")
            self.text(384, 301, f"{round(h)} px at 1× scale", 19, anchor="mm")

    def events(self, value, phase=1):
        enabled = [x for x in value if x in EVENTS]
        event = enabled[-1] if enabled else None
        self.header("Island events", f"{len(enabled)} enabled")
        self.context()
        for i, (name, label) in enumerate(
            zip(
                EVENTS,
                ("Volume", "Light", "Track", "Charge", "Record", "Send", "Deck", "Timer", "Alerts"),
                strict=True,
            )
        ):
            x = 33 + 78 * i
            self.box(
                (x, 373, x + 73, 405),
                "#263d40" if name in enabled else "#171b2b",
                MINT if name in enabled else EDGE,
                6,
            )
            self.text(x + 36, 389, label, 14, INK if name in enabled else MUTED, anchor="mm")
        if not event:
            self.box((170, 216, 598, 274), "#151729")
            self.d.line((275, 245, 493, 245), fill=EDGE, width=3)
            self.text(384, 310, "No events open the island", 17, MUTED, anchor="mm")
            return
        card = event_card(EVENTS[event])
        w = min(620, card.width * 1.42) * phase
        if w > 0:
            self.image(card, (384 - w / 2, 196, 384 + w / 2, 319))
        self.text(384, 337, value_label("island_events", event), 19, anchor="mm")

    def panel(self, key, value):
        self.header(OPTIONS[key]["label"], value_label(key, value))
        source = native(
            "replace_panels-true"
            if key == "replace_panels" and value
            else "panels-house"
            if key == "panels" and value == "house"
            else "panels-keep"
        )
        self.image(source, (90, 73, 678, 399))
        if key == "replace_panels":
            self.text(
                384,
                412,
                "Volume widget opens Top Shelf" if value else "Volume widget opens Noctalia",
                14,
                MUTED,
                anchor="mm",
            )

    def route(self, key, value):
        if key == "accent_style":
            self.header(OPTIONS[key]["label"], value_label(key, value))
            self.box((100, 113, 668, 350), "#141727")
            self.text(130, 155, "Audio", 21, bold=True)
            self.text(131, 200, "Output volume", 17, MUTED)
            self.box((129, 231, 639, 297), "#24283f", None)
            self.led(151, 250, 335, 0.64, "deck" if value == "rainbow" else "accent", 12, 19)
            self.text(602, 260, "64%", 18, anchor="rm")
            for i in range(84):
                x = 130 + i * 6
                self.d.line(
                    (x, 297, x + 6, 297),
                    fill=RAINBOW[i * 8 // 84] if value == "rainbow" else SKY,
                    width=4,
                )
            return
        if key == "toasts":
            self.header("Notification position", value_label(key, value))
            self.context()
            x = 246 if value == "top_center" else 412
            self.box((x, 117, x + 295, 197), "#171b2b", VIOLET)
            self.text(x + 16, 142, "Mail", 15, MINT, bold=True)
            self.text(x + 16, 170, "Message received", 18)
            self.text(
                384,
                310,
                "Under the center of the bar"
                if value == "top_center"
                else "Shell position · top right in this example",
                17,
                MUTED,
                anchor="mm",
            )
            return
        if key == "pause_fullscreen":
            self.header(OPTIONS[key]["label"], value_label(key, value))
            self.box((55, 92, 713, 335), "#171d30")
            self.d.polygon(((73, 316), (270, 151), (402, 290), (533, 192), (696, 316)), fill="#334861")
            self.d.polygon(((315, 315), (533, 192), (697, 315)), fill="#465780")
            self.d.ellipse((493, 117, 535, 159), fill=GOLD)
            self.text(
                384,
                380,
                "Meters paused behind fullscreen content"
                if value
                else "Meters keep sampling in fullscreen",
                17,
                anchor="mm",
            )
            for i in range(26):
                x = 154 + i * 18
                self.d.line((x, 349, x, 349 if value else 349 - 7 - (i * 19) % 24), fill=MINT, width=3)
            return
        self.header(OPTIONS[key]["label"], value_label(key, value))
        if key == "peace":
            start, end = ("Session menu", "Peace Out" if value else "Shell action")
            icon, endicon = ("⏻", "☾" if value else "⏻")
        else:
            start, end = (
                "Charger",
                {"auto": "Shell settings", "boombox": "Boombox", "noctalia": "Noctalia"}[value],
            )
            icon, endicon = ("⚡", "♫")
        for x, label, glyph, color in ((60, start, icon, SKY), (449, end, endicon, VIOLET)):
            self.box((x, 130, x + 260, 312), "#191c2e", color)
            if glyph == "⏻":
                self.d.arc((x + 108, 169, x + 152, 213), -58, 238, fill=color, width=5)
                self.d.line((x + 130, 164, x + 130, 190), fill=color, width=5)
            else:
                self.text(x + 130, 193, glyph, 50, color, anchor="mm")
            self.text(x + 130, 267, label, 20, bold=True, anchor="mm")
        self.d.line((333, 219, 435, 219), fill=MINT, width=3)
        self.d.polygon(((435, 219), (423, 213), (423, 225)), fill=MINT)
        if key == "charger_sound" and value == "boombox":
            note = "Uses the selected Boombox pack when available"
        elif key == "charger_sound" and value == "auto":
            note = "Uses the shell’s current charger sound setting"
        elif key == "charger_sound":
            note = "Uses Noctalia’s power sounds"
        else:
            note = (
                "Power actions pass through Peace Out when available"
                if value
                else "The shell handles the chosen power action"
            )
        self.text(384, 360, note, 16, MUTED, anchor="mm")


def render(key, value, phase=1):
    option = OPTIONS[key]
    if value is None:
        value = list(EVENTS) if key == "island_events" else option.get("default")
    if option["type"] in ("number", "slider"):
        if type(value) not in (int, float) or not option["min"] <= value <= option["max"]:
            raise ValueError(f"Invalid numeric candidate for {key}")
        value = round(value)
    s = Scene()
    if key == "app_icon_style":
        s.app_icons(value)
    elif key in ("profile", "rack_split"):
        s.layout(key, value)
    elif key.startswith("extra_"):
        s.widgets(key, value)
    elif key in ("segments", "meters", "meter_color_overrides"):
        s.meters(key, value)
    elif key in ("period_ms", "chill_factor", "idle_seconds", "island_hold_ms"):
        s.timing(key, value)
    elif key in ("island_width", "bar_height"):
        s.island_geometry(key, value)
    elif key == "island_events":
        s.events(value, phase=phase)
    elif key in ("replace_panels", "panels"):
        s.panel(key, value)
    elif key in ("accent_style", "toasts", "pause_fullscreen", "charger_sound", "peace"):
        s.route(key, value)
    else:
        s.closeup(key, value)
    return s.im


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key", choices=OPTIONS)
    parser.add_argument("candidate", help="JSON candidate value")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    value = json.loads(args.candidate)
    render(args.key, value).save(args.output, format="PNG")


if __name__ == "__main__":
    main()
