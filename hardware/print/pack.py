"""Build the offline description blocks from pinned free archives, without installers."""
from collections import defaultdict
from compression import zstd
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tarfile
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hardware.lib.print_pack import Pack, identity

PINS = json.loads(Path(__file__).with_name("drivers.json").read_text())


def members(source, name):
    pin = PINS[name]
    path = source / pin["filename"]
    if path.stat().st_size != pin["size"] or sha256(path.read_bytes()).hexdigest() != pin["sha256"]:
        raise ValueError(f"Unverified archive {name}")
    with tarfile.open(path, "r|zst") as archive:
        for item in archive:
            if item.isfile():
                yield item.name, archive.extractfile(item).read()


def fields(body, tag):
    return re.findall(rb"^\*" + tag + rb':\s*"([^"]*)"', body, re.M)


def compressed(path, body):
    data = zstd.compress(body, level=17)
    path.write_bytes(data)
    return len(data)


class Builder:
    def __init__(self, root):
        self.root = root
        self.index = {"format": 1, "files": {}, "ids": defaultdict(list)}
        self.block, self.buffer = 0, bytearray()
        self.total = 0

    def flush(self):
        if not self.buffer:
            return
        self.total += compressed(self.root / f"{self.block:05}.zst", self.buffer)
        self.block += 1
        self.buffer.clear()

    def add(self, name, body, kind=None, devices=()):
        if len(self.buffer) + len(body) > 8 << 20:
            self.flush()
        self.index["files"][name] = (f"{self.block:05}.zst", len(self.buffer), len(body), sha256(body).hexdigest())
        self.buffer.extend(body)
        if kind:
            embedded = [d.decode("latin1") for d in fields(body, b"1284DeviceID")]
            for key in sorted(set(filter(None, map(identity, embedded or devices)))):
                self.index["ids"][key].append((kind, name))

    def verify(self):
        self.flush()
        compressed(self.root / "index.zst", json.dumps(self.index, separators=(",", ":"), sort_keys=True).encode())
        pack = Pack(self.root)
        for name in self.index["files"]:
            pack.restore(name)
        print("Verified", len(pack.files), "descriptions,", len(pack.ids), "exact IDs,", self.block, "blocks")


def save(path, data, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(0o755 if executable else 0o644)


def foomatic(source, builder):
    links = defaultdict(set)
    for name, data in members(source, "foomatic-db"):
        if "/printer/" in name and name.endswith(".xml"):
            root = ET.fromstring(data)
            ids = [node.text for node in root.findall("./autodetect//ieee1284") if node.text]
            for ppd in root.findall("./drivers/driver/ppd"):
                if ppd.text:
                    links[ppd.text.strip()].update(ids)
        if "/licenses/" in name or name.endswith("COPYING"):
            save(builder.root / name, data)
    for name, raw in members(source, "foomatic-db-ppds"):
        if "/licenses/" in name:
            save(builder.root / name, raw)
        if not name.lower().endswith(".ppd.gz"):
            continue
        body = gzip.decompress(raw)
        key = name.split("/source/")[-1][:-3]
        # A plain PostScript PPD requires no external model-specific executable.
        safe = not re.search(rb"(?im)^\*\s*(?:cupsFilter|cupsPreFilter|Foomatic|cupsCommands|cupsPortMonitor)", body)
        builder.add(key, body, "ps" if safe else None, links[key])
    builder.flush()


def hp(source, builder):
    allowed = set()
    for name, data in members(source, "hplip"):
        if name.endswith("/models.dat"):
            for section in data.decode().split("\n[")[1:]:
                model, _, text = section.partition("]")
                if "\nplugin=0\n" in text and "\nfw-download=False\n" in text:
                    allowed.add(model)
        if name == "usr/lib/cups/filter/hpcups":
            save(builder.root / "hpcups", data, True)
        if "/licenses/" in name:
            save(builder.root / name, data)
        if not name.startswith("usr/share/ppd/HP/hp-") or not name.endswith(".ppd.gz"):
            continue
        model = name.split("/hp-")[-1][:-7]
        body = gzip.decompress(data)
        if model in allowed and fields(body, b"cupsFilter") == [b"application/vnd.cups-raster 0 hpcups"] and not fields(body, b"cupsFilter2"):
            builder.add(name[:-3], body, "hp")
    builder.flush()


def gutenprint(source, builder):
    for name, data in members(source, "gutenprint"):
        if name.startswith(("usr/lib/gutenprint/5.3/modules/", "usr/share/gutenprint/5.3/xml/",
                            "usr/lib/libgutenprint.so.", "usr/share/licenses/")) or name in (
                "usr/lib/cups/driver/gutenprint.5.3", "usr/lib/cups/filter/rastertogutenprint.5.3") or name.endswith(".mo"):
            if name.startswith("usr/lib/libgutenprint.so."):
                name = "usr/lib/libgutenprint.so.9"
            save(builder.root / name, data, name.startswith("usr/lib/cups/"))
        if "/xml/printers/" in name and name.endswith(".xml"):
            for node in ET.fromstring(data).iter():
                key = identity(node.get("deviceid", ""))
                driver = node.get("driver", "")
                if key and re.fullmatch("[a-zA-Z0-9_-]+", driver):
                    builder.index["ids"][key].append(("gutenprint", driver))


def build(source, root):
    builder = Builder(root)
    for part in (foomatic, hp, gutenprint):
        before = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
        part(source, builder)
        after = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
        print(part.__name__, after - before, "bytes before packaging", flush=True)
    builder.verify()
    save(root / "sources.json", Path(__file__).with_name("drivers.json").read_bytes())


if __name__ == "__main__":
    build(*map(Path, sys.argv[1:]))
