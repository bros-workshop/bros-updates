"""Run the overlay's exact Restore original request against the real registry with a stub compositor."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "hypr/scripts"))
import shortcuts as overlay

LUA = """
local repo, dir, owner, kind = ...
package.path = repo .. "/hypr/?.lua;" .. package.path
local stub = dofile(repo .. "/hypr/tools/shortcut_stub.lua")
local hl = stub.new()
stub.set_globals()
local path = dir .. "/overrides.lua"
HyprShortcutsPaths = {overrides=path, state=dir, verify=true, config_dir=repo .. "/hypr/config"}
dofile(repo .. "/hypr/config/shortcuts.lua")
local s = HyprShortcuts
for _, b in ipairs(assert(s.migrate.json_decode(%s))) do
    hl.bind(b.original, hl.dsp.exec_cmd("stub"), {action=b.id, since=b.no_default and 2 or nil})
    s.set(b.id, b.effective)
    if b.disabled then s.disable(b.id) end
end
-- A personal choice arrived *after* the editor opened.
if owner ~= "" then
    hl.bind(owner, hl.dsp.exec_cmd("stub"), {description="My notes"})
    if kind == "inactive" then s.disable(s.normalize(owner)) end
end
if kind == "stale" then s.set("test.first", "SUPER + B") end
if kind == "edition" then s.edition = 1 end
local saves, save = 0, s.save_overrides
s.save_overrides = function() saves = saves + 1; return save() end
local before = s.dump()
local result = assert(load(%s))()
io.write(s.json({before=before, after=s.dump(), saves=saves, result=result}))
"""


class RestoreTests(unittest.TestCase):
    def exercise(self, owner="", kind="", original="SUPER + T", family=False):
        entries = [dict(id="test.first", edition=2, original=original, edition_default=original,
                        disabled=kind == "off", effective="SUPER + U")]
        if kind == "unassigned":
            entries[0].update(no_default=True, edition_default="")
        if family:
            entries.append(dict(entries[0], id="test.second", original="SUPER + SHIFT + V",
                                edition_default="SUPER + SHIFT + V", effective="SUPER + M"))
        with tempfile.TemporaryDirectory() as tmp:
            def execute(code):
                script = LUA % (overlay.lua_str(json.dumps(entries)), overlay.lua_str(code))
                run = subprocess.run(["lua5.4", "-", str(REPO), tmp, owner, kind], input=script, text=True,
                                     capture_output=True, timeout=10)
                self.assertEqual(run.returncode, 0, run.stderr)
                state = json.loads(run.stdout)
                result = json.loads(state["result"])
                if result.get("ok"):
                    self.assertEqual(state["saves"], 1)
                    rows = {row["id"]: row for row in json.loads(state["after"])["binds"]}
                    for entry in entries:
                        row = rows[entry["id"]]
                        self.assertEqual(row["live"], bool(entry["edition_default"]))
                        self.assertFalse(row["disabled"])
                        self.assertEqual(row["effective"], entry["edition_default"])
                else:
                    self.assertEqual(state["saves"], 0)
                    self.assertEqual(state["before"], state["after"])
                return result

            with patch.object(overlay, "repl", side_effect=execute) as ipc:
                result = overlay.restore_if_free(entries)
                ipc.assert_called_once()
                return result

    def test_late_owner_and_aliases(self):
        for default, owner in (("SUPER + T", "mod4 + t"), ("SUPER + ALT + T", "mod1 + win + t"),
                               ("CONTROL + T", "ctrl + T"), ("SUPER + 1", "META + code:10"),
                               ("SUPER + code:10", "logo + 1"), ("ALT + KP_Enter", "mod1 + code:104")):
            with self.subTest(owner=owner):
                self.assertEqual(self.exercise(owner, original=default)["occupied"]["description"], "My notes")

    def test_a_later_family_member_blocks_the_entire_reset(self):
        self.assertIn("occupied", self.exercise("SHIFT + WIN + v", family=True))

    def test_an_intervening_change_to_the_target_is_not_overwritten(self):
        for change in ("stale", "edition"):
            with self.subTest(change=change), self.assertRaises(overlay.HyprError):
                self.exercise(kind=change)

    def test_free_slots_restore_in_one_write(self):
        self.assertTrue(self.exercise(family=True)["ok"])
        self.assertTrue(self.exercise(kind="off")["ok"])
        self.assertTrue(self.exercise("SUPER + T", kind="inactive")["ok"])
        self.assertTrue(self.exercise("SUPER + T", kind="unassigned")["ok"])

    def test_studio_keeps_its_name_at_the_fallback_key(self):
        row = dict(original="SUPER + SHIFT + X", effective="SUPER + SHIFT + X", edition_default="SUPER + S",
                   action="exec_cmd", args=['"$HOME/.local/bin/bro" studio'], slot="studio.open")
        describer = overlay.Describer()
        self.assertEqual(describer.describe(row).title, "Open BrOS Studio")
        self.assertEqual(describer.describe(row | {"description": "My custom choice"}).title, "My custom choice")


if __name__ == "__main__":
    unittest.main(verbosity=2)
