"""Authentication and frozen repository generation for the first fixed release."""
from contextlib import contextmanager
import base64
import hashlib
import json
from itertools import combinations
import os
from pathlib import Path
import re
import stat
import subprocess
import tarfile

from fixed_release_adopter import (expected, GROUPS, identity, load_json, match,
                                   package_differences, ProfileMismatch, SHA, shape)

FORMAT = "bros-fixed-release-transition-v1"
PROFILE_FORMAT = "bros-fixed-release-transition-v2"
REVISION = "9dcf7121cc856a8026316c720321422d7c28119a"
LEXAR = "3227e9d06a7b4f8fae2c03dbe8c7d67fe9898e6a"
PUBLIC_PREDECESSORS = {
    LEXAR: "v2026.11.0",
    "52c9953757dc29e7739fbffc578fc6202b4256d5": "v2026.11.1",
    "1655377480b8262a806521e4ccce2eb66b8e44da": "v2026.11.2",
    "3a063ca69d36edc30536e8ee845bd5f2ff87a14e": "v2026.11.3",
    "9be30ba0dc85bae1c336f71ba1c544ed26e3878d": "v2026.11.4",
}
LEXAR_WELCOME_LOCK = "f545f647e65042391a2ac1a1869d5eac3408b637172765521ac925c86a9ade12"
LEXAR_WELCOME_PIN = "7eb878717da6b9b142415cc6a0749b42ad8ea7c36b5291c5b67aa97f2d0dfb22"
TAG = re.compile(r"v[0-9]+(?:\.[0-9]+){2}")
OID = re.compile(r"[0-9a-f]{40}")
ORIGINS = {"core", "extra", "multilib", "cachyos", "bros"}
ANCHOR = (
    'bros namespaces="git" ssh-ed25519 '
    'AAAAC3NzaC1lZDI1NTE5AAAAIKiTNZiynu5HGwgZc5DM58gZyRaTeANaygXyXs6VJj/R\n'
)
BUNDLE_LIMIT = 256 * 1024**2
QOOPA_LIMIT = 128 * 1024**2
DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_RDONLY


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def directory(path):
    """Pin an absolute directory by descriptor and reject intermediate symlinks."""
    require(path.is_absolute() and ".." not in path.parts, "Use an absolute stage path.")
    fd = os.open("/", DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def copy_input(stage_fd, name, destination, *, limit, sha256=None, size=None):
    require(re.fullmatch(r"[A-Za-z0-9_.:-]+", name) and name not in {".", ".."},
            "Invalid staged filename.")
    fd = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=stage_fd)
    try:
        metadata = os.fstat(fd)
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_size <= limit,
                f"Invalid staged file: {name}")
        with open(f"/proc/self/fd/{fd}", "rb") as source, destination.open("xb") as target:
            remaining = limit
            while chunk := source.read(min(remaining + 1, 1024 * 1024)):
                remaining -= len(chunk)
                require(remaining >= 0, f"Staged file exceeds its authorized size: {name}")
                target.write(chunk)
    finally:
        os.close(fd)
    if sha256 is not None:
        require(destination.stat().st_size == size and digest(destination) == sha256,
                f"Staged file differs from the signed release: {name}")


def git(directory, *args):
    # The only repository read by Git is a fresh private bare repository. No
    # user config, Git environment, hooks, alternate object store or templates.
    result = subprocess.run(
        ["/usr/bin/git", "-c", "gpg.format=ssh", "-c", "gpg.ssh.program=/usr/bin/ssh-keygen",
         "-c", f"gpg.ssh.allowedSignersFile={directory / 'allowed_signers'}",
         "-c", "core.hooksPath=/dev/null", "-c", "protocol.file.allow=always",
         "-c", "fetch.fsckObjects=true", *args], cwd=directory,
        env={"PATH": "/usr/bin", "HOME": str(directory), "GIT_CONFIG_NOSYSTEM": "1",
             "GIT_CONFIG_GLOBAL": "/dev/null", "LC_ALL": "C"},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
    )
    require(result.returncode == 0, f"Git {args[0]} failed ({result.returncode}).")
    return result.stdout


