"""How an update finishes: nothing more to do, a Soft Reset or a full restart.

The answer comes from what changed on this PC, never from the release notes. Studio, the terminal, the
notification and Big Bro all read their words from here. core/update/finish.json is the table behind it:

  before  forecast() compares the PC with the release on offer, using that release's own table
  after   record() keeps the highest answer until the start that settles it
  any time  waiting() is what is still owed, and `bro update finish` says it
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roles

ROOT = Path(__file__).resolve().parents[2]
TABLE = "core/update/finish.json"
TABLE_LIMIT = 64 * 1024
STATE = Path(os.environ.get("HYPRBRO_STATE") or Path.home() / ".local/state/hyprbro") / "updates"
SOFT_RESET = Path("/usr/lib/hyprbro/soft-restart")
READY = Path("/var/lib/bros-install/desktop-ready")  # the installer leaves it when a new PC's first start is over
LEVELS = ("none", "soft", "full")
GROUPS = ["nvidia", "steam", "welcome"]
KERNEL = re.compile(r"linux-cachyos(-lts)?|linux-firmware.*|(linux-cachyos(-lts)?-)?nvidia.*|.+-dkms")

WORDS = {
    "none": {"forecast": "No restart needed.", "finish": "No restart needed."},
    "soft": {"forecast": "Finishes with a Soft Reset (about 20 seconds).",
             "finish": "Soft Reset to finish (about 20 seconds).",
             "button": "Soft Reset", "say": "bro soft reset", "run": ["peace", "soft"]},
    "full": {"forecast": "Finishes with a full restart.", "finish": "Restart to finish.",
             "button": "Restart", "say": "bro restart", "run": ["peace", "reboot"]},
}
NOTHING_WAITING = "Nothing is waiting for a restart."
NOTICE_SECONDS = 90
ERRORS = (OSError, ValueError, LookupError, TypeError, AttributeError, subprocess.SubprocessError)


def highest(*levels):
    return max(levels, key=LEVELS.index, default="none")


# ---- what a change needs

class Table:
    def __init__(self, text):
        data = json.loads(text)
        packages = data["packages"]
        if any(row["level"] not in LEVELS for row in data["files"]):
            raise ValueError("unknown level")
        self.rows = [(re.compile(row["match"]), row["level"], bool(row.get("system"))) for row in data["files"]]
        self.contents = {level: re.compile(rf"^(?:{packages[level]})", re.M) for level in ("full", "soft")}
        self.names = {level: re.compile(packages["names"][level]) for level in ("full", "soft", "none")}

    def file(self, path, *, desktop_only=False):
        for match, level, system in self.rows:
            if match.search(path):
                return "none" if system and desktop_only else level
        return "full"

    def files(self, paths, *, desktop_only=False):
        return highest(*(self.file(path, desktop_only=desktop_only) for path in paths))

    def name(self, name):
        """A package that is not on this PC yet, so only its name is known."""
        return next((level for level, match in self.names.items() if match.fullmatch(name)), "full")

    def package(self, listing):
        """LISTING is a package's own file list. Without one, assume the most."""
        if listing is None:
            return "full"
        return next((level for level, match in self.contents.items() if match.search(listing)), "none")

    def changed(self, name, listing):
        # BrOS's own packages are the desktop, the bar and the sign-in screen.
        return highest(self.package(listing), "soft" if name.startswith("bros-") else "none")


def table(text=None):
    """The offered release's table, or the installed one when it has none this reads."""
    if text is not None and len(text) <= TABLE_LIMIT:
        try:
            return Table(text)
        except (*ERRORS, re.error):
            pass
    return Table((ROOT / TABLE).read_text())


def database():
    return roles.default_root() / "var/lib/pacman/local"


def installed():
    """Each installed package's version and folder."""
    rows = {}
    for folder in database().iterdir():
        parts = folder.name.rsplit("-", 2)
        if len(parts) == 3:
            rows[parts[0]] = (f"{parts[1]}-{parts[2]}", folder)
    if not rows:
        raise ValueError("no package database")
    return rows


def listing(folder):
    try:
        return (folder / "files").read_text(errors="replace")
    except OSError:
        return None


# ---- before: what the offered release will need

def newer(have, offered):
    from fixed_release_alpm import compare_versions
    return compare_versions(have, offered) > 0


def signed_packages(manifest, lock, groups):
    from fixed_release import closure, select_manifest
    return {name: row["version"] for name, row in closure(lock, select_manifest(manifest, groups)).items()}


