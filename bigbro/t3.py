"""Cross-project T3 inbox. CLI output stays plain data, never a new request."""
from dataclasses import dataclass
from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time

import speech
import spoken_update
import voice_setting

from actions import Cards
from send import env


ERRORS = (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError)
OFFLINE = "Open T3 Code and try again."
INVALID = "Try “tell website the new colors look great” or separate the name and message with a colon."


def intent(raw):
    text = re.sub(r"^(?:bro\s+)?", "", raw.strip(), flags=re.I)
    if re.fullmatch(r"(?:read|show)(?: me)?(?: my)?(?: latest)? t3 (?:messages|replies)|catch me up on t3", text, re.I):
        return "t3.read", dict(brief=text.lower().startswith("catch"))
    follow = re.fullmatch(r"(read the rest|next)[.!?]?|reply[,:]?\s+(.+)", text, re.I)
    if follow and (context := focus()):
        return "t3.follow", dict(context=context, action=(follow[1] or "reply").lower(), message=follow[2])
    if text.lower().startswith("tell ") and not text.lower().startswith("tell me "):
        return "t3.send", dict(draft=text[5:].strip())


def call(*args, message=None):
    result = subprocess.run(["t3", "thread", *args, "--json"], input=message, encoding="utf-8",
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=12, check=True)
    return json.loads(result.stdout)


def label(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def database():
    home = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3").expanduser()
    return home / "userdata/statev2.sqlite"


def projects():
    path = database()
    try:
        with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=.5)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.set_authorizer(lambda op, table, column, schema, source: sqlite3.SQLITE_OK
                              if op == sqlite3.SQLITE_SELECT or (
                                  op == sqlite3.SQLITE_READ and table == "projection_projects"
                                  and column in ("project_id", "title", "deleted_at") and not source)
                              else sqlite3.SQLITE_DENY)
            pairs = db.execute("SELECT project_id, title FROM projection_projects WHERE deleted_at IS NULL").fetchall()
            if all(isinstance(k, str) and k and not k.startswith("-") and isinstance(v, str) and v
                   for k, v in pairs):
                return dict(pairs)
    except sqlite3.Error:
        pass
    return {os.getcwd(): None}


def project_threads(project, name):
    rows = call("list", "--project", project)
    if not isinstance(rows, list):
        raise ValueError
    for row in rows:
        if (not re.fullmatch(r"[\w][\w.-]*", row["threadId"]) or not row["title"].strip()
                or not row["projectId"] or (name and row["projectId"] != project)):
            raise ValueError
    return [r for r in rows if r.get("relationshipToParent") != "subagent" and not r.get("delegatedFrom")]


def threads():
    names = projects()
    rows = [row for key, name in names.items() for row in project_threads(key, name)]
    counts = Counter(label(r["title"]) for r in rows)
    for row in rows:
        name = names.get(row["projectId"])
        if name and counts[label(row["title"])] > 1:
            row["display"] = row["title"] + " · " + name
    return sorted(rows, key=lambda r: r.get("updatedAt") or "", reverse=True)


def display(row):
    return row.get("display", row["title"])


def split(rows, draft):
    # An explicit delimiter wins. Otherwise consume the longest matching title prefix.
    explicit = re.match(r"^(.+?)(?:\s*[:,]\s*|\s+—\s+)(.+)$", draft)
    parts = [(draft[:m.start()], draft[m.end():]) for m in reversed(list(re.finditer(r"\s+", draft)))]
    if explicit:
        parts.insert(0, explicit.groups())
    for name, message in parts:
        key = label(name)
        if not key or not message.strip():
            continue
        hits = []
        for row in rows:
            words = iter(label(row["title"]).split())
            if all(any(word.startswith(prefix) for word in words) for prefix in key.split()):
                hits.append(row)
        if hits:
            exact = [r for r in hits if label(r["title"]) == key]
            return exact or hits, message
    return [], ""


@dataclass(frozen=True)
class Draft:
    ability = "t3.send"
    thread: str
    project: str
    title: str
    message: str
    waiting: bool
    revision: str


def proposal(row, message):
    return Draft(row["threadId"], row["projectId"], display(row), message,
                 bool(row.get("waitingForInput")), row.get("updatedAt", ""))


