"""Studio observes one detached 'bro update'. Only the updater changes the release."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core/lib"))
from release_names import RELEASE_TAG
import update_notes
from whats_new import installed_notes

BRO = ROOT / "bin/bro"
STATE = Path(os.environ.get("HYPRBRO_STATE") or
             Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "hyprbro") / "updates"
JOB = STATE / "studio.json"
BOOT = Path("/proc/sys/kernel/random/boot_id")
ACTIVE = {"starting", "running"}
FAILED = "BrOS couldn’t finish the update. Check for updates again."
START_FAILED = "The updater couldn’t start. Try again after signing back in."
UNDO_FAILED = "BrOS couldn’t go back. Open Details & undo to try again."


def read(path):
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(job, state, message="", **extra):
    job.update(state=state, message=message, **extra)
    with tempfile.NamedTemporaryFile("w", dir=STATE, delete=False) as out:
        json.dump(job, out)
    os.replace(out.name, JOB)


def offer(facts):
    """Tie a click and any metered consent to the check the person saw."""
    prefs = facts.get("update", {})
    tag = facts.get("tag")
    if (prefs.get("channel") != "stable" or not prefs.get("source") or facts.get("error")
            or facts.get("available") is not True or not isinstance(tag, str) or not RELEASE_TAG.fullmatch(tag)):
        return ""
    fields = [tag, prefs["source"], prefs.get("version"), facts.get("checked_at"),
              facts.get("download_bytes"), facts.get("checked_oid"), facts.get("packages")]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def status():
    try:
        result = subprocess.run([BRO, "update", "status", "--json"], stdin=subprocess.DEVNULL,
                                capture_output=True, check=True, timeout=15)
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise ValueError("BrOS couldn’t read the update status. Check again.") from error


def owed(facts):
    """What this PC still needs to finish an update, however it was installed. The updater words it."""
    finish = facts.get("finish")
    return finish if isinstance(finish, dict) and finish.get("button") else {}


def notes(facts, job):
    """The notes of the update that is offered, going in, or waiting for its restart. Newest first."""
    reading = facts.get("reading") or {}
    tag, state = reading.get("tag"), job.get("state")
    if not tag or job.get("undo"):
        return []
    offered = facts.get("available") is True and tag == facts.get("tag")
    installed = tag == facts.get("update", {}).get("version") and (owed(facts) or state in ("restart", "done"))
    if not (offered or installed or state in ACTIVE):
        return []
    return laid_out(reading["notes"])


def laid_out(blocks):
    """Each release's notes for the page: its lines, and the sections its list leads to."""
    result = [{"tag": block["tag"], "rows": update_notes.rows(update_notes.safe_text(block["text"]))} for block in blocks]
    return [block | {"sections": update_notes.sections(block["rows"])} for block in result]


