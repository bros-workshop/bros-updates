"""Rebuild the approved folder snapshot in the copy worker. Only the receipt outlives the process."""
from contextlib import ExitStack
import re

import backup_drive as copy
import job_power
import job_runner
import words as w


def device(drive):
    return dict(drive=drive.path.name, mount=drive.mount, key=list(drive.key), sequence=drive.sequence)


def same(details, drive):
    return all(details.get(k) == v for k, v in device(drive).items())


def unreliable(rows, drive):
    return any(row["kind"] == "backup" and row.get("reason") in {"verify", "write", "size"}
               and same(row["details"], drive) for row in rows)


def valid(row):
    info = row["details"]
    if (info.get("folder") not in copy.FOLDERS or not isinstance(info.get("drive"), str)
            or not info["drive"].isprintable() or "/" in info["drive"] or len(info["drive"]) > 64
            or type(info.get("checking")) is not bool or type(info.get("files")) is not int
            or type(info.get("size")) is not int or not 0 <= info["size"] < 2**70
            or not 1 <= info["files"] < 2**63):
        return False
    if row["state"] == "done":
        return (isinstance(row.get("name"), str) and isinstance(row.get("identity"), list)
                and len(row["identity"]) == 2 and all(type(v) is int for v in row["identity"])
                and type(row.get("repairs")) is int and row["repairs"] >= 0 and
                bool(re.fullmatch(info["folder"] + r" - \d{4}-\d\d-\d\d(?: \(\d{1,3}\))?", row["name"])))
    return True


def progress(row):
    """A damaged, temporary progress file must not hide the Stop button."""
    data = row.get("progress", {})
    if not isinstance(data, dict) or not isinstance(data.get("phase"), str) or data["phase"] not in w.BACKUP_PHASE:
        return {}
    if data["phase"] in ("write", "verify"):
        for key, total in (("done", "size"), ("count", "files")):
            if type(data.get(key)) is not int or not 0 <= data[key] <= row["details"][total]:
                return {}
        for key in ("left", "extra"):
            value = data.get(key)
            if value is not None and not (type(value) in (float, int) and 0 <= value < 2**63):
                return {}
    return data


def receipt(row):
    if row["state"] != "done" or row["kind"] != "backup" or not valid(row):
        raise copy.Refused("drive")
    info = row["details"]
    for drive in copy.drives():
        if same(info, drive):
            with drive.pin() as fd:
                if info.get("volume") and copy.copy_checks.drive_key(fd) != info["volume"]:
                    raise copy.Refused("drive")
            return copy.Receipt(drive, row["name"], tuple(row["identity"]), info["checking"], row["repairs"])
    raise copy.Refused("drive")


def execute(worker, approval):
    """Recover the drive from Files, never from a saved path. Recheck the approval after queuing."""
    row = worker.row
    info = row["details"]
    if not valid(row) or not re.fullmatch(r"[0-9a-f]{64}", approval["fingerprint"]):
        return dict(state="failed", reason="changed")
    try:
        drive = next(d for d in copy.drives() if same(info, d))
        if drive.fs != approval["fs"] or drive.block != approval["block"]:
            raise copy.Refused("drive")
        with drive.pin() as fd:
            if info["volume"] and copy.copy_checks.drive_key(fd) != info["volume"]:
                raise copy.Refused("drive")
    except (StopIteration, OSError, copy.Refused):
        return dict(state="failed", reason="drive")
    plan = copy.Plan(info["folder"], drive, approval["fingerprint"], info["files"], info["size"],
                     approval["required"], approval["preference"], info["volume"], None)
    work = Copy(plan)
    if info != work.details or row["needs"] != list(work.needs):
        return dict(state="failed", reason="changed")
    return work(worker)


class Copy:
    kind = "backup"

    def __init__(self, plan):
        drive = plan.drive
        self.label = w.JOB_BACKUP.format(folder=plan.folder)
        resource = f"disk-{drive.sequence}" if drive.sequence is not None else f"device-{drive.key[0]}"
        self.needs = (resource,)
        self.job = copy.Job(plan.folder, drive, plan)
        self.details = dict(device(drive), folder=plan.folder, checking=plan.checking, files=plan.files,
                            size=plan.size, volume=plan.volume_key)
        self.approval = dict(fingerprint=plan.fingerprint, required=plan.required, preference=plan.preference,
                             fs=drive.fs, block=drive.block)

    def __call__(self, worker):
        steps = self.steps(worker)
        try:
            while True:
                next(steps)
        except StopIteration as result:
            return result.value

    def steps(self, worker):
        job = self.job
        with ExitStack() as stack:
            stack.callback(job.close)
            if unreliable(worker.store.rows(), job.drive):
                return dict(state="failed", reason="unreliable")
            try:
                stack.enter_context(job_power.hold(w.JOB_HOLD.format(folder=job.folder)))
            except OSError:
                return dict(state="failed", reason="sleep")
            try:
                worker.progress("recheck", started=False)
                while True:
                    worker.check()
                    if result := job.advance():
                        return dict(state="done", name=result.name, identity=list(result.key), repairs=result.repairs)
                    extra, left = job.estimate()
                    worker.progress(job.step, done=job.done, count=job.count, extra=extra, left=left,
                                    started=job.started)
                    yield
            except job_runner.Stopped:
                return dict(state="stopped", reason="stop", partial=job.started)
            except (copy.Refused, OSError) as error:
                reason = error.args[0] if isinstance(error, copy.Refused) else (
                    "read" if job.step in {"verify", "repair", "sizes"} or not job.started else "write")
                return dict(state="failed", reason=reason, partial=job.started)
