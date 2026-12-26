"""Build the offline description blocks from pinned free archives, without installers.

pack.py ARCHIVES OUTPUT [foomatic] [gutenprint] [hp] [brlaser] [epson]. All of them without a choice. LICENSES.md says why it matters.
"""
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
from hardware.lib.print_pack import PCL6, PCL6_BLACK, PCL6_FILTER, POSTSCRIPT, Pack, commands, identity
from hardware.print import laser
from hardware.print.epson import written

PINS = json.loads(Path(__file__).with_name("drivers.json").read_text())


# What a description must say about itself. Whole sentences, so a changed license never passes unread.
GRANTS = tuple(re.sub(rb"\s+", b" ", text) for text in (
    b"""Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
    documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
    rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to
    permit persons to whom the Software is furnished to do so, subject to the following conditions: The above copyright
    notice and this permission notice shall be included in all copies or substantial portions of the Software.""",
    b"""you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the
    Free Software Foundation; either version 2 of the License, or (at your option) any later version.""",
    b"""you can redistribute it and/or modify it under the terms of the GNU General Public License version 2 or later as
    published by the Free Software Foundation.""",
    b"""you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the
    Free Software Foundation, either version 2 of the License or, at your option, any later version.""",
    b"""Redistribution of this file, with or without modification, is permitted provided that the following conditions
    are met: Redistributions of this file must reproduce the above copyright notice, this list of conditions and the
    following disclaimer in the file and documentation and/or other materials provided with the distribution."""))
# A second notice in the same file that takes the grant back, or an owner who granted nothing or only part.
DOUBTS = b"may not be provided or otherwise made available", b"Adobe Systems Incorporated", b"Amiable Technologies"

# What two licenses in HP's filter ask to have said beside the program. The package's COPYING has their terms but not this.
HP_NOTICE = b"""The BSD license in COPYING covers most of hpcups. Copyright (c) 1994-2015, HP Co. All rights reserved.
This software is based in part on the work of the Independent JPEG Group.
"""


def free(body):
    """True when every owner a description names lets anyone pass it on."""
    said = b" ".join(re.sub(rb"^\*%+[*%=\- ]*", b"", line) for line in body.splitlines() if line.startswith(b"*%"))
    said = re.sub(rb"\s+", b" ", said)
    return any(text in said for text in GRANTS) and not any(
        re.search(rb"(?i)copyright[^.]{0,30}" + text if text[:1].isupper() else text, said) for text in DOUBTS)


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
    path.write_bytes(zstd.compress(body, level=19))


class Builder:
    """Keep only the descriptions a printer's own ID can lead to. Nothing could ever choose the rest."""

    def __init__(self, root):
        self.root = root
        self.found, self.wanted = {}, defaultdict(lambda: defaultdict(set))
        self.index = {"format": 1, "files": {}, "ids": defaultdict(list)}

    def add(self, name, body, kind, devices=()):
        embedded = [d.decode("latin1") for d in fields(body, b"1284DeviceID")]
        for key in set(filter(None, map(identity, embedded or devices))):
            self.found[name] = body
            self.wanted[key][kind].add(name)

    def choose(self):
        """One description per printer and kind. The same one in several languages counts once, in English."""
        for key, kinds in sorted(self.wanted.items()):
            for kind, names in sorted(kinds.items()):
                if len(names) > 1 and names <= self.found.keys():
                    names = {name for name in names if re.search(rb"(?m)^\*LanguageVersion:\s*English", self.found[name])}
                    # Identical text under two names is one description.
                    names = set({self.found[name]: name for name in sorted(names, reverse=True)}.values())
                if len(names) == 1:
                    self.index["ids"][key].append((kind, *names))

    def finish(self):
        self.choose()
        files, buffer, block = self.index["files"], bytearray(), 0
        chosen = {name for rows in self.index["ids"].values() for kind, name in rows if name in self.found}
        for name in sorted(chosen):
            body = self.found[name]
            if len(buffer) + len(body) > 8 << 20:
                compressed(self.root / f"{block:05}.zst", buffer)
                block += 1
                buffer.clear()
            files[name] = f"{block:05}.zst", len(buffer), len(body), sha256(body).hexdigest()
            buffer.extend(body)
        compressed(self.root / f"{block:05}.zst", buffer)
        compressed(self.root / "index.zst", json.dumps(self.index, separators=(",", ":"), sort_keys=True).encode())
        pack = Pack(self.root)
        for name in pack.files:
            pack.restore(name)
        print("Verified", len(pack.files), "descriptions,", len(pack.ids), "exact IDs,", block + 1, "blocks")


