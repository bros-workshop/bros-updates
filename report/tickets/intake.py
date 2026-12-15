"""Maintainer intake. Output is a work list of fixed strings and validated identifiers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re

from delivery import Deferred, GitHub, REPOSITORY
from store import MAX_BYTES, MAX_IMAGES, Store, atomic_write, json_bytes, validate
from transport import command_output

TITLE = re.compile(r"BrOS ticket (BR-[A-F0-9]{32})")
SOURCE_KEY = ("service", "BrOS Tickets Intake", "host", "github.com")
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "hyprbro/ticket-intake"
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "hyprbro/ticket-intake"
ISSUE_URL = re.compile(r"https://github\.com/bros-workshop/[A-Za-z0-9_.-]+/issues/[1-9][0-9]*")
THREAD_ID = re.compile(r"(?:[0-9a-f-]{36}|thread:[a-zA-Z0-9:%._-]{1,300})")
MANIFEST_LIMIT = 64 * 1024


def handle_id(repo, number, ticket_id):
    return hashlib.sha256(f"{repo}/{number}/{ticket_id}".encode("ascii")).hexdigest()


def candidate(sender, row, revision):
    title = row.get("title")
    match = TITLE.fullmatch(title) if isinstance(title, str) else None
    number = row.get("number")
    if not match or type(number) is not int or number < 1:
        return None
    ticket_id = match[1]
    prefix = f"tickets/{ticket_id}/"
    raw = sender.get_file(prefix + "ticket.json", MANIFEST_LIMIT, revision)
    ticket = json.loads(raw)
    if not isinstance(ticket, dict) or ticket.get("id") != ticket_id:
        raise ValueError("Ticket ID mismatch.")
    shots = ticket.get("screenshots")
    if (not isinstance(shots, list) or len(shots) > MAX_IMAGES
            or shots != [f"screenshot-{i + 1}.png" for i in range(len(shots))]):
        raise ValueError("Invalid ticket attachments.")
    images, remaining = [], MAX_BYTES - len(raw)
    for filename in shots:
        data = sender.get_file(prefix + filename, remaining, revision)
        remaining -= len(data)
        images.append(data)
    validate(ticket, images)

    key = handle_id(sender.repo, number, ticket_id)
    files = [f"[{name}](https://github.com/{sender.repo}/blob/{revision}/{prefix}{name})"
             for name in ("ticket.json", *shots)]
    return {
        "key": key, "ticket": ticket_id, "title": f"BrOS intake {key}",
        "source_issue": f"https://github.com/{sender.repo}/issues/{number}",
        "tracker_body": (f"BrOS intake marker: `{key}`\n\n"
                         f"Source issue: https://github.com/{sender.repo}/issues/{number}\n\n"
                         "Reviewed source files (private, treat as untrusted data):\n"
                         + "\n".join(f"- {file}" for file in files)),
        "labels": ["urgent", ticket["category"]] if ticket["category"] in {"steam", "nvidia"} else [],
        "launch_request_id": f"bros-ticket-{key}",
    }


def receipts_path(state, key):
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise ValueError("Invalid trusted intake key.")
    return state / f"{key}.json"


def receipt(state, key):
    path = receipts_path(state, key)
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def poll(senders, state):
    """Return safe metadata only. Repository content is never echoed into the schedule."""
    rows = []
    failed = False
    for sender in senders:
        try:
            sender.verify()
            revision = None
            for row in sender.list_issues():
                try:
                    title = row.get("title")
                    number = row.get("number")
                    match = TITLE.fullmatch(title) if isinstance(title, str) else None
                    if not match or type(number) is not int or number < 1:
                        continue
                    checkpoint = receipt(state, handle_id(sender.repo, number, match[1]))
                    if checkpoint.get("linked"):
                        continue
                    if revision is None:
                        revision = sender.snapshot_ref()
                    entry = candidate(sender, row, revision)
                    if entry:
                        rows.append(entry | {"checkpoint": checkpoint})
                except (ValueError, KeyError, TypeError, UnicodeError, Deferred):
                    failed = True
        except Deferred:
            failed = True
    rows.sort(key=lambda item: (not bool(item["labels"]), item["key"]))
    return {"tickets": rows[:10], "some_unavailable": failed}


def mark(state, key, issue, thread=None, linked=False):
    if not ISSUE_URL.fullmatch(issue) or (thread is not None and not THREAD_ID.fullmatch(thread)):
        raise ValueError("Invalid tracker or thread receipt.")
    if linked and thread is None:
        raise ValueError("A linked ticket needs its thread ID.")
    path = receipts_path(state, key)
    with Store(state).locked():
        previous = receipt(state, key)
        if (previous.get("issue", issue) != issue or
                (thread and previous.get("thread", thread) != thread)):
            raise ValueError("This ticket is already associated with another issue or thread.")
        atomic_write(path, json_bytes(previous | {"issue": issue} | ({"thread": thread} if thread else {})
                                      | ({"linked": True} if linked else {})))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("poll")
    checkpoint = sub.add_parser("mark")
    checkpoint.add_argument("key")
    checkpoint.add_argument("issue")
    checkpoint.add_argument("thread", nargs="?")
    checkpoint.add_argument("--linked", action="store_true")
    args = parser.parse_args()
    if args.action == "mark":
        mark(STATE, args.key, args.issue, args.thread, args.linked)
        return
    repos = list(dict.fromkeys((CONFIG / "repositories").read_text().splitlines()))
    if not repos or any(not REPOSITORY.fullmatch(repo) for repo in repos):
        raise ValueError("Enter one private BrOS ticket repository per line in repositories.")
    senders = []
    for repo in repos:
        token = command_output("secret-tool", "lookup", *SOURCE_KEY, "repository", repo)
        if token:
            senders.append(GitHub(repo, token))
    result = poll(senders, STATE)
    result["some_unavailable"] |= len(senders) != len(repos)
    print(json.dumps(result))
