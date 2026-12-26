"""Which microphone every app hears, on pretend cards that plug and unplug. Nothing is recorded. Run:
  tools/testguard run bash mixer/test/graph.sh python3 -IB mixer/test/t_mics.py
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(REPO / "mixer")]
import graph  # noqa: E402
import mic_question  # noqa: E402
import mixer  # noqa: E402

HOME = Path(os.environ["HOME"])
STATE = Path(os.environ["XDG_STATE_HOME"]) / "wireplumber"
QUESTION = STATE / "bros-mic-question"
FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  [{detail}]"), flush=True)
    if not cond:
        FAILS.append(name)


def build():
    out = HOME / "fakecard"
    flags = subprocess.run(["pkg-config", "--cflags", "--libs", "libpipewire-0.3"], capture_output=True, text=True, check=True)
    subprocess.run(["cc", "-O1", "-o", out, HERE / "fakecard.c", *flags.stdout.split()], check=True)
    return out


class Card:
    def __init__(self, name, title, bus, form, *ends):
        self.proc = subprocess.Popen([PROGRAM, name, title, bus, form, *ends], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        with (HOME / "pids").open("a") as pids:
            pids.write(f"{self.proc.pid}\tfakecard\n")
        assert self.proc.stdout.readline() == "ready\n"

    def feel(self, **contacts):
        for contact, there in contacts.items():
            self.proc.stdin.write(f"{NAMES[contact]} {there}\n")
        self.proc.stdin.flush()

    def unplug(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=5)


NAMES = {"phones": "[Out] Headphones", "mic2": "[In] Mic2", "headphones": "analog-output-headphones", "headset": "analog-input-headset-mic"}


def two_node_laptop():
    """A card whose jack microphone is a device of its own."""
    return Card("fake-laptop", "Built-in Audio", "pci", "internal",
                "node:3:out:2100:fake-speakers:Built-in Audio Speaker", "node:4:in:2000:fake-mic2:Built-in Audio Stereo Microphone",
                "node:5:in:1648:fake-mic1:Built-in Audio Digital Microphone",
                "route:0:out:3:100:unknown:[Out] Speaker:Speaker", "route:1:out:3:200:no:[Out] Headphones:Headphones",
                "route:2:in:4:200:no:[In] Mic2:Stereo Microphone", "route:3:in:5:100:unknown:[In] Mic1:Digital Microphone")


def one_node_laptop():
    """A card whose jack microphone is another port of the built-in one."""
    return Card("fake-gaming", "Built-in Audio", "pci", "internal",
                "node:1:out:2200:fake-out:Built-in Audio Analog Stereo", "node:0:in:2009:fake-in:Built-in Audio Analog Stereo",
                "route:0:out:1:100:unknown:analog-output-speaker:Speakers", "route:1:out:1:99:no:analog-output-headphones:Headphones",
                "route:2:in:0:89:unknown:analog-input-internal-mic:Internal Microphone",
                "route:3:in:0:88:no:analog-input-headset-mic:Headset Microphone")


def usb_headset(name="fake-usb", title="Arctis Nova"):
    return Card(name, title, "usb", "headset", f"node:0:in:2100:{name}-mic:{title} Mono", "route:0:in:0:50:unknown:analog-input-mic:Microphone")


def bluetooth():
    return Card("fake-buds", "Pixel Buds", "bluetooth", "headset", "node:0:in:2010:fake-buds-mic:Pixel Buds", "route:0:in:0:10:unknown:headset-input:Headset")


def heard():
    return mixer.Graph(mixer.pw_dump()).default("default.audio.source")


def port(device="fake-gaming"):
    for item in mixer.pw_dump():
        info = item.get("info") or {}
        if item["type"].endswith("Device") and info["props"].get("device.name") == device:
            return next(r["name"] for r in info["params"]["Route"] if r["direction"] == "Input")


def now(name, want, seconds=4, get=heard):
    """It must become so, and stay so."""
    end = time.monotonic() + seconds
    while get() != want and time.monotonic() < end:
        time.sleep(0.05)
    time.sleep(0.4)
    got = get()
    check(name, got == want, f"got {got}, wanted {want}")


def pick(name):
    subprocess.run(["pactl", "set-default-source", name], check=True, timeout=5)


def asked(seconds=4):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if QUESTION.exists():
            text = QUESTION.read_text()
            QUESTION.unlink()
            return text
        time.sleep(0.05)
    return None


def tell(**what):
    subprocess.run(["pw-metadata", "-n", "default", "0", "bros.mic", json.dumps(what), "Spa:String:JSON"], check=True, capture_output=True, timeout=5)


def settled():
    """Past the first start's grace, when what is already plugged in goes below earlier choices."""
    time.sleep(max(0, STARTED + 6 - time.monotonic()))


