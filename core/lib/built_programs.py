"""The programs a release compiled on this PC, kept so that going back copies them instead of compiling them again.

save TREE STATE LIB DATA    an update calls this just before the newer release's hooks replace the programs

A desktop that follows the system back to an older release keeps the newer one's programs the same way, for the way
forward (update.recover).

The copies share disk space with the installed files until those change. They live inside the old release's own
folder, so its place names the sources they came from, and the cleanup that removes the release removes them too.
Going back uses a component's copies only when every one is unchanged and finds its libraries in the restored system.
For anything else the release's own hook compiles it.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_store import clone, own_folder

FOLDER = ".built"
RECORD = "programs.json"
# Laid out like the installer's prepared desktop tools, which every release since 12.4 can copy.
PROGRAMS = {
    "arcade": ("arcade/hyprbro-arcade",),
    "bigbro": ("bigbro/crystal",),
    "bouncer": ("bouncer/bouncer",),
    "bruddy": ("bruddy/surface", "bruddy/figure.so"),
    "drip": ("preview/check-rules", "preview/harness"),
    "fluid": ("fluid/cursor-fluid", "fluid/lookbook", "fluid/fxbook", "fluid/hackerman-glyphs.bin"),
    "notices": ("notices/bros-notices-surface",),
    "peaceout": ("peaceout/hyprbro-peace",),
    "rain": ("rain/rain", "rain/atlas.bin"),
    "zone": ("zone/hyprbro-zone",),
}
ELSEWHERE = {"preview/check-rules": "check-rules", "preview/harness": "preview-harness"}
# These hooks also want the window module, unless the system's compositor brings its own.
MODULES = {name: f"{name}/hypr-{name}.so" for name in ("bruddy", "notices")}


def digest(path):
    with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def copy(source, target):
    """Copy a program, sharing its disk space where the filesystem can. Return its SHA-256."""
    target.parent.mkdir(exist_ok=True)
    with open(os.open(source, os.O_RDONLY | os.O_NOFOLLOW), "rb") as old, open(target, "xb") as new:
        if not clone(old.fileno(), new.fileno()):
            shutil.copyfileobj(old, new)
        os.fchmod(new.fileno(), 0o755 if os.fstat(old.fileno()).st_mode & 0o100 else 0o644)
    return digest(target)


def installed(component, lib, data, manifest):
    """(name, installed file) for each program, or nothing when one is missing or no longer what BrOS installed."""
    names = {name: data / "hyprbro/drip" / ELSEWHERE[name] if name in ELSEWHERE else lib / name
             for name in PROGRAMS[component]}
    if component in MODULES and (lib / component / "current").is_file():
        module = lib / component / (lib / component / "current").read_text().strip()
        if module.parent == lib / component and module.is_file():
            names[MODULES[component]] = module
    try:
        rows = [row.split("\t", 2) for row in (manifest / f"{component}.tsv").read_text().splitlines()]
    except FileNotFoundError:
        rows = []
    recorded = {row[2]: row[0] for row in rows if len(row) == 3 and row[1] == "file"}
    if all(path.is_file() and not path.is_symlink() and recorded.get(str(path), digest(path)) == digest(path)
           for path in names.values()):
        return names
    return {}


def save(tree, state, lib, data):
    """Keep the running release's programs while TREE is being installed over them."""
    release = lib / "release"
    pending = json.loads((state / "updates/releases.json").read_text()).get("pending") or {}
    old = os.readlink(release / "current")
    # Only a whole-system update can go back to the system these programs were built on.
    if (pending.get("generation_request", {}).get("commit") != tree.name or tree.parent != release
            or pending["old"]["id"] != old or not own_folder(release / old)):
        return
    keep(release / old, state, lib, data)


def keep(release, state, lib, data):
    """Copy the installed programs into the folder of the RELEASE they belong to."""
    folder, staged = release / FOLDER, release / (FOLDER + ".new")
    for path in (folder, staged):
        if path.exists():
            shutil.rmtree(path)
    staged.mkdir(0o700)
    record = {}
    for component in PROGRAMS:
        names = installed(component, lib, data, state / "manifest")
        if names:
            record[component] = {name: copy(path, staged / name) for name, path in names.items()}
    (staged / RECORD).write_text(json.dumps(record, indent=1) + "\n")
    staged.rename(folder)


def runs(path, env):
    """Whether the loader of the system in view finds every library and symbol version."""
    with path.open("rb") as file:
        if file.read(4) != b"\x7fELF":
            return True
    result = subprocess.run(("/usr/bin/ldd", path), env=env, text=True, errors="replace",
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
    return result.returncode == 0 and "not found" not in result.stdout


def usable(tree, components, *, packaged, modules, env):
    """Components of the release TREE whose saved programs fit the system in view.

    MODULES holds the installed window modules that fit its compositor. A
    compositor with its own modules needs none.
    """
    folder = tree / FOLDER
    try:
        record = json.loads((folder / RECORD).read_text())
    except (OSError, ValueError):
        return []
    found = []
    for component in sorted(PROGRAMS.keys() & set(components)):
        try:
            saved = record[component]
            wanted = list(PROGRAMS[component])
            if component in MODULES and not packaged:
                wanted.append(MODULES[component])
                if digest(modules[component]) != saved[MODULES[component]]:
                    continue
            if all(digest(folder / name) == saved[name] and runs(folder / name, env) for name in wanted):
                found.append(component)
        except (OSError, KeyError, TypeError, subprocess.SubprocessError):
            continue
    return found


def forget(tree):
    """The release is running again, with its programs in place."""
    shutil.rmtree(tree / FOLDER, ignore_errors=True)


if __name__ == "__main__":
    try:
        action, *paths = sys.argv[1:]
        if action != "save" or os.geteuid() == 0:
            raise ValueError("Unknown command.")
        save(*map(Path, paths))
    except (OSError, ValueError, KeyError, TypeError) as error:
        # Going back still works. It compiles these programs, as it did before.
        sys.exit(f"bro: saved programs: {error}")
