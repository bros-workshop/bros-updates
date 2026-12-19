"""GitHub adapter for a single installation and the transport-independent outbox."""
import base64
import hashlib
import json
import os
import re
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from store import atomic_write, json_bytes, unpack
from transport import NoRedirects, TOKEN_PATTERN, command_output, network_is_safe

REPOSITORY = re.compile(r"bros-workshop/tickets-[0-9a-f]{32}")
KEY = ("service", "BrOS Tickets", "host", "github.com")
API = "https://api.github.com"
DISCLOSURE = (
    "Delivery puts the reviewed ticket in your private BrOS GitHub repository. "
    "Authorized BrOS developers, GitHub, and the configured T3 Code model provider can process the report. "
    "Queueing authorizes automatic retries on unmetered connections. You can choose to send once on a metered connection."
)


class Deferred(RuntimeError):
    pass


class IssueRejected(Deferred):
    """GitHub confirmed that the issue POST was rejected."""


class GitHub:
    def __init__(self, repo, token, opener=None):
        if not REPOSITORY.fullmatch(repo) or not TOKEN_PATTERN.fullmatch(token):
            raise ValueError("Invalid BrOS Tickets enrollment.")
        self.repo = repo
        self.token = token
        self.opener = opener or build_opener(ProxyHandler({}), NoRedirects())

    def request(self, suffix="", *, method="GET", value=None, missing=False, raw_limit=None, metadata=False):
        accept = "application/vnd.github+json"
        if raw_limit is not None:
            accept = "application/vnd.github.raw+json"
        elif metadata:
            accept = "application/vnd.github.object+json"
        request = Request(f"{API}/repos/{self.repo}{suffix}",
                          data=json_bytes(value) if value is not None else None, method=method, headers={
                              "Accept": accept, "Authorization": f"Bearer {self.token}",
                              "Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28",
                              "User-Agent": "BrOS-Tickets",
                          })
        try:
            with self.opener.open(request, timeout=12) as response:
                limit = raw_limit if raw_limit is not None else 10 * 1024 * 1024
                raw = response.read(limit + 1)
                if len(raw) > limit:
                    if raw_limit is not None:
                        raise ValueError("Oversized ticket file.")
                    raise Deferred("GitHub returned more data than this ticket can use.")
                return raw if raw_limit is not None else json.loads(raw)
        except HTTPError as error:
            error.close()
            if missing and error.code == 404:
                return None
            if method == "POST" and suffix == "/issues" and error.code in {400, 401, 403, 404, 422, 429}:
                raise IssueRejected(f"GitHub rejected the submission (HTTP {error.code}).") from None
            raise Deferred(f"GitHub returned HTTP {error.code}.") from None
        except (OSError, URLError, json.JSONDecodeError):
            raise Deferred("GitHub could not confirm the request.") from None

    def verify(self):
        info = self.request()
        if (not isinstance(info, dict) or info.get("full_name") != self.repo or info.get("visibility") != "private"
                or info.get("private") is not True or info.get("has_issues") is not True):
            raise Deferred("The enrolled repository is not a private BrOS ticket repository.")

    def list_issues(self):
        for page in range(1, 11):
            rows = self.request(f"/issues?state=all&per_page=100&page={page}")
            if not isinstance(rows, list):
                raise Deferred("GitHub returned an invalid issue list.")
            yield from (row for row in rows if isinstance(row, dict) and "pull_request" not in row)
            if len(rows) < 100:
                return
        raise Deferred("The BrOS ticket repository has too many issues to reconcile safely.")

    def ensure_file(self, path, data):
        suffix = "/contents/" + path
        current = self.request(suffix, missing=True, metadata=True)
        if current is None:
            self.request(suffix, method="PUT", value={
                "message": "Add reviewed BrOS ticket file",
                "content": base64.b64encode(data).decode("ascii"),
            })
            return
        expected = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        if not isinstance(current, dict) or current.get("type") != "file" or current.get("sha") != expected:
            raise Deferred("An existing remote ticket file differs from the reviewed copy.")

    def snapshot_ref(self):
        result = self.request("/commits/HEAD")
        revision = result.get("sha") if isinstance(result, dict) else None
        if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{40}", revision):
            raise Deferred("GitHub did not identify the ticket repository revision.")
        return revision

    def get_file(self, path, limit, revision):
        if not re.fullmatch(r"[a-f0-9]{40}", revision):
            raise ValueError("Invalid ticket repository revision.")
        data = self.request("/contents/" + path + "?ref=" + revision, missing=True, raw_limit=limit)
        if data is None:
            raise ValueError("The ticket file is missing.")
        return data

    def deliver(self, ticket, images, attempt):
        self.verify()
        ticket_id = ticket["id"]
        title = f"BrOS ticket {ticket_id}"
        matches = [row["number"] for row in self.list_issues() if row.get("title") == title]
        if len(matches) == 1 and type(matches[0]) is int and matches[0] > 0:
            return matches[0]
        if matches:
            raise Deferred("This ticket matches multiple remote issues. Ask a BrOS developer to reconcile it.")
        folder = f"tickets/{ticket_id}"
        for name, data in zip(ticket["screenshots"], images):
            self.ensure_file(f"{folder}/{name}", data)
        self.ensure_file(f"{folder}/ticket.json", json_bytes(ticket))
        # Persist the pending POST before the call. A lost response must be reconciled
        # from the issue list. A second POST would risk duplicate tickets.
        attempt()
        result = self.request("/issues", method="POST", value={
            "title": title, "body": f"Reviewed ticket files: `{folder}/`",
        })
        if not isinstance(result, dict) or type(result.get("number")) is not int or result["number"] <= 0:
            raise Deferred("GitHub did not return a ticket number.")
        return result["number"]

    def status(self, number):
        self.verify()
        if type(number) is not int or number <= 0:
            raise ValueError("Invalid issue number.")
        issue = self.request(f"/issues/{number}")
        replies = self.request(f"/issues/{number}/comments?sort=created&direction=desc&per_page=10")
        if not isinstance(issue, dict) or not isinstance(replies, list):
            raise Deferred("GitHub returned an invalid ticket status.")
        status = "Closed" if issue.get("state") == "closed" else "Received"
        notes = ["".join(c for c in row["body"][:1600] if c in "\n\t" or ord(c) >= 32)
                 for row in replies if isinstance(row, dict)
                 and row.get("author_association") in {"OWNER", "MEMBER", "COLLABORATOR"}
                 and isinstance(row.get("body"), str)][:5]
        return status, notes


