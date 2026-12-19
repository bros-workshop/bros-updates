"""A second, short-lived instance of Bruddy's layer surface, for one image at a margin position.

The surface binary (surface.c) shows any PNG up to 320 x 320 logical pixels, has an empty input region (so it is
click-through), and moves by margin lines on stdin. This class runs one more copy of it. The speech
bubble uses it, and the portal effect layer can use it the same way: draw frames with Cairo into the directory,
open a companion over the area they cover, and `show` them by name.

    companion = Companion(selector, directory)
    companion.open("DP-1", x, y, width, height, scale120, "overlay", first="blank")
    companion.show("frame_3")            # or companion.show("frame_3", x, y) to move it
    companion.close()                    # immediate: the process is killed, the surface goes with it

x and y are output-local margins (global logical position minus the output origin), the same as Bruddy's own.
Frame names use lowercase letters, digits and underscores, like the pose names the binary accepts.
"""
from contextlib import suppress
import os
from pathlib import Path
import re
import selectors
import subprocess

NAME = re.compile(r"^[a-z0-9_]{1,63}$")
LIMIT = 320


def executable():
    lib = Path(os.getenv("HYPRBRO_LIB", Path.home() / ".local/lib/hyprbro"))
    return os.getenv("HYPRBRO_BRUDDY_SURFACE", str(lib / "bruddy/surface"))


class Companion:
    def __init__(self, selector, directory):
        self.selector = selector
        self.directory = Path(directory)
        self.child = None
        self.shown = None
        self.hidden = False     # the binary reported lock or output sleep

    @property
    def stdout(self):
        return self.child.stdout if self.child else None

    @property
    def alive(self):
        return self.child is not None and self.child.poll() is None

    def put(self, surface, name):
        """Write a Cairo image surface as a frame the surface can show."""
        if not NAME.match(name):
            raise ValueError(f"bad frame name {name!r}")
        self.directory.mkdir(parents=True, exist_ok=True)
        surface.write_to_png(str(self.directory / f"{name}.png"))

    def open(self, output, x, y, width, height, scale120, plane="overlay", first="blank", idle_ms=60000):
        """Start the surface over (x, y, width, height). Nothing is visible until a frame is shown."""
        if self.child:
            self.close()
        if not (0 < width <= LIMIT and 0 < height <= LIMIT) or x < 0 or y < 0:
            raise ValueError("a companion surface is at most 320 x 320 and inside its output")
        argv = [executable(), output, str(self.directory), str(round(x)), str(round(y)), str(width), str(height),
                str(scale120), str(idle_ms)]
        if plane != "bottom":
            argv.append(plane)
        self.hidden = False
        self.child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        os.set_blocking(self.child.stdin.fileno(), False)    # a stalled child costs a frame, never the loop
        self.selector.register(self.child.stdout, selectors.EVENT_READ, "companion")
        self.show(first)

    def show(self, name, x=None, y=None):
        if not self.alive or not NAME.match(name):
            return
        line = name if x is None else f"{name} {round(x)} {round(y)}"
        if line == self.shown:
            return
        try:
            written = self.child.stdin.write((line + "\n").encode())
        except OSError:
            self.close()
            return
        if written:             # None means the pipe is full: drop this frame and try the next
            self.shown = line

    def event(self):
        """Read one status line from the binary. False when it has gone. 'hidden' means lock or output sleep."""
        if not self.child:
            return False
        try:
            line = self.child.stdout.readline().strip()
        except (OSError, ValueError):
            return False
        if not line:
            return False
        if line == b"hidden":
            self.hidden = True
        return True

    def close(self):
        child, self.child = self.child, None
        self.shown = None
        if child:
            with suppress(KeyError, ValueError):
                self.selector.unregister(child.stdout)
            with suppress(OSError):
                child.kill()
            with suppress(OSError):
                child.stdin.close()
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                with suppress(OSError):
                    child.kill()
                with suppress(OSError, subprocess.TimeoutExpired):
                    child.wait(timeout=.2)      # still not reaped: leave it, the next poll or exit collects it
            except OSError:
                pass
            with suppress(OSError):
                child.stdout.close()
        for png in self.directory.glob("*.png"):
            with suppress(OSError):
                png.unlink()
