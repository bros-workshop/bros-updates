"""BrOS update transport, policy, and recovery. Called by bro-update."""
import argparse
import base64
import binascii
import hashlib
from contextlib import ExitStack, contextmanager, nullcontext, suppress
import errno
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
import unicodedata
from urllib.parse import urlsplit
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_media as media
import update_packages as packages
import update_snapshots as snapshots
from service_readiness import report_after_update
from fixed_desktop_outputs import Checkpoint, staged as staged_outputs
from fixed_release import LEXAR, REVISION


VERSION = re.compile(r"v(20[0-9]{2})\.(1[0-2]|[1-9])\.(0|[1-9][0-9]{0,5})")
OID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
RELEASE_ID = re.compile(r"[0-9a-f]{12,64}")
HOME = Path.home()
ROOT = Path(os.environ.get("HYPRBRO_ROOT", Path(__file__).resolve().parents[2])).resolve()
REPO = Path(os.environ.get("HYPRBRO_REPO", ROOT))
EDGE_REPO = Path(os.environ.get("HYPRBRO_EDGE_REPO", os.environ.get("HYPRBRO_REPO", HOME / ".local/src/hyprbro")))
PUBLIC_STABLE = "https://github.com/bros-workshop/bros-updates.git"
CONFIG = Path(os.environ.get("HYPRBRO_CONFIG", HOME / ".config/hyprbro")) / "updates"
STATE = Path(os.environ.get("HYPRBRO_STATE", HOME / ".local/state/hyprbro")) / "updates"
RELEASE = Path(os.environ.get("HYPRBRO_LIB", HOME / ".local/lib/hyprbro")) / "release"
TRUST = CONFIG / "allowed_signers"
SHIPPED_TRUST = ROOT / "core/update/allowed_signers"
RECORD = STATE / "releases.json"
LEGACY_COMPONENTS = STATE / "legacy-components.json"
STATUS = STATE / "status.json"
PROTOCOL = "core/update/protocol"
NOTES_DIR = "core/whats-new/releases"
MAX_NOTE_BYTES = 32 * 1024
REF = "refs/hyprbro/candidate"
WORKBENCH_TIMER = "hyprbro-workbench.timer"
GIT_RULES = ("-c", "core.hooksPath=/dev/null", "-c", "protocol.allow=never",
             "-c", "protocol.https.allow=always", "-c", "http.followRedirects=false")
INSTALL_ENV = {"HYPRBRO_INSTALL_LOCKED": "1", "HYPRBRO_UPDATE_SUDO": "1",
               "HYPRBRO_STAGED_UPDATE": "1", "HYPRBRO_BATCH": "1"}


class UpdateError(Exception):
    pass


class NoStableReleases(UpdateError):
    """A successful remote listing found no published version tags."""


class SystemRecoveryRequired(UpdateError):
    """The system helper retained an unfinished recovery journal."""


def run(*args, capture=True, check=True, extra=None, timeout=None, errors="replace", stdin=None):
    env = {key: value for key, value in (os.environ | (extra or {})).items() if value is not None}
    return subprocess.run(args, text=True, encoding="utf-8", errors=errors, check=check,
                          capture_output=capture, timeout=timeout, stdin=stdin, env=env)


def git(*args, capture=True, check=True):
    return run("git", "-C", REPO, *GIT_RULES, *args, capture=capture, check=check,
               extra={"GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1"})


def remote_git(*args, sandbox, local=False, timeout=60, errors="replace", stdin=None):
    rules = ("-c", "protocol.file.allow=always") if local else ()
    env = dict.fromkeys(("GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_DIR", "GIT_COMMON_DIR",
                         "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                         "GIT_SHALLOW_FILE", "GIT_SSL_NO_VERIFY"))
    # Git disables TLS certificate checks when GIT_SSL_NO_VERIFY is set to any value.
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "/bin/false", "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1"})
    return run("git", "-C", sandbox, *GIT_RULES, *rules, "-c", "http.sslVerify=true",
               "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=30", *args, timeout=timeout,
               extra=env, errors=errors, stdin=stdin)


def transfer(*args, sandbox, local, downloading=False):
    phase = "Downloading the release" if downloading else "Checking the release list"
    try:
        # Git bounds stalled HTTPS transfers. Let a progressing pack finish.
        return remote_git(*args, sandbox=sandbox, local=local, timeout=None if downloading else 60)
    except subprocess.TimeoutExpired as exc:
        raise UpdateError(f"{phase} took too long. Check your connection and retry.") from exc
    except subprocess.CalledProcessError as exc:
        # Report the failing phase and a useful diagnosis without printing host-supplied text.
        error = (exc.stderr or "").lower()
        if "could not resolve" in error:
            reason = "Your connection could not look up the update host or proxy (DNS)."
        elif "operation too slow" in error or "timeout" in error or "timed out" in error:
            reason = "The connection stopped making progress."
        elif "certificate" in error or "ssl" in error or "tls" in error:
            reason = "The secure connection failed. Check the system clock and sign in to Wi-Fi if required."
        elif ("repository not found" in error or "authentication" in error or "could not read username" in error
              or re.search(r"error: (401|403|404)\b", error)):
            reason = "The host did not make this repository available publicly. Check the update source."
        else:
            reason = "Check your connection and the public update source, then retry."
        raise UpdateError(f"{phase} failed. {reason}") from exc


def read(path, default):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def save(path, value):
    write(path, json.dumps(value, ensure_ascii=True) + "\n")