def authenticate_tag(private, stage_fd, pending, anchor=ANCHOR):
    tag = pending["tag"]
    require(match(TAG, tag) and match(OID, pending["commit"]), "Invalid root transition identity.")
    copy_input(stage_fd, "release.bundle", private / "release.bundle", limit=BUNDLE_LIMIT)
    (private / "allowed_signers").write_text(anchor)
    git(private, "init", "--bare", "--template=", ".")
    # The legacy controller imports only a depth-one candidate. Its bundle
    # has the complete signed tree but need not contain the predecessor history.
    (private / "shallow").write_text(pending["commit"] + "\n")
    ref = f"refs/tags/{tag}"
    git(private, "fetch", "--no-tags", "./release.bundle", f"{ref}:{ref}")
    git(private, "verify-tag", ref)
    tag_object = git(private, "cat-file", "tag", ref)
    expected_header = f"object {pending['commit']}\ntype commit\ntag {tag}\n".encode()
    require(tag_object.startswith(expected_header), "Signed tag name or commit differs from root policy.")



def authenticate(private, stage_fd, pending, anchor=ANCHOR):
    authenticate_tag(private, stage_fd, pending, anchor)
    if "factory" in pending:
        old = pending["predecessor"]
        require(old in PUBLIC_PREDECESSORS and pending["factory"] in {REVISION, LEXAR},
                "Invalid factory provenance in root authorization.")
        policy = git(private, "show", f"{pending['commit']}:core/update/fixed-release-predecessors.json")
        require(len(policy) <= 65536, "Signed predecessor policy exceeds 64 KiB.")
        policy = load_json(policy)
        require(policy["format"] == "bros-fixed-release-predecessors-v1"
                and policy["predecessors"].get(old) == PUBLIC_PREDECESSORS[old],
                "Factory provenance does not match a signed public predecessor.")
    manifest_path = "core/update/fixed-release.json"
    metadata = git(private, "ls-tree", pending["commit"], "--", manifest_path)
    require(metadata.startswith(b"100644 blob "), "Signed manifest must be a regular Git file.")
    manifest = git(private, "show", f"{pending['commit']}:{manifest_path}")
    require(len(manifest) <= 65536, "Fixed-release manifest exceeds 64 KiB.")
    return load_json(manifest), hashlib.sha256(manifest).hexdigest()


# The core root hook has an explicit footprint outside its own script.
# Pin those sources and the programs that dispatch privileged operations.
CORE_ROOT_PREFIXES = (b"core/brand/", b"core/pin/", b"core/lib/fixed_release",
                      b"core/libexec/bro-fixed-release")
ROOT_DISPATCH = {
    b"bin/bro", b"core/hooks/install-root", b"core/lib/hooks.sh",
    b"core/lib/root-hooks.sh", b"core/lib/release-path.sh", b"core/lib/update.py",
    b"core/lib/update_packages.py", b"core/lib/update_snapshots.py", b"core/lib/fixed_desktop_outputs.py",
    b"core/libexec/bro-install", b"core/libexec/bro-release", b"core/libexec/bro-uninstall",
    b"core/libexec/bro-update", b"core/update/protocol",
}
TRANSITION_INPUTS = {b"core/update/fixed-release.json", b"core/update/fixed-release-predecessors.json"}


def desktop_projection(private, commit):
    entries = [(entry, entry.split(b"\t", 1)[1])
               for entry in git(private, "ls-tree", "-rz", commit).split(b"\0") if entry]
    # Match root_components(): a top-level component can ship install-root.
    # Pin the whole non-core component, covering its helpers and templates
    # without trying to infer shell source dependencies.
    root_components = {path.split(b"/", 1)[0] for _, path in entries
                       if path.count(b"/") == 2 and path.endswith(b"/hooks/install-root")}
    root_components.discard(b"core")
    protected = hashlib.sha256()
    transition = hashlib.sha256()
    for entry, path in entries:
        if path in TRANSITION_INPUTS or path.startswith(b"core/update/fixed-release-data/"):
            transition.update(entry + b"\0")
        elif (path.split(b"/", 1)[0] in root_components or path in ROOT_DISPATCH
              or path.startswith(CORE_ROOT_PREFIXES)):
            protected.update(entry + b"\0")
    return {"protected": protected.hexdigest(), "transition": transition.hexdigest()}


