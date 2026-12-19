"""Local catalog offers for one Hardware window. Only a click can start a transfer."""
import http.client
import secrets
import subprocess
import urllib.request

from core.pin import print_official as hp
from . import printer_setup, printing


class Direct(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(progress):
    with urllib.request.build_opener(Direct).open(hp.URL, timeout=20) as stream:
        data = bytearray()
        percent = -1
        while len(data) <= hp.SIZE:
            chunk = stream.read1(min(65536, hp.SIZE + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
            now = 100 * len(data) // hp.SIZE
            if now != percent:
                progress(now)
                percent = now
        return data


class Offers:
    def __init__(self, api, access):
        self.api, self.access = api, access
        self.keys = {}
        self.entries = []
        self.selected = None

    def scan(self):
        self.keys.clear()
        self.entries.clear()
        if not self.access() or not hp.HELPER.is_file():
            return
        try:
            queues = self.api.getPrinters()
            connected = dict(hp.devices(self.api))
            for name in queues:
                if name.startswith("HP-DeskJet-") and "/" not in name and (hp.HOME / name / "driver.ppd").is_file():
                    connected[name] = (name.split("-")[2], queues[name].get("device-uri"))
            if not self.access():
                return
            for name, (number, uri) in connected.items():
                remove = name in queues
                if remove and not (hp.HOME / name / "driver.ppd").is_file():
                    continue
                previous = next((q for q, row in queues.items()
                                 if uri and q != name and row.get("device-uri") == uri), None)
                existing = name if remove else previous
                key = secrets.token_hex(16)
                self.keys[key] = (name, number, remove, previous)
                self.entries.append((existing, name, "HP DeskJet " + number,
                                     dict(key=key, remove=remove, separate=bool(previous))))
        except (printing.PrintError, *printing._ERRORS):
            self.entries.clear()
            self.keys.clear()

    def apply(self, key, progress=lambda _: None):
        self.selected = None
        choice = self.keys.pop(key, None) if isinstance(key, str) else None
        if not choice or not self.access():
            return "Open the printer again to check its driver."
        name, number, remove, previous = choice
        try:
            body = b"" if remove else hp.payload(download(progress), number)
            if not remove:
                progress(101)
        except InterruptedError:
            return "Download canceled. Your printer is unchanged."
        except (http.client.HTTPException, OSError, ValueError):
            return "The download failed. Your printer is unchanged. Try again."
        try:
            default = self.api.getDefault()
            if not self.access():
                return "Open the printer again to finish setup."
            subprocess.run(["/usr/bin/pkexec", str(hp.HELPER), "remove" if remove else "install", name],
                           input=body, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=True, timeout=90)
            self.selected = previous if remove else name
            if self.selected and self.access() and default in (None, name, previous):
                printer_setup._default(self.selected)
            if remove:
                return "You’re using the BrOS driver again." if previous else "HP’s driver was removed."
            return "HP’s driver is in use."
        except (subprocess.SubprocessError, ValueError, printing.PrintError, *printing._ERRORS):
            return ("We couldn’t remove the driver. Finish printing and try again." if remove else
                    "We couldn’t set up the driver. Check your connection and the USB cable, then try again.")