def package_forecast(rules, manifest, lock, have):
    """What this PC has against the signed set. Taking a package away needs nothing."""
    base = signed_packages(manifest, lock, [])
    levels = []
    for name, offered in signed_packages(manifest, lock, GROUPS).items():
        version, folder = have.get(name, (None, None))
        if version is None:
            # An optional set this PC never chose is not coming either.
            if name in base:
                levels.append(rules.name(name))
        elif version != offered and not newer(version, offered):
            levels.append(rules.changed(name, listing(folder)) if folder else rules.name(name))
    return highest(*levels)


def tree_forecast(rules, git, old, new, *, desktop_only=False):
    names = git("diff-tree", "-r", "--no-renames", "--name-only", "-z", old, new).stdout
    return rules.files(filter(None, names.split("\0")), desktop_only=desktop_only)


def forecast(git, old, new, *, desktop_only=False, any_pc=False):
    """GIT reads a repository that holds both commits. Anything unreadable is a full restart.

    ANY_PC compares the two releases instead of reading this PC's packages."""
    def text(commit, path):
        shown = git("show", f"{commit}:{path}", check=False)
        return shown.stdout if shown.returncode == 0 else None

    def signed(commit):
        manifest = json.loads(text(commit, "core/update/fixed-release.json") or "{}")
        return manifest, json.loads(text(commit, "core/update/fixed-release-data/lock.json") or "{}")
    try:
        rules = table(text(new, TABLE))
        level = tree_forecast(rules, git, old, new, desktop_only=desktop_only)
        manifest, lock = ({}, {}) if desktop_only else signed(new)
        if level != "full" and "minimum_base" in manifest:
            have = ({name: (version, None) for name, version in signed_packages(*signed(old), GROUPS).items()}
                    if any_pc else installed())
            level = highest(level, package_forecast(rules, manifest, lock, have))
    except (*ERRORS, re.error, ImportError):
        return "full"
    return level


# ---- after: what this PC still owes

def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def desktop_starts():
    """How many Soft Resets this boot has had, and when the current one began."""
    shown = subprocess.run(["systemctl", "show", "--timestamp=unix", "-p", "SoftRebootsCount", "-p", "UserspaceTimestamp",
                            "-p", "UserspaceTimestampMonotonic"], capture_output=True, text=True, timeout=5, check=True)
    rows = dict(line.split("=", 1) for line in shown.stdout.splitlines() if "=" in line)
    count = int(rows["SoftRebootsCount"])
    # The clock can be set after a start, and a monotonic time stops while the PC sleeps. Take the earlier one.
    began = min(float(rows["UserspaceTimestamp"].removeprefix("@")),
                time.time() - time.monotonic() + int(rows["UserspaceTimestampMonotonic"]) / 1e6)
    return count, began


def booted():
    return time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)


def first_start():
    """A new PC puts its own desktop in before the first sign-in screen, so all of that is in use. When it was done."""
    try:
        return READY.stat().st_mtime
    except OSError:
        return 0


def changed_since(moment):
    for folder in database().iterdir():
        if folder.is_dir() and folder.stat().st_ctime > moment:
            yield folder


def kernel_waiting():
    """A kernel, driver or firmware that changed since the PC started, whoever changed it."""
    try:
        return any(KERNEL.fullmatch(folder.name.rsplit("-", 2)[0]) for folder in changed_since(booted()))
    except OSError:
        return False


def saved():
    try:
        with (STATE / "finish.json").open() as stream:
            data = json.loads(stream.read(4096))
        if data["level"] in LEVELS[1:] and data["boot"] == boot_id():
            return data
    except ERRORS:
        pass
    return {}


def owed(data):
    if not data:
        return "none"
    if data["level"] == "soft" and data["starts"] is not None:
        try:
            if desktop_starts()[0] != data["starts"]:
                return "none"
        except ERRORS:
            pass
    return data["level"]


def record(level):
    """Add LEVEL to what is already owed. The highest one stays until its start."""
    level = highest(level, owed(saved()))
    if level == "none":
        return level
    try:
        starts = desktop_starts()[0]
    except ERRORS:
        starts = None
    STATE.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=STATE, prefix=".finish-", delete=False) as out:
        json.dump({"level": level, "boot": boot_id(), "starts": starts}, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, STATE / "finish.json")
    return level


def applied(git, old, new, *, desktop_only=False, restored=False):
    """What an update or an undo that just ended needs, read from what it really changed."""
    if restored:
        return record("full")
    try:
        rules = table()
        level = tree_forecast(rules, git, old, new, desktop_only=desktop_only)
        if not desktop_only and level != "full":
            try:
                began = desktop_starts()[1]
            except ERRORS:
                began = booted()
            level = highest(level, *(rules.changed(folder.name, listing(folder))
                                     for folder in changed_since(max(began, first_start()))))
    except ERRORS:
        level = "full"
    return record(level)