def history(row, *, progress_scope=None):
    if not re.fullmatch(r"[\w][\w.-]*", row["threadId"]):
        raise ValueError
    # A newly enabled reader can arrive well into a long task. Look back
    # farther once to establish that it began in the public conversation.
    limit = 100 if progress_scope is not None and row["latestRunId"] not in progress_scope else 40
    result = call("show", row["threadId"], "--messages", str(limit))
    thread = result["thread"]
    if (thread["threadId"] != row["threadId"] or not thread["projectId"]
            or "projectId" in row and thread["projectId"] != row["projectId"]):
        raise ValueError
    # show exposes no timestamp or message id. Take the final assistant text per run.
    runs = {}
    internal = set()
    # A newly queued inter-thread prompt can still have a null run ID.
    # Suppress its response until the next ordinary prompt establishes scope.
    unassigned = False
    messages = result["messages"]
    for item in messages:
        run, text = item["runId"], item["text"]
        if not isinstance(text, str):
            continue
        # Scheduled prompts and delegated results also use T3 envelopes.
        # Only a direct thread-to-thread message makes its answer private.
        marked = text.lstrip().startswith("[T3 Code: the agent in T3 thread ")
        if item["role"] == "assistant" and text.lstrip().startswith(("Message Type: MESSAGE",
                                                                    "Message Type: FINAL_ANSWER")):
            continue
        if item["role"] == "user" or marked:
            unassigned = marked and not run
        if run and (marked or unassigned):
            internal.add(run)
        elif run and item["role"] == "assistant" and text.strip():
            runs[run] = text
    if unassigned:
        internal.add(thread.get("latestRunId"))
    if progress_scope is not None:
        # A tool handoff, draft, or fresh user input can supersede a public
        # sentence. Never reach back into history for an older progress line.
        active = row["latestRunId"]
        if (not messages or messages[-1].get("role") != "assistant"
                or messages[-1].get("runId") != active or not runs.get(active)
                or messages[-1].get("text") != runs[active]):
            runs.pop(active, None)
        # If a long run fills the entire CLI window, its initial prompt may
        # have been an inter-thread message. Skip ambiguous progress.
        if active in internal:
            progress_scope.discard(active)
        elif len(messages) < limit or messages[0].get("runId") != active:
            progress_scope.add(active)
        elif active not in progress_scope:
            runs.pop(active, None)
    return thread, {k: v for k, v in runs.items() if k not in internal}, internal


def reply_key(row, run, text):
    return hashlib.sha256(json.dumps([row["threadId"], run, text]).encode()).hexdigest()


def replies(row):
    thread, runs, _ = history(row)
    for run, text in reversed(runs.items()):
        if run != thread.get("activeRunId"):
            yield reply_key(row, run, text), display(row), text


def remember(path, seen):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as out:
        out.write("\n".join(seen[-4096:]))
    os.replace(out.name, path)


def read_marker(row):
    identity = json.dumps([row["projectId"], row["threadId"]]).encode()
    return Path(os.environ["XDG_RUNTIME_DIR"]) / "bro-t3-reads" / hashlib.sha256(identity).hexdigest()


def recent_read(row):
    try:
        stamp, key = read_marker(row).read_text().splitlines()
        if 0 <= time.monotonic() - float(stamp) < 60:
            return key
    except ERRORS:
        pass


def mark_read(row, key):
    # Shared across the dashboard and listener. No reply text in the marker.
    try:
        remember(read_marker(row), [str(time.monotonic()), key])
    except ERRORS:
        pass


def focus_file():
    return Path(os.environ["XDG_RUNTIME_DIR"]) / "bro-t3-focus"


def sentence_digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def set_focus(row, run, spoken=None):
    # No title, question or message body on disk. Keep the exact destination.
    path = focus_file()
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as out:
        digest = [sentence_digest(part) for part in spoken_update.sentences(spoken)] if spoken is not None else None
        json.dump([row["projectId"], row["threadId"], run, digest, time.monotonic()], out)
    os.replace(out.name, path)


def focus():
    try:
        project, thread, run, digest, stamp = json.loads(focus_file().read_text())
        if 0 <= time.monotonic() - stamp < 600 and voice_setting.read().get("t3_aloud"):
            return project, thread, run, digest
    except ERRORS:
        pass


def top_level(row):
    return not any(row.get(k) for k in ("parentThreadId", "relationshipToParent", "delegatedFrom", "archived"))


