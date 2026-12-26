"""Offline repack of the reviewed Arch archives. Never install or run their scripts."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile

PINS = Path(__file__).with_name("stock.json")
DATA = "usr/share/bros-print/"
# cups-filters with the drivers inside. Raise it whenever they change: the updater refuses new contents under an old version.
PACKED = "2.0.1-3.3"
DIRS = b"""d /var/cache/cups 0770 root cups -
d /var/cache/cups/rss 0775 root cups -
d /var/log/cups 0755 root root -
d /var/spool/cups 0710 root cups -
d /var/spool/cups/tmp 1770 root cups -
d /etc/cups 0755 root cups -
d /etc/cups/ssl 0700 root cups -
d /etc/cups/ppd 0755 root cups -
"""


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def put(archive, name, body):
    member = tarfile.TarInfo(name)
    member.size = len(body)
    archive.addfile(member, io.BytesIO(body))


def repack(source, dest, name, version, pack=None, release=None):
    with tarfile.open(source, "r:zst") as old, tarfile.open(dest, "w:zst", level=15) as new:
        fields = old.extractfile(".PKGINFO").read().decode().splitlines()
        lines = [line for line in fields if line.split(" = ")[0] in {
            "pkgver", "pkgdesc", "url", "arch", "builddate", "size", "license", "depend", "optdepend"}]
        lines += [f"provides = {name}={version}", f"conflict = {name}", "packager = BrOS"]
        if release:
            lines = [f"pkgver = {release}" if line.startswith("pkgver = ") else line for line in lines]
        if pack:
            paths = sorted(item for item in pack.rglob("*") if item.is_file())
            size = sum(item.stat().st_size for item in paths)
            lines = [f"size = {int(line[7:]) + size}" if line.startswith("size = ") else line for line in lines]
            licenses = json.loads((pack / "sources.json").read_text())
            lines.extend("license = " + value for value in sorted({v for pin in licenses.values() for v in pin["licenses"]}))
        put(new, ".PKGINFO", (f"pkgname = bros-{name}\n" + "\n".join(lines) + "\n").encode())
        if pack:
            for item in paths:
                rel = item.relative_to(pack).as_posix()
                data = item.read_bytes()
                member = tarfile.TarInfo(DATA + "pack/" + rel)
                member.mode = 0o755 if rel == "hpcups" or rel.startswith(("usr/lib/cups/", "filters/")) else 0o644
                member.size = len(data)
                new.addfile(member, io.BytesIO(data))
        if name == "cups":
            put(new, "usr/lib/tmpfiles.d/bros-print.conf", DIRS)
        for m in old:
            if m.name.startswith((".", "var/")) or m.name == "var":
                continue
            data = old.extractfile(m) if m.isfile() else None
            # The factory ships Poppler. Ghostscript and MuPDF are optional,
            # and advertising their cheaper conversions breaks the first PDF.
            optional = m.name in {"usr/share/cups/mime/cupsfilters-ghostscript.convs",
                                  "usr/share/cups/mime/cupsfilters-mupdf.convs"}
            if optional or m.name.startswith(("etc/", "usr/lib/systemd/")) or m.name in ("etc", "usr/lib/systemd"):
                if m.isdir():
                    continue
                # These are templates. Only the signed hook installs policy and units.
                m.name = DATA + m.name
                m.uid = m.gid = 0
                m.uname = m.gname = "root"
                m.mode = 0o644
            if m.uid or m.gid or not (m.issym() or (m.isfile() or m.isdir()) and not m.mode & 0o7022):
                raise ValueError(f"Unreviewed member {m.name}")
            m.pax_headers = {}
            new.addfile(m, data)


def build(inputs, output, pack=None):
    rows = {}
    for stock, pin in json.loads(PINS.read_text()).items():
        source = inputs / pin["filename"]
        if digest(source) != pin["sha256"]:
            raise ValueError(f"Stock archive changed: {stock}")
        version = pin["version"]
        name = stock if stock == "python-pycups" else "bros-" + stock
        packed = pack if stock == "cups-filters" else None
        release = PACKED if packed else version
        if packed and release.rpartition(".")[0] != version:
            raise ValueError(f"PACKED must build on {version}")
        target = output / f"{name}-{release}-x86_64.pkg.tar.zst"
        if name == stock:
            shutil.copyfile(source, target)
        else:
            repack(source, target, stock, version, packed, release)
        rows[stock] = dict(name=name, version=release, arch="x86_64", filename=target.name,
                           origin="extra" if stock == name else "bros",
                           size=target.stat().st_size, sha256=digest(target))
    (output / "packages.json").write_text(json.dumps(rows, indent=2) + "\n")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pack", type=Path)
    args = parser.parse_args()
    build(args.inputs, args.output, args.pack)
