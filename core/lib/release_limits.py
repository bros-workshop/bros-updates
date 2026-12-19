"""Size bounds that installed readers enforce on data a newer release writes.

One table, one gate. A machine keeps running the reader it already has, so a
release must fit the smallest bound among the releases it can still update
from. Used by the release preflight (core/test/test_update_drive_bundle.py).
No root-run code imports this module, so frozen helpers never depend on it.
"""
from dataclasses import dataclass, field
import json
import re
import subprocess

MIB = 1024**2
# Oldest release this one still updates from (core/update/route.json "minimum").
ROUTE_FILE = "core/update/route.json"
# Each signed release keeps the reader it shipped with.
LEGACY = ("v2026.12.0", "v2026.12.1")
RELEASES = (*LEGACY, "v2026.12.2")
LARGE_PACK = 4 * 1024**3 - 1
NEXT = "next release"
WARN_PERCENT = 75
PACK_FAIL_PERCENT = 95
# Growth of the one-commit pack per release. Observed: 175.0 MB (2026-11-30),
# 191.19 MB (12.0), 198.52 MB (12.1), 199.43 MB (12.2 candidate 30eb0962). The
# 12.0 -> 12.1 step is the largest recent one, so it is the conservative estimate.
GROWTH_PER_RELEASE = 7_330_000
# Added when a release is prepared, absent on master: core/update/fixed-release-data
# (57 files, 34.6 MB of already-compressed packages). Packed size of those blobs at
# commit 30eb0962, measured read-only with `git pack-objects` in the 12.2 candidate
# checkout. A public checkout already contains the payload and gets no allowance.
RELEASE_PAYLOAD_ALLOWANCE = 30_279_842
RELEASE_PAYLOAD_SOURCE = "30eb0962"
GROWTH_NOTE = "7.33 MB per release (the 12.0 to 12.1 step)"


def release_key(tag):
    return tuple(int(part) for part in re.findall(r"\d+", tag))


@dataclass(frozen=True)
class Row:
    artifact: str
    # Limit by the release whose reader enforces it ("next release" is not yet published).
    limits: dict
    unit: str = "bytes"
    fail_percent: int = 100
    notes: str = ""

    def enforcing(self, minimum):
        """The smallest limit among supported releases, and the oldest release that has it."""
        supported = {tag: limit for tag, limit in self.limits.items()
                     if tag == NEXT or release_key(tag) >= release_key(minimum)}
        limit = min(supported.values())
        return limit, next(tag for tag, value in supported.items() if value == limit)


TABLE = (
    Row("one-commit pack (online update, root helper)",
        {tag: 256 * MIB for tag in LEGACY} | {"v2026.12.2": LARGE_PACK},
        fail_percent=PACK_FAIL_PERCENT),
    Row("drive bundle (drive reader)", {"v2026.12.2": LARGE_PACK, NEXT: LARGE_PACK}),
    Row("per-release notes (skipped silently when over)", {tag: 32 * 1024 for tag in RELEASES}),
    Row("route.json", {tag: 4096 for tag in RELEASES}),
    Row("display-names.json", {tag: 16 * 1024 for tag in RELEASES}),
    Row("system-packages.json", {tag: 128 * 1024 for tag in RELEASES}),
    Row("release tag object", {tag: 128 * 1024 for tag in RELEASES}),
    Row("Studio pages kept in the undo checkpoint (largest)", {tag: 128 * 1024 for tag in RELEASES}),
    Row("update record, 8 MiB bound", {tag: 8 * MIB for tag in RELEASES}),
)
# Rows with no measurement yet; they print as such so nobody reads silence as safe.
UNMEASURED = {
    "release tag object": "made at the cut",
    "update record, 8 MiB bound": "not yet measured",
}


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                               "GIT_NO_REPLACE_OBJECTS": "1", "LC_ALL": "C"}).stdout


def tree_sizes(repo, rev="HEAD"):
    sizes = {}
    for line in git(repo, "ls-tree", "-r", "-l", "-z", rev).split("\0"):
        meta, _, name = line.partition("\t")
        if name:
            sizes[name] = int(meta.split()[3])
    return sizes


def measure_tree(repo, rev="HEAD"):
    """Sizes of the small artifacts a release writes, from the committed tree."""
    files = tree_sizes(repo, rev)
    pages = [size for name, size in files.items() if re.fullmatch(r"[^/]+/customize/[^/]+\.json", name)]
    notes = [size for name, size in files.items() if re.fullmatch(r"core/whats-new/releases/[^/]+\.txt", name)]
    pending = sum(size for name, size in files.items() if name.startswith("core/whats-new/pending/"))
    return {
        "per-release notes (skipped silently when over)": max(notes + [pending]),
        "route.json": files.get(ROUTE_FILE, 0),
        "display-names.json": files.get("core/update/display-names.json", 0),
        "system-packages.json": files.get("core/update/system-packages.json", 0),
        "Studio pages kept in the undo checkpoint (largest)": max(pages, default=0),
    }


def minimum_release(repo, rev="HEAD"):
    return json.loads(git(repo, "show", f"{rev}:{ROUTE_FILE}"))["minimum"]


def evaluate(measured, minimum):
    """Rows of (artifact, size or None, limit, percent, enforcing release, status)."""
    result = []
    for row in TABLE:
        limit, enforcer = row.enforcing(minimum)
        size = measured.get(row.artifact)
        if size is None:
            result.append((row.artifact, None, limit, None, enforcer, UNMEASURED.get(row.artifact, "not yet measured")))
            continue
        percent = 100 * size / limit
        # Whole-byte thresholds: 95% of 256 MiB is 255,013,683 bytes.
        status = ("FAIL" if size >= limit * row.fail_percent // 100
                  else "WARN" if size >= limit * WARN_PERCENT // 100 else "ok")
        result.append((row.artifact, size, limit, percent, enforcer, status))
    return result


def pack_room(size, limit):
    room = limit - size
    return room, room / GROWTH_PER_RELEASE


def render(rows):
    lines = [f"{'artifact':<56} {'size':>14} {'limit':>14} {'used':>7}  {'enforced by':<14} status"]
    for artifact, size, limit, percent, enforcer, status in rows:
        shown = f"{size:,}" if size is not None else "-"
        used = f"{percent:.1f}%" if percent is not None else "-"
        lines.append(f"{artifact:<56} {shown:>14} {limit:>14,} {used:>7}  {enforcer:<14} {status}")
    return "\n".join(lines)