def usb(g):
    laptop = two_node_laptop()
    now("the built-in microphone is heard with nothing plugged in", "fake-mic1")
    headset = usb_headset()
    now("a USB headset's microphone takes over", "fake-usb-mic")
    headset.unplug()
    now("unplugging it brings the built-in one back", "fake-mic1")
    headset = usb_headset()
    now("plugging it back in takes over again", "fake-usb-mic")
    pick("fake-mic1")
    now("the person's own choice wins", "fake-mic1")
    headset.unplug()
    headset = usb_headset()
    now("and is remembered for that headset", "fake-mic1")
    settled()
    other = usb_headset("fake-usb2", "Blue Yeti")
    now("another new microphone still takes over", "fake-usb2-mic")
    other.unplug()
    camera = Card("fake-camera", "HD Webcam", "usb", "webcam", "node:0:in:2100:fake-camera-mic:HD Webcam", "route:0:in:0:50:unknown:analog-input-mic:Microphone")
    now("a webcam doesn't outrank a choice", "fake-mic1")
    for card in (camera, headset, laptop):
        card.unplug()


def earlier_choice(g):
    """The first start after an update: what WirePlumber remembers still counts."""
    g.stop("wireplumber")
    for name in ("bros-mics", "default-nodes"):
        (STATE / name).unlink(missing_ok=True)
    (STATE / "default-nodes").write_text("[default-nodes]\ndefault.configured.audio.source=fake-mic1\n")
    laptop, headset = two_node_laptop(), usb_headset()
    g._spawn("wireplumber", ["wireplumber", "--profile=policy"])
    now("a microphone chosen before the update is still the choice", "fake-mic1", 8)
    laptop.unplug()
    now("the headset is next", "fake-usb-mic")
    headset.unplug()


def desktop(g):
    """A front jack beside a rear one: line in and the rear jack stay WirePlumber's business."""
    tower = Card("fake-tower", "Built-in Audio", "pci", "internal",
                 "node:1:out:2200:fake-out:Built-in Audio Analog Stereo", "node:0:in:2009:fake-in:Built-in Audio Analog Stereo",
                 "route:0:out:1:90:yes:analog-output-lineout:Line Out", "route:1:out:1:99:no:analog-output-headphones:Headphones",
                 "route:2:in:0:85:no:analog-input-front-mic:Front Microphone", "route:3:in:0:82:no:analog-input-rear-mic:Rear Microphone",
                 "route:4:in:0:81:yes:analog-input-linein:Line In")
    NAMES.update(front="analog-input-front-mic", rear="analog-input-rear-mic")
    get = lambda: port("fake-tower")  # noqa: E731
    now("a desktop with nothing in its microphone jacks", "analog-input-linein", get=get)
    tower.feel(rear="yes")
    now("the rear microphone gets the port", "analog-input-rear-mic", get=get)
    tower.feel(headphones="yes")
    check("headphones in front are asked about", "jack=fake-tower" in (asked() or ""))
    now("and the rear one keeps the port", "analog-input-rear-mic", get=get)
    tell(card="fake-tower", answer="headset")
    now("a headset in front gets it", "analog-input-front-mic", get=get)
    tower.feel(headphones="no")
    now("and gives it back", "analog-input-rear-mic", get=get)
    tower.unplug()


def felt_jack(g):
    laptop = two_node_laptop()
    now("nothing plugged in", "fake-mic1")
    laptop.feel(phones="yes", mic2="yes")
    now("a headset the jack can feel takes over", "fake-mic2")
    check("and nothing is asked", asked(3.5) is None)
    laptop.feel(phones="no", mic2="no")
    now("pulling it out brings the built-in one back", "fake-mic1")
    laptop.unplug()


def unsure_jack(g):
    laptop = two_node_laptop()
    now("nothing plugged in", "fake-mic1")
    laptop.feel(phones="yes")
    check("headphones without a microphone contact are asked about", "jack=fake-laptop" in (asked() or ""))
    now("the built-in one is heard until somebody answers", "fake-mic1")
    tell(card="fake-laptop", answer="headset")
    now("a headset is used although the jack says there is none", "fake-mic2")
    laptop.feel(phones="no")
    now("pulling it out brings the built-in one back", "fake-mic1")
    laptop.feel(phones="yes")
    now("the answer is remembered", "fake-mic2")
    check("and not asked again", asked(3.5) is None)
    tell(card="fake-laptop", answer="headphones")
    now("just headphones: the built-in one", "fake-mic1")
    pick("fake-mic2")
    now("choosing the jack's microphone in any program counts as the answer", "fake-mic2")
    g.stop("wireplumber")
    g._spawn("wireplumber", ["wireplumber", "--profile=policy"])
    now("all of it survives a restart", "fake-mic2", 8)
    laptop.feel(phones="no")
    now("and the built-in one still comes back", "fake-mic1")
    laptop.unplug()


