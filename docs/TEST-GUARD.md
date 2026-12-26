# Test guard

`tools/testguard.sh` (shell) and `tools/testguard_check.py` (Python) stop a test
from touching the real desktop. A test must run inside a disposable home that
the guard can verify.

**Fail closed.** With no valid sandbox, a guarded test exits 3 and prints one
line to stderr naming the variable that failed. Nothing is run.

**Run tests through the launcher.** It creates a sandbox, runs the command inside the test jail
with the sandbox environment, propagates the exit code, and deletes the sandbox
unless `HYPRBRO_TEST_KEEP=1`:

    tools/testguard run python3 -IB boombox/test/bruddy.py
    tools/testguard run make test

The launcher also makes a short runtime dir under `/tmp` (named by `HYPRBRO_TEST_RUNTIME`, stamped like the sandbox) and points `XDG_RUNTIME_DIR` at it, so Wayland socket paths stay under the unix-socket length limit; it is removed with the sandbox. The jail keeps this runtime dir visible, since the sandbox's own sockets live there.

## Before the command starts

The launcher checks the user's process list before creating the jail. It waits for no lock and exits 3 with a reason if it sees Steam launching a game, Lift measuring, or one of the performance capture tools. It recognizes the Steam reaper and `steam_app_<number>` process names, the Lift command and its Python entry point, `live-ab.sh`, `gpusample.py` and Glass Lab media scripts. It ignores processes in other PID namespaces, including other agents' simulated games and Lift tests. The pre-commit test uses the same check. It never queries the live compositor. This check is a snapshot. Agents should also defer tests during other games and measurements.

The launcher probes bubblewrap with the actual mounts before starting the command. If bubblewrap, user namespaces or an overlay mount are unavailable, it exits 3 with a reason. A valid sandbox environment outside a jail does not bypass this step.

## Files and processes visible to tests

- The host filesystem, including all shared scratch directories, is read-only. The checkout is a disposable overlay so builds can write beside their sources. Those changes vanish when the command finishes. A nested command normally reuses the same overlay. If you clear its environment and launch a fresh jail over the already mounted checkout, that checkout is read-only. Use the new temporary directory for build output. Git's common directory is read-only.
- The sandbox itself and its short runtime directory are writable. The account's passwd home is hidden beneath a read-only view of the sandbox home. Use `$HOME` or `$TMPDIR` for fixtures. A hard-coded passwd path fails. The guard suite plants one write there and verifies that it fails with `EROFS`.
- Private PID, IPC and UTS namespaces, a private `/proc` and a minimal `/dev` keep host processes and device nodes out of the test. The rfkill and backlight class directories are hidden.
- Private filesystems cover `/tmp`, `/var/tmp`, `/dev/shm` and `/run`. The launcher creates an empty `/run/user/<uid>` with mode 700. The host resolver, system bus and desktop session sockets under `/run` are hidden.
- The D-Bus system and session addresses point to `system_bus_socket` and `bus` under the short runtime directory. Nothing listens there unless the runner starts a private bus.
- The network namespace contains only loopback unless the launcher explicitly grants `net`.

To keep a result outside the sandbox, create an empty output directory under your own workspace scratch directory or `/tmp` and pass its absolute path twice. The first path grants access and the second tells the command where to write.

    out=$(mktemp -d "$PWD/../my-lane-scratch/results-XXXXXX")
    tools/testguard run --write-dir "$out" sh -c 'printf "done\n" >"$1/result"' _ "$out"

Each `--write-dir` grants access only to the named empty directory. It must belong to the caller and its path must be canonical, without symlinks. The flag can be repeated at the outer launch. A test cannot extend its grants by invoking the launcher again. Remove only directories you created and can name exactly, never by pattern.

