"""Capture Studio decisions using the host rig's production renderer.

The shipped captures use source 18d9e6b136b61f6d1af89a6ff42d9f1d0227aad2.
Build its offscreen harness in a disposable checkout. Set its FrameInput
palette to the host's four sRGB stops (#ffb36b #ff71ce #b967ff #01cdfe)
before compiling the harness. The renderer source and shader inputs stay intact.
"""
import argparse
from burn_sample import BUNDLED, waveform
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "assets"
SIZE = (576, 324)
CROP = (245, 155, 1685, 965)
OPEN = {"Stardust": .47, "Liquid": .46, "Portal": .45, "Glitch": .45}
CLOSE = {"Burn": .45, "Scatter": .46, "Glitch Out": .46}
DURATION = {"stardust": .9, "liquid": 1.0, "portal": .85, "glitch": .5,
            "burn": 1.8, "scatter": 1.1, "glitch-out": .55}


def label(draw, position, text, size=19):
    draw.text(position, text, fill="#f0f2fb", font=ImageFont.truetype("DejaVuSans.ttf", size))


def panel(title, samples):
    image = Image.new("RGB", SIZE, "#1b202c")
    draw = ImageDraw.Draw(image)
    label(draw, (20, 12), title, 25)
    width = (536 - 12 * (len(samples) - 1)) // len(samples)
    for n, (caption, source) in enumerate(samples):
        x = 20 + n * (width + 12)
        thumb = ImageOps.fit(source, (width, min(242, round(width * 9 / 16))))
        image.paste(thumb, (x, 74))
        label(draw, (x, 83 + thumb.height), caption, 16)
    return image


class Capture:
    def __init__(self, harness, work):
        self.harness = harness.resolve()
        self.work = work
        self.bg = Image.open(ASSETS / "bg.png").convert("RGBA")
        (work / "bg").write_bytes(self.bg.tobytes())
        self.windows = {}
        for name in ("terminal", "web", "document"):
            image = Image.open(ASSETS / f"window-{name}.png").convert("RGBA")
            (work / name).write_bytes(image.tobytes())
            self.windows[name] = image

    def frames(self, effect, *flags, fixture="terminal", fullscreen=False):
        window = self.windows[fixture]
        path = self.work / fixture
        box = "410,300,1100,660"
        if fullscreen:
            window = window.resize(self.bg.size, Image.Resampling.LANCZOS)
            path = self.work / "fullscreen"
            path.write_bytes(window.tobytes())
            box = "0,0,1920,1080"
        for stale in self.work.glob("frame_*.rgba"):
            stale.unlink()
        subprocess.run(
            [self.harness, "--out", self.work, "--window", path,
             "--wsize", f"{window.width}x{window.height}", "--bg", self.work / "bg",
             "--fb", "1920x1080", "--box", box, "--scale", "1.5", "--seed", "0.37",
             "--effect", effect, "--fire", "palette", *flags],
            check=True, stdout=subprocess.DEVNULL,
        )
        for source in sorted(self.work.glob("frame_*.rgba")):
            yield Image.frombytes("RGBA", self.bg.size, source.read_bytes())

    def frame(self, effect, progress, *flags, **kwargs):
        return next(self.frames(effect, "--progress", str(progress), *flags, **kwargs))

    def plain(self, fixture="terminal"):
        image = self.bg.copy()
        image.alpha_composite(self.windows[fixture], (410, 300))
        return image.crop(CROP)


def save(image, output, name):
    image.convert("RGB").save(output / f"{name}.jpg", quality=92, optimize=True)


def capture_effects(capture, output):
    effects = [(f"fx-{kind}", kind, "palette") for kind in DURATION]
    effects += [(f"fire-{fire}", "burn", fire) for fire in ("inferno", "spirit", "hellfire")]
    for name, kind, fire in effects:
        fixture = "document" if kind in ("liquid", "burn", "scatter", "glitch-out") else "terminal"
        frames = [image.crop(CROP).resize(SIZE, Image.Resampling.LANCZOS).convert("RGB")
                  for image in capture.frames(kind, "--frames", "25", "--fire", fire, fixture=fixture)]
        poster = round((len(frames) - 1) * (OPEN | CLOSE)[kind.replace("-", " ").title()])
        save(frames[poster], output, name)
        reset = [Image.blend(frames[-1], frames[0], n / 6) for n in range(1, 6)]
        step = round(1000 * DURATION[kind] / (len(frames) - 1))
        frames[0].save(output / f"{name}.webp", save_all=True, append_images=frames[1:] + reset,
                       duration=[800, *([step] * (len(frames) - 2)), 1250, *([90] * len(reset))],
                       loop=0, quality=80, method=4)


