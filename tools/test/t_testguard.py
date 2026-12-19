#!/usr/bin/python3 -IB
"""Check that the test guard covers every test entry point and makefile test target.

Static: each entry point carries the guard line near its top, and each makefile
test target's recipe calls tools/testguard check.
Dynamic: each entry point and makefile test target runs in a real-looking
environment with a canary home. Each must refuse (entry points exit 3, make
exits nonzero), and the canary must be unchanged afterwards.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import concurrent.futures
import hashlib
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile

import testguard_check as tg

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
GUARD_TEXT = "test guard: docs/TEST-GUARD.md"
RECIPE_TEXT = 'tools/testguard" check'
GUARD_RC = 3
TIMEOUT = 20
WORKERS = 8
CANARY_TOML = b"# canary: must not change\n[boombox]\nvolume = 7\n"


def static_entry(path):
    try:
        with open(os.path.join(REPO, path), "rb") as fh:
            head = b"".join(line for _, line in zip(range(15), fh))
    except OSError as err:
        return "%s: unreadable (%s)" % (path, err)
    if GUARD_TEXT.encode("ascii") not in head:
        return "%s: guard line missing from first 15 lines" % path
    return None


def read_text(path):
    with open(os.path.join(REPO, path), encoding="utf-8", errors="replace") as fh:
        return fh.read()


def recipe_map(text):
    """Map each test target to the tab-indented recipe lines that follow it."""
    found, current = {}, None
    for line in text.splitlines():
        match = tg.MAKE_TEST_TARGET.match(line)
        if match:
            current = found.setdefault(match.group(1), [])
        elif line.startswith("\t") and current is not None:
            current.append(line)
        elif line.strip():
            current = None
    return found


def static_make(path):
    failures = []
    for target, lines in sorted(recipe_map(read_text(path)).items()):
        if not any(RECIPE_TEXT in line for line in lines):
            failures.append("%s: target %s recipe lacks %s" % (path, target, RECIPE_TEXT))
    return failures


def make_canary(root):
    os.makedirs(os.path.join(root, ".config", "hyprbro"))
    os.makedirs(os.path.join(root, ".local", "state", "hyprbro"))
    os.makedirs(os.path.join(root, ".local", "lib", "hyprbro"))
    os.makedirs(os.path.join(root, ".cache"))
    os.makedirs(os.path.join(root, "run"))
    os.chmod(os.path.join(root, "run"), 0o700)
    with open(os.path.join(root, ".config", "hyprbro", "boombox.toml"), "wb") as fh:
        fh.write(CANARY_TOML)


def snapshot(root):
    """Map relative path to (size, mtime_ns, sha256) for everything under root."""
    snap = {".": _entry(root)}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            full = os.path.join(dirpath, name)
            snap[os.path.relpath(full, root)] = _entry(full)
    return snap


def _entry(full):
    st = os.lstat(full)
    digest = None
    if stat.S_ISREG(st.st_mode):
        with open(full, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
    return (st.st_size, st.st_mtime_ns, digest)


def sandbox_env(canary):
    env = {k: os.environ[k] for k in ("PATH", "LANG", "USER") if k in os.environ}
    env.update({
        "HOME": canary,
        "XDG_CONFIG_HOME": os.path.join(canary, ".config"),
        "XDG_STATE_HOME": os.path.join(canary, ".local", "state"),
        "XDG_DATA_HOME": os.path.join(canary, ".local", "share"),
        "XDG_CACHE_HOME": os.path.join(canary, ".cache"),
        "XDG_RUNTIME_DIR": os.path.join(canary, "run"),
        "HYPRBRO_NO_LIVE": "1",
    })
    return env


def run_cmd(argv, cwd, env):
    """Run argv; return (exit code or None on timeout, output tail)."""
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=TIMEOUT)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, _ = proc.communicate()
        rc = None
    tail = (out or b"").decode("utf-8", "replace").strip().splitlines()[-3:]
    return rc, " | ".join(tail)


def run_entry(path, env):
    argv = ["bash", path] if path.endswith(".sh") else ["python3", "-IB", path]
    rc, out = run_cmd(argv, REPO, env)
    if rc == GUARD_RC:
        return None
    got = "timeout" if rc is None else "exit %d" % rc
    return "%s: %s, expected exit %d (%s)" % (path, got, GUARD_RC, out)


def run_make(path, target, env):
    directory = os.path.dirname(os.path.join(REPO, path))
    rc, out = run_cmd(["make", "-C", directory, target], REPO, env)
    if rc is not None and rc != 0:
        return None
    got = "timeout" if rc is None else "exit 0"
    return "%s: make %s: %s, expected nonzero (%s)" % (path, target, got, out)


def diff_snapshots(before, after):
    lines = []
    for key in sorted(set(before) | set(after)):
        if before.get(key) != after.get(key):
            lines.append("%s: %s -> %s" % (key, before.get(key), after.get(key)))
    return lines[:20]


SELF_GUARD = '. "$(dirname "$0")/../../tools/testguard.sh"\n'
SELF_FIXTURES = {
    "x/test/child.sh": SELF_GUARD + "echo child-ran\n",
    # The runner drops the sandbox here: the child refuses, the parent hides it.
    "x/test/jailed.sh": SELF_GUARD + "env -i PATH=/usr/bin:/bin HOME=/nonexistent "
                        "bash x/test/child.sh || true\nexit 0\n",
    # The control passes the sandbox straight through, so the child runs.
    "x/test/control.sh": SELF_GUARD + "bash x/test/child.sh\n",
}
SELF_LOST = "lost the disposable environment"


def git_env_free(env):
    return {k: v for k, v in env.items() if k not in tg.GIT_LOCAL_VARS}


def git_init(path):
    """git init that can only act on path: an inherited GIT_DIR would otherwise win over a directory argument."""
    subprocess.run(["git", "--git-dir=%s" % os.path.join(path, ".git"), "--work-tree=%s" % path, "init", "-q"],
                   env=git_env_free(os.environ), check=True, capture_output=True)


def self_test():
    """The launcher must flag a child that refused inside its jail, and pass a clean run."""
    failures = []
    root = tempfile.mkdtemp(prefix="testguard-selftest-")
    try:
        os.makedirs(os.path.join(root, "tools"))
        for name in ("testguard", "testguard.sh", "testguard_check.py"):
            shutil.copy(os.path.join(REPO, "tools", name), os.path.join(root, "tools", name))
        for rel, text in SELF_FIXTURES.items():
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        git_init(root)
        launcher = os.path.join(root, "tools", "testguard")
        cases = (("x/test/jailed.sh", 3, True), ("x/test/control.sh", 0, False))
        for fixture, want_rc, want_lost in cases:
            proc = subprocess.run([launcher, "run", "bash", fixture], cwd=root,
                                  env=dict(os.environ), capture_output=True,
                                  text=True, timeout=60)
            lost = SELF_LOST in proc.stderr
            if proc.returncode != want_rc or lost != want_lost:
                failures.append("self-test %s: exit %d, expected %d; lost-line %s, expected %s (%s)"
                                % (fixture, proc.returncode, want_rc, lost, want_lost,
                                   proc.stderr.strip().splitlines()[-1:]))
    except (OSError, subprocess.SubprocessError) as err:
        failures.append("self-test: %s" % err)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return failures


def clean_self_test():
    """clean() removes only the sandbox whose owner has exited (and its runtime dir)."""
    failures = []
    base = tempfile.mkdtemp(prefix="tg-clean-")
    live = outside = None
    try:
        dead = tg.make_sandbox(base)
        live = tg.make_sandbox(base)
        child = subprocess.Popen(["true"])
        child.wait()
        boot = tg._boot_id()
        for path in (dead["HYPRBRO_TEST_SANDBOX"], dead["HYPRBRO_TEST_RUNTIME"]):
            with open(os.path.join(path, tg.OWNER), "w", encoding="utf-8") as fh:
                fh.write("pid %d\nstart 0\nboot %s\n" % (child.pid, boot))
        plain = os.path.join(base, "plain")
        os.mkdir(plain)
        outside = tempfile.mkdtemp(prefix="tg-clean-outside-")
        with open(os.path.join(outside, tg.STAMP), "w", encoding="utf-8") as fh:
            fh.write(outside + "\n")
        with open(os.path.join(outside, tg.OWNER), "w", encoding="utf-8") as fh:
            fh.write("pid %d\nstart 0\nboot %s\n" % (child.pid, boot))
        os.symlink(outside, os.path.join(base, "linked"))

        launcher = os.path.join(REPO, "tools", "testguard")
        proc = subprocess.run([launcher, "clean", base], capture_output=True,
                              text=True, timeout=60)
        if proc.returncode != 0:
            failures.append("clean: exit %d (%s)" % (proc.returncode, proc.stderr.strip()))
        if os.path.lexists(dead["HYPRBRO_TEST_SANDBOX"]):
            failures.append("clean: dead-owner sandbox was not removed")
        if os.path.lexists(dead["HYPRBRO_TEST_RUNTIME"]):
            failures.append("clean: dead-owner runtime dir was not removed")
        if not os.path.isdir(live["HYPRBRO_TEST_SANDBOX"]):
            failures.append("clean: live-owner sandbox was removed")
        if not os.path.isdir(live["HYPRBRO_TEST_RUNTIME"]):
            failures.append("clean: live-owner runtime dir was removed")
        if not os.path.isdir(plain):
            failures.append("clean: unstamped dir was removed")
        if not os.path.islink(os.path.join(base, "linked")):
            failures.append("clean: symlink was removed")
        if not os.path.isdir(outside):
            failures.append("clean: symlink target was removed")
    except (OSError, subprocess.SubprocessError) as err:
        failures.append("clean self-test: %s" % err)
    finally:
        if live is not None:
            shutil.rmtree(live["HYPRBRO_TEST_SANDBOX"], ignore_errors=True)
            shutil.rmtree(live["HYPRBRO_TEST_RUNTIME"], ignore_errors=True)
        shutil.rmtree(base, ignore_errors=True)
        if outside is not None:
            shutil.rmtree(outside, ignore_errors=True)
    return failures


JAIL_PROBE = os.path.join(HERE, "testguard_probe.py")
JAIL_BINDS = os.path.join(HERE, "testguard_binds_probe.py")
LAUNCHER = os.path.join(REPO, "tools", "testguard")


def launch(cmd, env, timeout=120, *, cwd=REPO):
    return subprocess.run([LAUNCHER, "run"] + cmd, cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=timeout)


def fresh_env(**extra):
    """A launcher environment with no sandbox, so the launcher builds its own jail."""
    env = {k: os.environ[k] for k in ("PATH", "LANG", "USER", "HYPRBRO_TEST_SCRATCH") if k in os.environ}
    env["HYPRBRO_TEST_SCRATCH"] = tempfile.gettempdir()
    env.update(extra)
    return env


def live_jail(failures):
    """(a) The probe, run through a fresh jail, finds nothing reachable; the shell twin passes too."""
    proc = launch(["python3", "-I", JAIL_PROBE], fresh_env())
    lines = proc.stdout.splitlines()
    if proc.returncode != 0:
        failures.append("live probe: exit %d (%s)" % (proc.returncode, proc.stderr.strip()[-200:]))
    reachable = [ln for ln in lines if not ln.startswith("probe ") and " REACHABLE " in ln]
    if reachable:
        failures.append("live probe: reachable item(s): " + " | ".join(reachable))
    if not any(ln.startswith("probe REACHABLE items: 0") for ln in lines):
        failures.append("live probe: no zero-reachable summary line")
    for want in ("a.run-sockets", "a.exists /run/systemd/resolve/io.systemd.Resolve",
                 "a.exists /run/dbus/system_bus_socket", "a.exists /run/avahi-daemon/socket",
                 "a.exists /run/cups/cups.sock", "a.exists /run/user/1000/bus", "d.dev-rfkill",
                 "d./sys/class/rfkill", "d./sys/class/backlight", "e.public-name", "f.netdev",
                 "h.tmp-sockets"):
        if not any(ln.startswith(want + " BLOCKED") for ln in lines):
            failures.append("live probe: no BLOCKED line for %s" % want)
    shell = launch(["bash", "-c", '. "$1" && echo shell-twin-ok', "_", os.path.join(REPO, "tools", "testguard.sh")],
                   fresh_env())
    if shell.returncode != 0 or "shell-twin-ok" not in shell.stdout:
        failures.append("live shell twin: exit %d (%s)" % (shell.returncode, shell.stderr.strip()[-200:]))


def planted(failures):
    """(b) The scan and the interface check refuse a planted host socket and a planted non-lo interface."""
    root = tempfile.mkdtemp(prefix="tgp-", dir="/tmp")
    listener = None
    try:
        sock_path = os.path.join(root, "run", "systemd", "resolve", "io.systemd.Resolve")
        os.makedirs(os.path.dirname(sock_path))
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(sock_path)
        run_root = os.path.join(root, "run")
        no_marker = os.path.join(root, "no-marker")
        got = tg.jail_problem(scratch_roots=(), run_root=run_root, netdev=os.devnull, marker=no_marker)
        if got is None or sock_path not in got:
            failures.append("planted socket not refused: %r" % got)
        empty = os.path.join(root, "empty")
        os.makedirs(empty)
        netdev = os.path.join(root, "net-dev")
        with open(netdev, "w", encoding="utf-8") as fh:
            fh.write("Inter-|   Receive\n face |bytes\n    lo: 0 0\n  eth9: 0 0\n")
        got = tg.jail_problem(scratch_roots=(), run_root=empty, netdev=netdev, marker=no_marker)
        if got is None or "eth9" not in got:
            failures.append("planted interface not refused: %r" % got)
        if tg.jail_problem(scratch_roots=(), run_root=empty, netdev=os.path.join(root, "missing"), marker=no_marker) is None:
            failures.append("unreadable netdev file was accepted (must fail closed)")
        net_marker = os.path.join(root, "net-marker")
        with open(net_marker, "w", encoding="utf-8") as fh:
            fh.write("wayland,net\n")
        if tg.jail_problem(scratch_roots=(), run_root=empty, netdev=netdev, marker=net_marker) is not None:
            failures.append("marker with net still refused a planted interface")
        if tg.jail_problem(scratch_roots=(), run_root=empty, netdev=netdev, marker=no_marker) is None:
            failures.append("marker absent: interface accepted")
        # A forged net claim in a namespace with only lo is refused (the marker is not the launcher's).
        lo_only = os.path.join(root, "lo-only")
        with open(lo_only, "w", encoding="utf-8") as fh:
            fh.write("Inter-|   Receive\n face |bytes\n    lo: 0 0\n")
        if tg.jail_problem(scratch_roots=(), run_root=empty, netdev=lo_only, marker=net_marker) is None:
            failures.append("forged net claim with no host interface was accepted")
        # A host-style socket in a scratch root (/tmp, /var/tmp, /dev/shm) is refused unless allowed.
        scratch = os.path.join(root, "scratch")
        os.makedirs(scratch)
        scratch_sock = os.path.join(scratch, "bus")
        side = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            side.bind(scratch_sock)
            got = tg.jail_problem(run_root=empty, netdev=lo_only, marker=no_marker, scratch_roots=(scratch,),
                                  unix_table=os.devnull)
            if got is None or scratch_sock not in got:
                failures.append("scratch-root socket not refused: %r" % got)
            if tg.jail_problem(run_root=empty, netdev=lo_only, marker=no_marker, scratch_roots=(scratch,),
                               allowed=(scratch,), unix_table=os.devnull) is not None:
                failures.append("allowed scratch dir still refused")
            # Bound in this namespace: accepted with lo only, still refused once a host interface shows.
            if tg.jail_problem(run_root=empty, netdev=lo_only, marker=no_marker, scratch_roots=(scratch,)) is not None:
                failures.append("a socket this namespace bound was refused")
            got = tg.jail_problem(run_root=empty, netdev=netdev, marker=net_marker, scratch_roots=(scratch,))
            if got is None or scratch_sock not in got:
                failures.append("with a host interface, a scratch socket was accepted: %r" % got)
        finally:
            side.close()
        # A symlink in place of the marker is not read: the interface check applies.
        link = os.path.join(root, "link-marker")
        os.symlink(net_marker, link)
        if tg.jail_problem(scratch_roots=(), run_root=empty, netdev=netdev, marker=link) is None:
            failures.append("symlinked marker was honored")
    except (OSError, subprocess.SubprocessError) as err:
        failures.append("planted self-test: %s" % err)
    finally:
        if listener is not None:
            listener.close()
        shutil.rmtree(root, ignore_errors=True)


def env_i_child(failures):
    """Both guards restore a cleared child and reject an explicit escape."""
    shell = ["/bin/sh", "-c", '. "$1/testguard.sh" && [ "$HYPRBRO_NO_LIVE" = 1 ] && exec "$1/testguard" check',
             "_", os.path.join(REPO, "tools")]
    python = [sys.executable, "-I", "-c",
              "import os, sys; sys.path.insert(0, sys.argv[1]); import testguard_check as t; "
              "t.guard(); assert os.environ.get('HYPRBRO_NO_LIVE') == '1'", os.path.join(REPO, "tools")]
    for guard in (shell, python):
        for extra, want in (([], 0), (["HOME=/nonexistent"], 3), (["XDG_CONFIG_HOME=/outside"], 3),
                            (["HYPRBRO_TEST_SANDBOX=/wrong"], 3)):
            proc = subprocess.run(["env", "-i", "PATH=/usr/bin:/bin", *extra, *guard],
                                  capture_output=True, text=True, timeout=20)
            if proc.returncode != want:
                failures.append("env -i child %s %s: exit %d, expected %d (%s)"
                                % (guard[0], extra, proc.returncode, want, proc.stderr.strip()[-200:]))


# A test that wants the network edits the jail's opt-out marker. argv[1] is tools/, argv[2] is "forge" in the
# second stage, which runs in a nested user and mount namespace that can cover /run and write its own marker.
MARKER_FORGER = """
import os, subprocess, sys
tools, marker = sys.argv[1], "/run/.hyprbro-test-jail"
if sys.argv[2:] == ["forge"]:
    subprocess.run(["mount", "-t", "tmpfs", "none", "/run"], check=True)
    with open(marker, "w") as fh:
        fh.write("net\\n")
    print("forged", flush=True)
    sys.path.insert(0, tools)
    import testguard_check
    testguard_check.guard()
    print("python guard accepted the forged marker")
    sys.exit(0)
