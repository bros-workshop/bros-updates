"""Apply the first freeze and retain the recovery handoff under root ownership."""
from contextlib import contextmanager, nullcontext, suppress
import base64
import ctypes
import fcntl
import io
import json
import os
from pathlib import Path
from urllib import error as urlerror, parse, request
import platform
import pwd
import re
import runpy
import secrets
import shutil
import stat
import subprocess
import tarfile
import tempfile

import boot_identity
import roles
from fixed_release import HEADERS, HEADER_TOOLS, NVIDIA_FILES
from fixed_release import (ANCHOR, BOOT_SIGNER_FILES, FACTORY_STAMPS, HALFPIPE, HALFPIPE_LIBRARIES, HALFPIPE_MODULES,
                           HOUSE_DIRECTORY, LEXAR, PROFILE_FORMAT, PUBLIC_PREDECESSORS, REVISION,
                           ahead_inventory, authenticate, check_boot_signer_files, check_desktop_candidate, closure,
                           compatible_replacements, desktop_projection,
                           digest, directory, generation_delta, house_rows, included_names, inspect_payload,
                           make_generation, package_blob, profile_db_path, profile_differences,
                           profile_name, read_manifest, require, restore_catalog, retirement_names,
                           select_manifest, validate_successor, write_blob)
from fixed_release_adopter import expected, inventory, load_json, match, SHA, shape
from fixed_release_alpm import BlockedDependencies, Transaction, compare_versions
from fixed_release_trust import git


# Providers for the shipped Qoopa and plugin binaries and their compositor ABI.
# A generation that changes those binaries carries its own requirements.
DESKTOP_PROVIDERS = {
    "aquamarine": ("libaquamarine.so.15",),
    "hyprcursor": ("libhyprcursor.so.0",),
    "hyprgraphics": ("libhyprgraphics.so.6",),
    "hyprlang": ("libhyprlang.so.2",),
    "hyprutils": ("libhyprutils.so.13",),
    "hyprwire": ("libhyprwire.so.3",),
    "libffi": ("libffi.so.8",),
    "libinput": ("libinput.so.10",),
    "openssl": ("libcrypto.so.4", "libssl.so.4"),
    "zlib": ("libz.so.1",),
    'glibc': ('ld-linux-x86-64.so.2', 'libc.so.6', 'libm.so.6'),
    'libglvnd': ('libEGL.so.1', 'libGLESv2.so.2'),
    'cairo': ('libcairo.so.2',),
    'curl': ('libcurl.so.4',),
    'fontconfig': ('libfontconfig.so.1',),
    'freetype2': ('libfreetype.so.6',),
    'libgcc': ('libgcc_s.so.1',),
    'glib2': ('libgio-2.0.so.0', 'libglib-2.0.so.0', 'libgobject-2.0.so.0'),
    'harfbuzz': ('libharfbuzz.so.0',),
    'libical': ('libical.so.4.0',),
    'jemalloc': ('libjemalloc.so.2',),
    'libjxl': ('libjxl.so.0.13', 'libjxl_threads.so.0.13'),
    'md4c': ('libmd4c.so.0',),
    'pam': ('libpam.so.0',),
    'pango': ('libpango-1.0.so.0', 'libpangocairo-1.0.so.0', 'libpangoft2-1.0.so.0'),
    'libpipewire': ('libpipewire-0.3.so.0',),
    'polkit': ('libpolkit-agent-1.so.0', 'libpolkit-gobject-1.so.0'),
    'libqalculate': ('libqalculate.so.23',),
    'librsvg': ('librsvg-2.so.2',),
    'sdbus-cpp': ('libsdbus-c++.so.2',),
    'libsecret': ('libsecret-1.so.0',),
    'libsndfile': ('libsndfile.so.1',),
    'libsodium': ('libsodium.so.26',),
    'libstdc++': ('libstdc++.so.6',),
    'tomlplusplus': ('libtomlplusplus.so.3',),
    'wayland': ('libwayland-client.so.0', 'libwayland-egl.so.1', 'libwayland-server.so.0'),
    'libwebp': ('libwebp.so.7', 'libwebpdemux.so.2'),
    'libwireplumber': ('libwireplumber-0.5.so.0',),
    'libxkbcommon': ('libxkbcommon.so.0',),
    'libxml2': ('libxml2.so.16',),
}
DESKTOP_VERSION_NODES = {
    "ld-linux-x86-64.so.2": ("GLIBC_2.3",),
    "libc.so.6": """
    GLIBC_2.10 GLIBC_2.14 GLIBC_2.15 GLIBC_2.16 GLIBC_2.17 GLIBC_2.2.5 GLIBC_2.27 GLIBC_2.28
    GLIBC_2.3 GLIBC_2.3.2 GLIBC_2.3.4 GLIBC_2.32 GLIBC_2.33 GLIBC_2.34 GLIBC_2.38 GLIBC_2.4
    GLIBC_2.7 GLIBC_2.9 GLIBC_ABI_DT_RELR
    """.split(),
    "libcurl.so.4": ("CURL_OPENSSL_4",),
    "libcrypto.so.4": ("OPENSSL_4.0.0",),
    "libffi.so.8": ("LIBFFI_BASE_8.0",),
    "libinput.so.10": """
    LIBINPUT_0.12.0 LIBINPUT_0.14.0 LIBINPUT_0.19.0 LIBINPUT_0.20.0 LIBINPUT_0.21.0
    LIBINPUT_1.1 LIBINPUT_1.2 LIBINPUT_1.3 LIBINPUT_1.4 LIBINPUT_1.5 LIBINPUT_1.7
    LIBINPUT_1.15 LIBINPUT_1.19 LIBINPUT_1.23 LIBINPUT_1.26 LIBINPUT_1.28 LIBINPUT_1.29 LIBINPUT_1.30
    """.split(),
    "libssl.so.4": ("OPENSSL_4.0.0",),
    "libz.so.1": ("ZLIB_1.2.0",),
    "libgcc_s.so.1": """
    GCC_12.0.0 GCC_13.0.0 GCC_3.0 GCC_4.0.0 GCC_4.3.0
    """.split(),
    "libjxl.so.0.13": ("JXL_0",),
    "libjxl_threads.so.0.13": ("JXL_0",),
    "libm.so.6": """
    GLIBC_2.2.5 GLIBC_2.27 GLIBC_2.29 GLIBC_2.35 GLIBC_2.38 GLIBC_2.43 GLIBC_2.44
    """.split(),
    "libpam.so.0": ("LIBPAM_1.0",),
    "libsndfile.so.1": ("libsndfile.so.1.0",),
    "libstdc++.so.6": """
    CXXABI_1.3 CXXABI_1.3.11 CXXABI_1.3.13 CXXABI_1.3.15 CXXABI_1.3.2 CXXABI_1.3.3
    CXXABI_1.3.5 CXXABI_1.3.7 CXXABI_1.3.8 CXXABI_1.3.9 GLIBCXX_3.4 GLIBCXX_3.4.11
    GLIBCXX_3.4.14 GLIBCXX_3.4.15 GLIBCXX_3.4.17 GLIBCXX_3.4.18 GLIBCXX_3.4.19
    GLIBCXX_3.4.20 GLIBCXX_3.4.21 GLIBCXX_3.4.22 GLIBCXX_3.4.26 GLIBCXX_3.4.29
    GLIBCXX_3.4.30 GLIBCXX_3.4.31 GLIBCXX_3.4.32 GLIBCXX_3.4.34 GLIBCXX_3.4.35
    GLIBCXX_3.4.36 GLIBCXX_3.4.9
    """.split(),
    "libxkbcommon.so.0": """
    V_0.5.0 V_0.8.0
    """.split(),
}


def owned(path, *, private=False, file=False):
    metadata = path.lstat()
    wanted = stat.S_ISREG if file else stat.S_ISDIR
    require(wanted(metadata.st_mode) and metadata.st_uid == 0 and
            not metadata.st_mode & (0o077 if private else 0o022), f"Unsafe root path: {path}")
    return path


def owned_tree(path):
    for parent in reversed((path, *path.parents)):
        owned(parent)
    return path


def sync_dir(path):
    with directory(path) as fd:
        os.fsync(fd)


def _test_fence(path):
    """Test fence: with HYPRBRO_NO_LIVE=1 or HYPRBRO_TEST_SANDBOX set, refuse writes under the real home
    unless the target also lies under HYPRBRO_TEST_SANDBOX."""
    import pwd
    import sys
    if os.environ.get("HYPRBRO_NO_LIVE") != "1" and not os.environ.get("HYPRBRO_TEST_SANDBOX"):
        return
    real = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    target = os.path.realpath(str(path))

    def under(p, root):
        return p == root or p.startswith(root.rstrip(os.sep) + os.sep)

    sandbox = os.environ.get("HYPRBRO_TEST_SANDBOX", "")
    if not under(target, real) or (sandbox and under(target, os.path.realpath(sandbox))):
        return
    msg = f"hyprbro: test fence refused write to {path}"
    print(msg, file=sys.stderr)
    raise PermissionError(msg)


