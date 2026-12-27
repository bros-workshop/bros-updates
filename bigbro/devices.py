"""Hardware answers. The only live source is a button test on a visible, selected pad."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import secrets
import subprocess

from lingo.env import ROOT
from lingo import grammar
from hardware.lib import equipment, gamepads
from hardware.lib.inventory import _display
from welcome import env
import connections
import printers
import words as w


# A spoken request offers a button. Mirroring can reveal the desktop to
# other people, so hearing a sentence alone never starts the preview.
DISPLAYS = {
    "open": ("Arrange displays", "bro arrange my displays"),
    "fit-tv": ("Fit to TV", "bro fit my TV"),
    "identify": ("Identify screens", "bro identify my screens"),
    "mirror": ("Try mirroring", "bro mirror my screens"),
    "extend": ("Try extending", "bro extend my desktop"),
    "laptop-off": ("Try external screens only", "bro turn off the laptop screen"),
    "laptop-on": ("Try the laptop screen", "bro turn on the laptop screen"),
    "restore": ("Try saved layout", "bro restore my display layout"),
    "reset": ("Try original settings", "bro reset my displays"),
}


def intent(text):
    if re.match(r"(?:bro )?(?:mixer )?(?:move|route)\b", text):
        return None
    if text in {"devices", "hardware", "check my devices", "check my hardware", "device checks"}:
        return "hardware.menu"
    if re.search(r"\b(screens?|displays?|monitors?|desktop|refresh rate|tv|television|overscan)\b", text):
        matches, status = grammar.resolve(text, fuzzy=False)
        if status == "ok" and not matches[0].guessed:
            args = matches[0].argv
            if len(args) == 2 and args[0] == "hardware":
                action = "open" if args[1] == "displays" else args[1]
                if action in DISPLAYS:
                    return "hardware.displays." + action
    if goal := printers.intent(text):
        return goal
    if text in {"test buttons", "test my buttons", "test the buttons"} or re.search(
            r"\b(controllers?|game ?pads?|joysticks?|dualsense|dualshock|joy ?cons?)\b", text):
        if re.search(r"\b(battery|charge|charging|power|juice)\b", text):
            return "controller.charge"
        if re.search(r"\b(player (one|1)|first|order)\b", text):
            return "controller.order"
        return "controller.status"
    if re.search(r"\b(camera|webcam|web cam|cameras|webcams)\b", text):
        return "hardware.camera"
    if re.search(r"\b(model|make|kind|type|brand)\b", text) and re.search(r"\b(computer|laptop|pc|machine)\b", text):
        return "hardware.model"
    return connections.intent(text)


def machine():
    report = env.read_json(env.rig_file())
    info = report.get("machine") if isinstance(report, dict) else None
    if not isinstance(info, dict):
        return ""
    vendor, product = (_display(info.get(k), "") for k in ("vendor", "product"))
    generic = {"", "default string", "system product name", "system manufacturer", "not specified",
               "to be filled by o.e.m.", "unknown", "none"}
    if product.casefold() in generic:
        return ""
    if vendor.casefold() in generic or product.casefold().startswith(vendor.casefold()):
        return product
    return f"{vendor} {product}"


def cameras(sys_root="/sys", udev="/run/udev/data"):
    if sys_root == "/sys" and guarded():
        return []
    rows = equipment._accessories(Path(sys_root).resolve(), Path(udev).resolve())
    return [d.name for d in rows if d.kind == "video capture"]


def guarded():
    return os.getenv("HYPRBRO_NO_LIVE") == "1" or os.getenv("HYPRBRO_TEST_SANDBOX")


@dataclass(frozen=True)
class Choice:
    name: str
    pad: gamepads.Pad | None = None
    charge: bool = False
    page: str = ""


class Devices:
    def __init__(self, command):
        self.command = command
        self.options = {}
        self.pending = self.press = None
        self.pads = (lambda: []) if guarded() else gamepads.read
        self.connect = gamepads.Press
        self.links = connections.Connections()

    def stop(self):
        self.pending = None
        if self.press:
            self.press.close()
            self.press = None

    def clear(self):
        self.stop()
        self.options.clear()
        self.links.previous = None

    def button(self, label, ability, icon="device-gamepad-2", pad=None, charge=False, page="", **kwargs):
        key = secrets.token_hex(8)
        self.options[key] = Choice(ability, pad, charge, page)
        return dict(id=key, text=label, icon=icon, **kwargs)

    def page(self, target):
        return self.button(w.OPEN_HARDWARE, "page", "usb", page=target)

    def open_page(self, key):
        target = self.options[key].page
        if target == "bluetooth-panel":
            try:
                result = subprocess.run([str(ROOT / "bin/bro"), "bluetooth", "open"],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, timeout=4)
                if not result.returncode:
                    return dict(title=w.BT_OPENED, handoff=True)
            except (OSError, subprocess.TimeoutExpired):
                pass
            return dict(title=w.BT_UNAVAILABLE, phase="failed")
        if target.startswith("display:"):
            action = target.removeprefix("display:")
            if action not in DISPLAYS:
                return self.menu()
            target = "displays" if action == "open" else action
        elif target not in {"wifi", "ethernet", "bluetooth", "printer", "display"}:
            return self.menu()
        try:
            subprocess.Popen([str(ROOT / "bin/bro"), "hardware", target],
                             env={**os.environ, "HYPRBRO_HARDWARE_STATUS_ONLY": "1"},
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            return dict(title=w.HARDWARE_ASKED, handoff=True)
        except OSError:
            return dict(title=w.HARDWARE_MISSING, phase="failed")

    def again(self, name):
        return self.button(w.RETRY, name, "restore")

    def menu(self):
        return dict(title=w.HARDWARE, choices=[
            self.button(w.PADS, "controller.status"),
            self.button(w.NETWORK, "network.route", "antenna"),
            self.button(w.BATTERY, "battery.read", "bolt"),
            self.button(w.PRINTERS, "printer.status", "file-text"),
            self.button(w.BRIGHTNESS, "screen.brightness", "monitor"),
            self.button("Displays", "hardware.displays.open", "monitor"),
            self.button(w.DESK_TITLE, "desk.status", "monitor"),
            self.button(w.CAMERAS, "hardware.camera", "camera"),
            self.button(w.MODEL, "hardware.model", "monitor")])

    def plan(self, name, handle=""):
        if name.startswith("hardware.displays."):
            action = name.removeprefix("hardware.displays.")
            title, command = DISPLAYS[action]
            if action == "open":
                body = "Drag screens into place or pick a resolution, refresh rate and zoom in Hardware."
            elif action == "fit-tv":
                body = "Set the four visible edges on your TV. Try the whole desktop, then choose Keep within 15 seconds."
            elif action == "identify":
                body = "See which screen is which. Copies show the same number."
            else:
                body = "Choose Keep in Displays within 15 seconds or the previous layout comes back."
                if action == "mirror":
                    body = "Everyone by those screens will see this desktop. " + body
                elif action == "laptop-off":
                    body = "An external display needs to be on and showing its own desktop. " + body
            return dict(title="Displays", body=body, command=command, choices=[
                self.button(title, "page", "monitor", page="display:" + action)])
        if name == "hardware.menu":
            return self.menu()
        if name.startswith("printer."):
            snapshot = printers.read()
            choices = [self.again(name), self.page("printer")]
            if snapshot and snapshot["queues"] and name != "printer.jobs":
                choices.insert(0, self.button(w.PRINT_JOBS, "printer.jobs", "file-text"))
            return dict(printers.answer(name, snapshot), choices=choices)
        if name.startswith("network."):
            view = self.links.read(name)
            if name == "network.route":
                return dict(view, choices=[self.button(w.WIFI, "network.wifi", "wifi"),
                                           self.button(w.WIRED, "network.ethernet", "route"),
                                           self.button(w.BT, "network.bluetooth", "antenna")])
            choices = [self.again(name), self.page(name.split(".")[1])]
            if name == "network.bluetooth":
                choices.insert(0, self.button(w.BT_CONTROLS, "page", "antenna", page="bluetooth-panel"))
            return dict(view, choices=choices)
        if name == "hardware.model":
            label = machine()
            return dict(eyebrow=w.MODEL, title=label or w.MODEL_UNKNOWN,
                        body=w.MODEL_FOUND if label else w.MODEL_HELP, choices=[self.again(name)])
        if name == "hardware.camera":
            inputs = cameras()
            return dict(eyebrow=w.CAMERAS, title=w.CAMERA_FOUND if inputs else w.CAMERA_NONE,
                        body=w.CAMERA_CHECK if inputs else w.CAMERA_HELP, detail="\n".join(inputs),
                        choices=[self.again(name)])
        if name == "controller.stop":
            self.stop()
            return self.result("stopped")
        if name in {"controller.inspect", "controller.buttons"}:
            target = self.options.get(handle)
            if target is None or target.name != name:
                return self.result("lost")
            pad = next((p for p in self.pads() if p == target.pad), None)
            if not pad:
                return self.result("lost")
            if name == "controller.buttons":
                key = secrets.token_hex(12)
                self.pending = key, pad
                return dict(eyebrow=pad.name, title=w.PAD_PRESS,
                            body=w.PAD_FOR.format(seconds=gamepads.SECONDS), testing=key,
                            phase="checking", checks=1,
                            choices=[self.button(w.PAD_STOP, "controller.stop", "close")])
            return self.describe(pad, charge=target.charge)
        return self.list_pads(name)

    def list_pads(self, name):
        pads = self.pads()
        if not pads:
            return dict(eyebrow=w.PADS, title=w.PAD_NONE, body=w.PAD_CONNECT, choices=[self.again(name)])
        if len(pads) == 1 and name != "controller.order":
            return self.describe(pads[0], charge=name == "controller.charge")
        rows = []
        for i, pad in enumerate(pads, 1):
            label = w.PAD_ROW.format(number=i, name=pad.name)
            if pad.bus:
                label = w.PAD_BUS.format(name=label, bus=pad.bus)
            amount = w.PAD_PERCENT.format(value=pad.charge) if pad.charge is not None else ""
            rows.append(self.button(label, "controller.inspect", pad=pad, amount=amount,
                                    charge=name == "controller.charge"))
        if name == "controller.order":
            body = w.PAD_SLOTS if all(p.port for p in pads) else w.PAD_ORDER_UNKNOWN
            return dict(eyebrow=w.PADS, title=w.PAD_PLAYER, body=body, choices=rows)
        return dict(eyebrow=w.PADS, title=w.PAD_WHICH, body=w.PAD_CHOOSE, choices=rows + [self.again(name)])

    def describe(self, pad, charge=False):
        label = w.PAD_BUS.format(name=pad.name, bus=pad.bus) if pad.bus else pad.name
        level = w.PAD_CHARGE.format(value=pad.charge) if pad.charge is not None else w.PAD_NO_CHARGE
        body = [] if charge else [level] if pad.charge is not None or pad.bus == "Bluetooth" else []
        options = []
        if pad.port:
            body.append(w.PAD_TRY)
            options.append(self.button(w.PAD_TEST, "controller.buttons", pad=pad))
        else:
            body.append(w.PAD_UNSUPPORTED)
        options.append(self.again("controller.charge" if charge else "controller.status"))
        return dict(eyebrow=label, title=level if charge else w.PAD_CONNECTED, body=" ".join(body),
                    spoken=w.PAD_SPOKEN.format(name=pad.name, state=level if charge else w.PAD_CONNECTED),
                    choices=options, command="" if charge else self.command("controller"))

    def begin(self, token):
        # The glass must have presented the matching Stop button. No request,
        # device name, or choice left over from another view can open an input.
        if not self.pending or self.pending[0] != token:
            return None
        _, pad = self.pending
        self.pending = None
        try:
            self.press = self.connect(pad, self.pads)
        except OSError:
            return self.result("unavailable")
        return None

    def check(self, ready):
        if self.press and (result := self.press.check(ready)):
            pad, self.press = self.press.pad, None
            return self.result(result, pad)
        return None

    def result(self, status, pad=None):
        options = []
        title, body = w.PAD_RESULT[status]
        if pad and status in {"pressed", "timeout"}:
            options.append(self.button(w.PAD_TEST, "controller.buttons", pad=pad))
        options.append(self.again("controller.status"))
        return dict(eyebrow=pad.name if pad else w.PADS, title=title, body=body, choices=options,
                    ability="controller.buttons", kind="result" if status == "pressed" else "finding")
