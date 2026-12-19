"""Consent, scheduling and the bounded local report outbox."""

import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ORGANIZATION = "bros-workshop"
REPOSITORY_NAME = re.compile(
    r"signal-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)
UNITS = (
    "hyprbro-report-weekly.timer",
    "hyprbro-report-crash.path",
    "hyprbro-report-coredump.path",
    "hyprbro-report-retry.path",
)
KEY_ATTRIBUTES = ("service", "BrOS Signal", "host", "github.com")
TOKEN_PATTERN = re.compile(r"github_pat_[A-Za-z0-9_]{20,255}")
CRASH_MARKER = re.compile(r"hyprlandCrashReport[0-9]{1,10}\.txt")
HOUR = 3600
DAY = 24 * HOUR
CRASH_INTERVAL = DAY
MAX_AGE = 7 * DAY
MAX_ATTEMPTS = 5
MAX_BODY_BYTES = 60000


class DeliveryDeferred(Exception):
    """The sender knows that no issue was created and the attempt can be retried."""


def state_dir():
    xdg = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    if not xdg.is_absolute():
        xdg = Path.home() / ".local/state"
    return Path(os.environ.get("HYPRBRO_STATE") or xdg / "hyprbro") / "report"


def default_state():
    return {"enabled": False, "include_name": False}


def private_write(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as staging:
        try:
            json.dump(value, staging, ensure_ascii=True)
            staging.write("\n")
            staging.flush()
            os.fsync(staging.fileno())
            os.replace(staging.name, path)
        finally:
            Path(staging.name).unlink(missing_ok=True)


def read_json(path):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def command_output(*command):
    try:
        return subprocess.check_output(
            command, text=True, timeout=3, stderr=subprocess.DEVNULL,
            env={**os.environ, "LC_ALL": "C"},
        ).strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ""


def systemctl_disabled():
    return any(os.environ.get(name) == "1" for name in ("HYPRBRO_NO_SYSTEMCTL", "HYPRBRO_NO_LIVE", "HYPRBRO_DRY_RUN"))


def schedule(enabled):
    if systemctl_disabled():
        return True
    unit_dir = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd/user"
    if not (unit_dir / UNITS[0]).exists():
        return True
    action = ["enable" if enabled else "disable", "--now", *UNITS]
    try:
        result = subprocess.run(
            ["systemctl", "--user", "--quiet", *action], timeout=12,
            check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if not enabled:
            stop = subprocess.run(
                ["systemctl", "--user", "--quiet", "stop", "hyprbro-report-retry.timer"],
                timeout=12, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if stop.returncode:
                return False
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def repository_for(machine):
    name = f"signal-{machine}"
    if REPOSITORY_NAME.fullmatch(name) is None:
        raise ValueError("The report repository must use a BrOS Signal machine ID.")
    return f"{ORGANIZATION}/{name}"


def keyring_token(repo):
    token = command_output("secret-tool", "lookup", *KEY_ATTRIBUTES, "repository", repo)
    return token if TOKEN_PATTERN.fullmatch(token) else None


def save_token(repo, token):
    if TOKEN_PATTERN.fullmatch(token) is None:
        raise ValueError("Enter a fine-grained GitHub personal access token.")
    try:
        subprocess.run(
            ["secret-tool", "store", "--label=BrOS Signal", *KEY_ATTRIBUTES, "repository", repo],
            input=token, text=True, timeout=60, check=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError("The system keyring is unavailable. Unlock it and try again.") from None


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GitHubSender:
    def __init__(self, token):
        if TOKEN_PATTERN.fullmatch(token) is None:
            raise ValueError("Enter a fine-grained GitHub personal access token.")
        self.token = token
        self.opener = build_opener(ProxyHandler({}), NoRedirects())

    def _request(self, repo, suffix="", *, body=None, expected=200):
        org, _, name = repo.partition("/")
        if org != ORGANIZATION or REPOSITORY_NAME.fullmatch(name) is None:
            raise ValueError("Invalid BrOS Signal repository.")
        if body is not None:
            body = json.dumps(body, ensure_ascii=True).encode("ascii")
        request = Request(
            f"https://api.github.com/repos/{repo}{suffix}", data=body,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "BrOS-Signal",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with self.opener.open(request, timeout=8) as response:
                if response.status != expected:
                    raise ValueError("Unexpected Signal response.")
                if body is None:
                    return json.loads(response.read(256 * 1024))
        except HTTPError as error:
            error.close()
            if body is None or 300 <= error.code < 500:
                raise DeliveryDeferred from None
            raise
        except (OSError, URLError, ValueError):
            if body is None:
                raise DeliveryDeferred from None
            raise

    def is_private(self, repo):
        metadata = self._request(repo)
        return (
            isinstance(metadata, dict)
            and metadata.get("full_name") == repo
            and metadata.get("private") is True
            and metadata.get("visibility") == "private"
            and metadata.get("has_issues") is True
        )

    def create_issue(self, repo, body):
        self._request(repo, "/issues", body={"title": "BrOS Signal", "body": body}, expected=201)


def network_is_safe():
    """Require affirmative, unmetered managed profiles for every default route."""
    routes = []
    for family in ("-4", "-6"):
        try:
            # An empty routing table is valid. A failed query is not.
            output = subprocess.check_output(
                ("ip", family, "-json", "route", "show", "table", "all", "default"),
                text=True, timeout=3, stderr=subprocess.DEVNULL,
            )
            family_routes = json.loads(output)
            if not isinstance(family_routes, list):
                return False
            routes.extend(family_routes)
        except (OSError, ValueError, subprocess.SubprocessError):
            return False
    devices = set()
    for route in routes:
        if not isinstance(route, dict) or route.get("nexthops"):
            return False
        device = route.get("dev")
        if not isinstance(device, str) or not device:
            return False
        devices.add(device)
    if not devices or len(devices) > 4:
        return False
    if command_output("nmcli", "-g", "CONNECTIVITY,METERED", "general").split(":") != ["full", "no"]:
        return False
    for device in sorted(devices):
        details = command_output(
            "nmcli", "-t", "-g", "GENERAL.TYPE,GENERAL.METERED,GENERAL.CON-UUID",
            "device", "show", device,
        ).splitlines()
        if len(details) != 3 or details[0] not in {"ethernet", "wifi"} or details[1] != "no":
            return False
        profile = details[2]
        if details[0] == "wifi" and command_output(
            "nmcli", "-g", "802-11-wireless.mode", "connection", "show", "uuid", profile,
        ) not in {"infrastructure", "--"}:
            return False
        if command_output(
            "nmcli", "-g", "connection.metered", "connection", "show", "uuid", profile,
        ) != "no":
            return False
        for family in ("ipv4.method", "ipv6.method"):
            method = command_output("nmcli", "-g", family, "connection", "show", "uuid", profile)
            if method not in {"auto", "manual", "disabled", "ignore", "link-local", "dhcp"}:
                return False
    return True



def crash_marker_since(since, now):
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    if not cache.is_absolute():
        cache = Path.home() / ".cache"
    newest = since
    try:
        with os.scandir(cache / "hyprland") as markers:
            for index, marker in enumerate(markers):
                if index >= 2048:
                    break
                if not CRASH_MARKER.fullmatch(marker.name):
                    continue
                try:
                    info = marker.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode) and info.st_size > 0 and info.st_mtime <= now:
                    newest = max(newest, info.st_mtime)
    except OSError:
        pass
    return newest


def coredump_since(since, now):
    from preview import PROCESSES

    uid = str(os.geteuid())
    fields = "__REALTIME_TIMESTAMP,COREDUMP_UID,COREDUMP_COMM"
    data = command_output(
        "journalctl", "--no-pager", "--quiet", f"--since=@{int(since)}", "--lines=64",
        "--output=json", f"--output-fields={fields}",
        "MESSAGE_ID=fc2e22bc6ee647b6b90729ab34a250b1", f"COREDUMP_UID={uid}",
        *(f"COREDUMP_COMM={name}" for name in sorted(PROCESSES)),
    )
    newest = since
    for line in data.splitlines()[:64]:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if (
            not isinstance(row, dict)
            or row.get("COREDUMP_UID") != uid
            or row.get("COREDUMP_COMM") not in PROCESSES
        ):
            continue
        stamp = row.get("__REALTIME_TIMESTAMP")
        if isinstance(stamp, str) and re.fullmatch(r"[0-9]{15,17}", stamp):
            epoch = int(stamp) / 1_000_000
            if epoch <= now:
                newest = max(newest, epoch)
    return newest

class Reports:
    def __init__(self, directory=None, *, sender=None, safe_network=network_is_safe, clock=time.time, use_keyring=False):
        self.directory = Path(directory) if directory is not None else state_dir()
        self.consent = self.directory / "consent.json"
        self.identity = self.directory / "identity.json"
        self.connection = self.directory / "connection.json"
        self.queue = self.directory / "pending.json"
        self.sender = sender
        self.safe_network = safe_network
        self.clock = clock
        self.use_keyring = use_keyring

    @contextlib.contextmanager
    def locked(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(self.directory / "lock", os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(descriptor, "r") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def preferences(self, *, strict=False):
        if strict:
            try:
                data = json.loads(self.consent.read_text())
            except FileNotFoundError:
                return default_state()
            except (OSError, ValueError):
                data = None
            if (not isinstance(data, dict) or type(data.get("enabled")) is not bool
                    or type(data.get("include_name", False)) is not bool):
                raise ValueError("Could not read report permission. Turn reporting off to reset it.")
        else:
            data = read_json(self.consent)
        if data.get("enabled") is not True:
            return default_state()
        return {**data, "include_name": data.get("include_name") is True}

    def configure(self, *, enabled=None, include_name=None, sync=False):
        with self.locked():
            preferences = self.preferences(strict=enabled is not False)
            if include_name is not None and not preferences["enabled"]:
                raise ValueError("Turn on reporting before changing name sharing.")
            if enabled is False:
                # Revoke first so a failure while cleaning up cannot reauthorize delivery.
                private_write(self.consent, default_state())
                self.queue.unlink(missing_ok=True)
                if sync and not schedule(False):
                    raise ValueError("Reporting is off. The schedule could not stop. Check your user services.")
                return
            granting = enabled is True and not preferences["enabled"]
            if enabled is True:
                if not preferences["enabled"]:
                    # A previous revocation may have been interrupted after saving
                    # consent but before clearing a report that included a name.
                    self.queue.unlink(missing_ok=True)
                    preferences["enabled_since"] = self.clock()
                if sync and not schedule(True):
                    current = "off" if granting else "still on"
                    raise ValueError(f"Reporting is {current}. The schedule could not start. Check your user services.")
                preferences["enabled"] = True
            if include_name is not None and preferences["include_name"] != include_name:
                self.queue.unlink(missing_ok=True)
                preferences["include_name"] = include_name
            try:
                if sync and enabled is True:
                    self._machine_id()
                private_write(self.consent, preferences)
            except OSError:
                if granting and sync:
                    schedule(False)
                raise

    def machine_id(self):
        with self.locked():
            return self._machine_id()

    def _machine_id(self):
        value = read_json(self.identity).get("machine_id")
        if isinstance(value, str):
            try:
                identifier = uuid.UUID(value)
                if identifier.version == 4:
                    return str(identifier)
            except ValueError:
                pass
        value = str(uuid.uuid4())
        private_write(self.identity, {"machine_id": value})
        return value

    def detect_crash(self, *, coredump=False):
        if not self.preferences()["enabled"]:
            return False
        with self.locked():
            preferences = self.preferences()
            if not preferences["enabled"]:
                return False
            now = self.clock()
            kind = "coredump_seen" if coredump else "crash_seen"
            since = max(
                preferences.get("enabled_since", now), preferences.get(kind, 0), now - DAY,
            )
            newest = coredump_since(since, now) if coredump else crash_marker_since(since, now)
            if newest == since:
                return False
            preferences[kind] = newest
            private_write(self.consent, preferences)
            return True

    def _sender(self, repo):
        if self.sender is not None:
            return self.sender
        if self.use_keyring:
            token = keyring_token(repo)
            if token:
                return GitHubSender(token)
        return None

    def connect(self, token):
        repo = repository_for(self.machine_id())
        with self.locked():
            save_token(repo, token)
            private_write(self.connection, {"repository": repo})

    def sync_schedule(self):
        with self.locked():
            return schedule(self.preferences()["enabled"])

    def stop_retry(self):
        if not systemctl_disabled():
            command_output(
                "systemctl", "--user", "--no-block", "stop", "hyprbro-report-retry.timer",
            )

    def preview(self, build, render):
        machine = self.machine_id()
        with self.locked():
            preferences = self.preferences()
            pending = self._pending(int(self.clock())) if preferences["enabled"] else {}
            if pending:
                return pending["body"]
            return render(build(machine, include_name=preferences["include_name"]))

    def status(self):
        preferences = self.preferences(strict=True)
        pending = self._pending(int(self.clock())) if preferences["enabled"] else {}
        machine = read_json(self.identity).get("machine_id")
        repo = repository_for(machine) if REPOSITORY_NAME.fullmatch(f"signal-{machine}") else None
        return {
            "enabled": preferences["enabled"],
            "include_name": preferences["include_name"],
            "machine_id": machine if repo else None,
            "repository": repo,
            "connected": self.sender is not None or (
                bool(repo) and read_json(self.connection).get("repository") == repo
            ),
            "pending": bool(pending),
            "last_result": preferences.get("last_result"),
        }

    def deliver(self, reason, build, render):
        if not self.preferences()["enabled"]:
            return "disabled"
        machine = self.machine_id()
        repo = repository_for(machine)
        # Send and consent changes use the same lock. Once off (or name off)
        # returns, a subsequent request cannot use superseded consent.
        with self.locked():
            preferences = self.preferences()
            if not preferences["enabled"]:
                return "disabled"
            now = int(self.clock())
            pending = self._pending(now)
            if not pending:
                self.queue.unlink(missing_ok=True)
                if reason == "retry":
                    return "empty"
            sender = self._sender(repo)
            if sender is None:
                if pending and now >= pending["next"]:
                    return self._defer(preferences, pending, now)
                return "queued" if pending else "unavailable"
            if reason == "crash":
                last = preferences.get("last_crash")
                if isinstance(last, int) and now - last < CRASH_INTERVAL:
                    return "rate-limited"
                preferences["last_crash"] = now
                private_write(self.consent, preferences)
            if not pending:
                body = render(build(machine, include_name=preferences["include_name"]))
                if len(body.encode("utf-8")) > MAX_BODY_BYTES:
                    raise ValueError("The report exceeds the issue body limit.")
                pending = {"body": body, "created": now, "attempts": 0, "next": now}
                private_write(self.queue, pending)
            if now < pending["next"]:
                return "queued"
            if not self.safe_network():
                return self._defer(preferences, pending, now)
            try:
                if sender.is_private(repo) is not True:
                    return self._defer(preferences, pending, now)
                if not self.safe_network():
                    return self._defer(preferences, pending, now)
            except DeliveryDeferred:
                return self._defer(preferences, pending, now)
            # Remove before submission so a terminated or uncertain attempt
            # is not automatically repeated.
            self.queue.unlink()
            try:
                sender.create_issue(repo, pending["body"])
            except DeliveryDeferred:
                return self._defer(preferences, pending, now)
            except Exception:
                return self._record(preferences, "uncertain")
            return self._record(preferences, "sent")

    def _pending(self, now):
        value = read_json(self.queue)
        if (
            type(value.get("created")) is int
            and 0 <= now - value["created"] < MAX_AGE
            and type(value.get("next")) is int
            and value["created"] <= value["next"] <= value["created"] + MAX_AGE
            and type(value.get("attempts")) is int
            and 0 <= value["attempts"] < MAX_ATTEMPTS
            and isinstance(value.get("body"), str)
            and len(value["body"].encode("utf-8", "surrogatepass")) <= MAX_BODY_BYTES
        ):
            return value
        return {}

    def _record(self, preferences, result):
        preferences["last_result"] = result
        private_write(self.consent, preferences)
        return result

    def _defer(self, preferences, pending, now):
        pending["attempts"] += 1
        if pending["attempts"] >= MAX_ATTEMPTS:
            self.queue.unlink(missing_ok=True)
            return self._record(preferences, "expired")
        pending["next"] = now + HOUR * 2 ** (pending["attempts"] - 1)
        private_write(self.queue, pending)
        return self._record(preferences, "queued")
