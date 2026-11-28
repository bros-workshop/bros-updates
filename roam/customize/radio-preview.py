"""Render Roam's signal gate and attempt cooldown for Studio's numeric drafts."""
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from preferences import DEFAULT

CYAN = "#48eaff"
VIOLET = "#a88aff"
MUTED = "#b7cbe0"


def render(key, candidate, output):
    image = Image.new("RGB", (960, 480), "#0d1528")
    draw = ImageDraw.Draw(image)
    regular = ImageFont.truetype("DejaVuSans.ttf", 27)
    title = ImageFont.truetype("DejaVuSans-Bold.ttf", 36)

    def label(x, y, text, color=MUTED, font=regular, anchor="lm"):
        draw.text((x, y), text, fill=color, font=font, anchor=anchor)

    if key == "margin":
        label(480, 61, "Signal needed to consider a handoff", "#eaf5ff", title, "mm")
        # Use the same connected-radio signal for every candidate, including
        # margins that would require more than 100% on that radio.
        connected = 42
        label(225, 119, f"Example connected radio · {connected}%")
        for y, name, margin, color in [(201, "Default", DEFAULT[key], VIOLET),
                                       (329, "Candidate", candidate, CYAN)]:
            required = connected + margin
            end = 225 + min(required, 100) * 6.65
            label(35, y, name, color)
            draw.rectangle((225, y-10, 890, y+10), fill="#293c59")
            draw.rectangle((225, y-10, 225 + connected*6.65, y+10), fill="#6a8aaa")
            draw.rectangle((225 + connected*6.65, y-10, end, y+10), fill=color)
            label(end, y+43, f"{required:g}% needed" if required <= 100 else
                  f"{required:g}% · out of range", color, anchor="rm")
        label(480, 434, "Signal gate for compatible radios", anchor="mm")
    else:
        label(480, 61, "When another handoff can be attempted", "#eaf5ff", title, "mm")
        label(225, 119, "Previous attempt")
        scale = max(DEFAULT[key], candidate)
        for y, name, seconds, color in [(201, "Default", DEFAULT[key], VIOLET),
                                        (329, "Candidate", candidate, CYAN)]:
            label(35, y, name, color)
            end = 225 + round(665 * seconds / scale)
            draw.line((225, y, 890, y), fill="#293c59", width=3)
            draw.line((225, y, end, y), fill=color, width=5)
            draw.ellipse((219, y-6, 231, y+6), fill=MUTED)
            draw.polygon([(end, y-13), (end+14, y), (end, y+13)], fill=color)
            label(end, y+40, f"{seconds:g} s", color,
                  anchor="mm" if end < 840 else "rm")
        label(480, 434, "The wait applies even if the previous attempt failed", anchor="mm")
    image.save(output)


if __name__ == "__main__":
    render(sys.argv[1], float(sys.argv[2]), sys.argv[3])
