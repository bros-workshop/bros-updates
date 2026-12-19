"""Resolve one existing BrOS layout. No automatic enrollment during rescue."""
import hashlib
import json
import os
import re
import stat
import subprocess

from .trial import valid_uuid
from .worker import Personal, require


def run(*args):
    return subprocess.check_output(args, text=True, env={"PATH": "/usr/bin", "LC_ALL": "C"},
                                   stderr=subprocess.PIPE).strip()


def checked(root, name):
    path = root / name
    require(path.is_relative_to(root) and path.resolve(strict=True) == path,
            "An installed system folder changed. Start from another restore point.")
    return path


def read_json(root, name, limit=2 << 20):
    path = checked(root, name)
    info = path.stat()
    require(stat.S_ISREG(info.st_mode) and info.st_size <= limit, "BrOS found an incomplete system record.")
    return json.loads(path.read_bytes())


def volume(path):
    require(path.resolve(strict=True) == path and path.stat().st_ino == 256, "Use the original BrOS volumes.")
    report = run("btrfs", "subvolume", "show", path)
    def field(key):
        found = re.findall(rf"^\s*{key}:\s+(\S+)", report, re.M)
        require(len(found) == 1, "BrOS could not identify a system volume.")
        return found[0]
    number, current, parent = int(field("Subvolume ID")), field("UUID"), field("Parent UUID")
    require(number >= 256 and valid_uuid(current) and (parent == "-" or valid_uuid(parent)),
            "BrOS could not identify a system volume. Choose an earlier restore point.")
    return number, current, parent


def check_nested(root):
    """Snapshots leave nested volumes behind. Accept only known exclusions."""
    for row in run("btrfs", "subvolume", "list", "-o", root).splitlines():
        match = re.fullmatch(r"ID [0-9]+ .*? path (.+)", row)
        require(match, "BrOS could not check all the folders on this drive. Use a restore point instead.")
        name = match[1].removeprefix("<FS_TREE>/").removeprefix(root.name + "/")
        require(not set(name.split("/")) & {"", ".", ".."} and name.isprintable(),
                "BrOS could not identify a separate folder. Use a restore point instead.")
        if name == ".snapshots":
            continue
        if name in ("var/lib/machines", "var/lib/portables") and not any(checked(root, name).iterdir()):
            continue
        raise ValueError(f"BrOS would leave the separate folder /{name} behind. "
                         "Back it up and move it outside the system folder before trying again.")


def unique(rows, field, value):
    matches = [row for row in rows if value and row.get(field) == value]
    require(len(matches) == 1, "Disconnect any duplicate copies of the BrOS drive, then try again.")
    return matches[0]


def select(rows, disk, root, pin):
    import boot_identity as guard
    esp = unique(rows, "partuuid", pin["partuuid"])
    require(disk["type"] == "disk" and root["type"] == "part" and root.get("pkname") == disk["kname"]
            and root["fstype"] == "btrfs" and unique(rows, "uuid", root["uuid"]) == root
            and unique(rows, "partuuid", root["partuuid"]) == root,
            "Choose the drive with the original BrOS system and startup partitions.")
    actual = guard.identify(rows, root["maj:min"], esp["maj:min"])
    require(guard.key(pin) == guard.key(actual),
            "The startup drive changed. Confirm it in bro doctor before trying again.")
    return esp


def layout(root, filesystem, pin, rows, number):
    import boot_identity as guard
    guard.match_fstab(root, pin, rows, number)
    entries = [line.split("#", 1)[0].split() for line in checked(root, "etc/fstab").read_text().splitlines()]
    for mount, name in (("/", "@"), ("/home", "@home")):
        found = [r for r in entries if len(r) >= 2 and r[1] == mount]
        require(len(found) == 1 and len(found[0]) >= 4 and found[0][0] == f"UUID={filesystem}"
                and found[0][2] == "btrfs" and
                [opt for opt in found[0][3].split(",") if opt.startswith(("subvol=", "subvolid="))]
                in ([f"subvol={name}"], [f"subvol=/{name}"]),
                "Use the original BrOS system and home volumes together.")


