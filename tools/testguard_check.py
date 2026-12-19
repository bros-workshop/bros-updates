"""Shared test guard for hyprbro: fail closed outside a disposable test home.

Stdlib only. The shell twin is tools/testguard.sh; keep the two in step.
"""
import fnmatch
import os
import pwd
import re
import shutil
import stat
import subprocess
import sys
import tempfile

STAMP = ".hyprbro-test-sandbox"
REQUIRED = ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME",
            "XDG_CACHE_HOME", "XDG_RUNTIME_DIR")
RUNTIME_VAR = "HYPRBRO_TEST_RUNTIME"
EXEMPT = ("HYPRBRO_ROOT", "HYPRBRO_TEST_SANDBOX", "HYPRBRO_REPO", RUNTIME_VAR)
MESSAGE = ("hyprbro test guard: refusing to run outside a disposable home "
           "({var}={value}); run it as: tools/testguard run <command...>")

ENTRY_DIR = re.compile(r"(^|/)tests?/")
ENTRY_DIRECT = re.compile(r"(^|/)tests?/[^/]+\.(sh|py)$")
ENTRY_NAMES = ("test_*.py", "*_test.sh", "*-test.sh", "run_tests.sh", "run-*.sh")
HELPER_NAMES = ("lib.sh", "conftest.py", "__init__.py")
HELPER_PATTERNS = ("*-lib.sh", "*_lib.sh")
EXCLUDED = (re.compile(r"(^|/)tests/out/"),
            re.compile(r"(^|/)tools/public-files/"),
            re.compile(r"(^|/)\.github/"))
OPT_OUT = b"testguard: not-an-entry-point"
MAKE_TEST_TARGET = re.compile(r"^(test[\w.-]*)\s*::?(?!=)", re.M)


def _inside(path, root):
    prefix = root if root.endswith(os.sep) else root + os.sep
    return path == root or path.startswith(prefix)


def _real_home():
    try:
        return os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return None


def _within(value, sandbox):
    if not value.startswith("/"):
        return False
    return _inside(os.path.realpath(value), sandbox)


