#!/usr/bin/python3 -IB
"""The Shortcuts overlay (hypr/scripts/shortcuts.py) against the registry's format 2 data.

No compositor and no window: the overlay's pure helpers are imported (GTK is only imported, never started), and a
real registry dump is produced by plain lua5.4 with a stub `hl`. Run: tools/testguard run python3 -IB hypr/test/t_shortcut_overlay.py
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import importlib.util
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
passed = failed = 0


def check(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print(f"FAIL: {name} {extra}")


spec = importlib.util.spec_from_file_location("shortcuts_overlay", os.path.join(REPO, "hypr/scripts/shortcuts.py"))
ov = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ov)

# A real dump: base config + every component's binds, from the registry under a stub hl.
LUA = r'''
local repo, tmp = ...
package.path = repo .. "/hypr/?.lua;" .. package.path
local Stub = dofile(repo .. "/hypr/tools/shortcut_stub.lua")
local G = dofile(repo .. "/hypr/tools/gen-shortcut-classic.lua")
HyprShortcutsPaths = { overrides = tmp .. "/none.lua", state = tmp .. "/state", verify = true, config_dir = repo .. "/hypr/config" }
Stub.new(); Stub.set_globals()
dofile(repo .. "/hypr/config/shortcuts.lua")
dofile(repo .. "/hypr/config/binds.lua")
for _, c in ipairs(G.COMPONENTS) do assert(load(G.fragment_text(repo, c), "@" .. c.file))() end
HyprShortcuts.add_alias("window.close#w", "SUPER + ALT + Q")
HyprShortcuts.apply_added()
io.write(HyprShortcuts.dump())
'''

with tempfile.TemporaryDirectory(dir=os.environ["HYPRBRO_TEST_SANDBOX"]) as tmp:
    out = subprocess.run(["lua5.4", "-", REPO, tmp], input=LUA, capture_output=True, text=True, timeout=60)
    check("the registry produced a dump", out.returncode == 0 and out.stdout.startswith("{"), out.stderr[-300:])
    data = json.loads(out.stdout)

    # ids: slot ids contain '#', never the " #" duplicate marker
    binds = data["binds"]
    check("every row has a slot id", all(b.get("slot") == b["id"] for b in binds if not b.get("added")))
    check("no row id has a space-hash", all(" #" not in b["id"] for b in binds))
    check("a '#' id goes through the repl quoting unchanged", ov.lua_str("window.close#w") == '"window.close#w"')

    # families and rows still build from slot-id data
    rows = ov.build_rows(data, ov.Describer())
    check("rows build", len(rows) > 20)
    help_keys = [c for r in rows for c in r.chips if c.entries[0].get("slot") == "shortcuts.overlay"]
    check("one question mark opens Shortcuts", [c.words() for c in help_keys] == ["Super + ?"])
    moved = ov.Chip([dict(help_keys[0].entries[0], effective="ALT + slash")])
    check("a remap keeps the actual key", moved.words() == "Alt + /" and moved.original_words() == "Super + ?")
    titles = [r.meaning.title for r in rows]
    check("the close row has both of its keys", any(len(r.chips) >= 2 and "lose" in r.meaning.title for r in rows), titles[:5])
    check("a retired second key is not shown", not [r.meaning.title for r in rows if len(r.chips) > 1
          and any(c.words() == "No key" for c in r.chips)])
    check("workspace number keys form a family",
          any(c.family and len(c.entries) >= 3 for r in rows for c in r.chips))

    # "Restore original" goes to the edition default, not to the classic key
    e = dict(next(b for b in binds if b["id"] == "apps.editor"))
    check("the editor has no key", ov.default_keys(e) == "")
    check("WordCraft appears on the card", "Open WordCraft" in titles)
    e.pop("no_default", None)
    e["edition_default"] = "ALT + N"
    check("a moved default is what restore means", ov.default_keys(e) == "ALT + N")
    check("... and the classic key is still `original`", e["original"] == "SUPER + T")
    e["edition_default"] = None
    check("a shortcut with no default key restores to nothing", ov.default_keys(e) == "")
    chip = ov.Chip([dict(e, changed=True)])
    check("the 'originally' words say so", chip.original_words() == "no key")
    check("a flagged no-default entry restores to nothing even without edition_default",
          ov.default_keys({"original": "SUPER + H", "no_default": True}) == "")
    check("an old registry (no edition fields) still means `original`", ov.default_keys({"original": "SUPER + Q"}) == "SUPER + Q")

    # an extra key's meaning follows its target's own keys
    alias = next(b for b in binds if b.get("added"))
    check("an extra key says which slot it is for", alias["target"] == "window.close#w", alias.get("target"))
    check("... and that slot's classic keys", alias.get("target_original") == "SUPER + W")
    meaning = ov.Describer().describe(alias)
    check("... so it is described like the close key", "lose" in meaning.title, meaning.title)

    # bro runs many things: each gets its own name, never the first app that also starts with bro
    names = {b.get("slot"): ov.Describer().describe(b).title for b in binds}
    for slot, title in (("toggles.open", "Open Toggles"), ("hardware.open", "Open Hardware"), ("session.lock", "Lock the screen"),
                        ("studio.open", "Open BrOS Studio")):
        check(f"{slot} is called {title}", names.get(slot) == title, names.get(slot))

    # each row is filed where a person would look for it
    rows = {r.meaning.title: r.meaning.category for r in ov.build_rows(data, ov.Describer())}
    for title, section in (("Peace Out (power menu)", "system"), ("Peace Out (power key)", "system"),
                           ("Zone out now (screensaver, then the lock)", "system"),
                           ("Carry window left to monitor or workspace", "windows"),
                           ("Carry window to the adjacent workspace", "windows"),
                           ("Send window to monitor 1–3, or workspace 1–3 without it", "windows")):
        check(f"{title} is under {section}", rows.get(title) == section, rows.get(title))

    dump = {"description": "Peace Out (power menu)", "action": "exec_cmd", "args": ["/lib/hyprbro-peace"], "original": "SUPER + ALT + C"}
    check("a described key never shows its command", ov.Describer().describe(dump).subtitle == "")
    dump = {"action": "exec_cmd", "args": ["$HOME/.local/bin/bro unbail"], "description": "Unbail", "original": "SUPER + U"}
    check("... nor another bro app's words", ov.Describer().describe(dump).subtitle == "", ov.Describer().describe(dump).subtitle)

    # notes saved against chord ids follow their shortcut to its slot id
    notes_path = os.path.join(tmp, "notes.json")
    with open(notes_path, "w") as fh:
        json.dump({"notes": {"SUPER + Q": {ov.note_key("SUPER + Q"): "Quit"}}}, fh)
    store = ov.NoteStore(__import__("pathlib").Path(notes_path))
    store.adopt_legacy(binds)
    check("an old note is copied to the slot id", store.get("window.close", "SUPER + Q") == "Quit", store.notes)
    check("(the note for the second close key is not invented)", store.get("window.close#w", "SUPER + W") is None)
    check("... and the old one stays", "SUPER + Q" in store.notes)

print(f"overlay: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
