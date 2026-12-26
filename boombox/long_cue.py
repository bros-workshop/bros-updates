"""A cue that rings on under other cues and can be let go at any moment."""

import fcntl
import os
import wave
from array import array

from desktop import Gio, GLib
from gi.repository import GLibUnix
from settings import play_args

FADE = .12  # seconds from being let go to silence
PIPE_BYTES = 4096  # as little as a pipe holds, so letting go is heard at once


class LongCue:
    def __init__(self, path, volume, done):
        with wave.open(str(path), "rb") as clip:
            self.rate, self.channels = clip.getframerate(), clip.getnchannels()
            self.samples = array("h", clip.readframes(clip.getnframes()))
        self.done = done
        self.at = 0
        self.gain = 1.0
        self.fading = False
        read_fd, self.fd = os.pipe()
        launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.NONE)
        launcher.take_stdin_fd(read_fd)
        args = play_args("-", volume)
        args[-1:-1] = ["--raw", f"--rate={self.rate}", f"--channels={self.channels}", "--format=s16"]
        try:
            os.set_blocking(self.fd, False)
            fcntl.fcntl(self.fd, fcntl.F_SETPIPE_SZ, PIPE_BYTES)
            self.player = launcher.spawnv(args)
        except (OSError, GLib.Error):
            os.close(self.fd)
            raise
        self.writer = GLibUnix.fd_add_full(GLib.PRIORITY_DEFAULT, self.fd,
                                           GLib.IOCondition.OUT | GLib.IOCondition.ERR, self.fill)
        # A player that lingers is stopped.
        self.limit = GLib.timeout_add(round(1000 * len(self.samples) / self.channels / self.rate) + 1500, self.late)
        self.player.wait_async(None, self.ended)

    def let_go(self):
        self.fading = True

    def fill(self, _fd, _condition):
        # 20 ms at a time, which a pipe takes whole or not at all.
        block = self.samples[self.at:self.at + self.rate // 50 * self.channels]
        gain = self.gain
        if self.fading:
            step = 1 / (FADE * self.rate)
            for i in range(len(block)):
                block[i] = round(block[i] * max(0, gain - step * (i // self.channels)))
            gain -= step * len(block) / self.channels
        try:
            if block:
                os.write(self.fd, block.tobytes())
        except BlockingIOError:
            return GLib.SOURCE_CONTINUE
        except OSError:
            block = None  # The player is gone.
        self.gain = gain
        self.at += len(block or ())
        if block and gain > 0:
            return GLib.SOURCE_CONTINUE
        # The player plays what it has and leaves by itself.
        self.writer = None
        os.close(self.fd)
        return GLib.SOURCE_REMOVE

    def late(self):
        self.limit = None
        self.player.force_exit()
        return GLib.SOURCE_REMOVE

    def ended(self, player, result):
        player.wait_finish(result)
        self.close()
        self.done(self)

    def close(self):
        if self.limit is not None:
            GLib.source_remove(self.limit)
            self.limit = None
        if self.writer is not None:
            GLib.source_remove(self.writer)
            self.writer = None
            os.close(self.fd)

    def stop(self):
        self.close()
        self.player.force_exit()
