#!/usr/bin/env python3
"""Offline contract checks. Every owner command runs against a throwaway HOME."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
MODEL = [sys.executable, "-IB", str(ROOT / "studio/model.py")]

OWNER = """
import json
from pathlib import Path
import subprocess
import sys

with (Path.home() / "calls").open("a") as out:
    print(json.dumps(sys.argv[1:]), file=out)
command = sys.argv[1]
if command == "provider":
    print(json.dumps({"items": [{"value": "answer", "label": "Answer", "selected": True,
                                "badge": True, "danger": True}]}))
elif command == "broken":
    print("owner rejected this choice", file=sys.stderr)
    sys.exit(9)
elif command == "malformed":
    print("this is not JSON")
elif command == "status":
    print("true")
elif command == "live-fixture":
    print(json.dumps({"ok": True, "image": __file__}))
elif command == "facts":
    print(json.dumps({"switch": {"flag": True}, "release": {"version": "BrOS test"}}))
elif command == "check-now":
    print("Update available: test")
elif command == "lock":
    import os
    sample = Path(os.environ["HYPRBRO_ROOT"]) / "boombox/customize/off.png"
    Path(sys.argv[sys.argv.index("--shot") + 1]).write_bytes(sample.read_bytes() if sys.argv[-1] != "broken" else b"incomplete")
elif command == "try":
    child = subprocess.Popen(["sleep", "20"])
    path = Path.home() / "demo-pid"
    path.with_suffix(".tmp").write_text(str(child.pid))
    path.with_suffix(".tmp").replace(path)
    child.wait()
