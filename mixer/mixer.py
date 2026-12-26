#!/usr/bin/env python3
"""Mixer: what every app plays, how loud, and where, with moves that put themselves back.

One implementation: library functions plus the `bro mixer` command line (standard library only).
Everything is read from ONE `pw-dump` (the whole graph, metadata included). Changes go through pw-cli, pw-metadata
and pactl, and every change reads the graph back before it says it worked.

Where the audio service keeps its memory (verified in a private graph, see NOTES.md): WirePlumber 0.5 saves one
entry per application in $XDG_STATE_HOME/wireplumber/stream-properties (key "Output/Audio:application.name:<App>",
value {volume, mute, channelVolumes, target}). It restores that entry onto the app's next stream. We only READ that
file. To change or clear the memory of an app we change a stream of that app (a real one, or a silent short-lived
"ghost" stream that is never linked to anything) and let WirePlumber save it.
"""
import argparse
from contextlib import contextmanager
import fcntl
from functools import lru_cache
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "core/lib"))
from quick_args import Parser  # noqa: E402
import sound_names  # noqa: E402

HERE = Path(__file__).resolve().parent
MAX_PCT = 150          # pactl allows it; above 100 can distort
STEP = 10              # default relative step, in percentage points
MAX_HOURS = 24 * 7
VERIFY_SECONDS = 4.0   # how long a change may take to show up in the graph
SAVE_SECONDS = 6.0     # how long WirePlumber may take to save what it remembers
PLAYBACK, RECORDING = "playback", "recording"


class MixerError(Exception):
    """A plain-sentence failure. code 2 = the words did not name one thing; 1 = the service said no."""

    def __init__(self, message, code=1):
        super().__init__(message)
        self.message = message
        self.code = code


# ---------------------------------------------------------------- small helpers

def title():
    """The product's human name lives in component.json and nowhere else."""
    try:
        return json.loads((HERE / "component.json").read_text())["title"]
    except (OSError, ValueError, KeyError):
        return "Mixer"


def now():
    return float(os.environ.get("MIXER_NOW") or time.time())


def state_dir():
    base = os.environ.get("HYPRBRO_STATE") or str(Path.home() / ".local/state/hyprbro")
    return Path(base) / "mixer"


def wp_state_file():
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local/state")
    return Path(base) / "wireplumber" / "stream-properties"


def run(argv, timeout=10):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise MixerError(f"{argv[0]} is not installed, so the mixer cannot reach the audio service.")
    except subprocess.TimeoutExpired:
        raise MixerError("The audio service did not answer in time. Check the current route and try again in a moment.")


def short_name(desc):
    """'... (HD Audio) HDMI / DisplayPort 3 Output (Stereo)' -> 'HDMI / DisplayPort 3'; 'Arctis 7 Analog Stereo' -> 'Arctis 7'."""
    desc = desc or "?"
    m = re.search(r"\)\s+(.+)$", desc)
    if m:
        desc = m.group(1)
    desc = re.sub(r"\s*Output\s*\(.*?\)$", "", desc)
    desc = re.sub(r"\s*\(Stereo\)$", "", desc)
    return re.sub(r"\s+(?:(?:Analog|Digital) (?:Stereo|Mono|Surround [\d.]+)(?: \([^)]*\))?|Mono|Multichannel)$", "", desc)


def pct_of(volumes):
    """Percent as pactl shows it: the cube root of the linear channel volume, averaged over channels."""
    vols = [v for v in volumes or [] if isinstance(v, (int, float))]
    if not vols:
        return None
    return round(sum(max(v, 0.0) ** (1 / 3) for v in vols) / len(vols) * 100)


def linear(pct):
    return (pct / 100.0) ** 3


def humanize(name):
    """A device that is gone: all we have is its node name."""
    name = name or ""
    if name.startswith("bluez_"):
        return "a Bluetooth device"
    if usb := re.match(r"alsa_(?:out|in)put\.usb-(.+?)-\d\d\.", name):
        words = usb[1].split("_")
        if words[0] == "DisplayLink":
            return DOCK
        if len(words) > 1 and re.fullmatch(r"(?=.*\d)[\w.-]{6,}", words[-1]):
            words.pop()                                   # its serial number
        return " ".join(words)
    if name.startswith("alsa_output.pci-"):
        kind = classify(name.partition(".pci-")[2].partition(".")[2].replace("HiFi__", ""), "output")
        return {"display": "HDMI or DisplayPort", "headphones": "Headphones", "headset": "Headset"}.get(kind) or built_in_speakers()
    tail = (name or "").rsplit(".", 1)[-1] if (name or "").count(".") else (name or "")
    return tail.replace("_", " ").replace("-", " ").strip() or "a device that is gone"


DOCK = "USB dock"


@lru_cache(maxsize=None)
def built_in_speakers():
    try:
        laptop = Path("/sys/class/dmi/id/chassis_type").read_text().strip() in ("8", "9", "10", "14", "31", "32")
    except OSError:
        laptop = False
    return "Laptop speakers" if laptop else "Speakers"


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def log_line(text):
    try:
        path = state_dir() / "mixer.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as handle:
            handle.write(time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now())) + " " + text + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------- the graph

def pw_dump():
    p = run(["pw-dump"])
    if p.returncode:
        raise MixerError("The audio service (PipeWire) is not running, so there is nothing to show or change. "
                         "Sound starts it when something plays; try again after that.")
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise MixerError("The audio service gave an answer the mixer could not read. Nothing was changed.")


def meta_value(raw):
    """Metadata values arrive as numbers, strings or {"name": ...} objects."""
    if isinstance(raw, dict):
        raw = raw.get("name")
    if raw is None:
        return None
    return str(raw)


class Graph:
    def __init__(self, objs):
        self.nodes, self.devices, self.links, self.clients = {}, {}, [], []
        self.meta = {}                       # subject id -> {key: value} of the "default" metadata
        self.meta_id = None
        for o in objs:
            t = o.get("type", "")
            if t.endswith("Interface:Node"):
                self.nodes[o["id"]] = o
            elif t.endswith("Interface:Device"):
                self.devices[o["id"]] = o
            elif t.endswith("Interface:Client"):
                self.clients.append(o)
            elif t.endswith("Interface:Link"):
                self.links.append(o["info"])
            elif t.endswith("Interface:Metadata") and (o.get("props") or {}).get("metadata.name") == "default":
                self.meta_id = o["id"]
                for m in o.get("metadata") or []:
                    self.meta.setdefault(m.get("subject"), {})[m.get("key")] = m.get("value")

    def default(self, key):
        return meta_value(self.meta.get(0, {}).get(key))

    def node_by_serial(self, serial):
        for n in self.nodes.values():
            if str(n["info"]["props"].get("object.serial")) == str(serial):
                return n
        return None


def props_param(node):
    for p in (node["info"].get("params") or {}).get("Props") or []:
        if isinstance(p, dict) and "channelVolumes" in p:
            return p
    return {}


def flatten_info(info):
    out = {}
    if isinstance(info, dict):
        out.update(info)
    elif isinstance(info, list):
        if info and isinstance(info[0], int):       # pw-dump puts the number of pairs first
            info = info[1:]
        if info and all(isinstance(i, dict) for i in info):
            for i in info:
                out.update(i)
        else:
            for k, v in zip(info[::2], info[1::2]):
                out[str(k)] = v
    return out


def words_of(text):
    return re.findall(r"[a-z0-9]+", str(text).lower().replace("hands-free", "handsfree"))


def classify(token, kind):
    """Map one icon/route/form-factor word to headphones, headset, speakers, display, microphone or None."""
    w = words_of(token)

    def has(*prefixes):
        return any(x.startswith(p) for x in w for p in prefixes)
    if has("headset", "handsfree", "hfp"):
        return "headset"
    if has("headphone"):
        return "headphones"
    if has("hdmi", "displayport", "display") or "tv" in w or "dp" in w:
        return "display"
    if has("mic", "webcam"):
        return "microphone"
    if has("speaker") or any(x in w for x in ("internal", "computer", "hifi", "portable", "car")):
        return "microphone" if kind == "input" else "speakers"
    return None


def active_route(g, node):
    dev = g.devices.get(node["info"]["props"].get("device.id"))
    if not dev:
        return None
    props = node["info"]["props"]
    routes = same_way(dev, "Route", props)
    index = props.get("card.profile.device")
    if index is None:
        return routes[0] if len(routes) == 1 else None
    for r in routes:
        if str(r.get("device")) == str(index):
            return r
    ends = [r for r in ends_of(g, node) if r.get("available") != "no"] or ends_of(g, node)
    return ends[0] if len(ends) == 1 else None


def same_way(dev, param, props):
    want = "input" if props.get("media.class", "").startswith("Audio/Source") else "output"
    return [r for r in (dev["info"].get("params") or {}).get(param) or [] if isinstance(r, dict)
            and str(r.get("direction", "")).lower() == want]


def ends_of(g, node):
    """Every socket or speaker this device could play through, in use or not."""
    props = node["info"]["props"]
    dev, index = g.devices.get(props.get("device.id")), props.get("card.profile.device")
    if not dev or index is None:
        return []
    return [r for r in same_way(dev, "EnumRoute", props) if str(index) in map(str, r.get("devices") or [])]


def device_type(g, node, kind):
    """Icon type: the active route, else the form factor, else the icon name, else unknown. Never the name."""
    props = node["info"]["props"]
    route = active_route(g, node)
    if route:
        info = flatten_info(route.get("info"))
        for tok in (info.get("port.type"), route.get("name")):
            if tok and classify(tok, kind):
                return classify(tok, kind)
    for key in ("device.form-factor", "device.icon-name"):
        tok = props.get(key)
        if tok and classify(tok, kind):
            return classify(tok, kind)
    return "unknown"


def output_name(g, node, kind):
    """What a person calls an output: the display by its own name, the computer's own parts by what they are."""
    props = node["info"]["props"]
    plain = short_name(props.get("node.description") or props.get("node.nick") or props.get("node.name"))
    card = g.devices.get(props.get("device.id"))
    if not card:
        return plain
    card = card["info"]["props"]
    if kind == "display":
        return flatten_info((active_route(g, node) or {}).get("info")).get("device.product.name") or "Display"
    if card.get("device.vendor.id") == "0x17e9":          # DisplayLink: a dock with screens on it
        return DOCK
    if props.get("device.bus", card.get("device.bus")) == "pci":
        return {"speakers": built_in_speakers(), "headphones": "Headphones", "headset": "Headset"}.get(kind, plain)
    return plain


def about(d):
    """The small line under a device's name: how it is connected."""
    if d["kind"] == "input":
        return {"usb": "USB", "bluetooth": "Bluetooth"}.get(d["bus"]) or {HEADSET_MIC: "In the headphone jack"}.get(d["label"], "")
    if d["type"] == "display":
        return "HDMI or DisplayPort"
    if d["bus"] == "pci" and d["_hardware"]:
        return "In the headphone jack" if d["type"] in ("headphones", "headset") else "Built in"
    kind = {"headphones": "Headphones", "headset": "Headset", "speakers": "Speakers"}.get(d["type"])
    how = {"usb": "USB", "bluetooth": "Bluetooth"}.get(d["bus"])
    return " · ".join(word for word in (kind, how) if word and word.casefold() not in d["label"].casefold())


