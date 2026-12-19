#!/usr/bin/env python3
"""actions-validate.py [--audio-only] RUNTIME LOG [STDOUT] - check the actions the Top Shelf panels would run against the real machine,
without running any of them.

Input: the test bed's Noctalia log after test/actions-check.sh pressed every control with the "real" probe (the
panels queried the real pactl/nmcli read-only; actions were only logged as "topshelf panel would run: ...").
For each logged argv:
  pactl ...         the subcommand exists (`pactl help`), the target sink/source/sink-input exists right now
                    (`pactl list short ...`), the value parses (NN% | toggle)
  nmcli ...         connection add -> run for real with `nmcli --offline` (NetworkManager's own verify, no daemon);
                    connection up/modify/delete uuid|id -> the profile exists; device wifi connect SSID -> the SSID is
                    in the cached scan; radio / rescan -> syntax
  setsid ...       the Wi-Fi Hop opens a terminal with the bound Roam request
  noctalia msg ...  the command exists in `noctalia msg --help` and the argument count fits its usage line
  playerctl / sh    the tool exists (Peace Out's sh -c launcher is the power button's own, checked elsewhere)
  bro mixer ...     the Mixer panel and the bar's volume capsule: an allowed verb with its allowed flags, the app,
                    device or temporary-move ID named in `bro mixer state --json` right now (read-only), the value in
                    range (a level 0 to 150, on/off/toggle, a duration the mixer accepts); `--json` always
--audio-only: only the audio actions were pressed (the Mixer bed), so the Wi-Fi password check is not required.
The panel loads the test password from a fixture. Any trace of it in the logs fails the test before replay.
Names and SSIDs are redacted in the output (privacy: the real networks around the machine).
Read-only: every command this script runs is a query or nmcli --offline.
"""
import hashlib
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path


