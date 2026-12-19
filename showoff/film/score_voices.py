"""The score's SOUND layer: every voice the arrangement names, and every mix's effects (see score.py).

The arrangement (score_mixes.py) never makes audio. It calls `m.play("fat_bass", t, pitch=40, dur=0.37, vel=1.2,
role="riff", ...)`; the bus (score_dsp.Mix) records that event and asks `VOICES[name](pitch, dur, **params)` for the
audio. So swapping an instrument means editing this file only: point a name at another function (a real synthesizer
back end, a sample player) that takes the same (pitch in MIDI notes, duration in seconds, named parameters) and
returns a mono or stereo array at 48 kHz. `SOUND` holds each mix's bus settings (room, sidechain depth, echo) and its
post effects (Vaporwave's tape, Zalgo's edits, the hold line), which also run from recorded events.

Voices are cached on their arguments and handed out read-only.
"""
import functools

import numpy as np

import score_dsp as d
from score_dsp import (BAR, BEAT, S16, SR, adsr, crush, declick, drive, filt, formant, glide_hz, hz, n_of, perc,
                       pulse, rng, saturate, saw, sine, stereo, supersaw, tri4, vcf, vibrato)

VOICES: dict = {}


def voice(name: str | None = None, cache: bool = True):
    """Register a voice under `name` (default: the function's name)."""
    def reg(fn):
        if cache:
            inner = functools.lru_cache(maxsize=None)(lambda pitch, dur, items: _ro(fn(pitch, dur, **dict(items))))
            VOICES[name or fn.__name__] = lambda pitch=None, dur=None, **p: inner(pitch, dur, tuple(sorted(p.items())))
        else:
            VOICES[name or fn.__name__] = fn
        return fn
    return reg


