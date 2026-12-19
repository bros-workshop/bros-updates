#!/usr/bin/python3 -I
"""Read-only discovery and verified Steam payload migration for the BrOS installer."""
import argparse
import array
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from migration_io import (assert_private, canonical, checked, free, json_file, key,
                          lock, relpath, require, sync_dir, write_file)

VERSION = 1
LINUX_FS = {"btrfs", "ext4"}
APP = re.compile(r"appmanifest_(\d+)\.acf\Z")
FLATPAK = ".var/app/com.valvesoftware.Steam/.local/share/Steam"
NATIVE = ".local/share/Steam"
RESERVE = 1024**3
PART_OVERHEAD = {"downloading", "temp", "libraryfolders.vdf"}


def emit(**data):
    print(json.dumps({"version": VERSION, **data}, sort_keys=True), flush=True)


def present(path):
    return os.path.lexists(path)


def mounts():
    def unescape(value):
        return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), value)

    return {
        Path(unescape(line.split()[4]))
        for line in Path("/proc/self/mountinfo").read_text().splitlines()
    }


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


class Views:
    def __init__(self, path):
        config = json_file(path)
        require(config["version"] == VERSION, "Unsupported drive inventory version.")
        self.rows = {row["id"]: row for row in config["views"]}
        require(len(self.rows) == len(config["views"]), "Drive view IDs must be unique.")
        self.unavailable = config.get("unavailable", [])
        self.mounts = mounts()

    def get(self, name, *, writable=False):
        row = self.rows[name]
        root = Path(row["mount"])
        require(root.is_absolute() and root.resolve(strict=True) == root and root in self.mounts,
                f"Drive view {name} must be a real mount point.")
        data = run("findmnt", "--json", "--mountpoint", str(root), "--output", "UUID,FSTYPE,FSROOT",
                   capture_output=True, text=True)
        actual, = json.loads(data.stdout)["filesystems"]
        require(row["uuid"] and (actual["uuid"], actual["fstype"], actual["fsroot"]) ==
                (row["uuid"], row["fstype"], row["fsroot"]), f"Drive view {name} changed.")
        readonly = bool(os.statvfs(root).f_flag & os.ST_RDONLY)
        require(readonly != writable, f"Drive view {name} must be {'writable' if writable else 'read-only'}.")
        return row, root

    def filesystem(self, name):
        return {field: self.rows[name][field] for field in ("disk", "uuid", "fstype", "fsroot")}

    def verify(self, name, identity, *, writable=False):
        require(self.filesystem(name) == identity, f"Drive view {name} no longer matches the plan.")
        return self.get(name, writable=writable)[1]

    def no_submounts(self, directory):
        require(not any(directory in mount.parents for mount in self.mounts),
                f"A separate mounted filesystem lies under {directory}.")


def classify(path):
    if path.parts[-len(Path(FLATPAK).parts):] == Path(FLATPAK).parts:
        return "flatpak"
    if path.parts[-3:] == Path(NATIVE).parts or path.parts[-2:] in {(".steam", alias) for alias in ("steam", "root", "debian-installation")}:
        return "native"
    return "extra"


def os_identity(path):
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return None
        with path.open("rb") as stream:
            lines = stream.read(16384).decode(errors="replace").splitlines()
    except FileNotFoundError:
        return None
    values = {}
    for line in lines:
        name, sep, value = line.partition("=")
        if sep and name in {"ID", "NAME", "PRETTY_NAME", "VARIANT_ID", "IMAGE_ID"}:
            values[name] = value.strip('"\'')
    if not values.get("ID"):
        return None
    if any("bazzite" in item.lower() for item in values.values()):
        values["ID"] = "bazzite"
    return values


def bazzite_boot_entry(path):
    """A ComposeFS /usr may be absent from the mounted Btrfs view."""
    if not stat.S_ISREG(path.lstat().st_mode):
        return None
    with path.open("rb") as stream:
        lines = stream.read(65536).decode(errors="replace").splitlines()
    fields = {line.split(maxsplit=1)[0]: line.split(maxsplit=1)[1]
              for line in lines if len(line.split(maxsplit=1)) == 2}
    title = fields.get("title", "")
    options = fields.get("options", "")
    if re.match(r"bazzite(?:$|[ .(/-])", title, re.IGNORECASE) and re.search(
            r"(?:^|\s)(?:ostree|composefs(?:\.digest)?)=", options):
        return {"ID": "bazzite", "NAME": "Bazzite", "PRETTY_NAME": title}
    return None


