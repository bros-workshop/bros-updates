"""Edge uses local Git history and snapshots the desktop before installing."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from contextlib import nullcontext, redirect_stdout
import io
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import update


class LocalEdge(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        home = Path(directory)
        state = home / "updates"
        release = home / "release"
        repo = home / "repo"
        repo.mkdir()
        release.mkdir()
        self.enterContext(patch.multiple(update, HOME=home, REPO=repo, EDGE_REPO=repo,
                                        STATE=state, STATUS=state / "status.json",
                                        RECORD=state / "releases.json", RELEASE=release,
                                        CONFIG=home / "config"))
        update.git("init", "-q", "-b", "main")
        (repo / "desktop").write_text("base")
        self.commit("base")
        self.base = update.local_head()
        (release / self.base).mkdir()
        (release / "current").symlink_to(self.base)
        self.config = {"channel": "edge", "source": ""}
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    def commit(self, message):
        update.git("add", ".")
        update.git("-c", "user.name=Tester", "-c", "user.email=test@example.invalid",
                   "-c", "commit.gpgSign=false", "commit", "-qm", message)

    def cli(self, *args):
        with patch.object(sys, "argv", ["bro update", *args]):
            update.main()

    def test_channel_switch(self):
        self.assertEqual(update.defaults()["channel"], "stable")
        self.cli("set-channel", "edge")
        self.assertEqual(update.defaults()["channel"], "edge")
        self.cli("set-channel", "stable")
        self.assertEqual(update.defaults()["channel"], "stable")

    def test_edge_update_takes_precedence_over_workbench(self):
        update.save(update.RECORD, {"current": {"commit": self.base, "workbench": True}})
        for args in ((), ("me",)):
            with self.subTest(args=args):
                with self.assertRaisesRegex(update.UpdateError, "private workbench"):
                    self.cli(*args)

        self.cli("set-channel", "edge")
        for args in ((), ("me",)):
            with self.subTest(args=args):
                self.output.truncate(0)
                self.output.seek(0)
                self.cli(*args)
                self.assertIn("You're running the latest checkout commit.", self.output.getvalue())

        self.cli("set-channel", "stable")
        with self.assertRaisesRegex(update.UpdateError, "private workbench"):
            self.cli("me")

    def test_channel_switch_pauses_and_restores_workbench_timer(self):
        workbench = update.CONFIG.parent / "workbench.json"
        update.save(workbench, {"source": str(update.REPO)})
        timer = update.WORKBENCH_TIMER
        with (patch.dict(os.environ, {"HYPRBRO_NO_LIVE": "0"}),
              patch.object(update, "run",
                           side_effect=[SimpleNamespace(returncode=0), None,
                                        SimpleNamespace(returncode=1), None]) as run):
            self.cli("set-channel", "edge")
            self.assertIn("Automatic workbench checks are off.\n", self.output.getvalue())
            self.cli("set-channel", "edge")
            self.cli("set-channel", "stable")

        self.assertEqual(run.call_args_list, [
            call("systemctl", "--user", "is-enabled", timer, check=False),
            call("systemctl", "--user", "disable", "--now", timer),
            call("systemctl", "--user", "is-enabled", timer, check=False),
            call("systemctl", "--user", "enable", "--now", timer),
        ])
        self.assertEqual(update.read(workbench, {}), {"source": str(update.REPO)})

    def test_dirty_tree_lists_install_paths(self):
        (update.REPO / "desktop").write_text("edit")
        (update.REPO / "new file").touch()
        ignored = update.REPO / "core/shots"
        ignored.mkdir(parents=True)
        (ignored / "example").touch()
        with self.assertRaises(update.UpdateError) as error:
            update.edge_candidate()
        self.assertIn("desktop", str(error.exception))
        self.assertIn("new file", str(error.exception))
        self.assertNotIn("example", str(error.exception))

    def test_status_reports_local_and_stable_history(self):
        (update.REPO / "desktop").write_text("one")
        self.commit("one")
        installed = update.local_head()
        (update.RELEASE / "current").unlink()
        (update.RELEASE / "current").symlink_to(installed)
        (update.REPO / "desktop").write_text("two")
        self.commit("two")
        update.save(update.STATE / "stable-refs.json",
                    {"source": update.PUBLIC_STABLE, "tag": "v2026.11.0", "commit": self.base,
                     "checked_at": 1})
        status = update.edge_status(self.config)
        self.assertEqual(status["commit"], installed)
        self.assertEqual(status["notice"], "1 commit ahead of what you're running: bro update")
        self.assertIn("1 commit ahead of Stable v2026.11.0", status["summary"])
        self.assertIn("Last Stable check:", status["summary"])
        update.print_edge_status(status)
        self.assertIn("Channel: Edge", self.output.getvalue())
        self.assertIn(f"Installed commit: {installed[:12]}", self.output.getvalue())

        update.git("switch", "-qc", "other", self.base)
        (update.REPO / "desktop").write_text("other")
        self.commit("other")
        self.assertIn("have diverged", update.edge_status(self.config)["notice"])
        update.git("switch", "-q", "--detach", installed)
        self.assertIn("latest checkout commit", update.edge_status(self.config)["notice"])

    def test_stable_ref_check_uses_tag_listing_only_on_unmetered_network(self):
        tags = f"{self.base}\trefs/tags/v2026.11.0^{{}}\n"
        real_run = update.run

        def network(meter):
            def run(*args, **kwargs):
                if args[0] == "nmcli":
                    return SimpleNamespace(stdout=f"full:{meter}\n", returncode=0)
                return real_run(*args, **kwargs)
            return run

        for meter in ("yes", "yes (guessed)", "unknown"):
            with (patch.object(update, "run", side_effect=network(meter)),
                  patch.object(update, "remote_git", side_effect=AssertionError("metered network"))):
                self.assertIn("Last Stable check: never", update.edge_status(self.config, refresh_refs=True)["summary"])
        # nmcli's word for ordinary Wi-Fi nobody marked.
        with (patch.object(update, "run", side_effect=network("no (guessed)")),
              patch.object(update, "remote_git", return_value=SimpleNamespace(stdout=tags)) as remote):
            self.assertIn("even with Stable v2026.11.0", update.edge_status(self.config, refresh_refs=True)["summary"])
            self.assertEqual(remote.call_args.args[:2], ("ls-remote", "--tags"))

    def test_edge_snapshots_and_reinstalls_without_network_or_packages(self):
        (update.REPO / "desktop").write_text("next")
        self.commit("next")
        tip = update.local_head()
        for ident in (self.base, tip):
            tree = update.RELEASE / ident
            (tree / "core/hooks").mkdir(parents=True)
            (tree / "core/update").mkdir()
            (tree / "core/update/protocol").write_text("1\n")
            (tree / "core/update/fixed-release.json").write_text("{}\n")
            (tree / "core/update/system-packages.json").write_text("{}\n")
            (tree / "core/component.json").write_text('{"pacman":["example"]}')
            (tree / "core/hooks/install").touch(mode=0o755)

        steps = []

        def shell(tree, command, *args, **kwargs):
            self.assertTrue(kwargs["no_new_privs"])
            if command == "install":
                self.assertIn("--adopt", args)
                self.assertIn("--no-packages", args)
                self.assertIn("--no-root", args)
                steps.append(("install", tree.name))
            elif commit := kwargs.get("extra", {}).get("HYPRBRO_STAGE_COMMIT"):
                return SimpleNamespace(stdout=commit)
            elif ident := kwargs.get("extra", {}).get("HYPRBRO_ACTIVATE_RELEASE"):
                current = update.RELEASE / "current"
                current.unlink()
                current.symlink_to(ident)

        real_run = update.run

        def local_only(*args, **kwargs):
            if args[0] != "git" or any(word in args for word in ("fetch", "ls-remote")):
                self.fail(f"Unexpected command: {args}")
            return real_run(*args, **kwargs)

        def snapshot():
            steps.append(("snapshot", None))
            return "42"

        with (patch.object(update, "run", side_effect=local_only),
              patch.object(update, "remote_git", side_effect=AssertionError("network")),
              patch.object(update, "fixed_runtime_present", side_effect=AssertionError("freeze")),
              patch.object(update, "installed_components", return_value=["core"]),
              patch.object(update, "shell", side_effect=shell),
              patch.object(update, "sudo_ticket", side_effect=nullcontext),
              patch.object(update.snapshots, "prune"), patch.object(update.snapshots, "finish"),
              patch.object(update, "snapshot", side_effect=update.UpdateError("snapshot failed"))):
            with self.assertRaisesRegex(update.UpdateError, "snapshot failed"):
                update.apply(self.config, None)
            self.assertEqual(steps, [])
            self.assertEqual(update.active_commit(), self.base)
            with patch.object(update, "snapshot", side_effect=snapshot):
                update.apply(self.config, None)
                (update.REPO / "desktop").write_text("preserve this edit")
                update.apply(self.config, "undo")

        self.assertEqual(steps, [("snapshot", None), ("install", tip),
                                 ("snapshot", None), ("install", self.base)])
        self.assertEqual(update.active_commit(), self.base)
        self.assertEqual(update.local_head(), tip)
        self.assertEqual((update.REPO / "desktop").read_text(), "preserve this edit")


if __name__ == "__main__":
    unittest.main()
