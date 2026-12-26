#!/usr/bin/python3 -IB
"""Pinned HP USB drivers. Also installed as the local administrator entry point."""
import fcntl
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys

HOME = Path("/var/lib/bros-official")
HELPER = Path("/usr/local/lib/hyprbro/print/official")
SOCKET = "/run/cups/cups.sock"
SIZE = 23770908
URL = "https://archive.archlinux.org/packages/h/hplip/hplip-2%3A3.26.6-2-x86_64.pkg.tar.zst"
PACKAGE = "b89c4f88dc44385c6332cdac47544427475c1a37d8c14c3301fc12ce5048f635"
FILTER = "5b81cc36325f02a8961609ccee8c813115daa1aa68aea38e0edd788d96dda538"
MODELS = {
    "1510": "c7f7dd4c55f4dbd34f4527d182d40e027276c43f47760777b5e4571656f52726",
    "2540": "9f3fe98a8919a8b1b25dc3503266a5fdaac0c29121469f5ff16e6c2b6cc063b0",
    "2600": "cc0bf6cd021652b25acfb19c75adf4985b8b23a71af490eddbbcb7d6d1754fd6",
    "2700": "3b9f64e07bb75b36db1873d20fd99965913d92aedcbd27a9e120db2216ad5bb5",
    "3630": "857d171a9e6993bc57f78dc9c211b867e209cf3a94d78b5ad53f785c35090f86",
    "3700": "f8de4154ba62f2b16bb46c8e40629a2e0adb57506ddc1997bfc3131d84c2853f",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def model(device):
    fields = {}
    for part in device.casefold().split(";"):
        key, _, value = part.partition(":")
        key = {"manufacturer": "mfg", "model": "mdl"}.get(key.strip(), key.strip())
        if key in fields:
            return None
        fields[key] = value.strip()
    if fields.get("mfg") == "hp":
        for number in MODELS:
            if fields.get("mdl") == f"deskjet {number} series":
                return number


def devices(api):
    for uri, row in api.getDevices(include_schemes=["usb"]).items():
        number = model(row.get("device-id", ""))
        if number and re.fullmatch(r"usb://[!-~]{1,1024}", uri):
            yield queue(number, uri), (number, uri)


def queue(number, uri):
    return f"HP-DeskJet-{number}-Official-" + digest(uri.encode())[:24]


def payload(package, number):
    """Archive parsing happens only in the requesting user's process."""
    import gzip
    import io
    import tarfile
    if len(package) != SIZE or digest(package) != PACKAGE:
        raise ValueError("Different driver package")
    wanted = ("usr/lib/cups/filter/hpcups", f"usr/share/ppd/HP/hp-deskjet_{number}_series.ppd.gz")
    with tarfile.open(fileobj=io.BytesIO(package), mode="r|zst") as archive:
        files = {m.name: archive.extractfile(m).read() for m in archive if m.isfile() and m.name in wanted}
    binary, ppd = files[wanted[0]], gzip.decompress(files[wanted[1]])
    verify(number, binary, ppd)
    return len(binary).to_bytes(4) + binary + ppd


def verify(number, binary, ppd):
    if digest(binary) != FILTER or digest(ppd) != MODELS[number]:
        raise ValueError("Driver files changed")


def configure(api, name, data, *, admin=subprocess.run):
    import shutil
    import tempfile
    match = re.fullmatch(r"HP-DeskJet-([0-9]{4})-Official-[0-9a-f]{24}", name)
    if not match or match[1] not in MODELS:
        raise ValueError
    number = match[1]
    directory = HOME / name
    queues = api.getPrinters()
    args = ["/usr/bin/lpadmin", "-h", SOCKET]
    if data is None:
        uri = (directory / "uri").read_text()
        if name != queue(number, uri) or queues.get(name, {}).get("device-uri") != uri:
            raise ValueError
        if api.getJobs(which_jobs="not-completed", my_jobs=False):
            raise ValueError
        admin(args + ["-x", name], check=True, timeout=20)
        shutil.rmtree(directory)
        return
    length = int.from_bytes(data[:4])
    binary, ppd = data[4:4+length], data[4+length:]
    verify(number, binary, ppd)
    found = dict(devices(api))
    if name in queues or directory.exists() or name not in found:
        raise ValueError
    uri = found[name][1]
    directive = b'*cupsFilter: "application/vnd.cups-raster 0 hpcups"'
    if ppd.count(directive) != 1:
        raise ValueError
    # hpcups 3.26.6 takes pure black out of an RGBW page and never sends it to these models. Plain RGB arrives whole.
    ppd = ppd.replace(b"/cupsColorSpace 17/", b"/cupsColorSpace 1/")
    with tempfile.TemporaryDirectory(dir=HOME) as stage:
        temp = Path(stage)
        for item, body, mode in (("uri", uri.encode(), 0o600), ("hpcups", binary, 0o755),
                                 ("driver.ppd", ppd.replace(directive, directive.replace(b"hpcups", b"bros-hp")), 0o644)):
            (temp / item).write_bytes(body)
            (temp / item).chmod(mode)
        temp.chmod(0o755)
        temp.rename(directory)
    try:
        admin(args + ["-p", name, "-E", "-v", uri, "-P", str(directory / "driver.ppd"),
                      "-o", "printer-is-shared=false", "-o", "printer-error-policy=abort-job"],
              check=True, timeout=20)
    except Exception:
        if name not in api.getPrinters():
            shutil.rmtree(directory)
        raise


if __name__ == "__main__":
    import cups
    if os.getuid() or len(sys.argv) != 3 or sys.argv[1] not in ("install", "remove"):
        raise SystemExit(1)
    os.environ.clear()
    os.environ["PATH"] = "/usr/bin"
    HOME.mkdir(mode=0o755, exist_ok=True)
    with (HOME / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        configure(cups.Connection(host=SOCKET), sys.argv[2],
                  sys.stdin.buffer.read(8 << 20) if sys.argv[1] == "install" else None)