def walk_error(error):
    raise error


def library_paths(path):
    # Steam writes plain-text KeyValues with quoted strings. Accept modern and legacy entries.
    if not present(path) or not stat.S_ISREG(path.lstat().st_mode):
        return []
    with path.open("rb") as stream:
        data = stream.read(4 * 1024**2 + 1)
    return library_entries(keyvalues(data))


def keyvalues(data, *, strict=False):
    require(len(data) <= 4 * 1024**2, "Steam's library list is too large to read.")
    pattern = r'"(?:[^"\\]|\\.)*"|[{}]|//[^\n]*'
    text = data.decode("utf-8-sig")
    if strict:
        require(not re.sub(pattern, "", text).strip(), "Invalid Steam data.")
    tokens = re.findall(pattern, text)
    tokens = iter(token for token in tokens if not token.startswith("//"))

    def read_object(depth=0):
        require(depth <= 16, "Steam's library list is nested too deeply.")
        result = {}
        for name in tokens:
            if name == "}":
                require(depth or not strict, "Invalid Steam data.")
                return result
            value = next(tokens, None)
            require(name.startswith('"') and value is not None and value != "}",
                    "Steam's library list is malformed.")
            field = unquote(name)
            if strict:
                field = field.casefold()
                require(field not in result, "Duplicate Steam field.")
            result[field] = read_object(depth + 1) if value == "{" else unquote(value)
        require(depth == 0, "Steam's library list is incomplete.")
        return result

    def unquote(token):
        require(token.startswith('"') and token.endswith('"'), "Steam's library list is malformed.")
        return re.sub(r'\\(["\\])', r"\1", token[1:-1])

    return read_object()


def library_entries(fields):
    library = next((value for name, value in fields.items() if name.lower() == "libraryfolders"), {})
    require(isinstance(library, dict), "Steam's library list is malformed.")
    return [value.get("path") if isinstance(value, dict) else value
            for name, value in library.items() if name.isdecimal()]


def ignored(shadercache):
    return PART_OVERHEAD | (set() if shadercache else {"shadercache"})


def casefolded(path):
    # FS_IOC_GETFLAGS uses a long-sized ioctl; FS_CASEFOLD_FL is bit 30.
    flags = array.array("L", [0])
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.ioctl(fd, 0x80006601 | (flags.itemsize << 16), flags)
    except OSError as error:
        if error.errno not in {errno.ENOTTY, errno.EOPNOTSUPP}:
            raise
    finally:
        os.close(fd)
    return bool(flags[0] & 0x40000000)


def snapshot(root, relative, kind, shadercache, *, uid=None, gid=None, digest=False, on_read=None):
    """Inventory the exact transfer scope. Symlink text is recorded, never followed."""
    directory = checked(root, relative)
    roots = ["steamapps"]
    if kind != "extra" and present(directory / "userdata"):
        roots.append("userdata")
    result = {"bytes": 0, "entries": 0, "apps": [], "owner_ok": True}
    checksum = hashlib.sha256()

    def visit(path, name):
        info = path.lstat()
        mode = info.st_mode
        is_dir = stat.S_ISDIR(mode)
        is_file = stat.S_ISREG(mode)
        is_link = stat.S_ISLNK(mode)
        require(is_dir or is_file or is_link, f"Steam contains a special file that cannot be migrated: {path}")
        if uid is not None:
            needed = 0o700 if is_dir else 0o600
            result["owner_ok"] &= info.st_uid == uid and (
                info.st_gid == gid if gid is not None else is_link or mode & needed == needed
            )
        result["entries"] += 1
        if is_file:
            result["bytes"] += info.st_size
            if len(name.parts) == 2 and name.parts[0] == "steamapps" and (match := APP.fullmatch(name.name)):
                result["apps"].append(match[1])
        if digest:
            checksum.update(canonical([str(name), stat.S_IFMT(mode),
                                       (mode & 0o777) if not is_link else 0,
                                       info.st_size if is_file else 0,
                                       os.readlink(path) if is_link else ""]))
            if is_file:
                with path.open("rb") as stream:
                    while chunk := stream.read(4 * 1024**2):
                        checksum.update(chunk)
                        if on_read:
                            on_read(len(chunk))
        if is_dir:
            if digest:
                require(not casefolded(path), f"This Steam folder uses case folding: {path}")
            for child in sorted(path.iterdir()):
                if name == Path("steamapps") and child.name in ignored(shadercache):
                    continue
                visit(child, name / child.name)

    for name in roots:
        path = checked(directory, name)
        require(path.is_dir(), f"Steam's {name} folder is missing: {directory}")
        visit(path, Path(name))
    result["apps"].sort()
    if digest:
        result["sha256"] = checksum.hexdigest()
    return result


