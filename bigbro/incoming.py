"""Opt-in T3 announcements. Watch commits, never query message tables."""
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
import json
import os
from pathlib import Path
import signal
import sqlite3
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / p) for p in ("bigbro", "lingo/lib", "fit/lib", "core/lib", "send/lib", "")]
import handsfree
import speech
import spoken_update
import t3
import talk
import voice_setting
from talk import desktop, Gio, GLib

RUNTIME = Path(os.environ["XDG_RUNTIME_DIR"])
ESCAPE = RUNTIME / "bro-t3-escape"
QUIET = RUNTIME / "bro-quiet-changed"


def log(reason):
    # Journal only fixed reasons. Keep titles, IDs, prompts and replies private.
    print(f"T3 reader: {reason}", file=sys.stderr, flush=True)


@dataclass(frozen=True)
class Notice:
    row: dict
    run: str
    name: str
    quote: str
    needs: bool
    key: str = ""
    progress: bool = False
    marker: tuple = ()
    candidates: tuple = ()


def progress_sentence(text):
    parts = spoken_update.candidates(text, progress=True)
    return " ".join(spoken_update.select(parts, progress=True))


def notice(row, *, progress=False, scope=None, past_question=False):
    if progress:
        detail, runs, internal = t3.history(row, progress_scope=scope if scope is not None else set())
    else:
        detail, runs, internal = t3.history(row)
    run = row["latestRunId"]
    if not t3.top_level(detail) or run in internal:
        log("Skipped a helper or private agent message.")
        return None
    waiting = row.get("waitingForInput") is True
    if progress:
        if (waiting or detail.get("pendingRequestCount", 0) != int(past_question)
                or detail.get("activeRunId") != run
                or detail.get("latestRunId") != run or detail.get("status") != "running"):
            return None
    elif waiting:
        if detail.get("latestRunId") != run or not detail.get("pendingRequestCount"):
            log("Skipped a question that is no longer pending.")
            return None
    elif run not in runs or run == detail.get("activeRunId"):
        log("The completed reply is not available in T3 history.")
        return None
    # A newer turn can already be running. Quote only the exact completed
    # run selected by SQLite, never the new turn's partial text.
    row = dict(detail, waitingForInput=waiting, display=row.get("display") or detail["title"])
    title = t3.display(row)
    name = "" if spoken_update.PRIVATE.search(title) else next(speech.sentences(title), "")
    name = " ".join(name.split()[:5])[:48].rstrip(" .?!") or "T3"
    if progress:
        sentence = progress_sentence(runs.get(run, ""))
        return Notice(row, run, name, sentence, False, progress=True) if sentence else None
    parts = spoken_update.candidates(runs.get(run, ""))
    # The CLI may expose a pending request count but no actual question.
    question = next((part for part in parts if part.endswith("?")), "")
    quote = question or ("" if waiting else " ".join(spoken_update.select(parts)))
    return Notice(row, run, name, quote, waiting or quote.endswith("?"),
                  t3.reply_key(row, run, runs[run]) if not waiting else "",
                  candidates=parts if not waiting and len(parts) >= 5 else ())


def announce(items, catchup=False):
    first = items[0]
    if len(items) == 1:
        if first.needs:
            return f"{first.name} needs you." if catchup else f"{first.name} needs you. {first.quote}".strip()
        if catchup or not first.quote:
            return f"{first.name} finished."
        return f"{first.name}: {first.quote}"
    names = [item.name for item in items[:3]]
    count = {2: "Two", 3: "Three"}.get(len(items), str(len(items)))
    if len(items) > 3:
        names.append(f"{len(items) - 3} more")
    listing = ", ".join(names[:-1]) + " and " + names[-1]
    if first.needs:
        prompt = f" {first.quote}" if first.quote and not catchup else ""
        return f"{first.name} needs you.{prompt} {count} T3 threads have updates."
    return f"{count} threads finished. {listing}."