def check_desktop_candidate(private, stage_fd, candidate, journal, anchor=ANCHOR):
    require(journal["phase"] == "active", "The installed package freeze is not active.")
    baseline = journal["authorization"]
    require(baseline["channel"] == "stable" and match(TAG, baseline["tag"]),
            "The protected freeze has no signed Stable baseline.")
    authenticate_tag(private, stage_fd, candidate, anchor)
    tag, commit = candidate["tag"], candidate["commit"]
    numbers = lambda ref: tuple(int(part) for part in ref[1:].split("."))
    require(numbers(tag) > numbers(baseline["tag"]) or
            (tag, commit) == (baseline["tag"], baseline["commit"]),
            "This release predates or differs from the protected package freeze.")
    entry = git(private, "ls-tree", commit, "--", "VERSION")
    require(entry.startswith(b"100644 blob ") and
            int(git(private, "cat-file", "-s", f"{commit}:VERSION")) <= 4096,
            "The signed release needs a regular VERSION file.")
    version = git(private, "show", f"{commit}:VERSION").split()
    require(version and tag.encode() == b"v" + version[0], "The signed tag and VERSION differ.")
    require(not git(private, "ls-tree", commit, "--", "core/update/system-packages.json"),
            "This release requires a system package update that the installed verifier cannot apply.")
    expected = journal.get("desktop_projection")
    require(expected, "The installed freeze has no protected desktop update baseline.")
    actual = desktop_projection(private, commit)
    require(actual["protected"] == expected["protected"] and
            actual["transition"] in {expected["transition"], hashlib.sha256().hexdigest()},
            "This release changes files that require a new system generation.")

def artifact(row, limit):
    require(match(SHA, row.get("sha256")) and type(row.get("size")) is int
            and 0 < row["size"] <= limit, "Invalid signed artifact size or digest.")


def profiles():
    for count in range(len(GROUPS) + 1):
        yield from combinations(sorted(GROUPS), count)


def profile_name(selected):
    return "+".join(selected) or "base"


def lexar_welcome_profiles():
    return {profile_name(groups) for groups in profiles() if "welcome" in groups}


def verify_lexar_evidence(evidence, lock_sha256):
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()
    require(hashlib.sha256(canonical).hexdigest() == LEXAR_WELCOME_PIN,
            "Lexar Welcome evidence differs from the qualified package supplement.")
    require(evidence["predecessor"] == LEXAR and evidence["lock_sha256"] == lock_sha256 == LEXAR_WELCOME_LOCK,
            "Lexar Welcome evidence does not qualify this predecessor and lock.")


def select_manifest(manifest, selected, factory=None):
    use_lexar = factory == LEXAR and "welcome" in selected
    if not isinstance(manifest, dict) or manifest.get("format") != PROFILE_FORMAT:
        require(not use_lexar, "Lexar Welcome requires a signed profile matrix.")
        return manifest
    optional = {"lexar_welcome"} & manifest.keys()
    shape(manifest, {"format", "sequence", "revision", "lock", "qoopa", "profiles"} | optional,
          "fixed-release profile manifest")
    require(isinstance(selected, list) and all(isinstance(group, str) for group in selected)
            and tuple(selected) in set(profiles()), "Invalid root-authorized factory profile.")
    variants = manifest["profiles"]
    shape(variants, {profile_name(groups) for groups in profiles()}, "factory profile matrix")
    name = profile_name(selected)
    result = {key: manifest[key] for key in ("sequence", "revision", "lock", "qoopa")} | {
        "format": FORMAT, "selected": selected, "databases": variants[name],
    }
    if optional:
        supplement = manifest["lexar_welcome"]
        shape(supplement, {"evidence", "extra_databases"}, "Lexar Welcome supplement")
        evidence = supplement["evidence"]
        verify_lexar_evidence(evidence, manifest["lock"]["sha256"])
        shape(supplement["extra_databases"], lexar_welcome_profiles(), "Lexar Welcome database matrix")
        if use_lexar:
            pin = supplement["extra_databases"][name]
            require(pin["cache"] == [evidence["cache"]], "Lexar Welcome cache differs from reviewed evidence.")
            result["databases"] = variants[name] | {"extra": pin}
            result["lexar_welcome"] = evidence
    require(not use_lexar or optional, "Signed release is missing the Lexar Welcome supplement.")
    return result