@contextmanager
def lock(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise UpdateError("Another BrOS operation is running. Try again when it finishes.") from exc
        yield
    finally:
        os.close(fd)


def defaults():
    return {"source": "", "channel": "stable", "auto": False} | read(CONFIG / "config.json", {})


def local_source(source):
    # Local bare repositories are only for deliberately isolated test runs.
    return os.environ.get("HYPRBRO_NO_LIVE") == "1" and source.startswith("/")


def validate_source(source):
    if local_source(source):
        if Path(source).is_dir():
            return
        raise UpdateError("The local update host does not exist.")
    try:
        url = urlsplit(source)
        if (url.scheme == "https" and url.hostname and url.path not in ("", "/")
                and url.username is None and url.password is None and not url.query and not url.fragment
                and not re.search(r"[\s\\\x00-\x1f\x7f]", source)):
            return
    except ValueError:
        pass
    raise UpdateError("Use the public Git clone URL over HTTPS, without a login, query, or token.")


def seed_trust():
    # A locally installed baseline may enroll its shipped key. A subsequent update
    # (especially edge) cannot supply a replacement if the local anchor goes missing.
    if not TRUST.exists() and not read(RECORD, {}) and SHIPPED_TRUST.is_file():
        write(TRUST, SHIPPED_TRUST.read_text())


def trust(pubkey):
    key = Path(pubkey).read_text().split()
    if len(key) < 2 or key[0] != "ssh-ed25519" or not re.fullmatch(r"[A-Za-z0-9+/=]+", key[1]):
        raise UpdateError("Use the release signer's SSH Ed25519 public key (.pub).")
    run("ssh-keygen", "-l", "-f", pubkey)
    entry = f'bros namespaces="git" {key[0]} {key[1]}\n'
    if TRUST.exists() and TRUST.read_text() != entry:
        raise UpdateError("A different key is already trusted. Follow the manual key-rotation instructions.")
    write(TRUST, entry)
    print("Trusted release signing key installed.")


def release_version(ref):
    result = VERSION.fullmatch(ref)
    return tuple(map(int, result.groups())) if result else ()


def safe_text(value):
    return "\n".join("".join(ch for ch in line if not unicodedata.category(ch).startswith("C"))
                     for line in value.splitlines()[:100])[:8192].strip()


def historical_notes(reader, commit, offered):
    # The verified tree carries skipped releases even in a depth-one fetch.
    try:
        entries = reader("ls-tree", "-lz", f"{commit}:{NOTES_DIR}").stdout
    except subprocess.SubprocessError:
        return {}
    notes = {}
    upper = release_version(offered)
    for entry in entries.split("\0"):
        metadata, _, name = entry.partition("\t")
        if not name.endswith(".txt"):
            continue
        parts = name[:-4].split(".")
        if len(parts) != 3:
            continue
        year, month, patch = parts
        tag = f"v{year}.{month.removeprefix('0')}.{patch}"
        version = release_version(tag)
        mode, kind, oid, size = metadata.split()
        if (not version or version >= upper or mode not in ("100644", "100755")
                or kind != "blob" or not size.isdecimal() or int(size) > MAX_NOTE_BYTES):
            continue
        with suppress(subprocess.SubprocessError, UnicodeDecodeError):
            if note := safe_text(reader("cat-file", "blob", oid, errors="strict").stdout):
                notes[tag] = note
    return notes


def print_release_notes(notes, installed, offered):
    lower, upper = release_version(installed), release_version(offered)
    # Without an installed version, only the offered release is relevant.
    blocks = [notes[tag] for tag in sorted(notes, key=release_version)
              if ((lower and lower < release_version(tag) <= upper) or (not lower and tag == offered))]
    if blocks:
        print("\n" + "\n\n".join(blocks))


def reuse_installed_base(advertised_tag_oid, sandbox):
    # Negotiate only from a signed tag for the active install that this host
    # already advertises. Other local branches and tags stay private.
    if not advertised_tag_oid:
        return None
    current = active_commit()
    if not current:
        return None
    base = git("rev-parse", "--verify", f"{advertised_tag_oid}^{{commit}}", check=False)
    if base.returncode or base.stdout.strip() != current:
        return None
    path = git("rev-parse", "--path-format=absolute", "--git-path", "objects", check=False)
    objects = path.stdout.removesuffix("\n")
    if path.returncode or "\n" in objects or "\r" in objects or not Path(objects).is_absolute():
        return None
    alternate = sandbox / "objects/info/alternates"
    alternate.write_bytes(os.fsencode(objects) + b"\n")
    try:
        remote_git("-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={TRUST}",
                   "verify-tag", advertised_tag_oid, sandbox=sandbox)
    except subprocess.CalledProcessError:
        alternate.unlink()
        return None
    shallow_path = Path(git("rev-parse", "--path-format=absolute", "--git-path", "shallow").stdout.rstrip("\n"))
    if shallow_path.is_file() and current in shallow_path.read_text().splitlines():
        (sandbox / "shallow").write_text(current + "\n")
    return current


def package_manifest(reader, commit):
    entry = reader("ls-tree", commit, "--", packages.MANIFEST).stdout
    if not entry:
        return None
    if not entry.startswith("100644 blob "):
        raise UpdateError("The release's system package manifest must be a regular Git file.")
    blob = f"{commit}:{packages.MANIFEST}"
    if int(reader("cat-file", "-s", blob).stdout) > packages.MAX_MANIFEST:
        raise UpdateError("The system package manifest is too large.")
    return packages.parse(reader("show", blob).stdout)


def require_trust():
    seed_trust()
    if not TRUST.is_file():
        raise UpdateError("No BrOS release signing key is trusted. Get the public key directly from the release maintainer.")


def verify_candidate(fetched, oid, tag):
    if fetched("rev-parse", "--verify", REF).stdout.strip() != oid:
        raise UpdateError("The update ref changed during the check. Try again.")
    if (fetched("cat-file", "-t", REF).stdout.strip() != "tag"
            or int(fetched("cat-file", "-s", REF).stdout) > 128 * 1024):
        raise UpdateError(f"{tag} is not a bounded annotated release tag.")
    obj = fetched("cat-file", "tag", REF).stdout
    headers = obj.split("\n\n", 1)[0].splitlines()
    if f"tag {tag}" not in headers or "type commit" not in headers:
        raise UpdateError(f"{tag} is not an annotated release tag for that version.")
    try:
        fetched("-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={TRUST}",
                "verify-tag", REF)
    except subprocess.CalledProcessError as exc:
        raise UpdateError(f"{tag} has no valid signature from the trusted BrOS signing key. Nothing was installed.") from exc
    try:
        blob = f"{REF}^{{commit}}:VERSION"
        if int(fetched("cat-file", "-s", blob).stdout) > 4096:
            raise UpdateError(f"{tag} has an oversized VERSION file.")
        version = fetched("show", blob).stdout.split()
    except subprocess.CalledProcessError as exc:
        raise UpdateError(f"{tag} has no VERSION file in its signed tree.") from exc
    if not version or tag != f"v{version[0]}":
        raise UpdateError(f"{tag} does not match the signed tree's VERSION file.")
    contents = fetched("for-each-ref", "--format=%(contents)%00%(contents:signature)", REF).stdout
    message, _, signature = contents.removesuffix("\n").rpartition("\0")
    note = safe_text(message.removesuffix(signature))
    commit = fetched("rev-parse", "--verify", f"{REF}^{{commit}}").stdout.strip()
    manifest = package_manifest(fetched, commit)
    notes = historical_notes(fetched, commit, tag)
    if note:
        notes[tag] = note
    return {"tag": tag, "commit": commit, "notes": note, "release_notes": notes,
            "summary": note.split("\n", 1)[0][:180], "unsigned_edge": False,
            "packages": manifest, "tag_object": oid}


def import_candidate(candidate, sandbox):
    commit = candidate["commit"]
    if commit != active_commit():
        # Import only the selected ref, after verification. Repository refs and tags cannot influence selection.
        git("-c", "protocol.file.allow=always", "fetch", "--quiet", "--update-shallow",
            "--no-tags", "--no-write-fetch-head", "--", sandbox, f"+{REF}:{REF}")
        if git("rev-parse", "--verify", f"{REF}^{{commit}}").stdout.strip() != commit:
            raise UpdateError("Git did not import the verified update commit.")


def available(config, target=None, import_commit=False):
    source = config["source"]
    if not source:
        raise UpdateError("No update source is configured. Ask the release maintainer for the public Git URL.")
    if not local_source(source):
        validate_source(source)
    require_trust()
    local = local_source(source)
    STATE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fetch-", dir=STATE) as tmp:
        sandbox = Path(tmp)
        remote_git("init", "--bare", "-q", sandbox=sandbox)
        ref, oid, tag, installed_tag_oid = remote_ref(source, target, sandbox, local)
        cache = read(STATE / "verified.json", {})
        trust_hash = hashlib.sha256(TRUST.read_bytes()).hexdigest()
        identity = [source, ref, oid, trust_hash]
        cached_candidate = cache.get("candidate", {})
        if (not import_commit and cache.get("identity") == identity and "packages" in cached_candidate
                and isinstance(cached_candidate.get("release_notes"), dict)):
            return cached_candidate
        base = reuse_installed_base(installed_tag_oid, sandbox)
        if base and oid == installed_tag_oid:
            # The advertised annotated tag is already in the installed object store.
            remote_git("update-ref", REF, oid, sandbox=sandbox)
        else:
            # Git otherwise advertises all references from alternates even with --negotiation-tip.
            negotiation = (f"--negotiation-tip={base}",) if base else ()
            transfer("-c", "core.alternateRefsCommand=true", "fetch", "--quiet", "--no-tags", "--depth=1",
                     "--no-write-fetch-head", *negotiation, "--", source, f"{ref}:{REF}",
                     sandbox=sandbox, local=local, downloading=True)

        def fetched(*args, **kwargs):
            return remote_git(*args, sandbox=sandbox, **kwargs)

        candidate = verify_candidate(fetched, oid, tag)
        if import_commit:
            import_candidate(candidate, sandbox)
        # An older updater can read this cache after an undo.
        save(STATE / "verified.json", {"identity": identity, "candidate": candidate})
        return candidate


def media_candidate(config, staging):
    installed = release_version(active_version())
    with media.newest_bundles(release_version, installed) as bundles, ExitStack() as selected:
        if not bundles:
            return None, None
        require_trust()
        STATE.mkdir(parents=True, exist_ok=True)
        tag = bundles[0].tag
        print(f"Checking BrOS {tag} on the update drive…", flush=True)
        candidate, good, refusal = None, [], None
        for bundle in bundles:
            with ExitStack() as trial:
                sandbox = Path(trial.enter_context(tempfile.TemporaryDirectory(prefix="media-git-", dir=STATE)))

                def fetched(*args, **kwargs):
                    return remote_git(*args, sandbox=sandbox, **kwargs)

                try:
                    fetched("init", "--bare", "--template=", "--object-format=sha1", "-q")
                    oid = media.import_bundle(bundle, fetched, REF)
                    verified = verify_candidate(fetched, oid, tag)
                except (media.MediaError, UpdateError, ValueError) as exc:
                    refusal = str(exc)
                    continue
                except subprocess.SubprocessError:
                    refusal = "BrOS couldn't verify the signed release on the update drive."
                    continue
                if candidate and oid != candidate["tag_object"]:
                    raise UpdateError(f"Two different signed releases named {tag} are on the update drives.")
                good.append(bundle)
                if candidate is None:
                    candidate, chosen = verified, sandbox
                    selected.callback(trial.pop_all().close)
        if candidate is None:
            raise UpdateError(f"BrOS {tag} on the update drive was refused. {refusal}")
        if release_version(tag) == installed:
            installed_tag = read(RECORD, {}).get("current", {}).get("tag_object")
            if candidate["commit"] != active_commit() or installed_tag not in (None, candidate["tag_object"]):
                raise UpdateError(f"The signed {tag} on the update drive differs from the installed release.")
            return None, None
        archive = None
        if newer(candidate, config):
            try:
                scratch = Path(staging.enter_context(tempfile.TemporaryDirectory(prefix="media-assets-", dir=STATE)))
                archive = media.stage_assets(good, lambda *args: remote_git(*args, sandbox=chosen),
                                             candidate["commit"], scratch)
            except (OSError, subprocess.SubprocessError):
                print("BrOS couldn't prepare the Show Off clips from the drive. The classic reel is available.", flush=True)
        import_candidate(candidate, chosen)
        print(f"Using verified BrOS {tag} from the update drive.", flush=True)
        return candidate, archive


def remote_ref(source, target, sandbox, local):
    tags = {}
    output = transfer("ls-remote", "--tags", "--refs", "--", source, "refs/tags/v*",
                      sandbox=sandbox, local=local).stdout
    for line in output.splitlines():
        oid, ref = line.split("\t", 1)
        tag = ref.removeprefix("refs/tags/")
        if release_version(tag) and OID.fullmatch(oid):
            tags[tag] = oid
    if not tags and not target:
        raise NoStableReleases("No stable BrOS release has been published yet.")
    if target and target not in tags:
        raise UpdateError("The host has no matching BrOS release.")
    tag = target or max(tags, key=release_version)
    return f"refs/tags/{tag}", tags[tag], tag, tags.get(active_version())


def metered():
    try:
        result = run("nmcli", "-t", "-g", "METERED", "general", timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and result.stdout.strip() in ("yes", "guess-yes", "guess yes")


def active_version():
    path = RELEASE / "current/VERSION"
    version = path.read_text().split() if path.is_file() else []
    return f"v{version[0]}" if version else ""


def signer_fingerprint():
    for line in (TRUST.read_text().splitlines() if TRUST.is_file() else ()):
        fields = line.split()
        if len(fields) != 4 or fields[0] != "bros" or fields[2] != "ssh-ed25519":
            continue
        try:
            key = base64.b64decode(fields[3], validate=True)
        except binascii.Error:
            continue
        digest = base64.b64encode(hashlib.sha256(key).digest()).decode().rstrip("=")
        return f"SHA256:{digest}"
    return "No trusted signer"


def newer(candidate, config):
    current = active_commit()
    selected = read(RECORD, {}).get("current", {})
    if candidate["commit"] == current:
        return False
    if config["channel"] == "stable" and selected.get("commit") == current and selected.get("tag"):
        return release_version(candidate["tag"]) > release_version(selected["tag"])
    return selected.get("local_edge") or release_version(candidate["tag"]) >= release_version(active_version())


def pending_packages(candidate):
    manifest = candidate.get("packages")
    return packages.needed(manifest) if manifest else []


def report(config, quiet):
    if not quiet:
        print(f"Checking the {config['channel']} update channel…", flush=True)
    try:
        candidate = available(config)
        latest = newer(candidate, config)
        current = candidate["commit"] == active_commit()
        wanted = pending_packages(candidate) if current or latest else []
        has_update = latest or bool(wanted)
        save(STATUS, {"available": has_update, "checked_at": int(time.time()), "error": None,
                      "tag": candidate["tag"] if has_update else None,
                      "summary": candidate["summary"] if has_update else None,
                      "packages": [f"{entry['name']} {entry['version']}" for entry in wanted]})
    except NoStableReleases as exc:
        save(STATUS, {"available": False, "checked_at": int(time.time()), "error": None,
                      "tag": None, "summary": None, "notice": str(exc)})
        if not quiet:
            print(exc)
        return
    except (UpdateError, packages.PackageError) as exc:
        save(STATUS, {"available": False, "checked_at": int(time.time()), "error": str(exc),
                      "tag": None, "summary": None})
        raise
    if not quiet:
        if has_update:
            print(f"Update available: {candidate['tag'] or candidate['commit'][:12]}")
            if latest:
                print_release_notes(candidate["release_notes"], active_version(), candidate["tag"])
            for entry in wanted:
                print(f"System package: {entry['name']} {entry['version']}")
        else:
            print("You’re up to date on this channel.")


def active_id():
    path = RELEASE / "current"
    if path.is_symlink() and RELEASE_ID.fullmatch(path.readlink().as_posix()):
        return path.readlink().as_posix()
    return ""


def active_commit():
    ident = active_id()
    if ident:
        result = git("rev-parse", "--verify", f"{ident}^{{commit}}", check=False)
        if result.returncode == 0:
            return result.stdout.strip()
    return ""


def local_head():
    result = git("rev-parse", "--verify", "HEAD^{commit}", check=False)
    return result.stdout.strip() if result.returncode == 0 else ""


def edge_candidate():
    head = local_head()
    if not head:
        raise UpdateError(f"No committed BrOS checkout at {REPO}. Set HYPRBRO_REPO to your checkout.")
    dirty = git("-c", "core.fsmonitor=false", "-c", "core.quotePath=false", "status", "--porcelain", "--untracked-files=all",
                "--no-renames", "--", ".", ":(exclude)*/shots/*", ":(exclude)docs/perf/*").stdout
    if dirty:
        raise UpdateError("Commit or put aside these checkout changes before updating:\n" +
                          "\n".join(line[3:] for line in dirty.splitlines()))
    return {"commit": head, "tag": None, "unsigned_edge": True, "local_edge": True}


def distances(base, tip):
    if not base or not tip:
        return None
    if base == tip:
        return 0, 0
    result = git("rev-list", "--left-right", "--count", f"{base}...{tip}", check=False)
    if result.returncode:
        return None
    left, right = map(int, result.stdout.split())
    if left and right and git("rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        if git("merge-base", base, tip, check=False).returncode:
            return None
    return left, right


def commits(count):
    return f"{count} commit{'s' if count != 1 else ''}"


def stable_reference(config, *, refresh_refs):
    source = config["source"] or PUBLIC_STABLE
    path = STATE / "stable-refs.json"
    saved = read(path, {})
    if saved.get("source") != source:
        saved = {}
    verified = read(STATE / "verified.json", {})
    candidate = verified.get("candidate", {})
    if (verified.get("identity") or [None])[0] == source and candidate.get("tag"):
        checked = int((STATE / "verified.json").stat().st_mtime)
        if checked > saved.get("checked_at", 0):
            saved |= {"tag": candidate["tag"], "commit": candidate["commit"], "checked_at": checked, "fresh": False}
    now = int(time.time())
    if refresh_refs and now - saved.get("attempted_at", 0) >= 900:
        try:
            network = run("nmcli", "-t", "-g", "CONNECTIVITY,METERED", "general",
                          timeout=2, check=False, extra={"LC_ALL": "C"})
            fields = re.split(r"[:\n]", network.stdout.strip())
            if network.returncode or len(fields) != 2 or fields[0] != "full" or fields[1] not in (
                    "no", "guess-no", "guess no"):
                return saved, False
            validate_source(source)
            save(path, saved | {"source": source, "attempted_at": now, "fresh": False})
            with tempfile.TemporaryDirectory(prefix="stable-refs-", dir=STATE) as tmp:
                output = remote_git("ls-remote", "--tags", "--", source, "refs/tags/v*",
                                    sandbox=tmp, local=local_source(source), timeout=5).stdout
            tags = {}
            for line in output.splitlines():
                oid, _, ref = line.partition("\trefs/tags/")
                if ref.endswith("^{}") and release_version(ref[:-3]) and OID.fullmatch(oid):
                    tags[ref[:-3]] = oid
            tag = max(tags, key=release_version) if tags else None
            saved = {"source": source, "attempted_at": now, "checked_at": now, "fresh": True,
                     "tag": tag, "commit": tags.get(tag)}
            save(path, saved)
        except (UpdateError, OSError, subprocess.SubprocessError):
            return saved, False
    return saved, saved.get("fresh", False) and now - saved.get("checked_at", 0) < 900


def edge_status(config, *, refresh_refs=False):
    current = active_commit()
    if not current and OID.fullmatch(active_id()):
        current = active_id()
    head = local_head()
    counts = distances(current, head)
    if not head:
        head_line = f"No committed BrOS checkout at {REPO}."
    elif counts == (0, 0):
        head_line = "You're running the latest checkout commit."
    elif counts and not counts[0]:
        head_line = f"{commits(counts[1])} ahead of what you're running: bro update"
    elif counts and not counts[1]:
        head_line = f"The checkout is {commits(counts[0])} behind what you're running."
    elif counts:
        head_line = "The checkout and installed commit have diverged. Run bro update to install the checkout."
    else:
        head_line = "Can't compare the checkout with the installed commit. Run bro update to install the checkout."
    stable, fresh = stable_reference(config, refresh_refs=refresh_refs)
    tag = stable.get("tag")
    counts = distances(stable.get("commit"), current)
    if counts == (0, 0):
        stable_line = f"You're even with Stable {tag}."
    elif counts and not counts[0]:
        stable_line = f"You're {commits(counts[1])} ahead of Stable {tag}."
    elif counts and not counts[1]:
        stable_line = f"You're {commits(counts[0])} behind Stable {tag}."
    elif counts:
        stable_line = f"Your installed history and Stable {tag} have diverged."
    elif tag:
        stable_line = f"Can't compare with Stable {tag} using the Git history on this machine."
    else:
        stable_line = "No Stable release found." if fresh else "Stable comparison unavailable."
    checked = stable.get("checked_at")
    if not fresh:
        when = time.strftime("%Y-%m-%d %H:%M %Z", time.localtime(checked)) if checked else "never"
        stable_line += f" Last Stable check: {when}."
    return {"available": bool(head and head != current), "checked_at": checked, "summary": stable_line,
            "notice": head_line, "commit": current, "head": head}

def checkout(commit, branch=None):
    # A developer may have moved the old branch while the updater was running.
    # Restore the saved commit exactly and leave a moved branch alone.
    tip = git("rev-parse", "--verify", f"refs/heads/{branch}", check=False).stdout.strip() if branch else None
    if tip == commit:
        git("switch", "--no-guess", "--", branch, capture=False)
    else:
        git("switch", "--detach", commit, capture=False)


def shell(tree, program, *args, extra=None, capture=False, no_new_privs=False):
    env = INSTALL_ENV | {"HYPRBRO_ROOT": str(tree), "HYPRBRO_REPO": str(REPO), "HYPRBRO_ONLY": "",
                         "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1"}
    command = (tree / "bin/bro", program, *args)
    if no_new_privs:
        command = ("/usr/bin/setpriv", "--no-new-privs", "--", *command)
        env["HYPRBRO_UPDATE_SUDO"] = None
        env["GIT_ALLOW_PROTOCOL"] = ""
    return run(*command, capture=capture, extra=env | (extra or {}))


def stage(commit, controller_id, *, edge=False):
    return shell(RELEASE / controller_id, "release", "make", "--quiet", capture=True,
                 extra={"HYPRBRO_STAGE_COMMIT": commit},
                 no_new_privs=edge or fixed_runtime_present()).stdout.strip()


def flip(ident, controller_id, *, edge=False):
    shell(RELEASE / controller_id, "release", "make", "--quiet", extra={"HYPRBRO_ACTIVATE_RELEASE": ident},
          no_new_privs=edge or fixed_runtime_present())


def refresh(*, fixed_desktop=False, edge=False):
    tree = RELEASE / "current"
    if (STATE.parent / "reload.pending").exists():
        shell(tree, "hooks", "commit", no_new_privs=fixed_desktop or edge)
    else:
        shell(tree, "hooks", "reload", no_new_privs=fixed_desktop or edge)
    # Retain the staged release hook for legacy package activation. Runtime readiness runs after commit.
    extra = {"HYPRBRO_ACTIVATE_RELEASE": active_id(), "HYPRBRO_UPDATE_COMPONENT_CONTROLLER": "1"}
    if fixed_desktop or edge:
        extra["HYPRBRO_STAGED_UPDATE"] = None
    if (tree / "core/lib/service_readiness.py").is_file() or (
            not (fixed_desktop or edge) and (tree / "core/update/fixed-release.json").is_file()):
        shell(tree, "release", "make", "--quiet", "--restart", extra=extra, no_new_privs=fixed_desktop or edge)


def verify_services(*, restart=False):
    config = Path(os.environ.get("HYPRBRO_CONFIG") or HOME / ".config/hyprbro")
    return report_after_update(RELEASE / "current", STATE.parent, config, restart=restart)


def require_ready_services(*, restart=False):
    if verify_services(restart=restart):
        raise UpdateError("The release is installed. See bro doctor for the desktop service problems above.")


@contextmanager
def sudo_ticket():
    if os.geteuid() == 0:
        raise UpdateError("Run bro update as your normal user.")
    extra = None
    if sys.stdin.isatty():
        command = ("sudo", "-v")
    elif os.environ.get("SUDO_ASKPASS"):
        command = ("sudo", "-A", "-v")
    elif os.environ.get("HYPRBRO_NO_LIVE") != "1" and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        command = ("sudo", "-A", "-v")
        extra = {"SUDO_ASKPASS": str(ROOT / "core/update/askpass")}
    else:
        command = ("sudo", "-n", "-v")
    if run(*command, capture=False, check=False, extra=extra).returncode:
        raise UpdateError("Administrator authorization failed.")
    done = Event()

    def keep_ticket():
        while not done.wait(45):
            if run("sudo", "-n", "-v", check=False).returncode:
                break

    worker = Thread(target=keep_ticket, daemon=True)
    worker.start()
    try:
        yield
    finally:
        done.set()
        worker.join()


def snapshot():
    try:
        number = run(*snapshots.SNAPPER, "create", "--print-number", "--read-only",
                     "--userdata", f"{snapshots.MARKER}={snapshots.PENDING}",
                     "--description", f"BrOS before update ({active_version() or active_id()})").stdout.strip()
    except subprocess.CalledProcessError as exc:
        raise UpdateError("Could not take a Snapper root snapshot. The desktop was left as it was. Check that the root Snapper configuration works.") from exc
    if not re.fullmatch(r"[1-9][0-9]*", number):
        raise UpdateError("Snapper did not return a snapshot number. The desktop was left as it was.")
    print(f"Saved Snapper root snapshot #{number}.", flush=True)
    return number


def check_tree(tree, components, *, check_version=True, check_dependencies=True):
    if not (tree / PROTOCOL).is_file() or (tree / PROTOCOL).read_text().strip() != "1":
        raise UpdateError("This release does not support this updater's install protocol.")
    # Pin's package entry is exact, unlike the plugin loader's broader runtime allowlist.
    if check_version:
        check_hyprland(tree)
    for comp in components:
        path = tree / comp
        if not os.access(path / "hooks/install", os.X_OK):
            raise UpdateError(f"This release cannot reinstall {comp}. Ask the release maintainer for a supported transition.")
        if check_dependencies:
            manifest = read(path / "component.json", {})
            pkgs = manifest.get("pacman", []) + manifest.get("aur", [])
            if pkgs:
                deps = run("pacman", "-T", *pkgs, check=False)
                if deps.returncode:
                    raise UpdateError(f"System prerequisites for {comp} need attention: {safe_text(deps.stdout) or 'Pacman check failed'}.")


def check_hyprland(tree):
    tested = next((line.split()[1] for line in (tree / "core/pin/versions.lock").read_text().splitlines()
                   if line.startswith("hyprland ") and len(line.split()) > 1), None)
    result = run("pacman", "-Q", "hyprland", check=False)
    version = result.stdout.split()
    installed = version[1].split(":")[-1].rsplit("-", 1)[0] if len(version) == 2 else None
    if not tested or installed != tested:
        raise UpdateError(f"This release supports Hyprland {tested or '(unspecified)'}. "
                          f"This machine has {installed or '(unknown)'}. Use a release for this system.")


def ready(*, leaving_edge=False):
    ident, commit = active_id(), active_commit()
    if not commit or (not leaving_edge and local_head() != commit):
        raise UpdateError("The checkout does not match the installed release. Use bro dev for local work, or ask the release maintainer to align them.")
    if git("status", "--porcelain", "--untracked-files=all").stdout:
        raise UpdateError("The checkout has local edits or untracked files. Save your work before updating.")
    return ident, commit


def install(ident, components, *, user_only=False, extra=None):
    shell(RELEASE / ident, "install", "--restart", "--no-root" if user_only else "--force-root", "--no-packages", "--yes",
          "--only", ",".join(components), extra=extra, no_new_privs=user_only and fixed_runtime_present())


def install_edge(ident, components):
    shell(RELEASE / ident, "install", "--adopt", "--restart", "--no-root", "--no-packages", "--yes",
          "--only", ",".join(components), no_new_privs=True)


def install_system_packages(staged, digest, snapshot_number):
    command = ("sudo", "-n", "/usr/bin/python3", "-IB", ROOT / "core/lib/update_packages.py",
               staged, digest, snapshot_number)
    interrupted = False
    with subprocess.Popen(command) as process:
        while True:
            try:
                status = process.wait()
                break
            except KeyboardInterrupt:
                if not interrupted:
                    print("Finishing the system package transaction before recovering BrOS…", flush=True)
                interrupted = True
    if interrupted:
        raise KeyboardInterrupt
    if status:
        raise subprocess.CalledProcessError(status, command)


def manifest_path(component):
    return STATE.parent / "manifest" / f"{component}.tsv"


def manifest_rows(component):
    path = manifest_path(component)
    return [line.split("\t", 2) for line in path.read_text().splitlines()] if path.is_file() else []


def managed_paths(components):
    return sorted({path for component in components for _, _, path in manifest_rows(component)})


def under_home(path):
    return path.is_absolute() and path != HOME and path.parent.resolve().is_relative_to(HOME.resolve())


def save_inactive_fragment(path, digest):
    # A hard link preserves the edit and gives an interrupted retry the same
    # backup to finish. Its name stays outside Hyprland's fragment index.
    base = f"{path.name}.hyprbro-dormant-{digest}"
    for index in range(10000):
        backup = path.with_name(f"{base}-{index}" if index else base)
        try:
            os.link(path, backup, follow_symlinks=False)
        except FileExistsError:
            if not os.path.samestat(path.lstat(), backup.lstat()):
                continue
        path.unlink()
        print(f"Saved your edited fragment at {backup}.")
        return
    raise UpdateError(f"Could not save your edited fragment {path}.")


def user_service_name(path, unit_dir):
    if not re.fullmatch(r"[A-Za-z0-9_.:][A-Za-z0-9_.:-]*(?:@[A-Za-z0-9_.:-]+)?\.service", path.name):
        return None
    if path.parent == unit_dir or (path.parent.parent == unit_dir
                                   and path.parent.suffix in (".wants", ".requires")):
        return path.name
    return None


def user_systemctl(*args):
    # The user manager may already be gone during recovery. A failed stop or
    # reload must not strand rollback, and an absent unit is normal on retry.
    with suppress(OSError, subprocess.TimeoutExpired):
        run("systemctl", "--user", "--no-ask-password", *args, check=False, timeout=5)


def remove_additions(components, keep, *, deactivate=False):
    """Remove files first introduced by the superseded install, using its manifest."""
    keep = set(keep)
    config = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
    fragments = Path(os.environ.get("HYPRBRO_HYPR") or config / "hypr") / "hyprbro"
    manifests = {component: manifest_rows(component) for component in components}
    units = set()
    unit_dir = config / "systemd/user"
    shared_units = set()
    if deactivate:
        shared_units = {unit for name in keep if (unit := user_service_name(Path(name), unit_dir))}
        for rows in manifests.values():
            for _, kind, name in rows:
                path = Path(name)
                # A wants link or service alias can refer to someone else's
                # unit. Only the component's recorded definition owns a stop.
                if (kind == "file" and path.parent == unit_dir and under_home(path)
                        and not path.is_symlink()):
                    unit = user_service_name(path, unit_dir)
                    if unit and unit not in shared_units:
                        units.add(unit)
    live = units and not any(os.environ.get(key) == "1" for key in
                             ("HYPRBRO_NO_LIVE", "HYPRBRO_NO_SYSTEMCTL", "HYPRBRO_DRY_RUN"))
    if live:
        # Keep using the manifest even if an interrupted run removed the
        # files before the manager forgot about the unit.
        user_systemctl("stop", "--", *sorted(units))
    for component, rows in manifests.items():
        remaining = []
        for owner, kind, name in reversed(rows):
            path = Path(name)
            if (name in keep or not under_home(path)
                    or deactivate and user_service_name(path, unit_dir) in shared_units):
                remaining.append((owner, kind, name))
                continue
            if kind in ("file", "fragment", "link"):
                fragment = deactivate and (kind == "fragment" or path.parent == fragments
                                           and re.fullmatch(r"[0-9]+-[A-Za-z0-9_.-]+\.lua", path.name))
                if path.is_symlink():
                    target = os.readlink(path)
                    unchanged = kind == "link" and owner == target
                    current = hashlib.sha256(os.fsencode(target)).hexdigest()
                elif path.is_file():
                    with path.open("rb") as installed:
                        current = hashlib.file_digest(installed, "sha256").hexdigest()
                    unchanged = kind != "link" and owner == current
                else:
                    continue
                if unchanged:
                    path.unlink()
                elif fragment:
                    save_inactive_fragment(path, current)
                else:
                    print(f"Kept your edited file {path}.")
            elif kind == "restore" and os.path.lexists(path):
                original = Path(owner)
                # An adopted Hyprland fragment must also stay inactive.
                if (under_home(original) and not os.path.lexists(original)
                        and not (deactivate and original.parent == fragments)):
                    path.rename(original)
                else:
                    remaining.append((owner, kind, name))
            elif kind == "dir" and not deactivate and path.is_dir() and not path.is_symlink():
                try:
                    path.rmdir()
                except OSError as exc:
                    if exc.errno != errno.ENOTEMPTY:
                        raise
                    remaining.append((owner, kind, name))
        if rows and not deactivate:
            write(manifest_path(component), "".join("\t".join(row) + "\n" for row in reversed(remaining)))
    if live:
        user_systemctl("daemon-reload")


FIXED_VERIFIER = Path("/usr/lib/bros/fixed-release/bro-fixed-release.py")
FIXED_STATE = Path("/var/lib/bros-fixed-release")
FIXED_RECOVERY = Path("/usr/lib/bros/fixed-release/bro-fixed-release-recover.py")


def fixed_runtime_present():
    return os.path.lexists(FIXED_VERIFIER) or os.path.lexists(FIXED_STATE)


def current_tag_object(commit):
    saved = f"refs/hyprbro/fixed-baseline/{commit}"
    for ref in (saved, REF):
        oid = git("rev-parse", "--verify", ref, check=False)
        target = git("rev-parse", "--verify", f"{ref}^{{commit}}", check=False)
        if not oid.returncode and not target.returncode and target.stdout.strip() == commit:
            if ref != saved:
                # Keep the first migration tag before a later fetch changes REF.
                git("update-ref", saved, oid.stdout.strip())
            return oid.stdout.strip()
    return None


def pack_desktop_tag(candidate, target):
    tag, commit, tag_object = (candidate.get(key) for key in ("tag", "commit", "tag_object"))
    sha1 = re.compile(r"[0-9a-f]{40}")
    if not (tag and release_version(tag) and commit and sha1.fullmatch(commit)
            and tag_object and sha1.fullmatch(tag_object)):
        raise UpdateError("This frozen system needs a locally verifiable Stable release tag.")
    listed = git("rev-list", "--objects", "--no-object-names", "--no-walk", commit).stdout
    if len(listed) > 8 * 1024**2 or not all(sha1.fullmatch(oid) for oid in listed.splitlines()):
        raise UpdateError("The Stable release object list exceeds the verifier's limits.")
    # The transport is depth one. Pack the annotated tag, commit and tree
    # without requiring or exporting any other history or refs.
    with tempfile.TemporaryFile() as objects, target.open("xb") as bundle:
        objects.write(f"{tag_object}\n{listed}".encode())
        objects.seek(0)
        bundle.write(f"# v2 git bundle\n{tag_object} refs/tags/{tag}\n\n".encode())
        with subprocess.Popen(["git", "-C", REPO, *GIT_RULES, "pack-objects", "--stdout", "--quiet"],
                              stdin=objects, stdout=subprocess.PIPE,
                              env=os.environ | {"GIT_NO_REPLACE_OBJECTS": "1"}) as pack:
            try:
                remaining = 256 * 1024**2 - bundle.tell()
                while chunk := pack.stdout.read(min(remaining + 1, 1024**2)):
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise UpdateError("The Stable release exceeds the verifier's size limit.")
                    bundle.write(chunk)
                if pack.wait():
                    raise UpdateError("Could not prepare the Stable release for the installed verifier.")
            finally:
                if pack.poll() is None:
                    pack.kill()


def verifier_command(candidate, stage, mode, previous):
    if not FIXED_VERIFIER.is_file():
        raise UpdateError("The installed fixed-release verifier is unavailable.")
    extra = None
    flags = ()
    if not sys.stdin.isatty():
        if os.environ.get("SUDO_ASKPASS"):
            flags = ("-A",)
        elif os.environ.get("HYPRBRO_NO_LIVE") != "1" and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
            flags = ("-A",)
            extra = {"SUDO_ASKPASS": str(ROOT / "core/update/askpass")}
        else:
            flags = ("-n",)
    # The release's desktop scripts must not gain a reusable authorization.
    if run("/usr/bin/sudo", "-k", check=False).returncode:
        raise UpdateError("Could not clear the administrator authorization before a desktop update.")
    command = ("/usr/bin/sudo", "-k", *flags, FIXED_VERIFIER, mode, stage,
               candidate["tag"], candidate["commit"], previous or "-")
    return command, extra


def authorize_fixed_desktop(candidate, previous):
    with tempfile.TemporaryDirectory(prefix="fixed-desktop-", dir=STATE) as stage:
        pack_desktop_tag(candidate, Path(stage) / "release.bundle")
        command, extra = verifier_command(candidate, stage, "--authorize-desktop", previous)
        result = run(*command, extra=extra, check=False)
        if result.returncode:
            raise UpdateError(safe_text(result.stderr) or "The installed verifier refused this release.")
        output = result.stdout.splitlines()
        number = output[-1].strip() if output else ""
        if not re.fullmatch(r"[1-9][0-9]{0,9}", number):
            raise UpdateError("The installed verifier did not return a Snapper root checkpoint.")
        for line in output[:-1]:
            print(safe_text(line), flush=True)
        print(f"Saved Snapper root snapshot #{number}.", flush=True)
        return number


@contextmanager
def authorize_generation(candidate, predecessor):
    with (tempfile.TemporaryDirectory(prefix="fixed-system-", dir=STATE) as stage,
          tempfile.TemporaryFile(dir=STATE, mode="w+", encoding="utf-8") as errors):
        pack_desktop_tag(candidate, Path(stage) / "release.bundle")
        command, extra = verifier_command(candidate, stage, "--apply-generation", predecessor)
        env = os.environ | (extra or {})
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                              text=True, encoding="utf-8", errors="replace", env=env) as process:
            checkpoint = None
            try:
                for line in process.stdout:
                    checkpoint = re.fullmatch(r"BROS_CHECKPOINT ([1-9][0-9]{0,9})\n", line)
                    if checkpoint:
                        break
                    if message := safe_text(line):
                        print(message, flush=True)
                else:
                    raise SystemRecoveryRequired("BrOS lost contact with the system update helper.")
                number = checkpoint[1]
                print(f"Saved Snapper root snapshot #{number}.", flush=True)
                yield number
                process.stdin.write("commit\n")
            finally:
                with suppress(BrokenPipeError):
                    process.stdin.close()
                while True:
                    try:
                        status = process.wait()
                        break
                    except KeyboardInterrupt:
                        continue
                if status:
                    errors.seek(0)
                    kind = UpdateError if status == 4 and checkpoint is None else SystemRecoveryRequired
                    raise kind(safe_text(errors.read()) or "The installed verifier refused this release.")


def fixed_recovery(action, *arguments, optional=False):
    if not all(arguments) or not FIXED_RECOVERY.is_file():
        if optional:
            return False
        raise UpdateError("The installed fixed-release recovery helper is unavailable.")
    result = run("sudo", "-n", FIXED_RECOVERY, action, *arguments, check=False)
    if result.returncode == 0:
        if action == "discover":
            number = result.stdout.strip()
            if not re.fullmatch(r"[1-9][0-9]*", number):
                raise UpdateError("The installed recovery helper returned an invalid checkpoint.")
            return number
        return True
    if optional and result.returncode == 3:
        return False
    raise UpdateError(safe_text(result.stderr) or "Fixed-release recovery could not finish.")


@contextmanager
def desktop_undo_errors(*, before_restore=False):
    try:
        yield
    except (OSError, ValueError, KeyError, TypeError) as error:
        if before_restore:
            raise UpdateError(f"BrOS couldn't check the desktop files it needs for undo. Details: {error}") from error
        raise UpdateError("Your system packages are back on the previous release, but BrOS couldn't finish "
                          "putting your desktop files back. Run bro update undo again to finish. "
                          f"Details: {error}") from error


def recover(record, *, undo=False, system_restored=False):
    pending = record["pending"]
    old = pending["old"]
    fixed_undo = pending.get("fixed_undo")
    desktop_checkpoint = prepared_desktop = None
    if fixed_undo:
        pending["components"] = [name for name in pending["components"] if not component_removed(name)]
        with desktop_undo_errors(before_restore=True):
            desktop_checkpoint = undo_checkpoint(old, fixed_undo, pending["snapshot"], pending["components"])
            prepared_desktop = desktop_checkpoint.prepare_undo()
    for name, content in pending.get("undo_registry", {}).items():
        require_component_names([name])
        row = STATE.parent / "installed" / name
        if not row.exists() and not component_removed(name):
            write(row, content)
    fixed = system_restored
    fixed_desktop = pending.get("fixed_desktop", False)
    edge = pending.get("local_edge", False)
    if not fixed and (transition := pending.get("generation_request")):
        number = pending.get("snapshot") or fixed_recovery("discover", old["commit"],
                                                         transition["commit"], transition["tag"], optional=True)
        if number:
            pending["snapshot"] = number
            save(RECORD, record)
            fixed = fixed_recovery("restore", number, old["commit"], transition["commit"], transition["tag"])
    if fixed and (transition := pending.get("generation_request")):
        desktop_checkpoint = Checkpoint(HOME, STATE, RELEASE.parent,
                                        Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share"),
                                        old["commit"], transition["commit"], pending["snapshot"],
                                        pending["components"])
    if not fixed and not pending.get("user_only") and not fixed_desktop and not edge:
        if fixed_undo:
            if undo:
                print("Rolling back to your previous BrOS release…", flush=True)
            fixed = fixed_recovery("restore", pending["snapshot"], old["commit"],
                                   fixed_undo["commit"], fixed_undo["tag"])
            if prepared_desktop is not None:
                with desktop_undo_errors():
                    desktop_checkpoint.save(prepared_desktop)
        else:
            fixed = fixed_recovery("restore-pending", pending.get("snapshot"), old["commit"], optional=True)
    if added := pending.get("new_components"):
        clean_component_activation(added)
    if fixed_undo:
        park_components(pending.get("dormant_components", ()))
    if fixed:
        check_tree(RELEASE / old["id"], pending["components"])
    elif pending.get("packages_started"):
        db = run("pacman-conf", "DBPath").stdout.strip()
        if (Path(db) / "db.lck").exists():
            raise UpdateError(f"Pacman is still locked. Wait for the package transaction before retrying recovery. "
                              f"Snapper root snapshot #{pending['snapshot']} is available for system recovery.")
        check_tree(RELEASE / old["id"], pending["components"])
    if undo and fixed:
        if not pending.get("fixed_undo"):
            print("Rolling back to your previous BrOS release…", flush=True)
    else:
        print("Restoring the previous BrOS release and reinstalling its files…", flush=True)
    if edge:
        flip(old["id"], old["id"], edge=True)
    else:
        flip(old["id"], old["id"])
    if not edge:
        checkout(pending.get("checkout_commit", old["commit"]), pending["branch"])
    remove_additions(pending["components"], old["managed"])
    if pending.get("undo_registry"):
        for name in pending["undo_registry"]:
            if not component_removed(name):
                dormant_path(name).unlink(missing_ok=True)
    skip_root = edge or fixed or fixed_desktop or fixed_runtime_present() or pending.get("user_only", False)
    reinstall_id = old["id"]
    if desktop_checkpoint and pending.get("fixed_undo"):
        with desktop_undo_errors():
            reinstall_id = desktop_checkpoint.reinstall_id(reinstall_id, factory=old["commit"] in {LEXAR, REVISION})
    if edge:
        install_edge(reinstall_id, pending["components"])
        refresh(edge=True)
    elif skip_root:
        install(reinstall_id, pending["components"], user_only=True)
        refresh(fixed_desktop=True)
    else:
        install(reinstall_id, pending["components"], user_only=False)
        refresh()
    if desktop_checkpoint:
        with desktop_undo_errors():
            desktop_checkpoint.restore(failed_apply=bool(pending.get("generation_request")))
    if pending["release_previous"]:
        write(RELEASE / "previous", pending["release_previous"] + "\n")
    else:
        (RELEASE / "previous").unlink(missing_ok=True)
    kept = snapshots.history(record)
    if pending.get("packages_started"):
        kept["failed_package"] = pending["snapshot"]
    if fixed:
        kept["fixed_release"] = pending["snapshot"]
    record.pop("pending")
    if kept:
        record["snapshots"] = kept
    save(RECORD, record)
    if not fixed_desktop:
        snapshots.finish(run, pending.get("snapshot"), kept)
    if not fixed and pending.get("packages_started"):
        print(f"System packages may have changed. Snapper root snapshot #{pending['snapshot']} is available for system recovery.")
    if undo:
        STATUS.unlink(missing_ok=True)
        require_ready_services(restart=True)
    if undo and fixed:
        version = old.get("tag") or active_version()
        print(f"Rolled back. You're on {version} again." if version else "Rolled back to your previous BrOS release.")
    else:
        print("Restored the previous BrOS release.")


def installed_components():
    return sorted(p.name for p in (STATE.parent / "installed").iterdir()
                  if p.is_file() and re.fullmatch(r"[a-z0-9][a-z0-9-]*", p.name) and not component_removed(p.name))


def component_removed(name):
    return (STATE.parent / "removed" / name).exists()


def reconcile_component_removals():
    for marker in (STATE.parent / "removed").glob("*"):
        if re.fullmatch(r"[a-z0-9][a-z0-9-]*", marker.name) and marker.exists():
            # A manual uninstall may have stopped after writing the marker.
            # Old controllers interpret a leftover registry row as installed.
            (STATE.parent / "installed" / marker.name).unlink(missing_ok=True)


def component_instance(name):
    return registry_instance(STATE.parent / "installed" / name)


def registry_instance(row):
    try:
        values = row.read_text().splitlines()
    except FileNotFoundError:
        return None
    return next((value.removeprefix("instance=") for value in values if value.startswith("instance=")), None)


def matching_additions(names, instances, installed):
    require_component_names(names)
    # A tokenless record can match a legacy registration. New registrations always carry an instance.
    return [name for name in names if name in installed and not component_removed(name)
            and component_instance(name) == instances.get(name)]


def dormant_path(name=""):
    return STATE.parent / "dormant-components" / name


def park_components(names):
    require_component_names(names)
    if not names:
        return
    keep = managed_paths(set(installed_components()) - set(names))
    for name in names:
        if component_removed(name):
            continue
        row = STATE.parent / "installed" / name
        parked = dormant_path(name)
        if row.is_file():
            parked.parent.mkdir(parents=True, exist_ok=True)
            row.replace(parked)
        if parked.is_file():
            remove_additions([name], keep, deactivate=True)


def settle_resumed_components(record):
    if not dormant_path().is_dir():
        return
    # v12.0 records every new registry row as an automatic addition. A row
    # whose dormant registration just returned still belongs to its owner.
    current = record.get("current", {})
    names = {name for name in installed_components() if dormant_path(name).is_file()
             and component_instance(name) == registry_instance(dormant_path(name))}
    if names.intersection(current.get("component_additions", ())):
        current["component_additions"] = sorted(set(current["component_additions"]) - names)
        for name in names:
            current.get("component_addition_instances", {}).pop(name, None)
        save(RECORD, record)
    for name in names:
        dormant_path(name).unlink(missing_ok=True)


def undo_component_plan(tree, installed, additions, instances, *, preserved=()):
    drop = matching_additions(additions, instances, installed)
    dormant = [name for name in installed if name != "core" and name not in drop
               and not os.access(tree / name / "hooks/install", os.X_OK)]
    kept = [name for name in installed if (name in additions or name in preserved)
            and name not in drop and name not in dormant]
    refresh_names = [name for name in installed if name not in drop and name not in dormant and name not in kept]
    return refresh_names, drop, dormant, kept


def undo_checkpoint(old, transition, number, components):
    return Checkpoint(HOME, STATE, RELEASE.parent,
                      Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share"),
                      old["commit"], transition["commit"], number, components, undo=True)


def preserve_component_installs(checkpoint, installed):
    record = checkpoint.read()
    if record is None:
        return []
    if "components" in record:
        original = record["components"]
        return [name for name in installed if name != "core"
                and (name not in original or component_instance(name) != original[name])]
    # Historical checkpoints enumerate paths, so we can still recognize a
    # component with known outputs that was absent when apply captured them.
    covered = {checkpoint.coverage[path] for path in record["before"]}
    return sorted(set(installed) & (set(checkpoint.coverage.values()) - covered))


def resumable_components(tree, installed, *, system_applied):
    waiting = {}
    for row in sorted(dormant_path().glob("*")):
        name = row.name
        if (not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) or name == "core" or not row.is_file()
                or name in installed or component_removed(name)
                or not os.access(tree / name / "hooks/install", os.X_OK)
                or (not system_applied and os.access(tree / name / "hooks/install-root", os.X_OK))):
            continue
        try:
            check_tree(tree, [name], check_version=False)
        except UpdateError:
            continue  # This release does not have all the prerequisites to resume it.
        waiting[name] = safe_text(read(tree / name / "component.json", {}).get("title", name))
    return waiting


def component_defaults(tree):
    """Read the component selection the installer would use for this release."""
    result = {}
    selection = run("/usr/bin/bash", "-c", '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_install_components',
                    extra=INSTALL_ENV | {"HYPRBRO_ROOT": str(tree), "HYPRBRO_ONLY": ""})
    for item in selection.stdout.splitlines():
        path = Path(item)
        if (path.parent != tree or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", path.name)
                or component_removed(path.name)):
            continue
        data = read(path / "component.json", {})
        result[path.name] = safe_text(data.get("title", path.name))
    return result


def missing_defaults(tree, installed):
    return {name: title for name, title in component_defaults(tree).items() if name not in installed}


def remove_components(names):
    require_component_names(names)
    if not names:
        return
    # Rollback deals only with managed outputs. Component uninstall hooks can
    # delete edited files or data that has no manifest entry.
    remove_additions(names, managed_paths(set(installed_components()) - set(names)), deactivate=True)
    for name in names:
        (STATE.parent / "installed" / name).unlink(missing_ok=True)
        (STATE.parent / "installed" / f"{name}.root").unlink(missing_ok=True)


def rollback_legacy_components(names):
    require_component_names(names)
    resumed = [name for name in names if dormant_path(name).is_file()]
    park_components(resumed)
    remove_components([name for name in names if name not in resumed])


def require_component_names(names):
    if not all(re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) and name != "core" for name in names):
        raise UpdateError("The recorded desktop component list is invalid.")