for label, change in (("write", lambda: open(marker, "w").write("net\\n")),
                      ("unlink", lambda: os.unlink(marker)),
                      ("rename", lambda: os.rename(marker, marker + ".old"))):
    try:
        change()
        print("marker-" + label, "CHANGED")
    except OSError:
        print("marker-" + label, "refused")
forge = ["unshare", "--user", "--map-root-user", "--mount", sys.executable, "-I", __file__, tools, "forge"]
for label, cmd in (("python", forge),
                   ("shell", ["unshare", "--user", "--map-root-user", "--mount", "bash", "-c",
                              'mount -t tmpfs none /run && echo net >/run/.hyprbro-test-jail && . "$1" && echo accepted',
                              "_", os.path.join(tools, "testguard.sh")])):
    got = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    print(label, "exit", got.returncode, "out", got.stdout.split(), "err", got.stderr.strip()[-200:])
again = subprocess.run([os.path.join(tools, "testguard"), "run", "cat", "/proc/net/dev"], capture_output=True,
                       text=True, timeout=60, env=dict(os.environ, HYPRBRO_TEST_ALLOW="net"))
names = [line.split(":")[0].strip() for line in again.stdout.splitlines()[2:]]
print("asked-again", again.returncode, names)
"""


def forged_marker(failures):
    """From inside the jail the opt-out marker cannot be changed, a covered /run with a forged "net" marker is
    refused by both guard twins, and asking the launcher for net again adds no interface."""
    root = tempfile.mkdtemp(prefix="tgp-marker-", dir=os.environ.get("TMPDIR") or "/tmp")
    try:
        forger = os.path.join(root, "forger.py")
        with open(forger, "w", encoding="utf-8") as fh:
            fh.write(MARKER_FORGER)
        proc = launch(["python3", "-I", forger, os.path.join(REPO, "tools")], fresh_env())
        lines = proc.stdout.splitlines()
        for want in ("marker-write refused", "marker-unlink refused", "marker-rename refused",
                     "asked-again 0 ['lo']"):
            if want not in lines:
                failures.append("forged marker: no %r line" % want)
        refusal = "the jail marker allows net, but this network namespace shows no host interface"
        for twin, out in (("python", "['forged']"), ("shell", "[]")):
            if not any(ln.startswith("%s exit 3 out %s" % (twin, out)) and refusal in ln for ln in lines):
                failures.append("forged marker: the %s guard did not refuse it: %r"
                                % (twin, [ln for ln in lines if ln.startswith(twin)]))
    except (OSError, subprocess.SubprocessError) as err:
        failures.append("forged marker self-test: %s" % err)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def git_environment(failures):
    """A guarded command never inherits git's repository variables. GIT_DIR points at a throwaway repository here,
    as a commit hook would leave it; the command's git calls must act on their own directory instead."""
    root = tempfile.mkdtemp(prefix="tgp-git-", dir=os.environ.get("TMPDIR") or "/tmp")
    try:
        victim, other = os.path.join(root, "victim"), os.path.join(root, "other")
        for path in (victim, other):
            os.makedirs(path)
            git_init(path)
        config = os.path.join(victim, ".git", "config")
        with open(config, "rb") as fh:
            before = fh.read()
        planted = {"GIT_DIR": os.path.join(victim, ".git"), "GIT_WORK_TREE": victim,
                   "GIT_INDEX_FILE": os.path.join(victim, ".git", "index"), "GIT_PREFIX": "x/"}
        # Already inside a sandbox: the launcher passes the environment straight through.
        proc = launch(["sh", "-c", 'git -C "$1" config hbt.planted yes && git init -q "$2"', "_",
                       other, os.path.join(root, "fresh")], dict(os.environ, **planted))
        if proc.returncode != 0:
            failures.append("git environment: exit %d (%s)" % (proc.returncode, proc.stderr.strip()[-200:]))
        with open(config, "rb") as fh:
            if fh.read() != before:
                failures.append("git environment: a guarded command changed the GIT_DIR repository's config")
        with open(os.path.join(other, ".git", "config"), encoding="utf-8") as fh:
            if "planted = yes" not in fh.read():
                failures.append("git environment: the command did not act on its own repository")
        # Both ways into the guard drop the variables.
        for label, env in (("pass-through", dict(os.environ, **planted)), ("new jail", fresh_env(**planted))):
            proc = launch(["env"], env)
            left = sorted(ln.split("=")[0] for ln in proc.stdout.splitlines() if ln.split("=")[0] in planted)
            if proc.returncode != 0 or left:
                failures.append("git environment (%s): exit %d, still set: %s" % (label, proc.returncode, left))
    except (OSError, subprocess.SubprocessError) as err:
        failures.append("git environment self-test: %s" % err)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def private_bus(failures):
    """A test's own socket in the jail's /tmp (dbus-run-session makes one) does not stop either guard twin."""
    script = ('python3 -I -c "import sys; sys.path.insert(0, sys.argv[1]); import testguard_check as t; t.guard()" '
              '"$1" && . "$1/testguard.sh" && case $DBUS_SESSION_BUS_ADDRESS in unix:path=/tmp/*) echo both-passed;; '
              '*) echo "bus not under /tmp: $DBUS_SESSION_BUS_ADDRESS";; esac')
    proc = launch(["dbus-run-session", "--", "bash", "-c", script, "_", os.path.join(REPO, "tools")], fresh_env())
    if proc.returncode != 0 or "both-passed" not in proc.stdout:
        failures.append("private bus in /tmp: exit %d (%s %s)"
                        % (proc.returncode, proc.stdout.strip()[-100:], proc.stderr.strip()[-200:]))


