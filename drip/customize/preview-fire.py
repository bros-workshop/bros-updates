"""Render a draft flame with Drip's EGL harness. Never apply a setting."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
SIZE = (576, 324)
# Studio allows three seconds for this process. Reserve 1.25 seconds for
# process startup, decoding the fallback or finished frame, and writing the PNG.
RENDER_BUDGET_SECONDS = 1.75
PRESETS = {"inferno", "spirit", "hellfire", "palette", "rainbow", "custom"}
SAMPLES = {
    ("#2affaa", "#a039ff"): "fire-custom",
    ("#00e8ff", "#ff2bd6"): "fire-zalgo",
}


def stops(candidate):
    if isinstance(candidate, str):
        candidate = [piece.strip() for piece in candidate.split(",")]
    if (not isinstance(candidate, list) or not 2 <= len(candidate) <= 4
            or not all(isinstance(value, str) and re.fullmatch(r"#[\da-fA-F]{6}", value, re.ASCII)
                       for value in candidate)):
        raise ValueError("Enter two to four #RRGGBB colors.")
    return tuple(color.lower() for color in candidate)


def active_deck():
    state = Path(os.environ.get("HYPRBRO_STATE") or
                 Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "hyprbro")
    path = Path(os.environ.get("HYPRBRO_DECK") or state / "deck.json")
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def harness_frame(fire, output, palette=()):
    deadline = time.monotonic() + RENDER_BUDGET_SECONDS
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    harness = data / "hyprbro/drip/preview-harness"
    if not harness.is_file():
        raise FileNotFoundError(harness)
    assets = HERE.parent / "assets"
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="flame-") as workspace:
        workspace = Path(workspace)
        bg = Image.open(assets / "bg.png").convert("RGBA").resize(SIZE, Image.Resampling.LANCZOS)
        window_size = (330, 198)
        window = Image.open(assets / "window-document.png").convert("RGBA").resize(
            window_size, Image.Resampling.LANCZOS)
        (workspace / "bg").write_bytes(bg.tobytes())
        (workspace / "window").write_bytes(window.tobytes())
        args = [harness, "--out", workspace, "--window", workspace / "window", "--wsize", "330x198",
                "--bg", workspace / "bg", "--fb", "576x324", "--box", "123,90,330,198",
                "--scale", ".45", "--seed", ".37", "--effect", "burn",
                "--fire", fire, "--progress", ".46"]
        if palette:
            args.extend(("--palette", " ".join(palette)))
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Drip preview input preparation exceeded its render budget")
        subprocess.run(
            args, check=True, timeout=remaining, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=os.environ | {"EGL_PLATFORM": "surfaceless"},
        )
        frame = Image.frombytes("RGBA", SIZE, (workspace / "frame_000.rgba").read_bytes())
        return frame.crop((74, 47, 505, 290)).resize(SIZE, Image.Resampling.LANCZOS)


def ramp(colors):
    """Show the picked stops with a white-hot cap if EGL is unavailable."""
    image = Image.new("RGB", SIZE, "#1b202c")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("DejaVuSans.ttf", 19)
    draw.text((28, 57), "Flame color ramp", fill="#f0f2fb", font=font)
    draw.text((28, 222), "Hot core", fill="#f0f2fb", font=font)
    draw.text((548, 222), "Ember edge", fill="#f0f2fb", font=font, anchor="ra")
    stops = [bytes.fromhex(color[1:]) for color in ("#ffffff", *colors, "#1b202c")]
    for x in range(520):
        position = x * (len(stops) - 1) / 520
        i = int(position)
        blend = position - i
        rgb = tuple(round(a + (b - a) * blend) for a, b in zip(stops[i], stops[i + 1]))
        draw.line((x + 28, 114, x + 28, 195), fill=rgb)
    return image


def render(candidate, output):
    if isinstance(candidate, str) and candidate in PRESETS:
        deck = active_deck() if candidate in {"palette", "custom"} else {}
        fire = candidate
        palette = (deck.get("palette") or {}).get("rainbow") if candidate == "palette" else None
        palette = palette[:8] if isinstance(palette, list) and all(isinstance(stop, str) for stop in palette) else ()
        if candidate == "custom" and isinstance(value := (deck.get("drip") or {}).get("fire"), list):
            try:
                fire = " ".join(stops(value))
            except ValueError:
                pass
        try:
            return harness_frame(fire, output, palette)
        except (OSError, subprocess.SubprocessError):
            sample = "fx-burn" if candidate == "palette" else f"fire-{candidate}"
            return Image.open(HERE / "previews" / f"{sample}.jpg")
    colors = stops(candidate)
    try:
        return harness_frame(" ".join(colors), output)
    except (OSError, subprocess.SubprocessError):
        if sample := SAMPLES.get(colors):
            return Image.open(HERE / "previews" / f"{sample}.jpg")
        return ramp(colors)


if __name__ == "__main__":
    candidate, output = sys.argv[1:]
    try:
        output = Path(output)
        render(json.loads(candidate), output).save(output, "PNG")
    except ValueError as exc:
        sys.exit(str(exc))
