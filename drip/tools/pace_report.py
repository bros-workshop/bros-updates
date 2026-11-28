#!/usr/bin/env python3
"""pace_report.py LOG MON [MON...] - frame pacing of drip effects, from a nested Hyprland log written with
HYPRDRIP_FRAME_LOG=1 (plugin/test/nested-test.sh pace).

Every frame logs `render.pre <mon> #n +<ms since the previous frame on any monitor> (open N, close M)`; the
round-2 pacer adds `pace <mon> step|early ... mode=<m>` per frame with effects shown and `pace <mon> wake` for
its timer. Absolute times are the summed intervals. A run = consecutive frames on MON while effects run
(open+close > 0), split at gaps > 0.3 s. Works for the round-1 build too (no pace lines: every frame steps).
Prints one line per run; with --json, a JSON list.
"""
import json
import re
import sys

RP = re.compile(r"render\.pre (\S+) #\d+ \+([\d.]+)ms \(open (\d+), close (\d+)\)")
PACE = re.compile(r"\] pace (\S+) (step|early|wake)\b(?:.*?mode=(\S+))?")


def runs_of(path, mons):
    t = 0.0
    runs = {m: [] for m in mons}
    with open(path, "rb") as f:
        for raw in f:
            line = raw.decode("utf-8", "replace")
            m = RP.search(line)
            if m:
                mon, dt, o, c = m.group(1), float(m.group(2)), int(m.group(3)), int(m.group(4))
                if dt < 1e6:  # the very first line has "+uptime"
                    t += dt / 1000.0
                if mon not in runs or o + c == 0:
                    continue
                lst = runs[mon]
                if not lst or t - lst[-1]["last"] > 0.3:
                    lst.append({"mon": mon, "first": t, "last": t, "frames": 0, "steps": 0, "early": 0, "wakes": 0, "modes": set(), "paced": False})
                r = lst[-1]
                r["last"] = t
                r["frames"] += 1
                continue
            m = PACE.search(line)
            if m and m.group(1) in runs and runs[m.group(1)]:
                r = runs[m.group(1)][-1]
                r["paced"] = True
                kind = m.group(2)
                if kind == "step":
                    r["steps"] += 1
                elif kind == "early":
                    r["early"] += 1
                else:
                    r["wakes"] += 1
                if m.group(3):
                    r["modes"].add(m.group(3))
    out = []
    for m in mons:
        for r in runs[m]:
            d = r["last"] - r["first"]
            if r["frames"] < 5 or d < 0.2:
                continue
            steps = r["steps"] if r["paced"] else r["frames"]
            out.append({"mon": m, "start": round(r["first"], 3), "seconds": round(d, 3), "frames": r["frames"], "fps": round((r["frames"] - 1) / d, 1),
                        "steps": steps, "steps_per_s": round((steps - 1) / d, 1) if steps > 1 else 0.0, "early": r["early"], "wakes": r["wakes"],
                        "modes": sorted(r["modes"]) if r["paced"] else ["round-1 (no pacer)"]})
    out.sort(key=lambda r: r["start"])
    return out


def main():
    args = [a for a in sys.argv[1:] if a != "--json"]
    if len(args) < 2:
        print(__doc__)
        sys.exit(2)
    res = runs_of(args[0], args[1:])
    if "--json" in sys.argv:
        print(json.dumps(res))
        return
    for r in res:
        print(f"{r['mon']:10} t={r['start']:8.2f}s {r['seconds']:5.2f}s  frames {r['frames']:4} ({r['fps']:6.1f}/s)  steps {r['steps']:4} ({r['steps_per_s']:6.1f}/s)"
              f"  early {r['early']:3}  wakes {r['wakes']:3}  mode {','.join(r['modes'])}")


if __name__ == "__main__":
    main()