def profile_db_path(manifest, origin):
    name = profile_name(manifest["selected"])
    if origin == "extra" and "lexar_welcome" in manifest:
        name = f"lexar-{name}"
    return f"{name}/{origin}.db"


def profile_lock(lock, manifest):
    if "lexar_welcome" not in manifest:
        return lock
    evidence = manifest["lexar_welcome"]
    verify_lexar_evidence(evidence, manifest["lock"]["sha256"])
    group = evidence["group"]
    require(group in manifest["selected"], "Lexar evidence requires the Welcome selection.")
    packages = lock["packages"]
    groups = lock["groups"]
    extra = evidence["packages"]
    require(not extra.keys() & {row["name"] for row in packages.values()}
            and not {row["sha256"] for row in extra.values()} & packages.keys()
            and not extra.keys() & lock["preserve"].keys(),
            "Lexar Welcome packages conflict with the factory lock.")
    return lock | {
        "packages": packages | {row["sha256"]: row for row in extra.values()},
        "groups": groups | {group: groups[group] | {name: row["sha256"] for name, row in extra.items()}},
    }


def match_profile(manifest, lock, factory, actual):
    reports = []
    for groups in profiles():
        selected = list(groups)
        variant = select_manifest(manifest, selected, factory)
        wanted = expected(profile_lock(lock, variant), selected)
        reports.append((package_differences(wanted, actual), variant))
    matches = [variant for differences, variant in reports if not differences]
    if not matches:
        closest = min(reports, key=lambda report: len(report[0]))[0]
        raise ProfileMismatch(closest)
    require(len(matches) == 1, "Installed packages match more than one signed profile.")
    return matches[0]


def read_manifest(manifest, pending, stage_fd, private):
    use_lexar = pending.get("factory") == LEXAR and "welcome" in pending["selected"]
    supplement = {"lexar_welcome"} if use_lexar else set()
    shape(manifest, {"format", "sequence", "revision", "selected", "lock", "qoopa", "databases"} | supplement,
          "fixed-release manifest")
    require(manifest["format"] == FORMAT and type(manifest["sequence"]) is int
            and manifest["sequence"] == pending["sequence"]
            and manifest["revision"] == REVISION and manifest["selected"] == pending["selected"],
            "Signed release does not match the root transition selection.")
    lock_pin = manifest["lock"]
    shape(lock_pin, {"sha256", "size"}, "lock pin")
    artifact(lock_pin, 8 * 1024**2)
    lock_path = private / "lock.json"
    copy_input(stage_fd, "lock.json", lock_path, limit=lock_pin["size"], **lock_pin)
    lock = load_json(lock_path.read_bytes())
    require(lock.get("revision") == REVISION, "Lock is for a different predecessor.")
    lock = profile_lock(lock, manifest)
    require(expected(lock, pending["selected"])["noctalia"] == ("5.6.0-1", "x86_64"),
            "Only the oz5 Noctalia 5.6.0-1 predecessor is authorized.")

    qoopa = manifest["qoopa"]
    shape(qoopa, {"name", "version", "arch", "sha256", "size"}, "Qoopa pin")
    require(identity(qoopa)[0] == "bros-qoopa" and qoopa["arch"] == "x86_64",
            "The Qoopa artifact must target x86_64.")
    artifact(qoopa, QOOPA_LIMIT)
    payload = private / "bros-qoopa.pkg.tar.zst"
    copy_input(stage_fd, payload.name, payload, limit=qoopa["size"],
               sha256=qoopa["sha256"], size=qoopa["size"])
    return lock, payload


