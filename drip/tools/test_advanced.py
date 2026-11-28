"""Installed advanced settings regression, invoked by run_tests.sh in its disposable home."""
import json
import os
import pwd
from pathlib import Path
import shutil
import subprocess
import sys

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
    run(BRO, "deck", "ride", "golden-era", "--only", "drip")
    print("12 installed controls set, read, applied to Lua and reset. Invalid writes preserved the fragment.")


if __name__ == "__main__":
    main()
