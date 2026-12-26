#!/usr/bin/python3 -IB
"""Peace Out's authenticated, same-root userspace restart and bounded fallback."""
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import select
import signal
import socket
import subprocess
import sys
import time

GUARD = "bros-soft-guard.service"
THEME = Path("/usr/share/sddm/themes/hyprbro/Main.qml")
LIMIT = 60
SHUTDOWN_LIMIT = 150
ERRORS = (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError)
ENV = {"PATH": "/usr/bin", "LANG": "C", "SYSTEMD_COLORS": "0",
       "SYSTEMCTL_SKIP_AUTO_KEXEC": "1", "SYSTEMCTL_SKIP_AUTO_SOFT_REBOOT": "1"}


def command(*args, timeout=4):
    return subprocess.run(args, text=True, check=True, env=ENV, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout).stdout.rstrip("\n")


def kernel_problem(modules, packages, boot):
    if not (modules / "pkgbase").is_file():
        return "BrOS cannot match the running kernel to its files. Choose Restart to reload it."
    # An ordinary in-place system or desktop update is fine. Kernel modules
    # and firmware, including out-of-tree graphics drivers, need a cold load.
    for path in packages.iterdir():
        if (re.match(r"(?:linux-cachyos(?:-lts)?-[0-9]|linux-firmware-|nvidia(?:-open)?(?:-dkms)?-[0-9]|"
                     r"(?:linux-cachyos(?:-lts)?-)?nvidia(?:-open)?-|.+-dkms-)", path.name)
                and path.stat().st_ctime > boot):
            return "A kernel, driver or firmware update is waiting. Choose Restart to load it."
    return ""


def sessions(uid=None):
    rows = json.loads(command("loginctl", "list-sessions", "--json=short"))
    if uid is not None and any(int(row["uid"]) >= 1000 and int(row["uid"]) != uid for row in rows):
        raise ValueError("Another person still has a session or services running. Let them finish first.")
    return [row for row in rows if row["class"] not in ("manager", "manager-early")]


def reboots():
    return int(command("systemctl", "show", "-p", "SoftRebootsCount", "--value"))


def invocation():
    value = command("systemctl", "show", "sddm.service", "-p", "InvocationID", "--value")
    if not re.fullmatch("[0-9a-f]{32}", value):
        raise ValueError("The sign-in service is unavailable.")
    return value


def blocked():
    # systemctl's explicit inhibitor check treats even the requesting
    # desktop as a different user from pkexec's root process. Enforce the
    # seat and shutdown inhibitors here before submitting as administrator.
    rows = json.loads(command("systemd-inhibit", "--json=short", "--list"))
    if not isinstance(rows, list):
        raise ValueError("Cannot check apps still working. Try again.")
    return any("shutdown" in row["what"].split(":") and row["mode"] != "delay" for row in rows)


def unsupported():
    """What this PC lacks for a Soft Reset at any time. Anyone may ask."""
    if os.path.lexists("/run/nextroot") or command("findmnt", "-n", "-o", "FSTYPE,FSROOT", "/").split() != ["btrfs", "/@"]:
        return "Soft Reset cannot switch system copies. Choose Restart to load the selected system."
    if command("findmnt", "-n", "-o", "FSTYPE,FSROOT", "/home").split() != ["btrfs", "/@home"]:
        return "BrOS cannot keep this home folder open. Choose Restart."
    if not Path("/usr/lib/systemd/system/soft-reboot.target").is_file():
        return "This system needs a full restart."
    try:
        if "bros-greeter-frame" not in THEME.read_text():
            return "BrOS cannot confirm the sign-in screen can open. Choose Restart."
        if command("/usr/lib/hyprbro/bros-signin", "get") != "on":
            return "Automatic sign-in is on. Turn on the login password before restarting softly."
    except (OSError, subprocess.SubprocessError):
        return "BrOS cannot confirm password sign-in. Check sign-in settings before trying again."
    return ""


