"""Verify a private workbench commit and promote it through the BrOS installer."""

import argparse
import os
import pwd
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roles
import update


CONFIG = update.CONFIG.parent / "workbench.json"
STATE = update.STATE.parent / "workbench"
CHECKOUT = STATE / "checkout"
VERIFIED = STATE / "verified.json"
OFFERED = STATE / "offered.json"
TIMER = update.WORKBENCH_TIMER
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


def ensure_scratch(scratch):
    # The workspace manager can retire the whole task directory between checks.
    # Never follow a replacement link or build inside another user's directory.
    if not scratch.is_absolute() or ".." in scratch.parts:
        raise update.UpdateError("Use an absolute workbench scratch path without '..'.")
    uid = os.getuid()
    for path in (*reversed(scratch.parents), scratch):
        try:
            info = path.lstat()
        except FileNotFoundError:
            path.mkdir(mode=0o700)
            info = path.lstat()
        shared = info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX
        # A read-only mount can hide its owner's UID in a user namespace.
        foreign = info.st_uid not in (0, uid) and not os.statvfs(path).f_flag & os.ST_RDONLY
        if not stat.S_ISDIR(info.st_mode) or foreign or shared:
            raise update.UpdateError(f"Unsafe workbench scratch directory: {path}. Use a private directory without links.")
    if info.st_uid != uid or info.st_mode & 0o022 or not os.access(scratch, os.W_OK | os.X_OK):
        raise update.UpdateError(f"Use a scratch directory writable by your account only: {scratch}.")


def setup(scratch):
    source = update.ROOT
    if not (source / ".git").exists() or source.stat().st_uid != os.getuid():
        raise update.UpdateError("Run bro dev daily setup from your private workbench checkout.")
    ref = git_at(source, "symbolic-ref", "HEAD").stdout.strip()
    if not ref.startswith("refs/heads/"):
        raise update.UpdateError("Choose a workbench branch before setup.")
    ensure_scratch(scratch)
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
    found = roles.provider("compositor")
    if not found:
        raise update.UpdateError("No package provides the compositor (hyprland or bros-halfpipe).")
    # Key kept as "hyprland" so receipts written before the role helper stay valid on a stock machine.
    return {"commit": commit, "tree": tree, "hyprland": f"{found.name} {found.version}",
            "components": installed()}


def installed():
    return update.installed_components()


def is_ready(receipt, identity):
    return receipt.get("result") == "passed" and all(receipt.get(key) == val for key, val in identity.items())


def prepare_check(source, workbench, identity, env, log):
    """Give history-dependent tests only the verified commit and its ancestors."""
    commit = identity["commit"]
    # No linked worktree, local-clone hardlinks, alternates or workbench
    # config. Do not run filters or hooks from the user's Git configuration.
    local = env | {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                   "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "file"}
    for args in (("init", "--quiet", "--template=", "--object-format=" + ("sha256" if len(commit) == 64 else "sha1")),
                 ("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
                  "--no-auto-maintenance", "--", workbench, commit),
                 ("switch", "--quiet", "--detach", commit)):
        subprocess.run(["git", "-C", source, "-c", "core.hooksPath=/dev/null", *args],
                       env=local, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=1200)
    actual = subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD", "HEAD^{tree}"],
                                     env=local, text=True, stderr=log).splitlines()
    if actual != [commit, identity["tree"]]:
        raise update.UpdateError("The verification checkout does not match the selected workbench commit.")


def check(config, requested, force):
    with update.lock(STATE):
        identity = identify(config, requested)
        commit = identity["commit"]
        if not force and is_ready(update.read(VERIFIED, {}), identity):
            print(f"Ready to promote {commit}. This exact commit already passed.")
            return identity
        scratch = Path(config["scratch"])
        ensure_scratch(scratch)
        log = scratch / "check.log"
        if log.is_symlink() or (log.exists() and (not log.is_file() or log.stat().st_nlink != 1)):
            raise update.UpdateError(f"Unsafe workbench log: {log}. Use a regular file without links.")
        receipt = {**identity, "result": "running", "log": str(log)}
        with log.open("w") as out, tempfile.TemporaryDirectory(prefix="verify-", dir=scratch) as temporary:
            update.save(VERIFIED, receipt)
            box = Path(temporary)
            source, home = box / "source", box / "home"
            source.mkdir(mode=0o700)
            home.mkdir(mode=0o700)
            print(f"Testing {commit}. Log: {log}", flush=True)
            try:
                env = {"HOME": str(home), "TMPDIR": str(box), "PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}
                prepare_check(source, config["source"], identity, env, out)
                update.check_tree(source, identity["components"], workbench=True)
                previous = update.RELEASE / update.active_id()
                additions = update.component_plan(source, identity["components"], previous=previous)
                if additions:
                    print("New desktop components: " + ", ".join(additions.values()), flush=True)
                # The running controller supplies the launcher, never the candidate.
                # A clean environment requests a fresh jail even inside another test.
                # testguard overlays source and binds its own .git read-only.
                guard = Path(__file__).resolve().parents[2] / "tools/testguard"
                if not box.resolve().is_relative_to(Path(pwd.getpwuid(os.getuid()).pw_dir)):
                    env["HYPRBRO_TEST_SCRATCH"] = str(box.resolve())
                for command in COMMANDS:
                    print("Running " + " ".join(command), file=out, flush=True)
                    subprocess.run(["nice", "-n", "10", guard, "run", *command], cwd=source,
                                   env=env, stdout=out, stderr=subprocess.STDOUT, timeout=5400, check=True)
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
            update.apply({"channel": "workbench"}, "undo", user_only=True, undo_to=requested)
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
    undo = sub.add_parser("undo", help="restore the previous workbench desktop")
    undo.add_argument("--to", metavar="COMMIT", help="select the full commit ID of the one previous desktop")
    sub.add_parser("status", help="show what is running and what has been tested")
    sub.add_parser("auto", help="schedule daily checks").add_argument("setting", choices=("on", "off"))
    return parser


def main():
    args = build_parser().parse_args()
    if args.action == "setup":
        setup(args.scratch.absolute())
        return
    config = checkout_config()
    if args.action == "check":
        identity = check(config, args.commit, args.force)
        if args.notify:
            offer_promotion(config, identity)
    elif args.action == "promote":
        promote(config, args.commit)
    elif args.action == "undo":
        promote(config, args.to, undo=True)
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