def rate_estimate(size):
    # Two payload transfers and three verification reads across the full workflow.
    return {"seconds_fast": (5 * size + 150_000_000 - 1) // 150_000_000,
            "seconds_slow": (5 * size + 50_000_000 - 1) // 50_000_000}


def discover(views, options):
    libraries = []
    installs = []
    warnings = []
    seen = set()
    for name, row in views.rows.items():
        if "source" not in row["roles"]:
            continue
        try:
            _, root = views.get(name)
            for location, dirs, files in os.walk(root, topdown=True, followlinks=False, onerror=walk_error):
                folder = Path(location)
                dirs[:] = sorted(part for part in dirs if part != ".snapshots" and folder / part not in views.mounts)
                identities = []
                if "os-release" in files and folder.name in {"lib", "etc"}:
                    identities.append(os_identity(folder / "os-release"))
                if folder == root / "loader/entries":
                    identities.extend(bazzite_boot_entry(folder / file) for file in sorted(files)
                                      if file.endswith(".conf"))
                for identity in filter(None, identities):
                    install = {"disk": row["disk"], "os": identity}
                    if install not in installs:
                        installs.append(install)
                if "steamapps" not in dirs:
                    continue
                dirs[:] = []
                if (folder / "steamapps").is_symlink():
                    warnings.append({"view": name, "reason": f"Steam data uses a symbolic link: {folder}"})
                    continue
                relative = folder.relative_to(root)
                kind = classify(relative)
                marker = (row["uuid"], folder.stat().st_dev, folder.stat().st_ino)
                if marker in seen:
                    continue
                try:
                    views.no_submounts(folder / "steamapps")
                    if kind != "extra":
                        views.no_submounts(folder / "userdata")
                    stats = snapshot(root, relative, kind, options.shadercache, uid=options.uid)
                    if not stats["bytes"] and not stats["apps"]:
                        continue
                except (OSError, ValueError) as error:
                    warnings.append({"view": name, "reason": str(error)})
                    continue
                paths = []
                if kind != "extra":
                    try:
                        paths = library_paths(folder / "steamapps/libraryfolders.vdf")
                    except (OSError, ValueError) as error:
                        warnings.append({"view": name, "reason": str(error)})
                seen.add(marker)
                src = {"view": name, "identity": views.filesystem(name), "relative": str(relative)}
                strategy = "park" if row["disk"] == options.target_disk else "retain"
                reason = None
                if strategy == "park" and casefolded(folder / "steamapps"):
                    reason = "This library uses a case-folded folder BrOS cannot copy."
                if strategy == "retain":
                    if row["fstype"] not in LINUX_FS or not row.get("retain"):
                        reason = "This drive cannot be mounted automatically in BrOS."
                    elif not stats["owner_ok"] or not owner_can_reach(root, relative, options.uid):
                        reason = "The files on this drive do not match the new account's permissions."
                libraries.append({"id": key(src)[:20], "source": src, "kind": kind,
                                  "configured_paths": paths, "strategy": strategy, "reason": reason,
                                  "game_count": len(stats["apps"]), **stats})
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            warnings.append({"view": name, "reason": str(error)})
    index = {}
    for lib in libraries:
        src = lib["source"]
        relative = relpath(src["relative"])
        for alias in views.rows[src["view"]].get("aliases", []):
            index.setdefault(str(Path(alias) / relative), set()).add(lib["id"])
        if lib["kind"] != "extra":
            parts = relative.parts
            suffix = Path(FLATPAK if lib["kind"] == "flatpak" else NATIVE)
            if tuple(parts[-len(suffix.parts):]) == suffix.parts and len(parts) > len(suffix.parts):
                owner = parts[-len(suffix.parts) - 1]
                for home in ("/home", "/var/home"):
                    index.setdefault(str(Path(home) / owner / suffix), set()).add(lib["id"])
    for lib in libraries:
        matches = {path: sorted(index.get(path, set())) for path in lib["configured_paths"] if isinstance(path, str)}
        lib["configured_libraries"] = {path: ids[0] for path, ids in matches.items() if len(ids) == 1}
        lib["unresolved_paths"] = [path for path, ids in matches.items() if len(ids) != 1]
    wanted = sum(lib["bytes"] for lib in libraries if lib["strategy"] == "park")
    # One block-sized allowance per entry accounts for small files and metadata.
    needed = wanted + sum(lib["entries"] * 4096 for lib in libraries if lib["strategy"] == "park") + RESERVE
    candidates = []
    for name, row in views.rows.items():
        if "parking" not in row["roles"]:
            continue
        available = None
        reason = None
        try:
            _, root = views.get(name)
            assert_linux_parking(row, options.target_disk)
            available = free(root)
            if available < needed:
                reason = "This drive does not have enough room to hold the games."
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            reason = str(error)
        candidates.append({"view": name, "free_bytes": available, "reason": reason})
    for lib in libraries:
        if lib["strategy"] == "park":
            needed_for_one = lib["bytes"] + lib["entries"] * 4096 + RESERVE
            lib["can_park_on"] = [item["view"] for item in candidates
                                  if (item["free_bytes"] or 0) >= needed_for_one and not lib["reason"]]
            if not lib["reason"] and not lib["can_park_on"]:
                lib["reason"] = "Connect a separate Linux-formatted drive with enough space to keep these games."
    return {"target_disk": options.target_disk, "installs": installs, "libraries": libraries, "unavailable": views.unavailable,
            "warnings": warnings, "parking": candidates, "required_parking_bytes": needed if wanted else 0,
            "estimated_time": rate_estimate(wanted),
            "fallback": {"strategy": "redownload",
                         "game_count": len({app for lib in libraries for app in lib["apps"]}),
                         "installed_bytes": sum(lib["bytes"] for lib in libraries),
                         "reason": "Steam can download your games again. Some local saves may be lost."}}


def owner_can_reach(root, relative, uid):
    dirs = [root]
    for part in relpath(relative).parts:
        dirs.append(dirs[-1] / part)
    for path in dirs:
        info = path.stat()
        bit = 0o100 if info.st_uid == uid else 0o001
        if not info.st_mode & bit:
            return False
    info = dirs[-1].stat()
    return info.st_uid == uid and info.st_mode & 0o700 == 0o700


def assert_linux_parking(row, target_disk):
    require(row["disk"] != target_disk, "Parking must be on a drive BrOS will leave alone.")
    require("parking" in row["roles"] and row["fstype"] in LINUX_FS,
            "Parking needs a separate Btrfs or ext4 volume.")


def make_plan(views, options):
    report = discover(views, options)
    requested = set(options.library)
    selected = [lib for lib in report["libraries"] if lib["id"] in requested]
    require(requested and requested == {lib["id"] for lib in selected}, "Select the Steam libraries to keep.")
    primary = next((lib for lib in selected if lib["id"] == options.primary), None)
    require(not options.primary or (primary and primary["kind"] != "extra"),
            "Choose a selected Steam account library as the primary library.")
    require(all(lib["kind"] == "extra" or lib is primary for lib in selected),
            "Choose at most one Steam account library to keep.")
    to_park = [lib for lib in selected if lib["strategy"] == "park"]
    parking = None
    if to_park:
        require(options.parking, "Choose a separate drive to hold these games.")
        row, root = views.get(options.parking)
        assert_linux_parking(row, options.target_disk)
        needed = sum(lib["bytes"] + lib["entries"] * 4096 for lib in to_park) + RESERVE
        require(options.target_free_bytes is not None and options.target_free_bytes >= needed,
                "There is not enough confirmed room in the new BrOS home for these games.")
        require(free(root) >= needed, "This drive does not have enough room to hold the selected games.")
        parking = {"view": options.parking, "identity": views.filesystem(options.parking),
                   "required_bytes": needed, "target_budget_bytes": options.target_free_bytes,
                   "bytes": sum(lib["bytes"] for lib in to_park)}
    for lib in selected:
        if lib["strategy"] == "park":
            require(options.parking in lib["can_park_on"], lib["reason"])
        if lib is primary:
            require(lib["strategy"] == "park", "A Steam account library on an untouched disk needs a separate import.")
        if lib["strategy"] == "retain":
            require(not lib["reason"], lib["reason"])
            runtime = Path("/mnt/bros-steam") / key(lib["source"]["identity"])[:20]
            lib["mount"] = {"path": str(runtime), **lib["source"]["identity"]}
            lib["steam_path"] = str(runtime / relpath(lib["source"]["relative"]))
        else:
            target = Path(options.home) / NATIVE
            if lib is not primary:
                target /= Path("BrOS-Libraries") / lib["id"]
            lib["steam_path"] = str(target)
        vdf_quote(lib["steam_path"])
    require(re.fullmatch(r"/home/[a-z_][a-z0-9_-]*", options.home), "Invalid BrOS account home.")
    plan = {"version": VERSION, "target_disk": options.target_disk, "home": options.home,
            "uid": options.uid, "gid": options.gid, "shadercache": options.shadercache,
            "unresolved_paths": primary["unresolved_paths"] if primary else [],
            "omitted_library_ids": sorted({lib["id"] for lib in report["libraries"]} - requested),
            "primary": options.primary, "libraries": selected, "parking": parking,
            "estimated_time": rate_estimate(parking["bytes"] if parking else 0),
            "steps": (["Check untouched libraries", "Park and verify selected Steam data"] if parking
                      else ["Check untouched libraries"]) +
                     ["Installer erases the selected drive", "Installer creates the BrOS user and mounts",
                      "Restore and verify Steam data", "Register libraries before Steam starts"]}
    return {"id": key(plan), **plan}


def source_root(views, lib, *, writable=False):
    src = lib["source"]
    root = views.verify(src["view"], src["identity"], writable=writable)
    directory = checked(root, src["relative"])
    for name in ("steamapps", "userdata"):
        views.no_submounts(directory / name)
        require(directory / name not in views.mounts, f"Steam data is on a separate mount: {directory / name}")
    return directory


def payload_snapshot(directory, lib, plan, **options):
    return snapshot(directory, ".", lib["kind"], plan["shadercache"], **options)


def check_inventory(stats, lib):
    require(all(stats[field] == lib[field] for field in ("bytes", "entries", "apps")),
            "Steam data changed since the summary. Scan again before erasing.")


def check_external(views, plan, *, writable=False):
    for lib in plan["libraries"]:
        if lib["strategy"] == "retain":
            directory = source_root(views, lib, writable=writable)
            root = Path(views.rows[lib["source"]["view"]]["mount"])
            require(owner_can_reach(root, lib["source"]["relative"], plan["uid"]),
                    "The new account cannot access a library on the untouched drive.")
            stats = payload_snapshot(directory, lib, plan, uid=plan["uid"])
            check_inventory(stats, lib)
            require(stats["owner_ok"], "The untouched library's file permissions changed.")


def copy_payload(source, dest, lib, plan, *, own=False):
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    trees = ["steamapps"]
    if lib["kind"] != "extra" and present(source / "userdata"):
        trees.append("userdata")
    for tree in trees:
        origin = checked(source, tree)
        target = checked(dest, tree, missing=True)
        require(origin.is_dir(), f"Missing Steam folder: {origin}")
        target.mkdir(mode=0o700, exist_ok=True)
        filters = [f"--exclude=/{name}" for name in sorted(ignored(plan["shadercache"]))] if tree == "steamapps" else []
        owners = [f"--chown={plan['uid']}:{plan['gid']}", "--numeric-ids"] if own else []
        args = ["rsync", "-rltpHS", "--checksum", "--inplace", "--chmod=ugo-s,ugo-t",
                "--info=progress2,name0", "--outbuf=N", *filters, *owners,
                "--", str(origin) + "/", str(target) + "/"]
        with subprocess.Popen(args, stdout=subprocess.PIPE, text=True, env={**os.environ, "LC_ALL": "C"}) as transfer:
            for line in transfer.stdout:
                match = re.match(r"\s*([0-9,]+)\s+(\d+)%", line)
                if match:
                    emit(event="transfer", phase="restore" if own else "park", library=lib["id"],
                         tree=tree, bytes_done=int(match[1].replace(",", "")), percent=int(match[2]))
            if transfer.wait():
                raise subprocess.CalledProcessError(transfer.returncode, args)


def job_dir(views, plan):
    parking = plan["parking"]
    root = views.verify(parking["view"], parking["identity"], writable=True)
    assert_linux_parking(views.rows[parking["view"]], plan["target_disk"])
    parent = checked(root, ".bros-steam-migration", missing=True)
    parent.mkdir(mode=0o700, exist_ok=True)
    assert_private(parent)
    job = checked(parent, plan["id"], missing=True)
    job.mkdir(mode=0o700, exist_ok=True)
    assert_private(job)
    require(job not in views.mounts, "The parking job cannot be a separate mount.")
    views.no_submounts(job)
    return job


def verify_copy(directory, lib, plan, expected=None, *, phase, owner=None):
    total = 0
    reported = 0

    def progress(count):
        nonlocal total, reported
        total += count
        if total - reported >= 128 * 1024**2:
            emit(event="verifying", phase=phase, library=lib["id"], bytes_done=total, bytes_total=lib["bytes"])
            reported = total

    ownership = {"uid": owner[0], "gid": owner[1]} if owner else {}
    result = payload_snapshot(directory, lib, plan, digest=True, on_read=progress, **ownership)
    check_inventory(result, lib)
    require(result["owner_ok"], "Restored Steam files have the wrong account owner.")
    require(expected is None or result["sha256"] == expected, "Steam data failed verification.")
    emit(event="verified", phase=phase, library=lib["id"], bytes_done=total, bytes_total=lib["bytes"])
    return result["sha256"]


def receipt(job, plan):
    path = checked(job, "verified.json")
    require(stat.S_ISREG(path.lstat().st_mode), "Invalid migration receipt.")
    data = json_file(path)
    require(data["version"] == VERSION and data["plan"] == plan["id"] and
            set(data["libraries"]) == {lib["id"] for lib in plan["libraries"] if lib["strategy"] == "park"} and
            all(re.fullmatch(r"[0-9a-f]{64}", item) for item in data["libraries"].values()),
            "The verified parking receipt does not match this plan.")
    return data["libraries"]


def park(views, plan):
    check_external(views, plan)
    if not plan["parking"]:
        return
    with lock(checked(job := job_dir(views, plan), "lock", missing=True)):
        seals = checked(job, "verified.json", missing=True)
        if present(seals):
            expected = receipt(job, plan)
            for lib in plan["libraries"]:
                if lib["strategy"] == "park":
                    # A prior receipt alone is never enough to authorize a resumed erase.
                    verify_copy(checked(job, lib["id"]), lib, plan, expected[lib["id"]], phase="verify-park")
                    verify_copy(source_root(views, lib), lib, plan, expected[lib["id"]], phase="verify-source")
            run("sync", "-f", str(job))
            return
        write_file(checked(job, "plan.json", missing=True), canonical(plan) + b"\n")
        digests = {}
        for lib in plan["libraries"]:
            if lib["strategy"] != "park":
                continue
            source = source_root(views, lib)
            check_inventory(payload_snapshot(source, lib, plan), lib)
            target = checked(job, lib["id"], missing=True)
            emit(event="copying", phase="park", library=lib["id"], bytes_total=lib["bytes"])
            copy_payload(source, target, lib, plan)
            expected = verify_copy(source, lib, plan, phase="verify-source")
            run("sync", "-f", str(job))
            digests[lib["id"]] = verify_copy(target, lib, plan, expected, phase="verify-park")
        write_file(seals, canonical({"version": VERSION, "plan": plan["id"], "libraries": digests}) + b"\n")
        run("sync", "-f", str(job))


def vdf_quote(value):
    require(not any(ord(char) < 32 for char in value), "Steam library paths cannot contain control characters.")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def steam_vdf(plan):
    main = str(Path(plan["home"]) / NATIVE)
    primary = next((lib for lib in plan["libraries"] if lib["id"] == plan["primary"]), {})
    paths = [(main, primary.get("apps", []))]
    paths.extend((lib["steam_path"], lib["apps"]) for lib in plan["libraries"] if lib is not primary)
    lines = ['"libraryfolders"', "{"]
    for index, (path, apps) in enumerate(paths):
        lines += [f'\t"{index}"', "\t{", f'\t\t"path"\t{vdf_quote(path)}', '\t\t"apps"', "\t\t{"]
        lines += [f'\t\t\t"{app}"\t"0"' for app in apps]
        lines += ["\t\t}", "\t}"]
    return ("\n".join(lines + ["}"]) + "\n").encode()


def restore(views, plan, options):
    check_external(views, plan, writable=True)
    row, root = views.get(options.home_view, writable=True)
    require(row["disk"] == plan["target_disk"] and row["fstype"] in LINUX_FS and "target" in row["roles"],
            "The new home view is not on the confirmed BrOS drive.")
    require(all(row["uuid"] != lib["source"]["identity"]["uuid"] for lib in plan["libraries"]
                if lib["strategy"] == "park"), "The BrOS home still points to the old filesystem.")
    home = checked(root, options.home_relative)
    uid, gid = plan["uid"], plan["gid"]
    require(home.is_dir() and (home.stat().st_uid, home.stat().st_gid) == (uid, gid),
            "The new BrOS home has the wrong account owner.")
    require(home.name == Path(plan["home"]).name, "The new BrOS home has the wrong account name.")
    views.no_submounts(home)
    share = home
    for name in (".local", "share"):
        share = checked(share, name, missing=True)
        if not present(share):
            share.mkdir(mode=0o755)
            os.chown(share, uid, gid)
        require(share.is_dir() and share.stat().st_uid == uid, "The new Steam directory has the wrong owner.")
    owner = (uid, gid)
    live = checked(share, "Steam", missing=True)
    work = checked(share, ".bros-steam-" + plan["id"], missing=True)
    stage = checked(work, "Steam", missing=True)
    registration = steam_vdf(plan)

    def finish(job, expected):
        if not present(work):
            work.mkdir(mode=0o700)
        assert_private(work)
        with lock(checked(work, "lock", missing=True)):
            published = present(live)
            destination = live if published else stage
            marker = checked(destination, ".bros-migration", missing=True)
            if published:
                require(present(marker) and stat.S_ISREG(marker.lstat().st_mode) and marker.read_text() == plan["id"],
                        "Steam already has files for this account. Stop before overwriting them.")
            else:
                destination.mkdir(mode=0o700, exist_ok=True)
            for lib in plan["libraries"]:
                if lib["strategy"] != "park":
                    continue
                rel = Path(lib["steam_path"]).relative_to(Path(plan["home"]) / NATIVE)
                target = checked(destination, rel, missing=True)
                if not published:
                    emit(event="copying", phase="restore", library=lib["id"], bytes_total=lib["bytes"])
                    copy_payload(checked(job, lib["id"]), target, lib, plan, own=True)
                    checked(destination, rel)
                    if rel.parts:
                        os.chown(target, uid, gid)
                        os.chown(target.parent, uid, gid)
                verify_copy(target, lib, plan, expected[lib["id"]], phase="verify-restore", owner=owner)
            steamapps = checked(destination, "steamapps", missing=True)
            if not present(steamapps):
                require(not published, "The restored Steam library is missing.")
                steamapps.mkdir(mode=0o755)
                os.chown(steamapps, *owner)
            config = checked(steamapps, "libraryfolders.vdf", missing=True)
            if published:
                require(stat.S_ISREG(config.lstat().st_mode) and config.read_bytes() == registration,
                        "Steam's registered libraries have changed.")
                run("sync", "-f", str(share))
                return
            write_file(config, registration, owner=owner)
            write_file(marker, plan["id"].encode(), owner=owner)
            os.chown(destination, *owner)
            os.chmod(destination, 0o755)
            run("sync", "-f", str(destination))
            require(not present(live), "Steam started before the migration finished.")
            os.rename(destination, live)
            sync_dir(work)
            sync_dir(share)
            run("sync", "-f", str(share))

    if plan["parking"]:
        with lock(checked(job := job_dir(views, plan), "lock", missing=True)):
            finish(job, receipt(job, plan))
    else:
        finish(None, {})


def main():
    import inplace

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    phases = parser.add_subparsers(dest="command", required=True)
    for command in ("scan", "plan", "apply"):
        phase = phases.add_parser(command, allow_abbrev=False)
        phase.add_argument("--views", type=Path, required=True)
        if command != "apply":
            phase.add_argument("--target-disk", required=True)
            phase.add_argument("--uid", type=int, required=command == "plan")
            phase.add_argument("--shadercache", action="store_true")
            phase.add_argument("--install-bytes", type=int)
            phase.add_argument("--boot-bytes", type=int)
    planner = phases.choices["plan"]
    planner.add_argument("--strategy", choices=("park", "inplace"), default="park")
    planner.add_argument("--library", action="append", default=[])
    planner.add_argument("--primary")
    planner.add_argument("--keep-files", action="store_true")
    planner.add_argument("--parking")
    planner.add_argument("--home", required=True)
    planner.add_argument("--gid", type=int, required=True)
    planner.add_argument("--target-free-bytes", type=int)
    apply = phases.choices["apply"]
    apply.add_argument("--plan", type=Path, required=True)
    apply.add_argument("--phase", choices=("park", "restore", "inplace-prepare", "inplace-finish"), required=True)
    apply.add_argument("--confirmed-plan", required=True)
    apply.add_argument("--home-view")
    apply.add_argument("--home-relative")
    apply.add_argument("--target-root", type=Path)
    options = parser.parse_args()
    try:
        if options.command != "apply":
            require(all(value is None or value > 0 for value in (options.install_bytes, options.boot_bytes)),
                    "BrOS installation and boot budgets must be positive.")
        views = Views(options.views)
        if options.command == "scan":
            report = discover(views, options)
            emit(**report, inplace=inplace.scan(views, options, report))
        elif options.command == "plan":
            require(0 < options.uid < 2**32 - 1 and 0 < options.gid < 2**32 - 1,
                    "Choose a regular BrOS account.")
            require(not options.keep_files or options.strategy == "inplace", "Keeping this home requires the in-place strategy.")
            if options.strategy == "inplace":
                report = discover(views, options)
                report["inplace"] = inplace.scan(views, options, report)
                plan = inplace.create_plan(views, options, report)
            else:
                plan = make_plan(views, options)
            print(json.dumps(plan, sort_keys=True), flush=True)
        else:
            require(os.geteuid() == 0, "Migration apply must run as the installer worker.")
            plan = json_file(options.plan)
            plan_id = plan.pop("id")
            require(plan["version"] == VERSION and plan_id == key(plan) == options.confirmed_plan,
                    "The migration plan changed or was not confirmed.")
            plan["id"] = plan_id
            require((plan.get("strategy") == "inplace") == options.phase.startswith("inplace-"),
                    "The apply phase does not match the approved strategy.")
            if options.phase.startswith("inplace-"):
                inplace.apply(views, options, plan)
            elif options.phase == "park":
                park(views, plan)
                emit(event="ready_for_erase", plan=plan_id)
            else:
                require(options.home_view and options.home_relative, "Supply the mounted BrOS home.")
                restore(views, plan, options)
                emit(event="restored", plan=plan_id)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        emit(event="error", reason=str(error))
        sys.exit(1)


if __name__ == "__main__":
    main()
