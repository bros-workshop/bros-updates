#!/usr/bin/python3 -I
"""t_peek.py BUILD: the real peek with its real boxes, drawn without a desktop. What could bite somebody: a kind of file that doesn't
show, a damaged or endless one that hangs, a reader that can reach something, a box left behind, anything written."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib, os, random, re, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
BUILD = Path(sys.argv[1]).resolve()
WORK = Path(tempfile.mkdtemp(prefix="peek-"))
FILES, OUT = WORK / "files", WORK / "out"
FILES.mkdir(), OUT.mkdir()
WALL = WORK / "wall.png"
Image.new("RGB", (640, 400), "#203050").save(WALL)
passed, failed = 0, []


def check(name, ok, more=""):
    global passed
    if ok:
        passed += 1
    else:
        failed.append(name)
        print("FAIL", name, more, flush=True)


def look(path, words="clock", wait=60):
    """-> (picture|card|nothing|hung|died, the whole line)"""
    try:
        r = subprocess.run([BUILD / "hyprbro-peek", "--render", OUT, "1280x800", "1", WALL, "-", words, path], capture_output=True, text=True, timeout=wait)
    except subprocess.TimeoutExpired:
        return "hung", ""
    found = re.search(r"(picture|card|nothing) \d+ x \d+", r.stdout)
    return (found[1] if found and r.returncode == 0 else "died"), r.stdout.strip() + r.stderr.strip()


def tree(top):
    return sorted((str(p.relative_to(top)), p.lstat().st_size, p.lstat().st_mtime_ns) for p in Path(top).rglob("*"))


def boxes():
    """Every box this test's files have, by what it was started as."""
    found = []
    for p in Path("/proc").glob("[0-9]*"):
        try:
            words = (p / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if any(w.endswith(b"hyprbro-peek-box") for w in words):
            found.append((int(p.name), words[0]))
    return found


subprocess.run([sys.executable, "-I", HERE / "make-files.py", FILES], check=True)
kinds = sorted(p for p in FILES.iterdir())
home = Path(os.environ["HOME"])
before, sums = tree(home), {p: hashlib.sha256(p.read_bytes()).digest() for p in kinds if p.is_file()}
stamps = {p: (p.stat().st_mtime_ns, p.stat().st_atime_ns) for p in kinds if p.is_file()}

# ---- every kind shows, and what nobody can show gets the card
with ThreadPoolExecutor(3) as pool:
    for p, (how, said) in zip(kinds, pool.map(look, kinds)):
        check(f"{p.name} shows", how == ("card" if p.suffix in (".bin", ".iso") else "picture"), said)

# ---- damaged: half of it, and with holes in it. Any end is fine but a hang or a crash.
random.seed(7)
bad = WORK / "bad"
bad.mkdir()
broken = []
for p in kinds:
    if not p.is_file():
        continue
    data = p.read_bytes()
    (bad / ("half " + p.name)).write_bytes(data[: len(data) // 2])
    holes = bytearray(data)
    for _ in range(max(4, len(data) // 2000)):
        holes[random.randrange(min(8, len(data) - 1), len(data))] = random.randrange(256)
    (bad / ("holes " + p.name)).write_bytes(holes)
    broken += [bad / ("half " + p.name), bad / ("holes " + p.name)]
# endless: 6 GB that take no room, under names that promise something
for name in ("endless.jpg", "endless.txt", "endless.pdf", "endless.mp4", "endless.zip", "endless.docx"):
    with open(bad / name, "wb") as f:
        f.truncate(6 << 30)
    broken.append(bad / name)
(bad / "empty.png").touch(), (bad / "shut.txt").write_text("no"), (bad / "shut.txt").chmod(0), os.mkfifo(bad / "pipe.txt")
broken += [bad / "empty.png", bad / "shut.txt", bad / "pipe.txt", bad / "gone.jpg", Path("/dev/zero")]
with ThreadPoolExecutor(3) as pool:
    for p, (how, said) in zip(broken, pool.map(look, broken)):
        check(f"{p.name} ends well", how in ("picture", "card"), how + " " + said)
        if p.name in ("empty.png", "shut.txt", "pipe.txt", "gone.jpg", "zero"):
            check(f"{p.name} gets the card", how == "card", said)

# ---- nothing written, nothing touched
check("nothing new in the home folder", tree(home) == before, str(set(tree(home)) ^ set(before))[:300])
check("the files are as they were", all(hashlib.sha256(p.read_bytes()).digest() == s for p, s in sums.items()))
check("and so are their dates", all(p.stat().st_mtime_ns == stamps[p][0] for p in stamps))

# ---- the box: alone, and gone with the peek
film = next(p for p in kinds if p.suffix == ".mp4")
peek = subprocess.Popen([BUILD / "hyprbro-peek", "--render", OUT, "1280x800", "1", WALL, "-", "clock,20", film], stdout=subprocess.PIPE)
peek.stdout.readline()
inside = [pid for pid, first in boxes() if not first.endswith(b"bwrap")]
check("a film has a box", inside)
for pid in inside[:1]:
    root = Path(f"/proc/{pid}/root")
    check("no network in it", os.readlink(f"/proc/{pid}/ns/net") != os.readlink("/proc/self/ns/net"))
    try:
        seen = {p.name for p in root.iterdir()}
    except PermissionError:
        seen = set()      # it doesn't even let itself be looked at
    check("no home folder in it", not seen & {"home", "srv", "root", "run", "etc" if (root / "etc/passwd").exists() else ""}, str(seen))
    status = Path(f"/proc/{pid}/status").read_text()
    check("no rights in it", re.search(r"CapEff:\s+0+$", status, re.M) and re.search(r"Seccomp:\s+2", status), status[-400:])
peek.kill()
peek.wait()
end = time.monotonic() + 5
while boxes() and time.monotonic() < end:
    time.sleep(.05)
check("the box is gone with the peek", not boxes(), str(boxes()))

subprocess.run(["chmod", "-R", "u+rwX", WORK])
subprocess.run(["rm", "-rf", "--", WORK])
print(f"peek: {passed} passed, {len(failed)} failed")
sys.exit(bool(failed))
