"""Launch Toggles and Hardware, and read the same owners as Top Shelf and Studio."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread
import time

ROOT = Path(os.environ.get("HYPRBRO_ROOT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(ROOT / "studio"))
sys.path.insert(0, str(ROOT / "afterglow/lib"))
sys.path.append(str(ROOT / "core/lib"))
import afterglow

PANELS = {"mixer": "audio", "wifi": "wifi", "bluetooth": "bluetooth"}
DISPLAY_ACTIONS = {"displays", "mirror", "extend", "laptop-off", "laptop-on", "restore", "reset", "identify", "fit-tv", "tv-status"}
DEVICES = {"keyboard", "mouse", "display", "wifi", "ethernet", "audio", "bluetooth",
           "printer", "dock", "mic", "hardware", "devices"}
# The controls with an editor of their own. Every other card is a page file, which says the window it is in.
OWN = {
    "wifi": ("Wi-Fi", "Networks", "wifi internet wireless access point hotspot"),
    "bluetooth": ("Bluetooth", "Pair devices", "pair controller gamepad headphones radio"),
    "mixer": ("Mixer", "App volume", "sound audio level loudness headset speaker microphone mute routing"),
    "hardware": ("Hardware", "Devices", "hardware keyboard mouse printer dock monitor display ethernet usb"),
    "afterglow": ("Afterglow", "Night light", "warmth blue light tint sunset evening screen brightness"),
    "notifications": ("Notifications", "History", "alerts messages rules retention filter"),
    "osd": ("Popups", "Which ones", "brightness volume indicators screen when"),
    "launcher": ("Launcher", "Frequent apps", "search frequently used count"),
    "caps": ("Caps Lock", "Key behavior", "keyboard escape remap"),
    "shortcuts": ("Shortcuts", "Key bindings", "keyboard actions super remap"),
}
# The first five are the large ones. A new page file joins the last group until it is given a place here.
FIRST = ("wifi", "bluetooth", "mixer", "hardware", "afterglow")
GROUPS = (
    ("Sound and alerts", ("boombox", "notifications", "notices", "osd", "bigbro", "speakeasy", "highfive", "arcade")),
    ("Desktop", ("shortcuts", "caps", "launcher", "fit", "drip", "motion", "reader", "studio")),
    ("This computer", ("saving", "clock", "keyboard", "updates", "boot", "power", "roam", "apps", "peek", "backpack")),
    ("Privacy and help", ("privacy", "password", "home-base", "walkthrough", "report")),
)
# No card: Hardware and Afterglow lead to these.
WITHIN = {"lift": "hardware", "kickflip": "hardware", "appearance": "hardware", "longboard": "afterglow"}
ALIASES = {"wi-fi": "wifi", "audio": "mixer", "sound": "mixer", "devices": "hardware",
           "time": "clock", "date": "clock", "time-zone": "clock", "keys": "shortcuts", "caps-lock": "caps", "night-light": "afterglow"}
ROOT_QML = ROOT / "studio/ui"
STUDIO = ROOT / "studio/bin/bro-studio"


DESKTOP_PAGES = {"notifications", "osd", "launcher"}


def desktop_capability():
    """The running daemon can predate an upgrade. Its reply wins over the installed marker."""
    path = Path(os.environ.get("TS_NOCTALIA_CAPS") or "/usr/share/noctalia/bros-capabilities")
    try:
        installed = any(line.partition("#")[0].split() == ["studio_settings", "1"]
                        for line in path.read_text().splitlines())
    except (OSError, UnicodeError):
        installed = False
    ok, out, _ = afterglow.msg("status", timeout=1.0)
    if ok:
        try:
            status = json.loads(out)
            if isinstance(status, dict) and "barVisible" in status:
                return status.get("bros_studio_settings") == 1
        except ValueError:
            pass
    return True if installed else None


def settings():
    """Every registered page. Opening a window and reading the radios do without them."""
    from model import Catalog
    return Catalog()


def home(catalog):
    """The home cards under their headings, and a result for every setting. No providers, no writes."""
    from model import options
    desktop = desktop_capability()
    cards = {name: dict(id=name, title=title, detail=detail, terms=terms) for name, (title, detail, terms) in OWN.items()
             if desktop or name not in DESKTOP_PAGES}
    results = [dict(id="hardware", key="display-fit-tv", title="Hardware", detail="Fit to TV",
                    terms="television hdmi overscan underscan cut off cropped edges whole desktop games")]
    for kind, title in (("keyboard", "Keyboard"), ("mouse", "Mouse"), ("displays", "Displays"),
                        ("printer", "Printers"), ("dock", "Docks"), ("ethernet", "Ethernet"),
                        ("mic", "Microphone")):
        terms = "screens monitors arrange displays resolution refresh rate zoom scale mirror extend identify" if kind == "displays" else kind
        results.append(dict(id="hardware", key=kind, title="Hardware", detail=title, terms=terms))
    whole = set()
    for page_id, (page, _) in catalog.pages.items():
        for opt in options(page):
            window, at, key = catalog.place(page_id, opt["key"])
            if opt.get("see") and at != page_id:
                continue
            title, detail, terms = catalog.names(at, window)
            if window == "toggles" and at not in cards and at not in WITHIN:
                cards[at] = dict(id=at, title=title, detail=detail, terms=terms)
            if (window, at) not in whole:
                whole.add((window, at))
                results.append(dict(open_at(window, at), title=title, detail=detail, terms=terms))
            label = opt.get("label") or opt["key"]
            results.append(dict(open_at(window, at, key), title=title, detail=label, terms=" ".join(
                (label, opt["key"], opt.get("help", ""), *opt.get("aliases", []), catalog.names(page_id, window)[2]))))
    for page in catalog.missing():
        results.append(dict(id="", key=page["id"], title=page["title"], detail=page["why"],
                            terms=f"{page['subtitle']} {page['words']}"))
    placed = {name for _, names in GROUPS for name in names} | set(FIRST)
    groups = [dict(title=title, cards=[cards[name] for name in names if name in cards]) for title, names in GROUPS]
    groups[-1]["cards"] += [card for name, card in cards.items() if name not in placed]
    return {"first": [cards[name] for name in FIRST], "groups": [g for g in groups if g["cards"]], "results": results}


def open_at(window, page, key=""):
    return dict(id="@studio", key=page, option=key) if window == "studio" else dict(id=page, key=key)


def shell(*args):
    ok, out, _ = afterglow.msg(*args, timeout=3.0)
    if not ok or out.startswith("error:"):
        raise ValueError("The desktop didn’t answer. Try again in a moment.")
    return out.strip()


def bluetooth():
    data = json.loads(shell("bluetooth-devices"))
    if data.get("service") == "unavailable":
        return {"label": "Service unavailable"}
    radio = data["adapter"]
    if radio is None:
        return {"label": "No adapter"}
    if radio.get("blocked") == "hard":
        return {"label": "Hardware switch off"}
    if radio.get("blocked") == "soft":
        # The same bluetooth-enable verb as the panel clears a software
        # block. A hardware block still has no actionable switch.
        return {"on": False, "connected": False, "label": "Airplane mode"}
    if type(radio.get("powered")) is not bool:
        raise ValueError("Bluetooth state unavailable")
    on = radio["powered"]
    count = sum(dev.get("group") == "connected" for dev in data["devices"])
    return {"on": on, "connected": on and count > 0,
            "label": f"{count} connected" if on and count else "On · Not connected" if on else "Bluetooth is off"}


def network_read(*fields):
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        raise ValueError("No live network session")
    return subprocess.run(["nmcli", "-t", "-f", *fields], check=True, timeout=3,
                          env={**os.environ, "LC_ALL": "C"}, capture_output=True, text=True).stdout.strip()


def wifi():
    # Top Shelf reads NetworkManager. Its radio preference alone can be enabled
    # even on machines with no wireless adapter. Never scan or read SSIDs here.
    devices = network_read("TYPE,STATE", "device", "status").splitlines()
    if not devices or any(":" not in row for row in devices):
        raise ValueError("Network devices unavailable")
    states = [row.split(":", 1)[1] for row in devices if row.startswith("wifi:")]
    if not states:
        return {"label": "No adapter"}
    radio = network_read("WIFI", "radio")
    if radio not in ("enabled", "disabled"):
        raise ValueError("Wi-Fi state unavailable")
    on = radio == "enabled"
    connected = on and any(s in ("connected", "connected (externally)") for s in states)
    label = "Wi-Fi is off" if not on else "Connected" if connected else (
        "On · Not connected" if all(s == "disconnected" for s in states) else "Wi-Fi is on")
    # Changes still go through Qoopa. A missing or stale IPC snapshot must
    # not authorize a write, even when the panel has a valid reading.
    try:
        can_change = shell("wifi-status") == ("on" if on else "off")
    except ValueError:
        can_change = False
    return {"on": on, "connected": connected, "label": label, "canChange": can_change}


def mixer():
    if os.environ.get("HYPRBRO_NO_LIVE") == "1" and not os.environ.get("PIPEWIRE_REMOTE"):
        raise ValueError("No private audio session")
    data = subprocess.run([ROOT / "mixer/bin/bro-mixer", "state", "--json"], capture_output=True,
                          text=True, timeout=3, check=True)
    # bro mixer state --json prints the public state directly. Only actions
    # return a result envelope around the state.
    state = json.loads(data.stdout)
    name = state["default"]["output"]["effective"]
    device = next((d for d in state["devices"] if d["kind"] == "output" and d["name"] == name), None)
    if not device:
        return {"label": "No output"}
    value = device.get("volume")
    if device["mute"]:
        return {"label": "Muted"}
    if type(value) not in (int, float) or not 0 <= value < float("inf"):
        return {"label": "Level unknown"}
    return {"level": value, "label": f"{value}%"}


def tint():
    info = afterglow.request("afterglow-status")
    state = info["state"]
    if state in ("unsupported", "refused"):
        return {"label": "Unavailable", "text": info.get("text")}
    labels = {"warming": "On", "off": "Off", "held": "On hold", "paused": "Paused",
              "waiting": "Scheduled", "no_place": "Choose a city"}
    if (not isinstance(state, str) or state not in labels or info.get("schedule") not in ("sun", "evening")
            or not all(type(info.get(k)) is int and 0 <= info[k] <= 100 for k in ("warmth", "softness"))
            or not all(type(info.get(k)) is bool for k in ("softness_matched", "every_evening"))
            or not all(isinstance(info.get(k), str) and info[k] for k in ("evening", "morning"))):
        return {"label": "Unavailable", "text": "Couldn’t read the night light settings. Try Refresh."}
    result = {k: info.get(k) for k in ("state", "text", "warmth", "softness", "softness_matched",
                                       "schedule", "every_evening", "place", "evening", "morning", "kelvin")}
    result["label"] = labels[state]
    if info.get("pending"):
        result.update(state="pending", label="Waiting for display")
    # A Deck can hold the tint on or off, so ask what the screen has.
    result["worn"] = state == "warming" or state == "held" and (info.get("shown") or {}).get("warmth", 0) > 0
    return result


def try_tint(lines):
    """The whole screen wears each "WARMTH SOFTNESS" line while a slider is held. The shell saves none of it and goes
    back by itself. Says whether the screen shows it."""
    for line in lines:
        asked = line.split()
        good = len(asked) == 2 and asked[0].isdigit() and (asked[1].isdigit() or asked[1] == "matched")
        done, said, _ = afterglow.msg("afterglow-try", *asked) if good else (False, "", "")
        try:
            shown = done and not json.loads(said).get("error")
        except ValueError:
            shown = False
        print(json.dumps(shown), flush=True)


def afterglow_editor(args):
    """Preview locally. Only an explicit action reaches the existing night-light owner."""
    if args == ["read"]:
        curve = json.loads((ROOT / "studio/share/afterglow-ramp.json").read_text())
        return {"curve": curve, "current": tint()}
    if len(args) == 2 and args[0] == "cities":
        query = afterglow.fold(args[1])
        choices = []
        if query:
            for row in afterglow.load_places():
                if afterglow.fold(afterglow.label(row)).startswith(query):
                    choices.append(afterglow.label(row))
                    if len(choices) == 6:
                        break
        return {"choices": choices}
    if len(args) == 2 and args[0] == "place":
        hits = [r for r in afterglow.load_places() if afterglow.label(r) == args[1]]
        if len(hits) != 1:
            raise ValueError("Choose a city from the list.")
        city = hits[0]
        afterglow.request("afterglow-place", json.dumps({
            "name": afterglow.label(city), "latitude": city["lat"], "longitude": city["lon"]
        }, ensure_ascii=False, separators=(",", ":")))
    elif (args in (["on"], ["off"], ["pause"], ["resume"], ["every", "on"], ["every", "off"],
                   ["always"], ["schedule", "evening"], ["schedule", "sun"]) or
          len(args) == 2 and args[0] in ("warmth", "softness") or len(args) == 3 and args[0] == "times"):
        lines, code = afterglow.run(args)
        if code:
            raise ValueError(lines[0])
    else:
        raise ValueError("Choose a night light setting.")
    return {"current": tint()}


def bar_clock():
    """What the clock on the bar says, for the page to draw: Top Shelf keeps it, clock_form.py reads it."""
    import clock_form as forms
    done = subprocess.run([ROOT / "topshelf/bin/bro-shelf", "clock"], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    try:
        now = json.loads(done.stdout)
        some = forms.parts(now["form"])
    except (ValueError, KeyError):
        return None, {}
    font = subprocess.run(["fc-match", "-f", "%{family[0]}", "sans-serif"], capture_output=True, text=True).stdout
    return forms.twelve(some), dict(now, twelve=forms.twelve(some), lines=forms.lines(some, now["style"]), font=font,
                                    less=forms.shortened(some, now["style"], now["rooms"]),
                                    ready=[dict(form=f, line=forms.tokens(forms.parts(f))) for f in forms.READY])


def clock(args):
    """The system's own clock, and what the one on the bar says. Its owner reads it, sets it and asks for the password."""
    def bro(*words):
        done = subprocess.run([ROOT / "core/libexec/bro-clock", *words], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True)
        if done.returncode:
            raise ValueError(done.stderr.strip() or "The system’s clock service isn’t answering.")
        return done.stdout.strip()
    result = {}
    if len(args) == 3 and args[0] == "set" and args[1] in ("time", "zone", "internet", "bar"):
        result["said"] = bro(*args)
    elif args != ["read"]:
        raise ValueError("Choose a clock setting.")
    else:
        result["places"] = json.loads(bro("zones"))
    now = json.loads(bro("get"))
    twelve, bar = bar_clock()
    result["current"] = dict(zone=now["clock.zone"], internet=now["clock.internet"], server=now["clock.server"],
                             twelve=twelve is not False, bar=bar)
    return result


