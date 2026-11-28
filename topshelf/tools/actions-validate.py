#!/usr/bin/env python3
"""actions-validate.py LOG [SECRET] - check every action the Top Shelf panels would run against the REAL machine,
without running any of them.

Input: the test bed's Noctalia log after test/actions-check.sh pressed every control with the "real" probe (the
panels queried the real pactl/nmcli read-only; actions were only logged as "topshelf panel would run: ...").
For each logged argv:
  pactl ...         the subcommand exists (`pactl help`), the target sink/source/sink-input exists right now
                    (`pactl list short ...`), the value parses (NN% | toggle)
  nmcli ...         connection add -> run for real with `nmcli --offline` (NetworkManager's own verify, no daemon);
                    connection up/modify/delete uuid|id -> the profile exists; device wifi connect SSID -> the SSID is
                    in the cached scan; radio / rescan -> syntax
  noctalia msg ...  the command exists in `noctalia msg --help` and the argument count fits its usage line
  playerctl / sh    the tool exists (Peace Out's sh -c launcher is the power button's own, checked elsewhere)
SECRET (optional): a test password typed into the Wi-Fi panel - it must not appear in any logged argv.
Names and SSIDs are redacted in the output (privacy: the real networks around the machine).
Read-only: every command this script runs is a query or nmcli --offline.
"""
import hashlib
import json
import re
import shlex
import subprocess
import sys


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


def main():
    log = open(sys.argv[1], errors="replace").read().splitlines()
    secret = sys.argv[2] if len(sys.argv) > 2 else None
    lines = [l.split("topshelf panel would run: ", 1)[1] for l in log if "topshelf panel would run: " in l]
    if not lines:
        print("FAIL no logged actions (did the press-all run?)")
        return 1
    pcmds, sinks, sources, inputs = pactl_state()
    names, uuids, ssids = nm_state()
    ncmds = noctalia_cmds()
    fake_uuid = re.compile(r"^0{8}-0{4}-4000-8000-0{11}[01]$")
    ok = bad = 0
    seen = set()
    for raw in lines:
        if raw in seen:
            continue
        seen.add(raw)
        if secret and secret in raw:
            print("FAIL the test password appears in an argv")
            bad += 1
            continue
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
                if "passwd-file" in rest:
                    pf = rest[rest.index("passwd-file") + 1]
                    verdict &= bool(re.match(r"^/run/user/\d+/topshelf-wifi-[\d-]+\.secret$", pf))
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
        elif a[:2] == ["noctalia", "msg"]:
            cmd, args = a[2], a[3:]
            if cmd not in ncmds:
                verdict, why = False, f"noctalia msg has no '{cmd}'"
            else:
                req, opt, var = ncmds[cmd]
                verdict = len(args) >= req and (var or len(args) <= req + opt)
                why = "" if verdict else f"argument count {len(args)} vs usage {req}+{opt}"
        elif a[0] in ("playerctl", "sh"):
            verdict = run(["sh", "-c", f"command -v {a[0]}"]).returncode == 0
            shown = a[0] + " ..."
        else:
            verdict, why = False, "unknown tool"
        print(("ok   " if verdict else "FAIL ") + shown + (f"  [{why}]" if why and not verdict else ""))
        ok += verdict
        bad += not verdict
    print(f"\nactions: {ok} valid, {bad} invalid ({len(lines)} logged, {len(seen)} distinct)")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
