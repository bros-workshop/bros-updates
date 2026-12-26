# bro bluetooth: logic for bin/bro-bluetooth (python3, stdlib only). Run as: python3 -IB topshelf/lib/bluetooth_cli.py ...
# bro-help: Bluetooth by name: see devices, turn the radio on or off, find, connect, pair, forget
#   bro bluetooth                    the radio and your devices, in plain sentences
#   bro bluetooth on | off           turn the radio on or off
#   bro bluetooth service on         turn Bluetooth's background service back on (takes your password)
#   bro bluetooth scan [SECONDS]     look for nearby devices (scan stop ends it early)
#   bro bluetooth connect NAME       a remembered device, by everyday name ("my headphones")
#   bro bluetooth disconnect NAME    let go of a connected device
#   bro bluetooth pair NAME          pair a nearby device (the prompt is in the Bluetooth panel on the bar)
#   bro bluetooth forget NAME        remove a saved pairing
#   bro bluetooth sound on|off NAME  whether a phone's music and videos play here
#   bro bluetooth mic on|off NAME    whether a phone's calls and Siri come here, with this PC's mic
# Every action is one `noctalia msg bluetooth-...` verb, the same ones the Bluetooth panel uses; this file only
# turns everyday words into one device address. Qoopa (the shell) is the only Bluetooth client.
import json
import os
import re
import subprocess
import sys
import time

SUBS = {"status", "open", "on", "off", "service", "scan", "connect", "disconnect", "pair", "forget", "sound", "mic"}

