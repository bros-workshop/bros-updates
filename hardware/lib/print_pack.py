"""Exact IEEE 1284 selection from a release-owned, independently blocked PPD catalog."""
from compression import zstd
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path("/usr/share/bros-print/pack")
FILTER = Path("/usr/lib/cups/filter")
# CUPS ships this description itself, so office printers that speak PostScript
# print over legacy USB without the optional driver pack.
GENERIC_PS = Path("/usr/share/cups/drv/sample.drv")
POSTSCRIPT = {"postscript", "postscript2", "postscript3", "postscript level 3", "ps", "br-script"}


def identity(device):
    fields = {}
    for part in device.casefold().split(";"):
        key, _, value = part.partition(":")
        key = {"manufacturer": "mfg", "model": "mdl", "command set": "cmd"}.get(key.strip(), key.strip())
        if key in ("mfg", "mdl", "cmd"):
            if key in fields or not value.strip():
                return None
            fields[key] = value.strip()
    if fields.get("mfg") and fields.get("mdl"):
        return fields["mfg"] + "\0" + fields["mdl"]


class Pack:
    def __init__(self, root=ROOT):
        self.root = root
        index = json.loads(zstd.decompress((root / "index.zst").read_bytes()))
        if index["format"] != 1:
            raise ValueError("Unknown printing pack")
        self.ids, self.files = index["ids"], index["files"]
        self.block, self.data = None, b""

    def restore(self, filename):
        block, offset, size, digest = self.files[filename]
        if block != self.block:
            if not re.fullmatch(r"[0-9]{5}\.zst", block):
                raise ValueError
            self.data = zstd.decompress((self.root / block).read_bytes())
            self.block = block
        ppd = self.data[offset:offset+size]
        if len(ppd) != size or sha256(ppd).hexdigest() != digest:
            raise ValueError("Damaged printer description")
        return ppd

    def match(self, device, filters=FILTER):
        entries = self.ids.get(identity(device), [])
        for kind in ("ps", "hp", "gutenprint"):
            names = {name for family, name in entries if family == kind}
            if len(names) != 1:
                continue
            name = names.pop()
            if kind == "ps" and (filters / "pdftops").is_file() and commands(device) & POSTSCRIPT:
                return kind, name
            if kind == "hp" and (filters / "bros-hp").is_file() and (self.root / "hpcups").is_file():
                return kind, name
            if kind == "gutenprint" and (filters / "rastertogutenprint.5.3").is_file():
                return kind, name

    def setup(self, name, uri, match, active):
        kind, path = match
        command = ["/usr/bin/lpadmin", "-h", "/run/cups/cups.sock", "-p", name, "-E", "-v", uri,
                   "-o", "printer-is-shared=false", "-o", "printer-error-policy=abort-job"]
        with tempfile.NamedTemporaryFile(suffix=".ppd") as ppd:
            if kind in ("ps", "generic-ps"):
                command += ["-o", "pdftops-renderer-default=pdftops"]
            if kind == "generic-ps":
                command += ["-m", "drv:///sample.drv/generic.ppd"]
            elif kind == "gutenprint":
                command += ["-m", "gutenprint.5.3://"+path+"/expert"]
            else:
                body = self.restore(path)
                if kind == "hp":
                    body = body.replace(b" 0 hpcups\"", b" 0 bros-hp\"")
                ppd.write(body)
                ppd.flush()
                command += ["-P", ppd.name]
            if active():
                subprocess.run(command, timeout=12, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def commands(device):
    return {part.strip() for value in re.findall(r"(?:^|;)\s*(?:cmd|command set)\s*:([^;]+)",
                                                 device.casefold()) for part in value.split(",")}


def generic(device, filters=FILTER, description=GENERIC_PS):
    """A printer that names PostScript in its own ID gets CUPS's generic description."""
    if (identity(device) and commands(device) & POSTSCRIPT
            and (filters / "pdftops").is_file() and description.is_file()):
        return "generic-ps", None


def connect(api, active, root=ROOT, *, report=None, fallback=False):
    """Only consider legacy USB after driverless discovery has finished.

    fallback is for printers without an IPP USB bridge. Use it only when the
    caller knows the device has no driverless interface.
    """
    available = (root / "index.zst").is_file()
    if not active() or not available and not report and not fallback:
        return
    from . import printing, printer_setup
    try:
        pack = Pack(root) if available else Pack.__new__(Pack)
        queues = api.getPrinters()
        devices = api.getDevices(include_schemes=["usb"])
        for uri, row in devices.items():
            if not active() or not re.fullmatch(r"usb://[!-~]{1,1024}", uri):
                continue
            if any(item.get("device-uri") == uri for item in queues.values()):
                continue
            device = row.get("device-id", "")
            match = pack.match(device) if available else None
            if not match and fallback:
                match = generic(device)
            if not match:
                if report:
                    report(uri, row, None)
                continue
            # Never build queue names or commands from uninterpreted device text.
            label = re.sub("[^A-Za-z0-9]+", "-", identity(device).split("\0")[1]).strip("-")[:50]
            name = (label or "USB") + "-local-" + sha256(uri.encode()).hexdigest()[:16]
            if any(q.casefold() == name.casefold() for q in queues):
                continue
            if api.getDevices(include_schemes=["usb"]).get(uri, {}).get("device-id") != device:
                continue
            if api.getPrinters() != queues or not active():
                return
            pack.setup(name, uri, match, active)
            fresh = api.getPrinters()
            if fresh.get(name, {}).get("device-uri") == uri and active():
                if report:
                    report(uri, row, name)
                if not queues and not api.getDefault() and active():
                    printer_setup._default(name)
            queues = fresh
    except (ValueError, subprocess.SubprocessError, zstd.ZstdError, printing.PrintError, *printing._ERRORS):
        return
