"""The score's sound layer, part one: oscillators, drums, filters, drive, space, the bus, measurements (see score.py).

Needs numpy and scipy. scipy is used only to REGENERATE the score (the show plays the rendered WAV): real IIR
filters (`scipy.signal.sosfilt`), resonant filters whose cutoff moves (block-wise biquads that carry their state),
a feedback-delay-network reverb with a modulated tail, polyphase resampling (true tape slowing, oversampled drive).

Every random source is keyed (`rng(...)`), so a sound depends only on its own arguments: render order never changes a
sample and two renders are byte-identical. Generators that are called with the same arguments many times (drums) are
cached and return read-only arrays; callers multiply them into new arrays and never write into them.
"""
import functools
import sys
import zlib

import numpy as np

try:
    import scipy.signal as sig
except ImportError:                      # one line, not a traceback: the score needs its venv
    sys.exit("score: scipy is missing. Regenerate the score from a venv that has it "
             "(see showoff/README.md, 'Regenerating the score').")

SR = 48000
BPM = 120.0
BEAT = 60.0 / BPM
BAR = 4 * BEAT
S16 = BEAT / 4


def n_of(sec: float) -> int:
    return int(round(sec * SR))


A4 = 432.0          # concert pitch: the owner asked for A = 432 Hz (every note 31.8 cents under A = 440); score.py --a4
HUMAN = 1.0         # how much the players' hands move off the grid (0: dead straight, as a sequencer); score.py --straight


def hz(midi: float) -> float:
    if np.ndim(midi):
        return A4 * 2 ** ((np.asarray(midi, dtype=float) - 69) / 12)
    return A4 * 2 ** ((midi - 69) / 12)


HATS = ("hat", "shaker", "tick", "chip_noise", "rim")
LOW = ("kick", "chip_kick", "sub", "sub808", "impact")


def humanize(voice: str, t: float, vel: float, role: str, pitch, s16: float, depth: float) -> tuple[float, float]:
    """The players' hands: where a note really lands and how hard, a few milliseconds and a few percent off the
    written grid, never enough to hear as swing. Kicks and the sub sit almost on the grid (the floor everything
    pumps against); hats lean a little late on the off sixteenths (about 4 ms of a 125 ms sixteenth: a 52% feel, not
    a swing) and wander in level; the snare and claps lay back a hair; the bass sits just behind the beat; leads and
    hooks breathe either side; and the whole band drifts a millisecond or two ahead and behind over each two bars,
    as a drummer does. Builds, effects and edits stay on the grid. Deterministic: keyed on the note itself."""
    if not depth or role in ("build", "fx", ""):
        return t, vel
    r = rng("human", voice, round(t, 4), None if pitch is None else round(float(pitch), 2))
    pos = t / s16
    k = int(round(pos)) % 4
    on16 = abs(pos - round(pos)) < 0.02
    if voice in HATS and role == "drums":
        dt = (0.0042 if on16 and k in (1, 3) else 0.0012 if on16 and k == 2 else 0.0) + r.normal(0, 0.0022)
        g = 1 + r.normal(0, 0.08)
    elif voice in LOW:
        dt, g = r.normal(0, 0.0010), 1 + r.normal(0, 0.03)
    elif role == "drums":
        dt, g = 0.0018 + r.normal(0, 0.0018), 1 + r.normal(0, 0.06)
    elif role in ("bass", "riff", "sub"):
        dt, g = 0.0025 + r.normal(0, 0.0018), 1 + r.normal(0, 0.04)
    elif role in ("hook", "hook_double", "answer", "lead"):
        dt, g = r.normal(0, 0.0028), 1 + r.normal(0, 0.05)
    else:
        dt, g = r.normal(0, 0.0018), 1 + r.normal(0, 0.04)
    dt += 0.0015 * np.sin(2 * np.pi * t / (32 * s16) + 0.7)          # the band breathing over two bars
    dt = float(np.clip(dt, -0.008, 0.009)) * depth
    return max(t + dt, 0.0), float(vel * np.clip(1 + (g - 1) * depth, 0.75, 1.25))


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
@functools.lru_cache(maxsize=None)
def _butter(order: int, lo: float, hi: float):
    if lo and hi:
        return sig.butter(order, [lo, hi], btype="bandpass", fs=SR, output="sos")
    if hi:
        return sig.butter(order, hi, btype="lowpass", fs=SR, output="sos")
    return sig.butter(order, lo, btype="highpass", fs=SR, output="sos")


def filt(x: np.ndarray, lo: float = 0.0, hi: float = 0.0, order: int = 2, zero: bool = False) -> np.ndarray:
    """Butterworth low pass (hi) and/or high pass (lo), any channel count. Causal, like an analog filter (no
    wrap-around, no pre-ringing before a hit); `zero` runs it forward and back for zero phase (twice the slope)."""
    x = np.asarray(x, dtype=float)
    if len(x) < 16 or not (lo or hi):
        return np.array(x)
    hi = min(hi, SR * 0.45) if hi else 0.0
    sos = _butter(int(order), float(lo), float(hi))
    if zero and len(x) > 3 * 6 * len(sos):
        return sig.sosfiltfilt(sos, x, axis=0)
    return sig.sosfilt(sos, x, axis=0)