def tell_apart(devices):
    """Two devices with one name get a number, always the same one for the same device."""
    seen = {}
    for d in sorted((d for d in devices if d["kind"] == "output"), key=lambda d: d["name"]):
        n = seen[d["label"].casefold()] = seen.get(d["label"].casefold(), 0) + 1
        if n > 1:
            d["label"] += f" {n}"


def pactl_levels():
    """Hardware-backed devices keep their volume on a route; pactl is the oracle there."""
    out = {}
    for what in ("sinks", "sources"):
        p = run(["pactl", "-f", "json", "list", what])
        try:
            for item in json.loads(p.stdout):
                vols = [v.get("value_percent", "0%").rstrip("%") for v in (item.get("volume") or {}).values()]
                vols = [int(v) for v in vols if v.isdigit()]
                out[item["name"]] = (round(sum(vols) / len(vols)) if vols else None, bool(item.get("mute")))
        except (ValueError, KeyError, TypeError):
            pass
    return out


def build_devices(g):
    devices = []
    for n in g.nodes.values():
        p = n["info"]["props"]
        mc = p.get("media.class", "")
        if mc == "Audio/Sink":
            kind = "output"
        elif mc in ("Audio/Source", "Audio/Source/Virtual"):
            kind = "input"
        else:
            continue
        name = p.get("node.name", "")
        if name.endswith(".monitor") or p.get("stream.monitor"):
            continue
        pr = props_param(n)
        looks = device_type(g, n, kind)
        ends = ends_of(g, n) if kind == "output" else []
        devices.append({
            "id": n["id"], "serial": p.get("object.serial"), "name": name,
            "label": output_name(g, n, looks) if kind == "output" else
            short_name(p.get("node.description") or p.get("node.nick") or name),
            "kind": kind, "type": looks,
            "volume": pct_of(pr.get("channelVolumes")), "mute": bool(pr.get("mute", False)),
            "bus": p.get("device.bus"), "_hardware": "device.id" in p,
            "empty": bool(ends) and all(r.get("available") == "no" for r in ends),   # nothing is plugged into it
        })
    if any(d["_hardware"] for d in devices):
        oracle = pactl_levels()
        for d in devices:
            if d["_hardware"] and d["name"] in oracle:
                d["volume"], d["mute"] = oracle[d["name"]]
    return devices, name_microphones(devices, microphones(g))


# ---------------------------------------------------------------- which microphone (mixer/wireplumber/mics.lua decides)

HEADSET_MIC, BUILT_IN_MIC = "Headset mic", "Built-in mic"


def microphones(g):
    """What the microphone rules know: {"using": key, "jacks": [...]}. Empty when they aren't running."""
    raw = g.meta.get(0, {}).get("bros.mics")
    try:
        told = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    return told if isinstance(told, dict) else {}


def name_microphones(devices, told):
    """Plain names for the built-in and the jack microphone. When both are ends of one device, the end not in use
    comes back separately: it can be chosen, but it has no level or listeners of its own."""
    others = []
    for d in devices:
        if d["kind"] == "input" and d["bus"] == "pci" and "digital microphone" in d["label"].casefold():
            d["label"] = BUILT_IN_MIC
    for jack in told.get("jacks", []):
        d = next((d for d in devices if d["kind"] == "input" and d["name"] == jack["node"]), None)
        if not d:
            continue
        headset = jack["answer"] == "headset" or not jack["shared"] or "head" in jack["name"].casefold()
        ends = {jack["key"]: (HEADSET_MIC if headset else jack["name"], "headset" if headset else "microphone")}
        if not jack["shared"]:
            if jack["plugged"]:
                d["label"], d["type"] = ends[jack["key"]]
                d["key"] = jack["key"]
            d["empty"] = not jack["plugged"]      # nothing in the jack: there is nothing to choose
            d["hidden"] = d["empty"] or jack["answer"] == "headphones" and not jack["there"]
            continue
        if jack["other"]:
            ends[jack["node"]] = (BUILT_IN_MIC if "internal" in jack["other"].casefold() else jack["other"], "microphone")
        using = jack["key"] if jack["turned"] else jack["node"]
        for key, (label, kind) in ends.items():
            if key == using:
                d["label"], d["type"], d["key"] = label, kind, key
            elif jack["plugged"] or key == jack["node"]:
                others.append({**d, "name": key if key != d["name"] else key + "#built-in", "label": label, "type": kind, "key": key,
                               "hidden": key == jack["key"] and jack["answer"] == "headphones" and not jack["there"]})
    return others


def tell_microphones(**what):
    meta_set(0, "bros.mic", json.dumps(what), "Spa:String:JSON")


# ---------------------------------------------------------------- what WirePlumber remembers

KEY_RE = re.compile(r"^(Output|Input)/Audio:application\.(name|id):(.*)$")


def read_memory():
    """{wireplumber key: {level, mute, route}} from the state file (read only; absent file = nothing remembered)."""
    out = {}
    try:
        text = wp_state_file().read_text()
    except OSError:
        return out
    for line in text.splitlines():
        m = re.match(r"^(.*?)=(\{.*\})\s*$", line)
        if not m:
            continue
        try:
            val = json.loads(m.group(2))
        except ValueError:
            continue
        vols = val.get("channelVolumes") or ([val["volume"]] if isinstance(val.get("volume"), (int, float)) else None)
        # WirePlumber escapes key-file spaces. Match the live application's real name.
        key = re.sub(r"\\([\\s])", lambda x: " " if x[1] == "s" else "\\", m.group(1))
        out[key] = {"level": pct_of(vols), "mute": val.get("mute"), "route": val.get("target")}
    return out


def wp_key(props):
    """WirePlumber's own key for a stream (state-stream.lua formKey)."""
    base = props.get("media.class", "").replace("Stream/", "")
    if props.get("media.role") == "Notification":
        return f"{base}:media.role:Notification"
    for k in ("application.id", "application.name", "media.name", "node.name"):
        if props.get(k):
            return f"{base}:{k}:{props[k]}"
    return None


# ---------------------------------------------------------------- streams, apps, state

def resolve_target(g, node_id, devices, memory_route):
    """-> (chosen device name or None, chosen_missing, raw)."""
    meta = g.meta.get(node_id, {})
    props = g.nodes[node_id]["info"]["props"]
    by_serial = {str(d["serial"]): d["name"] for d in devices}
    by_id = {str(d["id"]): d["name"] for d in devices}
    names = {d["name"] for d in devices}
    for key in ("target.object", "target.node"):
        raw = meta.get(key)
        if raw is None:
            continue
        raw = meta_value(raw)
        if raw in ("-1", "", None):
            continue
        if raw in names:
            return raw, False, raw
        if key == "target.object" and raw in by_serial:
            return by_serial[raw], False, raw
        if raw in by_id:
            return by_id[raw], False, raw
        return (memory_route or humanize(raw)), True, raw
    for key in ("target.object", "node.target"):
        raw = props.get(key)
        if raw not in (None, "", "-1", -1):
            raw = str(raw)
            if raw in names:
                return raw, False, raw
            if raw in by_serial:
                return by_serial[raw], False, raw
            return (memory_route or humanize(raw)), True, raw
    return None, False, None


# ---------------------------------------------------------------- phones (their sound, played here over Bluetooth)

PHONE_ID = "bluetooth."          # the application.id mixer/wireplumber/phones.lua gives everything one phone plays or hears
PHONE_WORDS = {"phone", "iphone", "android", "android phone", "cell phone", "mobile"}


def address_of(text):
    found = re.search(r"[0-9A-F]{2}(?:[:_][0-9A-F]{2}){5}", text or "", re.I)
    return found[0].replace(":", "_").upper() if found else None


def connected_phones(g):
    """{address: name} of what is connected over Bluetooth to play here: phones, and sometimes another computer."""
    found = {}
    for dev in g.devices.values():
        p, params = dev["info"]["props"], dev["info"].get("params") or {}
        if p.get("device.api") != "bluez5" or not any(x.get("name") == "audio-gateway" for x in params.get("EnumProfile") or []):
            continue
        address = address_of(p.get("api.bluez5.address") or p.get("device.name"))
        if address and not any(x.get("name") == "off" for x in params.get("Profile") or []):
            found[address] = p.get("device.description") or p.get("device.alias") or "Phone"
    for n in g.nodes.values():
        p = n["info"]["props"]
        if address := phone_stream(p):
            found.setdefault(address, p.get("node.description") or p.get("application.name")
                             or re.sub(r" \(codec [^)]*\)$", "", p.get("media.name") or "Phone"))
    names = [name.casefold() for name in found.values()]
    return {address: name if names.count(name.casefold()) == 1 else f"{name} ({address[-5:].replace('_', '')})"
            for address, name in found.items()}


def phone_stream(props):
    """The phone's address, when this stream is its sound or what it hears."""
    if props.get("media.class", "").startswith("Stream/") and props.get("node.name", "").startswith(("bluez_input.", "bluez_output.")):
        return address_of(props.get("api.bluez5.address") or props["node.name"])


def phone_calls():
    """{address: {"here": do its calls come here, with this PC's mic, "siri": is it Apple's}}. Bluetooth keeps the answer, the same one the
    pairing question and the Bluetooth panel show. A call's sound and its microphone are one line, so they come or stay together."""
    try:
        told = json.loads(run(["noctalia", "msg", "bluetooth-devices"], timeout=3).stdout.strip().splitlines()[-1])["devices"]
        return {address_of(d["address"]): {"here": d["access"]["mic"], "siri": bool(d["access"]["apple"])} for d in told if d.get("access")}
    except (MixerError, ValueError, LookupError, TypeError):
        return {}


def phone_key(address, kind):
    return f"{'Output' if kind == PLAYBACK else 'Input'}/Audio:application.id:{PHONE_ID}{address}"


def build_streams(g, devices, memory, phones):
    streams = []
    clients = {o["id"]: o["info"]["props"] for o in g.clients}
    known = {d["id"]: d["name"] for d in devices}
    for n in g.nodes.values():
        p = n["info"]["props"]
        mc = p.get("media.class", "")
        if mc not in ("Stream/Output/Audio", "Stream/Input/Audio"):
            continue
        if p.get("mixer.ghost") or p.get("stream.monitor") or p.get("media.name") == "Peak detect":
            continue
        kind = PLAYBACK if mc == "Stream/Output/Audio" else RECORDING
        binary = p.get("application.process.binary")
        name = p.get("application.name") or binary or p.get("media.name") or p.get("node.name") or "?"
        phone = phone_stream(p)
        pid = p.get("application.process.id") or clients.get(p.get("client.id"), {}).get("application.process.id")
        app = phones[phone] if phone else sound_names.common(name, binary, pid)
        key = wp_key(p)
        mem = memory.get(key) if key else None
        chosen, missing, raw = resolve_target(g, n["id"], devices, mem and mem["route"])
        eff = None
        for link in g.links:
            if kind == PLAYBACK and link["output-node-id"] == n["id"]:
                peer = link["input-node-id"]
            elif kind == RECORDING and link["input-node-id"] == n["id"]:
                peer = link["output-node-id"]
            else:
                continue
            eff = known.get(peer) or (g.nodes[peer]["info"]["props"].get("node.name") if peer in g.nodes else None)
            break
        pr = props_param(n)
        streams.append({
            "id": n["id"], "serial": p.get("object.serial"), "app": app, "app_key": app.casefold(),
            "media": p.get("media.name"), "kind": kind, "level": pct_of(pr.get("channelVolumes")),
            "mute": bool(pr.get("mute", False)), "chosen": chosen, "chosen_missing": missing,
            "effective": eff, "icon": sound_names.ICONS.get(app) or p.get("application.icon-name")
            or (app != name and sound_names.game_icon(pid, binary)) or None, "binary": binary,
            "_wpkey": key, "_name": name.casefold(), "_phone": phone,
        })
    return streams