def save(path, data, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(0o755 if executable else 0o644)


def foomatic(source, builder):
    links, lasers = defaultdict(set), {}
    for name, data in members(source, "foomatic-db"):
        if "/printer/" in name and name.endswith(".xml"):
            root = ET.fromstring(data)
            ids = [node.text for node in root.findall("./autodetect//ieee1284") if node.text]
            for ppd in root.findall("./drivers/driver/ppd"):
                if ppd.text:
                    links[ppd.text.strip()].update(ids)
            color = any("pxlcolor" in (node.text or "") for node in root.findall("./drivers/driver/id"))
            for device in ids:
                if commands(device) & PCL6 and not commands(device) & POSTSCRIPT and (key := identity(device)):
                    lasers[key] = device, color or key in lasers and lasers[key][1]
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
        if safe and free(body):
            builder.add(key, body, "ps", links[key])
    # Lasers that speak PCL 6 and nothing better. The filter is BrOS's own.
    save(builder.root / PCL6_FILTER, Path(__file__).with_name("rastertopclxl.py").read_bytes(), True)
    for color, name in (False, PCL6_BLACK), (True, "bros/pcl6-color.ppd"):
        builder.add(name, laser.describe(color), "pcl6", [device for device, has in lasers.values() if has == color])


def whole(body):
    """Keep black on the page. For this language hpcups 3.26.6 takes pure black out of an RGBW page and never sends it,
    so text came out hollow. HP's other descriptions for the same language use plain RGB, which arrives whole.
    """
    if fields(body, b"hpPrinterLanguage") == [b"pcl3gui2"]:
        body = body.replace(b"/cupsColorSpace 17/", b"/cupsColorSpace 1/")
        if b"cupsColorSpace 17" in body:
            raise ValueError("Unexpected color layout")
    return body


def hp(source, builder):
    save(builder.root / "usr/share/licenses/hplip/NOTICE", HP_NOTICE)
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
            builder.add(name[:-3], whole(body), "hp")


def gutenprint(source, builder):
    for name, data in members(source, "gutenprint"):
        if name.startswith(("usr/lib/gutenprint/5.3/modules/", "usr/share/gutenprint/5.3/xml/",
                            "usr/lib/libgutenprint.so.", "usr/share/licenses/")) or name in (
                "usr/lib/cups/driver/gutenprint.5.3", "usr/lib/cups/filter/rastertogutenprint.5.3"):
            if name.startswith("usr/lib/libgutenprint.so."):
                name = "usr/lib/libgutenprint.so.9"
            save(builder.root / name, data, name.startswith("usr/lib/cups/"))
        if "/xml/printers/" in name and name.endswith(".xml"):
            for node in ET.fromstring(data).iter():
                key = identity(node.get("deviceid", ""))
                driver = node.get("driver", "")
                if key and re.fullmatch("[a-zA-Z0-9_-]+", driver):
                    builder.wanted[key]["gutenprint"].add(driver)


def built(source, builder, driver, kind):
    """A driver from drivers/, which has its programs in filters/."""
    for name, data in members(source, driver):
        if name.startswith("filters/"):
            save(builder.root / name.replace(".so.1.0.0", ".so.1"), data, True)
        if "/licenses/" in name:
            save(builder.root / name, data)
        # brlaser's descriptions are made from its own source and have no notice. Each of Epson's has to grant its own license.
        if name.endswith(".ppd") and (kind == "brlaser" or free(data)):
            builder.add(name, data, kind)


def brlaser(source, builder):
    built(source, builder, "brlaser", "brlaser")


def epson(source, builder):
    built(source, builder, "epson-escpr", "epson")
    # built() kept only the free ones, so epson.py reads nothing else.
    clear = [body for name, body in sorted(builder.found.items()) if name.startswith("usr/share/ppd/epson-escpr/")]
    for name, body in written(clear):
        if not free(body):
            raise ValueError(f"No license on {name}")
        builder.add(f"epson/{name}", body, "epson")


def build(source, root, *chosen):
    builder = Builder(root)
    for part, archives in PARTS.items():
        if not chosen or part.__name__ in chosen:
            part(source, builder)
        else:
            for name in archives:
                PINS.pop(name)
    builder.finish()
    save(root / "sources.json", json.dumps(PINS, indent=2).encode() + b"\n")


PARTS = {foomatic: ("foomatic-db", "foomatic-db-ppds"), hp: ("hplip",), gutenprint: ("gutenprint",),
         brlaser: ("brlaser",), epson: ("epson-escpr",)}


if __name__ == "__main__":
    if len(sys.argv) < 3 or set(sys.argv[3:]) - {part.__name__ for part in PARTS}:
        raise SystemExit(__doc__)
    build(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:])
