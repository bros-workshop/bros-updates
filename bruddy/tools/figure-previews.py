"""Render the desktop worker's actual appearance choices into Studio tiles."""
import math
from pathlib import Path
import sys

from PIL import Image


# Studio requests a fresh value on every drag. Keep shader compilation out of
# the interactive path and sample the exact renderer output for each integer.
def build_preview(value, output):
    path = Path(__file__).resolve().parents[1] / "customize/previews/build.png"
    with Image.open(path) as atlas:
        w, h = atlas.width // 11, atlas.height // 10
        x, y = value % 11 * w, value // 11 * h
        atlas.crop((x, y, x+w, y+h)).save(output)


if __name__ == "__main__" and sys.argv[1:2] == ["--build"]:
    build_preview(int(sys.argv[2]), sys.argv[3])
    sys.exit(0)

import cairo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import actor
from figure import Renderer
from figure.heads import DECK_HEADS, MATERIALS
from moves import pose


def uri(surface):
    import base64
    import io
    png = io.BytesIO()
    surface.write_to_png(png)
    return "data:image/png;base64," + base64.b64encode(png.getvalue()).decode()


def speech_sample(cfg, samples, deck):
    """Render the actual arrival once, without requesting a speech event."""
    import bubble
    from bruddy_settings import DESKTOP_PET
    from speech import arrival, DEFAULT_DELIVERY, LEVELS
    level = cfg.get("talk", "quippy")
    text = samples.get(level)
    if not text:
        return {}
    style = cfg.get("style", bubble.STYLES[0])
    name = DESKTOP_PET if cfg.get("name", True) else None
    p = bubble.plan(text, name, style=style, max_width=bubble.DESKTOP_WIDTH)
    if not p:
        return {}
    pad = bubble.CANVAS_PAD
    y = pad + (p.tab[1]//2+1 if p.tab else 0)
    w, h = p.width+2*pad, y+p.height+pad
    if cfg.get("beside"):
        w += p.tail
        position = bubble.Placement("right", (0, 0, w, h), ((pad+p.tail, y),), (0, h*.55))
    else:
        h += p.tail
        position = bubble.Placement("above", (0, 0, w, h), ((pad, y),), (w/2, h))
    reduced = cfg.get("calm", False)
    timeline = arrival(text, DEFAULT_DELIVERY[LEVELS[level]], reduced)
    frames = [uri(bubble.entry(position, [p], 0, at, n, 2, name, deck.get("palette"), reduced))
              for at, n in timeline]
    return dict(frames=frames, times=[round(at*1000) for at, _ in timeline], w=w, h=h, text=text)


def speech_lines():
    from speech import Bank
    # Existing, authored single-page samples. No live event or quota is used.
    try:
        bank = {row.name: row.bubbles[0] for row in Bank.find().rows if not row.opt_in}
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        bank = {}
    return {level: bank.get(key, "") for level, key in (
        ("chatty", "daypart/13"), ("quippy", "daypart/14"), ("stoic", "kindness/09"))}


def speech_tiles(folder):
    """Static fallbacks for the option grid. The open page uses the active Deck."""
    import base64
    import io
    import bubble
    lines = speech_lines()
    items = [(style, "quippy", style, True) for style in bubble.STYLES]
    items.append(("without-name", "quippy", bubble.STYLES[0], False))
    items.extend(("talk-"+level, level, bubble.STYLES[0], True) for level in lines)
    for filename, level, style, show_name in items:
        cfg = dict(talk=level, style=style, name=show_name, calm=True, beside=True)
        image = speech_sample(cfg, lines, {})["frames"][0]
        png = base64.b64decode(image.split(",", 1)[1])
        tile = Image.open(io.BytesIO(png))
        tile.thumbnail((320, 180), Image.Resampling.LANCZOS)
        tile.save(folder / (filename + ".png"), optimize=True)


def studio():
    """One renderer for the open page. Each request is a complete appearance."""
    import json
    import os
    from bruddy_settings import paths, read
    from figure import costume
    from figure.heads import resolve
    samples = speech_lines()
    previous = None
    renderer = Renderer()
    try:
        for line in sys.stdin:
            cfg = json.loads(line)
            deck = read(Path(os.getenv("HYPRBRO_DECK", paths()[1]/"deck.json")))
            if not deck or deck.get("name") != cfg.get("deck"):
                key = cfg.get("deck")
                deck = {"name": key, "palette": actor.heads.palette(key if key in DECK_HEADS else "golden-era")}
            speech_key = [cfg.get(k) for k in ("talk", "style", "name", "calm", "deck", "beside")]
            if speech_key != previous:
                print(json.dumps(speech_sample(cfg, samples, deck)), flush=True)
                previous = speech_key
            look = (cfg["body"], resolve(cfg["head"], deck), cfg["more_skater"] in (True, "on"), cfg["build"],
                    False, costume.resolve(cfg.get("costume", "match"), deck), cfg.get("hat") in (True, "on"))
            surface = actor.render(deck, 96, pose("neutral"), density=2, renderer=renderer,
                                   sample=("idle", .23, 0), look=look)
            if renderer.failed:
                print("unavailable", flush=True)
                return
            print(uri(surface), flush=True)
    finally:
        renderer.close()


def pair(renderer, value):
    """Show both bodies so the cached preview stays accurate across body changes."""
    image = cairo.ImageSurface(cairo.FORMAT_ARGB32, 640, 360)
    ctx = cairo.Context(image)
    ctx.set_source_rgb(.09, .085, .17)
    ctx.paint()
    ctx.scale(2, 2)
    for x, body in ((86, "house"), (234, "skater")):
        tile = actor.render({}, 96, pose("neutral"), density=2, renderer=renderer,
                            sample=("idle", .23, 0), look=(body, "fire", False, value))
        if renderer.failed:
            raise RuntimeError("The build preview requires graphics support.")
        tile.set_device_scale(2, 2)
        ctx.set_source_surface(tile, x-72, 0)
        ctx.paint()
        ctx.set_source_rgb(.92, .92, 1)
        ctx.set_font_size(13)
        label = body.title()
        ctx.move_to(x - ctx.text_extents(label).x_advance/2, 156)
        ctx.show_text(label)
    return Image.frombytes("RGB", (640, 360), image.get_data(), "raw", "BGRX")


def build_tiles(renderer, folder):
    atlas = Image.new("RGB", (384*11, 216*10))
    for value in range(101):
        tile = pair(renderer, value).resize((384, 216), Image.Resampling.LANCZOS)
        atlas.paste(tile, (value % 11 * 384, value // 11 * 216))
    atlas.save(folder / "build.png", optimize=True)


def main(folder, heads_only=False):
    renderer = Renderer()
    labels = [*MATERIALS, "match"]
    if not heads_only:
        build_tiles(renderer, folder)
        labels += ["house", "skater", "more-skater"]
    matching = list(DECK_HEADS.values())
    for label in labels:
        body = "skater" if label in ("skater", "more-skater") else "house"
        head = label if label in MATERIALS else "fire"
        frames = []
        for i in range(len(matching) if label == "match" else 40):
            if label == "match":
                head = matching[i]
            # Open on the brief split so Zalgo is identifiable in a still tile.
            t = (i/10 + (1.85 if head == "zalgo" else 0)) % 4
            surface = actor.render({}, 96, pose("neutral"), density=2, renderer=renderer,
                                   sample=("idle", t, 0), look=(body, head, label == "more-skater"))
            if renderer.failed:
                raise RuntimeError("A working offscreen renderer is required to produce the tiles")
            tile = Image.new("RGB", (384, 288), "#17162b")
            image = Image.frombytes("RGBA", (288, 272), surface.get_data(), "raw", "BGRa")
            tile.paste(image, (48, -6), image)
            frames.append(tile.resize((216, 162), Image.Resampling.LANCZOS))
        still = frames[0]
        if label == "match":
            # A single Deck would look like a duplicate choice before hover.
            still = Image.new("RGB", (216, 162), "#17162b")
            columns = math.ceil(math.sqrt(len(frames)))
            rows = math.ceil(len(frames)/columns)
            w = 216//columns
            h = w*3//4
            for j, tile in enumerate(frames):
                row, col = divmod(j, columns)
                short = columns-min(columns, len(frames)-row*columns)      # the last row sits in the middle
                still.paste(tile.resize((w, h), Image.Resampling.LANCZOS), (w*col+w*short//2, (162-rows*h)//2+h*row))
        still.save(folder / (label + ".png"))
        frames[0].save(folder / (label + ".gif"), save_all=True, append_images=frames[1:],
                       loop=0, duration=800 if label == "match" else 100)


def costumes(folder):
    """The stage's own costume act, from close by. The house head keeps the cloth the only difference."""
    import stage
    from figure.costume import COSTUMES, DECK_COSTUMES
    show, tall, size, fps = stage.Stage(), 190, (216, 162), 8

    def start(choice, head="fire", deck=None):
        show.begin(dict(cfg=dict(body="house", head=head, height=tall, costume=choice), act="costume", density=2,
                        desk=[4000, 1200], rail=[500, 3500, 900], shelf=[0, 0, 0], home=2000, deck=deck))

    def shot(t, eye=2000):
        """One picture and where he stands in it."""
        moment = show.play(t)
        if "travel" in moment.extra:
            show.renderer.moving = (*moment.point, t, moment.extra["travel"])
        image = actor.render(show.deck, tall, moment.body, 2, facing=moment.facing, renderer=show.renderer,
                             sample=moment.sample, look=show.look)
        if show.renderer.failed:
            raise RuntimeError("A working offscreen renderer is required to produce the tiles")
        w, h = image.get_width(), image.get_height()
        x, y, _, _ = stage.terrain.box(moment.point, w//2, h//2, None)
        return Image.frombytes("RGBA", (w, h), bytes(image.get_data()), "raw", "BGRa"), (x-eye, y-900)

    def paint(tile, image, at, center, low=12):
        tile.alpha_composite(image, (round(2*(center+at[0])), round(2*(size[1]+low+at[1]))))

    def tile():
        return Image.new("RGBA", (2*size[0], 2*size[1]), "#17162b")

    def finish(image):
        return image.convert("RGB").resize(size, Image.Resampling.LANCZOS)

    for choice in (*COSTUMES, "none"):
        start(choice)
        frames = []
        a, b = show.spread(.3)
        if choice != "none":
            show.play = show.hops(a, b, .7, 1)
        for i in range(round((stage.wander.Trip(a, b, tall, "line_hop").cross+.7)*2*fps) if choice != "none" else 1):
            frame = tile()
            paint(frame, *shot(i/fps, a.x if choice != "none" else 2000), size[0]/2)
            frames.append(finish(frame))
        frames[0].save(folder/f"costume-{choice}.png", optimize=True)
        frames[0].save(folder/f"costume-{choice}.gif", save_all=True, append_images=frames[1:], loop=0,
                       duration=round(1000/fps))
    # Three Decks side by side, each in its own head.
    tall = 118
    together, turns = tile(), []
    for i, (deck, choice) in enumerate(DECK_COSTUMES.items()):
        start(choice, DECK_HEADS[deck], deck)
        image, at = shot(0, show.play(0).point[0])
        paint(together, image, at, size[0]*(i+.5)/3, -8)
        alone = tile()
        paint(alone, image, at, size[0]/2, -8)
        turns.append(finish(alone))
    finish(together).save(folder/"costume-match.png", optimize=True)
    turns[0].save(folder/"costume-match.gif", save_all=True, append_images=turns[1:], loop=0, duration=1200)
    show.renderer.close()


def hat(folder):
    """One trick, start to finish, and the end of it as the still picture."""
    from figure import beats
    renderer, size, tall, fps = Renderer(), (216, 162), 112, 7
    options = dict(facing=1, variant=1, seed=4, turn=2, deck="fire", hat=True)
    length, frames = beats.act("magic_trick", options).length, []
    for i in range(int(length*fps)):
        body = dict(pose("neutral"), _beat=("magic_trick", i/fps, options))
        image = actor.render({}, tall, body, 2, renderer=renderer, sample=("mapped", .65, 0),
                             look=("house", "fire", False, 50, False, None, True))
        if renderer.failed:
            raise RuntimeError("A working offscreen renderer is required to produce the tiles")
        w, h = image.get_width(), image.get_height()
        frame = Image.new("RGBA", (2*size[0], 2*size[1]), "#17162b")
        frame.alpha_composite(Image.frombytes("RGBA", (w, h), bytes(image.get_data()), "raw", "BGRa"),
                              (size[0]-w//2, 2*size[1]-h-4))
        frames.append(frame.convert("RGB").resize(size, Image.Resampling.LANCZOS))
    frames[-round(.9*fps)].save(folder/"hat.png", optimize=True)
    frames = [frame.quantize(64, dither=Image.Dither.NONE) for frame in frames]
    frames[0].save(folder/"hat.gif", save_all=True, append_images=frames[1:], loop=0, duration=round(1000/fps))
    renderer.close()


def home(folder):
    """The still figures on Studio's home page, with and without the hat. Rows are the bodies and columns the heads."""
    renderer = Renderer()
    for name, worn in (("figures", False), ("figures-hat", True)):
        sheet = Image.new("RGBA", (144*len(MATERIALS), 136*3))
        for column, head in enumerate(MATERIALS):
            for row, (body, more) in enumerate((("house", False), ("skater", False), ("skater", True))):
                image = actor.render({}, 96, pose("neutral"), density=2, renderer=renderer, sample=("idle", .23, 0),
                                     look=(body, head, more, 50, False, None, worn))
                if renderer.failed:
                    raise RuntimeError("A working offscreen renderer is required to produce the figures")
                cell = Image.frombytes("RGBa", (288, 272), bytes(image.get_data()), "raw", "BGRa")
                sheet.paste(cell.resize((144, 136), Image.Resampling.LANCZOS).convert("RGBA"), (144*column, 136*row))
        sheet.save(folder/(name + ".png"), optimize=True)
    renderer.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--studio"]:
        studio()
    elif sys.argv[1:2] == ["--speech"]:
        speech_tiles(Path(sys.argv[2]))
    elif sys.argv[1:2] == ["--costumes"]:
        costumes(Path(sys.argv[2]))
    elif sys.argv[1:2] == ["--hat"]:
        hat(Path(sys.argv[2]))
    elif sys.argv[1:2] == ["--home"]:
        home(Path(sys.argv[2]))
    else:
        main(Path(sys.argv[1]), "--heads" in sys.argv)
