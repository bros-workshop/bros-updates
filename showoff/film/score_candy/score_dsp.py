"""The score's building blocks: numpy-only oscillators, drums, filters, buses and measurements (see score.py).

Every random source is keyed (`rng(...)`), so a sound depends only on its own arguments: render order never changes a
sample and two renders are byte-identical. Generators that are called with the same arguments many times (drums) are
cached and return read-only arrays; callers multiply them into new arrays and never write into them.
"""
import functools
import zlib

import numpy as np

SR = 48000
BPM = 120.0
BEAT = 60.0 / BPM
BAR = 4 * BEAT
S16 = BEAT / 4


def n_of(sec: float) -> int:
    return int(round(sec * SR))


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def rng(*key) -> np.random.Generator:
    return np.random.default_rng(zlib.crc32(repr(key).encode()))


def frozen(fn):
    """Cache a generator and hand out read-only arrays."""
    @functools.lru_cache(maxsize=None)
    def inner(*a, **kw):
        x = fn(*a, **kw)
        x.setflags(write=False)
        return x
    return functools.wraps(fn)(lambda *a, **kw: inner(*a, **kw))


# ------------------------------------------------------------------------------------------------ filters
def filt(x: np.ndarray, lo: float = 0.0, hi: float = 0.0, order: int = 2) -> np.ndarray:
    """Zero-phase Butterworth-shaped low pass (hi) and/or high pass (lo), in the frequency domain; any channel count."""
    n = len(x)
    if n < 2:
        return np.array(x, dtype=float)
    X = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(n, 1 / SR)
    H = np.ones_like(f)
    if hi:
        H *= 1 / np.sqrt(1 + (f / hi) ** (2 * order))
    if lo:
        H *= 1 / np.sqrt(1 + (lo / np.maximum(f, 1e-6)) ** (2 * order))
    if x.ndim == 2:
        H = H[:, None]
    return np.fft.irfft(X * H, n, axis=0)


def formant(x: np.ndarray, peaks=((700, 1.0), (1220, 0.5), (2600, 0.25)), q: float = 0.12) -> np.ndarray:
    """Vowel color: a sum of band passes around formant centers."""
    n = len(x)
    X = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(n, 1 / SR)
    H = sum(g / (1 + ((f - c) / (c * q)) ** 2) for c, g in peaks)
    if x.ndim == 2:
        H = H[:, None]
    return np.fft.irfft(X * H, n, axis=0)