def _read_regular(path):
    """Text of path when it is a regular file (never a symlink), else None."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return None


def _stamp_is(path, sb):
    """True when path holds the stamp file whose content is the sandbox sb."""
    text = _read_regular(os.path.join(path, STAMP))
    return text is not None and text.rstrip("\n") == sb


def _stamped_runtime(rt, sb):
    """True when rt is an absolute directory stamped with the sandbox sb."""
    if not rt.startswith("/") or not os.path.isdir(rt):
        return False
    real = os.path.realpath(rt)
    return real != os.sep and _stamp_is(real, sb)


def _runtime_ok(value, sb, rt):
    """XDG_RUNTIME_DIR sits in the sandbox or inside the stamped short runtime dir."""
    if _within(value, sb):
        return True
    return bool(rt) and _within(value, os.path.realpath(rt))


def violation(env):
    """Return (VAR, value) for the first failed rule, or None when valid."""
    raw = env.get("HYPRBRO_TEST_SANDBOX", "")
    bad = ("HYPRBRO_TEST_SANDBOX", raw)
    if not raw.startswith("/") or not os.path.isdir(raw):
        return bad
    sb = os.path.realpath(raw)
    if sb == os.sep or not _stamp_is(sb, sb):
        return bad
    home = _real_home()
    if home is None or _inside(sb, home):
        return bad
    rt = env.get(RUNTIME_VAR, "")
    if rt and not _stamped_runtime(rt, sb):
        return (RUNTIME_VAR, rt)
    for name in REQUIRED:
        value = env.get(name, "")
        ok = _runtime_ok(value, sb, rt) if name == "XDG_RUNTIME_DIR" else _within(value, sb)
        if not ok:
            return (name, value)
    for name in sorted(env):
        if not name.startswith("HYPRBRO_") or name in EXEMPT:
            continue
        if name.endswith(("_BIN", "_EXE")):
            continue
        value = env[name]
        if value.startswith("/") and not _within(value, sb):
            return (name, value)
    return None


def restore_child(env):
    """Recover only omitted values after env -i. The caller still validates every path and jail."""
    if "HYPRBRO_TEST_SANDBOX" in env:
        return
    lines = (_read_regular(JAIL_MARKER) or "").splitlines()
    if len(lines) != 3:
        return
    _, root, runtime = lines
    env["HYPRBRO_TEST_SANDBOX"] = root
    env.setdefault(RUNTIME_VAR, runtime)
    env.setdefault("HYPRBRO_NO_LIVE", "1")
    home = env.setdefault("HOME", root + "/home")
    env.setdefault("XDG_CONFIG_HOME", home + "/.config")
    env.setdefault("XDG_STATE_HOME", home + "/.local/state")
    env.setdefault("XDG_DATA_HOME", home + "/.local/share")
    env.setdefault("XDG_CACHE_HOME", home + "/.cache")
    env.setdefault("XDG_RUNTIME_DIR", runtime)
    env.setdefault("TMPDIR", root + "/tmp")


def sandbox_problem(env):
    """Check the jail after violation() has validated and stamped the two allowed paths."""
    allowed = [os.path.realpath(p) for p in (env.get(RUNTIME_VAR, ""), env.get("HYPRBRO_TEST_SANDBOX", ""))
               if p.startswith("/")]
    return jail_problem(allowed=allowed)


def guard(env=None):
    """Exit 3 with one stderr line unless the environment is a valid sandbox, and the jail evidence holds."""
    env = os.environ if env is None else env
    restore_child(env)
    found = violation(env)
    if found is not None:
        print(MESSAGE.format(var=found[0], value=found[1]), file=sys.stderr)
        sys.exit(3)
    problem = sandbox_problem(env)
    if problem is not None:
        print(problem, file=sys.stderr)
        sys.exit(3)


# Test jail (see docs/TEST-GUARD.md). The launcher builds it with bubblewrap. The
# entry check judges by evidence: a host socket under /run, or a non-lo interface,
# means the process is not jailed. HYPRBRO_TEST_JAIL is informational only, because
# runners rebuild their environments with explicit pass-through lists.
# git's repository variables (git rev-parse --local-env-vars, and the namespace). A commit hook exports them, and
# they override `git -C` and `git init <dir>`, so a test that inherits one can rewrite the real repository.
GIT_LOCAL_VARS = (
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_CONFIG", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS",
    "GIT_DIR", "GIT_GRAFT_FILE", "GIT_IMPLICIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_NAMESPACE", "GIT_NO_REPLACE_OBJECTS",
    "GIT_OBJECT_DIRECTORY", "GIT_PREFIX", "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE", "GIT_WORK_TREE",
)
JAIL_VAR = "HYPRBRO_TEST_JAIL"
ALLOW_VAR = "HYPRBRO_TEST_ALLOW"
JAIL_MARKER = "/run/.hyprbro-test-jail"
WORKSPACE = "/srv/agent-workspace"
OWL_WALLPAPER = "/usr/share/noctalia/assets/noctalia-wallpaper.png"
HOUSE_WALLPAPER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qoopa/assets/house-stock.jpg")
SCRATCH_ROOTS = ("/tmp", "/var/tmp", "/dev/shm")
DBUS_SYSTEM_SOCKET = "system_bus_socket"
DBUS_SESSION_SOCKET = "bus"
KNOWN_ALLOW = {
    "wayland": "bind a private test compositor socket, never the desktop session",
    "net": "keep the host network namespace (guest runners that need qemu user networking); /run stays private",
    "qemu-lock": "share the guest lock file and expose /dev/kvm for virtual machines",
}
NET_DEV = "/proc/net/dev"
NET_UNIX = "/proc/net/unix"
RUN_DIR = "/run"


def allowed_names(env):
    """The opt-outs named in HYPRBRO_TEST_ALLOW. Unknown names raise ValueError."""
    names = [n.strip() for n in env.get(ALLOW_VAR, "").split(",") if n.strip()]
    unknown = sorted(set(names) - set(KNOWN_ALLOW))
    if unknown:
        raise ValueError("unknown HYPRBRO_TEST_ALLOW name: %s (known: %s)"
                         % (", ".join(unknown), ", ".join(sorted(KNOWN_ALLOW))))
    return set(names)


def read_marker(path=JAIL_MARKER):
    """The opt-outs the launcher wrote into the jail, or None when there is no marker file."""
    text = _read_regular(path)
    if text is None:
        return None
    return {n.strip() for n in text.partition("\n")[0].split(",") if n.strip()}


def host_sockets(root, allowed=()):
    """Unix sockets under root, found with lstat and never following a symlink.

    A socket under one of the allowed paths is not reported.
    """
    found = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in dirnames + filenames:
            full = os.path.join(dirpath, name)
            try:
                mode = os.lstat(full).st_mode
            except OSError:
                continue
            if stat.S_ISSOCK(mode) and not any(_inside(full, a) for a in allowed):
                found.append(full)
    return sorted(found)


def other_interfaces(netdev=NET_DEV):
    """Interface names in a /proc/net/dev style file other than lo (an unreadable file counts as one)."""
    try:
        with open(netdev, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()[2:]
    except OSError:
        return ["unreadable: %s" % netdev]
    names = (line.split(":", 1)[0].strip() for line in lines if ":" in line)
    return sorted(n for n in names if n and n != "lo")


def own_sockets(table=NET_UNIX):
    """Paths of the Unix sockets bound in this network namespace (an unreadable table names none)."""
    try:
        with open(table, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()[1:]
    except OSError:
        return set()
    return {fields[7] for fields in (line.split(None, 7) for line in lines) if len(fields) == 8}


def jail_problem(run_root=RUN_DIR, netdev=NET_DEV, marker=JAIL_MARKER, scratch_roots=SCRATCH_ROOTS,
                 allowed=(), unix_table=NET_UNIX):
    """A refusal line when evidence shows the process is not in the test jail, else None.

    Sockets under run_root and under scratch_roots (/tmp, /var/tmp, /dev/shm) count, except under the
    allowed paths (the guard's own runtime and sandbox dirs). With no interface but lo, a socket under
    scratch_roots that this namespace itself bound (a test's own private bus) does not count either: the
    host's sockets were bound in the host's namespace and are not listed.
    """
    socks = host_sockets(run_root)
    if socks:
        return "hyprbro test guard: host socket reachable inside the test jail: %s" % socks[0]
    ifaces = other_interfaces(netdev)
    mine = set() if ifaces else own_sockets(unix_table)
    for root in scratch_roots:
        socks = [p for p in host_sockets(root, allowed) if p not in mine]
        if socks:
            return "hyprbro test guard: host socket reachable inside the test jail: %s" % socks[0]
    names = read_marker(marker) or set()
    if "net" not in names:
        if ifaces:
            return ("hyprbro test guard: host network interface reachable inside the test jail: %s"
                    % ifaces[0])
        return None
    # A net claim is believed only when the namespace shows it: the marker is writable from inside a
    # user namespace, so a forged "net" in a jail with no interface is a jail that is not the launcher's.
    if not ifaces or ifaces[0].startswith("unreadable"):
        return ("hyprbro test guard: the jail marker allows net, but this network namespace shows no "
                "host interface; the marker is not the launcher's (refusing)")
    return None


def find_jail(env):
    """(bwrap path, None) when the jail can be built here, else (None, reason)."""
    bwrap = shutil.which("bwrap", path=env.get("PATH", ""))
    if bwrap is None:
        return None, "bwrap is not installed or not on PATH"
    argv = [bwrap, "--unshare-user", "--unshare-net", "--ro-bind", "/", "/", "true"]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=30,
                              env={"PATH": env.get("PATH", "")})
    except (OSError, subprocess.SubprocessError) as err:
        return None, "bwrap failed to start: %s" % err
    if proc.returncode != 0:
        tail = (proc.stderr.strip().splitlines() or ["exit %d" % proc.returncode])[-1]
        return None, "unprivileged user namespaces are unavailable: %s" % tail
    return bwrap, None


def git_common_dir(cwd):
    """The realpath of the git common dir of cwd (a worktree's gitdir lives under its main checkout), or None."""
    try:
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return os.path.realpath(out.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def repo_top(cwd, fallback):
    """The git top level of cwd (the checkout the test runs from), else fallback; both realpaths."""
    try:
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return os.path.realpath(out.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return os.path.realpath(fallback)


def busy_activity(argv):
    """Recognize actual launches, avoiding shell commands or editors mentioning a test."""
    if not argv:
        return None
    exe = os.path.basename(argv[0])
    if (re.fullmatch(r"steam_app_[0-9]+", exe)
            or (exe == "reaper" and "SteamLaunch" in argv[1:])):
        return "A Steam game"
    if exe.startswith("python") or exe in {"bash", "sh", "zsh"}:
        # bro-lift execs python -IB -c ... <lift/lib> [action].
        if "-c" in argv:
            start = argv.index("-c") + 1
            if len(argv) <= start + 1 or "from lift.cli import main" not in argv[start]:
                return None
            argv = ["bro-lift", *argv[start + 2:]]
        else:
            argv = next((argv[i:] for i in range(1, len(argv)) if not argv[i].startswith("-")), [])
            if not argv:
                return None
        exe = os.path.basename(argv[0])
    if exe in {"live-ab.sh", "gpusample.py"} or "glass-lab/media/" in argv[0]:
        return "A performance measurement"
    if exe == "bro-lift" and (len(argv) == 1 or argv[1] not in {
            "report", "recommend", "compare", "doctor", "list", "probes", "estimate", "restore",
            "ship", "setup", "setup-rapl", "version", "help", "-h", "--help"}):
        return "A Lift measurement"
    return None


def busy_machine():
    """Only this PID namespace counts. Sibling test jails can simulate games and run Lift."""
    namespace = os.stat("/proc/self/ns/pid").st_ino
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or int(pid) == os.getpid():
            continue
        path = "/proc/%s/cmdline" % pid
        try:
            if os.stat(path).st_uid != os.getuid():
                continue
            with open(path, "rb") as fh:
                argv = os.fsdecode(fh.read(8192)).rstrip("\0").split("\0")
        except OSError:
            continue  # A process can exit while we walk /proc.
        activity = busy_activity(argv)
        if activity:
            try:
                if os.stat("/proc/%s/ns/pid" % pid).st_ino != namespace:
                    continue
            except FileNotFoundError:
                continue
            except OSError:
                # A protected process with a matching name may still be a real measurement.
                pass
            return activity
    return None


def write_dir(path):
    """An explicit output grant is one empty directory, never a scratch root or symlink."""
    user = pwd.getpwuid(os.getuid()).pw_name
    scratch = os.path.join(WORKSPACE, user, "scratch")
    if (not os.path.isabs(path) or os.path.realpath(path) != path
            or not _under_any(os.path.dirname(path), (scratch, "/tmp"))
            or not os.path.isdir(path) or os.stat(path).st_uid != os.getuid() or os.listdir(path)):
        raise ValueError("--write-dir needs an empty, owned, absolute directory under %s or /tmp: %s"
                         % (scratch, path))
    return path


def jail_argv(bwrap, sandbox, runtime, uid, repo=None, gitdir=None, net=False, wayland=None, qemu_lock=False,
              marker=None, cmd=(), outputs=()):
    """The checkout is a disposable overlay. No host directory is writable by default
    except this launcher's sandbox and short runtime. Each bind source is a host path.
    """
    home = _real_home()
    sbh = os.path.join(sandbox, "home")
    argv = [bwrap, "--die-with-parent", "--unshare-user", "--unshare-ipc", "--unshare-uts",
            "--unshare-pid"]
    if not net:
        argv.append("--unshare-net")
    # A private /proc prevents paths through other processes from bypassing the mounts.
    argv += ["--ro-bind", "/", "/", "--proc", "/proc", "--dev", "/dev",
             "--tmpfs", "/tmp", "--tmpfs", "/var/tmp", "--tmpfs", "/dev/shm",
             "--tmpfs", RUN_DIR, "--dir", "/run/user", "--perms", "0700", "--dir", "/run/user/%d" % uid]
    if marker:
        argv += ["--ro-bind", marker, JAIL_MARKER]
    # Owner's rule, 2026-12-16: upstream's owl wallpaper is never shown, not even in a
    # test desktop. Installed packages still carry it, so cover it with the house picture.
    if os.path.isfile(OWL_WALLPAPER):
        argv += ["--ro-bind", HOUSE_WALLPAPER if os.path.isfile(HOUSE_WALLPAPER) else "/dev/null", OWL_WALLPAPER]
    for path in ("/sys/class/rfkill", "/sys/class/backlight"):
        if os.path.isdir(path):
            argv += ["--tmpfs", path]
    # Hide the passwd home. A hard-coded path there must fail, even though $HOME is writable.
    if home:
        for path in (repo, gitdir):
            if path and _inside(path, home):
                os.makedirs(os.path.join(sbh, os.path.relpath(path, home)), exist_ok=True)
        argv += ["--ro-bind", sbh, home]
    if repo:
        # A fresh child jail may already see an overlay with a separate, read-only
        # .git mount below it. Overlayfs rejects that lower tree. Keep this view
        # read-only. Ordinary nested commands reuse their parent's writable overlay.
        if read_marker() is not None and os.path.ismount(repo):
            argv += ["--ro-bind", repo, repo]
        else:
            argv += ["--overlay-src", repo, "--tmp-overlay", repo]
    if gitdir:
        argv += ["--ro-bind", gitdir, gitdir]
    argv += ["--bind", sandbox, sandbox, "--bind", runtime, runtime]
    if wayland:
        argv += ["--ro-bind", wayland, os.path.join(runtime, os.path.basename(wayland))]
    if qemu_lock:
        # Both spellings must lock the same host inode. Only the file is shared.
        rel = ".cache/hyprbro/qemu/vm.lock"
        lock = os.path.join(home, rel)
        target = os.path.join(sbh, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "a"):
            pass
        argv += ["--bind", lock, lock, "--bind", lock, target, "--dev-bind-try", "/dev/kvm", "/dev/kvm"]
    for path in outputs:
        argv += ["--bind", path, path]
    return argv + ["--"] + list(cmd)


def _under_any(path, roots):
    return any(_inside(path, r) for r in roots)


def make_sandbox(base):
    """Create a disposable test home under base and return its environment."""
    base = os.path.realpath(base)
    home = _real_home()
    if "\n" in base or "\r" in base:
        raise ValueError("sandbox base must fit on one line")
    if home is None or _inside(base, home):
        raise ValueError("sandbox base must not be inside the real home: %s" % base)
    root = os.path.realpath(tempfile.mkdtemp(prefix="testguard-", dir=base))
    dirs = {name: os.path.join(root, name) for name in (
        "home", "home/.config", "home/.local/state", "home/.local/share",
        "home/.cache", "tmp")}
    for path in dirs.values():
        os.makedirs(path, exist_ok=True)
    # Unix socket paths are capped near 107 bytes, so the runtime dir is short.
    runtime = os.path.realpath(tempfile.mkdtemp(prefix="hbt-", dir="/tmp"))
    os.chmod(runtime, 0o700)
    with open(os.path.join(runtime, STAMP), "w", encoding="utf-8") as fh:
        fh.write(root + "\n")
    with open(os.path.join(root, "runtime"), "w", encoding="utf-8") as fh:
        fh.write(runtime + "\n")
    with open(os.path.join(root, STAMP), "w", encoding="utf-8") as fh:
        fh.write(root + "\n")
    # The owner is the launcher process; clean() removes these dirs only once it has exited.
    _write_owner(root)
    _write_owner(runtime)
    return {
        "HOME": dirs["home"],
        "XDG_CONFIG_HOME": dirs["home/.config"],
        "XDG_STATE_HOME": dirs["home/.local/state"],
        "XDG_DATA_HOME": dirs["home/.local/share"],
        "XDG_CACHE_HOME": dirs["home/.cache"],
        "XDG_RUNTIME_DIR": runtime,
        "TMPDIR": dirs["tmp"],
        "HYPRBRO_TEST_SANDBOX": root,
        "HYPRBRO_TEST_RUNTIME": runtime,
        "HYPRBRO_NO_LIVE": "1",
    }


def _tracked(repo):
    out = subprocess.run(["git", "-C", repo, "ls-files", "-z"],
                         capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def _is_entry_candidate(path):
    if any(rx.search(path) for rx in EXCLUDED):
        return False
    base = os.path.basename(path)
    if base in HELPER_NAMES or any(fnmatch.fnmatchcase(base, p) for p in HELPER_PATTERNS):
        return False
    if ENTRY_DIRECT.search(path):
        return True
    return bool(ENTRY_DIR.search(path)) and any(
        fnmatch.fnmatchcase(base, p) for p in ENTRY_NAMES)


def entry_points(repo):
    """Sorted repo-relative paths of tracked test entry points."""
    found = []
    for path in _tracked(repo):
        if not _is_entry_candidate(path):
            continue
        try:
            with open(os.path.join(repo, path), "rb") as fh:
                head = b"".join(line for _, line in zip(range(5), fh))
        except OSError:
            continue
        if OPT_OUT not in head:
            found.append(path)
    return sorted(found)


def makefiles(repo):
    """Sorted tracked Makefiles that define a target starting with test."""
    found = []
    for path in _tracked(repo):
        if os.path.basename(path) not in ("Makefile", "makefile", "GNUmakefile"):
            continue
        try:
            with open(os.path.join(repo, path), encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        if MAKE_TEST_TARGET.search(text):
            found.append(path)
    return sorted(found)


OWNER = "owner"
RUNTIME_FILE = "runtime"
BOOT_ID = "/proc/sys/kernel/random/boot_id"
SHORT_DIR = "/tmp"
SHORT_PREFIX = "hbt-"


def _boot_id():
    with open(BOOT_ID, encoding="ascii") as fh:
        return fh.read().strip()


def _proc_stat(pid):
    """(state, start time) of pid from /proc, or None when /proc/<pid> is gone."""
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except FileNotFoundError:
        return None
    # After the "(comm)" field: fields[0] is field 3 (state), so field 22 (start time) is fields[19].
    fields = text[text.rindex(")") + 2:].split()
    return fields[0], fields[19]


def _write_owner(path):
    """Record the calling process as the owner of the directory at path."""
    pid = os.getpid()
    state = _proc_stat(pid)
    if state is None:
        raise OSError("cannot read the start time of pid %d" % pid)
    with open(os.path.join(path, OWNER), "w", encoding="utf-8") as fh:
        fh.write("pid %d\nstart %s\nboot %s\n" % (pid, state[1], _boot_id()))


def _read_owner(path):
    """(pid, start, boot) from path's owner file, or None when it is absent or malformed."""
    text = _read_regular(os.path.join(path, OWNER))
    if text is None:
        return None
    found = dict(line.split(" ", 1) for line in text.splitlines() if " " in line)
    try:
        pid = int(found["pid"])
    except (KeyError, ValueError):
        return None
    if pid <= 0 or "start" not in found or "boot" not in found:
        return None
    return pid, found["start"], found["boot"]


def owner_gone(path):
    """True when the owner of path has exited, False while it is alive, None when there is no usable owner file."""
    owner = _read_owner(path)
    if owner is None:
        return None
    pid, start, boot = owner
    try:
        if _boot_id() != boot:
            return True
        state = _proc_stat(pid)
    except OSError:
        return False
    if state is None:
        return True
    # A zombie has exited; a reused pid has a different start time.
    return state[0] in ("Z", "X") or state[1] != start


def _real_dir(path):
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def _points_back(runtime, root):
    """True when runtime is a real short runtime dir under /tmp whose stamp names the sandbox root."""
    return (os.path.dirname(runtime) == SHORT_DIR
            and os.path.basename(runtime).startswith(SHORT_PREFIX)
            and _real_dir(runtime) and _stamp_is(runtime, root))


def _remove(path, notes):
    try:
        shutil.rmtree(path)
    except OSError as err:
        notes.append("could not remove %s: %s" % (path, err))
        return False
    return True


def clean(base):
    """Remove sandboxes under base whose owner has exited, with their runtime dirs.

    Returns (removed, notes). Symlinks are never followed, and a directory without
    a valid stamp is never touched. Stale short runtime dirs in /tmp go too, when
    their sandbox is gone and their owner has exited.
    """
    real = os.path.realpath(base)
    removed, notes = [], []
    for name in sorted(os.listdir(real)):
        root = os.path.join(real, name)
        if not _real_dir(root) or not _stamp_is(root, root):
            continue
        gone = owner_gone(root)
        if gone is None:
            notes.append("unknown owner, left alone: %s" % root)
            continue
        if not gone:
            continue
        runtime = (_read_regular(os.path.join(root, RUNTIME_FILE)) or "").strip()
        if runtime and _points_back(runtime, root):
            if not _remove(runtime, notes):
                continue
            removed.append(runtime)
        if _remove(root, notes):
            removed.append(root)
    for name in sorted(os.listdir(SHORT_DIR)):
        rt = os.path.join(SHORT_DIR, name)
        if not name.startswith(SHORT_PREFIX) or not _real_dir(rt):
            continue
        target = (_read_regular(os.path.join(rt, STAMP)) or "").strip()
        if not target.startswith("/") or os.path.lexists(target):
            continue
        if owner_gone(rt) is True and _remove(rt, notes):
            removed.append(rt)
    return removed, notes