def capture_decisions(capture, output):
    opening = {name: capture.frame(name.lower(), progress).crop(CROP) for name, progress in OPEN.items()}
    closing = {name: capture.frame(name.lower().replace(" ", "-"), progress).crop(CROP)
               for name, progress in CLOSE.items()}
    for direction, frames, weights in (
        ("open", opening, ("3", "2", "2")),
        ("close", closing, ("3", "2")),
    ):
        stock = list(frames.items())[:-1]
        weighted = [(f"{name}  ·  {weight}", frame) for (name, frame), weight in zip(stock, weights)]
        for suffix, title, samples in (("0", "Stock shuffle", stock),
                                       ("1", "Example weights", weighted)):
            save(panel(title, samples), output, f"weighted-{direction}-{suffix}")
    for enabled in (0, 1):
        name = "Glitch eligible" if enabled else "Glitch skipped"
        save(panel("Weighted opening pool", [("Stardust eligible", opening["Stardust"]),
                                              (name, opening["Glitch"] if enabled else capture.plain())]),
             output, f"weighted-glitch-{enabled}")

    terminal = capture.frame("portal", .45).crop(CROP)
    document = capture.frame("burn", .45, fixture="document").crop(CROP)
    save(panel("First matching app rule", [("Terminal → Portal", terminal), ("Document → Burn", document)]),
         output, "per-app")
    for key, example in (("class", "class matches ^kitty$"),
                         ("title", "title matches ^Build log$")):
        save(panel(f"Example window {example}", [("Terminal skips Drip", capture.plain()),
                                                   ("Document uses Burn", document)]),
             output, f"exclude-{key}")

    save(capture.plain().resize(SIZE), output, "enabled-0")
    save(closing["Burn"].resize(SIZE), output, "enabled-1")
    save(panel("Fullscreen skips Drip", [("Before opening", capture.bg),
                                          ("Fullscreen window", capture.windows["web"])]),
         output, "fullscreen-0")
    save(capture.frame("stardust", .47, fixture="web", fullscreen=True).resize(SIZE),
         output, "fullscreen-1")
    save(opening["Stardust"].resize(SIZE), output, "popin-0")
    save(panel("Hyprland also animates window geometry",
               [("Drip reveal", opening["Stardust"]), ("Final window geometry", capture.plain())]),
         output, "popin-1")

    for enabled in (0, 1):
        frame = capture.frame("portal", .45, "--scanlines", str(enabled))
        # Keep a native-scale view of the bright ring where the mask is visible.
        region = frame.crop((598, 480, 758, 570))
        image = frame.crop(CROP).resize(SIZE, Image.Resampling.LANCZOS)
        image.paste(region.resize((224, 126), Image.Resampling.NEAREST), (337, 16))
        save(image, output, f"scanlines-{enabled}")

    for enabled in (0, 1):
        flags = [] if enabled else ["--noback"]
        frame = capture.frame("liquid", .43, *flags)
        save(frame.crop(CROP).resize(SIZE, Image.Resampling.LANCZOS), output, f"refraction-{enabled}")

    for percent in range(25, 101, 5):
        frame = capture.frame("stardust", .47, "--quality", str(percent / 100))
        image = frame.crop(CROP).resize(SIZE, Image.Resampling.LANCZOS)
        label(ImageDraw.Draw(image), (20, 14), f"{percent}% particle quality", 22)
        save(image, output, f"quality-{percent:03}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--harness", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for name, gain, title in (("sound-0", 0, "Burn sound off"),
                              ("sound-1", .7, "Bundled Burn cue"),
                              ("sound-file", .7, "Default file · fwoosh.wav")):
        save(waveform(BUNDLED, gain, title), args.output, name)
    if args.harness:
        with tempfile.TemporaryDirectory(prefix="drip-showcase-") as work:
            capture = Capture(args.harness, Path(work))
            capture_decisions(capture, args.output)
            capture_effects(capture, args.output)


if __name__ == "__main__":
    main()
