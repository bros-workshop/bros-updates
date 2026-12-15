"""Check that a real close draws an intermediate image in the window region."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import re
import sys

from PIL import Image, ImageChops


def window_region(path):
    with Image.open(path) as image:
        width, height = image.size
        # One tiled window fills the test output. Exclude the background
        # outside its edges and compare the same region in every frame.
        return image.convert("RGB").crop((width // 8, height // 8, 7 * width // 8, 7 * height // 8))


def changed_fraction(a, b):
    red, green, blue = ImageChops.difference(a, b).split()
    strongest = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    return sum(strongest.histogram()[25:]) / (a.width * a.height)


def check(directory, preset):
    before = window_region(directory / f"{preset}-before.png")
    backdrop = window_region(directory / f"{preset}-backdrop.png")
    after = window_region(directory / f"{preset}-after.png")
    if changed_fraction(backdrop, before) < .10 or changed_fraction(backdrop, after) > .01:
        raise ValueError("fixture must show a window before closing and the empty backdrop after")

    frames = sorted(directory.glob(f"{preset}-burn-*.png"))
    if len(frames) != 5:
        raise ValueError("expected five frames during the close")
    intermediate = None
    for path in frames:
        image = window_region(path)
        from_backdrop = changed_fraction(backdrop, image)
        from_window = changed_fraction(before, image)
        print(f"{path.name}: {from_backdrop:.1%} from backdrop, {from_window:.1%} from open window")
        if min(from_backdrop, from_window) <= .02:
            continue
        if intermediate is None:
            intermediate = image
        elif changed_fraction(intermediate, image) > .01:
            return
    raise ValueError("the close did not show two distinct frames between window and backdrop")


def check_timing(path, presets):
    # HDRIP runs at 60 Hz. Allow 25 ms beyond one 16.7 ms refresh for
    # ordinary scheduling variance while rejecting even a fraction of the
    # original 1.5-second shader-link pause.
    budget = 1000 / 60 + 25
    variants = {"golden-era": 3, "rainbow": 3, "zalgo": 4, "inferno": 0, "spirit": 1, "hellfire": 2, "palette": 3, "custom": 4}
    expected = {"dripFireCold": {0, 4}}
    expected.update({f"dripFire-{preset}": {variants[preset]} for preset in presets})
    draws, gaps = {}, {}
    pending = None
    for line in path.read_text().splitlines():
        match = re.search(r"first close draw for ([^:]+): .* variant (\d+) took ([\d.]+)ms", line)
        if match:
            name, variant, spent = match.groups()
            draws[name] = int(variant), float(spent)
            pending = name
        elif pending and (match := re.search(r"render.pre HDRIP #\d+ \+([\d.]+)ms", line)):
            gaps[pending] = float(match[1])
            pending = None
    for name, allowed in expected.items():
        if name not in draws or name not in gaps:
            raise ValueError(f"{name}: missing first-frame timing")
        variant, draw = draws[name]
        gap = gaps[name]
        print(f"{name}: variant {variant}, draw {draw:.2f} ms, next frame {gap:.1f} ms (limit {budget:.1f} ms)")
        if variant not in allowed or max(draw, gap) > budget:
            raise ValueError(f"{name}: unexpected variant or first-frame stall")


if __name__ == "__main__":
    try:
        if sys.argv[1] == "--timing":
            check_timing(Path(sys.argv[2]), sys.argv[3:])
        else:
            check(Path(sys.argv[1]), sys.argv[2])
    except (OSError, ValueError) as error:
        sys.exit(str(error))
