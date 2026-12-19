#!/usr/bin/env python3
"""Build afterglow/data/places.tsv from GeoNames files (CC BY 4.0, see afterglow/data/README.md).

    python3 -I afterglow/tools/gen-places.py DOWNLOAD_DIR [OUTPUT]

DOWNLOAD_DIR holds cities15000.zip (or the unzipped cities15000.txt), admin1CodesASCII.txt and countryInfo.txt.
Nothing in DOWNLOAD_DIR is executed; the zip member is read as text. Keeps every national capital plus
every city with at least MIN_POP people, as: name, country, admin1, latitude, longitude (tab separated).
"""
import os
import sys
import zipfile

MIN_POP = 350000


def lines(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip() and not line.startswith("#"):
                yield line.rstrip("\n").split("\t")


def cities(folder):
    zpath = os.path.join(folder, "cities15000.zip")
    if os.path.exists(zpath):
        with zipfile.ZipFile(zpath) as z:
            text = z.read("cities15000.txt").decode("utf-8")
        for line in text.splitlines():
            yield line.split("\t")
    else:
        yield from lines(os.path.join(folder, "cities15000.txt"))


def main(argv):
    if not argv:
        print(__doc__, file=sys.stderr)
        return 64
    folder = argv[0]
    out = argv[1] if len(argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "places.tsv")
    countries = {f[0]: f[4] for f in lines(os.path.join(folder, "countryInfo.txt"))}
    admin1 = {f[0]: f[1] for f in lines(os.path.join(folder, "admin1CodesASCII.txt"))}
    rows = set()
    for f in cities(folder):
        name, lat, lon, fcode, cc, a1, pop = f[1], f[4], f[5], f[7], f[8], f[10], int(f[14] or 0)
        if pop < MIN_POP and fcode != "PPLC":
            continue
        region = admin1.get(f"{cc}.{a1}", "")
        if region == name:
            region = ""  # "Tokyo, Tokyo" says nothing more
        rows.add((name, countries.get(cc, cc), region, f"{float(lat):.2f}", f"{float(lon):.2f}"))
    with open(out, "w", encoding="utf-8", newline="\n") as o:
        for r in sorted(rows, key=lambda r: (r[0].casefold(), r[1], r[2])):
            o.write("\t".join(r) + "\n")
    print(f"{len(rows)} places -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
