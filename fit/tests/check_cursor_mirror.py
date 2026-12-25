#!/usr/bin/env python3
"""Compare two built stances, including every frame, native size and alias in both formats."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import argparse
import io
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image

from check_stance import xcursor_images

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cursors"))

import naming
import render_looks
import shapes
import x11

# List the audited handed shapes independently of the generator flags.
HANDED = {
    "default", "right_ptr", "context-menu", "help", "copy", "alias", "no-drop",
    "progress", "pointer", "grab", "grabbing", "cell", "not-allowed", "zoom-in",
    "zoom-out", "pencil", "color-picker",
}


def read_hyprcursor(path, aliases):
    with ZipFile(path) as archive:
        frames, overrides, hotspot = [], set(), {}
        for line in archive.read("meta.hl").decode().splitlines():
            if line.startswith("#"):
                continue
            key, value = map(str.strip, line.split("=", 1))
            if key == "define_override":
                overrides.add(value)
            elif key.startswith("hotspot_"):
                hotspot[key] = float(value)
            elif key == "define_size":
                size, png, *delay = map(str.strip, value.split(","))
                with Image.open(io.BytesIO(archive.read(png))) as image:
                    frames.append((int(size), int(delay[0]) if delay else 0, np.array(image.convert("RGBA"))))
    assert overrides == set(aliases), (path, overrides, aliases)
    have = naming.read_record(path.parent.parent)
    assert {size for size, _, _ in frames} == {*have["moving"], *have["first"]}, path
    return frames, hotspot


def read_xcursor(path, aliases):
    for alias in aliases:
        assert (path.parent / alias).readlink() == Path(path.name), (path, alias)
    return xcursor_images(path)


def compare_pixels(shape, regular, goofy, look):
    if shape.name not in HANDED:
        np.testing.assert_array_equal(regular, goofy)
        return
    mirrored = regular[:, ::-1]
    size = len(regular)
    grid = size // (render_looks.pixel_step(size) if look == "phosphor" else 1)
    anchors = [layer.anchor for layer in shape.layers if layer.anchor and layer.min_size <= grid]
    if not anchors:
        np.testing.assert_array_equal(mirrored, goofy)
        return

    # Only the badge glyph can differ from a bit-for-bit reflection. Allow rasterization and
    # phosphor bloom around the glyph, while testing the rest of every frame exactly.
    mask = np.ones((size, size), dtype=bool)
    for ax, ay in anchors:
        x, y = round((shapes.U - ax) * size / shapes.U), round(ay * size / shapes.U)
        radius = round(11 * size / shapes.U) + (8 if look == "phosphor" else 2)
        mask[max(0, y - radius):y + radius, max(0, x - radius):x + radius] = False
    np.testing.assert_array_equal(mirrored[mask], goofy[mask])
    if shape.name in {"help", "alias"}:
        assert np.any(mirrored[~mask] != goofy[~mask]), "directional glyph was reflected"


def pixels_match_xcursor(ximage, rgba):
    # XCursor packs premultiplied ARGB32, little endian on disk.
    size = ximage["nominal"]
    argb = np.frombuffer(ximage["px"], dtype=np.uint8).reshape(size, size, 4)
    alpha = rgba[:, :, 3:4].astype(np.uint16)
    np.testing.assert_array_equal(argb[:, :, 3:4], alpha)
    np.testing.assert_array_equal(argb[:, :, :3], (rgba[:, :, 2::-1] * alpha + 127) // 255)


def compare(shape, regular, goofy, look, x_files):
    xframes, hframes, hotspots = [], [], []
    for theme in (regular, goofy):
        xframes.append(read_xcursor(x_files / theme.name / shape.name, shape.aliases))
        frames, hotspot = read_hyprcursor(theme / "hyprcursors" / f"{shape.name}.hlc", shape.aliases)
        hframes.append(frames)
        hotspots.append(hotspot)
    handed = shape.name in HANDED
    for (size, delay, rp), (gsize, gdelay, gp) in zip(*hframes, strict=True):
        assert (size, delay) == (gsize, gdelay)
        assert rp.shape == gp.shape == (size, size, 4)
        compare_pixels(shape, rp, gp, look)
        # Hyprcursor has a single fractional hotspot for all sizes. The loader rounds each
        # coordinate to the nearest pixel, so the reflection can be one pixel off.
        rx, gx = [int(h["hotspot_x"] * size + 0.5) for h in hotspots]
        expected_x = size - 1 - rx if handed else rx
        assert abs(gx - expected_x) <= int(handed), (size, rx, gx, expected_x)
        assert hotspots[0]["hotspot_y"] == hotspots[1]["hotspot_y"]
    for frames, pngs in zip(xframes, hframes, strict=True):
        for size in {x["nominal"] for x in frames}:
            here, there = [x for x in frames if x["nominal"] == size], [p for p in pngs if p[0] == size]
            assert len(here) in (len(there), 1)
            for x, (_, delay, rgba) in zip(here, there):   # X11 apps get the first frame only of the larger sizes
                assert len(here) != len(there) or x["delay"] == (delay or 50)
                pixels_match_xcursor(x, rgba)
    for r, g in zip(*xframes, strict=True):
        assert g["xhot"] == (r["w"] - 1 - r["xhot"] if handed else r["xhot"])
        assert g["yhot"] == r["yhot"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("regular", type=Path)
    parser.add_argument("goofy", type=Path)
    parser.add_argument("--look", required=True)
    parser.add_argument("--style", default="sharp", choices=shapes.STYLES)
    args = parser.parse_args()
    shape_list = shapes.make_set(args.style)
    assert {shape.name for shape in shape_list if shape.handed} == HANDED
    names = {name for shape in shape_list for name in [shape.name, *shape.aliases]}
    by_name = shapes.by_name(shape_list)
    assert {"left_ptr", "arrow", "top_left_arrow"} <= set(by_name["default"].aliases)
    assert {
        "hand", "hand1", "hand2", "pointing_hand",
        "e29285e634086352946a0e7090d73106", "9d800788f1b08800ae810202380a0822",
    } <= set(by_name["pointer"].aliases)
    kept = tempfile.TemporaryDirectory()
    for theme in (args.regular, args.goofy):
        x11.write(theme, Path(kept.name, theme.name))
        assert {p.name for p in Path(kept.name, theme.name).iterdir()} == names
        assert {p.stem for p in (theme / "hyprcursors").glob("*.hlc")} == {s.name for s in shape_list}
    for shape in shape_list:
        try:
            compare(shape, args.regular, args.goofy, args.look, Path(kept.name))
        except AssertionError as error:
            raise AssertionError(f"{args.regular.name}/{shape.name}: {error}") from error


if __name__ == "__main__":
    main()
