"""One hold, mono 16 kHz signed PCM in memory. EOF seals the request."""
from array import array
from collections import deque
import json
import math
from pathlib import Path
import sys
from threading import Condition, Thread


def recognize():
    import numpy as np
    import sherpa_onnx
    base = Path.home() / ".local/share/parakeet/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
    model = sherpa_onnx.OfflineRecognizer.from_transducer(
        tokens=str(base / "tokens.txt"), num_threads=2, model_type="nemo_transducer",
        **{part: str(base / (part + ".int8.onnx")) for part in ("encoder", "decoder", "joiner")})

    def decode(data):
        samples = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768
        if samples.size < 3200 or np.max(np.abs(samples)) < .001:
            return ""
        stream = model.create_stream()
        stream.accept_waveform(16000, samples)
        model.decode_stream(stream)
        return stream.result.text.strip()
    return decode


class Endpoint:
    """40 ms frames. Learn the room without discarding the first syllable."""
    def __init__(self):
        self.floor = None
        self.levels = deque(maxlen=25)
        self.speech = self.quiet = 0
        self.started = False

    def feed(self, block):
        samples = array("h", block)
        level = math.sqrt(sum(x*x for x in samples) / len(samples))
        self.levels.append(level)
        # A low percentile rejects clicks and voiced peaks. Wait for a
        # representative sample, then score the buffered onset too.
        if len(self.levels) < 8:
            return False
        room = sorted(self.levels)[len(self.levels) // 5]
        if self.floor is None:
            self.floor = room
            for previous in list(self.levels)[:-1]:
                self.count(previous)
        elif not self.started and room < self.floor * .6:
            # Speech can start on the very first frame. Revisit it once
            # the first gap reveals a much quieter background.
            self.floor = room
            self.speech = self.quiet = 0
            for previous in list(self.levels)[:-1]:
                self.count(previous)
        elif level < self.threshold():
            # Avoid learning a sustained word as background.
            self.floor += .06 * (min(room, level) - self.floor)
        self.count(level)
        return self.started and self.quiet >= 30

    def threshold(self):
        return max(18, self.floor * 1.9)

    def count(self, level):
        if level >= self.threshold():
            self.speech += 1
            self.quiet = 0
            if self.speech >= 5:
                self.started = True
        else:
            self.quiet += 1
            if self.quiet >= 5 and not self.started:
                self.speech = 0


def listen(source, emit, endpoint=None):
    changed = Condition()
    audio = bytearray()
    done = quiet = False

    def collect():
        nonlocal done, quiet
        while block := (source.read(1280) if endpoint else source.read1(8192)):
            with changed:
                audio.extend(block)
                if len(audio) > 32000 * 60:
                    audio.clear()
                    break
                changed.notify()
                if endpoint and len(block) == 1280:
                    if endpoint.feed(block):
                        emit(dict(endpoint=True))
                        break
                    if not endpoint.speech and len(audio) >= 8 * 32000:
                        quiet = True
                        emit(dict(quiet=True))
                        break
        with changed:
            done = True
            changed.notify()

    Thread(target=collect, daemon=True).start()
    decode = recognize()
    previous = 0
    while True:
        with changed:
            changed.wait_for(lambda: done or len(audio) >= previous + 32000)
            if quiet:
                return
            final = done
            data = bytes(audio)
        previous = len(data)
        text = decode(data)
        with changed:
            emit(dict(final=final, text=text))
        if final:
            return


if __name__ == "__main__":
    listen(sys.stdin.buffer, lambda event: print(json.dumps(event), flush=True),
           Endpoint() if sys.argv[1:] == ["--endpoint"] else None)