# T3 v2 stores the parent inside the thread JSON. Only extract that ID in
# SQLite. The thread/ordinal and thread/status indexes avoid reading history.
SNAPSHOT = """
SELECT t.thread_id, r.run_id, r.status,
       EXISTS (SELECT 1 FROM orchestration_v2_projection_runtime_requests q
               WHERE q.thread_id = t.thread_id AND q.status = 'pending'),
       json_extract(t.payload_json, '$.lineage.parentThreadId'),
       (SELECT done.run_id FROM orchestration_v2_projection_runs done
        WHERE done.thread_id = t.thread_id AND done.status = 'completed'
        ORDER BY done.ordinal DESC LIMIT 1)
FROM orchestration_v2_projection_threads t
LEFT JOIN orchestration_v2_projection_runs r ON r.run_id = (
    SELECT recent.run_id FROM orchestration_v2_projection_runs recent
    WHERE recent.thread_id = t.thread_id ORDER BY recent.ordinal DESC LIMIT 1
)
"""
# T3 writes its store for every few words of a streaming reply, and almost none
# of those writes start, finish or question a run. These two read small covering
# indexes, so SNAPSHOT walks every thread only when its answer can differ.
WAITING = "SELECT DISTINCT thread_id FROM orchestration_v2_projection_runtime_requests WHERE status = 'pending'"
RUNS = """
SELECT (SELECT group_concat(run_id || status) FROM orchestration_v2_projection_runs),
       (SELECT count(thread_id) FROM orchestration_v2_projection_threads)
"""
COLUMNS = {
    "orchestration_v2_projection_threads": {"thread_id", "payload_json"},
    "orchestration_v2_projection_runs": {"thread_id", "run_id", "status", "ordinal", "requested_at"},
    "orchestration_v2_projection_turn_items": {
        "thread_id", "run_id", "ordinal", "type", "status", "parent_item_id", "updated_at"
    },
    "orchestration_v2_projection_runtime_requests": {
        "thread_id", "status", "runtime_request_id", "kind", "created_at"
    },
}


def authorize(op, table, column, schema, source):
    if not source and (op == sqlite3.SQLITE_SELECT
                       or op == sqlite3.SQLITE_FUNCTION and column in ("json_extract", "group_concat", "count")
                       or op == sqlite3.SQLITE_READ and schema == "main" and column in COLUMNS.get(table, ())):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


# Look only at the newest top-level message marker, including unfinished
# messages. Never read a message body from the database. Check the marker
# again after the CLI returns, since the CLI has no per-message identity.
PROGRESS = """
SELECT i.ordinal, i.type, i.status, i.updated_at, r.requested_at
FROM orchestration_v2_projection_turn_items i
JOIN orchestration_v2_projection_runs r ON r.run_id = i.run_id
WHERE i.run_id = ? AND i.thread_id = ? AND r.status = 'running'
  AND i.parent_item_id IS NULL AND i.type IN ('user_message', 'assistant_message')
ORDER BY i.ordinal DESC LIMIT 1
"""
PROGRESS_GAP = 55


def pending_input(db, key):
    """Identify one open question without reading its payload. Unknown requests veto progress."""
    try:
        rows = db.execute("""
            SELECT runtime_request_id, kind, created_at
            FROM orchestration_v2_projection_runtime_requests
            WHERE thread_id = ? AND status = 'pending' LIMIT 2
        """, (key,)).fetchall()
    except sqlite3.Error:
        # Older stores expose only the pending flag.
        return bool(db.execute(
            "SELECT 1 FROM orchestration_v2_projection_runtime_requests "
            "WHERE thread_id = ? AND status = 'pending' LIMIT 1", (key,)).fetchone())
    if not rows:
        return False
    if len(rows) == 1 and rows[0][1] == "user_input" and rows[0][0]:
        return rows[0][0], rows[0][2]
    return True


def progress_marker(db, key, run, pending=False):
    try:
        if pending is True:
            return
        item = db.execute(PROGRESS, (run, key)).fetchone()
        if item and item[1:3] == ("assistant_message", "completed"):
            sent, started = (datetime.fromisoformat(value) for value in item[3:])
            # T3 can keep working while an optional question is on screen.
            # Give it the first announcement, then allow only newer results
            # from that running turn. Never repeat the text preceding it.
            if pending:
                asked = datetime.fromisoformat(pending[1])
                if asked < started or (sent - asked).total_seconds() < PROGRESS_GAP:
                    return
            if (sent.tzinfo and started.tzinfo and (sent - started).total_seconds() >= 40
                    and 0 <= time.time() - sent.timestamp() <= 45):
                return run, item[0], item[3], pending
    except (sqlite3.Error, TypeError, ValueError, OverflowError):
        pass  # Older T3 stores still support finished replies and questions.


def snapshot(progress=None, known=None):
    uri = t3.database().absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=.25)) as db:
        db.set_authorizer(authorize)
        # Read the marks first. A write after them makes the next scan look again.
        marks = ({key: pending_input(db, key) for key, in db.execute(WAITING).fetchall()},
                 db.execute(RUNS).fetchone())
        if known and known.get("marks") == marks:
            current = known["rows"]
        else:
            current = {key: (run, status, pending_input(db, key) if waiting else False, completed)
                       for key, run, status, waiting, parent, completed in db.execute(SNAPSHOT) if parent is None}
            if known is not None:
                known.update(marks=marks, rows=current)
        if progress is not None:
            for key, (run, status, waiting, _) in current.items():
                if run and status == "running":
                    if marker := progress_marker(db, key, run, waiting):
                        progress[key] = marker
        return current