class Inbox(Cards):
    shortcuts = {}
    dictated = False

    def active(self):
        # T3 has no recall operation.
        return None

    # Only the original typed line can open this card. Never match a normalized clause.
    @staticmethod
    def intent(text):
        return None

    def plan(self, name, **args):
        try:
            rows = threads()
            if name == "t3.read":
                return self.read(rows, args["brief"])
            if name == "t3.follow":
                return self.follow(rows, **args)
            draft = args["draft"]
            if not draft.isprintable() or len(draft) > 240:
                return dict(title="Use one line of up to 240 characters.", body=INVALID)
            hits, message = split(rows, draft)
            if not hits:
                return dict(title="I couldn’t match that T3 thread.", purpose=INVALID,
                            body="\n".join(display(r) for r in rows[:6]))
            if len(hits) > 1:
                return dict(t3Choice=True, title="Which T3 thread?", purpose=message,
                            choices=[self.button(display(r) + " · " + r["threadId"][:8],
                                                 ("draft", r, message), "message") for r in hits[:5]])
            return self.review_message(hits[0], message)
        except ERRORS:
            return dict(title="I couldn’t open T3.", body=OFFLINE)

    def follow(self, rows, context, action, message):
        project, thread, run, digest = context
        row = next((r for r in rows if (r["projectId"], r["threadId"]) == (project, thread)), None)
        if not row or not top_level(row) or focus() != context:
            return dict(title="That T3 thread is unavailable.", body=OFFLINE)
        if action == "reply":
            if not message.strip() or not message.isprintable() or len(message) > 240:
                return dict(title="Use one line of up to 240 characters.", body=INVALID)
            return self.review_message(row, message)
        detail, runs, internal = history(row)
        if not top_level(detail) or run in internal:
            return dict(title="That reply is unavailable.", body=OFFLINE)
        if action == "next":
            order = list(reversed(runs))
            if run in order:
                order = order[order.index(run) + 1:]
            elif detail.get("activeRunId") != run:
                order = []
            run = next((key for key in order if key != detail.get("activeRunId")), None)
            if not run:
                return dict(title="No older replies in this thread.")
            set_focus(row, run)
        text = runs.get(run, "")
        parts = list(spoken_update.sentences(text))
        if action == "read the rest":
            # Older readers saved a single hash. A grouped catch-up has no
            # spoken sentences, and a manual "next" has read just the lead.
            if digest is None:
                parts = parts[1:]
            else:
                heard = set(digest if isinstance(digest, list) else [digest])
                parts = [part for part in parts if sentence_digest(part) not in heard]
        quote = ""
        for part in parts:
            if len(quote) + len(part) > 1200:
                break
            quote = (quote + " " + part).strip()
        quote = quote or "There’s no more plain text to read."
        return dict(t3Reply=True, t3Follow=quote, title=display(row), purpose=text or OFFLINE)

    def review_message(self, row, message):
        if row.get("readOnly"):
            return dict(title="This thread is read-only.", body="Try the parent thread in T3.")
        change = proposal(row, message)
        note = ("This answers a waiting question. " if change.waiting else "")
        card = self.offer(change, title=change.title, purpose=message, confirm="Enter to send" if self.dictated else "Send to T3",
                          body=note + "This goes to the thread’s AI provider. T3 credits the message to an agent.",
                          detail="Thread " + change.thread[:12])
        return dict(card, dictated=self.dictated, t3Draft=True, eyebrow="Review your T3 message")

    def read(self, rows, brief):
        path = env.state_dir() / "bigbro" / "t3-seen"
        seen = path.read_text().splitlines() if path.exists() else []
        checked = 0
        for index, row in enumerate(rows):
            # Skip exhausted, unchanged threads without starting another CLI process.
            revision = hashlib.sha256(json.dumps([row["threadId"], row.get("updatedAt")]).encode()).hexdigest()
            if row.get("updatedAt") and revision in seen:
                continue
            if checked == 5:
                remember(path, seen)
                return dict(title="No new replies in those threads.",
                            choices=[self.button("Check older threads", ("next", rows[index:], brief))])
            checked += 1
            messages = list(replies(row))
            previous = recent_read(row)
            keys = [item[0] for item in messages]
            if previous in keys:
                # Keep only the latest replacement since the last read. Older
                # history is still available via an explicit thread follow-up.
                seen.extend(keys[1:keys.index(previous) + 1])
            for key, title, text in messages:
                if key in seen:
                    continue
                line = text.strip().splitlines()[0]
                short = brief and line != text.strip()
                choices = []
                if short:
                    choices.append(self.button("Full reply", ("full", title, (text, rows[index:])), "file-text"))
                choices.append(self.button("Next reply", ("next", rows[index:], brief), "message"))
                remember(path, seen + [key])
                mark_read(row, key)
                return dict(t3Reply=True, eyebrow="T3  ·  First line" if short else "T3  ·  Agent reply",
                            title=title, purpose=line if short else text, choices=choices)
            if row.get("updatedAt"):
                seen.append(revision)
        remember(path, seen)
        return dict(title="You’re caught up on T3.", body="No new agent replies in T3.")

    def preview(self, item):
        mode, value, data = item
        if mode == "draft":
            return self.review_message(value, data)
        if mode == "full":
            text, rows = data
            return dict(t3Reply=True, title=value, purpose=text, eyebrow="T3  ·  Agent reply",
                        choices=[self.button("Next reply", ("next", rows, True), "message")])
        try:
            return self.read(value, data)
        except ERRORS:
            return dict(title="I couldn’t read the next reply.", body=OFFLINE)

    def commit(self, change):
        try:
            if not any(proposal(r, change.message) == change and not r.get("readOnly") for r in threads()):
                return dict(title="The thread changed. Nothing sent.", body="Ask again to review the destination.")
        except ERRORS:
            return dict(title="I couldn’t verify the thread. Nothing sent.", body=OFFLINE)
        try:
            receipt = call("send", change.thread, "-", message=change.message)
            how = receipt["delivery"]
            if receipt["threadId"] == change.thread:
                if how == "answered" and receipt.get("requestId"):
                    return dict(title="T3 accepted your answer.", body=change.title)
                if how in ("started", "queued") and receipt.get("messageId") and receipt.get("runId"):
                    return dict(title="Queued in T3." if how == "queued" else "Sent to T3.", body=change.title)
        except ERRORS:
            pass
        return dict(title="I couldn’t confirm delivery.", body="Check the thread in T3 before trying again.")