def soft_reset_works():
    """This PC's own Soft Reset helper knows. One from before it could follow an update cannot."""
    try:
        sys.path.insert(0, str(SOFT_RESET))
        import soft_restart
        return not soft_restart.unsupported()
    except (*ERRORS, ImportError):
        return False


def installed_by_hand():
    """`bro install` puts in the startup and sign-in screens too. On a new PC those come after it."""
    if READY.parent.is_dir() and not READY.exists():
        return spoken("none")
    return spoken("full" if os.environ.get("HYPRBRO_DRY_RUN") == "1" else record("full"))


def able(level):
    return "full" if level == "soft" and not soft_reset_works() else level


def waiting():
    level = owed(saved())
    if level != "full" and kernel_waiting():
        level = "full"
    return able(level)


# ---- the words

def words(level, *, before=False):
    row = WORDS[level]
    return {"level": level, "line": row["forecast" if before else "finish"], "button": "" if before else row.get("button", ""),
            "say": row.get("say", ""), "run": row.get("run", [])}


def offered(level):
    """The offer's line in a terminal. What an earlier change still owes is part of how this one finishes."""
    return WORDS[highest(level, waiting())]["forecast"]


def spoken(level):
    """The last line in a terminal."""
    row = WORDS[level]
    return f"{row['finish']} Say: {row['say']}" if "say" in row else row["finish"]


# ---- the notification

def live():
    return (bool(os.environ.get("WAYLAND_DISPLAY")) and "HYPRBRO_TEST_SANDBOX" not in os.environ
            and all(os.environ.get(name) != "1" for name in ("HYPRBRO_NO_LIVE", "HYPRBRO_NO_SYSTEMCTL")))


def notify_later():
    """Start the notice on its own. It waits for the updater to let go, so its button works when it shows."""
    if not live():
        return
    kept = [f"--setenv={name}={os.environ[name]}" for name in (
        "HYPRBRO_LIB", "HYPRBRO_STATE", "HYPRBRO_CONFIG", "HYPRBRO_HYPR", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
        "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE") if os.environ.get(name)]
    code = Path(os.environ.get("HYPRBRO_LIB") or Path.home() / ".local/lib/hyprbro") / "release/current/core/lib/finish_update.py"
    subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--no-block", *kept,
                    "python3", "-IB", str(code), "notice"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)


def notice():
    home = os.open(Path.home(), os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(home, fcntl.LOCK_EX)
    finally:
        os.close(home)
    level = waiting()
    if level == "none":
        return
    from release_names import display_name, format_release, load_display_names
    tag = "v" + (ROOT / "VERSION").read_text().split()[0]
    row = words(level)
    result = subprocess.run(
        ["timeout", str(NOTICE_SECONDS), "notify-send", "-a", "BrOS", "-t", str(NOTICE_SECONDS * 1000),
         "-A", "finish=" + row["button"], f"You’re on {format_release(tag, display_name(tag, load_display_names(ROOT)))}.", row["line"]],
        stdout=subprocess.PIPE, text=True)
    if result.stdout.strip() == "finish":
        os.execv(ROOT / "bin/bro", ["bro", *row["run"]])


# ---- commands

def git_reader(repo):
    def git(*args, check=True):
        return subprocess.run(["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", "-c", "protocol.allow=never", *args],
                              capture_output=True, text=True, errors="replace", check=check,
                              env=os.environ | {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1"})
    return git


def answer(as_json=False):
    level = waiting()
    if as_json:
        print(json.dumps(words(level)))
    else:
        print(spoken(level) if level != "none" else NOTHING_WAITING)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="bro update finish", description="Say whether this PC is waiting for a restart.")
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="command", metavar="")
    switched = sub.add_parser("switched")
    sub.add_parser("notice")
    sub.add_parser("installed")
    between = sub.add_parser("between", help="what going from one commit to another needs, for the release cutter")
    switched.add_argument("--desktop", action="store_true")
    switched.add_argument("--restored", action="store_true")
    switched.add_argument("--notify", action="store_true")
    for command in (switched, between):
        for name in ("repo", "old", "new"):
            command.add_argument(name)
    args = parser.parse_args(argv)
    if args.command == "switched":
        level = able(applied(git_reader(args.repo), args.old, args.new, desktop_only=args.desktop, restored=args.restored))
        print(spoken(level))
        if args.notify and level != "none":
            notify_later()
    elif args.command == "notice":
        notice()
    elif args.command == "installed":
        print(installed_by_hand())
    elif args.command == "between":
        print(WORDS[forecast(git_reader(args.repo), args.old, args.new, any_pc=True)]["forecast"])
    else:
        answer(args.json)


if __name__ == "__main__":
    main()