def atomic(path, content, mode=0o600):
    _test_fence(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".fixed-", delete=False) as stream:
        scratch = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
            scratch.replace(path)
            sync_dir(path.parent)
        finally:
            scratch.unlink(missing_ok=True)


def record(path, data):
    atomic(path, (json.dumps(data, sort_keys=True, indent=2) + "\n").encode())


def mismatch_report(state, differences, *, undo=False):
    """Write the complete diff separately from the signed transition and recovery records."""
    owned_tree(state.parent)
    state.mkdir(mode=0o700, exist_ok=True)
    owned(state, private=True)
    path = state / ("undo-package-mismatch.txt" if undo else "package-mismatch.txt")
    complete = []
    examples = []
    for name, tested, installed in differences:
        if tested is None:
            version, arch = installed
            complete.append(f"{name} {version} ({arch}): extra")
            examples.append(f"{name}: extra, not in the tested set")
        elif installed is None:
            version, arch = tested
            complete.append(f"{name}: missing (expected {version} ({arch}))")
            examples.append(f"{name}: missing (BrOS expects {version})")
        else:
            version, arch = installed
            expected_version, expected_arch = tested
            complete.append(f"{name} {version} ({arch}): expected {expected_version} ({expected_arch})")
            if arch != expected_arch:
                examples.append(f"{name} {version} ({arch}): BrOS tested {expected_version} ({expected_arch})")
            else:
                examples.append(f"{name} {version}: BrOS tested {expected_version}")
    atomic(path, ("\n".join(complete) + "\n").encode())
    count = len(differences)
    if undo:
        summary = ("1 package changed" if count == 1 else f"{count} packages changed")
        return f"Can't roll back yet: {summary} after the update, so nothing was rolled back. See them: sudo cat {path}"
    summary = ("1 installed package doesn't match" if count == 1
               else f"{count} installed packages don't match")
    preview = "\n".join(f"  {example}" for example in examples[:3])
    return (f"Hold up, bro. {summary} what BrOS tested. Your system packages haven't changed."
            f"\n{preview}\nSee the full list: sudo cat {path}\n"
            "Send it to whoever set up your BrOS, or run bro doctor.")


