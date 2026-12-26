"""Corresponding source for the printing packages, from the local source store.

plan ROOT [--pack PACK]       list the recipe and upstream files each package still needs,
                               and with the output of pack.py, each driver in it
assemble ROOT PACKAGES OUTPUT  write one source archive per package that has every input,
                               plus a house build receipt for each BrOS package

ROOT uses the source store layout (recipe-NAME/recipe-NAME-TAG.tar.gz and
source-NAME/FILE). PACKAGES is the build.py output with packages.json.
Every upstream file is checked against the checksums in the Arch recipe.
A package with printer drivers inside carries their source too, named by the
list in that package.
Nothing is fetched, extracted to disk or run.
"""
import argparse
from fnmatch import fnmatchcase
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
PINS = HERE / "stock.json"
TOOLS = ("build.py", "stock.json", "sources.py", "README.md")
PACK_TOOLS = ("hardware/print/pack.py", "hardware/print/epson.py", "hardware/print/laser.py", "hardware/print/rastertopclxl.py",
              "hardware/print/drivers.json", "hardware/print/LICENSES.md", "hardware/lib/print_pack.py",
              "hardware/print/drivers/build.py", "hardware/print/drivers/SHA256SUMS")
READY_BUILT = b"\x7fELF", b"!<arch>\n", b"MZ\x90"


def digest(data, algorithm="sha256"):
    if algorithm.startswith("git-"):
        data, algorithm = gzip.decompress(data), algorithm[4:]
    return hashlib.new(algorithm, data).hexdigest()


def tag(version):
    return version.replace(":", "-")


def recipe_path(root, base, version):
    return root / f"recipe-{base}" / f"recipe-{base}-{tag(version)}.tar.gz"


def read_recipe(path):
    """Return the recipe's files and its parsed .SRCINFO, without touching the disk."""
    files = {}
    with tarfile.open(path, "r:gz") as archive:
        for member in archive:
            if not member.isfile():
                continue
            parts = Path(member.name).parts
            if len(parts) < 2 or ".." in parts or member.name.startswith("/"):
                raise ValueError(f"Unexpected recipe member {member.name}")
            files["/".join(parts[1:])] = archive.extractfile(member).read()
    if ".SRCINFO" not in files or "PKGBUILD" not in files:
        raise ValueError(f"{path.name} has no PKGBUILD and .SRCINFO")
    info = {}
    for line in files[".SRCINFO"].decode().splitlines():
        key, sep, value = line.strip().partition(" = ")
        if sep and (line.startswith("\t") or key == "pkgbase"):
            info.setdefault(key, []).append(value)
    return files, info


def upstream(info):
    """Map each remote source the recipe verifies to (filename, url, algorithm, checksum)."""
    sources = info.get("source", [])
    for algorithm in ("sha256", "b2", "sha512"):
        sums = info.get(f"{algorithm}sums")
        if sums:
            break
    else:
        raise ValueError("The recipe has no source checksums.")
    if len(sums) != len(sources):
        raise ValueError("The recipe's sources and checksums differ in number.")
    rows = []
    for entry, checksum in zip(sources, sums):
        name, _, url = entry.rpartition("::")
        url = url or entry
        if "://" not in url:
            continue  # A recipe file, carried in the recipe archive.
        if url.startswith("git+"):
            # makepkg checks `git archive --format tar COMMIT`. Carry that exact tar, gzipped.
            repo, _, fragment = url[4:].partition("#")
            commit = fragment.removeprefix("commit=")
            if not re.fullmatch(r"[0-9a-f]{40}", commit):
                raise ValueError(f"Pin {url} to a full commit.")
            rows.append((f"{repo.rstrip('/').rsplit('/', 1)[-1].removesuffix('.git')}-{commit}.tar.gz",
                         url, "git-" + ("blake2b" if algorithm == "b2" else algorithm), checksum))
            continue
        filename = name or url.rsplit("/", 1)[-1].split("#")[0].split("?")[0]
        if checksum == "SKIP":
            if filename.endswith((".sig", ".asc", ".sign")):
                continue
            raise ValueError(f"The recipe does not pin {filename}.")
        rows.append((filename, url, "blake2b" if algorithm == "b2" else algorithm, checksum))
    return rows


def plan(root, pins):
    missing = {}
    for stock, pin in pins.items():
        base = pin.get("base", stock)
        recipe = recipe_path(root, base, pin["version"])
        if not recipe.is_file():
            missing[stock] = [str(recipe.relative_to(root))]
            continue
        _, info = read_recipe(recipe)
        need = []
        for filename, url, algorithm, checksum in upstream(info):
            path = root / f"source-{base}" / filename
            if not path.is_file():
                need.append(f"source-{base}/{filename} ({url})")
            elif digest(path.read_bytes(), algorithm) != checksum:
                need.append(f"source-{base}/{filename} (checksum differs from the recipe)")
        need += [f"{item} (see stock.json)" for item in pin.get("extra_sources", [])
                 if not (root / f"source-{base}" / item).is_file()]
        if need:
            missing[stock] = need
    return missing


