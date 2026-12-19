# bro privacy: the logic. core/libexec/bro-privacy runs this with python3 -I.
"""Read or change the settings listed on the Privacy page through the shell's own IPC.

HYPRBRO_NO_LIVE=1 skips IPC. In that mode status returns defaults and get/set print the planned command.
"""
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

# Customize and the command share a single declaration. Each option names its shell key,
# choices, default, command target and disclosure.
PAGE = json.loads((Path(__file__).resolve().parents[1] / "customize/privacy.json").read_text())
SWITCHES = [
    (option["set"][3], option["shell_key"], option["default"],
     tuple(choice["value"] for choice in option["choices"]), option["help"])
    for section in PAGE["sections"] for option in section["options"]
]
BOOL = ("on", "off")
BY_NAME = {s[0]: s for s in SWITCHES}
SUBS = ["status", "set", "get"]   # read by `bro lingo check`

FOOTER = ("Search, dictionary lookups, Apps, updates, tickets and BrOS Signal have separate controls. "
          "See docs/PRIVACY.md for when they connect.")

ALIASES = {"public_address": "public address", "publicaddress": "public address", "ip": "public address",
           "community_templates": "community templates", "communitytemplates": "community templates",
           "plugin_updates": "plugin updates", "pluginupdates": "plugin updates", "plugins": "plugin updates"}
VALUE_WORDS = {"on": "on", "true": "on", "yes": "on", "off": "off", "false": "off", "no": "off"}


class NotRunning(Exception):
    pass


def no_live():
    return os.environ.get("HYPRBRO_NO_LIVE") == "1"


def die(message, code=2):
    print(message, file=sys.stderr)
    sys.exit(code)


def find(words):
    name = " ".join(words).strip().lower().replace("-", " ")
    name = ALIASES.get(name, ALIASES.get(name.replace(" ", "_"), name))
    if name in {"location", *ALIASES.values()}:
        die("BrOS no longer makes that request.", 1)
    if name not in BY_NAME:
        die("bro privacy: no switch called '%s'. The switches are: %s." % (" ".join(words), ", ".join(BY_NAME)))
    return BY_NAME[name]