def home_base(args):
    """Saved Wi-Fi networks where a swipe unlocks. The lock screen's own program lists, checks and saves them."""
    def bro(*words):
        done = subprocess.run([ROOT / "bouncer/bin/bro-home-base", *words], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True)
        if done.returncode:
            # Only an answer to a change is meant for people. A program that isn't there answers for the shell.
            raise ValueError("The lock screen’s settings couldn’t be read."
                             if words == ("read",) or done.returncode in (126, 127) or not done.stderr.strip() else done.stderr.strip())
        return done.stdout.strip()
    said = ""
    if args == ["clear"] or len(args) == 3 and args[0] == "set" and args[1] in ("connected", "range", "off"):
        said = bro(*args)
    elif args != ["read"]:
        raise ValueError("Choose a network and a rule.")
    return {"said": said.splitlines()[0] if said else "", "current": json.loads(bro("read"))}


READ = {"wifi": wifi, "bluetooth": bluetooth, "mixer": mixer, "afterglow": tint}
READ_ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError, afterglow.Stop)


def snapshot(which):
    try:
        return READ[which]()
    except READ_ERRORS:
        return {"label": "Unavailable"}


def change_radio(name, want):
    if name not in ("wifi", "bluetooth") or type(want) is not bool:
        raise ValueError("Choose a radio and a state.")
    current = snapshot(name)
    if not current.get("canChange", True) or current.get("on") is not (not want):
        raise ValueError("The radio changed. Check its current state and try again.")
    shell(name + ("-enable" if want else "-disable"))
    for _ in range(8):
        time.sleep(0.15)
        if snapshot(name).get("on") is want:
            return
    raise ValueError("The change hasn’t been confirmed. Check the panel before trying again.")


