"""An open palm stops Big Bro: his own conversation and announcement code with the real helper and a drawn hand.

Only his voice and the camera are stand-ins. Every case runs in a process of its own, side by side.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "bigbro"), str(HERE.parents[1] / "boombox")]
from pretend_desktop import Desktop  # noqa: E402

LONG = "I checked the disk and found three large folders that you have not opened since the summer. " * 2
# Speaks for eight seconds, or until it is told to be quiet, like jean.py.
VOICE = """
import json, select, sys, time
time.sleep(float(sys.argv[1])); print("ready", flush=True)
turn, end = None, 0
while True:
    if select.select([sys.stdin], [], [], .02)[0]:
        line = sys.stdin.readline()
        if not line: break
        job = json.loads(line); turn, end = (job[0], time.monotonic() + float(sys.argv[2])) if job else (None, 0)
    if turn is not None and time.monotonic() > end: print(turn, flush=True); turn = None
"""


def need(good, what):
    if not good:
        raise AssertionError(what)


class Stage:
    now = None

    def __init__(self, clip, load=.3, speaks=8):
        Stage.now = self
        self.voices = []
        self.d = Desktop(os.environ["HIGHFIVE_TOOLS"], os.environ["HIGHFIVE_MODELS"])
        self.camera = self.d.camera(clip)
        need(self.camera.said("drawn", 40), "the clip was drawn")
        os.environ.update(self.d.env)
        global talk, palm, GLib
        import palm
        import talk
        from desktop import GLib
        self.voice = [sys.executable, "-c", VOICE, str(load), str(speaks)]
        palm.command = lambda: [str(self.d.tools / "highfive"), "stop", "--models", self.d.models, "--pretend", str(self.d.pipe())]
        launch = talk.launch

        def speak(args, **more):
            need("jean.py" in str(args), f"nothing but his voice is started: {args}")
            self.voices.append(launch(self.voice, **more))
            return self.voices[-1]
        talk.launch = speak

    def until(self, done, seconds=8):
        end, context = time.monotonic() + seconds, GLib.MainContext.default()
        while not done() and time.monotonic() < end:
            context.iteration(False) or time.sleep(.002)
        return done()

    def lit(self):
        return sum(w.startswith("on") for _, w in self.camera.lines)

    def dark(self):
        return sum(w.startswith("off") for _, w in self.camera.lines)


def talking(clip, **more):
    s = Stage(clip, **more)
    s.said = []
    s.talk = talk.Talk(lambda **event: s.said.append(event))
    s.talk.allowed = lambda: True
    return s


def ask(s, text=LONG):
    s.talk.event(json.dumps(dict(answer=dict(spoken=text), turn=s.talk.turn)).encode())


def palm_stops_his_answer():
    s = talking("palm")
    ask(s)
    need(s.talk.speaking and not s.lit(), "he loads his voice, and the camera is still off")
    need(s.until(s.lit), "it goes on once he talks")
    began = time.monotonic()
    need(s.until(lambda: {"idle": True} in s.said, 4), "a palm stops him")
    need(not s.talk.speaking and not talk.BUSY.exists() and s.talk.jean.poll() is None, "quiet, and ready for the next question")
    need(s.until(s.dark, 1), "the camera is off")
    return f"{time.monotonic() - began:.1f} s after the camera went on"


def camera_ends_with_his_answer():
    s = talking("empty", speaks=2.5)
    ask(s)
    need(s.until(s.lit), "on while he talks")
    need(s.until(lambda: {"idle": True} in s.said, 5) and s.until(s.dark, .5), "off when he is done")
    ask(s)
    need(s.until(lambda: s.lit() == 2, 3), "on again for the next answer")
    s.talk.stop()
    need(s.until(lambda: s.dark() == 2, .5), "off when a key stops him")


def short_answer_needs_no_camera():
    s = talking("palm", speaks=1)
    ask(s, "Yes, it is on.")
    need(s.until(lambda: {"idle": True} in s.said, 5) and not s.lit(), "he was done before a hand could be up")


def no_picture_no_change():
    s = talking("empty", speaks=2)
    s.d.draws = False
    ask(s)
    need(s.until(lambda: {"idle": True} in s.said, 6) and not s.lit(), "without the sign he finishes, and the camera stays off")


def palm_stops_an_announcement():
    s = Stage("palm")
    import incoming
    r = incoming.Reader(lambda: None)
    r.blocked = lambda: None
    row = dict(threadId="t", projectId="p", title="Website")
    r.batch["t"] = incoming.Notice(row, "run", "Website", LONG, False)
    r.refresh()
    need(s.until(s.lit), "the camera goes on while he reads aloud")
    need(s.until(lambda: r.current is None, 4) and s.until(s.dark, 1), "a palm ends the announcement and the camera")
    need(r.jean is None, "his voice is gone too")


CASES = [palm_stops_his_answer, camera_ends_with_his_answer, short_answer_needs_no_camera, no_picture_no_change, palm_stops_an_announcement]


def main():
    if len(sys.argv) > 1:
        code = 1
        try:
            print(next(c for c in CASES if c.__name__ == sys.argv[1])() or "as it should", flush=True)
            code = 0
        except Exception as error:  # noqa: BLE001  Told to whoever started this case.
            print(repr(error), file=sys.stderr, flush=True)
        finally:
            for run in Stage.now.voices if Stage.now else ():
                talk.kill(run)
            if Stage.now:
                Stage.now.d.close()
        os._exit(code)

    def play(case):
        r = subprocess.run([sys.executable, "-B", __file__, case.__name__], capture_output=True, text=True, timeout=30)
        said = (r.stdout if r.returncode == 0 else r.stderr).strip().splitlines()[-1:]
        print("ok   " if r.returncode == 0 else "WRONG", case.__name__.replace("_", " ") + ":", *said, flush=True)
        return r.returncode
    with ThreadPoolExecutor(3) as pool:
        return int(any(list(pool.map(play, CASES))))


if __name__ == "__main__":
    sys.exit(main())
