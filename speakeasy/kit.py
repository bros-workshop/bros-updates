"""The speech kit: a model that turns talk into words, and the Python parts it runs on.

There are two. The small one is enough to type with. The full one gets far more right with names and in a noisy room, and
Big Bro needs it: with the small one he picks the wrong action too often. A PC keeps the one asked for last, and
bigbro/parakeet.py uses whichever is here.

kit.json pins every file by size and SHA-256, so the place it comes from never has to be trusted. A download starts with
a click, says its size first, continues where a lost connection left it and needs no system rights. The job ends when the
kit is here, and an update never carries it.

   kit.py get | full | small | stop | remove | status | fetch full|small (the job itself)"""
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
PIN = json.loads((HERE / "kit.json").read_text())
HOME = Path.home() / ".local/share/parakeet"
PARTS = HOME / ".getting"
OTHER = {"small": "full", "full": "small"}
SITE = f"lib/python{PIN['python']}/site-packages"
STATE = Path(os.environ.get("XDG_RUNTIME_DIR") or "/nowhere") / "bro-speech-kit.json"
UNIT = "bros-speech-kit"
SPARE = 1_000_000_000       # what must stay free afterward
PATIENCE = 600              # seconds without a byte before it stops and waits for a click
CHUNK = 1 << 18


def size(count):
    return f"{count / 1e9:.1f} GB" if count >= 1e9 else f"{round(count / 1e6)} MB"


def right_python():
    return "%d.%d" % sys.version_info[:2] == PIN["python"]


def folder(which):
    return HOME / PIN[which]["model"]


def missing(which=None):
    """What this PC still needs for one of the kits, or to type at all. A new Python needs only the Python part again."""
    which = which or have() or "small"
    need = [item for item in PIN[which]["files"]
            if not ((folder(which) / item["name"]).is_file() and (folder(which) / item["name"]).stat().st_size == item["bytes"])]
    if not ((HOME / "venv/bin/python").exists() and (HOME / "venv" / SITE / "sherpa_onnx/__init__.py").is_file()):
        need += PIN["python_part"]
    return need


def have():
    """The model that is here. The full one when it's both, as in bigbro/parakeet.py."""
    return next((which for which in ("full", "small") if all((folder(which) / item["name"]).is_file() for item in PIN[which]["files"])), "")


def here(item):
    """Bytes of this file that are already on the disk."""
    for name in (item["name"], item["name"] + ".part"):
        if (PARTS / name).is_file():
            return min(item["bytes"], (PARTS / name).stat().st_size)
    return 0


