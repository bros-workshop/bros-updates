"""Installed advanced settings regression, invoked by run_tests.sh in its disposable home."""
import json
import os
import pwd
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from unittest.mock import patch

from PIL import Image, ImageChops

ROOT = Path(os.environ["HYPRBRO_ROOT"])
HOME = Path.home()
BRO = ROOT / "bin/bro"
MODEL = ROOT / "studio/model.py"
FRAGMENT = HOME / ".config/hypr/hyprbro/60-drip.lua"
PAGE = HOME / ".local/share/hyprbro/customize/drip.json"


def run(*args, valid=True):
    result = subprocess.run(args, capture_output=True, text=True)
    if valid != (result.returncode == 0):
        raise AssertionError(f"{args}: {result.stdout}{result.stderr}")
    return result.stdout


def check_fire_preview(colors):
    preview = ROOT / "drip/customize"
    harness = HOME / ".local/share/hyprbro/drip/preview-harness"
    with Image.open(preview / "previews/fire-zalgo.jpg") as reference:
        reference = reference.convert("RGB")

    def check_fallback(image):
        assert image.size == reference.size
        assert ImageChops.difference(image.convert("RGB"), reference).getbbox() is None

    # The shader draws are tested separately. Exercise the installed Studio
    # command with a failing renderer so the result does not depend on GPU speed.
    called = harness.with_suffix(".called")
    real_harness = harness.rename(harness.with_suffix(".real"))
    try:
        harness.write_text('#!/bin/sh\ntouch "$0.called"\nexit 1\n')
        harness.chmod(0o755)
        candidate = json.loads(run(sys.executable, MODEL, "candidate", "drip", "fire_colors", json.dumps(colors)))
        assert called.is_file()
        with Image.open(candidate["image"]) as image:
            assert image.format == "PNG"
            check_fallback(image)
    finally:
        called.unlink(missing_ok=True)
        real_harness.replace(harness)

    render = runpy.run_path(str(preview / "preview-fire.py"))["render"]
    with patch("time.monotonic", side_effect=[100, 100.25]), \
            patch("subprocess.run", side_effect=subprocess.TimeoutExpired("preview-harness", 1.5)) as launch:
        with render(colors, HOME / "candidate.png") as image:
            check_fallback(image)
        # Input preparation uses 0.25 seconds of the 1.75-second render budget.
        assert launch.call_count == 1 and launch.call_args.kwargs["timeout"] == 1.5


def check_fire():
    # Resolve these as data. Treat executing a spoken sentence as running its command.
    sys.path.insert(0, str(ROOT / "lingo/lib"))
    from lingo import catalog, grammar

    cat = catalog.load()
    for sentence, expected in (
        ("make the fire cyan and magenta", ["fx", "set", "fire_colors", '["#38d9de","#ff3fd1"]']),
        ("set fire colors to hot pink and #00E8FF", ["fx", "set", "fire_colors", '["#ff3f9e","#00e8ff"]']),
        ("make the fire rainbow", ["fx", "set", "fire", "rainbow"]),
        ("make the fire deck colors", ["fx", "set", "fire", "palette"]),
    ):
        matches, status = grammar.resolve(sentence, cat, fuzzy=False)
        assert status == "ok" and matches[0].argv == expected, sentence

    def get(key):
        return json.loads(run(BRO, "drip", "get", key))

    zalgo = ["#00e8ff", "#ff2bd6"]
    assert get("fire") == "rainbow"
    assert "fire = [==[rainbow]==]" in FRAGMENT.read_text()
    run(BRO, "deck", "set", "--no-apply", "drip.fire", "inferno")
    run(BRO, "deck", "ride", "current", "--only", "drip")
    assert get("fire") == "inferno"
    assert "fire = [==[inferno]==]" in FRAGMENT.read_text()
    run(BRO, "drip", "unset", "fire")
    assert get("fire") == "rainbow"
    run(BRO, "deck", "ride", "zalgo", "--only", "drip", "--yes")
    assert get("fire") == zalgo and get("fire_style") == "custom"
    assert "fire = [==[#00e8ff #ff2bd6]==]" in FRAGMENT.read_text()
    assert get("close") == "glitch-out"

    # A legacy personal selection beats the new Zalgo default after a re-ride.
    run(BRO, "deck", "set", "--no-apply", "drip.fire", "palette")
    run(BRO, "deck", "ride", "current", "--only", "drip")
    assert get("fire") == "palette"

    run(sys.executable, MODEL, "set", "drip", "fire", '"rainbow"')
    assert get("fire") == "rainbow"
    colors = ["#00e8ff", "#ffaa33", "#33ff11", "#ff2bd6"]
    run(sys.executable, MODEL, "set", "drip", "fire_colors", json.dumps(colors))
    assert get("fire") == colors and get("fire_style") == "custom"
    assert "fire = [==[" + " ".join(colors) + "]==]" in FRAGMENT.read_text()
    before = FRAGMENT.read_bytes()
    for invalid in (colors[:1], colors + ["#ffffff"], ["#abcd", "#ffffff"], ["#000000ff", "#ffffff"]):
        run(sys.executable, MODEL, "set", "drip", "fire_colors", json.dumps(invalid), valid=False)
    assert FRAGMENT.read_bytes() == before and get("fire") == colors
    check_fire_preview(zalgo)
    assert get("fire") == colors
    run(sys.executable, MODEL, "unset", "drip", "fire")
    assert get("fire") == zalgo
    run(BRO, "deck", "ride", "golden-era", "--only", "drip")
    assert get("fire") == "rainbow" and get("glitch_opt_in") is False


