"""Verify a private workbench commit and promote it through the BrOS installer."""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update


CONFIG = update.CONFIG.parent / "workbench.json"
STATE = update.STATE.parent / "workbench"
CHECKOUT = STATE / "checkout"
VERIFIED = STATE / "verified.json"
OFFERED = STATE / "offered.json"
TIMER = "hyprbro-workbench.timer"
SERVICE = "hyprbro-workbench.service"
NOTIFICATIONS = "org.freedesktop.Notifications"
NOTIFICATION_PATH = "/org/freedesktop/Notifications"
COMMANDS = (
    ["bash", "core/test/run.sh"],
    ["bin/bro", "lingo", "check"],
    ["python3", "-IB", "studio/test/test_model.py"],
)


def git_at(repo, *args):
    return update.run("git", "--no-replace-objects", "-C", repo, "-c", "core.hooksPath=/dev/null", *args,
                      extra={key: None for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                                                   "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS",
                                                   "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES")})


def checkout_config():
    config = update.read(CONFIG, {})
    if not config or not (CHECKOUT / ".git").is_dir():
        raise update.UpdateError("Set up the private workbench with bro dev daily setup --scratch DIR.")
    source = Path(config["source"])
    if not source.is_absolute() or source.stat().st_uid != os.getuid() or source.samefile(CHECKOUT):
        raise update.UpdateError("The private workbench must be a separate checkout owned by your account.")
    return config


def setup(scratch):
    source = update.ROOT
    if not (source / ".git").exists() or source.stat().st_uid != os.getuid():
        raise update.UpdateError("Run bro dev daily setup from your private workbench checkout.")
    ref = git_at(source, "symbolic-ref", "HEAD").stdout.strip()
    if not ref.startswith("refs/heads/"):
        raise update.UpdateError("Choose a workbench branch before setup.")
    scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = scratch.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise update.UpdateError("Use a scratch directory writable by your account only.")
    with update.lock(update.HOME):
        if CONFIG.exists() or CHECKOUT.exists():
            raise update.UpdateError("A workbench setup already exists. Run bro daily status.")
        active = update.active_id()
        if not active:
            raise update.UpdateError("Install a BrOS desktop before setting up the workbench.")
        base = git_at(source, "rev-parse", "--verify", f"{active}^{{commit}}").stdout.strip()
        STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="checkout-", dir=STATE) as temporary:
            repo = Path(temporary) / "repo"
            repo.mkdir()
            git_at(repo, "init", "--quiet")
            fetch(repo, source, base)
            git_at(repo, "switch", "--quiet", "--detach", base)
            repo.rename(CHECKOUT)
        try:
            update.save(CONFIG, {"source": str(source), "ref": ref, "scratch": str(scratch)})
        except OSError:
            shutil.rmtree(CHECKOUT)
            raise
    print(f"Tracking {ref.removeprefix('refs/heads/')} in {source}.")
    print("Run bro dev daily check, then bro dev daily promote when it passes.")


def fetch(repo, source, commit):
    git_at(repo, "-c", "protocol.file.allow=always", "fetch", "--quiet", "--no-tags",
           "--no-write-fetch-head", "--", source, commit)