@contextmanager
def exclusive(state):
    fd = os.open(state / "apply.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def rows(by_name):
    return [{"name": name, "version": version, "arch": arch}
            for name, (version, arch) in sorted(by_name.items())]


def original_policy(config, approved, work):
    owned(config, file=True)
    require(digest(config) == approved, "pacman.conf changed since root transition approval.")
    old = config.read_bytes()
    # Keep only the rollback copy of BrOS's optional Include. Any other
    # effective restriction or path override fails prior to package preparation.
    lines = old.decode().splitlines(keepends=True)
    without_hold = "".join(line for line in lines if
                           line.split("#", 1)[0].strip() != "Include = /etc/pacman.d/hyprbro-hold.conf")
    check = work / "old-policy.conf"
    check.write_text(without_hold)
    for directive, wanted in (
            ("IgnorePkg", ""), ("IgnoreGroup", ""), ("NoUpgrade", ""), ("NoExtract", ""),
            ("RootDir", "/"), ("DBPath", "/var/lib/pacman/"),
            ("GPGDir", "/etc/pacman.d/gnupg/"), ("HookDir", "/etc/pacman.d/hooks/"),
            ("HoldPkg", "pacman\nglibc")):
        result = subprocess.run(["/usr/bin/pacman-conf", "--config", str(check), directive],
                                env={"PATH": "/usr/bin", "LC_ALL": "C"},
                                capture_output=True, text=True, timeout=15, check=True)
        value = result.stdout.strip()
        require(not result.stderr and (value == wanted or directive == "HoldPkg" and not value),
                f"Unsupported effective pacman setting: {directive} = {value}")
    return old


def state_policy(state):
    policy_path = owned(state / "policy.json", private=True, file=True)
    pending_path = owned(state / "pending.json", private=True, file=True)
    policy = load_json(policy_path.read_bytes())
    pending = load_json(pending_path.read_bytes())
    shape(policy, {"minimum_sequence"}, "fixed-release root policy")
    optional = set()
    if "factory" in pending:
        optional = {"factory", "predecessor"}
        require(pending["factory"] in {REVISION, LEXAR} and pending.get("predecessor") in PUBLIC_PREDECESSORS,
                "Invalid factory provenance in root authorization.")
    shape(pending, {"channel", "tag", "commit", "sequence", "selected", "pacman_conf_sha256",
                    "recovery"} | optional, "root transition authorization")
    require(type(policy["minimum_sequence"]) is int and policy["minimum_sequence"] > 0
            and type(pending["sequence"]) is int and pending["sequence"] >= policy["minimum_sequence"]
            and pending["channel"] == "stable" and match(SHA, pending["pacman_conf_sha256"])
            and isinstance(pending["recovery"], str) and 0 < len(pending["recovery"]) <= 256,
            "No eligible stable transition and recovery record are authorized.")
    return pending


def verify_generation(generation, files, config, sync):
    require(set(p.name for p in owned(generation).iterdir()) == set(files),
            "Frozen generation contents differ from the journal.")
    for name, sha256 in files.items():
        require(digest(owned(generation / name, file=True)) == sha256, "Frozen generation changed.")
        active = config if name == "pacman.conf" else sync / name
        require(digest(owned(active, file=True)) == sha256, f"Active generation changed: {active}")


def desktop_library_issues(root):
    directory = owned_tree(root / "usr/lib")
    issues = {}
    for package, libraries in DESKTOP_PROVIDERS.items():
        for name in libraries:
            try:
                library = (directory / name).resolve(strict=True)
            except (OSError, RuntimeError):
                issues[package] = name
                break
            require(library.is_relative_to(directory), f"Unsafe library path for {name}.")
            owned(library, file=True)
            result = subprocess.run(["/usr/bin/readelf", "--wide", "--dynamic", "--version-info", library],
                                    env={"PATH": "/usr/bin", "LC_ALL": "C"}, text=True, capture_output=True, timeout=10)
            sonames = re.findall(r"\(SONAME\).*?\[([^]]+)\]", result.stdout)
            definitions = result.stdout.partition("Version definition section")[2].partition("Version needs section")[0]
            provided = set(re.findall(r"\bName: (\S+)", definitions))
            if result.returncode or sonames != [name] or not set(DESKTOP_VERSION_NODES.get(name, ())) <= provided:
                issues[package] = name
                break
    return issues


def require_desktop_libraries(root):
    issues = desktop_library_issues(root)
    require(not issues, "BrOS could not restore compatible libraries for " + ", ".join(sorted(issues)) + ".")


def check_halfpipe_install(revision):
    """Test the actual installed executable before the generation can become active."""
    directory = owned_tree(Path("/usr/lib/bros-halfpipe") / revision)
    manifest = owned(directory / "manifest", file=True).read_text().splitlines()
    result = subprocess.run(["/usr/bin/Hyprland", "--version-json"], cwd="/", user=65534, group=65534,
                            extra_groups=[], env={"PATH": "/usr/bin", "LC_ALL": "C", "HOME": "/"},
                            capture_output=True, timeout=10, check=True)
    version = load_json(result.stdout)
    require(version["branch"] == "halfpipe" and version["commit"] == revision
            and len(manifest) == 2 + len(HALFPIPE_MODULES) and version["abiHash"] == manifest[0],
            "The installed Halfpipe build does not match the signed release.")
    for name in HALFPIPE_MODULES:
        require(f"{digest(owned(directory / name, file=True))}  {name}" in manifest[2:],
                f"The installed Halfpipe module {name} does not match the compositor.")


def copy_frozen_databases(frozen, sync, repository_rows):
    repos = []
    for db in sorted(frozen.glob("*.db")):
        shutil.copyfile(db, sync / db.name)
        origin = db.stem.rsplit("-", 1)[1]
        expected = {row["name"]: (row["version"], row["arch"])
                    for row in repository_rows.values() if row["origin"] == origin}
        repos.append((db.stem, expected))
    return repos


def resolve_compatibility(work, source, frozen, before, after, signed, repairs, extra, repository_rows,
                          *, retirements=(), halfpipe=False):
    """Use the verified sync metadata to close a repair over installed dependencies."""
    root = work / "compatibility-plan"
    database = root / "db"
    (database / "sync").mkdir(parents=True)
    shutil.copytree(owned(source / "local"), database / "local", symlinks=True)
    repos = copy_frozen_databases(frozen, database / "sync", repository_rows)
    while True:
        after.update((name, signed[name]) for name in repairs)
        changes, expected_removals = generation_delta(before, after, repairs=repairs,
                                                      header_change=HEADERS in retirements, halfpipe=halfpipe)
        proposed = set(expected_removals)
        while True:
            try:
                with Transaction(root, database, work / "compatibility.log", db_only=True, frozen_repos=repos) as preview:
                    additions, removals = preview.prepare_repository_batch(changes, sorted(proposed), eligible_extras=extra)
                break
            except BlockedDependencies as problem:
                if any(cause in retirements for _, cause in problem.targets):
                    raise
                aside = {name for name, cause in problem.targets if name in extra and cause in problem.removals}
                if aside - proposed:
                    proposed.update(aside)
                    continue
                # A restored package can make a newer locked dependent
                # inconsistent. Retest that dependent at the signed version.
                dependent = {name for name, cause in problem.targets
                             if name in signed and name in before and before[name] != signed[name]
                             and (cause in changes or (cause in signed and before.get(cause) != signed[cause]))}
                if not dependent - repairs:
                    raise
                repairs.update(dependent)
                additions = None
                break
        if additions is None:
            continue
        actual = inventory(additions)
        require(actual == changes | {name: signed[name] for name in actual.keys() - changes.keys() if name in signed}
                and set(expected_removals) <= set(removals) <= set(expected_removals) | set(extra),
                "BrOS could not prepare a consistent compatibility repair. The system was left unchanged.")
        after.update(actual)
        repairs.update(actual.keys() - changes.keys())
        generation_delta(before, after, repairs=repairs, header_change=HEADERS in retirements, halfpipe=halfpipe)
        return repairs


def preview_frozen_upgrade(work, source, frozen, payloads, removals, after, repository_rows,
                           *, replacements, retirements=()):
    # Simulate only the local DB write, then ask libalpm for a standard -Su
    # proposal over those projected records and the exact frozen DB bytes.
    root = work / "preview-root"
    database = root / "db"
    (database / "sync").mkdir(parents=True)
    shutil.copytree(owned(source / "local"), database / "local", symlinks=True)
    with Transaction(root, database, work / "preview.log", db_only=True) as preview:
        preview.prepare_batch(payloads, removals, retirements=retirements)
        if payloads or removals:
            preview.apply()
        require(inventory(preview.installed_from_disk()) == after, "Simulated local DB differs from the solver plan.")
    repos = copy_frozen_databases(frozen, database / "sync", repository_rows)
    with Transaction(root, database, work / "preview.log", frozen_repos=repos) as preview:
        locked = {name: (repository_rows[name]["version"], repository_rows[name]["arch"]) for name in replacements}
        require(compatible_replacements(preview, locked) == replacements,
                "BrOS could not retain a compatible replacement in the signed package plan.")
        preview.check_frozen_upgrade()


def prepare_packages(transaction, work, database, payloads, removals, extras, before, restore,
                     *, retirements=()):
    if not extras and not restore:
        return transaction.prepare_batch(payloads, removals, retirements=retirements), payloads, {}

    # Keep the real DB lock while trying a fresh solve over its exact local
    # records. Only libalpm's own conflict and dependency data nominates extras.
    root = work / "package-plan"
    local = root / "db"
    local.mkdir(parents=True)
    shutil.copytree(owned(database / "local"), local / "local", symlinks=True)

    def solve(archives, eligible):
        proposed = set(removals)
        while True:
            with Transaction(root, local, work / "package-plan.log", db_only=True) as preview:
                try:
                    return preview.prepare_batch(archives, sorted(proposed), eligible_extras=eligible,
                                                 retirements=retirements)
                except BlockedDependencies as problem:
                    if any(cause in retirements for _, cause in problem.targets):
                        raise
                    names = {name for name, cause in problem.targets
                             if name in eligible and cause in problem.removals and name not in proposed}
                    if not names or names != {name for name, _ in problem.targets}:
                        raise
                    proposed.update(names)

    changes, removed = solve(payloads, extras)
    restored = {}
    for path, artifact in restore:
        name, value = artifact["name"], (artifact["version"], artifact["arch"])
        if name in before and (name not in removed or before[name] == value):
            continue
        expected_add = inventory(changes) | {name: value}
        trial = [*payloads, (path, artifact)]
        try:
            generation_delta(before, before | {name: value})
            new, out = solve(trial, set(extras) - expected_add.keys())
        except ValueError:
            continue
        if inventory(new) == expected_add and set(out) <= set(removed) - {name}:
            changes, removed = new, out
            payloads = trial
            restored[name] = value
    actual = transaction.prepare_batch(payloads, sorted(removed), retirements=retirements)
    require(inventory(changes) == inventory(actual[0]) and set(removed) == set(actual[1]),
            "BrOS could not reproduce its verified package plan. The system was left unchanged.")
    return actual, payloads, restored


def flush_packages(root, database):
    # Ensure a completed journal cannot outlive writes on separate /usr and DB filesystems.
    for path in (root / "usr", root / "etc", database):
        subprocess.run(["/usr/bin/sync", "-f", str(path)], check=True,
                       env={"PATH": "/usr/bin", "LC_ALL": "C"})


DESKTOP_SNAPSHOT = re.compile(r"[1-9][0-9]{0,9}")
DESKTOP_MARKER = {"bros-update": "fixed-desktop"}


def desktop_snapshot(tag, previous, *, runner=subprocess.run, generation=False):
    command = ("/usr/bin/snapper", "--no-dbus", "-c", "root")

    def snapper(*args):
        return runner([*command, *args], env={"PATH": "/usr/bin", "LC_ALL": "C"},
                      check=True, capture_output=True, text=True).stdout.strip()

    require(previous == "-" or DESKTOP_SNAPSHOT.fullmatch(previous), "Invalid previous desktop checkpoint.")
    marker = "fixed-release" if generation else "fixed-desktop"
    description = f"BrOS before update ({tag})" if generation else f"BrOS before desktop update to {tag}"
    number = snapper("create", "--print-number", "--read-only", "--userdata", f"bros-update={marker}",
                     "--description", description)
    require(DESKTOP_SNAPSHOT.fullmatch(number), "Snapper did not return a desktop checkpoint number.")
    if generation:
        return number

    # The old freeze checkpoint has its own marker and stays protected.
    # Keep three desktop checkpoints including the last successful one,
    # even if newer attempts failed before committing their desktop files.
    try:
        rows = load_json(snapper("--jsonout", "list", "--type", "single", "--columns",
                                 "number,default,active,user,type,cleanup,userdata,read-only"))["root"]
        eligible = {row["number"] for row in rows if type(row["number"]) is int and row["number"] > 0
                    and row["default"] is False and row["active"] is False and row["user"] == "root"
                    and row["read-only"] is True and row["type"] == "single" and row["cleanup"] == ""
                    and row["userdata"] == DESKTOP_MARKER}
        # Incomplete snapshot output must never authorize deletions.
        if int(number) in eligible:
            keep = {int(number)}
            if previous != "-" and int(previous) in eligible:
                keep.add(int(previous))
            keep.update(sorted(eligible - keep, reverse=True)[:3 - len(keep)])
            remove = sorted(eligible - keep)
            if remove:
                snapper("delete", *(str(item) for item in remove))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        # A retention failure cannot make the new checkpoint unsafe.
        pass
    return number


def authorize_desktop(stage, tag, commit, previous, *, state=Path("/var/lib/bros-fixed-release"),
                      anchor=ANCHOR):
    state = owned(owned_tree(state), private=True)
    with (exclusive(state), directory(stage) as inputs,
          tempfile.TemporaryDirectory(dir=state) as temporary):
        journal = load_json(owned(state / "journal.json", private=True, file=True).read_bytes())
        check_desktop_candidate(Path(temporary), inputs, {"tag": tag, "commit": commit}, journal, anchor)
        boot_identity.bind()
        return desktop_snapshot(tag, previous)


def admit_generation(state, authorization):
    path = state / "highest-generation.json"
    seen = load_json(owned(path, private=True, file=True).read_bytes()) if path.exists() else {}
    number = str(authorization["sequence"])
    identity = {key: authorization[key] for key in ("tag", "commit")}
    require(number not in seen or seen[number] == identity,
            "BrOS already installed a different release at this system generation.")
    require(number in seen or not seen or int(number) > max(map(int, seen)),
            "This signed system release is older than one BrOS already installed.")
    return seen | {number: identity}


def checkpoint_dir(state, authorization, *, create=False):
    token = authorization["recovery"]
    require(re.fullmatch(r"[0-9a-f]{64}", token), "Invalid BrOS recovery checkpoint identity.")
    parent = state / "generations"
    checkpoint = parent / token
    if create:
        parent.mkdir(mode=0o700, exist_ok=True)
        owned(parent, private=True)
        checkpoint.mkdir(mode=0o700)
        sync_dir(parent)
    return owned(checkpoint, private=True)


def signed_app_routes(private, commit):
    directory = "installer/apps"
    entry = f"{directory}/release-app-routes"
    if not git(private, "ls-tree", commit, "--", entry):
        return None
    scripts = private / "app-routes"
    scripts.mkdir(mode=0o700)
    for name in ("release-app-routes", "app-queue", "craft.py", "steam", "steam.desktop", "bros-steam-setup.desktop"):
        write_blob(private, commit, f"{directory}/{name}", scripts / name, 512 * 1024)
    return runpy.run_path(str(scripts / "release-app-routes"))


def prepare_successor(stage, tag, commit, predecessor, uid, *, state=Path("/var/lib/bros-fixed-release"),
                      anchor=ANCHOR):
    """Prepare the same transition format from an independently verified later tag."""
    boot_identity.bind()
    require(uid > 0 and re.fullmatch(r"[0-9a-f]{40}", predecessor), "Invalid BrOS update request.")
    state = owned(owned_tree(state), private=True)
    previous = load_json(owned(state / "journal.json", private=True, file=True).read_bytes())
    base = previous["authorization"]
    with (directory(stage) as fd, tempfile.TemporaryDirectory(dir=state) as scratch):
        work = Path(scratch)
        candidate = {"tag": tag, "commit": commit}
        manifest, _ = authenticate(work, fd, candidate, anchor)
        pending = {key: base[key] for key in ("channel", "selected", "factory") if key in base}
        pending.update(candidate, sequence=manifest["sequence"], recovery=secrets.token_hex(32),
                       pacman_conf_sha256=digest(Path("/etc/pacman.conf")), predecessor=predecessor)
        validate_successor(previous, pending, manifest)
        require(manifest.get("root_hooks") is True, "The signed update lacks a complete system generation.")
        # Catch an incomplete public export before installing recovery
        # services or taking the snapshot (which itself rewrites the menu).
        entries = git(work, "ls-tree", "-z", commit, "--", *BOOT_SIGNER_FILES)
        check_boot_signer_files({row.split(b"\t", 1)[1].decode(): row.split()[0].decode()
                                 for row in entries.split(b"\0") if row})
        variant = select_manifest(manifest, pending["selected"], pending.get("factory"))
        prepared = work / "stage"
        prepared.mkdir(mode=0o700)
        (work / "release.bundle").rename(prepared / "release.bundle")
        data = "core/update/fixed-release-data"
        for name, limit in (("lock.json", 8 * 1024**2), ("bros-qoopa.pkg.tar.zst", 128 * 1024**2)):
            write_blob(work, commit, f"{data}/{name}", prepared / name, limit)
        for origin in variant["databases"]:
            source = profile_db_path(variant, origin)
            write_blob(work, commit, f"{data}/{source}", prepared / f"{origin}.db", 16 * 1024**2)
        routes = signed_app_routes(work, commit)
        from fixed_release_recovery import protect, recover
        from promotion_recovery import arm, count_first_start, install_boot_runtime, validate_request
        with routes["legacy_guard"](Path("/")) if routes else nullcontext():
            marker = {"undo": False, "uid": uid, "snapshot": None, "predecessor": predecessor,
                      "commit": commit, "tag": tag, "system_before": base["commit"]}
            with exclusive(state):
                require(load_json(owned(state / "journal.json", private=True, file=True).read_bytes()) == previous,
                        "The system generation changed before this update began.")
                validate_request(state, marker)
                install_boot_runtime(work, commit, state)
                number = desktop_snapshot(tag, "-", generation=True)
                compositor = house_rows(variant).get(roles.ROLES["compositor"].stock)
                if compositor and previous.get("house_packages", {}).get(HALFPIPE) != compositor["package"]["sha256"]:
                    marker["session_trial"] = {"fork": compositor["fork_commit"]}
                arm(state, marker | {"snapshot": number})
            plan = {"recovery": pending["recovery"], "snapshot": number, "uid": uid, "predecessor": predecessor}
            try:
                message = apply(prepared, state=state, anchor=anchor, protect=protect, app_routes=routes,
                                successor={"authorization": pending, "base": base, "plan": plan})
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, tarfile.TarError, KeyboardInterrupt):
                try:
                    recover(number, uid, state=state, predecessor=predecessor, transition=(commit, tag))
                except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                    raise RuntimeError("BrOS could not restore the previous system generation.") from error
                raise
        count_first_start(state, number)
        print(message, flush=True)
        return number