def run(argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(argv, 127, "", str(e))


def red(s):
    return "<" + hashlib.sha1(s.encode()).hexdigest()[:6] + ">"


def pactl_state():
    r = run(["pactl", "help"])
    help_ = r.stdout + r.stderr
    cmds = set()
    # usage lines name commands with alternations: "set-(sink|source)-volume", "move-(sink-input|source-output)"
    for tok in re.findall(r"^pactl \[options\] (\S+)", help_, re.M):
        forms = [""]
        for part in re.split(r"(\([^)]*\))", tok):
            alts = part[1:-1].split("|") if part.startswith("(") else [part]
            forms = [f + a for f in forms for a in alts]
        cmds.update(forms)
    sinks = {l.split("\t")[1] for l in run(["pactl", "list", "short", "sinks"]).stdout.splitlines() if "\t" in l}
    sources = {l.split("\t")[1] for l in run(["pactl", "list", "short", "sources"]).stdout.splitlines() if "\t" in l}
    inputs = {l.split("\t")[0] for l in run(["pactl", "list", "short", "sink-inputs"]).stdout.splitlines() if "\t" in l}
    return cmds, sinks, sources, inputs


def nm_state():
    cons = run(["nmcli", "-t", "-f", "NAME,UUID", "connection", "show"]).stdout.splitlines()
    names = {re.sub(r"\\:", ":", c.rsplit(":", 1)[0]) for c in cons if ":" in c}
    uuids = {c.rsplit(":", 1)[1] for c in cons if ":" in c}
    ssids = {re.sub(r"\\:", ":", l) for l in run(["nmcli", "-t", "-f", "SSID", "dev", "wifi", "list", "--rescan", "no"]).stdout.splitlines() if l}
    return names, uuids, ssids


def noctalia_cmds():
    out = run(["noctalia", "msg", "--help"]).stdout
    cmds = {}
    for m in re.finditer(r"^\s{2}([a-z][a-z0-9-]+)((?:\s+[<\[][^>\]]+[>\]])*)", out, re.M):
        args = re.findall(r"[<\[][^>\]]+[>\]]", m.group(2))
        req = sum(1 for a in args if a.startswith("<"))
        opt = sum(1 for a in args if a.startswith("[") and "..." not in a)
        var = any("..." in a for a in args)
        cmds[m.group(1)] = (req, opt, var)
    return cmds


def mixer_state(bro):
    r = run([bro, "mixer", "state", "--json"])
    try:
        st = json.loads(r.stdout)
    except ValueError:
        return None
    return st if isinstance(st, dict) and "apps" in st else None


MIXER_VERBS = {"app-volume": "level", "app-mute": "onoff", "volume": "level", "mute": "onoff", "default": "default",
               "move": "move", "back": "back"}
DURATION = re.compile(r"^for \d+ (minutes?|hours?)$")


def check_mixer(a, cache):
    """One `bro mixer ...` argv from the panel or the capsule. Returns (verdict, why)."""
    words = list(a[2:])
    if "--json" not in words:
        return False, "the panel must ask for the verified --json reply"
    words.remove("--json")
    recording = "--recording" in words
    if recording:
        words.remove("--recording")
    verb, rest = (words[0], words[1:]) if words else ("", [])
    form = MIXER_VERBS.get(verb)
    if form is None:
        return False, f"bro mixer has no panel action '{verb}'"
    if recording and verb not in ("app-volume", "app-mute", "move"):
        return False, f"--recording does not apply to '{verb}'"
    if "st" not in cache:
        cache["st"] = mixer_state(a[0])
    st = cache["st"]
    if st is None:
        return False, "bro mixer state --json did not answer"
    apps = {x.get("app_key") for x in st.get("apps", [])}
    devs = {d.get("name"): d.get("kind") for d in st.get("devices", [])}
    ids = {o.get("id") for o in st.get("overrides", [])}
    if form == "level":
        if len(rest) != 2 or not (rest[1].isdigit() and 0 <= int(rest[1]) <= 150 or rest[1] in ("up", "down")):
            if not (len(rest) == 3 and rest[1] in ("up", "down") and rest[2].isdigit() and 1 <= int(rest[2]) <= 150):
                return False, "level must be 0 to 150, or up/down with a step"
        target = rest[0]
        ok = target in apps if verb == "app-volume" else (target == "default" or target in devs)
        return ok, "" if ok else "no such app or device in the graph"
    if form == "onoff":
        if len(rest) != 2 or rest[1] not in ("on", "off", "toggle"):
            return False, "mute takes on, off or toggle"
        target = rest[0]
        ok = target in apps if verb == "app-mute" else (target == "default" or target in devs)
        return ok, "" if ok else "no such app or device in the graph"
    if form == "default":
        ok = len(rest) == 2 and rest[0] in ("output", "input") and devs.get(rest[1]) == rest[0]
        return ok, "" if ok else "default needs output|input and a device of that kind"
    if form == "move":
        if len(rest) < 2 or rest[0] not in apps:
            return False, "move needs a known app"
        dest, tail = rest[1], " ".join(rest[2:])
        want = "input" if recording else "output"
        if dest == "default":
            ok = tail == ""
            return ok, "" if ok else "a timed move needs a device, not the default"
        if devs.get(dest) != want:
            return False, f"move needs an {want} device in the graph"
        ok = tail == "" or bool(DURATION.match(tail))
        return ok, "" if ok else "unexpected duration words"
    if form == "back":
        ok = len(rest) == 1 and rest[0] in ids
        return ok, "" if ok else "no such temporary move"
    return False, "unhandled"


def check_logs(runtime, log_paths):
    fixture = Path(__file__).resolve().parents[1] / "plugin/assets/fixtures/wifi-test-password.json"
    secret = json.loads(fixture.read_text())
    log = [Path(path).read_text(errors="replace") for path in log_paths]
    if any(secret in content or "topshelf credential leak:" in content for content in log):
        print("FAIL the test password reached an argument or log")
        return None
    if not runtime.is_dir() or any(runtime.glob("topshelf-wifi-*.secret")):
        print("FAIL missing test runtime or Wi-Fi password file left behind")
        return None
    return [l.split("topshelf panel would run: ", 1)[1] for l in log[0].splitlines()
            if "topshelf panel would run: " in l]


def main():
    argv = sys.argv[1:]
    audio_only = argv[:1] == ["--audio-only"]
    if audio_only:
        argv = argv[1:]
    runtime = Path(argv[0])
    lines = check_logs(runtime, argv[1:])
    if lines is None:
        return 1
    if not lines:
        print("FAIL no logged actions (did the press-all run?)")
        return 1
    pcmds, sinks, sources, inputs = pactl_state()
    names, uuids, ssids = (set(), set(), set()) if audio_only else nm_state()
    ncmds = noctalia_cmds()
    mixer_cache = {}
    fake_uuid = re.compile(r"^0{8}-0{4}-4000-8000-0{11}[01]$")
    secured_join = False
    ok = bad = 0
    seen = set()
    for raw in lines:
        if raw in seen:
            continue
        seen.add(raw)
        try:
            a = json.loads(raw)                  # sys.act logs the argv as JSON
        except ValueError:
            try:
                a = shlex.split(raw)
            except ValueError:
                a = raw.split()
        verdict, why = True, ""
        shown = raw
        if a[0] == "pactl":
            sub = a[1]
            if sub not in pcmds:
                verdict, why = False, f"pactl has no '{sub}'"
            tgt = a[2] if len(a) > 2 else ""
            if sub in ("set-sink-volume", "set-sink-mute", "set-default-sink"):
                verdict &= tgt == "@DEFAULT_SINK@" or tgt in sinks
            elif sub in ("set-source-volume", "set-source-mute", "set-default-source"):
                verdict &= tgt == "@DEFAULT_SOURCE@" or tgt in sources
            elif sub in ("set-sink-input-volume", "move-sink-input"):
                verdict &= tgt in inputs
                if sub == "move-sink-input":
                    verdict &= len(a) > 3 and a[3] in sinks
            if sub.endswith("volume"):
                verdict &= bool(re.fullmatch(r"\d{1,3}%", a[-1]))
            if sub.endswith("mute"):
                verdict &= a[-1] in ("toggle", "1", "0")
            if not verdict and not why:
                why = "target or value not valid on this machine right now"
            shown = " ".join(a[:2] + [red(str(x)) if x not in ("@DEFAULT_SINK@", "@DEFAULT_SOURCE@") and not x.endswith("%") and x != "toggle" else x for x in a[2:]])
        elif a[0] == "nmcli":
            rest = a[1:]
            if rest[:2] == ["connection", "add"]:
                r = run(["nmcli", "--offline"] + rest)
                verdict, why = r.returncode == 0, (r.stderr.strip()[:120] if r.returncode else "")
                shown = "nmcli connection add ... (validated with nmcli --offline)"
            elif rest[:2] in (["connection", "up"], ["connection", "modify"], ["connection", "delete"]):
                key, val = rest[2], rest[3]
                if key == "uuid":
                    verdict = val in uuids or bool(fake_uuid.match(val))   # fake = the dry run's own fresh profile
                elif key == "id":
                    verdict = val in names
                if rest[1] == "up" and len(rest) > 4:
                    pf = Path(rest[5]) if len(rest) == 6 and rest[4] == "passwd-file" else None
                    verdict &= (pf is not None and pf.parent == runtime
                                and bool(re.fullmatch(r"topshelf-wifi-\d+-\d+\.secret", pf.name)))
                    secured_join |= verdict and val == "00000000-0000-4000-8000-000000000000"
                if rest[1] == "modify":
                    verdict &= rest[4:5] == ["connection.autoconnect"] and rest[5:6][0] in ("yes", "no")
                why = "" if verdict else "profile not found / bad property"
                shown = " ".join(["nmcli"] + rest[:3] + [red(val)] + (["passwd-file", "<runtime dir file>"] if "passwd-file" in rest else rest[4:]))
            elif rest[:3] == ["device", "wifi", "connect"]:
                verdict, why = rest[3] in ssids, "SSID not in the cached scan"
                shown = "nmcli device wifi connect " + red(rest[3])
            elif rest[:2] == ["radio", "wifi"] or rest[:2] == ["radio", "all"]:
                verdict = rest[2:3] in (["on"], ["off"])
            elif rest == ["device", "wifi", "rescan"]:
                verdict = True
            else:
                verdict, why = False, "unknown nmcli form"
        elif a[:2] == ["setsid", "-f"]:
            terminal = a[2:-5]
            verdict = (terminal in (["kitty", "--hold"], ["alacritty", "--hold", "-e"],
                                   ["foot", "--hold"], ["xdg-terminal-exec"])
                       and a[-5] == "env" and a[-4].startswith("HYPRBRO_ROAM_PANEL_TOKEN=")
                       and (a[-3] == "bro" or a[-3].endswith("/.local/bin/bro"))
                       and a[-2:] == ["roam", "now"])
            why = "unexpected Hop command"
            shown = "Wi-Fi Hop (terminal and bound Roam request)"
        elif a[:2] == ["noctalia", "msg"]:
            cmd, args = a[2], a[3:]
            if cmd not in ncmds:
                verdict, why = False, f"noctalia msg has no '{cmd}'"
            else:
                req, opt, var = ncmds[cmd]
                verdict = len(args) >= req and (var or len(args) <= req + opt)
                why = "" if verdict else f"argument count {len(args)} vs usage {req}+{opt}"
        elif len(a) > 1 and (a[0] == "bro" or a[0].endswith("/.local/bin/bro")) and a[1] == "mixer":
            verdict, why = check_mixer(a, mixer_cache)
            shown = " ".join(["bro"] + a[1:])
        elif a[0] in ("playerctl", "sh"):
            verdict = run(["sh", "-c", f"command -v {a[0]}"]).returncode == 0
            shown = a[0] + " ..."
        else:
            verdict, why = False, "unknown tool"
        print(("ok   " if verdict else "FAIL ") + shown + (f"  [{why}]" if why and not verdict else ""))
        ok += verdict
        bad += not verdict
    if not secured_join and not audio_only:
        print("FAIL the Wi-Fi password test never reached nmcli connection up with a private password file")
        bad += 1
    print(f"\nactions: {ok} valid, {bad} invalid ({len(lines)} logged, {len(seen)} distinct)")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
