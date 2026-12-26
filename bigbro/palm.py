"""An open palm stops Big Bro. High Five's helper has the camera on only while he talks, and only if that is switched on."""
from pathlib import Path
import subprocess
import sys

sys.path.append(str(Path(__file__).resolve().parents[1] / "highfive"))
import hands  # noqa: E402
from desktop import GLib  # noqa: E402

SHORT = 12  # words, about four seconds. He is done before a hand is up, so the camera stays off.


def command():
    helper = hands.live() and hands.read()["stop"] and hands.helper()
    return [str(helper), "stop"] if helper else None


class Palm:
    def __init__(self, shown):
        self.shown = shown
        self.child = None

    def watch(self, text):
        """He starts to talk."""
        if self.child or len(text.split()) <= SHORT or not (program := command()):
            return
        try:
            child = self.child = subprocess.Popen(program, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                  stderr=subprocess.DEVNULL, bufsize=0)
        except OSError:
            return
        GLib.io_add_watch(child.stdout.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, self.read, child)

    def read(self, _fd, _why, child):
        line = child.stdout.readline()
        if line:
            if line == b"stop\n" and child is self.child:
                self.shown()
            return True
        child.stdout.close()
        child.wait()
        if child is self.child:  # it ended by itself. He talks on, without a camera.
            self.child = None
            child.stdin.close()
        return False

    def rest(self):
        """He is done. Closing its input is what turns the camera off."""
        child, self.child = self.child, None
        if child:
            child.stdin.close()