def component_plan(tree, installed, *, system_applied=False):
    waiting = {name: title for name, title in missing_defaults(tree, installed).items()
               if not dormant_path(name).is_file()}
    require_component_names(waiting)
    if not system_applied and any(os.access(tree / name / "hooks/install-root", os.X_OK) for name in waiting):
        raise UpdateError("A new desktop component needs system setup this release cannot add.")
    check_tree(tree, waiting, check_version=False)
    return waiting


def start_component_activation(ident, waiting):
    # Reserve the instance before installing so recovery can identify a partial activation.
    return {"id": ident, "names": list(waiting), "adding_instance": str(uuid4()),
            "resuming": [name for name in waiting if dormant_path(name).is_file()]}


def clean_component_activation(activation):
    names = activation["names"]
    require_component_names(names)
    resumed = set(activation.get("resuming", ()))
    installed = set(installed_components())
    park_components([name for name in names if name in resumed and dormant_path(name).is_file()
                     and (name not in installed or component_instance(name) == registry_instance(dormant_path(name)))])
    names = [name for name in names if name not in resumed]
    if "instances" in activation:
        names = matching_additions(names, activation["instances"], installed)
    else:
        # The hook may have left files before it registered, or run in a tokenless release.
        names = [name for name in names if not component_removed(name)
                 and component_instance(name) in (None, activation.get("adding_instance"))]
    remove_components(names)


