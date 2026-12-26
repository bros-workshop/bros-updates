"""Mixer tests: read the private graph, never listen. Run:
  tools/testguard run bash mixer/test/graph.sh python3 -IB mixer/test/t_mixer.py [scenario numbers...]
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import graph  # noqa: E402

MIXER = [sys.executable, "-IB", str(REPO / "mixer/mixer.py")]
HOME = Path(os.environ["HOME"])
WP_STATE = Path(os.environ["XDG_STATE_HOME"]) / "wireplumber/stream-properties"
MIX_STATE = Path(os.environ["HYPRBRO_STATE"]) / "mixer"
STUB_LOG = Path(os.environ["MIXER_STUB_LOG"])
FAILS = []
G = None
PLAYERS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  [{detail}]"), flush=True)
    if not cond:
        FAILS.append(name)
    return bool(cond)


def mx(*args, env=None):
    e = dict(os.environ)
    e.update(env or {})
    p = subprocess.run(MIXER + list(args), capture_output=True, text=True, timeout=60, env=e)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def state(env=None):
    rc, out, err = mx("state", "--json", env=env)
    assert rc == 0, (rc, out, err)
    return json.loads(out)


def app_of(st, name):
    return next((a for a in st["apps"] if a["app"] == name), None)


def dev_of(st, label):
    return next((d for d in st["devices"] if d["label"] == label), None)


def play(app, media="tone", **kw):
    p = graph.Player(app, media, **kw)
    PLAYERS.append(p)
    return p


def wait_app(name, running=True, n=1, timeout=8):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        a = app_of(state(), name)
        if running and a and a["running"] and len(a["streams"]) >= n and all(s["effective"] for s in a["streams"]):
            return a
        if not running and (not a or not a["running"]):
            return a
        time.sleep(0.15)
    return app_of(state(), name)


def stub_calls():
    return STUB_LOG.read_text().splitlines() if STUB_LOG.exists() else []


def fresh():
    """New graph, empty memory, empty mixer state, empty stub log (exact paths only)."""
    global G
    for p in PLAYERS:
        p.stop()
    PLAYERS.clear()
    if G:
        G.stop()
    for f in (WP_STATE, MIX_STATE / "overrides.json", MIX_STATE / "mixer.log", STUB_LOG):
        if f.exists():
            f.unlink()
    G = graph.Graph()
    G.start()


def env_now(t):
    return {"MIXER_NOW": str(int(t))}


# ---------------------------------------------------------------- scenarios

def t01_state():
    fresh()
    st = state()
    check("1 title comes from component.json", st["title"] == json.loads((REPO / "mixer/component.json").read_text())["title"])
    types = {d["label"]: d["type"] for d in st["devices"]}
    check("1 types: speakers/headset/unknown/microphone",
          types == {"Laptop Speakers": "speakers", "Arctis Headset": "headset", "Mystery Box": "unknown", "USB Mic": "microphone"}, types)
    kinds = {d["label"]: d["kind"] for d in st["devices"]}
    check("1 kinds", kinds["USB Mic"] == "input" and kinds["Laptop Speakers"] == "output", kinds)
    for k in ("output", "input"):
        d = st["default"][k]
        check(f"1 default {k} chosen==effective and exists", d["chosen"] == d["effective"] and d["chosen_exists"], d)
    check("1 default output is the speakers", st["default"]["output"]["effective"] == "mixer-speakers")
    check("1 device volume is a percent", dev_of(st, "Laptop Speakers")["volume"] == 100 and dev_of(st, "Laptop Speakers")["mute"] is False)
    check("1 unit fixture: route type beats form factor", unit_route_fixture())


def unit_route_fixture():
    """Tier 1 (active Route) cannot be built from null sinks, so feed the reader a hand-made dump."""
    sys.path.insert(0, str(REPO / "mixer"))
    import importlib
    mixer = importlib.import_module("mixer")
    objs = [
        {"id": 5, "type": "PipeWire:Interface:Device", "info": {"props": {}, "params": {"Route": [
            {"index": 3, "direction": "Output", "name": "analog-output-headphones", "device": 2,
             "info": [{"port.type": "headphones"}]}]}}},
        {"id": 9, "type": "PipeWire:Interface:Node", "info": {"props": {
            "node.name": "x", "media.class": "Audio/Sink", "device.id": 5, "card.profile.device": 2,
            "device.form-factor": "speaker", "device.icon-name": "audio-speakers"}, "params": {}}},
    ]
    g = mixer.Graph(objs)
    ok = mixer.device_type(g, g.nodes[9], "output") == "headphones"
    del g.devices[5]
    g2 = mixer.Graph(objs[1:])
    return ok and mixer.device_type(g2, g2.nodes[9], "output") == "speakers" and mixer.classify("bluetooth", "output") is None


def t02_move():
    fresh()
    play("Discord", "voice")
    play("Firefox", "video")
    wait_app("Discord"); wait_app("Firefox")
    before = state()
    rc, out, err = mx("move", "discord", "my headset")
    check("2 move succeeds", rc == 0, (rc, out, err))
    check("2 move says it sticks", "now plays on Arctis Headset" in out and "keep using it next time" in out and "default are unchanged" in out, out)
    st = state()
    d = app_of(st, "Discord")
    check("2 Discord chosen+effective = headset", d["chosen"] == "mixer-headset" and d["effective"] == "mixer-headset", d)
    f = app_of(st, "Firefox")
    check("2 Firefox unchanged (follows default)", f["chosen"] is None and f["effective"] == "mixer-speakers", f)
    check("2 default unchanged", st["default"] == before["default"])
    check("2 remembered route reported", d["remembered"] and d["remembered"]["route"] == "mixer-headset", d["remembered"])


def t03_remembered():
    fresh()
    p = play("Discord", "voice"); wait_app("Discord")
    mx("move", "discord", "headset")
    p.stop(); PLAYERS.remove(p)
    a = wait_app("Discord", running=False)
    check("3 silent app is listed with its memory", a is not None and a["running"] is False and a["remembered"]["route"] == "mixer-headset", a)
    rc, out, _ = mx("route", "discord")
    check("3 route reports the remembered device", rc == 0 and "next sound will go to Arctis Headset" in out, out)
    play("Discord", "voice again")
    a = wait_app("Discord")
    check("3 new stream lands on the headset", a["effective"] == "mixer-headset" and a["chosen"] == "mixer-headset", a)
    rc, out, _ = mx("route", "discord", "--json")
    j = json.loads(out)
    check("3 route json has chosen/effective/remembered", j["chosen"] == "mixer-headset" and j["effective"] == "mixer-headset"
          and j["remembered"]["route"] == "mixer-headset", j)
    # moving a silent app: no stream running
    p = PLAYERS.pop(); p.stop()
    wait_app("Discord", running=False)
    rc, out, err = mx("move", "discord", "laptop speakers")
    check("3 move with no stream still works and says so", rc == 0 and "isn't playing right now" in out and "Laptop Speakers" in out, (out, err))
    play("Discord", "third")
    a = wait_app("Discord")
    check("3 next stream follows the silent move", a["effective"] == "mixer-speakers" and a["chosen"] == "mixer-speakers", a)


def t04_default():
    fresh()
    play("Discord", "voice"); wait_app("Discord")
    mx("move", "discord", "headset")
    rc, out, err = mx("move", "discord", "default")
    check("4 move default succeeds", rc == 0 and "follows the default output again (Laptop Speakers)" in out, (out, err))
    a = wait_app("Discord")
    check("4 follows the default, chosen cleared", a["chosen"] is None and a["effective"] == "mixer-speakers", a)
    check("4 remembered cleared", not a["remembered"] or a["remembered"]["route"] is None, a["remembered"])
    for p in PLAYERS:
        p.stop()
    PLAYERS.clear()
    wait_app("Discord", running=False)
    play("Discord", "again")
    a = wait_app("Discord")
    check("4 new stream follows the default", a["chosen"] is None and a["effective"] == "mixer-speakers", a)


def t05_gone():
    fresh()
    play("Discord", "voice"); wait_app("Discord")
    mx("move", "discord", "headset")
    hid = dev_of(state(), "Arctis Headset")["id"]
    graph.run(["pw-cli", "destroy", str(hid)])
    end = time.monotonic() + 8
    a = None
    while time.monotonic() < end:
        st = state()
        a = app_of(st, "Discord")
        if a["chosen_missing"] and a["effective"] == "mixer-speakers":
            break
        time.sleep(0.2)
    check("5 device vanished", dev_of(st, "Arctis Headset") is None)
    check("5 falls back to the default speakers", a["effective"] == "mixer-speakers", a)
    check("5 chosen_missing with the headset's name", a["chosen_missing"] and a["chosen"] == "mixer-headset", a)
    rc, out, _ = mx("route", "discord")
    check("5 route explains it", "not connected" in out and "Laptop Speakers" in out, out)
    rc, out, err = mx("move", "discord", "default")
    check("5 move default clears a stale pin", rc == 0, (out, err))
    st = state(); a = app_of(st, "Discord")
    check("5 stale memory gone", a["chosen"] is None and not a["chosen_missing"] and not (a["remembered"] or {}).get("route"), a)


def t06_levels():
    fresh()
    play("Discord", "voice"); play("Firefox", "video"); wait_app("Discord"); wait_app("Firefox")
    rc, out, err = mx("app-volume", "firefox", "40")
    st = state()
    check("6 app volume changes only that app", rc == 0 and app_of(st, "Firefox")["level"] == 40 and app_of(st, "Discord")["level"] == 100, (out, err))
    rc, out, err = mx("app-mute", "discord", "on")
    st = state()
    check("6 app mute changes only that app", app_of(st, "Discord")["mute"] and not app_of(st, "Firefox")["mute"], (out, err))
    mx("app-mute", "discord", "toggle")
    check("6 app mute toggle", not app_of(state(), "Discord")["mute"])
    rc, out, err = mx("volume", "headset", "70")
    st = state()
    check("6 device volume", rc == 0 and dev_of(st, "Arctis Headset")["volume"] == 70 and dev_of(st, "Laptop Speakers")["volume"] == 100, (out, err))
    mx("mute", "headset", "on")
    check("6 device mute", dev_of(state(), "Arctis Headset")["mute"])
    mx("mute", "headset", "off")
    rc, out, err = mx("default", "output", "headset")
    d = state()["default"]["output"]
    check("6 default set and read back", rc == 0 and d["chosen"] == "mixer-headset" and d["effective"] == "mixer-headset", (d, out, err))
    check("6 follows-default apps move with it", wait_app("Firefox")["effective"] == "mixer-headset")
    mx("default", "output", "laptop speakers")
    rc, out, err = mx("mute", "microphone", "on")
    st = state()
    check("6 mic mute", rc == 0 and dev_of(st, "USB Mic")["mute"] and not dev_of(st, "Laptop Speakers")["mute"], (out, err))
    rc, out, err = mx("mute", "microphone", "off")
    check("6 mic unmute", rc == 0 and not dev_of(state(), "USB Mic")["mute"])
    rc, out, err = mx("default", "input", "usb mic")
    check("6 default input read back", rc == 0 and state()["default"]["input"]["effective"] == "mixer-usbmic", (out, err))


def t07_ambiguity():
    fresh()
    play("Discord", "voice"); play("Disco Tunes", "music"); wait_app("Discord"); wait_app("Disco Tunes")
    rc, out, err = mx("move", "disco", "headset")
    check("7 ambiguous app: exit 2 with a listing", rc == 2 and "more than one app" in err and "Discord" in err and "Disco Tunes" in err, (rc, err))
    rc, out, err = mx("move", "nothingness", "headset")
    check("7 unknown app: exit 2, lists what exists", rc == 2 and "Apps the mixer knows" in err and "Discord" in err, (rc, err))
    rc, out, err = mx("move", "discord", "banana")
    check("7 unknown device: exit 2, lists devices", rc == 2 and "Laptop Speakers" in err and "Arctis Headset" in err, (rc, err))
    rc, out, err = mx("move", "discord", "box")
    check("7 substring finds the unique device", rc == 0 and "Mystery Box" in out, (rc, out, err))
    rc, out, err = mx("app-volume", "discord", "300")
    check("7 level over 150 refused", rc == 2 and "150" in err, (rc, err))
    check("7 no change after the refusals", state()["default"]["output"]["effective"] == "mixer-speakers")


def stream_levels(name):
    a = app_of(state(), name)
    return sorted(s["level"] for s in a["streams"]) if a else []


def t14_apps():
    fresh()
    play("Firefox", "video"); play("Game", "loop"); wait_app("Firefox"); wait_app("Game")
    mx("app-volume", "firefox", "80"); mx("app-volume", "game", "50")
    st = state()
    check("14 apps listed first-class with levels", app_of(st, "Firefox")["level"] == 80 and app_of(st, "Game")["level"] == 50, st["apps"])
    f = app_of(st, "Firefox")
    check("14 app fields: icon hint, mute, where, streams, remembered",
          f["icon"] and f["mute"] is False and f["effective"] == "mixer-speakers" and f["streams"][0]["media"] == "video"
          and f["remembered"]["level"] == 80 and f["running"] is True, f)
    mx("volume", "default", "30")
    st = state()
    check("14 app levels independent of the master volume", app_of(st, "Firefox")["level"] == 80 and app_of(st, "Game")["level"] == 50
          and dev_of(st, "Laptop Speakers")["volume"] == 30, st["apps"])
    play("Zed", "third"); wait_app("Zed")
    st = state()
    check("14 a third app starting changes nobody's level", app_of(st, "Firefox")["level"] == 80 and app_of(st, "Game")["level"] == 50
          and app_of(st, "Zed")["level"] == 100, [(a["app"], a["level"]) for a in st["apps"]])
    old = PLAYERS.pop(0); old.stop()
    wait_app("Firefox", running=False)
    play("Firefox", "restarted"); a = wait_app("Firefox")
    check("14 level survives the app restarting", a["level"] == 80, a)
    # one app, two streams
    play("Steam", "one"); play("Steam", "two"); wait_app("Steam", n=2)
    st = state()
    check("14 two streams, one app entry", len([a for a in st["apps"] if a["app"] == "Steam"]) == 1 and len(app_of(st, "Steam")["streams"]) == 2)
    rc, out, err = mx("app-volume", "steam", "65")
    check("14 app-volume sets both streams", rc == 0 and stream_levels("Steam") == [65, 65], (out, err, stream_levels("Steam")))
    sid = app_of(state(), "Steam")["streams"][0]["id"]
    graph.run(["pw-cli", "set-param", str(sid), "Props", "{ channelVolumes: [ 0.027, 0.027 ] }"])
    time.sleep(0.5)
    a = app_of(state(), "Steam")
    check("14 differing streams: app level is the max, streams listed", a["level"] == 65 and a["mixed"] and sorted(s["level"] for s in a["streams"]) == [30, 65], a)
    rc, out, _ = mx("level", "steam")
    check("14 level sentence mentions differing sounds", "different levels" in out, out)


def t15_silent():
    fresh()
    p = play("Game", "loop"); wait_app("Game")
    mx("app-volume", "game", "30")
    wait_for_memory("Game", 30)
    p.stop(); PLAYERS.remove(p)
    a = wait_app("Game", running=False)
    check("15 silent app listed with remembered level", a and a["running"] is False and a["remembered"]["level"] == 30 and a["level"] == 30, a)
    rc, out, err = mx("app-volume", "game", "60")
    check("15 silent level change says when it applies", rc == 0 and "applies the next time Game plays" in out, (out, err))
    a = app_of(state(), "Game")
    check("15 remembered level updated, still silent", a["running"] is False and a["remembered"]["level"] == 60, a)
    check("15 no ghost stream left behind", not any(o["type"].endswith("Node") and o["info"]["props"].get("mixer.ghost") for o in graph.dump()))
    play("Game", "again"); a = wait_app("Game")
    check("15 the next stream really starts at 60", a["level"] == 60, a)
    PLAYERS.pop().stop(); wait_app("Game", running=False)
    rc, out, err = mx("app-mute", "game", "on")
    check("15 silent mute says when it applies", rc == 0 and "applies the next time" in out, (out, err))
    play("Game", "muted"); a = wait_app("Game")
    check("15 the next stream really starts muted", a["mute"] is True, a)
    rc, out, err = mx("app-volume", "nonesuch", "50")
    check("15 an app never heard is refused honestly", rc == 2 and "isn't" not in err[:0] and "Nonesuch".lower() in err.lower(), (rc, err))
    rc, out, err = mx("app-volume", "game", "up")
    check("15 relative change on a running app", rc == 0, (out, err))


def wait_for_memory(app, level, timeout=8):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        a = app_of(state(), app)
        if a and a["remembered"] and a["remembered"]["level"] == level:
            return True
        time.sleep(0.2)
    return False


def t16_relative():
    fresh()
    play("Firefox", "video"); wait_app("Firefox")

    def lv():
        return app_of(state(), "Firefox")["level"]
    mx("app-volume", "firefox", "down")
    check("16 default step is 10 down", lv() == 90, lv())
    mx("app-volume", "firefox", "down", "25")
    check("16 explicit step down", lv() == 65, lv())
    mx("app-volume", "firefox", "up")
    check("16 up by 10", lv() == 75, lv())
    mx("app-volume", "firefox", "95")
    mx("app-volume", "firefox", "up")
    check("16 a step up stops at 100", lv() == 100, lv())
    mx("app-volume", "firefox", "up")
    check("16 and does not cross 100 from 100", lv() == 100, lv())
    mx("app-volume", "firefox", "120")
    mx("app-volume", "firefox", "up")
    check("16 above 100 a step may continue", lv() == 130, lv())
    mx("app-volume", "firefox", "up", "40")
    check("16 clamped at 150", lv() == 150, lv())
    mx("app-volume", "firefox", "5")
    mx("app-volume", "firefox", "down")
    check("16 clamped at 0", lv() == 0, lv())
    mx("volume", "speakers", "down")
    check("16 device volume steps by 10 too", dev_of(state(), "Laptop Speakers")["volume"] == 90)
    mx("volume", "speakers", "up", "30")
    check("16 device step up stops at 100", dev_of(state(), "Laptop Speakers")["volume"] == 100)
    mx("volume", "default", "to", "50", "percent")
    check("16 natural words: to 50 percent", dev_of(state(), "Laptop Speakers")["volume"] == 50)


def t17_above_100():
    fresh()
    play("Firefox", "video"); wait_app("Firefox")
    rc, out, err = mx("app-volume", "firefox", "150")
    a = app_of(state(), "Firefox")
    check("17 150% accepted and reported as 150", rc == 0 and a["level"] == 150 and "150%" in out, (out, err, a["level"]))
    check("17 above 100 is called what it is", "above 100%" in out and "full" not in out.lower() and "distorted" in out, out)
    rc, out, _ = mx("level", "firefox")
    check("17 level sentence carries the true number", "150%" in out and "full" not in out.lower() and "distorted" in out, out)
    rc, out, err = mx("volume", "speakers", "130")
    check("17 device above 100 accepted", rc == 0 and dev_of(state(), "Laptop Speakers")["volume"] == 130, (out, err))
    rc, out, err = mx("app-volume", "firefox", "151")
    check("17 151 refused", rc == 2, (rc, err))


def t18_level_sentence():
    fresh()
    play("Firefox", "video"); wait_app("Firefox")
    mx("app-volume", "firefox", "80")
    rc, out, err = mx("level", "firefox")
    check("18 level APP sentence", out == "Firefox is at 80% (playing on Laptop Speakers).", out)
    mx("app-mute", "firefox", "on")
    rc, out, _ = mx("level", "firefox")
    check("18 muted level sentence", out == "Firefox is at 80% and muted (playing on Laptop Speakers).", out)
    PLAYERS.pop().stop(); wait_app("Firefox", running=False)
    rc, out, _ = mx("level", "firefox")
    check("18 silent level sentence", out.startswith("Firefox isn't playing right now.") and "80%" in out, out)


def t19_recording():
    fresh()
    play("Discord", "voice"); play("Discord", "mic", record=True); wait_app("Discord")
    time.sleep(0.5)
    st = state(); d = app_of(st, "Discord")
    check("19 one app entry with a recording side", len([a for a in st["apps"] if a["app"] == "Discord"]) == 1 and d.get("recording")
          and d["recording"]["effective"] == "mixer-usbmic", d)
    rc, out, err = mx("app-volume", "discord", "40", "--recording")
    d = app_of(state(), "Discord")
    check("19 recording level changes only the recording side", rc == 0 and d["recording"]["level"] == 40 and d["level"] == 100, (out, err, d))
    rc, out, err = mx("move", "discord", "usb mic", "--recording")
    check("19 recording move to the one microphone", rc == 0 and "records from USB Mic" in out, (out, err))
    rc, out, err = mx("move", "discord", "laptop speakers", "--recording")
    check("19 a speaker is not a microphone", rc == 2, (rc, err))


T0 = 1_800_000_000  # a fixed "now" for the override clock


def overrides_file():
    f = MIX_STATE / "overrides.json"
    return json.loads(f.read_text()) if f.exists() else []


def utc_text(epoch):
    return time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(epoch))


def start_override(app="discord", device="headset", length=("an", "hour"), now=T0, recording=False):
    args = ["move", app, device, "for", *length] + (["--recording"] if recording else [])
    return mx(*args, env=env_now(now))


def t08_override():
    fresh()
    sys.path.insert(0, str(REPO / "mixer"))
    import importlib
    mixer = importlib.import_module("mixer")
    spoken = {("90", "minutes"): 5400, ("an", "hour"): 3600, ("2h",): 7200, ("30m",): 1800, ("half", "an", "hour"): 1800,
              ("an", "hour", "and", "a", "half"): 5400, ("1", "hour", "30", "minutes"): 5400, ("two", "hours"): 7200}
    got = {k: mixer.parse_duration(list(k)) for k in spoken}
    check("8 durations: 90 minutes / an hour / 2h / 30m / half an hour / an hour and a half / two hours", got == spoken, got)
    play("Discord", "voice"); wait_app("Discord")
    rc, out, err = start_override()
    check("8 start succeeds", rc == 0, (out, err))
    check("8 start says when and how it ends", "plays on Arctis Headset until" in out and "then goes back to the default (Laptop Speakers)" in out
          and "put my sound back" in out, out)
    recs = overrides_file()
    check("8 one record with before, deadline, unit", len(recs) == 1 and recs[0]["deadline"] == T0 + 3600 and recs[0]["unit"] == "bros-mixer-" + recs[0]["id"]
          and recs[0]["before"]["remembered"] is None and recs[0]["device"] == "mixer-headset", recs)
    rid = recs[0]["id"]
    calls = stub_calls()
    run_calls = [c for c in calls if "--on-calendar" in c]
    check("8 exactly one timer armed", len(run_calls) == 1, calls)
    c = run_calls[0] if run_calls else ""
    check("8 timer argv: user unit, UTC calendar, accuracy, no persistence, collect",
          "--user" in c and f"--unit=bros-mixer-{rid}" in c and f"--on-calendar={utc_text(T0 + 3600)}" in c
          and "AccuracySec=1s" in c and "Persistent=false" in c and "--collect" in c, c)
    check("8 timer runs bro mixer expire ID", c.endswith(f"/bin/bro mixer expire {rid}") and c.split(" -- ")[-1].startswith(str(REPO)), c)
    a = wait_app("Discord")
    check("8 Discord is on the headset meanwhile", a["effective"] == "mixer-headset", a)
    rc, out, _ = mx("overrides", "--json", env=env_now(T0 + 10))
    check("8 overrides lists it", rc == 0 and json.loads(out)["overrides"][0]["id"] == rid)
    rc, out, err = mx("expire", rid, env=env_now(T0 + 3600 + 3))
    check("8 expire succeeds and says so", rc == 0 and "is back on the default (Laptop Speakers)" in out, (out, err))
    a = wait_app("Discord")
    check("8 Discord reverted: follows default, memory cleared", a["chosen"] is None and a["effective"] == "mixer-speakers"
          and not (a["remembered"] or {}).get("route"), a)
    check("8 record gone", overrides_file() == [] and not (MIX_STATE / "overrides.json").exists())
    check("8 timer unit stopped", any(c.strip() == f"--user stop bros-mixer-{rid}.timer" for c in stub_calls()), stub_calls())
    check("8 log line written", (MIX_STATE / "mixer.log").exists() and rid in (MIX_STATE / "mixer.log").read_text())
    rc, out, _ = mx("expire", rid)
    check("8 expire of a missing record is a quiet no-op", rc == 0)
    # Ending a move is final even if the device disappears, then returns with
    # a new node ID and an already queued timer fires after the session restart.
    assert start_override()[0] == 0
    ended = overrides_file()[0]["id"]
    rc, out, err = mx("back", ended, env=env_now(T0 + 20))
    check("8 End now clears the timer", rc == 0 and not overrides_file(), (out, err))
    graph.run(["pw-cli", "destroy", str(dev_of(state(), "Arctis Headset")["id"])])
    for player in PLAYERS:
        player.stop()
    PLAYERS.clear()
    G.restart()
    play("Discord", "after return")
    a = wait_app("Discord")
    check("8 returned headset does not reclaim an ended move",
          dev_of(state(), "Arctis Headset") and a["chosen"] is None and a["effective"] == "mixer-speakers"
          and not (a["remembered"] or {}).get("route") and not overrides_file(), a)
    rc, out, err = mx("expire", ended, env=env_now(T0 + 3601))
    a = wait_app("Discord")
    check("8 late timer leaves the restored default alone",
          rc == 0 and a["chosen"] is None and a["effective"] == "mixer-speakers" and not overrides_file(), (out, err, a))
    # back, and "replace keeps the original before"
    mx("move", "discord", "mystery")
    start_override(device="headset", now=T0)
    start_override(device="laptop speakers", length=("2h",), now=T0 + 60)
    recs = overrides_file()
    check("8 a second override for the same app replaces the first", len(recs) == 1 and recs[0]["device"] == "mixer-speakers"
          and recs[0]["before"]["remembered"] == "mixer-mystery", recs)
    check("8 the replaced timer was stopped", any("stop bros-mixer-" in c for c in stub_calls()))
    rc, out, err = mx("back", env=env_now(T0 + 120))
    a = wait_app("Discord")
    check("8 back returns to where the person started", rc == 0 and a["chosen"] == "mixer-mystery" and a["effective"] == "mixer-mystery", (out, a))
    rc, out, _ = mx("back")
    check("8 back with nothing to end says so", rc == 0 and "Nothing is moved" in out, out)
    rc, out, err = mx("move", "discord", "default", "for", "an", "hour")
    check("8 a timed move to default is refused", rc == 2, (rc, err))
    rc, out, err = mx("move", "discord", "headset", "for", "a", "while")
    check("8 an unreadable duration is refused", rc == 2 and "how long" in err, (rc, err))


def t09_superseded():
    fresh()
    play("Discord", "voice"); wait_app("Discord")
    start_override()
    rid = overrides_file()[0]["id"]
    before_calls = len(stub_calls())
    rc, out, err = mx("move", "discord", "laptop speakers")
    check("9 verified manual move retires the override", rc == 0 and overrides_file() == [], (out, err))
    check("9 timer stop called at the manual move", any(c.strip() == f"--user stop bros-mixer-{rid}.timer" for c in stub_calls()[before_calls:]), stub_calls())
    rc, out, _ = mx("expire", rid, env=env_now(T0 + 4000))
    a = wait_app("Discord")
    check("9 late expire does nothing to routing", rc == 0 and a["chosen"] == "mixer-speakers" and a["effective"] == "mixer-speakers", a)
    # another tool changes the route behind our back
    fresh()
    play("Discord", "voice"); wait_app("Discord")
    start_override()
    rid = overrides_file()[0]["id"]
    st = state()
    sid = app_of(st, "Discord")["streams"][0]["id"]
    mystery = dev_of(st, "Mystery Box")["serial"]
    graph.run(["pw-metadata", "-n", "default", str(sid), "target.object", str(mystery), "Spa:Id"])
    time.sleep(1.5)
    rc, out, err = mx("expire", rid, env=env_now(T0 + 3700))
    a = wait_app("Discord")
    check("9 superseded: said so, routing untouched", rc == 0 and "moved by hand" in out and a["effective"] == "mixer-mystery", (out, a))
    check("9 superseded: record gone, timer stopped", overrides_file() == [] and any(f"stop bros-mixer-{rid}.timer" in c for c in stub_calls()))
    check("9 log says superseded", "superseded" in (MIX_STATE / "mixer.log").read_text())


def t10_suspend():
    fresh()
    play("Discord", "voice"); wait_app("Discord")
    start_override()
    rid = overrides_file()[0]["id"]
    rc, out, err = mx("expire", rid, env=env_now(T0 + 3600 + 3600))   # the machine slept through the deadline
    a = wait_app("Discord")
    check("10 a firing an hour late still reverts", rc == 0 and a["chosen"] is None and a["effective"] == "mixer-speakers", (out, err, a))
    check("10 timer is realtime (OnCalendar, not monotonic)", any("--on-calendar=" in c and "--on-active" not in c and "--on-boot" not in c for c in stub_calls()))


def t11_restart():
    fresh()
    play("Discord", "voice"); wait_app("Discord")
    start_override()
    rec = overrides_file()[0]
    rid = rec["id"]
    wait_for_memory_route("Discord", "mixer-headset")
    for p in PLAYERS:
        p.stop()
    PLAYERS.clear()
    G.restart()
    check("11 graph restarted", dev_of(state(), "Arctis Headset") is not None)
    a = app_of(state(), "Discord")
    check("11 the remembered route survives the restart", a and a["remembered"]["route"] == "mixer-headset" and not a["running"], a)
    armed = len([c for c in stub_calls() if "--on-calendar" in c])
    rc, out, err = mx("reconcile", env=env_now(T0 + 600))
    calls = [c for c in stub_calls() if "--on-calendar" in c]
    check("11 before the deadline: timer re-armed", rc == 0 and len(calls) == armed + 1 and f"--unit=bros-mixer-{rid}" in calls[-1]
          and f"--on-calendar={utc_text(rec['deadline'])}" in calls[-1], (out, err, calls))
    check("11 record kept", len(overrides_file()) == 1)
    play("Discord", "voice after restart")
    a = wait_app("Discord")
    check("11 a new stream lands on the headset", a["effective"] == "mixer-headset", a)
    rc, out, err = mx("reconcile", env=env_now(T0 + 7200))
    a = wait_app("Discord")
    check("11 past the deadline: reverted and verified", rc == 0 and a["chosen"] is None and a["effective"] == "mixer-speakers", (out, err, a))
    check("11 record gone", overrides_file() == [])
    # and an override that expired while the session was down, app silent: memory is put back for the next stream
    PLAYERS.pop().stop(); wait_app("Discord", running=False)
    start_override(now=T0 + 8000)
    PLAYERS.clear()
    rc, out, err = mx("reconcile", env=env_now(T0 + 8000 + 4000))
    a = app_of(state(), "Discord")
    check("11 silent app: overdue override still clears its memory", rc == 0 and not (a["remembered"] or {}).get("route") and overrides_file() == [], (out, err, a))


def wait_for_memory_route(app, route, timeout=8):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        a = app_of(state(), app)
        if a and (a["remembered"] or {}).get("route") == route:
            return True
        time.sleep(0.2)
    return False


def t12_reconcile_empty():
    fresh()
    t0 = time.monotonic()
    rc, out, err = mx("reconcile")
    took = time.monotonic() - t0
    check("12 reconcile with no file: exit 0, silent", rc == 0 and out == "" and err == "", (rc, out, err))
    check("12 spawns nothing", not stub_calls(), stub_calls())
    check("12 and is fast", took < 0.6, took)
    check("12 no state created", not (MIX_STATE / "overrides.json").exists())


def t20_timer_failure():
    fresh()
    bad = HOME / "bin" / "failing-systemd-run"
    bad.write_text("#!/bin/sh\necho 'no user manager' >&2\nexit 1\n")
    bad.chmod(0o755)
    play("Discord", "voice"); wait_app("Discord")
    rc, out, err = mx("move", "discord", "headset", "for", "an", "hour", env={"MIXER_SYSTEMD_RUN": str(bad), **env_now(T0)})
    a = wait_app("Discord")
    check("20 no timer, no move: the move is taken back", rc == 1 and "timer" in err and a["effective"] == "mixer-speakers"
          and a["chosen"] is None and overrides_file() == [], (rc, err, a))
    bad.unlink()


def interrupted_move(point, *args):
    """Inject a fault only in a throwaway CLI process. Real private graph and normal file writes."""
    code = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
import mixer
point = sys.argv[2]
save = mixer.save_overrides
apply = mixer.apply_route
writes = moves = 0

def write(records):
    global writes
    writes += 1
    if writes == 2:
        if point == "crash":
            os._exit(89)
        if point in ("save", "rollback"):
            raise OSError(28, "No space left on device")
    save(records)
    if writes == 1 and point == "journal":
        os._exit(88)
    if writes == 2 and point == "committed":
        os._exit(90)

def move(*args):
    global moves
    moves += 1
    if (point == "partial" and moves == 2) or (point == "rollback" and writes >= 2):
        raise mixer.MixerError("Route rejected")
    apply(*args)

mixer.apply_route = move
mixer.save_overrides = write
sys.exit(mixer.main(sys.argv[3:]))
"""
    p = subprocess.run([sys.executable, "-IB", "-c", code, str(REPO / "mixer"), point, *args],
                       capture_output=True, text=True, timeout=60, env={**os.environ, **env_now(T0 + 30)})
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def t21_replacement_failure():
    fresh()
    play("Discord", "voice")
    play("Discord", "alerts")
    wait_app("Discord", n=2)
    assert start_override()[0] == 0
    old = overrides_file()[0]
    manual = ("move", "discord", "mystery")
    replace = (*manual, "for", "2h")

    def unchanged():
        a = app_of(state(), "Discord")
        return (overrides_file() == [old] and a["remembered"]["route"] == old["device"] and len(a["streams"]) == 2
                and all(s["chosen"] == s["effective"] == old["device"] for s in a["streams"])
                and f"--user stop {old['unit']}.timer" not in stub_calls())

    rc, out, err = mx(*replace, env={**env_now(T0 + 30), "MIXER_SYSTEMD_RUN": "/usr/bin/false"})
    check("21 refused replacement timer keeps both streams, old timer and deadline", rc == 1 and unchanged(), err)
    for point, args in (("partial", replace), ("save", replace), ("save", manual)):
        rc, out, err = interrupted_move(point, *args)
        check(f"21 {point} failure during {'manual' if args == manual else 'timed'} move restores previous route",
              rc == 1 and unchanged(), (err, overrides_file()))
    for point, code in (("journal", 88), ("crash", 89), ("rollback", 1)):
        rc, out, err = interrupted_move(point, *replace)
        records = overrides_file()
        if err:
            print("REPLY", err)
        check(f"21 {point} leaves a recoverable record alongside the active one",
              rc == code and len(records) == 2 and records[0] == old and records[1]["status"] == "pending"
              and len(state()["overrides"]) == 1, (err, records))
        if point == "crash":
            check("21 interruption was after saved graph change", app_of(state(), "Discord")["remembered"]["route"] == "mixer-mystery")
        rc, out, err = mx("reconcile", env=env_now(T0 + 60))
        check(f"21 restart after {point} restores streams, original timer and deadline",
              rc == 0 and unchanged() and any(f"--unit={old['unit']}" in c and utc_text(old['deadline']) in c
                                              for c in stub_calls()[-2:]), err)
    rc, out, err = interrupted_move("crash", *replace)
    assert rc == 89
    rc, out, err = mx("reconcile", env=env_now(old["deadline"] + 1))
    a = app_of(state(), "Discord")
    check("21 interrupted replacement after old deadline returns to the original default",
          rc == 0 and not overrides_file() and all(s["chosen"] is None and s["effective"] == "mixer-speakers"
                                                    for s in a["streams"]), (err, a))