def drivers(package):
    """What pack.py put into this package, by its own list."""
    with tarfile.open(package, "r:zst") as archive:
        try:
            return json.loads(archive.extractfile("usr/share/bros-print/pack/sources.json").read())
        except KeyError:
            return {}


def plan_drivers(root, pins):
    missing = plan(root, {name: pin for name, pin in pins.items() if "version" in pin})
    for name, pin in pins.items():
        path = root / f"source-{name}" / pin["filename"]
        if pin.get("is_source") and not (path.is_file() and digest(path.read_bytes()) == pin["sha256"]):
            missing[name] = [str(path.relative_to(root))]
    return missing


def without(data, patterns):
    """The same archive without the ready-built programs that came with no source. Also says which they were."""
    raw, gone = io.BytesIO(), {}
    with tarfile.open(fileobj=io.BytesIO(data)) as old, tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as new:
        for member in old:
            body = old.extractfile(member).read() if member.isfile() else b""
            path = member.name.partition("/")[2]
            if any(fnmatchcase(path, pattern) for pattern in patterns):
                gone[path] = digest(body)
            elif body.startswith(READY_BUILT):
                raise ValueError(f"{member.name} is ready-built. Find its source or leave it out in drivers.json.")
            else:
                new.addfile(member, io.BytesIO(body) if member.isfile() else None)
    return gzip.compress(raw.getvalue(), 9, mtime=0), gone


def driver_entries(root, pins):
    """The source of every packed driver, with a paragraph on each for SOURCE.md."""
    entries, lines = {}, ["", "## The printer drivers inside it", "",
                          "`python3 bros/hardware/print/pack.py` built them from the archives named in `bros/hardware/print/drivers.json`. Arch built",
                          "each one, except the drivers whose recipe is BrOS's own. `bros/hardware/print/drivers/build.py` builds those.",
                          "`bros/hardware/print/LICENSES.md` has the license of each group. A printer description from Foomatic is its own",
                          "source. The package holds each one unchanged, with its notice."]
    for name, pin in pins.items():
        place = f"drivers/{name}"
        if pin.get("is_source"):
            entries[f"{place}/{pin['filename']}"] = (root / f"source-{name}" / pin["filename"]).read_bytes()
            lines += ["", f"- `{place}/{pin['filename']}`: the database that the index of printer IDs is made from"]
        if "version" not in pin:
            continue
        files, info = read_recipe(recipe_path(root, name, pin["version"]))
        entries |= {f"{place}/recipe/{file}": data for file, data in files.items()}
        lines += ["", f"- `{place}/recipe/`: {'Arch' if '://' in pin['recipe'] else 'BrOS'}'s recipe for {name} {pin['version']}, {pin['recipe']}"]
        for filename, url, algorithm, checksum in upstream(info):
            data, gone = (root / f"source-{name}" / filename).read_bytes(), {}
            if pin.get("leave_out"):
                data, gone = without(data, pin["leave_out"])
                filename = filename.removesuffix(".tar.gz") + "-trimmed.tar.gz"
            entries[f"{place}/upstream/{filename}"] = data
            lines.append(f"- `{place}/upstream/{filename}`: {url}, {algorithm} `{checksum}`" + (" before trimming" if gone else ""))
            if gone:
                lines.append("  That archive also held these ready-built programs. The packed driver uses none of them, so they were left out:")
                lines += [f"  - `{path}` sha256 `{value}`" for path, value in sorted(gone.items())]
    return entries, lines


def tar_bytes(entries, epoch):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as archive:
        for name in sorted(entries):
            data = entries[name]
            member = tarfile.TarInfo(name)
            member.size, member.mtime, member.mode = len(data), epoch, 0o644
            member.uid = member.gid = 0
            member.uname = member.gname = "root"
            archive.addfile(member, io.BytesIO(data))
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", compresslevel=9, mtime=0) as stream:
        stream.write(raw.getvalue())
    return out.getvalue()


def notice(stock, pin, row, recipe, sources, more=()):
    house = row["origin"] == "bros"
    lines = [f"# Source for {row['name']} {row['version']}", "",
             f"This archive is the corresponding source for the {row['name']} binary that BrOS ships.",
             f"Arch Linux built {stock} {pin['version']} from the recipe in `recipe/` and the upstream",
             "files in `upstream/`. Each upstream file matches the checksum in that recipe."]
    if house:
        lines += ["BrOS repackaged that signed Arch binary with `bros/build.py`, without rebuilding it.",
                  "The repack keeps every upstream file and notice. It moves service and configuration",
                  "templates under /usr/share/bros-print and renames the package with a bros- prefix."]
    lines += ["", f"- Arch binary: `{pin['filename']}` sha256 `{pin['sha256']}`",
              f"- Arch recipe: {pin['source']}", f"- Recipe archive sha256: `{recipe}`"]
    lines += [f"- `upstream/{name}`: {url}" for name, url in sources]
    lines += more
    return ("\n".join(lines) + "\n").encode()


