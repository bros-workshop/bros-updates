"""Every Boot control Studio draws works through the owner (`bro boot`), and the spoken route agrees with it."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "welcome" / "lib"))
sys.path.insert(0, str(ROOT / "studio"))
from welcome.customize import substitute  # noqa: E402
import model  # noqa: E402

PAGE = json.loads((ROOT / "dropin/customize/boot.json").read_text())
STUBS = ("hyprctl", "systemctl", "loginctl", "pkexec", "pacman", "reboot", "poweroff", "shutdown", "notify-send",
         "zenity", "plymouth-set-default-theme", "mkinitcpio", "bootctl", "snapper", "limine-install",
         "limine-update", "limine-snapper-sync", "sudo")
FORBIDDEN = ("sudo", "pkexec", "plymouth", "mkinitcpio", "limine", "bootctl", "snapper")
TEXT_SAMPLES = {"dropin.limine.timeout": "7", "dropin.limine.branding": "Test Menu",
                "dropin.limine.resolution": "1280x720"}
SIX = {"entrance": "entrance", "entrance-duration": "entrance_duration", "handover": "handover",
       "limine.branding": "limine.branding", "limine.resolution": "limine.resolution",
       "limine.timeout": "limine.timeout"}


def sample(opt):
    """The option's default, or something else the control offers, so a stale read cannot pass."""
    default = opt.get("default")
    if opt["type"] in ("choice",):
        return next((c["value"] for c in opt["choices"] if c["value"] != default), default)
    if opt["type"] == "toggle":
        return not default
    if opt["type"] == "pool":
        return [opt["choices"][0]["value"]]
    if opt["type"] in ("slider", "number"):
        return opt["min"] if opt.get("min") != default else opt["max"]
    return TEXT_SAMPLES.get(opt["key"], default)


def options():
    for opt in model.options(PAGE):
        if opt.get("set") or PAGE["store"].get("set"):
            yield opt


class Sandbox:
    def __init__(self, test):
        self.dir = tempfile.TemporaryDirectory(prefix="boot-argv-")
        test.addCleanup(self.dir.cleanup)
        home = Path(self.dir.name)
        stubs = home / "stubs"
        stubs.mkdir()
        self.log = home / "stub.log"
        for name in STUBS:
            (stubs / name).write_text(f'#!/bin/sh\necho "{name} $*" >>"{self.log}"\nexit {1 if name == "sudo" else 0}\n')
            (stubs / name).chmod(0o755)
        # Keep the real CLI, reader, writer and deck hook. Replace only the final boot
        # planner in a private component copy. Never call any system or guest tool.
        root = home / "checkout"
        root.mkdir()
        for name in ("bin", "core", "lingo", "longboard"):
            (root / name).symlink_to(ROOT / name)
        for name in ("bin/bro-dropin", "lib/settings.py", "lib/dropin_common.py", "lib/ride.py",
                     "hooks/_common", "hooks/deck", "customize/boot.json"):
            target = root / "dropin" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / "dropin" / name, target)
        planner = root / "dropin/hooks/install-root"
        planner.write_text("""#!/bin/sh
set -eu
[ "$HYPRBRO_NO_LIVE" = 1 ]
case " $* " in *" --dry-run "*) ;; *) exit 3 ;; esac
cp "$DROPIN_SETTINGS_FILE" "$HOME/stage.json"
echo "$*" >> "$HOME/plans"
[ ! -e "$HOME/decline" ]
""")
        planner.chmod(0o755)
        self.plans = home / "plans"
        self.stage = home / "stage.json"
        self.config = home / ".config/hyprbro"
        self.env = {"HOME": str(home), "HYPRBRO_ROOT": str(root), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_STATE_HOME": str(home / ".local/state"),
                    "XDG_CACHE_HOME": str(home / ".cache"), "XDG_DATA_HOME": str(home / ".local/share"),
                    "TMPDIR": str(home), "PATH": f"{stubs}:/usr/bin:/bin", "HYPRBRO_NO_LIVE": "1", "LC_ALL": "C.UTF-8"}
        test.addCleanup(self.no_system_tools, test)

    def no_system_tools(self, test):
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        test.assertEqual([c for c in calls if c.split()[0].startswith(FORBIDDEN)], [])

    def bro(self, *argv):
        argv = [str(ROOT / "bin/bro") if argv[0] == "bro" else argv[0], *argv[1:]]
        return subprocess.run(argv, env=self.env, cwd=ROOT, capture_output=True, text=True, timeout=120)

    def get(self):
        result = self.bro("bro", "boot", "get")
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)["dropin"]

    def stored(self):
        path = self.config / "dropin.json"
        return json.loads(path.read_text()) if path.exists() else {}