def t22_timer_races():
    fresh()
    play("Discord", "voice")
    play("Firefox", "video")
    wait_app("Discord")
    wait_app("Firefox")
    assert start_override()[0] == 0
    old = overrides_file()[0]
    active = HOME / "bin" / "active-timer"
    active.write_text("#!/bin/sh\necho active\n")
    active.chmod(0o755)
    rc, out, err = mx("reconcile", env={**env_now(T0 + 60), "MIXER_SYSTEMCTL": str(active), "MIXER_SYSTEMD_RUN": "/usr/bin/false"})
    check("22 a surviving timer needs no rearm", rc == 0 and overrides_file() == [old], (out, err))
    assert start_override("firefox")[0] == 0
    other = overrides_file()[1]
    rc, out, err = interrupted_move("committed", "move", "discord", "mystery", "for", "2h")
    check("22 crash after replacement commit keeps unrelated move", rc == 90 and other in overrides_file(), err)
    rc, out, err = mx("expire", old["id"], env=env_now(old["deadline"]))
    check("22 firing replaced timer cannot undo replacement", rc == 0 and app_of(state(), "Discord")["chosen"] == "mixer-mystery")
    rc, out, err = mx("reconcile", env={**env_now(old["deadline"]), "MIXER_SYSTEMD_RUN": "/usr/bin/false"})
    print("REPLY", err)
    check("22 failed rearm ends unprotected move and reports it", rc == 1 and "ended early" in err
          and not overrides_file() and all(app_of(state(), name)["chosen"] is None for name in ("Firefox", "Discord")), err)
    path = MIX_STATE / "overrides.json"
    path.write_text("[{")
    rc, out, err = start_override()
    print("REPLY", err)
    check("22 invalid recovery data is never overwritten", rc == 1 and path.read_text() == "[{" and "cannot read" in err, err)