def _biquads(kind: str, fc: np.ndarray, q: np.ndarray) -> np.ndarray:
    """RBJ biquad sections (one row per cutoff), normalized: b0 b1 b2 1 a1 a2."""
    w0 = 2 * np.pi * fc / SR
    cw, sw = np.cos(w0), np.sin(w0)
    al = sw / (2 * q)
    a0 = 1 + al
    if kind == "lp":
        b = np.stack([(1 - cw) / 2, 1 - cw, (1 - cw) / 2], 1)
    elif kind == "hp":
        b = np.stack([(1 + cw) / 2, -(1 + cw), (1 + cw) / 2], 1)
    else:
        b = np.stack([al, np.zeros_like(al), -al], 1)
    a = np.stack([np.ones_like(a0) * a0, -2 * cw, 1 - al], 1)
    return np.concatenate([b / a0[:, None], a / a0[:, None]], 1)


def _curve(v, tc: np.ndarray, n: int = 0) -> np.ndarray:
    """A control value at times tc: a number, a per-sample array or a function of seconds."""
    if callable(v):
        return np.asarray(v(np.maximum(tc, 0)), dtype=float) * np.ones_like(tc)
    if np.ndim(v) == 0:
        return np.full_like(tc, float(v))
    v = np.asarray(v, dtype=float)
    return np.interp(tc * SR, np.arange(len(v)), v)


