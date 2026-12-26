"""Who plays what, where: common names, outputs a person can use, and a phone's sound. On pretend cards, a pretend dock and
a pretend phone in a private graph; nothing is heard. Run:
  tools/testguard run bash mixer/test/graph.sh python3 -IB mixer/test/t_names.py [scene...]
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(REPO / "mixer")]
import graph  # noqa: E402
import mixer  # noqa: E402
import sound_names  # noqa: E402
import t_mics  # noqa: E402

HOME = Path(os.environ["HOME"])
CONFIG, DATA = Path(os.environ["XDG_CONFIG_HOME"]), Path(os.environ["XDG_DATA_HOME"])
MEMORY = Path(os.environ["XDG_STATE_HOME"]) / "wireplumber/stream-properties"
ADDRESS = "00_00_5E_00_53_0A"
FAILS, PLAYERS = [], []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  [{detail}]"), flush=True)
    if not cond:
        FAILS.append(name)


def mx(*args):
    run = subprocess.run([sys.executable, "-IB", REPO / "mixer/mixer.py", *args], capture_output=True, text=True, timeout=60)
    return run.returncode, (run.stdout + run.stderr).strip()


def state():
    return json.loads(mx("state", "--json")[1])


def app(name, st=None):
    return next((a for a in (st or state())["apps"] if a["app"] == name), None)


def until(get, seconds=8):
    end = time.monotonic() + seconds
    while not (got := get()) and time.monotonic() < end:
        time.sleep(0.15)
    return got


def play(name, media="tone", **kw):
    PLAYERS.append(graph.Player(name, media, **kw))
    return PLAYERS[-1]


def stop(*players):
    for player in players:
        player.stop()
        PLAYERS.remove(player)


def playing(name, count=1):
    return until(lambda: (a := app(name)) and a["running"] and len([s for s in a["streams"] if s["effective"]]) >= count and a)


def tell(**what):
    subprocess.run(["pw-metadata", "-n", "default", "0", "test.phone", json.dumps(what), "Spa:String:JSON"], check=True, capture_output=True, timeout=5)


# ---------------------------------------------------------------- the laptop of December 25: headphones in, three empty HDMI sockets, a dock

def laptop(phones="yes", hdmi="no", display="HDMI / DisplayPort 1 Output", speaker=False):
    talk = ("node:3:out:900:alsa.pci.HiFi__Speaker__sink:Intel (HD Audio) Speaker", "route:3:out:3:100:unknown:[Out] Speaker:Speaker") if speaker else \
        ("node:6:out:2009:alsa.pci.HiFi__Headphones__sink:Intel (HD Audio) Headphones", f"route:3:out:6:200:{phones}:[Out] Headphones:Headphones")
    return t_mics.Card("fake-laptop", "Intel (HD Audio)", "pci", "internal", talk[0],
                       *(f"node:{3 - n}:out:{600 + n}:alsa.pci.HiFi__HDMI{n}__sink:Intel (HD Audio) HDMI / DisplayPort {n} Output" for n in (1, 2, 3)),
                       f"route:0:out:2:500:{hdmi}:[Out] HDMI1:{display}", "route:1:out:1:600:no:[Out] HDMI2:HDMI / DisplayPort 2 Output",
                       "route:2:out:0:700:no:[Out] HDMI3:HDMI / DisplayPort 3 Output", talk[1])


def dock():
    return t_mics.Card("fake-dock", "USB Display Adapter", "usb", "", "node:1:out:800:fake-dock-out:USB Display Adapter Analog Stereo",
                       "route:0:out:1:10000:yes:analog-output-speaker:Speakers")


def outputs(st=None):
    return {d["label"]: d for d in (st or state())["devices"] if d["kind"] == "output" and not d["name"].startswith("mixer-")}


def sockets(g):
    card, usb = laptop(), dock()
    until(lambda: len(outputs()) == 2)
    st = state()
    out = outputs(st)
    check("only outputs a person can use are listed", set(out) == {"Headphones", "USB dock"}, list(out))
    check("each says how it is connected", out["Headphones"]["about"] == "In the headphone jack" and out["USB dock"]["about"] == "Speakers",
          [d["about"] for d in out.values()])
    check("nothing is described in the sound server's words", not re.search(r"HiFi|sink|\bpci\b", mx()[1]), mx()[1])
    rc, said = mx("default", "output", "hdmi")
    check("an empty socket says so", rc == 2 and said == "Nothing is plugged into HDMI or DisplayPort right now, so sound can't go there.", said)
    mx("default", "output", "headphones")
    check("the headphones are chosen by name", until(lambda: state()["default"]["output"]["effective"].endswith("Headphones__sink")), state()["default"])
    # The laptop's own speakers were chosen before, and the headphones took their place.
    subprocess.run(["pw-metadata", "-n", "default", "0", "default.configured.audio.sink", '{"name":"alsa_output.pci-0000_00_1f.3.HiFi__Speaker__sink"}',
                    "Spa:String:JSON"], check=True, capture_output=True, timeout=5)
    subprocess.run(["pw-cli", "destroy", str(next(d["id"] for d in state()["devices"] if d["name"] == "mixer-speakers"))], capture_output=True, timeout=5)
    until(lambda: (d := state()["default"]["output"])["effective"].endswith("Headphones__sink") and not d["chosen_exists"])
    d = state()["default"]["output"]
    check("a person's sentence for the headphone jack", d["calm"] and d["line"] ==
          "Your headphones are plugged in, so sound goes there. Unplug them to go back to the speakers.", d)
    usb.unplug()
    card.unplug()
    card = laptop(hdmi="yes", display="LG ULTRAGEAR", speaker=True)
    until(lambda: "LG ULTRAGEAR" in outputs())
    out = outputs()
    check("a display goes by its own name, the built-in speakers by theirs", set(out) == {"LG ULTRAGEAR", "Speakers"}
          and out["LG ULTRAGEAR"]["type"] == "display" and out["LG ULTRAGEAR"]["about"] == "HDMI or DisplayPort" and out["Speakers"]["about"] == "Built in", out)
    rc, said = mx("default", "output", "tv")
    check("and answers to “the tv”", rc == 0 and said.startswith("LG ULTRAGEAR is now the default output"), said)
    card.unplug()


def big_bro(g):
    """The words his two voices are started with come from the programs themselves."""
    said = [re.search(r"--properties=\{+ (application\.id = .+?) \}", (REPO / file).read_text())[1] for file in ("bigbro/talk.py", "bigbro/jean.py")]
    voices = [play("x", media=f"voice {n}", extra=words.replace("{name}", "BigBroInbox")) for n, words in enumerate(said)]
    a = playing("Big Bro", 2)
    names = [x["app"] for x in state()["apps"]]
    check("Big Bro's two voices are one row", a and names == ["Big Bro"], names)
    rc, said = mx("app-volume", "big", "bro", "40")
    check("and one volume", rc == 0 and [s["level"] for s in app("Big Bro")["streams"]] == [40, 40], said)
    stop(*voices)
    until(lambda: not app("Big Bro")["running"])
    check("remembered once", [x["app"] for x in state()["apps"]] == ["Big Bro"] and app("Big Bro")["level"] == 40, state()["apps"])
    rc, said = mx("app-volume", "BigBroVoice", "60")
    check("his old name still finds him", rc == 2 or "Big Bro" in said, said)
    voices = [play("x", extra="application.id=bros.bigbro application.name=BigBroInbox")]
    check("the next thing he says starts there", (a := playing("Big Bro")) and a["level"] in (40, 60), a)
    stop(*voices)


def games(g):
    root = HOME / "Steam/steamapps"
    (root / "common/novadrift").mkdir(parents=True)
    (root / "appmanifest_858210.acf").write_text('"AppState"\n{\n\t"appid"\t\t"858210"\n\t"name"\t\t"Nova Drift"\n\t"installdir"\t\t"novadrift"\n}\n')
    program = root / "common/novadrift/game.x86_64"
    shutil.copy("/usr/bin/sleep", program)
    game = subprocess.Popen([program, "60"], env={"SteamAppId": "858210"})
    try:
        play("FMOD Audio", extra=f"application.process.binary='game.x86_64' application.process.id='{game.pid}'")
        a = playing("Nova Drift")
        check("a sound engine goes by the game it is in, picture and all", a and a["icon"] == "steam_icon_858210", a or state()["apps"])
        play("FMOD Audio", extra="application.process.binary='Tiny Rogues.exe' application.process.id='1'")
        check("or by the program, when that's all there is", playing("Tiny Rogues"), [a["app"] for a in state()["apps"]])
        play("Chromium", extra=f"application.process.binary='game.x86_64' application.process.id='{game.pid}'")
        check("a web view inside it belongs to it too", playing("Nova Drift", 2), [a["app"] for a in state()["apps"]])
    finally:
        game.kill()
        game.wait()


def quiet(g):
    a, b, c = play("discord"), play("Firefox"), play("Tiny Rogues.exe")
    playing("Discord"), playing("Firefox"), playing("Tiny Rogues")
    mx("app-volume", "firefox", "70")
    time.sleep(2)
    stop(a, b, c)
    until(lambda: not any(x["running"] for x in state()["apps"]))
    apps = {x["app"]: x["set"] for x in state()["apps"]}
    check("a quiet app is worth a line only when something was chosen for it", apps == {"Discord": False, "Firefox": True, "Tiny Rogues": False}, apps)
    said = mx()[1]
    check("`bro mixer` leaves the others out", "Firefox isn't playing" in said and "Discord" not in said, said)
    rc, said = mx("app-volume", "discord", "50")
    check("and they can still be set", rc == 0 and app("Discord")["set"], said)


# ---------------------------------------------------------------- the phone

def phone(g):
    card = t_mics.Card(f"fake.{ADDRESS}", "Test iPhone", "bluetooth", "phone")
    a = until(lambda: app("Test iPhone"))
    check("a connected phone has a row before it plays", a and a["phone"] and not a["running"] and a["level"] == 100, a)
    tell(profile="a2dp-source", codec="AAC", end="source")
    a = playing("Test iPhone")
    check("its music plays where everything does", a and a["effective"] == "mixer-speakers" and a["chosen"] is None, a or mixer.pw_dump()[-3:])
    check("under its address, whatever the codec", a and a["wp_key"] == f"Output/Audio:application.id:bluetooth.{ADDRESS}", a and a["wp_key"])
    play("Firefox")
    playing("Firefox")
    rc, said = mx("move", "my phone", "headset")
    st = state()
    check("the phone alone moves", rc == 0 and app("Test iPhone", st)["effective"] == "mixer-headset" and app("Firefox", st)["effective"] == "mixer-speakers"
          and st["default"]["output"]["effective"] == "mixer-speakers", said)
    check("and says it stays", said == "Test iPhone now plays on Arctis Headset, and will keep using it next time. Other apps and the default are unchanged.", said)
    rc, said = mx("app-volume", "phone", "down")
    check("phone quieter", rc == 0 and app("Test iPhone")["level"] == 90 and app("Firefox")["level"] == 100, said)
    mx("default", "output", "mystery box")
    st = state()
    check("moving everything else leaves the phone where it is", app("Test iPhone", st)["effective"] == "mixer-headset"
          and until(lambda: app("Firefox")["effective"] == "mixer-mystery"), app("Test iPhone", st))
    time.sleep(1.5)
    tell(gone=True)
    until(lambda: not app("Test iPhone")["running"])
    check("quiet again, it keeps its row and its place", (a := app("Test iPhone")) and a["remembered"]["route"] == "mixer-headset" and a["level"] == 90, a)
    card.unplug()
    check("gone, it has no row", until(lambda: not app("Test iPhone")), app("Test iPhone"))
    rc, said = mx("move", "my phone", "headset")
    check("and the words say why", rc == 2 and said == "No phone is connected to play its sound here.", said)
    # The next connection is a call: another profile, another codec, another name for the same sound.
    g.restart()
    card = t_mics.Card(f"fake.{ADDRESS}", "Test iPhone", "bluetooth", "phone")
    until(lambda: app("Test iPhone"))
    tell(profile="headset-audio-gateway", codec="LC3-24kHz", end="source")
    tell(profile="headset-audio-gateway", codec="LC3-24kHz", end="sink")
    a = playing("Test iPhone")
    check("the next time it connects it is still on the headset", a and a["effective"] == "mixer-headset" and a["level"] == 90, a)
    a = until(lambda: (a := app("Test iPhone")) and a["recording"]["streams"] and a)
    check("in a call it hears this PC's microphone, and the row knows", a and a["recording"]["effective"] == "mixer-usbmic", a)
    time.sleep(1.5)
    tell(gone=True)
    until(lambda: not app("Test iPhone")["running"])
    rc, said = mx("move", "phone", "default")
    a = app("Test iPhone")
    check("a quiet phone can be moved", rc == 0 and not a["remembered"]["route"], said)
    card.unplug()


QOOPA = """#!/usr/bin/env python3
# Qoopa's end of a phone's two switches: it answers, remembers, and writes down what it was asked.
import json, sys
from pathlib import Path
here = Path(__file__).parent
kept = json.loads((here / "kept").read_text())
if sys.argv[1:] == ["msg", "bluetooth-devices"]:
    print(json.dumps({"devices": [{"address": "00:00:5E:00:53:0B", "access": None}, {"address": "00:00:5E:00:53:0A", "access": kept}]}))
