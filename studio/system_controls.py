"""Launch Toggles and Hardware, and read the same owners as Top Shelf and Studio."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(os.environ.get("HYPRBRO_ROOT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(ROOT / "studio"))
sys.path.insert(0, str(ROOT / "afterglow/lib"))
from model import Catalog, options
import afterglow

PANELS = {"mixer": "audio", "wifi": "wifi", "bluetooth": "bluetooth"}
DEVICES = {"keyboard", "mouse", "display", "wifi", "ethernet", "audio", "bluetooth",
           "printer", "dock", "mic", "hardware", "devices"}
# The catalog remains the authority for which settings exist on this installation.
PAGES = ("privacy", "updates", "report", "password", "saving", "roam")
MIXED = {
    "notices": ("notifications.swipe",),
    "zone": ("ac.idle", "battery.idle"),
    "fit": ("buttons",),
    "bruddy": ("interactivity", "screen_awareness"),
}
HOME = {
    "wifi": ("Wi-Fi", "Networks", "wifi internet wireless access point hotspot"),
    "bluetooth": ("Bluetooth", "Pair devices", "pair controller gamepad headphones radio"),
    "mixer": ("Mixer", "App volume", "sound audio level loudness headset speaker microphone mute routing"),
    "hardware": ("Hardware", "Devices", "hardware keyboard mouse printer dock monitor display ethernet usb"),
    "afterglow": ("Afterglow", "Night light", "warmth blue light tint sunset evening screen brightness"),
    "notifications": ("Notifications", "History and rules", "alerts popups messages retention filter quiet time"),
    "launcher": ("Launcher", "App list", "grid search frequently used"),
    "osd": ("Popups", "Screen and position", "brightness volume indicators"),
    "caps": ("Caps Lock", "Key behavior", "keyboard escape remap"),
    "shortcuts": ("Shortcuts", "Key bindings", "keyboard actions super remap"),
    "privacy": ("Privacy", "Data sharing", "consent permissions weather location"),
    "updates": ("Updates", "BrOS releases", "upgrade channel automatic download"),
    "password": ("Bouncer", "Passwords", "lock screen login sign in restart swipe lockout attempts retry"),
    "saving": ("Send", "Power saving", "battery efficiency charger"),
    "report": ("Bro Signal", "Support", "tickets contact help"),
    "notices": ("Notices", "Swipe to dismiss", "notifications alerts"),
    "fit": ("Fit", "Mouse buttons", "swap hands primary left right"),
    "zone": ("Zone", "Idle timer", "sleep idle saver power timeout"),
    "bruddy": ("Little Bro", "Activity", "pet interactivity screen awareness"),
    "roam": ("Roam", "Wi-Fi roaming", "signal handoff"),
}
ALIASES = {"wi-fi": "wifi", "audio": "mixer", "sound": "mixer", "devices": "hardware",
           "keys": "shortcuts", "caps-lock": "caps", "night-light": "afterglow"}
ROOT_QML = ROOT / "studio/ui"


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


def home(catalog):
    """Get the home cards and deep links from the installed page definitions, without providers or writes."""
    cards, results = [], []
    desktop = desktop_capability()
    for name, (title, detail, keywords) in HOME.items():
        if name in DESKTOP_PAGES and not desktop:
            continue
        page_key = ""
        if name in PAGES or name in MIXED:
            if name not in catalog.pages:
                continue
            page, _ = catalog.get(name)
            by_key = {o["key"]: o for o in options(page)}
            keys = [key for key in MIXED.get(name, by_key) if key in by_key]
            if not keys:
                continue
            if name in MIXED:
                page_key = keys[0]
            keywords += " " + " ".join(page.get("navigation", {}).get("aliases", []))
            for key in keys:
                opt = by_key[key]
                label = opt.get("label") or key
                results.append(dict(id=name, key=key, title=title, detail=label,
                                    terms=" ".join((label, key, opt.get("help", "")))))
        cards.append(dict(id=name, key=page_key, title=title, detail=detail, terms=keywords))
    for kind, title in (("keyboard", "Keyboard"), ("mouse", "Mouse"), ("display", "Displays"),
                        ("printer", "Printers"), ("dock", "Docks"), ("ethernet", "Ethernet"),
                        ("mic", "Microphone")):
        results.append(dict(id="hardware", key=kind, title="Hardware", detail=title, terms=kind))
    # Help people who remember the old location reach a visual editor directly.
    for name, (page, _) in catalog.pages.items():
        if name in PAGES:
            continue
        nav = page.get("navigation", {})
        title = nav.get("title") or page.get("title") or name
        detail = nav.get("subtitle", "")
        terms = " ".join([name, title, detail, *nav.get("aliases", [])])
        results.append(dict(id="studio", key=name, title=title, detail=detail or "Appearance", terms=terms))
        for opt in options(page):
            if opt["key"] in MIXED.get(name, ()):
                continue
            label = opt.get("label") or opt["key"]
            results.append(dict(id="studio", key=name, option=opt["key"], title=title, detail=label,
                                terms=label + " " + opt["key"]))
    return {"cards": cards, "results": results}


def shell(*args):
    ok, out, _ = afterglow.msg(*args, timeout=3.0)
    if not ok or out.startswith("error:"):
        raise ValueError("The desktop service couldn’t do that. Check Top Shelf and try again.")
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
            "label": f"{count} connected" if on and count else "On · Not connected" if on else "Radio off"}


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
    label = "Radio off" if not on else "Connected" if connected else (
        "On · Not connected" if all(s == "disconnected" for s in states) else "Radio on")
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
    return result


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
    area = ALIASES.get(area, area)
    if not all(isinstance(s, str) and "\0" not in s and len(s) <= 192 for s in (area, key, option)):
        raise ValueError("Invalid settings link.")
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
    if area == "studio":
        if key:
            Catalog().get(key, option or None)
        os.execv(ROOT / "studio/bin/bro-studio", ["bro-studio", *([key] if key else []), *([option] if option else [])])
    if area in PAGES or area in MIXED:
        if area in MIXED:
            key = key or MIXED[area][0]
            if key not in MIXED[area]:
                raise ValueError("This control is in Studio.")
        Catalog().get(area, key or None)
        os.environ.update(STUDIO_PAGE=area, STUDIO_KEY=key, STUDIO_SURFACE="toggles", STUDIO_ADAPTIVE="1")
        qml = ROOT_QML / "shell.qml"
    elif (area in ("home", "caps", "afterglow", "notifications", "osd", "launcher") and not key or
          area == "hardware" and (not key or key in DEVICES)):
        os.environ.update(TOGGLES_PAGE=area, HARDWARE_PAGE=key)
        qml = ROOT_QML / "toggles/shell.qml"
    else:
        raise ValueError("Try bro toggles, bro hardware or bro studio.")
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
    if args and args[0] == "light":
        print(json.dumps(afterglow_editor(args[1:])))
        return
    if args in (["home-data"], ["status"]):
        if args == ["home-data"]:
            print(json.dumps(home(Catalog())))
        else:
            with ThreadPoolExecutor(max_workers=len(READ)) as pool:
                print(json.dumps(dict(zip(READ, pool.map(snapshot, READ)))))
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
