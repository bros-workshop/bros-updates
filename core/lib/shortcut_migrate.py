#!/usr/bin/env python3
"""Shortcut migration: the update step, going back and forward, and what `bro shortcuts` says.

Standard library only; run with `python3 -I`. The Lua module hypr/config/shortcut_migrate.lua does everything that
reads Lua (the person's overrides file, a hand-edited binds.lua); this module orchestrates it:

  upgrade   (the install hook, before base config is copied; never when adopting; never fails the install)
            snapshot -> format 1 to 2 -> carry a hand-edited binds.lua -> edition advance, as one journaled step that
            is undone on any error and recovered after an interruption.
  switch    --to old|new   (`bro use my old shortcuts`, `bro use the new shortcuts`)
  status    [--json]       (`bro what happened to my shortcuts`, the overlay's banner)
  notice-data              (the one structure the notice, the terminal and the overlay render)
  notice    [--wait S]     (sent once by the registry after the first load on a new edition)

Every person-facing string is in TEXT below, so the wording can change without touching the logic.
Design: lane scratch DESIGN-1, SPEC-B, SPEC-C; see also hypr/config/shortcuts.lua (the registry).
"""
import argparse
import contextlib
import datetime
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from quick_args import Parser  # noqa: E402

# ----------------------------------------------------------------------------------------------- wording (draft)
TEXT = {
    "notice": "The default shortcuts changed. {kept}Say 'bro keys' to see them, or 'bro use my old shortcuts' to go back.",
    "notice_kept_one": "Kept 1 custom shortcut. ",
    "notice_kept": "Kept {n} custom shortcuts. ",
    "convention": "Say 'bro keys' to see the shortcuts on this desktop.",
    "where_overlay": "Say 'bro keys' to find the Shortcuts overlay.",
    "how_back": "bro use my old shortcuts",
    "how_forward": "bro use the new shortcuts",
    "how_status": "bro what happened to my shortcuts",
    "status_map": "You are on the {name} shortcut map (edition {edition}).",
    "status_only_map": "You are on the {name} shortcut map. There is no other map to switch to yet.",
    "status_newer": "A newer map (edition {newest}) exists. Say '{forward}' to try it. You can always come back.",
    "status_moved_head": "Changes to the default shortcuts",
    "status_moved": "  {label}   {frm} → {to}",
    "status_kept": "  {label}   {key}",
    "status_disabled": "Turned off",
    "status_kept_head": "Your shortcuts still take priority",
    "status_displaced_head": "Gave way to one of yours:",
    "status_displaced": "  {label} would use {chord}. {now}",
    "status_displaced_now": "Use {now} instead.",
    "status_displaced_none": "You can choose another key in the shortcuts overlay.",
    "status_carried_head": "Carried over from your edited binds.lua:",
    "status_left_head": "Check these lines in your original file:",
    "status_left": "  line {line}: {text}  ({why})",
    "status_snapshot": "Your shortcuts as they were before are kept in {path}",
    "status_go_back": "To go back to your old shortcuts, say '{back}'.",
    "status_go_forward": "To use the new shortcuts again, say '{forward}'.",
    "status_error": "The last update could not finish moving your shortcuts: {error}. Everything was left as it was.",
    "status_broken": "Your shortcuts-overrides.lua could not be read ({error}). It was left exactly as it is.",
    "status_unknown_binds": "Your edited binds.lua was kept as it is ({why}). BrOS's new one is beside it as binds.lua.hyprbro-new.",
    "switched_old": "You are on your old shortcuts again (edition {edition}). The new map with every change you made "
                    "on it is kept at {kept}. Say '{forward}' to switch back.",
    "switched_new": "You are on the new shortcuts (edition {edition}). Your old map is kept at {kept}. "
                    "Say '{back}' to go back.",
    "switched_new_kept_changes": "You are on the new shortcuts (edition {edition}), with the changes you made "
                                 "meanwhile. The new map as you left it is kept at {kept}. Say '{back}' to go back.",
    "already_old": "You are already on your old shortcuts (edition {edition}). Say '{forward}' to use the new ones.",
    "already_new": "You are already on the newest shortcuts (edition {edition}). Say '{back}' to go back.",
    "nothing_to_switch": "This PC has had only one shortcut map, and you are on it.",
    "switch_failed": "Your shortcuts were not switched: {error}. Nothing changed.",
    "reload_failed": "Switched, but the desktop did not reload; your new keys apply at the next login or reload.",
}

MAP_NAMES = {1: "classic", 2: "Studio"}
LUA_CANDIDATES = ("lua5.4", "lua")
OVERRIDES = "config/shortcuts-overrides.lua"
BINDS = "config/binds.lua"


# ----------------------------------------------------------------------------------------------- small helpers
def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    with open(path, "rb") as f:
        return sha256_bytes(f.read())