The entry check (`testguard_check.guard()` and `tools/testguard.sh`) judges by evidence, not by environment. It scans `/run`, `/tmp`, `/var/tmp` and `/dev/shm` for Unix sockets with `lstat` (no symlinks followed) and refuses any it finds, except the guard's own sandbox and runtime dirs and, when no interface but `lo` exists, a socket under `/tmp`, `/var/tmp` or `/dev/shm` that this network namespace itself bound (a test's private bus, listed in `/proc/net/unix`; the host's sockets are not listed there): the host always has sockets there, so a socket there means the process is not jailed. It also refuses if `/proc/net/dev` names an interface other than `lo`, unless the `net` opt-out is in effect. Each refusal is one line starting `hyprbro test guard:` and exits 3, for example `hyprbro test guard: host socket reachable inside the test jail: /run/systemd/resolve/io.systemd.Resolve`.

## Children with a cleared environment

The launcher binds a read-only marker at `/run/.hyprbro-test-jail`. Its three lines contain the comma-separated opt-outs, the disposable root and the short runtime directory. The writable source is hidden behind the jail's private `/tmp`.

After `env -i`, both guards recover a missing `HYPRBRO_TEST_SANDBOX` from that marker. They fill in omitted home, XDG and temporary paths, preserving a fixture's explicit values. The usual stamp, path and jail checks then apply. An explicit path outside the sandbox still fails. A runner that replaces `/run` must pass the sandbox variables and XDG paths through itself. `HYPRBRO_TEST_JAIL=1` is informational.

**Git environment.** The launcher drops git's repository variables (`GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, `GIT_COMMON_DIR`, `GIT_PREFIX` and the rest of `git rev-parse --local-env-vars`) before it starts any command, including one already inside a sandbox. A commit hook exports them and they override `git -C`, so never run `git commit` or `tools/commit-paths` inside `tools/testguard run`.

**Opt-outs.** `HYPRBRO_TEST_ALLOW` takes a comma-separated list of the names below. Each one is narrow, and no name turns the guard off. An unknown name exits 3 before anything is built.

- `wayland`: binds only the parent's `WAYLAND_DISPLAY` socket into the private runtime dir and sets `WAYLAND_DISPLAY` to that bind. Use this only to reach a private test compositor. The launcher refuses missing sockets and paths under `/run/user`, including the inherited desktop and paths through symlinked directories. Start the parent in a private runtime directory. Without this name the parent's compositor name is dropped.
- `net`: keeps the host network namespace (no `--unshare-net`), and the entry check then accepts non-lo interfaces. For guest runners that need qemu user networking. Keep all sockets inside the stamped sandbox or its runtime directory. When the network is shared, a new socket directly under `/tmp` cannot be distinguished from a host socket. `/run` stays private. It shares the host's abstract Unix socket namespace (abstract X11 and D-Bus sockets are reachable), so it is for guest runners only, never for a desktop test. The entry check believes a `net` claim only when the namespace shows a host interface; a claim with only `lo` is refused. Future fix: run the guest runner under a slirp or pasta network namespace, which gives user networking without the host's namespace.
- `qemu-lock` exposes `/dev/kvm` when present and shares just the existing `~/.cache/hyprbro/qemu/vm.lock` file. Both the sandbox home path and the passwd home path refer to the same lock. Save guest images inside the sandbox or a named output directory.

**Owners and cleanup.** Each sandbox and runtime dir records its owner in an `owner` file: the launcher's pid, that process's start time (field 22 of `/proc/<pid>/stat`) and the boot id. Sandboxes are never removed by glob or `rm -rf`. Remove a kept sandbox with `tools/testguard clean <BASE>`. It removes a sandbox (and its `/tmp/hbt-*` runtime dir) only when its owner is gone: the boot id differs, `/proc/<pid>` is missing, or the start time differs. It leaves alone any directory without a stamp, any sandbox without an owner file (printed as `unknown owner, left alone`), any sandbox whose owner is alive, and any symlink, which it never follows. Stale `/tmp/hbt-*` dirs go too, when their sandbox no longer exists and their owner has exited.

**Lost sandbox.** The launcher passes each child's stderr through live; if any line carries the guard's refusal, the run exits 3 even when the command exited 0, because a runner that drops the sandbox into its jail has not tested anything.

