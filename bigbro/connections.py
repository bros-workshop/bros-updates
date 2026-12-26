"""On-demand local route, carrier and radio readings. No discovery or reachability requests."""
from dataclasses import dataclass
import os
from pathlib import Path
import re

from hardware.lib import equipment, inventory, readings as owners
from readings import clock, read
import words as w


def intent(text):
    if re.search(r"\b(move|mixer|sound|audio|hear|print|printer|controllers?|game ?pads?|joystick)\b", text):
        return None
    if re.search(r"\b(bluetooth|blue tooth)\b", text):
        return "network.bluetooth"
    if re.fullmatch(r"(?:turn|switch) (?:.* )?(?:on|off)\b.*|(?:enable|disable) .*|wi[ ‐‑-]?fi (?:on|off)", text):
        return None  # Turning a radio on or off has its own sentences (bro wifi off).
    if re.fullmatch(r"(?:am i (?:on|using)|is it) wi[ ‐‑-]?fi or ethernet", text):
        return "network.route"
    if re.search(r"\b(ethernet|wired connection|network cable|lan cable|cable speed)\b", text):
        return "network.ethernet"
    if re.search(r"\b(wi[ ‐‑-]?fi|wireless (?:internet|network|connection)|wlan)\b", text):
        return "network.wifi"
    if re.search(r"\b(internet|offline|online|network connection|default route)\b", text) or re.fullmatch(
            r"(?:(?:which|what) (?:network|connection) am i (?:using|on)(?: right now)?|network|connections?)", text):
        return "network.route"
    return None


def default_routes(proc):
    """Keep equal-cost and different-family routes, without reading DNS or contacting a host."""
    result = set()
    for ipv6 in (False, True):
        candidates = []
        for line in read(proc / "net" / ("ipv6_route" if ipv6 else "route")).splitlines():
            row = line.split()
            try:
                if ipv6:
                    if len(row) != 10 or row[:4] != ["0" * 32, "00", "0" * 32, "00"]:
                        continue
                    name, flags, metric = row[-1], int(row[8], 16), int(row[5], 16)
                else:
                    if len(row) < 8 or row[1] != "00000000" or row[7] != "00000000":
                        continue
                    name, flags, metric = row[0], int(row[3], 16), int(row[6])
            except ValueError:
                continue
            if name != "lo" and flags & 1 and not flags & 0x200 and metric >= 0:
                candidates.append((metric, name))
        if candidates:
            best = min(candidates)[0]
            result.update(name for metric, name in candidates if metric == best)
    return frozenset(result)


def block(root):
    rows = [(_raw(root, p, "hard"), _raw(root, p, "soft")) for p in equipment._entries(root, "rfkill", "rfkill*")
            if _raw(root, p, "type") == "wlan"]
    if not rows:
        return ""
    if all(h == "1" for h, s in rows):
        return "hardware"
    if all(h == "0" and s == "1" for h, s in rows):
        return "software"
    if any(h == "1" or s == "1" for h, s in rows):
        return "mixed"
    return ""


def _raw(root, path, key):
    return equipment._read(root, path / key)


@dataclass(frozen=True)
class Snapshot:
    now: float
    routes: frozenset
    kinds: dict
    signal: tuple | None