def installed_packages(root):
    result = {}
    for directory in checked(root, "var/lib/pacman/local").iterdir():
        if directory.name == "ALPM_DB_VERSION":
            continue
        data = checked(directory, "desc").read_text().splitlines()
        name, version = data[data.index("%NAME%") + 1], data[data.index("%VERSION%") + 1]
        require(name not in result and name and version, "Finish the previous package update before reinstalling.")
        result[name] = version
    return result


def digest(values):
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def fingerprint(root, names):
    rows = []
    for name in names:
        path = root / name
        if not os.path.lexists(path):
            continue
        checked(root, name)
        files = sorted(path.rglob("*")) if path.is_dir() else [path]
        for file in files:
            info = file.lstat()
            if stat.S_ISDIR(info.st_mode):
                continue
            require(stat.S_ISREG(info.st_mode) and info.st_size <= 16 << 20,
                    "The installed settings could not be verified. Try an earlier restore point.")
            rows.append((str(file.relative_to(root)), info.st_uid, info.st_gid, info.st_mode,
                         hashlib.sha256(file.read_bytes()).hexdigest()))
    return digest(rows)


def personal(root, packages):
    accounts = ["etc/" + f for f in ("passwd", "shadow", "group", "gshadow")]
    for path in accounts:
        checked(root, path)
    settings = ["etc/machine-id", "etc/fstab", "etc/NetworkManager/system-connections", "etc/bros-esp.json"]
    settings += [str(p.relative_to(root)) for p in (root / "etc/ssh").glob("ssh_host_*")]
    apps = root / "var/lib/flatpak/app"
    flatpaks = sorted(p.name for p in checked(root, "var/lib/flatpak/app").iterdir()) if apps.exists() else []
    return Personal(fingerprint(root, accounts), fingerprint(root, settings), digest(flatpaks),
                    tuple(f"{k} {v}" for k, v in sorted(packages.items())))


def generation(root, home, factory):
    state = "var/lib/bros-fixed-release/"
    journal = read_json(root, state + "journal.json", 128 << 20)
    if journal["phase"] != "active":
        raise ValueError("An update stopped partway through. Restart with the original BrOS drive connected "
                         "so automatic recovery can finish, then try again.")
    accounts = checked(root, "etc/passwd").read_text().splitlines()
    owners = []
    for row in accounts:
        name, _, uid, _, _, directory, _ = row.split(":")
        if directory != "/home/" + name or not re.fullmatch("[a-z_][a-z0-9_-]*", name):
            continue
        record = name + "/.local/state/hyprbro/updates/releases.json"
        if not (home / record).exists():
            continue
        desktop = read_json(home, record, 8 << 20)
        require(not desktop.get("pending") and int(uid) == (home / name).stat().st_uid,
                "Sign in to BrOS to finish desktop recovery before trying again.")
        release = checked(home, name + "/.local/lib/hyprbro/release")
        selected = (release / "current").readlink().as_posix()
        require(re.fullmatch("[a-f0-9]{12,40}", selected) and desktop["current"]["id"] == selected
                and desktop["current"]["commit"].startswith(selected) and checked(release, selected).is_dir(),
                "Start your previous BrOS desktop once to finish setting it up.")
        owners.append((name, int(uid), desktop["current"]["commit"], digest(desktop)))
    require(len(owners) == 1, "Connect the original home drive and try again.")
    name, uid, commit, desktop_digest = owners[0]
    from .transition import choose
    if os.path.lexists(root / state / "promotion.json"):
        from .checkpoint import BAD, root_record
        marker = root_record(root, "promotion.json", 8192)
        require(marker["uid"] == uid and commit in (marker["predecessor"], marker["commit"]), BAD)
    choose(journal, commit, factory)
    return name, uid, commit, desktop_digest