def route(area, key="", option=""):
    """Only launch known commands. A catalog label is never an executable or a shell fragment."""
    if not all(isinstance(s, str) and "\0" not in s and len(s) <= 192 for s in (area, key, option)):
        raise ValueError("Invalid settings link.")
    # What a card says works too: "bro toggles send", "bro toggles caps lock".
    said = " ".join(filter(None, (key, option) if area == "@studio" else (area, key, option))).casefold()
    called = area != "@studio" and next((name for name, words in OWN.items() if said in map(str.casefold, words[:2])), "")
    area, key, option = (called, "", "") if called else (ALIASES.get(area, area), key, option)
    if said in ("display", "displays", "hardware display", "hardware displays"):
        area, key, option = "hardware", "displays", ""
    if said in ("fit-tv", "fit to tv", "tv fit", "hardware fit-tv"):
        area, key, option = "hardware", "fit-tv", ""
    if area == "hardware" and key == "tv-status":
        sys.path[:0] = [str(ROOT), str(ROOT / "send/lib")]
        from hardware.lib.displays import tv_status
        print(tv_status())
        return
    if area in DESKTOP_PAGES and not key:
        supported = desktop_capability()
        if supported is False:
            shell("settings-open", area)
            return
        if not supported:
            raise ValueError("The desktop shell is unavailable. Try again after signing in.")
    if area in PANELS and not key:
        shell("panel-open", "hyprbro/topshelf:" + PANELS[area])
        return
    if area == "shortcuts" and not key:
        os.execv(sys.executable, [sys.executable, str(ROOT / "hypr/scripts/shortcuts.py")])
    if area == "@studio" and not key:
        os.execv(STUDIO, ["bro-studio"])
    if area not in OWN and area != "home":
        # Links to a page or a setting outlive a move. Studio and Toggles both open what lives in the other one.
        wanted = "studio" if area == "@studio" else "toggles"
        page, name = (key, option) if area == "@studio" else (area, key)
        catalog = None if page in OWN else settings()
        for one in catalog.missing() if catalog else ():
            if page == one["id"] or said in (one["title"].casefold(), one["subtitle"].casefold()):
                raise ValueError(f"{one['why']}, so {one['title']} has nothing to show.")
        if catalog:
            named = page not in catalog.pages and next((other for other in catalog.pages if said in map(
                str.casefold, catalog.names(other, "toggles")[:2])), "")
            try:
                window, page, name = catalog.place(named, "", wanted) if named else catalog.place(page, name, wanted)
            except ValueError:
                if area != "@studio":
                    raise
                window = "studio"  # it says which page is missing
        if page in OWN:
            return route(page)
        if window == "studio" or not catalog.pages[page][0].get("own_editor"):
            os.execv(STUDIO, ["bro-studio", "--" + window, page, *([name] if name else [])])
        os.environ.update(TOGGLES_PAGE=page, TOGGLES_KEY=name)
        qml = ROOT_QML / "toggles/shell.qml"
    elif (area in ("home", "caps", "afterglow", "notifications", "osd", "launcher") and not key or
          area == "hardware" and (not key or key in DEVICES or key in DISPLAY_ACTIONS)):
        os.environ.update(TOGGLES_PAGE=area, HARDWARE_PAGE="display-" + key if key in DISPLAY_ACTIONS and key != "displays" else key)
        qml = ROOT_QML / "toggles/shell.qml"
    else:
        hint = ""
        if area == "hardware" and not option:
            sys.path.append(str(ROOT / "lingo/lib"))
            try:
                from lingo.rescue import index, operand_hint
                hint = operand_hint(["hardware"], key, index("rescue.json"))
            except (ImportError, OSError, ValueError):
                pass  # The native error still works without the optional catalog.
        raise ValueError("Try bro toggles, bro hardware or bro studio." + hint)
    # Home Base shows the real lock screen in its page. This is how its frames stay on the graphics card.
    os.environ["QT_WAYLAND_HARDWARE_INTEGRATION"] = "linux-dmabuf-v1"
    os.execvp("qs", ["qs", "-p", str(qml)])