class Connections:
    def __init__(self, *, root=None, proc=None, run=None, time=clock):
        guarded = os.getenv("HYPRBRO_NO_LIVE") == "1" or os.getenv("HYPRBRO_TEST_SANDBOX")
        base = Path.home() if guarded else Path("/")
        self.root, self.proc = root or base / "sys", proc or base / "proc"
        self.run = run or ((lambda *_: "") if guarded else owners._run)
        self.time = time
        self.previous = None

    def read(self, ability):
        if ability == "network.bluetooth":
            return self.bluetooth()
        root = self.root
        # Avoid calling even the local network manager on machines without a physical interface.
        cards = list(equipment._network(root, {}))
        status = owners.network_status(self.run) if cards else {}
        cards = list(equipment._network(root, status))
        kinds = {item.facts[0]: item.kind for item in cards if item.facts}
        wifi = [item for item in cards if item.kind == "wifi" and item.facts]
        obstruction = block(root)
        active = [] if obstruction in ("hardware", "software") else [item for item in wifi if item.active]
        signal = None
        if len(active) == 1:
            connection = status.get(active[0].facts[0])
            if connection and connection.network and connection.signal is not None:
                signal = active[0].path, connection.network, connection.signal
        then = self.previous
        now = self.previous = Snapshot(self.time(), default_routes(self.proc), kinds, signal)
        if then and not 0 <= now.now - then.now <= 60:
            then = None
        route = self.route(now)
        if ability == "network.wifi":
            view = self.wifi(wifi, active, status, obstruction, now, then)
        elif ability == "network.ethernet":
            view = self.wired([d for d in cards if d.kind == "ethernet" and d.facts], now, then)
        else:
            return dict(eyebrow=w.NETWORK, title=route, body=w.ROUTE_TIP if now.routes else w.NO_DEFAULT_TIP)
        if now.routes or (active and ability == "network.wifi"):
            view["body"] = " ".join(filter(None, (view.get("body"), route)))
        return view

    @staticmethod
    def routes(now):
        names = {w.LINK_NAMES.get(now.kinds.get(key), inventory._display(key, w.OTHER_LINK)) for key in now.routes}
        return ", ".join(sorted(names))

    def route(self, now):
        if not now.routes:
            return w.NO_DEFAULT
        return (w.ROUTE_ONE if len(now.routes) == 1 else w.ROUTES).format(links=self.routes(now))

    def wifi(self, wifi, active, status, obstruction, now, then):
        if active:
            if len(active) > 1:
                return dict(eyebrow=w.WIFI, title=w.WIFI_MULTIPLE, body=w.WIFI_REVIEW)
            name = inventory._display(status[active[0].facts[0]].network, "")
            title = w.WIFI_NAME.format(name=name) if name else w.WIFI_ON
            body = []
            if now.signal:
                level = now.signal[-1]
                if then and then.signal and then.signal[:2] == now.signal[:2] and now.now - then.now >= 1:
                    seconds = round(now.now - then.now)
                    delta = w.SIGNAL_SECOND if seconds == 1 else w.SIGNAL_SECONDS.format(seconds=seconds)
                    body.append(w.SIGNAL_CHANGE.format(before=then.signal[-1], after=level, elapsed=delta))
                else:
                    body.append(w.SIGNAL_ONCE.format(value=level))
                body.append(w.WIFI_NEAR if level < 40 else w.WIFI_COMPARE)
            else:
                body.append(w.WIFI_ON_TIP)
            return dict(eyebrow=w.WIFI, title=title, body=" ".join(body))
        if obstruction:
            headline, tip = w.RADIO[obstruction]
        elif not wifi:
            headline, tip = w.RADIO["missing"]
        elif all(d.state == "Radio off" for d in wifi):
            headline, tip = w.RADIO["off"]
        elif all(d.state == "On, disconnected" for d in wifi):
            headline, tip = w.RADIO["idle"]
        elif all(d.state in {"Disconnected", "On, disconnected"} for d in wifi):
            headline, tip = w.RADIO["disconnected"]
        else:
            headline, tip = w.RADIO["unknown"]
        return dict(eyebrow=w.WIFI, title=headline, body=tip)

    def wired(self, links, now, then):
        up = [row for row in links if row.state not in ("No link", "Link unknown")]
        if not up:
            key = "missing" if not links else "disconnected" if all(d.state == "No link" for d in links) else "unknown"
            title, body = w.CABLE[key]
            return dict(eyebrow=w.WIRED, title=title, body=body)
        primary = [row for row in up if row.facts[0] in now.routes]
        if len(primary or up) > 1:
            return dict(eyebrow=w.WIRED, title=w.WIRED_MULTIPLE, body=w.WIRED_REVIEW)
        card = (primary or up)[0]
        path = self.root / "class/net" / card.facts[0]
        speed = _raw(self.root, path, "speed")
        duplex = w.DUPLEX.get(_raw(self.root, path, "duplex").lower(), "")
        title = w.CABLE_UP
        if re.fullmatch("[0-9]{1,8}", speed) and 0 < int(speed) <= 10**7:
            title = w.CABLE_SPEED.format(speed=int(speed), duplex=duplex)
        body = []
        if primary and then and then.routes and not now.routes & then.routes:
            body.append(w.CABLE_PREVIOUS.format(links=self.routes(then)))
        elif primary and not then:
            body.append(w.CABLE_FIRST)
        if not card.active:
            body.append(w.CABLE_NO_NETWORK)
        elif not now.routes:
            body.append(w.NO_DEFAULT)
        return dict(eyebrow=w.WIRED, title=title, body=" ".join(body))

    def bluetooth(self):
        owner = os.getenv("HYPRBRO_NOCTALIA") or "noctalia"
        snapshot = owners._json(self.run(owner, "msg", "bluetooth-devices"))
        rows = inventory.Inventory().refresh(bluetooth=snapshot)
        radio = next((row for row in rows if row.kind == "bluetooth"), None)
        state = radio.state if radio else ""
        live = [row for row in rows if row.kind == "accessory" and row.active]
        if live:
            labels = [" · ".join((row.name, *row.facts)) for row in live]
            spoken = w.BT_ONE.format(name=live[0].name) if len(live) == 1 else w.BT_COUNT.format(count=len(live))
            return dict(eyebrow=w.BT, title=w.BT_CONNECTED, spoken=spoken, body=w.BT_ON, detail="\n".join(labels))
        title, body = w.BT_STATES.get(state, w.BT_STATES["unknown"])
        return dict(eyebrow=w.BT, title=title, body=body)
