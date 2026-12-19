"""Release gate: every artifact a release writes against the bounds installed readers enforce.

Run `tools/testguard run python3 -IB core/test/test_update_drive_bundle.py --report` to print the
one-commit pack figure and the small-artifact table without building the drive bundle.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import ExitStack
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))
sys.path.insert(0, str(ROOT / "showoff/lib"))
import release_limits as limits
import update
import update_media as media
import update_routes
import release_names
import update_packages
import fixed_desktop_outputs
import fixed_release_trust

DOCS = ROOT / "docs/UPDATES.md"
PACK, DRIVE = limits.TABLE[0].artifact, limits.TABLE[1].artifact
TAG = "v2026.12.99"  # a stand-in: the real tag is made at the cut
DRIVE_GUIDANCE = ("On 12.0 or 12.1, eject the update drive and run `bro update` online.",
                  "12.0 has no drive reader.", "The 12.1 reader cannot load the new bundle.",
                  "Once you have 12.2 or later, you can use a drive for future updates.")


def documented_command():
    text = DOCS.read_text()
    section = text.split("### Prepare an update drive", 1)[1].split("\n### ", 1)[0]
    return re.search(r"```bash\n(.*?)```", section, re.S).group(1)


def scratch_dir(need):
    base = os.environ.get("HYPRBRO_TEST_SANDBOX") or tempfile.gettempdir()
    free = shutil.disk_usage(base).free
    if free < need:
        raise RuntimeError(f"The release gate needs {need // 2**20} MiB of scratch space under {base}; "
                           f"only {free // 2**20} MiB is free.")
    return tempfile.TemporaryDirectory(prefix="release-gate-", dir=base)


def release_repo(scratch):
    """The repository whose HEAD is the release tree, and a label for what was measured.

    The publisher checkout is already the public tree. In the private development
    repository the release is the classified export of HEAD, so export it into a
    one-commit repository (public history is not here: the drive bundle is then a
    lower bound, the pack is exact).
    """
    if not (ROOT / "tools/public-manifest.tsv").is_file():
        return ROOT, "publisher checkout HEAD", 0
    tree = scratch / "release-tree"
    subprocess.run([sys.executable, "-I", str(ROOT / "tools/export-public.py"), "HEAD", str(tree)],
                   cwd=ROOT, check=True, capture_output=True)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(scratch), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_AUTHOR_NAME": "Gate", "GIT_AUTHOR_EMAIL": "gate@example.invalid",
           "GIT_COMMITTER_NAME": "Gate", "GIT_COMMITTER_EMAIL": "gate@example.invalid"}
    for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("-c", "commit.gpgSign=false", "commit", "-qm", "release tree")):
        subprocess.run(["git", "-C", tree, *args], check=True, env=env, capture_output=True)
    return (tree, "export of HEAD (public history not included in the drive bundle)",
            limits.RELEASE_PAYLOAD_ALLOWANCE)


def build_pack(repo, scratch):
    """The one-commit pack the online path stages, made by pack_desktop_tag itself."""
    commit = limits.git(repo, "rev-parse", "HEAD").strip()
    target = scratch / "release.bundle"
    # Without a tag object yet, the commit stands in; the annotated tag adds a few hundred bytes.
    candidate = {"tag": TAG, "commit": commit, "tag_object": commit}
    env = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
    with patch.object(update, "REPO", repo), patch.dict(os.environ, env):
        update.pack_desktop_tag(candidate, target)
    size = target.stat().st_size
    target.unlink()
    return size


def build_drive_bundle(repo, scratch):
    """Run the documented drive command in a full clone; return the bundle path."""
    clone, drive = scratch / "clone", scratch / "drive"
    drive.mkdir()
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", "--no-checkout", str(repo), str(clone)], check=True)
    shallow = subprocess.run(["git", "-C", clone, "rev-parse", "--is-shallow-repository"],
                             check=True, capture_output=True, text=True).stdout.strip()
    assert shallow == "false", "The drive bundle must be built from a full, non-shallow clone."
    ident = {"GIT_COMMITTER_NAME": "Gate", "GIT_COMMITTER_EMAIL": "gate@example.invalid",
             "GIT_AUTHOR_NAME": "Gate", "GIT_AUTHOR_EMAIL": "gate@example.invalid"}
    env = {"PATH": "/usr/bin:/bin", "HOME": str(scratch), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": "/dev/null", **ident}
    subprocess.run(["git", "-C", clone, "-c", "tag.gpgSign=false", "tag", "-a", "-m", "gate", TAG, "HEAD"],
                   check=True, env=env)
    command = documented_command().replace("/path/to/mounted/drive", str(drive))
    subprocess.run(["bash", "-eu", "-c", command], cwd=clone, check=True, env=env)
    return next(drive.glob("BrOS-*.bundle")), env


def check_bundle_shape(bundle, scratch, env):
    """The exact shape update_media requires, then a strict index in an EMPTY repository."""
    with bundle.open("rb") as stream:
        assert stream.readline() == b"# v2 git bundle\n"
        assert re.fullmatch(rb"[0-9a-f]{40} refs/tags/" + TAG.encode() + b"\n", stream.readline())
        assert stream.readline() == b"\n"
        os.lseek(stream.fileno(), stream.tell(), os.SEEK_SET)  # drop Python's read-ahead, as update_media does
        empty = scratch / "empty.git"
        subprocess.run(["git", "init", "-q", "--bare", "--template=", str(empty)], check=True, env=env)
        done = subprocess.run(["git", "-C", empty, "index-pack", "--stdin", "--strict", "--threads=1"],
                              stdin=stream, capture_output=True, text=True, env=env)
        assert done.returncode == 0, f"A strict index of the bundle's pack failed: {done.stderr.strip()}"
    assert re.fullmatch(r"pack\t[0-9a-f]{40}\n", done.stdout), done.stdout


def report(measured, minimum, *, pack=None, allowance=0):
    rows = limits.evaluate(measured, minimum)
    print(f"\nRelease size gate (supported since {minimum}); pack fails at {limits.PACK_FAIL_PERCENT}%, "
          f"notes fail at the limit, the rest warn at {limits.WARN_PERCENT}%")
    print(limits.render(rows))
    if pack is not None:
        if allowance:
            print(f"Release payload allowance: {allowance / 1e6:.2f} MB, from {limits.RELEASE_PAYLOAD_SOURCE} "
                  f"(core/update/fixed-release-data, added at release time); the pack below includes it.")
        limit = limits.TABLE[0].enforcing(minimum)[0]
        room, releases = limits.pack_room(pack, limit)
        print(f"One-commit pack: {pack:,} bytes ({pack / 1e6:.2f} MB). Room under 256 MiB: {room / 1e6:.1f} MB "
              f"(hard fail at {limits.PACK_FAIL_PERCENT}%: {int(limit * limits.PACK_FAIL_PERCENT / 100):,} bytes).")
        print(f"Room in releases at {limits.GROWTH_NOTE}: {releases:.1f}")
    return rows


class ReleaseGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.minimum = limits.minimum_release(ROOT)
        cls.measured = limits.measure_tree(ROOT)  # the real tree's small files; the full test re-measures the release tree

    def test_table_matches_the_limits_the_code_enforces(self):
        row = {item.artifact: item for item in limits.TABLE}
        self.assertEqual(row["route.json"].limits["v2026.12.0"], update_routes.LIMIT)
        self.assertEqual(row["display-names.json"].limits["v2026.12.0"], release_names.DISPLAY_NAMES_LIMIT)
        self.assertEqual(row["system-packages.json"].limits["v2026.12.0"], update_packages.MAX_MANIFEST)
        self.assertEqual(row["per-release notes (skipped silently when over)"].limits["v2026.12.0"], update.MAX_NOTE_BYTES)
        self.assertEqual(row["Studio pages kept in the undo checkpoint (largest)"].limits["v2026.12.0"],
                         fixed_desktop_outputs.SETTINGS_LIMIT)
        self.assertEqual(row["update record, 8 MiB bound"].limits["v2026.12.0"], fixed_desktop_outputs.RECORD_LIMIT)
        self.assertEqual(row[DRIVE].limits[limits.NEXT], media.DRIVE_BUNDLE_CEILING)
        self.assertEqual(row[PACK].limits["v2026.12.0"], 256 * 1024**2)
        self.assertEqual(row[PACK].limits["v2026.12.2"], fixed_release_trust.STAGED_PACK_CEILING)
        self.assertEqual(row[DRIVE].limits["v2026.12.2"], media.DRIVE_BUNDLE_CEILING)

    def test_supported_releases_are_the_ones_the_table_knows(self):
        # A lower floor than the table covers would leave an unlisted frozen reader unchecked.
        self.assertIn(self.minimum, limits.RELEASES)
        for tag in limits.RELEASES:
            with self.subTest(tag=tag):
                rows = limits.evaluate({}, tag)
                self.assertEqual(len(rows), len(limits.TABLE))
                self.assertEqual(rows[0][2], (4 * 1024**3 - 1 if tag == "v2026.12.2" else 256 * 1024**2))
                self.assertEqual(rows[1][2], media.DRIVE_BUNDLE_CEILING)

    def test_documented_per_base_claims_match_the_code(self):
        section = DOCS.read_text().split("### Update from a drive", 1)[1].split("\n### ", 1)[0]
        for claim in DRIVE_GUIDANCE:
            self.assertIn(claim, " ".join(section.split()))
        self.assertNotIn("256 MiB", documented_command() + DOCS.read_text().split("### Prepare an update drive")[1].split("\n### ")[0])
        # The drive reader has no fixed 256 MiB cap; the online pack keeps its own ceiling.
        self.assertGreater(media.DRIVE_BUNDLE_CEILING, 256 * 1024**2)
        for tag in ("v2026.12.0", "v2026.12.1"):
            if subprocess.run(["git", "-C", ROOT, "rev-parse", "-q", "--verify", f"{tag}^{{commit}}"],
                              capture_output=True).returncode:
                continue  # the tag is in the publisher repository; a mirror may not carry it
            present = subprocess.run(["git", "-C", ROOT, "cat-file", "-e", f"{tag}:core/lib/update_media.py"],
                                     capture_output=True).returncode == 0
            self.assertEqual(present, tag != "v2026.12.0", f"{tag}: drive reader presence differs from the docs")

    def test_gate_with_synthetic_sizes(self):
        measured = dict(self.measured)
        threshold = limits.TABLE[0].enforcing(self.minimum)[0] * limits.PACK_FAIL_PERCENT // 100
        self.assertEqual(limits.TABLE[0].enforcing("v2026.12.0")[0] * limits.PACK_FAIL_PERCENT // 100,
                         255_013_683)
        measured[PACK] = threshold
        measured[DRIVE] = 10
        statuses = {row[0]: row[5] for row in limits.evaluate(measured, self.minimum)}
        self.assertEqual(statuses[PACK], "FAIL")
        measured[PACK] = threshold - 1
        self.assertEqual({r[0]: r[5] for r in limits.evaluate(measured, self.minimum)}[PACK], "WARN")
        notes = "per-release notes (skipped silently when over)"
        measured[notes] = 32 * 1024
        self.assertEqual({r[0]: r[5] for r in limits.evaluate(measured, self.minimum)}[notes], "FAIL")
        measured[notes] = 24 * 1024
        self.assertEqual({r[0]: r[5] for r in limits.evaluate(measured, self.minimum)}[notes], "WARN")

    def test_the_whole_release_fits_every_supported_reader(self):
        with ExitStack() as stack:
            scratch = Path(stack.enter_context(scratch_dir(2_000_000_000)))
            repo, label, allowance = release_repo(scratch)
            print(f"Measured: {label}.")
            measured = limits.measure_tree(repo)
            measured[PACK] = pack = build_pack(repo, scratch) + allowance
            bundle, env = build_drive_bundle(repo, scratch)
            check_bundle_shape(bundle, scratch, env)
            measured[DRIVE] = bundle.stat().st_size
            print(f"Drive bundle built with the documented command: {measured[DRIVE]:,} bytes "
                  f"({measured[DRIVE] / 1e6:.2f} MB).")
            rows = report(measured, self.minimum, pack=pack, allowance=allowance)
        failed = [f"{row[0]}: {row[1]:,} of {row[2]:,} bytes ({row[3]:.1f}%), limit enforced by {row[4]}"
                  for row in rows if row[5] == "FAIL"]
        self.assertEqual(failed, [], "A supported installed reader would refuse this release.")


if __name__ == "__main__":
    if "--report" in sys.argv:
        sys.argv.remove("--report")
        minimum = limits.minimum_release(ROOT)
        with scratch_dir(1_000_000_000) as scratch:
            repo, label, allowance = release_repo(Path(scratch))
            print(f"Measured: {label}.")
            measured = limits.measure_tree(repo)
            tree_pack = build_pack(repo, Path(scratch))
            size = tree_pack + allowance
        measured[PACK] = size
        measured[DRIVE] = None
        if allowance:
            print(f"Pack of the master export alone: {tree_pack:,} bytes ({tree_pack / 1e6:.2f} MB).")
        report(measured, minimum, pack=size, allowance=allowance)
        print("Drive bundle: not built in report mode (the full test builds it).")
        sys.exit(0)
    unittest.main()
