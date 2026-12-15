"""Check the effects actually started by the nested plugin in both directions."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import re
import sys

data = sys.stdin.read()
for direction, pattern in (
    ("opening", r"\[hypr-drip\] ([\w-]+) for drip(\w+?)(\d+):"),
    ("closing", r"\[hypr-drip\] ([\w-]+) drip(\w+?)(\d+):"),
):
    recorded = {name: {} for name in ("Safe", "Mixed", "Only", "App")}
    for effect, name, number in re.findall(pattern, data):
        if name in recorded:
            recorded[name][int(number)] = effect
    stages = {name: [picks[n] for n in sorted(picks)] for name, picks in recorded.items()}
    open_fx = direction == "opening"
    safe = {"stardust", "liquid", "portal"} if open_fx else {"burn", "scatter"}
    mixed = {"glitch", "portal"} if open_fx else {"glitch-out", "burn"}
    glitch = "glitch" if open_fx else "glitch-out"
    app = {"liquid", "portal"} if open_fx else safe
    for name, picks in stages.items():
        print(f"{direction} {name}: {', '.join(picks)}")
    assert len(stages["Safe"]) == 4 and set(stages["Safe"]) <= safe
    assert set(stages["Mixed"]) == mixed and len(stages["Mixed"]) == 2
    assert stages["Only"] == [glitch, glitch]
    assert set(stages["App"]) == app and len(stages["App"]) == 2
    assert all(a != b for a, b in zip(stages["Safe"], stages["Safe"][1:]))
