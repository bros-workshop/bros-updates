"""Fail before the update record can outgrow what installed updaters read."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import fixed_desktop_outputs as outputs
import update

LIMIT = outputs.RECORD_LIMIT             # 8 MiB in every reader since 12.2
SAFETY = (2, 3)                          # fail above two thirds of the limit
# Stand-in used only when no real manifests are supplied: about what the owner's machine holds today.
STAND_IN_ENTRIES = 900


def real_managed(directory):
    """Build the list exactly as update.py does: managed_paths() over the installed components' manifests."""
    manifests = Path(directory)
    names = sorted(path.stem for path in manifests.glob("*.tsv"))
    holder = Path(tempfile.mkdtemp(prefix="headroom-state-"))
    (holder / "state").mkdir()
    os.symlink(manifests, holder / "state/manifest")
    with patch.object(update, "STATE", holder / "state" / "updates"):
        paths = update.managed_paths(names)
    if not paths:
        sys.exit(f"FAIL: no managed paths found in {manifests}")
    return paths, names


def stand_in(count):
    return [f"/home/qa/.local/share/hyprbro/component-{index // 40:02d}/{index:04d}-".ljust(80, "x")
            for index in range(count)], [f"component-{index:02d}" for index in range(count // 40 + 1)]


def encoded(record):
    return len(json.dumps(record, ensure_ascii=True, separators=(",", ":"))) + 1


def moments(paths, names):
    """The largest records fixed code writes, and the one an older controller writes after an undo."""
    def level(seed, **extra):
        return {"id": f"{seed:02x}" * 6, "commit": f"{seed:02x}" * 20, "tag": f"v2026.12.{seed}",
                "unsigned_edge": False, "workbench": False, "local_edge": False,
                "component_additions": names[:3], "tag_object": f"{seed:02x}" * 20} | extra
    extras = {"branch": None, "components": names, "snapshot": "42", "user_only": False, "fixed_desktop": True,
              "local_edge": False, "checkout_commit": "a" * 40, "release_previous": "b" * 12,
              "generation_request": {"commit": "c" * 40, "tag": "v2026.12.9"},
              "undo_registry": {name: f"instance={'0' * 32}\nversion={'1' * 40}\n" for name in names[:25]},
              "new_components": {"id": "d" * 12, "names": names[:8], "instances": {name: "0" * 32 for name in names[:8]}}}
    snapshots = {"successful": "41", "package": "40", "fixed_release": "39", "failed_package": "38"}
    current = level(3, managed=paths)
    previous = level(2, managed=paths, history=update.history_stub(level(1)))
    old = level(3, managed=paths, history=update.history_stub(previous))
    rest = {"current": current, "previous": previous, "snapshots": snapshots}
    middle = rest | {"pending": extras | {"old": update.pending_old(old)}}
    undo = update.fixed_undo_record(previous, {"fixed_undo": {"commit": "e" * 40, "tag": "v2026.12.9"}} | extras, snapshots)
    after_undo = {"current": level(2, managed=paths), "undone": "02" * 20, "snapshots": snapshots}
    # An older controller applying after the undo nests its own copies: current plus pending.old, no previous exists.
    older = after_undo | {"pending": extras | {"old": level(2, managed=paths)}}
    return {"fixed controller, at rest": rest, "fixed controller, mid-transaction": middle,
            "fixed undo record (read by the older tree's hooks)": undo,
            "older controller applying after an undo": older}


def worst(paths, names):
    return {name: encoded(record) for name, record in moments(paths, names).items()}


def main():
    source = os.environ.get("BROS_HEADROOM_MANIFESTS")
    if source:
        paths, names = real_managed(source)
        origin = f"real managed list from {source}"
    else:
        paths, names = stand_in(STAND_IN_ENTRIES)
        origin = "stand-in list (set BROS_HEADROOM_MANIFESTS to a manifest directory for the real one)"
    allowed = LIMIT * SAFETY[0] // SAFETY[1]
    sizes = worst(paths, names)
    print(f"Headroom: {origin}: {len(paths)} entries, {len(json.dumps(paths, separators=(',', ':')))} bytes")
    print(f"Headroom: limit {LIMIT} bytes, allowed {allowed} bytes")
    for name, size in sizes.items():
        print(f"Headroom: {size:>8} bytes  {name}")
    width = sum(len(path) for path in paths) // len(paths)
    sized = lambda count: [f"{index:06d}".ljust(width, "p") for index in range(count)]
    low, high = 1, 1024
    while max(worst(sized(high), names).values()) <= allowed:
        high *= 2
    while low < high - 1:
        middle = (low + high) // 2
        low, high = (middle, high) if max(worst(sized(middle), names).values()) <= allowed else (low, middle)
    print(f"Headroom: the check trips at about {low} entries of this average width ({width} characters)")
    over = {name: size for name, size in sizes.items() if size > allowed}
    if over:
        print(f"FAIL: over two thirds of the {LIMIT} byte limit: {over}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