def vcf(x: np.ndarray, cutoff, q=0.7, poles: int = 2, kind: str = "lp", block: int = 32) -> np.ndarray:
    """A resonant filter whose cutoff (and q) may move: low pass, high pass or band pass, 12 dB a pole pair. Causal
    biquads (RBJ; the resonance on the first section, ladder-like) whose coefficients are updated every `block` samples while their state carries over, so a moving
    cutoff rings and bites like an analog filter instead of being a static mask."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    st = max(poles // 2, 1)
    if n == 0:
        return x.copy()
    if np.ndim(cutoff) == 0 and not callable(cutoff) and np.ndim(q) == 0 and not callable(q):
        fc = np.array([min(max(float(cutoff), 20.0), SR * 0.45)])
        co = np.concatenate([_biquads(kind, fc, np.array([max(float(q), 0.3)]))] +
                            [_biquads(kind, fc, np.array([0.6]))] * (st - 1))
        return sig.sosfilt(co, x, axis=0)
    nb = -(-n // block)
    tc = (np.arange(nb) * block + block / 2) / SR
    fc = np.clip(_curve(cutoff, tc, n), 20, SR * 0.45)
    qq = np.maximum(_curve(q, tc, n), 0.3)
    co = np.stack([_biquads(kind, fc, qq)] + [_biquads(kind, fc, np.full_like(qq, 0.6))] * (st - 1), 1)
    zi = np.zeros((st, 2) + x.shape[1:])
    out = np.empty_like(x)
    for i in range(nb):
        a, b = i * block, min((i + 1) * block, n)
        out[a:b], zi = sig.sosfilt(co[i], x[a:b], axis=0, zi=zi)
    return out


def formant(x: np.ndarray, peaks=((700, 1.0), (1220, 0.5), (2600, 0.25)), q: float = 0.12) -> np.ndarray:
    """Vowel color: a sum of resonant band passes around formant centers."""
    return sum(g * vcf(x, c, q=1 / (2 * q), kind="bp") for c, g in peaks)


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
        return np.array(x)
    x = np.array(x)
    r = np.linspace(0, 1, k)
    if x.ndim == 2:
        r = r[:, None]
    x[:k] *= r
    x[-k:] *= r[::-1]
    return x


# ------------------------------------------------------------------------------------------------ drive
def oversampled(x: np.ndarray, fn, factor: int = 4) -> np.ndarray:
    """Run a waveshaper at `factor` times the rate (polyphase up, shape, polyphase down), so the harmonics drive makes
    above the band fold back as little as possible instead of aliasing into the mix."""
    x = np.asarray(x, dtype=float)
    if len(x) < 64:
        return fn(x)
    up = sig.resample_poly(x, factor, 1, axis=0)
    return sig.resample_poly(fn(up), 1, factor, axis=0)[:len(x)]


def drive(x: np.ndarray, amount: float = 2.0) -> np.ndarray:
    """Symmetric tanh drive, oversampled, normalized so full scale stays full scale."""
    return oversampled(x, lambda u: np.tanh(u * amount) / np.tanh(amount))


drive_ = drive


def saturate(x: np.ndarray, drive_: float = 2.0, bias: float = 0.1) -> np.ndarray:
    """Warm asymmetric saturation (oversampled), normalized so a small signal keeps its level."""
    k = max(drive_ * (1 - np.tanh(bias) ** 2), 1e-6)
    return oversampled(x, lambda u: (np.tanh(drive_ * u + bias) - np.tanh(bias)) / k)


def amp(x: np.ndarray, drive: float = 9.0, tight: float = 140.0, tone: float = 5200.0, scoop: float = 0.35) -> np.ndarray:
    """A high-gain amp and a 4x12 cabinet: tighten the lows, push the mids, clip asymmetrically twice (oversampled),
    cab low pass, a scooped middle."""
    pre = filt(x, lo=tight, order=1)
    pre = pre + 0.8 * filt(pre, lo=600, hi=2400)
    y = oversampled(pre, lambda u: np.tanh(1.6 * (np.tanh(drive * u + 0.2) - np.tanh(0.2))))
    y = filt(y, lo=75, hi=tone, order=3)
    return y - scoop * filt(y, lo=320, hi=800)


def tape(x: np.ndarray, up: int, down: int) -> np.ndarray:
    """Polyphase resampling: played back `up/down` times longer (slowed, pitch down by 12*log2(down/up) semitones)."""
    return sig.resample_poly(np.asarray(x, dtype=float), up, down, axis=0)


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
FDN_LINES = np.array([1361, 1499, 1657, 1789, 1951, 2087, 2269, 2441])       # samples at size 1 (28..51 ms)
DIFFUSE = ((523, 0.6), (677, 0.55), (811, 0.5), (947, 0.45))               # input allpasses (samples, gain)
_H8 = np.array([[1]])
for _ in range(3):
    _H8 = np.block([[_H8, _H8], [_H8, -_H8]])
_H8 = _H8 / np.sqrt(8)                                                      # orthogonal mixing: energy-neutral loop


def _fdn(x: np.ndarray, sec: float, tone: float, size: float, key=()) -> np.ndarray:
    """An 8-line feedback delay network: diffusing allpasses, then lines of 28-51 ms (times `size`) whose read heads
    drift slowly (a modulated, never-metallic tail), a one-pole damping filter in every loop (the highs die first,
    `tone` sets where), Hadamard mixing. Processed in blocks shorter than the shortest delay, so every block only
    reads what earlier blocks wrote: the recursion is exact and still runs as array operations."""
    n = len(x)
    B = 512
    D = np.round(FDN_LINES * size).astype(int)
    depth = 5.0 + 4.0 * size
    r = rng("fdn", sec, tone, size, *key)
    rate, ph = 0.15 + 0.6 * r.random(8), 2 * np.pi * r.random(8)
    g = 10 ** (-3 * D / (sec * SR))
    a = np.exp(-2 * np.pi * tone / SR)
    sL = np.array([1, -1, 1, -1, 1, 1, -1, -1], float) * 0.5
    sR = np.array([1, 1, -1, -1, 1, -1, 1, -1], float) * 0.5
    oL = np.array([1, 1, 1, 1, -1, -1, -1, -1], float) / np.sqrt(8)
    oR = np.array([1, -1, -1, 1, 1, -1, -1, 1], float) / np.sqrt(8)
    # diffusion (allpasses with delays of a block or more, also block-exact)
    d = np.asarray(x, dtype=float).copy()
    for dl, ga in DIFFUSE:
        buf_x = np.concatenate([np.zeros((dl, 2)), d])
        buf_y = np.zeros((dl + n, 2))
        for s in range(0, n, B):
            e = min(s + B, n)
            xi = buf_x[dl + s:dl + e]
            yv = -ga * xi + buf_x[s:e] + ga * buf_y[s:e]
            buf_y[dl + s:dl + e] = yv
        d = buf_y[dl:]
    lin = np.outer(sL, d[:, 0]) + np.outer(sR, d[:, 1])
    off = int(D.max() + depth + 4)
    buf = np.zeros((8, off + n + B))
    out = np.zeros((n, 2))
    zi = np.zeros((8, 1))
    rows = np.arange(8)[:, None]
    for s in range(0, n, B):
        e = min(s + B, n)
        m = e - s
        idx = off + s + np.arange(m)
        t = (s + np.arange(m)) / SR
        mod = depth * (1 + np.sin(2 * np.pi * rate[:, None] * t[None, :] + ph[:, None])) / 2
        pos = idx[None, :] - D[:, None] - mod
        i0 = np.floor(pos).astype(int)
        fr = pos - i0
        y = buf[rows, i0] * (1 - fr) + buf[rows, i0 + 1] * fr
        y, zi = sig.lfilter([1 - a], [1, -a], y, axis=1, zi=zi)
        y = y * g[:, None]
        buf[:, idx] = _H8 @ y + lin[:, s:e]
        out[s:e, 0] = oL @ y
        out[s:e, 1] = oR @ y
    return out


@functools.lru_cache(maxsize=None)
def _fdn_scale(sec: float, tone: float, size: float) -> float:
    imp = np.zeros((n_of(min(sec, 6.0) * 1.2), 2))
    imp[0] = (1.0, 1.0)
    y = _fdn(imp, sec, tone, size, ("norm",))
    return 1 / np.sqrt((y ** 2).sum() / 2 + 1e-12)


def reverb(x: np.ndarray, sec: float = 1.6, tone: float = 5000.0, key=(), predelay: float = 0.012) -> np.ndarray:
    """Wet signal only (dry is the caller's), the length of x plus the tail. `sec` is the decay time (RT60); rooms
    past 3 s also get longer lines (a bigger space, not only a longer one). Leveled to unit impulse energy, so a
    send's level means the same in every room."""
    size = 1.0 + 0.6 * np.clip((sec - 2.0) / 4.0, 0, 1)
    tail = n_of(min(sec * 1.1, 9.0))
    pre = n_of(predelay)
    src = np.zeros((len(x) + tail, 2))
    src[pre:pre + len(x)] = x[:len(src) - pre]
    src = filt(src, lo=180, order=1)                       # the room does not boom
    return _fdn(src, sec, tone, size, key) * _fdn_scale(sec, tone, size)


def echo(x: np.ndarray, delay: float = 0.75 * BEAT, fb: float = 0.45, taps: int = 6, tone: float = 4000) -> np.ndarray:
    """Ping-pong echo, wet only, same length as x; each repeat a little darker."""
    out = np.zeros_like(x)
    d = n_of(delay)
    src = filt(x, lo=200, hi=tone).mean(axis=1)
    for k in range(1, taps + 1):
        if k * d >= len(x):
            break
        src = filt(src, hi=tone * 0.85 ** k, order=1) if k > 1 else src
        out[k * d:, k % 2] += src[:len(x) - k * d] * fb ** k
    return out


def varispeed(x: np.ndarray, speed: np.ndarray, start: float = 0.0) -> np.ndarray:
    """Read x at a time-varying speed (1 = normal): tape stops, pitch dips. Output has len(speed) samples. Cubic
    (Catmull-Rom) interpolation, so slowed material stays clean."""
    pos = start + np.concatenate([[0.0], np.cumsum(speed[:-1])])
    pos = np.clip(pos, 1, len(x) - 3)
    i = np.floor(pos).astype(int)
    f = pos - i
    if x.ndim == 2:
        f = f[:, None]
    p0, p1, p2, p3 = x[i - 1], x[i], x[i + 1], x[i + 2]
    return p1 + 0.5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0)))


