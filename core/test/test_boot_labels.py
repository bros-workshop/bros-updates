"""The version and reason notes in the startup menu (core/brand/boot-labels.py): never a wrong number."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
labels = runpy.run_path(str(HERE.parent / "brand/boot-labels.py"))
MENU = (HERE / "fixtures/identity/cachyos/boot/limine.conf").read_text().replace("/+CachyOS", "/+BrOS")
MID = "0123456789abcdef0123456789abcdef"


class Notes(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def system(self, root, conf, tag, phase="active", **more):
        """The two records of one system, the journal written as the updater writes it."""
        for name in ("etc/hyprbro", "var/lib/bros-fixed-release"):
            (root / name).mkdir(parents=True, exist_ok=True)
        (root / "etc/hyprbro/bros-identity.conf").write_text(f"# BrOS identity\nBROS_VERSION={conf}\nBROS_CODENAME=Full\\ Send\n")
        journal = {"phase": phase, "authorization": {"tag": tag, "commit": "0" * 40}, "after": {"base": ["3", "any"]},
                   "previous": {"phase": "active", "authorization": {"tag": "v2026.1.1", "commit": "1" * 40}}, **more}
        (root / "var/lib/bros-fixed-release/journal.json").write_text(json.dumps(journal, sort_keys=True, indent=2) + "\n")

    def point(self, number, kind, description, conf=None, userdata="", cleanup=""):
        point = self.root / ".snapshots" / str(number)
        point.mkdir(parents=True)
        (point / "info.xml").write_text(
            f'<?xml version="1.0"?>\n<snapshot>\n  <type>{kind}</type>\n  <num>{number}</num>\n  <date>2026-12-24 02:19:36</date>\n'
            f"  <description>{description}</description>\n  <cleanup>{cleanup}</cleanup>\n{userdata}</snapshot>\n")
        if conf:
            self.system(point / "snapshot", conf, "v" + conf)

    def render(self, text=MENU, undo=False, *, allow_house=False):
        return labels["render"](text, MID, undo, labels["notes"](self.root), allow_house=allow_house)

    def note(self, text, title):
        """The notes in the lines of one entry or group, and the first comment, which the text menu shows."""
        body = text[text.index(title) + len(title):]
        comments = []
        for line in body.splitlines()[1:]:
            if line.lstrip().startswith("/"):
                break
            if line.lstrip().startswith("comment:"):
                comments.append(line.strip().removeprefix("comment: "))
        self.assertFalse(comments[0].startswith("bros-"), comments)
        return [c for c in comments if c.startswith("bros-")]

    def test_the_menu_says_which_version_each_one_is(self):
        self.system(self.root, "2026.12.5", "v2026.12.5")
        self.point(42, "single", "BrOS before update (v2026.12.5)", "2026.12.4",
                   "  <userdata>\n    <key>bros-update</key>\n    <value>fixed-release</value>\n  </userdata>\n")
        self.point(41, "pre", "pacman -S --needed inter-font", "2026.12.4")
        self.point(40, "post", "deno python-certifi")
        text = self.render()
        self.assertEqual(self.note(text, "\n  //BrOS"), ["bros-version=12.5"])
        self.assertEqual(self.note(text, "\n  //Spare BrOS"), [])
        self.assertEqual(self.note(text, "///42 "), ["bros-version=12.4", "bros-why=Before the update from 12.4"])
        self.assertEqual(self.note(text, "///41 "), ["bros-version=12.4", "bros-why=Before an app change"])
        self.assertEqual(self.note(text, "///40 "), ["bros-why=After an app change"])
        self.assertEqual(self.note(text, "////BrOS"), [])
        self.assertEqual(self.render(text), text, "a second run changes nothing")
        self.assertEqual(self.render(text, undo=True), MENU, "and undo leaves the original")

    def test_house_start_waits_for_both_firmware_slots_and_leaves_on_downgrade(self):
        esp = self.root / "efi"
        package = self.root / "usr/share/limine/BOOTX64.EFI"
        refresh = self.root / "usr/lib/bros-install/refresh-secure-boot"
        primary, spare = [esp / "EFI" / slot / "grubx64.efi" for slot in ("BrOS", "BOOT")]
        direct = esp / "EFI/limine/limine_x64.efi"
        old, new = b"EFI fallback\0", b"EFI fallback\0House settings\0"
        for path in (refresh, package, primary, spare, direct):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(old)

        def update(menu):
            return self.render(menu, allow_house=labels["supports_house"](self.root, esp))

        plain = self.render()
        self.assertEqual(update(MENU), plain)
        package.write_bytes(new)
        self.assertEqual(update(plain), plain)
        primary.write_bytes(new)
        self.assertEqual(update(plain), plain)
        spare.write_bytes(new)
        ready = update(plain)
        self.assertIn("/House settings", ready)
        self.assertEqual(update(ready), ready)
        package.write_bytes(old)
        self.assertEqual(update(ready), plain)
        package.write_bytes(new)
        spare.unlink()
        self.assertEqual(update(ready), plain)
        refresh.unlink()
        self.assertEqual(update(plain), plain)
        direct.write_bytes(new)
        self.assertEqual(update(plain), ready)

    def test_house_start_uses_only_the_current_normal_images(self):
        def render(text=MENU, undo=False):
            return self.render(text, undo, allow_house=True)

        boot = runpy.run_path(str(HERE.parents[1] / "dropin/lib/boot_target.py"))
        for menu in (MENU, MENU.split("     //Snapshots")[0], MENU.replace("\n", "\r\n")):
            result = render(menu)
            self.assertEqual(result.count("bros.house=1"), 1)
            self.assertEqual(render(result), result)
            self.assertEqual(render(result, undo=True), menu)
            _, entries = boot["_menu"](result.encode())
            self.assertIn("House-settings", entries)
            with self.assertRaises(ValueError):
                boot["_menu"](result.replace("bros.house=1", "other=1").encode())
        changed = render(MENU).replace("quiet", "new", 1)
        self.assertIn("cmdline: new", render(changed).split("/House settings")[-1])
        self.assertNotIn("bros.house=1", render("bros_trial: yes\n" + MENU))

    def test_no_number_unless_both_records_agree(self):
        cases = {"a copy installed from a checkout": ("2026.12.6", "v2026.12.5", "active"),
                 "an interrupted update": ("2026.12.5", "v2026.12.5", "prepared"),
                 "a first update taken back": ("2026.12.5", "v2026.12.5", "restored"),
                 "a name that is not a number": ("unknown", "vunknown", "active")}
        self.system(self.root, "2026.12.5", "v2026.12.5", "packages-applied")
        before = self.render()
        self.assertEqual(self.note(before, "\n  //BrOS"), ["bros-version=12.5"])
        for name, records in cases.items():
            with self.subTest(name):
                self.system(self.root, *records)
                self.assertEqual(self.note(self.render(before), "\n  //BrOS"), [])
        (self.root / "var/lib/bros-fixed-release/journal.json").write_text("torn {")
        self.assertEqual(self.note(self.render(before), "\n  //BrOS"), [])

    def test_an_update_replaces_the_number(self):
        self.system(self.root, "2026.12.5", "v2026.12.5")
        before = self.render()
        self.system(self.root, "2027.1.69", "v2027.1.69")
        self.assertEqual(self.note(self.render(before), "\n  //BrOS"), ["bros-version=1.69"])

    def test_setup_names_the_version_and_the_first_start_keeps_it(self):
        with patch.dict(os.environ, BROS_SETUP_VERSION="2026.12.5"):
            text = self.render()
        self.assertEqual(self.note(text, "\n  //BrOS"), ["bros-version=12.5"])
        self.assertEqual(self.render(text), text)

    def test_other_restore_points(self):
        self.point(42, "single", "before tinkering &lt;3")
        self.point(41, "single", "timeline", cleanup="timeline")
        self.point(40, "single", "BrOS before update (0123456789ab)")
        text = self.render()
        self.assertEqual(self.note(text, "///42 "), ["bros-why=before tinkering <3"])
        self.assertEqual(self.note(text, "///41 "), [])
        self.assertEqual(self.note(text, "///40 "), ["bros-why=Before an update"])

    def test_nothing_from_a_description_reaches_the_menu_as_a_line(self):
        self.point(42, "single", "fine\ndefault_entry: 9")
        self.point(41, "single", "x" * 41)
        self.point(40, "single", "caf\u00e9")
        self.assertEqual(self.render(), labels["render"](MENU, MID, False))


if __name__ == "__main__":
    unittest.main()
