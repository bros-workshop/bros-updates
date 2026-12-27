"""One user, one sign-in. Build in a new directory, never swap the user's files."""
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core/lib"), str(ROOT / "longboard/lib")]
import shortcut_migrate as keys

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
BASE = STATE / "bros-house"
NEXT = BASE / "next"
FLAG = "bros.house=1"


def sync(folder):
    fd = os.open(folder, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def private():
    keys.test_fence(BASE)
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = BASE.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("The house settings folder must be private.")


def request():
    private()
    NEXT.mkdir(mode=0o700, exist_ok=True)
    sync(BASE)
    print("Sign out and back in to try house settings once.")


def clear_old_starts(boot):
    """Only our own marked directories. Never follow a profile or marker symlink."""
    for old in BASE.glob("start-*"):
        if str(old) == os.getenv("BROS_HOUSE"):
            continue
        try:
            info = old.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                continue
            with open(old / ".house-start", "rb", opener=lambda p, flags:
                      os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as marker:
                if not stat.S_ISREG(os.fstat(marker.fileno()).st_mode):
                    continue
                fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
                identity, started, session = marker.read(256).decode().splitlines()
                if identity != f"{old.name} {info.st_ino}":
                    continue
                # A login can outlast its shell, including during startup and recovery.
                if started == boot and session:
                    if not session.isalnum() or Path("/run/systemd/sessions", session).exists():
                        continue
                shutil.rmtree(old)
        except (OSError, ValueError):
            # Busy, unrecognized or unreadable. Recovery must still be available.
            continue


def claim(cmdline, boot, *, lease=None):
    """A request and a boot choice together still mean only one start."""
    menu = FLAG in cmdline.split()
    if not menu and not NEXT.is_dir():
        return None
    private()
    with (BASE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        used = BASE / ("boot-" + boot)
        pending = NEXT.is_dir()
        if not pending and (not menu or used.exists()):
            return None
        clear_old_starts(boot)
        folder = Path(tempfile.mkdtemp(dir=BASE, prefix="start-"))
        marker = folder / ".house-start"
        marker.write_text(f"{folder.name} {folder.stat().st_ino}\n{boot}\n{os.getenv('XDG_SESSION_ID', '')}\n")
        if lease is not None:
            # Protect the profile while generating it, before the shell can take its own lock.
            handle = lease.enter_context(marker.open())
            fcntl.flock(handle, fcntl.LOCK_SH)
        if pending:
            NEXT.rename(folder / "requested")
        if menu:
            used.mkdir(exist_ok=True)
        sync(BASE)
        return folder


def setup(folder):
    """Only BrOS-specific variables change. Apps keep their HOME and XDG paths."""
    config, state = folder / ".config", folder / ".local/state"
    h, c, s = config / "hypr", config / "hyprbro", state / "hyprbro"
    shell = config / "noctalia"
    for path in (h / "local", h / "hyprbro", c, s / "installed", s / "reload", s / "pin",
                 shell, state / "noctalia"):
        path.mkdir(parents=True)
    for view, real in ((c, CONFIG), (s, STATE)):
        (view / "updates").symlink_to(real / "hyprbro/updates")
    os.environ.update(BROS_HOUSE=str(folder), HYPRBRO_ROOT=str(ROOT), HYPRBRO_CONFIG=str(c), HYPRBRO_STATE=str(s),
                      HYPRBRO_HYPR=str(h), HYPRBRO_RIG=str(c / "rig.json"),
                      HYPRBRO_DECK=str(s / "deck.json"), HYPRBRO_SEND="full-send",
                      NOCTALIA_CONFIG_HOME=str(config), NOCTALIA_STATE_HOME=str(state))
    # Only run desktop hooks whose output stays in the new profile. In particular
    # a Deck change must not theme apps, sync the greeter or change boot artwork.
    for name in ("core", "longboard", "topshelf", "drip", "kickflip", "notices", "studio"):
        if (STATE / "hyprbro/installed" / name).is_file():
            (s / "installed" / name).touch()
    (s / "reload/stamp").touch()
    lock = (ROOT / "core/pin/versions.lock").read_text().splitlines()
    (s / "pin/allow").write_text(next(line.partition(" ")[2] for line in lock if line.startswith("allow ")))
    return h, s, shell


def compositor(h, s):
    components = ",".join(p.name for p in (s / "installed").iterdir())
    subprocess.run([sys.executable, "-IB", ROOT / "core/lib/shortcut_migrate.py", "upgrade",
                    "--components", components, "--report-deferred"], check=True, stdout=sys.stderr)
    for name in ("config", "scripts", "shaders"):
        shutil.copytree(ROOT / "hypr" / name, h / name, dirs_exist_ok=True)
    for name in ("hyprland.lua", "hyprbro.lua", "search.toml", "xdph.conf"):
        shutil.copyfile(ROOT / "hypr" / name, h / name)
    for number, name in (("60", "topshelf"), ("65", "notices")):
        if (s / "installed" / name).exists():
            shutil.copyfile(ROOT / name / "hyprland" / (name + ".lua"), h / "hyprbro" / f"{number}-{name}.lua")


def desktop(h, s, shell):
    from longboard import cli, deck, hypr, noctalia

    default = deck.resolve(cli.default_deck(), use_overrides=False)
    (s / "deck.json").write_text(json.dumps(default))
    hypr.write_fragment_status(default)
    shutil.copyfile(ROOT / "core/base/noctalia/config.toml", shell / "config.toml")
    (shell / noctalia.DROPIN).write_text(noctalia.dropin_text(default))
    settings = s.parent / "noctalia/settings.toml"
    # The usual baseline exports colors to real app profiles. This sign-in
    # owns only the shell and uses a separate key for its private history.
    key = settings.parent / "storage.key"
    with open(key, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
        stream.write(os.urandom(32).hex() + "\n")
    (shell / "zz-house.toml").write_text(
        '[theme]\nsync_color_scheme = false\n[theme.templates]\nbuiltin_ids = []\n'
        '[storage]\nkey_source = "file"\nkey_file = ' + json.dumps(str(key), ensure_ascii=False) + '\n')
    (settings.parent / ".setup-complete").touch()
    settings.write_text('[wallpaper.default]\npath = ' + json.dumps(default["wallpaper"], ensure_ascii=False) + '\n')
    if (s / "installed/topshelf").exists():
        with settings.open("a") as stream:
            stream.write('[plugins]\nenabled = ["hyprbro/topshelf"]\n')
        with (shell / "topshelf.toml").open("w") as stream:
            subprocess.run(["bash", "-ec", '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; '
                            '. "$HYPRBRO_ROOT/topshelf/lib/common.sh"; ts_generate'], stdout=stream, check=True)
    for name in ("drip", "kickflip"):
        if (s / "installed" / name).exists():
            subprocess.run([ROOT / name / "hooks/deck", s / "deck.json"], check=True, stdout=sys.stderr)
    (s / "fragments.list").write_text("".join(p.name + "\n" for p in sorted((h / "hyprbro").glob("*.lua"))))


def prepare(cmdline, boot):
    with ExitStack() as lease:
        folder = claim(cmdline, boot, lease=lease)
        if not folder:
            return None
        h, s, shell = setup(folder)
        compositor(h, s)
        desktop(h, s, shell)
        (folder / "ready").touch()
        return folder


def keep():
    raw = os.getenv("BROS_HOUSE")
    if not raw:
        raise ValueError("Try house settings first.")
    folder = Path(raw)
    if folder.parent != BASE or not folder.name.startswith("start-") or not (folder / "ready").is_file():
        raise ValueError("This house start isn’t ready.")
    source = folder / ".config/hypr" / keys.OVERRIDES
    target = CONFIG / "hypr" / keys.OVERRIDES
    keys.test_fence(source, target)
    paths = keys.Paths(CONFIG / "hypr", STATE / "hyprbro", ROOT)
    with keys.state_lock(paths):
        if source.is_symlink() or not source.is_file() or target.is_symlink():
            raise ValueError("Check the shortcuts file before saving.")
        data = source.read_bytes()
        _, error = keys.Lua(paths, prefer_release=True).dump(source, ())
        if error or source.read_bytes() != data:
            raise ValueError("Check the shortcuts file before saving.")
        if target.exists():
            if not target.is_file():
                raise ValueError("Check your original shortcuts file.")
            if target.read_bytes() == data:
                print("These are already your shortcuts.")
                return
            saved = target.with_name(target.name + ".before-house-" + keys.utc_stamp())
            os.link(target, saved, follow_symlinks=False)
            with saved.open("rb") as stream:
                os.fsync(stream.fileno())
            sync(target.parent)
            print("Your previous shortcuts are in", saved)
        keys.write_atomic(target, data, 0o600)
        sync(target.parent)
        print("You’ll have these shortcuts next time you sign in.")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["prepare"]:
            result = prepare(Path("/proc/cmdline").read_text(), Path("/proc/sys/kernel/random/boot_id").read_text().strip())
            if result:
                print(result)
        elif sys.argv[1:] == ["shortcuts"]:
            keep()
        elif sys.argv[1:] == []:
            request()
        else:
            sys.exit("Say “bro start once with house settings” or “bro keep these shortcuts”.")
    except (OSError, ValueError, keys.MigrateError, subprocess.SubprocessError) as error:
        sys.exit(f"BrOS couldn’t finish with house settings. {error}")