def check_app_undo():
    # Files explicitly chooses today's inherited effect. Player is hidden,
    # and Browser uses the original one-word rule format.
    base = {"Files": {"open": "stardust", "close": "burn"}, "Player": {"close": "shatter"}}
    saved = {"Files": {"open": "stardust", "close": None}, "Browser": "shatter", "Player": None}
    name = "drip-inheritance"
    path = HOME / ".config/hyprbro/decks" / f"{name}.json"
    path.write_text(json.dumps({"name": name, "extends": "golden-era", "drip": {"per_app": base}}))
    run(BRO, "deck", "ride", name, "--only", "drip")
    run(BRO, "deck", "set", "--no-apply", "drip.per_app", json.dumps(saved))
    run(BRO, "deck", "ride", "current", "--only", "drip")
    pages = json.loads(run(sys.executable, MODEL, "model", "--structure"))["pages"]
    drip = next(p for p in pages if p["id"] == "drip")
    snap = next(o for s in drip["sections"] for o in s["options"] if o["key"] == "per_app")
    assert snap["undo_value"]["overrides"] == saved
    run(sys.executable, MODEL, "unset", "drip", "per_app")
    run(sys.executable, MODEL, "set", "drip", "per_app", json.dumps(snap["undo_value"]))
    for bad in ({"bad;class": None}, {"Files": {"bogus": None}}, {"Files": {"open": "broken"}}):
        run(sys.executable, MODEL, "set", "drip", "per_app",
            json.dumps({"_restore": True, "overrides": bad}), valid=False)
    stored = json.loads((HOME / ".config/hyprbro/deck-overrides.json").read_text())
    assert stored["decks"][name]["drip"]["per_app"] == saved
    base["Files"]["open"] = "portal"
    path.write_text(json.dumps({"name": name, "extends": "golden-era", "drip": {"per_app": base}}))
    run(BRO, "deck", "ride", "current", "--only", "drip")
    rules = json.loads(run(BRO, "drip", "get", "per_app"))
    assert rules == {"Files": {"open": "stardust"}, "Browser": "shatter"}, rules
    run(sys.executable, MODEL, "unset", "drip", "per_app")


