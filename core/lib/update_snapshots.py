"""Retention for the Snapper root snapshots created by BrOS updates."""

import json
import re
import shutil
import subprocess
import sys


KEEP = 3
GIB = 1024**3
MARKER = "bros-update"
PENDING = "pending"
MANAGED = "managed"
LEGACY = re.compile(r"BrOS before update \((?:v20[0-9]{2}\.[0-9]{1,2}\.[0-9]{1,6}|[0-9a-f]{12,64})\)")
SNAPPER = ("sudo", "-n", "snapper", "--no-dbus", "-c", "root")
COLUMNS = "number,default,active,user,type,cleanup,description,userdata,read-only"


def history(record):
    saved = dict(record.get("snapshots", {}))
    previous_package = (record.get("current") or {}).get("package_snapshot")
    if previous_package:
        saved.setdefault("package", previous_package)
    return saved


def root_rows(output):
    document = json.loads(output)
    if not isinstance(document, dict) or not isinstance(document.get("root"), list):
        raise ValueError("Missing root snapshot list")
    if not all(isinstance(row, dict) for row in document["root"]):
        raise ValueError("Invalid root snapshot list")
    return document["root"]


def list_root(run):
    return root_rows(run(*SNAPPER, "--jsonout", "list", "--type", "single", "--columns", COLUMNS).stdout)


def managed_numbers(rows):
    numbers = set()
    for row in rows:
        number = row["number"]
        if type(number) is not int or number < 0:
            raise ValueError("Invalid root snapshot number")
        if (number == 0 or row["active"] is not False or row["default"] is not False
                or row["read-only"] is not True or row["type"] != "single"):
            continue
        data = row["userdata"]
        ours = row["user"] == "root" and row["cleanup"] == "" and LEGACY.fullmatch(row["description"])
        if ours and data in ({MARKER: MANAGED}, {}):
            numbers.add(number)
    return sorted(numbers)


def protected_numbers(saved, extra):
    return {int(value) for value in (*saved.values(), extra)
            if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value)}


def below_reserve(disk_usage):
    usage = disk_usage("/")
    reserve = min(10 * GIB, max(2 * GIB, usage.total // 20))
    return usage.free < reserve


def prune(run, saved, *, latest=None, pressure_only=False, disk_usage=shutil.disk_usage):
    """Keep at most three ordinary checkpoints, and trim older ones under disk pressure."""
    try:
        if pressure_only and not below_reserve(disk_usage):
            return
        numbers = managed_numbers(list_root(run))
        if numbers:
            protected = protected_numbers(saved, latest) & set(numbers)
            protected.add(numbers[-1])  # honor a recent checkpoint even for an old install without a journal
            if not pressure_only:
                room = max(0, KEEP - len(protected))
                remaining = [n for n in numbers if n not in protected]
                keep = protected | set(remaining[-room:] if room else [])
                remove = [str(n) for n in numbers if n not in keep]
                if remove:
                    sync = ("--sync",) if below_reserve(disk_usage) else ()
                    run(*SNAPPER, "delete", *sync, *remove)
                    print(f"Retired {len(remove)} older BrOS update snapshot(s).", flush=True)
                    numbers = [n for n in numbers if n in keep]
            if below_reserve(disk_usage):
                for number in numbers:
                    if number in protected:
                        continue
                    run(*SNAPPER, "delete", "--sync", str(number))
                    print(f"Retired BrOS update snapshot #{number} to free space.", flush=True)
                    if not below_reserve(disk_usage):
                        break
        if below_reserve(disk_usage):
            print("Root storage is still low after checking BrOS update snapshots.", file=sys.stderr, flush=True)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        print("BrOS could not finish pruning update snapshots. It will check again on the next update.",
              file=sys.stderr, flush=True)


def finish(run, number, saved, *, disk_usage=shutil.disk_usage):
    if not isinstance(number, str) or not re.fullmatch(r"[1-9][0-9]*", number):
        return
    try:
        if any(row["number"] == int(number) and row["userdata"] == {MARKER: PENDING}
               and row["user"] == "root" and row["type"] == "single" and row["read-only"] is True
               and LEGACY.fullmatch(row["description"]) for row in list_root(run)):
            run(*SNAPPER, "modify", "--userdata", f"{MARKER}={MANAGED}", number)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        print(f"BrOS kept snapshot #{number} protected because its metadata could not be updated.",
              file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        print(f"Snapshot cleanup interrupted. BrOS kept snapshot #{number}.", file=sys.stderr, flush=True)
        return
    try:
        prune(run, saved, latest=number, disk_usage=disk_usage)
    except KeyboardInterrupt:
        print("Snapshot cleanup interrupted. BrOS will check again on the next update.",
              file=sys.stderr, flush=True)
