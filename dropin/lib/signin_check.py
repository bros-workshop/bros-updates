#!/usr/bin/python3 -IB
"""BrOS startup sign-in check. A single bounded check of the first display manager.

A greeter, any login or an uncertain observation rules out a destructive action.
An active service alone is not proof that X opened its display.
"""
from contextlib import ExitStack
import ctypes
import fcntl
import json
import os
from pathlib import Path
import re
import select
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boot_target
import recovery

UNIT = "sddm.service"
RUNTIME = Path("/run/bros-sign-in")
LOG = Path("/var/log/bros-boot")
UPDATES = Path("/var/lib/bros-fixed-release")
RETRY_AFTER = 15
RETRY_LIMIT = 25
PROMPT_LIMIT = 120
ISSUE = Path("/run/issue.d/80-bros-sign-in.issue")
SAMPLE_ERRORS = (ValueError, OSError, subprocess.SubprocessError, KeyError, TypeError, IndexError)
# The boot loader's own count of starts that never got here. See start_record().
STARTS = boot_target._var("BrOSStart", boot_target._BROS)
COUNTED = boot_target._var("BrOSStartCounted", boot_target._BROS)
TRIED = boot_target._var("BrOSStartTried", boot_target._BROS)
RESTORE_POINTS = Path("/.snapshots")
SESSIONS = Path("/run/systemd/sessions")
SETTLED = 60
BRIEF = 10
UNPROVEN = "unproven-start"
NOTICE = {"retry": recovery.RETRY, "previous": recovery.PREVIOUS, "choices": recovery.TITLE}


def command(*args, timeout=2):
    return subprocess.run(args, check=True, text=True, encoding="utf-8", errors="replace",
                          env={"PATH": "/usr/bin", "LANG": "C", "SYSTEMD_COLORS": "0"},
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout).stdout.strip()