def repository(store):
    try:
        value = (store.root / "repository").read_text().strip()
    except OSError:
        return ""
    return value if REPOSITORY.fullmatch(value) else ""


def adapter(store):
    repo = repository(store)
    if not repo:
        raise Deferred("Ticket delivery is not set up. You can export this ticket.")
    token = command_output("secret-tool", "lookup", *KEY, "repository", repo)
    if not TOKEN_PATTERN.fullmatch(token):
        raise Deferred("Unlock your keyring to use ticket delivery.")
    return GitHub(repo, token)


def enroll(store, repo, token):
    github = GitHub(repo, token)
    github.verify()
    with store.locked():
        current = repository(store)
        if current and current != repo and store.ids():
            raise ValueError("This installation already has tickets in a different private repository.")
        subprocess.run(["secret-tool", "store", "--label=BrOS Tickets", *KEY, "repository", repo],
                       input=token, text=True, check=True, timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        atomic_write(store.root / "repository", (repo + "\n").encode())


def fingerprint(ticket, images):
    manifest_hash = hashlib.sha256(json_bytes(ticket)).digest()
    return hashlib.sha256(manifest_hash + b"".join(hashlib.sha256(image).digest()
                                                   for image in images)).hexdigest()


def retry_timer(enable):
    if os.environ.get("HYPRBRO_NO_SYSTEMCTL") == "1" or os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return False
    try:
        subprocess.run(["systemctl", "--user", "enable" if enable else "disable", "--now",
                        "hyprbro-tickets-retry.timer"], check=True, timeout=10,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def pending(store):
    # Hold the outbox lock through disarming so a concurrent queue cannot lose its timer.
    for ticket_id in store.ids():
        try:
            if store.read(ticket_id)["state"] == "queued":
                return True
        except (OSError, ValueError, KeyError):
            continue
    retry_timer(False)
    return False


def queue(store, ticket_id, reviewed, reviewed_images):
    with store.locked():
        record = store.read(ticket_id)
        ticket, images = unpack(record)
        if record["state"] != "saved" or ticket != reviewed or images != reviewed_images:
            raise ValueError("This ticket changed. Review it again before queueing.")
        if not repository(store):
            raise Deferred("Ticket delivery is not set up. You can export this ticket.")
        record.update(state="queued", destination=repository(store), retry=0,
                      approved=fingerprint(ticket, images))
        store.write(record)
        return retry_timer(True)


def deliver(store, ticket_id, *, metered=False, connect=adapter, unmetered=network_is_safe, force=False):
    if os.environ.get("HYPRBRO_NO_LIVE") == "1" and connect is adapter:
        return "Delivery is disabled in this test session."
    with store.locked():
        record = store.read(ticket_id)
        if record["state"] != "queued":
            return "This ticket is not queued."
        if not metered and not unmetered():
            return "Waiting for an unmetered connection."
        now = int(time.time())
        if not force and now < record.get("retry", 0):
            return record.get("notice", "")
        ticket, images = unpack(record)
        if fingerprint(ticket, images) != record.get("approved"):
            record.update(state="saved", notice="The saved copy changed. Review it again before delivery.")
            store.write(record)
            pending(store)
            return record["notice"]

        def attempt():
            if record.get("post_started"):
                raise Deferred("Waiting for GitHub to confirm the first submission. Ask a BrOS developer if this persists.")
            record["post_started"] = True
            store.write(record)

        try:
            sender = connect(store)
            if sender.repo != record["destination"]:
                raise Deferred("The approved delivery destination has changed.")
            number = sender.deliver(ticket, images, attempt)
        except Deferred as error:
            if isinstance(error, IssueRejected):
                record.pop("post_started", None)
            attempts = record.get("attempts", 0) + 1
            record.update(retry=now + min(6 * 3600, 60 * 2 ** min(attempts, 9)), attempts=attempts, notice=str(error))
        else:
            record.update(state="sent", issue=number, notice="Received")
        store.write(record)
        if record["state"] == "sent":
            pending(store)
        return record["notice"]


def refresh(store, ticket_id):
    if not network_is_safe():
        raise Deferred("Connect to an unmetered network to check for replies.")
    with store.locked():
        record = store.read(ticket_id)
        if record["state"] != "sent":
            return
        sender = adapter(store)
        if sender.repo != record["destination"]:
            raise Deferred("The approved delivery destination has changed.")
        result, replies = sender.status(record["issue"])
        record.update(notice=result, replies=replies)
        store.write(record)