def completed_component_instances(waiting):
    if missing := waiting.keys() - set(installed_components()):
        raise UpdateError("BrOS could not add " + ", ".join(waiting[name] for name in sorted(missing)) + ".")
    return {name: instance for name in waiting if (instance := component_instance(name)) is not None}


def record_component_additions(current, names, instances):
    current["component_additions"] = sorted(set(current.get("component_additions", ())) | set(names))
    known = {name: instance for name, instance in current.get("component_addition_instances", {}).items()
             if name not in names}
    current["component_addition_instances"] = known | instances


def record_component_activation(current, activation, instances):
    resumed = set(activation.get("resuming", ()))
    added = [name for name in activation["names"] if name not in resumed]
    if added:
        record_component_additions(current, added, {name: instances[name] for name in added if name in instances})
    current["managed"] = sorted(set(current.get("managed", ())) | set(managed_paths(activation["names"])))


def finish_components(record, ident, waiting, *, extra=None):
    activation = record["component_activation"] = start_component_activation(ident, waiting)
    save(RECORD, record)
    try:
        install(ident, list(waiting), user_only=True,
                extra=(extra or {}) | {"HYPRBRO_UPDATE_COMPONENT_INSTANCE": activation["adding_instance"]})
        instances = completed_component_instances(waiting)
        refresh(fixed_desktop=True)
    except (OSError, ValueError, subprocess.SubprocessError, UpdateError, KeyboardInterrupt):
        clean_component_activation(activation)
        record.pop("component_activation")
        save(RECORD, record)
        raise
    record_component_activation(record["current"], activation, instances)
    record.pop("component_activation")
    save(RECORD, record)
    settle_resumed_components(record)
    message = "Restored " if activation["resuming"] else "New desktop components are on: "
    print(message + ", ".join(waiting.values()) + ".")


