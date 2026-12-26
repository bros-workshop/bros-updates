"""The Wi-Fi joined during setup, on the installed PC too.

NetworkManager keeps each network in a file only root can read, password included. The new system gets those files with
the same rights. Their contents go from file to file: never into a command, a log or setup's record.
"""
import os
from pathlib import Path

LIVE = (Path("/etc/NetworkManager/system-connections"), Path("/run/NetworkManager/system-connections"))
# The live system's account and its name for the Wi-Fi adapter. Neither has to be right on the installed one.
LIVE_ONLY = {("connection", "permissions"), ("connection", "interface-name")}


def fitting(text):
    """A joined network as the new system keeps it, or None: not Wi-Fi, or it needs more than a stored password."""
    kept, found, section = [], {}, ""
    for line in text.splitlines():
        key, equals, value = (part.strip() for part in line.partition("="))
        if key.startswith("[") and key.endswith("]"):
            section = key[1:-1]
        if (section, key) in LIVE_ONLY:
            continue
        if equals:
            found[section, key] = value
        kept.append(line)
    open_network = not any(place == "wifi-security" for place, _ in found) or found.get(("wifi-security", "key-mgmt")) == "owe"
    if found.get(("connection", "type")) != "wifi" or not (open_network or found.get(("wifi-security", "psk"))):
        return None
    return "\n".join(kept) + "\n"


def keep(target, live=LIVE):
    """Copy every network joined in setup. Returns how many. One that can't be copied is joined by hand later."""
    folder, count = target / "etc/NetworkManager/system-connections", 0
    for path in sorted(path for place in live for path in place.glob("*.nmconnection")):
        try:
            text = fitting(path.read_text())
            if text is None:
                continue
            folder.mkdir(parents=True, exist_ok=True)
            folder.chmod(0o700)
            with open(os.open(folder / path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(text)
            count += 1
        except (OSError, UnicodeError):
            continue
    return count