def _ro(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    x.setflags(write=False)
    return x


# ------------------------------------------------------------------------------------------------ drums
@voice()
def kick(pitch, dur, punch: float = 1.0, long: float = 0.32, low: float = 46.0, hi: float = 0.0):
    x = np.asarray(d.kick(punch, long, low))
    return filt(x, hi=hi) if hi else x


@voice()
def snare(pitch, dur, tone: float = 190.0, long: float = 0.2, bright: float = 9000.0):
    return d.snare(round(tone, -1), long, bright)


@voice()
def clap(pitch, dur, seed: int = 0):
    return d.clap(seed)


@voice()
def hat(pitch, dur, long: float = 0.04, metal: float = 0.5):
    return d.hat(long, metal)


@voice()
def crash(pitch, dur, long: float = 1.4):
    return d.crash(long)


@voice()
def tom(pitch, dur, f: float = 110.0, long: float = 0.3):
    return d.tom(round(f, -1), long)


@voice()
def rim(pitch, dur):
    return d.rim()


@voice()
def shaker(pitch, dur, acc: float = 1.0):
    return d.shaker(acc)


@voice()
def tick(pitch, dur, f: float = 3000.0):
    return d.tick(f)


@voice()
def chip_kick(pitch, dur):
    return d.chip_kick()


@voice()
def chip_noise(pitch, dur, long: float = 0.08, rate: float = 12000.0):
    return d.chip_noise(long, rate)


@voice()
def impact(pitch, dur, size: float = 1.0):
    return d.impact(size)


@voice()
def gated_snare(pitch, dur, tone: float = 200.0, gate: float = 0.24):
    return d.gated_snare(tone, gate)


@voice()
def reverse_swell(pitch, dur):
    return d.reverse_swell(dur)


@voice()
def shatter(pitch, dur, seed=0):
    return d.shatter(dur, (seed,))


# ------------------------------------------------------------------------------------------------ noise and air
@voice()
def riser(pitch, dur, u0: float = 0.0, u1: float = 1.0, seed=0, top: float = 1.0):
    """A band-passed noise riser with a rising saw under it, from progress u0 to u1 across `dur`; `top` scales how
    high the band climbs."""
    n = n_of(dur)
    u = np.linspace(u0, u1, n)
    noise = rng("riser", seed).standard_normal(n)
    x = vcf(noise, 350 * (30 * top) ** u, q=2.5, kind="bp", block=64)
    tone = saw(hz(52 + 24 * u), n) * 0.12
    x = (x + filt(tone, hi=5000)) * (u ** 2.2)
    return np.stack([x * 0.9, x], 1)


@voice()
def riser_long(pitch, dur, seed=0):
    n = n_of(dur)
    u = np.linspace(0, 1, n)
    x = vcf(rng("riser_full", seed).standard_normal(n), 300 * 40 ** u, q=2.0, kind="bp", block=64) * u ** 2
    return np.stack([x * 0.9, x], 1)


@voice()
def crackle(pitch, dur, seed=0, density: int = 18):
    """Fire crackle: sparse sharp pops at random places across `dur`, each a click through a random band. Stereo."""
    r = rng("crackle", seed)
    out = np.zeros((n_of(dur) + n_of(0.02), 2))
    for _ in range(density):
        n = n_of(0.012)
        x = filt(r.standard_normal(n), lo=900 + 3000 * r.random(), hi=9000) * perc(n, 0.002 + 0.003 * r.random(), 0)
        a = n_of(r.random() * dur)
        out[a:a + n] += stereo(x * (0.3 + r.random()), r.random())
    return out


@voice()
def heat_air(pitch, dur, seed=0):
    """Air rising off a flame: noise through a band pass climbing across the bar."""
    n = n_of(dur)
    air = vcf(rng("air", seed).standard_normal(n), 500 * 6 ** (np.arange(n) / n), q=1.2, kind="bp", block=128)
    return stereo(air * np.linspace(0.3, 1, n), 0.5)


@voice()
def wind(pitch, dur, seed=0, phase: float = 0.0, width: float = 0.5):
    n = n_of(dur)
    t = np.arange(n) / SR
    x = vcf(rng("wind", seed).standard_normal(n), 700 * 4 ** (0.5 + 0.5 * np.sin(2 * np.pi * (t / BAR + phase))),
            q=1.6, kind="bp", block=128)
    y = vcf(rng("wind2", seed).standard_normal(n), 900 * 4 ** (0.5 + 0.5 * np.cos(2 * np.pi * (t / BAR + phase))),
            q=1.6, kind="bp", block=128)
    return np.stack([x, x * (1 - width) + y * width], 1)


@voice()
def debris(pitch, dur, seed=0):
    n = n_of(0.03)
    return crush(rng("deb", seed).standard_normal(n), 3, 8) * perc(n, 0.01, 0)


@voice()
def drone(pitch, dur, open_: float = 0.0):
    """The cold open's floor: a sub sine and a dark saw that opens a little bar by bar."""
    n = n_of(dur)
    x = sine(hz(pitch), n) * 0.7 + filt(saw(hz(pitch + 12) * 1.002, n), hi=200 + 150 * open_) * 0.3
    return declick(x, 30)


@voice()
def tink(pitch, dur):
    """The tube's first light: a tiny glassy ping (a sine and an inharmonic partial) with a click at its front."""
    n = n_of(0.35)
    t = np.arange(n) / SR
    f = hz(pitch)
    x = np.sin(2 * np.pi * f * t) * np.exp(-t / 0.09) + 0.35 * np.sin(2 * np.pi * f * 2.76 * t) * np.exp(-t / 0.03)
    x += filt(rng("tink").standard_normal(n), lo=4000) * np.exp(-t / 0.0015) * 0.5
    return declick(x * 0.5, 0.3)


@voice()
def hum(pitch, dur, rise: float = 1.5, seed=0):
    """A tube warming up: mains hum on `pitch` (the cold open uses B1, 61 Hz: where real mains hum sits), its
    harmonics a rectifier's buzz. Over `rise` seconds it swells from nothing and brightens (a low pass opening from
    150 Hz to 1.6 kHz) while it flickers with the line on screen; then it holds, breathing slightly; in its last
    60 ms the power drops out (a quick sag in pitch and level), so what follows arrives on a small vacuum."""
    n = n_of(dur)
    t = np.arange(n) / SR
    r = rng("hum", seed)
    sag = np.clip((t - (dur - 0.06)) / 0.06, 0, 1)
    f = hz(pitch) * (1 - 0.06 * sag ** 2)
    ph = np.cumsum(f) / SR
    x = sum((1.0 if k % 2 else 0.7) / k ** 0.8 * np.sin(2 * np.pi * k * ph + r.random() * 6) for k in range(1, 15))
    u = np.clip(t / rise, 0, 1)
    flick = 1 - 0.35 * (1 - u) * (np.repeat(r.random(n // 480 + 1), 480)[:n] > 0.55)
    breathe = 1 + 0.08 * np.sin(2 * np.pi * 0.25 * t) * (t > rise)
    y = vcf(x, 150 * (1600 / 150) ** u, q=0.8, poles=2, block=128) * (u ** 1.6 * flick * breathe * (1 - sag))
    return y * 0.12


@voice()
def bloom(pitch, dur):
    """The tube opening: a soft low thump and a dark bloom of noise, no attack to speak of."""
    n = n_of(0.9)
    t = np.arange(n) / SR
    th = np.sin(2 * np.pi * np.cumsum(hz(pitch) * (1 + 0.5 * np.exp(-t / 0.05))) / SR) * np.exp(-t / 0.25)
    nz = filt(rng("bloom").standard_normal(n), hi=700) * np.exp(-t / 0.3) * 0.4
    return (th + nz) * np.minimum(t / 0.015, 1) * 0.5


# ------------------------------------------------------------------------------------------------ bass
@voice()
def fat_bass(pitch, dur, slide=None, wow: float = 1.0, bite: float = 0.5, lp: float = 0.0):
    x = d.fat_bass(pitch, dur, slide, wow, bite=bite)
    return filt(x, hi=lp) if lp else x


@voice()
def bossa_bass(pitch, dur):
    """The hold music's polite bass: a sine with a little dark saw."""
    n = n_of(dur)
    e = adsr(n - n_of(0.04), 0.004, 0.1, 0.8, 0.04)[:n]
    return sine(hz(pitch), n) * e + 0.3 * filt(saw(hz(pitch), n), hi=900) * e


@voice()
def sub(pitch, dur, slide=None):
    """A clean, mono sub sine under the riff (the floor you feel through a table on real speakers), springing in
    on slides, its edges soft."""
    n = n_of(dur + 0.03)
    f = glide_hz(n, pitch, slide, tau=0.03, period=0.09, over=0.5)
    t = np.arange(n) / SR
    return sine(f, n) * np.minimum(t / 0.006, 1) * np.clip((dur - t) / 0.02, 0, 1)


@voice()
def sub808(pitch, dur, slide=None, decay: float = 0.9):
    return d.sub808(pitch, dur, slide, decay=decay)


@voice()
def reese(pitch, dur, cutoff: float = 900.0, seed=0):
    return d.reese(pitch, dur, cutoff, key=(seed,))


@voice()
def growl(pitch, dur, rate: float = BEAT / 2, vowels=("o", "a"), seed=0):
    return d.growl(pitch, dur, rate, vowels, key=(seed,))


@voice()
def chip_bass(pitch, dur, slide=None):
    """The console's 4-bit triangle, springing between notes."""
    n = n_of(dur)
    f = glide_hz(n, pitch, slide, tau=0.02, period=0.06, over=0.6)
    return tri4(f, n) * adsr(n - n_of(0.01), 0.002, 0.05, 0.9, 0.01)[:n]


@voice()
def slap(pitch, dur, slide=None):
    """Vaporwave's lazy slap bass: saw and sine, a thumb-pop at the top, springing slides, warm drive."""
    n = n_of(dur)
    f = glide_hz(n, pitch, slide, tau=0.05, period=0.14, over=0.9)
    t = np.arange(n) / SR
    x = (saw(f, n) * 0.6 + sine(f, n)) * adsr(n - n_of(0.04), 0.002, 0.08, 0.55, 0.04)[:n]
    pop = filt(saw(f * 2, n), lo=700, hi=3000) * np.exp(-t / 0.02) * 0.5
    return filt(drive(x * 1.2 + pop, 1.5), hi=1800)


@voice()
def bass_gtr(pitch, dur):
    """The bass guitar under the chugs: a string through a darker amp, a clean sub below."""
    x = d.string(hz(pitch), dur + 0.05, 0.5, 1.2, 0.2, 7)
    y = d.amp(x, drive=4.0, tight=40, tone=2600, scoop=0.0) * 0.8 + sine(hz(pitch), n_of(dur + 0.05)) * 0.5
    t = np.arange(len(y)) / SR
    return y * np.minimum(t / 0.003, 1) * np.clip((dur + 0.05 - t) / 0.02, 0, 1)


# ------------------------------------------------------------------------------------------------ guitars and leads
@voice()
def chug(pitch, dur, muted: bool = True, var: int = 0):
    """A power chord on the plucked-string model through the amp: palm muted (short, dark) or open (ringing)."""
    soft, decay = (0.75, 0.22) if muted else (0.3, 1.6)
    x = sum(d.string(hz(mm), dur + 0.05, soft, decay, 0.13 + 0.03 * i, var) for i, mm in enumerate((pitch, pitch + 7,
                                                                                                    pitch + 12)))
    y = d.amp(x, drive=11.0 if muted else 8.0)
    t = np.arange(n_of(dur + 0.05)) / SR
    return y * np.clip((dur + 0.05 - t) / 0.02, 0, 1)


@voice()
def wall(pitch, dur, notes=(), var: int = 0, detune: float = 0.0):
    """Hellfire's wall of sound (third pass): a sustained chord on the plucked-string model (long decay, a soft dark
    pick), pushed through the amp at moderate gain, the top rolled off at 2.8 kHz, a slow strum (the strings 15 ms
    apart) and a soft release. Layered by the arrangement in detuned takes across the field: the chorus is real
    detune between takes, not an effect."""
    sec = dur + 0.3
    n = n_of(sec)
    ch = tuple(notes) or (pitch, pitch + 7, pitch + 12)
    x = np.zeros(n)
    for i, mm in enumerate(ch):
        s_ = d.string(hz(mm) * 2 ** (detune / 1200), sec, 0.6, 6.0, 0.22 + 0.03 * i, var)
        k = n_of(0.015 * i)
        x[k:] += s_[:n - k]
    y = d.amp(x * 0.7, drive=4.5, tight=90.0, tone=2800.0, scoop=0.1)
    y = filt(y, hi=2800, order=2)
    t = np.arange(n) / SR
    return y * np.minimum(t / 0.012, 1) * np.clip((dur + 0.25 - t) / 0.25, 0, 1)


@voice()
def sad_lead(pitch, dur, bend: float = -1.0):
    """The clean, sad lead floating over the wall: a triangle and a sine, every note bending up into pitch from a
    semitone under (slowly, like a slide guitar), a slow wide vibrato, a soft top."""
    n = n_of(dur + 0.15)
    t = np.arange(n) / SR
    semis = pitch + bend * np.clip(1 - t / 0.16, 0, 1) ** 1.5
    semis = semis + 0.22 * np.sin(2 * np.pi * 4.6 * t) * np.clip((t - 0.2) / 0.3, 0, 1)
    f = hz(semis)
    x = tri4(f, n) * 0.6 + sine(f, n) + 0.15 * sine(f * 2, n)
    x = filt(x, hi=3200)
    return x * adsr(n - n_of(0.15), 0.03, 0.3, 0.85, 0.15)[:n] * 0.7


@voice()
def haze(pitch, dur, notes=(), seed=0):
    """Heat as haze, not aggression: the chord two and three octaves up on soft saws whose pitch shimmers (a slow,
    uneven wobble, like air over a flame), band passed high and swelling."""
    n = n_of(dur)
    t = np.arange(n) / SR
    r = rng("haze", seed)
    out = np.zeros((n, 2))
    for i, mm in enumerate(notes):
        wob = 0.12 * np.sin(2 * np.pi * (0.7 + 0.31 * i) * t + r.random() * 6) + 0.05 * np.sin(2 * np.pi * 5.3 * t)
        out += stereo(saw(hz(mm + wob), n, r.random()), 0.15 + 0.7 * (i % 2))
    out = filt(out, lo=1800, hi=7000) * adsr(n - n_of(0.6), 0.6, 0.2, 0.9, 0.6)[:n, None]
    return out * 0.12


@voice()
def heat_lead(pitch, dur, vib: float = 0.35):
    """Hellfire's lead: a saw and a pulse pushed into the amp, with a wide vibrato like heat bending the air."""
    n = n_of(dur + 0.1)
    f = glide_hz(n, pitch, pitch - 2, tau=0.03, period=0.12, over=0.6, vib=vib, rate=6.2)
    x = saw(f, n) + pulse(f * 1.003, n, 0.3)
    y = filt(drive(filt(x, lo=150) * 4.0, 1.0), hi=4200)
    return y * adsr(n - n_of(0.1), 0.006, 0.2, 0.85, 0.1)[:n]


@voice()
def gloss_lead(pitch, dur, bright: float = 7000.0):
    """Golden Era's lead: a narrow supersaw with a sub-octave pulse; a resonant filter closes after the attack."""
    n = n_of(dur)
    e = adsr(n, 0.004, 0.25, 0.75, 0.18)
    f = hz(pitch)
    body = supersaw(f, len(e), 5, 0.008, (pitch,)) + stereo(pulse(f / 2, len(e), 0.3) * 0.3)
    y = vcf(body, lambda t: 1800 + (bright - 1800) * np.exp(-t / 0.14), q=1.4, poles=2)
    return y * e[:, None]


@voice()
def pluck(pitch, dur, cutoff: float = 4000.0):
    n = n_of(dur)
    e = adsr(n, 0.002, 0.09, 0.25, 0.1)
    f = hz(pitch)
    return vcf(saw(f, len(e)) + 0.5 * saw(f * 1.005, len(e)), lambda t: cutoff * (0.35 + 0.65 * np.exp(-t / 0.06)),
               q=1.6) * e


@voice()
def bell(pitch, dur, index: float = 2.0, ratio: float = 3.01):
    n = n_of(dur)
    t = np.arange(n) / SR
    f = hz(pitch)
    x = np.sin(2 * np.pi * f * t + index * np.exp(-t / 0.25) * np.sin(2 * np.pi * f * ratio * t))
    return x * np.exp(-t / (dur / 4)) * np.minimum(t / 0.003, 1)


@voice()
def glass(pitch, dur):
    return d.glass(pitch, dur)


@voice()
def air_lead(pitch, dur):
    """A far-off lead: a sine and a little triangle with breath, slow attack."""
    n = n_of(dur)
    x = sine(vibrato(hz(pitch), n, 0.004, 4.6, 0.25), n) + 0.25 * tri4(hz(pitch), n)
    br = filt(rng("air", pitch).standard_normal(n), lo=1500, hi=6000) * 0.05
    return (x + br) * adsr(n - n_of(0.25), 0.08, 0.2, 0.8, 0.25)[:n]


@voice()
def chip_pulse(pitch, dur, duty: float = 0.25, pwm: float = 0.0, vib: float = 0.0, grind: bool = False):
    n = n_of(dur)
    f = glide_hz(n, pitch, vib=vib, rate=6.0) if vib else hz(pitch)
    if pwm:
        t = np.arange(n) / SR
        dd = duty + pwm * np.sin(2 * np.pi * 3.0 * t)
        p = np.cumsum(np.full(n, f) if np.ndim(f) == 0 else f) / SR % 1.0
        x = filt(np.where(p < dd, 1.0, -1.0) * 0.5, hi=9000)
    else:
        x = pulse(f, n, duty)
    x = crush(x * adsr(n - n_of(0.02), 0.002, 0.06, 0.75, 0.02)[:n], 5)
    return np.tanh(x * 2) if grind else x


@voice()
def chip_arp(pitch, dur):
    n = n_of(0.05)
    return crush(pulse(hz(pitch), n, 0.25) * perc(n, 0.016, 0.001), 5)


@voice()
def chip_tri(pitch, dur):
    """The night game's soft triangle lead."""
    n = n_of(dur)
    return tri4(vibrato(hz(pitch), n, 0.006, 5, 0.12), n) * adsr(n - n_of(0.04), 0.005, 0.1, 0.8, 0.04)[:n]


@voice()
def epiano(pitch, dur, bark: float = 1.0):
    n = n_of(dur)
    e = adsr(n, 0.002, 0.6, 0.45, 0.25)
    t = np.arange(len(e)) / SR
    f = hz(pitch)
    mod = (1.6 * np.exp(-t / 0.35) + 0.3) * np.sin(2 * np.pi * f * t)
    barkm = bark * 0.8 * np.exp(-t / 0.02) * np.sin(2 * np.pi * f * 14 * t)
    return np.sin(2 * np.pi * f * t + mod + barkm) * (1 + 0.15 * np.sin(2 * np.pi * 4.5 * t)) * e


@voice()
def vibes(pitch, dur):
    n = n_of(dur)
    t = np.arange(n) / SR
    f = hz(pitch)
    x = np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * f * 4 * t) * np.exp(-t / 0.05)
    return x * np.exp(-t / (dur / 3)) * (1 + 0.3 * np.sin(2 * np.pi * 5.2 * t)) * np.minimum(t / 0.002, 1)


@voice()
def crushed_bell(pitch, dur):
    """Zalgo's answer: an FM bell that wobbles off pitch, bit crushed."""
    n = n_of(dur + 0.3)
    t = np.arange(n) / SR
    f = hz(pitch + 0.35 * np.sin(2 * np.pi * 3 * t) * np.linspace(0, 1, n))
    x = np.sin(2 * np.pi * np.cumsum(f) / SR + 2.0 * np.exp(-t / 0.2) * np.sin(2 * np.pi * np.cumsum(f * 3.5) / SR))
    return crush(x * np.exp(-t / 0.5) * np.minimum(t / 0.003, 1), 5, 3)


@voice()
def vox_chop(pitch, dur):
    """A vocal chop: a pulse through an 'ah' vowel, short."""
    n = n_of(min(dur, 0.16))
    return formant(pulse(hz(pitch), n, 0.4), ((800, 1.0), (1150, 0.7), (2900, 0.4)), 0.15) * \
        adsr(n, 0.003, 0.05, 0.6, 0.03)[:n] * 2.2


@voice()
def boss(pitch, dur):
    """The boss-fight ostinato: a driven narrow pulse."""
    n = n_of(dur)
    x = saturate(pulse(hz(pitch), n, 0.25), 3.0) * adsr(n - n_of(0.01), 0.002, 0.05, 0.6, 0.01)[:n]
    return filt(x, hi=5000)


# ------------------------------------------------------------------------------------------------ chords
@voice()
def stab(pitch, dur, notes=(), cutoff: float = 3000.0, voices: int = 7, spread: float = 0.014):
    n = n_of(dur)
    e = adsr(n, 0.003, 0.08, 0.55, 0.06)
    x = sum(supersaw(hz(mm), len(e), voices, spread, (mm,)) for mm in notes) / len(notes) ** 0.5
    return vcf(x, cutoff, q=1.2) * e[:, None]


@voice()
def pad(pitch, dur, notes=(), cutoff: float = 2400.0, a: float = 0.08, r: float = 0.5, spread: float = 0.014):
    n = n_of(dur)
    e = adsr(n, a, 0.3, 0.8, r)
    x = sum(supersaw(hz(mm), len(e), 7, spread, (mm, dur)) for mm in notes) / len(notes) ** 0.5
    return filt(x, hi=cutoff) * e[:, None]


@voice()
def wide_stack(pitch, dur, notes=(), cutoff: float = 6000.0):
    """The drop's widest layer: a 9-voice supersaw per note, spread wide, a Haas offset between the sides."""
    n = n_of(dur)
    e = adsr(n, 0.004, 0.25, 0.7, 0.2)
    x = sum(supersaw(hz(mm), len(e), 9, 0.022, (mm, "wide")) for mm in notes) / len(notes) ** 0.5
    x = filt(x, lo=180, hi=cutoff) * e[:, None]
    k = n_of(0.011)
    x[:, 1] = np.concatenate([np.zeros(k), x[:-k, 1]])
    return x


@voice()
def choir(pitch, dur, notes=()):
    n = n_of(dur)
    cx = sum(saw(vibrato(hz(mm), n, 0.005, 4.6 + 0.3 * i, 0.0), n, 0.2 * i) for i, mm in enumerate(notes))
    return formant(cx, ((650, 1.0), (1080, 0.5), (2650, 0.2)), 0.1) * adsr(n - n_of(0.4), 0.3, 0.4, 0.8, 0.4)[:n]


@voice()
def square_pad(pitch, dur, notes=()):
    n = n_of(dur)
    return filt(sum(pulse(hz(mm), n, 0.5) for mm in notes), hi=1800) * adsr(n - n_of(0.3), 0.2, 0.3, 0.7, 0.3)[:n]


@voice()
def shimmer(pitch, dur, notes=()):
    """A tremolo shimmer of high saws (the beam of light)."""
    n = n_of(dur)
    trem = 1 + 0.3 * np.sin(2 * np.pi * 8 * np.arange(n) / SR)
    sh = filt(sum(saw(hz(mm), n, 0.1 * i) for i, mm in enumerate(notes)), lo=2500, hi=9000) * trem
    return sh * adsr(n - n_of(0.6), 0.8, 0.2, 0.9, 0.6)[:n] * 0.12


@voice()
def string_chord(pitch, dur, notes=()):
    """A clean strummed chord on the string model (the final hit's shimmer)."""
    n = n_of(dur)
    out = np.zeros(n)
    for i, mm in enumerate(notes):
        s = d.string(hz(mm), dur, 0.2, 3.0, 0.2, i)
        out[n_of(0.012 * i):] += s[:n - n_of(0.012 * i)]
    return out * 0.5


# ------------------------------------------------------------------------------------------------ the drop
# Melodic-dubstep voices for the Seven Lions drop (score_mixes.lions). Rates are seconds per cycle and may change
# through a note: `rates` = ((seconds from the note's start, seconds per cycle), ...), each change restarting the
# cycle, so a wobble can go eighths -> eighth triplets -> sixteenths -> sixteenth triplets inside one bar.
RATE = {"4": BEAT, "8": BEAT / 2, "8t": BEAT / 3, "16": BEAT / 4, "16t": BEAT / 6, "32": BEAT / 8}


def _lfo(n: int, rates) -> np.ndarray:
    """0..1, open (1) at the start of every rate segment, closing and opening at that segment's rate."""
    t = np.arange(n) / SR
    starts = np.array([r[0] for r in rates], dtype=float)
    cyc = np.array([r[1] for r in rates], dtype=float)
    idx = np.clip(np.searchsorted(starts, t, side="right") - 1, 0, len(rates) - 1)
    ph = (t - starts[idx]) / cyc[idx]
    return 0.5 + 0.5 * np.cos(2 * np.pi * ph)


@voice()
def wob(pitch, dur, rates=((0.0, BEAT / 2),), dive=0.0, vowels=("o", "a"), seed=0):
    """The talking mid bass: an FM'd saw pair driven hard into a resonant low pass whose cutoff rides a wobble LFO,
    the vowel moving with it (o at rest, a when open), a pitch dive at the tail (`dive` semitones). No sub (the
    sub is its own mono voice). Mono."""
    n = n_of(dur + 0.02)
    t = np.arange(n) / SR
    semis = pitch + dive * np.clip((t - max(dur - 0.3, 0)) / 0.3, 0, 1) ** 2
    f = hz(semis)
    lfo = _lfo(n, rates)
    ph = np.cumsum(f) / SR
    car = np.sin(2 * np.pi * ph + (1.2 + 2.6 * lfo) * np.sin(2 * np.pi * 2 * ph))
    x = np.tanh(1.8 * (0.55 * saw(f, n) + 0.45 * saw(f * 1.009, n, 0.37) + 0.7 * car))
    y = vcf(x, 110 + 4300 * lfo ** 1.7, q=4.5, poles=2, block=16)
    vo, va = d.VOWELS[vowels[0]], d.VOWELS[vowels[1]]
    yo = formant(y, tuple(zip(vo[0], vo[1])), 0.14)
    ya = formant(y, tuple(zip(va[0], va[1])), 0.14)
    y = yo * (1 - lfo) + ya * lfo + 0.35 * y
    y = filt(drive(y * 2.2, 1.0), lo=75)
    e = np.minimum(t / 0.003, 1) * np.clip((dur - t) / 0.012, 0, 1)
    return y * e * 0.6


@voice()
def gated_stack(pitch, dur, notes=(), rates=((0.0, BEAT / 4),), depth=0.85):
    """The drop's wall: a wide supersaw chord stack (9 voices a note, Haas widened) carrying the hook as a melody of
    chords, its volume and its filter gated rhythmically by `rates` (open on each new segment)."""
    n = n_of(dur + 0.03)
    t = np.arange(n) / SR
    lfo = _lfo(n, rates)
    g = np.clip((lfo - 0.25) / 0.5, 0, 1)
    g = np.convolve(g, np.ones(96) / 96, "same")
    ch = tuple(notes) or (pitch,)
    x = sum(supersaw(hz(mm), n, 9, 0.021, (mm, "lions")) * (1.25 if mm == pitch else 0.85) for mm in ch)
    x = x / len(ch) ** 0.5
    x = vcf(x, 1400 + 9500 * g, q=0.9, poles=2, block=32)
    amp = (1 - depth) + depth * g
    e = np.minimum(t / 0.004, 1) * np.clip((dur - t) / 0.02, 0, 1)
    y = filt(x, lo=150) * (amp * e)[:, None]
    k = n_of(0.017)
    y[:, 1] = np.concatenate([np.zeros(k), y[:-k, 1]])
    return y


@voice()
def screech(pitch, dur, seed=0):
    """A metallic FM screech: an inharmonic FM pair (ratio 1.414) whose index rides an eighth-triplet LFO, rising
    two semitones, driven and band passed high. Mono."""
    n = n_of(dur)
    t = np.arange(n) / SR
    f = hz(pitch + 2 * t / max(dur, 1e-3))
    ph = np.cumsum(f) / SR
    idx = 2.5 + 4.0 * (0.5 - 0.5 * np.cos(2 * np.pi * t / RATE["8t"]))
    x = np.sin(2 * np.pi * ph + idx * np.sin(2 * np.pi * ph * 1.414))
    y = filt(drive(x * 3, 1.0), lo=900, hi=9000)
    return y * np.minimum(t / 0.004, 1) * np.clip((dur - t) / 0.015, 0, 1) * 0.5


@voice()
def yoy(pitch, dur):
    """A vocal 'yoy': a saw pair through formants gliding i -> o -> i while the pitch dips and comes back."""
    n = n_of(dur)
    t = np.arange(n) / SR
    f = hz(pitch - 3 * np.sin(np.pi * np.clip(t / max(dur, 1e-3), 0, 1)))
    x = saw(f, n) + 0.7 * saw(f * 1.006, n, 0.3)
    y = d.vowel_track(x, [(0.0, "i"), (dur * 0.4, "o"), (dur * 0.85, "i")]) * 2.6
    y = filt(drive(y, 2.0), lo=120)
    return y * np.minimum(t / 0.004, 1) * np.clip((dur - t) / 0.015, 0, 1) * 0.6


@voice()
def wash(pitch, dur, seed=0):
    """A white-noise wash after a drop's downbeat: two independent noises (wide), high passed, a long fall."""
    n = n_of(dur)
    t = np.arange(n) / SR
    r = rng("wash", seed)
    x = filt(r.standard_normal((n, 2)), lo=2500, order=2)
    return x * (np.exp(-t / (dur / 3)) * np.minimum(t / 0.01, 1))[:, None] * 0.25


@voice()
def pitch_riser(pitch, dur):
    """A pitch riser: a supersaw climbing two octaves (exponentially, faster at the top), opening as it goes."""
    n = n_of(dur)
    t = np.arange(n) / SR
    u = t / dur
    f = hz(pitch + 24 * u ** 1.6)
    x = np.zeros((n, 2))
    r = rng("pitch_riser", pitch)
    for i in range(5):
        k = i / 2 - 1
        sw = saw(f * (1 + 0.01 * k), n, r.random())
        x += stereo(sw, 0.5 + 0.4 * k)
    x = filt(x, lo=300) * (u ** 1.5)[:, None] * 0.35
    return x


@voice()
def rev_hit(pitch, dur, size=1.0):
    """A resampled hit played backwards: an impact and a crash reversed, so it swells into the line it ends on."""
    a = np.asarray(d.impact(size))
    c = np.asarray(d.crash(1.4))
    n = n_of(dur)
    y = np.zeros(n)
    for z, g in ((a, 0.7), (c, 0.5)):
        z = z if z.ndim == 1 else z.mean(axis=1)
        z = z[:n][::-1]
        y[n - len(z):] += z * g
    return stereo(y)


@voice()
def big_snare(pitch, dur, tone=175.0):
    """The half-time snare: a snare and a clap with a long, bright room baked on (2.6 s)."""
    s = np.asarray(d.snare(tone, 0.32, 9500))
    c = np.asarray(d.clap(7))
    m = max(len(s), len(c))
    x = np.zeros(m)
    x[:len(s)] += s
    x[:len(c)] += 0.7 * (c if c.ndim == 1 else c.mean(axis=1))
    x = np.concatenate([x, np.zeros(n_of(2.6))])
    wet = d.reverb(stereo(x), 2.6, 7000, ("big_snare", tone))
    return stereo(x) + 0.55 * wet[:len(x)]


@voice()
def air_sweep(pitch, dur, seed=0):
    """The thread before the drop: air above 6 kHz, a band of noise climbing 6 -> 14 kHz and swelling, wide."""
    n = n_of(dur)
    t = np.arange(n) / SR
    u = t / dur
    r = rng("air_sweep", seed)
    x = r.standard_normal((n, 2))
    y = np.stack([vcf(x[:, i], 6000 * (14000 / 6000) ** u, q=2.0, kind="bp", block=64) for i in range(2)], 1)
    return y * (0.2 + 0.8 * u ** 2)[:, None] * 0.6


# ------------------------------------------------------------------------------------------------ the hooks
# The hook's voices (score_tune.HOOKS `voice`).
@voice()
def bend_lead(pitch, dur, bend=0.0):
    """The trance lead: a wide supersaw with a sub-octave square, gliding UP into its note from `bend` semitones
    under it (a fast, sung bend), vibrato blooming late on long notes, a resonant filter that stays bright."""
    n = n_of(dur + 0.08)
    semis = np.full(n, float(pitch))
    t = np.arange(n) / SR
    if bend:
        semis = pitch + bend * np.clip(1 - t / 0.11, 0, 1) ** 2
    semis = semis + 0.18 * np.sin(2 * np.pi * 5.6 * t) * np.clip((t - 0.35) / 0.3, 0, 1)
    f = hz(semis)
    r = rng("bend_lead", pitch)
    body = np.zeros((n, 2))
    for i in range(7):
        k = i / 3 - 1
        sw = saw(f * (1 + 0.011 * k), n, r.random())
        pan = 0.5 + 0.42 * k
        body[:, 0] += sw * np.cos(pan * np.pi / 2)
        body[:, 1] += sw * np.sin(pan * np.pi / 2)
    body = body / 7 ** 0.5 + stereo(pulse(f / 2, n, 0.5) * 0.25)
    e = adsr(n - n_of(0.08), 0.006, 0.3, 0.85, 0.08)[:n]
    y = vcf(body, lambda tt: 2600 + 4400 * np.exp(-tt / 0.25), q=1.3, poles=2)
    return y * e[:, None]


@voice()
def whistle(pitch, dur, bend=0.0):
    """A whistle: a nearly pure sine that scoops up a little into each note, breath around it, a quick vibrato."""
    n = n_of(dur + 0.05)
    t = np.arange(n) / SR
    semis = pitch - (0.6 + bend) * np.exp(-t / 0.025) + 0.12 * np.sin(2 * np.pi * 6.2 * t) * np.clip((t - 0.12) / 0.1, 0, 1)
    f = hz(semis)
    x = sine(f, n) + 0.06 * sine(f * 2, n)
    br = filt(rng("whistle", pitch).standard_normal(n), lo=hz(pitch) * 0.8, hi=hz(pitch) * 1.4) * 0.12
    e = adsr(n - n_of(0.05), 0.012, 0.08, 0.8, 0.05)[:n]
    return (x + br) * e


@voice()
def stab_hook(pitch, dur, notes=()):
    """The hook as chord stabs: an organ-ish supersaw chord (the hook note on top, chord tones under it), a short
    pluck envelope, a filter that snaps open on each hit."""
    n = n_of(dur + 0.06)
    e = adsr(n - n_of(0.06), 0.002, 0.12, 0.55, 0.06)[:n]
    ch = tuple(notes) or (pitch,)
    x = sum(supersaw(hz(mm), n, 5, 0.009, (mm, "hook")) * (1.3 if mm == pitch else 0.8) for mm in ch) / len(ch) ** 0.5
    x = x + stereo(sine(hz(pitch - 12), n) * 0.35)
    return vcf(x, lambda tt: 1500 + 6000 * np.exp(-tt / 0.07), q=1.5, poles=2) * e[:, None]


# ------------------------------------------------------------------------------------------------ mix effects
def fx_mute(x, ev):
    a, b = n_of(ev["t"]), n_of(ev["t"] + ev["dur"])
    k = n_of(0.004)
    x[a:a + k] *= np.linspace(1, 0, k)[:, None][:len(x[a:a + k])]
    x[a + k:b] = 0
    return x


def fx_thread(x, ev):
    """The thread before a drop: from t for dur, only what is above `lo` (6 kHz) stays (an 8-pole high pass, a 15 ms
    crossfade in), so the lows and mids vanish while the air, the reverb's top and the reversed cymbal ring on."""
    a, b = n_of(ev["t"]), min(n_of(ev["t"] + ev["dur"]), len(x))
    pre = n_of(0.05)
    seg = filt(x[max(a - pre, 0):b], lo=ev.get("lo", 6000.0), order=8)[a - max(a - pre, 0):]
    k = min(n_of(0.015), b - a)
    w = np.ones(b - a)
    w[:k] = np.linspace(0, 1, k)
    x[a:b] = x[a:b] * (1 - w[:, None]) + seg * w[:, None]
    return x


def fx_glitch(x, src, ev):
    """Zalgo's composed edits on the beat grid: one op per beat (see score_mixes.GLITCH)."""
    beat = n_of(ev.get("beat", BEAT))
    a0 = n_of(ev["t"])
    for i, op in ev["plan"]:
        a = a0 + i * beat
        if a + beat > len(x):
            continue
        seg = src[a:a + beat]
        if op in ("stut16", "stut32"):
            out = d.stutter(seg, [S16] * 2 + [S16 / 2] * 2 + [S16 / 4] * 8 if op == "stut32" else [S16])
        elif op == "rep":
            out = src[a - beat:a] if a >= beat else seg
        elif op == "crush":
            out = crush(seg * 1.4, 4, 6) * 0.75
        elif op == "rev":
            h = beat // 2
            out = np.concatenate([seg[:h], declick(np.ascontiguousarray(seg[:h][::-1]), 2)])
        elif op == "gate":
            g = ((np.arange(beat) // n_of(S16 / 2)) % 2 == 0).astype(float)
            g = np.convolve(g, np.ones(96) / 96, "same")
            out = seg * g[:, None]
        elif op == "drop":
            out = seg * 0.0
            out[:n_of(0.12)] = filt(seg[:n_of(0.12)], hi=500) * np.linspace(1, 0, n_of(0.12))[:, None]
        elif op == "late":
            k = n_of(S16)
            out = np.concatenate([np.zeros((k, seg.shape[1])), seg[:-k]]) * 0.9
        elif op == "stop":
            out = d.tape_stop(src, a, beat)
        else:
            continue
        x[a:a + beat] = declick(out, 2)
    return x


def post_vaporwave(x, events):
    """Tape: a constant wow and flutter (zero-mean, so the grid holds), the bar's warbles and stops, a dull top; then
    any notes overdubbed over the tape (they ring clean through its stops)."""
    n = len(x)
    tt = np.arange(n) / SR
    speed = 1 + 0.0045 * np.sin(2 * np.pi * 0.55 * tt) + 0.0012 * np.sin(2 * np.pi * 6.3 * tt)
    y = d.varispeed(x, speed)
    y = filt(y, hi=8000)
    for ev in events:
        if ev.get("fx") not in ("warble", "stop_tape"):
            continue
        a, k = n_of(ev["t"]), n_of(ev["dur"])
        if a + k > n:
            continue
        u = np.arange(k) / k
        seg = d.varispeed(y, 1 - ev.get("depth", 0.06) * np.sin(2 * np.pi * u), a) if ev["fx"] == "warble" else \
            d.tape_stop(y, a, k, ev.get("curve", 1.0))
        y[a:a + k] = declick(seg, 2)
    for ev in events:                       # notes played over the tape, after its moves (they do not slow with it)
        if ev.get("fx") == "overdub":
            v = VOICES[ev["voice"]](ev["pitch"], ev["dur"])
            v = stereo(v, ev.get("pan", 0.5)) if v.ndim == 1 else v
            a = n_of(ev["t"])
            v = v[:max(n - a, 0)] * ev.get("vel", 1.0)
            y[a:a + len(v)] += v
    return y


def post_zalgo(x, events):
    src = x.copy()
    for ev in events:
        if ev.get("fx") == "glitch":
            x = fx_glitch(x, src, ev)
    return x


def post_business(x, events):
    """The hold line: mono, telephone band, a little line noise, the hard cut in starting from zero."""
    mono = filt(x.mean(axis=1), lo=300, hi=3400, order=4)
    mono = np.tanh(mono * 1.6) / 1.6
    mono += filt(rng("line").standard_normal(len(mono)), lo=300, hi=3400) * 0.0015
    mono[:n_of(0.002)] *= np.linspace(0, 1, n_of(0.002))
    return np.stack([mono, mono], axis=1)


def common_post(x, events):
    """Events every mix may leave: hard-stop mutes (after the reverb, so the silence is dead silence) and threads."""
    for ev in events:
        if ev.get("fx") == "mute":
            x = fx_mute(x, ev)
    for ev in events:
        if ev.get("fx") == "thread":
            x = fx_thread(x, ev)
    return x


def chain(post):
    def run(x, events):
        x = x.copy()
        if post:
            x = post(x, events)
        return common_post(x, events)
    return run


# A mix's tape: rendered this much faster and higher on the tape, then played back slower (polyphase resampling), so
# everything in it (drums, attacks, the room) is truly slowed. (up, down) for score_dsp.tape: 44/37 is 3.000
# semitones down; the arrangement writes its notes 3 semitones up, so the riff stays in E.
TAPE = {"vaporwave": (44, 37)}
TAPE_SEMIS = {k: 12 * np.log2(dn / up) for k, (up, dn) in TAPE.items()}

# Hellfire's wall of sound (third pass; score.py --hellfire wall) plays in a bigger, brighter room
HELLFIRE_WALL_SOUND = (chain(None), dict(verb=3.4, tone=4800, wet=0.34, depth=0.3, rel=0.22))

# mix id -> (post, Mix.finish arguments)
SOUND = {
    "coldopen": (chain(None), dict(verb=3.0, tone=6000, wet=0.3, depth=0.0)),
    "intro": (chain(None), dict(verb=4.0, tone=7000, wet=0.4)),
    "golden-era": (chain(None), dict(verb=1.8, tone=6500, wet=0.26, depth=0.75, rel=0.14)),
    "hellfire": (chain(None), dict(verb=2.2, tone=4000, wet=0.22, depth=0.35)),
    "hackerman": (chain(None), dict(verb=1.0, tone=6000, wet=0.18, depth=0.5, echo_delay=0.75 * BEAT, echo_fb=0.4)),
    "hyperborea": (chain(None), dict(verb=7.0, tone=7500, wet=0.55, depth=0.35, echo_delay=1.5 * BEAT, echo_fb=0.5)),
    "vaporwave": (chain(post_vaporwave), dict(verb=2.8, tone=4500, wet=0.34, depth=0.6)),
    "zalgo": (chain(post_zalgo), dict(verb=1.2, tone=5000, wet=0.2, depth=0.6)),
    "business": (chain(post_business), dict(verb=0.8, tone=4000, wet=0.1, depth=0.0)),
}