else:
    (here / "asked").open("a").write(" ".join(sys.argv[2:]) + "\\n")
    if (here / "deaf").exists(): sys.exit(print("ok"))
    kept[sys.argv[4]] = sys.argv[5] == "on"
    (here / "kept").write_text(json.dumps(kept))
    print("ok")
"""


def calls(g):
    """Where a phone's calls go has one answer, and Bluetooth keeps it. The row shows it at any time, and Stop and Allow set it."""
    card = t_mics.Card(f"fake.{ADDRESS}", "Test iPhone", "bluetooth", "phone")
    a = until(lambda: app("Test iPhone"))
    check("without an answer from Bluetooth the row claims nothing", a and a["calls"] is None, a)
    rc, said = mx("app-mute", "phone", "off", "--recording")
    check("and changes nothing", rc != 0 and said == "Bluetooth isn't answering, so I can't change that. Try again in a moment.", said)
    box = HOME / "qoopa"
    box.mkdir()
    (box / "noctalia").write_text(QOOPA)
    (box / "noctalia").chmod(0o755)
    (box / "kept").write_text(json.dumps({"sound": True, "mic": False, "apple": True}))
    os.environ["PATH"] = f"{box}:{os.environ['PATH']}"
    check("while it's quiet the row knows that calls stay on the phone", app("Test iPhone")["calls"] == {"here": False, "siri": True}, app("Test iPhone"))
    rc, said = mx("app-mute", "phone", "off", "--recording")
    check("Allow brings them here", rc == 0 and said == "Calls and Siri on Test iPhone come here, with this PC’s mic." and app("Test iPhone")["calls"]["here"], said)
    rc, said = mx("app-mute", app("Test iPhone")["app_key"], "on", "--recording")
    check("Stop sends them back", rc == 0 and said == "Calls and Siri stay on Test iPhone." and not app("Test iPhone")["calls"]["here"], said)
    check("Bluetooth was asked for that phone and that switch alone", (box / "asked").read_text() ==
          "bluetooth-access 00:00:5E:00:53:0A mic on\nbluetooth-access 00:00:5E:00:53:0A mic off\n", (box / "asked").read_text())
    check("and nothing is muted here on the side", not (a := app("Test iPhone"))["mute"] and not a["recording"]["mute"], a)
    (box / "deaf").touch()
    rc, said = mx("app-mute", "phone", "off", "--recording")
    check("an answer that didn't hold isn't called done", rc != 0 and "did not take it" in said, said)
    card.unplug()


