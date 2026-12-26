# SPDX-License-Identifier: MIT
"""Home Base, from the gesture to the open screen: every row of its table, and what tries to fool it."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import select
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakenm import NetworkManager, boot, profile, quiet_world, radio

HOME = "11111111-1111-4111-8111-111111111111"
CABIN = "22222222-2222-4222-8222-222222222222"
CAFE = "33333333-3333-4333-8333-333333333333"
WORK = "44444444-4444-4444-8444-444444444444"
TWIN = "55555555-5555-4555-8555-555555555555"
AGAIN = "66666666-6666-4666-8666-666666666666"
OWN = "77777777-7777-4777-8777-777777777777"
WEP = "88888888-8888-4888-8888-888888888888"
AP, AP2, FAR, EVIL = "02:00:00:00:00:01", "02:00:00:00:00:02", "02:00:00:00:00:03", "02:00:00:00:00:66"


class Screen:
    """The lock screen's own code, one gesture at a time."""

    def __init__(self, program, env):
        self.run = subprocess.Popen([program], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.control = Path(env["BOUNCER_RUNTIME_DIR"])
        self.read()

    def read(self):
        assert select.select([self.run.stdout], [], [], 5)[0], "the lock screen said nothing"
        self.state, self.note, self.typed, knob = self.run.stdout.readline().decode().rstrip("\n").split("|")
        self.knob = float(knob)
        return self.state

    def do(self, *lines):
        for line in lines:
            self.run.stdin.write((line + "\n").encode())
            self.run.stdin.flush()
            self.read()
        return self.state

    def answer(self, *lines, within=7.0):
        """What the gesture came to, and how long it took."""
        start = time.monotonic()
        self.do(*lines)
        self.notes = set()
        while self.state == "asking":
            assert time.monotonic() - start < within, "no answer"
            time.sleep(0.02)
            self.do("look")
            self.notes.add(self.note)
        self.took = time.monotonic() - start
        return self.state

    def tell(self, words):
        path = next(p for p in self.control.iterdir() if p.is_socket())
        for last in (False, False, True):
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(str(path))
                try:
                    s.sendall(words.encode() + b"\n")
                    if words == "sleep" or s.recv(16):
                        break
                except (BrokenPipeError, ConnectionResetError):   # it waits 0.2 seconds for the words; a busy PC can miss that
                    pass
                assert not last, words
        self.do("look")


def main():
    program, bouncer, production = (os.path.abspath(p) for p in sys.argv[1:])
    bus = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    with tempfile.TemporaryDirectory(prefix="home-base-", dir=os.environ["HYPRBRO_TEST_RUNTIME"]) as tmp:
        root = Path(tmp)
        config = root / ".config/hyprbro"
        config.mkdir(parents=True, mode=0o700)
        env = {"PATH": os.environ["PATH"], "HOME": tmp, "DBUS_SYSTEM_BUS_ADDRESS": bus, "BOUNCER_RUNTIME_DIR": str(root / "run"),
               "HYPRBRO_STATE": str(root / "state"), "BOUNCER_TEST_ALLOW": "1", "BOUNCER_TEST_TALLY": str(root / "tally"),
               "BOUNCER_TEST_NET": str(root / "net")}
        (root / "tally").touch()
        nm = NetworkManager(bus, root / "net")
        record = config / "home-base"

        def bro(*args, ok=True, binary=bouncer, **more):
            run = subprocess.run([binary, "home-base", *args], env=env | more, capture_output=True, text=True, timeout=30)
            assert (run.returncode == 0) == ok, (args, run)
            return (run.stdout if ok else run.stderr).strip()

        def world(connected=None, ap=AP, **more):
            """At home: two saved networks with passwords, their radios in range, connected to the one named."""
            nm.present(True)
            nm.link("up" if connected else "dormant")
            aps = [radio("Home", AP), radio("Home", AP2, "sae"), radio("Cabin", FAR)]
            nm.world = quiet_world(profiles=[profile(HOME, "Home", seen=[AP, AP2]), profile(CABIN, "Cabin", "sae", seen=[FAR]),
                                             profile(CAFE, "Cafe", None), profile(WORK, "Work", "wpa-eap"),
                                             profile(OWN, "My hotspot", mode="ap"), profile(WEP, "Old", "none")],
                                   aps=aps, active={"uuid": connected, "ap": ap, "state": 2, "device": 100} if connected else None) | more
            return nm.world

        def pick(**rules):
            record.unlink(missing_ok=True)
            world(HOME)
            for uuid, rule in rules.items():
                bro("set", rule, {"home": HOME, "cabin": CABIN}[uuid])

        def expect(want, why, *gesture, within=7.0):
            for _ in range(3):
                got = screen.answer("lock", *(gesture or ("swipe",)), within=within)
                if got == want or want != "open" or screen.took < 2.0:   # after two seconds without an answer it asks for the password
                    break
            assert got == want, f"{why}: wanted {want}, got {got}"

        screen = Screen(program, env)

        # Off until somebody picks a network.
        world(HOME)
        assert not record.exists() and json.loads(bro("read"))["chosen"] == 0
        nm.calls.clear()
        expect("password", "no network is picked")
        assert not nm.calls, "nothing picked must not even ask"

        # Connected to a picked network.
        pick(home="connected")
        lines = record.read_text().splitlines()
        assert lines[1:] == [f"connected {HOME}"] and record.stat().st_mode & 0o777 == 0o600 and "Home" not in lines[1]
        for gesture in ("swipe", "scroll", "key ctrl+enter"):
            world(HOME)
            nm.calls.clear()
            expect("open", f"connected, {gesture}", gesture)
            assert "RequestScan" not in nm.calls, "connected needs no scan to wait for"
        for gesture in ("key enter", "key space", "key letter", "nudge"):
            expect("password", f"connected, but {gesture} is not a swipe", gesture)
        world(HOME)
        nm.calls.clear()
        screen.do("lock", "look", "look")
        assert screen.state == "locked" and not nm.calls, "being home opens nothing, and nothing asks before a gesture"
        world(HOME, ap=AP2)
        expect("open", "roamed to the network's other radio")
        nm.world["aps"][0]["lock"] = "wpa1"
        nm.world["active"]["ap"] = AP
        expect("open", "a phone hotspot that says WPA only")
        world(CABIN, ap=FAR)
        expect("password", "connected to another saved network")
        pick(home="connected", cabin="connected")
        world(CABIN, ap=FAR)
        expect("open", "two are picked, connected to the second")

        # Nearby and not connected, with only the connected rule.
        pick(home="connected")
        world()
        expect("password", "nearby, but only the connected rule")
        assert "RequestScan" not in nm.calls[-40:]

        # The nearby rule.
        pick(home="range")
        world()
        nm.calls.clear()
        expect("open", "nearby with the nearby rule")
        assert "RequestScan" not in nm.calls, "seen a moment ago needs no scan"
        world(HOME)
        expect("open", "connected counts as nearby")
        world(aps=[radio("Home", AP, at=boot() - 60)], scan_finds=[radio("Home", AP)])
        expect("open", "an old sighting, and the one scan finds it again")
        assert screen.notes >= {"one sec…"}, (screen.notes, screen.took)
        world(aps=[radio("Home", AP, at=boot() - 60)], scan_finds=[])
        expect("password", "an old sighting, and the scan finds nothing")
        for why, ap in {"same name, another radio": radio("Home", EVIL), "same name and address, no password": radio("Home", AP, "open"),
                        "same radio, another name": radio("Other", AP), "a laptop's own network": radio("Home", AP, mode=1),
                        "same name, asks for a user name": radio("Home", AP, "eap")}.items():
            world(aps=[ap], scan_finds=[ap])
            expect("password", why)
        world(aps=[radio("Home", EVIL, "open"), radio("Home", AP)])
        expect("open", "an open twin next to the real one")
        world(aps=[], refuse_scan=True)
        expect("password", "the radio refuses to look")
        assert screen.took < 4.5, screen.took   # what it gives a scan it could ask for
        world(aps=[], scan_after=60)
        expect("password", "the scan never ends")
        assert screen.took < 6.0, screen.took
        pick(home="connected", cabin="range")
        world(aps=[radio("Home", AP)], refuse_scan=True)
        expect("password", "the one in range is not the one with the nearby rule")

        # Same name, other network: only the saved profile counts.
        pick(home="connected")
        w = world(HOME)
        w["profiles"].append(profile(TWIN, "Home", seen=[AP]))
        w["active"]["uuid"] = TWIN
        expect("password", "another saved network with the same name")
        w = world(HOME)
        w["profiles"][0] |= {"uuid": AGAIN}
        w["active"]["uuid"] = AGAIN
        expect("password", "forgotten and saved again")
        world(HOME)["profiles"][0]["key"] = None
        expect("password", "the picked profile no longer has a password")
        world(HOME, applied=profile(HOME, "Home", None))
        expect("password", "connected without a password, edited since")
        for flag in (1, 2, 4, 8):
            world(HOME)["profiles"][0]["flags"] = flag
            expect("password", f"a profile that is not simply saved ({flag})")
        world(HOME)["aps"][0]["lock"] = "open"
        expect("password", "the radio it is on asks for no password")

        # Unknown, half-way and off.
        def change(why, **more):
            w = world(HOME)
            for name, value in more.items():
                (w["active"] if name in ("ap", "device") or name == "active_state" else w)[name.replace("active_state", "state")] = value
            expect("password", why)
            assert screen.took < 5.0, (why, screen.took)   # the lock screen stops waiting after 2, or 6 with the nearby rule

        change("Wi-Fi off", wireless=False)
        change("the radio's switch is off", hardware=False)
        change("networking off", networking=False)
        change("NetworkManager is asleep", state=10)
        change("still connecting", active_state=1)
        change("disconnecting", active_state=3)
        change("the device is still signing in", device=60)
        change("connected, but to no radio it knows", ap=EVIL)
        change("one call fails to come back", hang=("GetAppliedConnection",))
        change("NetworkManager hangs", hang=("*",))
        world(HOME)
        nm.link("dormant")
        expect("password", "the radio is gone and NetworkManager has not noticed")
        nm.link("up")
        world(HOME)["profiles"].pop(0)
        nm.world["active"]["profile_gone"] = profile(HOME, "Home")
        expect("password", "forgotten while still connected")
        nm.present(False)
        expect("password", "no NetworkManager")
        nm.present(True)

        # Sleep. What was seen before it does not count after it.
        for rule in ("connected", "range"):
            pick(home=rule)
            world(HOME if rule == "connected" else None, refuse_scan=True)
            assert screen.answer("lock", "sleep 5", "swipe") == "password", f"just woke, {rule}"
            for a in nm.world["aps"]:
                a["at"] = boot() + 6
            assert screen.answer("key esc", "swipe") == "open", f"woke and seen again, {rule}"
            slept = 5
            screen.run.kill()
            screen.run.wait()
            screen = Screen(program, env)
        pick(home="connected")
        world(HOME, hang=("*",))
        assert screen.do("lock", "swipe") == "asking" and screen.knob > 80, "the knob waits at the end"
        assert screen.do("sleep 3") == "locked", "sleep takes the question back"
        for words in ("sleep", "resume"):
            assert screen.do("lock", "swipe") == "asking"
            screen.tell(words)
            assert screen.state == "locked", words

        # What the person does meanwhile comes first.
        assert screen.do("lock", "swipe", "key letter") == "password" and screen.typed
        assert screen.do("lock", "swipe", "key enter") == "password"
        assert screen.do("lock", "swipe", "key esc") == "locked"
        assert screen.do("lock", "swipe", "swipe", "scroll") == "asking", "a second swipe does not ask twice"
        world(HOME)

        # Disconnected during the swipe: the last thing read is the link itself.
        world(HOME, hang=("GetAppliedConnection",))
        screen.do("lock", "swipe")
        nm.world["active"] = None
        nm.world["hang"] = ()
        assert screen.answer("look") == "password", "disconnected during the swipe"

        # Changes while it is locked: taking one away counts at once, adding one waits for the next lock.
        pick(home="connected")
        world(HOME)
        screen.do("lock")
        bro("set", "off", HOME)
        assert screen.answer("swipe") == "password", "turned off while locked"
        world(HOME)
        screen.do("lock")
        bro("set", "connected", HOME)
        assert screen.answer("swipe") == "password", "turned on while locked"
        world()
        screen.do("lock")
        bro("set", "range", HOME)
        assert screen.answer("swipe") == "password", "made weaker while locked"
        world(HOME)
        assert screen.answer("lock", "recover", "swipe") == "password", "after a crash the password is asked for"

        # Too many wrong passwords: nothing opens until that is over, home or not.
        tally = b"".join(bytes(52) + (0).to_bytes(2, "little") + (1).to_bytes(2, "little") + int(time.time()).to_bytes(8, "little") for _ in range(6))
        (root / "tally").write_bytes(tally)
        assert screen.answer("lock", "swipe") == "locked", "a lockout stands at home too"
        (root / "tally").write_bytes(b"")

        # The file: this account's own, private and exact, or it is not there.
        good = record.read_text()
        head = good.splitlines()[0]
        assert head.startswith(f"home-base {os.getuid()} ")
        for why, text, mode in (("readable by others", good, 0o644), ("another account's", good.replace(head, "home-base 1 daemon"), 0o600),
                                ("a stray line", good + "yes\n", 0o600), ("an unknown rule", good + f"always {CABIN}\n", 0o600),
                                ("a name in place of a network", f"{head}\nconnected Home\n", 0o600), ("the same one twice", good + f"connected {HOME}\n", 0o600),
                                ("the swipe setting's words", good.replace("home-base", "swipe"), 0o600), ("too many", head + "\n" + "".join(
                                    f"range {i:08x}-1111-4111-8111-111111111111\n" for i in range(17)), 0o600)):
            record.write_text(text)
            record.chmod(mode)
            assert json.loads(bro("read"))["chosen"] == 0, why
            expect("password", why)
        record.unlink()
        (root / "elsewhere").write_text(good)
        (root / "elsewhere").chmod(0o600)
        record.symlink_to(root / "elsewhere")
        assert json.loads(bro("read"))["chosen"] == 0, "a link to a file elsewhere"
        record.unlink()

        # Choosing. Only networks with a password of their own.
        world(HOME)
        for uuid, words in ((CAFE, "copy an open network"), (WORK, "a user name"), (OWN, "makes that network itself"), (WEP, "easy to break")):
            for rule in ("connected", "range"):
                assert words in bro("set", rule, uuid, ok=False), uuid
        assert not record.exists()
        assert "Home" in bro("set", "connected", "here") and "imitated" not in bro("set", "connected", "home")
        assert "imitated" in bro("set", "range", "Cabin")
        state = json.loads(bro("read"))
        rows = {r["name"]: r for r in state["networks"]}
        assert state["now"] == "connected" and state["at"] == HOME and state["chosen"] == 2 and not state["swipe"]
        assert rows["Home"]["rule"] == "connected" and rows["Cabin"]["rule"] == "range" and "why" in rows["Cafe"] and "why" not in rows["Home"]
        assert state["networks"][0]["name"] == "Home" and [r["name"] for r in state["networks"] if "why" not in r] == ["Home", "Cabin"]
        assert bro("list").splitlines() == ["Home  ·  While connected", "Cabin  ·  While in range"]
        assert "No saved Wi-Fi" in bro("set", "connected", "Nowhere", ok=False)
        nm.world["profiles"] += [profile(TWIN, "Cabin"), profile(AGAIN, "The Den Upstairs")]
        assert "Pick one in Toggles" in bro("set", "connected", "Cabin", ok=False)
        assert "The Den Upstairs" in bro("set", "connected", "den", "upstairs") and "The Den" in bro("set", "range", "the", "den", "upstairs")
        assert "The Den Upstairs" in bro("set", "connected", "The Den Upstairs") and AGAIN in record.read_text()
        bro("set", "off", AGAIN)
        del nm.world["profiles"][-2:], nm.world["profiles"][1]
        assert json.loads(bro("read"))["forgotten"] == 1
        bro("set", "connected", "Home")
        assert CABIN not in record.read_text(), "a forgotten network leaves with the next save"
        assert "Try again" in bro("set", "connected", HOME, ok=False, DBUS_SYSTEM_BUS_ADDRESS="unix:path=/nowhere")
        assert "asks for your password again" in bro("set", "off", HOME, DBUS_SYSTEM_BUS_ADDRESS="unix:path=/nowhere")
        assert not record.exists()

        # Swiping everywhere wins, and keeps what was picked. The other password choices stay as they were.
        bro("set", "connected", HOME)
        policy = lambda *a: subprocess.run([bouncer, "config", "--lock-password", *a], env=env, capture_output=True, text=True, check=True).stdout.strip()
        assert policy() == "on" and sorted(p.name for p in config.iterdir()) == ["home-base"]
        policy("off")
        world()
        assert "nothing to add" in bro("list")
        nm.calls.clear()
        expect("open", "swipe everywhere")
        assert not nm.calls and json.loads(bro("read"))["chosen"] == 1
        policy("on")
        expect("password", "swipe everywhere is off again, and we are out")
        assert "everywhere" in bro("clear") and not record.exists() and policy() == "on"

        # The installed program takes the real bus only: not from its environment, and not in a sandbox.
        bro("set", "connected", HOME)
        world(HOME)
        assert json.loads(bro("read"))["now"] == "connected"
        for more in ({}, {"HYPRBRO_NO_LIVE": "1"}):
            assert not json.loads(bro("read", binary=production, **more))["available"]
        assert bro("ask", "0", binary=production) == "off -"

        # No names and no addresses in the log, and none on the screen.
        log = "".join(p.read_text() for p in (root / "state").rglob("*.log"))
        assert not any(word in log for word in ("Home", "Cabin", HOME, AP)), log
        assert "GetSecrets" not in nm.calls
        screen.run.kill()
        screen.run.wait()
    print("PASS Home Base: every row of its table, imitations, sleep, lockout, choosing and the file")


if __name__ == "__main__":
    main()
