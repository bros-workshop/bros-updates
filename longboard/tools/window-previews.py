#!/usr/bin/env python3
"""Capture Windows-page stills from a disposable Top Shelf test compositor."""

import argparse
import copy
import os
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from PIL import Image

LB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LB / "lib"))
from longboard import deck, hypr, looks
from longboard.window_demo import BACK, FRONT, Scene


def appearances():
    for group, presets in looks.PRESETS.items():
        for name, values in presets.items():
            yield f"{group}-{name}", {f"window.{key}": value for key, value in values.items()}
    for name in hypr.PRESETS:
        yield f"motion-{name}", {"animations.preset": name}
    for name in hypr.BLUR_VARIANTS:
        yield f"blur-{name}", {"window.blur_variant": name, "window.blur": True,
                               "window.opacity_active": .48, "window.opacity_inactive": .42}
    for key in ("glow", "shadow", "blur", "blur_special", "blur_popups", "wobble", "motion_blur", "dim_inactive"):
        for enabled in (False, True):
            values = {f"window.{key}": enabled}
            if key == "shadow":
                values.update({"window.shadow_range": 28, "window.shadow_power": 2, "window.shadow_color": "#080910ff"})
            if key == "dim_inactive":
                values["window.dim_strength"] = .65
            yield f"{key}-{'on' if enabled else 'off'}", values
    yield "borders", {"window.border": 5, "window.border_angle": 90}
    yield "tabs", {"window.groupbar.active": "#38d9de", "window.groupbar.inactive": "#b669ff"}
    yield "palette", {}


def capture(scene, name, output):
    png = scene.scratch / "still.png"
    subprocess.run(["grim", "-o", scene.monitor["name"], str(png)], env=scene.env, check=True, timeout=3)
    with Image.open(png) as shot:
        # Crop the nested bed's bar and keep a 16:9 crop around the sample windows.
        width, height = shot.size
        margin = round(height * .08)
        edge = round(width * .08)
        shot = shot.crop((edge, margin, width - edge, height - margin))
        shot.resize((480, 270), Image.Resampling.LANCZOS).save(output / f"{name}.webp", quality=86)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deck", default="golden-era")
    parser.add_argument("--match", default="", help="capture only names containing this text")
    args = parser.parse_args()
    runtime = Path(os.environ["XDG_RUNTIME_DIR"])
    if os.environ.get("TOPSHELF_TESTBED") != "1" or not (runtime / "topshelf-testbed.env").is_file():
        parser.error("run this inside the isolated Top Shelf testbed")
    output = LB / "customize/previews/windows"
    output.mkdir(parents=True, exist_ok=True)
    base = deck.resolve(args.deck, use_overrides=False)
    with tempfile.TemporaryDirectory() as path, ExitStack() as main_stack:
        scratch = Path(path)
        scene = Scene(main_stack, os.environ.copy(), scratch)
        if scene.monitor["name"] != "TS-1" or scene.monitor["hardwareDetails"]["backend"] != "headless":
            parser.error("the focused test output must be headless TS-1")
        scene.wallpaper(base, layer="Bottom")
        scene.ctl("dispatch", f"hl.dsp.cursor.move({{ x = {scene.x + 4}, y = {scene.y + 4} }})")
        scene.rule(BACK, .15, .20)
        scene.rule(FRONT, .40, .31)
        for name, values in appearances():
            if args.match not in name:
                continue
            appearance = copy.deepcopy(base)
            for key, value in values.items():
                deck.set_path(appearance, key, value)
            scene.apply(appearance)
            with ExitStack() as clients:
                scene.stack = clients
                scene.wait_for(BACK, scene.open(BACK, appearance["palette"]))
                time.sleep(.35)
                front = (scene.open_popup(FRONT)
                         if name.startswith("blur_popups-") else scene.open(FRONT, appearance["palette"]))
                scene.wait_for(FRONT, front)
                selector = scene.selector(FRONT)
                if name.startswith("motion-"):
                    time.sleep(.04)
                elif name.startswith(("wobble-", "motion_blur-")):
                    time.sleep(.35)
                    scene.move(FRONT, .47, .34)
                    time.sleep(.05)
                else:
                    if name == "tabs":
                        scene.ctl("eval", "hl.config({ group = { groupbar = { gradients = true } } })")
                        scene.ctl("dispatch", f'hl.dsp.group.toggle({{window = "{selector}"}})')
                        scene.ctl("dispatch", f'hl.dsp.group.toggle({{window = "{scene.selector(BACK)}"}})')
                        scene.ctl("dispatch", f'hl.dsp.group.lock({{window = "{scene.selector(BACK)}", action = "lock"}})')
                    elif name.startswith("blur_special-"):
                        scene.ctl("dispatch", f'hl.dsp.window.move({{window = "{selector}", workspace = "special:sample", follow = false}})')
                        scene.ctl("dispatch", 'hl.dsp.workspace.toggle_special("sample")')
                    time.sleep(.45)
                capture(scene, name, output)
            time.sleep(.24)
            print(f"captured {name}", flush=True)


if __name__ == "__main__":
    main()
