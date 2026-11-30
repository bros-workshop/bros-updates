#!/usr/bin/env python3
"""Persist the registered user's Windows file-access preference."""

import argparse
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from uuid import UUID


HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("HYPRBRO_ROOT") or HERE.parent)
sys.path.insert(0, str(ROOT / "welcome" / "lib"))
from welcome import env  # noqa: E402


REGISTRATION = Path("/etc/hyprbro/windows-coexist.json")
REGISTRATION_OWNER = 0
MODES = {"none": "None", "ro": "Read only", "rw": "Read and write"}


def registration():
    """The machine record identifies which regular user may see the setting."""
    try:
        directory = os.open(REGISTRATION.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(directory)
            if info.st_uid != REGISTRATION_OWNER or info.st_mode & 0o022:
                return None
            fd = os.open(REGISTRATION.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != REGISTRATION_OWNER
                        or info.st_mode & 0o022 or info.st_size > 4096):
                    return None
                data = json.loads(stream.read(4097))
        finally:
            os.close(directory)
        if (not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1
                or type(data.get("owner_uid")) is not int or data["owner_uid"] != os.getuid()
                or data["owner_uid"] == 0):
            return None
        partition = data["windows_partuuid"]
        initial = data.get("initial_preferred", "none")
        if not isinstance(partition, str) or initial not in MODES:
            return None
        ident = UUID(partition)
        if ident.int and partition == str(ident):
            return {"windows_partuuid": partition, "initial_preferred": initial}
    except (OSError, TypeError, ValueError, KeyError):
        pass
    return None


def preference_path():
    return env.hb_config() / "windows-files.json"


def facts(record):
    path = preference_path()
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            raw = stream.read(4097) if stat.S_ISREG(os.fstat(stream.fileno()).st_mode) else b""
        data = json.loads(raw) if len(raw) <= 4096 else None
    except FileNotFoundError:
        data = {"version": 1, "windows_partuuid": record["windows_partuuid"],
                "preferred": record["initial_preferred"]}
    except (OSError, ValueError):
        data = None
    mode = data.get("preferred") if isinstance(data, dict) else None
    if (not isinstance(mode, str) or mode not in MODES or type(data.get("version")) is not int
            or data["version"] != 1 or data.get("windows_partuuid") != record["windows_partuuid"]):
        return {"preferred": "none", "effective": "None",
                "status": "The saved preference could not be read for this installation. Choose an access mode."}
    status = "Windows file access is off." if mode == "none" else (
        f"Pending. BrOS has saved {MODES[mode].lower()} access and has yet to enable it.")
    return {"preferred": mode, "effective": "None", "status": status}


def save_preference(record, mode):
    path = preference_path()
    safe, reason = env.sane()
    if not safe:
        raise ValueError(reason)
    if not path.parent.resolve().is_relative_to(env.home().resolve()):
        raise ValueError("Store the Windows access preference under your home directory.")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".windows-files-", dir=path.parent, text=True)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump({"version": 1, "windows_partuuid": record["windows_partuuid"], "preferred": mode}, stream)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def studio_page():
    record = registration()
    if record is None:
        return None
    path = ROOT / "studio" / "share" / "windows-files.json"
    page = env.read_json(path)
    if not isinstance(page, dict) or page.get("contract") != 1:
        return None
    cli = [sys.executable, "-IB", str(HERE / "windows_files.py")]
    page["store"] = {"get": [*cli, "facts"], "set": [*cli, "set", "{value}"], "unset": [*cli, "reset"]}
    page["reset"] = [*cli, "reset"]
    page["sections"][0]["options"][0]["default"] = record["initial_preferred"]
    return page, path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("facts", "set", "reset"))
    parser.add_argument("mode", choices=MODES, nargs="?")
    args = parser.parse_args()
    if (args.command == "set") != (args.mode is not None):
        parser.error("Supply an access mode only when setting the preference.")
    record = registration()
    if record is None:
        sys.exit("This account has no BrOS Windows registration.")
    if args.command == "facts":
        print(json.dumps(facts(record)))
    else:
        try:
            save_preference(record, args.mode if args.command == "set" else record["initial_preferred"])
        except (OSError, ValueError) as error:
            sys.exit(f"Could not save Windows file access. {error}")


if __name__ == "__main__":
    main()