def write(path, text, public=False):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(text)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644 if public else 0o600)
            os.fsync(stream.fileno())
            os.replace(tmp, path)
            directory = os.open(path.parent, os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            tmp.unlink(missing_ok=True)


def private_directory(path, mode):
    path.mkdir(mode=mode, exist_ok=True)
    st = path.lstat()
    if st.st_uid or not stat.S_ISDIR(st.st_mode) or st.st_mode & 0o022:
        raise ValueError("Untrusted boot state directory")
    # The service umask is 077. The result and the tty greeting must still be
    # accessible, but incident records should be visible only to root.
    if stat.S_IMODE(st.st_mode) != mode and path != ISSUE.parent:
        path.chmod(mode)


@dataclass(frozen=True)
class Sample:
    kind: str
    invocation: str = ""
    pid: int = 0
    since: float = 0
    vt: int = 0

    @property
    def failed(self):
        return self.kind in ("stalled", "failed")


def unit():
    result = command("systemctl", "show", UNIT, "--property=LoadState,ActiveState,SubState,"
                     "InvocationID,MainPID,ControlGroup,ExecMainStartTimestampMonotonic,FreezerState,NRestarts")
    return dict(line.split("=", 1) for line in result.splitlines())


def sessions():
    rows = json.loads(command("loginctl", "list-sessions", "--json=short"))
    if not isinstance(rows, list):
        raise ValueError("Incomplete session list")
    greeter = False
    active = False
    for row in rows:
        cls = row["class"]
        if cls in ("manager", "manager-early"):
            continue
        if cls == "greeter" and row.get("seat") == "seat0":
            greeter = True
        elif cls in ("user", "user-early", "user-light") and row.get("seat") == "seat0":
            active = True
        else:
            # Includes SSH and sessions from other seats. Never restart or reboot.
            return "occupied"
    return "signed" if active else "greeter" if greeter else "empty"


def graphical_login():
    """A text login protects a session but cannot qualify a rescue image."""
    try:
        rows = json.loads(command("loginctl", "list-sessions", "--json=short"))
        for row in rows:
            if row["class"] not in ("user", "user-early", "user-light") or row.get("seat") != "seat0":
                continue
            session = row["session"]
            if not re.fullmatch("[0-9]+", session):
                continue
            props = command("loginctl", "show-session", session, "-p", "Seat", "-p", "Class",
                            "-p", "Type", "-p", "Service", "-p", "State", "-p", "Active")
            values = dict(line.split("=", 1) for line in props.splitlines())
            if (values["Seat"] == "seat0" and values["Class"] == row["class"]
                    and values["Type"] in ("x11", "wayland")
                    and values["Service"] in ("sddm", "sddm-autologin")
                    and values["Active"] == "yes" and values["State"] == "active"):
                return True
    except SAMPLE_ERRORS:
        pass
    return False


def password_pending():
    try:
        return any(p.name.startswith("ask.") for p in Path("/run/systemd/ask-password").iterdir())
    except FileNotFoundError:
        return False


def display_vt(log):
    displays = re.findall(r"^Using VT ([1-9][0-9]?)\s*$", log, re.M)
    return int(displays[-1]) if displays else 0


def startup_console(log):
    # A getty reading a password does not yet have a PAM session. Protect
    # the operator's terminal even before authentication succeeds.
    active = Path("/sys/class/tty/tty0/active").read_text().strip()
    number = display_vt(log)
    if active != "tty1" and (not number or active != f"tty{number}"):
        return False
    return command("systemctl", "show", f"getty@{active}.service",
                   "--property=ActiveState", "--value") == "inactive"


def processes(props):
    group = props["ControlGroup"]
    if group != "/system.slice/sddm.service":
        raise ValueError("Unexpected display manager group")
    contents = (Path("/sys/fs/cgroup") / group[1:] / "cgroup.procs").read_text()
    return {int(p): (Path("/proc") / p / "comm").read_text().strip() for p in contents.split()}


def messages(invocation, pid):
    return command("journalctl", "--boot", "--no-pager", "--quiet", "--output=cat", "--lines=100",
                   "_SYSTEMD_INVOCATION_ID=" + invocation, "_PID=" + str(pid), "_COMM=sddm")


def sample():
    try:
        if password_pending():
            return Sample("prompt")
        users = sessions()
        if users in ("signed", "occupied"):
            return Sample(users)
        props = unit()
        if props["LoadState"] != "loaded":
            return Sample("unknown")
        pid = int(props["MainPID"])
        state, sub = props["ActiveState"], props["SubState"]
        ident = props["InvocationID"]
        since = int(props["ExecMainStartTimestampMonotonic"]) / 1_000_000
        if since <= 0 or not re.fullmatch("[a-f0-9]{32}", ident) or not int(ident, 16):
            return Sample("unknown")
        if state == "failed" and sub == "failed" and not pid and users == "empty":
            if not startup_console(""):
                return Sample("busy")
            if not props["ControlGroup"] or not processes(props):
                return Sample("failed", ident, 0, since)
        if state != "active" or sub != "running" or pid < 2:
            return Sample("waiting")
        log = messages(ident, pid)
        if users == "greeter":
            return Sample("ready" if "Message received from greeter: Connect" in log else "busy")
        # A previous greeter in this invocation means a login, logout, or VT
        # switch may be in flight. This is a startup guard, never a watchdog.
        if any(s in log for s in ("Display server started.", "Greeter starting",
                                  "Message received from greeter", "Session started",
                                  "Authentication", "Autologin")):
            return Sample("busy")
        if "Display server starting..." not in log or " -displayfd " not in log:
            return Sample("unknown")
        if not startup_console(log):
            return Sample("busy")
        names = processes(props)
        if names.get(pid) != "sddm" or not set(names.values()) <= {"sddm", "X", "Xorg"}:
            return Sample("busy")
        if names == {pid: "sddm"} and "Could not start Display server on vt" in log:
            return Sample("stalled", ident, pid, since, display_vt(log))
        if not any(name in ("X", "Xorg") for name in names.values()):
            return Sample("waiting")
        return Sample("stalled", ident, pid, since, display_vt(log))
    except SAMPLE_ERRORS:
        return Sample("unknown")


def present(path):
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def update_record(name, limit=16384):
    # Like the updater, require a private, root-owned file and reject
    # duplicate keys. main() checks euid before reading any boot state.
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Ambiguous update record")
        return obj

    path = UPDATES / name
    st = path.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid()
            or st.st_mode & 0o077 or st.st_size > limit):
        raise ValueError("Untrusted update record")
    data = json.loads(path.read_bytes(), object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError("Malformed update record")
    return data


def completed_legacy(journal):
    # The legacy bootstrap keeps its authorization for Undo. Factory setup
    # removes its own marker at finish. An active package journal alone
    # does not prove that the desktop controller finished the handoff.
    auth = update_record("pending.json")
    fields = {"channel", "tag", "commit", "selected", "sequence", "recovery", "pacman_conf_sha256"}
    if "factory" in auth:
        fields.update(("factory", "predecessor"))
        if not all(re.fullmatch("[0-9a-f]{40}", auth[key]) for key in ("factory", "predecessor")):
            return False
    if (set(auth) != fields or auth["channel"] != "stable"
            or type(auth["sequence"]) is not int or auth["sequence"] < 1
            or not re.fullmatch(r"v[0-9]+(?:\.[0-9]+){2}", auth["tag"])
            or not re.fullmatch("[0-9a-f]{40}", auth["commit"])
            or not re.fullmatch("[0-9a-f]{64}", auth["recovery"])
            or not re.fullmatch("[0-9a-f]{64}", auth["pacman_conf_sha256"])
            or auth["selected"] != [k for k in ("nvidia", "steam", "welcome") if k in auth["selected"]]
            or journal["authorization"] != auth or type(journal["authorization"]["sequence"]) is not int):
        return False
    controller = update_record("legacy-controller.json", 32 << 20)
    plan = update_record("recovery-plan.json")
    return (controller.get("complete") is True and controller["factory"] == auth.get("factory")
            and plan["recovery"] == auth["recovery"]
            and re.fullmatch("[0-9a-f]{40}", plan["predecessor"]) is not None
            and plan["predecessor"] == controller["predecessor"] == auth.get("predecessor", plan["predecessor"])
            and re.fullmatch("[1-9][0-9]*", plan["snapshot"]) is not None
            and plan["snapshot"] == controller["snapshot"]
            and type(plan["uid"]) is type(controller["uid"]) is int and plan["uid"] == controller["uid"] > 0)


def first_start_ready():
    """An update that is fully in keeps its marker for its first start. The updater's own runtime judges it."""
    program = UPDATES / "promotion-runtime/core/lib/promotion_recovery.py"
    return subprocess.run(["/usr/bin/python3", "-IB", program, "may-soft-reset"], env={"PATH": "/usr/bin", "LANG": "C"},
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=20).returncode == 0


def updates_clear(locks, *, first_start=False):
    """No update is under way. FIRST_START also allows one that only waits for the start being asked for."""
    if not present(UPDATES):
        return True
    st = UPDATES.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077:
        return False
    pending = present(UPDATES / "pending.json")
    # Observe in the bootstrap's lock order. Never create or wait for locks.
    for name in ("legacy-activate.lock", "apply.lock"):
        path = UPDATES / name
        if pending or present(path):
            if not stat.S_ISREG(path.lstat().st_mode):
                return False
            stream = locks.enter_context(path.open("rb"))
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
    if pending != present(UPDATES / "pending.json"):
        return False
    if present(UPDATES / "promotion.json") and not (first_start and first_start_ready()):
        return False
    if not present(UPDATES / "journal.json"):
        return not pending
    journal = update_record("journal.json", 64 << 20)
    return journal["phase"] in ("active", "restored") and (not pending or completed_legacy(journal))


def can_restart_machine(locks=None):
    # A manual restart holds the updater locks through submission to logind.
    if locks is None:
        with ExitStack() as scope:
            return can_restart_machine(scope)
    try:
        return (updates_clear(locks) and not present(Path("/var/lib/pacman/db.lck"))
                and not present(Path("/run/systemd/shutdown/scheduled"))
                and command("systemctl", "show", "--property=SystemState", "--value") in ("running", "degraded")
                and not password_pending() and sessions() == "empty")
    except (*SAMPLE_ERRORS, RecursionError):
        return False


def recovery_text(vt, restart=True):
    return recovery.greeting(vt, boot_target.menu_choices(), restart)


def tell(stage, vt=0):
    print(NOTICE[stage], flush=True)
    message = "\nBrOS    " + NOTICE[stage] + "\n"
    if stage == "choices":
        restart = can_restart_machine()
        message = recovery_text(vt, restart)
        try:
            private_directory(ISSUE.parent, 0o755)
            write(ISSUE, message, public=True)
        except SAMPLE_ERRORS:
            pass
        # The full greeting belongs only on the rescue getty.
        message = "\n" + recovery.TITLE + " " + recovery.SAFE + "\n" + (recovery.REBOOT if restart else recovery.BLOCKED) + "\n"
    # Do not wait for a graphics stack which may not have started.
    try:
        fd = os.open("/dev/console", os.O_WRONLY | os.O_NONBLOCK | os.O_NOCTTY)
        try:
            os.write(fd, message.encode())
        finally:
            os.close(fd)
    except OSError:
        pass


def process_state(pid):
    return (Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[0]


def retry(expected):
    # Systemd refuses restart jobs on frozen cgroups. For the final race
    # check, briefly hold only the pre-greeter SDDM main process. A pidfd
    # cannot target a new process if this PID is reused. The service stop
    # itself sends SIGCONT, and every abort must release our own hold.
    if not expected.failed or sample() != expected:
        return False
    handle = None
    held = False
    try:
        if expected.pid:
            handle = os.pidfd_open(expected.pid)
            props = unit()
            if (props["FreezerState"] != "running" or props["InvocationID"] != expected.invocation
                    or int(props["MainPID"]) != expected.pid or process_state(expected.pid) not in ("R", "S")
                    or sample() != expected):
                return False
            signal.pidfd_send_signal(handle, signal.SIGSTOP)
            held = True
            for _ in range(10):
                if process_state(expected.pid) == "T":
                    break
                time.sleep(.02)
            else:
                return False
        if sample() != expected:
            return False
        try:
            command("plymouth", "quit")
        except SAMPLE_ERRORS:
            pass  # normally already gone
        if sample() != expected:
            return False
        if expected.kind == "failed":
            command("systemctl", "reset-failed", UNIT)
            if (sessions() != "empty" or password_pending() or unit()["ActiveState"] != "inactive"
                    or not startup_console("")):
                return False
            command("systemctl", "--no-block", "start", UNIT)
        else:
            if int(props.get("NRestarts", 0)) > 0:
                command("systemctl", "reset-failed", UNIT)
                if sample() != expected:
                    return False
            if process_state(expected.pid) != "T":
                return False
            command("systemctl", "--no-block", "restart", UNIT)
            # Let the stop job take ownership before releasing a pending
            # hold. If rejected, never issue a second restart.
            for _ in range(15):
                props = unit()
                if props["InvocationID"] != expected.invocation or props["ActiveState"] != "active":
                    break
                time.sleep(.02)
            else:
                return False
        return True
    finally:
        if held:
            try:
                signal.pidfd_send_signal(handle, signal.SIGCONT)
            except ProcessLookupError:
                pass
        if handle is not None:
            os.close(handle)


def frame(expected, view, selected=0, reason="twice", choices=(False, False)):
    # Keep font loading, PNG decoding and driver I/O outside the guard.
    # A renderer never reads keys, changes modes or issues a reboot.
    pid = os.fork()
    if pid == 0:
        try:
            signal.alarm(3)
            ok = recovery.paint(lambda: sample() == expected, view, reason, choices, selected)
            os._exit(0 if ok else 1)
        except Exception as error:
            print("Recovery frame unavailable:", error, file=sys.stderr, flush=True)
            os._exit(1)
    return pid


def draw_frame(*args):
    pid = frame(*args)
    try:
        handle = os.pidfd_open(pid)
        try:
            if select.select([handle], [], [], 2.5)[0]:
                status = os.waitpid(pid, 0)[1]
                if os.WIFSIGNALED(status):
                    print("Recovery renderer stopped by signal", os.WTERMSIG(status), flush=True)
                return status == 0
            print("Recovery renderer exceeded 2.5 seconds", flush=True)
        finally:
            os.close(handle)
    except OSError as error:
        print("Unable to monitor recovery renderer:", error, flush=True)
    # The unreaped child's PID cannot be reused. Don't wait on a wedged GPU.
    os.kill(pid, signal.SIGKILL)
    os.waitpid(pid, os.WNOHANG)
    return False


def show_menu(expected, reason):
    choices = boot_target.menu_choices()
    graphics = True

    def valid():
        return sample() == expected and recovery.ACTIVE.read_text().strip() == "tty1"

    def draw(terminal, view, selected):
        nonlocal graphics
        if graphics:
            try:
                if draw_frame(expected, view, selected, reason, choices):
                    return True
            except SAMPLE_ERRORS as error:
                print("Unable to draw recovery screen:", error, flush=True)
            if not valid():
                return False
            # Force deferred fbcon takeover with real text before loading
            # the large font. Leave those choices visible even if it fails.
            terminal.write(recovery.text_frame(os.get_terminal_size(terminal.fileno()),
                                               view, reason, choices, selected))
            larger_font("1")
            graphics = False
        if not valid() or not recovery.startup_tty(terminal):
            return False
        size = os.get_terminal_size(terminal.fileno())
        terminal.write(recovery.text_frame(size, view, reason, choices, selected))
        return True

    # If X stalled on its own VT, return only to an unused startup console.
    if not valid():
        if (expected.vt == 1 or command("systemctl", "show", "getty@tty1.service",
                "--property=ActiveState", "--value") != "inactive" or sample() != expected):
            return False
        command("chvt", "1")
    while True:
        view = "home" if can_restart_machine() else "hold"
        action = recovery.menu(valid, draw, reason, choices, view)
        if action == "yield":
            return True
        if action not in ("restart", "boot"):
            return False
        if action == "boot" and boot_target.menu_choices() != choices:
            return False
        with ExitStack() as locks:
            if can_restart_machine(locks) and valid():
                try:
                    # The menu has to be there for someone who asked to choose.
                    menu = ("--boot-loader-menu=30",) if action == "boot" else ()
                    command("systemctl", "--no-block", "--check-inhibitors=yes", *menu, "reboot", timeout=4)
                    return True
                except SAMPLE_ERRORS:
                    pass
        if not valid():
            return True
        response = recovery.menu(valid, draw, reason, choices, view="blocked")
        if response != "back":
            return response == "yield"


def larger_font(terminal):
    path = "/dev/tty" + terminal
    try:
        with open(path, "rb", buffering=0) as stream:
            cols, rows = os.get_terminal_size(stream.fileno())
        if cols >= 140 and rows >= 46:
            command("setfont", "-C", path, "latarcyrheb-sun32", timeout=1)
    except SAMPLE_ERRORS as error:
        print("Keeping console font:", error, flush=True)


def console(expected, reason="twice"):
    if not expected.failed or sample() != expected:
        return
    # Keep the diagnostic in the journal available from More.
    detail = {
        "twice": "sign-in failed on the second attempt",
        "incomplete": "could not confirm a safe retry",
        "previous": "previous recovery already attempted",
        "manual": "sign-in still unavailable after restart",
    }
    print("BrOS sign-in recovery:", detail[reason], expected.kind, flush=True)
    try:
        if show_menu(expected, reason):
            return
    except (*SAMPLE_ERRORS, recovery.termios.error) as error:
        print("Using text sign-in:", error, file=sys.stderr, flush=True)
    if sample() != expected:
        return
    tell("choices", expected.vt)
    if sample() != expected:
        return
    # The installed default is VT 2. A custom SDDM on VT 3 must not
    # compete with a text login on the same terminal.
    terminal = "4" if expected.vt == 3 else "3"
    service = f"getty@tty{terminal}.service"
    inactive = command("systemctl", "show", service, "--property=ActiveState", "--value") == "inactive"
    if sample() != expected:
        return
    command("systemctl", "--no-block", "start", service)
    # A getty deallocates its VT at startup, resetting the font. Wait for
    # the new agetty on the *inactive* terminal before scaling it.
    if inactive:
        for _ in range(10):
            pid = command("systemctl", "show", service, "--property=MainPID", "--value")
            if pid.isdecimal() and int(pid) > 1:
                if sample() == expected:
                    larger_font(terminal)
                break
            time.sleep(.05)
    if sample() == expected:
        command("chvt", terminal)


def attempt_previous(expected, target, save):
    if (not expected.failed or not target or not boot_target.rescue_supported(target)
            or not can_restart_machine() or sample() != expected):
        return False
    # Commit the one-attempt budget before touching firmware. Never try a
    # second target, including across a reboot or an interrupted operation.
    save("trying-previous", target)
    armed = boot_target.arm_once(target)
    if not armed:
        return False
    try:
        tell("previous")
        time.sleep(3)
        if can_restart_machine() and sample() == expected:
            command("systemctl", "--no-block", "--check-inhibitors=yes", "reboot", timeout=4)
            return True
    except SAMPLE_ERRORS:
        pass
    boot_target.disarm_owned(target)
    return False


def wait_for_result(*, previous=None):
    """Wait relative to SDDM startup, pausing for password requests.

    On retry require a fresh invocation. No amount of waiting converts
    incomplete evidence into permission to interrupt a login.
    """
    with ExitStack() as scope:
        return observe_result(previous, scope)


def observe_result(previous, scope):
    start = time.monotonic()
    deadline = start + (RETRY_LIMIT if previous else RETRY_AFTER + 5)
    stable = None
    observed_at = 0
    quiet_after = 0
    retry_frame = None
    second_invocation = None
    while time.monotonic() <= deadline:
        if retry_frame and os.waitpid(retry_frame, os.WNOHANG)[0]:
            retry_frame = None
        observation = sample()
        now = time.monotonic()
        if observation.kind in ("signed", "ready", "occupied"):
            return observation
        if observation.kind == "prompt":
            if now - start > PROMPT_LIMIT:
                return observation
            stable = None
            quiet_after = now + RETRY_AFTER
            deadline = max(deadline, quiet_after + 3)
        elif observation.failed and observation.invocation != previous:
            if previous and not second_invocation:
                second_invocation = observation.invocation
                # The retry has already been accepted. A single best-effort
                # frame cannot delay the restart or take over the new display.
                try:
                    recovery.hide_retry_cursor(scope)
                    retry_frame = frame(observation, "retry")
                except OSError:
                    pass
                deadline = max(deadline, min(observation.since, now) + RETRY_AFTER + 3)
            if second_invocation and observation.invocation != second_invocation:
                return Sample("unknown")
            if observation != stable:
                stable, observed_at = observation, now
            elif now >= max(observation.since + RETRY_AFTER, observed_at + 1, quiet_after):
                return observation
        else:
            stable = None
        time.sleep(1 if now - start < 3 else 2)
    return Sample("unknown")


def clear_start(signed_in=False):
    """The start's last picture and text never show again once sign-in is up. A nicety: it can't stop the check."""
    try:
        # A text login on startup's own console keeps its words.
        recovery.clear_start(signed_in and command("systemctl", "show", "getty@tty1.service",
                                                   "--property=ActiveState", "--value") == "inactive")
    except SAMPLE_ERRORS as error:
        print("The start's last picture is still there:", error, flush=True)


def same_system(current, tried):
    if not current or not tried:
        return False
    return {k: v for k, v in current.items() if k != "boot"} == {
        k: v for k, v in tried.items() if k != "boot"}


def check(boot, state, persist, report, soft_count=0):
    """Run once per boot with an injectable store. Protect the reboot budget
    across boots, including a boot into an older snapshot's overlay.
    """
    if state.get("boot") == boot and state.get("soft_count", 0) == soft_count:
        return "already-checked"
    previous = state.get("phase", "")
    attempted = state.get("target")
    good = state.get("good", [])
    if not isinstance(good, list) or len(good) > 4:
        raise ValueError("Invalid sign-in history")
    info = {"boot": boot, "soft_count": soft_count, "phase": "pending", "good": good, "target": attempted}
    # A restart selected here (including Ctrl+Alt+Delete at the fallback)
    # continues the same incident. Only a working sign-in restores the retry.
    spent = state.get("retry_spent") is True
    if spent:
        info["retry_spent"] = True

    def save(stage, target=None):
        if stage == "choices":
            info["retry_spent"] = True
        elif stage == "ready":
            info.pop("retry_spent", None)
        info["phase"] = stage
        if target:
            info["target"] = target
        persist(info)

    save("pending")
    current = wait_for_result()
    retried = False
    first = current.invocation
    if current.failed and not attempted and not spent:
        save("retry")
        tell("retry")
        try:
            retried = retry(current)
        except SAMPLE_ERRORS:
            retried = False
        if retried:
            current = wait_for_result(previous=current.invocation)
        else:
            current = sample()
            # Including an aborted retry, never escalate a first failure.
            if current.failed:
                save("choices")
                console(current, "incomplete")
                return "choices"

    if current.kind == "signed" and not graphical_login():
        save("observed-signed")
        return "signed"
    if current.kind in ("signed", "ready"):
        clear_start(True)
        # Verification is optional. A snapshot we cannot measure will
        # never be offered automatically, even if its greeter just worked.
        proof = boot_target.current_target()
        if attempted and same_system(proof, attempted):
            outcome = "previous"
        elif retried:
            outcome = "retried"
        elif previous in ("choices", "retry", "trying-previous") or attempted:
            outcome = "manual"
        elif previous == "pending" or (second_try() and not soft_count):
            outcome = "interrupted"
        else:
            outcome = "ready"
        # A working snapshot is a rescue, not proof that the usual boot
        # works. Keep the one-attempt budget spent across another cold boot,
        # even after a full login on that snapshot. Unknown roots also veto
        # rearming. A verified desktop on the original root can reset it.
        save("ready")
        if outcome != "ready":
            report(outcome)
        snapshot = proof and proof.get("snapshot")
        normal = (attempted and proof and proof.get("snapshot", False) is None
                  and all(proof.get(k) and proof[k] == attempted.get(k)
                          for k in ("fs", "esp", "machine")))
        # The service runs independently of startup. On an ordinary boot
        # there is no login to observe unless a previous rescue is pending.
        if (snapshot or normal) and proof.get("boot") == boot:
            for _ in range(45):
                if graphical_login():
                    if snapshot:
                        info["good"] = [proof] + [p for p in good if p.get("entry") != proof["entry"]][:3]
                    else:
                        info["target"] = None
                    save("ready")
                    break
                time.sleep(2)
        return outcome

    if current.failed:
        if retried and not attempted:
            target = boot_target.choose_target(good) if good else None
            if attempt_previous(current, target, save):
                return "trying-previous"
        save("choices")
        if attempted:
            console(current, "previous")
        elif spent:
            console(current, "manual")
        else:
            console(current)
        return "choices"
    if retried and current.kind == "unknown":
        # The restart job may have been accepted without ever replacing the
        # stalled invocation. It is not a failed second launch. Offer a console
        # only when fresh evidence still proves the original X is stalled.
        late = sample()
        if late.failed and late.invocation == first:
            save("choices")
            console(late, "incomplete")
            return "choices"
    # Never treat unknown, an active login or a long unlock prompt as a hang.
    save("observed-" + current.kind)
    return current.kind


def variable(path):
    """What a firmware variable holds, without its attributes. Empty when there is none."""
    try:
        return path.read_bytes()[4:]
    except FileNotFoundError:
        return b""


def misses():
    """How many starts in a row did not get here, this one included. None without a record."""
    data = variable(STARTS)
    return data[0] if len(data) in (1, 5) else None


def second_try():
    """The loader started the normal system once more after a start that failed."""
    return variable(TRIED) == b"\2"


def newest_restore_point():
    """The highest restore point number now. None when it can't be told.

    The first one after a good start is taken before anything changes, so its
    number names the system that started well. The loader goes back to it.
    """
    try:
        return max((int(p.name) for p in RESTORE_POINTS.iterdir() if re.fullmatch("[0-9]{1,9}", p.name)), default=0)
    except OSError:
        return None


def recorded_restore_point():
    data = variable(STARTS)
    return struct.unpack("<xI", data)[0] if len(data) == 5 else None


def write_record(count, point=None, *, new_loader=False):
    """Set the loader's record, creating it the first time."""
    record = bytes([count])
    if point is not None and (new_loader or variable(COUNTED) >= b"\2"):  # an older loader reads one byte only
        record += struct.pack("<I", point)
    if variable(STARTS) == record:
        return
    if STARTS.exists():
        fd = os.open(STARTS, os.O_RDONLY | os.O_CLOEXEC)
        try:
            # efivarfs guards every variable with the immutable flag.
            flags = bytearray(4)
            fcntl.ioctl(fd, 0x80086601, flags)
            value = int.from_bytes(flags, sys.byteorder)
            if value & 0x10:
                fcntl.ioctl(fd, 0x40086602, (value & ~0x10).to_bytes(4, sys.byteorder))
        finally:
            os.close(fd)
    fd = os.open(STARTS, os.O_WRONLY | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        os.write(fd, b"\x07\0\0\0" + record)
    finally:
        os.close(fd)


def good_start(point=None):
    write_record(0, point)
    (LOG / UNPROVEN).unlink(missing_ok=True)
    print("BrOS start recorded as good", flush=True)


def updated(point):
    """An update put its loader in. Its first start has to count too, and no start has written the record yet.

    The system that ran the update started well, and POINT holds it. A record with a number came from a good start
    and names that system or an earlier one that worked, so it stays.
    """
    if recorded_restore_point() is None:
        write_record(0, point - 1, new_loader=True)


def session_events(scope):
    """A descriptor that wakes when a login starts, ends or changes. Nothing polls."""
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1")
    scope.callback(os.close, fd)
    if libc.inotify_add_watch(fd, os.fsencode(SESSIONS), 0x80 | 0x100 | 0x200) < 0:
        raise OSError(ctypes.get_errno(), "inotify_add_watch")
    return fd


def start_record(ready, newest=None):
    """Tell the boot loader when this start turned out well.

    The loader adds one to its record before it starts BrOS and shows the
    startup menu by itself while the record is above 0. A desktop that stays
    for a minute proves the start, and only that moves the restore point
    number. An orderly shutdown from the sign-in screen or from a desktop that
    did not end at once clears the count.

    A cut of power once sign-in is up says nothing about the system, but a
    desktop that hangs looks the same from here. So the count is cleared at
    sign-in as well. If the start before this one ended like that too, both
    count instead, and after two failed starts the loader goes back. A desktop
    that falls back to sign-in within seconds puts the count back.
    """
    count = misses()
    if count == 0 or (count is not None and not COUNTED.exists()):
        return  # already good, or a copy the person picked from the menu
    if "/.snapshots/" in Path("/proc/cmdline").read_text():
        return
    with ExitStack() as scope:
        wake, told = os.pipe2(os.O_CLOEXEC | os.O_NONBLOCK)
        scope.callback(os.close, wake)
        scope.callback(os.close, told)
        scope.callback(signal.signal, signal.SIGTERM, signal.signal(signal.SIGTERM, lambda *_: None))
        scope.callback(signal.set_wakeup_fd, signal.set_wakeup_fd(told))
        events = session_events(scope)
        good, since, settled = ready, None, False
        point = recorded_restore_point()
        doubt = ready and bool(count) and not (LOG / UNPROVEN).exists()
        if doubt:
            write(LOG / UNPROVEN, "")
            write_record(0, point)
        elif ready and count == 1:
            write_record(2, point)
        while True:
            now = time.monotonic()
            if graphical_login():
                since = now if since is None else since
            elif since is not None:
                good, since = now - since >= BRIEF, None
                if doubt and not good:
                    write_record(count, point)
            if since is not None and now - since >= SETTLED:
                good = settled = True
                break
            woken = select.select([wake, events], [], [], None if since is None else SETTLED - (now - since))[0]
            if wake in woken:
                if since is not None:
                    good = time.monotonic() - since >= BRIEF
                break
            if events in woken:
                time.sleep(.3)  # logind rewrites a session file a few times in a row
                os.read(events, 65536)
        if good:
            good_start(newest if settled else point)


def main():
    if not os.geteuid() and sys.argv[1:] == ["kept"]:
        # The copy that is running becomes the normal system, so the next
        # start is an ordinary one. It has to prove itself before BrOS goes
        # back to anything again.
        if STARTS.exists():
            good_start()
        return 0
    if not os.geteuid() and sys.argv[1:2] == ["updated"] and len(sys.argv) == 3:
        updated(int(sys.argv[2]))
        return 0
    if os.geteuid() or len(sys.argv) != 1:
        return 64
    clear_start()  # the splash has just gone, and sign-in takes a moment to draw
    boot = str(uuid.UUID(Path("/proc/sys/kernel/random/boot_id").read_text().strip()))
    # Keep the kernel UUID intact for last-known-good snapshot matching.
    count = int(command("systemctl", "show", "-p", "SoftRebootsCount", "--value") or "0")
    cycle = f"{boot}/{count}"
    # Before anyone can sign in and change something. A soft start says nothing
    # about a cold one, so it leaves the number as it is.
    newest = recorded_restore_point() if count else newest_restore_point()
    private_directory(RUNTIME, 0o755)
    lock = os.open(RUNTIME, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        marker = RUNTIME / "checked"
        if marker.exists() and marker.read_text().strip() == cycle:
            return 0
        for name in ("finished", "result"):
            (RUNTIME / name).unlink(missing_ok=True)
        write(marker, cycle)
        private_directory(LOG, 0o700)
        path = LOG / "sign-in.json"
        try:
            if not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_size > 32768:
                raise ValueError("Invalid sign-in history")
            state = json.loads(path.read_bytes())
            if not isinstance(state, dict):
                raise ValueError("Invalid sign-in history")
            if (not isinstance(state.get("good", []), list)
                    or any(not isinstance(p, dict) for p in state.get("good", []))
                    or not isinstance(state.get("target"), (dict, type(None)))):
                raise ValueError("Invalid sign-in history")
        except FileNotFoundError:
            state = {}

        def persist(data):
            write(path, json.dumps(data, sort_keys=True) + "\n")

        def report(result):
            write(RUNTIME / "result", result + "\n", public=True)

        result = check(boot, state, persist, report, count)
        write(RUNTIME / "finished", "", public=True)
        print("BrOS sign-in check:", result, flush=True)
        if result != "trying-previous":
            start_record(result in ("ready", "retried", "manual", "interrupted", "signed"), newest)
        return 0
    finally:
        os.close(lock)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SAMPLE_ERRORS as error:
        print("Sign-in check stopped without forcing a restart:", error, file=sys.stderr)
        sys.exit(1)