def assemble(root, packages, output, commit, reproduced, pins):
    rows = json.loads((packages / "packages.json").read_text())
    missing = plan(root, pins)
    made = {}
    for stock, pin in pins.items():
        if stock in missing:
            continue
        base = pin.get("base", stock)
        row = rows[stock]
        package = packages / row["filename"]
        if digest(package.read_bytes()) != row["sha256"]:
            raise ValueError(f"{row['filename']} differs from packages.json")
        held, more = drivers(package), []
        if need := [item for needed in plan_drivers(root, held).values() for item in needed]:
            missing[stock] = need
            continue
        recipe = recipe_path(root, base, pin["version"])
        files, info = read_recipe(recipe)
        entries = {f"recipe/{name}": data for name, data in files.items()}
        listed = []
        for filename, url, _, _ in upstream(info):
            entries[f"upstream/{filename}"] = (root / f"source-{base}" / filename).read_bytes()
            listed.append((filename, url))
        for filename in pin.get("extra_sources", []):
            entries[f"upstream/{filename}"] = (root / f"source-{base}" / filename).read_bytes()
            listed.append((filename, "see stock.json"))
        if row["origin"] == "bros":
            entries |= {f"bros/{name}": (HERE / name).read_bytes() for name in TOOLS}
        if held:
            entries |= {f"bros/{name}": (HERE.parents[1] / name).read_bytes() for name in PACK_TOOLS}
            carried, more = driver_entries(root, held)
            entries |= carried
        entries["SOURCE.md"] = notice(stock, pin, row, digest(recipe.read_bytes()), listed, more)
        entries["SHA256SUMS"] = "".join(f"{digest(data)}  {name}\n"
                                        for name, data in sorted(entries.items())).encode()
        epoch = builddate(package)
        name = f"{row['name']}-{tag(row['version'])}-source.tar.gz"
        body = tar_bytes(entries, epoch)
        output.mkdir(parents=True, exist_ok=True)
        (output / name).write_bytes(body)
        source = {"name": name, "sha256": digest(body), "size": len(body)}
        made[stock] = source
        if row["origin"] != "bros":
            continue
        shutil.copyfile(package, output / row["filename"])
        receipt = {
            "format": 2, "fork": {"name": row["name"]}, "fork_commit": commit, "source_date_epoch": epoch,
            "build_path": "/var/tmp/bros-print/build", "builder_sha256": digest((HERE / "build.py").read_bytes()),
            "builder_material": {"kind": "rootfs-archive", "name": "none: repack of a signed Arch binary"},
            "stock": {"name": stock, "version": pin["version"], "arch": "x86_64", "sha256": pin["sha256"],
                      "origin": "extra"},
            "ship": row["filename"],
            "packages": [{"name": row["filename"], "sha256": row["sha256"], "size": row["size"], "ship": True}],
            "source": source, "reproduced": reproduced,
        }
        (output / f"{row['name']}.house-build.json").write_text(json.dumps(receipt, indent=1) + "\n")
    return made, missing


def builddate(package):
    with tarfile.open(package, "r:zst") as archive:
        for line in archive.extractfile(".PKGINFO").read().decode().splitlines():
            if line.startswith("builddate = "):
                return int(line[12:])
    raise ValueError(f"{package.name} has no build date")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("plan")
    check.add_argument("root", type=Path)
    check.add_argument("--pack", type=Path)
    build = commands.add_parser("assemble")
    build.add_argument("root", type=Path)
    build.add_argument("packages", type=Path)
    build.add_argument("output", type=Path)
    build.add_argument("--commit", help="BrOS commit holding build.py (default: HEAD)")
    build.add_argument("--reproduced", action="store_true", help="check.py rebuilt these packages twice")
    args = parser.parse_args(argv)
    pins = json.loads(PINS.read_text())
    if args.command == "plan":
        held = json.loads((args.pack / "sources.json").read_text()) if args.pack else {}
        missing = plan(args.root, pins) | plan_drivers(args.root, held)
        for stock in [*pins, *held]:
            print(f"{stock}: " + ("complete" if stock not in missing else "needs " + "; ".join(missing[stock])))
        return 1 if missing else 0
    commit = args.commit or subprocess.run(["git", "-C", str(HERE), "rev-parse", "HEAD"], check=True,
                                           capture_output=True, text=True).stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SystemExit("Give the 40-character BrOS commit that holds build.py.")
    made, missing = assemble(args.root, args.packages, args.output, commit, args.reproduced, pins)
    for stock, source in made.items():
        print(f"{stock}: {source['name']} {source['size']} bytes sha256 {source['sha256']}")
    for stock, need in missing.items():
        print(f"{stock}: not assembled, needs " + "; ".join(need))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