class Scanner:
    """Coalesce token writes and use only indexed metadata between announcements."""
    def __init__(self):
        self.previous = None
        self.known = {}
        self.progress = {}
        self.public_runs = set()
        self.next_progress = 0
        self.next_fallback = 0
        self.retry = 0

    def scan(self):
        self.retry = 0
        rows, progress = {}, {}
        try:
            current = snapshot(progress, self.known)
        except sqlite3.Error:
            now = time.monotonic()
            if now < self.next_fallback:
                self.retry = self.next_fallback - now
                return {}
            self.next_fallback = now + 30
            log("The store is unavailable or unfamiliar. Checking the T3 thread list.")
            rows = {r["threadId"]: r for r in t3.threads() if t3.top_level(r)}
            current = {key: (r.get("latestRunId"), r.get("status"), r.get("waitingForInput") is True,
                             r.get("latestRunId") if r.get("status") == "completed" else None)
                       for key, r in rows.items()}
        previous_progress, self.progress = self.progress, progress
        before, self.previous = self.previous, current
        self.public_runs.intersection_update(run for run, status, _, _ in current.values() if status == "running")
        if before is None:
            log("Ready. Skipping replies from before startup.")
            return {}
        changes = {key: None for key in before.keys() - current.keys()}
        for key, (run, status, waiting, completed) in (() if current is before else current.items()):
            prior = before.get(key)
            if prior == current[key]:
                continue
            if waiting and prior and prior[0] == run and prior[2] == waiting:
                continue
            if not waiting:
                if not completed or prior and prior[3] == completed:
                    # Starting another run does not retract a finished reply,
                    # even while the voice is still loading. Withdraw old questions.
                    if prior and prior[2]:
                        changes[key] = None
                    elif run:
                        log("No new completed reply yet.")
                    continue
                run, status = completed, "completed"
            if not run:
                log("Skipped an update without a run.")
                continue
            row = rows.get(key) or dict(threadId=key, latestRunId=run, status=status, waitingForInput=bool(waiting))
            try:
                changes[key] = notice(row)
            except t3.ERRORS:
                log("Could not read the reply from T3.")
                changes[key] = None
        if not changes and progress and time.monotonic() >= self.next_progress:
            for key, marker in progress.items():
                if marker == previous_progress.get(key):
                    continue
                run = marker[0]
                try:
                    item = notice(dict(threadId=key, latestRunId=run), progress=True, scope=self.public_runs,
                                  past_question=bool(marker[3]))
                    if not item:
                        continue
                    uri = t3.database().absolute().as_uri() + "?mode=ro"
                    with closing(sqlite3.connect(uri, uri=True, timeout=.25)) as db:
                        db.set_authorizer(authorize)
                        # A new question or approval may have arrived during
                        # the CLI read, even with the same pending count.
                        if progress_marker(db, key, run, pending_input(db, key)) != marker:
                            continue
                    changes[key] = replace(item, marker=marker)
                    self.next_progress = time.monotonic() + PROGRESS_GAP
                    break
                except (*t3.ERRORS, sqlite3.Error):
                    log("Skipped an unavailable progress update.")
        return changes


class OutputGate(handsfree.Gate):
    def blocked(self):
        try:
            state = json.loads((handsfree.STATE / "send-desktop.json").read_text())
            if not voice_setting.read().get("t3_aloud"):
                return "Reading aloud is off."
            if state.get("game") is not False or not state.get("level") or state["level"] == "locked-in":
                return "A game, Locked In or unknown game status paused reading."
            if not self.objects:
                return "Waiting for the audio graph."
            for obj in self.objects.values():
                props = obj.get("info", {}).get("props", {})
                if props.get("media.class", "").startswith("Stream/Input/"):
                    return "A microphone is active."
                if props.get("media.role", "").lower() in ("communication", "phone", "game"):
                    return "A call or game is active."
                if props.get("application.name") in ("BigBroVoice", "Boombox"):
                    return "Other speech or a sound is playing."
        except (OSError, ValueError, AttributeError, TypeError):
            return "Could not verify audio or desktop settings."

    def permitted(self):
        return None if self.blocked() else True


