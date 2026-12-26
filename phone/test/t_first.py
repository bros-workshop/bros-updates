"""Phone is off until somebody turns it on. Root's switch, the installer that brings it and Phone itself, in a PC of the test's own.

The PC is a jail where this account is root: its own /etc, /run and /usr/lib/hyprbro, a systemctl that keeps a list of what
runs, and a pkexec that is a password card with a test behind it. The helper is really built.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import asyncio
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE / "lib")]
UNITS, ROOTS = Path("/etc/systemd/system"), Path("/usr/lib/hyprbro/phone-door")
COPY = {"switch", "Makefile", "phone-door.c", "bros-phone-door.service", "bros-phone-door.socket", "bros-phone-door-asleep.service", ".bros"}
WAITS, NAP = UNITS / "sockets.target.wants/bros-phone-door.socket", UNITS / "sleep.target.wants/bros-phone-door-asleep.service"
PARTS = {UNITS / "bros-phone-door.service", UNITS / "bros-phone-door.socket", UNITS / "bros-phone-door-asleep.service", WAITS, NAP,
         ROOTS / "phone-door", ROOTS / "on"}
# Starts a unit only when its file is there and its conditions hold, as the real one does.
SYSTEMCTL = r"""#!/usr/bin/python3 -I
import os, sys
from pathlib import Path
words = [w for w in sys.argv[1:] if not w.startswith("-")]
if "--user" in sys.argv:
    open("/run/user-said", "a").write(" ".join(words) + "\n")
    sys.exit()
open("/run/said", "a").write(" ".join(words) + "\n")
runs = Path("/run/runs"); runs.mkdir(exist_ok=True)
if words[0] == "start":
    if os.path.exists("/run/broken"): sys.exit(1)
    for name in words[1:]:
        unit = Path("/etc/systemd/system", name)
        if not unit.exists(): sys.exit(5)
        if all(os.path.exists(l.split("=", 1)[1]) for l in unit.read_text().splitlines() if l.startswith("ConditionPathExists=")):
            (runs / name).touch()
elif words[0] == "stop":
    for name in words[1:]: (runs / name).unlink(missing_ok=True)
"""
PKEXEC = r"""#!/usr/bin/bash
# The password card. /run/card says what the person does with it.
echo "$@" >>/run/cards
[[ $1 != --disable-internal-agent ]] || shift
[[ $1 == /usr/lib/hyprbro/phone-door/switch ]] || exit 127
case $(cat /run/card 2>/dev/null) in
    closed) exit 126 ;;
    wrong) exit 127 ;;
    waits) exec sleep 60 ;;
