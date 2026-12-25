#!/usr/bin/env python3
"""Make a frozen house-package builder root from hash-pinned package files, with no guest.

The archive holds the packages' files and local pacman database entries plus the pinned
makepkg.conf and pacman.conf, and is byte-for-byte reproducible from the same inputs.
See docs/HOUSE-PACKAGES.md, "Builders".
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
PINS = HERE / "builder-pins"
SHA256 = re.compile(r"[0-9a-f]{64}")
PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+:@-]*\.pkg\.tar\.zst")
NAME = re.compile(r"[A-Za-z0-9@._+-]+")
ZSTD = "/usr/bin/zstd"
EXTRA = ("base-devel", "pacman", "fakeroot", "zstd", "libarchive", "git", "pkgconf")
DEFAULT_EXCLUDE = ("hyprland", "bros-halfpipe", "bros-halfpipe-devel")
V_LEVEL = re.compile(r"x86[-_]64[-_]v[234]|[-_]v[234](?=[-_.]|$)", re.I)
BAD_FLAGS = re.compile(r"-march=(?!x86-64(?![-\w]))\S+|-mtune=(?!generic\b)\S+|-m(?:arch|cpu)=native", re.I)
SKIP = {".PKGINFO", ".MTREE", ".BUILDINFO", ".INSTALL", ".CHANGELOG", ".SIGN"}


class Refusal(Exception):
    pass


def need(condition, message):
    if not condition:
        raise Refusal(message)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bare(dep):
    return re.split(r"[<>=:]", dep, maxsplit=1)[0]


def read_pins(path):
    pins = {}
    for number, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split(None, 1)
        need(len(parts) == 2 and SHA256.fullmatch(parts[0]), f"{path}:{number}: not a SHA-256 line.")
        name = parts[1].lstrip("*").strip()
        need(PACKAGE.fullmatch(name) and name not in pins, f"{path}:{number}: bad or repeated file name {name!r}.")
        pins[name] = parts[0]
    return pins


def read_lock(path, expected_sha256):
    need(SHA256.fullmatch(expected_sha256 or ""), "Supply the SHA-256 of the sealed lock.")
    need(sha256_file(path) == expected_sha256, "The lock differs from its pin.")
    rows = json.loads(Path(path).read_text())["packages"]
    pins = {}
    for key, row in rows.items():
        name = row["filename"]
        need(PACKAGE.fullmatch(name) and SHA256.fullmatch(row["sha256"]), f"Bad lock row for {name!r}.")
        pins[name] = row["sha256"]
    return pins


def parse_pkginfo(text):
    info = {}
    for line in text.splitlines():
        if line.startswith("#") or " = " not in line:
            continue
        key, value = line.split(" = ", 1)
        info.setdefault(key.strip(), []).append(value.strip())
    return info


def read_package(path):
    """Return (.PKGINFO text, parsed) by streaming the archive until .PKGINFO."""
    process = subprocess.Popen([ZSTD, "-dcq", "--", str(path)], stdout=subprocess.PIPE)
    try:
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            for member in archive:
                if member.name == ".PKGINFO":
                    text = archive.extractfile(member).read().decode()
                    return text, parse_pkginfo(text)
    finally:
        process.stdout.close()
        process.wait()
    raise Refusal(f"{Path(path).name} has no .PKGINFO.")


def check_generic(filename, info, text):
    need(not V_LEVEL.search(filename), f"{filename}: a v2/v3/v4 package is not generic x86-64.")
    arch = info.get("arch", [""])[0]
    need(arch in ("x86_64", "any"), f"{filename}: .PKGINFO arch {arch!r} is not x86_64 or any.")
    need(not re.search(r"x86[-_]64[-_]v[234]", text, re.I), f"{filename}: .PKGINFO names an x86-64 level.")
    for line in text.splitlines():
        if line.startswith(("makepkgopt", "arch", "packager", "pkgbase", "builddate")):
            need(not BAD_FLAGS.search(line), f"{filename}: .PKGINFO records a non-generic build flag.")


def check_makepkg_conf(path):
    text = Path(path).read_text()
    code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    joined = "\n".join(code).replace("\\\n", " ")
    need("-march=native" not in joined, "makepkg.conf uses -march=native.")
    need(not re.search(r"-march=x86-64-v[234]", joined), "makepkg.conf targets an x86-64 level.")
    need(re.search(r'^CARCH="x86_64"$', joined, re.M), "makepkg.conf must set CARCH=x86_64.")
    need("-march=x86-64 " in joined and "-mtune=generic" in joined,
         "makepkg.conf must set -march=x86-64 and -mtune=generic.")
    need(not BAD_FLAGS.search(joined), "makepkg.conf has a non-generic -march or -mtune.")


def recipe_wants(recipe):
    output = subprocess.check_output(
        ["/usr/bin/bash", "-c", 'source "$1"; printf "%s\\n" "${depends[@]}" "${makedepends[@]}"', "-", str(recipe)],
        text=True, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, stdin=subprocess.DEVNULL)
    return output.split()


def resolve(pool, lock_pins, supplement, wanted, exclude):
    """Choose a package for every wanted name or dependency, from files in POOL."""
    candidates = {}
    for path in sorted(pool.glob("*.pkg.tar.zst")):
        text, info = read_package(path)
        name = info["pkgname"][0]
        pinned = path.name in lock_pins or path.name in supplement
        candidates.setdefault(name, []).append((not pinned, path.name, path, text, info))
    provides = {}
    for name, rows in candidates.items():
        for row in rows:
            provides.setdefault(name, name)
            for item in row[4].get("provides", []):
                provides.setdefault(bare(item), name)
    chosen, missing, queue = {}, set(), [bare(w) for w in wanted]
    while queue:
        dep = queue.pop()
        name = dep if dep in candidates else provides.get(dep)
        if name is None:
            missing.add(dep)
            continue
        if name in chosen or name in exclude:
            continue
        rows = sorted(candidates[name], key=lambda row: (row[0], row[1]))
        chosen[name] = rows[0]
        queue += [bare(d) for d in rows[0][4].get("depend", [])]
    need(not missing, "Unresolved dependencies: " + ", ".join(sorted(missing)))
    return chosen


def extract(package, root, dirs):
    """Extract one package into ROOT; returns its file list. DIRS collects directory modes."""
    entries = []
    process = subprocess.Popen([ZSTD, "-dcq", "--", str(package)], stdout=subprocess.PIPE)
    try:
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            for member in archive:
                name = member.name
                if name in SKIP or name.startswith(".") and "/" not in name:
                    continue
                need(not name.startswith("/") and ".." not in Path(name).parts and name.strip("./"),
                     f"{package.name}: unsafe member {name!r}.")
                name = name.rstrip("/")
                target = root / name
                need(member.isdir() or member.isreg() or member.issym() or member.islnk(),
                     f"{package.name}: {name} is a special file.")
                target.parent.mkdir(parents=True, exist_ok=True)
                if member.isdir():
                    target.mkdir(exist_ok=True)
                    dirs[name] = member.mode & 0o7777
                    entries.append(name + "/")
                    continue
                need(not (target.exists() or target.is_symlink()), f"{package.name}: {name} is already owned.")
                if member.issym():
                    os.symlink(member.linkname, target)
                elif member.islnk():
                    source = root / member.linkname
                    need(source.is_file() and not source.is_symlink(), f"{package.name}: bad hardlink {name}.")
                    shutil.copyfile(source, target)
                    os.chmod(target, member.mode & 0o777 | 0o600)
                    dirs[name] = member.mode & 0o7777
                else:
                    with open(target, "wb") as out:
                        shutil.copyfileobj(archive.extractfile(member), out)
                    os.chmod(target, member.mode & 0o777 | 0o600)
                    dirs[name] = member.mode & 0o7777
                entries.append(name)
        # tarfile stops at the end marker. Drain block padding before closing
        # the pipe so a healthy decoder cannot receive SIGPIPE on its last write.
        while process.stdout.read(65536):
            pass
    finally:
        process.stdout.close()
        status = process.wait()
    need(status == 0, f"{package.name}: zstd failed.")
    return entries


def desc_text(info, text, epoch, files_size):
    def field(tag, values):
        return f"%{tag}%\n" + "\n".join(values) + "\n\n" if values else ""
    one = lambda key: info.get(key, [])[:1]
    return "".join([
        field("NAME", one("pkgname")), field("VERSION", one("pkgver")), field("BASE", one("pkgbase")),
        field("DESC", one("pkgdesc")), field("URL", one("url")), field("ARCH", one("arch")),
        field("BUILDDATE", one("builddate")), field("INSTALLDATE", [str(epoch)]),
        field("PACKAGER", one("packager")), field("SIZE", one("size")), field("REASON", ["1"]),
        field("LICENSE", info.get("license", [])), field("VALIDATION", ["none"]),
        field("DEPENDS", info.get("depend", [])), field("OPTDEPENDS", info.get("optdepend", [])),
        field("CONFLICTS", info.get("conflict", [])), field("PROVIDES", info.get("provides", [])),
        field("REPLACES", info.get("replaces", [])),
    ])


def write_db(root, name, info, text, entries, epoch):
    version = info["pkgver"][0]
    desc = f"var/lib/pacman/local/{name}-{version}"
    (root / desc).mkdir(parents=True, exist_ok=True)
    (root / desc / "desc").write_text(desc_text(info, text, epoch, 0))
    files = "%FILES%\n" + "".join(e + "\n" for e in sorted(entries)) + "\n"
    backup = [item.split("\t")[0] for item in info.get("backup", [])]
    if backup:
        files += "%BACKUP%\n" + "".join(f"{b}\t{'0' * 32}\n" for b in backup) + "\n"
    (root / desc / "files").write_text(files)


def archive_root(root, dirs, epoch, destination):
    """Deterministic tar.zst of ROOT: sorted, fixed mtime, numeric root owner, no extras."""
    paths = []
    for current, names, files in os.walk(root):
        for name in names + files:
            paths.append(os.path.relpath(os.path.join(current, name), root))
    out = open(destination, "wb")
    process = subprocess.Popen([ZSTD, "-q", "-T1", "-10", "-c"], stdin=subprocess.PIPE, stdout=out)
    with tarfile.open(fileobj=process.stdin, mode="w|", format=tarfile.GNU_FORMAT) as archive:
        for rel in sorted(paths):
            full = root / rel
            status = full.lstat()
            member = tarfile.TarInfo(rel)
            member.mtime, member.uid, member.gid, member.uname, member.gname = epoch, 0, 0, "", ""
            if stat.S_ISDIR(status.st_mode):
                member.type, member.mode = tarfile.DIRTYPE, dirs.get(rel, 0o755)
                archive.addfile(member)
            elif stat.S_ISLNK(status.st_mode):
                member.type, member.linkname, member.mode = tarfile.SYMTYPE, os.readlink(full), 0o777
                archive.addfile(member)
            else:
                member.size, member.mode = status.st_size, dirs.get(rel, 0o644)
                with open(full, "rb") as stream:
                    archive.addfile(member, stream)
    process.stdin.close()
    need(process.wait() == 0, "zstd failed.")
    out.close()


def verify_signature(path):
    signature = Path(str(path) + ".sig")
    if not signature.is_file():
        return False
    return subprocess.run(["/usr/bin/pacman-key", "--verify", str(signature), str(path)],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def build(args):
    need(args.recipe or args.want, "Give a recipe or at least one --want.")
    epoch = args.source_date_epoch if args.source_date_epoch is not None else os.environ.get("SOURCE_DATE_EPOCH")
    need(epoch is not None and str(epoch).isdigit(), "Set SOURCE_DATE_EPOCH or --source-date-epoch.")
    epoch = int(epoch)
    need(NAME.fullmatch(args.name), "Bad builder name.")
    makepkg_conf, pacman_conf = Path(args.makepkg_conf), Path(args.pacman_conf)
    check_makepkg_conf(makepkg_conf)
    lock_pins = read_lock(args.lock, args.lock_sha256) if args.lock else {}
    supplement = read_pins(args.pins)
    for name in lock_pins.keys() & supplement.keys():
        need(lock_pins[name] == supplement[name], f"{name}: the lock and the supplement disagree.")
    wanted = (recipe_wants(args.recipe) if args.recipe else []) + list(args.want or []) + list(EXTRA)
    pool = Path(args.pool)
    chosen = resolve(pool, lock_pins, supplement, wanted, set(DEFAULT_EXCLUDE) | set(args.exclude or []))
    rows = []
    for name, (unpinned, filename, path, text, info) in sorted(chosen.items()):
        need(not unpinned, f"{filename}: not pinned by the lock or the supplement list.")
        pin = supplement.get(filename) or lock_pins[filename]
        need(sha256_file(path) == pin, f"{filename}: SHA-256 does not match its pin.")
        check_generic(filename, info, text)
        origin = "lock" if filename in lock_pins else "supplement"
        rows.append({"name": name, "version": info["pkgver"][0], "arch": info["arch"][0], "filename": filename,
                     "sha256": pin, "origin": origin,
                     "signature_verified": verify_signature(path) if args.verify_signatures else False})
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="house-builder-", dir=args.work))
    try:
        root, dirs = work / "root", {}
        root.mkdir()
        owners = {}
        for row in rows:
            _, _, path, text, info = chosen[row["name"]]
            entries = extract(path, root, dirs)
            for entry in entries:
                if not entry.endswith("/"):
                    need(owners.setdefault(entry, row["name"]) == row["name"], f"{entry} is owned twice.")
            write_db(root, row["name"], info, text, entries, epoch)
        (root / "var/lib/pacman/local/ALPM_DB_VERSION").write_text("9\n")
        # Pacman resolves these directories even for an offline dependency
        # check. Installed systems normally create them outside the archives.
        for directory in ("etc/pacman.d/gnupg", "etc/pacman.d/hooks", "var/cache/pacman/pkg", "var/log"):
            (root / directory).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(makepkg_conf, root / "etc/makepkg.conf")
        shutil.copyfile(pacman_conf, root / "etc/pacman.conf")
        for item in ("etc/makepkg.conf", "etc/pacman.conf", "var/lib/pacman/local/ALPM_DB_VERSION"):
            os.chmod(root / item, 0o644)
        archive = out / f"{args.name}-arch-builder.tar.zst"
        archive_root(root, dirs, epoch, archive)
    finally:
        for current, names, _ in os.walk(work):
            for name in names:
                directory = Path(current) / name
                if not directory.is_symlink():
                    directory.chmod(0o755)
        shutil.rmtree(work, ignore_errors=True)
    digest = sha256_file(archive)
    receipt = {"format": 1, "name": args.name, "archive": archive.name, "sha256": digest,
               "size": archive.stat().st_size, "arch": "x86_64", "source_date_epoch": epoch,
               "makepkg_conf_sha256": sha256_file(makepkg_conf), "pacman_conf_sha256": sha256_file(pacman_conf),
               "lock_sha256": args.lock_sha256 if args.lock else None, "packages": rows}
    (out / "builder-receipt.json").write_text(json.dumps(receipt, indent=1, sort_keys=True) + "\n")
    (out / f"{archive.name}.sha256").write_text(f"{digest}  {archive.name}\n")
    print(digest)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="builder name, e.g. halfpipe")
    parser.add_argument("--recipe", help="PKGBUILD whose depends and makedepends are wanted")
    parser.add_argument("--want", action="append", help="extra package name (repeatable)")
    parser.add_argument("--exclude", action="append", help="package never put in the root (repeatable)")
    parser.add_argument("--pool", required=True, help="directory of package files")
    parser.add_argument("--lock", help="sealed release lock.json")
    parser.add_argument("--lock-sha256", help="pinned SHA-256 of the lock")
    parser.add_argument("--pins", default=str(PINS / "SHA256SUMS"))
    parser.add_argument("--makepkg-conf", default=str(PINS / "makepkg.conf"))
    parser.add_argument("--pacman-conf", default=str(PINS / "pacman.conf"))
    parser.add_argument("--source-date-epoch", type=int)
    parser.add_argument("--verify-signatures", action="store_true")
    parser.add_argument("--work", help="directory for the temporary root (default: system temp)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        need(os.geteuid() != 0, "Run as an ordinary user.")
        return build(args)
    except Refusal as error:
        print(f"make-house-builder: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
