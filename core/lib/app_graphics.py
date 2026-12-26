"""Graphics files that Flathub apps need for this PC's NVIDIA driver.

A Flathub app can't use the driver that came with BrOS. Flathub has the same driver as two extra downloads, named after
its version: driver 620.73.04 is org.freedesktop.Platform.GL.nvidia-620-73-04, and GL32 for 32-bit programs like
Steam. A BrOS update that brings another driver would leave those apps without graphics after the restart.

  before   offer() reads the driver in the release on offer and what its files weigh, for the update's review
  after    after_update() gets them at the end of the update the person asked for
  sign-in  signin() asks, only if they are still missing (the update came from a stick, or the internet was gone)
"""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess

RUNNING = Path("/sys/module/nvidia/version")
LOCK = "core/update/fixed-release-data/lock.json"
LOCK_LIMIT = 8 * 1024**2
STEAM = "com.valvesoftware.Steam"
FAMILY = r"org\.freedesktop\.Platform\.GL(?:32)?\.nvidia-"
REF = re.compile(rf"({FAMILY})([0-9]+(?:-[0-9]+)+)/([a-z0-9_]+)/([a-zA-Z0-9._-]+)")
UNITS = {"bytes": 1, "kB": 10**3, "MB": 10**6, "GB": 10**9}
ERRORS = (OSError, ValueError, KeyError, subprocess.SubprocessError)


def folder():
    data = os.environ.get("XDG_DATA_HOME", "")
    return (Path(data) if data.startswith("/") else Path.home() / ".local/share") / "flatpak"


def installed():
    """The NVIDIA files in this account, as (name up to the version, version, computer type, branch)."""
    found = (REF.fullmatch("/".join(path.parts[-3:])) for path in folder().glob("runtime/*.nvidia-*/*/*")
             if (path / "active").exists())
    return {match.groups() for match in found if match}


def named(row):
    return "".join((row[0], row[1], "/", row[2], "/", row[3]))


def missing(have, driver):
    """What DRIVER needs that isn't here. Only apps that already use NVIDIA files count."""
    version = driver.replace(".", "-")
    return sorted(named((family, version, arch, branch)) for family, arch, branch in
                  {(row[0], *row[2:]) for row in have} - {(row[0], *row[2:]) for row in have if row[1] == version})


def running():
    try:
        return RUNNING.read_text().strip()
    except OSError:
        return ""


def on_disk():
    """The driver the next start uses. Right after an update the old one still runs."""
    result = subprocess.run(["pacman", "-Q", "nvidia-utils"], text=True, capture_output=True, timeout=20)
    return release_driver(result.stdout.split()[1]) if result.returncode == 0 else ""


def release_driver(package):
    """620.73.04 from the package version 1:620.73.04-2."""
    match = re.fullmatch(r"(?:[0-9]+:)?([0-9]+(?:\.[0-9]+)+)(?:-[0-9.]+)?", package)
    return match[1] if match else ""


def locked_driver(git, commit):
    """The driver in a verified release, from its signed package list."""
    blob = f"{commit}:{LOCK}"
    size = git("cat-file", "-s", blob, check=False)
    if size.returncode or int(size.stdout) > LOCK_LIMIT:
        return ""
    packages = json.loads(git("show", blob).stdout)["packages"].values()
    return next((release_driver(row["version"]) for row in packages if row["name"] == "nvidia-utils"), "")


def flatpak(*args, timeout=60, **options):
    return subprocess.run(["flatpak", args[0], "--user", *args[1:]], stdin=subprocess.DEVNULL, text=True,
                          errors="replace", timeout=timeout, env=os.environ | {"LC_ALL": "C.UTF-8"}, **options)


def source():
    """The app source the files on this PC came from."""
    rows = flatpak("list", "--runtime", "--columns=ref,origin", capture_output=True, check=True).stdout.splitlines()
    return next(origin for ref, _, origin in (row.partition("\t") for row in rows) if REF.fullmatch(ref))