def main(args):
    os.environ["HYPRBRO_ROOT"] = str(ROOT)
    if args == ["hardware", "print"]:
        print("Press Ctrl+P in the app with your document. In BrOS Print, choose Preview pages, "
              "check the pages, then press Print. Firefox and Writer have their own print windows.")
        return
    if args == ["desktop-capability"]:
        print("1" if desktop_capability() else "0")
        return
    if args == ["light", "try"]:
        return try_tint(sys.stdin)
    if args and args[0] == "light":
        print(json.dumps(afterglow_editor(args[1:])))
        return
    if args and args[0] == "clock":
        print(json.dumps(clock(args[1:])))
        return
    if args and args[0] == "home-base":
        print(json.dumps(home_base(args[1:])))
        return
    if args in (["home-data"], ["status"]):
        if args == ["home-data"]:
            catalog = settings()
            print(json.dumps(dict(home(catalog), less_motion=catalog.less_motion(), wallpaper=catalog.wallpaper())))
        else:
            found = {}
            readers = [Thread(target=lambda which: found.update({which: snapshot(which)}), args=(which,)) for which in READ]
            for reader in readers:
                reader.start()
            for reader in readers:
                reader.join()
            print(json.dumps({which: found[which] for which in READ}))
        return
    if len(args) == 3 and args[0] == "radio" and args[2] in ("on", "off"):
        change_radio(args[1], args[2] == "on")
        return
    if args and args[0] in ("toggles", "hardware"):
        if args[1:] in (["--help"], ["-h"]):
            print("bro toggles [PAGE [KEY]]  ·  bro hardware [DEVICE]")
            return
        if args[0] == "hardware" and len(args) <= 2:
            route("hardware", *args[1:])
        elif args[0] == "toggles" and len(args) <= 3:
            route(*(args[1:] or ["home"]))
        else:
            raise ValueError("Try bro toggles [PAGE [KEY]] or bro hardware [DEVICE].")
        return
    if args and args[0] == "open" and 2 <= len(args) <= 4:
        return route(*args[1:])
    raise ValueError("Unknown control.")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, afterglow.Stop) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
