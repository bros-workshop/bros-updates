#!/usr/bin/env python3
"""Exercise the signed app-route cutover with a fake root and stubbed user tools."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "apps"


def load(name):
    loader = importlib.machinery.SourceFileLoader(name, str(SOURCE / name))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


routes = load("release-app-routes")
queue = load("app-queue")


class AppRoutes(unittest.TestCase):
    def setUp(self):
        work = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(work)
        self.home = self.root / "account"
        self.home.mkdir()
        self.jobs = self.home / ".local/state/hyprbro/welcome/app-jobs"
        self.jobs.mkdir(parents=True)
        self.archive = self.root / "craft.tar.zst"

    def put(self, path, text="legacy", mode=0o644):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(mode)
        return path

    def test_quiesce_and_reapply_across_undo(self):
        craft = self.put("var/lib/bros-install/media/craft.tar.zst")
        flatpaks = self.put("var/lib/flatpak/repo/config")
        for path in routes.PATHS:
            self.put(path)
        routes.check(self.root)
        self.assertTrue((self.root / routes.OLD_INSTALL).is_file())

        def remove(root, path):
            if path == routes.LEGACY_DATA[0]:
                for entry in (routes.OLD_INSTALL, routes.OLD_QUEUE, *routes.LEGACY_POLICIES):
                    self.assertFalse((root / entry).exists())
            original(root, path)

        original = routes.remove
        for profile in (True, False, True):
            with (patch.object(routes, "remove", side_effect=remove),
                  patch.object(routes, "systemctl") as systemctl):
                with routes.legacy_guard(self.root):
                    self.assertEqual(routes.quiesce(self.root), [])
                    routes.activate(self.root, profile)
                systemctl.assert_not_called()
            self.assertTrue(all(not (self.root / p).exists() for p in (*routes.LEGACY_DATA, routes.OLD_INSTALL)))
            self.assertEqual((self.root / routes.STEAM_PROFILE).exists(), profile)
            self.assertTrue((self.root / routes.STEAM_WRAPPER).read_bytes().startswith(routes.LAUNCHER_MARK))
            self.assertEqual((self.root / routes.STEAM_ENTRY).read_bytes(), (SOURCE / "steam.desktop").read_bytes())
            self.assertIn("x-scheme-handler/steam=steam.desktop", (self.root / routes.STEAM_LINKS).read_text())
            self.assertEqual((self.root / routes.OLD_QUEUE).read_bytes(), (SOURCE / "app-queue").read_bytes())
            self.assertIn("app-queue first-session", (self.root / routes.AUTOSTART).read_text())
        self.assertEqual(craft.read_text(), "legacy")
        self.assertEqual(flatpaks.read_text(), "legacy")

    def test_fresh_app_routes_allow_user_access_under_restrictive_umask(self):
        previous = os.umask(0o077)
        try:
            routes.activate(self.root, False)
        finally:
            os.umask(previous)
        self.assertEqual((self.root / routes.LIB).stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.root / routes.AUTOSTART.parent).stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.root / routes.AUTOSTART).stat().st_mode & 0o777, 0o644)

    def test_guard_waits_for_the_exact_old_privileged_interpreter(self):
        proc = self.root / "proc"
        command = "/usr/bin/python\0-I\0/usr/lib/bros-install/install-app\0discord\0"
        for pid, uid in ((100, 0), (101, 1000)):
            self.put(f"proc/{pid}/cmdline", command)
            self.put(f"proc/{pid}/status", f"Uid:\t1000\t{uid}\t{uid}\t{uid}\n")
            (proc / str(pid) / "exe").symlink_to(Path("/usr/bin/python").resolve())
        self.put("proc/102/cmdline", "/usr/bin/python\0-I\0another-script\0")
        self.put("proc/102/status", "Uid:\t0\t0\t0\t0\n")
        (proc / "102/exe").symlink_to(Path("/usr/bin/python").resolve())
        real_processes = routes.legacy_processes
        self.assertEqual(list(real_processes(proc)), [(100, ("install", "discord"))])
        lock_path = self.root / "installer.lock"
        with (patch.object(routes, "LEGACY_LOCK", lock_path),
              patch.object(routes, "directory", return_value=self.root),
              patch.object(routes, "check"),
              patch.object(routes.os, "fstat", return_value=type("Info", (), {"st_mode": 0o100644, "st_uid": 0})()),
              patch.object(routes, "legacy_processes", side_effect=lambda: real_processes(proc)),
              patch.object(routes.time, "sleep", side_effect=lambda _: (proc / "100/cmdline").unlink()),
              contextlib.redirect_stdout(io.StringIO()) as output):
            with routes.legacy_guard(Path("/")):
                self.assertIsNotNone(routes._guard)
            self.assertIsNone(routes._guard)
        self.assertEqual(output.getvalue(), "Waiting for the previous app installer to finish.\n")

    def test_guard_times_out_before_canceling_a_running_install(self):
        lock_path = self.root / "installer.lock"
        with (lock_path.open("w") as active,
              patch.object(routes, "LEGACY_LOCK", lock_path),
              patch.object(routes, "directory", return_value=self.root),
              patch.object(routes, "check"),
              patch.object(routes.os, "fstat", return_value=type("Info", (), {"st_mode": 0o100644, "st_uid": 0})()),
              patch.object(routes.time, "monotonic", side_effect=[0, 120]),
              patch.object(routes, "disarm") as disarm,
              contextlib.redirect_stdout(io.StringIO()) as output):
            fcntl.flock(active, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError, "did not finish within 120 seconds.*run bro update again"):
                with routes.legacy_guard(Path("/")):
                    self.fail("The updater entered the guard while the installer held the lock")
            disarm.assert_not_called()
            self.assertIsNone(routes._guard)
        self.assertEqual(output.getvalue(), "Waiting for the previous app installer to finish.\n")

    def test_only_recognized_transient_units_are_disarmed(self):
        app = "gaming-kit"
        unit = f"bros-app-{app}.service"
        # Captured from the real queued 12.0 worker. Systemd omitted both stop
        # properties even though the updater passed --all.
        captured = ("LoadState=loaded\nTransient=yes\n"
                    "ExecStart={ path=/usr/lib/bros-install/app-queue ; "
                    "argv[]=/usr/lib/bros-install/app-queue worker gaming-kit ; ignore_errors=no ; "
                    "start_time=[Sat 2026-12-05 21:52:24 UTC] ; stop_time=[n/a] ; "
                    "pid=3013 ; code=(null) ; status=0/0 }\n")
        commands = []

        def systemctl(deadline, *args, **kwargs):
            commands.append(args)
            if "list-units" in args:
                stdout = f"{unit} loaded active running [systemd-run] /usr/lib/bros-install/app-queue worker {app}\n"
            elif "show" in args:
                stdout = properties
            else:
                stdout = ""
            return subprocess.CompletedProcess(args, 0, stdout, "")

        with patch.object(routes, "systemctl", side_effect=systemctl):
            stop = ("--user", "--machine=1000@.host", "stop", unit)
            for suffix in ("", "ExecStop=\nExecStopPost=\n", "ExecStopPost=\n"):
                with self.subTest(suffix=suffix):
                    properties = captured + suffix
                    commands.clear()
                    self.assertEqual(routes.stop_legacy_units(1000, 0), {app})
                    self.assertEqual(commands[-1], stop)
            for properties in (captured + "ExecStop=another-command=\n", captured + "ExecStopPost=another-command\n",
                               captured.replace("worker gaming-kit", "worker flathub"),
                               captured.replace("Transient=yes", "Transient=no"), captured + captured.splitlines()[-1]):
                with self.subTest(properties=properties):
                    commands.clear()
                    self.assertEqual(routes.stop_legacy_units(1000, 0), set())
                    self.assertNotIn(stop, commands)

    def test_stale_receipts_stay_canceled_across_restore(self):
        for app, status in (("discord", "queued"), ("flathub", "downloading"), ("steam", "installing"),
                            ("wordcraft", "done")):
            queue.record(self.jobs / app, status)
        argv = [sys.executable, "-I", "-c", routes.CANCEL_RECEIPTS, str(self.home / ".local/state")]
        result = subprocess.run(argv, check=True, text=True, capture_output=True)
        self.assertEqual(set(result.stdout.splitlines()), {"discord", "flathub", "steam"})
        for app in result.stdout.splitlines():
            self.assertEqual(queue.read(self.jobs / app)["state"], "canceled")
        self.assertEqual(queue.read(self.jobs / "wordcraft")["state"], "done")
        self.assertEqual(subprocess.run(argv, check=True, capture_output=True).stdout, b"")

    def test_steam_gate_requires_marker_and_native_client(self):
        with (patch.object(queue, "LIB", self.root / routes.LIB),
              patch.object(queue, "STEAM_NATIVE", self.root / "usr/bin/steam"),
              patch.object(queue, "STEAM_WRAPPER", self.root / "usr/local/bin/steam"),
              patch.object(queue, "system_file", side_effect=lambda path, **_: path.is_file())):
            wrapper = self.put("usr/local/bin/steam", mode=0o755)
            self.assertIsNone(queue.steam_executable())
            self.put(routes.STEAM_PROFILE)
            self.assertIsNone(queue.steam_executable())
            native = self.put("usr/bin/steam", mode=0o755)
            self.assertEqual(queue.steam_executable(), str(wrapper))
            wrapper.unlink()
            with patch.object(queue, "hypr") as hypr, patch.object(queue.subprocess, "run") as run:
                queue.sign_in()
                self.assertEqual(run.call_args.args[0][-1], str(native))
                hypr.assert_called()
            with patch.object(queue, "prewarm", return_value="started") as prewarm:
                self.assertTrue(queue.steam_status(self.jobs, first_session=True)["installed"])
                prewarm.assert_called_once_with(str(native))
                self.assertEqual(queue.steam_status(self.jobs, first_session=True)["prewarm"], "started")
                prewarm.assert_called_once()
            (self.root / routes.STEAM_PROFILE).unlink()
            self.assertEqual(queue.steam_status(self.jobs)["prewarm"], "unavailable")
            with self.assertRaisesRegex(ValueError, "unavailable"):
                queue.sign_in()

    def test_the_bros_launcher_is_steam_and_only_setup_starts_it_early(self):
        with (patch.object(queue, "LIB", self.root / routes.LIB),
              patch.object(queue, "STEAM_NATIVE", self.root / "usr/bin/steam"),
              patch.object(queue, "STEAM_WRAPPER", self.root / routes.STEAM_WRAPPER),
              patch.object(queue, "system_file", side_effect=lambda path, **_: path.is_file()),
              patch.object(queue, "job_dir", return_value=self.jobs), patch.object(queue.os, "geteuid", return_value=1000),
              patch.object(queue, "first_account", return_value=True),
              patch.object(queue, "prewarm", return_value="started") as prewarm):
            self.put(routes.STEAM_PROFILE, "steam\n")
            self.put(routes.STEAM_WRAPPER, routes.HYBRID_STEAM_WRAPPER.decode(), 0o755)
            self.assertIsNone(queue.steam_executable())  # It only passes on to a client that isn't here.
            for finished in (True, False):
                if finished:
                    self.put(routes.SETUP_DONE)
                else:
                    (self.root / routes.SETUP_DONE).unlink()
                routes.activate(self.root, True)
                self.assertEqual(queue.steam_executable(), str(self.root / routes.STEAM_WRAPPER))
                queue.main(["first-session"])
                self.assertEqual(prewarm.called, not finished)

    def test_steam_files_of_the_person_stay(self):
        own = self.put(routes.STEAM_WRAPPER, "#!/bin/sh\nexec my-steam\n", 0o755)
        routes.activate(self.root, True)
        self.assertEqual(own.read_text(), "#!/bin/sh\nexec my-steam\n")
        self.assertFalse((self.root / routes.STEAM_ENTRY).exists())
        own.unlink()
        entry = self.put(routes.STEAM_ENTRY, "[Desktop Entry]\nExec=my-steam\n")
        self.assertEqual(routes.steam_routes(self.root), [routes.STEAM_WRAPPER])
        entry.write_text("[Desktop Entry]\nExec=/usr/local/bin/steam %U\n\n[Desktop Action Store]\nExec=/usr/local/bin/steam steam://store\n")
        self.assertEqual(routes.steam_routes(self.root), [routes.STEAM_WRAPPER, routes.STEAM_ENTRY, routes.STEAM_LINKS])

    def test_steam_wrapper_skips_absent_and_custom_files(self):
        path = self.root / routes.STEAM_WRAPPER
        routes.migrate_steam_wrapper(self.root)
        self.assertFalse(path.exists())
        edited = self.put(routes.STEAM_WRAPPER, "# custom Steam launch\n", 0o755)
        routes.migrate_steam_wrapper(self.root)
        self.assertEqual(edited.read_text(), "# custom Steam launch\n")
        edited.write_bytes(routes.FACTORY_STEAM_WRAPPER)
        edited.chmod(0o750)
        routes.migrate_steam_wrapper(self.root)
        self.assertEqual(edited.read_bytes(), routes.FACTORY_STEAM_WRAPPER)
        self.assertEqual(edited.stat().st_mode & 0o777, 0o750)
        target = self.put("usr/local/bin/custom-steam", mode=0o755)
        edited.unlink()
        edited.symlink_to(target.name)
        routes.migrate_steam_wrapper(self.root)
        self.assertTrue(edited.is_symlink())
        self.assertEqual(target.read_text(), "legacy")
        edited.unlink()
        edited.symlink_to("/usr/bin/steam")
        routes.migrate_steam_wrapper(self.root)
        self.assertTrue(edited.is_symlink())

    @unittest.skipUnless(os.geteuid() == 0 and os.getegid() == 0, "requires a disposable root namespace")
    def test_steam_reexec_preserves_arguments_and_sets_vulkan_offload_on_hybrid(self):
        wrapper = self.put(routes.STEAM_WRAPPER, routes.FACTORY_STEAM_WRAPPER.decode(), 0o755)
        shadow = self.put("shadow/bin/steam", """\