def weigh(refs, remote):
    """Download size in bytes. None when the source doesn't have every file."""
    def about(ref):
        return flatpak("remote-info", "--", remote, "runtime/" + ref, capture_output=True)

    total = 0
    for ref in refs:
        result = about(ref)
        if result.returncode:
            # Without internet Flatpak says "no such ref" about everything, also about what is here already.
            if "no such ref" in result.stderr.lower() and not about(named(sorted(installed())[-1])).returncode:
                return None
            raise OSError("The app source did not answer.")
        size = re.search(r"^\s*Download(?: Size)?:\s*([0-9.]+)\s(bytes|[kMG]B)\s*$", result.stdout, re.M)
        total += round(float(size[1]) * UNITS[size[2]]) if size else 0
    return total


def whose():
    apps = [path.name for path in folder().glob("app/*")]
    return "Steam" if STEAM in apps else "your Flathub apps"


def amount(size):
    return f"about {max(1, round(size / 10**6))} MB" if size < 10**9 else f"about {size / 10**9:.1f} GB"


def offer(git, commit):
    """What an update's review says about these files, or None when it changes nothing for them."""
    try:
        have = installed()
        driver = locked_driver(git, commit) if have and running() else ""
        refs = missing(have, driver) if driver else []
        if not refs:
            return None
        try:
            size = weigh(refs, source())
        except (*ERRORS, StopIteration):
            return {"bytes": 0, "note": f"Includes new graphics files for {whose()}."}
        if size is None:
            return {"bytes": 0, "note": f"Brings NVIDIA driver {driver}. Flathub doesn’t have it for {whose()} yet, "
                                        "so games there can’t start until it does."}
        return {"bytes": size, "note": f"Includes new graphics files for {whose()}, {amount(size)}."}
    except ERRORS:
        return None


def fetch(driver):
    """Get what DRIVER needs. During an update the files of the driver that still runs stay, for going back. Older ones go."""
    refs = missing(installed(), driver)
    if refs:
        flatpak("install", "--noninteractive", "--", source(), *("runtime/" + ref for ref in refs),
                timeout=3600, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        for ref in refs:  # Flatpak pins what is installed by name. An app's own files are never pinned.
            flatpak("pin", "--remove", "runtime/" + ref, capture_output=True)
    keep = {version.replace(".", "-") for version in (driver, running(), on_disk()) if version}
    old = ["runtime/" + named(row) for row in installed() if row[1] not in keep]
    if refs and old and driver != running():
        flatpak("uninstall", "--noninteractive", "--", *old, timeout=600, capture_output=True)


def after_update():
    """The last step of an update. It never turns a finished update into a failed one."""
    try:
        driver = on_disk() if installed() else ""
        if not driver or not missing(installed(), driver):
            return
        print(f"Downloading graphics files for {whose()}…", flush=True)
        fetch(driver)
        print(f"{whose()[0].upper() + whose()[1:]} {'is' if whose() == 'Steam' else 'are'} ready for the new driver.")
    except (*ERRORS, StopIteration, KeyboardInterrupt):
        print(f"The graphics files for {whose()} didn’t download. BrOS offers them again when you sign in.")


def ask(title, body, button=""):
    result = subprocess.run(["notify-send", "-a", "BrOS", "-h", "boolean:suppress-sound:true",
                             *(["-u", "critical", "-t", "0", "-A", "get=" + button] if button else []), title, body],
                            stdout=subprocess.PIPE, text=True)
    return result.stdout.strip() == "get"


def signin():
    """Only after an update that couldn't get them. Ends with the answer."""
    try:
        driver = running()
        if driver and missing(installed(), driver):
            offer_again(driver)
    except ERRORS:
        pass


def offer_again(driver):
    with (Path(os.environ["XDG_RUNTIME_DIR"]) / "bros-app-graphics.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        name = whose()
        title, body = f"New graphics files for {name}", "Your NVIDIA driver changed. Games can’t start without them."
        while ask(title, body, "Download"):
            try:
                ask(f"Getting graphics files for {name}…", "Games can start when they’re in.")
                fetch(driver)
                if not missing(installed(), driver):
                    ask(f"{name[0].upper() + name[1:]} {'is' if name == 'Steam' else 'are'} ready.", "The graphics files are in.")
                    return
            except (*ERRORS, StopIteration):
                pass
            title, body = "The graphics files didn’t download.", "Check your internet connection and try again."