def bind_plan(failures):
    """Plant one write through the passwd path, and check the outer scratch boundary."""
    with tempfile.TemporaryDirectory() as base:
        neighbor = os.path.join(base, "other-lane")
        output = os.path.join(base, "output")
        os.mkdir(neighbor)
        os.mkdir(output)
        os.symlink(neighbor, os.path.join(base, "link"))
        for bad in (base, os.path.join(base, "link"), "/tmp", "/"):
            proc = launch(["--write-dir", bad, "true"], fresh_env())
            if proc.returncode != 3 or "--write-dir" not in proc.stderr:
                failures.append("unsafe write grant accepted: %s" % bad)
        # Build against a real directory, as at first entry. A second jail over
        # this runner's own mounted checkout deliberately receives a read-only view.
        source = os.path.join(base, "checkout")
        os.mkdir(source)
        git_init(source)
        probe = shutil.copy(JAIL_BINDS, source)
        proc = launch(["--write-dir", output, sys.executable, "-I", probe, neighbor, output],
                      fresh_env(), cwd=source)
        if proc.returncode != 0 or not os.path.isfile(os.path.join(output, "result")):
            failures.append("bind plan probe: exit %d (%s)" % (proc.returncode, proc.stderr.strip()[-300:]))
        else:
            with open(os.path.join(output, "result"), encoding="utf-8") as fh:
                if os.path.lexists(os.path.join(source, fh.read())):
                    failures.append("the test build escaped its checkout overlay")
        if os.listdir(neighbor):
            failures.append("a test wrote to another lane's directory")