def resume_components(record, ident, *, system_applied=False, extra=None):
    if record.get("current", {}).get("id") != ident or not dormant_path().is_dir():
        return
    try:
        if waiting := resumable_components(RELEASE / ident, installed_components(), system_applied=system_applied):
            print("Restoring " + ", ".join(waiting.values()) + "…", flush=True)
            finish_components(record, ident, waiting, extra=extra)
    except (OSError, ValueError, subprocess.SubprocessError, UpdateError):
        print("Setup for the returning desktop components will retry during the next update.", flush=True)


def legacy_components(*, defaults=True):
    # The legacy controller still holds the update lock and owns releases.json.
    # Its final foreground refresh runs this code after the system transition.
    ident = active_id()
    if (os.environ.get("HYPRBRO_STAGED_UPDATE") != "1" or ROOT != (RELEASE / ident).resolve()
            or not read(RECORD, {}).get("pending")):
        return
    installed = installed_components()
    waiting = resumable_components(ROOT, installed, system_applied=defaults)
    if defaults:
        waiting |= component_plan(ROOT, installed, system_applied=True)
    if not waiting:
        if defaults:
            print("Step 2 of 2. Desktop components are already set up.", flush=True)
        return
    print(("Step 2 of 2. Adding " if defaults else "Restoring ") + ", ".join(waiting.values()) + "…", flush=True)
    state = start_component_activation(ident, waiting) | {"phase": "adding"}
    save(LEGACY_COMPONENTS, state)
    try:
        install(ident, list(waiting), user_only=True,
                extra={"HYPRBRO_UPDATE_COMPONENT_INSTANCE": state["adding_instance"]})
        instances = completed_component_instances(waiting)
        refresh(fixed_desktop=True)
        save(LEGACY_COMPONENTS, state | {"phase": "active", "instances": instances})
    except (OSError, ValueError, subprocess.SubprocessError, UpdateError, KeyboardInterrupt):
        clean_component_activation(state)
        save(LEGACY_COMPONENTS, state | {"phase": "pending"})
        print("BrOS updated. Setup for the new desktop components will retry during the next update.", flush=True)
        return
    print("New desktop components are on: " + ", ".join(waiting.values()) + ".", flush=True)


