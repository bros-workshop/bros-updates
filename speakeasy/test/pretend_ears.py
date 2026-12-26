"""The real ears with a recording in place of the microphone and, unless it is told `model`, a stand-in for the model."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ears  # noqa: E402

SOUND, MODEL = sys.argv[1], sys.argv[2:] == ["model"]
# A recording at the pace a person speaks, then a quiet room.
PLAY = "import sys, time; f = open(sys.argv[1], 'rb')\nwhile True: sys.stdout.buffer.write(f.read(1280) or bytes(1280)); sys.stdout.flush(); time.sleep(.04)"
FAKE = f"import sys; sys.path.insert(0, {str(ears.HERE)!r}); import json, listener; listener.serve(sys.stdin.buffer, lambda e: print(json.dumps(e), flush=True), lambda: lambda sound: 'Hello there. New line. How are you?')"


class Gate:
    def __init__(self, owner, callback, **_):
        self.owner, self.callback, self.objects = owner, callback, {}

    def start(self):
        ears.GLib.timeout_add(30, lambda: self.callback("recording") or False)

    def allowed(self):
        return True

    def stop(self, *_):
        pass
    close = cancel = stop


launch = ears.talk.launch
ears.talk.recorder = lambda output, source=None, name=None: launch([sys.executable, "-c", PLAY, SOUND], ears.talk.subprocess.DEVNULL, output)
if not MODEL:
    ears.talk.launch = lambda *a, **k: launch([sys.executable, "-B", "-c", FAKE])
    ears.kit.missing = lambda: []
ears.handsfree.microphone_off = lambda: False
ears.handsfree.Gate = Gate
loop = ears.GLib.MainLoop()
ears.WARM = 3
mine = ears.Ears(loop.quit)
mine.serve()
loop.run()
mine.close()