def shell(*args):
    """Run `noctalia msg ARGS`; returns stdout. Raises NotRunning when the shell is not there."""
    try:
        done = subprocess.run(["noctalia", "msg", *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        raise NotRunning
    text = (done.stdout + done.stderr)
    if "is not running" in text:
        raise NotRunning
    if done.returncode != 0 or done.stdout.lstrip().startswith("error:"):
        raise RuntimeError(text.strip() or "the shell refused")
    return done.stdout


def read(switch):
    """(value, shell_running). Use defaults only in status when the whole shell is unavailable."""
    _, key, _, values, _ = switch
    try:
        out = shell("config-get", key)
    except NotRunning:
        return "unknown", False
    except RuntimeError:
        return "unknown", True
    try:
        parsed = tomllib.loads("v = " + out.strip())
        if set(parsed) != {"v"}:
            return "unknown", True
        raw = parsed["v"]
    except (ValueError, KeyError):
        return "unknown", True
    if values == BOOL and isinstance(raw, bool):
        return ("on" if raw else "off"), True
    return "unknown", True


def override_snapshot():
    """A shell supporting true reset reports effective values and ownership together."""
    try:
        data = tomllib.loads(shell("privacy-overrides"))
    except (NotRunning, RuntimeError, ValueError):
        return None
    if not {s[1] for s in SWITCHES} <= data.keys():
        return None
    rows, overrides = [], {}
    for switch in SWITCHES:
        _, key, _, allowed, _ = switch
        item = data[key]
        if not isinstance(item, dict) or set(item) != {"own", "value"} or type(item["own"]) is not bool:
            return None
        raw = item["value"]
        if allowed == BOOL and type(raw) is bool:
            current = "on" if raw else "off"
        else:
            return None
        rows.append((switch, current))
        overrides[key] = item["own"]
    return rows, overrides


def status(as_json):
    snapshot = override_snapshot() if as_json and not no_live() else None
    overrides = {}
    if no_live():
        rows = [(s, s[2]) for s in SWITCHES]
        running = False
    elif snapshot is not None:
        rows, overrides = snapshot
        running = True
    else:
        rows, running = [], False
        for s in SWITCHES:
            value, up = read(s)
            running = running or up
            rows.append((s, value))
        if not running:
            rows = [(s, s[2]) for s in SWITCHES]
    if as_json:
        # Keep the command's default fallback, but never present defaults as saved facts in Studio.
        values = {s[0].replace(" ", "_"): v for s, v in rows}
        saved = {key: value if running and value != "unknown" else None for key, value in values.items()}
        if not running:
            note = "Saved choices unavailable. The desktop settings service isn't running."
        else:
            note = "Some saved choices are unavailable." if None in saved.values() else ""
        print(json.dumps({"switches": [{"name": s[0], "key": s[1], "value": v, "default": s[2], "line": s[4]}
                                       for s, v in rows], "shell_running": running,
                          "values": values, "saved": saved, "status_note": note, "overrides": overrides}))
        return 0
    width = max(len(s[0]) for s in SWITCHES)
    for s, v in rows:
        print("%-*s  %-8s  %s" % (width, s[0], v, s[4]))
    print()
    print(FOOTER)
    if not running:
        print("(The desktop shell is not running. These are the defaults.)")
    return 0


def set_value(words):
    if len(words) < 2:
        die("bro privacy set: say which switch and its value, like: bro privacy set weather on")
    value_word = words[-1].lower()
    switch = find(words[:-1])
    name, key, _, values, _ = switch
    if value_word == "default":
        if no_live():
            print(f"(would run: noctalia msg privacy-clear {key})")
            return 0
        if override_snapshot() is None:
            die("The current desktop cannot reset this choice. Review it in Settings.", 1)
        try:
            shell("privacy-clear", key)
        except (NotRunning, RuntimeError):
            die("Could not remove the saved choice. Review it in Settings.", 1)
        updated = override_snapshot()
        if updated is None or updated[1].get(key) is not False:
            die("Could not verify the reset. Review it in Settings.", 1)
        print(f"{name} follows your desktop settings.")
        return 0
    value = VALUE_WORDS.get(value_word)
    if value not in values:
        die("bro privacy set %s: the value is %s." % (name, " or ".join(values)))
    arg = "true" if value == "on" else "false"
    cmd = ["noctalia", "msg", "config-set", key, arg]
    if no_live():
        print("(would run: %s)" % " ".join(cmd))
        return 0
    try:
        shell("config-set", key, arg)
    except NotRunning:
        print("The desktop shell is not running, so %s cannot change yet. Log in to the desktop, then say this again."
              % name, file=sys.stderr)
        return 1
    except RuntimeError as err:
        print("The shell did not accept that: %s" % err, file=sys.stderr)
        return 1
    print("%s is %s." % (name, value))
    return 0


def get_value(words):
    switch = find(words)
    if no_live():
        print("(would run: noctalia msg config-get %s)" % switch[1])
        return 0
    value, running = read(switch)
    if not running:
        die("The desktop shell is not running. Sign in to the desktop to check this setting.", 1)
    if value == "unknown":
        die("The desktop shell could not read this setting. Check it in Settings.", 1)
    print(value)
    return 0


def main(argv):
    if argv and argv[0] == "sources":
        die("BrOS no longer makes that request.", 1)
    if not argv or argv[0] == "status":
        rest = argv[1:]
        if rest not in ([], ["--json"]):
            die("bro privacy status: the only option is --json.")
        return status(bool(rest))
    if argv[0] in ("--help", "-h", "help"):
        print("bro privacy [status [--json]] | set NAME VALUE | get NAME")
        print("Switches: " + ", ".join(BY_NAME) + ". Values: on or off.")
        print("Use default to clear a saved choice on desktops that support it.")
        return 0
    if argv[0] == "set":
        return set_value(argv[1:])
    if argv[0] == "get":
        if len(argv) < 2:
            die("bro privacy get: say which switch.")
        return get_value(argv[1:])
    die("bro privacy: I don't know '%s'. Try: bro privacy, bro privacy set weather on" % argv[0])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