def fail_closed(failures):
    """(c) No bwrap, or bwrap that cannot make namespaces: exit 3, the named line, no sandbox made."""
    empty = tempfile.mkdtemp(prefix="tgp-path-", dir="/tmp")
    broken = tempfile.mkdtemp(prefix="tgp-bad-", dir="/tmp")
    try:
        with open(os.path.join(broken, "bwrap"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\necho 'bwrap: No permissions to create new namespace' >&2\nexit 1\n")
        os.chmod(os.path.join(broken, "bwrap"), 0o755)
        cases = (
            (empty, "cannot build the test jail (bwrap is not installed or not on PATH); refusing to run unjailed"),
            (broken, "cannot build the test jail (unprivileged user namespaces are unavailable"),
        )
        for path, want in cases:
            proc = launch(["true"], fresh_env(PATH=path))
            if proc.returncode != 3 or want not in proc.stderr:
                failures.append("fail-closed (%s): exit %d, stderr %r" % (path, proc.returncode, proc.stderr.strip()[-200:]))
    except (OSError, subprocess.SubprocessError) as err:
        failures.append("fail-closed self-test: %s" % err)
    finally:
        shutil.rmtree(empty, ignore_errors=True)
        shutil.rmtree(broken, ignore_errors=True)


def unknown_allow(failures):
    """(d) An unknown HYPRBRO_TEST_ALLOW name exits 3 before anything is built."""
    proc = launch(["true"], fresh_env(HYPRBRO_TEST_ALLOW="everything"))
    if proc.returncode != 3 or "unknown HYPRBRO_TEST_ALLOW name: everything" not in proc.stderr:
        failures.append("unknown HYPRBRO_TEST_ALLOW: exit %d, stderr %r" % (proc.returncode, proc.stderr.strip()[-200:]))
    # The wayland opt-out needs a parent compositor socket; without one it refuses rather than running unbound.
    proc = launch(["true"], fresh_env(HYPRBRO_TEST_ALLOW="wayland"))
    if proc.returncode != 3 or "needs a parent WAYLAND_DISPLAY socket" not in proc.stderr:
        failures.append("wayland opt-out without a socket: exit %d, stderr %r" % (proc.returncode, proc.stderr.strip()[-200:]))


    # A normal inherited display, its absolute form and indirect parent must all fail before binding.
    with tempfile.TemporaryDirectory() as parent:
        runtime = "/run/user/%d" % os.getuid()
        indirect = os.path.join(parent, "link")
        os.symlink(runtime, indirect)
        for name, directory in (("wayland-1", runtime), (runtime + "/wayland-1", parent),
                                ("wayland-1", indirect)):
            proc = launch(["true"], fresh_env(HYPRBRO_TEST_ALLOW="wayland", WAYLAND_DISPLAY=name,
                                              XDG_RUNTIME_DIR=directory))
            if proc.returncode != 3 or "requires a private test compositor" not in proc.stderr:
                failures.append("accepted desktop path %s/%s: %s" % (directory, name, proc.stderr.strip()))


def busy_gate(failures):
    """A game or measurement blocks even a launch with no bwrap, before sandbox creation."""
    for argv in (["reaper", "SteamLaunch", "AppId=42"],
                 ["python3", "-IB", "-c", "from lift.cli import main", "lift/lib", "quick"]):
        if not tg.busy_activity(argv):
            failures.append("missed a busy machine: %r" % argv)
    for argv in (["steam"], ["grep", "steam_app_42"], ["bro-lift", "report"]):
        if tg.busy_activity(argv):
            failures.append("false busy machine: %r" % argv)
    # The parent can see a nested jail's fake game in /proc. It must ignore it. The child
    # reports readiness only after exec, then waits for EOF. No polling or launch race.
    import select
    inner = ["bash", "-c", """exec -a steam_app_42 /usr/bin/python3 -I -c 'import sys
print("started", flush=True)
sys.stdin.read()'"""]
    with subprocess.Popen([LAUNCHER, "run", *inner], cwd=REPO, env=fresh_env(), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as nested:
        try:
            ready = select.select([nested.stdout], [], [], 10)[0]
            if not ready or nested.stdout.readline().strip() != b"started":
                failures.append("the private Steam fixture did not start")
            elif tg.busy_machine():
                failures.append("a child jail blocked its parent")
        finally:
            try:
                _, err = nested.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                nested.kill()
                _, err = nested.communicate()
            if nested.returncode:
                failures.append("private Steam fixture exited %s: %s" % (nested.returncode, err[-200:]))
    # A sibling in this same namespace must still block the launcher.
    for name, expected in (("steam_app_42", "A Steam game"), ("gpusample.py", "A performance measurement")):
        with subprocess.Popen([name, "20"], executable="/usr/bin/sleep") as child:
            try:
                proc = launch(["true"], fresh_env(PATH="/nonexistent"))
                if proc.returncode != 3 or proc.stderr != expected + " is running, so try the tests again later.\n":
                    failures.append("busy gate %s: exit %d (%s)" % (name, proc.returncode, proc.stderr.strip()))
            finally:
                child.terminate()


def no_owl(failures):
    """Owner's rule, 2026-12-16: upstream's owl wallpaper is never shown, in test desktops too."""
    owl = "52c1e64926a698edf9b3e45c6e82dd31c2320f3ff4684fa2a83d1eefabe21daf"
    assets = os.path.join(REPO, "qoopa", "assets")
    paths = [tg.OWL_WALLPAPER]
    if os.path.isdir(assets):
        paths += [os.path.join(assets, name) for name in os.listdir(assets)]
    for path in paths:
        if os.path.isfile(path):
            with open(path, "rb") as fh:
                if hashlib.sha256(fh.read()).hexdigest() == owl:
                    failures.append("the owl wallpaper is visible at %s" % path)


def jail_tests():
    failures = []
    no_owl(failures)
    busy_gate(failures)
    live_jail(failures)
    bind_plan(failures)
    private_bus(failures)
    git_environment(failures)
    forged_marker(failures)
    planted(failures)
    env_i_child(failures)
    fail_closed(failures)
    unknown_allow(failures)
    return failures


def main():
    entries = tg.entry_points(REPO)
    makes = tg.makefiles(REPO)
    failures = []
    for path in entries:
        problem = static_entry(path)
        if problem:
            failures.append(problem)
    for path in makes:
        failures.extend(static_make(path))

    make_targets = []
    for path in makes:
        targets = [m.group(1) for m in tg.MAKE_TEST_TARGET.finditer(read_text(path))]
        if targets:
            make_targets.append((path, targets[0]))

    # This home must be outside the stamped tree, even inside the launcher's jail.
    canary = tempfile.mkdtemp(prefix="testguard-canary-", dir="/tmp")
    try:
        make_canary(canary)
        before = snapshot(canary)
        env = sandbox_env(canary)
        with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
            jobs = [pool.submit(run_entry, p, env) for p in entries]
            jobs += [pool.submit(run_make, p, t, env) for p, t in make_targets]
            for job in jobs:
                problem = job.result()
                if problem:
                    failures.append(problem)
        after = snapshot(canary)
        if after != before:
            failures.append("canary changed: " + "; ".join(diff_snapshots(before, after)))
    finally:
        shutil.rmtree(canary, ignore_errors=True)

    failures.extend(self_test())
    failures.extend(clean_self_test())
    failures.extend(jail_tests())
    print("testguard: %d entry points, %d makefiles, %d failures"
          % (len(entries), len(makes), len(failures)))
    for item in failures:
        print("  " + item)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
