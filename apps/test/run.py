#!/usr/bin/env python3
"""Test the Apps entry points with no access to live command endpoints."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from hashlib import sha256
import json
import os
import platform
import signal
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
ARCH = platform.machine()
HERE = ROOT / "apps/test"
STUBS = ("hyprctl", "systemctl", "loginctl", "paru", "yay", "makepkg", "cachyos-pi", "sudo", "pkexec", "pacman", "pacman-conf",
         "reboot", "poweroff", "shutdown", "notify-send", "bootctl", "snapper", "limine",
         "limine-snapper-sync", "limine-update", "mkinitcpio", "grub-install", "grub-mkconfig",
         "efibootmgr", "btrfs", "systemd-run", "dracut", "kernel-install", "ukify", "sbctl", "plymouth")
DISCORD = f"app/com.discordapp.Discord/{ARCH}/stable"
VLC = f"app/org.videolan.VLC/{ARCH}/stable"


def make_world(home):
    home.mkdir()
    bin_dir = home / "bin"
    bin_dir.mkdir()
    for name in STUBS:
        path = bin_dir / name
        code = 1 if name == "sudo" else 0
        path.write_text(f'#!/bin/sh\nprintf "%s\\n" "$0 $*" >>"$HOME/blocked.log"\nexit {code}\n')
        path.chmod(0o755)
    for name in ("flatpak", "bro-apps-system"):
        (bin_dir / name).symlink_to(HERE / "stub-tool.py")
    return {"HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin", "HYPRBRO_NO_LIVE": "1",
            "HYPRBRO_ROOT": str(ROOT), "LANG": "C.UTF-8",
            **{f"XDG_{key}_HOME": str(home / key.lower()) for key in ("CONFIG", "DATA", "CACHE", "STATE")}}


class AppsTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="apps-cli-", dir=os.environ.get("APPS_TEST_SCRATCH"))
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name) / "home"
        self.env = make_world(self.home)

    def tearDown(self):
        log = self.home / "calls.jsonl"
        if log.exists():
            for tool, action, *args in self.calls():
                self.assertEqual(tool, "flatpak")
                self.assertIn(action, {"remote-add", "remote-info", "remotes", "list", "override",
                                       "install", "uninstall", "update", "run", "info"})
                if action in {"remote-add", "install", "uninstall", "update", "override"}:
                    self.assertEqual([arg for arg in args if arg in {"--user", "--system"}], ["--user"])
        self.assertFalse((self.home / "blocked.log").exists())

    def run_cmd(self, argv, status=0):
        result = subprocess.run(argv, env=self.env, text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        self.assertFalse((self.home / "blocked.log").exists())
        return result.stdout + result.stderr

    def bro(self, *words, status=0):
        return self.run_cmd([ROOT / "bin/bro", *words], status)

    def calls(self):
        return [json.loads(line) for line in (self.home / "calls.jsonl").read_text().splitlines()]

    def test_search_install_list_remove(self):
        self.assertIn("Discord Canary", self.bro("apps", "search", "discord"))
        self.assertIn("Discord is installed.", self.bro("get", "discord"))
        self.assertIn("Discord is already installed.", self.bro("get", "me", "discord"))
        self.assertIn("Discord", self.bro("what", "apps", "do", "I", "have"))
        self.assertIn("Discord was removed.", self.bro("drop", "discord"))
        self.assertIn("No apps installed yet", self.bro("what", "apps", "do", "I", "have"))
        self.assertIn("No installed app matched", self.bro("remove", "discord", status=1))
        calls = self.calls()
        self.assertEqual(sum(call[:2] == ["flatpak", "install"] for call in calls), 1)
        self.assertEqual(sum(call[:2] == ["flatpak", "remote-add"] for call in calls), 1)

    def test_not_found_and_unsafe_native_package(self):
        unavailable = "This app is not available on this BrOS release."
        self.assertIn(unavailable, self.bro("get", "nonexistent", status=1))
        self.assertIn(unavailable, self.bro("get", "nativeexample", status=1))
        for action in ("add", "remove", "refresh", "open", "details"):
            self.assertIn(unavailable, self.bro("apps", action, "--scope", "native", "nativeexample", status=1))
        self.assertFalse(any(call[1] in {"install", "uninstall"} for call in self.calls()))

    def test_native_steam_route(self):
        run = run_path(str(ROOT / "apps/lib/manager.py"))["run"]
        launcher = self.home / "steam-wrapper"
        client = self.home / "steam-client"
        wake = self.home / "lspci"
        wake.write_text("#!/bin/sh\ntouch \"$HOME/steam-wake\"\n")
        wake.chmod(0o755)
        routes = run_path(str(ROOT / "installer/apps/release-app-routes"))
        launcher.write_text(routes["HYBRID_STEAM_WRAPPER"].decode()
                            .replace("/dev/dri/bros-nvidia", "/dev/null")
                            .replace("/usr/bin/lspci", str(wake))
                            .replace("/usr/bin/steam", str(client)))
        launcher.chmod(0o755)
        events = []

        def call(action, args=(), scope=None):
            return run(SimpleNamespace(action=action, scope=scope, app=args, json=True),
                       lambda message="", **event: events.append((message, event)))

        with patch.dict(os.environ, {k: v for k, v in self.env.items() if k != "HYPRBRO_NO_LIVE"}, clear=True), \
                patch.dict(run.__globals__, STEAM=launcher, STEAM_CLIENT=client):
            with self.assertRaisesRegex(run.__globals__["AppError"], "Steam isn’t on this PC"):
                call("open", ["steam"], "native")
            self.assertFalse((self.home / "steam-opened").exists())
            client.write_text('#!/bin/sh\nprintf "%s %s %s\n" "$#" "$__NV_PRIME_RENDER_OFFLOAD" '
                              '"$__VK_LAYER_NV_optimus" > "$HOME/steam-opened"\n')
            client.chmod(0o755)
            call("list")
            self.assertEqual([(row["ref"], row["scope"]) for row in events[-1][1]["rows"]],
                             [("steam", "native")])
            (self.home / "installed").write_text(f"app/com.valvesoftware.Steam/{ARCH}/stable\n")
            call("list")
            self.assertEqual([row["scope"] for row in events[-1][1]["rows"]], ["native", "user"])
            events.clear()
            call("search", ["stea"])
            call("browse")
            for _, event in events:  # Early results too: one Steam, the one that's here.
                self.assertEqual([row["ref"] for row in event.get("rows") or () if row["name"] == "Steam"],
                                 ["steam"] if "rows" in event else [])
            self.assertEqual(next(row["category"] for row in event["rows"] if row["ref"] == "steam"), "Game tools")
            call("add", ["steam"])
            self.assertEqual(events[-1][0], "Steam is already installed.")
            call("open", ["steam"], "native")
            self.assertEqual(events[-1][0], "Opening Steam…")
            self.assertEqual((self.home / "steam-opened").read_text(), "0 1 NVIDIA_only\n")
            self.assertTrue((self.home / "steam-wake").exists())
            with self.assertRaisesRegex(run.__globals__["AppError"], "not available"):
                call("remove", ["steam"], "native")
        self.assertFalse(any(call[1] in {"install", "uninstall", "run"} for call in self.calls()))

    def test_native_steam_without_hybrid_launcher(self):
        # A desktop whose only graphics card is NVIDIA (or any one-GPU computer) gets no hybrid launcher.
        run = run_path(str(ROOT / "apps/lib/manager.py"))["run"]
        client = self.home / "steam-client"
        client.write_text('#!/bin/sh\nprintf "%s\\n" "$#" > "$HOME/steam-opened"\n')
        client.chmod(0o755)
        events = []

        def call(action, args=(), scope=None):
            return run(SimpleNamespace(action=action, scope=scope, app=args, json=True),
                       lambda message="", **event: events.append((message, event)))

        with patch.dict(os.environ, {k: v for k, v in self.env.items() if k != "HYPRBRO_NO_LIVE"}, clear=True), \
                patch.dict(run.__globals__, STEAM=self.home / "no-launcher", STEAM_CLIENT=client):
            call("list")
            self.assertEqual([(row["ref"], row["scope"]) for row in events[-1][1]["rows"]], [("steam", "native")])
            call("add", ["steam"])
            self.assertEqual(events[-1][0], "Steam is already installed.")
            call("open", ["steam"], "native")
            self.assertEqual((self.home / "steam-opened").read_text(), "0\n")
        self.assertFalse(any(call[1] == "install" for call in self.calls()))

    def test_the_steam_in_bros_takes_over_from_flathubs(self):
        run = run_path(str(ROOT / "apps/lib/manager.py"))["run"]
        launcher = self.home / "steam"
        launcher.write_text((ROOT / "installer/apps/steam").read_text())
        launcher.chmod(0o755)
        flathub = f"app/com.valvesoftware.Steam/{ARCH}/stable"
        (self.home / "installed").write_text(flathub + "\n")
        games = self.home / ".var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps"
        games.mkdir(parents=True)
        (games / "appmanifest_10.acf").write_text('"AppState"\n{\n"installdir" "Game"\n}\n')
        events = []

        def call(action, *args):
            events.clear()
            return run(SimpleNamespace(action=action, scope=None, app=args, json=True),
                       lambda message="", **event: events.append((message, event)))

        with patch.dict(os.environ, {k: v for k, v in self.env.items() if k != "HYPRBRO_NO_LIVE"}, clear=True), \
                patch.dict(run.__globals__, STEAM=launcher, STEAM_CLIENT=self.home / "no-client"):
            call("list")
            self.assertEqual([(row["ref"], row["scope"], row.get("movable")) for row in events[-1][1]["rows"]],
                             [("steam", "native", None), (flathub, "user", True)])
            call("use", "steam")
            self.assertEqual(events[-1][0], "Your game is in the Steam in BrOS.")
            self.assertTrue((self.home / ".local/share/Steam/steamapps/appmanifest_10.acf").is_file())
            call("list")
            self.assertNotIn("movable", events[-1][1]["rows"][1])
            launcher.write_text("#!/bin/sh\nexec /usr/bin/steam\n")
            call("list")
            self.assertEqual([row["ref"] for row in events[-1][1]["rows"]], [flathub])

    def test_details_and_featured(self):
        events = [json.loads(line) for line in self.bro("apps", "browse", "--json").splitlines()]
        rows = events[-1]["rows"]
        self.assertEqual({row["category"] for row in rows}, {"Chat", "Music", "Browsers", "Video", "Creative", "Game tools"})
        steam = next(row for row in rows if row["name"] == "Steam")
        self.assertEqual((steam["id"], steam["category"]), ("com.valvesoftware.Steam", "Game tools"))
        firefox = next(row for row in rows if row["name"] == "Firefox")
        self.assertTrue(firefox["verified"])
        self.assertEqual(firefox["publisher"], "Mozilla")
        self.assertTrue(list((self.home / "cache/hyprbro/apps/icons").glob("*.png")))
        events = [json.loads(line) for line in self.bro("apps", "details", "--json", "discord").splitlines()]
        discord = events[-1]["rows"][0]
        self.assertEqual(discord["size"], "97.4 MB")
        self.assertEqual(discord["publisher"], "Discord Inc.")
        self.assertFalse(discord["verified"])
        self.assertEqual(discord["access"],
                         "Can access the internet, sound and microphone, other app windows (X11).")
        self.assertEqual(sum(call[1] == "update" and "--appstream" in call for call in self.calls()), 1)

    def test_offline_and_download_failure(self):
        (self.home / "offline").touch()
        offline = self.bro("apps", "search", "discord")
        self.assertIn("Flathub is unreachable", offline)
        self.assertIn("Discord", offline)
        (self.home / "installed").write_text(f"{VLC}\n")
        self.assertIn("VLC", self.bro("apps", "search", "videos"))
        self.assertIn("your home folder", self.bro("apps", "details", "vlc"))
        (self.home / "installed").unlink()
        self.assertIn("Discord", self.bro("apps", "browse"))
        (self.home / "offline").unlink()
        self.assertIn("Discord", self.bro("apps", "search", "discord"))
        (self.home / "offline").touch()
        self.assertIn("Flathub is unreachable", self.bro("apps", "details", "discord", status=1))
        (self.home / "offline").unlink()
        (self.home / "no-space").touch()
        self.assertIn("not enough disk space", self.bro("get", "discord", status=1))
        self.assertFalse((self.home / "installed").exists())
        (self.home / "no-space").unlink()
        events = [json.loads(line) for line in self.bro("apps", "add", "--json", "discord").splitlines()]
        self.assertTrue(any(event["progress"] and event["percent"] == 18 for event in events))
        self.assertIn("Opened Discord", self.bro("apps", "open", "discord"))

    def test_first_list_gets_time_on_slow_internet(self):
        catalog = run_path(str(ROOT / "apps/lib/manager.py"))["catalog"]
        limits = []

        def slow(argv, **options):
            limits.append(options["timeout"])
            if options["timeout"] < 300:
                raise subprocess.TimeoutExpired(argv, options["timeout"])
            return subprocess.CompletedProcess(argv, 0, "", "")

        with patch.dict(os.environ, self.env, clear=True), patch.object(subprocess, "run", slow):
            self.assertIsNone(catalog("flathub", lambda *_, **__: None)[1])
        self.assertEqual(len(limits), 1)

    def test_search_ranking_uses_local_index(self):
        self.bro("apps", "browse")
        stamp = self.home / "cache/hyprbro/apps/flathub.refreshed"
        os.utime(stamp, (0, 0))
        (self.home / "offline").touch()
        self.assertTrue(self.bro("apps", "search", "discord").startswith("Discord  "))
        self.assertIn("Obsidian", self.bro("apps", "search", "markdown"))
        self.assertIn("Discord", self.bro("apps", "search", "chat voice"))
        self.assertEqual(sum(call[1] == "update" and "--appstream" in call for call in self.calls()), 1)
        self.assertTrue((self.home / "cache/hyprbro/apps/catalog-flathub.json").is_file())

    def test_cancel_download_and_retry(self):
        (self.home / "slow").touch()
        # Test runners launched as background jobs can inherit SIGINT ignored.
        argv = ["env", "--default-signal=INT", ROOT / "bin/bro", "apps", "add", "--json", "discord"]
        events = []
        with subprocess.Popen(argv, env=self.env, stdout=subprocess.PIPE, text=True) as worker:
            for line in worker.stdout:
                event = json.loads(line)
                events.append(event)
                if event["percent"] == 18:
                    worker.send_signal(signal.SIGINT)
            self.assertEqual(worker.wait(timeout=5), 1)
        self.assertTrue(events[-1]["error"])
        self.assertIn("Download canceled", events[-1]["message"])
        self.assertFalse((self.home / "installed").exists())
        self.assertIn("Discord is installed.", self.bro("get", "discord"))

    def test_portable_import_and_remove_preserve_app_data(self):
        selected = self.home / "Local Game.AppImage"
        selected.write_bytes(b"\x7fELF" + bytes(4) + b"AI\x02")
        cmd = [ROOT / "apps/bin/bro-apps", "import", "--portable-kind", "appimage", selected.as_uri()]
        self.assertIn("Local Game is installed", self.run_cmd(cmd))
        rows = json.loads(self.bro("apps", "list", "--json").splitlines()[-1])["rows"]
        app, = rows
        self.assertEqual((app["scope"], app["name"]), ("portable", "Local Game"))
        installed = self.home / "data/hyprbro/portable" / app["id"]
        desktop = self.home / "data/applications" / (app["id"] + ".desktop")
        self.assertTrue(desktop.is_symlink())
        self.assertIn(f"Exec=bro apps open --scope portable -- {app['id']}", desktop.read_text())
        self.assertTrue(os.access(installed / "payload" / selected.name, os.X_OK))
        state = installed.parent / "data" / app["id"]
        state.mkdir(parents=True)
        saved = state / "save"
        saved.write_text("keep")
        self.assertIn("Your app data was kept", self.bro("drop", "Local Game"))
        self.assertFalse(installed.exists())
        self.assertFalse(desktop.is_symlink())
        self.assertEqual(saved.read_text(), "keep")
        self.assertTrue(selected.is_file())

    def test_portable_folder_rejects_escaping_link(self):
        folder = self.home / "unpacked"
        folder.mkdir()
        executable = folder / "AppRun"
        executable.write_text("#!/bin/sh\n")
        executable.chmod(0o755)
        (folder / "escaping").symlink_to("../outside")
        cmd = [ROOT / "apps/bin/bro-apps", "import", "--portable-kind", "folder", executable]
        self.assertIn("outside the selected folder", self.run_cmd(cmd, 1))
        self.assertIn("No apps installed yet", self.bro("apps", "list"))
        (folder / "escaping").unlink()
        (folder / "internal").symlink_to("AppRun")
        self.assertIn("unpacked is installed", self.run_cmd(cmd))
        self.assertIn("unpacked", self.bro("apps", "list"))

    def test_system_flatpaks_are_read_only(self):
        system = self.home / "system-installed"
        system.write_text(DISCORD)
        self.assertIn("Discord", self.bro("apps", "list"))
        self.assertIn("already installed", self.bro("get", "discord"))
        self.assertIn("Opened Discord", self.bro("apps", "open", "--scope", "system", DISCORD))
        for action in ("remove", "refresh"):
            self.assertIn("your account", self.bro("apps", action, "--scope", "system", DISCORD, status=1))
        self.assertIn("No Flatpak apps in your account", self.bro("apps", "refresh"))
        self.assertEqual(system.read_text(), DISCORD)

    def test_launcher_hook_retires_its_legacy_masks(self):
        hook = ROOT / "apps/hooks/install"
        autostart = self.home / "config/autostart"
        usb = autostart / "cachyos-hello.desktop"
        autostart.mkdir(parents=True)
        usb.write_text("[Desktop Entry]\nExec=bros-install\n")
        desktop = self.home / "data/applications"
        desktop.mkdir(parents=True)
        mask = ROOT / "apps/share/hidden.desktop"
        old = desktop / "octopi.desktop"
        old.write_bytes(mask.read_bytes())
        edited = desktop / "cachyos-pi.desktop"
        edited.write_text("My edited launcher")
        backup = desktop / "octopi.desktop.bak-hyprbro-fixture"
        backup.write_text("My prior Octopi launcher")
        digest = sha256(mask.read_bytes()).hexdigest()
        manifest = self.home / "state/hyprbro/manifest/apps.tsv"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(f"{old}\trestore\t{backup}\n{digest}\tfile\t{old}\n{digest}\tfile\t{edited}\n")
        for _ in range(2):
            self.run_cmd([hook])
        self.assertIn("Exec=bro apps", (desktop / "bros-apps.desktop").read_text())
        self.assertEqual(old.read_text(), "My prior Octopi launcher")
        self.assertEqual(edited.read_text(), "My edited launcher")
        self.assertFalse(backup.exists())
        self.assertFalse((desktop / "octopi-repoeditor.desktop").exists())
        for name in ("cachyos-hello", "org.cachyos.KernelManager", "lstopo", "qv4l2", "qvidcap"):
            self.assertEqual((desktop / (name + ".desktop")).read_bytes(), mask.read_bytes())
        self.assertIn("Exec=bros-install", usb.read_text())
        self.run_cmd([hook, "--uninstall"])
        self.assertTrue(old.exists())
        self.assertFalse((desktop / "cachyos-hello.desktop").exists())
        self.assertEqual(edited.read_text(), "My edited launcher")

    def test_stock_welcome_is_reversible_and_absent_on_fresh_install(self):
        hook = ROOT / "apps/hooks/install"
        welcome = self.home / "config/autostart/cachyos-hello.desktop"
        self.run_cmd([hook])
        self.assertFalse(welcome.exists())
        welcome.parent.mkdir(parents=True, exist_ok=True)
        stock = "[Desktop Entry]\nExec=/usr/bin/cachyos-hello\n"
        welcome.write_text(stock)
        self.run_cmd([hook])
        self.assertIn("Hidden=true", welcome.read_text())
        self.run_cmd([hook, "--uninstall"])
        self.assertEqual(welcome.read_text(), stock)

    def test_existing_system_flathub_does_not_satisfy_user_remote(self):
        (self.home / "system-flathub").touch()
        self.assertIn("Discord is installed.", self.bro("get", "discord"))
        self.assertTrue((self.home / "system-flathub").exists())
        self.assertTrue((self.home / "flathub").exists())
        self.assertEqual([call for call in self.calls() if call[1] == "remote-add"][0][2], "--user")

    def test_missing_flatpak(self):
        (self.home / "bin/flatpak").unlink()
        event = json.loads(self.bro("apps", "browse", "--json"))
        self.assertTrue(event["flatpak_missing"])
        self.assertFalse(event["offline"] or event["error"])
        self.assertEqual(len(event["rows"]), 10)
        self.assertTrue(all(row["installed"] is None and not row["ref"] for row in event["rows"]))
        self.assertIn("OBS Studio", self.bro("apps", "search", "record"))
        self.assertEqual(json.loads(self.bro("apps", "search", "--json", "nothinglikeit"))["rows"], [])
        owned = json.loads(self.bro("apps", "list", "--json"))
        self.assertEqual(owned["rows"], [])
        self.assertTrue(owned["flatpak_missing"])
        self.assertIn("use portable apps in Your apps", owned["message"])
        for action in ("details", "open", "add", "remove", "refresh"):
            self.assertIn("Flatpak is missing", self.bro("apps", action, "discord", status=1))
        self.assertIn("Flatpak is missing", self.bro("apps", "refresh", status=1))
        self.assertFalse((self.home / "calls.jsonl").exists())

    def test_missing_flatpak_saved_search_and_return(self):
        (self.home / "installed").write_text(VLC)
        self.bro("apps", "browse")
        previous = self.calls()
        tool = self.home / "bin/flatpak"
        tool.unlink()
        event = json.loads(self.bro("apps", "search", "--reload-catalog", "--json", "markdown"))
        row, = event["rows"]
        self.assertEqual(row["name"], "Obsidian")
        self.assertIsNone(row["installed"])
        self.assertFalse(row["ref"])
        (self.home / "cache/hyprbro/apps/catalog-flathub.json").write_text("{")
        self.assertIn("Discord", self.bro("apps", "search", "discord"))
        self.assertEqual(self.calls(), previous)
        tool.symlink_to(HERE / "stub-tool.py")
        event = json.loads(self.bro("apps", "browse", "--json").splitlines()[-1])
        self.assertFalse(event.get("flatpak_missing"))
        self.assertTrue(next(row for row in event["rows"] if row["ref"] == VLC)["installed"])

    def test_missing_flatpak_portables(self):
        (self.home / "bin/flatpak").unlink()
        selected = self.home / "Local Game.AppImage"
        selected.write_bytes(b"\x7fELF" + bytes(4) + b"AI\x02")
        self.run_cmd([ROOT / "apps/bin/bro-apps", "import", "--portable-kind", "appimage", selected])
        owned = json.loads(self.bro("apps", "list", "--json"))
        row, = owned["rows"]
        self.assertTrue(owned["flatpak_missing"] and row["installed"])
        self.assertEqual(row["scope"], "portable")
        self.assertEqual(json.loads(self.bro("apps", "search", "--json", "local"))["rows"], [row])
        self.assertIn("Local Game", self.bro("apps", "details", "Local Game"))
        self.assertIn("was removed", self.bro("apps", "remove", "--scope", "portable", row["ref"]))
        self.assertTrue(selected.exists())
        self.assertFalse((self.home / "calls.jsonl").exists())

    def test_flatpak_refresh(self):
        (self.home / "installed").write_text(f"{DISCORD}\n{VLC}\n")
        self.assertIn("Discord is up to date", self.bro("apps", "refresh", "discord"))
        self.assertIn("Your Flatpak apps are up to date", self.bro("apps", "refresh"))
        updates = [call[call.index("--") + 1:] for call in self.calls()
                   if call[:2] == ["flatpak", "update"] and "--appstream" not in call]
        self.assertEqual(updates, [[DISCORD], [DISCORD, VLC]])

    def test_catalog_only_for_install_uninstall_and_update_sentences(self):
        # Resolve tokens without invoking the dispatcher or running any move.
        script = """
import sys
sys.path.insert(0, sys.argv[1])
from lingo import catalog, grammar
cat = catalog.load()
cases = {
    "install me discord": ["apps", "add", "discord"],
    "install discord": ["apps", "add", "discord"],
    "uninstall discord": ["apps", "remove", "discord"],
    "update my apps": ["apps", "refresh"],
    "update app discord": ["apps", "refresh", "discord"],
    "get me discord": ["apps", "add", "discord"],
    "get discord": ["apps", "add", "discord"],
    "get discord canary": ["apps", "add", "discord canary"],
    "open apps": ["apps"],
    "open the app store": ["apps"],
    "open app discord": ["apps", "open", "discord"],
    "go back to windows": ["peace", "windows"],
    "restart to windows": ["peace", "windows"],
    "move my games from windows": ["movein"],
    "what apps do I have": ["apps", "list"],
}
for phrase, expected in cases.items():
    matches, status = grammar.resolve(phrase, cat, fuzzy=False)
    assert status == "ok" and matches[0].argv == expected, (phrase, matches, status)
"""
        self.run_cmd([sys.executable, "-IB", "-c", script, ROOT / "lingo/lib"])


if __name__ == "__main__":
    unittest.main()
