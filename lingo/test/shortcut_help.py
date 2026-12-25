#!/usr/bin/env python3
"""Search and key help follow the selected map without changing the saved catalog."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from lingo import catalog, keys, state, term, what


def row(slot, before, now, live=True):
    return {"slot": slot, "action_id": slot.split("#")[0], "original": before, "effective": now, "live": live,
            "args": ["/private/commands"], "source": "/private/config"}


def main():
    saved = catalog.load()
    before = json.dumps(saved.items)
    slots = [
        row("studio.open", "SUPER + SHIFT + X", "SUPER + S"),
        row("scratchpad.toggle", "SUPER + S", "", False),
        row("scratchpad.send", "SUPER + SHIFT + S", "", False),
        row("apps.editor", "SUPER + T", "SUPER + U"),
        row("shortcuts.overlay", "SUPER + slash", "ALT + slash"),
        row("window.close", "SUPER + Q", "SUPER + Q"),
        row("window.close#w", "SUPER + W", "SUPER + W", False),
        row("window.move.left", "SUPER + Left", "SUPER + H"),
        row("window.move.right", "SUPER + Right", "SUPER + Right"),
        row("workspace.previous", "SUPER + CONTROL + Left", "SUPER + CONTROL + Left"),
        row("workspace.next", "SUPER + CONTROL + Right", "SUPER + CONTROL + Right"),
        row("workspace.next#wheel", "SUPER + mouse_up", "CTRL + mouse_up"),
        row("window.opacity.10", "CONTROL + SHIFT + code:10", "ALT + I"),
        row("window.opacity.100", "CONTROL + SHIFT + code:19", "CONTROL + SHIFT + code:19"),
        row("apps.calculator", "SUPER + C", "SUPER + C"),
        row("apps.calculator#key", "XF86Calculator", "ALT + C"),
        row("", "SUPER + B", "SUPER + B"),
        row("bogus", "SUPER + 0", "ALT + X\nunsafe"),
        {"live": 1}, "bad", None,
    ]
    with patch.object(state, "hypr_sig", return_value=None), patch.object(state.subprocess, "run") as run:
        offline = keys.session_catalog(saved)
        assert offline.showing_defaults
        for chord, action in (("Super+S", "studio.open"), ("Super+T", "toggles.open"),
                              ("Super+Shift+H", "hardware.open"), ("Alt+I", "apps.browser"),
                              ("Alt+W", "apps.wordcraft"), ("Alt+E", "apps.files"), ("Alt+C", "apps.calculator")):
            assert [k["action"] for k in keys.exact_key(offline, chord)] == [action], chord
        for chord in ("Super+Shift+X", "Super+Z", "Super+Shift+S", "Super+W"):
            assert keys.exact_key(offline, chord) == [], chord
        assert keys.exact_key(offline, "Super+Q")[0]["action"] == "window.close"
        for key in ("super+/", "super+?", "super question mark", "super slash"):
            assert keys.exact_key(offline, key)[0]["chord"] == "SUPER + ?"
        run.assert_not_called()
    with patch.object(state, "hypr_sig", return_value="test"), patch.object(state.subprocess, "run") as run:
        for bad in ("", "[]", "{}", '{"binds":[1]}', '{"binds":"wrong"}'):
            run.return_value = subprocess.CompletedProcess([], 0, bad)
            assert keys.session_catalog(saved).showing_defaults
        run.return_value = subprocess.CompletedProcess([], 0, json.dumps({"binds": slots}))
        current = keys.session_catalog(saved)
        assert run.call_args.args[0][:5] == ["hyprctl", "--instance", "test", "repl",
                                            "return HyprShortcuts and HyprShortcuts.dump() or ''"]
    assert json.dumps(saved.items) == before
    assert "/private/" not in json.dumps(current.of_kind("key"))
    assert "unsafe" not in json.dumps(current.of_kind("key"))
    assert keys.exact_key(current, "super+s")[0]["action"] == "studio.open"
    assert keys.exact_key(current, "super + shift + x") == []
    assert keys.exact_key(current, "SUPER + W") == []
    assert keys.exact_key(current, "SUPER + Q")[0]["slot"] == "window.close"
    assert keys.exact_key(current, "Super+U")[0]["action"] == "apps.editor"
    assert keys.exact_key(current, "Super+H")[0]["slot"] == "window.move.left"
    assert keys.exact_key(current, "Super+Right")[0]["slot"] == "window.move.right"
    assert keys.exact_key(current, "super+ctrl+left")[0]["family"] == "workspace"
    assert keys.exact_key(current, "super+ctrl+left")[0]["chord"].endswith("Left/Right")
    assert keys.exact_key(current, "alt+i")[0]["summary"].endswith("10%")
    assert keys.exact_key(current, "alt+/")[0]["action"] == "shortcuts.overlay"
    assert keys.exact_key(current, "super+b")[0]["title"] == "Your shortcut"
    assert current.get("key:super+shift+x")["chord"] == "SUPER + S"
    assert current.get("key:super+w")["chord"] == "No shortcut"
    assert current.get("key:super+c")["chord"] == "SUPER + C"
    paint = term.Paint()
    with patch.object(state, "live_binds", return_value=[{"modmask": 64, "key": "S"}]):
        body, code = keys.render(current, ["super+s"], paint)
        body = "\n".join(body)
        assert not code and "customization" in body and "scratchpad" not in body and "ALT + /" in body
        assert keys.render(current, ["super+w"], paint)[1] == 1
        data, code = what.explain(current, ["SUPER+S"], paint, True)
        assert not code and json.loads(data[0])["action"] == "studio.open"
        assert what.explain(current, ["SUPER+SHIFT+X"], paint, True)[1] == 1
    print("OK live and offline key help, disabled slots, hand-set keys and family expansion")


if __name__ == "__main__":
    main()