def section(streams, memory, key):
    """One side (playback or recording) of an app: the numbers a person sees."""
    mem = memory.get(key) if key else None
    sec = {"streams": [{k: s[k] for k in ("id", "serial", "media", "kind", "level", "mute", "chosen", "chosen_missing", "effective")}
                       for s in streams], "wp_key": key}
    levels = [s["level"] for s in streams if s["level"] is not None]
    sec["level"] = max(levels) if levels else (mem["level"] if mem else None)
    sec["mixed"] = len(set(levels)) > 1
    sec["mute"] = all(s["mute"] for s in streams) if streams else (bool(mem["mute"]) if mem and mem["mute"] is not None else None)
    first = streams[0] if streams else None
    sec["chosen"] = first["chosen"] if first else None
    sec["chosen_missing"] = bool(first and first["chosen_missing"])
    sec["effective"] = first["effective"] if first else None
    sec["remembered"] = ({"level": mem["level"], "mute": mem["mute"], "route": mem["route"]} if mem else None)
    return sec


def build_apps(streams, memory, devices, phones):
    groups = {}
    for s in streams:
        groups.setdefault(s["app_key"], []).append(s)
    names = {d["name"] for d in devices}
    apps = []
    seen_keys = set()
    addresses = {name.casefold(): address for address, name in phones.items()}
    for ak, ss in groups.items():
        play = [s for s in ss if s["kind"] == PLAYBACK]
        rec = [s for s in ss if s["kind"] == RECORDING]
        secs = {}
        for kind, group in ((PLAYBACK, play), (RECORDING, rec)):
            if group:
                key = group[0]["_wpkey"]
                seen_keys.add(key)
                secs[kind] = section(group, memory, key)
        if phone := ss[0]["_phone"]:
            addresses.pop(ak, None)
            for kind in {PLAYBACK, RECORDING} - secs.keys():
                secs[kind] = section([], memory, phone_key(phone, kind))
        primary = PLAYBACK if PLAYBACK in secs else RECORDING
        apps.append(make_app(ss[0]["app"], ak, ss[0]["icon"] or ss[0]["binary"] or ak, ss[0]["binary"], bool(not phone or play),
                             secs, primary, names, phone=bool(phone), words={s["_name"] for s in ss}))
    for ak, address in addresses.items():                # connected, and quiet for now
        secs = {kind: section([], memory, phone_key(address, kind)) for kind in (PLAYBACK, RECORDING)}
        apps.append(make_app(phones[address], ak, ak, None, False, secs, PLAYBACK, names, phone=True))
    # silent apps that WirePlumber still remembers, one entry for all the names one app has gone by
    silent = {}
    playing = {s["_name"] for s in streams}
    for key in memory:
        m = KEY_RE.match(key)
        if not m or key in seen_keys or m[3].startswith(PHONE_ID) or m[3].casefold() in sound_names.RETIRED | playing:
            continue
        kind = PLAYBACK if m[1] == "Output" else RECORDING
        name = sound_names.common(m[3], look=True if chosen_for(memory[key]) else "menu")
        ak = name.casefold()
        if ak in groups and kind in {s["kind"] for s in groups[ak]}:
            continue
        entry = silent.setdefault(ak, (name, {}, set()))
        entry[1].setdefault(kind, []).append(key)
        entry[2].add(m[3].casefold())
    for ak, (name, keys, words) in silent.items():
        secs = {}
        for kind, saved in keys.items():
            saved.sort(key=lambda key: not chosen_for(memory[key]))
            secs[kind] = dict(section([], memory, saved[0]), also=saved[1:])
        primary = PLAYBACK if PLAYBACK in secs else RECORDING
        apps.append(make_app(name, ak, sound_names.ICONS.get(name) or min(words), None, False, secs, primary, names, words=words))
    apps.sort(key=lambda a: (not a["running"], a["app_key"]))
    return apps


def chosen_for(mem):
    """Has somebody set anything for this app? Full volume on the default output is what every app starts with."""
    return bool(mem and (mem["mute"] or mem["route"] or mem["level"] not in (None, 100)))


def make_app(name, ak, icon, binary, running, secs, primary, device_names, *, phone=False, words=()):
    sec = secs[primary]
    app = {"app": name, "app_key": ak, "icon": icon, "binary": binary, "running": running, "kind": primary,
           "level": sec["level"], "mute": sec["mute"], "mixed": sec["mixed"], "chosen": sec["chosen"],
           "chosen_missing": sec["chosen_missing"], "effective": sec["effective"], "streams": sec["streams"],
           "remembered": sec["remembered"], "wp_key": sec["wp_key"],
           "scope_note": f"Changes only {name}, not the master volume or other apps"}
    if app["remembered"]:
        app["remembered"]["route_exists"] = (app["remembered"]["route"] in device_names) if app["remembered"]["route"] else None
    other = RECORDING if primary == PLAYBACK else PLAYBACK
    if other in secs and other == RECORDING:
        rec = dict(secs[other])
        if rec["remembered"]:
            rec["remembered"] = dict(rec["remembered"], route_exists=(rec["remembered"]["route"] in device_names) if rec["remembered"]["route"] else None)
        app["recording"] = rec
    app["phone"] = phone
    if phone and not sec["streams"] and app["level"] is None:
        app["level"], app["mute"] = 100, False
    app["set"] = any(chosen_for(side["remembered"]) for side in secs.values())
    app["_secs"], app["_words"] = secs, set(words)
    return app


def read_state():
    g = Graph(pw_dump())
    devices, others = build_devices(g)
    memory = read_memory()
    phones = connected_phones(g)
    streams = build_streams(g, devices, memory, phones)
    apps = build_apps(streams, memory, devices, phones)
    calls = phone_calls() if phones else {}
    for app in apps:
        if app["phone"]:
            app["calls"] = calls.get(address_of(app["_secs"][PLAYBACK]["wp_key"]))
    # An HDMI socket with nothing in it is no place to play, unless something is playing there anyway.
    used = {s["effective"] for s in streams} | {g.default("default.audio.sink")}
    away = [d for d in devices if d["kind"] == "output" and d["empty"] and d["name"] not in used]
    devices = [d for d in devices if d not in away]
    tell_apart(devices)
    for d in away:
        d["label"] = "HDMI or DisplayPort" if d["type"] == "display" else d["label"]
    for d in devices + others:
        d["about"] = about(d)
        d["scope_note"] = f"Changes everything playing on {d['label']}" if d["kind"] == "output" \
            else f"Changes everything {d['label']} hears"
        d.pop("_hardware")
    names = {d["name"] for d in devices}
    defaults = {}
    for kind, key in (("output", "sink"), ("input", "source")):
        eff = g.default(f"default.audio.{key}")
        cfg = g.default(f"default.configured.audio.{key}")
        chosen = cfg or eff
        defaults[kind] = {"chosen": chosen, "effective": eff, "chosen_set": bool(cfg),
                          "chosen_exists": bool(chosen and chosen in names)}
    overrides = list_overrides()
    st = {"schema": 1, "title": title(), "default": defaults, "devices": devices, "other_mics": others, "apps": apps,
          "streams": [{k: v for k, v in s.items() if not k.startswith("_")} for s in streams],
          "overrides": overrides, "_graph": g, "_away": away}
    for kind in defaults:
        defaults[kind].update(default_line(st, kind))
    # What to call the devices that are chosen somewhere and not here now.
    wanted = {d["chosen"] for d in defaults.values()} | {r["device"] for r in overrides}
    for app in apps:
        for sec in app["_secs"].values():
            wanted |= {sec["chosen"], (sec["remembered"] or {}).get("route")}
    st["gone"] = {name: label_for(st, name) for name in wanted if name and name not in names}
    return st


def default_line(st, kind):
    """One sentence when sound isn't going where the person chose. "calm" when that is just how a headphone jack works."""
    d = st["default"][kind]
    if not d["chosen"] or not d["effective"] or d["chosen"] == d["effective"]:
        return {"line": None, "calm": False}
    chosen, now_on = label_for(st, d["chosen"]), next((x for x in st["devices"] if x["name"] == d["effective"]), None)
    here = now_on["label"] if now_on else label_for(st, d["effective"])
    if kind == "input":
        line = f"{chosen} isn't connected, so apps listen through {here}."
    elif d["chosen_exists"]:
        line = f"You picked {chosen}, but sound is going to {here}. Pick it again to switch."
    elif now_on and now_on["about"] == "In the headphone jack" and chosen == built_in_speakers():
        be, it = ("is", "it") if now_on["type"] == "headset" else ("are", "them")
        return {"line": f"Your {here.lower()} {be} plugged in, so sound goes there. Unplug {it} to go back to the {chosen.lower()}.", "calm": True}
    elif any(x["name"] == d["chosen"] for x in st["_away"]):
        line = f"Nothing is plugged into {chosen}, so sound goes to {here}."
    else:
        line = f"{chosen} isn't connected, so sound goes to {here}."
    return {"line": line[0].upper() + line[1:], "calm": False}


def public(state):
    out = {k: v for k, v in state.items() if not k.startswith("_")}
    for key in ("devices", "other_mics"):
        out[key] = [d for d in state[key] if not d.get("hidden")]
    out["apps"] = [{k: v for k, v in a.items() if not k.startswith("_")} for a in state["apps"]]
    return out


# ---------------------------------------------------------------- resolving words

FILLER = {"my", "the", "a", "an", "to", "on", "through", "please", "use", "of", "output", "input", "device", "sound", "audio"}
TYPE_WORDS = {"headset": ("headset", "headphones"), "headphones": ("headset", "headphones"), "headphone": ("headset", "headphones"),
              "speakers": ("speakers",), "speaker": ("speakers",), "hdmi": ("display",), "tv": ("display",),
              "monitor": ("display",), "display": ("display",), "mic": ("microphone",), "microphone": ("microphone",)}
MIC_WORDS = {"mic", "microphone", "input", "recording"}


def listing(devices):
    return ", ".join(f"{d['label']}" for d in devices) or "nothing"