esac
exec env -i PATH=/usr/sbin:/usr/bin PKEXEC_UID=1000 "$@"
"""


def parts():
    """Everything of Phone's in this PC, but root's copy of the source."""
    found = {p for p in UNITS.rglob("*phone*")} | {p for p in ROOTS.glob("*") if p.name not in COPY}
    return {p for p in found | {p for p in ROOTS.glob(".*") if p.name not in COPY}}


def runs():
    return sorted(p.name for p in Path("/run/runs").glob("*"))


def hook(*words, root=HERE.parent):
    return subprocess.run(["bash", str(HERE / "hooks/install-root"), *words], env={"PATH": "/usr/bin", "HYPRBRO_ROOT": str(root)}, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True).stdout


def switch(word, **more):
    return subprocess.run([str(ROOTS / "switch"), word], text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **more)


def reboot():
    """What a start of the PC would run: units with a link, if their conditions hold."""
    shutil.rmtree("/run/runs", ignore_errors=True)
    for link in UNITS.glob("sockets.target.wants/*"):
        subprocess.run(["systemctl", "start", link.name])
    return runs()


class PC(unittest.TestCase):
    def setUp(self):
        for path in (UNITS, ROOTS, Path("/run/runs"), Path("/run/person")):
            shutil.rmtree(path, ignore_errors=True)
        for name in ("said", "user-said", "cards", "card", "broken"):
            Path("/run", name).unlink(missing_ok=True)
        UNITS.mkdir(parents=True)
        Path("/run/systemd/system").mkdir(parents=True, exist_ok=True)

    def nothing(self):
        self.assertEqual((parts(), runs(), reboot()), (set(), [], []))

    def everything(self):
        self.assertEqual((parts(), runs()), (PARTS, ["bros-phone-door.socket"]))
        self.assertEqual(reboot(), ["bros-phone-door.socket"])

    def earlier(self):
        """What the build before this one put into every PC: no switch, and the socket at every start."""
        ROOTS.mkdir(parents=True)
        for name in (".bros", "phone-door"):
            (ROOTS / name).write_text("")
        for name in ("bros-phone-door.service", "bros-phone-door.socket", "bros-phone-door-asleep.service"):
            (UNITS / name).write_text("# BrOS phone door\n[Unit]\nDescription=earlier\n")
        for link in (WAITS, NAP):
            link.parent.mkdir()
            link.symlink_to(f"../{link.name}")
        subprocess.run(["systemctl", "start", "bros-phone-door.socket"])


class Root(PC):
    def test_never_turned_on(self):
        hook()
        self.nothing()
        self.assertEqual({p.name for p in ROOTS.iterdir()}, COPY)
        for path in (ROOTS, *ROOTS.iterdir()):
            about = path.stat()
            self.assertEqual((about.st_uid, about.st_gid, about.st_mode & 0o022), (0, 0, 0), path)
        self.assertEqual((ROOTS / ".bros").stat().st_mode & 0o777, 0o600)      # or anybody could hold the lock on it
        hook()
        self.nothing()

    def test_on_and_off(self):
        hook()
        self.assertEqual(switch("on").returncode, 0)
        self.everything()
        self.assertEqual((ROOTS / "phone-door").read_bytes()[:4], b"\x7fELF")
        self.assertEqual(switch("on").returncode, 0)      # twice is fine
        self.everything()
        self.assertEqual(switch("off").returncode, 0)
        self.nothing()
        self.assertEqual({p.name for p in ROOTS.iterdir()}, COPY)
        self.assertEqual(list(UNITS.iterdir()), [])
        self.assertEqual(switch("off").returncode, 0)

    def test_it_takes_one_of_three_words(self):
        hook()
        for word in ("", "on; true", "--help", "../on"):
            self.assertEqual(switch(word).returncode, 64)
        self.nothing()

    def test_the_callers_surroundings_change_nothing(self):
        """Somebody else could start the card, with settings of their own."""
        hook()
        box = Path(tempfile.mkdtemp())
        for name in ("make", "cc", "systemctl", "evil"):
            (box / name).write_text("#!/usr/bin/bash\ntouch /run/evil\n")
            (box / name).chmod(0o755)
        (box / "Makefile").write_text("all:\n\ttouch /run/evil\n")
        done = switch("on", cwd=box, umask=0, env={"PATH": str(box), "BASH_ENV": str(box / "evil"), "ENV": str(box / "evil"), "MAKEFLAGS": f"-f {box}/Makefile",
                                                 "BASH_FUNC_live%%": "() { touch /run/evil; }", "SHELLOPTS": "xtrace", "CC": str(box / "cc")})
        self.assertEqual(done.returncode, 0)
        self.assertFalse(Path("/run/evil").exists())
        self.everything()
        self.assertEqual([p for p in PARTS if not p.is_symlink() and p.stat().st_mode & 0o022], [])

    def test_stopped_at_any_moment(self):
        """Killed outright, as by a power cut: whatever lies there, nothing runs without the choice. The next update cleans up."""
        hook()
        whole = {}
        for word in ("on", "off"):
            began = time.monotonic()
            switch(word)
            whole[word] = time.monotonic() - began
        stopped = 0
        for step in range(16):
            job = subprocess.Popen([str(ROOTS / "switch"), "on"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            time.sleep(whole["on"] * (step + .5) / 16)
            try:
                os.killpg(job.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            job.wait()
            if (ROOTS / "on").exists():
                self.assertEqual(parts(), PARTS)
            else:
                self.assertEqual(reboot(), [])
                stopped += 1
                hook()
                self.nothing()
            switch("off")
        self.assertGreater(stopped, 3)
        # Taking it out: the choice goes first.
        for step in range(8):
            switch("on")
            job = subprocess.Popen([str(ROOTS / "switch"), "off"], start_new_session=True)
            time.sleep(whole["off"] * (step + .5) / 8)
            try:
                os.killpg(job.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            job.wait()
            self.assertEqual(bool(reboot()), (ROOTS / "on").exists())
            switch("off")
            self.nothing()

    def test_stopped_politely_or_by_trouble_takes_it_all_out(self):
        hook()
        (ROOTS / "Makefile").write_text("$(OUT):\n\ttouch $@ /run/building; sleep 1\n")
        job = subprocess.Popen([str(ROOTS / "switch"), "on"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while not Path("/run/building").exists():
            time.sleep(.01)
        job.terminate()
        self.assertEqual(job.wait(20), 1)
        self.nothing()
        hook()
        Path("/run/broken").touch()
        done = switch("on")
        self.assertEqual((done.returncode, done.stdout), (1, "The firewall helper didn’t start.\n"))
        self.nothing()
        Path("/run/broken").unlink()
        (ROOTS / "phone-door.c").write_text("no\n")
        self.assertEqual(switch("on").stdout, "The firewall helper didn’t build.\n")
        self.nothing()

    def test_lines_left_in_the_firewall_go_too(self):
        """A build before this one could leave one in ufw's chain with every try."""
        line = ["ufw-user-input", *"-p tcp --dport 2767 -m mark --mark 0x42524f53 -j ACCEPT".split()]
        chain = lambda *words: subprocess.run(["iptables", *words], check=True, text=True, capture_output=True).stdout
        chain("-N", "ufw-user-input")
        self.addCleanup(lambda: (chain("-F", "ufw-user-input"), chain("-X", "ufw-user-input")))
        chain("-A", "ufw-user-input", "-p", "tcp", "--dport", "22", "-j", "ACCEPT")
        for work in (hook, lambda: switch("on"), hook, lambda: switch("off"), lambda: hook("--uninstall")):
            for _ in range(5):
                chain("-A", *line)
            work()
            self.assertEqual(chain("-S", "ufw-user-input").count("\n-A"), 1)      # somebody's own
        self.nothing()

    def test_two_at_once(self):
        hook()
        jobs = [subprocess.Popen([str(ROOTS / "switch"), word], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for word in ("on", "off", "on", "off", "on")]
        self.assertEqual([job.wait(40) for job in jobs], [0] * 5)
        self.assertIn(parts(), (set(), PARTS))
        self.assertEqual(bool(reboot()), (ROOTS / "on").exists())

    def test_an_update_follows_the_choice(self):
        hook()
        for _ in range(2):
            hook()
            self.nothing()
        switch("on")
        (UNITS / "bros-phone-door.service").write_text("# BrOS phone door\nold\n")
        (ROOTS / "phone-door").write_text("old")
        (ROOTS / "switch").write_text("old")
        hook()
        self.everything()
        self.assertEqual((UNITS / "bros-phone-door.service").read_text(), (HERE / "door/bros-phone-door.service").read_text())
        self.assertEqual((ROOTS / "phone-door").read_bytes()[:4], b"\x7fELF")
        Path("/run/broken").touch()          # an update while systemd won't start anything leaves the choice alone
        hook()
        self.assertEqual(parts(), PARTS)

    def test_an_update_from_the_build_that_put_it_everywhere(self):
        self.earlier()
        self.assertEqual(runs(), ["bros-phone-door.socket"])
        hook()
        self.nothing()
        self.assertEqual({p.name for p in ROOTS.iterdir()}, COPY)

    def test_uninstall(self):
        for before in (self.earlier, hook, lambda: (hook(), switch("on")), lambda: None):
            self.setUp()
            before()
            hook("--uninstall")
            self.nothing()
            self.assertFalse(ROOTS.exists())

    def test_a_folder_others_can_write_to(self):
        for make in (lambda: ROOTS.parent.chmod(0o777), lambda: UNITS.chmod(0o775)):
            self.setUp()
            ROOTS.parent.mkdir(exist_ok=True)
            make()
            try:
                self.assertIn("can't be turned on", hook())
                self.assertFalse(ROOTS.exists())
            finally:
                ROOTS.parent.chmod(0o755)
                UNITS.chmod(0o755)
        ROOTS.symlink_to("/run")
        self.assertIn("not a folder of root's", hook())
        ROOTS.unlink()
        ROOTS.mkdir()
        (ROOTS / "somebody's").touch()
        self.assertIn("something else", hook())
        self.assertTrue((ROOTS / "somebody's").exists())

    def test_a_unit_that_is_not_ours_stays(self):
        hook()
        (UNITS / "bros-phone-door.service").write_text("[Unit]\n")
        self.assertEqual((switch("on").returncode, switch("off").returncode), (1, 1))
        self.assertEqual((UNITS / "bros-phone-door.service").read_text(), "[Unit]\n")


class Person(PC):
    """The click, the password card, and what Phone does with the answer."""
    def setUp(self):
        import app
        import network
        super().setUp()
        self.app = app
        self.box = Path("/run/person")
        self.person("one")
        for fake in (patch.object(network, "firewall", return_value=False), patch.object(app, "live", return_value=True), patch.object(app, "bluetooth_on")):
            fake.start()
            self.addCleanup(fake.stop)
        hook()

    def person(self, name):
        home = self.box / name
        home.mkdir(parents=True, exist_ok=True)
        os.environ.update(HOME=str(home), XDG_RUNTIME_DIR=str(home), HYPRBRO_STATE=f"{home}/.local/state/hyprbro", **{
            f"XDG_{name}_HOME": f"{home}/{path}" for name, path in (("CONFIG", ".config"), ("DATA", ".local/share"), ("STATE", ".local/state"), ("CACHE", ".cache"))})

    def card(self, answer):
        Path("/run/card").write_text(answer)

    @property
    def cards(self):
        path = Path("/run/cards")
        return path.read_text().splitlines() if path.exists() else []

    def desk(self, work, **more):
        async def life():
            desk = self.app.Desk(port=0, window=False, find=lambda: {"interface": "lo", "address": "127.0.0.1", "network": "127.0.0.0/8",
                                                                     "wireless": True, "name": "Home", "open": False}, **more)
            desk.follow_network = lambda: asyncio.sleep(0)
            job = asyncio.ensure_future(desk.run())
            await asyncio.sleep(.1)

            async def until(true):
                for _ in range(400):
                    if job.done():
                        await job
                    if true():
                        return
                    await asyncio.sleep(.05)
                self.fail("never")
            try:
                await work(desk, until)
            finally:
                desk.over.set()
                await asyncio.wait_for(job, 20)
        asyncio.run(life())

    def test_off_until_the_button_and_then_right_where_they_were(self):
        Path(self.box, "one/pass.pdf").write_text("x")

        async def work(desk, until):
            await desk.offer([str(self.box / "one/pass.pdf")])
            self.assertEqual((desk.power, desk.server.listener, desk.code, desk.place), ("off", None, None, None))
            await desk.handle({"op": "another"})
            await desk.handle({"op": "anyway"})
            self.assertIsNone(desk.server.listener)
            self.nothing()
            self.assertEqual(self.cards, [])
            await desk.handle({"op": "on"})
            await until(lambda: desk.power == "on" and desk.code)
            self.assertTrue(desk.server.listener)
            self.assertEqual([o["name"] for o in desk.picture()["offers"]], ["pass.pdf"])
            self.assertEqual(self.cards, [f"--disable-internal-agent {ROOTS}/switch on"])      # one card, for one word
        self.desk(work)
        self.everything()

        async def again(desk, until):
            await until(lambda: desk.code)
            self.assertEqual(len(self.cards), 1)
        self.desk(again)

    def test_the_card_closed_or_a_wrong_password(self):
        for answer, why in (("closed", ""), ("wrong", "BrOS couldn’t check your password. Try again.")):
            self.card(answer)

            async def work(desk, until):
                await desk.handle({"op": "on"})
                await until(lambda: desk.power == "off")
                self.assertEqual((desk.why, desk.server.listener), (why, None))
            self.desk(work)
            self.nothing()
            self.assertFalse(self.app.is_on() or (self.app.state() / "on").exists())
        ROOTS.joinpath("switch").unlink()
        self.assertIn("Update BrOS", self.app.turn("on"))

    def test_closing_the_window_takes_the_card_along(self):
        self.card("waits")

        async def work(desk, until):
            await desk.handle({"op": "on"})
            await until(lambda: desk.card)
        began = time.monotonic()
        self.desk(work)
        self.assertLess(time.monotonic() - began, 15)
        self.assertFalse((self.app.state() / "on").exists())
        self.nothing()

    def test_off_is_off_before_the_password(self):
        self.app.turn("on")
        self.app.set_notices(True)
        Path("/run/user-said").unlink()
        self.card("closed")

        async def work(desk, until):
            await until(lambda: desk.code)
            await desk.handle({"op": "off"})
            await until(lambda: desk.power == "off")
            self.assertEqual((desk.why, desk.server.listener), ("left", None))
            self.assertIn("stop bros-phone-notices.service bros-phone-android.service", Path("/run/user-said").read_text())
            self.card("yes")
            await desk.handle({"op": "off"})
            await until(lambda: desk.power == "off")
            self.assertEqual(desk.why, "")
            self.nothing()
        self.desk(work)

    def test_an_off_that_stopped_halfway_can_be_finished(self):
        """The note goes first, so what's left has to bring the card up again."""
        for gone in ((), (UNITS / "bros-phone-door.socket",), (ROOTS / "phone-door",)):
            self.app.turn("on")
            for path in (ROOTS / "on", *gone):
                path.unlink()
            Path("/run/cards").unlink()
            self.assertEqual(self.app.turn("off"), "")
            self.assertEqual(len(self.cards), 1)
            self.nothing()
        self.app.turn("off")
        self.assertEqual(len(self.cards), 1)      # Nothing left, nothing to ask.

    def test_turned_off_from_somewhere_else(self):
        self.app.turn("on")

        async def work(desk, until):
            await until(lambda: desk.code)
            with patch("builtins.print") as said:
                self.assertEqual(await asyncio.to_thread(self.app.main, ["off"]), 0)
            said.assert_called_once_with("Phone is off.")
            await until(lambda: desk.power == "off")
            self.assertIsNone(desk.server.listener)
        self.desk(work)
        self.nothing()

    def test_notices_wait_for_the_button_too(self):
        async def work(desk, until):
            self.assertFalse((self.app.state() / "notices").exists())
            await desk.handle({"op": "on"})
            await until(lambda: (self.app.state() / "notices").exists())
        with patch.object(self.app, "stay") as stay, patch.object(self.app.asyncio, "run"):
            self.app.main(["notices", "on"])
        paths, words, start, then = stay.call_args.args
        self.assertEqual(start, "iphone")
        self.desk(work, start=start, then=then)

    def test_a_phone_can_find_this_pc_only_while_the_iphone_page_is_open(self):
        finder, said = self.box / "finder", self.box / "found"
        finder.write_text(f"#!/bin/sh\necho $1 >>{said}\ncat\necho hidden >>{said}\n")
        finder.chmod(0o755)
        self.app.turn("on")

        async def work(desk, until):
            held = []

            async def helper(reader, writer):
                held.append("page")
                await reader.read()
                held.append("shut")
                writer.close()
            await desk.handle({"op": "iphone", "on": True})
            await until(lambda: said.exists() and said.read_text() == "found\n")
            async with await self.app.asyncio.start_unix_server(helper, str(self.app.runtime() / "bros-phone-notices.sock")):
                await desk.handle({"op": "notices", "on": True})
                self.assertEqual(said.read_text(), "found\nhidden\n")      # The one gives way before the other starts.
                await until(lambda: held == ["page"])
                await desk.handle({"op": "iphone", "on": False})
                await until(lambda: held == ["page", "shut"])
                desk.pairing = True
                await until(lambda: held == ["page", "shut", "page"])
                await desk.handle({"op": "off"})
                await until(lambda: held[3:] == ["shut"])
            self.assertEqual(said.read_text(), "found\nhidden\n")
        with patch.object(self.app, "helper", return_value=finder):
            self.desk(work)

    def test_a_second_person(self):
        """The helper is the PC's. Whether Phone runs is everybody's own."""
        self.app.turn("on")
        self.person("two")
        self.assertFalse(self.app.is_on())

        async def work(desk, until):
            self.assertIsNone(desk.server.listener)
            await desk.handle({"op": "on"})
            await until(lambda: desk.code)
        self.desk(work)
        self.assertEqual(len(self.cards), 1)      # It's there already, so no second password.
        self.app.turn("off")
        self.nothing()
        self.person("one")
        self.assertFalse(self.app.is_on())        # and Phone shows its button again
        self.assertEqual(self.app.turn("on"), "")
        self.everything()

    def test_an_earlier_build_with_its_notices_on(self):
        self.app.set_notices(True)
        update = subprocess.run(["bash", str(HERE / "hooks/install")], text=True, capture_output=True, env=dict(os.environ, HYPRBRO_ROOT=str(HERE.parent)))
        self.assertEqual(update.returncode, 0, update.stderr)
        units = list(Path(os.environ["XDG_CONFIG_HOME"], "systemd/user").glob("bros-phone-*.service"))
        self.assertEqual(len(units), 2)
        for unit in units:
            text = unit.read_text()
            self.assertIn("ConditionPathExists=%h/.local/state/hyprbro/phone/on\n", text)
            self.assertIn(f"ConditionPathExists={ROOTS}/on\n", text)

    def test_uninstall_on_a_signed_pc_turns_it_off(self):
        """There the uninstaller has no root step, so Phone brings its own card. Going back to an older release never asks."""
        Path("/var/lib/bros-fixed-release").mkdir(parents=True)
        self.addCleanup(Path("/var/lib/bros-fixed-release").rmdir)
        self.app.turn("on")
        env = dict(os.environ, HYPRBRO_ROOT=str(HERE.parent), HYPRBRO_HYPR_SIG="none")      # counts as the person's own desktop
        env = {name: value for name, value in env.items() if name not in ("HYPRBRO_NO_LIVE", "HYPRBRO_TEST_SANDBOX")}
        run = lambda *words, **more: subprocess.run(["bash", str(HERE / "hooks/install"), *words], text=True, capture_output=True, env=env | more)
        self.assertEqual(run().returncode, 0)
        done = run("--uninstall", HYPRBRO_UPDATE_COMPONENT_UNDO="1")
        self.assertEqual((done.returncode, len(self.cards)), (0, 1), done.stderr)
        self.assertEqual(parts(), PARTS)
        self.app.turn("on")
        done = run("--uninstall")
        self.assertEqual((done.returncode, len(self.cards)), (0, 2), done.stderr)
        self.assertFalse((self.app.state() / "on").exists())
        self.nothing()


class Words(unittest.TestCase):
    def test_plain_sentences(self):
        sys.path.insert(0, str(HERE.parent / "lingo/lib"))
        from lingo import catalog, grammar
        every = catalog.load(use_cache=False)
        for said, runs in (("turn on phone", ["phone", "on"]), ("turn phone on", ["phone", "on"]), ("turn off phone", ["phone", "off"]), ("turn phone off", ["phone", "off"]),
                           ("open phone", ["phone"]), ("turn off phone notices", ["phone", "notices", "off"])):
            found, status = grammar.resolve(said, cat=every, fuzzy=False)
            self.assertEqual((status, found and found[0].argv), ("ok", runs), said)


if __name__ == "__main__":
    if os.environ.get("FIRST_PC") != "1":
        # Layers of our own on top, so /usr, /etc and what leads to root's folders belong to this account, which is root in here.
        box = Path(tempfile.mkdtemp())
        for folder in ("usr/bin", "usr/lib", "etc"):
            (box / folder).mkdir(parents=True)
        for name, text in (("systemctl", SYSTEMCTL), ("pkexec", PKEXEC)):
            (box / "usr/bin" / name).write_text(text)
            (box / "usr/bin" / name).chmod(0o755)
        layers = [word for top in ("/usr", "/etc") for word in ("--overlay-src", top, "--overlay-src", f"{box}{top}", "--tmp-overlay", top)]
        os.execvp("bwrap", ["bwrap", "--unshare-user", "--unshare-net", "--unshare-pid", "--die-with-parent", "--uid", "0", "--gid", "0", "--cap-add", "ALL", "--dev-bind", "/", "/",
                            *layers, "--proc", "/proc", *[word for empty in ("/run", "/etc/systemd", "/usr/lib/hyprbro") for word in ("--perms", "0755", "--tmpfs", empty)], "--tmpfs", "/var/lib",
                            "--setenv", "FIRST_PC", "1", sys.executable, "-IB", *sys.argv])
    unittest.main()