def sweep(x: np.ndarray, f0: float, f1: float, width: float = 1.6, block: int = 2048) -> np.ndarray:
    """A moving band pass (geometric glide f0 -> f1 across x), overlap-added in Hann blocks."""
    n = len(x)
    out = np.zeros(n)
    win = np.hanning(block)
    for i in range(0, max(n - block, 1), block // 2):
        seg = x[i:i + block]
        if len(seg) < block:
            break
        p = (i + block / 2) / n
        fc = f0 * (f1 / f0) ** p
        out[i:i + block] += filt(seg * win, lo=fc / width, hi=fc * width)
    return out


# ------------------------------------------------------------------------------------------------ envelopes
def adsr(n: int, a: float, d: float, s: float, r: float) -> np.ndarray:
    """Envelope of n held samples plus the release; attack, decay and release in seconds."""
    na, nd, nr = max(n_of(a), 1), n_of(d), n_of(r)
    held = np.concatenate([np.linspace(0, 1, na, endpoint=False), np.linspace(1, s, nd, endpoint=False),
                           np.full(max(n - na - nd, 0), float(s))])[:max(n, 1)]
    return np.concatenate([held, held[-1] * np.linspace(1, 0, nr) ** 2])


def perc(n: int, decay: float, a: float = 0.002) -> np.ndarray:
    t = np.arange(n) / SR
    return np.exp(-t / decay) * np.minimum(t / a, 1) if a else np.exp(-t / decay)


def declick(x: np.ndarray, ms: float = 3.0) -> np.ndarray:
    """Short fades at both ends, so a note never starts or stops on a step."""
    k = min(n_of(ms / 1000), len(x) // 2)
    if k < 2:
        return x
    x = np.array(x)
    r = np.linspace(0, 1, k)
    if x.ndim == 2:
        r = r[:, None]
    x[:k] *= r
    x[-k:] *= r[::-1]
    return x


# ------------------------------------------------------------------------------------------------ oscillators
def phase_of(f, n: int, phase0: float = 0.0) -> np.ndarray:
    """Phase in cycles: f is a frequency or a per-sample frequency array."""
    if np.ndim(f) == 0:
        return phase0 + f * np.arange(n) / SR
    return phase0 + np.cumsum(f[:n]) / SR


def _blep(t: np.ndarray, dt) -> np.ndarray:
    dt = np.broadcast_to(dt, t.shape)
    out = np.zeros_like(t)
    a = t < dt
    u = t[a] / dt[a]
    out[a] = 2 * u - u * u - 1
    b = t > 1 - dt
    u = (t[b] - 1) / dt[b]
    out[b] = u * u + 2 * u + 1
    return out


def saw(f, n: int, phase: float = 0.0) -> np.ndarray:
    """Band-limited saw (PolyBLEP)."""
    p = phase_of(f, n, phase) % 1.0
    dt = np.asarray(f, dtype=float) / SR if np.ndim(f) == 0 else np.asarray(f[:n]) / SR
    return 2 * p - 1 - _blep(p, dt)


def pulse(f, n: int, duty: float = 0.5, phase: float = 0.0) -> np.ndarray:
    """Band-limited pulse: the difference of two saws."""
    return (saw(f, n, phase) - saw(f, n, phase + duty)) * 0.5


def sine(f, n: int, phase: float = 0.0) -> np.ndarray:
    return np.sin(2 * np.pi * phase_of(f, n, phase))


def tri4(f, n: int) -> np.ndarray:
    """The 4-bit stepped triangle of an old game console."""
    p = phase_of(f, n) % 1.0
    x = 1 - 4 * np.abs(p - 0.5)
    return np.round(x * 7.5) / 7.5


def vibrato(f: float, n: int, depth: float = 0.004, rate: float = 5.5, delay: float = 0.18) -> np.ndarray:
    t = np.arange(n) / SR
    return f * (1 + depth * np.sin(2 * np.pi * rate * t) * np.clip((t - delay) / 0.2, 0, 1))


def supersaw(f: float, n: int, voices: int = 7, spread: float = 0.012, key=()) -> np.ndarray:
    """Stereo: detuned band-limited saws panned across the field."""
    r = rng("supersaw", f, voices, spread, *key)
    out = np.zeros((n, 2))
    for i in range(voices):
        k = (i / (voices - 1)) * 2 - 1
        s = saw(f * (1 + spread * k), n, r.random())
        pan = 0.5 + 0.45 * k
        out[:, 0] += s * np.cos(pan * np.pi / 2)
        out[:, 1] += s * np.sin(pan * np.pi / 2)
    return out / voices ** 0.5


def stereo(x: np.ndarray, pan: float = 0.5) -> np.ndarray:
    return np.stack([x * np.cos(pan * np.pi / 2), x * np.sin(pan * np.pi / 2)], axis=1) * 2 ** 0.5


def crush(x: np.ndarray, bits: float = 6, hold: int = 1) -> np.ndarray:
    """Bit depth and sample-rate reduction."""
    if hold > 1:
        idx = (np.arange(len(x)) // hold) * hold
        x = x[idx]
    q = 2 ** (bits - 1)
    return np.round(x * q) / q


def noise_sh(n: int, rate: float, key=()) -> np.ndarray:
    """Sample-and-hold noise: the console's pitched noise channel."""
    hold = max(int(SR / rate), 1)
    r = rng("sh", n, rate, *key)
    v = r.choice([-1.0, 1.0], size=n // hold + 2)
    return v[np.arange(n) // hold]


# ------------------------------------------------------------------------------------------------ drums (cached)
@frozen
def kick(punch: float = 1.0, long: float = 0.32, low: float = 46.0) -> np.ndarray:
    n = n_of(long + 0.1)
    t = np.arange(n) / SR
    f = low + 130 * np.exp(-t / 0.028) * punch
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / (long * 0.42))
    click = filt(rng("kick", punch, long).standard_normal(n), lo=2500) * np.exp(-t / 0.004) * 0.35
    return declick(np.tanh((body + click) * 1.6), 1)


@frozen
def snare(tone: float = 190.0, long: float = 0.2, bright: float = 9000.0) -> np.ndarray:
    n = n_of(long + 0.15)
    t = np.arange(n) / SR
    noise = filt(rng("snare", tone, long).standard_normal(n), lo=1400, hi=bright) * np.exp(-t / (long * 0.45))
    body = np.sin(2 * np.pi * (tone + 60 * np.exp(-t / 0.02)) * t) * np.exp(-t / 0.07)
    return declick(np.tanh(noise * 0.9 + body * 0.7), 1)


@frozen
def clap(seed: int = 0) -> np.ndarray:
    n = n_of(0.3)
    t = np.arange(n) / SR
    e = sum(np.exp(-np.maximum(t - d, 0) / 0.012) * (t >= d) for d in (0.0, 0.011, 0.023)) + np.exp(-t / 0.09) * 0.5
    return declick(filt(rng("clap", seed).standard_normal(n), lo=900, hi=7000) * e * 0.5, 1)


METAL = (205.3, 304.4, 369.6, 522.7, 540.0, 800.0)


@frozen
def hat(long: float = 0.04, metal: float = 0.5) -> np.ndarray:
    """Noise plus the six detuned squares of the classic analog cymbal, high passed."""
    n = n_of(long * 5 + 0.01)
    t = np.arange(n) / SR
    m = sum(pulse(f, n) for f in METAL) / 6
    x = filt(rng("hat", long).standard_normal(n) * (1 - metal) + m * metal * 2.5, lo=7000)
    return declick(x * np.exp(-t / long), 0.5)


@frozen
def crash(long: float = 1.4) -> np.ndarray:
    n = n_of(long * 2.5)
    t = np.arange(n) / SR
    m = sum(pulse(f * 1.7, n) for f in METAL) / 6
    x = filt(rng("crash", long).standard_normal(n) * 0.7 + m * 0.8, lo=3500) * np.exp(-t / (long * 0.45))
    return declick(x, 0.5)


@frozen
def tom(f: float = 110.0, long: float = 0.3) -> np.ndarray:
    n = n_of(long * 1.5)
    t = np.arange(n) / SR
    body = np.sin(2 * np.pi * np.cumsum(f * (1 + 0.6 * np.exp(-t / 0.03))) / SR) * np.exp(-t / (long * 0.4))
    x = body + filt(rng("tom", f).standard_normal(n), lo=600, hi=5000) * np.exp(-t / 0.02) * 0.3
    return declick(np.tanh(x * 1.3), 1)


@frozen
def gated_snare(tone: float = 200.0, gate: float = 0.24) -> np.ndarray:
    """The big eighties snare: a hit plus a dense, flat reverb burst chopped off by a gate. Stereo."""
    n = n_of(gate + 0.02)
    t = np.arange(n) / SR
    hit = snare(tone, 0.12)[:n]
    hit = np.pad(hit, (0, n - len(hit)))
    r = rng("gate", tone, gate)
    env = np.minimum(t / 0.004, 1) * (0.9 - 0.35 * t / gate) * np.clip((gate - t) / 0.008, 0, 1)
    tails = [filt(r.standard_normal(n), lo=300, hi=7000) * env for _ in range(2)]
    return np.stack([hit + tails[0] * 0.75, hit + tails[1] * 0.75], axis=1)


@frozen
def cowbell() -> np.ndarray:
    n = n_of(0.35)
    t = np.arange(n) / SR
    x = pulse(540.0, n) + pulse(800.0, n)
    return declick(filt(x, lo=400, hi=3000) * (np.exp(-t / 0.03) * 0.7 + np.exp(-t / 0.15) * 0.3) * 0.6, 1)


@frozen
def rim() -> np.ndarray:
    n = n_of(0.08)
    t = np.arange(n) / SR
    x = np.sin(2 * np.pi * 1700 * t) * 0.6 + filt(rng("rim").standard_normal(n), lo=1500, hi=6000) * 0.5
    return declick(x * np.exp(-t / 0.012), 0.3)


@frozen
def shaker(acc: float = 1.0) -> np.ndarray:
    n = n_of(0.09)
    t = np.arange(n) / SR
    e = np.minimum(t / 0.012, 1) * np.exp(-t / 0.025)
    return declick(filt(rng("shaker", acc).standard_normal(n), lo=4000, hi=12000) * e * acc, 0.5)


@frozen
def tick(f: float = 3000.0) -> np.ndarray:
    """A boot tick: a tiny click with a pitch."""
    n = n_of(0.03)
    t = np.arange(n) / SR
    x = np.sin(2 * np.pi * f * t) * np.exp(-t / 0.004) + filt(rng("tick", f).standard_normal(n), lo=2000) * np.exp(-t / 0.002)
    return declick(x, 0.2)


@frozen
def chip_kick() -> np.ndarray:
    n = n_of(0.14)
    t = np.arange(n) / SR
    f = 55 + 300 * np.exp(-t / 0.018)
    return declick(tri4(f, n) * np.exp(-t / 0.06) * 1.2, 1)


@frozen
def chip_noise(long: float = 0.08, rate: float = 12000.0) -> np.ndarray:
    n = n_of(long * 3)
    t = np.arange(n) / SR
    return declick(noise_sh(n, rate, ("cn", long)) * np.exp(-t / long) * 0.6, 0.5)


@frozen
def impact(size: float = 1.0) -> np.ndarray:
    n = n_of(1.6 * size)
    t = np.arange(n) / SR
    sub = np.sin(2 * np.pi * np.cumsum(38 + 60 * np.exp(-t / 0.09)) / SR) * np.exp(-t / (0.35 * size))
    cr = filt(rng("impact", size).standard_normal(n), lo=2500) * np.exp(-t / (0.3 * size)) * 0.5
    return declick(np.tanh(sub * 1.4) + cr, 1)


def riser(sec: float, key=()) -> np.ndarray:
    """Noise that opens upward into a bar line, with a rising tone under it."""
    n = n_of(sec)
    noise = rng("riser", sec, *key).standard_normal(n)
    out = sweep(noise, 300, 12000)
    tone = saw(np.geomspace(110, 880, n), n) * 0.15
    out = out + filt(tone, hi=3000)
    return out * np.linspace(0, 1, n) ** 2.2


def reverse_swell(sec: float, key=()) -> np.ndarray:
    """A reversed cymbal into a hit."""
    return np.ascontiguousarray(crash(sec / 1.2)[:n_of(sec)][::-1]) * np.linspace(0.2, 1, n_of(sec)) ** 2


# ------------------------------------------------------------------------------------------------ time and space
def reverb(x: np.ndarray, sec: float = 1.6, tone: float = 5000.0, key=(), predelay: float = 0.012) -> np.ndarray:
    """Wet signal only (dry is the caller's), the length of x plus the tail."""
    n = n_of(sec)
    t = np.arange(n) / SR
    out = np.zeros((len(x) + n - 1, 2))
    size = 1 << int(np.ceil(np.log2(len(x) + n)))
    r = rng("reverb", sec, tone, *key)
    for ch in range(2):
        ir = filt(r.standard_normal(n), lo=250, hi=tone) * np.exp(-t / (sec / 5))
        ir[:n_of(predelay)] = 0
        ir /= np.sqrt(np.sum(ir ** 2))
        out[:, ch] = np.fft.irfft(np.fft.rfft(x[:, ch], size) * np.fft.rfft(ir, size), size)[:len(x) + n - 1]
    return out


def echo(x: np.ndarray, delay: float = 0.75 * BEAT, fb: float = 0.45, taps: int = 6, tone: float = 4000) -> np.ndarray:
    """Ping-pong echo, wet only, same length as x."""
    out = np.zeros_like(x)
    d = n_of(delay)
    src = filt(x, hi=tone)
    for k in range(1, taps + 1):
        if k * d >= len(x):
            break
        g = fb ** k
        ch = (k % 2)
        out[k * d:, ch] += src[:len(x) - k * d].mean(axis=1) * g
    return out


def varispeed(x: np.ndarray, speed: np.ndarray, start: float = 0.0) -> np.ndarray:
    """Read x at a time-varying speed (1 = normal): tape stops, pitch dips. Output has len(speed) samples."""
    pos = start + np.concatenate([[0.0], np.cumsum(speed[:-1])])
    pos = np.clip(pos, 0, len(x) - 1)
    idx = np.arange(len(x))
    if x.ndim == 1:
        return np.interp(pos, idx, x)
    return np.stack([np.interp(pos, idx, x[:, c]) for c in range(x.shape[1])], axis=1)


# ------------------------------------------------------------------------------------------------ the bus
class Mix:
    """A section's buses: dry, a reverb send, an echo send and a pump bus ducked by the kicks."""

    def __init__(self, sec: float):
        n = n_of(sec)
        self.dry = np.zeros((n, 2))
        self.send = np.zeros((n, 2))
        self.echo = np.zeros((n, 2))
        self.pump = np.zeros((n, 2))
        self.kicks: list[float] = []

    def add(self, t: float, x: np.ndarray, gain: float = 1.0, pan: float = 0.5, send: float = 0.0,
            echo: float = 0.0, pump: bool = False) -> None:
        if x.ndim == 1:
            x = stereo(x, pan)
        i = n_of(t)
        if i < 0:
            x, i = x[-i:], 0
        if i >= len(self.dry) or not len(x):
            return
        x = x[:len(self.dry) - i] * gain
        (self.pump if pump else self.dry)[i:i + len(x)] += x
        if send:
            self.send[i:i + len(x)] += x * send
        if echo:
            self.echo[i:i + len(x)] += x * echo

    def kick(self, t: float, x: np.ndarray, gain: float = 1.0) -> None:
        self.kicks.append(t)
        self.add(t, x, gain)

    def finish(self, verb: float = 1.6, tone: float = 5000.0, wet: float = 0.25, depth: float = 0.7,
               rel: float = 0.16, key=(), echo_delay: float = 0.75 * BEAT, echo_fb: float = 0.45) -> np.ndarray:
        g = np.ones(len(self.dry))
        w = n_of(rel * 6)
        curve = 1 - depth * np.exp(-np.arange(w) / SR / rel)
        curve[:n_of(0.004)] = np.linspace(1, curve[n_of(0.004)], n_of(0.004))   # a 4 ms dip, not a step
        for h in self.kicks:
            i = n_of(h)
            if 0 <= i < len(g):
                seg = curve[:len(g) - i]
                g[i:i + len(seg)] = np.minimum(g[i:i + len(seg)], seg)
        out = self.dry + self.pump * g[:, None]
        if np.any(self.echo):
            e = echo(self.echo, echo_delay, echo_fb)
            out = out + e
            self.send += e * 0.5
        if np.any(self.send):
            wv = reverb(self.send, verb, tone, key)[:len(out)]
            out = out + wv * wet
        return out


# ------------------------------------------------------------------------------------------------ measurement
def k_weight(x: np.ndarray) -> np.ndarray:
    """An FFT stand-in for the BS.1770 K-weighting: a high pass near 60 Hz and +4 dB above about 1.5 kHz."""
    n = len(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    hp = 1 / np.sqrt(1 + (60 / np.maximum(f, 1e-6)) ** 4)
    sh = 1 + (10 ** (4 / 20) - 1) * (f / 1500) ** 2 / (1 + (f / 1500) ** 2)
    return np.fft.irfft(np.fft.rfft(x, axis=0) * (hp * sh)[:, None], n, axis=0)


def short_term(x: np.ndarray, win: float = 3.0, hop: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
    """Short-term loudness (LUFS-like, dB of K-weighted mean square summed over channels), window centers."""
    kw = k_weight(x)
    p = (kw ** 2).sum(axis=1)
    c = np.concatenate([[0.0], np.cumsum(p)])
    w, h = n_of(win), n_of(hop)
    starts = np.arange(0, max(len(p) - w, 0) + 1, h)
    ms = (c[starts + w] - c[starts]) / w
    return -0.691 + 10 * np.log10(ms + 1e-12), (starts + w / 2) / SR


def loudness(x: np.ndarray) -> float:
    """Integrated loudness of a passage (power mean of 400 ms blocks above -70)."""
    kw = k_weight(x)
    p = (kw ** 2).sum(axis=1)
    w = n_of(0.4)
    nb = len(p) // w
    if nb == 0:
        return -70.0
    blocks = p[:nb * w].reshape(nb, w).mean(axis=1)
    db = -0.691 + 10 * np.log10(blocks + 1e-12)
    keep = blocks[db > -70]
    return float(-0.691 + 10 * np.log10(keep.mean() + 1e-12)) if len(keep) else -70.0


def true_peak(x: np.ndarray, over: int = 4) -> float:
    """Peak of the 4x oversampled signal (FFT interpolation in overlapping 1 s blocks), in linear units."""
    blk, pad = SR, 1024
    peak = 0.0
    for i in range(0, len(x), blk):
        seg = x[max(i - pad, 0):i + blk + pad]
        n = len(seg)
        X = np.fft.rfft(seg, axis=0)
        Y = np.zeros((n * over // 2 + 1, x.shape[1]), dtype=complex)
        Y[:len(X)] = X
        y = np.fft.irfft(Y, n * over, axis=0) * over
        a = (i - max(i - pad, 0)) * over
        peak = max(peak, float(np.max(np.abs(y[a:a + blk * over]))))
    return peak
