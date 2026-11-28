"""Render a candidate touchpad gesture without contacting a compositor."""
import sys

from PIL import Image, ImageDraw, ImageFont

key, raw, output = sys.argv[1:]
value = float(raw)
image = Image.new("RGB", (576, 240), "#141722")
draw = ImageDraw.Draw(image)
font = ImageFont.load_default(size=20)
draw.rounded_rectangle((30, 18, 546, 169), 18, fill="#242938", outline="#63718e", width=2)
if key == "hold_fingers" and value.is_integer() and 0 <= value <= 5:
    count = int(value)
    for index in range(count):
        x = 288 + (index - (count-1)/2)*62
        y = 70 + abs(index - (count-1)/2)*7
        draw.rounded_rectangle((x-15, y-20, x+15, y+32), 15, fill="#81d6d2")
    label = f"{count}-finger hold" if count else "Hold gesture disabled"
elif key == "swipe_distance" and 0 <= value <= 5000:
    label = "Uses Hyprland’s workspace swipe distance"
    if value:
        end = 58 + 460*value/5000
        draw.line((58, 92, end, 92), fill="#81d6d2", width=5)
        draw.ellipse((end-5, 87, end+5, 97), fill="#fff")
        draw.text((58, 122), "0", font=font, fill="#c2ccdd")
        draw.text((518, 122), "5,000", anchor="ra", font=font, fill="#c2ccdd")
        label = f"{value:g} touchpad units per face"
else:
    raise SystemExit("unsupported gesture candidate")
draw.text((288, 190), label, anchor="ma", font=font, fill="#f4f5fa")
image.save(output, format="PNG")
