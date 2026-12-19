"""A notice carries a receipt identifier. Opening it rechecks the receipt on this machine."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / p) for p in ("bigbro", "core/lib", "lingo/lib", "")]

import backup_job
import home_sizes
import job_store
from notices import model, send
import voice_setting
import words as w


def announce(row):
    info = row["details"]
    state = row["state"]
    if state == "done":
        text = w.JOB_READY if info["checking"] else w.JOB_SIZES
    elif row.get("reason") == "lost":
        text = w.JOB_LOST
    else:
        text = w.JOB_FAILED if state == "failed" else w.JOB_ENDED
    line = text.format(**info)
    return dict(line=line, spoken=line, action=w.JOB_SEE if state == "done" else w.JOB_RETRY, state=state)


def notify(row):
    note = announce(row)
    ok = row["state"] == "done"
    title = note["line"] if ok else w.BACKUP_ERRORS.get(row.get("reason"), note["line"])
    event = model.Event("bigbro." + row["id"], "good" if ok else "warning", title + "\n" + note["action"])
    delivered = send.deliver(event)
    if delivered and voice_setting.enabled():
        try:
            subprocess.run([sys.executable, "-IB", str(ROOT / "bigbro/speaker.py"), "--job", row["state"]],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return delivered


def open_job(store, ident):
    row = store.read(ident)
    if not row or row["kind"] != "backup" or row["state"] not in job_store.FINISHED or not backup_job.valid(row):
        return False
    args = [str(ROOT / "bin/bro"), "bigbro"]
    if row["state"] == "done":
        try:
            if home_sizes.show_uri(backup_job.receipt(row).uri()):
                store.seen(row)
                return True
        except (OSError, backup_job.copy.Refused, subprocess.TimeoutExpired):
            pass
    else:
        # A retry opens folder selection or a new review. A notice can never authorize another copy.
        args.extend(["backup", row["details"]["folder"].lower()])
    subprocess.Popen(args, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2 or not job_store.ID.fullmatch(sys.argv[1]):
        raise SystemExit(2)
    store = job_store.Store()
    store.prepare()
    raise SystemExit(0 if open_job(store, sys.argv[1]) else 1)