def t23_recovery_restart():
    fresh()
    play("Hollow Signal")
    wait_app("Hollow Signal")
    rc, out, err = start_override("Hollow Signal")
    check("23 a spaced app name resolves to its own saved route", rc == 0 and len(state()["apps"]) == 1, (out, err))
    old = overrides_file()[0]
    rc, out, err = interrupted_move("crash", "move", "Hollow Signal", "mystery", "for", "2h")
    assert rc == 89
    # Model a login where the service is not ready yet, without touching any
    # daemon outside the graph or permitting a fallback to another socket.
    rc, out, err = mx("reconcile", env={**env_now(T0 + 60), "PIPEWIRE_REMOTE": "missing-private-graph"})
    check("23 audio down keeps both records and requests one login retry",
          rc == 1 and len(overrides_file()) == 2 and stub_calls()[-1].endswith("/bin/bro mixer reconcile"), (out, err))
    PLAYERS.pop().stop()
    G.restart()
    rc, out, err = mx("reconcile", env=env_now(T0 + 90))
    a = app_of(state(), "Hollow Signal")
    check("23 restart restores the silent app's saved route and old deadline",
          rc == 0 and overrides_file() == [old] and a and a["remembered"]["route"] == old["device"], (out, err, a))
    play("Hollow Signal")
    a = wait_app("Hollow Signal")
    check("23 new stream inherits the recovered route", a["effective"] == old["device"], a)
    rc, out, err = interrupted_move("journal", "back", old["id"])
    check("23 interrupted return stays marked", rc == 88 and overrides_file()[0]["status"] == "ending", err)
    rc, out, err = mx("reconcile", env=env_now(T0 + 100))
    a = app_of(state(), "Hollow Signal")
    check("23 restart completes early return without waiting for expiry",
          rc == 0 and not overrides_file() and a["chosen"] is None and a["effective"] == "mixer-speakers", (out, err, a))


    player = play("Browser", extra='application.id="test.browser"')
    wait_app("Browser")
    assert start_override("Browser")[0] == 0
    player.stop()
    wait_app("Browser", running=False)
    rc, out, err = mx("back")
    a = app_of(state(), "test.browser")
    check("23 an idle app with a different saved identifier also returns",
          rc == 0 and a and not a["remembered"].get("route") and not overrides_file(), (out, err, a))


