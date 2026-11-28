#!/usr/bin/env python3
"""Adopt an existing hand-built hyprland.lua without changing what it does.

    adopt.py scan HYPRLAND_LUA                 -> JSON: what was found (stdout)
    adopt.py rewrite HYPRLAND_LUA OUT          -> OUT = the file with the plugin blocks replaced by the loader
    adopt.py burn-fragment HYPRLAND_LUA OUT    -> OUT = the hypr-burn block, verbatim, as a fragment
    adopt.py pacer-fragment HYPRLAND_LUA OUT   -> OUT = the hypr-pacer block, verbatim, as a fragment
    adopt.py restore CURRENT ORIG OUT          -> OUT = CURRENT with the loader line replaced by ORIG's blocks

Recognized blocks (line based, comment lines directly above an anchor belong to its block):
  pacer: a line loading ".../hypr-pacer/loader.lua" + the following "if pacerOk then pacer.setup(...) end"
  burn:  'pcall(require, "config.hypr-burn")' + an optional tuning block right after it
         (comments, then 'if hl.get_config("plugin.burn....") ... end' up to the first column-0 "end")
Anything else that loads a plugin is reported as "unknown" and makes rewrite refuse (exit 3), so a file
we don't understand is never half-converted.
"""
import json
import re
import sys

LOADER_LINE = 'pcall(require, "hyprbro")'


def comments_above(lines, i):
    j = i
    while j > 0 and lines[j - 1].lstrip().startswith("--"):
        j -= 1
    return j


def scan(text):
    lines = text.split("\n")
    out = {"managed": any(LOADER_LINE in l or re.search(r'require\(\s*"hyprbro"\s*\)', l) for l in lines),
           "pacer": None, "burn": None, "unknown": []}
    for i, l in enumerate(lines):
        if "hypr-pacer/loader.lua" in l and "dofile" in l and not l.lstrip().startswith("--"):
            if i + 1 < len(lines) and re.match(r"^\s*if\s+pacerOk\s+then\s+pacer\.setup\(.*\)\s*end\s*$", lines[i + 1]):
                start, end = comments_above(lines, i), i + 1
                m = re.search(r"pacer\.setup\((.*)\)\s*end\s*$", lines[i + 1])
                out["pacer"] = {"start": start, "end": end, "setup_args": m.group(1).strip() if m else "{}",
                                "text": "\n".join(lines[start:end + 1])}
        if re.match(r'^\s*pcall\(require,\s*"config\.hypr-burn"\)\s*$', l):
            start, end = comments_above(lines, i), i
            k = i + 1
            while k < len(lines) and lines[k].lstrip().startswith("--"):
                k += 1
            if k < len(lines) and re.match(r'^if\s+hl\.get_config\("plugin\.burn\.', lines[k]):
                e = k
                while e < len(lines) and lines[e].rstrip() != "end":
                    e += 1
                if e < len(lines):
                    end = e
            out["burn"] = {"start": start, "end": end, "text": "\n".join(lines[start:end + 1])}
    taken = set()
    for b in ("pacer", "burn"):
        if out[b]:
            taken.update(range(out[b]["start"], out[b]["end"] + 1))
    for i, l in enumerate(lines):
        if i in taken or l.lstrip().startswith("--"):
            continue
        if re.search(r"hl\.plugin\.load|hyprpm|\.so[\"']", l):
            out["unknown"].append({"line": i + 1, "text": l.strip()})
    return out


def header(what):
    return ("-- Written by `bro install --adopt` (HyprBro core) from your hyprland.lua, verbatim: the %s block\n"
            "-- moved here so Bail (SUPER+CTRL+ALT+B) and the crash guard cover it. `bro uninstall` puts it back.\n" % what)


def main():
    cmd, path = sys.argv[1], sys.argv[2]
    with open(path) as f:
        text = f.read()
    s = scan(text)
    if cmd == "scan":
        print(json.dumps(s, indent=2))
        return 0
    out = sys.argv[3]
    if cmd in ("burn-fragment", "pacer-fragment"):
        b = s["burn" if cmd == "burn-fragment" else "pacer"]
        if not b:
            return 2
        with open(out, "w") as f:
            f.write(header("hypr-burn" if cmd == "burn-fragment" else "hypr-pacer") + b["text"] + "\n")
        return 0
    if cmd == "rewrite":
        if s["managed"]:
            with open(out, "w") as f:
                f.write(text)
            return 0
        if s["unknown"]:
            print("adopt: refusing to rewrite %s: it loads plugins in a way adopt.py doesn't know:" % path, file=sys.stderr)
            for u in s["unknown"]:
                print("  line %d: %s" % (u["line"], u["text"]), file=sys.stderr)
            return 3
        lines = text.split("\n")
        blocks = sorted([b for b in (s["pacer"], s["burn"]) if b], key=lambda b: b["start"])
        note = ["-- HyprBro (adopted): plugins now load as fragments from ~/.config/hypr/hyprbro/ through the",
                "-- HyprBro loader (panic key SUPER+CTRL+ALT+B, crash guard, local/ overlay). `bro uninstall` undoes this.",
                LOADER_LINE]
        new, i, placed = [], 0, False
        for b in blocks:
            new.extend(lines[i:b["start"]])
            if not placed:
                new.extend(note)
                placed = True
            i = b["end"] + 1
            while i < len(lines) and lines[i].strip() == "" and new and new[-1].strip() == "":
                i += 1
        new.extend(lines[i:])
        if not placed:
            while new and new[-1].strip() == "":
                new.pop()
            new.extend([""] + note + [""])
        result = "\n".join(new)
        if not result.endswith("\n"):
            result += "\n"
        with open(out, "w") as f:
            f.write(result)
        return 0
    if cmd == "restore":  # restore CURRENT ORIG OUT: put the original plugin blocks back, keep other edits
        with open(sys.argv[3]) as f:
            o = scan(f.read())
        out = sys.argv[4]
        blocks = "\n\n".join(b["text"] for b in sorted([b for b in (o["pacer"], o["burn"]) if b], key=lambda b: b["start"]))
        lines = text.split("\n")
        for i, l in enumerate(lines):
            if l.strip() == LOADER_LINE:
                j = i
                while j > 0 and lines[j - 1].startswith("-- HyprBro (adopted)") or (j > 0 and lines[j - 1].startswith("-- HyprBro loader (panic key")):
                    j -= 1
                lines[j:i + 1] = [blocks] if blocks else []
                with open(out, "w") as f:
                    f.write("\n".join(lines))
                return 0
        print("adopt: no HyprBro loader line found in " + path, file=sys.stderr)
        return 2
    print("adopt.py: unknown command " + cmd, file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main())