#!/bin/sh
if [ -e "$SINGLETON" ]; then
    echo "Steam is already running" >&2
    exit 1
fi
exit 2
""", 0o755)
        native = self.put("usr/bin/steam", """\
#!/bin/sh
if [ "$1" = --handoff ]; then
    shift
    [ -e "$SINGLETON" ] || exit 3
    printf '%s\\0' "${__NV_PRIME_RENDER_OFFLOAD:-unset}" "${__VK_LAYER_NV_optimus:-unset}" "${__GLX_VENDOR_LIBRARY_NAME:-unset}" "$@"
    exit 0
fi
: > "$SINGLETON"
exec steam --handoff "$@"
""", 0o755)
        singleton = self.root / "singleton"
        wake = self.root / "wake"
        self.put("usr/bin/lspci", '#!/bin/sh\nprintf "wake\\n" >"$WAKE"\nexit 1\n', 0o755)
        env = {"PATH": f"{shadow.parent}:{native.parent}", "SINGLETON": str(singleton), "WAKE": str(wake)}
        args = ["-silent", "steam://rungameid/42?foo=a&bar=b", "two words", ""]
        failed = subprocess.run([native, *args], env=env, capture_output=True)
        self.assertEqual(failed.returncode, 1)
        self.assertIn(b"Steam is already running", failed.stderr)
        singleton.unlink()
        routes.migrate_steam_wrapper(self.root)
        self.assertEqual(wrapper.read_bytes(), routes.HYBRID_STEAM_WRAPPER)
        before = wrapper.stat()
        routes.migrate_steam_wrapper(self.root)
        self.assertEqual(wrapper.stat().st_ino, before.st_ino)
        fixture = wrapper.read_text().replace("/usr/bin", str(native.parent))
        fixture = fixture.replace(str(native.parent / "timeout"), "/usr/bin/timeout")
        # Reuse a harmless character device for the hybrid marker in the fixture.
        wrapper.write_text(fixture.replace("/dev/dri/bros-nvidia", "/dev/null"))
        result = subprocess.run([wrapper, *args], env=env, capture_output=True, check=True)
        suffix = [*(arg.encode() for arg in args), b""]
        self.assertEqual(result.stdout.split(b"\0"), [b"1", b"NVIDIA_only", b"unset", *suffix])
        self.assertEqual(wake.read_text(), "wake\n")
        singleton.unlink()
        wake.unlink()
        wrapper.write_text(fixture.replace("/dev/dri/bros-nvidia", str(self.root / "no-gpu")))
        result = subprocess.run([wrapper, *args], env=env, capture_output=True, check=True)
        self.assertEqual(result.stdout.split(b"\0"), [b"unset", b"unset", b"unset", *suffix])
        self.assertFalse(wake.exists())

    def test_craft_uses_new_worker_and_preserves_user_ownership_receipts(self):
        old = self.jobs / ".files-deckcraft"
        old.write_text("{}")
        for app, state in (("discord", "queued"), ("flathub", "downloading"),
                           ("steam", "installing"), ("wordcraft", "queued")):
            queue.record(self.jobs / app, state)
        with tarfile.open(self.archive, "w:zst") as tar:
            for name in ("bin/wordcraft", "bin/wordcraft-cli", "share/applications/ai.storyteller.wordcraft.desktop"):
                payload = b"fixture"
                info = tarfile.TarInfo(name)
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))
        commands = []

        def stub(argv, **kwargs):
            commands.append(argv)
            return subprocess.CompletedProcess(argv, 0, "inactive\n", "")

        with (patch.dict(os.environ, {"HOME": str(self.home), "XDG_STATE_HOME": str(self.home / ".local/state"),
                                      "HYPRBRO_NO_LIVE": "1"}),
              patch.object(queue.os, "geteuid", return_value=1000),
              patch.object(queue.craft, "ARCHIVE", self.archive),
              patch.object(queue, "steam_executable", return_value=None),
              patch.object(queue.subprocess, "run", side_effect=stub),
              contextlib.redirect_stdout(io.StringIO()) as output):
            for args in (["worker", "wordcraft"], ["worker", "discord"], ["queue", "flathub"], ["queue", "steam"]):
                with self.assertRaises(ValueError):
                    queue.main(args)
            queue.main(["status"])
            self.assertEqual(json.loads(output.getvalue())["items"], {})
            self.assertEqual(commands, [])
            for app in ("discord", "flathub", "steam", "wordcraft"):
                self.assertEqual(queue.read(self.jobs / app)["state"], "canceled")
            self.assertTrue(old.exists())
            queue.main(["queue", "wordcraft"])
            self.assertEqual(commands[-1][-2:], ["craft-worker", "wordcraft"])
            queue.main(["cancel", "wordcraft"])
            queue.main(["craft-worker", "wordcraft"])
            self.assertFalse((self.home / ".local/bin/wordcraft").exists())
            queue.main(["queue", "wordcraft"])
            queue.main(["craft-worker", "wordcraft"])
            craft_bin = self.home / ".local/bin/wordcraft"
            self.assertTrue(os.access(craft_bin, os.X_OK))
            self.assertTrue(old.exists())
            craft_bin.write_text("my local edit")
            queue.main(["uninstall", "wordcraft"])
            self.assertEqual(craft_bin.read_text(), "my local edit")
            self.assertFalse((self.home / ".local/bin/wordcraft-cli").exists())
        self.assertTrue(all(cmd[0] in {"systemd-run", "systemctl"} for cmd in commands))


if __name__ == "__main__":
    unittest.main(verbosity=2)