SIGNER_DIR = "usr/lib/bros-install"
SIGNER_HOOKS = ("etc/boot/hooks/pre.d/05-bros-boot-settle", "etc/boot/hooks/post.d/95-bros-sign")
SIGNER_STATE = "var/lib/bros-secureboot"


def signer_payload(signed):
    files = {}
    for path, (name, mode) in BOOT_SIGNER_FILES.items():
        source = signed / path
        require(not source.is_symlink() and source.is_file() and source.stat().st_size > 0
                and bool(source.stat().st_mode & 0o100) == bool(mode & 0o100),
                f"The BrOS release lacks a usable {path}. Rebuild it with the Secure Boot files included.")
        files[name] = (source.read_bytes(), mode)
    return files


def install_boot_signer(signed, root=Path("/")):
    # The installed signer identifies a signed setup even if the owner
    # temporarily turned off enforcement in firmware. Never provision keys.
    directory = root / SIGNER_DIR
    refresh = directory / "refresh-secure-boot"
    if not refresh.is_file():
        from fixed_release_recovery import publish_loader
        publish_loader(root)
        return
    payload = signer_payload(signed)
    for name in ("machine.key", "machine.pem", "vendor/shimx64.efi.signed", "vendor/mmx64.efi.signed"):
        require((root / SIGNER_STATE / name).is_file(),
                f"BrOS could not update Secure Boot because {name} is missing. "
                "No Secure Boot files were installed.")
    # Publish the dependencies first. All existing callers, including Drop
    # In and the label hook, switch together when refresh is replaced.
    for name, (data, mode) in payload.items():
        atomic(directory / name, data, mode)
    for path in SIGNER_HOOKS:
        hook = root / path
        if hook.is_symlink() and os.readlink(hook) == str(refresh):
            continue
        hook.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        subprocess.run(["/usr/bin/ln", "-sfnT", refresh, hook], check=True)
    # The 12.0 and 12.2 override already invokes refresh, but only names
    # stock packages. Leave unrelated or locally replaced hooks alone.
    deploy = root / "etc/pacman.d/hooks/80-limine-efi-deploy.hook"
    if deploy.is_file() and not deploy.is_symlink():
        data = deploy.read_bytes()
        lines = data.splitlines()
        if (b"Exec = /usr/lib/bros-install/refresh-secure-boot" in lines
                and lines.count(b"Target = limine") == 1 and b"Target = bros-limine" not in lines):
            updated = re.sub(rb"^Target = limine$", b"Target = limine\nTarget = bros-limine", data, flags=re.M)
            atomic(deploy, updated, stat.S_IMODE(deploy.stat().st_mode))
    # Seed the kept copy even when the menu and artwork haven't changed.
    # The shared refresh entry converts a saved-with-warnings result to 0.
    subprocess.run([refresh], check=True)