# ------------------------------------------------------------------------------------------------ the bus
class Mix:
    """A section's buses, fed by EVENTS: the arrangement calls `play(voice, t, ...)`, which records the event (the
    arrangement as data, see score.py --events) and renders it through `voices` (the sound layer, score_voices.py).

    Buses: dry; pump (ducked by every event marked `duck`, the kick's sidechain); top (never thinned: risers and
    rolls that carry a build); reverb and echo sends. Automation: `sweeps` (a moving low or high pass on the pump
    bus) and `thin` (a build's last bars pulled down and away: a high pass climbing until the low end is gone,
    the image narrowing to mono, a few dB down), applied in `finish`."""

    def __init__(self, sec: float, voices: dict, roles=None):
        n = n_of(sec)
        self.dry = np.zeros((n, 2))
        self.send = np.zeros((n, 2))
        self.echo = np.zeros((n, 2))
        self.pump = np.zeros((n, 2))
        self.top = np.zeros((n, 2))
        self.kicks: list[float] = []
        self.sweeps: list[tuple] = []        # (t0, t1, f0, f1, kind): a moving low or high pass on the pump bus
        self.thin: list[tuple] = []          # (t0, t1, u0, u1): thinning progress across a span
        self.events: list[dict] = []
        self.voices = voices
        self.roles = roles                   # render only events of these roles (None: all)
        self.human = HUMAN                   # the players' hands (humanize); 0 plays it dead straight
        self.s16 = S16                       # a sixteenth in render time (shorter on a tape that will be slowed)

    def play(self, voice: str, t: float, vel: float = 1.0, pitch=None, dur=None, pan: float = 0.5, send: float = 0.0,
             echo: float = 0.0, bus: str = "dry", duck: bool = False, role: str = "", **p) -> None:
        grid = t
        t, vel = humanize(voice, t, vel, role, pitch, self.s16, self.human)
        ev = {"t": round(float(t), 5), "voice": voice, "vel": round(float(vel), 4)}
        if t != grid:
            ev["grid_t"] = round(float(grid), 5)
        if pitch is not None:
            ev["pitch"] = round(float(pitch), 3)
        if dur is not None:
            ev["dur"] = round(float(dur), 5)
        ev.update(pan=round(float(pan), 3), bus=bus)
        if send:
            ev["send"] = round(float(send), 3)
        if echo:
            ev["echo"] = round(float(echo), 3)
        if duck:
            ev["duck"] = True
        if role:
            ev["role"] = role
        if p:
            ev["p"] = {k: (list(v) if isinstance(v, tuple) else v) for k, v in p.items()}
        self.events.append(ev)
        if duck:
            self.kicks.append(t)
        if self.roles is not None and role not in self.roles:
            return
        x = self.voices[voice](pitch, dur, **p)
        self.place(t, x, vel, pan, send, echo, bus)

    def place(self, t: float, x: np.ndarray, gain: float = 1.0, pan: float = 0.5, send: float = 0.0,
              echo: float = 0.0, bus: str = "dry") -> None:
        if x.ndim == 1:
            x = stereo(x, pan)
        i = n_of(t)
        if i < 0:
            x, i = x[-i:], 0
        if i >= len(self.dry) or not len(x):
            return
        x = x[:len(self.dry) - i] * gain
        getattr(self, bus)[i:i + len(x)] += x
        if send:
            self.send[i:i + len(x)] += x * send
        if echo:
            self.echo[i:i + len(x)] += x * echo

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
        pump = self.pump
        for kind in ("lp", "hp"):
            sw = [s for s in self.sweeps if s[4] == kind]
            if not sw:
                continue
            a0 = max(min(n_of(s[0]) for s in sw), 0)
            b1 = min(max(n_of(s[1]) for s in sw), len(pump))
            cut = np.full(len(pump), 20000.0 if kind == "lp" else 15.0)
            for t0, t1, f0, f1, _ in sw:
                a, b = max(n_of(t0), 0), min(n_of(t1), len(cut))
                if b > a:
                    cut[a:b] = f0 * (f1 / f0) ** np.linspace(0, 1, b - a)
            pump = pump.copy()
            seg = vcf(pump[a0:], cut[a0:], q=1.1 if kind == "lp" else 0.9, poles=2 if kind == "lp" else 4, kind=kind,
                      block=64)
            pump[a0:] = seg
        out = self.dry + pump * g[:, None]
        if np.any(self.echo):
            e = echo(self.echo, echo_delay, echo_fb)
            out = out + e
            self.send += e * 0.5
        if np.any(self.send):
            wv = reverb(self.send, verb, tone, key)[:len(out)]
            out = out + wv * wet
        return self._thin(out, self.top)

    def _thin(self, out: np.ndarray, top: np.ndarray) -> np.ndarray:
        """A build's last bars, pulled down and away: per sample progress u (0 none, 1 all the way), a high pass from
        20 Hz to 650 Hz on the square root of u (most of the low end
        gone by the middle of the first thinned bar, all of it by u = 1), the side signal narrowing to a tenth, 4 dB down; crossfaded
        back over 6 ms where a thinned span ends, so the arrival lands full. The top bus (the riser and the roll that
        carry the tension) is not filtered or narrowed, only brought 3 dB down with the rest."""
        if not self.thin:
            return out + top
        n = len(out)
        u = np.zeros(n)
        for t0, t1, u0, u1 in self.thin:
            a, b = max(n_of(t0), 0), min(n_of(t1), n)
            if b > a:
                u[a:b] = np.linspace(u0, u1, b - a)
        on = u > 0
        if not on.any():
            return out + top
        edges = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(int), [0]])))
        out = out.copy()
        xf = n_of(0.006)
        for a, b in zip(edges[::2], edges[1::2]):
            b2 = min(b + xf, n)
            seg = out[a:b2].copy()
            us = np.concatenate([u[a:b], np.full(b2 - b, u[b - 1])])
            hp = vcf(seg, 20 * (650 / 20) ** np.sqrt(us), q=0.75, poles=4, kind="hp", block=64)
            mid, side = (hp[:, 0] + hp[:, 1]) / 2, (hp[:, 0] - hp[:, 1]) / 2
            side = side * (1 - 0.9 * us)
            y = np.stack([mid + side, mid - side], 1) * (10 ** (-4 * us / 20))[:, None]
            mix = np.ones(b2 - a)
            mix[b - a:] = np.linspace(1, 0, b2 - b)
            out[a:b2] = y * mix[:, None] + seg * (1 - mix[:, None])
        return out + top * (10 ** (-3 * u / 20))[:, None]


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


