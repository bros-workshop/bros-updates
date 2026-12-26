"""One hold, mono 16 kHz signed PCM in memory. EOF seals the request."""
from array import array
from collections import deque
import json
import math
from pathlib import Path
import sys
from threading import Condition, Thread


BASE = Path.home() / ".local/share/parakeet"
FULL = BASE / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
SMALL = BASE / "parakeet-tdt-ctc-110m-int8"      # Speak Easy's. Big Bro asks for the full one: speakeasy/README.md has the numbers.


def full(base=FULL):
    return all((base / name).is_file() for name in ("tokens.txt", "encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx"))


def recognize(threads=2):
    import numpy as np
    import sherpa_onnx
    if best := full():
        model = sherpa_onnx.OfflineRecognizer.from_transducer(
            tokens=str(FULL / "tokens.txt"), num_threads=threads, model_type="nemo_transducer",
            **{part: str(FULL / (part + ".int8.onnx")) for part in ("encoder", "decoder", "joiner")})
    else:
        model = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
            model=str(SMALL / "small-model.int8.onnx"), tokens=str(SMALL / "small-tokens.txt"), num_threads=threads)
    # The small one stutters on a first word that starts at once ("Canancel"). Half a second of silence around it cures that.
    still = np.zeros(0 if best else 8000, np.float32)

    def decode(data):
        samples = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768
        if samples.size < 3200 or np.max(np.abs(samples)) < .001:
            return ""
        samples = np.concatenate((still, samples, still))
        stream = model.create_stream()
        stream.accept_waveform(16000, samples)
        model.decode_stream(stream)
        return stream.result.text.strip()
    return decode


def prepare_idle():
    """Put the model in the disk cache while the PC is idle on power. Then the first hold doesn't wait for the disk.
    The cache is spare memory: any program that needs it takes it back."""
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "lingo/lib")]
    from thinking import enough_memory, idle_on_power
    if not (idle_on_power() and enough_memory()):
        return
    room = memoryview(bytearray(1 << 20))
    for path in sorted((FULL if full() else SMALL).glob("*.onnx")):
        with path.open("rb", buffering=0) as model:
            while model.readinto(room):
                pass


class Endpoint:
    """40 ms frames. Learn the room without discarding the first syllable."""
    def __init__(self):
        self.floor = None
        self.levels = deque(maxlen=25)
        self.speech = self.quiet = 0
        self.started = False
        self.first = []

    @property
    def clipped(self):
        """Somebody was already talking when it opened, so the first words may be missing."""
        return len(self.first) == 3 and min(self.first) >= self.threshold()

    def feed(self, block):
        samples = array("h", block)
        level = math.sqrt(sum(x*x for x in samples) / len(samples))
        self.levels.append(level)
        if len(self.first) < 3:
            self.first.append(level)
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
                        emit(dict(endpoint=True, **({"clipped": True} if endpoint.clipped else {})))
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


if __name__ == "__main__" and sys.argv[1:] == ["--prepare"]:
    prepare_idle()
elif __name__ == "__main__":
    listen(sys.stdin.buffer, lambda event: print(json.dumps(event), flush=True),
           Endpoint() if sys.argv[1:] == ["--endpoint"] else None)