def closure(lock, manifest):
    rows = {}
    for group in ["base", *manifest["selected"]]:
        for name, key in lock["groups"][group].items():
            row = lock["packages"][key]
            require(name not in rows or rows[name] == row, f"Conflicting bytes for {name}.")
            if name != "noctalia":
                rows[name] = row
    qoopa = manifest["qoopa"]
    rows["bros-qoopa"] = {
        **qoopa, "origin": "bros",
        "filename": f"bros-qoopa-{qoopa['version']}-x86_64.pkg.tar.zst",
    }
    for row in rows.values():
        require(row["origin"] in ORIGINS and
                (row["origin"] == "bros") == (row["name"] == "bros-qoopa") and
                row["filename"] == f"{row['name']}-{row['version']}-{row['arch']}.pkg.tar.zst",
                "Invalid frozen package filename or origin.")
        artifact(row, 8 * 1024**3)
    return rows


def db_fields(data):
    result = {}
    for block in data.decode().strip().split("\n\n"):
        label, *values = block.splitlines()
        require(re.fullmatch(r"%[A-Z0-9]+%", label) and label not in result and values,
                "Invalid sync DB field.")
        result[label] = values
    return result


def verify_database(path, origin, rows):
    remaining = {name for name, row in rows.items() if row["origin"] == origin}
    directories = set()
    records = set()
    with tarfile.open(path) as archive:
        for entry in archive:
            name = entry.name.removeprefix("./").rstrip("/")
            if entry.isdir():
                require(re.fullmatch(r"[A-Za-z0-9@_+.:-]+", name) and name not in directories,
                        "Invalid sync DB directory.")
                directories.add(name)
                continue
            require(entry.isfile() and re.fullmatch(r"[A-Za-z0-9@_+.:-]+/desc", name)
                    and 0 < entry.size <= 65536, "Invalid sync DB member.")
            records.add(name.removesuffix("/desc"))
            fields = db_fields(archive.extractfile(entry).read())
            package, = fields["%NAME%"]
            require(package in remaining, f"Unexpected {origin} package: {package}")
            remaining.remove(package)
            row = rows[package]
            require(name == f"{package}-{row['version']}/desc", "Sync DB package directory differs.")
            for field, key in (("NAME", "name"), ("VERSION", "version"), ("ARCH", "arch"),
                               ("FILENAME", "filename"), ("CSIZE", "size"), ("SHA256SUM", "sha256")):
                require(fields[f"%{field}%"] == [str(row[key])],
                        f"Sync DB {field} differs for {package}.")
            if origin != "bros":
                signature = row["signature"]
                raw = base64.b64decode(signature["base64"], validate=True)
                require(raw and hashlib.sha256(raw).hexdigest() == signature["sha256"]
                        and fields["%PGPSIG%"] == [signature["base64"]],
                        f"Sync DB signature differs for {package}.")
            else:
                require("%PGPSIG%" not in fields, "Unexpected BrOS package signature.")
    require(directories <= records, "Unexpected sync DB directory.")
    require(not remaining, f"Missing {origin} packages: {', '.join(sorted(remaining))}")


def make_generation(stage_fd, manifest, lock, target, server_root):
    """Stage only signed, exact-profile DBs under generation-specific repository names."""
    rows = closure(lock, manifest)
    databases = manifest["databases"]
    shape(databases, {row["origin"] for row in rows.values()}, "frozen database set")
    require(set(os.listdir(stage_fd)) == {"release.bundle", "lock.json", "bros-qoopa.pkg.tar.zst",
                                         *(f"{origin}.db" for origin in databases)},
            "Stage must contain only the authenticated transition inputs.")
    target.mkdir(mode=0o700)
    options = ["[options]", "Architecture = x86_64", "HoldPkg = pacman glibc",
               "CheckSpace", "SigLevel = Required DatabaseOptional TrustedOnly",
               "LocalFileSigLevel = Required TrustedOnly", "RemoteFileSigLevel = Required TrustedOnly"]
    repos = []
    for origin, pin in sorted(databases.items()):
        shape(pin, {"sha256", "size", "cache"}, "frozen DB pin")
        artifact(pin, 16 * 1024**2)
        cache = pin["cache"]
        require(isinstance(cache, list) and len(cache) <= 2 and all(isinstance(url, str)
                for url in cache) and len(cache) == len(set(cache)), "Invalid cache list.")
        for url in cache:
            if origin == "cachyos":
                allowed = url in {"https://archive.cachyos.org/archive/cachyos",
                                  "https://build.cachyos.org/repo/x86_64/cachyos"}
            else:
                allowed = origin != "bros" and re.fullmatch(
                    rf"https://archive\.archlinux\.org/repos/[0-9]{{4}}/[0-9]{{2}}/[0-9]{{2}}/{origin}/os/x86_64", url)
            require(allowed, "Frozen configuration contains an unapproved cache server.")
        repo = f"{target.name}-{origin}"
        path = target / f"{repo}.db"
        copy_input(stage_fd, f"{origin}.db", path, limit=pin["size"],
                   sha256=pin["sha256"], size=pin["size"])
        verify_database(path, origin, rows)
        path.chmod(0o444)
        repos.extend(["", f"[{repo}]", f"Server = {server_root.as_uri()}",
                      *(f"CacheServer = {url}" for url in cache)])
    dates = {url.split("/repos/")[1][:10] for origin, pin in databases.items()
             if origin in {"core", "extra", "multilib"} for url in pin["cache"]}
    require(len(dates) <= 1, "Arch cache dates must match across the frozen repositories.")
    config = target / "pacman.conf"
    config.write_text("\n".join([*options, *repos, ""]))
    config.chmod(0o444)
    target.chmod(0o555)
    return config