def shared_jack(g):
    laptop = one_node_laptop()
    now("a card with one node", "fake-in")
    now("starts on the built-in port", "analog-input-internal-mic", get=port)
    laptop.feel(headphones="yes", headset="yes")
    now("a felt headset gets the port", "analog-input-headset-mic", get=port)
    laptop.feel(headphones="no")
    now("a microphone contact alone is a mistake, not a headset", "analog-input-internal-mic", get=port)
    laptop.feel(headset="no")
    laptop.feel(headphones="yes")
    check("an unsure one is asked about", "jack=fake-gaming" in (asked() or ""))
    tell(card="fake-gaming", answer="headset")
    now("the answer turns the port", "analog-input-headset-mic", get=port)
    now("and the node stays the default", "fake-in")
    tell(use="fake-in")
    now("choosing the built-in one turns it back", "analog-input-internal-mic", get=port)
    laptop.feel(headphones="no")
    laptop.feel(headphones="yes")
    now("and that is remembered", "analog-input-internal-mic", get=port)
    subprocess.run(["pactl", "set-source-port", "fake-in", "analog-input-headset-mic"], check=True, timeout=5)
    now("another program's port list counts as a choice", "analog-input-headset-mic", get=port)
    settled()
    headset = usb_headset()
    now("a USB headset outranks the jack when it is plugged in later", "fake-usb-mic")
    headset.unplug()
    now("and gives it back", "fake-in")
    now("on the headset's port", "analog-input-headset-mic", get=port)
    laptop.unplug()


def bluetooth_headset(g):
    laptop = two_node_laptop()
    now("nothing connected", "fake-mic1")
    buds = bluetooth()
    now("a Bluetooth headset's microphone isn't taken by itself", "fake-mic1")
    check("it is offered once", "bluetooth=fake-buds-mic" in (asked() or ""))
    buds.unplug()
    buds = bluetooth()
    check("only once", asked(1.5) is None)
    pick("fake-buds-mic")
    now("choosing it works", "fake-buds-mic")
    buds.unplug()
    now("and the built-in one comes back", "fake-mic1")
    buds = bluetooth()
    now("the choice is remembered", "fake-buds-mic")
    laptop.unplug()
    buds.unplug()


def say(*words):
    done = subprocess.run([sys.executable, "-IB", REPO / "mixer/mixer.py", *words], capture_output=True, text=True, timeout=30)
    return (done.stdout or done.stderr).strip()


def shown():
    """What the bar lists, the one in use first."""
    told = mixer.microphone("sync")
    return [told["current"]["label"]] + sorted(d["label"] for d in told["inputs"] if d["name"] != told["current"]["name"])


def words(g, laptop=two_node_laptop, phones="phones", contact="mic2"):
    laptop = laptop()
    now("only what is there is listed", ["Built-in mic", "USB Mic"], get=shown)
    check("one plain sentence says which", say("microphone") == "Big Bro and every app listen through the Built-in mic. Also here: USB Mic.", say("microphone"))
    check("nothing in the jack, nothing to answer", say("jack", "headset") == "Nothing is plugged into the headphone jack.")
    laptop.feel(**{phones: "yes"})
    now("the unsure headset is offered", ["Built-in mic", "Headset mic", "USB Mic"], get=shown)
    check("and the sentence says how to answer", "my headset has a mic" in say("microphone"), say("microphone"))
    done = say("default", "input", "headset")
    check("asking for it by name works", done == "Big Bro and every app now listen through the Headset mic.", done)
    now("it is in use", ["Headset mic", "Built-in mic", "USB Mic"], get=shown)
    level = say("volume", "headset", "mic", "40")
    check("its level can be set", level.startswith("Headset mic is now at 40%"), level)
    done = say("default", "input", "built-in")
    check("and so does the built-in one", done == "Big Bro and every app now listen through the Built-in mic.", done)
    done = say("jack", "headphones")
    check("just headphones", done == "Big Bro and every app listen through the Built-in mic. Also here: USB Mic.", done)
    done = say("jack", "headset")
    check("a headset after all", done.startswith("Big Bro and every app listen through the Headset mic."), done)
    say("microphone", "off")
    check("off covers both ends", all(d["mute"] for d in mixer.microphone("sync")["inputs"]))
    check("and says so", "It’s off right now." in say("microphone"), say("microphone"))
    laptop.feel(**{phones: "no"})
    now("pulled out", ["Built-in mic", "USB Mic"], get=shown)
    say("microphone", "on")
    laptop.unplug()


def words_shared(g):
    words(g, one_node_laptop, "headphones", "headset")