FILLER = {"my", "the", "a", "an", "to", "please", "bro"}
KINDS = {
    "headphones": {"headphones", "headset", "earbuds"}, "headphone": {"headphones", "headset", "earbuds"},
    "headset": {"headset", "headphones", "earbuds"}, "earbuds": {"earbuds", "headphones", "headset"},
    "earbud": {"earbuds", "headphones", "headset"}, "earphones": {"earbuds", "headphones", "headset"},
    "controller": {"gamepad"}, "controllers": {"gamepad"}, "gamepad": {"gamepad"}, "gamepads": {"gamepad"},
    "joystick": {"gamepad"}, "joysticks": {"gamepad"},
    "keyboard": {"keyboard"}, "keyboards": {"keyboard"}, "mouse": {"mouse"}, "mice": {"mouse"},
    "speaker": {"speaker"}, "speakers": {"speaker"}, "phone": {"phone"}, "phones": {"phone"},
    "watch": {"watch"}, "watches": {"watch"}, "microphone": {"microphone"}, "mic": {"microphone"},
    "computer": {"computer"}, "laptop": {"computer"}, "tv": {"tv"}, "television": {"tv"},
}
# (groups the verb looks in, in order)
WHERE = {
    "connect": ("remembered",), "disconnect": ("connected",), "pair": ("nearby",),
    "forget": ("connected", "remembered"), "sound": ("connected", "remembered"), "mic": ("connected", "remembered"),
}
GROUP_TITLE = {"connected": "Connected", "remembered": "Remembered", "nearby": "Nearby"}
NETWORK = re.compile(r"\b(wi[- ]?fi|network|internet)\b", re.I)
ADDRESS = re.compile(r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$")


PKEXEC = "/usr/bin/pkexec"
WAIT_SECONDS = 10
# How long the password window may stay open. The panel waits a little longer than this.
PASSWORD_SECONDS = 300


def test_override(name):
    """A test-only override, honored ONLY inside a test sandbox (the guard's stamp file), never on a live system."""
    value = os.environ.get(name, "")
    if not value:
        return ""
    sandbox = os.environ.get("HYPRBRO_TEST_SANDBOX", "")
    try:
        with open(os.path.join(sandbox, ".hyprbro-test-sandbox"), encoding="utf-8") as fh:
            stamped = fh.read().strip() == sandbox
    except OSError:
        stamped = False
    if not (sandbox.startswith("/") and stamped):
        print(f"{name} only works inside a test sandbox. Unset it.", flush=True)
        sys.exit(2)
    return value


def service_tools():
    """(pkexec, wait seconds); the fake root and short wait exist for tests only."""
    root = test_override("HYPRBRO_BT_FAKE_ROOT")
    wait = test_override("HYPRBRO_BT_WAIT_SECONDS")
    if root:
        base = os.path.realpath(os.environ["HYPRBRO_TEST_SANDBOX"]) + os.sep
        root = os.path.realpath(root)
        if not root.startswith(base):
            fail("The fake Bluetooth tree must be inside the test sandbox.", 2)
        return root + "/bin/pkexec", float(wait or WAIT_SECONDS)
    return PKEXEC, WAIT_SECONDS


def say(text=""):
    print(text, flush=True)


def fail(text, code=1):
    say(text)
    sys.exit(code)


class Shell:
    """Calls to `noctalia msg ...`. Returns (exit status, one stripped text)."""

    def run(self, *args):
        try:
            done = subprocess.run(["noctalia", "msg", *args], capture_output=True, text=True, timeout=120)
        except FileNotFoundError:
            return 127, ""
        except subprocess.TimeoutExpired:
            return 124, ""
        return done.returncode, (done.stdout + done.stderr).strip()


SHELL = Shell()


def read_state():
    status, out = SHELL.run("bluetooth-devices")
    if status == 127:
        fail("The desktop shell isn't installed. Say bro report a problem.")
    try:
        state = json.loads(out.splitlines()[-1]) if out else None
    except ValueError:
        state = None
    if isinstance(state, dict) and "devices" in state:
        return state
    low = out.lower()
    if "not running" in low or "no running" in low or "no socket" in low:
        fail("The desktop shell isn't running, so I can't reach Bluetooth. Log in to your desktop session, then try again.")
    if "unknown" in low or "no such" in low or "not found" in low or "unrecognized" in low:
        fail("This session can’t open Bluetooth controls. Save your work, sign out and sign back in.")
    if out.startswith("error:"):
        fail(out)
    fail("The shell isn't answering, so I can't see Bluetooth. Start your desktop session (log in), then try again.")


def check_radio(state):
    """Explain a radio that cannot do the job. Returns text, or None when it is fine."""
    if state.get("service") == "unavailable":
        return ("Bluetooth's background service is turned off on this computer, so BrOS can't see the radio. "
                "Say: bro bluetooth service on")
    adapter = state.get("adapter")
    if not adapter:
        return "This computer has no Bluetooth radio that Linux can see. A USB Bluetooth adapter adds one."
    if adapter.get("blocked") == "hard":
        return "A hardware switch or key has turned the radio off. Use the laptop's wireless key or switch."
    if adapter.get("blocked") == "soft":
        return "Airplane mode has turned Bluetooth off. Say: bro bluetooth on"
    if not adapter.get("powered"):
        return "Bluetooth is off. Say: bro bluetooth on"
    return None


def label(dev):
    if dev.get("name_known", True) and dev.get("name"):
        return dev["name"]
    return "Unnamed device (" + dev.get("address", "?")[-5:] + ")"


def describe(dev):
    text = label(dev)
    battery = dev.get("battery")
    if isinstance(battery, int) and not isinstance(battery, bool):
        text += f", {battery}% battery"
    return text


def visible_devices(state):
    """Only filter nearby results when the shell reports per-device scan evidence."""
    scan = state.get("scan") or {}
    return [d for d in state.get("devices", [])
            if d.get("group") != "nearby" or d.get("busy")
            or not (scan.get("active") or scan.get("finished"))
            or d.get("heard_in_scan") is not False]


def group_lines(state, groups=("connected", "remembered", "nearby")):
    lines = []
    for group in groups:
        names = [describe(d) for d in visible_devices(state) if d.get("group") == group]
        if names:
            lines.append(f"{GROUP_TITLE[group]}: " + "; ".join(names) + ".")
    return lines


def words_of(rest):
    tokens = re.findall(r"[a-z0-9]+", " ".join(rest).lower())
    return [t for t in tokens if t not in FILLER]


def matches(dev, tokens):
    name = " ".join(re.findall(r"[a-z0-9]+", (dev.get("name") or "").lower()))
    kind = dev.get("kind")
    addr = (dev.get("address") or "").lower().replace(":", "")
    for t in tokens:
        if t in name or (kind and kind in KINDS.get(t, ())) or (len(t) >= 4 and t in addr):
            continue
        if len(t) > 3 and t.endswith("s") and t[:-1] in name:
            continue
        return False
    return True


def resolve(verb, rest):
    """The one device the words mean, or exit with a plain explanation. Returns (state, device)."""
    state = read_state()
    full = " ".join(rest).strip()
    devices = visible_devices(state)
    if NETWORK.search(full) and not any(matches(d, words_of(rest)) for d in devices):
        act("panel-open", "hyprbro/topshelf:wifi")      # "disconnect wifi", "forget this network": not a device
        say("That's Wi-Fi, so I opened the Wi-Fi panel.")
        sys.exit(0)
    problem = check_radio(state)
    if problem and verb in ("connect", "pair"):
        fail(problem)
    if len(rest) == 1 and ADDRESS.match(full):
        exact = [d for d in devices if d.get("address", "").upper() == full.upper()]
        found = exact
    else:
        tokens = words_of(rest)
        if not tokens:
            fail(f"Say which device, for example: bro {verb} my {example_word(verb)}", 2)
        found = [d for d in devices if d.get("group") in WHERE[verb] and matches(d, tokens)]
        if len(found) > 1:
            same = [d for d in found if " ".join(re.findall(r"[a-z0-9]+", (d.get("name") or "").lower())) == " ".join(tokens)]
            if len(same) == 1:
                found = same
        if not found:
            elsewhere = [d for d in devices if d.get("group") not in WHERE[verb] and matches(d, tokens)]
            if len(elsewhere) == 1:
                redirect(verb, elsewhere[0])
            if verb == "connect" and elsewhere and all(d.get("group") == "connected" for d in elsewhere):
                say(" and ".join(label(d) for d in elsewhere) + " already connected.")
                sys.exit(0)
            no_match(verb, full, state)
    if not found:
        no_match(verb, full, state)
    if len(found) > 1:
        names = ", ".join(f"{label(d)} ({d.get('group')}, {d['address']})" for d in found)
        example = found[0]["address"] if len(set(map(label, found))) < len(found) else label(found[0])
        fail(f'More than one device fits "{full}". {names}. Choose one by name or address. '
             f"For example, bro bluetooth {verb} {example}")
    if found[0].get("group") not in WHERE[verb]:
        redirect(verb, found[0])
    return state, found[0]


def example_word(verb):
    return {"pair": "controller", "connect": "headphones"}.get(verb, "headphones")


def redirect(verb, dev):
    """The device exists, but in a group this verb does not act on: say where it stands and what to say."""
    name, group = label(dev), dev.get("group")
    if verb == "connect" and group == "connected":
        say(f"{name} is already connected.")
        sys.exit(0)
    if verb == "connect" and group == "nearby":
        fail(f"{name} is nearby but not paired yet. Put it in pairing mode and say: bro pair my {name}")
    if verb == "pair" and group in ("connected", "remembered"):
        step = "" if group == "connected" else f" Say: bro connect my {name}"
        fail(f"{name} is already paired.{step}")
    if verb == "disconnect" and group == "remembered":
        say(f"{name} isn't connected right now.")
        sys.exit(0)
    if verb == "disconnect" and group == "nearby":
        say(f"{name} isn't connected; it is only nearby.")
        sys.exit(0)
    fail(f"{name} is {group}, so I can't {verb} it.")


def no_match(verb, words, state):
    lines = group_lines(state)
    head = f"I don't see a device that fits \"{words}\"."
    known = (" " + " ".join(lines)) if lines else " I don't know any Bluetooth devices yet."
    if verb == "pair":
        step = "Put it in pairing mode and say: bro find nearby devices"
    elif verb == "connect":
        step = "If it has never been paired, put it in pairing mode and say: bro find nearby devices"
    else:
        step = "Say: bro what bluetooth devices do I have"
    fail(f"{head}{known} {step}")


def act(*args):
    status, out = SHELL.run(*args)
    if status == 127:
        fail("The desktop shell isn't installed. Say bro report a problem.")
    if status != 0 and ("unknown command" in out.lower() or not out):
        fail("This session can’t open Bluetooth controls. Save your work, sign out and sign back in.")
    if status != 0 or out.startswith("error:"):
        fail(out)
    return out


def current(address):
    state = read_state()
    for d in state.get("devices", []):
        if d.get("address") == address:
            return d
    return None


def wait_for(address, op, limit, done, on_prompt=None):
    """Poll the device list every half second until `done(dev)` says finished, or `limit` seconds pass.
    Returns (device, outcome) where outcome is "done", "error" or "gone"."""
    start = time.monotonic()
    seen_busy = False
    prompted = False
    while True:
        state = read_state()
        dev = next((d for d in state.get("devices", []) if d.get("address") == address), None)
        if dev is None:
            if op == "forget" and state.get("service") == "available" and state.get("adapter"):
                return None, "done"
            return None, "gone"
        if dev.get("busy"):
            seen_busy = True
        if on_prompt and not prompted and state.get("pairing") and state["pairing"].get("address") == address:
            prompted = True
            on_prompt()
        if not dev.get("busy") and (seen_busy or time.monotonic() - start >= 2.0 or done(dev)):
            err = dev.get("last_error")
            if done(dev):
                return dev, "done"
            if err and err.get("op") == op:
                return dev, "error"
            if seen_busy and op != "forget":
                return dev, "error"
        if time.monotonic() - start >= limit:
            return dev, "timeout"
        time.sleep(0.5)


def reason(dev, fallback):
    err = dev.get("last_error") or {}
    return err.get("reason") or fallback


def cmd_status():
    state = read_state()
    problem = check_radio(state)
    if state.get("service") == "unavailable" or not state.get("adapter"):
        fail(problem)
    adapter = state["adapter"]
    out = []
    if problem and adapter.get("blocked"):
        out.append(problem)
    elif problem:
        out.append("Bluetooth is off.")
    else:
        out.append("Bluetooth is on.")
    scan = state.get("scan") or {}
    if scan.get("active"):
        secs = scan.get("ends_in_ms")
        tail = f", about {round(secs / 1000)} more seconds" if isinstance(secs, int) else ""
        out.append(f"Looking for nearby devices{tail}.")
    lines = group_lines(state)
    if not lines:
        if not problem:
            out.append("No devices yet. Put one in pairing mode and say: bro find nearby devices")
    else:
        out.extend(lines)
    say("\n".join(out))
    return 0


def cmd_power(on):
    if on and read_state().get("service") == "unavailable":
        cmd_service(["on"])
        # The owner change can arrive before BlueZ publishes the adapter.
        deadline = time.monotonic() + service_tools()[1]
        while not read_state().get("adapter") and time.monotonic() < deadline:
            time.sleep(0.25)
    act("bluetooth-enable" if on else "bluetooth-disable")
    say("Turning Bluetooth on. Say: bro bluetooth to see your devices." if on else "Turning Bluetooth off.")
    return 0


def cmd_service(rest):
    if rest != ["on"]:
        say("Say: bro bluetooth service on")
        return 2
    state = read_state()
    if state.get("service") != "unavailable":
        say("Bluetooth's background service is already on. Say: bro bluetooth to see your devices.")
        return 0
    pkexec, wait = service_tools()
    say("Turning on Bluetooth...")
    # The system's own password window. systemctl by itself only asks in a terminal, and the panel has none.
    try:
        status = subprocess.run([pkexec, "/usr/bin/systemctl", "enable", "--now", "bluetooth.service"],
                                capture_output=True, timeout=PASSWORD_SECONDS).returncode
    except FileNotFoundError:
        status = 1
    except subprocess.TimeoutExpired:
        status = 126
    if status in (126, 127):
        fail("Bluetooth stayed off. Turning on its service needs your password.")
    if status != 0:
        fail("Turning on Bluetooth didn't work. Restart the computer, then try again.")
    end = time.monotonic() + wait
    while True:
        if read_state().get("service") != "unavailable":
            say("Bluetooth's background service is on. Say: bro bluetooth to see your devices.")
            return 0
        if time.monotonic() >= end:
            fail("The service was turned on, but BrOS can't see the radio yet. Try again in a moment.")
        time.sleep(0.5)


def cmd_scan(rest):
    if rest[:1] == ["stop"] and len(rest) == 1:
        act("bluetooth-scan-stop")
        say("Stopped looking for devices.")
        return 0
    nums = [w for w in rest if w.lower() not in ("seconds", "second", "secs", "s")]
    if len(nums) > 1 or (nums and not re.fullmatch(r"[0-9]{1,18}", nums[0])):
        fail("Say how long in seconds, for example: bro find nearby devices for 30 seconds", 2)
    if nums:
        nums = [str(max(5, min(120, int(nums[0]))))]
    args = ["bluetooth-scan-start"] + nums
    act(*args)
    span = f" for {int(nums[0])} seconds" if nums else ""
    say(f"Looking for nearby devices{span}. Put the device in pairing mode, then say: bro bluetooth")
    return 0


def cmd_connect(rest):
    state, dev = resolve("connect", rest)
    if dev.get("connected"):
        say(f"{label(dev)} is already connected.")
        return 0
    act("bluetooth-connect", dev["address"])
    say(f"Connecting to {label(dev)}...")
    got, outcome = wait_for(dev["address"], "connect", 20, lambda d: bool(d.get("connected")))
    if outcome == "done":
        say(f"Connected to {label(got)}.")
        return 0
    if outcome == "timeout":
        fail(f"Still waiting on {label(dev)} after 20 seconds. Make sure it is on and close by, then say: bro bluetooth")
    fail(reason(got, f"{label(dev)} didn't connect. Make sure it is on and close by, then try again.") if got
         else f"{label(dev)} went away. Say: bro bluetooth")


def cmd_disconnect(rest):
    state, dev = resolve("disconnect", rest)
    act("bluetooth-disconnect", dev["address"])
    say(f"Disconnecting {label(dev)}...")
    got, outcome = wait_for(dev["address"], "disconnect", 10, lambda d: not d.get("connected"))
    if outcome == "done":
        say(f"{label(dev)} is disconnected. It stays remembered; say: bro connect my {label(dev)}")
        return 0
    if outcome == "timeout":
        fail(f"{label(dev)} is still connected after 10 seconds. Say: bro bluetooth")
    fail(reason(got, f"{label(dev)} didn't disconnect. Say: bro bluetooth") if got
         else f"{label(dev)} went away. Say: bro bluetooth")


def cmd_pair(rest):
    state, dev = resolve("pair", rest)
    act("bluetooth-pair", dev["address"])
    say(f"Pairing with {label(dev)}. If it asks you to confirm or type a code, that prompt is in the "
        "Bluetooth panel on the bar (the Bluetooth icon beside Wi-Fi).")
    prompt = lambda: say("It is asking for you now: open the Bluetooth panel on the bar and answer there.")
    got, outcome = wait_for(dev["address"], "pair", 90, lambda d: bool(d.get("paired")), prompt)
    if outcome == "done":
        if not got.get("connected") and got.get("last_error"):
            fail(f"Paired with {label(got)}. " + reason(got, "It didn't connect."))
        extra = " and connected" if got.get("connected") else ""
        say(f"Paired{extra} with {label(got)}.")
        return 0
    if outcome == "timeout":
        fail(f"Still pairing with {label(dev)} after 90 seconds. Check the Bluetooth panel on the bar, "
             "or put the device back in pairing mode and try again.")
    fail(reason(got, f"Pairing with {label(dev)} didn't finish. Put it in pairing mode and try again.") if got
         else f"{label(dev)} went away. Put it in pairing mode and say: bro find nearby devices")


def cmd_forget(rest):
    state, dev = resolve("forget", rest)
    act("bluetooth-forget", dev["address"])
    got, outcome = wait_for(dev["address"], "forget", 10, lambda d: d.get("group") == "nearby")
    if outcome != "done":
        problem = f"Couldn't confirm that BrOS forgot {label(dev)}. Check the Bluetooth panel before trying again."
        fail(reason(got, problem) if got else problem)
    say(f"Forgot {label(dev)}. To use it again, put it in pairing mode and pair it again.")
    return 0


def cmd_access(what, rest):
    """One of a phone's two switches. The answer is kept for that phone, so it needn't be here right now."""
    if rest[:1] not in (["on"], ["off"]):
        fail(f"Say on or off, for example: bro bluetooth {what} off my phone", 2)
    on, rest = rest[0] == "on", rest[1:]
    state, dev = resolve(what, rest or ["phone"])
    name = label(dev)
    if "access" not in dev:
        fail("This session can’t do that yet. Save your work, sign out and sign back in.")
    if not dev["access"]:
        fail(f"{name} isn't a phone or a computer, so there's nothing to turn {'on' if on else 'off'}.")
    act("bluetooth-access", dev["address"], what, "on" if on else "off")
    siri = "calls and Siri" if dev["access"].get("apple") else "calls"
    stays = "that phone" if dev.get("kind") == "phone" else "that computer"
    text = {("sound", True): f"{name} plays its sound here", ("sound", False): f"{name} keeps its sound to itself",
            ("mic", True): f"{name}'s {siri} come here, with this PC's mic",
            ("mic", False): f"{name}'s {siri} stay on {stays}"}[what, on]
    say(text + ("." if dev.get("connected") or not on else (", " if what == "mic" else " ") + "when it's connected."))
    return 0


def main(argv):
    if not argv:
        return cmd_status()
    sub, rest = argv[0].lower(), argv[1:]
    if sub in ("-h", "--help", "help"):
        with open(__file__) as handle:
            for line in handle.read().splitlines()[2:13]:
                say(line[1:].lstrip() if line.startswith("#") else line)
        return 0
    if sub == "status":
        return cmd_status()
    if sub == "open":
        if rest:
            fail("Say bro show Bluetooth controls.", 2)
        act("panel-open", "hyprbro/topshelf:bluetooth")
        return 0
    if sub in ("on", "off"):
        if rest:
            fail("Say bro bluetooth on or bro bluetooth off.", 2)
        return cmd_power(sub == "on")
    if sub == "service":
        return cmd_service(rest)
    if sub == "scan":
        return cmd_scan(rest)
    if sub in ("sound", "mic"):
        return cmd_access(sub, rest)
    if sub in ("connect", "disconnect", "pair", "forget"):
        return {"connect": cmd_connect, "disconnect": cmd_disconnect, "pair": cmd_pair, "forget": cmd_forget}[sub](rest)
    say("Say one of: bro bluetooth, open, on, off, service on, scan, connect, disconnect, pair, forget, sound, mic. For example: bro connect my headphones")
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BrokenPipeError:
        sys.exit(1)