def t13_timing():
    fresh()
    play("Discord", "voice"); play("Firefox", "video"); wait_app("Discord"); wait_app("Firefox")
    times = []
    for _ in range(10):
        t0 = time.monotonic()
        rc, out, err = mx("state", "--json")
        times.append(time.monotonic() - t0)
        assert rc == 0
    med = statistics.median(times)
    print(f"INFO state --json wall time: median {med * 1000:.0f} ms (min {min(times) * 1000:.0f}, max {max(times) * 1000:.0f}) over 10 runs", flush=True)
    check("13 state --json median under 400 ms", med < 0.4, med)


def t25_plain_sentences():
    """What a person reads with no microphone connected, and after naming a device that isn't there."""
    fresh()
    rc, out, err = mx("default", "output", "living room tv")
    check("25 a device that isn't there", rc == 2 and "I can't find an output device called" in out + err, (out, err))
    rc, out, _ = mx()
    check("25 the microphone in use is named", rc == 0 and "Default input: USB Mic" in out, out)
    mx("volume", "microphone", "50")
    rc, out, err = mx("volume", "microphone", "up")
    check("25 turn my mic up", rc == 0 and dev_of(state(), "USB Mic")["volume"] == 60, (out, err))
    rc, out, err = mx("default", "output", "headphones")
    check("25 switch to my headphones", rc == 0 and state()["default"]["output"]["effective"] == "mixer-headset", (out, err))
    graph.run(["pw-cli", "destroy", str(dev_of(state(), "USB Mic")["id"])])
    end = time.monotonic() + 8
    while time.monotonic() < end and dev_of(state(), "USB Mic"):
        time.sleep(0.2)
    rc, out, _ = mx()
    check("25 no microphone", rc == 0 and "No microphone connected." in out and "Default input" not in out, out)


