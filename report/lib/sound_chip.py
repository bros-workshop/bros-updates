"""What a sound problem needs: the chip, how its sockets are wired, which of the kernel's corrections it got, and what
the sockets feel right now. It takes no special rights, opens no microphone and names a model, never a person."""
import json
import os
from pathlib import Path
import re

SOUND = Path("/sys/class/sound")
PORT = r"(?:\[(?:In|Out)\] [A-Za-z]{2,14}[0-9]{0,2}|analog-(?:in|out)put[a-z0-9-]{0,40})"


def _read(path):
    try:
        with path.open("rb") as file:
            return file.read(4096).decode("ascii", "replace").strip()
    except OSError:
        return ""


def _match(value, pattern):
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else None


def _pins(path):
    """Only what is wired. "Not connected" is the top two bits saying so."""
    pairs = re.findall(r"(?m)^0x([0-9a-f]{2}) 0x([0-9a-f]{8})$", _read(path))
    return " ".join(f"{pin}={value}" for pin, value in pairs[:24] if int(value, 16) >> 30 != 1)


def _computer(card):
    """The sound device's own maker and model number. The kernel looks its corrections up by it."""
    try:
        folder = (card / "device").resolve(strict=True)
    except OSError:
        return None
    for place in (folder, folder.parent, folder.parent.parent):
        maker, model = (_match(_read(place / name), r"0x[0-9a-f]{4}") for name in ("subsystem_vendor", "subsystem_device"))
        if maker and model:
            return f"{maker[2:]}:{model[2:]}"
    return None


def _sockets(dump):
    """Built-in cards only: a USB or Bluetooth device can carry a name somebody gave it."""
    ports, answers = [], []
    for item in dump if isinstance(dump, list) else []:
        if not isinstance(item, dict):
            continue
        info = item.get("info") or {}
        if (info.get("props") or {}).get("device.bus") == "pci":
            for route in (info.get("params") or {}).get("EnumRoute") or []:
                name, there = _match(route.get("name"), PORT), route.get("available")
                if name and "HDMI" not in name and there in ("yes", "no", "unknown"):
                    ports.append(f"{name} {there}")
        for row in item.get("metadata") or []:
            if row.get("key") == "bros.mics" and isinstance(row.get("value"), dict):
                answers = [_match(jack.get("answer"), "headset|headphones") or ("asking" if jack.get("ask") else "none")
                           for jack in row["value"].get("jacks") or []]
    return ports[:16], answers[:4]


def read(capture, root=SOUND):
    """One row for each chip with sockets. `capture` runs a command with a time and size limit."""
    chips = []
    for codec in sorted(root.glob("hwC[0-9]*D[0-9]*"))[:8]:
        name = _match(_read(codec / "chip_name"), r"[A-Za-z0-9][A-Za-z0-9 /_-]{0,30}")
        if not name or "HDMI" in name:
            continue
        chips.append({"chip": name, "codec_id": _match(_read(codec / "vendor_id"), r"0x[0-9a-f]{8}"),
                      "codec_model": _match(_read(codec / "subsystem_id"), r"0x[0-9a-f]{8}"),
                      "computer_model": _computer(root / ("card" + codec.name[3:].split("D")[0])),
                      "pins": _pins(codec / "init_pin_configs"), "corrected_pins": _pins(codec / "driver_pin_configs")})
    if not chips:
        return []
    kernel = "" if os.environ.get("HYPRBRO_NO_LIVE") == "1" else capture(
        ["journalctl", "-k", "-b", "--no-pager", "--quiet", "-o", "cat", "--grep", "picked fixup"], seconds=4).decode("utf-8", "replace")
    try:
        ports, answers = _sockets(json.loads(capture(["pw-dump"], seconds=4, limit=4 << 20)))
    except ValueError:
        ports, answers = [], []
    for chip in chips:
        picked = re.findall(rf"{re.escape(chip['chip'])}: picked fixup ([A-Za-z0-9_.+-]{{0,60}}) ?"
                            r"(?:for [A-Za-z]{1,8} SSID ([0-9a-f]{4}:[0-9a-f]{4})|\((model specified|pin match)\))", kernel)
        # The kernel's table has corrections without a name, so an empty one still means that it picked one.
        chip["kernel_fix"] = f"{picked[-1][0] or 'unnamed'} ({picked[-1][1] or picked[-1][2]})" if picked else None
    chips[0] |= {"sockets": ", ".join(ports), "headset_answer": ", ".join(answers)}
    return chips