def own_notes(facts):
    """The notes of the release this PC is on, to open any time. BrOS brought them, so this needs no connection."""
    try:
        return laid_out(installed_notes(ROOT, facts["update"]["version"]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def played(facts):
    """A draft of the notes, offered and installed for show. Nothing here reaches the updater."""
    label, over = facts["preview"]["label"], bool(facts["finish"].get("button"))
    job = (dict(state="restart", message=facts["finish"]["line"]) if over else
           dict(state="running", message=label, seconds=int(facts["preview"]["seconds"])) if label else {})
    return dict(offer="preview", tag=facts["tag"], job=job, finish=facts["finish"] if over else {}, played=True,
                forecast="" if label or over else facts["finish"]["line"], notes=notes(facts, job))


def view(facts):
    """The job, and what is still owed once it is over. That line stays until the start that settles it."""
    if facts.get("preview"):
        return played(facts)
    result = report(facts)
    finish, job = result["finish"], result["job"]
    state = job.get("state")
    if finish and state not in ACTIVE:
        if state == "failed":
            job["message"] = f"{job['message']} {finish['line']}"
        elif not (state == "restart" and job.get("undo")):
            job.update(state="restart", message=finish["line"])
    elif state == "restart":
        result["job"] = {}
    result["notes"] = notes(facts, result["job"])
    result["own_notes"] = [] if state in ACTIVE else own_notes(facts)
    return result


def report(facts):
    key = offer(facts)
    result = dict(offer=key, tag=facts["tag"] if key else "", job={}, finish=owed(facts),
                  forecast=(facts.get("finish") or {}).get("line", "") if key and not owed(facts) else "")
    job = read(JOB)
    if not job or job.get("boot") != BOOT.read_text().strip():
        return result
    state = job.get("state")
    if state in ACTIVE:
        if state == "starting" and time.monotonic() - job["started"] > 30:
            job.update(state="failed", message=START_FAILED)
        elif state == "running":
            if not Path(f"/proc/{job['pid']}").exists():
                job.update(state="failed", message=UNDO_FAILED if job.get("undo") else FAILED)
            elif (STATE / job["dialog"] / "open").exists():
                job["message"] = "Waiting for your password…"
            elif (STATE / job["dialog"] / "asking").exists():
                job["message"] = "Waiting for your answer…"
            elif job.get("undo"):
                pass
            elif next(STATE.glob("fetch-*"), None):
                job["message"] = "Downloading and verifying the release…"
            elif next(STATE.glob("packages-*"), None):
                job["message"] = "Downloading system packages…"
    elif state in ("restart", "done"):
        if facts.get("update", {}).get("version") != job.get("installed") or (state == "done" and facts.get("checked_at")):
            return result
    elif state == "canceled" and time.monotonic() - job.get("finished", 0) > 10:
        return result
    elif state == "failed" and job.get("installed") and not facts.get("checked_at"):
        if job["installed"] != facts.get("update", {}).get("version"):
            return result
    elif not job.get("undo") and (not key or job.get("offer") != key):
        return result
    result["job"] = {name: job[name] for name in ("state", "message", "checked_at", "summary", "undo") if name in job}
    if state in ACTIVE and "started" in job:
        result["job"]["seconds"] = int(time.monotonic() - job["started"])
    return result


def service(token):
    # No scope, pipe or pseudo-terminal. The user manager owns the worker.
    carry = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "HYPRLAND_INSTANCE_SIGNATURE", "XDG_RUNTIME_DIR",
             "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "HYPRBRO_STATE", "HYPRBRO_CONFIG", "HYPRBRO_LIB")
    subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--service-type=exec",
                    "--unit=bros-studio-update.service", f"--setenv=HYPRBRO_ROOT={ROOT}",
                    *(f"--setenv={name}" for name in carry if os.environ.get(name)),
                    "--", sys.executable, "-IB", str(Path(__file__).resolve()), token],
                   check=True, timeout=15, stdin=subprocess.DEVNULL, capture_output=True)


def require_live():
    if os.environ.get("HYPRBRO_NO_LIVE") == "1" or os.environ.get("HYPRBRO_TEST_SANDBOX"):
        raise ValueError("Updates are unavailable in this sandbox.")


def launch(job, message):
    save(job, "starting", message)
    try:
        service(job["token"])
    except (OSError, subprocess.SubprocessError):
        save(job, "failed", START_FAILED)


def start_undo():
    """Go back in a unit of its own. It takes minutes, and closing Studio must not end it."""
    require_live()
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "studio.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("BrOS is busy. Try again when the other task finishes.") from error
        launch(dict(undo=True, offer="", token=uuid.uuid4().hex, boot=BOOT.read_text().strip(),
                    started=time.monotonic()), "Checking the saved release…")
    return {"job_started": True}


def start(key, confirmed=False):
    if key == "preview":
        update_notes.press()
        return {}
    require_live()
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "studio.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {}
        facts = status()
        current = view(facts)
        previous = current["job"]
        if not key or key != current["offer"] or previous.get("state") in ACTIVE | {"restart"}:
            return {}
        job = dict(offer=key, token=uuid.uuid4().hex, boot=BOOT.read_text().strip(),
                   started=time.monotonic(), checked_at=facts.get("checked_at"),
                   consent=confirmed and previous.get("state") == "metered")
        launch(job, "Starting the updater…")
    return {}


def failure(line):
    if "Administrator authorization failed" in line:
        return "Authorization failed. Check your password and try again."
    if "connection" in line or "download" in line.lower():
        return "The download stopped. Check your connection and try again."
    if "space" in line.lower():
        return "There isn’t enough disk space. Free up space and try again."
    if "Another BrOS operation" in line:
        return "BrOS is busy. Try again when the other task finishes."
    if "signature" in line.lower() or "verif" in line.lower():
        return "BrOS couldn’t verify the release. Check the source address."
    if "undo" in line.lower():
        return "The update stopped. Open Details & undo to review recovery."
    return FAILED