def question(g):
    """The card's side of it, with a stand-in for the card."""
    cards = []

    def press(button):
        def show(title, body, choices):
            cards.append((title, list(choices.values())))
            return button
        return show
    laptop = two_node_laptop()
    laptop.feel(phones="yes")
    now("waiting for an answer", True, get=QUESTION.exists)
    about = mic_question.question()
    check("the question is taken once", not QUESTION.exists() and mic_question.question() == {}, about)
    mic_question.ask(about, press(""))
    now("no answer changes nothing", "fake-mic1")
    mic_question.ask(about, press("headset"))
    now("the answer is passed on", "fake-mic2")
    check("the card", cards[0] == ("Do your headphones have a mic?", ["They have a mic", "No mic"]), cards)
    mic_question.ask(about, press("headphones"))
    check("an answered jack isn't asked about again", len(cards) == 2, cards)
    buds = bluetooth()
    now("a Bluetooth headset waits, too", True, get=QUESTION.exists)
    about = mic_question.question()
    mic_question.ask(about, press("keep"))
    now("keeping keeps", "fake-mic2")
    mic_question.ask(about, press("use"))
    now("using uses", "fake-buds-mic")
    check("its card", cards[-1] == ("Use the mic on Pixel Buds?", ["Use that mic", "No thanks"]), cards)
    buds.unplug()
    laptop.unplug()


def installed(g):
    """The real install hook puts the parts where WirePlumber and systemd look, and takes them away again."""
    parts = [HOME / "config/wireplumber/wireplumber.conf.d/bros-mics.conf", HOME / "data/wireplumber/scripts/bros/mics.lua",
             *(HOME / "config/systemd/user" / name for name in ("bros-mic-question.path", "bros-mic-question.service",
                                                                "graphical-session.target.wants/bros-mic-question.path"))]
    for part in parts:
        part.unlink(missing_ok=True)

    def hook(*args):
        done = subprocess.run(["bash", REPO / "mixer/hooks/install", *args], capture_output=True, text=True, timeout=30,
                              env=dict(os.environ, HYPRBRO_NO_SYSTEMCTL="1", HYPRBRO_CONFIG=str(HOME / "config/hyprbro")))
        check("the hook " + (args[0] if args else "installs"), not done.returncode, done.stderr)
    hook()
    check("every part is there", all(p.exists() for p in parts), [str(p) for p in parts if not p.exists()])
    units = subprocess.run(["systemd-analyze", "--user", "verify", *parts[2:4]], capture_output=True, text=True, timeout=30)
    check("systemd reads the units", not units.returncode and "bros-mic" not in units.stderr, units.stderr)
    g.stop("wireplumber")
    g._spawn("wireplumber", ["wireplumber", "--profile=policy"])
    laptop = two_node_laptop()
    laptop.feel(phones="yes")
    check("and WirePlumber runs what it installed", "jack=fake-laptop" in (asked(8) or ""))
    hook("--uninstall")
    check("nothing is left", not any(p.is_symlink() or p.exists() for p in parts), parts)
    laptop.unplug()


def broken_script(g):
    (HOME / "data/wireplumber/scripts/bros/mics.lua").write_text("this is not a script")
    g.stop("wireplumber")
    g._spawn("wireplumber", ["wireplumber", "--profile=policy"])
    laptop = two_node_laptop()
    now("sound still starts when the script can't", "fake-mic1", 8)
    laptop.unplug()
    (HOME / "data/wireplumber/scripts/bros/mics.lua").unlink()
    g.stop("wireplumber")
    g._spawn("wireplumber", ["wireplumber", "--profile=policy"])
    laptop = two_node_laptop()
    now("and when it is gone", "fake-mic1", 8)
    laptop.unplug()


SCENES = [usb, earlier_choice, desktop, felt_jack, unsure_jack, shared_jack, bluetooth_headset, words, words_shared, question, installed, broken_script]


def main():
    global PROGRAM, STARTED
    PROGRAM = build()
    for scene in [s for s in SCENES if not sys.argv[1:] or s.__name__ in sys.argv[1:]]:
        print(f"-- {scene.__name__}")
        subprocess.run(["rm", "-rf", "--", STATE], check=True)
        g = graph.Graph()
        g.start()
        STARTED = time.monotonic()
        try:
            scene(g)
            log = (HOME / "wireplumber.log").read_text(errors="replace")
            if scene is not broken_script:
                told = mixer.Graph(mixer.pw_dump()).meta.get(0, {}).get("bros.mics")
                check("the script ran and never stumbled", told and "mics.lua" not in log, log[-900:])
        finally:
            g.close()
    print(f"{len(FAILS)} failed")
    return bool(FAILS)


if __name__ == "__main__":
    sys.exit(main())