def words(g):
    for name, binary, want in (("BigBroInbox", None, "Big Bro"), ("discord", None, "Discord"), ("Chromium", None, "Web apps"), ("Chromium", "chromium", "Chromium"),
                               ("Chromium", "spotify", "Spotify"), ("NovaDrift.exe", "wine64-preloader", "Nova Drift"), ("Slay the Spire 2", None, "Slay the Spire 2"),
                               ("ALSA plug-in [Tiny Rogues.exe]", None, "Tiny Rogues"), ("FMOD Audio", None, "Some games"), ("hyprbro-arcade", None, "Arcade")):
        check(f"{name} in {binary} is {want}", sound_names.common(name, binary) == want, sound_names.common(name, binary))
    for node, want in (("alsa_output.pci-0000_00_1f.3-platform-skl_hda_dsp_generic.HiFi__Speaker__sink", "Speakers"),
                       ("alsa_output.usb-DisplayLink_USB_Display_Adapter_U3H3338230179-02.analog-stereo", "USB dock"),
                       ("alsa_output.usb-SteelSeries_Arctis_7-00.analog-game", "SteelSeries Arctis 7"), ("bluez_output.00_00_5E_00_53_0B.1", "a Bluetooth device"),
                       ("alsa_output.pci-0000_01_00.1.hdmi-stereo", "HDMI or DisplayPort")):
        check(f"a device that is gone: {want}", mixer.humanize(node) == want, mixer.humanize(node))


