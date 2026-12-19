"""Shared private desktop for Little Bro. See desktop-scene.sh. All app data is synthetic."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bruddy/src"))
HOUSE = ROOT / "qoopa/assets/house-stock.jpg"
DECK = json.loads((ROOT / "longboard/decks/golden-era/deck.json").read_text())
BAR = 36
WIDTH, HEIGHT = 1280, 720


def text(d, x, y, line, size=14, color="#ebecff", bold=False):
    face = "DejaVuSans-Bold" if bold else "DejaVuSans"
    font = ImageFont.truetype("/usr/share/fonts/TTF/" + face + ".ttf", size)
    d.text((x, y), line, fill=color, font=font, anchor="lm")


def shelf():
    im = ImageOps.fit(Image.open(HOUSE).convert("RGB"), (WIDTH, HEIGHT))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, WIDTH, BAR-1), "#111422")
    for i, color in enumerate(DECK["palette"]["rainbow"]):
        d.rounded_rectangle((17+i*4, 13-i%3*2, 19+i*4, 24-i%3*2), 1, color)
    for i in range(4):
        x = 66+i*28
        if not i:
            d.rounded_rectangle((x-7, 7, x+14, 28), 7, "#36365c")
        text(d, x, 18, str(i+1), 12, "#bfc7ee", True)
    text(d, 570, 18, "Wed, Dec 16    4:28 PM", 13, bold=True)
    text(d, 1032, 18, "Wi-Fi     62%     ▰▰▰▰▱    84%", 13)
    return im


def browser(w, h):
    im = Image.new("RGB", (w, h), "#fcfbf8")
    d = ImageDraw.Draw(im)
    ink = "#232637"
    d.rectangle((0, 0, w, 52), "#e6e7ec")
    text(d, 19, 25, "‹    ›    ↻", 19, ink)
    d.rounded_rectangle((106, 10, w-59, 42), 14, "white")
    text(d, 125, 26, "fieldnotes.example   /   routes   /   west-ridge", 13, "#535868")
    text(d, w-39, 25, "•••", 12, ink)
    x = max(34, (w-820)//2)
    text(d, x, 86, "FIELD NOTES", 16, ink, True)
    text(d, w-x-202, 86, "Routes      Stories      About", 14, "#49586b")
    d.line((x, 110, w-x, 110), "#dbdce4")
    text(d, x, 142, "TRAIL JOURNAL    /    DECEMBER", 11, "#306f6c", True)
    text(d, x, 182, "The long way home", 33, ink, True)
    text(d, x, 218, "An evening on the west ridge, just above the last bend in the river.", 14, ink)
    im.paste(ImageOps.fit(Image.open(HOUSE), (w-2*x, 194), centering=(.5, .76)), (x, 248))
    text(d, x, 470, "West Ridge     •     4.6 miles     •     720 ft of climbing", 13, "#66667c")
    text(d, x, 517, "From the footbridge", 19, ink, True)
    text(d, x, 549, "The short route cuts through the orchard. For the view, stay by the", 14, ink)
    text(d, x, 572, "river until the old road turns uphill. Bring a light for the way back.", 14, ink)
    return im


def chat(w, h):
    im = Image.new("RGB", (w, h), "#191c29")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w, 53), "#222632")
    text(d, 24, 26, "#   weekend-plans", 17, bold=True)
    text(d, w-136, 26, "3 members", 13, "#aab4c9")
    for i, (person, msg) in enumerate((
        ("Jo", "Anyone up for a walk on Saturday?"),
        ("Sam", "The ridge trail? Count me in."),
        ("Jo", "I put the map in the shared folder."),
        ("Lee", "How late are we staying out?"),
        ("Sam", "Sunset is at five. Let's take the river path back."),
        ("Lee", "Perfect. I'll bring a thermos."))):
        y = 89+i*73
        color = ("#89dfd6", "#edb488", "#a997ff")[i%3]
        d.ellipse((24, y-9, 56, y+23), color)
        text(d, 35, y+7, person[0], 14, "#23243a", True)
        text(d, 72, y, person, 14, color, True)
        text(d, 130, y, f"4:{12+i*2:02d} PM", 11, "#949cad")
        text(d, 72, y+23, msg)
    d.rounded_rectangle((24, h-78, w-245, h-28), 13, "#2b3041")
    text(d, 44, h-53, "+     Message #weekend-plans", 14, "#aab4c9")
    return im


def files(w, h):
    im = Image.new("RGB", (w, h), "#1b2030")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w, 48), "#2b3044")
    text(d, 19, 24, "‹    ›    ↑       Home   /   Pictures", 15, bold=True)
    text(d, w-86, 24, "−    □    ×", 14)
    d.rectangle((0, 49, 148, h), "#23283a")
    for i, name in enumerate(("Home", "Desktop", "Downloads", "Documents", "Pictures", "Music")):
        if i == 4:
            d.rounded_rectangle((9, 62+i*38, 138, 94+i*38), 6, "#464369")
        text(d, 24, 78+i*38, name, 13)
    for i, name in enumerate(("Camera", "Screenshots", "Trips", "Ridge", "Riverside", "Evening")):
        x, y = 185+i%3*155, 83+i//3*134
        if i < 3:
            d.rounded_rectangle((x+20, y+5, x+55, y+31), 6, "#6271bf")
            d.rounded_rectangle((x+20, y+15, x+93, y+66), 6, "#879bfe")
        else:
            im.paste(ImageOps.fit(Image.open(HOUSE), (112, 69), centering=(.5, (i-3)*.5)), (x, y))
        text(d, x+16, y+89, name, 13)
    return im


class Desktop:
    """Use real Wayland clients. Read their arranged rectangles back from Sway."""
    def __init__(self):
        self.build = Path(os.environ["SCENE_BUILD"])
        self.sway = next(Path(os.environ["HYPRBRO_TEST_SANDBOX"]).glob("sway.*/usr"))
        self.children = []

    def ipc(self, command, query=False):
        env = dict(os.environ, LD_LIBRARY_PATH=str(self.sway / "lib"))
        cmd = [self.sway / "bin/swaymsg", "-r", "-s", os.environ["SWAYSOCK"]]
        result = subprocess.check_output(cmd + (["-t", command] if query else [command]), env=env, timeout=4)
        return json.loads(result)

    def launch(self, *args):
        child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.children.append(child)
        return child

    def __enter__(self):
        style = DECK["window"]
        seam, border = 2*style["gaps_in"], style["border"]
        outer = style["gaps_out"] - seam
        self.ipc(f"output HEADLESS-1 mode {WIDTH}x{HEIGHT} scale 1")
        self.ipc(f"default_border pixel {border}; default_floating_border pixel {border}")
        self.ipc(f"gaps inner current set {seam}; gaps outer current set {outer}; gaps top current set {outer+BAR}")
        self.ipc("client.focused #38d9de #38d9de #ffffff #38d9de #38d9de")
        self.ipc("client.unfocused #798bb2 #798bb2 #ffffff #798bb2 #798bb2")
        self.ipc("seat seat0 cursor set 18 18")
        info = self.ipc("get_outputs", True)[0]
        assert (info["rect"]["width"], info["rect"]["height"], info["scale"]) == (WIDTH, HEIGHT, 1), info
        shelf().save(self.build / "shelf.png")
        bg = self.launch(self.build / "fixture", "HEADLESS-1", self.build, "0", "0",
                         str(WIDTH), str(HEIGHT), "120", "120000")
        bg.stdin.write(b"shelf\n")
        bg.stdin.flush()
        return self

    def windows(self):
        def descend(node):
            if node.get("app_id") and node.get("visible", True):
                rect = node["rect"]
                yield node["name"], tuple(rect[k] for k in ("x", "y", "width", "height"))
            for child in node["nodes"] + node["floating_nodes"]:
                yield from descend(child)
        return dict(descend(self.ipc("get_tree", True)))

    def open(self, title):
        draw = {"Browser": browser, "Chat": chat, "Files": files}[title]
        folder = self.build / title
        folder.mkdir(exist_ok=True)
        for i, width in enumerate((1260, 625)):
            page = draw(658, 362) if title == "Files" else draw(width, 664)
            page.save(folder / f"page-{i}.png")
        child = self.launch(self.build / "workspace-client", folder, title, "--scene")
        for _ in range(60):
            if child.poll() is not None:
                raise RuntimeError(f"{title} exited with {child.returncode}")
            if title in self.windows():
                if title == "Files":
                    self.ipc('[title="^Files$"] floating enable, resize set 662 366, move position 295 209')
                time.sleep(.18)
                return self.windows()
            time.sleep(.05)
        raise RuntimeError(f"{title} failed to map")

    def __exit__(self, *_):
        for child in reversed(self.children):
            child.terminate()
            child.wait(timeout=3)


if __name__ == "__main__":
    with Desktop() as scene:
        for title in ("Browser", "Chat", "Files"):
            print(title, scene.open(title), flush=True)
            subprocess.run(["grim", str(Path(sys.argv[1]) / (title + ".png"))], check=True)
