"""Session-side job list. Only an owner with an approved plan can hand work to start()."""
from dataclasses import dataclass
import re
import time

from actions import Cards
import job_runner
import speech_kit
from job_store import Store, LIVE, FINISHED
import words as w


@dataclass(frozen=True)
class Stop:
    ability = "jobs.stop"
    job: str


class Jobs(Cards):
    shortcuts = {}
    label = w.JOB_LIST

    def __init__(self, command, kit):
        super().__init__(command)
        self.store = Store()
        self.kit = kit          # a download with a job of its own. It only borrows the strip.
        self.owners = {}
        self.children = set()
        self.listed = set()
        self.news = None
        self.focus = None
        self.menu = None
        self.opened = 0

    def register(self, kind, owner):
        self.owners[kind] = owner

    def open(self):
        self.opened = time.time()
        try:
            self.store.open()
        except (OSError, ValueError):
            pass  # A read-only state directory must not keep the instrument from opening.

    def clear(self):
        self.store.close()
        self.opened = 0
        self.reap()
        self.listed.clear()
        self.news = self.focus = self.menu = None
        super().clear()

    def reap(self):
        self.children = {p for p in self.children if p.poll() is None}

    def start(self, work):
        self.reap()
        self.store.open()
        row, lease = self.store.create(work.kind, work.label, work.needs, work.details)
        try:
            self.children.add(job_runner.start(row, lease, work.approval))
        except OSError:
            self.store.save(dict(row, state="failed", reason="launch"))
            raise
        return self.detail(self.store.read(row["id"]) or row)

    def rows(self, kind=None):
        return [row for row in self.store.rows() if (not kind or kind == row["kind"])
                and (owner := self.owners.get(row["kind"])) and owner.valid(row)]

    def live(self, kind=None):
        return [row for row in reversed(self.rows(kind)) if row["state"] in LIVE]

    def find(self, ident):
        row = self.store.read(ident)
        if row and (owner := self.owners.get(row["kind"])) and owner.valid(row):
            return row
        return None

    def intent(self, text):
        if text in {"my jobs", "show my jobs", "show me my jobs", "what are you doing", "what is running",
                    "what are you working on", "what is still going", "what is still running", "bro bigbro jobs"}:
            return "jobs.list", {}
        if re.fullmatch(r"(?:(?:how(?:'s| is) (?:my |the )?(?:backup|copy)(?: (?:going|doing|coming along))?)|"
                        r"(?:is (?:my |the )?(?:backup|copy) (?:done|ready|finished|still running))|"
                        r"(?:(?:my |the )?(?:backup|copy) (?:status|progress))|"
                        r"(?:how (?:much )?(?:longer|time is left) (?:on|for) (?:my |the )?(?:copy|backup)))", text):
            return "jobs.status", dict(job="")
        if re.fullmatch(r"(?:stop|cancel) (?:my |the )?(?:backup|copy|copying|backing up)", text):
            return "backup.stop", {}
        return None

    def plan(self, name, job="", *, kind=None):
        if name == "jobs.retry":
            row = self.find(job)
            if row and row["state"] in {"failed", "stopped"}:
                return self.owners[row["kind"]].retry_job(row)
            return dict(title=w.JOB_GONE)
        stop = name == "jobs.stop"
        if job == speech_kit.ID:
            return self.kit.plan("kit.offer")
        if job:
            if row := self.find(job):
                return self.preview(Stop(job)) if stop else self.detail(row)
            return dict(title=w.JOB_GONE)
        rows = self.live(kind)
        if not rows:
            if not stop and (history := self.rows(kind)):
                return self.detail(history[0])
            return dict(title=w.JOB_NONE if kind and not stop else w.JOB_EMPTY,
                        choices=[dict(id="backup", text=w.CHOICES["backup"][0], icon="usb")])
        if len(rows) == 1:
            return self.preview(Stop(rows[0]["id"])) if stop else self.detail(rows[0])
        return self.chooser(rows, stop)

    def chooser(self, rows, stop):
        live = [row for row in rows if row["state"] in LIVE]
        title = w.JOB_BACKUPS if all(row["kind"] == "backup" for row in rows) else w.JOB_TASKS
        if stop and live:
            title = w.JOB_WHICH_STOP if len(live) > 1 else w.JOB_STOP.format(name=live[0]["label"])
        return dict(title=title,
                    jobList=(stop, [(row["id"], row["state"]) for row in rows]),
                    choices=[self.option(row, stop) for row in rows])

    def refresh(self):
        # Keep the same slots for clicks and “the second one”, even as the queue advances.
        # A finished Stop goes to its own receipt. Never redirect it to the remaining job.
        stop, slots = self.menu
        rows = [self.find(ident) for ident, _ in slots]
        if not all(rows):
            return dict(title=w.JOB_GONE)
        if any(row["state"] != state for row, (_, state) in zip(rows, slots)):
            return self.chooser(rows, stop)

    def option(self, row, stop):
        ident = row["id"]
        title = w.JOB_SLOT.format(name=row["label"], state=w.JOB_STATE[row["state"]])
        key = ("stop-" if stop else "show-") + ident
        self.options[key] = Stop(ident) if stop else ident
        return dict(id=key, text=title, icon="close" if stop and row["state"] in LIVE else "clock")

    def active(self):
        return None

    def sample(self, action):
        row = self.find(action.job)
        if not row:
            return dict(title=w.JOB_GONE)
        return dict(title=w.JOB_STOP.format(name=row["label"]),
                    body=self.owners[row["kind"]].stop_info(row), confirm=w.BACKUP_STOP)

    def preview(self, action):
        if isinstance(action, str):
            return self.plan("jobs.status", action)
        row = self.find(action.job)
        if not row or row["state"] not in LIVE:
            return self.detail(row) if row else dict(title=w.JOB_GONE)
        return self.offer(action, **self.sample(action))

    def stop(self, ident):
        if ident == speech_kit.ID:
            self.kit.stop()
        else:
            self.store.stop(ident)

    def commit(self, action):
        self.stop(action.job)
        return self.plan("jobs.status", action.job)

    def stop_button(self, ident):
        if isinstance(ident, str) and ident in self.listed:
            return Stop(ident)
        return None

    def follow(self, ident):
        row = self.find(ident)
        if not row or row["state"] not in FINISHED:
            return dict(title=w.JOB_GONE)
        self.store.seen(row)
        return self.owners[row["kind"]].follow(row)

    def waiting_for(self, row, rows):
        if row["state"] == "waiting":
            for other in rows:
                if other["order"] < row["order"] and set(other["needs"]).intersection(row["needs"]):
                    return w.JOB_AFTER.format(name=other["label"])
        return ""

    def detail(self, row):
        owner = self.owners[row["kind"]]
        if row["state"] in FINISHED:
            return owner.result(row)
        stopping = self.store.stopped(row["id"])
        view = owner.progress_view(row, self.waiting_for(row, self.live()))
        if stopping:
            view.update(title=w.JOB_STOPPING.format(name=row["label"]), choices=[])
        else:
            # Keep the same button through progress ticks, even if a click is in flight.
            key = "stop-" + row["id"]
            self.options[key] = Stop(row["id"])
            view.update(choices=[dict(id=key, text=w.BACKUP_STOP, icon="close")])
        return dict(view, jobId=row["id"], eyebrow=row["label"])

    def snapshot(self, seen=None):
        """Progress and a single short announcement travel separately from the current answer."""
        self.reap()
        rows = self.rows()
        live = [row for row in reversed(rows) if row["state"] in LIVE]
        self.listed = {row["id"] for row in live}
        if seen and seen == self.news:
            if row := self.find(seen):
                self.store.seen(row)
        news = None
        items = self.kit.strip()
        self.listed.update(item["id"] for item in items)
        for row in live:
            owner = self.owners[row["kind"]]
            item = owner.strip(row, self.waiting_for(row, live))
            items.append(dict(item, id=row["id"], label=row["label"], stopping=self.store.stopped(row["id"])))
        for row in reversed(rows):
            if row["state"] in FINISHED and self.store.unread(row):
                fresh = self.opened and row.get("ended", 0) >= self.opened and row.get("reason") != "lost"
                news = dict(self.owners[row["kind"]].announcement(row), id=row["id"], speak=bool(fresh))
                break
        self.news = news["id"] if news else None
        return dict(items=items, news=news, count=w.JOB_ONE if len(items) == 1 else w.JOB_COUNT.format(n=len(items)),
                    poll=bool(items or self.children))
