"""Compare the idle stage for every lock choice against its effective current value.

Run inside the isolated Studio layout world. Also compare all five poses for
options whose candidate has no visible idle difference.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
from pathlib import Path
import sys
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from model import Catalog, LOCK_STATES, options, render_lock


def pixels(opt, value, state):
    try:
        filename = render_lock(page, opt, value, state)["image"]
    except ValueError as error:
        choice = next((c for c in opt.get("choices", []) if c["value"] == value), {})
        poster = choice.get("preview", {})
        filename = poster.get("idle") or poster.get("image")
        if not filename:
            raise AssertionError((opt["key"], value, state, str(error))) from error
        print("owner still", opt["key"], value, state, str(error), flush=True)
    with Image.open(filename) as image:
        return hashlib.sha256(image.convert("RGB").tobytes()).digest()


if __name__ == "__main__":
    catalog = Catalog()
    page, path = catalog.get("bouncer")
    local = catalog.local(page)
    count = 0
    for raw in options(page):
        if not raw.get("choices"):
            continue
        opt = catalog.render_option(page, path, raw, local)
        current = opt["current"]
        reference = {}
        for choice in opt["choices"]:
            value = choice["value"]
            count += 1
            for state in LOCK_STATES:
                if state not in reference:
                    reference[state] = pixels(opt, current, state)
                if value == current or pixels(opt, value, state) != reference[state]:
                    print(opt["key"], repr(value), "current" if value == current else state, flush=True)
                    break
                if state == "idle":
                    print("no visible idle difference:", opt["key"], repr(value), flush=True)
            else:
                print("no visible difference in any state:", opt["key"], repr(value), flush=True)
                # Automatic settings can legitimately resolve to an explicit choice.
                alternate = {"background": "prism", "ambient": "bokeh", "clock_format": "12h"}.get(opt["key"])
                if alternate is not None:
                    assert pixels(opt, alternate, "idle") != reference["idle"], (opt["key"], alternate)
                    print("different from explicit baseline:", alternate, flush=True)
    print("checked", count, "choices", flush=True)
