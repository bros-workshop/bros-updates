"""bro-bluetooth against a fake `noctalia`: the right verbs and addresses, ambiguity, no match, old shell, no 0% battery."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import copy
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / "topshelf/bin/bro-bluetooth"

FAKE = r'''#!{python} -I
import json, os, sys
d = os.environ["FAKE_BT_DIR"]
args = sys.argv[1:]
if args[:1] != ["msg"]:
    sys.exit(2)
verb, rest = args[1], args[2:]
fix = os.path.join(d, "fixture.json")
if os.path.exists(os.path.join(d, "down")):
    print("error: noctalia is not running"); sys.exit(1)
if verb == "bluetooth-devices":
    if os.path.exists(os.path.join(d, "old-shell")):
        print("error: unknown command bluetooth-devices"); sys.exit(1)
    state = json.load(open(fix))
    pend = state.pop("_pending", None)
    if pend:
        dev = next(x for x in state["devices"] if x["address"] == pend["address"])
        if pend["left"] > 0:
            pend["left"] -= 1
            state["_pending"] = pend
            json.dump(state, open(fix, "w")); state.pop("_pending")
            dev["busy"] = pend["busy"]
        else:
            fail = pend["address"] in os.environ.get("FAKE_BT_FAIL", "").split(",")
            op = pend["op"]
            if fail:
                dev["last_error"] = {"op": op, "reason": "The device said no to " + op + ".", "unsupported": False}
            elif op == "forget":
                state["devices"].remove(dev)
                if os.environ.get("FAKE_LOST_BUS"):
                    state["service"] = "unavailable"
                    state["adapter"] = None
            elif op == "connect":
                dev.update(connected=True, group="connected")
            elif op == "pair":
                dev.update(paired=True, connected=True, group="connected")
            elif op == "disconnect":
                dev.update(connected=False, group="remembered")
            json.dump(state, open(fix, "w"))
    print(json.dumps({k: v for k, v in state.items() if not k.startswith("_")}))
    sys.exit(0)
with open(os.path.join(d, "calls.log"), "a") as log:
    log.write(" ".join(args[1:]) + "\n")
busy = {"bluetooth-connect": "connecting", "bluetooth-pair": "pairing", "bluetooth-disconnect": "disconnecting", "bluetooth-forget": "forgetting"}
if verb in busy:
    state = json.load(open(fix))
    state["_pending"] = {"address": rest[0], "op": verb.split("-")[1], "busy": busy[verb], "left": 1}
    json.dump(state, open(fix, "w"))
print("ok")
'''


PKEXEC = r'''#!{python} -I
import json, os, sys
d = os.environ["FAKE_BT_DIR"]
with open(os.path.join(d, "pkexec.log"), "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\n")
code = int(os.environ.get("FAKE_PKEXEC_EXIT", "0"))
if code == 0 and not os.path.exists(os.path.join(d, "stay-down")):
    fix = os.path.join(d, "fixture.json")
    state = json.load(open(fix)); state["service"] = "available"
    json.dump(state, open(fix, "w"))
sys.exit(code)
'''


def dev(address, name, kind, group, battery=None, **more):
    d = {"address": address, "name": name, "name_known": True, "kind": kind, "group": group,
         "paired": group != "nearby", "trusted": group != "nearby", "connected": group == "connected",
         "busy": None, "battery": battery, "rssi": None, "first_seen": 1, "last_error": None, "access": None}
    d.update(more)
    return d


BASE = {
    "version": 1, "service": "available",
    "adapter": {"name": "hci0", "address": "00:11:22:33:44:55", "powered": True, "blocked": None, "discovering": False},
    "scan": {"active": False, "ends_in_ms": None, "finished": False, "found": 0},
    "devices": [
        dev("AA:00:00:00:00:01", "Sony WH-1000XM4", "headphones", "connected", battery=82),
        dev("AA:00:00:00:00:02", "Xbox Wireless Controller", "gamepad", "remembered", battery=None),
        dev("AA:00:00:00:00:03", "Logitech MX Keys", "keyboard", "remembered"),
        dev("AA:00:00:00:00:04", "Kitchen Speaker", "speaker", "remembered"),
        dev("AA:00:00:00:00:05", "Bose Speaker", "speaker", "remembered"),
        dev("AA:00:00:00:00:06", "8BitDo Pro", "gamepad", "nearby"),
        dev("AA:00:00:00:00:07", "Pixel Buds", "earbuds", "connected", battery=0),
        dev("AA:00:00:00:00:08", "Remembered Phone", "phone", "remembered",
            access={"sound": True, "mic": False, "apple": True}),
    ],
    "pairing": None,
}

failures = []


def check(label, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + label + ("" if ok else "  " + detail), flush=True)
    if not ok:
        failures.append(label)


def check_routes(work):
    """Exercise the actual dispatcher and generated tables. Neither destination can act."""
    home, stubs = work / "route-home", work / "route-bin"
    home.mkdir()
    stubs.mkdir()
    env = {"HOME": str(home), "PATH": f"{stubs}:/usr/bin:/bin", "LANG": "C.UTF-8",
           "HYPRBRO_ROOT": str(ROOT), "HYPRBRO_NO_LIVE": "1"}
    for kind in ("CONFIG", "DATA", "CACHE", "STATE"):
        env[f"XDG_{kind}_HOME"] = str(home / kind.lower())
    for cmd in ("hyprctl", "systemctl", "loginctl", "sudo", "pkexec", "pacman", "reboot", "poweroff", "shutdown",
                "notify-send", "bootctl", "efibootmgr", "grub-mkconfig", "grub-reboot", "grub-set-default",
                "snapper", "btrfs", "timeshift", "hyprbro-boot", "hyprbro-snapshot", "noctalia"):
        stub = stubs / cmd
        stub.write_text('#!/bin/sh\necho "$0" >> "$HOME/stub.log"\nexit %d\n' % (cmd == "sudo"))
        stub.chmod(0o755)
    jail = ["bwrap", "--unshare-user", "--bind", "/", "/", "--dev", "/dev", "--tmpfs", "/sys"]
    for home_of, cmd in (("topshelf", "bro-bluetooth"), ("topshelf", "bro-controller"), ("studio", "bro-hardware")):
        stub = stubs / cmd
        stub.write_text('#!/bin/sh\nprintf "%s\\n" "${0##*/}" "$@"\n')
        stub.chmod(0o755)
        jail += ["--ro-bind", str(stub), str(ROOT / home_of / "bin" / cmd)]
    for sentence, target in (
        ("show Bluetooth controls", "bro-bluetooth open"),
        ("find nearby devices", "bro-bluetooth scan"),
        ("turn on Bluetooth", "bro-bluetooth on"),
        ("turn off Bluetooth", "bro-bluetooth off"),
        ("how much battery do my headphones have", "bro-bluetooth status"),
        ("pair my controller", "bro-bluetooth pair controller"),
        ("connect my controller", "bro-bluetooth connect controller"),
        ("play my phone's sound here", "bro-bluetooth sound on phone"),
        ("play music from my phone", "bro-bluetooth sound on phone"),
        ("stop playing my phone's sound here", "bro-bluetooth sound off phone"),
        ("use my mic for my phone", "bro-bluetooth mic on phone"),
        ("stop using my mic for my phone", "bro-bluetooth mic off phone"),
        ("don't let my phone use my microphone", "bro-bluetooth mic off phone"),
        ("bluetooth mic off my phone", "bro-bluetooth mic off my phone"),
        ("show my controllers", "bro-controller"),
        ("swap A and B on my controller", "bro-controller layout swap ab"),
        ("put my controller back to normal", "bro-controller layout native"),
        ("restore my previous controller layout", "bro-controller undo"),
        ("restore my previous wired controller layout", "bro-controller undo wired"),
        ("what's plugged in", "bro-hardware"),
        ("what devices are connected", "bro-hardware"),
    ):
        run = subprocess.run([*jail, "--", str(ROOT / "bin/bro"), *sentence.split()], cwd=home,
                             env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
        check(f"bro {sentence} routes to {target}", run.returncode == 0 and run.stdout.splitlines() == target.split(),
              run.stdout + run.stderr)


def main():
    work = Path(tempfile.mkdtemp(prefix="bt-sent-", dir=os.environ["HYPRBRO_TEST_SANDBOX"]))
    check_routes(work)
    bindir = work / "bin"
    bindir.mkdir()
    fake = bindir / "noctalia"
    fake.write_text(FAKE.replace("{python}", sys.executable))
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    pk = bindir / "pkexec"
    pk.write_text(PKEXEC.replace("{python}", sys.executable))
    pk.chmod(pk.stat().st_mode | stat.S_IXUSR)
    sandbox = os.environ["HYPRBRO_TEST_SANDBOX"]
    env = {"PATH": f"{bindir}:/usr/bin:/bin", "HOME": os.environ["HOME"], "FAKE_BT_DIR": str(work), "LANG": "C.UTF-8",
           "HYPRBRO_TEST_SANDBOX": sandbox}

    def reset(state=None, old=False, fail=""):
        (work / "fixture.json").write_text(json.dumps(state or BASE))
        (work / "calls.log").write_text("")
        flag = work / "old-shell"
        if old:
            flag.write_text("")
        elif flag.exists():
            flag.unlink()
        env["FAKE_BT_FAIL"] = fail

    def run(*args, state=None, old=False, fail=""):
        reset(state, old, fail)
        done = subprocess.run([str(EXE), *args], env=env, capture_output=True, text=True, timeout=130)
        calls = (work / "calls.log").read_text().splitlines()
        return done.returncode, done.stdout + done.stderr, calls

    # status: three groups, battery only when reported
    rc, out, calls = run()
    check("status exits 0", rc == 0, out)
    check("status makes no action calls", calls == [], str(calls))
    check("status says radio on and groups", "Bluetooth is on." in out and "Connected:" in out and "Remembered:" in out and "Nearby:" in out, out)
    check("status shows reported battery", "Sony WH-1000XM4, 82% battery" in out, out)
    check("battery null is never printed as 0%", out.count("0% battery") == 1 and "Xbox Wireless Controller;" in out, out)
    check("a real reported zero is still shown", "Pixel Buds, 0% battery" in out, out)

    stale = {**BASE, "scan": {"active": True},
             "devices": [dict(d, heard_in_scan=False) for d in BASE["devices"]]}
    rc, out, calls = run(state=stale)
    check("scan hides stale nearby devices", rc == 0 and "8BitDo Pro" not in out and "Xbox Wireless" in out, out)
    rc, out, calls = run("pair", "8bitdo", state=stale)
    check("cannot pair stale scan results", rc != 0 and not calls, out)

    check("open just shows the panel", run("open")[2] == ["panel-open hyprbro/topshelf:bluetooth"])
    # radio verbs
    check("on", run("on")[2] == ["bluetooth-enable"])
    check("off", run("off")[2] == ["bluetooth-disable"])
    check("short scan clamped", run("scan", "2")[2] == ["bluetooth-scan-start 5"])
    check("long scan clamped", run("scan", "800")[2] == ["bluetooth-scan-start 120"])
    check("ambiguous power rejected", run("on", "off")[2] == [])
    check("scan default", run("scan")[2] == ["bluetooth-scan-start"])
    check("scan seconds", run("scan", "45")[2] == ["bluetooth-scan-start 45"])
    check("scan stop", run("scan", "stop")[2] == ["bluetooth-scan-stop"])
    rc, out, calls = run("scan", "soon")
    check("scan nonsense exits nonzero without a call", rc != 0 and calls == [], out)

    # connect by kind, by name words, with fillers
    rc, out, calls = run("connect", "my", "xbox", "controller")
    check("connect xbox controller", rc == 0 and calls == ["bluetooth-connect AA:00:00:00:00:02"] and "Connected to Xbox Wireless Controller." in out, f"{rc} {calls} {out}")
    rc, out, calls = run("connect", "the", "keyboard")
    check("connect the keyboard", rc == 0 and calls == ["bluetooth-connect AA:00:00:00:00:03"], f"{calls} {out}")
    rc, out, calls = run("connect", "controller")
    check("connect by kind alone", calls == ["bluetooth-connect AA:00:00:00:00:02"], f"{calls} {out}")
    rc, out, calls = run("connect", "my", "headphones")
    check("headphones all connected: no call, exit 0", rc == 0 and calls == [] and "already connected" in out, f"{rc} {calls} {out}")
    rc, out, calls = run("connect", "xbox", fail="AA:00:00:00:00:02")
    check("connect failure prints the reason and exits nonzero", rc != 0 and "The device said no to connect." in out, f"{rc} {out}")

    # disconnect prefers connected
    rc, out, calls = run("disconnect", "my", "headphones")
    check("disconnect headphones is ambiguous here", rc != 0 and calls == [] and "Pixel Buds" in out and "Sony WH-1000XM4" in out, f"{rc} {calls} {out}")
    rc, out, calls = run("disconnect", "my", "sony")
    check("disconnect sony", rc == 0 and calls == ["bluetooth-disconnect AA:00:00:00:00:01"] and "disconnected" in out, f"{rc} {calls} {out}")
    rc, out, calls = run("disconnect", "my", "keyboard")
    check("disconnect of a device that isn't connected makes no call", calls == [] and "isn't connected" in out, f"{calls} {out}")

    # pair prefers nearby
    rc, out, calls = run("pair", "my", "controller")
    check("pair picks the nearby controller, not the remembered one", rc == 0 and calls == ["bluetooth-pair AA:00:00:00:00:06"], f"{rc} {calls} {out}")
    check("pair says where the prompt is", "Bluetooth panel on the bar" in out and "Paired" in out, out)
    rc, out, calls = run("pair", "xbox")
    check("pair of an already paired device makes no call", rc != 0 and calls == [] and "already paired" in out, f"{calls} {out}")

    # forget
    rc, out, calls = run("forget", "Xbox", fail="AA:00:00:00:00:02")
    check("forget refusal has no false success", rc != 0 and "said no to forget" in out and "Forgot" not in out, out)
    env["FAKE_LOST_BUS"] = "1"
    rc, out, calls = run("forget", "Xbox")
    del env["FAKE_LOST_BUS"]
    check("losing the adapter does not confirm a forget", rc != 0 and "Couldn't confirm" in out and "Forgot" not in out, out)
    rc, out, calls = run("forget", "my", "Xbox", "controller")
    check("forget", rc == 0 and calls == ["bluetooth-forget AA:00:00:00:00:02"], f"{calls} {out}")
    rc, out, calls = run("forget", "sony")
    check("forget accepts a connected device", calls == ["bluetooth-forget AA:00:00:00:00:01"], f"{calls} {out}")

    # a phone's two switches: kept for that phone, so it needn't be here
    phone = "bluetooth-access AA:00:00:00:00:08"
    for words, call, text in (
        (("sound", "on", "phone"), "sound on", "Remembered Phone plays its sound here when it's connected."),
        (("sound", "off", "my", "phone"), "sound off", "Remembered Phone keeps its sound to itself."),
        (("mic", "on", "phone"), "mic on", "Remembered Phone's calls and Siri come here, with this PC's mic, when it's connected."),
        (("mic", "off"), "mic off", "Remembered Phone's calls and Siri stay on that phone."),
    ):
        rc, out, calls = run(*words)
        check(f"{' '.join(words)}", rc == 0 and calls == [f"{phone} {call}"] and text in out, f"{rc} {calls} {out}")
    rc, out, calls = run("mic", "phone")
    check("mic without on or off asks which", rc == 2 and calls == [] and "Say on or off" in out, f"{rc} {calls} {out}")
    rc, out, calls = run("sound", "off", "xbox")
    check("a controller has no such switch", rc != 0 and calls == [] and "isn't a phone or a computer" in out, f"{rc} {calls} {out}")
    older = copy.deepcopy(BASE)
    del older["devices"][7]["access"]
    rc, out, calls = run("mic", "off", "phone", state=older)
    check("a shell from before the switches is explained", rc != 0 and calls == [] and "sign out" in out, f"{rc} {calls} {out}")
    two = copy.deepcopy(BASE)
    two["devices"].append(dev("AA:00:00:00:00:09", "Work Phone", "phone", "remembered",
                              access={"sound": False, "mic": False, "apple": False}))
    rc, out, calls = run("mic", "on", "phone", state=two)
    check("two phones: asks which, never guesses", rc != 0 and calls == [] and "Work Phone" in out and "Remembered Phone" in out, f"{rc} {calls} {out}")
    rc, out, calls = run("mic", "on", "work", "phone", state=two)
    check("a phone by its name", calls == ["bluetooth-access AA:00:00:00:00:09 mic on"] and "calls come here" in out, f"{rc} {calls} {out}")

    # ambiguity: never guess
    rc, out, calls = run("connect", "speaker")
    check("ambiguous: nonzero, no call, lists both", rc != 0 and calls == [] and "Kitchen Speaker" in out and "Bose Speaker" in out and "by name" in out, f"{rc} {calls} {out}")
    rc, out, calls = run("forget", "headphones")
    check("forget headphones: two connected matches is ambiguous", rc != 0 and calls == [] and "Pixel Buds" in out and "Sony WH-1000XM4" in out, f"{rc} {calls} {out}")

    # no match
    rc, out, calls = run("connect", "toaster")
    check("no match: nonzero, no call, lists devices", rc != 0 and calls == [] and "Sony WH-1000XM4" in out and "Kitchen Speaker" in out, out)
    rc, out, calls = run("pair", "toaster")
    check("pair no match gives the next step", rc != 0 and "Put it in pairing mode and say: bro find nearby devices" in out, out)
    rc, out, calls = run("pair")
    check("no words: asks which device", rc != 0 and calls == [], out)

    # "disconnect wifi" and "forget this network" land here by their first word, and a network is not a device
    dark = copy.deepcopy(BASE)
    dark["adapter"]["powered"] = False
    for words, state in ((("disconnect", "wifi"), None), (("disconnect", "from", "Wi-Fi"), None),
                         (("forget", "network"), None), (("connect", "home", "wifi"), dark)):
        rc, out, calls = run(*words, state=state)
        check(f"{' '.join(words)} opens the Wi-Fi panel", rc == 0 and calls == ["panel-open hyprbro/topshelf:wifi"]
              and "device" not in out, f"{rc} {calls} {out}")
    named = copy.deepcopy(BASE)
    named["devices"][0]["name"] = "Network Speaker"
    rc, out, calls = run("disconnect", "network", "speaker", state=named)
    check("a device called Network still answers to its name", calls and calls[0].startswith("bluetooth-disconnect"), f"{calls} {out}")

    # shell states
    rc, out, calls = run(old=True)
    check("old shell is explained", rc != 0 and "sign out" in out and "Update BrOS" not in out, f"{rc} {out}")
    rc, out, calls = run("connect", "xbox", old=True)
    check("old shell on an action makes no call", rc != 0 and calls == [] and "sign out" in out, out)
    empty = work / "empty"
    empty.mkdir()
    for tool in ("bash", "dirname", "realpath", "python3", "env"):  # everything the launcher needs, but no noctalia
        (empty / tool).symlink_to(next(Path(d) / tool for d in ("/usr/bin", "/bin") if (Path(d) / tool).exists()))
    shell_off = dict(env, PATH=str(empty))
    done = subprocess.run([str(EXE), "connect", "xbox"], env=shell_off, capture_output=True, text=True)
    check("no shell at all is explained", done.returncode != 0 and "shell isn't installed" in done.stdout, done.stdout + done.stderr)

    # a shell that is installed but not running
    (work / "down").write_text("")
    rc, out, calls = run("pair", "xbox")
    check("a shell that isn't running is explained", rc != 0 and "shell isn't running" in out and calls == [], out)
    (work / "down").unlink()

    # radio problems
    off = copy.deepcopy(BASE)
    off["adapter"]["powered"] = False
    rc, out, calls = run(state=off)
    check("radio off in status", "Bluetooth is off." in out, out)
    rc, out, calls = run("pair", "controller", state=off)
    check("pair with the radio off says how to turn it on", rc != 0 and calls == [] and "bro bluetooth on" in out, out)
    none = copy.deepcopy(BASE)
    none["adapter"] = None
    rc, out, calls = run(state=none)
    check("no adapter is explained", rc != 0 and "no Bluetooth radio" in out, out)
    gone = copy.deepcopy(BASE)
    gone["service"] = "unavailable"
    rc, out, calls = run(state=gone)
    check("service unavailable is explained", rc != 0 and "background service is turned off" in out, out)

    check("and the sentence that turns it on is offered", "Say: bro bluetooth service on" in out, out)

    # service on: the system's own password prompt (a pkexec stub in a fake root)
    root = work / "root"
    (root / "bin").mkdir(parents=True)
    (root / "bin/pkexec").symlink_to(pk)
    asked = "/usr/bin/systemctl enable --now bluetooth.service"
    log = work / "pkexec.log"

    def service(*args, state=gone, code="0", stay_down=False):
        for f in (log, work / "stay-down"):
            f.unlink(missing_ok=True)
        if stay_down:
            (work / "stay-down").write_text("")
        env.update(FAKE_PKEXEC_EXIT=code, HYPRBRO_BT_WAIT_SECONDS="1", HYPRBRO_BT_FAKE_ROOT=str(root))
        rc, out, calls = run(*args, state=state)
        env.pop("HYPRBRO_BT_FAKE_ROOT")
        return rc, out, (log.read_text().splitlines() if log.exists() else [])

    rc, out, asks = service("on")
    check("on starts the service once before powering the radio",
          rc == 0 and asks == [asked] and (work / "calls.log").read_text().splitlines() == ["bluetooth-enable"], out)
    rc, out, asks = service("service", "on")
    check("service on asks once and for nothing else", rc == 0 and asks == [asked] and "service is on" in out, f"{rc} {asks} {out}")
    rc, out, asks = service("service", "on", state=BASE)
    check("service already on: no question", rc == 0 and asks == [] and "already on" in out, f"{rc} {asks} {out}")
    for code in ("126", "127"):
        rc, out, asks = service("on", code=code)
        check(f"no password ({code}) says so and leaves the radio alone",
              rc != 0 and asks == [asked] and out.strip().endswith("Bluetooth stayed off. Turning on its service needs your password.")
              and not (work / "calls.log").read_text(), out)
    rc, out, asks = service("service", "on", code="1")
    check("a service that fails to start says it failed", rc != 0 and "didn't work" in out, out)
    rc, out, asks = service("service", "on", stay_down=True)
    check("service that never comes up is explained", rc != 0 and "can't see the radio yet" in out, out)
    rc, out, asks = service("service")
    check("service without on points at the sentence", rc == 2 and "bro bluetooth service on" in out and asks == [], out)
    # the override is refused outside a sandbox
    stray = dict(env, HYPRBRO_BT_FAKE_ROOT=str(root))
    stray.pop("HYPRBRO_TEST_SANDBOX")
    reset(gone)
    done = subprocess.run([str(EXE), "service", "on"], env=stray, capture_output=True, text=True, timeout=30)
    check("the test override is refused outside a sandbox", done.returncode == 2 and "only works inside a test sandbox" in done.stdout, done.stdout)

    # hyphen rule: nothing taught with hyphens or underscores outside device names
    rc, out, calls = run("zzz")
    check("unknown subcommand points at sentences", rc == 2 and "bro connect my headphones" in out, out)

    print(f"{len(failures)} failed" if failures else "all passed")
    return 1 if failures else 0


sys.exit(main())