def reason(uid, locks):
    """The single admission decision. Keep locks held through the request."""
    if problem := unsupported():
        return problem
    invocation()
    reboots()
    rows = sessions(uid)
    if (len(rows) != 1 or rows[0]["class"] != "user" or int(rows[0]["uid"]) != uid
            or rows[0].get("seat") != "seat0" or not re.fullmatch(r"[0-9]+", rows[0]["session"])
            or command("loginctl", "show-session", rows[0]["session"], "-p", "Active", "--value") != "yes"):
        return "BrOS needs one active desktop. Sign out of any other sessions and try again."
    if blocked():
        return "An app is blocking shutdown. Let it finish and try again."
    sys.path.insert(0, "/usr/lib/hyprbro/sign-in")
    import signin_check
    try:
        settled = signin_check.updates_clear(locks, first_start=True)
    except BlockingIOError:  # the updater holds its lock while it works
        settled = False
    if (not settled or signin_check.password_pending()
            or Path("/var/lib/pacman/db.lck").exists() or Path("/run/systemd/shutdown/scheduled").exists()
            or command("systemctl", "show", "-p", "SystemState", "--value") not in ("running", "degraded")):
        return "A system change is still in progress. Let it finish and try again."
    return pending_kernel()


def pending_kernel():
    boot = time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)
    return kernel_problem(Path("/usr/lib/modules") / os.uname().release, Path("/var/lib/pacman/local"), boot)


def drawn(since, greeter):
    # Match trusted journal fields, scoped by monotonic time because the
    # kernel boot ID and the greeter account survive more than one restart.
    rows = command("journalctl", "-b", "--quiet", "--no-pager", "-n", "8", "-o", "json",
                   "--grep=bros-greeter-frame|Fallback to embedded theme", f"_UID={greeter}",
                   "_EXE=/usr/bin/sddm-greeter-qt6")
    messages = [item["MESSAGE"] for item in map(json.loads, rows.splitlines())
                if int(item["__MONOTONIC_TIMESTAMP"]) > since]
    if any("bros-greeter-frame" in message for message in messages):
        return True
    # SDDM's embedded theme has no BrOS frame signal. Only in this case
    # accept the greeter handshake for this invocation as a fallback.
    return (any("Fallback to embedded theme" in message for message in messages)
            and "Message received from greeter: Connect" in command(
                "journalctl", "-b", "--quiet", "--no-pager", "-n", "100", "-o", "cat",
                "_SYSTEMD_INVOCATION_ID=" + invocation(), "_COMM=sddm"))


def wait_screen(remaining):
    # Use the existing Drop In renderer, including its console and framebuffer
    # ownership checks. Never switch away from a greeter or password prompt.
    import signin_check
    import recovery
    view = ("soft", remaining, (), 0)
    try:
        title, lines, _ = recovery.page(*view[:3])
        command("plymouth", "--ping", timeout=1)
        command("plymouth", "display-message", "--text=" + " ".join([title, *lines]), timeout=1)
        return
    except ERRORS:
        pass

    def idle():
        return (not signin_check.password_pending() and signin_check.sessions() == "empty"
                and signin_check.startup_console(""))

    if not idle():
        return
    try:
        if recovery.paint(idle, *view):
            return
    except (*ERRORS, ImportError):
        pass
    with open("/dev/tty1", "wb", buffering=0) as terminal:
        fd = terminal.fileno()
        if idle() and recovery.startup_tty(fd):
            terminal.write(recovery.text_frame(os.get_terminal_size(fd), *view))


def progress(remaining, child):
    # Never let a wedged display or a slow font loader delay recovery.
    if child and not os.waitpid(child, os.WNOHANG)[0]:
        return child
    pid = os.fork()
    if pid:
        return pid
    try:
        signal.alarm(4)
        wait_screen(remaining)
    finally:
        os._exit(0)


def boot_started(before):
    end = time.monotonic() + SHUTDOWN_LIMIT
    while time.monotonic() < end:
        time.sleep(1)
        try:
            if reboots() > before:
                return True
        except ERRORS:
            continue  # the bus goes away before the new manager takes over
    return False