# ------------------------------------------------------------------------------------------------ pitch tracking
# (score_check.py measures the pitch a hook really sounds at)
HOP = 240                     # 5 ms


def f0_track(x: np.ndarray, fmin: float = 70.0, fmax: float = 420.0, thresh: float = 0.3):
    """The fundamental every 5 ms (YIN: a cumulative-mean-normalized difference function, first dip under the
    threshold, parabolic refinement); 0 where unvoiced. Returns (f0 per hop, voiced mask)."""
    win = int(0.04 * SR)
    lag_max = int(SR / fmin)
    lag_min = int(SR / fmax)
    pad = np.concatenate([x, np.zeros(win + lag_max)])
    n = len(x) // HOP + 1
    f0 = np.zeros(n)
    nf = 1 << int(np.ceil(np.log2(win + lag_max)))
    for i in range(n):
        seg = pad[i * HOP:i * HOP + win + lag_max]
        if np.sqrt(np.mean(seg[:win] ** 2)) < 0.02:
            continue
        a = seg[:win]
        # difference function d(tau) = sum (a[j] - seg[j+tau])^2, via correlation
        X = np.fft.rfft(seg, nf)
        A = np.fft.rfft(a, nf)
        corr = np.fft.irfft(np.conj(A) * X, nf)[:lag_max + 1]
        e_a = np.sum(a ** 2)
        cs = np.cumsum(np.concatenate([[0], seg ** 2]))
        e_s = cs[np.arange(lag_max + 1) + win] - cs[np.arange(lag_max + 1)]
        dfn = e_a + e_s - 2 * corr
        dfn[0] = 0
        cm = dfn[1:] * np.arange(1, lag_max + 1) / np.maximum(np.cumsum(dfn[1:]), 1e-12)
        cm = np.concatenate([[1], cm])
        cand = np.flatnonzero(cm[lag_min:] < thresh)
        if not len(cand):
            continue
        t = cand[0] + lag_min
        while t + 1 <= lag_max and cm[t + 1] < cm[t]:
            t += 1
        if 1 <= t < lag_max:
            y0, y1, y2 = cm[t - 1], cm[t], cm[t + 1]
            den = y0 - 2 * y1 + y2
            t = t + (0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0)
        f0[i] = SR / t
    voiced = f0 > 0
    # fill single-hop holes and median-smooth the voiced runs
    sm = f0.copy()
    for i in range(1, n - 1):
        if not voiced[i] and voiced[i - 1] and voiced[i + 1]:
            sm[i] = 0.5 * (f0[i - 1] + f0[i + 1])
    voiced = sm > 0
    med = sig.medfilt(sm, 5)
    sm = np.where(voiced & (med > 0), med, sm)
    if voiced.sum() >= 3:                 # octave errors: fold stray halvings and doublings back to the line
        mid = np.median(sm[voiced])
        sm = np.where(voiced & (sm < 0.65 * mid), sm * 2, sm)
        sm = np.where(voiced & (sm > 1.6 * mid), sm / 2, sm)
    return sm, voiced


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