class Reader(talk.Talk):
    def __init__(self, quit_loop):
        super().__init__(lambda **_: None)
        self.quit = quit_loop
        self.failed = False
        self.gate = OutputGate(self, self.refresh)
        self.scanner = Scanner()
        self.picker = None
        self.batch = {}
        self.catchup = self.busy = self.dirty = self.sleeping = self.locked = False
        self.debounce = None
        self.deferred = None
        self.generation = 0
        self.current = None
        self.watches = []
        self.store = []

    def watch(self, path, callback):
        watcher = Gio.File.new_for_path(str(path)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        watcher.set_rate_limit(0)

        def changed(_watch, _file, _other, event):
            # SQLite keeps its WAL open. Gio can synthesize a late close hint
            # after the write burst, long after the one real scan has finished.
            if callback != self.schedule or event != Gio.FileMonitorEvent.CHANGES_DONE_HINT:
                callback()

        watcher.connect("changed", changed)
        (self.store if callback == self.schedule else self.watches).append(watcher)

    def watch_store(self):
        if not self.store:
            db = t3.database()
            for suffix in ("", "-wal"):
                self.watch(str(db) + suffix, self.schedule)

    def rest_store(self):
        for watcher in self.store:
            watcher.cancel()
        self.store.clear()

    def start_reader(self):
        self.session_guard()
        self.gate.start()
        ESCAPE.touch(mode=0o600)
        QUIET.touch(mode=0o600)
        self.watch(ESCAPE, self.interrupt)
        self.watch(talk.KEY, self.key_event)
        self.watch(QUIET, self.refresh)
        self.scan()

    def schedule(self):
        # One fixed window from the first write, even during continuous streams.
        if not self.debounce and not self.deferred:
            # The scan is set. Sleep through the rest of a streaming reply until then.
            self.rest_store()
            self.debounce = GLib.timeout_add(650, self.scan)

    def scan(self):
        self.debounce = None
        self.watch_store()  # Before reading, so a write during the scan starts the next one.
        if self.busy:
            self.dirty = True
            return False
        self.busy = True
        generation = self.generation

        def worker():
            try:
                changes = self.scanner.scan()
            except t3.ERRORS:
                log("Could not check T3 for updates.")
                changes = {}
            GLib.idle_add(self.accept, changes, generation)

        threading.Thread(target=worker, daemon=True).start()
        return False

    def retry_scan(self):
        self.deferred = None
        if not self.debounce:
            self.scan()
        return False

    def accept(self, changes, generation=None):
        self.busy = False
        if self.scanner.retry and not self.debounce:
            # A single trailing check for writes inside the fallback window.
            self.deferred = GLib.timeout_add(int(self.scanner.retry * 1000) + 1, self.retry_scan)
        if generation is not None and generation != self.generation:
            log("Skipped an interrupted check.")
            changes = {}
        # Progress is expendable. Never put it in a recap, or let a long
        # cold start keep it ahead of a real answer or request.
        for key, queued in list(self.batch.items()):
            if queued.progress and self.scanner.progress.get(key) != queued.marker:
                del self.batch[key]  # Run stopped, user spoke, or a newer message arrived.
        if any(item and not item.progress for item in changes.values()):
            self.drop_progress()
            if self.current and self.current.progress:
                self.cut()
        for key, item in changes.items():
            if item and item.progress:
                if not self.current and not self.batch:
                    self.batch[key] = item
                continue
            if self.current and self.current.row["threadId"] == key and self.current.needs:
                self.cut()  # A later turn superseded the question being read.
            if item and item.key and t3.recent_read(item.row):
                # Replace the spoken line in place. A new pending request
                # still needs attention, even within the same minute.
                log("Already read this thread in the last minute.")
                self.batch.pop(key, None)
                focus = t3.focus()
                if focus and focus[:2] == (item.row["projectId"], key):
                    t3.set_focus(item.row, item.run, "")
            elif item:
                self.batch[key] = item
            else:
                self.batch.pop(key, None)
        if self.dirty:
            self.dirty = False
            self.schedule()
        self.refresh()
        return False

    def changed(self, bus, sender, path, interface, member, args):
        if member == "PrepareForSleep":
            self.sleeping = args.unpack()[0]
        elif member == "Lock":
            self.locked = True
        elif member == "PropertiesChanged":
            _, values, invalid = args.unpack()
            if "LockedHint" in values:
                self.locked = values["LockedHint"] is not False
        self.refresh()

    def blocked(self):
        if self.sleeping or self.locked:
            return "The session is sleeping or locked."
        if reason := self.gate.blocked():
            return reason
        if not self.gate.allowed():
            return "Waiting for an active, unlocked local session and a clear sleep state."
        directory = desktop.compositor()
        if not directory or desktop.dnd_clear(directory) is not True:
            return "Quiet mode is on or desktop status is unavailable."

    def drop_progress(self):
        self.batch = {key: item for key, item in self.batch.items() if not item.progress}

    def stop_picker(self):
        if self.picker:
            self.picker.cancel()
            self.picker = None

    def refresh(self, *_):
        if not self.batch and not self.current:
            self.catchup = False
            if self.jean:
                self.cut()
            return
        if reason := self.blocked():
            log(reason)
            self.drop_progress()
            if self.jean:
                self.cut()
            self.catchup = bool(self.batch)
            return
        if self.current:
            if self.batch:
                log("Waiting for the previous announcement to finish.")
            self.catchup |= bool(self.batch)
            return
        if not self.batch or self.busy:
            return
        try:
            items = sorted(self.batch.values(), key=lambda item: not item.needs)
            choices = items[0].candidates if len(items) == 1 and not self.catchup else ()
            if self.picker and self.picker.lines != choices:
                self.stop_picker()
            if not self.jean:
                log("Loading the voice for a new announcement.")
            self.warm("--incoming")
            if not self.ready:
                if choices and not self.picker:
                    self.picker = spoken_update.Picker(choices)
                    self.picker.start()
                return
            # Never hold speech for the optional picker. A busy, missing or
            # slow model leaves the deterministic selection intact.
            if self.picker and self.picker.picks:
                lines = spoken_update.select(choices, self.picker.picks)
                items[0] = replace(items[0], quote=" ".join(lines))
                log("Selected highlights with the offline reader.")
            self.stop_picker()
            self.turn += 1
            text = announce(items, self.catchup)
            self.send([self.turn, text])
            self.palm.watch(text)
            self.current = items[0]
            if self.current.progress:
                log("Playing a progress update.")
                # Do not mark the run read or redirect a spoken follow-up.
                self.batch.clear()
                self.catchup = False
                return
            for item in items:
                if item.key:
                    t3.mark_read(item.row, item.key)
            if len(items) == 1 or self.current.needs:
                spoken = "" if self.catchup else self.current.quote
                t3.set_focus(self.current.row, self.current.run, spoken)
            else:
                t3.focus_file().unlink(missing_ok=True)
            self.batch.clear()
            self.catchup = False
        except OSError:
            log("Could not start or speak the announcement.")
            self.interrupt()

    def finished(self, child, raw):
        if child is not self.jean:
            return
        if raw == b"ready":
            self.ready = True
            self.refresh()
        elif raw == str(self.turn).encode():
            log("Finished playing the announcement.")
            self.current = None
            self.cut()
            self.refresh()

    def ended(self, child):
        if child is self.jean:
            log("Speech stopped before playback finished." if self.ready else "The voice kit could not load.")
            self.interrupt()
        super().ended(child)

    def palm_shown(self):
        self.interrupt()

    def cut(self):
        self.palm.rest()
        self.stop_picker()
        child = self.jean
        talk.kill(child)
        if child and child.poll() is None:
            # EOF can precede exit, especially while Torch releases its pages.
            # Reap without blocking the session and keyboard event loop.
            threading.Thread(target=child.wait, daemon=True).start()
        self.jean = self.current = None
        self.ready = False

    def interrupt(self):
        if self.batch or self.current:
            log("Announcement interrupted.")
        self.generation += 1
        self.cut()
        self.batch.clear()
        self.catchup = False

    def key_event(self):
        try:
            if talk.KEY.read_text() in ("down", "tap", "hold", "cancel"):
                self.interrupt()
        except OSError:
            self.interrupt()

    def cancel(self):
        # Gate.read and the login bus use cancel on disconnect. A normal
        # SIGTERM goes directly to loop.quit and must not cause a restart.
        log("Lost the audio or login monitor. Restarting the reader.")
        self.failed = True
        self.interrupt()
        self.quit()

    def close(self):
        self.interrupt()
        self.gate.close()
        self.rest_store()
        for watcher in self.watches:
            watcher.cancel()
        for path in (ESCAPE, QUIET, t3.focus_file()):
            path.unlink(missing_ok=True)


def main():
    if os.getenv("HYPRBRO_TEST_JAIL") or os.getenv("HYPRBRO_NO_LIVE") == "1":
        return
    os.environ["PATH"] = str(Path.home() / ".local/bin") + os.pathsep + os.environ["PATH"]
    loop = GLib.MainLoop()
    reader = Reader(loop.quit)
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGTERM, loop.quit)
    try:
        reader.start_reader()
        loop.run()
    finally:
        reader.close()
    return int(reader.failed)


if __name__ == "__main__":
    sys.exit(main())
