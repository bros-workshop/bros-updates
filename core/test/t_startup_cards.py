#!/usr/bin/env python3
"""Snapshot and storage evidence tests."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
from startup import snapshot

flags = "rootflags=subvol=/@/.snapshots/15/snapshot"
volatile = "1 2 3:4 / / rw - overlay overlay rw,lowerdir=/sysroot,upperdir=/cowspace_F3k/upper,workdir=/cowspace_F3k/work"
direct = "1 2 3:4 /@/.snapshots/15/snapshot / rw - btrfs /dev/test rw"
assert "won’t stay" in snapshot(flags, volatile)
assert "stay in this copy" in snapshot(flags, direct)
assert "read-only" in snapshot(flags, direct.replace(" rw ", " ro "))
assert snapshot(flags, direct.replace("15", "16")) is None
assert snapshot(flags, volatile.replace("/cowspace_", "/custom_")) is None
assert snapshot("rootflags=subvol=@", volatile) is None
assert snapshot(flags, volatile + "\n" + direct) is None
print("7 saved-copy checks passed")
from startup import drive_full
from types import SimpleNamespace
def disk(path):
    return SimpleNamespace(f_bavail=int(path != "full"), f_files=int(path != "unknown"), f_favail=int(path == "ok"))
assert drive_full(("ok", "full"), disk)
assert drive_full(("inodes",), disk)
assert not drive_full(("unknown", "ok"), disk)
print("block, inode, and unreported inode counts passed")