def reconcile_legacy_components(record):
    if not (activation := read(LEGACY_COMPONENTS, {})):
        return
    ident = activation["id"]
    current = record.get("current", {})
    if current.get("id") == ident == active_id() and activation["phase"] == "active":
        record_component_activation(current, activation, activation.get("instances", {}))
        save(RECORD, record)
    elif activation["phase"] != "pending":
        clean_component_activation(activation)
    LEGACY_COMPONENTS.unlink()


def apply(config, target, *, verified_local=None, user_only=False):
    with ExitStack() as media_staging:
        apply_release(config, target, media_staging, verified_local=verified_local, user_only=user_only)


def apply_release(config, target, media_staging, *, verified_local, user_only):
    record = read(RECORD, {})
    reconcile_component_removals()
    if activation := record.get("component_activation"):
        if activation["id"] != active_id():
            raise UpdateError("The unfinished desktop component setup belongs to a different release.")
        clean_component_activation(activation)
        record.pop("component_activation")
        save(RECORD, record)
    if "pending" in record:
        pending_local = record["pending"].get("user_only", False)
        if pending_local != user_only or target != "undo":
            recovery = "bro dev daily undo" if pending_local else "bro update undo"
            raise UpdateError(f"An update was interrupted. Run {recovery} to recover, then retry.")
        with nullcontext() if pending_local or record["pending"].get("fixed_desktop") else sudo_ticket():
            recover(record, undo=True)
        return
    reconcile_legacy_components(record)
    settle_resumed_components(record)
    current = record.get("current", {})
    edge = not user_only and (config["channel"] == "edge" if target != "undo" else current.get("local_edge", False))
    if current.get("workbench") and not user_only and not edge:
        raise UpdateError("This desktop follows the private workbench. Use bro daily status for its updates.")
    if not user_only and config["channel"] == "edge" and not edge and target == "undo":
        raise UpdateError("Switch to Stable to undo your last Stable update.")
    if edge and target not in (None, "undo"):
        raise UpdateError("Switch to Stable to install a signed release.")
    if edge:
        old_id, old_commit = active_id(), active_commit()
        if not old_commit:
            raise UpdateError("Can't find the installed commit in this checkout.")
    else:
        old_id, old_commit = ready(leaving_edge=True) if current.get("local_edge") else ready()
    frozen = not user_only and not edge and fixed_runtime_present()
    old_tag_object = current.get("tag_object")
    if frozen and target != "undo" and current.get("tag") and not old_tag_object:
        old_tag_object = current_tag_object(old_commit)
    media_offer, archive = None, None
    if target is None and verified_local is None and not user_only and config["channel"] == "stable":
        media_offer, archive = media_candidate(config, media_staging)
    if (target is None and config["channel"] == "stable" and frozen and current.get("commit") == old_commit
            and (RELEASE / old_id / "core/update/fixed-release.json").is_file()):
        if waiting := component_plan(RELEASE / old_id, installed_components(), system_applied=True):
            print("Adding the default desktop components…", flush=True)
            finish_components(record, old_id, waiting)
    addition_names = current.get("component_additions", []) if target == "undo" else []
    addition_instances = current.get("component_addition_instances", {})
    wanted = []
    notes = {}
    update_media = media_offer is not None
    media_install_env = {"HYPRBRO_UPDATE_MEDIA": "1", "HYPRBRO_SHOWOFF_NO_FETCH": "1",
                         "HYPRBRO_SHOWOFF_ARCHIVE": str(archive) if archive else None} if update_media else {}
    if target == "undo":
        candidate = record.get("previous")
        if not candidate or record.get("current", {}).get("commit") != old_commit:
            raise UpdateError("There is no recorded update to undo for this release.")
        if not edge and config["channel"] == "stable" and candidate.get("unsigned_edge"):
            raise UpdateError("The previous install was an unsigned edge commit. Select a signed release with bro update --to TAG.")
        tag = current.get("tag")
        if not user_only and not edge and tag and not current.get("fixed_desktop") and FIXED_RECOVERY.is_file():
            with sudo_ticket():
                number = fixed_recovery("discover", candidate["commit"], old_commit, tag, optional=True)
                if number:
                    history = candidate.get("restore_previous")
                    installed = installed_components()
                    with desktop_undo_errors(before_restore=True):
                        checkpoint = undo_checkpoint(candidate, current, number, installed)
                        preserved = preserve_component_installs(checkpoint, installed)
                    retained, drop, dormant, _ = undo_component_plan(
                        RELEASE / candidate["id"], installed, addition_names, addition_instances, preserved=preserved)
                    check_tree(RELEASE / candidate["id"], retained, check_version=False, check_dependencies=False)
                    record = {"current": candidate, "snapshots": snapshots.history(record),
                              "pending": {"old": candidate, "branch": None, "components": retained,
                                          "new_components": {"id": old_id, "names": drop, "instances": addition_instances},
                                          "dormant_components": dormant,
                                          "snapshot": number, "fixed_undo": {"commit": old_commit, "tag": tag},
                                          "release_previous": ""}}
                    if history:
                        record["previous"] = history
                    save(RECORD, record)
                    recover(record, undo=True)
                    return
    elif edge:
        candidate = edge_candidate()
        if candidate["commit"] == old_commit:
            require_ready_services()
            print("You're running the latest checkout commit.")
            return
    elif verified_local is not None:
        if verified_local == old_commit:
            require_ready_services()
            print("That workbench commit is already running.")
            return
        candidate = {"commit": verified_local, "tag": None, "workbench": True}
    else:
        candidate = media_offer or available(config, target, import_commit=True)
        same_release = candidate["commit"] == old_commit
        notes = candidate.pop("release_notes", {})
        if same_release:
            notes = {}
        if notes:
            installed_tag = active_version()
        if candidate.get("tag") and (same_release or target or newer(candidate, config)):
            wanted = pending_packages(candidate)
        if not wanted and (same_release or not target and not newer(candidate, config)):
            resume_components(record, old_id, extra=media_install_env,
                              system_applied=(RELEASE / old_id / "core/update/fixed-release.json").is_file())
            require_ready_services()
            print("You’re up to date. To select a specific release, use bro update --to TAG.")
            return

    if update_media and wanted and any("url" in artifact for _, artifact in packages.sources(candidate["packages"])):
        raise UpdateError("This release needs package files from the internet. Eject the update drive and try online.")

    kept = snapshots.history(record)
    number = None
    generation = False
    if frozen:
        if wanted or candidate.get("packages"):
            raise UpdateError("This frozen system requires a supported new generation for package changes.")
        if target != "undo":
            manifest = git("show", f"{candidate['commit']}:core/update/fixed-release.json", check=False)
            generation = manifest.returncode == 0 and "minimum_base" in json.loads(manifest.stdout)
        if not generation:
            number = authorize_fixed_desktop(candidate, kept.get("successful"))

    installed = installed_components()
    if "core" not in installed:
        raise UpdateError("Install the update-capable BrOS baseline before using this updater.")
    source_names = [name for name in installed if name not in addition_names]
    check_tree(RELEASE / old_id, source_names, check_version=False, check_dependencies=not edge and not wanted)
    package_only = bool(wanted and candidate["commit"] == old_commit)
    stage_options = {"edge": True} if edge else {}
    new = candidate | {"id": old_id if package_only else stage(candidate["commit"], old_id, **stage_options)}
    tree = RELEASE / new["id"]
    components, undo_components, dormant, kept_components = (
        undo_component_plan(tree, installed, addition_names, addition_instances)
        if target == "undo" else (installed, [], [], []))
    if frozen and not generation:
        new["fixed_desktop"] = True
    check_tree(tree, components, check_version=not (edge or generation),
               check_dependencies=not (edge or wanted or generation))
    if wanted:
        packages.check_pins(wanted, tree, RELEASE / old_id)
        print("System packages in this release:", flush=True)
        for entry in wanted:
            print(f"  {entry['name']} {entry['version']}", flush=True)
    for comp in (() if edge or generation else components):
        root_hook = f"{comp}/hooks/install-root"
        if os.access(RELEASE / old_id / root_hook, os.X_OK) != os.access(RELEASE / new["id"] / root_hook, os.X_OK):
            raise UpdateError(f"The root-hook layout changed for {comp}. Ask the release maintainer for a supported migration.")
    old = {"id": old_id, "commit": old_commit, "tag": None, "managed": managed_paths(installed)}
    if record.get("current", {}).get("commit") == old_commit:
        if record.get("previous"):
            old["restore_previous"] = record["previous"]
        old["tag"] = record["current"]["tag"]
        old["unsigned_edge"] = record["current"].get("unsigned_edge", False)
        old["workbench"] = current.get("workbench", False)
        old["local_edge"] = current.get("local_edge", False)
        if current.get("component_additions"):
            old["component_additions"] = current["component_additions"]
            if "component_addition_instances" in current:
                old["component_addition_instances"] = current["component_addition_instances"]
        if old_tag_object:
            old["tag_object"] = old_tag_object
    branch = git("symbolic-ref", "--short", "-q", "HEAD", check=False).stdout.strip() or None
    payload = packages.stage(candidate["packages"], tree, STATE) if wanted else nullcontext()
    desktop_only = user_only or frozen
    with payload as batch, (nullcontext() if desktop_only else sudo_ticket()), ExitStack() as authorization:
        if not desktop_only:
            snapshots.prune(run, kept, pressure_only=True)
            number = snapshot()
        # Keep the previous objects reachable independently of user branches and the next fetch.
        git("update-ref", "refs/hyprbro/previous", old_commit)
        prior = RELEASE / "previous"
        record["pending"] = {"old": old, "branch": branch,
                             "components": sorted(components + undo_components + dormant), "snapshot": number,
                             "user_only": user_only, "fixed_desktop": frozen and not generation, "local_edge": edge,
                             "checkout_commit": local_head() if current.get("local_edge") and not edge else old_commit,
                             "release_previous": prior.read_text().strip() if prior.is_file() else ""}
        if undo_components or dormant:
            record["pending"]["undo_registry"] = {
                name: (STATE.parent / "installed" / name).read_text() for name in undo_components + dormant}
        if generation:
            record["pending"]["generation_request"] = {"commit": candidate["commit"], "tag": candidate["tag"]}
        save(RECORD, record)
        try:
            if generation:
                number = authorization.enter_context(authorize_generation(candidate, old_commit))
                record["pending"]["snapshot"] = number
                save(RECORD, record)
                check_tree(tree, components)
                desktop_data = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share")
                staged_outputs("capture", tree, HOME, STATE, RELEASE.parent, desktop_data)
            if batch:
                staged, digest = batch
                record["pending"]["packages_started"] = True
                save(RECORD, record)
                install_system_packages(staged, digest, number)
                check_tree(tree, components)
                new["package_snapshot"] = number
            if not package_only:
                install_components = components
                if undo_components:
                    remove_components(undo_components)
                park_components(dormant)
                waiting = component_plan(tree, installed, system_applied=generation) if frozen and target != "undo" else {}
                if waiting:
                    activation = start_component_activation(new["id"], waiting)
                    record["pending"]["new_components"] = activation
                    save(RECORD, record)
                    install_components = components + list(waiting)
                if edge:
                    install_edge(new["id"], install_components)
                else:
                    checkout(new["commit"])
                    install_env = media_install_env.copy()
                    if waiting:
                        install_env["HYPRBRO_UPDATE_COMPONENT_INSTANCE"] = activation["adding_instance"]
                    if install_env:
                        install(new["id"], install_components, user_only=desktop_only, extra=install_env)
                    else:
                        install(new["id"], install_components, user_only=desktop_only)
                if waiting:
                    record_component_activation(new, activation, completed_component_instances(waiting))
                if target == "undo":
                    remove_additions(components, new["managed"])
                flip(new["id"], old_id, **stage_options)
                if edge:
                    refresh(edge=True)
                elif desktop_only:
                    refresh(fixed_desktop=True)
                else:
                    refresh()
                if generation:
                    staged_outputs("seal", tree, HOME, STATE, RELEASE.parent, desktop_data)
            new["managed"] = managed_paths((components if package_only else install_components) + kept_components)
            previous = record.get("previous") if package_only else old
            completed = {"current": new, "previous": previous} if previous else {"current": new}
            if number and target != "undo":
                kept["successful"] = number
            if batch:
                kept["package"] = number
                kept.pop("failed_package", None)
            if kept:
                completed["snapshots"] = kept
            save(RECORD, completed)
            authorization.close()
        except (OSError, ValueError, subprocess.SubprocessError, UpdateError, KeyboardInterrupt) as exc:
            if generation and number is None and not isinstance(exc, SystemRecoveryRequired):
                record.pop("pending")
                save(RECORD, record)
                raise
            try:
                if generation:
                    authorization.__exit__(*sys.exc_info())
                    if isinstance(exc, SystemRecoveryRequired):
                        raise exc
                recover(record, system_restored=generation)
            except SystemRecoveryRequired as recovery:
                save(RECORD, record)
                raise UpdateError(f"{recovery} Run bro update undo to retry.") from recovery
            except (OSError, ValueError, subprocess.SubprocessError, UpdateError, KeyboardInterrupt) as recovery:
                if frozen:
                    raise UpdateError("Desktop recovery stopped. Run bro update undo to retry.") from exc
                if user_only:
                    raise UpdateError(f"Recovery stopped ({type(recovery).__name__}). Run bro dev daily undo to retry.") from exc
                raise UpdateError(f"Recovery stopped ({type(recovery).__name__}). Use Bail if needed, then retry bro update undo. "
                                  f"Snapper root snapshot #{number} is available for manual recovery.") from exc
            verify_services(restart=True)
            if user_only:
                raise UpdateError("Promotion failed. Restored the previous BrOS desktop and its managed files.") from exc
            raise UpdateError(f"Update failed. Restored the previous BrOS release. Snapper root snapshot #{number} was kept.") from exc
        if not frozen:
            snapshots.finish(run, number, kept)
    STATUS.unlink(missing_ok=True)
    settle_resumed_components(completed)
    resume_components(completed, new["id"], system_applied=generation, extra=media_install_env)
    require_ready_services(restart=not package_only)
    undo = "bro dev daily undo" if user_only else "bro update undo"
    print(f"BrOS is now on {new['tag'] or new['commit'][:12]}. To go back, run {undo}.")
    if wanted:
        print("Sign out and back in to load the updated system packages.")
    if notes:
        print_release_notes(notes, installed_tag, new["tag"])


