"""Small self-contained login gate copied only into the new Btrfs snapshot."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time

STATE = ".bros-keep"
UNIT = "bros-keep-trial.service"


def need(condition):
    if not condition:
        raise ValueError("The restore point changed. Restart from the BrOS stick to check both systems.")


def run(*args):
    return subprocess.check_output(args, text=True, env={"PATH": "/usr/bin", "LC_ALL": "C"}).strip()


def secure(path):
    info = path.lstat()
    need(path.resolve(strict=True) == path and info.st_uid == 0 and not info.st_mode & 0o022)
    return path


def sync(folder):
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, data, mode=0o600):
    secure(path.parent)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
            os.replace(tmp, path)
            sync(path.parent)
        finally:
            tmp.unlink(missing_ok=True)


def record(top):
    directory = top / STATE
    if not os.path.lexists(directory):
        return None
    path = secure(directory) / "state.json"
    if not os.path.lexists(path):
        return None
    info = secure(path).stat()
    need(stat.S_ISREG(info.st_mode) and info.st_size <= 8192)
    value = json.loads(path.read_bytes())
    need(re.fullmatch("[a-f0-9]{64}", value["token"]) and value["slot"] == "@bros-repair-" + value["token"])
    return value


def save(top, data):
    directory = top / STATE
    directory.mkdir(mode=0o700, exist_ok=True)
    sync(top)
    write(directory / "state.json", json.dumps(data, sort_keys=True).encode())


def valid_uuid(value):
    return bool(re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value)
                and value != "00000000-0000-0000-0000-000000000000")


def startup(machine, fs, token):
    need(re.fullmatch("[a-f0-9]{32}", machine) and valid_uuid(fs) and re.fullmatch("[a-f0-9]{64}", token))
    folder = f"\\{machine}\\linux-cachyos\\"
    return folder + "vmlinuz", (f"initrd={folder}initramfs root=UUID={fs} rootflags=subvol=@bros-repair-{token} "
                                f"rw quiet splash bros.repair={token}")


def entry(output, guid, part, loader, options):
    # efibootmgr -v prints the raw optional data as a hex suffix.
    suffix = options.encode("utf-16-le").hex()
    pattern = (rf"^Boot([0-9A-F]{{4}})\*\s+BrOS repair\s+HD\({part},GPT,{re.escape(guid)},"
               rf"[^)]+\)/(?:File\({re.escape(loader)}\)|{re.escape(loader)}){suffix}(?:0000)?$")
    matches = re.findall(pattern, output, re.I | re.M)
    need(len(matches) <= 1)
    return matches[0].upper() if matches else None


def retire_entry(data, esp):
    # Only remove our own consumed, nonpersistent BootNext entry. Never
    # leave a manual boot target pointing at a subvolume about to change.
    output = run("efibootmgr", "-v")
    part = run("lsblk", "-dnro", "PARTN", esp)
    need(part.isdecimal())
    number = entry(output, data["partition"], part, *startup(data["machine"], data["fs"], data["token"]))
    if number is None:
        return  # Some firmware removes a one-shot entry itself.
    order = re.findall(r"^BootOrder: (.+)$", output, re.M)
    need(len(order) == 1 and number not in order[0].split(",") and
         f"BootCurrent: {number}" in output.splitlines() and f"BootNext: {number}" not in output.splitlines())
    run("efibootmgr", "--bootnum", number, "--delete-bootnum")
    after = run("efibootmgr", "-v")
    need(re.findall(r"^BootOrder: (.+)$", after, re.M) == order and
         not re.search(rf"^Boot{number}\b", after, re.M))


def uuid(path):
    secure(path)
    need(path.stat().st_ino == 256)
    found = re.findall(r"^\s*UUID:\s+([a-f0-9-]{36})$", run("btrfs", "subvolume", "show", path), re.M)
    need(len(found) == 1 and valid_uuid(found[0]))
    return found[0]


PAYLOAD = "var/lib/bros-keep-release"
OVERRIDE = "home.mount.d/90-bros-keep.conf"


def home_slot(data):
    need(re.fullmatch("[a-f0-9]{64}", data["token"]))
    return "@bros-home-" + data["token"]


def home_override(number, table):
    need(type(number) is int and number >= 256)
    rows = [line.split("#", 1)[0].split() for line in table.splitlines()]
    options, = [fields[3].split(",") for fields in rows if len(fields) > 3 and fields[1] == "/home"]
    need([opt for opt in options if opt.startswith(("subvol=", "subvolid="))] in
         (["subvol=@home"], ["subvol=/@home"]))
    need(all(re.fullmatch("[a-zA-Z0-9_.:@/=-]+", opt) for opt in options))
    flags = [f"subvolid={number}" if opt.startswith("subvol=") else opt for opt in options]
    return ("[Mount]\nOptions=" + ",".join(flags) + "\n").encode()


def swap(top, left, right):
    fd = os.open(top, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fn = ctypes.CDLL(None, use_errno=True).renameat2
        if fn(fd, left.encode(), fd, right.encode(), 2):  # RENAME_EXCHANGE
            number = ctypes.get_errno()
            raise OSError(number, os.strerror(number))
        os.fsync(fd)
    finally:
        os.close(fd)


def homes(top, data):
    old, new = data["home"], data["new_home"]
    pair = uuid(top / "@home"), uuid(top / home_slot(data))
    need(old and new and old != new and pair in ((old, new), (new, old)))
    return "active" if pair == (new, old) else "original"


def arrangement(top, data):
    old, new = data["old"], data["new"]
    need(old and new and old != new)
    pair = uuid(top / "@"), uuid(top / data["slot"])
    need(pair in ((old, new), (new, old)))
    current = "active" if pair == (new, old) else "original"
    if "new_home" in data:
        if homes(top, data) != current:
            # Root was committed first. Its mount override still selects the
            # trial home by subvolume ID, independently of the two names.
            need(current == "active" and data["phase"] == "testing")
            check_override(top / "@", data)
    else:
        need(uuid(top / "@home") == data["home"])
    return current


def check_override(root, data):
    path = root / "etc/systemd/system" / OVERRIDE
    need(secure(path).read_bytes() == home_override(data["home_number"], secure(root / "etc/fstab").read_text()))
    return path


def exchange(top, data, desired):
    """Switch the selector first. A cut still boots a complete pair."""
    need(record(top) == data and desired in ("active", "original"))
    current = arrangement(top, data)
    if "new_home" in data:
        # After sign-in the current home may contain new work. Never swap it
        # back to the pre-login snapshot during a later USB undo.
        need(desired == "active" and data["phase"] == "testing")
        if current == "original":
            check_override(top / data["slot"], data)
            if data.get("baseline"):
                need(generation(top / "@home") == data["baseline"])
    if current != desired:
        swap(top, "@", data["slot"])
    need(arrangement(top, data) == desired)
    if "new_home" in data:
        if homes(top, data) == "original":
            swap(top, "@home", home_slot(data))
        need(homes(top, data) == "active")
        root = top / "@"
        if os.path.lexists(root / "etc/systemd/system" / OVERRIDE):
            path = check_override(root, data)
            path.unlink()
            sync(path.parent)
    final = data | {"phase": "active" if desired == "active" else "restored"}
    save(top, final)
    if final.get("accepted_boot"):
        retain(top, final)


def generation(path):
    result = run("btrfs", "subvolume", "show", path)
    found = re.findall(r"^[ \t]*Generation:[ \t]+([0-9]+)$", result, re.M)
    need(len(found) == 1 and int(found[0]) > 0)
    return int(found[0])


def old_home(top, data):
    # Never derive the removal path from a name supplied by the desktop.
    path = top / home_slot(data)
    need(record(top) == data and data.get("advanced") and
         uuid(top / "@") == data["new"] and uuid(top / "@home") == data["new_home"]
         and homes(top, data) == "active" and uuid(path) == data["home"]
         and not run("btrfs", "subvolume", "list", "-o", path))
    return path


def retain(top, data):
    path = old_home(top, data)
    run("btrfs", "property", "set", "-ts", path, "ro", "true")
    run("sync", "-f", path)
    need(run("btrfs", "property", "get", "-ts", path, "ro") == "ro=true")
    save(top, data | {"retained": generation(path)})


def retire(top, data, boot_id):
    need(data["phase"] == "active" and valid_uuid(boot_id) and valid_uuid(data["accepted_boot"])
         and boot_id != data["accepted_boot"] and data.get("retained"))
    path = old_home(top, data)
    need(run("btrfs", "property", "get", "-ts", path, "ro") == "ro=true"
         and generation(path) == data["retained"])
    roots = run("findmnt", "-rn", "-o", "UUID,FSROOT").splitlines()
    need(roots and not any(row.startswith(data["fs"] + " /" + path.name) for row in roots))
    need(old_home(top, data) == path)
    save(top, data | {"phase": "retiring"})
    run("btrfs", "subvolume", "delete", "--commit-after", path)
    sync(top)
    need(not os.path.lexists(path))
    save(top, data | {"phase": "retired"})


def healthy_start(top):
    data = record(top)
    need(data and data.get("new_home") and data["phase"] in ("testing", "active", "retiring", "retired"))
    need(uuid(Path("/")) == data["new"] and uuid(Path("/home")) == data["new_home"]
         and run("findmnt", "-nro", "UUID", "-M", "/") == data["fs"]
         and Path("/etc/machine-id").read_text().strip() == data["machine"])
    if data["phase"] == "testing":
        # A cut after removing the mount override but before recording
        # activation leaves both names final. Never repeat either rename.
        need(arrangement(top, data) == homes(top, data) == "active")
        exchange(top, data, "active")
        data = record(top)
    if data["phase"] == "retiring":
        data = data | {"phase": "active" if os.path.lexists(top / home_slot(data)) else "retired"}
        save(top, data)
    if data["phase"] == "active":
        wait_desktop(data)
        journal = json.loads(secure(Path("/var/lib/bros-fixed-release/journal.json")).read_bytes())
        need(journal["phase"] == "active" and journal["authorization"]["commit"] == data["advancing"])
        retire(top, data, Path("/proc/sys/kernel/random/boot_id").read_text().strip())
    close_trial(top, Path("/") / PAYLOAD)


def close_trial(top, folder):
    """Retire the receipt after the old home is gone. Keep the prior root."""
    data = record(top)
    need(data and data["phase"] == "retired" and not os.path.lexists(top / home_slot(data))
         and uuid(top / "@") == data["new"] and uuid(top / "@home") == data["new_home"])
    marker = secure(folder / "cleanup")
    need(marker.read_text() == data["token"])
    # Remove only the verified copies made by this repair, never a tree
    # supplied by the user. A cut can leave a subset for the next boot.
    for name in ("release.bundle", "showoff-assets.tar", "advance.py", "fixed_release_trust.py"):
        path = folder / name
        if os.path.lexists(path):
            with secure(path).open("rb") as stream:
                need(hashlib.file_digest(stream, "sha256").hexdigest() == data["proof"][name])
            path.unlink()
    controller = folder / "controller"
    prior = folder / ("controller-" + data["token"])
    if os.path.lexists(controller):
        need(not os.path.lexists(prior))
        secure(controller).rename(prior)
    sync(folder)
    directory = secure(top / STATE)
    receipt = directory / ("completed-" + data["token"] + ".json")
    current = directory / "state.json"
    if os.path.lexists(receipt):
        need(secure(receipt).samefile(current))
    else:
        os.link(current, receipt)
        sync(directory)
    need(record(top) == data)
    current.unlink()
    sync(directory)
    marker.unlink()
    sync(folder)


def prepare(data):
    import runpy
    folder = secure(Path("/") / PAYLOAD)
    need(set(data["proof"]) == {"release.bundle", "showoff-assets.tar", "advance.py", "fixed_release_trust.py"})
    for name, digest in data["proof"].items():
        with secure(folder / name).open("rb") as stream:
            need(hashlib.file_digest(stream, "sha256").hexdigest() == digest)
    runpy.run_path(str(folder / "advance.py"))["main"](data)


def desktop(uid, name):
    session = run("loginctl", "show-user", str(uid), "-p", "Display", "--value")
    if not re.fullmatch("[a-zA-Z0-9]+", session):
        return False
    props = run("loginctl", "show-session", session, "-p", "Active", "-p", "Type",
                "-p", "Class", "-p", "User").splitlines()
    if not {"Active=yes", "Type=wayland", "Class=user", f"User={uid}"} <= set(props):
        return False
    return subprocess.run(["systemctl", "--user", "--machine", f"{name}@.host", "is-active", "--quiet",
                           "graphical-session.target"]).returncode == 0


def protect_startup(esp):
    # A new bind mount over /boot would obscure the ESP and fail the
    # installed one-mount guard. Change only the private mount's VFS flags.
    need(os.readlink("/proc/self/ns/mnt") != os.readlink("/proc/1/ns/mnt"))
    run("mount", "-o", "remount,bind,ro", "/boot")
    need(run("findmnt", "-nro", "SOURCE", "--nofsroot", "--mountpoint", "/boot") == esp and
         "ro" in run("findmnt", "-nro", "VFS-OPTIONS", "--mountpoint", "/boot").split(","))


def finish(top, token, *, preparing=False):
    data = record(top)
    need(data and data["token"] == token)
    need(data["phase"] == ("prepared" if data.get("new_home") and not preparing else "trial"))
    need(uuid(Path("/")) == data["new"] and arrangement(top, data) == "original")
    need(run("findmnt", "-nro", "UUID", "-M", "/") == data["fs"] and
         uuid(Path("/home")) == data.get("new_home", data["home"]))
    need(Path("/etc/machine-id").read_text().strip() == data["machine"])
    need(run("findmnt", "-nro", "UUID", "-M", "/boot") == data["fat"])
    source = run("findmnt", "-nro", "SOURCE", "--nofsroot", "--mountpoint", "/")
    esp = run("findmnt", "-nro", "SOURCE", "--nofsroot", "--mountpoint", "/boot")
    need(run("lsblk", "-dnro", "PARTUUID", source) == data["system"])
    need(run("lsblk", "-dnro", "PARTUUID", esp) == data["partition"])
    parent = run("lsblk", "-dnro", "PKNAME", source)
    need(re.fullmatch(r"[-a-zA-Z0-9_.!]+", parent) and run("lsblk", "-dnro", "PKNAME", esp) == parent)
    need(run("lsblk", "-dnro", "PTUUID", "/dev/" + parent) == data["disk"])
    if not preparing:
        retire_entry(data, esp)
    if preparing:
        need("new_home" in data and (data.get("recover") or data["advancing"] != data["commit"]))
        check_override(Path("/"), data)
        protect_startup(esp)
        save(top, data | {"phase": "preparing"})
        prepare(data)
        run("sync", "-f", "/home", "/")
        save(top, data | {"phase": "prepared", "advanced": True})
        return
    if "new_home" in data:
        need(data.get("advanced") is True)
        journal = json.loads(secure(Path("/var/lib/bros-fixed-release/journal.json")).read_bytes())
        need(journal["phase"] == "active" and journal["authorization"]["commit"] == data["advancing"])
    if data.get("new_home"):
        data = data | {"accepted_boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip()}
    save(top, data | {"phase": "testing"})
    wait_desktop(data)
    need(record(top) == data | {"phase": "testing"})
    exchange(top, data | {"phase": "testing"}, "active")


def wait_desktop(data):
    # No promotion on a greeter alone. A failed trial leaves the previous
    # boot order intact. BootNext has already been consumed by firmware.
    while True:
        try:
            if desktop(data["uid"], data["user"]):
                break
        except subprocess.CalledProcessError:
            pass
        time.sleep(4)
    home = Path("/home") / data["user"]
    pointer = home / ".local/lib/hyprbro/release/current"
    need(pointer.is_symlink() and pointer.readlink().as_posix() == data.get("target_pointer", data["desktop"]))
    need(subprocess.run(["pgrep", "-u", str(data["uid"]), "-x", "Hyprland|start-hyprland|hyprland|halfpipe"],
                        stdout=subprocess.DEVNULL).returncode == 0)


def main():
    need(os.geteuid() == 0)
    tokens = re.findall(r"(?:^| )bros.repair=([a-f0-9]{64})(?= |$)", Path("/proc/cmdline").read_text().strip())
    preparing = sys.argv[1:] == ["prepare"]
    cleanup = sys.argv[1:] == ["cleanup"]
    need((len(tokens) == 1 and not cleanup) or ((preparing or cleanup) and not tokens))
    source = run("findmnt", "-nro", "SOURCE", "--nofsroot", "--mountpoint", "/")
    # Never let recursive temporary-directory cleanup cross a stuck mount.
    scratch = Path(tempfile.mkdtemp(dir="/run", prefix="bros-trial-"))
    run("mount", "-t", "btrfs", "-o", "subvolid=5,nosuid,nodev,noexec", source, scratch)
    try:
        if cleanup:
            healthy_start(scratch)
        elif tokens:
            finish(scratch, tokens[0], preparing=preparing)
        else:
            # After a cut between the two renames the selected root still
            # mounts the new home by ID. Finish normalization before login.
            state = record(scratch)
            need(state and state["phase"] == "testing" and state.get("advanced")
                 and uuid(Path("/")) == state["new"] and uuid(Path("/home")) == state["new_home"]
                 and arrangement(scratch, state) == "active")
            exchange(scratch, state, "active")
    finally:
        run("umount", scratch)
        scratch.rmdir()


if __name__ == "__main__":
    main()
