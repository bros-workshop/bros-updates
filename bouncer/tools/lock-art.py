"""Make the two full-screen textures used by Hyprland's lock fallback."""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path.cwd() / "dropin/lib"))
from dropin_common import DEFAULT_PALETTE
from brandart import keyframe_full

def font(size, bold=False):
    face = ImageFont.truetype("/usr/share/fonts/inter/InterVariable.ttf", size)
    face.set_variation_by_name("Bold" if bold else "Regular")
    return face

def panel(x, y, w, h, cut):
    return [(x+cut,y), (x+w-cut,y), (x+w,y+cut), (x+w,y+h-cut),
            (x+w-cut,y+h), (x+cut,y+h), (x,y+h-cut), (x,y+cut)]

def draw_screen(out, missing):
    # The compositor scales one texture to the whole output. Center the design
    # between 16:10 and 16:9, with the compositor's tty label clear at top left.
    w, h = 2560, 1518
    cx, cy = w//2, h//2
    canvas = Image.new("RGB", (w,h), DEFAULT_PALETTE["bg"])
    ring = Image.fromarray(np.rint(keyframe_full(h, h, DEFAULT_PALETTE)*255).clip(0,255).astype("uint8"))
    canvas.paste(ring, (cx-h//2, -244 if missing else -150))
    d = ImageDraw.Draw(canvas)
    def text(x,y,s,n,bold=False,color="#f3f6ff"):
        d.text((cx+x, cy+y),s,font=font(n,bold),anchor="mm",fill=color)
    if missing:
        text(0,36,"Your screen is still locked.",64,True)
        text(0,126,"Your apps are still open. BrOS is bringing the lock screen back.",39,False,"#b9c4d9")
        text(0,248,"Nothing after a few seconds?",32,False,"#b9c4d9")
        y = 358
        edge = panel(cx-391, cy+y-65, 782, 130, 24)
        mask = Image.new("L", canvas.size)
        ImageDraw.Draw(mask).polygon(edge, outline=255, width=5)
        canvas.paste("#00eaff", mask=mask.filter(ImageFilter.GaussianBlur(9)))
        d.polygon(edge, fill="#161a22", outline="#86faff", width=3)
        for x, key, width in ((-294,"Ctrl",108),(-131,"Alt",94),(15,"L",70)):
            d.polygon(panel(cx+x-width//2,cy+y-34,width,68,12),fill="#58e4e4")
            text(x,y-1,key,34,True,"#0b171d")
        for x in (-209,-52):
            text(x,y-2,"+",35,True,"#b9c4d9")
        text(190,y-1,"Try again",43,True)
        d.line([(cx+328,cy+y-15),(cx+343,cy+y),(cx+328,cy+y+15)],fill="#58e4e4",width=5,joint="curve")
    else:
        text(0,130,"This screen is locked.",64,True)
        text(0,227,"Enter your password on the other display.",39,False,"#b9c4d9")
    name = "lockdead" if missing else "lockdead2"
    canvas.save(out / (name + ".png"), optimize=True)
    for size in [(1920,1200),(2560,1440)]:
        preview = canvas.resize(size,Image.Resampling.LANCZOS)
        if missing:
            ImageDraw.Draw(preview).text((0,0),"Running on tty 1",fill="#a4a5a6",font=font(20))
        path = out / f"{name}-{size[0]}x{size[1]}"
        preview.save(path.with_suffix(".png"))
        preview.thumbnail((1000,1000))
        preview.save(path.with_suffix(".jpg"),quality=89)

if __name__ == "__main__":
    for missing in (True,False):
        draw_screen(Path(sys.argv[1]),missing)