def find_device(devices, text, kind=None, what="device"):
    """Resolve fuzzy words to exactly one device or raise a plain sentence (exit 2)."""
    raw = " ".join(text.split()) if isinstance(text, str) else " ".join(text)
    t = raw.casefold()
    all_words = re.findall(r"[a-z0-9]+", t)
    pool = [d for d in devices if kind is None or d["kind"] == kind]
    if kind is None:
        want_input = bool(MIC_WORDS & set(all_words))
        pool_first = [d for d in pool if (d["kind"] == "input") == want_input]
        pools = [pool_first, pool]
    else:
        pools = [pool]
    for pl in pools:
        for d in pl:
            if t in (d["name"].casefold(), d["label"].casefold()):
                return d
    for pl in pools:
        words = [w for w in all_words if w not in FILLER]
        types = [w for w in words if w in TYPE_WORDS]
        if types:
            wanted = set(TYPE_WORDS[types[0]])
            cands = [d for d in pl if d["type"] in wanted]
            rest = [w for w in words if w not in TYPE_WORDS]
            if cands:
                narrowed = [d for d in cands if all(w in (d["label"] + " " + d["name"]).casefold() for w in rest)] if rest else cands
                said = [d for d in narrowed if types[0].rstrip("s") in d["label"].casefold()]
                if len(narrowed) == 1 or len(said) == 1:      # "the speakers" are the ones called that, not a dock's
                    return (said or narrowed)[0]
                if len(narrowed) > 1:
                    raise MixerError(f"\"{raw}\" fits more than one {what}: {listing(narrowed)}. Say which one, for example "
                                     f"\"{narrowed[0]['label']}\".", 2)
        subs = [d for d in pl if t and (t in d["label"].casefold() or t in d["name"].casefold())]
        if not subs and words:
            subs = [d for d in pl if all(w in (d["label"] + " " + d["name"]).casefold() for w in words)]
        if len(subs) == 1:
            return subs[0]
        if len(subs) > 1:
            raise MixerError(f"\"{raw}\" fits more than one {what}: {listing(subs)}. Say which one.", 2)
    raise MixerError(f"I can't find {'an' if what[0] in 'aeiou' else 'a'} {what} called \"{raw}\". These exist: {listing(pool)}.", 2)


def find_output(st, text):
    try:
        return find_device(st["devices"], text, "output", "output device")
    except MixerError as err:
        if "more than one" not in err.message:
            for d in st["_away"]:
                try:
                    find_device([d], text, "output")
                except MixerError:
                    continue
                raise MixerError(f"Nothing is plugged into {d['label']} right now, so sound can't go there.", 2) from err
        raise


def find_app(apps, text, kind=None):
    raw = " ".join(text.split()) if isinstance(text, str) else " ".join(text)
    t = re.sub(r"^(my|the)\s+", "", raw.casefold()).strip()
    pool = [a for a in apps if kind is None or kind in a["_secs"]]
    names = lambda lst: ", ".join(a["app"] for a in lst) or "no apps"
    if t in PHONE_WORDS:
        phones = [a for a in pool if a["phone"]]
        if len(phones) == 1:
            return phones[0]
        raise MixerError(f"More than one phone is connected: {names(phones)}. Say which one." if phones else
                         "No phone is connected to play its sound here.", 2)

    def fields(a):
        return {a["app_key"], str(a.get("binary") or "").casefold(), str(a.get("icon") or "").casefold()} | a["_words"]
    exact = [a for a in pool if t in fields(a)]
    if len(exact) == 1:
        return exact[0]
    subs = exact or [a for a in pool if t and any(t in f for f in fields(a) if f)]
    if len(subs) == 1:
        return subs[0]
    if len(subs) > 1:
        raise MixerError(f"\"{raw}\" fits more than one app: {names(subs)}. Say which one.", 2)
    raise MixerError(f"I don't know an app called \"{raw}\". Apps the mixer knows: {names(pool)}. "
                     "An app shows up once it has played something.", 2)


def parse_level(text):
    t = re.sub(r"[%]|percent|\bto\b|\bat\b", " ", text.casefold()).strip()
    if not re.fullmatch(r"\d+(\.\d+)?", t):
        raise MixerError(f"\"{text}\" is not a level. Use a number from 0 to {MAX_PCT}, or up or down.", 2)
    value = round(float(t))
    if value > MAX_PCT:
        raise MixerError(f"Levels go from 0 to {MAX_PCT} percent; {value} is too high.", 2)
    return value


def split_level(words):
    """('firefox', 80) | ('firefox', ('up', 10)) from the tail of a sentence's words."""
    w = [x for x in words if x.casefold() not in ("percent", "%")]
    w = [x.rstrip("%") for x in w if x.rstrip("%")]
    if not w:
        raise MixerError("Say a level (0 to 150) or up or down.", 2)

    def head(n):
        h = list(w[:n])
        while h and h[-1].casefold() in ("to", "at", "by"):
            h.pop()
        return h
    low = [x.casefold() for x in w]
    if low[-1] in ("up", "down"):
        return head(-1), (low[-1], STEP)
    if len(w) >= 2 and low[-2] in ("up", "down") and re.fullmatch(r"\d+", low[-1]):
        return head(-2), (low[-2], int(low[-1]))
    return head(-1), parse_level(w[-1])


def next_level(cur, change, cap=MAX_PCT):
    """Absolute level, or relative from cur. Relative up never crosses 100 unless already above it."""
    if isinstance(change, int):
        return change
    direction, step = change
    cur = cur or 0
    if direction == "down":
        return max(0, cur - step)
    if cur > 100:
        return min(cap, cur + step)
    return min(100, cur + step)


def split_onoff(words):
    low = [x.casefold() for x in words]
    if low and low[-1] in ("on", "off", "toggle"):
        return words[:-1], low[-1]
    raise MixerError("Say on, off or toggle.", 2)


def is_default_word(text):
    return bool(re.fullmatch(r"(the |my )?(system |sound )?default( output| input| device| sound)?|follow(s)? the default", text.casefold().strip()))


# ---------------------------------------------------------------- the pieces that change things

