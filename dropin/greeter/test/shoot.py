#!/usr/bin/env python3
"""shoot.py THEME_DIR OUT_PREFIX WxH SCENARIO [ICON]: render the generated SDDM theme in the offscreen Qt
fixture (Fixture.qml) with dummy users/sessions and save timed PNG frames (OUT_PREFIX-<tag>.png). WxH is logical;
FIXTURE_SCALE=2 renders it on a 2x (HiDPI) screen. Prints the fixture's "fixture: fact" lines."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json, os, re, subprocess, sys, tempfile

here = os.path.dirname(os.path.abspath(__file__))
theme, prefix, size, scenario = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3], sys.argv[4])
icon = sys.argv[5] if len(sys.argv) > 5 else ""
props = []
for line in open(os.path.join(theme, "theme.conf")):
    m = re.match(r'^([A-Za-z_0-9]+)=(.*)$', line.strip())
    if m:
        v = m.group(2)
        v = v[1:-1] if len(v) >= 2 and v[0] == v[-1] == '"' else v
        if m.group(1) == "form_on_every_screen":
            v = "true"
        props.append("property string %s: %s" % (m.group(1), json.dumps(v)))
if scenario == "timeout":   # the no-answer watchdog, sooner than 12 s
    props.append('property string login_timeout_ms: "1500"')
src = open(os.path.join(here, "Fixture.qml")).read().replace("/*CONFIG*/", "; ".join(props))
with tempfile.TemporaryDirectory() as td:
    w = os.path.join(td, "wrapper.qml")
    open(w, "w").write(src)
    # offscreen platform + the RHI OpenGL backend (pbuffer, nothing shown on any screen): the default software
    # backend would drop MultiEffect (the avatar crop) and misrepresent what SDDM draws
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND=os.environ.get("FIXTURE_QT_BACKEND", "rhi"), QT_FORCE_STDERR_LOGGING="1",
               QSG_RHI_BACKEND=os.environ.get("FIXTURE_RHI", "opengl"), QT_SCALE_FACTOR=os.environ.get("FIXTURE_SCALE", "1"))
    r = subprocess.run(["qml6", w, "--", theme, prefix, size, scenario, icon], env=env, timeout=60,
                       capture_output=True, text=True)
    if r.returncode:
        sys.stderr.write(r.stdout + r.stderr)
        sys.exit(f"greeter fixture: qml6 exited with status {r.returncode} using {env['QSG_RHI_BACKEND']}")
    sys.stderr.write("".join(line + "\n" for line in r.stderr.splitlines()
                             if "fixture:" in line or "rror" in line or "Warn" in line))
