"""The local ticket workflow. The dialog can request actions; Python owns the transitions."""
from contextlib import contextmanager
import getpass
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

import pipeup
from capture import screenshot, windows
from delivery import DISCLOSURE, Deferred, deliver, enroll, queue, refresh, repository
from diagnostics import collect
from store import CATEGORIES, MAX_IMAGES, Store, atomic_write, json_bytes, snapshot, unpack
from transport import network_is_safe
from ticket_cli import parser

CATEGORIES_UI = [{"key": key, "label": label} for key, label in CATEGORIES.items()]
STATES = {"saved": "Saved on this device", "queued": "Queued for delivery", "sent": "Delivered"}


@contextmanager
def workspace():
    runtime = Path(pipeup._runtime_dir())
    with tempfile.TemporaryDirectory(dir=runtime, prefix="br-ticket-") as name:
        path = Path(name)
        capture_dir = path / "capture"
        capture_dir.mkdir(mode=0o700)
        yield path, capture_dir


def urls(path, images):
    links = []
    for index, data in enumerate(images):
        shot = path / f"review-{index}.png"
        shot.write_bytes(data)
        links.append(shot.as_uri())
    return links


def sections(ticket):
    rows = [
        {"label": "Description", "text": ticket["description"]},
        {"label": "Problem area", "text": CATEGORIES[ticket["category"]]},
    ]
    if ticket["name"]:
        rows.append({"label": "Name", "text": ticket["name"]})
    if ticket["diagnostics"]:
        rows.append({"label": "Diagnostics", "text": ticket["diagnostics"], "mono": True})
    return rows


def size_label(ticket, images):
    size = len(json_bytes(ticket)) + sum(map(len, images))
    shots = "screenshot" if len(images) == 1 else "screenshots"
    return f"{size:,} bytes · {len(images)} {shots}"


def folder(value):
    location = urlsplit(value)
    if location.scheme != "file" or location.netloc or location.query or location.fragment:
        raise ValueError("Choose a local folder or USB drive.")
    path = Path(unquote(location.path))
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("The chosen folder is unavailable.")
    return path


def compose(store, path, capture_dir, category):
    draft = {"description": "", "name": "", "category": category, "diagnostics": ""}
    kept = store.root / "draft.json"  # the words of a report that was closed before it was saved
    try:
        draft |= {key: value for key, value in json.loads(kept.read_bytes()).items() if isinstance(value, str)}
    except (OSError, ValueError, AttributeError):
        pass
    if category != "general" or draft["category"] not in CATEGORIES:
        draft["category"] = category
    images = []
    notice = ""
    page = "compose"
    ticket = None
    while True:
        title = "Report a problem" if page == "compose" else "Review your ticket"
        reply = pipeup.ticket(title, page=page, categories=CATEGORIES_UI, notice=notice,
                              shots=urls(path, images), **draft,
                              sections=sections(ticket) if ticket and page == "review" else [],
                              guidance=("You’ll review everything before saving." if page == "compose"
                                        else "Save ticket keeps it on this device."),
                              summary=(size_label(ticket, images)
                                       if ticket and page == "review" else ""))
        if reply is None:
            if page == "review":  # Escape there means one step back, as on every other page. The words stay.
                page = "compose"
                continue
            return None
        if page == "compose":
            for key in ("description", "name", "category"):
                if isinstance(reply.get(key), str):
                    draft[key] = reply[key]
            if draft["category"] not in CATEGORIES:
                draft["category"] = "general"
        action = reply.get("action")
        notice = ""
        if action == "cancel":
            if draft["description"].strip():
                with store.locked():
                    atomic_write(kept, json_bytes({key: draft[key] for key in ("description", "name", "category")}))
            else:
                kept.unlink(missing_ok=True)
            return None
        try:
            if action in {"region", "window"} and page == "compose" and len(images) < MAX_IMAGES:
                address = ""
                if action == "window":
                    choices = windows()
                    if not choices:
                        raise ValueError("No windows are available. Try picking a region.")
                    choice = pipeup.ticket("Pick a window", page="windows", tickets=choices)
                    address = choice.get("value") if choice and choice.get("action") == "open" else ""
                    if address not in {row["address"] for row in choices}:
                        continue
                image = screenshot(action, capture_dir, address)
                if image is not None:
                    answer = pipeup.ticket("Review screenshot", page="preview", candidate=True,
                                           shots=urls(path, [image]))
                    if answer and answer.get("action") == "include":
                        images.append(image)
                else:
                    notice = "No screenshot was added."
            elif action == "view":
                index = reply.get("value")
                if type(index) is int and 0 <= index < len(images):
                    pipeup.ticket("Review screenshot", page="preview", shots=urls(path, [images[index]]))
            elif action == "remove":
                index = reply.get("value")
                if type(index) is int and 0 <= index < len(images):
                    images.pop(index)
                    if page == "review":
                        ticket = snapshot(**draft, images=images)
            elif action == "diagnostics" and page == "compose":
                draft["diagnostics"] = collect(draft["category"])
            elif action == "omit-diagnostics":
                draft["diagnostics"] = ""
                if page == "review":
                    ticket = snapshot(**draft, images=images)
            elif action == "review" and page == "compose":
                ticket = snapshot(**draft, images=images)
                page = "review"
            elif action == "back" and page == "review":
                page = "compose"
            elif action == "save" and page == "review":
                ticket_id = store.save(ticket, images)["ticket"]["id"]
                kept.unlink(missing_ok=True)
                return ticket_id
        except (OSError, ValueError) as error:
            notice = str(error)