RESOLVER_FIELDS = {"depend": "DEPENDS", "optdepend": "OPTDEPENDS", "provides": "PROVIDES",
                   "conflict": "CONFLICTS", "replaces": "REPLACES", "group": "GROUPS"}


def payload_metadata(payload):
    """Read .PKGINFO and check archive member types."""
    process = subprocess.Popen(["/usr/bin/zstd", "-dcq", "--", str(payload)],
                               stdout=subprocess.PIPE, env={"PATH": "/usr/bin", "LC_ALL": "C"})
    fields = None
    names = set()
    try:
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            for member in archive:
                name = member.name.removeprefix("./").rstrip("/")
                require(name not in names and name and
                        all(part not in {"", ".", ".."} for part in name.split("/"))
                        and (member.isdir() or member.isfile())
                        and not (member.mode & 0o7022) and not member.sparse
                        and member.pax_headers.keys() <= {"path", "size", "mtime", "atime", "ctime"},
                        f"Unsafe member in Qoopa archive: {name}")
                names.add(name)
                if name == ".PKGINFO":
                    require(member.isfile() and 0 < member.size <= 65536, "Invalid .PKGINFO.")
                    fields = {}
                    for line in archive.extractfile(member).read().decode().splitlines():
                        if line and not line.startswith("#"):
                            key, value = line.split(" = ", 1)
                            fields.setdefault(key, []).append(value)
                elif name.startswith("."):
                    require(name in {".BUILDINFO", ".MTREE"} and member.isfile(),
                            f"Unsupported Qoopa package metadata: {name}")
        # Drain the decoder so truncation and invalid compressed trailers fail.
        while process.stdout.read(1024 * 1024):
            pass
        require(process.wait() == 0 and fields is not None, "Cannot read Qoopa archive metadata.")
    finally:
        if process.poll() is None:
            process.kill()
        process.stdout.close()
        process.wait()
    return fields


def inspect_payload(payload, qoopa, database):
    """Check archive identity and cross-check BrOS resolver metadata against .PKGINFO."""
    fields = payload_metadata(payload)
    for field, key in (("pkgname", "name"), ("pkgver", "version"), ("arch", "arch")):
        require(fields.get(field) == [qoopa[key]], f"Qoopa package identity differs in {field}.")
    require(fields.get("provides") == [f"noctalia={qoopa['version']}"]
            and fields.get("conflict") == fields.get("replaces") == ["noctalia"],
            "Qoopa must provide the versioned Noctalia shell and conflict with and replace only Noctalia.")
    with tarfile.open(database) as archive:
        record = next(entry for entry in archive if entry.isfile())
        desc = db_fields(archive.extractfile(record).read())
    for key, label in RESOLVER_FIELDS.items():
        require(sorted(fields.get(key, [])) == sorted(desc.get(f"%{label}%", [])),
                f"Qoopa sync DB and archive differ in {key}.")