def signed_in(since, greeter, password_pending):
    with ExitStack() as scope:
        return await_signin(since, greeter, password_pending, scope)


def await_signin(since, greeter, password_pending, scope):
    import signin_check
    cursor_hidden = False
    remaining = LIMIT
    last = time.monotonic()
    child = None
    next_frame = last
    while True:
        now = time.monotonic()
        elapsed, last = now - last, now
        try:
            if password_pending():
                time.sleep(1)
                last = time.monotonic()
                continue
        except OSError:
            pass
        remaining -= elapsed
        try:
            rows = sessions()
            if not rows and not cursor_hidden and signin_check.startup_console(""):
                signin_check.recovery.hide_retry_cursor(scope)
                cursor_hidden = True
            if any(row["class"].startswith("user") for row in rows):
                return True
            if (any(row["class"] == "greeter" and row.get("seat") == "seat0" for row in rows)
                    and drawn(since, greeter)):
                return True
        except ERRORS:
            pass
        if remaining <= 0:
            return False
        if now >= next_frame:
            try:
                child = progress(int(remaining + .999), child)
            except OSError:
                child = None
            next_frame = now + (1 if remaining < 10 or remaining > LIMIT - 10 else 5)
        time.sleep(1)


def guard():
    sys.path.insert(0, "/usr/lib/hyprbro/sign-in")
    import signin_check
    before = reboots()
    greeter = pwd.getpwnam("sddm").pw_uid
    since = time.monotonic_ns() // 1000
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.connect(os.environ["NOTIFY_SOCKET"].replace("@", "\0", 1))
        sock.sendall(b"READY=1")
    # An old login can remain listed throughout the shutdown of user@.
    if boot_started(before) and signed_in(since, greeter, signin_check.password_pending):
        return
    try:
        command("systemctl", "--no-block", "reboot")
    except ERRORS:
        pass
    # Even a timed-out call may already have started a clean shutdown.
    time.sleep(30)
    os.sync()
    command("systemctl", "--force", "--force", "reboot")


def restart_lock():
    fd = os.open("/run/bros-soft-restart.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    stream = os.fdopen(fd, "w")
    os.fchmod(fd, 0o600)
    return stream


def main(args):
    if os.geteuid() != 0:
        raise ValueError("Administrator approval is required.")
    if args == ["guard"] and os.getppid() == 1 and os.environ.get("NOTIFY_SOCKET"):
        return guard()
    uid = int(os.environ.get("PKEXEC_UID") or os.environ.get("SUDO_UID") or "0")
    if args != ["request"] or uid < 1000 or uid == 65534:
        raise ValueError("Request Soft Reset from your own desktop.")
    with ExitStack() as locks:
        lock = locks.enter_context(restart_lock())
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        problem = reason(uid, locks)
        if problem:
            raise ValueError(problem)
        if command("systemctl", "show", GUARD, "-p", "ActiveState", "--value") not in ("inactive", "failed"):
            raise ValueError("A restart check is already running.")
        print("ready", flush=True)
        if not select.select([0], [], [], 20)[0] or os.read(0, 1) != b"Y":
            return
        # A different seat, profile or system change may have appeared
        # while an application asked for confirmation.
        problem = reason(uid, locks)
        if problem:
            raise ValueError(problem)
        command("systemctl", "start", GUARD, timeout=15)
        try:
            command("systemctl", "--check-inhibitors=no", "--no-block", "soft-reboot", timeout=10)
        except subprocess.CalledProcessError:
            command("systemctl", "stop", GUARD)
            raise ValueError("The system refused the restart. Check for apps still working.") from None
        # Keep the signed updater locks until shutdown stops this session.
        time.sleep(SHUTDOWN_LIMIT)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (*ERRORS, ImportError) as exc:
        sys.exit(f"Soft Reset could not be confirmed. {exc if isinstance(exc, ValueError) else 'Check system status before trying again.'}")