"""


class Contract(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory(prefix="studio-model.")
        self.addCleanup(sandbox.cleanup)
        self.home = Path(sandbox.name)
        owner = self.home / "owner.py"
        owner.write_text(f"#!{sys.executable}\n" + OWNER)
        owner.chmod(0o700)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "HYPRBRO_NO_LIVE": "1",
                    "HYPRBRO_ROOT": str(ROOT), "STUDIO_BRO": str(owner)}
        for kind in ("CONFIG", "DATA", "STATE", "CACHE"):
            self.env[f"XDG_{kind}_HOME"] = str(self.home / kind.lower())
        self.choices = {
            "key": "dynamic", "type": "choice", "default": "unset", "choices_from": {
                "argv": self.argv("provider"), "current": "selected", "badge": "badge", "opt_in": "danger",
            },
        }
        self.page = {
            "contract": 1, "id": "test",
            "store": {"local": "~/.config/hyprbro/owner.json", "deck_key": "settings",
                      "set": self.argv("set", "{key}", "{json}", "{value}"), "unset": self.argv("unset", "{key}")},
            "after_try": {"status": self.argv("status"), "keep": self.argv("keep", "{key}", "{json}"),
                          "revert": self.argv("revert", "{key}", "{json}")},
            "drop": self.argv("drop", "--", "{paths}"), "try": self.argv("try"),
            "sections": [{"title": "Contract", "options": [
                {"key": "switch.flag", "type": "toggle", "default": True},
                {"key": "mytext", "type": "text", "max_bytes": 4},
                {"key": "play", "type": "action", "argv": self.argv("action")},
                {"key": "future", "type": "unknown"},
                self.choices,
            ]}],
        }
        self.page_file = "data/hyprbro/customize/test.json"
        self.write(self.page_file, self.page)
        self.write("config/hyprbro/owner.json", {"switch": {"flag": False}})
        self.write("state/hyprbro/deck.json", {"settings": {"switch": {"flag": True}}})

    def argv(self, *args):
        return [sys.executable, str(self.home / "owner.py"), *args]

    def write(self, rel, data):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def command(self, *args, ok=True):
        process = subprocess.run([*MODEL, *args], env=self.env, capture_output=True, text=True, timeout=5)
        self.assertTrue(process.stdout.strip(), process.stderr)
        result = json.loads(process.stdout)
        self.assertIs(result["ok"], ok, (result, process.stderr))
        self.assertEqual(process.returncode, 0 if ok else 1)
        return result

    def calls(self):
        path = self.home / "calls"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []

    def test_static_model(self):
        result = self.command("model", "--structure")
        self.assertEqual(self.calls(), [])
        self.assertEqual({page["id"] for page in result["pages"]}, {"test", "topshelf", "drip", "longboard", "kickflip"})
        page = next(page for page in result["pages"] if page["id"] == "test")
        opts = {opt["key"]: opt for opt in page["sections"][0]["options"]}
        self.assertIs(opts["switch.flag"]["current"], False)
        self.assertEqual(opts["switch.flag"]["source"], "local")
        self.assertTrue(opts["switch.flag"]["changed_from_default"])
        self.assertFalse(opts["dynamic"]["changed_from_default"])
        self.assertFalse(opts["future"]["can_set"])
        self.command("set", "test", "future", "true", ok=False)
        self.assertEqual(self.calls(), [])

    def test_active_and_all_deck_override_flags(self):
        self.page["store"].update(local=None, set=["bro", "deck", "set", "settings.{key}", "{json}"])
        opts = self.page["sections"][0]["options"]
        opts += [{"key": "inactive", "type": "toggle"}, {"key": "all", "type": "toggle"}]
        self.write(self.page_file, self.page)
        self.write("state/hyprbro/deck.json", {"name": "test-deck", "settings": {"switch": {"flag": True}}})
        self.write("config/hyprbro/deck-overrides.json", {
            "all": {"settings": {"all": True}},
            "decks": {"test-deck": {"settings": {"switch": {"flag": True}}},
                      "other-deck": {"settings": {"inactive": True}}},
        })
        page = next(page for page in self.command("model")["pages"] if page["id"] == "test")
        flags = {opt["key"]: opt["changed_from_default"] for opt in page["sections"][0]["options"]}
        self.assertTrue(flags["switch.flag"])
        self.assertTrue(flags["all"])
        self.assertFalse(flags["inactive"])

    def test_owner_argv_and_defaults(self):
        value = "{json}; literal"
        self.command("set", "test", "mytext", '"ééé"', ok=False)
        self.command("set", "test", "switch.flag", json.dumps(value))
        self.command("unset", "test", "switch.flag")
        self.assertEqual(self.command("defaults", "test")["changed"], ["switch.flag"])
        self.command("action", "test", "play")
        self.command("unset", "test", "play", ok=False)
        self.command("import", "test", "/test/file one", "/test/file two")
        self.assertEqual(self.calls(), [
            ["set", "switch.flag", json.dumps(value), value], ["unset", "switch.flag"],
            ["unset", "switch.flag"], ["action"], ["drop", "--", "/test/file one", "/test/file two"],
        ])

    def test_text_can_store_empty_as_a_distinct_override(self):
        self.page["sections"][0]["options"].append({"key": "exclude", "type": "text", "empty_is_value": True})
        self.write(self.page_file, self.page)
        self.command("set", "test", "exclude", '""')
        self.command("unset", "test", "exclude")
        self.command("set", "test", "mytext", '""')
        self.assertEqual(self.calls(), [["set", "exclude", '""', ""], ["unset", "exclude"], ["unset", "mytext"]])

    def test_live_facts_and_confirmation(self):
        self.page["store"]["get"] = self.argv("facts")
        section = self.page["sections"][0]
        section["collapsed"] = True
        section["options"][0]["confirm"] = "Change this setting?"
        section["options"] += [
            {"key": "release.version", "type": "readonly"},
            {"key": "check", "type": "action", "argv": self.argv("check-now")},
            {"key": "undo", "type": "action", "argv": ["bro", "update", "undo", "--confirm"]},
        ]
        self.write(self.page_file, self.page)
        page = next(page for page in self.command("model", "--structure")["pages"] if page["id"] == "test")
        facts = self.command("facts", "test")["values"]
        self.assertEqual(self.calls(), [["facts"]])
        self.assertTrue(page["sections"][0]["collapsed"])
        opts = {opt["key"]: opt for opt in page["sections"][0]["options"]}
        self.assertTrue(facts["switch.flag"]["current"])
        self.assertEqual(facts["release.version"]["current"], "BrOS test")
        self.assertFalse(opts["release.version"]["can_set"])
        self.assertFalse(opts["release.version"]["can_unset"])
        self.command("set", "test", "release.version", '"wrong"', ok=False)
        self.command("set", "test", "switch.flag", "false", ok=False)
        self.command("action", "test", "undo", ok=False)
        self.assertEqual(self.calls(), [["facts"]])
        self.command("set", "test", "switch.flag", "false", "--confirmed")
        self.assertIn("Update available", self.command("action", "test", "check")["output"])
        self.assertEqual(self.calls(), [["facts"], ["set", "switch.flag", "false", "false"], ["check-now"]])

    def test_structure_does_not_wait_for_owner_facts(self):
        self.page["store"]["get"] = self.argv("broken")
        self.write(self.page_file, self.page)
        page = next(p for p in self.command("model", "--structure")["pages"] if p["id"] == "test")
        self.assertEqual(self.calls(), [])
        self.assertEqual(page["fact_error"], "")
        reply = self.command("facts", "test")
        self.assertEqual(reply["values"], {})
        self.assertIn("owner rejected", reply["fact_error"])
        self.assertEqual(self.calls(), [["broken"]])

    def test_validated_typed_text(self):
        self.page["sections"][0]["options"] += [
            {"key": "colors", "type": "text", "format": "color-list", "max_items": 2},
            {"key": "tuning", "type": "text", "format": "json-object"},
            {"key": "identifier", "type": "text", "pattern": "[a-z]+"},
        ]
        self.write(self.page_file, self.page)
        self.command("set", "test", "colors", '["red"]', ok=False)
        self.command("set", "test", "tuning", '[]', ok=False)
        self.command("set", "test", "identifier", '"invalid7"', ok=False)
        self.assertEqual(self.calls(), [])
        self.command("set", "test", "colors", '["#12345678","#aabbcc"]')
        self.command("set", "test", "tuning", '{"intensity":0.5}')
        self.assertEqual([json.loads(args[2]) for args in self.calls()],
                         [["#12345678", "#aabbcc"], {"intensity": 0.5}])

    def test_dynamic_provider(self):
        result = self.command("choices", "test", "dynamic")
        self.assertEqual(result["current"], "answer")
        self.assertEqual(result["source"], "now")
        self.assertTrue(result["changed_from_default"])
        self.assertEqual(result["choices"], [{"value": "answer", "label": "Answer", "pick": True, "opt_in": True}])
        for owner, message in (("broken", "owner rejected this choice"), ("malformed", "invalid JSON")):
            self.choices["choices_from"]["argv"] = self.argv(owner)
            self.write(self.page_file, self.page)
            self.assertIn(message, self.command("choices", "test", "dynamic", ok=False)["error"])

    def test_declarative_live_argv_prefix(self):
        owner = str(self.home / "owner.py")
        self.page["live_preview"] = [sys.executable, "-IS", owner, "live-fixture", "fixed argument"]
        self.write(self.page_file, self.page)
        session = "studio-124-567"
        reply = self.command("live", "test", session, "mytext", '"a b"', "--replay")
        self.assertEqual(reply["image"], owner)
        self.command("live-close", "test", session)
        self.assertEqual(self.calls(), [
            ["live-fixture", "fixed argument", session, "mytext", '"a b"', "--replay"],
            ["live-fixture", "fixed argument", session, "--close"],
        ])

    def test_candidate_cache_follows_release_and_rollback(self):
        current = self.home / "current"
        self.env["HYPRBRO_ROOT"] = str(current)
        opt = {"key": "amount", "type": "number", "min": 0, "max": 1,
               "preview": {"argv": ["cp", "{root}/{value}.png", "{output}"]}}
        self.page["sections"][0]["options"].append(opt)
        self.write(self.page_file, self.page)
        for name, image in (("old", "boombox/customize/off.png"), ("new", "drip/assets/window-web.png")):
            release = self.home / name
            release.mkdir()
            (release / "welcome").symlink_to(ROOT / "welcome")
            (release / "1.png").symlink_to(ROOT / image)

        cached = []
        for name in ("old", "new", "old"):
            current.unlink(missing_ok=True)
            current.symlink_to(self.home / name)
            image = Path(self.command("candidate", "test", "amount", "1")["image"])
            self.assertEqual(image.read_bytes(), (current / "1.png").read_bytes())
            cached.append(image)
        self.assertEqual(cached[0], cached[2])
        self.assertNotEqual(cached[0], cached[1])

    def test_owner_preview_decisions(self):
        self.assertTrue(self.command("preview-status", "test")["preview_active"])
        self.command("keep", "test", "dynamic", '"answer"')
        self.command("revert", "test", "dynamic")
        self.assertEqual(self.calls(), [["status"], ["keep", "dynamic", '"answer"'], ["revert", "dynamic", "null"]])
        self.page.pop("after_try")
        self.write(self.page_file, self.page)
        self.assertFalse(self.command("preview-status", "test")["preview_active"])
        self.command("keep", "test", "dynamic", '"answer"', ok=False)
        self.command("revert", "test", "dynamic", ok=False)
        self.assertEqual(len(self.calls()), 3)

    def test_offscreen_lock_frame_cache(self):
        self.page["id"] = "bouncer"
        self.page["sections"][0]["options"] += [
            {"key": "background", "type": "choice", "choices": [{"value": "wallpaper"}]},
            {"key": "ambient", "type": "choice"},
        ]
        self.write(self.page_file, self.page)
        model_page = next(page for page in self.command("model", "--structure")["pages"] if page["id"] == "bouncer")
        opts = {opt["key"]: opt for opt in model_page["sections"][0]["options"]}
        self.assertTrue(opts["background"]["can_render"])
        self.assertNotIn("can_render", opts["background"]["choices"][0])
        self.assertTrue(opts["ambient"]["can_render"])
        first = self.command("render", "bouncer", "background", '"plasma"')
        self.assertEqual(Path(first["image"]).read_bytes(), (ROOT / "boombox/customize/off.png").read_bytes())
        self.assertEqual(self.command("render", "bouncer", "background", '"plasma"'), first)
        self.assertEqual(len(self.calls()), 1)
        call = self.calls()[0]
        self.assertEqual(call[:3], ["lock", "preview", "--shot"])
        self.assertEqual(call[4:], ["--size", "960x540", "--preview-state", "idle", "--background", "plasma"])
        self.command("render", "bouncer", "background", '"wallpaper"')
        self.assertEqual(len(self.calls()), 2)
        self.command("render", "bouncer", "background", '"broken"', ok=False)

    def test_event_waveform_and_audition(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].append({"key": "lock", "type": "toggle"})
        self.write(self.page_file, self.page)
        result = self.command("sound", "boombox", "lock")
        self.assertGreater(result["duration_ms"], 0)
        self.assertIn("<path", Path(result["image"]).read_text())
        self.assertEqual(self.calls(), [])
        self.command("audition", "boombox", "lock")
        self.assertEqual(self.calls(), [["boombox", "try", "lock"]])

    def test_switched_off_event_still_auditions(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].append({"key": "lock", "type": "toggle"})
        self.write(self.page_file, self.page)
        cfg = self.home / "config/hyprbro/boombox.toml"
        for pack in ("glass", "off"):
            config = f'pack = "{pack}"\nvolume = 20\n[events]\nlock = "off"\n'
            cfg.write_text(config)
            sample = self.command("sound", "boombox", "lock", "false")
            self.assertTrue(sample["playable"])
            self.assertTrue(Path(sample["image"]).is_file())
            self.command("audition", "boombox", "lock", "false")
            self.assertEqual(cfg.read_text(), config)
        cfg.write_text(config.replace("volume = 20", "volume = 0"))
        self.assertEqual(self.command("sound", "boombox", "lock", "false")["silent_reason"],
                         "Boombox volume is zero.")
        self.command("audition", "boombox", "lock", "false", ok=False)
        self.assertEqual(self.calls(), [["boombox", "try", "lock"]] * 2)

    def test_sound_controls_only_audition_owner_supported_values(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].extend([
            {"key": "login", "type": "toggle"}, {"key": "volume", "type": "slider"},
            {"key": "custom-login", "type": "text"}, {"key": "import-directory", "type": "text"}])
        self.write(self.page_file, self.page)
        clip = str(ROOT / "boombox/packs/glass/login.wav")
        (self.home / "config/hyprbro/boombox.toml").write_text(
            'pack = "glass"\nvolume = 20\n[custom]\nlogin = ' + json.dumps(clip))
        for key, candidate in (("volume", 25), ("volume", True),
                               ("custom-login", "/no/such/file"), ("import-directory", "")):
            self.command("audition", "boombox", key, json.dumps(candidate), ok=False)
        self.assertEqual(self.calls(), [])
        for key, candidate in (("volume", 20), ("login", True), ("custom-login", clip)):
            self.command("audition", "boombox", key, json.dumps(candidate))
        self.assertEqual(self.calls(), [["boombox", "try", "volume-tick"], ["boombox", "try", "login"],
                                       ["boombox", "preview", "sound-login", "custom"]])

    def test_owner_draft_audition_preserves_path_and_gain(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].extend([
            {"key": "volume", "type": "slider", "try": ["bro", "boombox", "preview", "volume", "{value}"]},
            {"key": "custom-login", "type": "text",
             "try": ["bro", "boombox", "preview", "custom-login", "--", "{value}"]}])
        self.write(self.page_file, self.page)
        clip = self.home / "Chime été.wav"
        clip.write_bytes((ROOT / "boombox/packs/glass/login.wav").read_bytes())
        self.command("audition", "boombox", "volume", "35")
        self.command("audition", "boombox", "custom-login", json.dumps(str(clip)))
        self.command("audition", "boombox", "volume", "0", ok=False)
        self.assertEqual(self.calls(), [["boombox", "preview", "volume", "35"],
                                       ["boombox", "preview", "custom-login", "--", str(clip)]])

    def test_event_stage_tracks_named_custom_and_muted_sources(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].append({"key": "login", "type": "toggle"})
        self.write(self.page_file, self.page)
        cfg = self.home / "config/hyprbro/boombox.toml"
        custom = str(ROOT / "boombox/packs/skate/login.wav")
        def preview(extra="", volume=20):
            cfg.write_text(f'pack = "glass"\nvolume = {volume}\n' + extra)
            return self.command("sound", "boombox", "login", "true")

        glass = preview()["image"]
        named = preview('login_chime = "jazz"')["image"]
        actual = preview('[sounds]\nlogin = "custom"\n[custom]\nlogin = ' + json.dumps(custom))["image"]
        self.assertEqual(len({glass, named, actual}), 3)
        self.assertEqual(preview('[sounds]\nlogin = "custom"')["silent_reason"], "The custom WAV for login is missing.")
        self.assertEqual(preview(volume=0)["silent_reason"], "Boombox volume is zero.")

    def test_pack_default_explains_absent_cues(self):
        self.page["id"] = "boombox"
        config = self.home / "config/hyprbro"
        pack = config / "boombox-packs/lock-only"
        pack.mkdir(parents=True)
        (pack / "pack.toml").write_text('name = "lock-only"\n')
        (pack / "lock.wav").write_bytes((ROOT / "boombox/packs/glass/lock.wav").read_bytes())
        (config / "boombox.toml").write_text('pack = "lock-only"\n')
        for key, event in (("welcome_chime", "welcome"), ("sound-login", "login"), ("sound-lock", "lock")):
            self.page["sections"][0]["options"].append({"key": key, "type": "choice"})
            self.write(self.page_file, self.page)
            result = self.command("sound", "boombox", key, '"pack"')
            if event == "lock":
                self.assertTrue(Path(result["image"]).is_file())
            else:
                self.assertEqual(result["silent_reason"], f"The current pack has no {event} sound.")
                self.assertNotIn("image", result)
        self.assertEqual(self.calls(), [])

    def test_named_sound_uses_owner_preview_command(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].append({
            "key": "welcome_chime", "type": "choice", "default": "pack",
            "try": ["bro", "boombox", "preview", "{key}", "{value}"],
        })
        self.write(self.page_file, self.page)
        cue = self.command("sound", "boombox", "welcome_chime", '"strings"')
        self.assertGreater(cue["duration_ms"], 0)
        self.command("audition", "boombox", "welcome_chime", '"strings"')
        self.assertEqual(self.calls(), [["boombox", "preview", "welcome_chime", "strings"]])

    def test_foreground_preview_ends_if_ui_is_killed(self):
        args = [*MODEL, "try", "test", "dynamic", '"answer"']
        parent = subprocess.Popen([sys.executable, "-c", "import subprocess, sys; subprocess.run(sys.argv[1:])", *args],
                                  env=self.env, stdout=subprocess.DEVNULL)
        demo_file = self.home / "demo-pid"
        try:
            deadline = time.monotonic() + 5
            while not demo_file.exists() and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(demo_file.is_file(), "preview failed to start")
            pid = int(demo_file.read_text())
        finally:
            parent.kill()
            parent.wait(timeout=5)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[-1].split()[0]
            except FileNotFoundError:
                return
            if state == "Z":
                return
            time.sleep(.02)
        self.fail("preview child survived the UI")


if __name__ == "__main__":
    unittest.main()
