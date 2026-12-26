"""What changed against how the update finishes, and how long the answer stays."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core/lib"), str(ROOT / "peaceout/root")]
import finish_update as finish
import fixed_release_alpm
import soft_restart

CASES = Path(__file__).with_name("fixtures") / "finish"
FILES = {
    "linux-cachyos": "boot/\nusr/lib/modules/7.3.5-2-cachyos/vmlinuz",
    "linux-cachyos-headers": "usr/lib/modules/7.3.5-2-cachyos/build/Makefile\nusr/src/linux-cachyos",
    "amd-ucode": "boot/amd-ucode.img",
    "linux-firmware-intel": "usr/lib/firmware/intel/ibt.sfi.zst",
    "nvidia-utils": "usr/lib/libnvidia-ml.so.1",
    "evdi-dkms": "usr/src/evdi-1.14/dkms.conf",
    "systemd": "usr/lib/systemd/systemd",
    "systemd-libs": "usr/lib/libsystemd.so.0",
    "bros-limine": "usr/share/limine/BOOTX64.EFI",
    "mkinitcpio": "usr/lib/initcpio/hooks/udev",
    "plymouth": "usr/bin/plymouthd",
    "zram-settings": "usr/lib/sysctl.d/99-zram.conf",
    "bros-halfpipe": "usr/bin/Hyprland",
    "bros-sign-in": "usr/bin/sddm",
    "bros-qoopa": "usr/bin/noctalia",
    "mesa": "usr/lib/dri/radeonsi_dri.so",
    "glibc": "usr/lib/libc.so.6",
    "networkmanager": "usr/lib/systemd/system/NetworkManager.service",
    "kitty": "usr/bin/kitty\nusr/share/applications/kitty.desktop",
    "qview": "usr/bin/qview",
}
NEEDS = dict.fromkeys(("linux-cachyos", "amd-ucode", "linux-firmware-intel", "nvidia-utils", "evdi-dkms", "systemd",
                       "bros-limine", "mkinitcpio", "plymouth", "zram-settings"), "full") | dict.fromkeys(
    ("systemd-libs", "bros-halfpipe", "bros-sign-in", "bros-qoopa", "mesa", "glibc", "networkmanager"), "soft") | dict.fromkeys(
    ("linux-cachyos-headers", "kitty", "qview"), "none")


def paths(name):
    return (CASES / name).read_text().split()


class Needs(unittest.TestCase):
    rules = finish.table()

    def test_what_changed_against_the_answer(self):
        for changed, level in (
                (["studio/model.py", "topshelf/plugin/usage.luau", "longboard/decks/night.json"], "none"),
                (["core/whats-new/releases/2026.12.5.txt", "VERSION", "docs/UPDATES.md", "core/update/fixed-release.json"], "none"),
                (["dropin/greeter/Main.qml"], "soft"),
                (["core/session/uwsm/env"], "soft"),
                (["kickflip/plugin/main.cpp"], "soft"),
                (["highfive/hands.py", "highfive/engine/net.cpp", "topshelf/plugin/hands.luau"], "none"),
                (["peek/src/draw.c", "peek/dolphin/peekplugin.cpp", "reader/start.py", "speakeasy/src/main.c", "speakeasy/hyprland/speakeasy.lua"], "none"),
                (["highfive/hands.py", "kickflip/plugin/hand.hpp"], "soft"),  # the cube's half is in the compositor
                (["lift/hooks/install-root"], "soft"),
                (["studio/model.py", "peaceout/root/bros-sleep.conf"], "soft"),
                (["dropin/limine/gen_limine.py"], "full"),
                (["dropin/plymouth/hyprbro.script.in", "studio/model.py"], "full"),
                (["installer/secureboot/target/refresh"], "full"),
                (["surprise/main.py"], "full"),
                (["init"], "full"),
                ([], "none")):
            with self.subTest(changed=changed):
                self.assertEqual(self.rules.files(changed), level)

    def test_real_updates(self):
        for name, level in (("12.4-to-12.5.txt", "full"), ("sign-in-dock.txt", "soft"), ("usage-meter.txt", "none")):
            with self.subTest(name):
                self.assertEqual(self.rules.files(paths(name)), level)
        # A desktop that updates without its system parts has no startup menu to load.
        self.assertEqual(self.rules.files(paths("12.4-to-12.5.txt"), desktop_only=True), "soft")
        self.assertEqual(self.rules.files(paths("sign-in-dock.txt"), desktop_only=True), "none")

    def test_every_folder_has_a_row(self):
        for folder in ROOT.iterdir():
            if folder.is_dir() and not folder.name.startswith((".", "_")):
                with self.subTest(folder.name):
                    self.assertNotEqual(self.rules.file(f"{folder.name}/lib/thing.py"), "full",
                                        "Give this folder a row in core/update/finish.json.")

    def test_packages(self):
        self.assertEqual({name: self.rules.changed(name, files) for name, files in FILES.items()}, NEEDS)
        self.assertEqual(self.rules.changed("kitty", None), "full")

    def test_a_soft_reset_never_refuses_what_this_offers(self):
        with tempfile.TemporaryDirectory() as scratch:
            modules, packages = Path(scratch, "modules"), Path(scratch, "packages")
            modules.mkdir()
            packages.mkdir()
            (modules / "pkgbase").touch()
            for name in [*FILES, "nvidia-open-dkms", "linux-cachyos-lts", "linux-firmware-whence", "linux-cachyos-nvidia-open"]:
                folder = packages / f"{name}-1.0-1"
                folder.mkdir()
                if soft_restart.kernel_problem(modules, packages, 0):
                    self.assertTrue(finish.KERNEL.fullmatch(name), name)
                    self.assertEqual(self.rules.changed(name, FILES[name]) if name in FILES else self.rules.name(name), "full", name)
                folder.rmdir()

    def test_an_unreadable_table_falls_back_to_this_release(self):
        for text in (None, "", "{}", "[" * 9, json.dumps({"files": [{"match": "(", "level": "none"}], "packages": {}}), " " * 70_000):
            self.assertEqual(finish.table(text).files(["studio/model.py"]), "none")
        text = (ROOT / finish.TABLE).read_text().replace("|zone)/", "|zone|surprise)/")
        self.assertEqual(finish.table(text).file("surprise/main.py"), "none")


class Offer(unittest.TestCase):
    """The forecast compares this PC with the signed release."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(finish, "database", return_value=self.root))
        self.offered = {}
        self.enterContext(patch.object(finish, "signed_packages", side_effect=self.signed))
        self.enterContext(patch.object(fixed_release_alpm, "compare_versions", side_effect=lambda a, b: (a > b) - (a < b)))
        self.changed = "studio/model.py\0"
        self.manifest = {"minimum_base": 1}

    def signed(self, manifest, lock, groups):
        return {name: version for name, version in self.offered.items() if groups or not name.startswith("nvidia")}

    def have(self, **packages):
        for name, version in packages.items():
            name = name.replace("_", "-")
            folder = self.root / f"{name}-{version}"
            folder.mkdir()
            (folder / "files").write_text("%FILES%\n" + FILES[name] + "\n")

    def git(self, *args, check=True):
        if args[0] == "diff-tree":
            return SimpleNamespace(stdout=self.changed, returncode=0)
        path = args[1].partition(":")[2]
        if path.endswith("finish.json"):
            return SimpleNamespace(stdout="", returncode=128)
        return SimpleNamespace(stdout=json.dumps(self.manifest if path.endswith("release.json") else {}), returncode=0)

    def forecast(self, **options):
        return finish.forecast(self.git, "old", "new", **options)

    def test_packages_this_pc_has(self):
        self.have(kitty="1-1", mesa="1-1", linux_cachyos="1-1")
        self.offered = {"kitty": "1-1", "mesa": "1-1", "linux-cachyos": "1-1", "nvidia-utils": "9-1"}
        self.assertEqual(self.forecast(), "none")  # no NVIDIA here, so none is coming
        self.offered["kitty"] = "2-1"
        self.assertEqual(self.forecast(), "none")
        self.offered["mesa"] = "2-1"
        self.assertEqual(self.forecast(), "soft")
        self.offered["linux-cachyos"] = "2-1"
        self.assertEqual(self.forecast(), "full")
        self.assertEqual(self.forecast(desktop_only=True), "none")
        self.offered["linux-cachyos"] = "0-1"  # this PC's is newer and stays
        self.assertEqual(self.forecast(), "soft")
        self.offered["qview"] = "1-1"
        self.assertEqual(self.forecast(), "soft")
        self.offered["never-seen"] = "1-1"
        self.assertEqual(self.forecast(), "full")

    def test_leaving_packages_out_needs_nothing(self):
        self.have(kitty="1-1", mesa="1-1", plymouth="1-1")
        self.assertEqual(self.forecast(), "none")

    def test_what_cannot_be_read_is_a_full_restart(self):
        self.offered = {"kitty": "1-1"}
        self.assertEqual(self.forecast(), "full")  # no package database
        self.have(kitty="1-1")
        self.assertEqual(self.forecast(), "none")
        with patch.object(self, "git", side_effect=OSError):
            self.assertEqual(self.forecast(), "full")
        self.changed = "studio/model.py\0dropin/limine/gen_limine.py\0"
        self.assertEqual(self.forecast(), "full")


