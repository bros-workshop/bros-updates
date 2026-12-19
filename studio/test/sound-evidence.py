"""Compare each decoded front layer and its rendered window pixels to Boombox's chosen WAV."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from functools import cache
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import wave
from xml.etree import ElementTree

import cairo
import numpy as np
from PIL import Image, ImageFilter, ImageOps

ROOT = Path(os.environ["HYPRBRO_ROOT"])
sys.path.insert(0, str(ROOT / "boombox"))
import settings

SIZES = {"1280x720": (1280, 720, 1.5), "900x600": (900, 600, 1)}
COLUMNS = ["key", "value", "owner_asset", "input_sha256", "stage_file_sha256", "window_crop_sha256",
           "duration_ms", "ready_ms", "held_ms", "pixel_error_fraction"]


def digest(data):
    return hashlib.sha256(data).hexdigest()


@cache
def peaks(path, normalized=False):
    # Decode the owner's PCM independently of Studio's model and cache.
    with wave.open(str(path), "rb") as stream:
        length = stream.getnframes()
        width = stream.getsampwidth()
        channels = stream.getnchannels()
        duration = round(length * 1000 / stream.getframerate())
        raw = stream.readframes(length)
    if width in (1, 2, 4):
        samples = np.frombuffer(raw, dtype={1: 'u1', 2: '<i2', 4: '<i4'}[width]).astype(np.int64)
        if width == 1:
            samples -= 128
    elif width == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int64)
        samples = ((b[:, 0] | b[:, 1] << 8 | b[:, 2] << 16) ^ 8388608) - 8388608
    else:
        raise ValueError("unexpected PCM width")
    step = (length + 287) // 288
    envelope = np.maximum.reduceat(np.abs(samples), np.arange(0, len(samples), step * channels))
    reference = envelope.max() if normalized and envelope.any() else 2 ** (width * 8 - 1)
    radius = np.maximum(.4, envelope * (34 / reference))
    return (np.arange(len(radius)) + .5) * 288 / len(radius), radius, duration


def check_svg(source, x, radius):
    svg = ElementTree.parse(source).getroot()
    (path,) = svg
    assert svg.get("viewBox") == "0 0 288 76" and path.get("stroke") == "#73d6db"
    command = r"M([\d.]+),([\d.]+)v([\d.]+)"
    geometry = path.attrib["d"]
    assert re.fullmatch(rf"{command}( {command})*", geometry)
    actual = np.array(re.findall(command, geometry), dtype=float)
    expected = np.column_stack((x, 38 - radius, 2 * radius))
    np.testing.assert_allclose(actual, expected, atol=.005001, rtol=0)


def waveform_pixels(rgb, rect, scale, x, radius):
    # Draw the expected envelope directly from the PCM with Cairo. Compare the
    # whole envelope except the opaque Play control, allowing two edge pixels
    # for Qt's SVG rasterization, fractional scaling and texture filtering.
    left, top, width, height = rect
    h, w = rgb.shape[:2]
    surface = cairo.ImageSurface(cairo.FORMAT_A8, w, h)
    ctx = cairo.Context(surface)
    ctx.translate(left - round(left), top - round(top) + height / 2)
    ctx.scale(width / 288, width / 288)
    ctx.set_line_width(1)
    ctx.set_source_rgba(1, 1, 1, 1)
    for col, peak in zip(x, radius):
        ctx.move_to(col, -peak)
        ctx.line_to(col, peak)
    ctx.stroke()
    surface.flush()
    expected = np.frombuffer(surface.get_data(), dtype=np.uint8).reshape(h, -1)[:, :w] > 90
    actual = (rgb[:, :, 1] > 100) & (rgb[:, :, 2] > 100) & (rgb[:, :, 1].astype(int) - rgb[:, :, 0] > 35)
    # Mask the full control (and antialiased rounded outer border) in both images.
    valid = np.ones((h, w), dtype=bool)
    valid[:, :round(4*scale)] = valid[:, -round(4*scale):] = False
    valid[:round(4*scale)] = valid[-round(4*scale):] = False
    valid[round(h/2-24*scale):round(h/2+24*scale), round(w/2-45*scale):round(w/2+45*scale)] = False
    actual &= valid
    expected &= valid
    def expanded(mask):
        return np.asarray(Image.fromarray(mask.astype('uint8')).filter(ImageFilter.MaxFilter(5))) > 0
    assert actual.any() and expected.any()
    error = max(np.sum(actual & ~expanded(expected)) / actual.sum(),
                np.sum(expected & ~expanded(actual)) / expected.sum())
    assert error <= .025, f"waveform pixel mismatch {error:.4f}"
    return error


def offers(page):
    available = {}
    for section in page["sections"]:
        for opt in section["options"]:
            provider = opt.get("choices_from")
            if not provider:
                continue
            args = provider["argv"]
            assert args[:3] == ["bro", "boombox", "list"]
            items = json.loads(subprocess.check_output([str(ROOT / "bin/bro"), *args[1:]], timeout=10))
            for item in items:
                identity = (opt["key"], item[provider.get("value", "value")])
                assert identity not in available
                available[identity] = item
    return available


def retained_rows(page, catalog, data, size):
    # This mode reuses previously checked window pixels. Reconfirm both receipts,
    # the current owner choice and the source Studio would display before reuse.
    assert data["pack"] == "off"
    studio = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(studio))
    import check
    import model
    name = f"r2-{size}-sound-evidence.json"
    paired = check.runtime_evidence()
    reusable = []
    # The checker prefers public receipts over private shots. Only reuse the
    # row from the exact file it validated for this subject at both sizes.
    for folder in ("receipts", "shots"):
        path = studio / folder / name
        if not path.is_file():
            continue
        for row in json.loads(path.read_text())["rows"]:
            key, value, asset, _, stage, _, duration, *_ = row
            match = paired.get(("boombox", key, json.dumps(value)), {})
            if (key, value) not in catalog or f"studio/{folder}/{name}" not in match.get("captures", []):
                continue
            owner = settings.preview_choice(data, key, value)
            if owner is None:
                if (key, value) != ("pack", "off"):
                    continue
                owner = Path(catalog[key, value]["image"])
                image, ms = owner, 0
            else:
                sample = model.waveform(page, {"key": key}, value)
                if "image" not in sample:
                    continue
                image, ms = Path(sample["image"]), sample["duration_ms"]
            if (owner.resolve() == (ROOT / "boombox" / asset).resolve()
                    and ms == duration and digest(image.read_bytes()) == stage):
                reusable.append(row)
    return reusable


def verify(directory, size, partial=False, fallback=False, refresh=False, inventory=False):
    assert os.environ.get("HYPRBRO_NO_LIVE") == "1"
    page = json.loads((Path(os.environ["XDG_DATA_HOME"]) / "hyprbro/customize/boombox.json").read_text())
    catalog = offers(page)
    data = settings.load()
    width, height, scale = SIZES[size]
    rows = retained_rows(page, catalog, data, size) if refresh else []
    if inventory:
        return [row[:2] for row in rows]
    supplemental = []
    if fallback:
        cases = {"pack": {"studio-sample"}, "welcome_chime": {"pack", "strings"},
                 "sound-login": {"pack", "custom"}, "sound-lock": {"pack", "studio-sample"}}
        catalog = {k: v for k, v in catalog.items() if k[1] in cases.get(k[0], set())}
        assert len(catalog) == 7 and data["pack"] == "studio-sample"
    lines = (directory / "sounds.log").read_text().splitlines()
    seen = {tuple(row[:2]) for row in rows}
    for i, line in enumerate((l for l in lines if "SOUND_FRAME " in l), start=len(rows)):
        observed = json.loads(line.split("SOUND_FRAME ")[1])
        key, value = identity = observed["key"], observed["value"]
        assert identity not in seen
        seen.add(identity)
        item = catalog[identity]
        source = Path(observed["source"])
        owner = settings.preview_choice(data, key, value)
        try:
            with Image.open(directory / "frames" / f"{i}.png") as window:
                assert observed["window"] == [width, height] and window.size == (width*scale, height*scale)
                rect = np.array(observed["rect"]) * scale
                left, top, w, h = rect
                clip_top, clip_bottom = np.array(observed["clip"]) * scale
                assert top >= clip_top - 1 and top+h <= clip_bottom + 1, "stage outside visible clip"
                assert left >= 0 and left+w <= window.width and clip_top >= 0 and clip_bottom <= window.height
                crop = window.crop(tuple(round(v) for v in (left, top, left+w, top+h))).convert("RGB")
            rgb = np.asarray(crop)
            if fallback and owner is None:
                event = {"welcome_chime": "welcome", "sound-login": "login"}[key]
                assert value == "pack" and observed["held"] >= 3000 and not observed["play"] and not observed["source"]
                assert observed["caption"] == f"The current pack has no {event} sound."
                x0, y0, tw, th = np.array(observed["textRect"]) * scale
                assert left <= x0 < x0+tw <= left+w+1 and top <= y0 < y0+th <= top+h+1
                text_pixels = rgb[round(y0-top):round(y0-top+th), round(x0-left):round(x0-left+tw)]
                assert (text_pixels.min(axis=2) > 145).sum() >= 30, "caption has no visible lettering"
                supplemental.append({"key": key, "value": value, "held_ms": observed["held"],
                                     "caption": observed["caption"], "play": False,
                                     "text_crop_sha256": digest(text_pixels.tobytes())})
                continue
            if owner:
                x, radius, duration = peaks(owner)
                check_svg(source, x, radius)
                error = waveform_pixels(rgb, rect, scale, x, radius)
            else:
                assert identity == ("pack", "off")
                owner = Path(item["image"])
                assert source.samefile(owner)
                duration = 0
                with Image.open(owner) as poster:
                    ref = ImageOps.fit(poster.convert("RGB"), crop.size, Image.Resampling.BILINEAR)
                # Exclude only the rounded border. Compare the whole silence poster.
                error = np.abs(rgb.astype(float) - np.asarray(ref))[8:-8, 8:-8].mean()/255
                assert error < .025, f"silence poster pixel mismatch {error:.4f}"
            assert observed["duration"] == duration and observed["held"] >= 3000 and observed["ready"] >= 0
            if fallback:
                assert observed["play"]
                supplemental.append({"key": key, "value": value, "held_ms": observed["held"],
                                     "ready_ms": observed["ready"], "play": True, "sample": owner.name,
                                     "input_sha256": digest(owner.read_bytes()), "stage_file_sha256": digest(source.read_bytes()),
                                     "window_crop_sha256": digest(rgb.tobytes()), "pixel_error_fraction": round(float(error), 5)})
                continue
            rows.append([key, value, str(owner.resolve().relative_to((ROOT / "boombox").resolve())),
                         digest(owner.read_bytes()), digest(source.read_bytes()), digest(rgb.tobytes()),
                         duration, observed["ready"], observed["held"], round(float(error), 5)])
        except Exception as exc:
            raise ValueError(f"{key}={value}, capture {i}: {exc}") from exc
    if partial:
        return [row[:2] for row in rows]
    assert seen == catalog.keys(), f"{len(catalog.keys() - seen)} offered choices missing"
    assert any(f"SOUND_DONE {len(seen)} {width} {height}" in line for line in lines)
    if fallback:
        for key in ("welcome_chime", "sound-login"):
            assert [r["play"] for r in supplemental if r["key"] == key] == [False, True]
        return supplemental
    return {"method": "owner-pcm-window-v1", "size": size, "scale": scale, "active_pack": data["pack"],
            "columns": COLUMNS, "rows": sorted(rows)}


def timing_report(directory, size):
    lines = (directory / "sounds.log").read_text().splitlines()
    rows = [json.loads(line.split("SOUND_LATENCY ", 1)[1]) for line in lines if "SOUND_LATENCY " in line]
    width, height, _ = SIZES[size]
    assert any(f"SOUND_DONE {len(rows)} {width} {height}" in line for line in lines)
    assert len(rows) == len({(key, value) for key, value, _ in rows}) > 0
    times = sorted(ms for _, _, ms in rows)
    return {"size": size, "subjects": len(rows), "median_ms": statistics.median(times),
            "p95_ms": times[math.ceil(len(times) * .95) - 1], "max_ms": times[-1],
            "at_or_over_120_ms": [row for row in rows if row[2] >= 120]}


def control_report(directory, size, mode):
    assert os.environ.get("HYPRBRO_NO_LIVE") == "1"
    width, height, scale = SIZES[size]
    expected = {(event, flag) for event in settings.EVENTS for flag in (False, True)}
    expected.update((key, value) for key in settings.CUSTOM_KEYS for value in ("", "file"))
    expected.update(("volume", value) for value in (20, 0, 25, 50, 100))
    expected.update([("custom-login", "missing"), ("custom-login", "invalid")])
    if mode == "--sound-drafts":
        expected = {(key, value) for key, value in expected if key == "volume" or value == "file"}
    if mode == "--sound-pack-controls":
        expected = {("enabled", True), ("enabled", False), ("import-directory", ""), ("import-directory", "folder"), ("import-directory", "missing")}
    lines = (directory / "sounds.log").read_text().splitlines()
    auditions = {tuple(json.loads(l.partition("CONTROL_AUDITION ")[2])) for l in lines if "CONTROL_AUDITION " in l}
    silence = {
        ("enabled", False): "Desktop sounds are off.",
        ("import-directory", ""): "Choose a sound pack folder to preview a cue.",
        ("import-directory", "missing"): "Choose a folder with a valid pack.toml and event WAV.",
        ("volume", 0): "Boombox volume is zero.",
        ("custom", ""): "No custom WAV selected.",
        ("custom", "missing"): "This WAV file is missing.",
        ("custom", "invalid"): "This WAV does not meet the cue requirements.",
    }
    records = []
    for i, line in enumerate(l for l in lines if "CONTROL_STAGE " in l):
        r = json.loads(line.partition("CONTROL_STAGE ")[2])
        key, value, kind = r["key"], r["value"], r["kind"]
        expected.remove((key, value))
        assert r["window"] == [width, height]
        with Image.open(directory / "frames" / f"{i}.png") as grab:
            assert grab.size == (scale*width, scale*height)
            left, top, w, h = rect = np.array(r["rect"]) * scale
            rgb = np.asarray(grab.convert("RGB").crop(tuple(round(v) for v in (left,top,left+w,top+h))))
        result = {"key": key, "value": value, "play": r["play"],
                  "observed_ms": r["elapsed"], "crop": digest(rgb.tobytes())}
        if r["caption"]:
            reason = silence[(key if key in ("enabled", "import-directory") else kind, value)]
            assert r["caption"] == reason and not r["source"] and not r["play"]
            x,y,tw,th = np.array(r["textRect"])*scale
            pixels = rgb[round(y-top):round(y-top+th),round(x-left):round(x-left+tw)]
            assert (pixels.min(axis=2)>145).sum() >= 30
            result["caption"] = reason
        else:
            event = "volume-tick" if kind == "volume" else key.removeprefix("custom-")
            cue = (settings.pack_medley("glass") if key == "enabled" else
                   settings.cue("glass", "lock" if key == "import-directory" else event))
            x, radius, duration = peaks(cue, kind == "volume")
            source = Path(r["source"])
            check_svg(source,x,radius)
            error = waveform_pixels(rgb, rect, scale, x, radius * (value/100 if kind == "volume" else 1))
            assert duration == r["duration"]
            playable = key != "import-directory"
            assert r["play"] == playable and playable == ((key,value) in auditions)
            result.update(asset=str(cue.relative_to(settings.ROOT)), input=digest(cue.read_bytes()),
                          source=digest(source.read_bytes()), pixel_error=round(float(error),5))
        records.append(result)
    assert not expected and any(f"SOUND_DONE {len(records)} {width} {height}" in line for line in lines)
    return {"method":"boombox-control-window-v1","size":size,"records":records}


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    if sys.argv[3:] == ["--retained"]:
        print(json.dumps(verify(directory, sys.argv[2], refresh=True, inventory=True)))
        sys.exit(0)
    if len(sys.argv) == 5 and sys.argv[3] == "--resume":
        dest = Path(sys.argv[4])
        subjects = verify(directory, sys.argv[2], partial=True)
        lines = [line for line in (directory / "sounds.log").read_text().splitlines() if "SOUND_FRAME " in line]
        assert len(lines) == len(subjects)
        for i in range(len(subjects)):
            name = f"{i}.png"
            os.link(directory / "frames" / name, dest / "frames" / name)
        (dest / "sounds.log").write_text("\n".join(lines) + "\n")
        print(json.dumps(subjects))
        sys.exit(0)
    if sys.argv[3:] == ["--sound-latency"]:
        report = timing_report(directory, sys.argv[2])
        (directory / "sound-latency.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))
        sys.exit(0)
    if sys.argv[3:] in (["--sound-controls"], ["--sound-pack-controls"], ["--sound-drafts"]):
        report = control_report(directory, sys.argv[2], sys.argv[3])
        name = f"r2-{sys.argv[2]}-sound-controls.json"
        (directory / name).write_text(json.dumps(report, separators=(",", ":")).replace("},{", "},\n{") + "\n")
        print(f"{len(report['records'])} control observations validated at {sys.argv[2]}")
        sys.exit(0)
    if sys.argv[3:] == ["--sound-fallbacks"]:
        results = verify(directory, sys.argv[2], fallback=True)
        (directory / "sound-fallbacks.json").write_text(json.dumps(results, indent=2) + "\n")
        for i in range(len(results)):
            (directory / "frames" / f"{i}.png").unlink()
        print(f"{len(results)} imported-pack observations validated")
        sys.exit(0)
    result = verify(directory, sys.argv[2], refresh=sys.argv[3:] == ["--refresh"])
    destination = directory / f"r2-{sys.argv[2]}-sound-evidence.json"
    # One line per subject keeps audit diffs readable.
    header = {key: value for key, value in result.items() if key != "rows"}
    destination.write_text(json.dumps(header, indent=2)[:-2] + ',\n  "rows": [\n    ' +
                           ',\n    '.join(json.dumps(row) for row in result['rows']) + '\n  ]\n}\n')
    print(f"{len(result['rows'])} source and window comparisons: {destination}")
    for i in range(len(result["rows"])):
        (directory / "frames" / f"{i}.png").unlink(missing_ok=True)