def auto(config, setting):
    if setting:
        run(ROOT / "core/hooks/install", "--update-timer", capture=False)
    if os.environ.get("HYPRBRO_NO_LIVE") != "1":
        try:
            run("systemctl", "--user", "enable" if setting else "disable", "--now",
                "hyprbro-update.timer", capture=False)
        except subprocess.CalledProcessError as exc:
            raise UpdateError("Could not configure the check timer. Run bro install first and retry.") from exc
    config["auto"] = setting
    save(CONFIG / "config.json", config)
    print(f"Automatic checks {'on' if setting else 'off'}. Apply updates with bro update.")


def set_channel(config, channel):
    if os.environ.get("HYPRBRO_NO_LIVE") != "1":
        if channel == "edge" and (CONFIG.parent / "workbench.json").is_file():
            timer = run("systemctl", "--user", "is-enabled", WORKBENCH_TIMER, check=False)
            if timer.returncode == 0:
                run("systemctl", "--user", "disable", "--now", WORKBENCH_TIMER)
                config["restore_workbench_auto"] = True
            print("Automatic workbench checks are off.")
        elif channel == "stable" and config.get("restore_workbench_auto"):
            run("systemctl", "--user", "enable", "--now", WORKBENCH_TIMER)
            del config["restore_workbench_auto"]
    config["channel"] = channel
    save(CONFIG / "config.json", config)
    STATUS.unlink(missing_ok=True)


