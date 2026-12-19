"""Synthetic coding conversation used by the nested workspace test and review reel."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1280, 720
SCROLL = (274, 82, 1100, 555)
BLOCK_UP = (1097, 70, 1280, 320)
BLOCK_DOWN = (1097, 331, 1280, 720)
PROTECTED = [(0, 0, 248, HEIGHT), (0, 0, WIDTH, 56), SCROLL, (268, 557, 1100, 714)]
FONT = "/usr/share/fonts/TTF/DejaVuSans.ttf"


def text(draw, x, y, value, size=18, color="#d5dbe8"):
    try:
        font = ImageFont.truetype(FONT, size)
    except OSError:
        font = ImageFont.load_default(size)
    draw.text((x, y), value, font=font, fill=color)


def page(scroll=0, blocking=None, typing=False):
    image = Image.new("RGB", (WIDTH, HEIGHT), "#191e29")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 248, HEIGHT), fill="#222732")
    draw.rectangle((0, 0, WIDTH, 56), fill="#252b38")
    text(draw, 25, 16, "Workshop", 20)
    text(draw, 270, 17, "Field notes / Workbench", 20)
    text(draw, 24, 82, "WORKSPACES", 14, "#acb9d0")
    for i, title in enumerate(("Observatory", "Trail journal", "Notebook layout", "Night shift")):
        y = 121+i*47
        if i == 2:
            draw.rounded_rectangle((14, y-6, 230, y+30), 6, fill="#343f54")
        text(draw, 39, y, title, 17)
    text(draw, 24, 347, "RECENT", 14, "#acb9d0")
    for i, title in enumerate(("Morning pass", "Sketchbook", "Review notes")):
        text(draw, 40, 387+i*38, title, 17)
    # Clip the scrolling strip independently so a message can never enter a camp gutter.
    conversation = Image.new("RGB", (SCROLL[2]-SCROLL[0], SCROLL[3]-SCROLL[1]), "#191e29")
    chat = ImageDraw.Draw(conversation)
    messages = (
        ("You", ("Keep a list of constellations for the field guide.", "Give each one a short note.")),
        ("Workbench", ("I put the winter sky in its own section.", "The next draft includes a simple star map.",
                       "We can check the labels before printing.")),
        ("You", ("Make room for observations in the margins.", "Keep the page readable in low light.")),
        ("Workbench", ("The notes now have room to breathe.", "The dates and sky conditions fit on the same page.")),
        ("You", ("Let's try the small notebook next.",)),
    )
    for i, (who, lines) in enumerate(messages):
        y = i*138-scroll
        chat.rounded_rectangle((6 if i % 2 else 79, y, 807, y+117), 9,
                               fill="#293648" if i % 2 else "#2d3544")
        x = 27 if i % 2 else 103
        text(chat, x, y+10, who, 16, "#a8c6ef")
        for j, line in enumerate(lines):
            text(chat, x, y+38+j*23, line, 17)
    image.paste(conversation, SCROLL[:2])
    draw.rounded_rectangle((276, 576, 1093, 695), 12, fill="#263043", outline="#566582", width=2)
    text(draw, 296, 595, "Have another look at the map" if typing else "Write a reply", 18, "#b7c7de")
    if typing:
        draw.line((564, 596, 564, 620), fill="#e4eefc", width=2)
    draw.rounded_rectangle((1019, 645, 1075, 676), 9, fill="#4f729e")
    text(draw, 1029, 649, "Send", 15, "#fbfbff")
    if blocking:
        x, y, tail, bottom = blocking
        draw.rectangle((x, y, tail, bottom), fill="#34405c")
        text(draw, x+14, y+13, "Outline", 18)
        for i in range(5):
            yy = y+58+i*33
            draw.rounded_rectangle((x+13, yy, tail-12, yy+24), 4, fill="#4d5e7a")
            text(draw, x+23, yy+3, ("Sections", "Star chart", "Notes", "Appendix", "Export")[i], 14)
    return image