class Ghost:
    """A silent stream that only exists so WirePlumber will load, take and save one app's memory.

    node.autoconnect=false: it is never linked to anything, so it cannot make noise or wake a device."""

    def __init__(self, app, wp_kind_id, kind):
        self.app, self.kind = app, kind
        props = ['mixer.ghost = true', 'node.autoconnect = false', 'media.name = "Mixer setting"',
                 f'{"application.id" if wp_kind_id else "application.name"} = {json.dumps(app)}']
        if wp_kind_id:
            props.append(f"application.name = {json.dumps(app)}")
        self.argv = ["pw-cat", "-p" if kind == PLAYBACK else "-r", "--raw", "--rate", "48000", "--channels", "2",
                     "--format", "s16", "-P", "{ " + " ".join(props) + " }", "-"]
        self.proc = None
        self.id = None

    def __enter__(self):
        src = open("/dev/zero", "rb") if self.kind == PLAYBACK else subprocess.DEVNULL
        try:
            self.proc = subprocess.Popen(self.argv, stdin=src, stdout=subprocess.DEVNULL if self.kind == PLAYBACK else open("/dev/null", "wb"),
                                         stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            raise MixerError("pw-cat is not installed, so the mixer cannot set an app that is not playing.")
        end = time.monotonic() + VERIFY_SECONDS
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                break
            for o in pw_dump():
                p = (o.get("info") or {}).get("props") or {}
                if o.get("type", "").endswith("Node") and p.get("mixer.ghost") and p.get("object.id") is not None \
                        and (p.get("application.id") or p.get("application.name")) == self.app:
                    self.id = o["id"]
                    return self
            time.sleep(0.1)
        self.__exit__()
        raise MixerError(f"I could not reach {self.app}'s saved settings through the audio service. Nothing was changed.")

    def __exit__(self, *exc):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        return False

    def settle(self, key):
        """Wait until WirePlumber has applied what it remembers to this stream, so our change is the last word."""
        end = time.monotonic() + 2.5
        while time.monotonic() < end:
            mem = read_memory().get(key)
            g = Graph(pw_dump())
            node = g.nodes.get(self.id)
            if not node:
                return
            ok = True
            if mem and mem["level"] is not None:
                ok = ok and pct_of(props_param(node).get("channelVolumes")) == mem["level"]
            if mem and mem["route"]:
                ok = ok and ("target.object" in g.meta.get(self.id, {}) or not any(mem["route"] == n["info"]["props"].get("node.name") for n in g.nodes.values()))
            if ok:
                return
            time.sleep(0.1)


def set_props(node_id, volumes=None, mute=None, channels=2):
    bits = []
    if volumes is not None:
        bits.append("channelVolumes: [ " + ", ".join(f"{v:.6f}" for v in volumes) + " ]")
    if mute is not None:
        bits.append("mute: " + ("true" if mute else "false"))
    p = run(["pw-cli", "set-param", str(node_id), "Props", "{ " + ", ".join(bits) + " }"])
    if p.returncode:
        raise MixerError("The audio service refused the change: " + (p.stderr.strip() or "no reason given") + ".")


def meta_set(subject, key, value, typ="Spa:Id"):
    p = run(["pw-metadata", "-n", "default", str(subject), key, str(value), typ])
    if p.returncode:
        raise MixerError("The audio service refused the change: " + (p.stderr.strip() or "no reason given") + ".")


def meta_delete(subject, key):
    run(["pw-metadata", "-n", "default", "-d", str(subject), key])


def wait_for(check, seconds):
    """Poll check() until it returns a truthy value or time runs out; returns the last value."""
    end = time.monotonic() + seconds
    while True:
        val = check()
        if val or time.monotonic() >= end:
            return val
        time.sleep(0.12)


def fresh_app(ak, kind):
    st = read_state()
    for a in st["apps"]:
        if a["app_key"] == ak and kind in a["_secs"]:
            return st, a, a["_secs"][kind]
    return st, None, None


def memory_of(key):
    return read_memory().get(key) if key else None


# ---------------------------------------------------------------- app level and mute

def app_target(st, name_word, kind):
    a = find_app(st["apps"], name_word, kind)
    return a, a["_secs"][kind]


def op_app_level(st, app_word, change, kind=PLAYBACK):
    app, sec = app_target(st, app_word, kind)
    cur = sec["level"]
    new = next_level(cur, change)
    undo = {"app": app["app"], "level": cur}
    if sec["streams"]:
        live = sec["streams"]
        for s in live:
            node = st["_graph"].nodes[s["id"]]
            n = len(props_param(node).get("channelVolumes") or [0, 0])
            set_props(s["id"], [linear(new)] * n)

        def check():
            _, a, sc = fresh_app(app["app_key"], kind)
            return sc and sc["streams"] and all(abs((s["level"] or 0) - new) <= 1 for s in sc["streams"])
        if not wait_for(check, VERIFY_SECONDS):
            raise MixerError(f"I asked for {app['app']} at {new}% but the audio service did not take it. Nothing else was changed.")
        saved = wait_for(lambda: (memory_of(sec["wp_key"]) or {}).get("level") is not None
                         and abs(memory_of(sec["wp_key"])["level"] - new) <= 1, SAVE_SECONDS)
        where = f" on {label_for(st, app['_secs'][kind]['effective'] or sec['chosen'])}" if (sec["effective"] or sec["chosen"]) else ""
        msg = f"{app['app']} is now at {new}%{where}."
        if new > 100:
            msg += " That is above 100%, so it can sound distorted."
        msg += (" It will start at this level next time too." if saved else " I could not confirm it will keep this level next time.")
        msg += " The master volume and other apps are unchanged."
        return {"ok": True, "message": msg, "app": app["app"], "level": new, "remembered": bool(saved), "undo": undo}
    return silent_change(st, app, kind, sec, undo, level=new, change_label=f"{new}%")


def op_phone_calls(app, how):
    """Stop and Allow on a phone's row: its calls, and Siri, stay on it or come here with this PC's mic."""
    if not app["calls"]:
        raise MixerError("Bluetooth isn't answering, so I can't change that. Try again in a moment.")
    before, address = app["calls"]["here"], address_of(app["_secs"][PLAYBACK]["wp_key"])
    here = not before if how == "toggle" else how == "off"
    done = run(["noctalia", "msg", "bluetooth-access", address.replace("_", ":"), "mic", "on" if here else "off"])
    if done.returncode or not wait_for(lambda: phone_calls().get(address, {}).get("here") == here, VERIFY_SECONDS):
        raise MixerError(f"I asked Bluetooth to change what {app['app']} does with its calls, but it did not take it.")
    what = "Calls and Siri" if app["calls"]["siri"] else "Calls"
    return {"ok": True, "message": f"{what} on {app['app']} come here, with this PC’s mic." if here else f"{what} stay on {app['app']}.",
            "app": app["app"], "mute": not here, "undo": {"app": app["app"], "mute": not before}}


def op_app_mute(st, app_word, how, kind=PLAYBACK):
    app, sec = app_target(st, app_word, kind)
    if app["phone"] and kind == RECORDING:
        return op_phone_calls(app, how)
    cur = bool(sec["mute"])
    new = (not cur) if how == "toggle" else (how == "on")
    undo = {"app": app["app"], "mute": cur}
    if sec["streams"]:
        for s in sec["streams"]:
            set_props(s["id"], mute=new)

        def check():
            _, a, sc = fresh_app(app["app_key"], kind)
            return sc and sc["streams"] and all(s["mute"] == new for s in sc["streams"])
        if not wait_for(check, VERIFY_SECONDS):
            raise MixerError(f"I asked for {app['app']} to be {'muted' if new else 'unmuted'} but the audio service did not take it.")
        wait_for(lambda: (memory_of(sec["wp_key"]) or {}).get("mute") == new, SAVE_SECONDS)
        message = f"{app['app']} is {'muted' if new else 'no longer muted'}. Other apps and the master volume are unchanged."
        return {"ok": True, "message": message, "app": app["app"], "mute": new, "undo": undo}
    return silent_change(st, app, kind, sec, undo, mute=new, change_label="muted" if new else "unmuted")


def silent_change(st, app, kind, sec, undo, level=None, mute=None, route="keep", change_label=""):
    """The app is not playing: change what WirePlumber will give its next stream, through a silent ghost stream."""
    if not sec["remembered"] and not app["phone"]:
        raise MixerError(f"{app['app']} isn't playing and the audio service has no saved settings for it yet, so there is nothing "
                         f"to change. Play something in {app['app']} once and ask again.", 2)
    if not KEY_RE.match(sec["wp_key"] or ""):
        raise MixerError(f"{app['app']} isn't playing and I can't tell which saved entry is its own. Play something in it and ask again.", 2)
    ok = all([change_saved(key, kind, level, mute, route) for key in [sec["wp_key"], *sec.get("also", [])]])
    if not ok:
        raise MixerError(f"I set {app['app']} but could not confirm that the audio service saved it, so I won't say it will stick.")
    return {"ok": True, "message": f"{app['app']} isn't playing right now. This applies the next time {app['app']} plays.",
            "app": app["app"], "applies_next_time": True, "level": level, "mute": mute, "undo": undo}


def change_saved(key, kind, level, mute, route):
    m = KEY_RE.match(key)
    with Ghost(m.group(3), m.group(2) == "id", kind) as ghost:
        ghost.settle(key)
        g = Graph(pw_dump())
        node = g.nodes[ghost.id]
        n = len(props_param(node).get("channelVolumes") or [0, 0])
        if level is not None or mute is not None:
            set_props(ghost.id, [linear(level)] * n if level is not None else None, mute)
        if route != "keep":
            apply_route(g, ghost.id, route)

        def saved():
            mem = memory_of(key) or {}
            return ((level is None or (mem.get("level") is not None and abs(mem["level"] - level) <= 1))
                    and (mute is None or mem.get("mute") == mute)
                    and (route == "keep" or mem.get("route") == (route or None)))
        return wait_for(saved, SAVE_SECONDS)


def label_for(st, name):
    if not name:
        return "the default output"
    for d in st["devices"] + st.get("_away", []):
        if d["name"] == name:
            return d["label"]
    return humanize(name)


# ---------------------------------------------------------------- moving an app

def apply_route(g, node_id, device):
    """Pin one stream to a device (a name) or let it follow the default (None). WirePlumber saves it as the app's memory."""
    meta = g.meta.get(node_id, {})
    if device is None:
        for key in ("target.node", "target.object"):   # last event wins: the object key is the one WirePlumber reads
            if key in meta:
                meta_delete(node_id, key)
        return
    node = next((n for n in g.nodes.values() if n["info"]["props"].get("node.name") == device
                 and n["info"]["props"].get("media.class", "").startswith("Audio/")), None)
    if not node:
        raise MixerError(f"{humanize(device)} is not connected right now, so nothing can play on it.", 2)
    if "target.node" in meta:
        meta_delete(node_id, "target.node")
    meta_set(node_id, "target.object", node["info"]["props"]["object.serial"])


def op_move_core(app_word_or_app, device_name, kind=PLAYBACK, st=None):
    """Move every stream of an app (or, with none running, its saved route). device_name None = follow the default.
    Returns before/after facts. Does NOT touch overrides (the caller decides)."""
    st = st or read_state()
    if isinstance(app_word_or_app, dict):
        app = app_word_or_app
    else:
        app = find_app(st["apps"], app_word_or_app, kind)
    sec = app["_secs"].get(kind)
    if not sec:
        raise MixerError(f"{app['app']} has no {'sound' if kind == PLAYBACK else 'recording'} the mixer knows about.", 2)
    other_before = {(s["id"]): (s["chosen"], s["effective"]) for s in st["streams"]
                    if s["app_key"] != app["app_key"] and s["id"] in {x["id"] for x in st["streams"]}}
    default_before = (st["default"]["output"]["effective"], st["default"]["input"]["effective"])
    before = {"chosen": [s["chosen"] for s in sec["streams"]], "remembered": (sec["remembered"] or {}).get("route")}
    key = sec["wp_key"]
    if sec["streams"]:
        for s in sec["streams"]:
            apply_route(st["_graph"], s["id"], device_name)
        # a pinned device that is gone can leave WirePlumber's own memory stale; clear it the hard way if so
        want = device_name

        def route_ok():
            return (memory_of(key) or {}).get("route") == want
        if not wait_for(route_ok, SAVE_SECONDS) and device_name is None and (memory_of(key) or {}).get("route"):
            for s in sec["streams"]:
                meta_set(s["id"], "target.object", 2147483000)   # no such object: WirePlumber saves "no target", then we unpin
                meta_delete(s["id"], "target.object")
        saved = bool(wait_for(route_ok, SAVE_SECONDS))
        ok = wait_for(lambda: verify_move(app["app_key"], kind, device_name, other_before, default_before), VERIFY_SECONDS)
        if not ok:
            raise MixerError(f"I asked for {app['app']} to {'follow the default' if device_name is None else 'play on ' + humanize(device_name)} "
                             "but the audio graph does not show it, so I am not calling it done.")
        running = True
    else:
        if not sec["remembered"] and not KEY_RE.match(key or ""):
            raise MixerError(f"{app['app']} isn't playing and the audio service has no saved settings for it yet. "
                             f"Play something in {app['app']} once and ask again.", 2)
        silent_change(st, app, kind, sec, {}, route=device_name)
        saved, running = True, False
    return {"app": app, "app_key": app["app_key"], "kind": kind, "device": device_name, "before": before,
            "remembered_saved": saved, "running": running}


def verify_move(ak, kind, device, other_before, default_before):
    st = read_state()
    app = next((a for a in st["apps"] if a["app_key"] == ak), None)
    sec = app and app["_secs"].get(kind)
    if not sec or not sec["streams"]:
        return False
    want_eff = device or st["default"]["output" if kind == PLAYBACK else "input"]["effective"]
    for s in sec["streams"]:
        if s["chosen"] != device or s["effective"] != want_eff:
            return False
    for s in st["streams"]:
        if s["id"] in other_before and s["app_key"] != ak and (s["chosen"], s["effective"]) != other_before[s["id"]]:
            return False
    return (st["default"]["output"]["effective"], st["default"]["input"]["effective"]) == default_before


def op_move(app_word, device_word, recording=False):
    kind = RECORDING if recording else PLAYBACK
    st = read_state()
    app = find_app(st["apps"], app_word, kind)
    to_default = is_default_word(device_word)
    device = None if to_default else find_device(st["devices"], device_word, "input", "microphone") if recording \
        else find_output(st, device_word)
    res = change_route(st, app, kind, device["name"] if device else None)
    res["undo"] = res.pop("before")
    res["undo"]["app"] = app["app"]
    res.pop("app")
    default_label = label_for(st, st["default"]["input" if recording else "output"]["effective"])
    thing = "microphone" if recording else "output"
    if device is None:
        res["message"] = f"{app['app']} follows the default {thing} again ({default_label})."
        if not res["remembered_saved"]:
            res["message"] += " I could not confirm the audio service forgot the old choice."
    else:
        verb = "records from" if recording else "now plays on"
        if res["running"]:
            tail = ", and will keep using it next time. Other apps and the default are unchanged." if res["remembered_saved"] \
                else ". I could not confirm that it will keep using it next time. Other apps and the default are unchanged."
            res["message"] = f"{app['app']} {verb} {device['label']}{tail}"
        else:
            res["message"] = (f"{app['app']} isn't {'playing' if not recording else 'recording'} right now; its next "
                              f"{'sound' if not recording else 'recording'} will go to {device['label']}.")
    res["ok"] = True
    return res


# ---------------------------------------------------------------- devices: defaults, volume, mute

def sink_or_source(dev):
    return "sink" if dev["kind"] == "output" else "source"


def op_default(which, device_word, *, review=None):
    if which not in ("output", "input"):
        raise MixerError("Say output or input.", 2)
    st = read_state()
    dev = find_microphone(st, device_word) if which == "input" else find_output(st, device_word)
    prev = st["default"][which]["chosen"]
    if review is not None:
        review(st, dev)
    if dev.get("key"):
        tell_microphones(use=dev["key"])
        if not wait_for(lambda: in_use(dev), VERIFY_SECONDS):
            raise MixerError(f"I asked for the {dev['label']} but the audio service still reports something else.")
        return {"ok": True, "device": dev["name"], "message": hears(dev), "undo": {"which": which, "previous": prev}}
    p = run(["pactl", f"set-default-{sink_or_source(dev)}", dev["name"]])
    if p.returncode:
        raise MixerError(f"The audio service would not make {dev['label']} the default: {p.stderr.strip() or 'no reason given'}.")

    def check():
        d = read_state()["default"][which]
        return d["chosen"] == dev["name"] and d["effective"] == dev["name"]
    if not wait_for(check, VERIFY_SECONDS):
        raise MixerError(f"I asked for {dev['label']} to be the default {which} but the audio service still reports something else.")
    return {"ok": True, "device": dev["name"], "message": hears(dev) if which == "input" else
            f"{dev['label']} is now the default {which}. Apps that follow the default switch with it.",
            "undo": {"which": which, "previous": prev}}


def hears(dev):
    return f"Big Bro and every app now listen through the {dev['label']}."


def mic_key(dev):
    """What stays the same about a microphone. One device can be the built-in one now and the headset's in a moment."""
    return dev.get("key") or dev["name"]


def current_microphone(st):
    return next((d for d in st["devices"] if d["kind"] == "input" and d["name"] == st["default"]["input"]["effective"]), None)


def in_use(dev):
    now_on = current_microphone(read_state())
    return now_on and mic_key(now_on) == mic_key(dev)


def find_microphone(st, words):
    """Any microphone that can be used now, by name, by kind or by its key."""
    pool = [d for d in st["devices"] + st["other_mics"] if d["kind"] == "input" and not d.get("empty")]
    if exact := [d for d in pool if words == mic_key(d)]:
        return exact[0]
    if re.sub(r"[^a-z]", "", words.casefold()) in ("builtin", "laptop", "internal", "laptops", "computer", "computers"):
        words = BUILT_IN_MIC
    return find_device(pool, words, "input", "microphone")


def op_jack(word):
    """What is in the headphone jack, when the jack can't tell. The answer is kept for this computer's jack."""
    answer = {"headset": "headset", "headphones": "headphones"}.get(word)
    if not answer:
        raise MixerError("Say headset or headphones.", 2)
    jacks = [j for j in microphones(Graph(pw_dump())).get("jacks", []) if j["plugged"]]
    jack = next((j for j in jacks if j["ask"]), jacks[0] if jacks else None)
    if not jack:
        raise MixerError("Nothing is plugged into the headphone jack.")
    tell_microphones(card=jack["card"], answer=answer)

    def heard():
        told = next((j for j in microphones(Graph(pw_dump())).get("jacks", []) if j["card"] == jack["card"]), {})
        return told.get("answer") == answer and (answer != "headset" or told.get("there"))
    if not wait_for(heard, VERIFY_SECONDS):
        raise MixerError("The audio service didn’t take that answer. Unplug it, plug it back in and try again.")
    if answer == "headset":
        wait_for(lambda: in_use(jack), VERIFY_SECONDS)
    return {"ok": True, "message": microphone("which")["message"]}


def restore_automatic_output(*, review):
    """Return control of playback to WirePlumber. Leave its input preference alone."""
    review(read_state())
    meta_delete(0, "default.configured.audio.sink")

    def automatic():
        output = read_state()["default"]["output"]
        return not output["chosen_set"] and output["chosen_exists"]
    if not wait_for(automatic, VERIFY_SECONDS):
        raise MixerError("I couldn’t confirm automatic speaker selection.")


def op_volume(device_word, change, *, review=None):
    st = read_state()
    dev = resolve_device_any(st, device_word)
    if review is not None:
        review(st, dev)
    cur = dev["volume"] or 0
    new = next_level(cur, change)
    p = run(["pactl", f"set-{sink_or_source(dev)}-volume", dev["name"], f"{new}%"])
    if p.returncode:
        raise MixerError(f"The audio service would not change {dev['label']}: {p.stderr.strip() or 'no reason given'}.")

    def check():
        d = next((x for x in read_state()["devices"] if x["name"] == dev["name"]), None)
        return d and d["volume"] is not None and abs(d["volume"] - new) <= 1
    if not wait_for(check, VERIFY_SECONDS):
        raise MixerError(f"I asked for {dev['label']} at {new}% but it did not take.")
    msg = f"{dev['label']} is now at {new}%. App levels are unchanged."
    if new > 100:
        msg += " That is above 100%, so it can sound distorted."
    return {"ok": True, "device": dev["name"], "level": new, "message": msg, "undo": {"device": dev["name"], "level": cur}}


def resolve_device_any(st, word):
    if is_default_word(word) or word.casefold().strip() in ("everything", "all", "master", "main"):
        name = st["default"]["output"]["effective"]
        dev = next((d for d in st["devices"] if d["name"] == name), None)
        if dev:
            return dev
        raise MixerError("There is no default output right now.", 2)
    return find_device(st["devices"], word, None, "device")


def op_mute(device_word, how, *, review=None):
    st = read_state()
    dev = resolve_device_any(st, device_word)
    if review is not None:
        review(st, dev)
    cur = bool(dev["mute"])
    new = (not cur) if how == "toggle" else (how == "on")
    p = run(["pactl", f"set-{sink_or_source(dev)}-mute", dev["name"], "1" if new else "0"])
    if p.returncode:
        raise MixerError(f"The audio service would not change {dev['label']}: {p.stderr.strip() or 'no reason given'}.")
    if not wait_for(lambda: next((x for x in read_state()["devices"] if x["name"] == dev["name"]), {}).get("mute") == new, VERIFY_SECONDS):
        raise MixerError(f"I asked for {dev['label']} to be {'muted' if new else 'unmuted'} but it did not take.")
    return {"ok": True, "device": dev["name"], "mute": new,
            "message": f"{dev['label']} is {'muted' if new else 'no longer muted'}.", "undo": {"device": dev["name"], "mute": cur}}


# ---------------------------------------------------------------- reading back in words

def microphone(action, previous=None):
    """Keep Off through input changes. Only a mute edge on the same live
    default counts as the hardware key. Never unmute a device on discovery."""
    marker = state_dir() / "microphone-off"
    if action == "off":
        atomic_write(marker, "off\n")
    st = read_state()
    told = microphones(st["_graph"])
    inputs = [d for d in st["devices"] if d["kind"] == "input"]
    current = current_microphone(st)
    if action == "on" and not current:
        raise MixerError("Connect a microphone first.")
    if action == "sync" and current and previous == str(current["serial"]):
        # The shell saw a confirmed mute on this same default before the event.
        if not current["mute"]:
            marker.unlink(missing_ok=True)
    if (action == "sync" and current and current["mute"] and not marker.exists()
            and previous == f'on-{current["serial"]}'):
        atomic_write(marker, "off\n")

    def exact(expected):
        def verify(st, dev):
            if (dev["kind"] != "input" or dev["name"] != expected["name"]
                    or dev["serial"] != expected["serial"]
                    or (action == "on" and st["default"]["input"]["effective"] != dev["name"])):
                raise MixerError("The microphone changed. Check the selected input and try again.")
        return verify

    if action == "on":
        op_mute(current["name"], "off", review=exact(current))
        marker.unlink(missing_ok=True)
        current["mute"] = False
    elif action != "which" and marker.exists():
        for dev in sorted(inputs, key=lambda d: d is not current):
            if not dev["mute"]:
                op_mute(dev["name"], "on", review=exact(dev))
                dev["mute"] = True
    muted = not current or current["mute"]
    apps = sorted({s["app"] for s in st["streams"] if s["kind"] == RECORDING})
    message = ("All connected microphones are muted for every app." if muted else
               f"{current['label']} is on. Other inputs keep their mute settings.")
    if muted and not marker.exists():
        message = "The default input is muted." if current else "No default microphone selected."
    if not inputs:
        message = "No microphone connected. New microphones will be muted." if marker.exists() else "No microphone connected."
    ends = [d for d in inputs + st["other_mics"] if not d.get("hidden")]
    if action == "which" and current:
        message = f"Big Bro and every app listen through the {current['label']}." + (" It’s off right now." if muted else "")
        rest = [d["label"] for d in ends if d is not current]
        if rest:
            message += f" Also here: {', '.join(rest)}."
    if action in ("which", "sync") and any(jack["ask"] for jack in told.get("jacks", [])):
        message += " If your headset has a mic, " + ("pick it below." if action == "sync" else "say “my headset has a mic”.")
    return {"ok": True, "message": message, "mute": muted, "current": current,
            "inputs": ends, "apps": apps}


def describe_app(st, app):
    where = label_for(st, app["effective"]) if app["effective"] else None
    if app["running"]:
        level = f"{app['level']}%"
        extra = ""
        if app["mixed"]:
            extra = "; its sounds are at different levels, the loudest is shown"
        mute = " and muted" if app["mute"] else ""
        place = f" ({'playing' if app['kind'] == PLAYBACK else 'recording'} on {where})" if where else ""
        if app["level"] is not None and app["level"] > 100:
            extra += "; above 100% can sound distorted"
        return f"{app['app']} is at {level}{mute}{place}{extra}."
    rem = app["remembered"] or {}
    lvl = f" It will start at {rem['level']}%" if rem.get("level") is not None else ""
    route = f" on {label_for(st, rem['route'])}" if rem.get("route") else ""
    mute = ", muted" if rem.get("mute") else ""
    return f"{app['app']} isn't playing right now.{lvl}{route}{mute}." if lvl or route else f"{app['app']} isn't playing right now."


def op_level(app_word, recording=False):
    st = read_state()
    kind = RECORDING if recording else PLAYBACK
    app = find_app(st["apps"], app_word, kind)
    view = dict(app)
    if kind == RECORDING and kind != app["kind"]:
        view = dict(app, **{k: app["recording"][k] for k in ("level", "mute", "mixed", "chosen", "effective", "remembered")}, kind=RECORDING)
    return {"ok": True, "message": describe_app(st, view), "app": {k: v for k, v in view.items() if not k.startswith("_")}}


def op_route(app_word, recording=False):
    st = read_state()
    kind = RECORDING if recording else PLAYBACK
    app = find_app(st["apps"], app_word, kind)
    sec = app["_secs"][kind]
    rem = sec["remembered"] or {}
    if sec["streams"]:
        eff = label_for(st, sec["effective"]) if sec["effective"] else "nothing yet"
        if sec["chosen_missing"]:
            line = f"{app['app']} was set to {label_for(st, sec['chosen'])}, which is not connected, so it is playing on {eff} instead."
        elif sec["chosen"]:
            line = f"{app['app']} plays on {label_for(st, sec['chosen'])}."
        else:
            line = f"{app['app']} follows the default and plays on {eff}."
    else:
        line = f"{app['app']} isn't playing right now."
    if rem.get("route"):
        line += f" Its next sound will go to {label_for(st, rem['route'])}."
    elif sec["streams"] or rem:
        line += " Its next sound will follow the default."
    return {"ok": True, "message": line, "app": app["app"], "chosen": sec["chosen"], "chosen_missing": sec["chosen_missing"],
            "effective": sec["effective"], "remembered": sec["remembered"]}


# ---------------------------------------------------------------- temporary moves (overrides)

def overrides_path():
    return state_dir() / "overrides.json"


def validate_override(rec):
    if not isinstance(rec, dict) or rec["kind"] not in (PLAYBACK, RECORDING) or rec["status"] not in ("pending", "active", "ending"):
        raise ValueError
    if not all(isinstance(rec[key], str) for key in ("app", "app_key")):
        raise ValueError
    before = rec["before"]
    if not isinstance(before, dict) or not isinstance(before["chosen"], list):
        raise ValueError
    if any(d is not None and not isinstance(d, str) for d in [rec["device"], before["remembered"], *before["chosen"]]):
        raise ValueError
    if rec["status"] == "pending" and "id" not in rec:  # a manual replacement
        return
    if (not isinstance(rec["id"], str) or not re.fullmatch("[0-9a-f]{6,32}", rec["id"])
            or rec["unit"] != "bros-mixer-" + rec["id"]
            or not isinstance(rec["deadline"], int) or not 0 < rec["deadline"] < 253402300800
            or not rec["device"]):
        raise ValueError


def load_overrides():
    try:
        data = json.loads(overrides_path().read_text())
        if not isinstance(data, list):
            raise ValueError
        for rec in data:
            validate_override(rec)
        return data
    except FileNotFoundError:
        return []
    except (KeyError, OSError, ValueError) as err:
        raise MixerError("I cannot read the saved audio moves. Check overrides.json in the mixer state folder before trying again.") from err


def save_overrides(records):
    path = overrides_path()
    if records:
        atomic_write(path, json.dumps(records, indent=1) + "\n")
    else:
        path.unlink(missing_ok=True)
    # Sync the rename or removal as well as the contents written by atomic_write.
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def list_overrides():
    return [dict(r, ends_at=clock_text(r["deadline"])) for r in load_overrides() if r["status"] != "pending"]


def clock_text(epoch):
    return time.strftime("%-I:%M %p", time.localtime(epoch))


def bro_path():
    root = os.environ.get("HYPRBRO_ROOT") or str(HERE.parent)
    return str(Path(root) / "bin" / "bro")


def tool(envname, default):
    return os.environ.get(envname) or default


def arm_timer(rec, *, reconcile=False):
    cal = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(rec["deadline"]))
    argv = [tool("MIXER_SYSTEMD_RUN", "systemd-run"), "--user", f"--unit={rec['unit']}", f"--on-calendar={cal}",
            "--timer-property=AccuracySec=1s", "--timer-property=Persistent=false", "--collect"]
    if os.environ.get("HYPRBRO_STATE"):
        argv.append(f"--setenv=HYPRBRO_STATE={os.environ['HYPRBRO_STATE']}")
    argv += ["--", bro_path(), "mixer"]
    argv += ["reconcile"] if reconcile else ["expire", rec["id"]]
    p = run(argv, 15)
    if p.returncode:
        raise MixerError("I could not set the timer that puts things back: " + (p.stderr.strip() or "no reason given") + ".")