def undo(job, dialog):
    """Show the lines `bro update undo` prints. It asks first, and it knows how long this takes."""
    env = os.environ | {"BROS_STUDIO_DIALOG": str(dialog)}
    env.pop("SUDO_ASKPASS", None)
    error, back = UNDO_FAILED, ""
    with subprocess.Popen([BRO, "update", "undo", "--confirm"], env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace") as process:
        for line in process.stdout:
            line = line.strip()
            if line.startswith(("Going back to ", "Putting ")):
                save(job, "running", line)
            elif line.startswith("Rolled back."):
                back = line.removeprefix("Rolled back.").strip() + " "
            elif line.startswith("bro update:"):
                error = line.removeprefix("bro update:").strip()
    if not process.returncode:
        after = status()
        # A release from before the restart advice cannot say what going back to it needs.
        save(job, "restart", back + (owed(after).get("line") or "Restart to finish."), installed=after["update"]["version"])
    elif error.startswith("Undo canceled") or (dialog / "canceled").exists():
        save(job, "canceled", "Undo canceled.", finished=time.monotonic())
    else:
        save(job, "failed", error)


def install(job, before, dialog):
    env = os.environ.copy()
    env.pop("SUDO_ASKPASS", None)  # Let sudo_ticket select BrOS’s own dialog.
    env["BROS_STUDIO_DIALOG"] = str(dialog)
    if before.get("checked_oid"):
        env["BROS_CHECKED_OID"] = before["checked_oid"]
    changed = False
    error = FAILED
    canceled = False
    with subprocess.Popen([BRO, "update"], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors="replace") as process:
        for line in process.stdout:
            if line.startswith("Saved Snapper root snapshot"):
                pending = read(STATE / "releases.json").get("pending") or {}
                changed |= bool(pending.get("generation_request"))
                save(job, "running", "Installing the desktop…")
            elif line.startswith("Locking in the tested BrOS package set"):
                changed = True
                save(job, "running", "Installing system packages…")
            elif line.startswith(("Updating to ", "Step 2 of 2. Adding ", "Adding the default desktop")):
                save(job, "running", "Setting up desktop components…")
            elif line.startswith("Downloading graphics files for "):  # core/lib/app_graphics.py
                save(job, "running", line.strip())
            elif line.startswith("Restoring the previous"):
                save(job, "running", "Restoring the previous release…")
            elif line.startswith("bro update:"):
                error = failure(line)
                canceled = line.startswith("bro update: Update canceled.")
    after = status()
    version = after["update"]["version"]
    if process.returncode:
        if (canceled or (dialog / "canceled").exists()) and version == before["update"]["version"] and not changed:
            save(job, "canceled", "Update canceled. Nothing changed.", finished=time.monotonic())
        else:
            save(job, "failed", error, installed=version)
    elif version == before["tag"] or version != before["update"]["version"]:
        finish = owed(after)
        save(job, "restart" if finish else "done", finish.get("line", "Update installed"),
             installed=version, summary=before["update"].get("summary", "") if version == before["tag"] else "")
    else:
        save(job, "failed", FAILED)


def worker(token):
    require_live()
    with (STATE / "studio.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        job = read(JOB)
        if not token or job.get("token") != token or job.get("state") != "starting":
            return
        try:
            if job.get("undo"):
                with tempfile.TemporaryDirectory(dir=STATE, prefix="dialog-") as folder:
                    save(job, "running", job["message"], pid=os.getpid(), dialog=Path(folder).name)
                    undo(job, Path(folder))
                return
            from update import metered
            facts = status()
            if offer(facts) != job["offer"]:
                save(job, "failed", "The release changed. Check again.")
                return
            if not job["consent"] and metered():
                size = facts.get("download_bytes")
                amount = f"About {max(1, round(size / 1_000_000))} MB" if type(size) is int and size > 0 else "Size unknown"
                message = amount + ". Download on this metered connection?"
                if type(size) is int and size == 0:
                    message = "The release is already downloaded. Continue on this metered connection?"
                save(job, "metered", message)
                return
            with tempfile.TemporaryDirectory(dir=STATE, prefix="dialog-") as folder:
                save(job, "running", "Preparing the release…", pid=os.getpid(), dialog=Path(folder).name)
                install(job, facts, Path(folder))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            save(job, "failed", UNDO_FAILED if job.get("undo") else FAILED)


if __name__ == "__main__":
    worker(sys.argv[1])
