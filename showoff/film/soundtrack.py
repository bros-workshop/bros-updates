"""One stream for music, decays and optional voice. Picture follows audible sample position."""
from __future__ import annotations

import array
import ctypes as c
import json
import subprocess
import threading
import time

RATE = 48000
FRAMES = 2 * RATE
BLOCK = 480                  # 10 ms of stereo 16-bit samples
SILENCE = bytes(BLOCK * 4)


def decode(path):
    return subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-ac", "2", "-ar", str(RATE),
                           "-f", "s16le", "-"], check=True, stdout=subprocess.PIPE, timeout=20).stdout


def overlay(body, tail, gain=1., at=0):
    """Mix an overlapping decay or take once, before handing any samples to the stream."""
    out = array.array("h", body)
    for i, v in enumerate(memoryview(tail).cast("h")[:len(out)-at], at):
        out[i] = min(32767, max(-32768, out[i] + round(v * gain)))
    return out.tobytes()


class Score:
    def __init__(self, root, bars, takes, sound, log):
        self.spec, self.bodies, self.decays, self.joins = {}, {}, {}, {}
        self.log, self.enabled, self.bars = log, sound, bars
        self.previous = None
        folder = root / "score"
        cues = json.loads((folder / "cues.json").read_text())
        if cues["sample_rate"] != RATE or cues["samples_per_bar"] != FRAMES:
            raise ValueError("score and transport have different clocks")
        keys = {self.key(b) for b in bars}
        keys |= {"H-" + b.music for b in bars if b.music not in ("coldopen", "roulette", "outro", "business")}
        segments = cues["segments"]
        voices = {}
        if sound:
            for key, path in takes.items():
                try:
                    voices[key] = decode(path)
                except (OSError, subprocess.SubprocessError):
                    pass
        for key in sorted(keys):
            entry = segments[key]
            self.spec[key] = json.loads((folder / entry["spectrum"]).read_text())
            if not self.enabled:
                continue
            try:
                pcm = decode(folder / entry["audio"])
                end = entry["body_samples"] * 4
                if len(pcm) != end + entry["tail_samples"] * 4:
                    raise ValueError("unexpected decoded length for " + key)
                for cue in cues["voice"]:
                    if cue["segment"] == key and (take := voices.get(cue["take"])):
                        at = (cue["bar"]-1)*FRAMES + round((cue["beat"]-1)*RATE/2)
                        pcm = overlay(pcm.ljust(at*4+len(take), b"\0"), take, cue["gain"], at*2)
                self.bodies[key] = pcm[:end]
                if len(pcm) > end:
                    self.decays[key] = pcm[end:]
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                log(f"sound unavailable: {exc}")
                self.enabled = False
        # Keep all Python mixing off the playback thread. Only the first bar
        # following a decay can differ, including a hold chosen at the gate.
        if self.enabled:
            for key, tail in self.decays.items():
                for dest in segments[key]["next"]:
                    if dest in keys:
                        self.joins[key, dest] = overlay(self.bodies[dest][:FRAMES*4], tail)

    @staticmethod
    def key(b):
        return "roulette-zalgo" if b.music == "roulette" and b.count == 7 else b.music

    def spectrum(self, b, seconds):
        spec = self.spec[self.key(b)]
        i = min(len(spec["frames"])-1, int((b.index*2 + seconds + spec["pre"]) * spec["fps"]))
        return spec["frames"][max(0,i)], spec["peaks"][max(0,i)]

    def render(self, b):
        key = self.key(b)
        start = b.index * FRAMES * 4
        body = self.joins.get((self.previous, key))
        self.previous = key if b.index == b.count-1 else None
        return body if body is not None else self.bodies[key][start:start + FRAMES*4]


class Clock:
    """pa_simple_get_latency includes server queue, transport and device. Never run a second player."""
    def __init__(self, score, stop):
        self.score, self.stop = score, stop
        self.ready, self.go = threading.Event(), threading.Event()
        self.epoch, self.latency = None, 0.
        self.thread = None

    def prepare(self):
        if self.score.enabled:
            self.thread = threading.Thread(target=self.play, daemon=True)
            self.thread.start()
            if not self.ready.wait(4):
                self.score.enabled = False

    def start(self):
        # The silent path also needs a short lead-in to publish the first bar.
        self.epoch = time.monotonic() + (self.latency if self.score.enabled else .1)
        self.go.set()

    def now(self):
        return time.monotonic() - self.epoch

    def play(self):
        handle = None
        try:
            lib = c.CDLL("libpulse-simple.so.0")
            lib.pa_simple_new.restype = c.c_void_p
            lib.pa_simple_get_latency.restype = c.c_uint64
            spec = (c.c_uint32 * 3)(3, RATE, 2)  # PA_SAMPLE_S16LE, rate, channels
            attr = (c.c_uint32 * 5)(-1, 12*BLOCK*4, -1, BLOCK*4, -1)
            handle = c.c_void_p(lib.pa_simple_new(None, b"BrOS", 1, None, b"Show Off",
                                                spec, None, attr, None))
            if not handle:
                raise OSError("no playback sink")
            frame, n, current = 0, -1, None
            while not self.stop.is_set() and self.score.enabled:
                active = self.go.is_set()
                chunk = SILENCE
                if active:
                    bar, offset = divmod(frame, FRAMES)
                    if bar >= len(self.score.bars):
                        lib.pa_simple_drain(handle, None)
                        break
                    if bar != n:
                        current = self.score.render(self.score.bars[bar])
                        n = bar
                    chunk = current[offset*4:(offset+BLOCK)*4]
                if lib.pa_simple_write(handle, chunk, len(chunk), None) < 0:
                    raise OSError("sink stopped")
                delay = lib.pa_simple_get_latency(handle, None)
                if delay >= 5_000_000:
                    raise OSError("invalid sink latency")
                self.latency = delay / 1e6
                if active:
                    frame += BLOCK
                    self.epoch = time.monotonic() + self.latency - frame / RATE
                    if frame % FRAMES == 0:
                        self.score.log(f"sound frame={frame} latency={delay}us")
                elif not self.ready.is_set() and self.latency >= .04:
                    self.ready.set()
        except (OSError, KeyError, ValueError) as exc:
            self.score.log(f"sound: {exc}, continuing on the monotonic clock")
        finally:
            self.score.enabled = False
            self.ready.set()
            if handle:
                lib.pa_simple_free(handle)
