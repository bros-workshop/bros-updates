"""Check picker choices and native current-value readback in an isolated home."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import Event
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


sys.path.insert(0, str(ROOT / "lingo/lib"))
try:
    from lingo import setting_catalog as catalog, settings, values
finally:
    sys.path.pop(0)


def settles(check):
    """A lookup has a time limit, and a busy computer can run past it: ask again before calling it wrong."""
    for _ in range(10):
        try:
            if check():
                return True
        except (StopIteration, IndexError, ValueError):
            pass
    return False


def check_mouse_reader():
    """A cold Fluid reader can take longer than a directory lookup."""
    row = catalog.key(catalog.load(), "mouse", "adhd.preset")
    def marked_after(delay):
        release = Event()

        def read(_):
            release.wait(delay)
            return {row["key"]: "afterglow"}

        with patch.object(catalog, "_read_current_values", read), patch.object(values, "_local_cache", {}):
            try:
                labels = settings.describe("list", "mouse", row)
                return [label for label in labels if "·  current" in label]
            finally:
                release.set()

    marked = marked_after(0.5)
    assert len(marked) == 1 and "High Noon" in marked[0], marked
    assert not marked_after(20), "A stalled read must leave every preset unmarked"


def check_pet_reader(bro, home):
    with patch.object(values, "local_values", return_value=[]):
        assert catalog.current_values("desktop-pet", catalog.load()["areas"]["desktop-pet"]) == {}
    # Compare the typed defaults with the owner's untouched settings.
    # Screen awareness is a JSON boolean. The height is a choice label.
    fresh = json.loads(bro("desktop-pet", "get"))
    index = catalog.load()
    rows = index["areas"]["desktop-pet"]["keys"].values()
    defaults = {row["actions"]["get"][-1]: row["default"] for row in rows}
    assert {"interactivity", "screen_awareness", "height"} <= defaults.keys()
    for key, default in defaults.items():
        assert type(default) is type(fresh[key]) and default == fresh[key], key

    pet = home / ".config/hyprbro/bruddy.json"
    pet.parent.mkdir(parents=True, exist_ok=True)
    # The pet saves a switch as on or off and a slider as a number.
    spoken = {"true": "on", "false": "off"}

    def listed(row):
        """What Bro's list says this setting is now."""
        lines = bro("list", "little", "bro", row["key"]).splitlines()
        if not row["values"]:
            return lines[0].rsplit("  ·  ", 1)[1].removesuffix(" now")
        value = next(line for line in lines if line.endswith("  ·  current"))
        value = value.split(". ", 1)[1].removesuffix("  ·  current")
        return spoken.get(value, value)

    saved = {}
    for row in rows:
        key = row["actions"]["get"][-1]
        original = bro("desktop-pet", "get", key).strip()
        offered = [spoken.get(v, v) for v in row["values"]] or [row["minimum"], row["maximum"]]
        saved[key] = next(v for v in offered if str(v) != original)
    pet.write_text(json.dumps(saved))

    def overview_agrees():
        overview = {}
        for line in bro("list", "little", "bro").splitlines()[1:]:
            name, now, _ = line.split(". ", 1)[1].split("  ·  ")
            now = now.removesuffix(" now")
            overview[name.replace("-", "_").replace(" ", "_")] = spoken.get(now, now)
        return overview.items() >= {key: str(value) for key, value in saved.items()}.items()

    for row in rows:
        key = row["actions"]["get"][-1]
        assert bro("desktop-pet", "get", key).strip() == str(saved[key]), key
        assert settles(lambda: listed(row) == str(saved[key])), key
    assert settles(overview_agrees)
    pet.write_text(json.dumps({"height": "500", "screen_awareness": False, "games": ["show"]}))
    for row in rows:
        key = row["actions"]["get"][-1]
        if key in ("height", "screen_awareness", "games"):
            assert settles(lambda: listed(row) == bro("desktop-pet", "get", key).strip()), key


def check_live_lists():
    for area, snapshot in [("keyboard", {"keyboard": {"layout": "de"}}),
                           ("clock", {"clock.zone": "Europe/Berlin", "clock.internet": True,
                                      "clock.time": "2026-12-25 17:03", "clock.bar": "HH:mm"})]:
        with patch.object(values, "_local_cache", {}), patch.object(subprocess, "run") as run:
            run.return_value.stdout = json.dumps(snapshot)
            lines = "\n".join(settings.describe("list", area))
            assert "unavailable now" not in lines and ("de now" if area == "keyboard" else "Europe/Berlin now") in lines, lines
            assert run.call_count == 1 and run.call_args.args[0] == [ROOT / "core/libexec" / ("bro-" + area), "get"]