# ------------------------------------------------------------------------------------------------ voice primitives
# Everything below is vectorized: recursions run a whole period or a whole block at a time, never one sample at a time
# in Python.

def stft_apply(x: np.ndarray, gain_fn, N: int = 1024) -> np.ndarray:
    """A time-varying, zero-phase filter: `gain_fn(freqs, times)` returns gains shaped (frames, bins), one row per
    frame (a 5 ms hop at N=1024). Hann analysis and synthesis at a quarter hop, overlap-added. Any channel count."""
    hop = N // 4
    w = np.hanning(N + 1)[:-1]
    one = x.ndim == 1
    X = x[:, None] if one else x
    n = len(X)
    nfr = int(np.ceil((n + N) / hop)) + 4
    nfr += (-nfr) % 4
    total = (nfr - 1) * hop + N
    xp = np.zeros((total + N, X.shape[1]))
    xp[N:N + n] = X
    f = np.fft.rfftfreq(N, 1 / SR)
    tc = (np.arange(nfr) * hop + N / 2 - N) / SR
    G = np.asarray(gain_fn(f, tc), dtype=float)
    out = np.zeros_like(xp)
    idx = np.arange(nfr)[:, None] * hop + np.arange(N)[None, :]
    for ch in range(X.shape[1]):
        fr = np.fft.irfft(np.fft.rfft(xp[idx, ch] * w, axis=1) * G, N, axis=1) * w
        for p in range(4):
            blk = fr[p::4].reshape(-1)
            out[p * hop:p * hop + len(blk), ch] += blk
    y = out[N:N + n] / 1.5
    return y[:, 0] if one else y



VOWELS = {                       # formant centers (Hz) and gains: the vowels the growl and wobble basses talk in
    "a": ((750, 1180, 2550), (1.0, 0.55, 0.25)),
    "o": ((500, 860, 2500), (1.0, 0.45, 0.12)),
    "u": ((330, 700, 2400), (1.0, 0.3, 0.08)),
    "r": ((420, 1150, 1550), (1.0, 0.6, 0.45)),       # the American r: F3 falls close to F2
    "b": ((250, 800, 2200), (0.6, 0.15, 0.05)),
    "e": ((450, 1900, 2600), (1.0, 0.5, 0.3)),
    "i": ((300, 2250, 3000), (1.0, 0.4, 0.3)),
    "w": ((320, 650, 2300), (1.0, 0.25, 0.06)),
}


def vowel_track(x: np.ndarray, keys) -> np.ndarray:
    """Formants that move: `keys` is [(seconds, vowel name), ...]; centers and gains glide between keys."""
    ts = np.array([k[0] for k in keys], dtype=float)
    F = np.array([VOWELS[k[1]][0] for k in keys], dtype=float)
    A = np.array([VOWELS[k[1]][1] for k in keys], dtype=float)

    def gain(f, tc):
        g = np.full((len(tc), len(f)), 0.015)
        for j in range(3):
            c = np.interp(tc, ts, F[:, j])[:, None]
            a = np.interp(tc, ts, A[:, j])[:, None]
            bw = np.maximum(c * 0.09, 55)
            g += a / (1 + ((f[None, :] - c) / bw) ** 2)
        return g
    return stft_apply(x, gain)


def spring(n: int, start: float, end: float, tau: float = 0.045, period: float = 0.11, over: float = 1.0) -> np.ndarray:
    """A glide that overshoots and settles like a window on a spring: values from `start` to `end` (semitones)."""
    t = np.arange(n) / SR
    return end + (start - end) * np.exp(-t / tau) * (np.cos(2 * np.pi * t / period) * over + (1 - over))