def identify(config, requested=None):
    source = config["source"]
    ref = config["ref"] if requested is None else requested
    if requested is not None and not update.OID.fullmatch(requested):
        raise update.UpdateError("Use the full Git commit ID printed by bro daily status.")
    commit = git_at(source, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").stdout.strip()
    if requested is not None and requested != commit:
        raise update.UpdateError("Use the commit ID itself, rather than a Git tag object.")
    tree = git_at(source, "rev-parse", f"{commit}^{{tree}}").stdout.strip()
    return {"commit": commit, "tree": tree, "hyprland": update.run("pacman", "-Q", "hyprland").stdout.strip(),
            "components": installed()}


def installed():
    return sorted(path.name for path in (update.STATE.parent / "installed").iterdir()
                  if path.is_file() and re.fullmatch(r"[a-z0-9][a-z0-9-]*", path.name))


def is_ready(receipt, identity):
    return receipt.get("result") == "passed" and all(receipt.get(key) == val for key, val in identity.items())


def check(config, requested, force):
    with update.lock(STATE):
        identity = identify(config, requested)
        commit = identity["commit"]
        if not force and is_ready(update.read(VERIFIED, {}), identity):
            print(f"Ready to promote {commit}. This exact commit already passed.")
            return identity
        scratch = Path(config["scratch"])
        log = scratch / "check.log"
        receipt = {**identity, "result": "running", "log": str(log)}
        update.save(VERIFIED, receipt)
        with log.open("w") as out, tempfile.TemporaryDirectory(prefix="verify-", dir=scratch) as temporary:
            box = Path(temporary)
            source, home, runtime, var_tmp = (box / name for name in ("source", "home", "run", "var-tmp"))
            for directory in (source, home, runtime, var_tmp):
                directory.mkdir(mode=0o700)
            print(f"Testing {commit}. Log: {log}", flush=True)
            try:
                archive = box / "workbench.tar"
                git_at(config["source"], "archive", "--output", archive, commit)
                subprocess.run(["tar", "-xf", archive, "-C", source], check=True)
                archive.unlink()
                update.check_tree(source, identity["components"])
                sandbox = ["bwrap", "--die-with-parent", "--unshare-net", "--unshare-pid", "--unshare-ipc",
                           "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/run",
                           "--tmpfs", "/tmp", "--tmpfs", "/home", "--bind", box, box,
                           "--bind", var_tmp, "/var/tmp", "--chdir", source, "--"]
                env = {"HOME": str(home), "XDG_RUNTIME_DIR": str(runtime), "TMPDIR": str(box), "PATH": "/usr/bin:/bin",
                       "LC_ALL": "C.UTF-8", "HYPRBRO_NO_LIVE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
                for command in COMMANDS:
                    print("Running " + " ".join(command), file=out, flush=True)
                    subprocess.run(["nice", "-n", "10", *sandbox, *command], env=env, stdout=out,
                                   stderr=subprocess.STDOUT, timeout=1200, check=True)
            except (OSError, ValueError, subprocess.SubprocessError, update.UpdateError, KeyboardInterrupt) as error:
                print(error, file=out)
                update.save(VERIFIED, {**receipt, "result": "failed"})
                raise update.UpdateError(f"Checks stopped for {commit[:12]}. See {log}.") from error
        update.save(VERIFIED, {**receipt, "result": "passed"})
        print(f"Ready to promote {commit}. Run bro dev daily promote.")
        return identity


def notify_promotion(commit):
    """Return True for Promote, False for dismissal, or None if no toast was shown."""
    from gi.repository import Gio, GLib

    connection = Gio.bus_get_sync(Gio.BusType.SESSION)
    proxy = Gio.DBusProxy.new_sync(connection, Gio.DBusProxyFlags.DO_NOT_AUTO_START,
                                   None, NOTIFICATIONS, NOTIFICATION_PATH, NOTIFICATIONS)
    owner = proxy.get_name_owner()
    if not owner:
        return None

    def call(method, parameters=None):
        return connection.call_sync(owner, NOTIFICATION_PATH, NOTIFICATIONS, method, parameters,
                                    None, Gio.DBusCallFlags.NO_AUTO_START, 3000)

    capabilities, = call("GetCapabilities").unpack()
    if "actions" not in capabilities:
        return None

    loop = GLib.MainLoop()
    accepted = False
    notification = None

    def on_signal(_connection, _sender, _path, _interface, signal, parameters):
        nonlocal accepted
        number, value = parameters.unpack()
        if number == notification:
            accepted = signal == "ActionInvoked" and value == "promote"
            loop.quit()

    subscriptions = [connection.signal_subscribe(owner, NOTIFICATIONS, signal, NOTIFICATION_PATH, None,
                                                Gio.DBusSignalFlags.NONE, on_signal)
                     for signal in ("ActionInvoked", "NotificationClosed")]
    try:
        notification, = call("Notify", GLib.Variant("(susssasa{sv}i)", (
            "BrOS", 0, "software-update-available", "Workbench update ready",
            f"{commit[:12]} passed its checks. Promote it to refresh your desktop.",
            ["promote", "Promote"], {}, 45000,
        ))).unpack()
        timeout = GLib.timeout_add_seconds(50, loop.quit)
        try:
            loop.run()
        finally:
            if GLib.MainContext.default().find_source_by_id(timeout):
                GLib.source_remove(timeout)
        if not accepted:
            try:
                call("CloseNotification", GLib.Variant("(u)", (notification,)))
            except GLib.Error:
                pass
        return accepted
    finally:
        for subscription in subscriptions:
            connection.signal_unsubscribe(subscription)


def offer_promotion(config, identity):
    if (os.environ.get("HYPRBRO_NO_LIVE") == "1" or update.read(OFFERED, {}) == identity
            or not is_ready(update.read(VERIFIED, {}), identity)):
        return
    update.REPO = CHECKOUT
    try:
        _, active = update.ready()
    except (update.UpdateError, subprocess.SubprocessError):
        return
    commit = identity["commit"]
    if active == commit or "pending" in update.read(update.RECORD, {}):
        return
    from gi.repository import GLib
    try:
        accepted = notify_promotion(commit)
    except GLib.Error as error:
        print(f"Could not show the workbench notification: {error}", file=sys.stderr)
        return
    if accepted is not None:
        update.save(OFFERED, identity)
    if accepted:
        promote(config, commit)


def auto(enabled):
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        raise update.UpdateError("Automatic checks require your running user session.")
    if enabled:
        units = Path(os.environ.get("XDG_CONFIG_HOME", update.HOME / ".config")) / "systemd" / "user"
        for name in (TIMER, SERVICE):
            update.write(units / name, (update.ROOT / "core" / "daily" / name).read_text())
        update.run("systemctl", "--user", "daemon-reload", capture=False)
    update.run("systemctl", "--user", "enable" if enabled else "disable", "--now", TIMER, capture=False)
    print(f"Automatic workbench checks {'enabled' if enabled else 'disabled'}.")


def promote(config, requested, undo=False):
    update.REPO = CHECKOUT
    with update.lock(update.HOME):
        if undo:
            record = update.read(update.RECORD, {})
            pending = record.get("pending")
            if not (pending and pending.get("user_only") or not pending and record.get("current", {}).get("workbench")):
                raise update.UpdateError("There is no workbench promotion to undo.")
            update.apply({"channel": "workbench"}, "undo", user_only=True)
            return
        identity = identify(config, requested)
        commit = identity["commit"]
        if not is_ready(update.read(VERIFIED, {}), identity):
            raise update.UpdateError(f"Run bro dev daily check for {commit[:12]} before promoting it.")
        fetch(CHECKOUT, config["source"], commit)
        tree = git_at(CHECKOUT, "rev-parse", f"{commit}^{{tree}}").stdout.strip()
        if tree != identity["tree"]:
            raise update.UpdateError("The managed checkout does not have the verified Git tree.")
        update.apply({"channel": "workbench"}, None, verified_local=commit, user_only=True)


def build_parser():
    parser = argparse.ArgumentParser(prog="bro daily", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("setup", help="connect a private workbench").add_argument("--scratch", required=True, type=Path)
    checker = sub.add_parser("check", help="test the tracked commit without touching your desktop")
    checker.add_argument("commit", nargs="?")
    checker.add_argument("--force", action="store_true")
    checker.add_argument("--notify", action="store_true", help="offer to promote a verified commit in a desktop notification")
    sub.add_parser("promote", help="apply an exact tested commit").add_argument("commit", nargs="?")
    sub.add_parser("undo", help="restore the previous workbench desktop")
    sub.add_parser("status", help="show what is running and what has been tested")
    sub.add_parser("auto", help="schedule daily checks").add_argument("setting", choices=("on", "off"))
    return parser


def main():
    args = build_parser().parse_args()
    if args.action == "setup":
        setup(args.scratch.resolve())
        return
    config = checkout_config()
    if args.action == "check":
        identity = check(config, args.commit, args.force)
        if args.notify:
            offer_promotion(config, identity)
    elif args.action == "promote":
        promote(config, args.commit)
    elif args.action == "undo":
        promote(config, None, undo=True)
    elif args.action == "auto":
        auto(args.setting == "on")
    else:
        identity = identify(config)
        receipt = update.read(VERIFIED, {})
        target = identity["commit"]
        active = update.active_id()
        print(f"Running: {active or 'no release'}\nWorkbench: {target}")
        if is_ready(receipt, identity):
            print("Latest workbench commit is running." if active and target.startswith(active) else
                  "Ready to install. Run bro dev daily promote.")
        elif receipt.get("commit") == target and receipt.get("result") in {"running", "failed"}:
            print(f"Checks {receipt['result']}. Log: {receipt['log']}")
        else:
            print("Checks are due. Run bro dev daily check or wait for the daily check.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, update.UpdateError, KeyboardInterrupt) as error:
        sys.exit(f"bro daily: {error or 'Interrupted.'}")