def retry_recovery():
    # The audio service can lag behind login. Coalesce retries in one transient
    # unit, which cannot schedule itself again while its own service is alive.
    try:
        arm_timer({"unit": "bros-mixer-recover", "deadline": int(now()) + 30}, reconcile=True)
    except MixerError as err:
        log_line(f"could not schedule recovery: {err.message}")


def stop_timer(rec):
    try:
        run([tool("MIXER_SYSTEMCTL", "systemctl"), "--user", "stop", rec["unit"] + ".timer"], 15)
    except MixerError:
        pass


def route_choices(sec):
    routes = {s["chosen"] for s in sec["streams"]}
    if sec["remembered"] or not routes:
        routes.add((sec["remembered"] or {}).get("route"))
    return routes


def override_app(st, rec):
    # With application.id, the saved entry may use a different name after
    # the last stream closes. Old records only carried the display name.
    kind = rec["kind"]
    matches = [a for a in st["apps"] if kind in a["_secs"] and
               (a["_secs"][kind]["wp_key"] == rec["wp_key"] if rec.get("wp_key") else a["app_key"] == rec["app_key"])]
    return matches[0] if len(matches) == 1 else None


def restore_route(rec, st):
    """Resume an interrupted rollback or expiry. A third destination belongs to the user."""
    kind = rec["kind"]
    app = override_app(st, rec)
    if not app:
        return "gone", None
    sec = app["_secs"][kind]
    before = rec["before"]
    target = before["remembered"] or next((c for c in before["chosen"] if c), None)
    if not route_choices(sec) <= {target, rec["device"]}:
        return "superseded", None
    if target and not any(d["name"] == target for d in st["devices"]):
        target = None
    result = op_move_core(app, target, kind, st)
    if not result["remembered_saved"]:
        raise MixerError(f"I could not verify the saved route for {app['app']}. Try putting your sound back again.")
    return "ended", target


