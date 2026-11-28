"""Rebuild compositing examples and timing diagrams for Drip Studio."""
import argparse
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageFilter

HERE = Path(__file__).resolve().parent
DRIP = HERE.parent
MEDIA = HERE / "previews"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--harness", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=MEDIA)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        def capture(name, window, backdrop):
            subprocess.run([args.harness.resolve(), "--out", work, "--window", work / window,
                            "--wsize", "1100x660", "--bg", work / backdrop, "--fb", "1920x1080",
                            "--box", "410,300,1100,660", "--scale", "1.5", "--seed", "0.37",
                            "--effect", "burn", "--fire", "palette", "--progress", ".47"], check=True,
                           stdout=subprocess.DEVNULL)
            image = Image.frombytes("RGBA", (1920, 1080), (work / "frame_000.rgba").read_bytes())
            image.crop((248, 180, 1672, 981)).resize((960, 540), Image.Resampling.LANCZOS).convert("RGB").save(
                args.output / (name + ".jpg"), quality=92)
        # A glass sample illustrates the close shader's remaining translucent area.
        # The live compositor supplies the actual blur kernel and window opacity.
        wallpaper = Image.open(DRIP / "assets/bg.png").convert("RGB").resize((480, 270), Image.Resampling.LANCZOS)
        inner = (65, 42, 415, 228)
        for on in (0, 1):
            sample = wallpaper.copy()
            behind = wallpaper.filter(ImageFilter.GaussianBlur(8)) if on else wallpaper
            glass = behind.crop(inner)
            sample.paste(Image.blend(glass, Image.new("RGB", glass.size, "#26242f"), .45), inner)
            sample.save(args.output / f"close-blur-{on}.jpg", quality=92)
        # Show the compositor's three frost policies using a known background under the native Burn.
        # A neighboring tile slides behind the closing terminal in the two multi-window examples.
        desktop = Image.open(DRIP / "assets/bg.png").convert("RGBA")
        neighbor = desktop.copy()
        document = Image.open(DRIP / "assets/window-document.png").convert("RGBA")
        neighbor.alpha_composite(document, (965, 285))
        terminal = Image.open(DRIP / "assets/window-terminal.png").convert("RGBA")
        for policy, visible, sampled in ((0, neighbor, neighbor), (1, desktop, desktop), (2, neighbor, desktop)):
            frost = sampled.filter(ImageFilter.GaussianBlur(17)).crop((410, 300, 1510, 960))
            (work / "frost-terminal").write_bytes(Image.blend(frost, terminal, .55).tobytes())
            (work / "frost-desktop").write_bytes(visible.tobytes())
            capture(f"frost-{policy}", "frost-terminal", "frost-desktop")
        diagrams = (("open_duration", 0), ("close_duration", 0), ("min_size", 100),
                    ("max_concurrent", 4), ("max_fps", 0), ("neighbor_delay", 1.2))
        for key, default in diagrams:
            png = work / "diagram.png"
            subprocess.run(["python3", HERE / "preview-number.py", key, str(default), png], check=True)
            Image.open(png).save(args.output / (key + ".jpg"), quality=92)


if __name__ == "__main__":
    main()
