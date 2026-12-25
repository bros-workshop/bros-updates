#!/usr/bin/python3 -IB
"""No real system commands, power management, journal or user data."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, AsyncMock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"peaceout/lib"))
import reopen as r
import work


class Reopen(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, HYPRBRO_CONFIG=tmp.name+"/config", HYPRBRO_STATE=tmp.name+"/state",
                         HYPRLAND_INSTANCE_SIGNATURE="one", XDG_RUNTIME_DIR=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        work.runtime().mkdir(parents=True)
        self.windows = work.state()/"windows"

    def test_freeze_once_and_crash(self):
        self.assertEqual(work.mode(), "ask")
        with patch.object(r, "snapshot", return_value=[{"app": r.TERM}]):
            r.save()
            r.save()
        self.assertEqual(self.windows.stat().st_mode & 0o777, 0o600)
        self.assertEqual(r.claim(), [{"app": r.TERM}])
        self.assertIsNone(r.claim())
        work.freeze(True)
        with patch.object(r, "snapshot") as snap:
            r.save()
            snap.assert_not_called()
        self.assertEqual(json.loads(self.windows.read_bytes()), [{"app": r.TERM}])
        work.atomic(work.state()/"opening", b"1")
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "two"
        work.runtime().mkdir()
        self.assertEqual(r.claim(), "crash")
        self.assertEqual(json.loads(self.windows.read_bytes()), [])
        self.assertIsNone(r.claim())

    def test_studio_quickshell_entry_points(self):
        window = {"class": "org.quickshell", "pid": 1}
        with patch.object(r, "desktop") as entry:
            entry.return_value.get_categories.return_value = "Settings;"
            for path in ("studio/launch.qml", "studio/ui/shell.qml", "welcome/ui/shell.qml"):
                cmd = b"qs\0-p\0" + os.fsencode(ROOT/path) + b"\0"
                with patch.object(Path, "read_bytes", return_value=cmd):
                    self.assertEqual(r.identity(window), r.STUDIO if path.startswith("studio/") else None)

    def test_card_copy(self):
        self.assertIn("Terminals open in the folders you left.", (ROOT/"peaceout/lib/reopen.qml").read_text())

    def test_handled_restore_failure_keeps_record(self):
        rows = [{"app": r.WEB}]
        work.atomic(self.windows, json.dumps(rows).encode())
        session = r.Session(AsyncMock())
        session.open = AsyncMock(side_effect=OSError("unavailable"))
        with patch.object(r, "dispatch"), patch.object(r, "query", side_effect=[[], [], OSError("monitor query failed")]), \
                patch.object(r.asyncio, "sleep", new_callable=AsyncMock):
            with self.assertRaisesRegex(OSError, "monitor query failed"):
                asyncio.run(session.restore(rows))
        self.assertFalse((work.state()/"opening").exists())
        self.assertEqual(r.claim(), rows)

    def test_browser_leaves_saved_and_occupied_workspaces_alone(self):
        async def check():
            monitor = dict(name="eDP-1", focused=True, activeWorkspace={"id": 1})
            place = r.Placement(1, r.displays([monitor])[0].key).record()
            session = r.Session(AsyncMock())
            browser, terminal = {"app": r.WEB}, {"app": r.TERM, "place": place}
            session.open = AsyncMock(side_effect=[("0xa", 1), ("0xb", 1)])
            replies = {"monitors": [monitor], "clients": [{"workspace": {"id": 2}}]}
            with patch.object(r, "dispatch") as dispatch, patch.object(r, "fit"), \
                    patch.object(r, "query", side_effect=replies.get), patch.object(r.asyncio, "sleep", new_callable=AsyncMock):
                await session.restore([browser, terminal])
            self.assertEqual([c.args[0] for c in session.open.await_args_list], [terminal, browser])
            dispatch.assert_any_call('focus({ workspace = 3 })')
            dispatch.assert_any_call('window.move({ window = "address:0xb", workspace = 3, follow = false })')
            dispatch.assert_called_with('focus({ workspace = 1 })')
        asyncio.run(check())

    def test_fresh_discards(self):
        work.choose("always")
        work.choose("fresh")
        self.assertEqual(work.mode(), "fresh")
        with patch.object(r, "snapshot") as snap:
            r.save()
            snap.assert_not_called()
        work.choose("ask")
        self.assertEqual(r.claim(), [])

    def test_no_command_or_unapproved_executable(self):
        with patch.object(r, "desktop") as entry:
            path = self.root/"a; exit 7"
            path.mkdir()
            self.assertEqual(r.launch(dict(app=r.TERM, folder=str(path), command="echo text")),
                             ["/usr/bin/kitty", "--directory", str(path)])
            self.assertEqual(r.launch(dict(app=r.WEB, url="https://invalid")), ["/usr/bin/firefox"])
            entry.return_value.get_executable.return_value = "/usr/bin/true"
            self.assertEqual(r.launch(dict(app=r.T3, thread="ignore")), ["/usr/bin/true"])
            with self.assertRaises(ValueError):
                r.launch(dict(app="kitty-extra"))
            entry.return_value = None
            with self.assertRaises(ValueError):
                r.launch(dict(app=r.TERM))

    def test_placements_and_privacy(self):
        client = {"class": r.TERM, "workspace": {"id": 3}, "mapped": True, "hidden": False,
                  "size": [400, 600], "at": [800, 0], "pid": 21, "floating": False,
                  "title": "Private details"}
        replies = {"monitors": [dict(name="DP-2", model="Panel", serial="A12", x=800, y=0,
                                     width=1600, height=1200, scale=2)],
                   "workspaces": [dict(id=3, monitor="DP-2")],
                   "clients": [client, dict(client, workspace={"id": -1}),
                               dict(client, **{"class": r.WEB})]}
        with patch.object(r, "query", side_effect=replies.get), patch.object(r, "desktop") as desktop:
            desktop.return_value.get_categories.return_value = ""
            rows = r.snapshot()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["box"], [0, 0, .5, 1])
        self.assertNotIn("Private", str(rows))
        self.assertEqual(r.Placement.parse(rows[0]["place"]).workspace, 3)

    def test_missing_display_and_refused_app(self):
        async def check():
            display = dict(name="eDP-1", model="Panel", focused=False)
            place = r.Placement(1, r.displays([display])[0].key).record()
            unknown = {**place, "display": "v1:unit:" + "1"*32}
            report = AsyncMock()
            session = r.Session(report)
            session.open = AsyncMock(side_effect=OSError("unavailable"))
            rows = [dict(app=r.TERM, place=unknown), dict(app=r.FILES, place=place),
                    dict(app="steam", place=place), dict(app="gcr-prompter", place=place)]
            with patch.object(r, "query", return_value=[display]), patch.object(r, "dispatch"):
                await session.restore(rows)
            session.open.assert_awaited_once_with(rows[1])
            report.assert_awaited_once_with("Couldn’t reopen Terminal, Files.")
            self.assertFalse((work.state()/"opening").exists())
        asyncio.run(check())

    def test_nothing_to_offer_stays_quiet(self):
        async def check(mode):
            report = AsyncMock()
            session = r.Session(report)
            with patch.object(r, "claim", return_value=[{"app": "steam"}, {"app": "discord"}]), \
                 patch.object(session, "restore", AsyncMock()) as restore, patch.object(r, "save"), \
                 patch.object(r, "mode", return_value=mode):
                task = asyncio.create_task(session.run())
                await asyncio.sleep(.1)
                task.cancel()
                restore.assert_not_called()
                report.assert_not_called()
        for mode in ("ask", "always"):
            asyncio.run(check(mode))

    def test_firefox_restore_is_launch_only(self):
        async def check():
            session = r.Session(AsyncMock())
            before = 'pref("example", false);'
            async def spawn(*args, **kwargs):
                self.assertEqual(args, ("/usr/bin/firefox",))
                self.assertEqual(kwargs["env"]["MOZ_DEFAULT_PREFS"],
                                 before + '\npref("browser.sessionstore.resume_session_once", true, locked);')
                session.mapped.set()
            window = {"class": r.WEB, "mapped": True, "address": "0xabc", "workspace": {"id": 3}}
            with patch.dict(os.environ, MOZ_DEFAULT_PREFS=before), patch.object(r, "desktop"), \
                    patch.object(r, "query", side_effect=[[], [window]]), \
                    patch.object(r.asyncio, "create_subprocess_exec", side_effect=spawn):
                self.assertEqual(await session.open({"app": r.WEB}), ("0xabc", 3))
                self.assertEqual(os.environ["MOZ_DEFAULT_PREFS"], before)
        asyncio.run(check())

    def test_browser_is_one_ordinary_launch(self):
        window = {"class": r.WEB, "pid": 45, "workspace": {"id": 2}, "mapped": True, "hidden": False}
        replies = {"monitors": [dict(name="eDP-1")], "workspaces": [dict(id=2, monitor="eDP-1")],
                   "clients": [window, window]}
        with patch.object(r, "query", side_effect=replies.get), patch.object(r, "desktop"), \
                patch.object(r.firefox, "ordinary", return_value=True) as ordinary:
            self.assertEqual(r.snapshot(), [{"app": r.WEB}])
            ordinary.return_value = False
            self.assertEqual(r.snapshot(), [])

    def test_sentences_and_reset(self):
        sys.path.insert(0, str(ROOT/"lingo/lib"))
        self.addCleanup(sys.path.pop, 0)
        from lingo import catalog, grammar
        cat = catalog.load(use_cache=False)
        for text, value in (("bring everything back", "always"), ("ask me before reopening my work", "ask"),
                            ("start fresh", "fresh")):
            matches, status = grammar.resolve(text, cat, fuzzy=False)
            self.assertEqual((status, matches[0].argv), ("ok", ["peace", "set", "reopen", value]))

    def test_no_timer_at_rest(self):
        async def check():
            session = r.Session(AsyncMock())
            with patch.object(r, "save") as save:
                task = asyncio.create_task(session.run())
                await asyncio.sleep(1)
                self.assertEqual(save.call_count, 1)
                await asyncio.sleep(1)
                self.assertEqual(save.call_count, 1)
                session.feed([b"brosresize>>", b"brosresize>>"])
                await asyncio.sleep(1)
                self.assertEqual(save.call_count, 2)
                task.cancel()
        asyncio.run(check())


if __name__ == "__main__":
    unittest.main()