def recover_pending():
    records = load_overrides()
    for item in list(records):
        if item["status"] != "pending":
            continue
        status, _ = restore_route(item, read_state())
        records.remove(item)
        save_overrides(records)
        if "id" in item:
            stop_timer(item)
        log_line(f"recovered interrupted move of {item['app']}: {status}")


def change_route(st, app, kind, target, timer=None, *, review=None):
    """The old record and timer stay authoritative until the replacement is verified and durable."""
    records = load_overrides()
    old = next((r for r in records if r["kind"] == kind and override_app(st, r) is app), None)
    if old is None and timer is None:
        return op_move_core(app, target, kind, st)
    sec = app["_secs"][kind]
    if len(route_choices(sec)) != 1:
        if old and not still_ours(st, old):
            # An outside change has already invalidated this override. Do not
            # strand a person who now wants to unify the app's routes manually.
            if timer is None:
                res = op_move_core(app, target, kind, st)
                save_overrides([r for r in records if r is not old])
                stop_timer(old)
                return res
        raise MixerError(f"{app['app']} has different audio routes. Choose one route for the app before starting a timed move.", 2)
    current = {"chosen": [s["chosen"] for s in sec["streams"]], "remembered": (sec["remembered"] or {}).get("route"),
               "default": st["default"]["input" if kind == RECORDING else "output"]["effective"]}
    pending = {"app": app["app"], "app_key": app["app_key"], "kind": kind, "device": target, "wp_key": sec["wp_key"]}
    if timer is not None:
        pending.update(timer)
        # A deliberate move made elsewhere since the old override is the new baseline.
        timer.update(pending, before=old["before"] if old and still_ours(st, old) else current, status="active")
        arm_timer(timer)
    pending.update(status="pending", before=current)
    try:
        save_overrides(records + [pending])
    except OSError:
        if timer:
            stop_timer(timer)
        raise

    submitted = False
    try:
        # Arming a timer can block. Never act on stale node IDs from before that call.
        fresh, live, side = fresh_app(app["app_key"], kind)
        if (not side or route_choices(side) != route_choices(sec)
                or side["wp_key"] != sec["wp_key"]):
            raise MixerError("The app's audio route changed. Check where it plays and try again.")
        if review is not None:
            review(fresh, live, target)
        submitted = True
        res = op_move_core(live, target, kind, fresh)
        if not res["remembered_saved"]:
            raise MixerError("I could not verify the saved audio route.")
        if timer and now() >= timer["deadline"]:
            raise MixerError("That move ran out of time. Try a longer duration.")
        save_overrides([r for r in records if r is not old] + ([timer] if timer else []))
    except (MixerError, OSError) as err:
        if review is not None and not submitted:
            # A stale card must never write a route, even through rollback.
            save_overrides(records)
            if timer:
                stop_timer(timer)
            raise
        try:
            recover_pending()
        except (MixerError, OSError) as recovery:
            raise MixerError(f"I could not finish the move or verify its return. Check where {app['app']} plays and try putting your sound back. {recovery}") from err
        raise
    if old:
        stop_timer(old)
        log_line(f"replaced {old['id']} {old['app']}")
    return res


def parse_duration(words):
    text = " ".join(words).casefold()
    text = re.sub(r"\bfor\b", " ", text)
    nums = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
            "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty five": 45, "fortyfive": 45, "sixty": 60, "ninety": 90}
    for w, n in sorted(nums.items(), key=lambda kv: -len(kv[0])):
        text = re.sub(rf"\b{w}\b", str(n), text)
    text = re.sub(r"\band\s+(a\s+)?half\b", " PLUSHALF ", text)
    text = re.sub(r"\bhalf\s+(an?\s+)?", "0.5 ", text)
    text = re.sub(r"\b(an|a)\s+(?=(hour|minute|min|second|sec)\b)", "1 ", text)
    units = {"h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600, "m": 60, "min": 60, "mins": 60, "minute": 60,
             "minutes": 60, "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1, "d": 86400, "day": 86400, "days": 86400}
    total = 0.0
    last = 0
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s|days?|d)\b", text):
        total += float(m.group(1)) * units[m.group(2)]
        last = units[m.group(2)]
    if "PLUSHALF" in text and last:
        total += 0.5 * last
    if total <= 0:
        raise MixerError(f"I did not understand how long \"{' '.join(words)}\" is. Try \"an hour\", \"90 minutes\" or \"30m\".", 2)
    if total < 5:
        raise MixerError("That is too short to be useful. Try a minute or more.", 2)
    if total > MAX_HOURS * 3600:
        raise MixerError(f"A temporary move can last up to {MAX_HOURS // 24} days. Use a plain move for longer.", 2)
    return int(round(total))


def op_override_start(app_word, device_word, duration_words, recording=False, *, review=None):
    kind = RECORDING if recording else PLAYBACK
    secs = parse_duration(duration_words)
    st = read_state()
    app = find_app(st["apps"], app_word, kind)
    if is_default_word(device_word):
        raise MixerError("A timed move needs a device to move to. Use a plain move to follow the default again.", 2)
    dev = find_device(st["devices"], device_word, "input", "microphone") if recording else find_output(st, device_word)
    if review is not None:
        review(st, app, dev["name"])
    t = int(now())
    rid = os.urandom(8).hex()
    rec = {"id": rid, "created": t, "deadline": t + secs, "unit": f"bros-mixer-{rid}"}
    res = change_route(st, app, kind, dev["name"], rec, review=review)
    before = rec["before"]
    log_line(f"start {rec['id']} {rec['app']} -> {dev['name']} until {clock_text(rec['deadline'])}")
    back_to = before_label(st, before, kind)
    msg = (f"{app['app']} plays on {dev['label']} until {clock_text(rec['deadline'])}, then goes back to {back_to}. "
           f"Say 'put my sound back' to end it now.")
    if not res["running"]:
        msg = (f"{app['app']} isn't playing right now; its next sound goes to {dev['label']} until {clock_text(rec['deadline'])}, "
               f"then goes back to {back_to}. Say 'put my sound back' to end it now.")
    return {"ok": True, "message": msg, "override": rec["id"], "deadline": rec["deadline"], "device": dev["name"],
            "timer_unit": rec["unit"], "undo": {"override": rec["id"]}, "remembered_saved": res["remembered_saved"]}


def before_label(st, before, kind):
    route = before.get("remembered")
    if route is None and before.get("chosen"):
        route = next((c for c in before["chosen"] if c), None)
    if route and any(d["name"] == route for d in st["devices"]):
        return label_for(st, route)
    return f"the default ({label_for(st, st['default']['input' if kind == RECORDING else 'output']['effective'])})"


