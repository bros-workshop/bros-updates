#!/usr/bin/python3 -I
"""The installer and the installed administrator helper share one SDDM choice."""
import fcntl
import os
from pathlib import Path
import pwd
import re
import stat
import sys
import tempfile

CONF = Path("etc/sddm.conf.d/90-bros-autologin.conf")


def contents(user):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", user):
        raise ValueError("Check your account name with an administrator.")
    return f"[Autologin]\nUser={user}\nSession=hyprland-uwsm.desktop\nRelogin=false\n".encode()


def enable(target, user):
    """Publish only a complete new drop-in. Never replace an existing file."""
    path = target / CONF
    data = contents(user)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".signin-") as staging:
        staged = Path(staging) / "config"
        with staged.open("xb") as out:
            out.write(data)
            out.flush()
            os.fchmod(out.fileno(), 0o644)
            os.fsync(out.fileno())
        os.link(staged, path)


def check_overrides(target):
    # Drop In owns the theme separately. Respect local sign-in policy even
    # when hidden by our file (it would become active again on removal).
    path = target / CONF
    vendor = target / "usr/lib/sddm/sddm.conf.d"
    for other in [*vendor.glob("*.conf"), *path.parent.glob("*.conf"), target / "etc/sddm.conf"]:
        if other == path or not other.exists():
            continue
        autologin = False
        for raw in other.read_text().splitlines():
            line = raw.split("#", 1)[0].strip()
            if line.startswith("["):
                autologin = line == "[Autologin]"
            elif autologin and "=" in line:
                key, value = (v.strip() for v in line.split("=", 1))
                later = other == target / "etc/sddm.conf" or (other.parent == path.parent and other.name > path.name)
                if (key == "User" and (value or later) or
                        later and key == "Relogin" and value.lower() != "false"):
                    raise ValueError(f"An administrator needs to check the sign-in settings in {other}.")


def current(target, user):
    path = target / CONF
    try:
        info = path.lstat()
    except FileNotFoundError:
        return "on"
    if (not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_mode & 0o022
            or info.st_size > 256 or path.read_bytes() != contents(user)):
        raise ValueError("Automatic sign-in belongs to another account or has local edits. Ask an administrator to check it.")
    return "off"


def change(target, user, ask):
    path = target / CONF
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid or info.st_mode & 0o022:
            raise ValueError("Ask an administrator to check the sign-in directory permissions.")
        fcntl.flock(fd, fcntl.LOCK_EX)
        # Also check before undo. Removing our file must not silently expose
        # a different account configured by an administrator.
        check_overrides(target)
        if current(target, user) != ask:
            if ask == "on":
                path.unlink()
            else:
                enable(target, user)
            os.fsync(fd)
        check_overrides(target)
        if current(target, user) != ask:
            raise ValueError("Sign-in changed while saving. Reload settings and try again.")
    finally:
        os.close(fd)


def main(args):
    root = Path("/")
    if args == ["get"]:
        check_overrides(root)
        print(current(root, pwd.getpwuid(os.getuid()).pw_name))
        return
    if os.geteuid() or args not in (["set", "on"], ["set", "off"]):
        raise ValueError("Changing sign-in requires administrator approval.")
    # Neither the command nor the requesting GUI can nominate an account.
    uid = int(os.environ.get("PKEXEC_UID") or os.environ.get("SUDO_UID") or 0)
    if uid < 1000 or uid == 65534:
        raise ValueError("Run this from your own desktop account.")
    change(root, pwd.getpwuid(uid).pw_name, args[1])
    print("BrOS will ask for your password after a restart." if args[1] == "on"
          else "BrOS will sign you in automatically after a restart.")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, KeyError, ValueError) as error:
        sys.exit(f"Couldn’t confirm sign-in settings. {error}")
