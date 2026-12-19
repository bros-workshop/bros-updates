"""Private pipe from the glass. Stay interruptible even while the request worker blocks."""
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "boombox")]
import voice_setting
from waiting import BANK, CLIPS, Chooser, Cue
import desktop
import settings as boombox


def volume():
    try:
        if not voice_setting.enabled() or boombox.inhibited():
            return 0
        sound = boombox.load()
        if sound["pack"] == "off" or not sound["volume"]:
            return 0
        directory = desktop.compositor()
        if directory and desktop.dnd_clear(directory):
            return sound["volume"]
    except (OSError, ValueError):
        pass
    return 0


class Player:
    def __init__(self, report, clock=time.monotonic):
        self.clock = clock
        self.report = report
        self.process = None

    def stop(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait()
            self.process = None
            self.report(0)

    def play(self, cue, interrupted=lambda: False):
        if self.process is not None:
            return False
        clip = CLIPS[cue.id]
        gain = volume()
        if not gain or interrupted():
            return False
        try:
            self.process = subprocess.Popen(boombox.play_args(BANK / clip["file"], gain),
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL)
        except OSError:
            return False
        self.start = self.clock()
        self.gain = gain
        self.check = self.start + .2
        self.levels = clip["loudness"]
        return True

    def update(self):
        if self.process is None:
            return
        now = self.clock()
        frame = int((now - self.start) * 25)
        if self.process.poll() is not None or frame >= len(self.levels) + 5:
            self.stop()
            return
        if now >= self.check:
            self.check = now + .2
            if volume() != self.gain:
                self.stop()
                return
        self.report(self.levels[frame] if frame < len(self.levels) else 0)


def job_line(player, state, interrupted=lambda: False):
    # Only the worker's final receipt supplies these facts. Canceled work has no success cue.
    clip = {"done": "done-01", "failed": "stuck-14"}.get(state)
    if clip:
        return player.play(Cue(clip, time.monotonic(), "job receipt"), interrupted)
    return False


def main():
    chooser = Chooser()
    player = Player(lambda level: print(level, flush=True))
    facts = set()
    pending = b""
    refreshed = 0

    def start(cue):
        # A cancellation can arrive during the desktop policy query.
        if player.play(cue, lambda: bool(select.select([0], [], [], 0)[0])):
            return True
        chooser.cancel()
        return False

    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "--job":
            job_line(player, sys.argv[2])
            while player.process is not None:
                time.sleep(.025)
                player.update()
            return
        while True:
            # Drain input before making a decision. No timer between turns.
            timeout = .025 if chooser.active or player.process else None
            if select.select([0], [], [], timeout)[0]:
                block = os.read(0, 16384)
                if not block:
                    break
                *messages, pending = (pending + block).split(b"\n")
                for message in messages:
                    event = json.loads(message)
                    if "job" in event:
                        if not chooser.active and player.process is None and time.monotonic() >= chooser.quiet:
                            job_line(player, event["job"], lambda: bool(select.select([0], [], [], 0)[0]))
                    elif "begin" in event:
                        player.stop()
                        chooser.begin(event["begin"])
                        facts = {"turn-over"}
                    elif ("facts" in event and "turn-over" in event["facts"]
                          and "answer" not in event["facts"]
                          and not any(f.startswith("done:") for f in event["facts"])):
                        facts = set(event["facts"])
                        refreshed = time.monotonic()
                    else:  # answer, speaking, typing, fold or close
                        chooser.cancel()
                        player.stop()
                continue
            player.update()
            if chooser.active and player.process is None:
                # An abandoned progress feed is no evidence of ongoing work.
                if time.monotonic() - refreshed > 5:
                    facts.discard("thinking")
                chooser.tick(facts, start)
    finally:
        player.stop()


if __name__ == "__main__":
    main()