@frozen
def string(f: float, sec: float, soft: float = 0.35, decay: float = 2.0, pick: float = 0.18, var: int = 0) -> np.ndarray:
    """A plucked string (Karplus-Strong with a three-tap loop filter for fine tuning and tone). `soft` darkens the
    loop (0 bright, 1 dull), `decay` is the time to fall 60 dB. The loop runs one period per numpy step."""
    n = n_of(sec)
    period = SR / f
    P = int(period) - 1
    m = period - P
    s = float(min(max(soft, m - 1 + 1e-3), 1.0))
    w0, w1, w2 = (s - (m - 1)) / 2, 1 - s, (s + (m - 1)) / 2
    g = 10 ** (-3 * period / SR / decay)
    r = rng("string", round(f, 3), var)
    exc = r.uniform(-1, 1, P)
    exc = exc - np.roll(exc, max(int(pick * P), 1))
    exc -= exc.mean()
    off = P + 2
    y = np.zeros(off + n)
    x = np.zeros(n)
    x[:min(P, n)] = exc[:min(P, n)]
    for a in range(0, n, P):
        b = min(a + P, n)
        i = np.arange(a, b) + off
        y[i] = x[a:b] + g * (w0 * y[i - P] + w1 * y[i - P - 1] + w2 * y[i - P - 2])
    return y[off:] * 0.7


def glide_hz(n: int, m: float, slide_from=None, tau: float = 0.04, period: float = 0.1, over: float = 0.8,
             vib: float = 0.0, rate: float = 5.5) -> np.ndarray:
    """Per-sample frequency of a note that may spring in from another pitch, with optional vibrato (semitones)."""
    semis = np.full(n, float(m)) if slide_from is None else spring(n, float(slide_from), float(m), tau, period, over)
    if vib:
        t = np.arange(n) / SR
        semis = semis + vib * np.sin(2 * np.pi * rate * t) * np.clip((t - 0.12) / 0.25, 0, 1)
    return hz(semis)


def fat_bass(m: float, sec: float, slide_from=None, wow: float = 1.0, drive: float = 2.2, bite: float = 0.5,
             key=()) -> np.ndarray:
    """Golden Era's riff bass: two detuned saws and a square, a sine an octave down, pushed INTO a resonant 4-pole low
    pass that snaps open and closes ('wow', the bite of the resonance riding the envelope down), then driven
    (oversampled). `bite` adds the upper layer that small speakers keep: the same saws band passed 500-2500 Hz and
    driven hard, so the riff's pitch reads where a laptop reproduces nothing under 150 Hz. Springs in on slides."""
    n = n_of(sec + 0.05)
    f = glide_hz(n, m, slide_from)
    x = saw(f, n) + 0.8 * saw(f * 1.007, n, 0.3) + 0.5 * pulse(f, n, 0.3)
    t0 = np.arange(n) / SR
    env_c = lambda t: 260 + 2900 * wow * np.exp(-t / 0.085)
    y = vcf(np.tanh(x * 0.9), env_c, q=3.2, poles=4)
    y = saturate(y * 0.75, drive) + 0.3 * sine(f, n)          # the sub octave is its own voice (score_voices.sub)
    if bite:
        hi = filt(x, lo=500, hi=2500, order=2)
        y = y + bite * 0.35 * drive_(hi * 2.5, 3.0)
    e = np.minimum(t0 / 0.003, 1) * np.clip((sec - t0) / 0.012, 0, 1)
    return y * e * 0.55


def reese(m: float, sec: float, cutoff: float = 900.0, move: float = 0.5, drive: float = 2.5, key=()) -> np.ndarray:
    """The drum and bass reese: detuned saws beating slowly against each other, a low pass that breathes, a clean
    sub under it. Stereo."""
    n = n_of(sec + 0.04)
    f = hz(m)
    r = rng("reese", m, *key)
    ph = r.random(3)
    L = saw(f * 0.9965, n, ph[0]) + saw(f * 1.0042, n, ph[1]) + 0.6 * saw(f * 2.003, n, ph[2])
    R = saw(f * 1.0035, n, ph[1]) + saw(f * 0.9958, n, ph[0]) + 0.6 * saw(f * 1.997, n, ph[2])
    cut = lambda t: cutoff * (1 + move * np.sin(2 * np.pi * t / (2 * BEAT) + 1.0)) * (0.6 + 0.4 * np.exp(-t / 0.15))
    st = vcf(np.stack([L, R], 1), cut, q=1.4, poles=4)
    st = oversampled(st, lambda u: np.tanh(u * drive)) / drive * 1.6
    t = np.arange(n) / SR
    subw = sine(f, n) * 0.9
    e = np.minimum(t / 0.004, 1) * np.clip((sec - t) / 0.015, 0, 1)
    return (filt(st, lo=110) + subw[:, None]) * e[:, None] * 0.5


def growl(m: float, sec: float, rate: float = BEAT / 2, vowels=("o", "a"), drive: float = 3.0, key=()) -> np.ndarray:
    """A dubstep growl: an FM'd saw stack through a talking filter that swings between two vowels at `rate`
    seconds a cycle, then driven. Mono."""
    n = n_of(sec + 0.03)
    f = hz(m)
    t = np.arange(n) / SR
    idx = 2.5 + 1.5 * np.sin(2 * np.pi * t / rate)
    car = np.sin(2 * np.pi * f * t + idx * np.sin(2 * np.pi * f * 2.0 * t))
    x = car + saw(f, n) * 0.8 + saw(f * 1.01, n, 0.4) * 0.5
    keys = []
    k = 0
    while k * rate / 2 <= sec + rate:
        keys.append((k * rate / 2, vowels[k % 2]))
        k += 1
    y = vowel_track(x, keys) * 2.5
    y = drive_(y, drive)
    y = filt(y, lo=60) + sine(f / 2 if f > 70 else f, n) * 0.7
    e = np.minimum(t / 0.004, 1) * np.clip((sec - t) / 0.01, 0, 1)
    return y * e * 0.45