def lookup(tree, key):
    for part in key.removeprefix("dropin.").split("."):
        tree = tree[part]
    return tree


def stored_has(tree, key):
    for part in key.removeprefix("dropin.").split("."):
        if not isinstance(tree, dict) or part not in tree:
            return False
        tree = tree[part]
    return True


class StudioArgvTest(unittest.TestCase):
    def test_every_boot_control_sets_and_unsets_through_the_owner(self):
        self.assertTrue(PAGE["store"].get("unset"), "the Boot page needs a store unset")
        for opt in options():
            with self.subTest(key=opt["key"]):
                box = Sandbox(self)
                value = sample(opt)
                template = opt.get("set", PAGE["store"].get("set"))
                result = box.bro(*substitute(template, opt["key"], value))
                self.assertEqual(result.returncode, 0, result.stderr)
                applies = opt["key"].split(".", 1)[1] not in (
                    "entrance", "entrance_duration", "entrance_wordmark", "ready_timeout", "min_layers")
                self.assertEqual(box.stage.exists(), applies)
                if applies:
                    self.assertEqual(json.loads(box.stage.read_text()), box.stored())
                reported = lookup(box.get(), opt["key"])
                expect = value
                if opt["key"] == "dropin.limine.timeout":
                    expect = "system" if value in (None, "system") else str(value)
                self.assertEqual(reported, expect)
                self.assertTrue(stored_has(box.stored(), opt["key"]) or value == opt.get("default"))
                template = model.unset_template(PAGE, opt)
                self.assertEqual(template, ["bro", "boot", "unset", "{key}"])
                result = box.bro(*substitute(template, opt["key"], None))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(stored_has(box.stored(), opt["key"]))
                self.assertNotEqual(box.stored().get("limine"), {})
                # Unsetting again is a plain no-op with no dotted key in the sentence.
                again = box.bro(*substitute(template, opt["key"], None))
                self.assertEqual(again.returncode, 0, again.stderr)
                self.assertIn("already uses ", again.stdout)
                self.assertNotIn("dropin.", again.stdout)
                if applies:
                    self.assertEqual(json.loads(box.stage.read_text()), box.stored())
                    self.assertEqual(len(box.plans.read_text().splitlines()), 2)

    def test_six_keys_route_spoken_set_and_reset_through_the_owner(self):
        index = json.loads((ROOT / "lingo/catalog/setting-index.json").read_text())["areas"]["boot"]["keys"]
        for name, native in SIX.items():
            with self.subTest(key=name):
                actions = index[name]["actions"]
                self.assertEqual(actions["get"], ["boot", "get", native])
                self.assertEqual(actions["set"], ["boot", "set", native, "{value}"])
                self.assertEqual(actions["reset"], ["boot", "unset", native])

    def test_spoken_set_wins_over_a_studio_write(self):
        box = Sandbox(self)
        studio = substitute(PAGE["store"]["set"], "dropin.entrance", "none")
        self.assertEqual(box.bro(*studio).returncode, 0)
        self.assertEqual(box.get()["entrance"], "none")
        spoken = box.bro("bro", "set", "boot", "entrance", "iris")
        self.assertEqual(spoken.returncode, 0, spoken.stderr)
        self.assertEqual(box.get()["entrance"], "iris")
        self.assertEqual(box.bro("bro", "get", "boot", "entrance").stdout.strip(), "iris")
        reset = box.bro("bro", "reset", "boot", "entrance")
        self.assertEqual(reset.returncode, 0, reset.stderr)
        self.assertNotIn("entrance", box.stored())

    def test_three_layers_and_reset_preview(self):
        box = Sandbox(self)
        deck = box.config.parent / "deck.json"
        deck.parent.mkdir(parents=True)
        deck.write_text(json.dumps({"title": "Night Ride", "dropin": {"entrance": "crt-warmup"}}))
        box.env["HYPRBRO_DECK"] = str(deck)
        self.assertEqual(box.bro("bro", "boot", "set", "entrance", "iris").returncode, 0)
        info = json.loads(box.bro("bro", "boot", "get").stdout)["_reset"]
        self.assertEqual(info["dropin.entrance"]["button"], "Reset to CRT Warmup (Night Ride)")
        self.assertEqual(info["dropin.entrance_duration"]["button"], "Using 1.6 s (system default)")
        self.assertTrue(info["dropin.entrance"]["overridden"])
        # Help reads the full catalog. Only the writer needs our reduced checkout and fake planner.
        result = subprocess.run([ROOT / "bin/bro", "help", "boot", "unset"], cwd=ROOT,
                                env={**box.env, "HYPRBRO_ROOT": str(ROOT)}, capture_output=True,
                                text=True, timeout=20, check=True)
        menu = result.stdout
        self.assertIn("Iris (yours) → CRT Warmup (Night Ride)", menu)
        self.assertIn("bro reset boot limine branding", menu)
        self.assertNotIn("min-layers", menu)
        reset = box.bro("bro", "reset", "boot", "entrance")
        self.assertEqual(reset.returncode, 0, reset.stderr)
        self.assertIn("Entrance now uses CRT Warmup (Night Ride).", reset.stdout)
        self.assertEqual(box.get()["entrance"], "crt-warmup")
        opt = next(o for o in options() if o["key"] == "dropin.entrance")
        catalog = model.Catalog()
        facts = json.loads(box.bro("bro", "boot", "get").stdout)
        shown = catalog.presented_value(PAGE, opt, {}, facts)
        self.assertEqual(shown["unset_label"], "Using CRT Warmup (Night Ride)")
        self.assertEqual(shown["default_source"], "Night Ride default")
        self.assertEqual((shown["reset_target"], shown["reset_origin"]), ("CRT Warmup", "Night Ride"))
        self.assertTrue(shown["inherited_default"])
        self.assertFalse(shown["changed_from_default"])
        # An explicit choice equal to the deck still pins the value on later deck changes.
        self.assertEqual(box.bro("bro", "boot", "set", "entrance", "crt-warmup").returncode, 0)
        facts = json.loads(box.bro("bro", "boot", "get").stdout)
        shown = catalog.presented_value(PAGE, opt, {}, facts)
        self.assertFalse(shown["inherited_default"])
        self.assertTrue(shown["changed_from_default"])
        menu = subprocess.run([ROOT / "bin/bro", "help", "boot", "unset"], cwd=ROOT,
                              env={**box.env, "HYPRBRO_ROOT": str(ROOT)}, capture_output=True,
                              text=True, timeout=20, check=True).stdout
        self.assertIn("CRT Warmup (yours) → CRT Warmup (Night Ride)", menu)
        self.assertEqual(box.bro("bro", "boot", "unset", "entrance").returncode, 0)
        deck.write_text(json.dumps({"dropin": {"entrance": "crt-warmup"}}))
        info = json.loads(box.bro("bro", "boot", "get").stdout)["_reset"]
        self.assertEqual(info["dropin.entrance"]["button"], "Using CRT Warmup (deck default)")

    def test_six_settings_read_back_and_fall_back_to_the_owner(self):
        box = Sandbox(self)
        before = box.get()
        for key, value in zip(SIX, ("none", "2.4", "finish", "Menu title", "1280x720", "8")):
            with self.subTest(key=key):
                words = key.replace("-", " ").replace(".", " ").split()
                result = box.bro("bro", "set", "boot", *words, value)
                self.assertEqual(result.returncode, 0, result.stderr)
                read = box.bro("bro", "get", "boot", *words)
                self.assertEqual(read.stdout.strip(), value, read.stderr)
                result = box.bro("bro", "reset", "boot", *words)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(box.get(), before)
        self.assertFalse((box.config / "deck-overrides.json").exists())

    def test_reset_keeps_siblings_and_failed_apply_keeps_original(self):
        box = Sandbox(self)
        box.config.mkdir(parents=True)
        path = box.config / "dropin.json"
        original = '{"limine":{"timeout":7,"branding":"Hello"},"entrance":"none"}'
        path.write_text(original)
        decline = box.stage.with_name("decline")
        decline.touch()
        self.assertNotEqual(box.bro("bro", "reset", "boot", "timeout").returncode, 0)
        self.assertEqual(path.read_text(), original)
        expected = {"limine": {"branding": "Hello"}, "entrance": "none"}
        self.assertEqual(json.loads(box.stage.read_text()), expected)
        decline.unlink()
        self.assertEqual(box.bro("bro", "reset", "boot", "timeout").returncode, 0)
        self.assertEqual(box.stored(), expected)
        for bad in ("{", "[]", '{"limine": false}'):
            path.write_text(bad)
            self.assertNotEqual(box.bro("bro", "boot", "unset", "limine.timeout").returncode, 0)
            self.assertEqual(path.read_text(), bad)

    def test_unset_rotation_and_emptied_limine_object(self):
        box = Sandbox(self)
        self.assertEqual(box.bro("bro", "boot", "shuffle", "orbit,warp").returncode, 0)
        self.assertEqual(box.stored()["rotation"], ["orbit", "warp"])
        self.assertEqual(box.bro("bro", "boot", "unset", "rotation").returncode, 0)
        self.assertNotIn("rotation", box.stored())
        self.assertEqual(box.bro("bro", "boot", "set", "limine.timeout", "5").returncode, 0)
        self.assertEqual(box.bro("bro", "boot", "unset", "dropin.limine.timeout").returncode, 0)
        self.assertNotIn("limine", box.stored())


if __name__ == "__main__":
    unittest.main()