def running():
    try:
        with (PARTS / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True


def status(which=None):
    """For the page, the sign and `bro`: state is ready, none, getting, waiting, checking, paused or failed.
    Without a name it's about typing: any kit will do, and one on its way counts, whichever it is."""
    told, age = {}, 0
    try:
        told, age = json.loads(STATE.read_text()), time.time() - STATE.stat().st_mtime
    except (OSError, ValueError):
        pass
    on = running() or told.get("state") == "failed" or told and age < 5      # the job takes a moment to start
    which = which or have() or on and told.get("kit") or "small"
    need = missing(which)
    if not need:
        return dict(state="ready", done=0, total=0, say="The speech kit is here.")
    total, done = sum(item["bytes"] for item in need), sum(map(here, need))
    now = dict(dict(state="getting", say="") | told, kit=which, total=total, done=done)
    return now if on and told.get("kit", which) == which else dict(now, state="paused" if done else "none", say="")


def tell(state, say="", kit=None):
    try:
        kit = kit or json.loads(STATE.read_text())["kit"]
        new = STATE.with_suffix(".new")
        new.write_text(json.dumps(dict(kit=kit, state=state, say=say)))
        new.replace(STATE)
    except (OSError, ValueError, KeyError):
        pass


class Stop(Exception):
    """The job can't go on by itself. The text says why."""


class Secure(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, url):
        if request.full_url.startswith("https://") and not url.startswith("https://"):
            raise Stop("The download was sent to an unsafe address.")
        return super().redirect_request(request, fp, code, msg, headers, url)


def address():
    """Our own releases, wherever this PC gets its updates."""
    sys.path.insert(0, str(HERE.parent / "core/lib"))
    import update
    try:
        source = update.update_source(update.defaults()).removesuffix(".git").rstrip("/")
    except update.UpdateError as error:
        raise Stop(str(error)) from error
    if not source.startswith("https://"):
        raise Stop("This PC has no address for BrOS releases. Set one in Updates.")
    return f"{source}/releases/download/{PIN['tag']}"


def fetch(item, base, sleep=time.sleep):
    whole, part = PARTS / item["name"], PARTS / (item["name"] + ".part")
    if whole.is_file():
        return whole
    opener, quiet, wait, again = urllib.request.build_opener(Secure), time.monotonic(), 1, True
    while True:
        have = part.stat().st_size if part.exists() else 0
        if have < item["bytes"]:
            request = urllib.request.Request(f"{base}/{item['name']}", headers={"User-Agent": "BrOS", **({"Range": f"bytes={have}-"} if have else {})})
            try:
                with opener.open(request, timeout=20) as answer, part.open("ab" if have and answer.status == 206 else "wb") as out:
                    tell("getting")
                    while chunk := answer.read1(CHUNK):
                        out.write(chunk)
                        quiet, wait = time.monotonic(), 1
                        if out.tell() > item["bytes"]:
                            break
            except urllib.error.HTTPError as error:
                if error.code in (403, 404, 410):
                    raise Stop("The speech kit isn’t there yet. Try again later.") from error
            except (OSError, http.client.HTTPException):
                pass
            if (part.stat().st_size if part.exists() else 0) < item["bytes"]:
                if time.monotonic() - quiet > PATIENCE:
                    raise Stop("Lost the connection. Try again and it picks up where it stopped.")
                tell("waiting", "Waiting for the connection")
                sleep(wait)
                wait = min(15, wait * 2)
                continue
        tell("checking", "Checking it")
        with part.open("rb") as data:
            if hashlib.file_digest(data, "sha256").hexdigest() == item["sha256"]:
                os.fsync(data.fileno())
                part.replace(whole)
                return whole
        part.unlink()
        if not again:
            raise Stop("The download came through damaged twice. Try again later.")
        again = False


def unpack(archive):
    """A Python folder of its own beside the old one, then one rename."""
    new = HOME / "venv.new"
    shutil.rmtree(new, ignore_errors=True)
    subprocess.run([f"/usr/bin/python{PIN['python']}", "-I", "-m", "venv", "--without-pip", str(new)], check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    with tarfile.open(archive) as kit:
        kit.extractall(new, filter="data")
    subprocess.run([str(new / "bin/python"), "-I", "-c", "import numpy, sentencepiece, sherpa_onnx"], check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    old = HOME / "venv.old"
    shutil.rmtree(old, ignore_errors=True)
    if (HOME / "venv").exists():
        (HOME / "venv").rename(old)
    new.rename(HOME / "venv")
    shutil.rmtree(old, ignore_errors=True)
    archive.unlink()


def run(which, base=None, sleep=time.sleep):
    PARTS.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (PARTS / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        try:
            tell("getting", kit=which)
            need = missing(which)
            if not right_python() and any(item.get("unpacked") for item in need):
                raise Stop("This kit is for another version of BrOS. Update BrOS, then try again.")
            short = sum(item["bytes"] - here(item) + item.get("unpacked", 0) for item in need) + SPARE - shutil.disk_usage(HOME).free
            if need and short > 0:
                raise Stop(f"The disk is too full. Free up {size(short)} and try again.")
            base = base or need and address()
            for item in need:
                file = fetch(item, base, sleep)
                if item.get("unpacked"):
                    tell("checking", "Unpacking it")
                    unpack(file)
                else:
                    folder(which).mkdir(parents=True, exist_ok=True, mode=0o700)
                    file.replace(folder(which) / item["name"])
            (HOME / "CREDITS.md").write_bytes((HERE / "LICENSES.md").read_bytes())
            shutil.rmtree(folder(OTHER[which]), ignore_errors=True)
        except Stop as why:
            tell("failed", str(why))
            return False
        except (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError):
            tell("failed", "The speech kit couldn’t be put in place. Try again.")
            return False
    shutil.rmtree(PARTS)
    STATE.unlink(missing_ok=True)
    return True


def job(which):
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    good = run(which)
    sys.path[:0] = [str(HERE), str(HERE.parent / "core/lib")]
    import speakeasy
    from notices import model, send
    text = (f"The speech kit is here.\nHold {speakeasy.key()} in any text box and talk." if good else
            "The speech kit stopped.\n" + json.loads(STATE.read_text()).get("say", ""))
    send.deliver(model.Event("speakeasy.kit", "good" if good else "warning", text))
    return 0 if good else 1


def get(which=None):
    """Start the job, or leave the one that runs alone. It goes on when the window closes."""
    if not missing(which) and which != OTHER.get(have()):
        return
    if os.environ.get("HYPRBRO_NO_LIVE") == "1" or os.environ.get("HYPRBRO_TEST_JAIL"):
        return
    if running():
        if which in (None, status().get("kit")):
            return
        stop()          # somebody chose the other one meanwhile
    which = which or have() or "small"
    tell("getting", kit=which)
    root = HERE.parent
    subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--unit", UNIT, "--property=Nice=5", "--setenv=HYPRBRO_ROOT=" + str(root),
                    "/usr/bin/python3", "-ISB", str(root / "core/lib/run.py"), str(HERE / "kit.py"), "fetch", which], check=True, stdin=subprocess.DEVNULL)


def stop():
    if os.environ.get("HYPRBRO_NO_LIVE") != "1":
        subprocess.run(["systemctl", "--user", "stop", UNIT], stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    STATE.unlink(missing_ok=True)


def remove():
    stop()
    for path in (PARTS, folder("small"), folder("full"), HOME / "venv"):
        shutil.rmtree(path, ignore_errors=True)
    for path in (HOME / "CREDITS.md", STATE):
        path.unlink(missing_ok=True)


def sentence(now=None):
    now = now or status()
    share = f"{100 * now['done'] // max(1, now['total'])}% of {size(now['total'])}"
    return {"ready": now["say"], "none": f"The speech kit isn’t on this PC. It’s a {size(now['total'])} download. " + now["say"],
            "failed": now["say"], "paused": f"The speech kit is waiting at {share}."
            }.get(now["state"], f"Getting the speech kit: {share}. " + now["say"]).strip()


if __name__ == "__main__":
    verb, which = (sys.argv[1:] + ["", ""])[:2]
    if verb == "fetch" and which in OTHER:
        sys.exit(job(which))
    if verb not in ("get", "full", "small", "stop", "remove", "status"):
        sys.exit("kit.py get | full | small | stop | remove | status")
    if verb in OTHER:
        get(verb)
    elif verb != "status":
        globals()[verb]()
    # The page asks about the other model too: what it would take, and how far it is.
    print(json.dumps(dict(status(), text=sentence(), have=have(), other=status(OTHER[have()]) if have() else None)))