class Owed(unittest.TestCase):
    """The answer stays until its start, and goes by itself after it."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.packages = self.root / "packages"
        self.packages.mkdir()
        self.boot, self.starts = "first", (0, time.time() - 60)
        self.works = True
        for name, value in {"STATE": self.root / "updates", "database": lambda: self.packages, "boot_id": lambda: self.boot,
                            "desktop_starts": lambda: self.starts, "booted": lambda: time.time() - 3600,
                            "soft_reset_works": lambda: self.works, "READY": self.root / "installer/desktop-ready"}.items():
            self.enterContext(patch.object(finish, name, value))

    def update(self, *changed, **options):
        def git(*args, **kwargs):
            return SimpleNamespace(stdout="\0".join(changed), returncode=0)
        return finish.applied(git, "old", "new", **options)

    def test_nothing_is_owed_after_a_small_update(self):
        self.assertEqual(self.update("studio/model.py"), "none")
        self.assertEqual(finish.waiting(), "none")
        self.assertFalse((self.root / "updates").exists())

    def test_a_soft_reset_settles_what_it_can(self):
        self.assertEqual(self.update("dropin/greeter/Main.qml"), "soft")
        self.assertEqual(finish.waiting(), "soft")
        self.starts = (1, time.time())
        self.assertEqual(finish.waiting(), "none")
        self.update("dropin/limine/gen_limine.py")
        self.starts = (2, time.time())
        self.assertEqual(finish.waiting(), "full")
        self.boot, self.starts = "second", (0, time.time())
        self.assertEqual(finish.waiting(), "none")

    def test_the_highest_answer_stays(self):
        self.update("dropin/limine/gen_limine.py")
        self.update("dropin/greeter/Main.qml")
        self.assertEqual(finish.waiting(), "full")
        self.boot = "second"
        self.update("dropin/greeter/Main.qml")
        self.update("studio/model.py")
        self.assertEqual(finish.waiting(), "soft")

    def test_the_packages_that_really_changed_count(self):
        def install(name, age=0):
            folder = self.packages / f"{name}-1.0-1"
            folder.mkdir()
            (folder / "files").write_text(FILES[name])
        install("mesa")
        self.assertEqual(self.update("studio/model.py"), "soft")
        self.boot = "second"
        self.starts = (0, time.time() + 60)  # everything above was there before this start
        self.assertEqual(self.update("studio/model.py"), "none")
        self.starts = (0, time.time() - 60)
        install("bros-limine")
        self.assertEqual(self.update("studio/model.py"), "full")

    def test_a_new_pc_owes_nothing_for_its_own_first_start(self):
        ready = self.root / "installer/desktop-ready"
        ready.parent.mkdir()
        self.assertEqual(self.said("installed"), "No restart needed.")
        self.assertEqual(finish.waiting(), "none")
        folder = self.packages / "bros-limine-1.0-1"
        folder.mkdir()
        (folder / "files").write_text(FILES["bros-limine"])
        ready.touch()
        os.utime(ready, (time.time() + 5,) * 2)
        self.assertEqual(self.update("studio/model.py"), "none")
        os.utime(ready, (time.time() - 5,) * 2)
        self.assertEqual(self.update("studio/model.py"), "full")
        self.boot = "second"
        self.assertEqual(self.said("installed"), "Restart to finish. Say: bro restart")

    def test_the_offer_counts_what_is_still_owed(self):
        self.assertEqual(finish.offered("none"), "No restart needed.")
        self.update("dropin/greeter/Main.qml")
        self.assertEqual(finish.offered("none"), "Finishes with a Soft Reset (about 20 seconds).")
        self.assertEqual(finish.offered("full"), "Finishes with a full restart.")

    def test_a_kernel_changed_by_anyone_is_a_full_restart(self):
        (self.packages / "linux-cachyos-7.4-1").mkdir()
        self.assertEqual(finish.waiting(), "full")
        with patch.object(finish, "booted", return_value=time.time() + 60):
            self.assertEqual(finish.waiting(), "none")

    def test_going_back_is_a_full_restart(self):
        self.assertEqual(self.update("studio/model.py", restored=True), "full")
        self.assertEqual(finish.waiting(), "full")

    def test_a_pc_that_cannot_soft_reset_restarts(self):
        self.works = False
        self.update("dropin/greeter/Main.qml")
        self.assertEqual(finish.waiting(), "full")

    def test_an_unreadable_receipt_owes_nothing_and_an_unreadable_start_keeps_it(self):
        self.update("dropin/greeter/Main.qml")
        with patch.object(finish, "desktop_starts", side_effect=OSError):
            self.assertEqual(finish.waiting(), "soft")
        (self.root / "updates/finish.json").write_text("{")
        self.assertEqual(finish.waiting(), "none")

    def said(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            finish.main(args)
        return out.getvalue().strip()

    def test_the_words(self):
        self.assertEqual(self.said(), "Nothing is waiting for a restart.")
        self.assertEqual(json.loads(self.said("--json"))["button"], "")
        self.update("dropin/greeter/Main.qml")
        self.assertEqual(self.said(), "Soft Reset to finish (about 20 seconds). Say: bro soft reset")
        self.assertEqual(json.loads(self.said("--json"))["run"], ["peace", "soft"])
        self.update("dropin/limine/gen_limine.py")
        self.assertEqual(self.said(), "Restart to finish. Say: bro restart")
        self.assertEqual(json.loads(self.said("--json")), {
            "level": "full", "line": "Restart to finish.", "button": "Restart", "say": "bro restart", "run": ["peace", "reboot"]})
        self.assertEqual(finish.words("soft", before=True)["line"], "Finishes with a Soft Reset (about 20 seconds).")
        self.assertEqual(finish.words("soft", before=True)["button"], "")


if __name__ == "__main__":
    unittest.main(verbosity=1)