def main():
    check_live_lists()
    check_mouse_reader()
    with tempfile.TemporaryDirectory(prefix="bro-setting-catalog-") as directory:
        home = Path(directory)
        env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "HYPRBRO_NO_LIVE": "1",
               "HYPRBRO_NO_STATE_WRITE": "1", "LC_ALL": "C.UTF-8"}

        def bro(*argv):
            return subprocess.run([ROOT / "bin/bro", *argv], cwd=ROOT, env=env,
                                  capture_output=True, text=True, check=True, timeout=60).stdout

        check_pet_reader(bro, home)
        assert settles(lambda: "none  ·  current" in bro("set", "lock", "slide"))
        assert settles(lambda: "off  ·  current" in bro("set", "sound", "pack"))
        assert bro("get", "power", "keep").strip() == "[]"
        assert bro("get", "power", "thermal").strip() == "false"
        old = bro("get", "saver", "ac.idle").strip()
        bro("set", "saver", "ac.idle", "300.5")
        assert bro("get", "saver", "ac.idle").strip() == "300.5"
        bro("reset", "saver", "ac.idle")
        assert bro("get", "saver", "ac.idle").strip() == old
        for area, key, changed, default in (("saver", "chill", "skip", "half"),
                                           ("saver", "power key", "logind", "menu"),
                                           ("power", "hover", "simple", "dial")):
            bro("set", area, *key.split(), changed)
            assert bro("get", area, *key.split()).strip() == changed
            bro("reset", area, *key.split())
            assert bro("get", area, *key.split()).strip() == default
        bro("set", "arcade", "volume", "3")
        bro("reset", "arcade", "volume")
        assert bro("get", "arcade", "volume").strip() == "2"
        installed = home / ".local/state/hyprbro/installed"
        installed.mkdir(parents=True, exist_ok=True)
        (installed / "fluid").write_text("time=test\n")
        bro("set", "plasma", "look", "silk")
        bro("set", "plasma", "brush", "2")
        bro("set", "plasma", "swirl", "90")
        bro("reset", "plasma", "swirl")
        assert bro("get", "plasma", "swirl").strip() == "8"
        assert bro("get", "plasma", "look").strip() == "silk"
        assert float(bro("get", "plasma", "brush")) == 2
        bro("reset", "the", "plasma", "brush", "size")
        assert float(bro("get", "plasma", "brush")) == 0.3
        bro("reset", "plasma", "look")
        assert bro("get", "plasma", "look").strip() == "classic"
        # Display names may change while saved IDs and older sentences keep working.
        for spelling in (("high", "noon"), ("High-Noon",), ("high_noon",), ("afterglow",)):
            bro("set", "mouse", "adhd.preset", *spelling)
            assert bro("get", "mouse", "adhd.preset").strip() == "afterglow"
            assert settles(lambda: "High Noon  ·  current" in bro("list", "mouse", "adhd.preset"))
        bro("set", "mouse", "adhd.fold-back", "1.25")
        assert settles(lambda: "1.25 now" in bro("list", "mouse", "adhd.fold-back"))
        assert "·  current" not in bro("list", "mouse", "adhd.preset")
        bro("adhd", "cap", "skyline")
        assert bro("get", "mouse", "adhd.cap").strip() == "skyline"
        bro("reset", "mouse", "adhd.preset")
        assert bro("get", "mouse", "adhd.preset").strip() == "cruise"
        bro("deck", "ride", "golden-era", "--no-hooks")
        bro("set", "wallpaper", "follow", "deck", "off")
        bro("set", "wallpaper", "mode", "variants")
        bro("set", "style", "palette", "deck")
        overrides = home / ".config/hyprbro/deck-overrides.json"
        saved = json.loads(overrides.read_bytes())
        assert saved["all"]["wallpapers"]["mode"] == "variants"
        assert saved["all"]["noctalia"]["palette"] == "deck"
        bro("reset", "wallpaper", "mode")
        bro("reset", "style", "palette")
        bro("reset", "wallpaper", "follow", "deck")
        assert "wallpapers" not in json.loads(overrides.read_bytes())["all"]
        assert "follow_deck" not in json.loads((overrides.parent / "wallpapers.json").read_bytes())
        for group, preset in (("shape", "pill"), ("glass", "frosted"), ("wobble", "jelly"), ("glow", "neon")):
            before = bro("get", "windows", group, "preset")
            bro("set", "windows", group, "preset", preset)
            assert bro("get", "windows", group, "preset").strip() == preset
            bro("reset", "window", group, "preset")
            assert bro("get", "windows", group, "preset") == before
        if os.access(ROOT / "bouncer/build/bouncer", os.X_OK):
            bro("set", "lock", "zalgo")
            assert settles(lambda: "zalgo  ·  current" in bro("set", "lock", "slide"))
            assert bro("lock", "get", "slide_effect").strip() == "zalgo"
        else:
            print("Native Bouncer readback skipped because the checkout has no built binary.")
        print("Settings report current pet, lock, sound, and power values.")


if __name__ == "__main__":
    main()
