"""One chosen local folder, one removable drive and explicit review before copying."""
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess

import backpack_drive

from actions import Cards
import home_sizes
import backup_drive as copy
import backup_job
import job_notice
import words as w

STOP = {"stop", "cancel", "stop checking", "stop copying", "stop the backup", "stop the copy",
        "cancel the backup", "cancel the copy", "put it back"}


def launch(value):
    if value in {"choose", "status"}:
        return ("backup.ready" if value == "status" else "backup.choices"), {}
    if value.title() in copy.FOLDERS:
        return "backup.run", dict(folder=value.title(), drive="")
    return None


def intent(text):
    if text in {"back up my files", "backup my files", "back up my personal files", "set up my backpack",
                "set up a backup drive", "change my backpack drive", "use a different backpack drive"}:
        return "backup.personal", {"action": "backup"}
    if text in {"get back a file i deleted", "restore my files", "restore a file", "recover a deleted file",
                "get my files back", "undelete a file", "restore a backup", "show my backups"}:
        return "backup.personal", {"action": "restore"}
    if re.fullmatch(r"(?:stop using|forget) my (?:backpack|backup)(?: drive)?|turn off (?:my |the )?backpack|"
                    r"stop asking me to back up(?: my files)?", text):
        return "backup.personal", {"action": "stop"}
    if text in {"when was my last backup", "show my last backup", "is my backup ok"}:
        return "backup.personal", {"action": "status"}
    if text in {"check my backup drive", "is my backup drive ready", "is my backup drive ready for another copy",
                "can i back up my files", "is there room for a backup", "bro bigbro backup status"}:
        return "backup.ready", {}
    if text in {"back up", "backup", "run a backup", "make a backup",
                "make a copy of my important files", "back up my work", "start a backup", "bro bigbro backup"}:
        return "backup.choices", {}
    match = re.fullmatch(r"(?:(?:back up|backup|copy|put|make a copy of) (?:the |my )?|bro bigbro backup )"
                         r"(documents|photos|pictures|videos|music|desktop|downloads)(?: folder)?"
                         r"(?: (?:on|to|onto) (?:my |a |the )?(?:usb|flash drive|usb drive|external drive))?", text)
    if match:
        return launch("pictures" if match[1] == "photos" else match[1])
    if text in {"show my backup", "show my copy", "where is my backup"}:
        return "backup.show", {}
    return None


def count(n):
    return w.BACKUP_ONE if n == 1 else w.BACKUP_MANY.format(n=n)


def duration(seconds):
    if seconds < 1:
        return w.COPY_SHORT
    unit, labels = (3600, w.HOURS) if seconds >= 7200 else (60, w.MINUTES) if seconds >= 60 else (1, w.SECONDS)
    n = max(1, round(seconds / unit))
    return w.COPY_TIME.format(length=labels[n != 1].format(n=n))


def cost(plan):
    if not plan.checking:
        return w.BACKUP_OFF
    if plan.check_seconds is None:
        return w.BACKUP_FIRST
    return w.BACKUP_ESTIMATE.format(duration=duration(plan.check_seconds))


@dataclass(frozen=True)
class Pick:
    folder: str = ""
    drive: copy.Drive | None = None