def main():
    if os.environ.get("HYPRBRO_NO_LIVE") != "1" or HOME == Path(pwd.getpwuid(os.getuid()).pw_dir):
        sys.exit("Use the isolated Drip test home.")
    run(BRO, "deck", "ride", "golden-era", "--only", "drip")
    options = {o["key"]: o for s in json.loads(PAGE.read_text())["sections"] for o in s["options"]}
    cue = HOME / "My burn ]==] cue.wav"
    shutil.copyfile(ROOT / "drip/assets/fwoosh-default.wav", cue)
    picks = {"sound_file": "~/" + cue.name, "sound_volume": 1.35,
             "open_duration": .65, "close_duration": 2.25, "exclude_class": r"^org\.example$",
             "exclude_title": "Task; Done|x]==", "min_size": 213, "max_concurrent": 2,
             "blur": False, "refraction": False, "keep_popin": True, "open_fullscreen": True}
    original = json.loads(run(BRO, "drip", "get"))
    for key in picks:
        assert original[key] == options[key]["default"], key
        if key != "sound_file":
            assert f'hl.get_config("plugin.drip.{key}")' not in FRAGMENT.read_text(), key
    for key, value in picks.items():
        run(sys.executable, MODEL, "set", "drip", key, json.dumps(value))
        assert json.loads(run(BRO, "drip", "get", key)) == value, key
    # Evaluate the actual generated Lua, including long-bracket delimiter edge cases.
    test_lua = HOME / "check-drip-config.lua"
    test_lua.write_text("""
local config = {}
HyprBro = {paths_used = {}, plugin_path = function() return "test.so" end}
hl = {plugin = {load = function() end}, get_config = function() return false end,
      config = function(update) for k,v in pairs(update.plugin.drip) do config[k] = v end end}
dofile(arg[1])
for i = 2,#arg,2 do assert(tostring(config[arg[i]]) == arg[i+1], arg[i]) end
""")
    expected = []
    for key, value in picks.items():
        expected.extend((key, str(value).lower() if type(value) == bool else str(value)))
    run("lua", test_lua, FRAGMENT, *expected)
    assert json.loads(run(BRO, "drip", "get", "glitch_opt_in")) == original["glitch_opt_in"]
    assert json.loads(run(BRO, "drip", "get", "less_motion")) == original["less_motion"]
    before = FRAGMENT.read_bytes()
    broken = HOME / "fake.wav"
    broken.write_text("unreadable as audio")
    for key, bad in (("sound_volume", 2.01), ("open_duration", -1), ("close_duration", 10.1),
                     ("min_size", 1.2), ("max_concurrent", 0), ("exclude_title", "["),
                     ("exclude_class", "("), ("sound_file", str(broken)), ("refraction", "sometimes")):
        run(sys.executable, MODEL, "set", "drip", key, json.dumps(bad), valid=False)
    assert FRAGMENT.read_bytes() == before
    for key in picks:
        run(sys.executable, MODEL, "unset", "drip", key)
    assert json.loads(run(BRO, "drip", "get")) == original
    reset = FRAGMENT.read_text()
    for key in picks.keys() - {"sound_file"}:
        assert f'hl.get_config("plugin.drip.{key}")' not in reset, key
    assert "fwoosh-default.wav" in reset
    personal_cue = HOME / ".local/share/hyprbro/drip/fwoosh.wav"
    shutil.copyfile(cue, personal_cue)
    run(sys.executable, MODEL, "set", "drip", "sound_file", json.dumps(picks["sound_file"]))
    run(sys.executable, MODEL, "set", "drip", "sound_file", '""')
    run("lua", test_lua, FRAGMENT, "sound_file", str(personal_cue))
    personal_cue.unlink()
    run(BRO, "deck", "ride", "current", "--only", "drip")
    assert "fwoosh-default.wav" in FRAGMENT.read_text()
    # Empty is a real owner value. Resetting the field separately restores inheritance.
    inherited = {key: picks[key] for key in ("sound_file", "exclude_class", "exclude_title")}
    folder = HOME / ".config/hyprbro/decks"
    folder.mkdir(parents=True, exist_ok=True)
    fixture = {"name": "drip-native-fixture", "extends": "golden-era", "drip": inherited}
    (folder / "drip-native-fixture.json").write_text(json.dumps(fixture))
    run(BRO, "deck", "ride", fixture["name"], "--only", "drip")
    for key, parent in inherited.items():
        run(sys.executable, MODEL, "set", "drip", key, '""')
        assert json.loads(run(BRO, "drip", "get", key)) == "", key
        run(sys.executable, MODEL, "unset", "drip", key)
        assert json.loads(run(BRO, "drip", "get", key)) == parent, key
    check_app_undo()
    run(BRO, "deck", "ride", "golden-era", "--only", "drip")
    check_fire()
    print("Fire style, four-stop picker, preview, inherited Zalgo colors and existing override verified.")
    print("12 installed controls set, read, applied to Lua and reset. Invalid writes preserved the fragment.")


if __name__ == "__main__":
    main()
