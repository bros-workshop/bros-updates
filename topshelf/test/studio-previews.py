#!/usr/bin/env python3
"""Check that every shipped fallback matches the owner renderer and every editor changes its sample."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import argparse
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageSequence


def check_generated(entries):
    """Compare actual bar settings, excluding comments, across Studio's choices."""
    import contextlib
    import io
    import runpy
    import tomllib

    generate = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools/gen-noctalia.py"))["main"]
    with tempfile.TemporaryDirectory() as tmp:
        deck = Path(tmp) / "deck.json"
        rig = Path(tmp) / "rig.json"
        rig.write_text(json.dumps({"monitors": [
            {"connector": "laptop", "preferred_mode": "1920x1080", "scale": 1.5},
            {"connector": "small", "preferred_mode": "1366x768", "scale": 1.25}]}))

        def config(**settings):
            deck.write_text(json.dumps({"topshelf": settings}))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                assert generate(["--deck", str(deck), "--rig", str(rig), "--boombox-installed",
                                 "--prism-status", "1", "--prism-controls"]) == 0
            return tomllib.loads(out.getvalue())

        # A dot for PM belongs to one kind of clock, and changes nothing about the others.
        ONLY_WITH = {"clock_pm": {"clock_style": "two-lines", "clock_format": "12h"}}
        assert config(clock_pm="dot", clock_style="two-lines", clock_format="24h") == config(clock_style="two-lines", clock_format="24h")
        for option in entries:
            if option["type"] != "choice":
                continue
            key = option["key"]
            seen = []
            for choice in option["choices"]:
                value = choice["value"]
                # A null choice can legitimately match either explicit setting.
                if value is None:
                    continue
                result = config(**ONLY_WITH.get(key, {}), **{key: value})
                assert result not in seen, (key, value, "no change in generated settings")
                seen.append(result)

        default = config()["bar"]["default"]
        assert default["margin_edge"] == default["margin_ends"] == 0
        assert default["concave_edge_corners"] and default["background_opacity"] == .72
        assert "cut_corners" not in default and "border_glow" not in default
        assert default["tray_finish"] == "clear" and "glass_body" not in default
        for look in ("arcade", "neon"):
            assert config(profile=look)["bar"]["default"]["glass_body"]
            matte = config(profile=look, pill_finish="matte")
            assert "glass_body" not in matte["bar"]["default"]
            assert "tray_finish" not in matte["bar"]["default"]
            assert not matte["plugin_settings"]["hyprbro/topshelf"]["glass_pills"]
        floating = config(placement="floating", top_margin=18, side_margin=23, corners="cut",
                          trim="neon", opacity=63)["bar"]["default"]
        assert floating["margin_edge"] == 18 and floating["margin_ends"] == 23
        assert floating["cut_corners"] and floating["border_glow"] and floating["background_opacity"] == .63
        assert config(placement="attached", top_margin=18)["bar"]["default"]["margin_edge"] == 0

        assert config()["widget"]["ts_cell"]["skin"] == "boost"
        for skin in ("segments", "hearts", "potion", "slashes", "boost", "coins", "ammo", "reactor"):
            cell = config(battery_skin=skin, battery_hearts="three", battery_pixel=True)["widget"]["ts_cell"]
            assert cell["skin"] == skin and cell["hearts"] == "three" and cell["pixel"]
            assert "laptop=1.5:1" in cell["pixel_scales"]
        layouts = next(o for o in entries if o["key"] == "meter_layout")
        assert layouts["default"] == "labels-right"
        assert config(meter_layout="labels-right") == config()

        def check_layouts(battery):
            for tile in layouts["choices"]:
                name = tile["value"]
                if name == layouts["default"]:
                    continue
                for profile in ("cockpit", "hud", "island", "arcade", "neon"):
                    for clock in ("layout", "center"):
                        view = config(profile=profile, meter_layout=name, clock_position=clock, rack_split=True,
                                      meters=["ram", "net", "battery"], history_style="classic", battery_skin="coins")
                        bar = view["bar"]["default"]
                        for lanes in [bar, *bar.get("monitor", {}).values()]:
                            all_names = lanes["start"] + lanes["center"] + lanes["end"]
                            racks = [key for key in all_names if view["widget"].get(key, {}).get("type", "").endswith(":rack")]
                            assert len(racks) == 1, (name, profile, lanes)
                            rack = view["widget"][racks[0]]
                            assert rack["meter_layout"] == name and not rack["spark"]
                            assert rack["meters"] == ["cpu", "gpu", "ram", "temp", "net", "watts"]
                            paired = battery and profile != "neon"
                            assert all_names.count("ts_cell") == int(paired) == int(rack["paired_cell"])
                            if paired:
                                assert all_names[all_names.index(racks[0]) + 1] == "ts_cell"
                                assert view["widget"]["ts_cell"]["skin"] == "coins"
                            if "match" in lanes and profile in ("hud", "island"):
                                assert racks[0] in lanes["end"]
                                assert not set(lanes["end"]) & {"clock", "ts_clock"}
                            if name == "four-questions":
                                assert all_names[all_names.index(racks[0]) - 1] == "ts_network"

        check_layouts(True)
        old_rig = rig.read_text()
        rig.write_text('{"power":{"battery":false}}')
        for profile in ("cockpit", "hud", "island", "arcade", "neon"):
            view = config(profile=profile)
            assert "ts_cell" not in view["widget"] and "ts_cell" not in str(view["bar"])
        check_layouts(False)
        rig.write_text(old_rig)

        for history in ("columns", "range", "signs", "dials", "classic"):
            for options in ({}, {"rack_split": True}, {"profile": "hud"}, {"meters": ["gpu"]}):
                racks = config(history_style=history, **options)["widget"].values()
                gpu_racks = [rack for rack in racks if "gpu" in rack.get("meters", [])]
                assert gpu_racks and all(r["history_style"] == history and "gpu" in r["spark"] for r in gpu_racks)
        assert not config(sparklines=False)["widget"]["ts_io"]["spark"]

        arcade = config(profile="arcade")
        assert arcade["bar"]["default"]["center"] == ["ts_spaces"]
        assert arcade["widget"]["ts_spaces"]["style"] == "arcade"
        assert arcade["widget"]["ts_cell"]["hp"]
        assert arcade["widget"]["ts_io"]["meters"] == ["cpu", "ram"]
        assert "ts_cell" not in config(profile="arcade", show_battery=False)["widget"]
        assert config(profile="arcade", trim="none")["bar"]["default"]["border_width"] == 0

        for profile in ("cockpit", "hud", "island", "arcade", "neon"):
            for style in ("numbers", "dots", "gems", "cube", "classic"):
                view = config(profile=profile, workspaces=style)
                if style == "classic":
                    assert "ts_spaces" not in view["widget"]
                else:
                    expected = "arcade" if profile == "arcade" and style == "dots" else style
                    assert view["widget"]["ts_spaces"]["style"] == expected

        for profile in ("cockpit", "hud", "island", "arcade", "neon"):
            center = config(profile=profile, clock_position="center", clock_size="large",
                            clock_format="12h", clock_date="show")
            clock = center["bar"]["default"]["center"]
            if profile == "arcade":
                assert clock == ["ts_spaces"]
                spaces = center["widget"]["ts_spaces"]
                assert spaces["clock_twelve"] and spaces["clock_date"] and spaces["clock_pixels"] == 21
            else:
                assert clock == ["ts_clock"]
                assert "%p" in center["widget"]["ts_clock"]["format"]
                assert "%a" in center["widget"]["ts_clock"]["format"]
            left = config(profile=profile, clock_position="left", clock_size="small",
                          clock_format="24h", clock_date="hide")
            assert "ts_clock" in left["bar"]["default"]["start"]
            assert left["widget"]["ts_clock"]["format"] == "{:%H:%M}"
            assert left["widget"]["ts_clock"]["font_scale"] < 1

        styles = next(o["choices"] for o in entries if o["key"] == "meter_style")
        for profile, split in (("cockpit", False), ("cockpit", True), ("island", False), ("hud", False),
                               ("arcade", False), ("neon", False)):
            for choice in styles:
                style = choice["value"]
                result = config(profile=profile, rack_split=split, meter_style=style, battery_skin="slashes", weather=False)
                assert result["widget"]["ts_cell"]["skin"] == "slashes"
                racks = {k: v for k, v in result["widget"].items() if v.get("type", "").endswith(":rack")}
                assert racks
                if profile not in ("arcade", "neon"):
                    assert any(k.endswith("_c") for k in racks) and any(not k.endswith("_c") for k in racks)
                for name, rack in racks.items():
                    assert rack["meters"] and rack["style"] == style, (profile, split, name, style)
                    assert rack["history_style"] == "columns", (profile, name)
                    if name.endswith("_c") or (profile == "cockpit" and not split):
                        assert rack["compact"], (profile, name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugin", type=Path, default=Path(__file__).resolve().parents[1] / "plugin")
    args = parser.parse_args()
    plugin = args.plugin.resolve()
    spec = importlib.util.spec_from_file_location("shelf_preview", plugin / "bin/shelf-preview.py")
    preview = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(preview)
    catalog = json.loads((plugin / "assets/customize/topshelf.json").read_text())
    entries = [o for section in catalog["sections"] for o in section["options"]]
    assert len(entries) == len({o["key"] for o in entries})
    check_generated(entries)
    choices = loops = 0
    native = []
    for option in entries:
        key, kind, saved = option["key"], option["type"], option.get("default")
        if (option.get("media") or {}).get("source") == "native-runtime":
            # captured from the real shell (no owner renderer can draw them): files only, checked when shipped
            assert "argv" not in option["preview"], key
            paths = [option["preview"]["image"]] + [f for tile in option.get("choices", [])
                                                     for f in (tile["preview"].get("image"), tile["preview"].get("loop")) if f]
            missing = [f for f in paths if not (plugin / f).is_file()]
            if key == "meter_layout":
                assert not missing, missing
                for tile in option["choices"]:
                    assert tile["help"]
                    with Image.open(plugin / tile["preview"]["loop"]) as movie:
                        assert movie.n_frames >= 2
                        idle = movie.convert("RGB")
                        movie.seek(1)
                        assert ImageChops.difference(idle, movie.convert("RGB")).getbbox()
            if key in ("battery_skin", "battery_hearts", "battery_pixel"):
                assert not missing, missing
                assert len({(plugin / f).read_bytes() for f in paths}) >= len(option["choices"])
            native.append(f"{key} ({len(paths) - len(missing)}/{len(paths)} files shipped)")
            continue
        if kind == "action":
            if "preview" in option:
                assert (plugin / option["preview"]["image"]).is_file(), key
            continue
        if key in ("show_battery", "show_usage"):
            frames = []
            for tile in option["choices"]:
                with Image.open(plugin / tile["preview"]["image"]) as image:
                    frames.append(image.convert("RGB").tobytes())
            assert len(set(frames)) == 2, key
            choices += len(frames)
            continue
        command = option["preview"]["argv"]
        assert "{json}" in command and "{key}" in command and "{output}" in command, key
        if key.startswith("prism_"):
            # These controls use a separate renderer and a shared fallback.
            assert (plugin / option["preview"]["image"]).is_file(), key
            draft = {"slider": option.get("min") if saved == option.get("max") else option.get("max"), "text": "#88ddff", "toggle": not saved}.get(kind)
            if kind == "choice":
                draft = next(c["value"] for c in reversed(option["choices"]) if c["value"] != saved)
            with tempfile.TemporaryDirectory() as tmp:
                frames = []
                for value in (saved, draft):
                    output = Path(tmp) / "sample.png"
                    subprocess.run([sys.executable, "-I", plugin / "bin/prism-preview.py", key,
                                    json.dumps(value), "--output", output], check=True)
                    with Image.open(output) as image:
                        frames.append(image.tobytes())
                assert frames[0] != frames[1], (key, saved, draft)
            continue
        current = preview.render(key, saved)
        with Image.open(plugin / option["preview"]["image"]) as still:
            assert still.size == (768, 432) and still.convert("RGB").tobytes() == current.tobytes(), key
        tiles = option.get("choices", [])
        for tile in tiles:
            value = tile["value"]
            candidate = [value] if kind in ("multi", "order") else value
            with Image.open(plugin / tile["preview"]["image"]) as image:
                assert image.convert("RGB").tobytes() == preview.render(key, candidate).tobytes(), (
                    key,
                    value,
                )
            choices += 1
            if "loop" in tile["preview"]:
                with Image.open(plugin / tile["preview"]["loop"]) as clip:
                    frames = [frame.convert("RGB").tobytes() for frame in ImageSequence.Iterator(clip)]
                assert len(set(frames)) >= 5 and preview.render(key, candidate).tobytes() in frames, (
                    key,
                    value,
                )
                loops += 1
        if kind in ("slider", "number"):
            draft = option["max"] if saved != option["max"] else option["min"]
        elif kind == "toggle":
            draft = not saved
        elif kind == "map":
            draft = {"cpu": "accent", "ram": "heat"}
        elif kind == "order":
            draft = list(reversed(saved))
        elif kind == "multi":
            draft = [tile["value"] for tile in tiles[:2]]
        else:
            draft = next(tile["value"] for tile in tiles if tile["value"] != saved)
        # Require visual content below the title to change when the value changes.
        body = (0, 76, 768, 410)
        diff = ImageChops.difference(current.crop(body), preview.render(key, draft).crop(body))
        assert diff.getbbox(), f"Unchanged preview body: {key} = {draft!r}"
    assert (
        preview.render("island_events", None).tobytes() != preview.render("island_events", []).tobytes()
    )
    assert (
        preview.render("island_events", ["timer", "media"]).tobytes()
        != preview.render("island_events", ["deck", "media"]).tobytes()
    )
    print(f"{len(entries)} controls, {choices} choice tiles, {loops} distinct motion clips"
          + (f"; native-runtime media: {', '.join(native)}" if native else ""))


if __name__ == "__main__":
    main()