SCENES = [words, sockets, big_bro, games, quiet, phone, calls]


def main():
    t_mics.PROGRAM = t_mics.build()
    bros = CONFIG / "wireplumber/wireplumber.conf.d"
    shutil.copy(HERE / "pretend_phone.lua", DATA / "wireplumber/scripts/bros/pretend_phone.lua")
    (bros / "pretend-phone.conf").write_text("""wireplumber.components = [
  { name = monitors/bluez/name-node.lua, type = script/lua, provides = test.name-node }
  { name = bros/pretend_phone.lua, type = script/lua, provides = test.phone, requires = [ test.name-node ] }
]
wireplumber.profiles = { policy = { test.phone = required } }
""")
    for scene in [s for s in SCENES if not sys.argv[1:] or s.__name__ in sys.argv[1:]]:
        print(f"-- {scene.__name__}", flush=True)
        subprocess.run(["rm", "-rf", "--", MEMORY.parent], check=True)
        g = graph.Graph()
        g.start()
        try:
            scene(g)
        except Exception:
            import traceback
            traceback.print_exc()
            check(f"{scene.__name__} ran to the end", False)
        else:
            log = (HOME / "wireplumber.log").read_text(errors="replace")
            check("BrOS's scripts never stumbled", "phones.lua" not in log and "pretend" not in log, log[-1500:])
        finally:
            stop(*list(PLAYERS))
            g.close()
    print(f"FAILED: {', '.join(FAILS)}" if FAILS else "ALL PASSED")
    return bool(FAILS)


if __name__ == "__main__":
    sys.exit(main())