def install_signed_root(private, commit, uid, *, repair_enrollment=False, keep_boot=False):
    """Run the selected root hooks against the private tree authenticated by apply()."""
    boot_identity.bind()
    account = pwd.getpwuid(uid)
    home = Path(account.pw_dir)
    signed = private / "root-hooks"
    signed.mkdir(mode=0o700)
    command = ["/usr/bin/git", "-C", private, "-c", "core.hooksPath=/dev/null",
               "archive", "--format=tar", commit]
    env = {"PATH": "/usr/bin", "LC_ALL": "C", "HOME": str(private),
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
    with tempfile.TemporaryFile(dir=private) as archive:
        subprocess.run(command, stdout=archive, env=env, check=True)
        archive.seek(0)
        with tarfile.open(fileobj=archive) as stream:
            stream.extractall(signed, filter="data")

    if not keep_boot:
        signer_payload(signed)  # Check the extracted files before dispatching even the first hook.
    registered = home / ".local/state/hyprbro/installed"
    selected = {path.name for path in registered.iterdir() if path.is_file() and not path.is_symlink()
                and re.fullmatch(r"[a-z0-9][a-z0-9-]*", path.name)}
    context = env | {"HOME": "/root", "BROS_VERIFIED_SYSTEM_INSTALL": "1", "HYPRBRO_ROOT": str(signed),
                     "BROS_REPAIR_LIMINE_ENROLLMENT": "1" if repair_enrollment else "0",
                     "HYPRBRO_USER": account.pw_name, "HYPRBRO_USER_HOME": str(home),
                     "HYPRBRO_STATE": str(home / ".local/state/hyprbro"),
                     "HYPRBRO_CONFIG": str(home / ".config/hyprbro"),
                     "HYPRBRO_LIB": str(home / ".local/lib/hyprbro"),
                     "HYPRBRO_BOOT_ENTRY": "keep", "PYTHONDONTWRITEBYTECODE": "1",
                     "HYPRBRO_LIFT_RAPL": "1" if Path("/etc/udev/rules.d/99-hyprbro-rapl.rules").is_file() else "0"}
    if keep_boot:
        # A USB repair keeps the previous loader and kernel until sign-in.
        # The trial service separately makes /boot read-only.
        context["BROS_RESCUE_KEEP_BOOT"] = "1"
    defaults = subprocess.check_output(
        ["/usr/bin/bash", "-c", '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_install_components'],
        env=context | {"HYPRBRO_SEND": "full-send"}, text=True)
    selected |= {Path(path).name for path in defaults.splitlines() if Path(path).parent == signed}
    hooks = []
    for path in sorted(signed.glob("*/hooks/install-root")):
        require(path.is_file() and not path.is_symlink() and os.access(path, os.X_OK),
                "A signed system hook is missing or unsupported.")
        if path.parent.parent.name in selected:
            hooks.append(path.parent.parent.name)
    require("core" in hooks and ("dropin" not in selected or "dropin" in hooks),
            "The signed update lacks its system hooks.")
    subprocess.run(["/usr/bin/bash", signed / "core/lib/root-hooks.sh", *hooks], env=context, check=True)
    return signed


def install_signed_runtime(signed):
    env = {"PATH": "/usr/bin", "LC_ALL": "C", "HOME": "/"}
    install = Path("/usr/lib/bros/fixed-release")
    owned_tree(install)
    # Publish the verified helper set together. A concurrent invocation gets
    # either complete directory; the installed recovery entry stays available.
    with tempfile.TemporaryDirectory(prefix=".fixed-runtime-", dir=install.parent) as swap:
        replacement = Path(swap) / "runtime"
        replacement.mkdir(mode=0o755)
        for name in ("fixed_release", "fixed_release_adopter", "fixed_release_alpm", "fixed_release_trust",
                     "fixed_release_apply", "fixed_release_recovery", "promotion_recovery", "roles", "boot_identity"):
            shutil.copy2(signed / "core/lib" / (name + ".py"), replacement / (name + ".py"), follow_symlinks=False)
        for name in ("bro-fixed-release.py", "bro-fixed-release-recover.py"):
            shutil.copy2(signed / "core/libexec" / name, replacement / name, follow_symlinks=False)
        for path in replacement.iterdir():
            owned(path, file=True)
        subprocess.run(["/usr/bin/sync", "-f", replacement], env=env, check=True)
        exchange_runtime(replacement, install)


def exchange_runtime(replacement, install):
    libc = ctypes.CDLL(None, use_errno=True)
    require(libc.renameat2(-100, os.fsencode(replacement), -100, os.fsencode(install), 2) == 0,
            "BrOS could not safely replace its installed verifier.")
    sync_dir(install.parent)
    sync_dir(replacement.parent)


def official_archive_url(url, filename):
    address = parse.urlsplit(url)
    return (address.scheme == "https" and address.netloc in {
        "archive.archlinux.org", "cdn77.cachyos.org", "archive.cachyos.org"
    } and not (address.query or address.fragment)
            and parse.unquote(address.path.rsplit("/", 1)[-1]) == filename)


def locate_repair_archive(artifact, destination):
    filename = artifact["filename"]
    cached = Path("/var/cache/pacman/pkg") / filename
    with suppress(OSError, ValueError):
        owned_tree(cached.parent)
        owned(cached, file=True)
        if cached.stat().st_size == artifact["size"] and digest(cached) == artifact["sha256"]:
            shutil.copyfile(cached, destination)
            return destination
    if os.environ.get("BROS_FIXED_RELEASE_OFFLINE") == "1":
        raise ValueError(f"The update drive and local cache are missing the signed archive for {artifact['name']}. "
                         "Get a complete update drive from BrOS support, or run bro update undo to cancel "
                         "the route before ejecting the drive and updating online.")

    class ArchiveRedirect(request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            require(official_archive_url(newurl, filename), "Unexpected repair archive redirect.")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = request.build_opener(ArchiveRedirect())
    for url in artifact.get("locators", ()):
        if not official_archive_url(url, filename):
            continue
        try:
            with opener.open(url, timeout=45) as response:
                require(official_archive_url(response.geturl(), filename), "Unexpected repair archive source.")
                with destination.open("xb") as archive:
                    remaining = artifact["size"] + 1
                    while remaining and (data := response.read(min(remaining, 1024**2))):
                        archive.write(data)
                        remaining -= len(data)
            if destination.stat().st_size == artifact["size"] and digest(destination) == artifact["sha256"]:
                return destination
        except (OSError, ValueError, urlerror.URLError):
            pass
        destination.unlink(missing_ok=True)
    raise ValueError(f"BrOS could not get the signed repair archive for {artifact['name']}. Nothing was changed.")


FLATPAK_PACKAGES = {"flatpak", "ostree", "libmalcontent", "composefs", "xdg-dbus-proxy"}


def flatpak_boot_skip(root, runner=subprocess.run):
    try:
        cmdline = (root / "proc/cmdline").read_text().split()
    except OSError:
        return "BrOS skipped Flatpak because it could not verify this machine’s boot setup."
    if any(arg == "ostree" or arg.startswith("ostree=") for arg in cmdline):
        return "BrOS skipped Flatpak because this machine boots with OSTree."
    # Resolve the effective HOOKS and preset options in a read-only root,
    # without exposing the active user session or allowing network access.
    isolated = ("/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--ro-bind", str(root), "/",
                "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/run", "--tmpfs", "/tmp",
                "--tmpfs", "/root", "--tmpfs", "/home", "--clearenv", "--setenv", "PATH", "/usr/bin")
    probe = r"""
        shopt -s nullglob
        . /etc/mkinitcpio.conf || exit 2
        for config in /etc/mkinitcpio.conf.d/*.conf; do . "$config" || exit 2; done
        check_hooks() {
            [[ -n ${HOOKS[*]} ]] || exit 2
            [[ ${HOOKS[*]} =~ (^|[[:space:]])ostree($|[[:space:]]) ]] && exit 10
            return 0
        }
        check_hooks
        for preset in /etc/mkinitcpio.d/*.preset; do (
            . "$preset" || exit 2
            for variable in $(compgen -A variable); do
                case $variable in
                    *_config)
                        path=${!variable}
                        [[ -n $path ]] || continue
                        unset HOOKS
                        . "$path" || exit 2
                        check_hooks ;;
                    *_options) [[ -z ${!variable} ]] ||
                        case ${!variable} in
                            *ostree*) exit 10 ;;
                            *--config*|*-c*) exit 2 ;;
                        esac ;;
                esac
            done
        ) || exit "$?"; done
    """
    try:
        result = runner([*isolated, "/usr/bin/bash", "--noprofile", "--norc", "-c", probe],
                        stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        result = None
    if result is not None and result.returncode == 0:
        return ""
    if result is not None and result.returncode == 10:
        return "BrOS skipped Flatpak because this machine boots with OSTree."
    return "BrOS skipped Flatpak because it could not verify this machine’s boot setup."


def package_archives(work, private, pending, target, changes, qoopa, *, repairs=(), house_packages=None,
                     bros_database=None, included=()):
    batches = []
    for name in changes:
        artifact = target[name]
        if name == "bros-qoopa":
            archive = qoopa
        else:
            filename = artifact["filename"]
            source = f"{HOUSE_DIRECTORY}/packages/{package_blob(artifact)}"
            # A release carries Steam's parts that a PC with NVIDIA lacks. The rest comes from the package
            # cache or the archive, each checked like a repair.
            if (name in repairs or name in included) and artifact["origin"] != "bros" and not git(private, "ls-tree", pending["commit"], "--", source):
                archive = locate_repair_archive(artifact, work / filename)
            else:
                archive = write_blob(private, pending["commit"], source, work / filename, artifact["size"])
        require(digest(archive) == artifact["sha256"] and archive.stat().st_size == artifact["size"],
                "A package archive differs from the signed lock.")
        house = artifact["origin"] == "bros" and name != "bros-qoopa"
        if house:
            inspect_payload(archive, artifact, bros_database, stock=house_packages[name])
        elif artifact["origin"] != "bros":
            signature = artifact["signature"]
            adjacent = archive.with_name(filename + ".sig")
            adjacent.write_bytes(base64.b64decode(signature["base64"], validate=True))
            require(digest(adjacent) == signature["sha256"], "A signed package signature differs from the lock.")
            if artifact["origin"] == "cachyos":
                verify_arch_package(work, adjacent, archive, distro="cachyos")
            else:
                verify_arch_package(work, adjacent, archive)
        links = house or name in repairs or name in included or name in FLATPAK_PACKAGES
        batches.append((archive, artifact | {"compatibility_archive": True} if links else artifact))
    return batches


def verify_arch_package(work, signature, archive, *, distro="archlinux"):
    public = Path("/usr/share/pacman/keyrings")
    keyring = owned(public / f"{distro}.gpg", file=True)
    trust = work / "arch-trust"
    trust.mkdir(mode=0o700, exist_ok=True)
    decoded = trust / f"{distro}.gpg"
    env = {"PATH": "/usr/bin", "LC_ALL": "C", "HOME": str(trust)}
    if not decoded.exists():
        subprocess.run(["/usr/bin/gpg", "--batch", "--no-options", "--homedir", trust,
                        "--dearmor", "--output", decoded, keyring], check=True, env=env, capture_output=True)
    result = subprocess.run(["/usr/bin/gpgv", "--homedir", trust, "--status-fd", "1",
                             "--keyring", decoded, signature, archive],
                            check=True, env=env, capture_output=True, text=True)
    revoked_file = public / f"{distro}-revoked"
    revoked = set(owned(revoked_file, file=True).read_text().split())
    fingerprints = [line.split() for line in result.stdout.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")]
    require(len(fingerprints) == 1 and not revoked.intersection({fingerprints[0][2], fingerprints[0][-1]}),
            "The signed package does not have a current Arch signature.")


# Repack only authenticated, unmodified factory faces. The signed recipe
# fixes the complete uncompressed archive, including metadata and licenses.
# It travels offline without carrying the same 142 MB again in every release.
FONT_PACKAGES = {
    "ttf-meslo-nerd": (
        "bros-meslo", "3.5.1-2", "Apache-2.0", "554a9177b28909620cb1b904c5d33af73a3e57e64202da232f49e35b5bdb6b0e",
        [f"fonts/TTF/MesloLGSNerdFontMono-{style}.ttf"
         for style in ("Regular", "Italic", "Bold", "BoldItalic")] + ["licenses/ttf-meslo-nerd/LICENSE.txt"]),
    "noto-fonts-cjk": (
        "bros-noto-sans-cjk", "20240730-1", "OFL-1.1", "a62ddd60e50ed93cda7dab3aa19b7ee6314847a8a2e1c120239d80554214e322",
        [f"fonts/noto-cjk/NotoSansCJK-{style}.ttc"
         for style in ("Black", "Bold", "DemiLight", "Light", "Medium", "Regular", "Thin")]
        + ["licenses/noto-fonts-cjk/LICENSE"]),
}


def font_archive(root, work, stock):
    name, version, license_id, checksum, names = FONT_PACKAGES[stock]
    files = [Path("usr/share") / path for path in names]
    archive = work / f"{name}-{version}-any.pkg.tar"
    size = sum(owned(root / path, file=True).stat().st_size for path in files)
    require(size < 150 * 1024**2, "Unexpected factory font size.")
    metadata = (f"pkgname = {name}\npkgver = {version}\narch = any\nsize = {size}\n"
                f"license = {license_id}\nprovides = {stock}={version}\nconflict = {stock}\n")
    if stock == "ttf-meslo-nerd":
        metadata += "provides = ttf-font-nerd\n"
    with tarfile.open(archive, "x:", format=tarfile.USTAR_FORMAT) as bundle:
        info = tarfile.TarInfo(".PKGINFO")
        info.size = len(metadata)
        bundle.addfile(info, io.BytesIO(metadata.encode()))
        for directory in sorted({parent for path in files for parent in path.parents if parent.parts}):
            entry = tarfile.TarInfo(str(directory))
            entry.type, entry.mode = tarfile.DIRTYPE, 0o755
            bundle.addfile(entry)
        for path in files:
            entry = tarfile.TarInfo(str(path))
            with (root / path).open("rb") as stream:
                entry.size = os.fstat(stream.fileno()).st_size
                bundle.addfile(entry, stream)
    require(digest(archive) == checksum, "Factory fonts differ from the signed BrOS subset.")
    return archive, {"name": name, "version": version, "arch": "any", "size": archive.stat().st_size,
                     "sha256": checksum}


def needs_headers(root, before):
    # DKMS does not depend on a particular kernel's headers. Also cover
    # out-of-tree modules registered manually or supplied by another provider.
    return ("dkms" in before or any(name.endswith("-dkms") for name in before)
            or any((root / "usr/src").glob("*/dkms.conf"))
            or any((root / "var/lib/dkms").glob("*/*/source/dkms.conf")))


def nvidia_signer(root, work, commit):
    # Support an update from the original installer even with Secure Boot
    # temporarily off. Publish the helper before its caller, then the hook.
    if not (root / SIGNER_DIR / "sign-nvidia-modules").is_file():
        return {}
    result = {}
    for name, (target, mode) in NVIDIA_FILES.items():
        owned_tree((root / target).parent)
        path = write_blob(work, commit, f"installer/secureboot/target/{name}", work / name, 128 * 1024)
        result[target] = path.read_bytes(), mode
    return result


def stock_wallpaper_used(root):
    # LongBoard stores copies, but personal decks and direct shell settings
    # can still refer to the source. Read only as the owner, never as root.
    # A missing home, an unreadable selection or a timeout keeps the package.
    probe = r"""
import os, sys
from pathlib import Path
home = Path(sys.argv[1])
home.stat()
files = [home / path for path in (
    ".config/hyprbro/deck-overrides.json", ".config/hyprbro/wallpapers.json",
    ".local/state/hyprbro/deck.json", ".local/state/hyprbro/wallpapers.json",
    ".local/share/hyprbro/wallpapers/index.json", ".config/noctalia/settings.json",
    ".config/noctalia/settings.toml", ".config/hypr/hyprpaper.conf")]
decks = home / ".config/hyprbro/decks"
if decks.is_dir():
    files.extend(folder / "deck.json" for folder in decks.iterdir() if folder.is_dir())
for path in files:
    try:
        with path.open("rb") as stream:
            data = stream.read(4 * 1024**2 + 1)
    except FileNotFoundError:
        continue
    if len(data) > 4 * 1024**2 or b"cachyos-wallpapers" in data:
        sys.exit(1)
"""
    try:
        for entry in (root / "etc/passwd").read_text().splitlines():
            _, _, uid, gid, _, home, _ = entry.split(":")
            if not 1000 <= int(uid) < 65534:
                continue
            checked = subprocess.run(
                ["/usr/bin/python3", "-IB", "-c", probe, root / home.lstrip("/")],
                user=int(uid), group=int(gid), extra_groups=[], cwd="/", env={"PATH": "/usr/bin"},
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
            if checked.returncode:
                return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return True
    return False


def scheduler_in_use(root):
    status = root / "sys/kernel/sched_ext/state"
    return ((status.exists() and status.read_text().strip() != "disabled")
            or (root / "etc/default/scx").exists()
            or any((root / "etc/systemd/system").glob("*.wants/scx_loader.service")))


def apply(stage, *, root=Path("/"), state=Path("/var/lib/bros-fixed-release"),
          repos=Path("/var/lib/bros-fixed-repos"), anchor=ANCHOR, protect=None, successor=None, app_routes=None):
    """Production CLI supplies only stage. Other parameters isolate test worlds."""
    if root == Path("/"):
        boot_identity.bind(root)
    require(os.geteuid() == 0 and platform.machine() == "x86_64", "Run as root on x86_64.")
    state = owned(owned_tree(state), private=True)
    repos = owned_tree(repos)
    database = owned_tree(root / "var/lib/pacman")
    sync = owned_tree(database / "sync")
    config = owned_tree(root / "etc") / "pacman.conf"
    journal = state / "journal.json"
    if protect is not None:
        from fixed_release_recovery import active_evidence, loader_package_changed, verify_boot
    with exclusive(state):
        previous = load_json(owned(journal, private=True, file=True).read_bytes()) if journal.exists() else None
        if successor is None:
            pending = state_policy(state)
            if previous is not None:
                require(previous["phase"] == "active",
                        "Fixed release was interrupted. Restore the recorded snapshot, database and config.")
                require(previous["authorization"] == pending, "A different fixed-release sequence already ran.")
                with Transaction(root, database, state / "alpm.log") as current:
                    require(inventory(current.installed()) == inventory(previous["after"]),
                            "Active installed packages differ from the fixed-release journal.")
                    if protect is not None:
                        if previous.get("root_hooks"):
                            from fixed_release_recovery import boot_evidence, boot_evidence_matches
                            require(boot_evidence_matches(boot_evidence(root), previous["post_boot"]),
                                    "Boot files changed after BrOS installed the system generation.")
                        else:
                            verify_boot(root, state,
                                        loader_changed=loader_package_changed(previous.get("additions", ())))
                    verify_generation(repos / previous["generation"], previous["files"], config, sync)
                return "Your BrOS system packages are already locked in."
        else:
            pending = successor["authorization"]
            require(previous is not None and previous["authorization"] == successor["base"],
                    "Your installed BrOS release changed before applying this update.")
            verify_generation(repos / previous["generation"], previous["files"], config, sync)
        with (directory(stage) as inputs, tempfile.TemporaryDirectory(dir=state) as temporary,
              tempfile.TemporaryDirectory(dir=repos) as staging):
            work = Path(temporary)
            manifest, manifest_hash = authenticate(work, inputs, pending, anchor, first=successor is None)
            if successor is not None:
                validate_successor(previous, pending, manifest)
                seen = admit_generation(state, pending)
            else:
                if "minimum_base" in manifest:
                    require(manifest["format"] == PROFILE_FORMAT and manifest.get("root_hooks") is True,
                            "This release needs a BrOS system generation first.")
                seen = admit_generation(state, pending)
            manifest = select_manifest(manifest, pending["selected"], pending.get("factory"))
            lock, payload = read_manifest(manifest, pending, inputs, work)
            retired = retirement_names(manifest)
            included = included_names(lock, manifest)
            profile = profile_name(pending["selected"]).replace("+", "-")
            if "lexar_welcome" in manifest:
                profile = f"lexar-{profile}"
            generation = f"bros-fixed-{pending['sequence']}-{manifest_hash[:16]}-{profile}"
            destination = repos / generation
            frozen = make_generation(inputs, manifest, lock, Path(staging) / generation, destination)
            bros_database = frozen.parent / f"{generation}-bros.db"
            inspect_payload(payload, manifest["qoopa"], bros_database)
            routes = app_routes
            if protect is not None and manifest.get("root_hooks") and routes is None:
                routes = signed_app_routes(work, pending["commit"])
            guard = routes["legacy_guard"](root) if routes and app_routes is None else nullcontext()
            with guard, Transaction(root, database, state / "alpm.log") as transaction:
                old = (config.read_bytes() if successor is not None else
                       original_policy(config, pending["pacman_conf_sha256"], work))
                before = inventory(transaction.installed())
                wanted = inventory(previous["after"]) if successor is not None else expected(lock, pending["selected"])
                repository_rows = closure(lock, manifest)
                signed = {name: (item["version"], item["arch"]) for name, item in repository_rows.items()}
                houses = {entry["package"]["name"]: stock for stock, entry in house_rows(manifest).items()
                          if entry["package"]["name"] in signed}
                halfpipe = houses.get(HALFPIPE) == roles.ROLES["compositor"].stock
                house_pins = {name: repository_rows[name]["sha256"] for name in houses}
                prior_pins = previous.get("house_packages", {}) if successor is not None else {}
                require(prior_pins.keys() <= houses.keys(), "This release drops an active BrOS house package.")
                for name in houses:
                    require(name in prior_pins or name not in before,
                            f"Remove the independently installed {name} before applying this BrOS generation.")
                    require(wanted.get(name) != signed[name] or prior_pins.get(name) == house_pins[name],
                            f"{name} changes its signed bytes without a new package version.")
                    require(name not in ahead_inventory(before, {name: signed[name]}),
                            f"The installed {name} is ahead of its signed BrOS version.")
                after = dict(signed)
                flatpak_skip = ""
                if root == Path("/") and FLATPAK_PACKAGES <= signed.keys():
                    flatpak_skip = flatpak_boot_skip(root)
                    if flatpak_skip:
                        for name in FLATPAK_PACKAGES:
                            if name in before:
                                after[name] = before[name]
                            else:
                                del after[name]
                allow_ahead = manifest.get("root_hooks") is True
                replacements = compatible_replacements(transaction, {name: value for name, value in after.items()
                                                                       if name not in houses}) if allow_ahead else {}
                profile_locked = {name: value for name, value in wanted.items() if name in signed}
                profile_replacements = compatible_replacements(transaction, profile_locked) if allow_ahead else {}
                # Prior active inventory (or the factory lock on first use) is
                # the authority for stock membership. An absent stock package
                # already meets the target. Later reinstalls are carried extras.
                differences = profile_differences(wanted, before, replacements=profile_replacements,
                                                  retired=retired, allow_ahead=allow_ahead)
                repairs = set()
                carried = {}
                if manifest.get("root_hooks"):
                    extras = {name: before[name] for name in before.keys() - wanted.keys()}
                    inherited = previous.get("carried_packages", ()) if successor is not None else ()
                    carried = {name: before[name] for name in inherited if name in before}
                    carried.update(extras)
                    differences = [item for item in differences if item[0] not in extras and item[0] not in inherited]
                    for name in replacements:
                        del after[name]
                    carried = {name: value for name, value in carried.items() if name not in after}
                    # A name in the signed retirement list is only a candidate.
                    # Keep additions, reinstalls, manual upgrades and dependencies
                    # in the journal so no subsequent update will reclaim them.
                    candidates = retired & before.keys() - carried.keys()
                    stock = expected(lock, pending["selected"])
                    eligible = {name for name in candidates if before[name] == stock[name]}
                    dkms = HEADERS in retired and needs_headers(root, before)
                    if dkms:
                        eligible -= HEADER_TOOLS
                    if "cachyos-wallpapers" in eligible and stock_wallpaper_used(root):
                        eligible.remove("cachyos-wallpapers")
                    if "scx-scheds" in eligible and scheduler_in_use(root):
                        eligible -= {"scx-manager", "scx-scheds", "scx-tools"}
                    if candidates:
                        remove = transaction.removable_stock(eligible, FACTORY_STAMPS, stock)
                        carried.update({name: before[name] for name in candidates - remove})
                    after.update(carried)
                    compositor_stock = roles.ROLES["compositor"].stock
                    compositor = before.get(compositor_stock)
                    if (successor is not None and compositor and compositor_stock in signed
                            and compositor[1] == signed[compositor_stock][1] and compositor != wanted.get(compositor_stock)):
                        differences = [item for item in differences if item[0] != compositor_stock]
                        if compositor != signed[compositor_stock]:
                            repairs.add(compositor_stock)
                if differences:
                    raise ValueError(mismatch_report(state, differences))
                retiring = retired & (before.keys() - after.keys())
                missing_tools = set()
                if HEADERS in retired and dkms and HEADER_TOOLS - before.keys():
                    require(before.get("linux-cachyos") == stock["linux-cachyos"],
                            "BrOS needs matching headers for this custom kernel.")
                    missing_tools = HEADER_TOOLS - before.keys()
                    require(missing_tools <= retired, "Incomplete signed header toolchain.")
                    for name in missing_tools:
                        carried[name] = after[name] = stock[name]
                ahead = ahead_inventory(before, after) if manifest.get("root_hooks") else {}
                if halfpipe:
                    # Exact ABI dependencies cannot follow the ordinary ahead policy.
                    repairs.update(ahead.keys() & set(HALFPIPE_LIBRARIES))
                after.update(ahead)
                check_libraries = root == Path("/") and bool(ahead or repairs or replacements.keys() & DESKTOP_PROVIDERS)
                if check_libraries:
                    issues = desktop_library_issues(root)
                    incompatible_replacements = issues.keys() & replacements.keys()
                    repairs.update(incompatible_replacements)
                    for name in incompatible_replacements:
                        del replacements[name]
                        after[name] = signed[name]
                    pending_providers = {name for name in signed if signed[name] != before.get(name)}
                    missing = issues.keys() - pending_providers
                    require(not missing,
                            "BrOS could not find compatible libraries for " + ", ".join(sorted(missing)) + ".")
                    repairs.update(issues.keys() & ahead.keys())
                font_names = {row[0] for row in FONT_PACKAGES.values()}
                eligible_extras = carried.keys() - retired - set(replacements.values()) - font_names
                if repairs:
                    # A repair preview uses the frozen DB alone. On-demand
                    # tool archives are added to the full libalpm plan below.
                    for name in missing_tools:
                        del after[name]
                    resolve_compatibility(work, database, frozen.parent, before, after, signed,
                                          repairs, eligible_extras, repository_rows, retirements=retiring, halfpipe=halfpipe)
                    after.update({name: stock[name] for name in missing_tools})
                    replacements = {name: provider for name, provider in replacements.items() if name not in after}
                ahead_rows = [{"name": name, "installed_version": value[0], "locked_version": signed[name][0]}
                              for name, value in ahead.items() if after[name] == value]
                fonts = []
                for stock_name in sorted(retiring & FONT_PACKAGES.keys()):
                    name = FONT_PACKAGES[stock_name][0]
                    if name in before:
                        # An independently installed provider owns these paths.
                        archive = None
                    else:
                        try:
                            archive = font_archive(root, work, stock_name)
                        except (OSError, ValueError):
                            archive = None
                    if archive is None:
                        # Leave locally changed font packages intact.
                        retiring.remove(stock_name)
                        carried[stock_name] = after[stock_name] = before[stock_name]
                        continue
                    fonts.append(archive)
                    after[name] = (archive[1]["version"], "any")
                    carried[name] = after[name]
                header_change = HEADERS in retiring or HEADERS in missing_tools
                changes, expected_removals = generation_delta(before, after, repairs=repairs,
                                                               header_change=header_change, halfpipe=halfpipe)
                archives = repository_rows | {
                    name: lock["packages"][lock["groups"]["base"][name]] for name in missing_tools}
                requested = [name for name in changes if name in archives]
                payloads = package_archives(work, work, pending, archives, requested, payload,
                                            repairs=repairs | missing_tools, house_packages=houses,
                                            bros_database=bros_database, included=included) + fonts
                deferred = set(previous.get("set_aside_packages", ())) if successor is not None else set()
                catalog = restore_catalog(manifest, repository_rows)
                requests = sorted((deferred | carried.keys()) & catalog.keys())
                available = package_archives(work, work, pending, catalog, requests, payload)
                plan, payloads, restored = prepare_packages(transaction, work, database, payloads, expected_removals,
                                                            eligible_extras, before, available, retirements=retiring)
                additions, removals = plan
                after.update(restored)
                carried.update(restored)
                aside = set(removals) - set(expected_removals)
                require(inventory(additions) == changes | restored and set(expected_removals) <= set(removals)
                        and aside <= eligible_extras,
                        "BrOS could not prepare the signed package plan. Nothing was changed.")
                if aside:
                    for name in aside:
                        del after[name]
                        del carried[name]
                require(generation_delta(before, after, repairs=repairs, header_change=header_change, halfpipe=halfpipe)
                        == (changes | restored, sorted(removals)),
                        "BrOS could not reproduce the complete package transaction.")
                concrete = [{key: item[key] for key in ("name", "version", "arch", "sha256")}
                            for _, item in payloads]
                preview_frozen_upgrade(work, database, frozen.parent, payloads, removals, after, repository_rows,
                                       replacements=replacements, retirements=retiring)
                require(all(not (sync / db.name).exists() for db in frozen.parent.glob("*.db")),
                        "Fixed generation database paths are occupied.")
                files = {path.name: digest(path) for path in frozen.parent.iterdir()}
                existing = destination.exists()
                if existing:
                    require({path.name: digest(owned(path, file=True)) for path in owned(destination).iterdir()} == files,
                            "An existing BrOS package generation differs from the signed release.")
                data = {"phase": "prepared", "authorization": pending, "generation": generation,
                        "manifest_sha256": manifest_hash, "desktop_projection": desktop_projection(work, pending["commit"]),
                        "files": files, "before": rows(before),
                        "after": rows(after), "additions": concrete, "removals": removals}
                if house_pins:
                    data["house_packages"] = house_pins
                if retired:
                    data["retirements"] = sorted(retired)
                    data["retirement_absent"] = sorted(retired - after.keys())
                if included:
                    data["included_groups"] = manifest["included_groups"]
                pacsave_plan = transaction.retirement_pacsaves
                if pacsave_plan:
                    from fixed_release_recovery import shell_evidence
                    sources = shell_evidence(root, {source for source in pacsave_plan.values() if source})
                    data["post_retirement_pacsaves"] = {
                        name: sources[source] if source else None for name, source in sorted(pacsave_plan.items())
                    }
                if flatpak_skip:
                    data["flatpak_skipped"] = True
                if replacements:
                    data["compatible_replacements"] = replacements
                if carried:
                    data["carried_packages"] = sorted(carried)
                if ahead_rows:
                    data["ahead_packages"] = ahead_rows
                if repairs:
                    data["compatibility_repairs"] = sorted(repairs)
                deferred = (deferred | aside) - after.keys() - retired
                if deferred:
                    data["set_aside_packages"] = sorted(deferred)
                steam_wrapper = None
                steam_here = bool(included) or ("steam" in pending["selected"] and "steam" in after)
                if routes:
                    paths = list(routes["PATHS"])
                    if protect is not None and steam_here and "steam_routes" in routes:
                        paths.extend(routes["steam_routes"](root))
                    elif protect is not None and routes.get("stock_steam_wrapper"):
                        steam_wrapper = routes["stock_steam_wrapper"](root)
                        if steam_wrapper:
                            paths.append(steam_wrapper)
                    data["app_route_paths"] = sorted(str(path).lstrip("/") for path in paths)
                signer = nvidia_signer(root, work, pending["commit"]) if HEADERS in retiring else {}
                if signer:
                    data["nvidia_paths"] = sorted(signer)
                recovery_state = state
                if successor is not None:
                    recovery_state = checkpoint_dir(state, pending, create=True)
                    data["previous"] = previous
                    record(recovery_state / "recovery-plan.json", successor["plan"])
                if protect is not None:
                    if root == Path("/") and manifest.get("root_hooks"):
                        data["root_hooks"] = True
                    protect(root, recovery_state, data, transaction.outgoing_paths, transaction.incoming_paths)
                atomic(recovery_state / "pacman.conf.before", old)
                record(journal, data)
                if routes:
                    canceled = routes["quiesce"](root)
                    if canceled:
                        data["cancelled_app_installs"] = sorted(canceled)
                        record(journal, data)
                        print("Canceled queued installs for " + ", ".join(sorted(canceled)) + ".", flush=True)
                    require(inventory(transaction.installed_from_disk()) == before,
                            "A previous application install changed the package inventory. Retry the BrOS update.")
                if flatpak_skip:
                    print(flatpak_skip, flush=True)
                if ahead_rows:
                    print(f"Keeping {len(ahead_rows)} packages that are newer than this release.", flush=True)
                replaced_shell = ("noctalia" in before and "noctalia" in removals and
                                  compare_versions(before["noctalia"][0], after["bros-qoopa"][0]) > 0)
                repair_count = len(repairs) + int(replaced_shell)
                if repair_count:
                    label = "package" if repair_count == 1 else "packages"
                    print(f"Putting back {repair_count} {label} this release needs at its own version.", flush=True)
                if aside:
                    print("BrOS is setting aside " + ", ".join(sorted(aside))
                          + ". Undo restores them.", flush=True)
                print("Locking in the tested BrOS package set…", flush=True)

                require(all(digest(path) == item["sha256"] and path.stat().st_size == item["size"]
                            for path, item in payloads), "A private package archive changed after preparation.")
                for target, (content, mode) in signer.items():
                    atomic(root / target, content, mode)
                if additions or removals:
                    transaction.apply()
                require(inventory(transaction.installed_from_disk()) == after, "Installed set differs from the solver plan.")
                if pacsave_plan:
                    require(shell_evidence(root, pacsave_plan) == data["post_retirement_pacsaves"],
                            "Saved package configuration differs from the recovery plan.")
                if check_libraries:
                    require_desktop_libraries(root)
                if root == Path("/") and HALFPIPE in changes:
                    check_halfpipe_install(house_rows(manifest)[houses[HALFPIPE]]["fork_commit"])
                if routes:
                    routes["activate"](root, steam_here)
                    if steam_wrapper:
                        routes["migrate_steam_wrapper"](root)
                if restored:
                    print("BrOS restored " + ", ".join(sorted(restored)) + " from the frozen package set.", flush=True)
                flush_packages(root, database)
                data["phase"] = "packages-applied"
                record(journal, data)

                # Publish the generation and seed new-name sync DBs before
                # replacing pacman.conf. Existing names are never reused.
                for path in frozen.parent.iterdir():
                    with path.open("rb") as stream:
                        os.fsync(stream.fileno())
                sync_dir(frozen.parent)
                # Rename across directories requires write permission on the
                # moved directory. All ancestors remain root-controlled.
                if not existing:
                    frozen.parent.chmod(0o755)
                    frozen.parent.rename(destination)
                    destination.chmod(0o555)
                    sync_dir(destination)
                    sync_dir(repos)
                    sync_dir(frozen.parent.parent)
                for db in destination.glob("*.db"):
                    atomic(sync / db.name, db.read_bytes(), 0o644)
                atomic(config, (destination / "pacman.conf").read_bytes(), 0o644)
                verify_generation(destination, files, config, sync)
                if protect is not None:
                    if data.get("root_hooks"):
                        from fixed_release_recovery import boot_evidence, prune_boot_backups, read, verify_root_hook_boot
                        saved = read(recovery_state / "recovery.json")
                        # Import all helpers before exchanging the on-disk runtime.
                        enrollment = saved["loader_enrollment"]
                        signed = install_signed_root(work, pending["commit"], saved["uid"],
                                                     repair_enrollment=enrollment["stale_raw"])
                        from fixed_release_recovery import header_boot_plan
                        boot_plan = header_boot_plan(saved["boot"], data, transaction.outgoing_paths,
                                                     transaction.incoming_paths, root)
                        verify_root_hook_boot(root, boot_plan,
                                              verifier=owned(Path("/usr/bin/sbverify"), file=True),
                                              loader_enrollment=enrollment,
                                              loader_changed=loader_package_changed(concrete))
                        data["post_boot"] = boot_evidence(root)
                        # The package barrier preceded the signed hooks. Their
                        # boot and system changes must also precede the journal.
                        subprocess.run(["/usr/bin/sync", "-f", "--", root / "boot", root / "usr",
                                        root / "etc", root / "var/lib"], env={"PATH": "/usr/bin", "LC_ALL": "C"},
                                       check=True)
                    else:
                        from fixed_release_recovery import header_boot_plan, read
                        checkpoint = read(recovery_state / "recovery.json")
                        plan = header_boot_plan(checkpoint["boot"], data, transaction.outgoing_paths,
                                                transaction.incoming_paths, root)
                        verify_boot(root, recovery_state, plan, loader_changed=loader_package_changed(concrete))
                    data["active_evidence"] = active_evidence(root)
                if data.get("root_hooks"):
                    install_signed_runtime(signed)
                record(state / "highest-generation.json", seen)
                data["phase"] = "active"
                record(journal, data)
                if data.get("root_hooks"):
                    # The committed generation remains usable if reclamation fails.
                    with suppress(OSError, ValueError):
                        prune_boot_backups(state, data)
                return ("Locked in. Your system packages now stay on the set BrOS tested, until the next BrOS release. "
                        "Changed your mind? bro update undo")
