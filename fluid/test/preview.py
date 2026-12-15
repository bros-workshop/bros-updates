"""Exercise the installed Studio page and public commands inside the offline test HOME."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from PIL import Image, ImageChops

home = Path.home()
root = Path(os.environ["HYPRBRO_ROOT"])
bro = root / "bin/bro"
page = json.loads((home / ".local/share/hyprbro/customize/fluid.json").read_text())
options = {o["key"]: o for section in page["sections"] for o in section["options"]}


def settings():
    return {p: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).digest())
            for base in (home / ".config", home / ".local/state") for p in base.rglob("*") if p.is_file()}


def shot(key, value, alias="fluid"):
    path = home / "candidate.png"
    path.unlink(missing_ok=True)
    argv = options[key]["preview"]["argv"]
    assert argv == ["bro", "fluid", "preview", "{key}", "{value}", "--output", "{output}"]
    before = time.monotonic()
    subprocess.run([bro, alias, "preview", key, str(value), "--output", path], check=True)
    elapsed = time.monotonic() - before
    with Image.open(path) as image:
        assert image.format == "PNG" and image.size == (384, 216)
        return image.convert("RGB"), elapsed


def delta(a, b):
    diff = ImageChops.difference(a, b)
    return sum(count for value, count in enumerate(diff.convert("L").histogram()) if value > 3)


before = settings()
get = page["store"]["get"]
assert get == ["bro", "fluid", "get", "--json"]
facts = json.loads(subprocess.check_output([bro, *get[1:]]))
for key in ("look", "brush", "swirl", "linger", "brightness"):
    owner = subprocess.check_output([bro, "fluid", "get", key], text=True).strip()
    assert facts[key] == (owner if key == "look" else float(owner))
for key in ("brush", "swirl", "linger", "brightness"):
    low, t1 = shot(key, options[key]["min"])
    high, t2 = shot(key, options[key]["max"])
    again, t3 = shot(key, options[key]["max"], "plasma")
    changed = delta(low, high)
    assert changed > 1000 and high.tobytes() == again.tobytes()
    print(f"{key}: {changed} changed pixels; {1000*t1:.0f}/{1000*t2:.0f}/{1000*t3:.0f} ms")

looks = json.loads(subprocess.check_output([bro, "fluid", "looks", "--json"]))
offered = {c["value"]: c for c in options["look"]["choices"]}
assert offered.keys() == {look["name"] for look in looks} == {"classic", "silk", "storm", "ink", "neon"}
for look in looks:
    choice = offered[look["name"]]
    assert (choice["label"], choice["help"]) == (look["title"], look["blurb"])
    assert Path(choice["preview"]["image"].replace("{root}", str(root))) == Path(look["image"])
for key in ("brush", "swirl", "linger", "brightness"):
    assert options[key]["preview"]["stage"] == "plasma"
for asset in [item["image"] for item in looks] + [
    choice["preview"]["image"].replace("{root}", str(root)) for choice in options["enabled"]["choices"]
]:
    with Image.open(asset) as image:
        image.load()
        assert image.size == (960, 540)
assert before == settings()
