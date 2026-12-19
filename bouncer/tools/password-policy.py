#!/usr/bin/python3 -I
"""Read or manage the BrOS password policy. Linux-PAM still enforces it."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


DEFAULT_TRIES = 6
DEFAULT_LOCKOUT = 60
STOCK_TRIES = 3
STOCK_LOCKOUT = 600
CONF = Path("/etc/security/faillock.conf")
VENDOR_CONF = Path("/usr/share/pam/security/faillock.conf")
SUDOERS = Path("/etc/sudoers.d/90-bros-faillock")
SUDO_RULE = b"# BrOS: let PAM tell sudo users when their account is temporarily locked.\nDefaults !pam_silent\n"
BACKUP = Path("/var/lib/hyprbro/backup/bouncer")
ORIGINAL = BACKUP / "faillock.conf.orig"
ABSENT = BACKUP / "faillock.conf.absent"
MANAGED = b"# BrOS password policy\n"
TRIES = {"3": 3, "6": 6, "10": 10, "never": 0, "0": 0,
         "three": 3, "six": 6, "ten": 10, "off": 0}
LOCKOUT = {"10 seconds": 10, "one minute": 60, "five minutes": 300, "ten minutes": 600,
           "10": 10, "60": 60, "300": 300, "600": 600,
           "10 s": 10, "1 minute": 60, "1 min": 60, "5 minutes": 300, "5 min": 300,
           "10 minutes": 600, "10 min": 600}
LOCKOUT_LABELS = {10: "10 seconds", 60: "one minute", 300: "five minutes", 600: "ten minutes"}


def config_bytes():
    try:
        return CONF.read_bytes()
    except FileNotFoundError:
        try:
            return VENDOR_CONF.read_bytes()
        except FileNotFoundError:
            return b""


def entries(data):
    for line in data.splitlines():
        entry = line.split(b"#", 1)[0].strip()
        if entry:
            match = re.fullmatch(rb"([^\s=]+)\s*=?\s*(.*)", entry)
            if match:
                yield match.group(1), match.group(2)


def effective(data):
    # PAM ignores malformed numeric assignments and continues with the last valid one.
    values = {b"deny": STOCK_TRIES, b"unlock_time": STOCK_LOCKOUT}
    for key, value in entries(data):
        if key not in values:
            continue
        if key == b"unlock_time" and value == b"never":
            values[key] = 0
        elif re.fullmatch(rb"[0-9]+", value) and len(value) <= 10:
            number = int(value)
            if number <= (65535 if key == b"deny" else 604800):
                values[key] = number
    return values[b"deny"], values[b"unlock_time"]


def setting_values(data):
    tries, lockout = effective(data)
    return {"tries": str(tries) if tries else "never",
            "lockout": LOCKOUT_LABELS.get(lockout, str(lockout) if lockout else "never")}


def file_info(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError(f"Expected a root-owned regular file at {path}.")
    return info


def stage(path, data, mode, gid=0):
    with tempfile.NamedTemporaryFile(prefix=".bros-", dir=path.parent, delete=False) as out:
        staged = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fchown(out.fileno(), 0, gid)
            os.fchmod(out.fileno(), mode)
            os.fsync(out.fileno())
        except BaseException:
            staged.unlink()
            raise
    return staged


def publish(path, data, mode, gid=0):
    staged = stage(path, data, mode, gid)
    try:
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def update(args):
    if args.action == "uninstall" and not BACKUP.is_dir():
        return
    BACKUP.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Serialize edits, installs and restores without relying on a user-owned lock.
    with (BACKUP / "password-policy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        change(args)


def change(args):
    conf_info = file_info(CONF)
    sudo_info = file_info(SUDOERS)
    if sudo_info and SUDOERS.read_bytes() != SUDO_RULE:
        raise ValueError(f"{SUDOERS} has local content. Move it before applying BrOS password policy.")
    original = file_info(ORIGINAL)
    absent = file_info(ABSENT)
    if args.action == "uninstall":
        if original:
            publish(CONF, ORIGINAL.read_bytes(), stat.S_IMODE(original.st_mode), original.st_gid)
            ORIGINAL.unlink()
        elif absent:
            CONF.unlink(missing_ok=True)
            ABSENT.unlink()
        if sudo_info:
            SUDOERS.unlink()
        return

    data = config_bytes()
    # A Studio review covers both controls, including a wait that is dormant
    # while lockout is disabled. Recheck after approval, under the writer lock.
    reviewed = args.action == "set" and args.if_current is not None
    if reviewed and effective(data) != args.if_current:
        raise ValueError("The password policy changed. Review both choices again.")
    if {key for key, _ in entries(data)} & {b"even_deny_root", b"root_unlock_time"}:
        raise ValueError("The site policy locks root. Changing the shared try limit would also change root's policy.")
    if args.action == "set" or MANAGED in data.splitlines(keepends=True):
        tries, lockout = effective(data)
    else:
        tries, lockout = DEFAULT_TRIES, DEFAULT_LOCKOUT
    if args.action == "set":
        if args.key == "tries":
            tries = args.value
        else:
            lockout = args.value
    kept = []
    for line in data.splitlines(keepends=True):
        if line != MANAGED and not any(key in (b"deny", b"unlock_time", b"silent") for key, _ in entries(line)):
            kept.append(line)
    config = MANAGED + f"deny = {tries}\nunlock_time = {lockout}\n".encode() + b"".join(kept)
    # Validate the complete staged drop-in, using only that file as visudo's input.
    sudo_staged = stage(SUDOERS, SUDO_RULE, 0o440)
    try:
        subprocess.run(["/usr/bin/visudo", "-cf", sudo_staged], check=True, stdout=subprocess.DEVNULL)
        if reviewed and config_bytes() != data:
            raise ValueError("The password policy changed. Review both choices again.")
        mode = stat.S_IMODE(conf_info.st_mode) if conf_info else 0o644
        gid = conf_info.st_gid if conf_info else 0
        if not original and not absent:
            if conf_info:
                publish(ORIGINAL, data, mode, gid)
            else:
                publish(ABSENT, b"", 0o600)
        if config != data or not conf_info:
            publish(CONF, config, mode, gid)
        if not sudo_info or stat.S_IMODE(sudo_info.st_mode) != 0o440 or sudo_info.st_gid != 0:
            sudo_staged.replace(SUDOERS)
    finally:
        sudo_staged.unlink(missing_ok=True)
    print("Password policy saved.")


def normalize(parser, key, value):
    choices = TRIES if key == "tries" else LOCKOUT
    normalized = " ".join(value.lower().split())
    if normalized not in choices:
        parser.error("Choose 3, 6, 10, or never for tries. Choose 10 seconds, one minute, five minutes, or ten minutes for the wait.")
    return choices[normalized]


def prior(parser, key, value):
    # An administrator may already have a custom value. It can guard a
    # reviewed edit without making it an offered setting or a writable value.
    limit = 65535 if key == "tries" else 604800
    if re.fullmatch(r"[0-9]{1,6}", value) and int(value) <= limit:
        return int(value)
    return normalize(parser, key, value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("install")
    sub.add_parser("uninstall")
    sub.add_parser("status")
    for name in ("get", "set", "normalize", "prepare"):
        action = sub.add_parser(name)
        action.add_argument("key", choices=("tries", "lockout"))
        if name != "get":
            action.add_argument("value", nargs="+")
            action.add_argument("--if-current", nargs=2, metavar=("TRIES", "WAIT"),
                                help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.action in ("set", "normalize", "prepare"):
            args.value = normalize(parser, args.key, " ".join(args.value))
            if args.if_current is not None:
                tries, wait = args.if_current
                args.if_current = (prior(parser, "tries", tries),
                                   prior(parser, "lockout", wait))
        if args.action == "normalize":
            print(args.value)
        elif args.action == "prepare":
            # Older callers have no Studio snapshot. Pin what can be read
            # before asking for permission, keeping an explicit review intact.
            expected = args.if_current
            if expected is None:
                try:
                    expected = effective(config_bytes())
                except PermissionError:
                    # Local site policy may reserve even reads for root.
                    expected = ()
            print(args.value, *expected)
        elif args.action in ("status", "get"):
            values = setting_values(config_bytes())
            print(json.dumps({f"password.{key}": value for key, value in values.items()})
                  if args.action == "status" else values[args.key])
        else:
            if os.geteuid() != 0:
                raise ValueError("Administrator permission is required to change the system password policy.")
            update(args)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Password policy: {error}\n")


if __name__ == "__main__":
    main()