def build_parser():
    parser = argparse.ArgumentParser(prog="bro update", description="Check, apply, or undo BrOS updates.")
    parser.add_argument("--to", metavar="TAG", help="apply a specific signed release")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("check", help="show the available update and release notes")
    undo = sub.add_parser("undo", help="restore the previous release")
    undo.add_argument("--confirm", action="store_true", help="ask for graphical confirmation first")
    status = sub.add_parser("status", help="read the cached update check")
    status.add_argument("--json", action="store_true")
    sub.add_parser("set-source", help="set the anonymous public Git URL").add_argument("url")
    sub.add_parser("channel", help="show or switch the channel").add_argument("value", nargs="?", choices=("stable", "edge"))
    sub.add_parser("set-channel", help="select the update channel").add_argument("value", choices=("stable", "edge"))
    sub.add_parser("trust", help="install the release maintainer's independently obtained public signing key").add_argument("pubkey")
    sub.add_parser("auto", help="turn daily checks on or off").add_argument("setting", choices=("on", "off"))
    sub.add_parser("validate-source").add_argument("url")
    sub.add_parser("daily")
    sub.add_parser("activate-legacy-components", help=argparse.SUPPRESS).add_argument("--resume-only", action="store_true")
    sub.add_parser("rollback-legacy-components", help=argparse.SUPPRESS).add_argument("names")
    sub.add_parser("me")
    return parser


def print_edge_status(status):
    print("Channel: Edge")
    print(f"Installed commit: {status['commit'][:12] or 'unknown'}")
    print(status["notice"])
    print(status["summary"])


def main():
    global REPO
    parser = build_parser()
    args = parser.parse_args()
    if args.command and args.to:
        parser.error("--to is used without a subcommand")
    if args.to and not release_version(args.to):
        parser.error("--to expects a tag such as v2026.11.1")
    if args.command == "validate-source":
        validate_source(args.url)
        return
    if args.command == "activate-legacy-components":
        legacy_components(defaults=not args.resume_only)
        return
    if args.command == "rollback-legacy-components":
        if os.environ.get("HYPRBRO_UPDATE_COMPONENT_UNDO") != "1":
            parser.error("Legacy component rollback requires an update transaction")
        rollback_legacy_components(args.names.split(","))
        return
    config = defaults()
    if args.command == "status":
        if config["channel"] == "edge":
            REPO = EDGE_REPO
        status_data = {"available": False, "checked_at": None, "error": None, "tag": None, "summary": None, "packages": []}
        if config["channel"] == "edge":
            status_data |= edge_status(config, refresh_refs=not args.json)
        else:
            status_data |= read(STATUS, {})
        status_data |= {key: config[key] for key in ("source", "channel", "auto")}
        if args.json:
            version = active_version()
            if not version:
                baseline = ROOT / "VERSION"
                fields = baseline.read_text().split() if baseline.is_file() else []
                version = f"v{fields[0]}" if fields else "Unknown"
            status_data["update"] = {
                "auto": "on" if status_data["auto"] else "off",
                "source": status_data["source"],
                "channel": status_data["channel"],
                "version": version,
                "trust": signer_fingerprint(),
                "summary": (status_data["summary"] if status_data["available"] and status_data["summary"]
                            else "No release summary available"),
                "result": (status_data["error"] or status_data.get("notice")
                           or (f"Update available ({status_data['tag'] or 'Edge'})" if status_data["available"]
                               else "Up to date" if status_data["checked_at"] else "No check yet")),
            }
            print(json.dumps(status_data))
        elif config["channel"] == "edge":
            print_edge_status(status_data)
        elif status_data["available"]:
            print(f"Update available: {status_data['tag'] or 'edge'} — {status_data['summary']}")
        else:
            print(status_data["error"] or status_data.get("notice") or "No update recorded. Run bro update check.")
        return
    if args.command == "undo" and args.confirm:
        if os.environ.get("HYPRBRO_NO_LIVE") == "1":
            raise UpdateError("Undo requires administrator access and is unavailable in this test session.")
        result = run(ROOT / "core/update/askpass", "--confirm", "Restore the previous BrOS release?",
                     "BrOS asks for your administrator password.", capture=False, check=False)
        if result.returncode:
            raise UpdateError("Undo canceled.")
    installed_source = args.command == "set-source" and os.environ.get("HYPRBRO_INSTALL_LOCKED") == "1"
    with nullcontext() if installed_source else lock(HOME):
        config = defaults()
        record = read(RECORD, {})
        if (config["channel"] == "edge" or record.get("current", {}).get("local_edge")
                or record.get("pending", {}).get("local_edge")):
            REPO = EDGE_REPO
        match args.command:
            case "set-source":
                validate_source(args.url)
                seed_trust()
                config["source"] = args.url
                save(CONFIG / "config.json", config)
                STATUS.unlink(missing_ok=True)
                print(f"Update source set to {args.url}")
            case "channel" | "set-channel":
                if args.value:
                    set_channel(config, args.value)
                    if args.value == "edge":
                        print("Edge installs commits from your local checkout.")
                print(config["channel"])
            case "auto":
                auto(config, args.setting == "on")
            case "trust":
                trust(args.pubkey)
            case "daily":
                now = int(time.time())
                last = read(STATE / "last-attempt.json", 0)
                if (config["auto"] and config["source"] and config["channel"] == "stable"
                        and now - last >= 86400 and not metered()):
                    save(STATE / "last-attempt.json", now)
                    report(config, quiet=True)
            case "check":
                if config["channel"] == "edge":
                    print_edge_status(edge_status(config, refresh_refs=True))
                elif config["source"]:
                    report(config, quiet=False)
                else:
                    print("No update source configured. Set the public repository URL with bro update set-source URL.")
            case _:
                apply(config, "undo" if args.command == "undo" else args.to)


def interrupted(_signal, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    try:
        main()
    except (UpdateError, OSError, ValueError, KeyError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        print(f"bro update: {error or 'Interrupted.'}", file=sys.stderr)
        sys.exit(1)
