"""One hold of the key, 16 kHz mono 16-bit sound in memory. A long talk is cut at its pauses, so the finished pieces
are words already and letting go only has to wait for the last one. No sound is ever written anywhere."""
from array import array
import math
import time

RATE = 32000            # bytes a second
FRAME = 1280            # 40 ms
PIECE, SHORTEST, LONGEST = 10 * RATE, 6 * RATE, 24 * RATE
PAUSE = 14              # frames, a bit over half a second


def level(block):
    samples = array("h", block)
    return math.sqrt(sum(x * x for x in samples) / len(samples)) if samples else 0


class Take:
    def __init__(self, decode, join):
        self.decode, self.join = decode, join
        self.audio = bytearray()
        self.levels = []
        self.pieces = []            # (words, cut at a real pause)
        self.start = 0              # where the open piece begins
        self.words, self.covered = "", 0
        self.pace = 0               # seconds of work for a second of sound, lately

    def add(self, data):
        self.audio += data
        while len(self.audio) >= (len(self.levels) + 1) * FRAME:
            at = len(self.levels) * FRAME
            self.levels.append(level(self.audio[at:at + FRAME]))

    def threshold(self):
        ranked = sorted(self.levels)
        room, loud = ranked[len(ranked) // 10], ranked[len(ranked) * 9 // 10]
        return max(18, min(room * 1.9, loud * .35))

    def cut(self):
        """Where the open piece can end, as (byte, real pause), or None to go on."""
        if len(self.audio) - self.start < PIECE:
            return None
        quiet, first = self.threshold(), self.start // FRAME
        runs, begin = [], None
        for i in range(first + SHORTEST // FRAME, len(self.levels)):
            if self.levels[i] < quiet:
                begin = i if begin is None else begin
            elif begin is not None:
                runs.append((i - begin, begin))
                begin = None
        real = [run for run in runs if run[0] >= PAUSE]
        if real:
            length, at = real[-1]
        elif len(self.audio) - self.start >= LONGEST:
            window = range(first + SHORTEST // FRAME, len(self.levels) - 25)
            length, at = max(runs, default=(1, min(window, key=self.levels.__getitem__)))
        else:
            return None
        return (at + length // 2) * FRAME, bool(real)

    def due(self):
        """Has enough been said for another look? A finished piece always comes first, because letting go never waits for
        it again. The words that only show meanwhile are for a PC with time to spare."""
        if self.cut():
            return True
        fresh, whole = (len(self.audio) - self.covered) / RATE, (len(self.audio) - self.start) / RATE
        return fresh >= max(.8, 2 * self.pace * whole) and self.pace * whole < .6

    def heard(self, end):
        """The words from the start of the open piece to `end`. Quiet since the last look changes nothing."""
        low, high = sorted((self.covered, end))
        if self.covered > self.start and all(x < self.threshold() for x in self.levels[low // FRAME:high // FRAME]):
            return self.words
        begun = time.monotonic()
        words = self.decode(bytes(self.audio[self.start:end]))
        self.pace = (time.monotonic() - begun) / max(1, (end - self.start) / RATE)
        return words

    def piece(self):
        """Close the open piece at a pause, if it is time."""
        found = self.cut()
        if found:
            end, sure = found
            self.pieces.append((self.heard(end), sure))
            self.start = self.covered = end
            self.words = ""
        return found

    def look(self):
        """One step: a finished piece, or the words so far. Returns everything heard."""
        if not self.piece():
            end = len(self.audio)
            self.words, self.covered = self.heard(end), end
        return self.text()

    def finish(self):
        """The key is up."""
        while self.piece():
            pass
        if self.levels:
            self.look()
        return self.text()

    def text(self):
        return self.join([*self.pieces, (self.words, True)])