def read_bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def utc_stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fsync_dir(path):
    with contextlib.suppress(OSError):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write_atomic(path, data, mode=None):
    """Write bytes to path through a temporary file in the same folder and a rename."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Keep private modes and never truncate a file at a predictable temporary name.
    try:
        info = path.lstat()
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(info.st_mode):
            raise MigrateError(f"leave {path} in place and check the file it points to")
        if mode is not None:
            mode &= stat.S_IMODE(info.st_mode)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".shortcut-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            if mode is not None:
                os.fchmod(f.fileno(), mode & 0o777)
            os.fsync(f.fileno())
        os.replace(name, path)
        fsync_dir(path.parent)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name)


def write_json(path, doc):
    write_atomic(path, (json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode())


def read_json(path, default=None):
    try:
        with open(path, "rb") as f:
            return json.loads(f.read())
    except (FileNotFoundError, ValueError):
        return default


def as_dict(value):
    """Lua writes an empty table as []."""
    return value if isinstance(value, dict) else {}


def as_list(value):
    return value if isinstance(value, list) else []


def say(fmt, **kw):
    return TEXT[fmt].format(back=TEXT["how_back"], forward=TEXT["how_forward"], **kw)


def home_short(path):
    home = str(Path.home())
    path = str(path)
    return "~" + path[len(home):] if home and path.startswith(home + "/") else path


class MigrateError(Exception):
    pass


def fault(point):
    """Tests only (inside the test guard): HYPRBRO_SHORTCUTS_TEST_FAULT=<point>:kill stops the process at that point
    as a power cut would (no undo runs); <point>:raise fails there (the undo runs)."""
    spec = os.environ.get("HYPRBRO_SHORTCUTS_TEST_FAULT", "")
    if not spec or not os.environ.get("HYPRBRO_TEST_SANDBOX"):
        return
    where, _, how = spec.partition(":")
    if where != point:
        return
    if how == "kill":
        os._exit(9)
    raise MigrateError(f"test fault at {point}")


def test_fence(*targets):
    """Under the test guard (HYPRBRO_NO_LIVE or HYPRBRO_TEST_SANDBOX), refuse to write into the real home, like
    core/lib/hooks.sh bro_test_fence."""
    if os.environ.get("HYPRBRO_NO_LIVE") != "1" and not os.environ.get("HYPRBRO_TEST_SANDBOX"):
        return
    import pwd
    real = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    box = os.environ.get("HYPRBRO_TEST_SANDBOX")
    box = os.path.realpath(box) if box else None
    for t in targets:
        t = os.path.realpath(str(t))
        if (t + "/").startswith(real + "/") and not (box and (t + "/").startswith(box + "/")):
            raise MigrateError(f"test fence refused writing to {t}")


# ----------------------------------------------------------------------------------------------- where things are
class Paths:
    def __init__(self, hypr=None, state=None, release_root=None):
        config_home = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        state_home = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local/state")
        self.hypr = Path(hypr or os.environ.get("HYPRBRO_HYPR") or Path(config_home) / "hypr")
        self.state = Path(state or os.environ.get("HYPRBRO_STATE") or Path(state_home) / "hyprbro")
        self.release_root = Path(release_root or os.environ.get("HYPRBRO_ROOT") or Path(__file__).resolve().parents[2])
        self.overrides = self.hypr / OVERRIDES
        self.binds = self.hypr / BINDS
        self.binds_new = self.hypr / (BINDS + ".hyprbro-new")
        self.local = self.hypr / "local"
        self.fragments = self.hypr / "hyprbro"
        self.shortcuts = self.state / "shortcuts"
        self.manifest = self.state / "manifest" / "core.tsv"
        self.profile = self.shortcuts / "profile.json"
        self.choice = self.shortcuts / "choice.json"
        self.return_map = self.shortcuts / "legacy-return.json"
        self.last_error = self.shortcuts / "last-error.json"
        # registry-written (hypr/config/shortcuts.lua writes it under XDG_STATE_HOME/hyprbro)
        self.conflicts = self.shortcuts / "conflicts.json"

    def data(self, name, prefer_release=False):
        """A shipped data file: the release's copy (the hook: the release being installed) or the installed copy."""
        shipped = self.release_root / "hypr" / "config" / name
        installed = self.hypr / "config" / name
        order = (shipped, installed) if prefer_release else (installed, shipped)
        for p in order:
            if p.is_file():
                return p
        return order[0]

    def shipped_binds(self):
        return self.release_root / "hypr" / "config" / "binds.lua"


def find_lua():
    for name in LUA_CANDIDATES:
        path = shutil.which(name)
        if path:
            return path
    raise MigrateError("lua 5.4 is not installed")


class Lua:
    """Runs hypr/config/shortcut_migrate.lua's command line."""

    def __init__(self, paths, prefer_release=False):
        self.paths = paths
        self.module = paths.data("shortcut_migrate.lua", prefer_release)
        self.classic = paths.data("shortcut-classic.json", prefer_release)
        self.lua = find_lua()

    def run(self, *args, ok=(0,)):
        r = subprocess.run([self.lua, str(self.module), *map(str, args)], capture_output=True, text=True,
                           timeout=60, env=lua_env())
        if r.returncode not in ok:
            raise MigrateError((r.stderr or r.stdout or "the shortcut converter failed").strip().splitlines()[-1])
        return r

    def dump(self, overrides, components):
        r = self.run("dump", overrides, self.classic, ",".join(sorted(components)), ok=(0, 4))
        doc = json.loads(r.stdout or "{}")
        if r.returncode == 4:
            return None, doc.get("error") or "unreadable"
        doc["actions"] = as_dict(doc.get("actions"))
        doc["chords"] = as_dict(doc.get("chords"))
        doc["history"] = as_list(doc.get("history"))
        doc["added"] = as_list(doc.get("added"))
        return doc, None

    def plan(self, out_dir, name, overrides=None, components=(), carry=None, edition=None, history=None):
        out = Path(out_dir) / name
        report = Path(out_dir) / (name + ".report.json")
        args = [f"classic={self.classic}", f"out={out}", f"report={report}",
                f"components={','.join(sorted(components))}"]
        if overrides is not None:
            args.append(f"overrides={overrides}")
        if carry is not None:
            args.append(f"carry={carry}")
        if edition is not None:
            args.append(f"edition={int(edition)}")
        if history:
            hist = Path(out_dir) / (name + ".history.json")
            hist.write_text(json.dumps(history))
            args.append(f"history={hist}")
        self.run("plan", *args)
        rep = read_json(report, {})
        return out.read_bytes(), rep

    def carry(self, theirs, baselines, start_sha, out):
        self.run("carry-binds", theirs, baselines, start_sha, out)
        return read_json(out, {})

    def carried_file(self, carry_json, original, out):
        self.run("carried-file", carry_json, original, out)
        return Path(out).read_bytes()


def lua_env():
    # the converter needs nothing from the person's session
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"}


# ----------------------------------------------------------------------------------------------- facts about a profile
def manifest_sha(paths, target):
    """The sha256 the install hook recorded for target (core/lib/hooks.sh _bro_manifest_get: the last record wins)."""
    found = None
    try:
        with open(paths.manifest, encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) == 3 and parts[2] == str(target):
                    found = parts[0]
    except FileNotFoundError:
        return None
    return found if found and found != "-" else None


def manifest_has_config(paths):
    prefix = str(paths.hypr / "config") + "/"
    try:
        with open(paths.manifest, encoding="utf-8", errors="replace") as f:
            return any(line.rstrip("\n").split("\t")[-1].startswith(prefix) for line in f)
    except FileNotFoundError:
        return False


def installed_components(paths):
    """The loader's fragment index (the registry reads the same list)."""
    comps = set()
    try:
        names = (paths.state / "fragments.list").read_text().split()
    except OSError:
        names = [p.name for p in paths.fragments.glob("*.lua")] if paths.fragments.is_dir() else []
    for name in names:
        stem = name[:-4] if name.endswith(".lua") else name
        if "-" in stem and stem.split("-", 1)[0].isdigit():
            comps.add(stem.split("-", 1)[1])
    return comps


def editions(paths, prefer_release=False):
    doc = read_json(paths.data("shortcut-editions.json", prefer_release), {}) or {}
    out = []
    for e in doc.get("editions") or []:
        if isinstance(e, dict) and isinstance(e.get("edition"), int):
            out.append(e)
    return sorted(out, key=lambda e: e["edition"])


def has_changes(e):
    return isinstance(e.get("changes"), list) and len(e["changes"]) > 0


def newest_edition(eds):
    return max([e["edition"] for e in eds if has_changes(e)] + [1])


def newest_auto_edition(eds):
    return max([e["edition"] for e in eds if has_changes(e) and e.get("auto")] + [1])


def changes_between(eds, frm, to):
    out = []
    for e in eds:
        if frm < e["edition"] <= to:
            for ch in e.get("changes") or []:
                if isinstance(ch, dict):
                    out.append(dict(ch, edition=e["edition"]))
    return out


