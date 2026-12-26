"""The charger cue while Low HP lets go: the same sound, ringing on until the green light has left."""

from hashlib import sha256

import numpy as np

from tools.desktop_synth import SCORES
from tools.voices import RATE

# The light in qoopa/src/shell/low_battery/low_battery_rules.h: the green starts to leave at 1.55 s and is gone at 2.8 s.
LEAVES, GONE = 1.55, 2.8


def ease(x):
    x = np.clip(x, 0, 1)
    return x**3 * (x * (6*x - 15) + 10)


def ring_on(pack, pcm, true_peak):
    """The cue as it is, with its own notes sounding on under its last part and after it."""
    head = pcm.reshape(len(pcm), -1).T / 32768
    size = round(GONE * RATE)
    t = np.arange(size) / RATE
    bins = 2 * size
    source = np.fft.rfft(head, bins)
    after = slice(head.shape[1], head.shape[1] + RATE // 10)

    def answer(response):
        return np.fft.irfft(source * np.fft.rfft(response, bins), bins)[:, :size]

    def level(sound):
        return np.sqrt(np.mean(sound[:, after] ** 2)) + 1e-12

    rng = np.random.default_rng(int.from_bytes(sha256(f"BrOS/{pack}/long-tail".encode()).digest()[:8], "big"))
    # The room: soft from its first moment, and its highs leave first.
    hz = np.fft.rfftfreq(bins, 1 / RATE)
    room = np.zeros((len(head), size))
    for center, stay in ((420, .72), (1500, .40)):
        band = np.fft.rfft(rng.standard_normal((len(head), size)), bins) * (hz / center) / (1 + (hz / center) ** 2) ** 1.5
        room += np.fft.irfft(band, bins)[:, :size] * np.exp(-t / stay)
    wash = answer(room * (1 - np.exp(-t / .035)))
    tail = wash / level(wash)
    if pack in SCORES:
        # Strings tuned to the cue's notes, set going by the cue itself. Two near neighbors warm each one.
        ring = np.zeros_like(wash)
        for pitch, gain in {notes[-1]: gain for *_, notes, gain in SCORES[pack]["charger-in"]}.items():
            stay = np.clip(.95 * (330 / pitch) ** .3, .7, 1.1)
            for tone, share in ((pitch, 1), (pitch + .17, .34), (pitch - .21, .29), (2 * pitch, .30 if pitch < 160 else .10)):
                string = answer(np.sin(2 * np.pi * tone * t) * np.exp(-t / stay))
                ring += gain * share * string / level(string)
        tail = ring / level(ring) + .30 * tail
    # It only ever gets quieter, at the same pace in every set.
    block = RATE // 50
    power = np.pad(np.mean(tail ** 2, axis=0).reshape(-1, block).mean(axis=1), 8, mode="edge")
    window = np.hanning(19)[1:-1]
    steady = np.interp(np.arange(size) / block - .5, np.arange(size // block),
                       np.sqrt(np.convolve(power, window / window.sum(), "valid")))
    steady[:head.shape[1]] = np.maximum(steady[:head.shape[1]], .3 * level(tail))
    tail *= np.exp(-t) / steady
    loudest = max(np.sqrt(np.mean(head[:, i:i + RATE // 20] ** 2)) for i in range(0, head.shape[1] - RATE // 20, RATE // 200))
    # In under the last of the cue, once its last accent is out.
    strike = np.abs(head).max(axis=0)
    start = max(.45 * head.shape[1], np.flatnonzero(strike > .5 * strike.max())[-1]) / RATE
    end = max(head.shape[1] / RATE, start + .12)
    tail *= loudest * 10 ** ((-13 if pack in SCORES else -16) / 20) / level(tail)
    tail *= ease((t - start) / (end - start)) * (1 - ease((t - LEAVES) / (GONE - LEAVES)))
    whole = np.pad(head, ((0, 0), (0, size - head.shape[1]))) + tail
    assert true_peak(whole.T) < 10 ** (-6 / 20), pack
    return np.rint(whole.T * 32768).astype("<i2").reshape((size,) + pcm.shape[1:])