def detail(store, path, ticket_id):
    notice = ""
    while True:
        record = store.read(ticket_id)
        ticket, images = unpack(record)
        state = record["state"]
        state_detail = {
            "saved": "Saved on this device · Not queued",
            "queued": "Queued · Waiting to confirm delivery" if record.get("post_started") else
                      "Queued · Waiting for an unmetered connection",
            "sent": "Delivered",
        }
        summary = f"{state_detail[state]} · {size_label(ticket, images)}"
        if record.get("exported"):
            summary += " · Exported"
        details = sections(ticket)
        if record.get("replies"):
            details.append({"label": "Developer replies", "text": "\n\n".join(record["replies"])})
        answer = pipeup.ticket("Ticket status", page="detail", notice=notice or record.get("notice", ""),
                               sections=details, ticketId=ticket_id, state=state, summary=summary, shots=urls(path, images))
        if not answer:
            return False
        action = answer.get("action")
        notice = ""
        try:
            if action == "list":
                return True
            if action == "view":
                index = answer.get("value")
                if type(index) is int and 0 <= index < len(images):
                    pipeup.ticket("Review screenshot", page="preview", shots=urls(path, [images[index]]))
            elif action == "export":
                exported = store.export(ticket_id, folder(answer.get("value", "")))
                notice = f"Exported {exported.name}. Safely eject the USB drive when you’re ready."
            elif action == "delivery" and state == "saved":
                repo = repository(store)
                if not repo:
                    raise Deferred("Delivery is not set up on this device. Export this ticket to share it.")
                while True:
                    choice = pipeup.ticket("Queue this ticket?", page="delivery",
                                           summary=size_label(ticket, images), shots=urls(path, images),
                                           disclosure=DISCLOSURE,
                                           sections=[{"label": "Private destination", "text": repo, "mono": True},
                                                     *sections(ticket)])
                    if not choice or choice.get("action") == "back":
                        break
                    if choice.get("action") == "queue":
                        armed = queue(store, ticket_id, ticket, images)
                        notice = deliver(store, ticket_id)
                        if not armed and store.read(ticket_id)["state"] == "queued":
                            notice += " Automatic retries are unavailable. Retry from My tickets."
                        break
                    index = choice.get("value")
                    if choice.get("action") == "view" and type(index) is int and 0 <= index < len(images):
                        pipeup.ticket("Review screenshot", page="preview", shots=urls(path, [images[index]]))
                    else:
                        break
            elif action == "delivery" and state == "queued":
                if network_is_safe():
                    notice = deliver(store, ticket_id, force=True)
                else:
                    choice = pipeup.ticket("Send on this connection?", page="metered",
                                           notice=f"This connection may be metered. The reviewed ticket is {size_label(ticket, images)}.")
                    if choice and choice.get("action") == "metered":
                        notice = deliver(store, ticket_id, metered=True, force=True)
            elif action == "refresh" and state == "sent":
                refresh(store, ticket_id)
        except (Deferred, OSError, ValueError) as error:
            notice = str(error)


def desktop(store, path, capture_dir, action, category):
    if action == "compose":
        ticket_id = compose(store, path, capture_dir, category)
        if not ticket_id or not detail(store, path, ticket_id):
            return
    while True:
        rows = []
        for ticket_id in store.ids():
            record = store.read(ticket_id)
            label = f"{CATEGORIES[record['ticket']['category']]} · {STATES[record['state']]}\n{ticket_id}"
            rows.append({"id": ticket_id, "label": label})
        answer = pipeup.ticket("My tickets", page="list", tickets=rows)
        if not answer:
            return
        if answer.get("action") == "new":
            ticket_id = compose(store, path, capture_dir, category)
        else:
            ticket_id = answer.get("value") if answer.get("action") == "open" else None
            if ticket_id not in {row["id"] for row in rows}:
                ticket_id = None
        if ticket_id and not detail(store, path, ticket_id):
            return


def connect(store):
    repo = repository(store)
    try:
        repo = pipeup.ask_line("BrOS Support", "Connect ticket delivery",
                               "Enter the private BrOS ticket repository provided by your developer.",
                               initial=repo or "bros-workshop/tickets-", accept="Continue")
        if not repo:
            return
        token = pipeup.ask_secret("BrOS Support", "Connect ticket delivery",
                                   "Paste the one-repository ticket credential.", accept="Connect")
    except pipeup.Unavailable:
        if not sys.stdin.isatty():
            raise
        repo = input("Private BrOS Tickets repository: ").strip()
        token = getpass.getpass("Ticket credential: ").strip()
    if token:
        enroll(store, repo, token)
        print("Ticket delivery connected.")


def main(argv=None, *, category="general"):
    args = parser().parse_args(argv)
    store = Store()
    if args.action in {"update", "service"}:
        category, args.action = args.action, "compose"
    try:
        if args.action == "connect":
            if os.environ.get("HYPRBRO_NO_LIVE") == "1":
                raise ValueError("Enrollment is disabled in this test session.")
            connect(store)
        else:
            with workspace() as (path, capture_dir):
                desktop(store, path, capture_dir, args.action, category)
    except (pipeup.Unavailable, Deferred, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"BrOS Tickets: {error}", file=sys.stderr)
        return 1
    return 0
