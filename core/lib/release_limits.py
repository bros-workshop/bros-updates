"""Size bounds that installed readers enforce on data a newer release writes.

One table, one gate. A machine keeps running the reader it already has, so a
release must fit the smallest bound among the releases it can still update
from. The whole release also has a budget of our own, because somebody downloads it. Used by the release preflight (core/test/test_update_drive_bundle.py).
No root-run code imports this module, so frozen helpers never depend on it.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import tempfile
import json
import re
import subprocess

MIB = 1024**2
# "minimum" in this file is the oldest release this one still updates from, and the first of RELEASES.
ROUTE_FILE = "core/update/route.json"
# Each signed release keeps the reader it shipped with.
RELEASES = ("v2026.12.4", "v2026.12.5")
LARGE_PACK = 4 * 1024**3 - 1
NEXT = "next release"
WARN_PERCENT = 75
# Every updater from 12.4 on takes 4 GiB, so this is ours. It is there to catch a stray video or disk image, not to
# hold back a Deck. What people wait for is the download from the release they have, and the cut prints that by
# itself. 12.5 is 265,847,772 bytes whole. Raised from 320,000,000 on 2026-12-25 for three new Decks.
PACK_BUDGET = 500_000_000
TAG_RESERVE = 128 * 1024
# Growth of the one-commit pack in an ordinary release, the 12.0 to 12.1 step.
GROWTH_PER_RELEASE = 7_330_000
# Private preflight only. Packed 12.4 payload plus Halfpipe, Front Door,
# seven Hypr libraries, the shell picture and policy files. The publisher
# always measures the actual assembled tree.
RELEASE_PAYLOAD_ALLOWANCE = 47_852_345
RELEASE_PAYLOAD_SOURCE = "sequence 6 rehearsal"
GROWTH_NOTE = "7.33 MB per release (the 12.0 to 12.1 step)"


def release_key(tag):
    return tuple(int(part) for part in re.findall(r"\d+", tag))


@dataclass(frozen=True)
class Row:
    artifact: str
    # Limit by the release whose reader enforces it ("next release" is not yet published).
    limits: dict
    unit: str = "bytes"
    budget: int | None = None
    notes: str = ""

    def enforcing(self, minimum):
        """The smallest limit among supported releases, and the oldest release that has it."""
        supported = {tag: limit for tag, limit in self.limits.items()
                     if tag == NEXT or release_key(tag) >= release_key(minimum)}
        limit = min(supported.values())
        return limit, next(tag for tag, value in supported.items() if value == limit)


TABLE = (
    Row("one-commit pack (online update, root helper)",
        {tag: LARGE_PACK for tag in RELEASES},
        budget=PACK_BUDGET),
    Row("drive bundle (drive reader)", {tag: LARGE_PACK for tag in (*RELEASES, NEXT)}),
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
        if row.budget and row.budget < limit:
            limit, enforcer = row.budget, "our budget"
        size = measured.get(row.artifact)
        if size is None:
            result.append((row.artifact, None, limit, None, enforcer, UNMEASURED.get(row.artifact, "not yet measured")))
            continue
        percent = 100 * size / limit
        status = ("FAIL" if size >= limit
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


@contextmanager
def replay_delivery(repo, head, base):
    """Replay the depth-one negotiation locally. Count the wire pack before
    Git adds delta bases to the on-disk pack. No intermediate commits or tags.
    """
    with tempfile.TemporaryDirectory(prefix="release-fetch-") as tmp:
        wire = Path(tmp) / "transfer.pack"
        env = {"PATH": "/usr/bin:/bin", "HOME": tmp, "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_NO_REPLACE_OBJECTS": "1",
               "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "file"}
        command = ["git", "-C", tmp, "-c", "core.hooksPath=/dev/null"]
        subprocess.run([*command, "init", "--bare", "--template=", "-q"], check=True, env=env)
        fetch = [*command, "fetch", "-q", "--no-tags", "--depth=1", "--no-write-fetch-head"]
        subprocess.run([*fetch, "--", repo, f"{base}:refs/heads/base"], check=True, env=env)
        subprocess.run([*fetch, "--negotiation-tip=refs/heads/base", "--", repo, f"{head}:refs/heads/target"],
                       check=True, env=env | {"GIT_TRACE_PACKFILE": str(wire)})
        with wire.open("rb") as stream:
            if stream.read(4) != b"PACK":
                raise ValueError("Git did not record the release transfer.")
        yield Path(tmp), wire.stat().st_size