def still_ours(st, rec):
    """Is the app's route still the override's device? Anything else means a person changed it."""
    app = override_app(st, rec)
    if not app:
        return None
    sec = app["_secs"][rec["kind"]]
    if (sec["remembered"] or {}).get("route") != rec["device"]:
        return False
    return all(s["chosen"] == rec["device"] for s in sec["streams"])


def op_expire(rec_id, reason="expired", *, review=None):
    records = load_overrides()
    rec = next((r for r in records if r["id"] == rec_id), None)
    if not rec:
        return {"ok": True, "message": "That temporary move is already over.", "noop": True}
    st = read_state()
    if review is not None:
        review(st, override_app(st, rec), rec["device"])
    ours = still_ours(st, rec)
    if rec["status"] == "ending" or ours:
        if rec["status"] != "ending":
            rec["status"] = "ending"
            save_overrides(records)
        status, target = restore_route(rec, st)
    else:
        status = "gone" if ours is None else "superseded"
    if status == "gone":
        text = f"{rec['app']} is not known to the mixer any more, so there was nothing to put back."
    elif status == "ended":
        text = f"{rec['app']} is back on {label_for(st, target) if target else 'the default (' + label_for(st, st['default']['output' if rec['kind'] == PLAYBACK else 'input']['effective']) + ')'}."
    else:
        text = f"{rec['app']} was moved by hand since, so I left its routing alone."
    save_overrides([r for r in records if r["id"] != rec_id])
    stop_timer(rec)
    log_line(f"{status} {rec['id']} {rec['app']} ({reason})")
    return {"ok": True, "message": text, "status": status, "override": rec_id}


def op_back(target=None):
    records = load_overrides()
    if not records:
        return {"ok": True, "message": "Nothing is moved right now. Everything is where you left it.", "ended": []}
    chosen = records
    if target and target.casefold() != "all":
        by_id = [r for r in records if r["id"] == target]
        if by_id:
            chosen = by_id
        else:
            st = read_state()
            app = find_app([a for a in st["apps"]], target)
            chosen = [r for r in records if override_app(st, r) is app]
            if not chosen:
                raise MixerError(f"{app['app']} has no temporary move. Moves in effect: {', '.join(r['app'] for r in records)}.", 2)
    results = [op_expire(r["id"], "back") for r in chosen]
    return {"ok": True, "message": " ".join(r["message"] for r in results), "ended": [r.get("override") for r in results],
            "statuses": [r.get("status") for r in results]}


def op_reconcile():
    """Session start: expire what is overdue, re-arm the rest (transient timers do not survive a reboot)."""
    records = load_overrides()
    if not records:
        return {"ok": True, "message": "", "armed": [], "expired": []}
    t = now()
    armed, expired, failures = [], [], []
    for rec in records:
        try:
            if rec["deadline"] <= t or rec["status"] == "ending":
                op_expire(rec["id"], "overdue at session start")
                expired.append(rec["id"])
                continue
            # The manager can outlive a shell restart. Never disarm a working timer.
            active = run([tool("MIXER_SYSTEMCTL", "systemctl"), "--user", "is-active", rec["unit"] + ".timer"])
            if active.returncode or active.stdout.strip() != "active":
                try:
                    arm_timer(rec)
                except MixerError:
                    # A move without a return timer must end early.
                    op_expire(rec["id"], "could not re-arm at session start")
                    expired.append(rec["id"])
                    failures.append(f"{rec['app']}'s return timer was unavailable, so its move ended early.")
                    continue
            armed.append(rec["id"])
        except (MixerError, OSError) as err:
            log_line(f"reconcile failed for {rec['id']}: {err}")
            failures.append(f"I could not verify the route for {rec['app']}. Check the mixer and try putting your sound back.")
    if failures:
        raise MixerError(" ".join(failures))
    return {"ok": True, "message": f"Re-armed {len(armed)}, ended {len(expired)}.", "armed": armed, "expired": expired}


def op_overrides():
    recs = list_overrides()
    if not recs:
        return {"ok": True, "message": "No temporary moves are active.", "overrides": []}
    lines = [f"{r['app']} is on {humanize(r['device'])} until {r['ends_at']} (id {r['id']})." for r in recs]
    return {"ok": True, "message": "\n".join(lines), "overrides": recs}


# ---------------------------------------------------------------- command line

def render_state(st):
    lines = [st["title"]]
    for kind in ("output", "input"):
        d = st["default"][kind]
        if not d["effective"]:
            lines.append("No sound output connected." if kind == "output" else "No microphone connected.")
            continue
        lines.append(f"Default {kind}: {label_for(st, d['effective'])}")
        if d["line"]:
            lines.append(d["line"])
    lines.append("")
    for d in st["devices"]:
        lines.append(f"  {d['kind']:6} {d['label']:28} {d['type']:10} {d['volume']}%{' muted' if d['mute'] else ''}")
    lines.append("")
    lines.append("Apps")
    for a in st["apps"]:
        if a["running"] or a["set"] or a["phone"]:
            lines.append("  " + describe_app(st, a))
    for r in st["overrides"]:
        lines.append(f"Temporary: {r['app']} on {humanize(r['device'])} until {r['ends_at']} (id {r['id']})")
    return "\n".join(lines)


def build_parser():
    p = Parser(prog="bro mixer", description="See and change what every app plays, how loud, and where.")
    sub = p.add_subparsers(dest="cmd")

    def add(name, help_text, **kw):
        s = sub.add_parser(name, help=help_text)
        s.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
        return s
    add("state", "everything: devices, apps, defaults, temporary moves")
    s = add("route", "where one app plays and will play next")
    s.add_argument("words", nargs="+")
    s.add_argument("--recording", action="store_true", help=argparse.SUPPRESS)
    s = add("level", "how loud one app is")
    s.add_argument("words", nargs="+")
    s.add_argument("--recording", action="store_true", help=argparse.SUPPRESS)
    s = add("default", "make a device the default output or input")
    s.add_argument("words", nargs="+")
    s = add("volume", "set a device's volume (a number, or up or down)")
    s.add_argument("words", nargs="+")
    s = add("microphone", "say which microphone is heard, or turn it on or off for every app")
    s.add_argument("action", nargs="?", default="which", choices=("which", "on", "off", "sync"))
    s.add_argument("--previous", help=argparse.SUPPRESS)
    s = add("jack", "say what is in the headphone jack: a headset with a microphone, or just headphones")
    s.add_argument("what", choices=("headset", "headphones"))
    s = add("mute", "mute or unmute a device")
    s.add_argument("words", nargs="+")
    s = add("app-volume", "set one app's volume (a number, or up or down)")
    s.add_argument("words", nargs="+")
    s.add_argument("--recording", action="store_true", help=argparse.SUPPRESS)
    s = add("app-mute", "mute or unmute one app")
    s.add_argument("words", nargs="+")
    s.add_argument("--recording", action="store_true", help=argparse.SUPPRESS)
    s = add("move", "move an app to a device, or back to the default; add 'for 2 hours' to make it temporary")
    s.add_argument("words", nargs="+")
    s.add_argument("--recording", action="store_true", help=argparse.SUPPRESS)
    s = add("back", "end temporary moves now")
    s.add_argument("words", nargs="*")
    add("overrides", "list temporary moves")
    s = add("expire", "internal: the timer's target")
    s.add_argument("id")
    add("reconcile", "internal: re-arm timers at session start")
    return p


def split_app_device(words, st, kind):
    """`move discord arctis headset`: the longest known-app prefix is the app, the rest is the device."""
    w = [x for x in words if x.casefold() != "to" or len(words) <= 2]
    if len(w) == 2:
        return w[0], w[1]
    for k in range(len(w) - 1, 0, -1):
        try:
            find_app(st["apps"], " ".join(w[:k]), kind)
            return " ".join(w[:k]), " ".join(w[k:])
        except MixerError as err:
            if err.code != 2 or "more than one" in err.message:
                continue
    if len(w) < 2:
        raise MixerError("Say which app and where, for example: move discord to my headset.", 2)
    return w[0], " ".join(w[1:])


def dispatch(args):
    kind = RECORDING if getattr(args, "recording", False) else PLAYBACK
    cmd = args.cmd or "state"
    words = getattr(args, "words", [])
    if cmd == "state":
        st = read_state()
        return {"ok": True, "message": render_state(public(st)), "state": public(st)}
    if cmd == "route":
        return op_route(" ".join(words), args.recording)
    if cmd == "level":
        return op_level(" ".join(words), args.recording)
    if cmd == "default":
        if len(words) < 2:
            raise MixerError("Say output or input and which device, for example: default output headset.", 2)
        return op_default(words[0].casefold(), " ".join(words[1:]))
    if cmd == "volume":
        head, change = split_level(words)
        if not head:
            head = ["default"]
        return op_volume(" ".join(head), change)
    if cmd == "microphone":
        with route_lock():
            return microphone(args.action, args.previous)
    if cmd == "jack":
        return op_jack(args.what)
    if cmd == "mute":
        head, how = split_onoff(words)
        return op_mute(" ".join(head) or "default", how)
    if cmd == "app-volume":
        head, change = split_level(words)
        return op_app_level(read_state(), " ".join(head), change, kind)
    if cmd == "app-mute":
        head, how = split_onoff(words)
        return op_app_mute(read_state(), " ".join(head), how, kind)
    if cmd == "move":
        low = [x.casefold() for x in words]
        if "for" in low:
            i = len(low) - 1 - low[::-1].index("for")
            head, dur = words[:i], words[i + 1:]
            st = read_state()
            app_word, dev_word = split_app_device(head, st, kind)
            return op_override_start(app_word, dev_word, dur, args.recording)
        st = read_state()
        app_word, dev_word = split_app_device(words, st, kind)
        return op_move(app_word, dev_word, args.recording)
    if cmd == "back":
        return op_back(" ".join(words) or None)
    if cmd == "overrides":
        return op_overrides()
    if cmd == "expire":
        return op_expire(args.id)
    if cmd == "reconcile":
        return op_reconcile()
    raise MixerError("unknown command", 2)


@contextmanager
def route_lock(*, wait=True):
    # Separate inode survives atomic replacement of overrides.json. Hold it
    # across the graph checks and timer calls on every control surface.
    state_dir().mkdir(parents=True, exist_ok=True)
    with (state_dir() / "routes.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        yield


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["reconcile"] and not overrides_path().exists():
        return 0                          # nothing recorded: do nothing, spawn nothing
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.cmd in ("move", "default", "back", "expire", "reconcile"):
            with route_lock():
                try:
                    recover_pending()
                    result = dispatch(args)
                except (MixerError, OSError):
                    if args.cmd in ("expire", "reconcile"):
                        retry_recovery()
                    raise
        else:
            result = dispatch(args)
    except (MixerError, OSError) as err:
        if isinstance(err, OSError):
            err = MixerError(f"I could not save the audio move ({err.strerror}). Check the mixer and try again.")
        as_json = getattr(args, "json", False)
        print(json.dumps({"ok": False, "error": err.message}) if as_json else err.message, file=sys.stdout if as_json else sys.stderr)
        return err.code
    if getattr(args, "json", False):
        out = result.get("state") if args.cmd in (None, "state") else result
        print(json.dumps(out, separators=(",", ":")))
    elif result.get("message"):
        print(result["message"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