def map_name(eds, edition):
    for e in eds:
        if e["edition"] == edition and e.get("name"):
            return "classic" if edition == 1 else str(e["name"])
    return MAP_NAMES.get(edition, f"edition {edition}")


def snapshots(paths):
    """Finished snapshots, oldest first: (path, manifest)."""
    out = []
    if not paths.shortcuts.is_dir():
        return out
    for d in sorted(paths.shortcuts.iterdir()):
        if not d.is_symlink() and d.is_dir() and d.name.startswith("before-edition-") and not d.name.endswith(".partial"):
            man = read_json(d / "manifest.json")
            journal = read_json(d / "journal.json", {})
            if isinstance(man, dict) and journal.get("state") == "done":
                out.append((d, man))
    out.sort(key=lambda x: (x[1].get("stamp") or "", x[0].name))
    return out


def advance_snapshot(paths):
    """The newest snapshot that recorded an edition advance."""
    for d, man in reversed(snapshots(paths)):
        if (man.get("edition_to") or 0) > (man.get("edition_from") or 0):
            return d, man
    return None, None


@contextlib.contextmanager
def state_lock(paths):
    paths.shortcuts.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(paths.shortcuts / ".lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


# ----------------------------------------------------------------------------------------------- the journal
class Journal:
    """What an upgrade changed, written before each change, so an error or an interruption can be undone exactly.

    steps: {"do": "replace", "path", "sha"}     restore old bytes only while the replacement is intact
           {"do": "create",  "path", "sha"}     a new file; removed on undo only while it still has that content
           {"do": "move",    "path"}            the person's file moved into the snapshot; moved back on undo
    """

    def __init__(self, snap):
        self.path = Path(snap) / "journal.json"
        self.doc = read_json(self.path) or {"state": "applying", "steps": []}

    def save(self):
        write_json(self.path, self.doc)

    def add(self, **step):
        self.doc["steps"].append(step)
        self.save()

    def finish(self, state, error=None):
        self.doc["state"] = state
        if error:
            self.doc["error"] = error
        self.doc["finished"] = utc_now()
        self.save()

    def undo(self, paths):
        problems = []
        snap = self.path.parent
        for step in reversed(self.doc.get("steps", [])):
            path = Path(step["path"])
            try:
                action = step["do"]
                if path.is_symlink():
                    raise MigrateError("the file is now a link")
                if action == "replace" and path == paths.overrides:
                    before = read_bytes(snap / "shortcuts-overrides.lua")
                    current = read_bytes(path)
                    if before is None:
                        raise MigrateError("missing original")
                    if current != before:
                        # A later edit belongs to the user even if rollback was interrupted.
                        if current is None or sha256_bytes(current) != step["sha"]:
                            raise MigrateError("the file changed since this update")
                        write_atomic(path, before, 0o644)
                elif action == "create" and (path == paths.overrides or (
                        path.parent == paths.local and path.name.startswith("carried-from-binds")
                        and path.suffix == ".lua")):
                    data = read_bytes(path)
                    if data is not None and sha256_bytes(data) == step["sha"]:
                        path.unlink()
                        fsync_dir(path.parent)
                elif action == "move" and path in (paths.binds, paths.binds_new):
                    to = snap / "moved" / path.name
                    if to.is_symlink() or to.parent.is_symlink():
                        raise MigrateError("the backup location changed")
                    if to.exists() and not path.exists():
                        move_file(to, path)
                else:
                    raise MigrateError("unrecognized shortcut recovery step")
            except (MigrateError, OSError, KeyError) as e:
                problems.append(f"{path}: {e}")
        return problems


def move_file(src, dst):
    """Move a person's file into the snapshot without ever leaving it in neither place."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(src, dst)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        data = read_bytes(src)
        write_atomic(dst, data, os.stat(src).st_mode & 0o7777)
        if read_bytes(dst) != data:
            raise MigrateError(f"could not copy {src} into the snapshot")
        os.unlink(src)
    fsync_dir(src.parent)
    fsync_dir(dst.parent)


def move_binds(paths, snap, journal):
    """Move each original once. An interrupted attempt may already have moved one or both."""
    for path in (paths.binds, paths.binds_new):
        backup = snap / "moved" / path.name
        if path.is_symlink() or backup.is_symlink() or backup.parent.is_symlink():
            raise MigrateError("your shortcut backup location changed during the update")
        original = read_bytes(snap / "config" / path.name)
        if backup.exists():
            if original is not None and read_bytes(backup) == original and (
                    not path.exists() or (path == paths.binds and path.is_file()
                                          and read_bytes(path) == read_bytes(paths.shipped_binds()))):
                continue
            raise MigrateError("your shortcut backup changed during the update")
        if read_bytes(path) != original:
            raise MigrateError("your binds.lua changed during the update")
        if original is not None:
            journal.add(do="move", path=str(path))
            move_file(path, backup)


def finish_edited_map(paths, snap, journal):
    """An edit to an already converted map belongs to its owner. Keep it and its way back."""
    step = next((x for x in journal.doc["steps"] if x.get("path") == str(paths.overrides)
                 and x.get("do") in ("create", "replace")), None)
    if not step or paths.overrides.is_symlink():
        return False
    current = read_bytes(paths.overrides)
    if (current is None or sha256_bytes(current) == step["sha"]
            or current == read_bytes(snap / "shortcuts-overrides.lua")):
        return False
    manifest = read_json(snap / "manifest.json")
    # Only a readable map of the intended edition can complete the interrupted change.
    lua = Lua(paths, prefer_release=True)
    doc, err = lua.dump(paths.overrides, set(manifest["components"]))
    if not doc or doc.get("edition") != manifest["edition_to"]:
        raise MigrateError("your file changed since the interruption. Check " + home_short(paths.overrides)
                           + " against the copy in " + home_short(snap))
    report = read_json(snap / "carry-report.json") or {}
    if report.get("moved_aside"):
        move_binds(paths, snap, journal)
    journal.doc["later_edit"] = True
    journal.finish("done")
    return True


def recover(paths):
    """Undo an upgrade that was interrupted (power cut, killed hook) so the next one starts from the person's files."""
    notes = []
    if not paths.shortcuts.is_dir():
        return notes
    for d in sorted(paths.shortcuts.iterdir()):
        if d.is_symlink() or not d.is_dir() or not d.name.startswith("before-edition-"):
            continue
        if d.name.endswith(".partial"):
            # interrupted while copying: nothing of the person's had changed yet
            continue
        j = Journal(d)
        if (d / "journal.json").exists() and j.doc.get("state") == "applying":
            if finish_edited_map(paths, d, j):
                notes.append("kept the changes you made after the interrupted update")
                continue
            problems = j.undo(paths)
            if problems:
                raise MigrateError("; ".join(problems))
            j.finish("recovered")
            notes.append(f"undid an interrupted update of your shortcuts ({d.name})")
    return notes


# ----------------------------------------------------------------------------------------------- upgrade
class Plan:
    def __init__(self):
        self.reasons = []
        self.fresh = False
        self.format_from = None
        self.edition_from = 1
        self.edition_to = 1
        self.advance = False
        self.reset_personal = False
        self.binds_edited = False
        self.binds_untracked = False
        self.binds_start_sha = None
        self.binds_sha = None
        self.carryable = False
        self.stale_new = False
        self.create_overrides = False

    def hold_edition(self):
        """The active personal binds.lua still uses its old map. Never announce a move that did not happen."""
        if self.advance:
            self.reasons.remove(f"edition {self.edition_from} -> {self.edition_to}")
            self.advance = False
            self.edition_to = self.edition_from


def profile_edition(paths, dumped):
    if dumped and isinstance(dumped.get("edition"), int):
        return dumped["edition"]
    prof = read_json(paths.profile, {}) or {}
    return prof.get("edition") if isinstance(prof.get("edition"), int) else 1


def installer_keyboard(path):
    # erase/apply.py writes this before the first core install. Any edits
    # (including a bind in the same file) still need a snapshot and Undo.
    if path.name != "keyboard.lua" or path.is_symlink():
        return False
    with path.open("rb") as stream:
        return re.fullmatch(
            rb'hl\.config\(\{input = \{kb_layout = "[a-zA-Z0-9_,+-]+", kb_variant = "[a-zA-Z0-9_,+-]*"\}\}\)\n',
            stream.read(512),
        ) is not None


def detect(paths, lua, components, eds):
    """What an upgrade has to do for this profile. Reads only."""
    p = Plan()
    if paths.binds.is_symlink() or paths.overrides.is_symlink() or paths.binds_new.is_symlink():
        raise MigrateError("your shortcut file is a link. Review the linked file before moving your keys")
    for path in (paths.binds, paths.overrides, paths.binds_new):
        if path.exists() and not path.is_file():
            raise MigrateError(f"{path.name} is not a regular file")
    newest = newest_edition(eds)
    has_overrides = paths.overrides.exists()
    has_binds = paths.binds.exists()
    start_sha = manifest_sha(paths, paths.binds)
    # A custom local overlay can outlive a reinstall of the managed config.
    # Its old additions need the same snapshot and Undo as ordinary profiles.
    if (not has_overrides and not has_binds and not start_sha and not manifest_has_config(paths)
            and not any(f.is_file() and not installer_keyboard(f) for f in paths.local.glob("*.lua"))):
        p.fresh = True
        p.edition_from = p.edition_to = newest
        p.reasons.append("new profile")
        return p
    dumped = None
    if has_overrides:
        dumped, err = lua.dump(paths.overrides, components)
        if dumped is None:
            raise MigrateError(TEXT["status_broken"].format(error=err))
        p.format_from = dumped.get("format")
    else:
        p.format_from = 0
    p.edition_from = profile_edition(paths, dumped)
    p.edition_to = p.edition_from
    if p.format_from == 1:
        p.reasons.append("format 1 -> 2")
    if p.format_from == 0:
        p.create_overrides = True
        p.reasons.append("no overrides file yet")
    target = newest_auto_edition(eds)
    choice = read_json(paths.choice, {}) or {}
    pinned = choice.get("chose") == "old" and choice.get("edition") == p.edition_from
    if target > p.edition_from and not pinned:
        p.advance, p.edition_to = True, target
        p.reasons.append(f"edition {p.edition_from} -> {target}")
        # A one-time exception for the Studio release. A later edition
        # must never set old edits aside again, even after an explicit Undo.
        p.reset_personal = (target == 2 and any(e["edition"] == 2 and e.get("reset_personal") is True for e in eds)
                            and not any(m.get("reset_personal") for _, m in snapshots(paths)))
    # a hand-edited binds.lua (Spec C)
    shipped = paths.shipped_binds()
    if has_binds and shipped.is_file():
        cur = sha256_file(paths.binds)
        p.binds_sha = cur
        if cur != sha256_file(shipped) and cur != start_sha:
            prof = read_json(paths.profile, {}) or {}
            if start_sha:
                p.binds_edited, p.binds_start_sha = True, start_sha
            else:
                p.binds_untracked = True
            known = baseline_known(paths, start_sha)
            p.carryable = p.binds_edited and known
            if not p.reset_personal and (not p.carryable or prof.get("left_binds_sha") == cur):
                p.hold_edition()
            if p.reset_personal or prof.get("left_binds_sha") != cur:
                p.reasons.append("edited binds.lua" if start_sha else "untracked binds.lua")
            else:
                p.binds_edited = p.binds_untracked = False  # already reported for exactly this file
    p.stale_new = paths.binds_new.exists() and p.carryable
    return p


def baseline_known(paths, sha):
    if not sha:
        return False
    doc = read_json(paths.data("shortcut-baselines.json", True), {}) or {}
    return any(b.get("sha256") == sha for b in doc.get("baselines") or [])


def release_version(root):
    with contextlib.suppress(OSError):
        return (Path(root) / "VERSION").read_text().split()[0]
    return None


def take_snapshot(paths, plan, components):
    stamp = utc_stamp()
    final = paths.shortcuts / f"before-edition-{plan.edition_to}-{stamp}"
    n = 1
    while final.exists() or final.with_name(final.name + ".partial").exists():
        n += 1
        final = paths.shortcuts / f"before-edition-{plan.edition_to}-{stamp}-{n}"
    partial = final.with_name(final.name + ".partial")
    partial.mkdir(mode=0o700, parents=True)
    files = {}

    def keep(src, rel):
        data = read_bytes(src)
        if data is None:
            return
        dst = partial / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        with open(dst, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        shutil.copymode(src, dst)
        if read_bytes(dst) != data:
            raise MigrateError(f"the snapshot copy of {src} does not match")
        files[rel] = sha256_bytes(data)

    if paths.overrides.exists():
        keep(paths.overrides, "shortcuts-overrides.lua")
    if paths.local.is_dir():
        for f in sorted(paths.local.glob("*.lua")):
            if f.is_file():
                keep(f, f"local/{f.name}")
    if plan.reset_personal or plan.binds_edited or plan.binds_untracked:
        keep(paths.binds, "config/binds.lua")
    if paths.binds_new.exists():
        keep(paths.binds_new, "config/binds.lua.hyprbro-new")
    if paths.fragments.is_dir():
        for f in sorted(paths.fragments.glob("*.lua")):
            with contextlib.suppress(OSError):
                if f.is_file() and b"hl.bind" in f.read_bytes():
                    keep(f, f"hyprbro/{f.name}")
    prof = read_json(paths.profile, {}) or {}
    manifest = {
        "stamp": stamp, "at": utc_now(),
        "release_from": prof.get("release"), "release_to": release_version(paths.release_root),
        "edition_from": plan.edition_from, "edition_to": plan.edition_to, "format_from": plan.format_from,
        "reset_personal": plan.reset_personal,
        "reason": plan.reasons, "files": files, "components": sorted(components),
        "binds_start_sha256": plan.binds_start_sha, "binds_sha256": plan.binds_sha,
    }
    write_json(partial / "manifest.json", manifest)
    write_json(partial / "journal.json", {"state": "applying", "steps": [], "started": utc_now()})
    fsync_dir(partial)
    os.rename(partial, final)
    fsync_dir(paths.shortcuts)
    return final, manifest


def carried_target(paths, data):
    """local/carried-from-binds.lua, or -2, -3 ... ; an existing file with exactly this content is reused."""
    for n in range(1, 100):
        p = paths.local / ("carried-from-binds.lua" if n == 1 else f"carried-from-binds-{n}.lua")
        have = read_bytes(p)
        if have is None:
            return p, True
        if have == data:
            return p, False
    raise MigrateError("too many carried-from-binds files in local/")


def apply(paths, plan, lua, components, eds):
    snap, manifest = take_snapshot(paths, plan, components)
    journal = Journal(snap)
    kept = str(snap) + "/"
    work = Path(tempfile.mkdtemp(prefix="shortcut-migrate-"))
    report = None
    try:
        # 1. understand a hand-edited binds.lua
        carry_json = None
        carry = None
        if plan.binds_edited and plan.carryable:
            carry_json = work / "carry.json"
            carry = lua.carry(snap / "config/binds.lua", paths.data("shortcut-baselines.json", True),
                              plan.binds_start_sha, carry_json)
            if carry.get("error"):
                carry_json = None  # No automatic conversion. The reset keeps the entire original in the snapshot.
                if plan.advance and not plan.reset_personal:
                    plan.hold_edition()
                    manifest.update(edition_to=plan.edition_to, reason=plan.reasons)
                    write_json(snap / "manifest.json", manifest)
        elif plan.binds_edited or plan.binds_untracked:
            why = ("BrOS does not know which version of binds.lua it started from" if plan.binds_edited
                   else "BrOS has no record of installing it")
            carry = {"error": why, "left": [{"line": 0, "text": "(the whole file)", "why": why}],
                     "changed": [], "removed": [], "carried": [], "replaced": [], "unchanged": 0}

        # 2. the file as it is on the old edition (format 2, carried changes merged): what `switch old` puts back
        history = []
        if plan.format_from == 1:
            history.append({"at": utc_now(), "did": "format 1 -> 2", "kept": kept})
        if carry_json is not None:
            history.append({"at": utc_now(), "did": "carried binds.lua", "kept": kept})
        current = read_bytes(snap / "shortcuts-overrides.lua")
        plan_rep = {}
        if plan.format_from in (0, 1) or carry_json is not None or plan.advance:
            old_text, plan_rep = lua.plan(work, "old.lua", overrides=snap / "shortcuts-overrides.lua" if current is not None else None,
                                          components=components, carry=carry_json, edition=plan.edition_from,
                                          history=history)
        else:
            old_text = current  # nothing to convert, carry or advance: the person's file stays byte for byte
            (work / "old.lua").write_bytes(old_text)
        write_atomic(snap / f"converted-edition-{plan.edition_from}.lua", old_text)
        new_text = old_text
        if plan.advance:
            # Keep the converted version for Undo. Nothing from it (including
            # additions, aliases and disabled defaults) populates the clean map.
            new_text, _ = lua.plan(work, "new.lua", overrides=None if plan.reset_personal else work / "old.lua", components=components,
                                   edition=plan.edition_to,
                                   history=[{"at": utc_now(), "did": f"edition {plan.edition_from} -> {plan.edition_to}",
                                             "kept": kept, "reset_personal": plan.reset_personal}])
            if plan.reset_personal:
                write_atomic(snap / "baseline.lua", new_text)

        # 3. the changes, each journaled first
        carried_file = None
        if carry_json is not None and carry.get("carried"):
            text = lua.carried_file(carry_json, home_short(snap / "config/binds.lua"), work / "carried.lua")
            target, create = carried_target(paths, text)
            carried_file = str(target)
            if create:
                if plan.reset_personal:
                    # This generated local file belongs to the old map too.
                    write_atomic(snap / "local" / target.name, text)
                journal.add(do="create", path=str(target), sha=sha256_bytes(text))
                write_atomic(target, text, 0o644)
            fault("after-carried")
        # Record the plan before replacing the overrides. Only a finished journal makes it visible.
        if carry is not None:
            report = {
                "original": str(snap / "config/binds.lua"), "carried_file": carried_file,
                "baseline": carry.get("baseline"), "error": carry.get("error"),
                "unchanged": carry.get("unchanged", 0),
                "changed": as_list(carry.get("changed")), "removed": as_list(carry.get("removed")),
                "replaced": as_list(carry.get("replaced")), "carried": as_list(carry.get("carried")),
                "left": as_list(carry.get("left")),
                "merged": as_list(plan_rep.get("merged")), "kept_yours": as_list(plan_rep.get("kept_yours")),
                "moved_aside": carry_json is not None or plan.reset_personal,
            }
            write_json(snap / "carry-report.json", report)
        if plan.advance and changes_between(eds, plan.edition_from, plan.edition_to):
            write_json(snap / "pending-notice.json", {
                "edition": plan.edition_to, "edition_from": plan.edition_from, "snapshot": kept,
                "changes": changes_between(eds, plan.edition_from, plan.edition_to), "sent_at": None})
        if plan_rep.get("notes"):
            write_json(snap / "conversion-notes.json", as_list(plan_rep.get("notes")))

        if read_bytes(paths.overrides) != current:
            raise MigrateError("your shortcuts changed during the update")
        if current != new_text:
            if current is None:
                journal.add(do="create", path=str(paths.overrides), sha=sha256_bytes(new_text))
            else:
                journal.add(do="replace", path=str(paths.overrides), sha=sha256_bytes(new_text))
            write_atomic(paths.overrides, new_text, 0o644)
        fault("after-overrides")
        if carry_json is not None or (plan.reset_personal and carry is not None):
            move_binds(paths, snap, journal)
            fault("after-move")

        journal.finish("done")
    except BaseException as e:
        problems = journal.undo(paths)
        if problems:
            raise MigrateError("; ".join(problems)) from e
        journal.finish("rolled-back", str(e))
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)
    prof = read_json(paths.profile, {}) or {}
    prof.update({"edition": plan.edition_to, "release": release_version(paths.release_root),
                 "last_snapshot": kept, "updated": utc_now()})
    if plan.reset_personal:
        prof["baseline_snapshot"] = kept
    if report is not None and not report["moved_aside"]:
        prof["left_binds_sha"] = plan.binds_sha
    write_json(paths.profile, prof)
    return snap


def write_fresh(paths, lua, components, edition):
    work = Path(tempfile.mkdtemp(prefix="shortcut-migrate-"))
    try:
        text, _ = lua.plan(work, "fresh.lua", components=components, edition=edition)
        write_atomic(paths.overrides, text, 0o644)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    prof = read_json(paths.profile, {}) or {}
    prof.update({"edition": edition, "release": release_version(paths.release_root), "updated": utc_now(),
                 "fresh_sha256": sha256_bytes(text)})
    write_json(paths.profile, prof)


def cmd_upgrade(a):
    paths = Paths(a.hypr, a.state, a.release_root)
    components = {c for c in (a.components or "").replace(" ", ",").split(",") if c}
    try:
        test_fence(paths.hypr, paths.state)
        with state_lock(paths):
            for note in recover(paths):
                print(f"  shortcuts: {note}")
            lua = Lua(paths, prefer_release=True)
            resume_after_legacy(paths, lua)
            eds = editions(paths, prefer_release=True)
            plan = detect(paths, lua, components, eds)
            if plan.fresh:
                write_fresh(paths, lua, components, plan.edition_to)
            elif plan.reasons:
                snap = apply(paths, plan, lua, components, eds)
                print(f"  shortcuts: kept your shortcuts as they were in {home_short(snap)}")
            with contextlib.suppress(FileNotFoundError):
                paths.last_error.unlink()
    except Exception as e:  # never fail the install: everything is as it was, and `bro shortcuts` says why
        with contextlib.suppress(Exception):
            paths.shortcuts.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_json(paths.last_error, {"at": utc_now(), "error": str(e)})
        print(f"  shortcuts: left your shortcuts as they were ({e})", file=sys.stderr)
        if a.report_deferred:
            return 2  # keep the existing map even if writing last-error.json failed
    return 0


# ----------------------------------------------------------------------------------------------- switch
def reload_live():
    if os.environ.get("HYPRBRO_NO_LIVE") or not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return True
    try:
        return subprocess.run(["hyprctl", "reload", "config-only"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def resume_after_legacy(paths, lua):
    """Only reverse our own rollback. An edited legacy file goes through normal conversion."""
    marker = paths.return_map
    if marker.is_symlink() or paths.overrides.is_symlink():
        raise MigrateError("your shortcut file is a link")
    if not marker.exists():
        return
    if not marker.is_file() or (paths.overrides.exists() and not paths.overrides.is_file()):
        raise MigrateError("your shortcut file is not a regular file")
    saved = read_json(marker)
    snap, man = advance_snapshot(paths)
    if (not snap or not isinstance(saved, dict) or saved.get("snapshot") != snap.name
            or set(saved) != {"snapshot", "file", "sha256", "legacy"}):
        raise MigrateError("your saved shortcut map does not match this update")
    current = read_bytes(paths.overrides)
    if (sha256_bytes(current) if current is not None else None) == saved["legacy"]:
        name = saved.get("file")
        if not isinstance(name, str) or not re.fullmatch(
                r"(?:while-old|after-edition-[0-9]+)-[0-9]{8}T[0-9]{6}[.][0-9]{6}Z[.]lua", name):
            raise MigrateError("your saved shortcut file has changed")
        kept = snap / name
        if kept.is_symlink() or not kept.is_file() or sha256_file(kept) != saved["sha256"]:
            raise MigrateError("your saved shortcut file has changed")
        doc, err = lua.dump(kept, man["components"])
        modern = kept.read_bytes()
        if err or doc.get("format") != 2 or sha256_bytes(modern) != saved["sha256"]:
            raise MigrateError("the saved shortcut map cannot be read")
        if read_bytes(paths.overrides) != current:
            raise MigrateError("your shortcuts changed during the update")
        write_atomic(paths.overrides, modern, 0o600)
    marker.unlink()
    fsync_dir(marker.parent)


def restore_legacy(paths):
    """A pre-editions release reads binds, not the actions in either converted map."""
    if not paths.shortcuts.is_dir():
        return
    with state_lock(paths):
        snap, man = advance_snapshot(paths)
        if not snap or man.get("format_from") not in (0, 1) or not paths.overrides.exists():
            return
        if paths.overrides.is_symlink():
            raise MigrateError("your shortcut file is a link")
        current = paths.overrides.read_bytes()
        doc, err = Lua(paths, prefer_release=True).dump(paths.overrides, man["components"])
        if err:
            raise MigrateError(err)
        if doc["format"] != 2:
            return
        before = snap / "shortcuts-overrides.lua"
        if before.is_symlink() or (before.exists() and not before.is_file()):
            raise MigrateError("your saved shortcut file has changed")
        original = read_bytes(before)
        if ((man["format_from"] == 0 and original is not None)
                or (man["format_from"] == 1 and (original is None
                    or sha256_bytes(original) != man["files"].get("shortcuts-overrides.lua")))):
            raise MigrateError("your saved shortcut file has changed")
        edition = doc["edition"]
        name = "while-old" if edition == man["edition_from"] else f"after-edition-{edition}"
        kept = snap / f"{name}-{utc_stamp()}.lua"
        write_atomic(kept, current)
        # Persist the exact return path before exposing the old format. If we stop
        # before the replace, the active modern map already wins on the next run.
        write_json(paths.return_map, {"snapshot": snap.name, "file": kept.name,
                   "sha256": sha256_bytes(current),
                   "legacy": sha256_bytes(original) if original is not None else None})
        if read_bytes(paths.overrides) != current:
            raise MigrateError("your shortcuts changed during the update")
        if original is None:
            paths.overrides.unlink()
            fsync_dir(paths.overrides.parent)
        else:
            write_atomic(paths.overrides, original, 0o600)


def cmd_switch(a):
    paths = Paths(a.hypr, a.state, a.release_root)
    try:
        test_fence(paths.hypr, paths.state)
        with state_lock(paths):
            msg = switch(paths, a.to)
    except (MigrateError, OSError, subprocess.SubprocessError, ValueError) as e:
        print(say("switch_failed", error=e))
        return 1
    print(msg)
    return 0


def switch(paths, to):
    snap, man = advance_snapshot(paths)
    if snap is None:
        return TEXT["nothing_to_switch"]
    lua = Lua(paths)
    components = set(man.get("components") or []) or installed_components(paths)
    frm, new = man["edition_from"], man["edition_to"]
    converted = snap / f"converted-edition-{frm}.lua"
    if man.get("reset_personal"):
        previous = sorted(snap.glob("while-old-*.lua"))
        if previous:
            converted = previous[-1]
    old_bytes = read_bytes(converted)
    if old_bytes is None:
        raise MigrateError(f"the saved old map is missing from {home_short(snap)}")
    current = read_bytes(paths.overrides)
    def checked_edition(file):
        if file.is_symlink() or not file.is_file():
            raise MigrateError(f"check the saved map at {home_short(file)}")
        doc, err = lua.dump(file, components)
        if doc is None:
            raise MigrateError(TEXT["status_broken"].format(error=err))
        return doc.get("edition")

    edition_now = checked_edition(paths.overrides) if current is not None else None
    stamp = utc_stamp()
    if to == "old":
        if current == old_bytes or edition_now == frm:
            return say("already_old", edition=frm)
        if checked_edition(converted) != frm:
            raise MigrateError("the saved file is for a different shortcut map")
        kept = snap / f"after-edition-{new}-{stamp}.lua"
        if current is not None:
            write_atomic(kept, current)
        write_atomic(paths.overrides, old_bytes, 0o644)
        write_json(paths.choice, {"chose": "old", "edition": frm, "snapshot": str(snap) + "/", "at": utc_now()})
        msg = say("switched_old", edition=frm, kept=home_short(kept))
    else:
        if edition_now is not None and edition_now >= new:
            return say("already_new", edition=new)
        afters = sorted(snap.glob(f"after-edition-{new}-*.lua"))
        if man.get("reset_personal"):
            # Each side of the reset is independent. Changes made after Undo
            # stay with the old map and edits to the new one survive round trips.
            newer = afters[-1] if afters else snap / "baseline.lua"
            if checked_edition(newer) != new:
                raise MigrateError("the saved file is for a different shortcut map")
            if current is not None and current != old_bytes:
                write_atomic(snap / f"while-old-{stamp}.lua", current)
            write_atomic(paths.overrides, newer.read_bytes(), 0o644)
            msg = say("switched_new", edition=new, kept=home_short(converted))
        elif afters and current == old_bytes:
            if checked_edition(afters[-1]) != new:
                raise MigrateError("the saved file is for a different shortcut map")
            write_atomic(paths.overrides, afters[-1].read_bytes(), 0o644)
            msg = say("switched_new", edition=new, kept=home_short(converted))
        else:
            # changes were made on the old map since: keep them, and move the map forward
            work = Path(tempfile.mkdtemp(prefix="shortcut-migrate-"))
            try:
                if current is not None:
                    write_atomic(snap / f"while-old-{stamp}.lua", current)
                text, _ = lua.plan(work, "new.lua", overrides=paths.overrides if current is not None else None,
                                   components=components, edition=new,
                                   history=[{"at": utc_now(), "did": f"edition {frm} -> {new}", "kept": str(snap) + "/",
                                             "by": "you"}])
            finally:
                shutil.rmtree(work, ignore_errors=True)
            write_atomic(paths.overrides, text, 0o644)
            msg = say("switched_new_kept_changes", edition=new,
                      kept=home_short(afters[-1] if afters else converted))
        write_json(paths.choice, {"chose": "new", "edition": new, "snapshot": str(snap) + "/", "at": utc_now()})
    if not reload_live():
        msg += " " + TEXT["reload_failed"]
    return msg


# ----------------------------------------------------------------------------------------------- what happened
def slot_label(change):
    if change.get("label") and change["label"] != change.get("slot"):
        return str(change["label"])
    action = str(change.get("slot", "")).split("#")[0]
    names = {"window.close": "Close window", "session.lock": "Lock screen", "studio.open": "Studio",
             "shortcuts.overlay": "Shortcuts", "apps.editor": "Editor", "apps.wordcraft": "WordCraft", "capture.color_picker": "Color picker",
             "search.web": "Search", "hardware.open": "Hardware"}
    return names.get(action) or action.removeprefix("apps.").replace(".", " ").replace("_", " ").strip().capitalize()


def notice_data(paths):
    eds = editions(paths)
    components = installed_components(paths)
    dumped, err = (None, None)
    if paths.overrides.exists():
        with contextlib.suppress(MigrateError):
            dumped, err = Lua(paths).dump(paths.overrides, components)
    edition = profile_edition(paths, dumped)
    snap, man = advance_snapshot(paths)
    actions = (dumped or {}).get("actions") or {}
    reset = bool(snap and man.get("reset_personal") and edition >= man["edition_to"])
    moved, kept_yours = [], []
    if snap is not None and edition >= man["edition_to"]:
        for ch in changes_between(eds, man["edition_from"], man["edition_to"]):
            override = as_dict(actions.get(ch.get("slot")))
            key = override.get("keys")
            disabled = bool(override.get("disabled"))
            yours = disabled or (isinstance(key, str) and bool(key.strip()))
            item = {"label": slot_label(ch), "slot": ch.get("slot"), "from": ch.get("from"), "to": ch.get("to"),
                    "family": ch.get("family"), "yours": yours}
            moved.append(item)
            if yours:
                kept_yours.append({**item, "disabled": disabled, "key": None if disabled else key})
    conflicts = read_json(paths.conflicts, {}) or {}
    labels = {ch["slot"]: slot_label(ch) for ch in changes_between(eds, 0, edition) if ch.get("slot")}
    displaced = []
    # A map switch may have completed before the compositor re-read the file.
    if conflicts.get("edition") != edition:
        conflicts = {}
    for c in as_list(conflicts.get("conflicts")):
        d = as_dict(c.get("displaced"))
        displaced.append({"label": labels.get(d.get("slot")) or slot_label(d), "slot": d.get("slot"), "chord": c.get("chord"),
                          "now": d.get("now"), "yours": as_dict(c.get("yours"))})
    carried, left, carry_snapshot = [], [], None
    for d, _ in reversed(snapshots(paths)):
        rep = read_json(d / "carry-report.json")
        if isinstance(rep, dict):
            carry_snapshot = str(d) + "/"
            for c in as_list(rep.get("left")):
                left.append({"line": c.get("line"), "text": c.get("text"), "why": c.get("why"),
                             "original": rep.get("original")})
            if reset and d == snap:
                break  # Converted edits belong only to the old map. Keep unconverted lines visible.
            for c in as_list(rep.get("changed")):
                carried.append({"kind": "moved", "slot": c.get("slot"), "from": c.get("from"), "to": c.get("to"),
                                "line": c.get("line")})
            for c in as_list(rep.get("removed")):
                carried.append({"kind": "off", "slot": c.get("slot"), "chord": c.get("chord")})
            for c in as_list(rep.get("carried")):
                carried.append({"kind": "line", "line": c.get("line"), "text": c.get("text"),
                                "file": rep.get("carried_file")})
            for c in as_list(rep.get("kept_yours")):
                carried.append({"kind": "yours_won", "slot": c.get("slot"), "from_binds": c.get("from_binds")})
            break
        if reset and d == snap:
            break
    for item in carried:
        if item.get("slot"):
            item["label"] = labels.get(item["slot"]) or slot_label(item)
    return {
        "edition": edition, "map": map_name(eds, edition), "newest": newest_edition(eds),
        "moved": moved, "kept_yours": kept_yours, "displaced": displaced, "carried": carried,
        "left_for_you": left, "snapshot": (str(snap) + "/") if snap else carry_snapshot,
        "reset_personal": reset, "separate_maps": bool(snap and man.get("reset_personal")),
        "convention": TEXT["convention"], "where_overlay": TEXT["where_overlay"],
        "how_back": TEXT["how_back"] if snap is not None and edition >= man["edition_to"] else None,
        "how_forward": TEXT["how_forward"] if snap is not None and edition < man["edition_to"] else None,
        "error": (read_json(paths.last_error, {}) or {}).get("error"),
        "overrides_error": err,
    }


def status_text(data):
    out = []
    if data["newest"] <= 1 and not data["moved"]:
        out.append(TEXT["status_only_map"].format(name=data["map"]))
    else:
        out.append(TEXT["status_map"].format(name=data["map"], edition=data["edition"]))
    if data.get("error"):
        out.append(TEXT["status_error"].format(error=data["error"]))
    if data.get("overrides_error"):
        out.append(TEXT["status_broken"].format(error=data["overrides_error"]))
    if data.get("reset_personal"):
        out.append("This update started everyone on the same shortcuts. Your previous keys and additions are saved.")
        out.append("Alt + a letter launches an app. Super opens BrOS controls. Edit shortcuts with Super + ?.")
    if data["moved"]:
        out.append(TEXT["status_moved_head"])
        for m in data["moved"]:
            out.append(TEXT["status_moved"].format(label=m["label"], frm=m["from"] or "no key", to=m["to"] or "no key"))
    if data["kept_yours"]:
        out.append(TEXT["status_kept_head"])
        for item in data["kept_yours"]:
            key = TEXT["status_disabled"] if item["disabled"] else item["key"]
            out.append(TEXT["status_kept"].format(label=item["label"], key=key))
    if data["displaced"]:
        out.append(TEXT["status_displaced_head"])
        for d in data["displaced"]:
            now = TEXT["status_displaced_now"].format(now=d["now"]) if d.get("now") else TEXT["status_displaced_none"]
            out.append(TEXT["status_displaced"].format(label=d["label"], chord=d["chord"], now=now))
    if data["carried"]:
        out.append(TEXT["status_carried_head"])
        for c in data["carried"]:
            if c["kind"] == "moved":
                out.append(f"  {c['label']}: {c['from']} -> {c['to']} (binds.lua line {c.get('line')})")
            elif c["kind"] == "off":
                out.append(f"  {c['label']}: off (you had deleted its {c['chord']} line)")
            elif c["kind"] == "line":
                out.append(f"  line {c['line']}: {c['text'].splitlines()[0]}  -> {home_short(c['file'])}")
            else:
                out.append(f"  {c['label']}: your saved key wins over binds.lua ({c['from_binds']})")
    if data["left_for_you"]:
        out.append(TEXT["status_left_head"])
        for x in data["left_for_you"]:
            out.append(TEXT["status_left"].format(line=x["line"], text=(x["text"] or "").splitlines()[0] if x["text"] else "",
                                                  why=x["why"]))
        orig = data["left_for_you"][0].get("original")
        if orig:
            out.append("  " + home_short(orig))
    if data["snapshot"]:
        out.append(TEXT["status_snapshot"].format(path=home_short(data["snapshot"])))
    if data.get("how_back"):
        out.append(say("status_go_back"))
    if data.get("how_forward"):
        out.append(say("status_go_forward"))
    return "\n".join(out)


def cmd_status(a):
    paths = Paths(a.hypr, a.state, a.release_root)
    data = notice_data(paths)
    if a.json:
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        print(status_text(data))
    return 0


def cmd_notice_data(a):
    print(json.dumps(notice_data(Paths(a.hypr, a.state, a.release_root)), indent=2, sort_keys=True))
    return 0


def notice_text(data):
    if data.get("reset_personal"):
        # The receiver accepts plain summaries up to 160 characters. It uses
        # the first sentence as the title. Full app keys are in the overlay.
        return ("Your shortcuts moved. Super+S Studio · Super+T Toggles · Super+Shift+H Hardware. "
                "Alt opens apps. Edit with Super+? or say “bro use my old shortcuts”.")
    count = len(data["kept_yours"])
    kept = TEXT["notice_kept_one"] if count == 1 else TEXT["notice_kept"].format(n=count) if count else ""
    return TEXT["notice"].format(kept=kept)


def cmd_notice(a):
    """Send the one "Your shortcuts moved" notice, if one is pending; mark it sent."""
    paths = Paths(a.hypr, a.state, a.release_root)
    test_fence(paths.state)
    with state_lock(paths):
        snap, man = advance_snapshot(paths)
        if snap is None:
            return 0
        pending_path = snap / "pending-notice.json"
        pending = read_json(pending_path)
        if not isinstance(pending, dict) or pending.get("sent_at") or not pending.get("changes"):
            return 0
        data = notice_data(paths)
        if data["edition"] != pending.get("edition"):
            return 0  # the person went back before the notice went out
        text = notice_text(data)
        sender = paths.release_root / "core" / "libexec" / "bros-notice-send"
        deadline = time.monotonic() + max(0, a.wait)
        while True:
            try:
                ok = subprocess.run([str(sender), "shortcuts", "info", text], capture_output=True,
                                    timeout=10).returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
            if ok or time.monotonic() >= deadline:
                break
            time.sleep(1)
        if not ok:
            return 1
        pending["sent_at"] = utc_now()
        pending["text"] = text
        write_json(pending_path, pending)
    return 0


# ----------------------------------------------------------------------------------------------- command line
def build_parser():
    p = Parser(prog="shortcut_migrate.py", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--hypr", help="the Hyprland config folder (default: ~/.config/hypr)")
        sp.add_argument("--state", help="the BrOS state folder (default: ~/.local/state/hyprbro)")
        sp.add_argument("--release-root", help="the BrOS release (default: HYPRBRO_ROOT)")

    u = sub.add_parser("upgrade", help="the install hook's step (before base config is copied)")
    common(u)
    u.add_argument("--components", default="", help="installed components, comma separated")
    u.add_argument("--report-deferred", action="store_true", help=argparse.SUPPRESS)
    u.set_defaults(fn=cmd_upgrade)
    s = sub.add_parser("switch", help="go back to the old shortcuts, or forward to the new ones")
    common(s)
    s.add_argument("--to", choices=("old", "new"), required=True)
    s.set_defaults(fn=cmd_switch)
    st = sub.add_parser("status", help="what happened to your shortcuts")
    common(st)
    st.add_argument("--json", action="store_true")
    st.set_defaults(fn=cmd_status)
    nd = sub.add_parser("notice-data", help="the data the notice, the terminal and the overlay show")
    common(nd)
    nd.set_defaults(fn=cmd_notice_data)
    n = sub.add_parser("notice", help="send the pending notice once")
    common(n)
    n.add_argument("--wait", type=float, default=0, help="keep trying for this many seconds")
    n.set_defaults(fn=cmd_notice)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
