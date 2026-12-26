#!/usr/bin/python3 -IB
"""Apps come back where they were. No real desktop, app, power management, journal or user data."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/"peaceout/lib"), str(ROOT/"peaceout/test")]
import apps_back
import bring_back
import desk
import reopen
import settings
import work
from halfpipe import Halfpipe

LAUNCHERS = {
    "hyprbro-term": ("HyprBro Terminal", "bro-term", "System;TerminalEmulator;", "StartupWMClass=hyprbro-term\n"),
    "org.kde.dolphin": ("Dolphin", "dolphin %u", "System;FileManager;", ""),
    "firefox": ("Firefox", "firefox %u", "Network;WebBrowser;", "StartupWMClass=firefox\n"),
    "code": ("Editor", "code --unity %F", "Development;", "StartupWMClass=Code\n"),
    "gimp": ("GNU Image Manipulation Program", "gimp-2.10 %U", "Graphics;", ""),
    "org.keepassxc.KeePassXC": ("KeePassXC", "keepassxc %f", "Utility;Security;", ""),
    "discover": ("Discover", "discover", "System;PackageManager;", ""),
    "quake": ("Quake", "quake", "Game;", ""),
    "partitions": ("Partitions", "partitions", "System;", ""),
    "org.pwmt.zathura": ("Zathura", "zathura %U", "Office;Viewer;", ""),
    "mpv": ("mpv", "mpv -- %U", "AudioVideo;Player;", "MimeType=audio/flac;video/mp4;\n"),
    "steam": ("Steam", "steam %U", "Network;Game;", ""),
}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, HYPRBRO_CONFIG=tmp.name+"/config", HYPRBRO_STATE=tmp.name+"/state", HOME=tmp.name+"/home",
                         HYPRLAND_INSTANCE_SIGNATURE="one", XDG_RUNTIME_DIR=tmp.name, XDG_DATA_HOME=tmp.name+"/share",
                         XDG_DATA_DIRS=tmp.name+"/none", PATH=tmp.name+"/bin:"+os.environ["PATH"], HYPRBRO_ROOT=str(ROOT))
        env.start()
        self.addCleanup(env.stop)
        for folder in ("share/applications", "bin", "home/music"):
            (self.root/folder).mkdir(parents=True)
        for name, (label, command, kinds, more) in LAUNCHERS.items():
            (self.root/f"share/applications/{name}.desktop").write_text(
                f"[Desktop Entry]\nType=Application\nName={label}\nExec={command}\nCategories={kinds}\n{more}")
            program = self.root/"bin"/command.split()[0]
            program.touch(0o755)
        work.runtime().mkdir(parents=True)

    def desktop(self, *args, **more):
        folder = self.root/"hypr"/os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
        folder.mkdir(exist_ok=True)
        pipe = Halfpipe(folder, *args, **more)
        self.addCleanup(pipe.close)
        return pipe

    def again(self, *args, **more):
        """The next start of the desktop."""
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] += "x"
        return self.desktop(*args, **more)

    def record(self):
        return json.loads((work.state()/"windows").read_bytes())

    def back(self, record, meanwhile=lambda: None):
        with patch.multiple(bring_back, FIRST=1, NEXT=.6, SETTLE=.4):
            bring = bring_back.Bring(desk.check(record))
            ready = threading.Event()
            thread = threading.Thread(target=bring.run, args=(ready.set,), daemon=True)
            thread.start()
            meanwhile()
            thread.join(20)
            self.assertFalse(thread.is_alive())
            self.assertTrue(ready.is_set())
        return bring


class Remember(Base):
    def test_everything_but_what_never_returns(self):
        pipe = self.desktop({"eDP-1": "2"})
        web = pipe.open("firefox", "Cats — Mozilla Firefox", pid=7)
        pipe.open("firefox", "Secret — Mozilla Firefox Private Browsing", pid=7)
        pipe.open("firefox", "Picture-in-Picture", pid=7, floating=True)
        pipe.open("org.keepassxc.KeePassXC", "Bank", pid=8)
        pipe.open("discover", "Updates", pid=9)
        pipe.open("quake", "Quake", pid=10)
        for name in ("partitions", "org.pwmt.zathura", "mpv"):
            pipe.open(name, "x", pid=12)
        pipe.open("steam_app_220", "A game", pid=11)
        pipe.open("unheard-of", "Something", pid=2**30)
        gimp = pipe.open("Gimp-2.10", "holiday.xcf", desk="name:art", pid=13)
        pipe.open("steam", "Steam", desk="special:games", pid=14)
        reopen.Memory().save()
        text = (work.state()/"windows").read_text()
        record = desk.check(self.record())
        self.assertEqual([(r["app"], r["desk"]) for r in record["windows"]],
                         [("firefox", "2"), ("gimp", "name:art"), ("steam", "special:games")])
        for private in ("Cats", "Secret", "Bank", "holiday", web, gimp):
            self.assertNotIn(private, text)
        self.assertEqual((work.state()/"windows").stat().st_mode & 0o777, 0o600)

    def test_a_busy_files_window_keeps_its_place_and_says_its_folder_later(self):
        pipe = self.desktop({"eDP-1": "1"})
        pipe.open("org.kde.dolphin", "music — Dolphin", pid=os.getpid())
        busctl, memory = self.root/"bin/busctl", reopen.Memory()
        for answer, folder in ("exit 1", None), ("echo b true", str(self.root/"home/music")):
            busctl.write_text("#!/bin/sh\n" + answer + "\n")
            busctl.chmod(0o755)
            memory.save()
            self.assertEqual([(row["app"], row.get("folder")) for row in self.record()["windows"]], [("org.kde.dolphin", folder)])

    def test_each_terminal_keeps_its_own_folder(self):
        # This test is the terminal: one program with two windows, and a shell of its own in each.
        script = self.root/"shell"
        script.write_text("read -r _\n")
        shells = [subprocess.Popen(["bash", str(script)], cwd=where, stdin=subprocess.PIPE, env={**os.environ, "KITTY_WINDOW_ID": n})
                  for n, where in (("2", self.root/"home/music"), ("1", self.root/"bin"))]
        self.addCleanup(lambda: [(p.communicate(b"\n"), p.wait()) for p in shells])
        pipe = self.desktop({"eDP-1": "1"})
        pipe.open("hyprbro-term", "a", pid=os.getpid())
        hidden = pipe.open("hyprbro-term", "b", pid=os.getpid(), hidden=True)
        pipe.open("mpv", "film", pid=2**30, desk="4", swallowing=hidden)      # it started a film and waits behind it
        end = time.monotonic() + 5
        while any(Path(f"/proc/{p.pid}/exe").readlink().name != "bash" for p in shells) and time.monotonic() < end:
            time.sleep(.01)
        reopen.Memory().save()
        self.assertEqual([(r["folder"], r["desk"]) for r in self.record()["windows"]],
                         [(str(self.root/"bin"), "1"), (str(self.root/"home/music"), "4")])

    def test_an_app_that_asks_to_save_loses_nothing(self):
        pipe = self.desktop({"eDP-1": "1"})
        first, second, gimp = pipe.open("Code", "a", pid=5), pipe.open("steam", "b", pid=6), pipe.open("gimp", "c", pid=7)
        memory = reopen.Memory()
        memory.save()
        before = self.record()
        work.freeze(True)
        for address in (first, second):
            pipe.shut(address)
            memory.close(address)
        memory.save()
        self.assertEqual(self.record(), before)
        work.freeze(False)          # GIMP asked, so Peace Out stopped
        memory.save()
        self.assertEqual({r["app"] for r in self.record()["windows"]}, {"code", "steam", "gimp"})
        self.assertEqual(self.record()["desks"][0]["tiles"].count("("), 2)
        pipe.shut(gimp)             # "Save" also closes it
        memory.close(gimp)
        memory.save()
        self.assertEqual({r["app"] for r in self.record()["windows"]}, {"code", "steam", "gimp"})
        memory.until = 0
        steam = pipe.open("steam", "b", pid=6)
        memory.save()
        pipe.shut(steam)            # this one the person closed
        memory.close(steam)
        with patch.object(reopen, "shutting_down", return_value=False):
            memory.save()
        self.assertEqual({r["app"] for r in self.record()["windows"]}, {"code", "gimp"})

    def test_off_remembers_nothing(self):
        pipe = self.desktop({"eDP-1": "1"})
        pipe.open("gimp", "a")
        memory = reopen.Memory()
        memory.save()
        work.choose("off")
        self.assertFalse((work.state()/"windows").exists())
        memory.save()
        self.assertFalse((work.state()/"windows").exists())
        work.choose("on")
        memory.save()
        self.assertTrue((work.state()/"windows").exists())

    def test_a_damaged_record_is_no_record(self):
        for text in (b"", b"[]", b'{"v":2}', b'[{"app":"kitty"}]', b'{"v":2,"salt":"00000000","desks":[],"windows":[{"app":"$(x)"}]}'):
            work.atomic(work.state()/"windows", text)
            self.assertIsNone(work.load(work.state()))


class Return(Base):
    def test_a_whole_desktop(self):
        pipe = self.desktop({"DP-1": "3", "eDP-1": "1"})
        code = pipe.open("Code", "main.c", desk="3", pid=5)
        gimp = pipe.open("gimp", "a", desk="3", pid=6)
        steam = pipe.open("steam", "s", desk="3", pid=7)
        for i in range(5):
            pipe.open("firefox", f"Page {i} — Mozilla Firefox", desk=str(i % 2 * 4 + 1), pid=8, floating=i == 4,
                      at=[1000 + 100, 80], size=[300, 200])
        pipe.trees["=3"] = f"v1.2000({gimp},h0.7000({steam},{code}))"
        pipe.active = steam
        reopen.Memory().save()
        record = self.record()

        # Firefox opens its windows in an order of its own, and says which is which only later.
        apps = {"code": ("Code", ["main.c"]), "gimp": ("gimp", ["b"]), "steam": ("steam", ["s"]), "firefox": ("firefox", ["Mozilla Firefox"]*5)}
        pipe = self.again({"DP-1": "2", "eDP-1": "1"}, apps)
        opened = []

        def name_them():
            end = time.monotonic() + 5
            while len(opened) < 5 and time.monotonic() < end:
                opened[:] = [a for a, w in pipe.windows.items() if w["class"] == "firefox"]
                time.sleep(.02)
            for i, address in zip((3, 1, 4, 0, 2), opened):
                pipe.title(address, f"Page {i} — Mozilla Firefox")
        self.back(record, name_them)
        at = {w["title"].partition(" —")[0]: (w["desk"], w["floating"]) for w in pipe.windows.values()}
        self.assertEqual(at, {"main.c": ("3", False), "b": ("3", False), "s": ("3", False), "Page 0": ("1", False), "Page 1": ("5", False),
                              "Page 2": ("1", False), "Page 3": ("5", False), "Page 4": ("1", True)})
        name = {w["class"]: a for a, w in pipe.windows.items() if w["desk"] == "3"}
        self.assertEqual(pipe.split("3"), f"v1.2000({name['gimp']},h0.7000({name['steam']},{name['Code']}))")
        self.assertEqual((pipe.view, pipe.focused, pipe.active), ({"DP-1": "3", "eDP-1": "1"}, "DP-1", name["steam"]))
        self.assertFalse(any(rule["on"] for rule in pipe.rules.values()))
        self.assertFalse((work.state()/"opening").exists())
        self.assertEqual(sum("exec_cmd" in line and "firefox" in line for line in pipe.log), 1)

    def test_nobody_moves_for_the_next_one(self):
        pipe = self.desktop({"eDP-1": "1"})
        names = {"gimp": "gimp", "steam": "steam", "code": "Code"}
        gimp, steam, code = (pipe.open(name, "a", pid=n) for n, name in enumerate(names.values()))
        pipe.trees["=1"] = f"h0.8000({gimp},v1.0000({steam},{code}))"
        pipe.active = steam
        reopen.Memory().save()
        record = self.record()
        for ways, motion, gone in (("glide", "full", False), ("place", "full", False), ("glide", "less", False), ("glide", "full", True)):
            settings.main("set", "arrive", ways)
            pipe = self.again({"eDP-1": "1"}, {app: (name, ["a"]) for app, name in names.items() if not (gone and app == "steam")})
            told = []
            with (patch.dict(os.environ, HYPRBRO_MOTION=motion), patch.object(work, "atomic", lambda path, data, real=work.atomic: (
                    path.name.startswith("kept-places.") and told.append({row["place"] for row in json.loads(data)["open"]}), real(path, data))[1])):
                self.back(record)
            # Little Bro hears which places are open, and that none is in the end.
            self.assertEqual(told[0], {1, 2, 3})
            if gone:
                self.assertEqual(told[-1], {2})
            self.assertEqual(list((self.root/"hyprbro").glob("kept-places.*")), [])
            at = {w["class"]: a for a, w in pipe.windows.items()}
            layouts = [line for line in pipe.log if "layout(" in line]
            self.assertIn("arrange h0.8000(_1,v1.0000(_2,_3))", layouts[0])
            glides = [rule["way"] for rule in pipe.rules.values() if rule["way"] != "glide 0 0"]
            self.assertEqual(bool(glides), ways == "glide" and motion == "full")
            if gone:        # its place closes, and that is the only time somebody moves
                self.assertEqual([line.partition('"')[2][:13] for line in layouts[1:]], ["closeplaces 2"])
                self.assertEqual(pipe.split("1"), f"h0.8000({at['gimp']},{at['Code']})")
            else:
                self.assertEqual(layouts[1:], [])
                self.assertEqual(pipe.split("1"), f"h0.8000({at['gimp']},v1.0000({at['steam']},{at['Code']}))")

    def test_a_missing_display_gets_its_workspace_back(self):
        pipe = self.desktop({"DP-1": "4", "eDP-1": "1"})
        pipe.open("gimp", "a", desk="4")
        reopen.Memory().save()
        away = self.record()
        pipe = self.again({"eDP-1": "1"}, {"gimp": ("gimp", ["a"])})
        self.back(away)
        self.assertEqual((pipe.where["4"], pipe.view), ("eDP-1", {"eDP-1": "1"}))
        memory = reopen.Memory(away)
        memory.save()
        home = {d["id"]: d["display"] for d in away["desks"]}
        self.assertEqual({d["id"]: d["display"] for d in self.record()["desks"]}["4"], home["4"])
        pipe.view["DP-1"], pipe.where["2"] = "2", "DP-1"
        memory.came_back()
        self.assertEqual(pipe.where["4"], "DP-1")

    def test_the_person_goes_first(self):
        pipe = self.desktop({"eDP-1": "1"})
        gimp = pipe.active = pipe.open("gimp", "a")
        reopen.Memory().save()
        record = self.record()
        pipe = self.again({"eDP-1": "1"}, {"gimp": ("gimp", ["a"])})

        def leave():
            while not any("exec_cmd" in line for line in pipe.log):
                time.sleep(.005)
            pipe.dispatch('focus({ workspace = "7" })')
        with patch.object(Halfpipe, "open", lambda self, *a, real=Halfpipe.open, **k: (time.sleep(.2), real(self, *a, **k))[1]):
            self.back(record, leave)
        self.assertEqual((pipe.view, pipe.active), ({"eDP-1": "7"}, ""))
        self.assertEqual([w["desk"] for w in pipe.windows.values()], ["1"])

    def test_somebody_who_goes_ahead_can_type_in_what_arrives(self):
        pipe = self.desktop({"eDP-1": "1"})
        pipe.active = pipe.open("gimp", "a")
        pipe.open("code", "b", desk="7", pid=2)
        reopen.Memory().save()
        record = self.record()
        pipe = self.again({"eDP-1": "1"}, {"gimp": ("gimp", ["a"]), "code": ("Code", ["b"])})

        def go_ahead():
            while not any("exec_cmd" in line and "code" in line for line in pipe.log):
                time.sleep(.005)
            with pipe.lock:
                pipe.dispatch('focus({ workspace = "7" })')
        with patch.object(Halfpipe, "start", lambda self, *a, real=Halfpipe.start: (time.sleep(.2), real(self, *a))[1]):
            self.back(record, go_ahead)
        self.assertEqual((pipe.view["eDP-1"], pipe.windows[pipe.active]["class"]), ("7", "Code"))

    def test_gone_app_and_older_halfpipe(self):
        pipe = self.desktop({"eDP-1": "1"}, tells=False)
        pipe.open("gimp", "a", size=[300, 800])
        pipe.open("Code", "b", at=[300, 0], size=[700, 800], pid=2)
        pipe.open("steam", "c", pid=3, fullscreen=1)
        reopen.Memory().save()
        record = self.record()
        (self.root/"bin/steam").unlink()
        pipe = self.again({"eDP-1": "1"}, {"gimp": ("gimp", ["a"]), "code": ("Code", ["b"])}, tells=False)
        self.back(record)
        self.assertEqual([w["size"] for w in sorted(pipe.windows.values(), key=lambda w: w["class"])], [[700, 800], [300, 800]])

    def test_commands_come_from_launchers_only(self):
        apps = apps_back.Apps()
        odd = self.root/"home/a; exit 7"
        odd.mkdir()
        self.assertEqual(apps_back.command(apps.entry("org.kde.dolphin"), str(odd)),
                         (["dolphin", "--new-window", str(odd)], {}, str(self.root/"home")))
        self.assertEqual(apps_back.command(apps.entry("org.kde.dolphin"), "/not/there")[0][-1], str(self.root/"home"))
        argv, env, _ = apps_back.command(apps.entry("firefox"))
        self.assertEqual(argv, ["firefox"])
        self.assertIn('resume_session_once", true, locked', env["MOZ_DEFAULT_PREFS"])
        self.assertEqual(apps_back.command(apps.entry("code"))[0], ["code", "--unity"])
        argv = apps_back.command(apps.entry("hyprbro-term"), str(odd))[0]
        self.assertEqual(argv[argv.index("--directory") + 1], str(odd))
        self.assertIsNone(apps.entry("org.keepassxc.KeePassXC"))


class SignIn(Base):
    RECORD = {"v": 2, "salt": "00000000", "focus": 0, "desks": [{"id": "1", "display": None, "tiles": "h1.0000(0,1)"}],
              "windows": [{"app": app, "class": app, "proc": i, "desk": "1", "box": [0, 0, 1, 1]} for i, app in enumerate(("gimp", "steam"))]}

    def start(self, signature, **marks):
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = signature
        work.runtime().mkdir(exist_ok=True)
        for name, data in marks.items():
            work.atomic(work.state()/name, data)
        return work.claim()

    def test_asks_only_after_a_crash_and_only_once(self):
        here = {**self.RECORD, "boot": work.boot()}
        data = json.dumps(here).encode()
        self.assertEqual(self.start("a", windows=data), (here, []))                                 # it stopped on its own
        self.assertEqual(work.claim(), (None, None))
        self.assertEqual(self.start("b", left=b""), (here, None))                                   # log out, Soft Reset
        self.assertEqual(self.start("c", opening=b'["gimp"]', left=b""), (here, ["gimp"]))
        before = {**self.RECORD, "boot": "another"}
        self.assertEqual(self.start("d", windows=json.dumps(before).encode()), (before, None))      # restart, power cut
        work.choose("fresh")
        self.assertEqual(self.start("e"), (None, None))
        self.assertEqual(self.start("f"), (before, None))
        work.choose("off")
        self.assertEqual(self.start("g", windows=data), (None, None))

    def test_the_card(self):
        async def answer(code, stopped):
            card = AsyncMock(returncode=0)
            card.stdout.read.return_value = code + b"\n"
            with patch.object(reopen.asyncio, "create_subprocess_exec", AsyncMock(return_value=card)) as start:
                record = await reopen.Session(AsyncMock()).question(self.RECORD, stopped)
            return record, start.call_args.args[4:]
        self.assertEqual(asyncio.run(answer(b"fresh", ["steam"])), (None, (
            "BrOS stopped while Steam was opening.", "rest=All but Steam", "all=Everything", "fresh=Start fresh")))
        self.assertEqual(asyncio.run(answer(b"all", [])), (self.RECORD, (
            "BrOS stopped unexpectedly.", "all=Bring them back", "fresh=Start fresh")))
        self.assertEqual(asyncio.run(answer(b"", ["gimp", "steam"]))[0], None)      # no card could be shown
        rest, _ = asyncio.run(answer(b"rest", ["gimp"]))
        self.assertEqual(([w["app"] for w in rest["windows"]], rest["desks"][0]["tiles"], rest["focus"]), (["steam"], "0", None))

    def test_session_from_sign_in_to_record(self):
        async def check():
            pipe = self.desktop({"eDP-1": "1"}, {"gimp": ("gimp", ["a"]), "steam": ("steam", ["b"])})
            work.atomic(work.state()/"windows", json.dumps({**self.RECORD, "boot": "another"}).encode())
            report = AsyncMock()
            session = reopen.Session(report)
            task = asyncio.create_task(session.run())
            with patch.object(reopen.Memory, "save", autospec=True, side_effect=reopen.Memory.save) as save:
                while not save.call_count:
                    await asyncio.sleep(.05)
                await asyncio.sleep(1.2)
                self.assertEqual(save.call_count, 1)        # nothing changes, nothing runs
                self.assertEqual({w["class"] for w in pipe.windows.values()}, {"gimp", "steam"})
                session.feed([b"openwindow>>1", b"brosresize>>", b"closewindow>>1"])
                await asyncio.sleep(1.2)
                self.assertEqual(save.call_count, 2)
            report.assert_not_called()
            pipe.close()                    # the desktop goes away, and so does the helper
            self.assertEqual(await session.child, 1)
            task.cancel()
        asyncio.run(asyncio.wait_for(check(), 30))


if __name__ == "__main__":
    unittest.main()
