#!/usr/bin/env python3
"""check_rig.py SPEC RIG: compare a rig.json against the spec's "expect" block. Prints failures, exit 1 on any."""
import json
import re
import sys

spec = json.load(open(sys.argv[1]))
rig = json.load(open(sys.argv[2]))


def get(obj, path):
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        if part.startswith("["):
            obj = obj[int(part[1:-1])]
        else:
            obj = obj[part]
    return obj


bad = 0
for key, want in spec.get("expect", {}).items():
    if key.startswith("@caveat"):
        cav = rig["gpu"]["caveats"]
        if not any(want in c for c in cav):
            print("  caveat missing: %r (have %r)" % (want, cav))
            bad += 1
        continue
    try:
        got = get(rig, key)
    except (KeyError, IndexError, TypeError) as e:
        print("  %s: missing (%s)" % (key, e))
        bad += 1
        continue
    if isinstance(want, float) or isinstance(got, float):
        ok = abs(float(got or 0) - float(want)) < 0.6
    else:
        ok = got == want
    if not ok:
        print("  %s: want %r, got %r" % (key, want, got))
        bad += 1
sys.exit(1 if bad else 0)