**The marker.** A sandbox is valid only when `HYPRBRO_TEST_SANDBOX` is an
absolute directory that holds a `.hyprbro-test-sandbox` file whose content is
the directory's realpath. The directory must not be under your real home, and
`HOME`, the `XDG_*` directories and every `HYPRBRO_*` path variable must resolve
inside it. `tools/testguard check` reports whether the current environment is valid.

**New tests are covered automatically.** `tools/testguard list` prints every
tracked test entry point: `tests/` or `test/` files with a `.sh` or `.py`
extension, plus `test_*.py`, `*_test.sh`, `*-test.sh`, `run_tests.sh` and
`run-*.sh` under a test directory. Makefile targets starting with `test` are
found by `testguard_check.makefiles()`.

**Opting a helper out.** Add `testguard: not-an-entry-point` in the first five
lines of a helper file. Helpers named `lib.sh`, `*-lib.sh`, `*_lib.sh`,
`conftest.py` and `__init__.py` are skipped without the comment. Children that only run inside a jail's runner use the same marker, for example `core/test/t_fixed_release_successor.py`, which runs only inside `core/test/t_fixed_release.sh`.

## First guest run under the jail must check

Before the first guest (VM) run under the jail is trusted, check each of these from inside the jail, by hand or with a probe:

- The shared guest lock file is writable and has the same device and inode through either home path. Writes elsewhere through the passwd home fail.
- `HYPRBRO_TEST_ALLOW=net` gives qemu user networking, and nothing else gets a host interface.
- Private `/run` still hides host sockets: `find /run /tmp /var/tmp /dev/shm -type s` finds only the guard's own runtime dir.
- `/dev/kvm` is usable from inside (`qemu-system-x86_64 -accel kvm` starts).
- The guest console and serial sockets live in the sandbox runtime dir, not under `/run`.
- The guest lock (`~/.cache/hyprbro/qemu/vm.lock`) is released when the run fails, not only when it passes.
- No host resolver is used unless `net` is granted: a name lookup fails with "Temporary failure in name resolution".

## Nested Top Shelf test bed

Use the shared `nested-run` wrapper around the guard. This holds the nested compositor lock, sets a time limit, and checks for surviving descendants. Keep the compositor and all clients inside one guarded command. Reserve a fresh, empty evidence directory with `--write-dir` when saving captures.

```sh
nested-run --wait 900 --limit 120 -- nice -n 15 ionice -c3 tools/testguard run \
    bash topshelf/test/sway-bed.sh "$archives" -- bash -ec '
        trap "topshelf/test/testbed.sh stop" EXIT
        TS_NOCTALIA_BIN="$1" topshelf/test/testbed.sh start
        topshelf/test/testbed.sh msg status
    ' _ "$candidate"
```

Pass the absolute path of the candidate shell. The archive directory holds the offline Sway, wlroots and libliftoff packages named in `sway-bed.sh`. It verifies SHA-256 hashes of private copies and extracts only the required binaries and libraries under the disposable test root. The helper refuses guard opt-outs and inherited displays, checks loopback and the absence of host devices, sockets and the resolver, then masks sysfs. It runs one headless software output at 1920 × 1080 with scale 1.5. `HEADLESS-1` takes the role of `TS-1`. This setup does not exercise Hyprland-specific effects or a second monitor.

The Top Shelf bed builds a fresh configuration from `core/base/noctalia/config.toml`, creates private session and system buses, starts an isolated PipeWire graph, and provides a fake radio switch through `NOCTALIA_RFKILL_ROOT`. The system bus and switch tree live in the short test runtime. When set, `TS_SYSTEM_BUS=FILE` publishes the private address in `FILE` and the tree path in `FILE.rfkill` for `fake-bluez.py`. The bed checks the launch environment and the running shell. A desktop system bus could let the shell claim the real BlueZ pairing agent. Never pass a desktop display, bus or radio device into this bed.