def t26_engine_name():
    """Discord's calls reach the sound server as "WEBRTC VoiceEngine"."""
    fresh()
    entry = Path(os.environ["XDG_DATA_HOME"]) / "applications/discord.desktop"
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text("[Desktop Entry]\nType=Application\nName=Discord Chat\nExec=/usr/bin/discord %U\n")
    play("WEBRTC VoiceEngine", extra="application.process.binary='Discord'")
    a = wait_app("Discord Chat")
    check("26 a call has the program's name", a and a["binary"] == "Discord", [x["app"] for x in state()["apps"]])
    rc, out, err = mx("app-volume", "discord", "40")
    a = app_of(state(), "Discord Chat")
    check("26 its level", rc == 0 and out.startswith("Discord Chat is now at 40%") and a["level"] == 40, (out, err))
    check("26 the engine is not listed beside it", not app_of(state(), "WEBRTC VoiceEngine"), [x["app"] for x in state()["apps"]])
    play("WEBRTC VoiceEngine", extra="application.process.binary='otherchat'")
    check("26 a program without a launcher", wait_app("otherchat"), [x["app"] for x in state()["apps"]])


def t24_microphone():
    fresh()
    def command(*args):
        rc, out, err = mx("microphone", *args, "--json")
        assert rc == 0, (out, err)
        return json.loads(out)
    mic = command("off")
    check("24 microphones muted", mic["mute"] and all(d["mute"] for d in mic["inputs"]), mic)
    name = mic["current"]["name"]
    serial = str(mic["current"]["serial"])
    graph.run(["pactl", "set-source-mute", name, "0"])
    check("24 new default stays muted", command("sync", "--previous", "9999999")["mute"])
    graph.run(["pactl", "set-source-mute", name, "0"])
    check("24 mute key turns the same input on", not command("sync", "--previous", serial)["mute"])
    play("Voice Chat", record=True)
    wait_app("Voice Chat")
    check("24 identifies app", "Voice Chat" in command("sync")["apps"])
    command("off")
    check("24 explicit on", not command("on")["mute"])


SCENARIOS = {26: t26_engine_name, 24: t24_microphone, 25: t25_plain_sentences, 1: t01_state, 2: t02_move, 3: t03_remembered, 4: t04_default, 5: t05_gone, 6: t06_levels, 7: t07_ambiguity,
             13: t13_timing, 14: t14_apps, 15: t15_silent, 16: t16_relative, 17: t17_above_100, 18: t18_level_sentence,
             19: t19_recording, 8: t08_override, 9: t09_superseded, 10: t10_suspend, 11: t11_restart,
             12: t12_reconcile_empty, 20: t20_timer_failure, 21: t21_replacement_failure, 22: t22_timer_races,
             23: t23_recovery_restart}


def main():
    wanted = [int(a) for a in sys.argv[1:]] or sorted(SCENARIOS)
    try:
        for n in wanted:
            print(f"== scenario {n}", flush=True)
            try:
                SCENARIOS[n]()
            except Exception as err:  # a crash is a failure, with the reason
                import traceback
                traceback.print_exc()
                check(f"{n} ran to the end", False, repr(err))
    finally:
        for p in PLAYERS:
            p.stop()
        if G:
            G.close()
    print(("FAILED: " + ", ".join(FAILS)) if FAILS else "ALL PASSED", flush=True)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