class Backup(Cards):
    label = w.BACKUP
    intent = staticmethod(intent)
    shortcuts = {"backup-ready": ("backup.ready", {}), "backup": ("backup.choices", {})}
    job = None
    intent_mode = "review"

    valid = staticmethod(backup_job.valid)
    announcement = staticmethod(job_notice.announce)

    def __init__(self, command, size, jobs):
        super().__init__(command)
        self.size = size
        self.jobs = jobs
        self.jobs.register("backup", self)
        self.selected = None

    def active(self):
        return None

    def clear(self):
        if self.job:
            self.job.close()
            self.job = None
        self.selected = None
        super().clear()

    def retry(self, title, body, *, folder=""):
        return dict(eyebrow=w.BACKUP, title=title, body=body,
                    choices=[self.button(w.RETRY, Pick(folder), "restore")])

    def retry_job(self, row):
        return self.pick(row["details"]["folder"])

    def follow(self, row):
        if row["state"] == "done":
            self.selected = row["id"]
            return self.show()
        return self.retry_job(row)

    @staticmethod
    def browse():
        return dict(id="backup-home", text=w.BACKUP_OPEN, icon="folder")

    def plan(self, name, folder="", drive="", action=""):
        if name == "backup.personal":
            if action not in {"backup", "restore", "stop", "status"}:
                raise ValueError("action")
            if action == "stop":
                return dict(title=w.BACKPACK_STOP, body=w.BACKPACK_STOP_BODY,
                            command=self.command("backpack", "stop"), choices=[self.button(w.BACKPACK_STOP_GO, "stop", "folder")])
            restore = action == "restore"
            return dict(title=backpack_drive.status(), command=self.command("backpack", action),
                        choices=[self.button("Restore files" if restore else "Review backup",
                                             "restore" if restore else "backup", "folder")])
        if name == "backup.show":
            return self.manage()
        if name == "backup.stop":
            return self.stop() if self.job else self.jobs.plan("jobs.stop", kind="backup")
        if name == "backup.run" and folder not in copy.FOLDERS:
            raise ValueError("folder")
        return self.pick(folder, drive, status=name == "backup.ready")

    def code(self, folder=""):
        return self.command("bigbro backup", *([folder.lower()] if folder else []))

    def pick(self, folder="", drive="", *, status=False, selected=None):
        try:
            volumes = copy.drives()
            if selected and selected not in volumes:
                raise copy.Refused("drive")
            if drive:
                volumes = [d for d in volumes if d.id == drive]
                if not volumes:
                    raise copy.Refused("drive")
            view = self.menu(folder, volumes, status)
        except (OSError, copy.Refused):
            view = self.retry(w.BACKUP_BAD, w.BACKUP_ERRORS["drive"], folder=folder)
        return dict(view, command=self.code("status" if status else folder))

    def menu(self, folder, volumes, status):
        if not volumes:
            view = self.retry(w.BACKUP_CONNECT, w.BACKUP_MOUNT, folder=folder)
            view["choices"].insert(0, self.browse())
            return view
        ready, problems = [], []
        history = self.jobs.rows("backup")
        for d in volumes:
            if backup_job.unreliable(history, d):
                why = w.BACKUP_UNRELIABLE
            elif not d.writable:
                why = w.BACKUP_READ_ONLY
            elif d.free <= d.margin:
                why = w.BACKUP_SPACE_FAIL
            else:
                ready.append(d)
                continue
            problems.append(why.format(drive=d.path.name))
        if not ready:
            return self.retry(problems[0], " ".join([*problems[1:], w.BACKUP_NEW]), folder=folder)
        if len(ready) > 1:
            choices = []
            for d in ready:
                space = w.BACKUP_SPACE.format(space=self.size(d.free))
                label = w.FOLDER_ROW.format(name=d.path.name, size=space)
                choices.append(dict(self.button(label, Pick(folder, d), "usb"),
                                    label=d.path.name, amount=space))
            return dict(eyebrow=w.BACKUP, title=w.BACKUP_DRIVES, body=" ".join(problems), choices=choices)
        d = ready[0]
        if not folder:
            choices = [self.button(item, Pick(item, d), "folder") for item in copy.folders()]
            if not choices:
                return self.retry(w.BACKUP_NONE, w.BACKUP_LOCAL)
            state = w.BACKUP_GOOD.format(drive=d.path.name, space=self.size(d.free))
            return dict(eyebrow=w.BACKUP, title=state if status else w.BACKUP_FOLDERS,
                        body=" ".join(filter(None, ["" if status else state, w.BACKUP_STEP, *problems])),
                        choices=choices)
        self.job = copy.Job(folder, d)
        self.intent_mode = "review"
        return self.progress()

    def preview(self, item):
        if isinstance(item, str) and item in {"backup", "restore", "stop"}:
            try:
                result = subprocess.run([backpack_drive.env.ROOT / "bin/bro", "backpack", item],
                                        capture_output=True, timeout=5)
                if not result.returncode:
                    return dict(title="Backpack", handoff=True)
            except (OSError, subprocess.TimeoutExpired):
                pass
            return dict(title="Open Backpack in Toggles to review your files.")
        if isinstance(item, Pick):
            return self.pick(item.folder, item.drive.id if item.drive else "", selected=item.drive)
        issues, start = item
        return self.issues(issues, start)

    def issues(self, rows, start=0):
        kinds = {reason for reason, _ in rows}
        body = (w.BACKUP_RENAME if kinds == {"name"} else w.BACKUP_LIMIT if kinds == {"size"} else w.BACKUP_PROBLEMS)
        page = rows[start:start + 4]
        marks = sorted({char for _, path in page for char in path if char in '<>:"\\|?*'})
        if marks and kinds == {"name"} and all(path.isprintable() and not path.endswith((" ", ".")) for _, path in page):
            body = w.BACKUP_PUNCTUATION.format(marks=" ".join(f"“{c}”" for c in marks))
        lines = [(w.BACKUP_FILENAME if reason == "name" else w.BACKUP_OVERSIZE).format(
            name=path if path.isprintable() else repr(path)) for reason, path in page]
        choices = [self.browse(), self.button(w.RETRY, Pick(), "restore")]
        if start + 4 < len(rows):
            choices.insert(0, self.button(w.BACKUP_NEXT, (rows, start + 4), "folder"))
        return dict(eyebrow=w.BACKUP, title=w.BACKUP_FORMAT, body=body, detail="\n".join(lines), choices=choices)

    def sample(self, plan):
        return dict(title=w.BACKUP_TITLE.format(count=count(plan.files)),
                    body=w.BACKUP_SCOPE.format(size=self.size(plan.size), cost=cost(plan)),
                    source=plan.folder, target=plan.drive.path.name, command=self.code(plan.folder))

    def commit(self, plan):
        try:
            plan.recheck()
        except copy.Refused:
            return self.retry(w.BACKUP_BAD, w.BACKUP_ERRORS["preference"], folder=plan.folder)
        try:
            return self.jobs.start(backup_job.Copy(plan))
        except (OSError, ValueError):
            return self.retry(w.BACKUP_FAILED, w.JOB_STOPPED, folder=plan.folder)

    def progress(self):
        job = self.job
        return dict(eyebrow=w.BACKUP, phase="checking", checks=1, scan=True, ability="backup.run",
                    choices=[dict(id="backup-stop", text=w.BACKUP_STOP, icon="close")],
                    title=w.BACKUP_COUNT.format(folder=job.folder),
                    body=w.BACKUP_TALLY.format(count=count(job.files), size=self.size(job.size)))

    def stop(self):
        job, self.job = self.job, None
        job.close()
        return self.retry(w.BACKUP_CANCELED, "", folder=job.folder)

    def advance(self):
        job = self.job
        try:
            result = job.advance()
            if result is None:
                return self.progress()
        except (OSError, copy.Refused) as error:
            self.job = None
            reason = error.args[0] if isinstance(error, copy.Refused) else "read"
            if reason == "format":
                return self.issues(job.issues)
            return self.retry(w.BACKUP_BAD, w.BACKUP_ERRORS[reason], folder=job.folder)
        self.job = None
        return self.offer(result, confirm=w.BACKUP_GO, **self.sample(result))

    @staticmethod
    def stop_info(row):
        return w.BACKUP_STOP_INFO if backup_job.progress(row).get("started") else ""

    @staticmethod
    def strip(row, after):
        info, progress = row["details"], backup_job.progress(row)
        phase = progress.get("phase", "recheck")
        label = after or w.BACKUP_PHASE[phase].format(**info)
        fraction = None
        left = ""
        if phase in ("write", "verify"):
            n = progress["done"] / info["size"] if info["size"] else progress["count"] / info["files"]
            fraction = max(0, min(1, n))
            if info["checking"]:
                fraction = (fraction + int(phase == "verify")) / 2
            if progress.get("left") is not None:
                left = w.JOB_REMAINING.format(time=duration(progress["left"]))
        return dict(step=label, fraction=fraction, left=left)

    def progress_view(self, row, after):
        info, progress = row["details"], backup_job.progress(row)
        item = self.strip(row, after)
        amount = w.JOB_WAIT.format(**info) if after else w.JOB_STARTED
        if item["fraction"] is not None:
            amount = w.BACKUP_PROGRESS.format(done=self.size(progress["done"]), size=self.size(info["size"]),
                                              count=progress["count"], n=info["files"])
            if item["left"]:
                amount += "\n" + w.BACKUP_ETA.format(duration=duration(progress["left"]))
                if progress.get("extra"):
                    amount += " " + w.BACKUP_LIVE.format(duration=duration(progress["extra"]))
        return dict(title=item["step"], body=amount, fraction=item["fraction"], prompt=self.stop_info(row))

    def result(self, row):
        info = row["details"]
        if row["state"] != "done":
            reason = row.get("reason")
            title, body = w.BACKUP_FAILED, w.BACKUP_ERRORS.get(reason, w.JOB_STOPPED)
            if reason == "stop":
                title, body = w.BACKUP_STOPPED, ""
            if reason == "lost":
                title = w.JOB_LOST.format(**info)
            view = self.retry(title, body, folder=info["folder"])
            if row.get("partial"):
                view["detail"] = w.BACKUP_LEFT.format(**info)
            return view
        body = w.BACKUP_DONE.format(drive=info["drive"], size=self.size(info["size"]))
        title = w.BACKUP_VERIFIED_ONE if info["files"] == 1 else w.BACKUP_VERIFIED.format(n=info["files"])
        if not info["checking"]:
            body = w.BACKUP_OFF_DONE + " " + body
            title = w.BACKUP_COPIED.format(count=count(info["files"]))
        if row["repairs"]:
            body = w.BACKUP_REPAIRED + " " + body
        return dict(self.manage(row), kind="result", eyebrow=w.VERIFIED, detail=row["name"],
                    title=title, body=body, command=self.code(info["folder"]))

    def manage(self, row=None):
        if row is None:
            row = next((r for r in self.jobs.rows("backup") if r["state"] == "done"), None)
        self.selected = row["id"] if row else None
        if row:
            return dict(title=row["name"], eyebrow=w.BACKUP, body=w.BACKUP_MANAGE,
                        choices=[dict(id="backup-files", text=w.BACKUP_SHOW, icon="folder")])
        if self.jobs.live("backup"):
            return self.jobs.plan("jobs.status", kind="backup")
        return self.retry(w.BACKUP_MISSING, w.BACKUP_MOUNT)

    def show(self, *, home=False):
        try:
            if home and home_sizes.local(Path.home(), home_sizes.mounts()):
                if home_sizes.show_uri(Path.home().as_uri()):
                    return dict(title=w.BACKUP_OPEN, handoff=True)
                return dict(title=w.SEE_FILES)
            if not home and (row := self.jobs.find(self.selected)):
                if home_sizes.show_uri(backup_job.receipt(row).uri()):
                    return dict(title=w.BACKUP_OPENED, handoff=True)
        except (copy.Refused, OSError, subprocess.TimeoutExpired):
            pass
        return self.retry(w.BACKUP_MISSING, w.BACKUP_MOUNT)
