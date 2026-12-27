"""BrOS update transport, policy, and recovery. Called by bro-update."""
import argparse
import base64
import binascii
import hashlib
from contextlib import ExitStack, contextmanager, nullcontext, suppress
import errno
import fcntl
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
from threading import Event, Thread
import time
import unicodedata
from urllib.parse import urlsplit
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app_graphics
import update_media as media
import update_notes
import update_packages as packages
import finish_update
import roles
import update_routes as routes
import update_snapshots as snapshots
from service_readiness import report_after_update
from update_notes import safe_text
from fixed_desktop_outputs import Checkpoint, RECORD_LIMIT, staged as staged_outputs
from fixed_release import LEXAR, REVISION
from fixed_release_trust import NO_SPACE as NO_SPACE_TO_PREPARE, SPACE_MARGIN, STAGED_PACK_CEILING
from release_durability import flush
from release_names import (DISPLAY_NAMES_FILE, DISPLAY_NAMES_LIMIT, RELEASE_TAG, display_name, format_release,
                           load_display_names, parse_display_names)
from release_store import pathspec


OID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
RELEASE_ID = re.compile(r"[0-9a-f]{12,64}")
HOME = Path.home()
ROOT = Path(os.environ.get("HYPRBRO_ROOT", Path(__file__).resolve().parents[2])).resolve()
REPO = Path(os.environ.get("HYPRBRO_REPO", ROOT))
EDGE_REPO = Path(os.environ.get("HYPRBRO_EDGE_REPO", os.environ.get("HYPRBRO_REPO", HOME / ".local/src/hyprbro")))
PUBLIC_STABLE = "https://github.com/bros-workshop/bros-updates.git"
ORIGIN_FILE = "core/update/origin.json"
SOURCE_MIGRATION_FILE = "core/update/source-migration.json"
SOURCE_MIGRATION_LIMIT = 4096
CONFIG = Path(os.environ.get("HYPRBRO_CONFIG", HOME / ".config/hyprbro")) / "updates"
STATE = Path(os.environ.get("HYPRBRO_STATE", HOME / ".local/state/hyprbro")) / "updates"
RELEASE = Path(os.environ.get("HYPRBRO_LIB", HOME / ".local/lib/hyprbro")) / "release"
PROMOTION_LOGIN = Path("/run/bros-promotion-login")
TRUST = CONFIG / "allowed_signers"
SHIPPED_TRUST = ROOT / "core/update/allowed_signers"
RECORD = STATE / "releases.json"
# While the desktop keeps to a system that is not its own release: the record and registrations it left behind.
FOLLOW = STATE / "follow.json"
SYSTEM_RELEASE = Path("/etc/hyprbro/bros-identity.conf")
STATUS = STATE / "status.json"
PROTOCOL = "core/update/protocol"
NOTES_DIR = "core/whats-new/releases"
MAX_NOTE_BYTES = 32 * 1024
REF = "refs/hyprbro/candidate"
CHECKED = "refs/hyprbro/checked"
ROUTE_REFS = "refs/hyprbro/route"
WORKBENCH_TIMER = "hyprbro-workbench.timer"
GIT_RULES = ("-c", "core.hooksPath=/dev/null", "-c", "protocol.allow=never",
             "-c", "protocol.https.allow=always", "-c", "http.followRedirects=false")