def sub808(m: float, sec: float, slide_from=None, drive: float = 1.6, decay: float = 0.9) -> np.ndarray:
    """An 808-style sub: a sine with a click and a slow fall, pitch springing in from `slide_from`."""
    n = n_of(sec + 0.05)
    f = glide_hz(n, m, slide_from, tau=0.06, period=0.16, over=0.9)
    t = np.arange(n) / SR
    x = sine(f * (1 + 0.4 * np.exp(-t / 0.012)), n)
    e = np.exp(-t / decay) * np.minimum(t / 0.002, 1) * np.clip((sec - t) / 0.03, 0, 1)
    return np.tanh(x * e * drive) / np.tanh(drive)


def shatter(sec: float = 1.4, key=(), top: float = 96.0, grains: int = 70) -> np.ndarray:
    """Glass breaking beautifully: a crack, then a spray of tiny struck-glass grains on high pentatonic pitches,
    dense at first and thinning, falling in pitch as the shards land. Stereo."""
    n = n_of(sec)
    r = rng("shatter", sec, top, *key)
    out = np.zeros((n, 2))
    t = np.arange(n) / SR
    crack = filt(r.standard_normal(n), lo=1800, hi=9000) * np.exp(-t / 0.018)
    out += np.stack([crack, crack * 0.8], 1) * 0.8
    penta = [0, 3, 5, 7, 10]
    for i in range(grains):
        at = sec * 0.85 * (r.random() ** 2.2)
        pc = penta[r.integers(5)]
        mm = top - 24 * (at / sec) - 12 * r.integers(0, 2) + pc - 4
        ln = 0.04 + 0.25 * r.random()
        g = glass(mm, ln) * (0.4 + 0.6 * r.random()) * (1 - at / sec) ** 1.5
        a = n_of(at)
        g = g[:n - a]
        p = r.random()
        out[a:a + len(g), 0] += g * np.cos(p * np.pi / 2)
        out[a:a + len(g), 1] += g * np.sin(p * np.pi / 2)
    return out * 0.35


def glass(m: float, sec: float = 2.0) -> np.ndarray:
    """Struck glass: inharmonic partials, the high ones dying first."""
    n = n_of(sec)
    t = np.arange(n) / SR
    f = hz(m)
    x = sum(g * np.sin(2 * np.pi * f * p * t) * np.exp(-t / (sec / (2 + 3 * i)))
            for i, (p, g) in enumerate(((1, 1.0), (2.0, 0.35), (2.76, 0.3), (5.4, 0.12), (8.93, 0.05))) if f * p < SR / 2.2)
    return x * np.minimum(t / 0.002, 1) * 0.7


def stutter(seg: np.ndarray, sizes) -> np.ndarray:
    """A buffer repeat: the head of `seg` looped, each pass the next size in `sizes` (seconds), to len(seg)."""
    out, pos = [], 0
    i = 0
    while pos < len(seg):
        s = max(n_of(sizes[min(i, len(sizes) - 1)]), 32)
        piece = declick(np.array(seg[:s]), 1.0)
        out.append(piece)
        pos += len(piece)
        i += 1
    return np.concatenate(out)[:len(seg)]


def tape_stop(src: np.ndarray, a: int, n: int, curve: float = 1.0) -> np.ndarray:
    """n samples of src from a, slowing to a stop (speed 1 -> 0)."""
    u = np.arange(n) / n
    sp = (1 - u) ** curve
    y = varispeed(src, sp, a)
    fade = np.clip((1 - u) * 5, 0, 1)
    return y * (fade[:, None] if y.ndim == 2 else fade)


def sliding_min(a: np.ndarray, w: int) -> np.ndarray:
    """min(a[i:i+w]) for every i (the window looks ahead), by doubling."""
    r = a.copy()
    span = 1
    while span * 2 <= w:
        r[:-span] = np.minimum(r[:-span], r[span:])
        span *= 2
    if w - span > 0:
        k = w - span
        r[:-k] = np.minimum(r[:-k], r[k:])
    return r


def limit(x: np.ndarray, ceiling_db: float = -1.2, look: float = 0.008) -> np.ndarray:
    """A look-ahead peak limiter: the gain never exceeds what keeps each sample under the ceiling; it starts
    falling `look` seconds before a peak and recovers over the same time."""
    c = 10 ** (ceiling_db / 20)
    peak = np.abs(x).max(axis=1)
    want = np.minimum(1.0, c / np.maximum(peak, 1e-9))
    w = max(n_of(look), 2)
    g = sliding_min(want, w)
    cs = np.concatenate([[0.0], np.cumsum(g)])
    idx = np.arange(len(g))
    lo = np.maximum(idx - w + 1, 0)
    gs = (cs[idx + 1] - cs[lo]) / (idx + 1 - lo)
    return x * gs[:, None]