# Earlier Drip and Kickflip hooks rerun their timing-sensitive suites on the user's computer and refuse to go back when it is busy.
# Their build and Hyprland compatibility checks still run.
INSTALL_ENV = {"HYPRBRO_DRIP_SKIP_TESTS": "1", "HYPRBRO_KICKFLIP_SKIP_TESTS": "1",
               "HYPRBRO_INSTALL_LOCKED": "1", "HYPRBRO_UPDATE_SUDO": "1",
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


def git(*args, capture=True, check=True, errors="replace", repo=None):
    return run("git", "-C", repo or REPO, *GIT_RULES, *args, capture=capture, check=check,
               errors=errors,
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


def history_stub(entry):
    """Name an older release without its file list or its own history."""
    return {key: entry[key] for key in ("id", "commit", "tag") if isinstance(entry, dict) and key in entry}


def bound_record(record):
    """Keep one release to go back to. `previous` keeps its managed list; the release before it is a
    stub under `history`. Never `restore_previous`: released controllers treat that key as a full undo
    level. Applied on every read of the record so an oversized one shrinks at its next save."""
    if not isinstance(record, dict):
        return record
    previous = record.get("previous")
    if isinstance(previous, dict):
        deeper = previous.pop("restore_previous", None) or previous.get("history")
        if deeper:
            previous["history"] = history_stub(deeper)
    current, pending = record.get("current"), record.get("pending")
    if isinstance(current, dict):
        current.pop("restore_previous", None)
        current.pop("history", None)
    if isinstance(pending, dict) and isinstance(pending.get("old"), dict):
        pending["old"].pop("restore_previous", None)
        pending["old"].pop("history", None)
    return record


def read(path, default):
    try:
        value = json.loads(path.read_text())
    except FileNotFoundError:
        return default
    return bound_record(value) if path == RECORD else value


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


def write(path, content):
    _test_fence(path)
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
    write(path, json.dumps(value, ensure_ascii=True, separators=(",", ":")) + "\n")


def flush_desktop():
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
    flush(REPO, RELEASE, STATE, HOME, CONFIG, config_home,
          os.environ.get("HYPRBRO_HYPR") or config_home / "hypr",
          os.environ.get("XDG_DATA_HOME") or HOME / ".local/share")


@contextmanager
def lock(path, *, wait=False):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError as exc:
            raise UpdateError("Another BrOS operation is running. Try again when it finishes.") from exc
        yield fd
    finally:
        os.close(fd)


def saved_settings():
    saved = read(CONFIG / "config.json", {})
    if (not isinstance(saved, dict) or type(saved.get("auto", False)) is not bool
            or saved.get("channel", "stable") not in ("stable", "edge")
            or not isinstance(saved.get("source", ""), str)
            or type(saved.get("source_override", False)) is not bool
            or saved.get("source_override") and not saved.get("source")
            or "source_managed_by" in saved and (not isinstance(saved["source_managed_by"], str)
                                                 or not OID.fullmatch(saved["source_managed_by"]))):
        raise UpdateError("Could not read the update settings. Check your saved settings before making changes.")
    # A previously validated local test repository may be offline. Its
    # availability must not prevent reading settings or stopping the timer.
    if saved.get("source") and not local_source(saved["source"]):
        validate_source(saved["source"])
    return saved


def defaults():
    return {"source": "", "channel": "stable", "auto": False} | read(CONFIG / "config.json", {})


def preference_state(saved, origin):
    """Return provenance from the sparse file. An explicit match is still a choice."""
    source = saved.get("source")
    personal = bool(source and (saved.get("source_override")
                               or not saved.get("source_managed_by") and source != origin))
    state = {"_overrides": {"update.auto": "auto" in saved, "update.channel": "channel" in saved,
                            "update.source": personal}}
    if "source" in saved and not saved.get("source_override"):
        # Retain old installer values and signed migration markers without
        # converting a previously unpinned URL into a personal override.
        state["_source_record"] = {key: saved[key] for key in ("source", "source_managed_by", "source_override")
                                   if key in saved}
    return state


def restore_source(raw):
    previous = json.loads(raw)
    if (not isinstance(previous, dict) or set(previous) - {"source", "source_override", "source_managed_by"}
            or not isinstance(previous.get("source"), str) or previous.get("source_override", False) is not False):
        raise UpdateError("Invalid prior update source.")
    if previous["source"]:
        validate_source(previous["source"])
    if "source_managed_by" in previous:
        # A prepared release records the owner of each signed move. Never
        # accept arbitrary release identities from a front end.
        record = read(RECORD, {})
        receipt = record.get("current", {}).get("source_migration") or {}
        owner = receipt.get("release", {}).get("commit")
        if (not isinstance(owner, str) or not OID.fullmatch(owner) or previous["source_managed_by"] != owner
                or previous["source"] != installed_origin(archive=False)):
            raise UpdateError("The installed source changed. Reopen Updates to review it.")
    return previous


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
        port = url.port
        if (url.scheme == "https" and url.hostname and url.path not in ("", "/")
                and url.username is None and url.password is None and port != 0
                and not re.search(r"[\s\\?#]", source)
                and not any(unicodedata.category(char).startswith("C") for char in source)):
            return
    except ValueError:
        pass
    raise UpdateError("Use the public Git clone URL over HTTPS, without a login, query, or token.")


def signed_origin(text):
    if text is None:
        return None
    spec = json.loads(text)
    if not isinstance(spec, dict) or set(spec) != {"source"} or not isinstance(spec["source"], str):
        raise UpdateError("Invalid signed BrOS update origin.")
    url = spec["source"]
    if not url.startswith("https://"):
        raise UpdateError("The signed BrOS update origin must use HTTPS.")
    validate_source(url)
    return url


def signed_source_migration(text):
    if text is None:
        return None

    def unique_fields(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise UpdateError("The signed BrOS update source migration repeats a field.")
        return result

    move = json.loads(text, object_pairs_hook=unique_fields)
    if (not isinstance(move, dict) or set(move) != {"from", "to"} or move["from"] == move["to"]
            or not all(isinstance(url, str) and url.startswith("https://") for url in move.values())):
        raise UpdateError("Invalid signed BrOS update source migration.")
    for url in move.values():
        validate_source(url)
    return move


def verify_origin_tag(commit, tag, oid, *, enroll=True):
    require_trust(enroll=enroll)
    if (not isinstance(oid, str) or not re.fullmatch(r"[0-9a-f]{40}", oid)
            or not git("cat-file", "tag", oid, check=False).stdout.startswith(f"object {commit}\ntype commit\ntag {tag}\n")):
        raise UpdateError("The installed update origin could not be authenticated. Use a signed update drive.")
    verified = git("-c", "gpg.format=ssh", "-c", "gpg.ssh.program=/usr/bin/ssh-keygen",
                   "-c", "gpg.openpgp.program=/usr/bin/false", "-c", "gpg.x509.program=/usr/bin/false",
                   "-c", f"gpg.ssh.allowedSignersFile={TRUST}", "verify-tag", oid, check=False)
    if verified.returncode:
        raise UpdateError("The installed update origin has an invalid signature. Use a signed update drive.")
    return oid


def installed_origin(*, archive=True):
    current = read(RECORD, {}).get("current", {})
    if current.get("local_edge") or current.get("workbench") or current.get("unsigned_edge"):
        return None
    commit = active_commit()
    if not commit:
        return None
    origin = routes.signed_text(git, commit, ORIGIN_FILE, 4096)
    if origin is None:
        return None
    tag = active_version()
    if not release_version(tag):
        raise UpdateError("The installed BrOS update origin has no stable release identity. Use a signed update drive.")
    pin = f"refs/hyprbro/origin/{commit}"
    archived = git("rev-parse", "--verify", pin, check=False).stdout.strip()
    oid = current.get("tag_object") if current.get("commit") == commit else None
    if not oid:
        oid = archived or current_tag_object(commit) or git("rev-parse", "--verify", f"refs/tags/{tag}",
                                                            check=False).stdout.strip()
    # Reading a preference must not create a trust file or change Git refs.
    verify_origin_tag(commit, tag, oid, enroll=archive)
    if archive and archived != oid:
        git("update-ref", pin, oid)
    return signed_origin(origin)


def update_source(config):
    return config["source"] or installed_origin() or ""


def release_source_migration(reader, commit):
    return signed_source_migration(routes.signed_text(reader, commit, SOURCE_MIGRATION_FILE, SOURCE_MIGRATION_LIMIT))


def prepare_source_migration(candidate):
    move = candidate["source_move"]
    config = defaults()
    if config.get("source_override") or config["source"] != move["from"]:
        return None
    identity = routes.identity(candidate)
    # The release selected for this update was authenticated before this
    # point. Retain its tag independently of the next offer or route.
    git("update-ref", f"refs/hyprbro/origin/{identity['commit']}", identity["tag_object"])
    return {"release": identity, "prior": config.get("source_managed_by")}


def settle_source_migration(record):
    """Finish an already committed apply or undo without consulting a host."""
    work = record.get("source_migration_pending")
    if not work:
        return
    current = record["current"]
    if (record.get("pending") or current["id"] != active_id() or current["commit"] != active_commit()
            or current["commit"] != local_head()):
        raise UpdateError("The update source move does not match the installed release. Finish recovery before checking for updates.")
    receipt, undo = work["receipt"], work["undo"]
    identity = receipt["release"]
    routes.validate_identity(identity, release_version)
    commit = identity["commit"]
    if not undo and commit != current["commit"]:
        raise UpdateError("The update source move belongs to a different release.")
    verify_origin_tag(commit, identity["tag"], identity["tag_object"])
    move = release_source_migration(git, commit)
    if not move:
        raise UpdateError("The signed update no longer contains its source move.")

    before, after = ("to", "from") if undo else ("from", "to")
    owner_before, owner_after = (commit, receipt["prior"]) if undo else (receipt["prior"], commit)
    config = defaults()
    changed = not config.get("source_override") and (config["source"], config.get("source_managed_by")) == (
        move[before], owner_before)
    if changed:
        config["source"] = move[after]
        if owner_after is None:
            config.pop("source_managed_by", None)
        else:
            config["source_managed_by"] = owner_after
        save(CONFIG / "config.json", config)
    # A power loss after the config write retries with the destination pair.
    settled = changed or (not config.get("source_override")
                           and (config["source"], config.get("source_managed_by")) == (move[after], owner_after))
    if not undo and settled:
        current["source_migration"] = receipt
    record.pop("source_migration_pending")
    save(RECORD, record)
    if settled:
        STATUS.unlink(missing_ok=True)
        action = "restored" if undo else "moved"
        print(f"BrOS update source {action} from {move[before]} to {move[after]}.", flush=True)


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
    result = RELEASE_TAG.fullmatch(ref)
    return tuple(map(int, result.groups())) if result else ()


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


SCREEN = update_notes.Screen([])  # What a terminal shows while an update runs. Blank until there are notes.


def keep_notes(candidate, installed):
    """Keep what this update brings where Studio reads it. Returns those notes, newest first."""
    notes = update_notes.between(candidate.get("release_notes") or {}, installed, candidate.get("tag"), release_version)
    with suppress(OSError):
        update_notes.keep(candidate.get("tag"), notes)
    return notes


def link_objects(sandbox):
    path = git("rev-parse", "--path-format=absolute", "--git-path", "objects", check=False)
    objects = path.stdout.removesuffix("\n")
    if path.returncode or "\n" in objects or "\r" in objects or not Path(objects).is_absolute():
        return None
    alternate = sandbox / "objects/info/alternates"
    alternate.write_bytes(os.fsencode(objects) + b"\n")
    return alternate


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
    alternate = link_objects(sandbox)
    if not alternate:
        return None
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


def require_trust(*, enroll=True):
    if enroll:
        seed_trust()
    if not TRUST.is_file():
        raise UpdateError("No BrOS release signing key is trusted. Get the public key directly from the release maintainer.")


def verify_candidate(fetched, oid, tag, ref=REF):
    if fetched("rev-parse", "--verify", ref).stdout.strip() != oid:
        raise UpdateError("The update ref changed during the check. Try again.")
    if (fetched("cat-file", "-t", ref).stdout.strip() != "tag"
            or int(fetched("cat-file", "-s", ref).stdout) > 128 * 1024):
        raise UpdateError(f"{tag} is not a bounded annotated release tag.")
    obj = fetched("cat-file", "tag", ref).stdout
    headers = obj.split("\n\n", 1)[0].splitlines()
    if f"tag {tag}" not in headers or "type commit" not in headers:
        raise UpdateError(f"{tag} is not an annotated release tag for that version.")
    try:
        fetched("-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={TRUST}",
                "verify-tag", ref)
    except subprocess.CalledProcessError as exc:
        raise UpdateError(f"{tag} has no valid signature from the trusted BrOS signing key. Nothing was installed.") from exc
    try:
        blob = f"{ref}^{{commit}}:VERSION"
        if int(fetched("cat-file", "-s", blob).stdout) > 4096:
            raise UpdateError(f"{tag} has an oversized VERSION file.")
        version = fetched("show", blob).stdout.split()
    except subprocess.CalledProcessError as exc:
        raise UpdateError(f"{tag} has no VERSION file in its signed tree.") from exc
    if not version or tag != f"v{version[0]}":
        raise UpdateError(f"{tag} does not match the signed tree's VERSION file.")
    contents = fetched("for-each-ref", "--format=%(contents)%00%(contents:signature)", ref).stdout
    message, _, signature = contents.removesuffix("\n").rpartition("\0")
    note = safe_text(message.removesuffix(signature))
    commit = fetched("rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()
    route = routes.declaration(routes.signed_text(fetched, commit, routes.PATH, routes.LIMIT), tag, release_version)
    display = routes.signed_text(fetched, commit, DISPLAY_NAMES_FILE, DISPLAY_NAMES_LIMIT)
    name = display_name(tag, parse_display_names(display) if display is not None else {})
    origin = signed_origin(routes.signed_text(fetched, commit, ORIGIN_FILE, 4096))
    move = release_source_migration(fetched, commit)
    if move and origin != move["to"]:
        raise UpdateError(f"{tag} does not set its signed update origin to the source move's destination.")
    manifest = package_manifest(fetched, commit)
    notes = historical_notes(fetched, commit, tag)
    if note:
        notes[tag] = note
    return {"tag": tag, "commit": commit, "notes": note, "release_notes": notes,
            "summary": note.split("\n", 1)[0][:180], "unsigned_edge": False,
            "packages": manifest, "tag_object": oid, "route": route, "display_name": name,
            "source_move": move}


def import_candidate(candidate, sandbox, destination=REF):
    commit, current = candidate["commit"], active_commit()
    if commit != current:
        # Even the local import only needs the active base. Never negotiate
        # from a private branch or move a route's candidate during a check.
        tips = (f"--negotiation-tip={current}",) if current else ()
        git("-c", "protocol.file.allow=always", "fetch", "--quiet", "--update-shallow",
            "--no-tags", "--no-write-fetch-head", *tips, "--", sandbox, f"+{REF}:{destination}")
        if (git("rev-parse", "--verify", destination).stdout.strip() != candidate["tag_object"]
                or git("rev-parse", "--verify", f"{destination}^{{commit}}").stdout.strip() != commit):
            raise UpdateError("Git did not import the verified update commit.")


def available(config, target=None, import_commit=False, *, waypoint=None, measurement=None):
    source = update_source(config)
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
        if waypoint is not None and oid != waypoint["tag_object"]:
            raise UpdateError(f"BrOS {tag} differs from the signed waypoint. "
                              "Get the update and its waypoint from the same BrOS source.")
        expected = os.environ.get("BROS_CHECKED_OID") if import_commit and not waypoint else None
        if expected and expected != oid:
            raise UpdateError("The release changed. Check for updates again.")
        # Keep one verified offer reachable in the installed object store.
        # Always verify again in the isolated repository, even on a cache hit.
        retained = git("rev-parse", "--verify", CHECKED, check=False).stdout.strip() == oid
        if retained:
            retained = bool(link_objects(sandbox))
        base = None if retained else reuse_installed_base(installed_tag_oid, sandbox)
        if retained or (base and oid == installed_tag_oid):
            remote_git("update-ref", REF, oid, sandbox=sandbox)
        else:
            if expected:
                raise UpdateError("The checked release changed or is no longer saved. Check for updates again.")
            # Git otherwise advertises all references from alternates even with --negotiation-tip.
            negotiation = (f"--negotiation-tip={base}",) if base else ()
            transfer("-c", "core.alternateRefsCommand=true", "fetch", "--quiet", "--no-tags", "--depth=1",
                     "--no-write-fetch-head", *negotiation, "--", source, f"{ref}:{REF}",
                     sandbox=sandbox, local=local, downloading=True)

        def fetched(*args, **kwargs):
            return remote_git(*args, sandbox=sandbox, **kwargs)

        candidate = verify_candidate(fetched, oid, tag)
        if waypoint is not None and routes.identity(candidate) != waypoint:
            raise UpdateError(f"The public BrOS {tag} does not match the signed waypoint.")
        if retained:
            if import_commit and candidate["commit"] != active_commit():
                git("update-ref", REF, oid)
        else:
            import_candidate(candidate, sandbox, REF if import_commit else CHECKED)
        # Older updaters can display this after undo. Never authorize from JSON.
        identity = [source, ref, oid, hashlib.sha256(TRUST.read_bytes()).hexdigest()]
        save(STATE / "verified.json", {"identity": identity, "candidate": candidate})
        if measurement is not None:
            measurement.update(bytes=0, tag_object=oid)
        return candidate


def media_candidate(config, *, waypoint=None):
    installed = release_version(active_version())
    with media.newest_bundles(release_version, installed, requested=waypoint and waypoint["tag"]) as bundles, ExitStack() as selected:
        if not bundles:
            return None
        require_trust()
        STATE.mkdir(parents=True, exist_ok=True)
        tag = bundles[0].tag
        print(f"Checking BrOS {tag} on the update drive…", flush=True)
        candidate, refusal = None, None
        for bundle in bundles:
            with ExitStack() as trial:
                sandbox = Path(trial.enter_context(tempfile.TemporaryDirectory(prefix="media-git-", dir=STATE)))

                def fetched(*args, **kwargs):
                    return remote_git(*args, sandbox=sandbox, **kwargs)

                try:
                    fetched("init", "--bare", "--template=", "--object-format=sha1", "-q")
                    oid = media.import_bundle(bundle, fetched, REF, state=STATE)
                    verified = verify_candidate(fetched, oid, tag)
                except (media.MediaError, UpdateError, ValueError) as exc:
                    refusal = str(exc)
                    continue
                except subprocess.SubprocessError:
                    refusal = "BrOS couldn't verify the signed release on the update drive."
                    continue
                if candidate and oid != candidate["tag_object"]:
                    raise UpdateError(f"Two different signed releases named {tag} are on the update drives.")
                if candidate is None:
                    candidate, chosen = verified, sandbox
                    selected.callback(trial.pop_all().close)
        if candidate is None:
            raise UpdateError(f"BrOS {tag} on the update drive was refused. {refusal}")
        if waypoint is not None and routes.identity(candidate) != waypoint:
            raise UpdateError(f"BrOS {tag} on the drive differs from the signed waypoint. "
                              "Use the correct bundles for this route on your update drive.")
        if release_version(tag) == installed:
            installed_tag = read(RECORD, {}).get("current", {}).get("tag_object")
            if candidate["commit"] != active_commit() or installed_tag not in (None, candidate["tag_object"]):
                raise UpdateError(f"The signed {tag} on the update drive differs from the installed release.")
            return None
        import_candidate(candidate, chosen)
        print(f"Using verified BrOS {format_release(tag, candidate.get('display_name'))} from the update drive.",
              flush=True)
        return candidate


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
        result = run("nmcli", "-t", "-g", "METERED", "general", timeout=10, check=False, extra={"LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return False
    # A phone hotspot nobody marked is "yes (guessed)".
    return result.returncode == 0 and result.stdout.startswith("yes")


def active_version():
    path = RELEASE / "current/VERSION"
    version = path.read_text().split() if path.is_file() else []
    return f"v{version[0]}" if version else ""


def installed_display_name(tag):
    if not release_version(tag):
        return tag
    ident = active_id()
    root = RELEASE / ident if ident else ROOT
    # Recovery and status remain usable if the live copy of display metadata is damaged.
    try:
        return display_name(tag, load_display_names(root))
    except (OSError, ValueError):
        return tag.removeprefix("v")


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


def package_label(entry):
    """Human-readable labels only. Transactions use the signed names verbatim."""
    name = entry["name"]
    if name.startswith("cachyos-"):
        name = name.removeprefix("cachyos-").replace("-", " ")
    elif name.startswith("linux-cachyos"):
        name = "Linux kernel" + name.removeprefix("linux-cachyos").replace("-", " ").replace(" lts", " (long-term)")
    return f"{name} {entry['version']}"


def pending_packages(candidate):
    manifest = candidate.get("packages")
    return packages.needed(manifest) if manifest else []


def finish_forecast(candidate, *, desktop_only=False):
    """What this release will need when it is in, worked out from this PC before anything is installed."""
    old = active_commit()
    if not old or routes.required_waypoint(candidate, active_version(), release_version):
        return "full"
    manifest = git("show", f"{candidate['commit']}:core/update/fixed-release.json", check=False)
    generation = manifest.returncode == 0 and '"minimum_base"' in manifest.stdout
    if fixed_runtime_present():
        desktop_only = desktop_only or not generation
    elif candidate.get("packages") and pending_packages(candidate):
        return "full"
    return finish_update.able(finish_update.forecast(git, old, candidate["commit"], desktop_only=desktop_only))


def report(config, quiet):
    if not quiet:
        print(f"Checking the {config['channel']} update channel…", flush=True)
    source = config["source"]
    try:
        source = update_source(config)
        measurement = {}
        candidate = available(config, measurement=measurement)
        latest = newer(candidate, config)
        waypoint = routes.required_waypoint(candidate, active_version(), release_version) if latest else None
        current = candidate["commit"] == active_commit()
        wanted = pending_packages(candidate) if current or latest else []
        has_update = latest or bool(wanted)
        notes = keep_notes(candidate, active_version()) if latest else []
        # A route can fetch additional releases that this check never saw.
        size = measurement.get("bytes")
        if not has_update or waypoint or type(size) is not int or size < 0:
            size = None
        elif wanted:
            size += sum(item["size"] for _, item in packages.sources(candidate["packages"]) if "url" in item)
        graphics = app_graphics.offer(git, candidate["commit"]) if has_update else None
        if graphics and size is not None:
            size += graphics["bytes"]
        save(STATUS, {"source": source, "available": has_update, "checked_at": int(time.time()), "error": None,
                      "download_bytes": size, "checked_oid": measurement.get("tag_object"),
                      "tag": candidate["tag"] if has_update else None,
                      "display_name": candidate.get("display_name") if has_update else None,
                      "summary": candidate["summary"] if has_update else None,
                      "finish": finish_forecast(candidate) if has_update else None,
                      "graphics": graphics["note"] if graphics else None,
                      "packages": [package_label(entry) for entry in wanted]})
    except NoStableReleases as exc:
        save(STATUS, {"source": source, "available": False, "checked_at": int(time.time()), "error": None,
                      "tag": None, "summary": None, "notice": str(exc)})
        if not quiet:
            print(exc)
        return
    except (UpdateError, packages.PackageError, ValueError) as exc:
        # A background check that missed the network does not take back the release it knew about.
        if not (quiet and read(STATUS, {}).get("available")):
            save(STATUS, {"source": source, "available": False, "checked_at": int(time.time()), "error": str(exc),
                          "tag": None, "summary": None})
        raise
    if not quiet:
        if has_update:
            label = format_release(candidate["tag"], candidate.get("display_name")) if candidate["tag"] else candidate["commit"][:12]
            print(f"Update available: {label}")
            if waypoint:
                print(f"Required intermediate release: {waypoint['tag']}. Run bro update to install the route.")
            if notes:
                print("\n" + "\n\n".join(block["text"] for block in notes))
            for entry in wanted:
                print(f"System package: {package_label(entry)}")
            if graphics:
                print(graphics["note"])
            print(finish_update.offered(read(STATUS, {})["finish"]))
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
    source = update_source(config) or PUBLIC_STABLE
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
            if network.returncode or len(fields) != 2 or fields[0] != "full" or not fields[1].startswith("no"):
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
        git("switch", "--quiet", "--no-guess", "--", branch, capture=False)
    else:
        git("switch", "--quiet", "--detach", commit, capture=False)


def shell(tree, program, *args, extra=None, capture=False, no_new_privs=False, undo_system=None):
    env = INSTALL_ENV | {"HYPRBRO_ROOT": str(tree), "HYPRBRO_REPO": str(REPO), "HYPRBRO_ONLY": "",
                         "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1"}
    command = (tree / "bin/bro", program, *args)
    if no_new_privs or undo_system:
        env["HYPRBRO_UPDATE_SUDO"] = None
        env["GIT_ALLOW_PROTOCOL"] = ""
    if undo_system:
        number, *proof = undo_system
        # Saved builds can only be the previous release's own while this
        # system takes its modules from the compositor package.
        env["BROS_UNDO_PACKAGED_NOW"] = "1" if any(Path("/usr/lib/bros-halfpipe").glob("*/manifest")) else None
        environment = {k: v for k, v in (os.environ | env | (extra or {})).items() if v is not None}
        # The previous installer needs the previous system's compiler, headers
        # and compositor, which the running system no longer has. The installed
        # verifier checks the checkpoint and shows its /usr to an unprivileged
        # child only; that child alone reads the arguments and environment.
        return subprocess.run(["sudo", "-n", FIXED_RECOVERY, "stage-desktop", *proof, number,
                               ROOT / "core/lib/update_undo.py"],
                              input=json.dumps([list(map(str, command)), environment]),
                              text=True, encoding="utf-8", errors="replace", capture_output=True, check=True)
    if no_new_privs:
        command = ("/usr/bin/setpriv", "--no-new-privs", "--", *command)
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
    extra = {"HYPRBRO_ACTIVATE_RELEASE": active_id(), "HYPRBRO_UPDATE_COMPONENT_CONTROLLER": "1",
             "HYPRBRO_UPDATE_WAITS_FOR_SERVICES": "1", "BROS_UPDATE_FINISH": "1"}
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
    with SCREEN.asking():
        authorized = run(*command, capture=False, check=False, extra=extra).returncode == 0
    if not authorized:
        raise UpdateError("Administrator authorization failed.")
    # Snapper can trigger a boot-menu refresh before package work begins.
    # Drop In alone leaves the startup record without this helper or its Snapper hook.
    # The update binds the partition again as root either way.
    guard = Path("/usr/local/lib/hyprbro/boot_identity.py")
    if guard.exists() and not os.environ.get("HYPRBRO_TEST_SANDBOX"):
        import boot_identity
        try:
            with SCREEN.asking():
                boot_identity.offer(askpass=ROOT / "core/update/askpass" if os.environ.get("HYPRBRO_NO_LIVE") != "1" else None)
        except (OSError, EOFError, ValueError) as exc:
            raise UpdateError(str(exc)) from exc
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


def check_desktop_hooks(previous, proposed, components, *, workbench=False):
    for component in components:
        hook = f"{component}/hooks/install-root"
        # Top Shelf's Bluetooth and controller helpers are independent of the user hook.
        if workbench and component == "topshelf":
            continue
        if os.access(previous / hook, os.X_OK) != os.access(proposed / hook, os.X_OK):
            raise UpdateError(f"This release needs a full system update for {component}. "
                              "Your release is unchanged. Ask the BrOS maintainer for a complete release.")


WORKBENCH_FEATURES = {
    "core": {"cups": "Printing", "cups-filters": "Print filters", "python-pycups": "Printer controls",
             "ipp-usb": "Driverless USB printing"},
    "apps": {"flatpak": "Installing apps"},
}


def check_tree(tree, components, *, check_version=True, check_dependencies=True, workbench=False):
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
                if workbench and deps.returncode == 127:
                    missing = deps.stdout.splitlines()
                    features = WORKBENCH_FEATURES.get(comp, {})
                    if missing and all(pkg in features for pkg in missing):
                        for pkg in missing:
                            print(f"{features[pkg]} needs the {pkg} package. The desktop can still update.", flush=True)
                        continue
                if deps.returncode:
                    raise UpdateError(f"System prerequisites for {comp} need attention: {safe_text(deps.stdout) or 'Pacman check failed'}.")


def check_hyprland(tree):
    tested = next((line.split()[1] for line in (tree / "core/pin/versions.lock").read_text().splitlines()
                   if line.startswith("hyprland ") and len(line.split()) > 1), None)
    found = roles.provider("compositor")
    if not found:
        raise UpdateError(f"This release supports Hyprland {tested or '(unspecified)'}. "
                          "This machine has no package providing the compositor (hyprland or bros-halfpipe). "
                          "Use a release for this system.")
    installed = roles.upstream(found.provided)
    if not tested or installed != tested:
        who = f" (package {found.name})" if found.house else ""
        raise UpdateError(f"This release supports Hyprland {tested or '(unspecified)'}. "
                          f"This machine has {installed or '(unknown)'}{who}. Use a release for this system.")


def ready(*, leaving_edge=False):
    ident, commit = active_id(), active_commit()
    if commit and not leaving_edge and local_head() != commit:
        repaired = repair_release_pointer(ident, commit)
        if repaired:
            return repaired, repaired
    if not commit or (not leaving_edge and local_head() != commit):
        raise UpdateError("The checkout does not match the installed release. Run bro update status and share it with BrOS support.")
    if git("status", "--porcelain", "--untracked-files=all").stdout:
        raise UpdateError("The checkout has local edits or untracked files. Save your work before updating.")
    return ident, commit


def verify_release_snapshot(commit):
    """Check the source files in an already-built snapshot against its signed tree."""
    tree = RELEASE / commit
    if tree.resolve() != tree or not tree.is_dir():
        raise UpdateError("The recorded release directory is missing or has moved.")
    marker = tree / ".hyprbro-release"
    if marker.is_symlink() or not marker.is_file() or f"commit={commit}" not in marker.read_text().splitlines():
        raise UpdateError("The staged release marker does not match the recorded commit.")
    command = ["git", "-C", str(REPO), *GIT_RULES, "archive", commit, "--",
               *pathspec(lambda *args: git(*args).stdout, commit)]
    with subprocess.Popen(command, env=os.environ | {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1"},
                          stdout=subprocess.PIPE) as archive:
        try:
            with tarfile.open(fileobj=archive.stdout, mode="r|") as stream:
                for entry in stream:
                    path = tree / entry.name
                    if not path.is_relative_to(tree) or path.parent.resolve() != path.parent:
                        raise UpdateError(f"The staged release path changed: {entry.name}")
                    if entry.isdir():
                        verified = not path.is_symlink() and path.is_dir()
                    elif entry.issym():
                        verified = path.is_symlink() and os.readlink(path) == entry.linkname
                    elif entry.isfile() and not path.is_symlink() and path.is_file():
                        with path.open("rb") as installed, stream.extractfile(entry) as signed:
                            verified = (bool(path.stat().st_mode & 0o111) == bool(entry.mode & 0o111)
                                        and hashlib.file_digest(installed, "sha256").digest()
                                        == hashlib.file_digest(signed, "sha256").digest())
                    else:
                        verified = False
                    if not verified:
                        raise UpdateError(f"The staged release differs from the signed source at {entry.name}.")
        except BaseException:
            archive.kill()
            raise
        if archive.wait():
            raise UpdateError("The locally verified release tree could not be read.")


def repair_release_pointer(ident, old_commit, *, proof=None):
    record = read(RECORD, {})
    current, previous = record.get("current", {}), record.get("previous", {})
    commit, tag, tag_object = (current.get(key, "") for key in ("commit", "tag", "tag_object"))
    if (record.get("pending") or record.get("component_activation") or current.get("fixed_desktop")
            or current.get("unsigned_edge") or current.get("workbench") or current.get("local_edge")
            or previous.get("id") != ident or previous.get("commit") != old_commit
            or not re.fullmatch(r"[0-9a-f]{40}", commit or "") or commit != local_head()
            or current.get("id") != commit or not release_version(tag or "")):
        return None
    try:
        if git("status", "--porcelain", "--untracked-files=all").stdout:
            raise UpdateError("The checkout has local changes.")
        if not tag_object:
            for ref in (f"refs/hyprbro/fixed-baseline/{commit}", f"refs/tags/{tag}", REF):
                result = git("rev-parse", "--verify", ref, check=False)
                if result.returncode == 0:
                    found = result.stdout.strip()
                    if git("rev-parse", "--verify", f"{found}^{{commit}}", check=False).stdout.strip() == commit:
                        tag_object = found
                        break
        if not re.fullmatch(r"[0-9a-f]{40}", tag_object or ""):
            raise UpdateError("The signed update tag is missing from the checkout.")
        header = git("cat-file", "tag", tag_object).stdout.split("\n\n", 1)[0].splitlines()
        if header[:3] != [f"object {commit}", "type commit", f"tag {tag}"] or not TRUST.is_file():
            raise UpdateError("The local tag does not match the recorded release.")
        git("-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={TRUST}", "verify-tag", tag_object)
        version = git("show", f"{commit}:VERSION").stdout.split()
        if not version or f"v{version[0]}" != tag:
            raise UpdateError("The signed release version differs from its tag.")
        verify_release_snapshot(commit)
        if proof is None:
            with sudo_ticket():
                fixed_recovery("verify-active", old_commit, commit, tag)
        elif proof.get("uid") != os.getuid() or (proof.get("predecessor"), proof.get("commit"), proof.get("tag")) != (
                old_commit, commit, tag):
            raise UpdateError("The boot recovery proof does not match the interrupted switch.")
        # Repeat the identity checks under the existing updater lock before
        # changing anything. No checkout, packages or saved records are edited.
        if read(RECORD, {}) != record or active_id() != ident or local_head() != commit:
            raise UpdateError("The installed release changed during verification.")
        if proof is None:
            flip(commit, commit)
        else:
            switch_promotion_pointer(commit)
            write(RELEASE / "previous", ident + "\n")
        flush_desktop()
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError, UpdateError) as error:
        raise UpdateError(f"BrOS couldn't verify the interrupted release switch: {error} "
                          "Run bro update status and share it with BrOS support.") from error
    print(f"BrOS finished switching the desktop to {tag}.", flush=True)
    return commit


def restore_previous_shortcuts(tree):
    if not (tree / "hypr/config/shortcut-editions.json").exists():
        import shortcut_migrate
        try:
            shortcut_migrate.restore_legacy(shortcut_migrate.Paths())
        except shortcut_migrate.MigrateError as exc:
            raise UpdateError(f"Could not restore your previous shortcuts: {exc}") from exc


def picker_personal(path):
    # The old installer replaces an unrecorded file and uninstalls an
    # identical one. It treats a non-owning row as a personal edit.
    rows = [r for r in manifest_rows("core") if r[2] != str(path)]
    rows.append(("personal", "keep", str(path)))
    write(manifest_path("core"), "".join("\t".join(row) + "\n" for row in rows))


def picker_move(src, dst):
    # RENAME_NOREPLACE works for directories and dangling links too.
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.renameat2(-100, os.fsencode(src), -100, os.fsencode(dst), 1):
        raise OSError(ctypes.get_errno(), f"Could not move {src} to {dst} without replacing a file.")


def restore_picker_offer():
    journal = STATE / "picker-offer.json"
    record = read(journal, None)
    if record is None:
        return
    policy = Path(record["path"])
    if (policy.name != "xdph.conf" or not under_home(policy)
            or str(policy.parent.resolve(strict=True)) != record["parent"]
            or not re.fullmatch("[0-9a-f]{32}", record["id"])):
        raise ValueError("The portal configuration folder changed during Undo.")
    _test_fence(policy)
    offer = policy.with_name("xdph.conf.hyprbro-new")
    folder = offer.parent / (".bros-picker-" + record["id"])
    saved, candidate = folder / "saved", folder / "offered"
    if folder.is_symlink():
        raise ValueError("The screen picker recovery folder changed.")
    if os.path.lexists(saved):
        if os.path.lexists(offer):
            picker_move(offer, candidate)
        picker_move(saved, offer)
    if os.path.lexists(candidate):
        if (stat.S_ISREG(candidate.lstat().st_mode)
                and hashlib.sha256(candidate.read_bytes()).hexdigest() == record["sha"]):
            candidate.unlink()
        else:
            print(f"Kept a newer portal file at {candidate}.")
    if "mode" in record:
        # Old bro_put chmods an identical base and takes ownership even
        # when it was the user's file. Only restore that exact inode.
        picker_personal(policy)
        if not policy.is_symlink() and policy.is_file():
            fd = os.open(policy, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                st = os.fstat(fd)
                if [st.st_dev, st.st_ino] == record["file"]:
                    os.fchmod(fd, record["mode"])
            finally:
                os.close(fd)
    with suppress(OSError):
        folder.rmdir()
    journal.unlink()


@contextmanager
def picker_offer(tree, components):
    # Complete an interrupted install before retries or a recovery reinstall.
    restore_picker_offer()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
    policy = Path(os.environ.get("HYPRBRO_HYPR") or config / "hypr") / "xdph.conf"
    offer = policy.with_name("xdph.conf.hyprbro-new")
    legacy = tree / "hypr/xdph.conf"
    env = Path(os.environ.get("HYPRBRO_CONFIG") or config / "hyprbro") / "env"
    if ("core" not in components or (tree / "core/session/bros-share-picker").is_file()
            or not legacy.is_file() or not os.path.lexists(policy) or not under_home(policy)
            or (env.is_file() and b"adopted=1" in env.read_bytes().splitlines())):
        yield
        return
    _test_fence(policy)
    owner = next((sha for sha, kind, name in reversed(manifest_rows("core")) if name == str(policy)), None)
    if policy.exists() and not policy.is_file():
        raise ValueError(f"The older desktop cannot read {policy} as a regular file.")
    current = None if policy.is_symlink() else hashlib.sha256(policy.read_bytes()).hexdigest()
    if current and current == owner:
        yield
        return
    if not owner or owner == "-" or policy.is_symlink():
        picker_personal(policy)
    token = uuid4().hex
    record = dict(id=token, path=str(policy), parent=str(policy.parent.resolve()),
                  sha=hashlib.sha256(legacy.read_bytes()).hexdigest())
    if current == record["sha"]:
        st = policy.lstat()
        record.update(mode=stat.S_IMODE(st.st_mode), file=[st.st_dev, st.st_ino])
    if "mode" not in record and not os.path.lexists(offer):
        yield
        return
    # Leave the active policy in place. Only an old installer with an
    # existing sidecar needs a private spot for the old file on that disk.
    folder = offer.parent / (".bros-picker-" + token)
    folder.mkdir(mode=0o700)
    save(STATE / "picker-offer.json", record)
    try:
        if os.path.lexists(offer):
            picker_move(offer, folder / "saved")
        yield
    finally:
        restore_picker_offer()


def install(ident, components, *, user_only=False, extra=None, **options):
    with picker_offer(RELEASE / ident, components):
        shell(RELEASE / ident, "install", "--restart", "--no-root" if user_only else "--force-root", "--no-packages", "--yes",
              "--only", ",".join(components), extra=extra, no_new_privs=user_only and fixed_runtime_present(), **options)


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
                    SCREEN.mention("Finishing the system package transaction before recovering BrOS…")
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


def live_services():
    return not any(os.environ.get(key) == "1" for key in ("HYPRBRO_NO_LIVE", "HYPRBRO_NO_SYSTEMCTL", "HYPRBRO_DRY_RUN"))


def user_systemctl(*args):
    # The user manager may already be gone during recovery. A failed stop or
    # reload must not strand rollback, and an absent unit is normal on retry.
    with suppress(OSError, subprocess.TimeoutExpired):
        run("systemctl", "--user", "--no-ask-password", *args, check=False, timeout=5)


def found_before():
    """Paths the newer hooks found in place, identical and unrecorded. They belong to the release before."""
    with suppress(OSError, UnicodeError):
        if FOUND.stat().st_size <= 1 << 20:
            return {name for name in FOUND.read_text().splitlines() if under_home(Path(name))}
    return set()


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
    live = units and live_services()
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


def pack_desktop_tag(candidate, target, *, repo=None):
    repo = repo or REPO
    tag, commit, tag_object = (candidate.get(key) for key in ("tag", "commit", "tag_object"))
    sha1 = re.compile(r"[0-9a-f]{40}")
    if not (tag and release_version(tag) and commit and sha1.fullmatch(commit)
            and tag_object and sha1.fullmatch(tag_object)):
        raise UpdateError("This frozen system needs a locally verifiable Stable release tag.")
    listed = git("rev-list", "--objects", "--no-object-names", "--no-walk", commit, repo=repo).stdout
    if len(listed) > 8 * 1024**2 or not all(sha1.fullmatch(oid) for oid in listed.splitlines()):
        raise UpdateError("The Stable release object list exceeds the verifier's limits.")
    # Ask Git for the packed size so a full disk is reported before the write.
    usage = git("rev-list", "--disk-usage", "--objects", "--no-walk", commit, check=False, repo=repo)
    if usage.returncode == 0 and usage.stdout.strip().isdecimal():
        if shutil.disk_usage(target.parent).free < int(usage.stdout) + SPACE_MARGIN:
            raise UpdateError(NO_SPACE_TO_PREPARE)
    # The transport is depth one. Pack the annotated tag, commit and tree
    # without requiring or exporting any other history or refs.
    with tempfile.TemporaryFile() as objects, target.open("xb") as bundle:
        objects.write(f"{tag_object}\n{listed}".encode())
        objects.seek(0)
        bundle.write(f"# v2 git bundle\n{tag_object} refs/tags/{tag}\n\n".encode())
        with subprocess.Popen(["git", "-C", repo, *GIT_RULES, "pack-objects", "--stdout", "--quiet"],
                              stdin=objects, stdout=subprocess.PIPE,
                              env=os.environ | {"GIT_NO_REPLACE_OBJECTS": "1"}) as pack:
            try:
                remaining = STAGED_PACK_CEILING - bundle.tell()
                while chunk := pack.stdout.read(min(remaining + 1, 1024**2)):
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise UpdateError("The Stable release is larger than BrOS will prepare for the installed verifier.")
                    try:
                        bundle.write(chunk)
                    except OSError as exc:
                        if exc.errno == errno.ENOSPC:
                            raise UpdateError(NO_SPACE_TO_PREPARE) from exc
                        raise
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


def verifier_output(process):
    for line in process.stdout:
        if not line.startswith("BROS_STARTUP "):
            yield line
            continue
        import boot_identity
        message, token = json.loads(line.removeprefix("BROS_STARTUP "))
        dialog = ROOT / "core/update/askpass" if os.environ.get("HYPRBRO_NO_LIVE") != "1" else None
        with SCREEN.asking():
            consent = re.fullmatch("[0-9a-f]{64}", token) and boot_identity.confirm(message, dialog)
        process.stdin.write((token if consent else "cancel") + "\n")
        process.stdin.flush()


def desktop_verdict(command, extra):
    with tempfile.TemporaryFile(dir=STATE, mode="w+", encoding="utf-8") as errors:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                              text=True, encoding="utf-8", errors="replace", env=os.environ | (extra or {})) as process:
            output = "".join(verifier_output(process))
        errors.seek(0)
        return subprocess.CompletedProcess(command, process.returncode, output, errors.read())


def authorize_fixed_desktop(candidate, previous):
    with tempfile.TemporaryDirectory(prefix="fixed-desktop-", dir=STATE) as stage:
        pack_desktop_tag(candidate, Path(stage) / "release.bundle")
        command, extra = verifier_command(candidate, stage, "--authorize-desktop", previous)
        (Path(stage) / "startup-review").touch()
        with SCREEN.asking():
            result = desktop_verdict(command, extra)
        if result.returncode:
            raise UpdateError(safe_text(result.stderr) or "The installed verifier refused this release.")
        output = result.stdout.splitlines()
        number = output[-1].strip() if output else ""
        if not re.fullmatch(r"[1-9][0-9]{0,9}", number):
            raise UpdateError("The installed verifier did not return a Snapper root checkpoint.")
        for line in output[:-1]:
            SCREEN.mention(safe_text(line))
        print(f"Saved Snapper root snapshot #{number}.", flush=True)
        return number


@contextmanager
def authorize_generation(candidate, predecessor, *, offline=False):
    with (tempfile.TemporaryDirectory(prefix="fixed-system-", dir=STATE) as stage,
          tempfile.TemporaryFile(dir=STATE, mode="w+", encoding="utf-8") as errors):
        pack_desktop_tag(candidate, Path(stage) / "release.bundle")
        if offline:
            (Path(stage) / "offline").touch()
        (Path(stage) / "startup-review").touch()
        command, extra = verifier_command(candidate, stage, "--apply-generation", predecessor)
        env = os.environ | (extra or {})
        with (ExitStack() as password,
              subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                               text=True, encoding="utf-8", errors="replace", env=env) as process):
            password.enter_context(SCREEN.asking())
            checkpoint, started = None, False
            try:
                for line in verifier_output(process):
                    if not started:
                        password.close()
                        SCREEN.step("Installing the system…")
                    started = True
                    checkpoint = re.fullmatch(r"BROS_CHECKPOINT ([1-9][0-9]{0,9})\n", line)
                    if checkpoint:
                        break
                    if message := safe_text(line):
                        SCREEN.mention(message)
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
                    detail = safe_text(errors.read())
                    # Sudo has the last word only when it never started the helper: a wrong or canceled password.
                    if status == 1 and not started and detail.rpartition("\n")[2].startswith("sudo: "):
                        raise UpdateError("Administrator authorization failed.")
                    kind = UpdateError if status == 4 and checkpoint is None else SystemRecoveryRequired
                    raise kind(detail or "The installed verifier refused this release.")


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


def fixed_undo_record(candidate, pending, snapshots):
    # The release this goes back to reads the whole file. Keep one full copy of
    # the destination while the transaction is open. BrOS keeps one release
    # to go back to, so nothing older than the destination is carried.
    destination = {key: value for key, value in candidate.items() if key not in ("restore_previous", "history")}
    current = {key: value for key, value in destination.items() if key != "managed"}
    record = {"current": current, "pending": pending | {"old": destination}, "snapshots": snapshots}
    if len(json.dumps(record, ensure_ascii=True, separators=(",", ":"))) + 1 > RECORD_LIMIT:
        raise UpdateError("This undo record is too large for the previous BrOS release. "
                          "Nothing was rolled back. Contact BrOS support.")
    return record


def after_failed_apply(record, commit):
    return bool(commit and (record.get("failed_attempt") or {}).get("from") == commit)


def undo_candidate(record, old_commit, user_only, requested=None):
    """Name the one retained release, never resolve a rollback through the network."""
    candidate, current = record.get("previous"), record.get("current", {})
    forward = "bro dev daily" if user_only else "bro update"
    if not candidate and old_commit and record.get("undone") == old_commit and current.get("commit") == old_commit:
        raise UpdateError("BrOS keeps one release to go back to, and you've already gone back to it. "
                          f"To move forward again, run {forward}.")
    if current.get("commit") != old_commit:
        raise UpdateError("There is no recorded update to undo for this release.")
    kept = (candidate or {}).get("tag") or ""
    installed = current.get("tag") or ""
    if user_only and (requested is not None or after_failed_apply(record, old_commit)):
        previous = (candidate or {}).get("commit") or ""
        if not current.get("workbench") or not OID.fullmatch(previous) or previous == old_commit:
            raise UpdateError("No earlier workbench desktop was kept. Run bro dev daily status.")
        if requested == previous:
            return candidate
        reason = ("The failed promotion already restored your workbench desktop." if requested is None
                  else "That commit is not the previous workbench desktop.")
        raise UpdateError(f"{reason} To go back one more step, run bro dev daily undo --to {previous}.")
    named = (not user_only and not current.get("local_edge") and not current.get("workbench")
             and not (candidate or {}).get("unsigned_edge") and release_version(kept) and release_version(installed))
    if requested is not None:
        if not named:
            raise UpdateError("There is no recorded BrOS release to go back to by name.")
        if requested not in (kept, kept[1:], kept.split(".", 1)[1]):
            raise UpdateError(f"BrOS can only go back to {kept}, the release it kept before {installed}. "
                              "To move forward, run bro update.")
    elif after_failed_apply(record, old_commit):
        restored = installed if release_version(installed) else "your previous desktop"
        message = (f"The last update didn't finish, and BrOS already put back {restored}, so there is nothing to undo. "
                   f"To try the update again, run {forward}.")
        if named:
            message += f" To go back to {kept} instead, run bro go back to {kept}."
        raise UpdateError(message)
    if not candidate:
        raise UpdateError("There is no recorded update to undo for this release.")
    return candidate


def confirm_undo(record, kept):
    """What the graphical question says. Without a finished update to go back from, it can name no release."""
    password = "BrOS asks for your administrator password."
    if record.get("pending") or not kept:
        return "Restore the previous BrOS release?", password
    return f"Go back to {kept}?", f"{takes(undo_seconds(record['previous']))} {password}".strip()


def confirm_named_undo(current, candidate, *, system):
    target = candidate["tag"]
    scope = "Your desktop, system packages and boot files return" if system else "Your desktop returns"
    message = (f"This puts back {target}, the release before {current['tag']}. {scope} to how "
               f"{'they were' if system else 'it was'} on {target}. Your documents, settings and Steam library "
               "stay in place. BrOS keeps no further release to go back to after this.")
    if system and (time_needed := takes(undo_seconds(candidate))):
        message += f" {time_needed}"
    question = f"Go back to {target}?"
    if sys.stdin.isatty():
        print(f"{message} {question} [y/N] ", end="", flush=True)
        approved = sys.stdin.readline().strip().lower() in {"y", "yes"}
    elif os.environ.get("HYPRBRO_NO_LIVE") != "1" and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        approved = run(ROOT / "core/update/askpass", "--confirm", question, message,
                       capture=False, check=False).returncode == 0
    else:
        raise UpdateError(f"Open a terminal on your BrOS desktop and run bro go back to {target} to confirm.")
    if not approved:
        raise UpdateError("Undo canceled. Your installed release is unchanged.")


def pending_old(old):
    """The recovery copy of the release being left: its files list, never its history."""
    return {key: value for key, value in old.items() if key not in ("restore_previous", "history")}


def finish_undo(record, old):
    """After going back, the record keeps nothing to go back to, and says so."""
    record["current"] = old
    record["undone"] = old["commit"]
    record.pop("failed_attempt", None)
    record.pop("previous", None)


def completed_record(new, old, previous, *, undo, package_only):
    """The record at rest after an apply. One release to go back to: `old`, with its own predecessor as a stub."""
    if package_only:
        return {"current": new, "previous": previous} if previous else {"current": new}
    if undo:
        new = {key: value for key, value in new.items() if key not in ("restore_previous", "history")}
        return {"current": new, "undone": new["commit"]}
    return {"current": new, "previous": old}


def shrink_record(record):
    # The record was trimmed when it was read. Write that now, before any
    # installer reads it from disk, so recovery never depends on a reader limit.
    text = json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n"
    try:
        size = RECORD.stat().st_size
    except FileNotFoundError:
        return
    if size > len(text.encode()):
        write(RECORD, text)


def undo_paths(installed, checkpoint, *, legacy=False):
    import update_undo

    require_component_names([name for name in installed if name != "core"])
    paths = update_undo.files(STATE.parent, CONFIG.parent)
    paths["previous"] = RELEASE / "previous"
    if legacy:
        import shortcut_migrate
        keys = shortcut_migrate.Paths()
        paths["shortcut-map"] = keys.overrides
        # Restoring only the modern manifest makes the unmodified older binds.lua
        # appear to be a personal edit when reinstalling the interrupted source.
        paths["shortcut-base"] = keys.binds
        paths["shortcut-return"] = keys.return_map
    for name in installed:
        paths[f"installed/{name}"] = STATE.parent / "installed" / name
        paths[f"installed/{name}.root"] = STATE.parent / "installed" / f"{name}.root"
        paths[f"dormant/{name}"] = dormant_path(name)
        paths[f"manifest/{name}"] = manifest_path(name)
    for name in checkpoint.targets:
        paths[name] = Path(name)
    return paths


PUTTING_BACK = "Putting the previous system back…"


def undo_seconds(old):
    """About how long going back to a kept release takes on this PC, or nothing when it cannot be told."""
    import update_undo

    with suppress(OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return update_undo.seconds(RELEASE / old["id"], installed_components())


def takes(seconds):
    if not seconds:
        return ""
    minutes = math.ceil(seconds / 60)
    return f"This takes about {minutes} minute{'s' if minutes > 1 else ''}."


def going_back(old, seconds=None):
    """The line a person reads first."""
    return f"Going back to {old.get('tag') or 'your previous BrOS release'}. {takes(seconds)}".strip()


def restore_undo_source(record):
    """Only the still-active newer system can abandon a staged desktop undo."""
    import update_undo

    pending = record["pending"]
    old, source = pending["old"], pending["fixed_undo"]
    number = pending["snapshot"]
    path = STATE / "undo-source.json"
    saved = read(path, {})
    original = saved["record"]
    current = original["current"]
    installed = saved["installed"]
    if (saved["snapshot"] != number or pending_old(original["previous"]) != old
            or source != {"commit": current["commit"], "tag": current["tag"]}
            or current["id"] != active_id() or active_commit() != current["commit"]
            or local_head() not in (current["commit"], old["commit"])
            or read(RECORD, {}) != record):
        raise ValueError("The desktop no longer matches the saved undo.")
    checkpoint = undo_checkpoint(old, source, number, installed)
    images = saved["images"]
    paths = undo_paths(installed, checkpoint, legacy="shortcut-map" in images)
    if local_head() != current["commit"]:
        checkout(current["commit"])
    update_undo.restore(HOME, paths, images)
    print(f"Putting the desktop files of {source['tag']} back…", flush=True)
    # Reinstall from the source even if the older hook failed before registration.
    install(current["id"], installed, user_only=True, capture=True)
    refresh(fixed_desktop=True)
    actual = update_undo.capture(HOME, paths)
    if update_undo.choice(actual) != update_undo.choice(images):
        raise ValueError("The desktop did not restore the same deck and cursor.")
    update_undo.restore(HOME, paths, images)
    if saved["checkpoint"] is not None:
        checkpoint.save(saved["checkpoint"])
    flush_desktop()
    fixed_recovery("verify-active", old["commit"], source["commit"], source["tag"])
    if (current["id"] != active_id() or active_commit() != local_head() or local_head() != current["commit"]
            or update_undo.capture(HOME, paths) != images or read(RECORD, {}) != record):
        raise ValueError("Could not confirm the saved BrOS desktop.")
    save(RECORD, original)
    if read(RECORD, {}) != original:
        raise ValueError("Could not confirm the saved update record.")
    path.unlink(missing_ok=True)


def resume_desktop_undo(record):
    """Recover the source unless the system switch has already started."""
    pending = record["pending"]
    old, source = pending["old"], pending["fixed_undo"]
    proof = (old["commit"], source["commit"], source["tag"])
    try:
        number = fixed_recovery("discover", *proof, optional=True)
        if number and number != pending["snapshot"]:
            raise ValueError("The active checkpoint changed.")
        if number:
            try:
                fixed_recovery("verify-active", *proof)
            except UpdateError:
                if pending["desktop_first"] != "prepared":
                    raise
            else:
                restore_undo_source(record)
                return False
        if pending["desktop_first"] != "prepared":
            raise ValueError("The desktop was not prepared.")
        # Published 12.0 and 12.1 lack verify-active. Their restore operation
        # recognizes the signed predecessor only via the exact restored receipt.
        print(PUTTING_BACK, flush=True)
        fixed_recovery("restore", pending["snapshot"], *proof)
    except (UpdateError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        raise UpdateError(f"BrOS couldn't verify the interrupted switch from {source['tag']}. "
                          "Run bro update to finish recovery.") from error
    finish_desktop_undo(record)
    return True


def finish_desktop_undo(record):
    pending = record["pending"]
    old = pending["old"]
    try:
        if (not RELEASE_ID.fullmatch(old["id"]) or not old["commit"].startswith(old["id"])
                or local_head() != old["commit"] or read(RECORD, {}) != record):
            raise ValueError("The previous checkout changed.")
        switch_promotion_pointer(old["id"])
        if active_id() != old["id"] or active_commit() != old["commit"]:
            raise ValueError("The previous release did not become active.")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise UpdateError(f"The system is back on {old['tag']}, but the desktop switch did not finish. "
                          "Run bro update to finish recovery.") from error
    recover(record, undo=True, system_restored=True)


UNDO_FAILURE = "undo-failure.json"
FOUND = STATE / "found-before-update"


def log_undo_failure(error, source, old):
    # The person only sees one short line. Keep why for bro report and
    # support, before recovery starts. A full disk must not prevent recovery.
    with suppress(OSError, ValueError, TypeError):
        detail = str(error) or type(error).__name__
        if isinstance(error, subprocess.CalledProcessError):
            detail = f"Exit {error.returncode}\n{error.stdout or ''}\n{error.stderr or ''}"
        # The reason is at the end of an installer's output.
        tail = "\n".join(detail.splitlines()[-100:])[-8192:]
        save(STATE / UNDO_FAILURE, {"time": int(time.time()), "from": source["tag"], "to": old["tag"],
                                    "error": type(error).__name__, "detail": safe_text(tail)})


def begin_desktop_undo(original, pending, old, installed, checkpoint):
    import update_undo

    source = pending["fixed_undo"]
    proof = (old["commit"], source["commit"], source["tag"])
    fixed_recovery("verify-active", *proof)
    pending["desktop_first"] = "staging"
    intent = fixed_undo_record(old, pending, snapshots.history(original))
    with desktop_undo_errors(before_restore=True):
        legacy = not (RELEASE / old["id"] / "hypr/config/shortcut-editions.json").exists()
        paths = undo_paths(installed, checkpoint, legacy=legacy)
        images = update_undo.capture(HOME, paths)
        try:
            changes = update_undo.plan(RELEASE / old["id"], RELEASE / original["current"]["id"])
        except subprocess.SubprocessError as error:
            raise ValueError("The previous release could not check your deck settings.") from error
        target = undo_checkpoint(old, source, pending["snapshot"], pending["components"])
        prepared = target.prepare_undo()
        if update_undo.capture(HOME, paths) != images:
            raise ValueError("The desktop changed while checking the previous release.")
        # Keep the source out of releases.json. The older installer's registration
        # hook still reads the entire record with a 512 KiB limit.
        save(STATE / "undo-source.json", {"record": original, "snapshot": pending["snapshot"],
                                          "installed": installed, "images": images, "checkpoint": checkpoint.read()})
    print(going_back(old, undo_seconds(old)), flush=True)
    save(RECORD, intent)
    units = own_units()
    try:
        if prepared is not None:
            target.save(prepared)
        update_undo.park(changes)
        if legacy:
            restore_previous_shortcuts(RELEASE / old["id"])
        clean_component_activation(pending["new_components"])
        park_components(pending["dormant_components"])
        remove_additions(pending["components"], old["managed"])
        # The staged installer cannot activate a release. Keep the newer pointer
        # and verifier reachable through every failure-prone component hook.
        install(old["id"], pending["components"], user_only=True, capture=True,
                undo_system=(pending["snapshot"], *proof))
        target.restore()
        checkout(old["commit"])
        flush_desktop()
        intent["pending"]["desktop_first"] = "prepared"
        save(RECORD, intent)
        print(PUTTING_BACK, flush=True)
        fixed_recovery("restore", pending["snapshot"], *proof)
    except (UpdateError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        log_undo_failure(error, source, old)
        if resume_desktop_undo(read(RECORD, {})):
            (STATE / UNDO_FAILURE).unlink(missing_ok=True)
            return
        raise UpdateError(f"BrOS couldn't go back to {old['tag']} and kept you on {source['tag']}.") from error
    finish_desktop_undo(intent)
    (STATE / UNDO_FAILURE).unlink(missing_ok=True)
    remove_unit_leftovers(units, RELEASE / original["current"]["id"], RELEASE / old["id"])


def unit_folder():
    return Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "systemd/user"


def own_units():
    """What the running release wrote as its services."""
    return {path.name: path.read_bytes() for path in unit_folder().glob("hyprbro-*.service")
            if path.is_file() and not path.is_symlink()}


def remove_unit_leftovers(units, newer, older):
    """Both hooks set the other release's service aside, and the older ones do not know one that came after them."""
    folder = unit_folder()
    for path in folder.glob("hyprbro-*.service.bak-hyprbro-*"):
        name = path.name.partition(".bak-hyprbro-")[0]
        with suppress(OSError):
            if path.read_bytes() in (units.get(name), (folder / name).read_bytes()):
                path.unlink()
    shipped, kept = ({path.name for path in tree.glob("*/systemd/*.service")} for tree in (newer, older))
    gone = [name for name in sorted(shipped - kept) if name in units and (folder / name).is_file()]
    if gone and live_services():
        user_systemctl("stop", "--", *gone)
    for name in gone:
        (folder / name).unlink()
    if gone and live_services():
        user_systemctl("daemon-reload")


def print_finish(old, new, *, desktop_only=False, restored=False, quiet=False):
    """The last line. The release now in use says it, with its own rules and words."""
    program = RELEASE / "current/core/lib/finish_update.py"
    if not program.is_file():
        program = ROOT / "core/lib/finish_update.py"
    options = [*(["--desktop"] if desktop_only else []), *(["--restored"] if restored else []),
               *(["--notify"] if not quiet and not sys.stdout.isatty() else [])]
    result = run("python3", "-IB", program, "switched", *options, REPO, old, new, check=False)
    if not quiet:
        print(result.stdout.strip() or finish_update.spoken("full"))


def recover(record, *, undo=False, system_restored=False, desktop_prepared=False):
    import built_programs
    import update_undo

    shrink_record(record)
    pending = record["pending"]
    old = pending["old"]
    trial = active_commit()
    fixed_undo = pending.get("fixed_undo")
    origin = left_behind(record) if pending.get("follow") else {}
    onward = bool(origin) and origin["current"]["commit"] == old["commit"]
    follow_ends = onward or pending.get("follow") and system_stays()
    desktop_done = system_restored and fixed_undo and pending.get("desktop_first") == "prepared"
    desktop_checkpoint = prepared_desktop = None
    if fixed_undo and not desktop_done:
        pending["components"] = [name for name in pending["components"] if not component_removed(name)]
        with desktop_undo_errors(before_restore=True):
            desktop_checkpoint = undo_checkpoint(old, fixed_undo, pending["snapshot"], pending["components"])
            prepared_desktop = desktop_checkpoint.prepare_undo()
            if prepared_desktop is not None:
                desktop_checkpoint.save(prepared_desktop)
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
                print(going_back(old), flush=True)
            print(PUTTING_BACK, flush=True)
            fixed = fixed_recovery("restore", pending["snapshot"], old["commit"],
                                   fixed_undo["commit"], fixed_undo["tag"])
        else:
            fixed = fixed_recovery("restore-pending", pending.get("snapshot"), old["commit"], optional=True)
    if pending.get("follow") and not (left := RELEASE / pending["new_components"]["id"] / built_programs.FOLDER).exists():
        # Its programs are still installed, whole. After a cut in here they are not, but then the folder is there.
        with suppress(OSError):
            built_programs.keep(left.parent, STATE.parent, RELEASE.parent,
                                Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share"))
    if not desktop_done:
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
                print(going_back(old), flush=True)
        else:
            print("Restoring the previous BrOS release and reinstalling its files…", flush=True)
        if not desktop_prepared:
            if edge:
                flip(old["id"], old["id"], edge=True)
            else:
                flip(old["id"], old["id"])
                checkout(pending.get("checkout_commit", old["commit"]), pending["branch"])
        if pending.get("user_only") or (fixed_undo and not desktop_prepared):
            restore_previous_shortcuts(RELEASE / old["id"])
        if pending.get("follow") and not onward:
            set_newer_settings_aside(old, pending["new_components"])
        remove_additions(pending["components"], set(old["managed"]) | found_before())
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
            builds = update_undo.recovery_builds(RELEASE / old["id"], pending["components"]) if fixed else {}
            install(reinstall_id, pending["components"], user_only=True, **({"extra": builds} if builds else {}))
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
    if fixed and not pending.get("follow"):
        kept["fixed_release"] = pending["snapshot"]
    flush_desktop()
    if onward:
        record = origin
    elif fixed_undo:
        finish_undo(record, old)
        if receipt := pending.get("source_migration_undo"):
            record["source_migration_pending"] = {"receipt": receipt, "undo": True}
    elif "attempted_tag" in pending or pending.get("generation_request"):
        # A delayed sign-in repair also finishes here, sometimes via undo.
        tag = (pending.get("generation_request") or {}).get("tag") or pending.get("attempted_tag")
        record["failed_attempt"] = {"from": old["commit"], "tag": tag}
    record.pop("pending", None)
    if kept:
        record["snapshots"] = kept
    save(RECORD, record)
    if follow_ends:
        stop_following(record)
    if desktop_done:
        (STATE / "undo-source.json").unlink(missing_ok=True)
    if (fixed_undo and not desktop_prepared
            and (desktop_done or Path("/etc/systemd/system/bros-promotion-recovery.service").is_file())):
        completion = "/var/lib/bros-fixed-release/promotion-runtime/core/lib/promotion_recovery.py"
        action = "complete-undo" if desktop_done else "complete"
        result = run("sudo", "-n", "/usr/bin/python3", "-IB", completion, action, check=False)
        if desktop_done and result.returncode:
            print("BrOS could not clear its system recovery reminder. Run bro update status.", file=sys.stderr)
    if not fixed_desktop and not desktop_prepared:
        snapshots.finish(run, pending.get("snapshot"), kept)
    settle_source_migration(record)
    if desktop_done:
        # A reload can fail after activation. The older controller must then
        # see a completed undo, never a request to replay its installer.
        try:
            refresh(fixed_desktop=True)
        except (OSError, subprocess.SubprocessError) as error:
            print_finish(trial, old["commit"], restored=True, quiet=True)
            raise UpdateError(f"BrOS restored {old['tag']}. {finish_update.spoken('full')}") from error
    if not fixed and pending.get("packages_started"):
        print(f"System packages may have changed. Snapper root snapshot #{pending['snapshot']} is available for system recovery.")
    if follow_ends or not pending.get("follow"):
        built_programs.forget(RELEASE / old["id"])
    if undo:
        STATUS.unlink(missing_ok=True)
        require_ready_services(restart=True)
    if pending.get("follow"):
        print(f"Your desktop is on {format_release(old['tag'], installed_display_name(old['tag']))}, like the system.")
    elif undo and fixed:
        version = old.get("tag") or active_version()
        version = format_release(version, installed_display_name(version)) if version else ""
        print(f"Rolled back. You're on {version} again." if version else "Rolled back to your previous BrOS release.")
    else:
        print("Restored the previous BrOS release.")
    # A desktop that joins the system it started with has had its restart.
    if trial and not edge and not pending.get("follow") and not pending.get("system_started"):
        print_finish(trial, old["commit"], desktop_only=bool(pending.get("user_only") or fixed_desktop), restored=bool(fixed))


def set_newer_settings_aside(old, newer):
    """The older release never reads settings it does not know. They return when the newer one runs again."""
    import update_undo

    try:
        update_undo.park(update_undo.plan(RELEASE / old["id"], RELEASE / newer["id"]))
    except Exception as error:  # LongBoard's own errors too. Its decks have a fallback of their own.
        print(f"The deck settings stay as they are: {error}", file=sys.stderr)


def promotion_desktop_pending(record, number, action, before, trial, tag):
    if (action not in {"apply", "undo"} or not re.fullmatch(r"[1-9][0-9]*", number)
            or not all(re.fullmatch(r"[0-9a-f]{40}", commit) for commit in (before, trial))
            or before == trial or not release_version(tag)):
        raise UpdateError("Invalid interrupted BrOS update checkpoint.")
    pending = record.get("pending") or {}
    field = "fixed_undo" if action == "undo" else "generation_request"
    if (pending.get(field) != {"commit": trial, "tag": tag} or pending.get("old", {}).get("commit") != before
            or pending.get("snapshot") not in (None, number) or pending.get("local_edge")
            or pending.get("checkout_commit", before) != before):
        raise UpdateError("The desktop update no longer matches the restored system checkpoint.")
    return pending


def switch_promotion_pointer(ident):
    # Early boot changes only the pointer. Never invoke an installed release
    # command or user service here, even when the destination is verified.
    with tempfile.TemporaryDirectory(prefix=".promotion-", dir=RELEASE) as temp:
        pointer = Path(temp) / "current"
        pointer.symlink_to(ident)
        os.replace(pointer, RELEASE / "current")


def check_release_files(entry):
    ident, commit = entry["id"], entry["commit"]
    if not RELEASE_ID.fullmatch(ident) or not commit.startswith(ident):
        raise UpdateError("The previous BrOS release identity is invalid.")
    tree = RELEASE / ident
    marker = tree / ".hyprbro-release"
    if (tree.resolve() != tree or not marker.is_file() or marker.is_symlink() or marker.stat().st_size > 4096
            or not {f"commit={commit}", f"commit={ident}"} & set(marker.read_text().splitlines())):
        raise UpdateError("The previous BrOS release files are missing or do not match the update record.")


def point_desktop(pending):
    """Make the checkout and the release pointer name the release that comes back. Its installer runs after sign-in."""
    old = pending["old"]
    check_release_files(old)
    if local_head() != old["commit"]:
        checkout(old["commit"], pending["branch"])
    if active_id() != old["id"]:
        switch_promotion_pointer(old["id"])
    flush(REPO, RELEASE)


def system_tag():
    """The release the running system belongs to. Every root install writes it, and a restore point has its own."""
    with suppress(OSError, UnicodeError):
        found = re.search(r"^BROS_VERSION=(\S+)$", SYSTEM_RELEASE.read_text(), re.MULTILINE)
        if found and release_version("v" + found[1]):
            return "v" + found[1]
    return ""


def system_stays():
    """False in a restore point the startup menu opened: it lasts until the next restart."""
    from root_guard import require_persistent_root
    try:
        require_persistent_root()
    except RuntimeError:
        return False
    return True


def follows_system(current):
    """Edge, the workbench and desktop-only releases have a version of their own. Those desktops stay as they are."""
    return bool(release_version(current.get("tag") or "")
                and not any(current.get(kind) for kind in ("fixed_desktop", "local_edge", "workbench", "unsigned_edge")))


def left_behind(record):
    """The record from before the desktop stepped to another release, while that lasts. An update since then ends it."""
    origin = read(FOLLOW, {}).get("record") or {}
    current = (record.get("current") or {}).get("commit")
    if (record.get("pending") or {}).get("follow") or (
            origin and record.get("undone") == current != origin["current"]["commit"]):
        return origin
    return {}


def stop_following(record):
    FOLLOW.unlink(missing_ok=True)
    if kept := (record.get("previous") or {}).get("id"):
        write(RELEASE / "previous", kept + "\n")
    else:
        (RELEASE / "previous").unlink(missing_ok=True)
    (RELEASE / ".tidy").touch()


def release_for_system(origin, tag, commit):
    """(the release of the running system, what the releases after it added). None when it cannot be had offline."""
    def matches(side):
        if commit:
            return side["commit"] == commit
        if side.get("tag"):
            return side["tag"] == tag
        # The release a PC was installed with can lack its tag in the record.
        path = RELEASE / side["id"] / "VERSION"
        return path.is_file() and path.read_text().split()[:1] == [tag.removeprefix("v")]

    previous = origin.get("previous") or {}
    sides = [side for side in (origin["current"], previous, previous.get("history")) if side]
    index = next((i for i, side in enumerate(sides) if matches(side)), len(sides))
    side = {"managed": [], "commit": commit} | (sides[index] if index < len(sides) else {}) | {"tag": tag}
    try:
        check_release_files(side)
    except (KeyError, OSError, UpdateError):
        # The repository still holds releases whose folder is gone.
        if (not side["commit"]
                or git("show", f"{side['commit']}:VERSION", check=False).stdout.split()[:1] != [tag.removeprefix("v")]):
            return None, sides[:index]
        side["id"] = stage(side["commit"], active_id())
        check_release_files(side)
    return side, sides[:index]


def follow_system(tag, commit=None, *, boot=False):
    """Point the desktop at the release of the system that runs: back when that is a restore point from before an
    update, forward when the newer system starts again. True when its files still have to be put in place, which
    recover does in the session. A restore point of the same release changes nothing."""
    record = read(RECORD, {})
    pending = record.get("pending") or {}
    if pending and not pending.get("follow"):
        return boot and follow_interrupted(record, tag)
    origin = left_behind(record) or record
    here = pending.get("old") or record.get("current") or {}
    if not follows_system(origin.get("current") or {}):
        return False
    if here.get("tag") == tag:
        if pending:
            point_desktop(pending)
        elif FOLLOW.exists() and system_stays():
            stop_following(record)
        return bool(pending)
    there, newer = release_for_system(origin, tag, commit)
    if there is None:
        return False
    if origin is record:
        save(FOLLOW, {"record": record, "installed": {
            name: (STATE.parent / "installed" / name).read_text() for name in installed_components()}})
    installed, instances = set(installed_components()), {}
    additions = {name for side in newer for name in side.get("component_additions", ())}
    for side in reversed(newer):
        instances |= side.get("component_addition_instances", {})
    returning = {}
    if not newer:
        # What the older release had no place for returns with its own registration.
        returning = {name: row for name, row in read(FOLLOW, {})["installed"].items()
                     if name != "core" and not component_removed(name)}
        installed |= returning.keys()
    number = (origin.get("snapshots") or {}).get("successful") or "1"
    _, pending = undo_pending(there, here, number, sorted(installed), sorted(additions & installed), instances)
    # The release left behind keeps its folder: this file names it, for the older release's cleanup too.
    kept = origin["current"] if newer else origin.get("previous") or {}
    pending |= {"follow": True, "release_previous": kept.get("id", ""),
                "undo_registry": {name: row for name, row in returning.items() if name in pending["components"]}}
    record = fixed_undo_record(there, pending, snapshots.history(origin))
    save(RECORD, record)
    point_desktop(record["pending"])
    return True


def follow_interrupted(record, tag):
    """An update or undo lost power, and the system that runs is the one from before it."""
    pending = record["pending"]
    if (not (pending.get("generation_request") or pending.get("fixed_undo")) or pending["old"].get("tag") != tag
            or any(pending.get(kind) for kind in ("user_only", "fixed_desktop", "local_edge"))):
        return False
    point_desktop(pending)
    if not system_stays():
        # The normal start still has the other half and finishes this. A copy that is kept has to do it itself.
        save(FOLLOW, {})
        return False
    pending["snapshot"] = pending.get("snapshot") or (record.get("snapshots") or {}).get("successful") or "1"
    pending["system_started"] = True
    save(RECORD, record)
    return True


def match_system(config=None):
    """Bring the desktop to the system's release in the running session. With CONFIG, fetch that release if need be."""
    tag, record = system_tag(), read(RECORD, {})
    pending = record.get("pending") or {}
    if not tag or pending and not pending.get("follow"):
        return False
    before = active_commit()
    waiting = follow_system(tag)
    current = record.get("current") or {}
    if (not waiting and config and config["channel"] == "stable" and follows_system(current)
            and release_version(tag) < release_version(current["tag"])):
        print(f"Your system is on {tag} and your desktop is on {current['tag']}. Getting {tag} first…", flush=True)
        waiting = follow_system(tag, available(config, tag, import_commit=True)["commit"])
    if waiting:
        recover(read(RECORD, {}), undo=True, system_restored=True, desktop_prepared=True)
        if before != active_commit():  # the start did not do it, so this session still runs the other release
            print_finish(before, active_commit(), desktop_only=True)
    return waiting


def retry_halfpipe_desktop(number, before, trial, tag, resume):
    """Reopen the exact failed promotion before automatic snapshot recovery."""
    with lock(HOME):
        record = read(RECORD, {})
        old = record.get("previous") or {}
        current = record.get("current") or {}
        if (record.get("pending") or current.get("commit") != trial or current.get("tag") != tag
                or old.get("commit") != before or local_head() != trial or active_id() != current.get("id")
                or record.get("snapshots", {}).get("successful") != number):
            raise UpdateError("The Halfpipe trial no longer matches the previous release.")
        pending = resume | {"old": pending_old(old), "snapshot": number,
                            "generation_request": {"commit": trial, "tag": tag}}
        record = {"current": {k: v for k, v in pending["old"].items() if k != "managed"},
                  "pending": pending, "snapshots": record["snapshots"]}
        promotion_desktop_pending(record, number, "apply", before, trial, tag)
        require_component_names(set(pending["components"]) - {"core"})
        save(RECORD, record)


def prepare_promotion_desktop(number, action, before, trial, tag):
    with lock(HOME):
        record = read(RECORD, {})
        pending = promotion_desktop_pending(record, number, action, before, trial, tag)
        point_desktop(pending)
        pending["snapshot"] = number
        save(RECORD, record)


def verify_promotion_login(number, action, before, trial, tag):
    directory = PROMOTION_LOGIN / str(os.getuid())
    request = directory / "request.json"
    try:
        parents = (PROMOTION_LOGIN.lstat(), directory.lstat())
        info = request.lstat()
    except FileNotFoundError as error:
        raise UpdateError("The restored BrOS system checkpoint cannot be verified.") from error
    if (not all(stat.S_ISDIR(parent.st_mode) for parent in parents)
            or not stat.S_ISREG(info.st_mode) or info.st_size > 4096
            or any(entry.st_uid != 0 or entry.st_mode & 0o022 for entry in (*parents, info))):
        raise UpdateError("The restored BrOS system checkpoint cannot be verified.")
    proof = json.loads(request.read_text())
    expected = {"uid": os.getuid(), "snapshot": number, "predecessor": before,
                "commit": trial, "tag": tag, "undo": action == "undo", "ready": True}
    if not isinstance(proof, dict) or any(proof.get(key) != value for key, value in expected.items()):
        raise UpdateError("The restored BrOS system checkpoint cannot be verified.")
    if (os.environ.get("HYPRBRO_NO_LIVE") == "1" or not os.environ.get("XDG_RUNTIME_DIR")
            or not os.environ.get("DBUS_SESSION_BUS_ADDRESS")
            or not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))):
        raise UpdateError("Sign in to your BrOS desktop to finish the interrupted update.")


def recover_promotion_desktop(number, action, before, trial, tag):
    with lock(HOME):
        record = read(RECORD, {})
        verify_promotion_login(number, action, before, trial, tag)
        if not record.get("pending"):
            current = record.get("current") or {}
            if (current.get("commit") == before and current.get("id") == active_id()
                    and active_commit() == local_head() == before):
                return
        pending = promotion_desktop_pending(record, number, action, before, trial, tag)
        if (pending.get("snapshot") != number
                or active_id() != pending["old"]["id"] or active_commit() != before or local_head() != before):
            raise UpdateError("The BrOS desktop does not match the release restored at boot.")
        recover(record, undo=action == "undo", system_restored=True, desktop_prepared=True)


def repair_promotion_pointer(path):
    path = Path(path)
    if (path.parent.parent != Path("/run") or not path.parent.name.startswith("bros-promotion-")
            or path.parent.resolve() != path.parent or path.name != "system-proof.json"):
        raise UpdateError("Invalid boot recovery proof location.")
    directory, proof = path.parent.lstat(), path.lstat()
    if (not stat.S_ISDIR(directory.st_mode) or not stat.S_ISREG(proof.st_mode)
            or any(info.st_uid != 0 or info.st_mode & 0o022 for info in (directory, proof)) or proof.st_size > 4096):
        raise UpdateError("Invalid boot recovery proof permissions.")
    with lock(HOME):
        if not repair_release_pointer(active_id(), active_commit(), proof=json.loads(path.read_text())):
            raise UpdateError("The verified repair no longer matches the active desktop.")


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


def undo_pending(candidate, left, number, installed, additions, instances):
    """What it takes to put the desktop of CANDIDATE in the place of the release LEFT."""
    with desktop_undo_errors(before_restore=True):
        checkpoint = undo_checkpoint(candidate, left, number, installed)
        preserved = preserve_component_installs(checkpoint, installed)
    retained, drop, dormant, _ = undo_component_plan(
        RELEASE / candidate["id"], installed, additions, instances, preserved=preserved)
    check_tree(RELEASE / candidate["id"], retained, check_version=False, check_dependencies=False)
    return checkpoint, {"branch": None, "components": retained,
                        "new_components": {"id": left["id"], "names": drop, "instances": instances},
                        "dormant_components": dormant, "snapshot": number,
                        "fixed_undo": {"commit": left["commit"], "tag": left["tag"]}, "release_previous": ""}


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


def require_component_names(names):
    if not all(re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) and name != "core" for name in names):
        raise UpdateError("The recorded desktop component list is invalid.")


def component_plan(tree, installed, *, system_applied=False, previous=None):
    waiting = {name: title for name, title in missing_defaults(tree, installed).items()
               if not dormant_path(name).is_file()
               and (previous is None or not os.access(previous / name / "hooks/install", os.X_OK))}
    require_component_names(waiting)
    # A workbench PC whose system parts are put in right after the desktop, by a kit of their own.
    system_applied = system_applied or os.environ.get("HYPRBRO_SYSTEM_PARTS_FOLLOW") == "1"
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


def route_file():
    return STATE / "route.json"


def route_ref(tag):
    return f"{ROUTE_REFS}/{tag}"


def route_candidate(step):
    routes.validate_identity(step, release_version)
    require_trust()
    candidate = verify_candidate(git, step["tag_object"], step["tag"], route_ref(step["tag"]))
    if routes.identity(candidate) != step:
        raise UpdateError("The saved route differs from the signed release. Run bro update undo, then try again.")
    return candidate


def clear_route(plan):
    route_file().unlink(missing_ok=True)
    # Keep the pinned inputs until the removal of the route is durable.
    flush(STATE)
    for step in plan["steps"]:
        git("update-ref", "-d", route_ref(step["tag"]), step["tag_object"], check=False)


def confirm_route(path):
    summary = " → ".join(format_release(candidate["tag"], candidate.get("display_name")) for candidate in path)
    message = f"Apply the BrOS update route ({summary})? Undo will restore one release at a time."
    if sys.stdin.isatty():
        print(message + " [y/N] ", end="", flush=True)
        approved = sys.stdin.readline().strip().lower() in {"y", "yes"}
    elif os.environ.get("HYPRBRO_NO_LIVE") != "1" and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        approved = run(ROOT / "core/update/askpass", "--confirm", "Install the BrOS updates?", message,
                       capture=False, check=False).returncode == 0
    else:
        raise UpdateError("Open a terminal on your BrOS desktop and run bro update to confirm the required waypoint.")
    if not approved:
        raise UpdateError("Update canceled. Your installed release is unchanged.")


def route_generation(commit):
    payload = git("show", f"{commit}:core/update/fixed-release.json", check=False)
    return {} if payload.returncode else json.loads(payload.stdout)


def prepare_route(config, start, candidate, offline):
    pinned = []

    def pin_candidate(release):
        step = routes.identity(release)
        git("update-ref", route_ref(step["tag"]), step["tag_object"])
        pinned.append(step)
        return release

    def lookup(step):
        if not offline:
            try:
                return available(config, step["tag"], import_commit=True, waypoint=step)
            except (NoStableReleases, UpdateError) as error:
                raise UpdateError(f"BrOS needs waypoint {step['tag']}. Get it from your public BrOS update source "
                                  f"or use an update drive with both releases. {error}") from error
        found = media_candidate(config, waypoint=step)
        if found is None:
            raise UpdateError(f"Put BrOS-{step['tag']}.bundle on the update drive beside the final release, then retry.")
        return found

    # Negotiating a waypoint replaces REF, so preserve each verified tag by identity.
    try:
        path = routes.path_to(pin_candidate(candidate), start["tag"], release_version,
                              lambda step: pin_candidate(lookup(step)))
        previous = route_generation(start["commit"]).get("sequence")
        for hop in path:
            generation = route_generation(hop["commit"])
            floor, sequence = generation.get("minimum_base"), generation.get("sequence")
            if (any(type(number) is not int for number in (floor, previous, sequence))
                    or not 1 <= floor <= previous < sequence or hop.get("packages")):
                raise UpdateError(f"BrOS {hop['tag']} cannot be applied as part of one system update. "
                                  "Ask BrOS support for an update that matches your installed system generation.")
            previous = sequence
        for hop in path[:-1]:
            if git("cat-file", "-t", f"{hop['commit']}:core/lib/update_routes.py", check=False).stdout.strip() != "blob":
                raise UpdateError(f"BrOS {hop['tag']} cannot continue an update route. "
                                  f"Install it with bro update --to {hop['tag']}, then run bro update again.")
        confirm_route(path)
        plan = {"start": start, "steps": [routes.identity(hop) for hop in path], "offline": offline}
        flush(REPO, STATE)
        save(route_file(), plan)
        return plan
    finally:
        if pinned and not route_file().exists():
            clear_route({"steps": pinned})


def next_route_hop(plan):
    start, steps = plan["start"], plan["steps"]
    if (not release_version(start["tag"]) or not routes.ID.fullmatch(start["commit"])
            or type(plan["offline"]) is not bool or not 2 <= len(steps) <= routes.MAX_HOPS):
        raise UpdateError("The saved update route is invalid. Ask BrOS support.")
    for step in steps:
        routes.validate_identity(step, release_version)
    by_tag = {step["tag"]: step for step in steps}
    path = routes.path_to(route_candidate(steps[-1]), start["tag"], release_version,
                          lambda step: route_candidate(by_tag[step["tag"]]))
    if [routes.identity(hop) for hop in path] != steps:
        raise UpdateError("The saved route differs from the signed update. Ask BrOS support.")
    _, active = ready()
    installed = [(start["tag"], start["commit"])] + [(hop["tag"], hop["commit"]) for hop in path]
    try:
        completed = installed.index((active_version(), active))
    except ValueError as error:
        raise UpdateError("The installed release no longer matches the saved route. "
                          "Run bro update undo to cancel the route or ask BrOS support.") from error
    if completed == len(path):
        return None
    hop = path[completed]
    return completed, hop


def run_route_hop(config, plan, step):
    index, candidate = step
    label = format_release(candidate["tag"], candidate.get("display_name"))
    print(f"Updating to {label} ({index + 1} of {len(plan['steps'])})…", flush=True)
    apply_release(config, None, verified_local=None, user_only=False,
                  planned=(candidate, plan["offline"]))


def invoke_route_hop(lock_fd):
    controller = RELEASE / active_id()
    return subprocess.run(["/usr/bin/python3", "-IB", controller / "core/lib/update.py",
                           "route-hop", str(lock_fd)],
                          env=os.environ | {"HYPRBRO_ROOT": str(controller), "HYPRBRO_REPO": str(REPO)},
                          pass_fds=(lock_fd,)).returncode


def continue_route(config, lock_fd, plan):
    if lock_fd is None:
        raise UpdateError("Run bro update from your desktop to apply this route.")
    if read(RECORD, {}).get("pending"):
        raise UpdateError("An update was interrupted. Run bro update undo to recover, then retry.")
    while step := next_route_hop(plan):
        index, candidate = step
        if index == 0:
            run_route_hop(config, plan, step)
        elif invoke_route_hop(lock_fd):
            raise UpdateError(f"BrOS stopped on the way to {candidate['tag']}. "
                              "Run bro update to continue or bro update undo to go back.")
        if (active_commit() != candidate["commit"] or active_version() != candidate["tag"]
                or read(RECORD, {}).get("pending")):
            raise UpdateError(f"BrOS could not confirm {candidate['tag']}. Run bro update undo before retrying.")
    require_ready_services()
    clear_route(plan)
    tag = active_version()
    print(f"BrOS is now on {format_release(tag, installed_display_name(tag))}. Run bro update undo to go back. "
          "Undo restores one release at a time because each step has its own system checkpoint.")
    print_finish(plan["start"]["commit"], active_commit())


def route_hop(fd):
    # A child uses the same locked home and reads the verified plan again
    # from the newly activated controller.
    if not os.path.samestat(os.fstat(fd), HOME.stat()):
        raise UpdateError("BrOS lost the update route lock. Run bro update again.")
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    settle_source_migration(read(RECORD, {}))
    plan = read(route_file(), None)
    config = defaults()
    if not plan or config["channel"] != "stable" or read(RECORD, {}).get("pending"):
        raise UpdateError("The saved update route is no longer ready. Run bro update again.")
    step = next_route_hop(plan)
    if not step or step[0] == 0:
        raise UpdateError("The activated controller does not match the saved update route.")
    run_route_hop(config, plan, step)


def apply(config, target, *, verified_local=None, user_only=False, lock_fd=None, undo_to=None):
    if not user_only:
        from root_guard import require_persistent_root
        try:
            require_persistent_root()
        except RuntimeError as error:
            raise UpdateError(str(error)) from error
        record = read(RECORD, {})
        if (record.get("pending") or {}).get("desktop_first"):
            with sudo_ticket():
                if not resume_desktop_undo(record):
                    print(f"BrOS restored {record['pending']['fixed_undo']['tag']} after the interrupted undo.")
            return
        if record.get("source_migration_pending"):
            settle_source_migration(record)
            config = defaults()
        if match_system(config) and (plan := read(route_file(), None)):
            clear_route(plan)
    plan = read(route_file(), None) if not user_only and verified_local is None else None
    if plan and target != "undo":
        if config["channel"] != "stable" or target not in (None, plan["steps"][-1]["tag"]):
            raise UpdateError("Finish the saved route with bro update, or cancel it with bro update undo.")
        continue_route(config, lock_fd, plan)
        return
    if (plan and target == "undo" and undo_to is None and not read(RECORD, {}).get("pending")
            and active_commit() == plan["start"]["commit"]):
        clear_route(plan)
        print("Update route canceled. Your installed release is unchanged.")
        return
    try:
        apply_release(config, target, verified_local=verified_local, user_only=user_only,
                      lock_fd=lock_fd, undo_to=undo_to)
    finally:
        SCREEN.close(failed=True)
    if plan and target == "undo":
        clear_route(plan)


def apply_release(config, target, *, verified_local, user_only, lock_fd=None, planned=None,
                  undo_to=None):
    record = read(RECORD, {})
    # Compact first: a predecessor tree's installer still reads this file with the 512 KiB limit.
    shrink_record(record)
    reconcile_component_removals()
    if activation := record.get("component_activation"):
        if activation["id"] != active_id():
            raise UpdateError("The unfinished desktop component setup belongs to a different release.")
        clean_component_activation(activation)
        record.pop("component_activation")
        save(RECORD, record)
    if "pending" in record:
        pending_local = record["pending"].get("user_only", False)
        if pending_local != user_only or target != "undo" or undo_to is not None:
            recovery = "bro dev daily undo" if pending_local else "bro update undo"
            raise UpdateError(f"An update was interrupted. Run {recovery} to recover, then retry.")
        with nullcontext() if pending_local or record["pending"].get("fixed_desktop") else sudo_ticket():
            recover(record, undo=True)
        return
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
    media_offer = None
    if planned:
        candidate, offline = planned
        media_offer = candidate if offline else None
    elif target is None and verified_local is None and not user_only and config["channel"] == "stable":
        media_offer = media_candidate(config)
    addition_names = current.get("component_additions", []) if target == "undo" else []
    addition_instances = current.get("component_addition_instances", {})
    wanted, notes = [], []
    update_media = media_offer is not None
    media_install_env = {"HYPRBRO_UPDATE_MEDIA": "1"} if update_media else {}
    if target == "undo":
        candidate = undo_candidate(record, old_commit, user_only, undo_to)
        if undo_to is not None and not user_only:
            confirm_named_undo(current, candidate, system=frozen and not current.get("fixed_desktop"))
        if not edge and config["channel"] == "stable" and candidate.get("unsigned_edge"):
            raise UpdateError("The previous install was an unsigned edge commit. Select a signed release with bro update --to TAG.")
        tag = current.get("tag")
        if not user_only and not edge and tag and not current.get("fixed_desktop") and FIXED_RECOVERY.is_file():
            with sudo_ticket():
                number = fixed_recovery("discover", candidate["commit"], old_commit, tag, optional=True)
                if number:
                    installed = installed_components()
                    checkpoint, pending = undo_pending(candidate, {"id": old_id, "commit": old_commit, "tag": tag},
                                                       number, installed, addition_names, addition_instances)
                    if receipt := current.get("source_migration"):
                        pending["source_migration_undo"] = receipt
                    if candidate.get("tag") and "longboard" in installed:
                        begin_desktop_undo(record, pending, candidate, installed, checkpoint)
                        return
                    record = fixed_undo_record(candidate, pending, snapshots.history(record))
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
        if not (planned or media_offer):
            print(f"Checking the {config['channel']} update channel…", flush=True)
        candidate = planned[0] if planned else media_offer or available(config, target, import_commit=True)
        same_release = candidate["commit"] == old_commit
        if not same_release and (target or newer(candidate, config)):
            if routes.required_waypoint(candidate, active_version(), release_version):
                if planned or not frozen or lock_fd is None:
                    raise UpdateError("This release needs an intermediate BrOS update. "
                                      "Run bro update from a normal Stable desktop or contact BrOS support.")
                start = {"tag": active_version(), "commit": old_commit}
                plan = prepare_route(config, start, candidate, update_media)
                update_notes.show(keep_notes(candidate, active_version()))
                continue_route(config, lock_fd, plan)
                return
        if (target is None and not planned and frozen and current.get("commit") == old_commit
                and (RELEASE / old_id / "core/update/fixed-release.json").is_file()):
            if waiting := component_plan(RELEASE / old_id, installed_components(), system_applied=True):
                print("Adding the default desktop components…", flush=True)
                finish_components(record, old_id, waiting)
        if not (same_release or planned):
            notes = keep_notes(candidate, active_version())
        candidate.pop("release_notes", None)
        if candidate.get("tag") and (same_release or target or newer(candidate, config)):
            wanted = pending_packages(candidate)
        if not wanted and (same_release or not target and not newer(candidate, config)):
            resume_components(record, old_id, extra=media_install_env,
                              system_applied=(RELEASE / old_id / "core/update/fixed-release.json").is_file())
            require_ready_services()
            print("You’re up to date. To select a specific release, use bro update --to TAG.")
            return

    if target != "undo" and not (edge or user_only or planned):
        print(finish_update.offered(finish_forecast(candidate)), flush=True)
        global SCREEN
        SCREEN = update_notes.Screen(notes)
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
    check_tree(RELEASE / old_id, source_names, check_version=False, check_dependencies=not edge and not wanted,
               workbench=user_only)
    package_only = bool(wanted and candidate["commit"] == old_commit)
    stage_options = {"edge": True} if edge else {}
    SCREEN.step("Preparing the release…")
    new = candidate | {"id": old_id if package_only else stage(candidate["commit"], old_id, **stage_options)}
    tree = RELEASE / new["id"]
    components, undo_components, dormant, kept_components = (
        undo_component_plan(tree, installed, addition_names, addition_instances)
        if target == "undo" else (installed, [], [], []))
    if frozen and not generation:
        new["fixed_desktop"] = True
    check_tree(tree, components, check_version=not (edge or generation),
               check_dependencies=not (edge or wanted or generation), workbench=user_only)
    if wanted:
        packages.check_pins(wanted, tree, RELEASE / old_id)
        print("System packages in this release:", flush=True)
        for entry in wanted:
            print(f"  {package_label(entry)}", flush=True)
    if not edge and not generation:
        check_desktop_hooks(RELEASE / old_id, tree, components, workbench=user_only)
    old = {"id": old_id, "commit": old_commit, "tag": None, "managed": managed_paths(installed)}
    if record.get("current", {}).get("commit") == old_commit:
        if record.get("previous"):
            old["history"] = history_stub(record["previous"])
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
        if receipt := current.get("source_migration"):
            old["source_migration"] = receipt
    source_receipt = None
    if not (edge or user_only or package_only):
        if target == "undo":
            source_receipt = current.get("source_migration")
        elif candidate.get("source_move"):
            source_receipt = prepare_source_migration(candidate)
    branch = git("symbolic-ref", "--short", "-q", "HEAD", check=False).stdout.strip() or None
    if wanted:
        SCREEN.step("Downloading system packages…")
    payload = packages.stage(candidate["packages"], tree, STATE) if wanted else nullcontext()
    desktop_only = user_only or frozen
    with payload as batch, (nullcontext() if desktop_only else sudo_ticket()), ExitStack() as authorization:
        if not desktop_only:
            snapshots.prune(run, kept, pressure_only=True)
            number = snapshot()
        # Keep the previous objects reachable independently of user branches and the next fetch.
        git("update-ref", "refs/hyprbro/previous", old_commit)
        prior = RELEASE / "previous"
        record["pending"] = {"old": pending_old(old),
                             "branch": branch,
                             "components": sorted(components + undo_components + dormant), "snapshot": number,
                             "user_only": user_only, "fixed_desktop": frozen and not generation, "local_edge": edge,
                             "checkout_commit": local_head() if current.get("local_edge") and not edge else old_commit,
                             "release_previous": prior.read_text().strip() if prior.is_file() else ""}
        if undo_components or dormant:
            record["pending"]["undo_registry"] = {
                name: (STATE.parent / "installed" / name).read_text() for name in undo_components + dormant}
        if target != "undo":
            record["pending"]["attempted_tag"] = candidate.get("tag")
        if generation:
            record["pending"]["generation_request"] = {"commit": candidate["commit"], "tag": candidate["tag"]}
        save(RECORD, record)
        try:
            if generation:
                if planned and update_media:
                    generation_apply = authorize_generation(candidate, old_commit, offline=True)
                else:
                    generation_apply = authorize_generation(candidate, old_commit)
                number = authorization.enter_context(generation_apply)
                record["pending"]["snapshot"] = number
                save(RECORD, record)
                check_tree(tree, components)
                desktop_data = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share")
                staged_outputs("capture", tree, HOME, STATE, RELEASE.parent, desktop_data)
            if batch:
                staged, digest = batch
                record["pending"]["packages_started"] = True
                save(RECORD, record)
                SCREEN.step("Installing system packages…")
                install_system_packages(staged, digest, number)
                check_tree(tree, components)
                new["package_snapshot"] = number
            if not package_only:
                SCREEN.step("Installing the desktop…")
                install_components = components
                if user_only and target == "undo":
                    restore_previous_shortcuts(tree)
                if undo_components:
                    remove_components(undo_components)
                park_components(dormant)
                waiting = {}
                if target != "undo":
                    if user_only:
                        waiting = component_plan(tree, installed, previous=RELEASE / old_id)
                    elif frozen:
                        waiting = component_plan(tree, installed, system_applied=generation)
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
                    if target != "undo":
                        FOUND.unlink(missing_ok=True)
                        os.environ["BROS_UPDATE_FOUND"] = str(FOUND)
                    try:
                        if install_env:
                            install(new["id"], install_components, user_only=desktop_only, extra=install_env)
                        else:
                            install(new["id"], install_components, user_only=desktop_only)
                    finally:
                        os.environ.pop("BROS_UPDATE_FOUND", None)
                if waiting:
                    record_component_activation(new, activation, completed_component_instances(waiting))
                if target == "undo":
                    remove_additions(components, new["managed"])
                SCREEN.step("Starting the new desktop…")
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
            if target != "undo":
                old["managed"] = sorted(set(old["managed"]) | found_before())
            completed = completed_record(new, old, record.get("previous"), undo=target == "undo",
                                         package_only=package_only)
            if source_receipt:
                completed["source_migration_pending"] = {"receipt": source_receipt, "undo": target == "undo"}
            if number and target != "undo":
                kept["successful"] = number
            if batch:
                kept["package"] = number
                kept.pop("failed_package", None)
            if kept:
                completed["snapshots"] = kept
            flush_desktop()
            save(RECORD, completed)
            authorization.close()
        except (OSError, ValueError, subprocess.SubprocessError, UpdateError, KeyboardInterrupt) as exc:
            SCREEN.close(failed=True)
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
    settle_source_migration(completed)
    STATUS.unlink(missing_ok=True)
    settle_resumed_components(completed)
    resume_components(completed, new["id"], system_applied=generation, extra=media_install_env)
    SCREEN.close()
    require_ready_services(restart=not package_only)
    undo = "bro dev daily undo" if user_only else "bro update undo"
    if not planned:
        label = format_release(new["tag"], new.get("display_name")) if new["tag"] else new["commit"][:12]
        print(f"BrOS is now on {label}. To go back, run {undo}.")
    if not edge:
        print_finish(old_commit, new["commit"], desktop_only=user_only or new.get("fixed_desktop", False), quiet=bool(planned))


def save_timer_settings(saved, rollback):
    try:
        save(CONFIG / "config.json", saved)
    except OSError as error:
        # The atomic replace can succeed even when the subsequent fsync fails.
        # Only undo the timer if the new settings did not reach the file.
        if rollback and saved_settings() != saved:
            try:
                run("systemctl", "--user", *rollback)
            except (OSError, subprocess.SubprocessError):
                raise UpdateError("Could not save this choice or restore the timer. Check your user services.") from error
        raise


def auto(config, setting, *, inherit=False):
    saved = saved_settings()
    if inherit and "auto" not in saved:
        return
    rollback = None
    if setting:
        try:
            run(ROOT / "core/hooks/install", "--update-timer")
        except (OSError, subprocess.SubprocessError) as error:
            raise UpdateError("Could not prepare automatic checks. Run bro install first and retry.") from error
    if os.environ.get("HYPRBRO_NO_LIVE") != "1":
        try:
            timer = run("systemctl", "--user", "is-enabled", "hyprbro-update.timer", check=False)
            if timer.returncode not in (0, 1):
                raise UpdateError("Could not read the automatic check timer. Check your user services.")
            run("systemctl", "--user", "enable" if setting else "disable", "--now",
                "hyprbro-update.timer", capture=False)
            if setting != (timer.returncode == 0):
                rollback = ("disable" if setting else "enable", "--now", "hyprbro-update.timer")
        except (OSError, subprocess.SubprocessError) as exc:
            raise UpdateError("Could not configure the check timer. Run bro install first and retry.") from exc
    if inherit:
        saved.pop("auto", None)
    else:
        saved["auto"] = setting
    save_timer_settings(saved, rollback)
    print(f"Automatic checks {'on' if setting else 'off'}. Apply updates with bro update.")


def set_channel(config, channel, *, inherit=False):
    config = saved_settings()
    rollback = None
    if inherit and "channel" not in config:
        return
    if os.environ.get("HYPRBRO_NO_LIVE") != "1":
        if channel == "edge" and (CONFIG.parent / "workbench.json").is_file():
            timer = run("systemctl", "--user", "is-enabled", WORKBENCH_TIMER, check=False)
            if timer.returncode not in (0, 1):
                raise UpdateError("Could not read the workbench check timer. Check your user services.")
            if timer.returncode == 0:
                run("systemctl", "--user", "disable", "--now", WORKBENCH_TIMER)
                rollback = ("enable", "--now", WORKBENCH_TIMER)
                config["restore_workbench_auto"] = True
            print("Automatic workbench checks are off.")
        elif channel == "stable" and config.get("restore_workbench_auto"):
            run("systemctl", "--user", "enable", "--now", WORKBENCH_TIMER)
            rollback = ("disable", "--now", WORKBENCH_TIMER)
            del config["restore_workbench_auto"]
    changed = channel != config.get("channel", "stable")
    if inherit:
        config.pop("channel", None)
    else:
        config["channel"] = channel
    save_timer_settings(config, rollback)
    if changed:
        STATUS.unlink(missing_ok=True)


def build_parser():
    parser = argparse.ArgumentParser(prog="bro update", description="Check, apply, or undo BrOS updates.")
    parser.add_argument("--to", metavar="TAG", help="apply a specific signed release")
    sub = parser.add_subparsers(dest="command", metavar="{check,undo,status,preview,source,channel,trust,auto}")
    sub.add_parser("check", help="show the available update and release notes")
    undo = sub.add_parser("undo", help="restore the previous release")
    undo.add_argument("release", nargs="?", help="confirm the one retained release by name")
    undo.add_argument("--confirm", action="store_true", help="ask for graphical confirmation first")
    status = sub.add_parser("status", help="read the cached update check")
    status.add_argument("--json", action="store_true")
    source = sub.add_parser("source", help="set an HTTPS update source or use the signed default")
    source.add_argument("url", metavar="URL_OR_DEFAULT")
    mode = source.add_mutually_exclusive_group()
    mode.add_argument("--restore", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--preference", action="store_true", help=argparse.SUPPRESS)
    sub.choices["set-source"] = source
    channel = sub.add_parser("channel", help="show or switch the channel")
    channel.add_argument("value", nargs="?", choices=("stable", "edge", "default"))
    sub.choices["set-channel"] = channel
    sub.add_parser("trust", help="install the release maintainer's independently obtained public signing key").add_argument("pubkey")
    sub.add_parser("auto", help="turn daily checks on or off").add_argument("setting", choices=("on", "off", "default"))
    preview = sub.add_parser("preview", help="show a draft of the update notes as people will read it")
    preview.add_argument("draft", metavar="FILE")
    finish = sub.add_parser("finish", help="say whether this PC is waiting for a restart")
    finish.add_argument("--json", action="store_true")
    sub.add_parser("validate-source").add_argument("url")
    sub.add_parser("daily")
    sub.add_parser("me")
    return parser


def print_edge_status(status):
    print("Channel: Edge")
    print(f"Installed commit: {status['commit'][:12] or 'unknown'}")
    print(status["notice"])
    print(status["summary"])


def desktop_undo_notice(record):
    pending = record.get("pending") or {}
    if pending.get("desktop_first"):
        from promotion_login import undo_notice
        return undo_notice(pending)
    return ""


def main():
    if sys.argv[1:2] == ["route-hop"]:
        if len(sys.argv) != 3 or not sys.argv[2].isascii() or not sys.argv[2].isdigit():
            raise UpdateError("BrOS route steps must run through bro update.")
        route_hop(int(sys.argv[2]))
        return
    if sys.argv[1:2] == ["retry-halfpipe-desktop"]:
        retry_halfpipe_desktop(*sys.argv[2:], json.load(sys.stdin))
        return
    if sys.argv[1:2] == ["prepare-promotion-desktop"]:
        prepare_promotion_desktop(*sys.argv[2:])
        return
    if sys.argv[1:2] == ["recover-promotion-desktop"]:
        recover_promotion_desktop(*sys.argv[2:])
        return
    if sys.argv[1:2] == ["follow-system"]:
        with lock(HOME, wait=True):  # the cleanup at sign-in may have it for a moment
            if len(sys.argv) > 2:
                follow_system(*sys.argv[2:], boot=True)
            elif match_system():
                with suppress(OSError, subprocess.SubprocessError):
                    run("notify-send", "--app-name=BrOS", "BrOS", "Your desktop and the system are on the same "
                        "version again.", timeout=4)
        return
    if sys.argv[1:2] == ["repair-promotion-pointer"]:
        repair_promotion_pointer(*sys.argv[2:])
        return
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
    if args.command == "preview":
        update_notes.preview(args.draft, active_version(), release_version, ROOT / "bin/bro")
        return
    if args.command == "finish":
        finish_update.answer(args.json)
        return
    if args.command in {"status", "source", "set-source", "channel", "set-channel", "auto"}:
        saved = saved_settings()
        config = {"source": "", "channel": "stable", "auto": False} | saved
    else:
        config = defaults()
    if args.command == "status":
        if config["channel"] == "edge":
            REPO = EDGE_REPO
        status_data = {"available": False, "checked_at": None, "error": None, "tag": None, "summary": None, "packages": []}
        source = config["source"]
        record = read(RECORD, {})
        warning = desktop_undo_notice(record)
        origin = None
        if args.json and not warning and not config.get("source_override"):
            origin = installed_origin(archive=False)
            source = source or origin or ""
        if warning:
            status_data["error"] = warning
        elif config["channel"] == "edge":
            status_data |= edge_status(config | {"source": source}, refresh_refs=not args.json)
        else:
            try:
                if not args.json:
                    source = update_source(config)
                cached = read(STATUS, {})
                if cached.get("source", config["source"]) == source:
                    status_data |= cached
            except (OSError, ValueError, UpdateError, subprocess.SubprocessError) as error:
                status_data["error"] = str(error)
        status_data |= {key: config[key] for key in ("channel", "auto")} | {"source": source}
        tag = status_data["tag"]
        label = format_release(tag, status_data.get("display_name")) if tag else "Edge"
        if args.json:
            version = active_version()
            if not version:
                baseline = ROOT / "VERSION"
                fields = baseline.read_text().split() if baseline.is_file() else []
                version = f"v{fields[0]}" if fields else "Unknown"
            if warning:
                version = "Undo interrupted"
            status_data["update"] = {
                "auto": "on" if status_data["auto"] else "off",
                "source": status_data["source"],
                "channel": status_data["channel"],
                "version": version,
                "display_name": None if warning else installed_display_name(version),
                "trust": signer_fingerprint(),
                "summary": (status_data["summary"] if status_data["available"] and status_data["summary"]
                            else "No release summary available"),
                "result": (status_data["error"] or status_data.get("notice")
                           or (f"Update available ({label})" if status_data["available"]
                               else "Up to date" if status_data["checked_at"] else "No check yet")),
            }
            # What is still owed comes first. The offer's own forecast waits behind it.
            owed = finish_update.waiting()
            forecast = status_data.get("finish") if status_data["available"] else None
            status_data["finish"] = (finish_update.words(owed) if owed != "none"
                                     else finish_update.words(forecast, before=True) if forecast in finish_update.LEVELS else None)
            status_data.pop("_source_record", None)
            status_data.update(preference_state(saved, origin))
            status_data["reading"] = update_notes.kept()
            print(json.dumps(update_notes.previewed(status_data)))
        elif warning:
            print(warning)
        elif config["channel"] == "edge":
            print_edge_status(status_data)
        elif status_data["available"]:
            print(f"Update available: {label if tag else 'edge'} — {status_data['summary']}")
            if status_data.get("finish") in finish_update.LEVELS:
                print(finish_update.offered(status_data["finish"]))
        else:
            print(status_data["error"] or status_data.get("notice") or "No update recorded. Run bro update check.")
        return
    installed_source = args.command in {"source", "set-source"} and os.environ.get("HYPRBRO_INSTALL_LOCKED") == "1"
    with (nullcontext() if installed_source else lock(HOME)) as lock_fd:
        record = read(RECORD, {})
        if not installed_source:
            settle_source_migration(record)
        config = defaults()
        if (config["channel"] == "edge" or record.get("current", {}).get("local_edge")
                or record.get("pending", {}).get("local_edge")):
            REPO = EDGE_REPO
        if args.command in {"daily", "check"} and (warning := desktop_undo_notice(record)):
            print(warning)
            return
        if args.command == "undo" and args.confirm and args.release is None:
            # Studio can offer the retained release without a second prompt.
            kept = (record.get("previous") or {}).get("tag")
            if not record.get("pending") and kept and after_failed_apply(record, record.get("current", {}).get("commit")):
                args.release = kept
            else:
                if not record.get("pending"):
                    undo_candidate(record, active_commit(), False)
                if os.environ.get("HYPRBRO_NO_LIVE") == "1":
                    raise UpdateError("Undo requires administrator access and is unavailable in this test session.")
                question, detail = confirm_undo(record, kept)
                if run(ROOT / "core/update/askpass", "--confirm", question, detail, capture=False,
                       check=False).returncode:
                    raise UpdateError("Undo canceled.")
        match args.command:
            case "source" | "set-source":
                saved = saved_settings()
                if args.restore or args.url == "inherit":
                    if installed_source:
                        raise UpdateError("Cannot restore a preference during installation.")
                    previous = restore_source(args.url) if args.restore else {}
                    source = previous.get("source") or installed_origin(archive=False) or ""
                    for key in ("source", "source_override", "source_managed_by"):
                        saved.pop(key, None)
                    saved.update(previous)
                else:
                    if args.url != "default":
                        validate_source(args.url)
                    source = ((installed_origin(archive=not args.preference) or PUBLIC_STABLE)
                              if args.url == "default" else args.url)
                    # Editing one preference must not enroll trust. Native
                    # setup and require_trust still perform normal enrollment.
                    if not args.preference:
                        seed_trust()
                    if args.url == "default":
                        saved.pop("source_override", None)
                    elif not installed_source:
                        saved["source_override"] = True
                    if not installed_source and (args.url != "default" or source != config["source"]):
                        saved.pop("source_managed_by", None)
                    saved["source"] = source
                save(CONFIG / "config.json", saved)
                try:
                    cached = read(STATUS, {})
                except (OSError, ValueError):
                    cached = None
                if not isinstance(cached, dict) or cached.get("source", config["source"]) != source:
                    STATUS.unlink(missing_ok=True)
                print(f"Update source set to {source}" if source else "No update source configured.")
            case "channel" | "set-channel":
                if args.value:
                    channel = "stable" if args.value == "default" else args.value
                    set_channel(config, channel, inherit=args.value == "default")
                    if args.value == "edge":
                        print("Edge installs commits from your local checkout.")
                print(channel if args.value else config["channel"])
            case "auto":
                auto(config, args.setting == "on", inherit=args.setting == "default")
            case "trust":
                trust(args.pubkey)
            case "daily":
                now = int(time.time())
                last = read(STATE / "last-attempt.json", 0)
                if (config["auto"] and config["channel"] == "stable" and update_source(config)
                        and now - last >= 86400 and not metered()):
                    save(STATE / "last-attempt.json", now)
                    report(config, quiet=True)
            case "check":
                if config["channel"] == "edge":
                    print_edge_status(edge_status(config, refresh_refs=True))
                elif update_source(config):
                    report(config, quiet=False)
                else:
                    print("No update source configured. Say: bro set the update source to URL.")
            case _:
                apply(config, "undo" if args.command == "undo" else args.to, lock_fd=lock_fd,
                      undo_to=getattr(args, "release", None))
                app_graphics.after_update()


def interrupted(_signal, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    try:
        main()
    except (UpdateError, OSError, ValueError, KeyError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        print(f"bro update: {error or 'Interrupted.'}", file=sys.stderr)
        if not isinstance(error, KeyboardInterrupt) and (
                len(sys.argv) == 1 or sys.argv[1] in {"check", "undo", "--to"} or sys.argv[1].startswith("--to=")):
            print("To share this problem with BrOS support, run: bro report an update problem", file=sys.stderr)
        sys.exit(1)
