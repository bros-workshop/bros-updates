"""The composition and its mixes: one track, every deck a mix of it (see score.py).

One tempo (120 BPM), one key (A minor), one four-bar chord cycle (Am F C G) and one four-bar hook. A mix is a
function that writes ONE bar of the track, given that bar's place in the track (`Bar`): which chord, which bar of the
hook, how far into its section it is and how full the arrangement is. So any bar can be rendered in any mix, which is
what the roulette does: the same bar-by-bar composition continues while the mix changes under it.

Full arrangements: golden-era (the Original Mix), hellfire, hackerman (with the arcade colors), hyperborea,
vaporwave. Treatments: zalgo (a glitch treatment of the hackerman bars) and business (two bars of hold music).
"""
from dataclasses import dataclass, field

import numpy as np

from score_dsp import (BAR, BEAT, S16, SR, Mix, adsr, chip_kick, chip_noise, clap, cowbell, crash, crush, declick,
                       filt, formant, gated_snare, hat, hz, impact, kick, n_of, perc, pulse, reverse_swell, rim, riser, rng,
                       saw, shaker, sine, snare, stereo, supersaw, sweep, tick, tom, tri4, varispeed, vibrato)

# ------------------------------------------------------------------------------------------------ the composition
ROOT = [33, 29, 36, 31]                                                   # A1 F1 C2 G1
TRIAD = [[57, 60, 64], [57, 60, 65], [55, 60, 64], [55, 59, 62]]
SEVENTH = [[57, 60, 64, 67], [53, 57, 60, 64], [55, 59, 60, 64], [55, 59, 62, 64]]
LUSH = [[57, 60, 64, 67, 71], [53, 57, 60, 64, 67], [52, 55, 59, 62, 64], [50, 55, 59, 62, 64]]
# The hook, one list per bar of the cycle: (sixteenth, length in sixteenths, midi). E5..E6; a 3-3-2 call, a run, an
# answer that lands, twice. Bars 1 and 3 share a rhythm, bars 2 and 4 share theirs, so it is singable after one pass.
HOOK = [
    [(0, 3, 81), (3, 3, 84), (6, 2, 88), (8, 2, 86), (10, 2, 84), (12, 2, 83), (14, 2, 84)],
    [(0, 3, 81), (3, 3, 77), (6, 6, 81), (12, 2, 84), (14, 2, 81)],
    [(0, 3, 79), (3, 3, 84), (6, 2, 88), (8, 2, 86), (10, 2, 84), (12, 2, 86), (14, 2, 88)],
    [(0, 3, 86), (3, 3, 83), (6, 6, 79), (12, 2, 83), (14, 2, 79)],
]
SCALE = [9, 11, 0, 2, 4, 5, 7]                                           # A natural minor, pitch classes


def diatonic(m: int, steps: int) -> int:
    """Move a scale note by scale steps (negative: down)."""
    pcs = sorted(SCALE)
    octv, pc = divmod(m, 12)
    i = pcs.index(pc) if pc in pcs else min(range(7), key=lambda j: abs(pcs[j] - pc))
    j = i + steps
    return (octv + j // 7) * 12 + pcs[j % 7]


@dataclass
class Bar:
    t: float                  # bar start inside the section buffer, seconds
    g: int                    # global bar number (1-based, as in shots.json)
    c: int                    # place in the chord cycle and the hook, 0..3
    k: int                    # bar within the section
    n: int                    # section length in bars
    sec: str                  # section id
    solo: bool = False        # a lone bar or a stem: the full arrangement
    color: str = ""           # a phrase color (the arcade's games)
    accents: tuple = ()       # (beat, kind) picture cuts inside this bar to accent: kind "cut" or "hard"
    ring: int = -1            # >= 0: a ring-out bar (0 = the final hit)
    events: list = field(default_factory=list)

    @property
    def last(self) -> bool:
        return self.k == self.n - 1 and not self.solo

    def lvl(self, cuts=(1 / 3, 2 / 3)) -> int:
        """1..3: how full the arrangement is, from the bar's place in its section."""
        if self.solo:
            return 3
        p = self.k / max(self.n, 1)
        return 1 + sum(p >= c for c in cuts)


MUTE_HOOK = False           # set by score_check.py to measure how far the hook stands out of each mix


def hook_notes(b: Bar, shift: int = 0, longest: int = 0):
    """(time, seconds, midi, sixteenth) of this bar's hook notes; `longest`: only notes at least that many sixteenths."""
    if MUTE_HOOK:
        return
    for pos, ln, m in HOOK[b.c]:
        if ln >= longest:
            yield b.t + pos * S16, ln * S16, m + shift, pos


# ------------------------------------------------------------------------------------------------ voices
def pad_chord(notes, sec, cutoff=2200.0, a=0.08, r=0.5, voices=7, spread=0.012):
    n = n_of(sec)
    e = adsr(n, a, 0.3, 0.8, r)
    x = sum(supersaw(hz(m), len(e), voices, spread) for m in notes) / len(notes) ** 0.5
    return filt(x, hi=cutoff) * e[:, None]


def pluck(m, sec=0.22, cutoff=3800.0, duty=0.0):
    n = n_of(sec)
    e = adsr(n, 0.002, 0.09, 0.25, 0.12)
    f = hz(m)
    x = (pulse(f, len(e), duty) if duty else saw(f, len(e))) + 0.5 * saw(f * 1.005, len(e))
    return filt(x, hi=cutoff) * e


def bass(m, sec, drive=1.0, cutoff=700.0):
    n = n_of(sec)
    e = adsr(n, 0.004, 0.12, 0.7, 0.05)
    x = saw(hz(m), len(e)) * 0.7 + sine(hz(m - 12), len(e))
    return np.tanh(filt(x, hi=cutoff) * drive) * e


def sub(m, sec, a=0.01, r=0.2):
    n = n_of(sec)
    e = adsr(n, a, 0.1, 0.9, r)
    return sine(hz(m), len(e)) * e


def bell(m, sec=1.4, index=2.2, ratio=3.01):
    n = n_of(sec)
    t = np.arange(n) / SR
    f = hz(m)
    x = np.sin(2 * np.pi * f * t + index * np.exp(-t / 0.25) * np.sin(2 * np.pi * f * ratio * t))
    return x * np.exp(-t / (sec / 4)) * np.minimum(t / 0.003, 1)


def glass(m, sec=2.0):
    """Struck glass: inharmonic partials, the high ones dying first."""
    n = n_of(sec)
    t = np.arange(n) / SR
    f = hz(m)
    x = sum(g * np.sin(2 * np.pi * f * p * t) * np.exp(-t / (sec / (2 + 3 * i)))
            for i, (p, g) in enumerate(((1, 1.0), (2.0, 0.35), (2.76, 0.3), (5.4, 0.12), (8.93, 0.05))))
    return x * np.minimum(t / 0.002, 1) * 0.7


def gloss_lead(m, sec, bright=6500.0):
    """The house lead: a narrow supersaw with a sub octave pulse and a filter that closes after the attack."""
    n = n_of(sec)
    e = adsr(n, 0.004, 0.25, 0.7, 0.18)
    f = hz(m)
    body = supersaw(f, len(e), 5, 0.007, (m,))
    body += stereo(pulse(f / 2, len(e), 0.35) * 0.3)
    hi, lo = filt(body, hi=bright), filt(body, hi=1600)
    fe = np.exp(-np.arange(len(e)) / SR / 0.12)[:, None]
    return (hi * fe + lo * (1 - fe)) * e[:, None]


def drive_lead(m, sec):
    """Hellfire's lead: a saw and a pulse pushed hard into a tanh, with a delayed vibrato."""
    n = n_of(sec)
    e = adsr(n, 0.006, 0.2, 0.85, 0.12)
    f = vibrato(hz(m), len(e), 0.007, 6.0, 0.15)
    x = saw(f, len(e)) + pulse(f * 1.003, len(e), 0.3)
    return filt(np.tanh(filt(x, lo=120) * 3.5), hi=3800) * e


def epiano(m, sec, bark=1.0):
    """An FM electric piano: a tine that rings, a bark on the attack."""
    n = n_of(sec)
    e = adsr(n, 0.002, 0.6, 0.45, 0.25)
    t = np.arange(len(e)) / SR
    f = hz(m)
    mod = (1.6 * np.exp(-t / 0.35) + 0.3) * np.sin(2 * np.pi * f * t)
    barkm = bark * 0.8 * np.exp(-t / 0.02) * np.sin(2 * np.pi * f * 14 * t)
    x = np.sin(2 * np.pi * f * t + mod + barkm) * (1 + 0.15 * np.sin(2 * np.pi * 4.5 * t))
    return x * e


def sax(m, sec):
    """A synthetic sax-ish line: a saw through a vowel, breathy attack, vibrato."""
    n = n_of(sec)
    e = adsr(n, 0.03, 0.1, 0.85, 0.1)
    f = vibrato(hz(m), len(e), 0.008, 5.0, 0.1)
    x = formant(saw(f, len(e)), ((600, 1.0), (1100, 0.6), (2500, 0.3)), 0.25)
    br = filt(rng("breath", m).standard_normal(len(e)), lo=1500, hi=5000) * 0.05
    return np.tanh((x * 2.5 + br)) * e


def chop(m, sec):
    """A vocal-chop-ish blip: formant-filtered pulse, short."""
    n = n_of(min(sec, 0.16))
    e = adsr(n, 0.003, 0.05, 0.6, 0.03)
    x = formant(pulse(hz(m), len(e), 0.4), ((800, 1.0), (1150, 0.7), (2900, 0.4)), 0.15)
    return x * e * 2.2


def chug(root, sec, drive=5.0):
    """A palm-muted power chord."""
    n = n_of(sec)
    e = adsr(n, 0.002, 0.05, 0.4, 0.03)
    x = sum(saw(hz(m), len(e), 0.1 * i) for i, m in enumerate((root, root + 7, root + 12)))
    return filt(np.tanh(x * drive), hi=1700) * e


def brass(notes, sec):
    """A brass stab: a saw stack whose filter opens on the attack."""
    n = n_of(sec)
    e = adsr(n, 0.012, 0.25, 0.5, 0.25)
    x = sum(saw(hz(m), len(e), 0.13 * i) + saw(hz(m) * 1.004, len(e)) for i, m in enumerate(notes))
    fe = np.exp(-np.arange(len(e)) / SR / 0.09)
    return np.tanh((filt(x, hi=4500) * fe + filt(x, hi=900) * (1 - fe)) * 0.6) * e


def choir(notes, sec):
    n = n_of(sec)
    e = adsr(n, 0.4, 0.5, 0.8, 0.6)
    x = sum(saw(vibrato(hz(m), len(e), 0.004, 4.6 + 0.3 * i, 0.0), len(e), 0.2 * i) for i, m in enumerate(notes))
    return formant(x, ((650, 1.0), (1080, 0.5), (2650, 0.2)), 0.1) * e


def blip(m, sec=0.045, duty=0.25):
    n = n_of(sec)
    return pulse(hz(m), n, duty) * perc(n, sec / 3, 0.001)


def vibes(m, sec=1.0):
    n = n_of(sec)
    t = np.arange(n) / SR
    f = hz(m)
    x = np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * f * 4 * t) * np.exp(-t / 0.05)
    return x * np.exp(-t / (sec / 3)) * (1 + 0.3 * np.sin(2 * np.pi * 5.2 * t)) * np.minimum(t / 0.002, 1)


def snare_roll(m: Mix, t0: float, beats: float = 2.0, gain: float = 0.5, tone: float = 200.0):
    steps = int(beats * 4)
    for i in range(steps):
        m.add(t0 + i * S16, snare(tone, 0.08), gain * (0.3 + 0.7 * (i / steps) ** 1.5), 0.4 + 0.2 * (i % 2), send=0.2)


# ------------------------------------------------------------------------------------------------ golden era
def golden_era(m: Mix, b: Bar) -> None:
    """Golden Era (Original Mix): gloss. Four on the floor, a pumping supersaw pad, rolling offbeat bass, a glass
    sixteenth arp, the hook on the house lead. Builds over its section: plain hook first, then the arp and the
    supersaw lead, then the octave glass and a harmony."""
    if b.ring >= 0:
        if b.ring == 0:
            t = b.t
            m.add(t, impact(1.6), 0.9)
            m.add(t, crash(2.2), 0.45, send=0.5)
            m.add(t, pad_chord([45, 52, 57, 60, 64, 69, 72, 76], 2.2, cutoff=4200, a=0.004, r=2.0), 0.42, send=0.6)
            m.add(t, sub(33, 1.8, 0.002, 1.5), 0.6)
            for i, (mm, d) in enumerate(((81, 0), (88, 0.05), (93, 0.1))):
                m.add(t + d, glass(mm, 3.5), 0.22, 0.3 + 0.2 * i, send=0.7)
        return
    t, root, chord = b.t, ROOT[b.c], SEVENTH[b.c]
    lvl = 3 if b.sec != "golden-era" else b.lvl()
    for i in range(4):
        m.kick(t + i * BEAT, kick(), 0.95)
    for i in (1, 3):
        m.add(t + i * BEAT, clap(), 0.55, send=0.12)
    if lvl >= 2 and b.c == 3:
        m.add(t + 14 * S16, clap(1), 0.35, send=0.12)
    for i in range(16):
        if lvl >= 2 or i % 2 == 0:
            m.add(t + i * S16, hat(0.02 if i % 4 else 0.035), 0.16 if i % 2 else 0.21, 0.62 if i % 4 else 0.45)
    for i in range(4):
        m.add(t + (i + 0.5) * BEAT, hat(0.11, 0.7), 0.13 if lvl >= 2 else 0.08, 0.38)
    pad = pad_chord(TRIAD[b.c] + [TRIAD[b.c][0] + 12], BAR, cutoff=2200 + 1100 * lvl)
    m.add(t, pad, 0.34, pump=True, send=0.2)
    for i in range(8):
        m.add(t + (i + 0.5) * BEAT / 2, bass(root + 12 + (12 if i % 4 == 3 else 0), BEAT / 2 * 0.8, 1.2), 0.42, pump=i % 2 == 0)
    m.add(t, sub(root + 12, BEAT * 0.45), 0.25)
    if lvl >= 2:
        arp = [chord[0] + 24, chord[1] + 24, chord[2] + 24, chord[3] + 24, chord[2] + 24, chord[1] + 24]
        for i in range(16):                                        # above the hook: glass sparkle, not a rival line
            m.add(t + i * S16, pluck(arp[i % 6] + (12 if i % 8 == 7 else 0), 0.14, 7500), 0.085,
                  0.2 + 0.6 * ((i * 5) % 7) / 6, echo=0.25, send=0.12, pump=True)
    for tt, d, mm, pos in hook_notes(b):
        if lvl == 1:
            m.add(tt, pluck(mm, d + 0.05, 4500), 0.28, 0.5, send=0.25, echo=0.2)
            m.add(tt, bell(mm + 12, 0.9), 0.08, 0.55, send=0.3)
        else:
            m.add(tt, gloss_lead(mm, d * 0.92), 0.34, send=0.25, echo=0.22)
            m.add(tt, bell(mm + 12, 0.8), 0.07 if lvl == 2 else 0.11, 0.6, send=0.3)
        if lvl == 3:
            m.add(tt, pluck(diatonic(mm, -2), d * 0.9, 3000), 0.1, 0.35, send=0.2)
    if lvl == 3 and b.k == int(np.ceil(b.n * 2 / 3)) and not b.solo:
        m.add(t, crash(), 0.3, send=0.3)
    if b.last:
        snare_roll(m, t + 2 * BEAT, 2, 0.45)


# ------------------------------------------------------------------------------------------------ hellfire
RIFF = [(0, 0), (1, 0), (3, 0), (4, 0), (5, 0), (7, 12), (8, 0), (10, 1), (11, 0), (12, 0), (13, 0), (14, 3), (15, 1)]


def hellfire(m: Mix, b: Bar) -> None:
    """Hellfire (Final Boss Remix): half-time weight with urgency. A kick-and-big-snare half time over sixteenth
    palm-muted chugs and tight sixteenth hats; brass stabs and a choir; the hook an octave down on a driven lead,
    then doubled up an octave with double kicks for the last stretch; a timpani roll and tom fills."""
    t, root, chord = b.t, ROOT[b.c], TRIAD[b.c]
    lvl = b.lvl((0.2, 0.6))
    for p in (0, 7, 14):
        m.kick(t + p * S16, kick(1.3, 0.5 if p == 0 else 0.35), 1.05 if p == 0 else 0.85)
    if lvl == 3 and b.c in (1, 3):
        for p in (12, 13, 15):
            m.kick(t + p * S16, kick(1.2, 0.18), 0.7)
    m.add(t + 2 * BEAT, snare(165, 0.34), 0.95, send=0.4)
    m.add(t + 2 * BEAT, clap(2), 0.35, send=0.3)
    for i in range(16):
        m.add(t + i * S16, hat(0.015 if i % 2 else 0.03, 0.6), 0.07 + 0.06 * (i % 4 == 2), 0.68)
    for p, off in RIFF:
        m.add(t + p * S16, chug(root + 12 + off, S16 * 0.9), 0.34, 0.3 if p % 2 else 0.7, pump=True)
    m.add(t, sub(root, BEAT * 1.6), 0.5)
    m.add(t + 7 * S16, sub(root, BEAT * 0.4), 0.35)
    m.add(t, brass([c - 12 for c in chord] + [chord[0]], BEAT * (1.2 if lvl == 1 else 0.6)), 0.3, send=0.35)
    if lvl == 1 or b.c == 3:
        m.add(t + 6 * S16, brass([c - 12 for c in chord], S16 * 2), 0.22, send=0.3)
    m.add(t, choir([c - 12 for c in chord], BAR), 0.42 if lvl == 1 else 0.3, send=0.45, pump=True)
    if lvl >= 2:
        for tt, d, mm, pos in hook_notes(b, -12):
            m.add(tt, drive_lead(mm, d * 0.95), 0.2, 0.45, send=0.25, echo=0.12)
            if lvl == 3:
                m.add(tt, drive_lead(mm + 12, d * 0.95), 0.1, 0.6, send=0.3, echo=0.15)
    if b.k == 1 and not b.solo:
        for i in range(8):
            m.add(t + 2 * BEAT + i * S16, tom(70, 0.4), 0.25 + 0.5 * i / 8, 0.5, send=0.3)
    if b.last:
        for i, f in enumerate((180, 160, 140, 120, 105, 90, 80, 70)):
            m.add(t + 2 * BEAT + i * S16, tom(f, 0.3), 0.6, 0.2 + 0.08 * i, send=0.3)


# ------------------------------------------------------------------------------------------------ hackerman
PENTA = [69, 72, 74, 76, 79, 81, 84, 86, 88, 91, 93]


def hackerman(m: Mix, b: Bar) -> None:
    """Hackerman (Sudo Remix): machine music. Console voices (4-bit triangle bass and kick, pulse leads, pitched
    noise drums), thirty-second chip arps, terminal bleeps and keystroke ticks, the hook on a pulse lead. In the
    arcade every two-bar game gets its own color: launcher (menu coin, thin pulse), shatter (staccato octave-up hook
    with ping-pong echo and bonks), grind (double-time drums, low driven hook, power-up run), night (triangle lead,
    swung hats, soft pulse chords)."""
    t, root, chord = b.t, ROOT[b.c], SEVENTH[b.c]
    color = b.color
    lvl = 3 if (b.solo or color) else b.lvl((1 / 3, 1.1))
    r = rng("hack", b.g, color)
    # drums
    kicks = {"grind": range(0, 16, 2), "night": (0, 8)}.get(color, (0, 6, 8, 11))
    for p in kicks:
        m.kick(t + p * S16, chip_kick(), 0.9)
    snares = (4, 12) if color != "night" else (8,)
    for p in snares:
        m.add(t + p * S16, chip_noise(0.07, 9000), 0.55, send=0.1)
        m.add(t + p * S16, snare(240, 0.08), 0.25)
    if color == "grind" and b.k % 2 == 1:
        for p in range(12, 16):
            m.add(t + p * S16 + S16 / 2, chip_noise(0.03, 7000), 0.3)
    for i in range(16):
        sw = S16 / 3 if (color == "night" and i % 2) else 0
        m.add(t + i * S16 + sw, chip_noise(0.012 if i % 4 else 0.025, 22000), 0.17 if i % 2 else 0.24, 0.75 if i % 2 else 0.3)
    # bass
    for i in range(8):
        m.add(t + i * BEAT / 2, tri4(hz(root + 12 * (1 + i % 2)), n_of(BEAT / 2 * 0.85)) * adsr(n_of(BEAT / 2 * 0.85) - n_of(0.02), 0.002, 0.05, 0.9, 0.02), 0.55, pump=True)
    # arps
    arp_gain = 0.15 if lvl == 1 else 0.07
    if color != "night":
        for i in range(32):
            mm = chord[i % 4] + 12 + (12 if (i // 4) % 2 else 0)
            m.add(t + i * S16 / 2, crush(blip(mm, 0.055, 0.25), 5), arp_gain, 0.1 + 0.8 * (i % 2), pump=True)
    else:
        m.add(t, filt(sum(pulse(hz(c), n_of(BAR), 0.5) for c in chord), hi=1800) * adsr(n_of(BAR) - n_of(0.3), 0.2, 0.3, 0.7, 0.3), 0.07, send=0.4)
    # terminal bleeps and keystrokes (the desk, code rain)
    if color in ("", "launcher"):
        for i in range(16):
            if r.random() < (0.45 if color == "" else 0.2):
                m.add(t + i * S16, blip(PENTA[r.integers(len(PENTA))] + 12, 0.035, 0.5), 0.12, r.random(), send=0.1)
            if color == "" and r.random() < 0.5:
                m.add(t + i * S16 + r.random() * 0.02, tick(2500 + 2500 * r.random()), 0.1, r.random())
    # the hook
    if lvl >= 2:
        for tt, d, mm, pos in hook_notes(b, -12 if color == "grind" else (12 if color == "shatter" else 0)):
            if color == "night":
                x = tri4(vibrato(hz(mm), n_of(d), 0.006, 5, 0.12), n_of(d)) * adsr(n_of(d) - n_of(0.04), 0.005, 0.1, 0.8, 0.04)
                m.add(tt, x, 0.42, 0.5, echo=0.45, send=0.3)
            elif color == "shatter":
                m.add(tt, crush(blip(mm, 0.09, 0.5), 5), 0.36, 0.5, echo=0.6, send=0.15)
            else:
                duty = {"launcher": 0.125, "grind": 0.25}.get(color, 0.5)
                n = n_of(d * 0.9)
                x = pulse(vibrato(hz(mm), n, 0.005, 6, 0.12), n, duty) * adsr(n - n_of(0.03), 0.002, 0.08, 0.75, 0.03)
                x = np.tanh(x * 2) if color == "grind" else x
                m.add(tt, crush(x, 6), 0.37, 0.5, echo=0.2, send=0.12)
    # game colors
    if color == "launcher" and b.k % 2 == 0:
        m.add(t, crush(blip(83, 0.08, 0.5), 5), 0.25, 0.6)
        m.add(t + 0.08, crush(blip(88, 0.45, 0.5) * np.exp(-np.arange(n_of(0.45)) / SR / 0.2), 5), 0.25, 0.6, echo=0.3)
    if color == "shatter":
        for i in range(8):
            n = n_of(0.07)
            f = np.geomspace(1200 if i % 2 else 900, 300, n)
            m.add(t + i * BEAT / 2 + S16, sine(f, n) * perc(n, 0.025), 0.2, 0.2 + 0.6 * (i % 2))
        if b.k % 2 == 0:
            m.add(t, filt(rng("shatter", b.g).standard_normal(n_of(0.5)), lo=3000) * perc(n_of(0.5), 0.08), 0.3, send=0.3)
    if color == "grind" and b.k % 2 == 1:
        for i in range(16):
            m.add(t + i * S16, crush(blip(PENTA[i % len(PENTA)] - 12 + 12 * (i // 11), 0.06, 0.25), 5), 0.12, 0.5 + 0.3 * np.sin(i))
    if color == "zalgo":
        m.add(t, filt(sum(saw(hz(root + d), n_of(BAR)) for d in (0, 0.13, -0.11, 12.07)), hi=500) * adsr(n_of(BAR) - n_of(0.05), 0.01, 0.2, 0.8, 0.05), 0.22, pump=True)
        for p in (0, 8):
            m.add(t + p * S16, impact(0.5), 0.35)


# ------------------------------------------------------------------------------------------------ brain freeze
def hyperborea(m: Mix, b: Bar) -> None:
    """Hyperborea (Brainfreeze Remix): cold air, a big hall. A wide slow pad, a sub, wind, glass. The hook first as
    its skeleton (only its long notes, ringing), then whole on glass, then with a breathy low double; a soft
    half-time pulse arrives and leaves. Sparkle hats keep the high bars alive. Picture cuts inside the section are
    accented: a reversed swell and a glass ping for a cut, a boom, a crash and a glass chord for a hard cut."""
    t, root, chord = b.t, ROOT[b.c], SEVENTH[b.c]
    lvl = b.lvl((1 / 3, 2 / 3))
    if not b.solo and b.k >= b.n - 2:
        lvl = 1
    pad = pad_chord([c + 12 for c in chord], BAR, cutoff=5200, a=0.6, r=1.4, spread=0.016)
    u = (np.arange(len(pad)) / SR / (BEAT / 2)) % 1.0                # cold air that breathes in eighths
    pad = pad * (0.72 + 0.28 * np.exp(-u * 3))[:, None]
    m.add(t, pad, 0.26, send=0.7, pump=True)
    m.add(t, sub(root + 12, BAR * 0.95, 0.15, 0.4), 0.42)
    for i in range(8):                                             # a soft low heartbeat, so the low-mid bars breathe
        p = 2 * i + (1 if lvl >= 2 else 0)
        n = n_of(S16 * 1.6)
        x = (sine(hz(root + 24), n) + 0.25 * tri4(hz(root + 24), n)) * adsr(n - n_of(0.05), 0.004, 0.1, 0.5, 0.05)
        m.add(t + p * S16, x, (0.2 if p % 4 else 0.26) * (1 if lvl >= 2 else 0.8), 0.5, send=0.25, pump=True)
    wind = sweep(rng("wind", b.g).standard_normal(n_of(BAR)), 600 if b.k % 2 else 3000, 3000 if b.k % 2 else 600, 1.3)
    m.add(t, stereo(wind, 0.3 + 0.4 * (b.k % 2)), 0.1, send=0.5)
    kicks = {1: (0,), 2: (0, 10), 3: (0, 10)}[lvl]
    for p in kicks:
        m.kick(t + p * S16, kick(0.7, 0.45, 42), 0.75 if p == 0 else 0.5)
    if lvl == 3:
        m.add(t + 2 * BEAT, clap(3), 0.4, send=0.8)
    r = rng("ice", b.g)
    for i in range(16):
        m.add(t + i * S16, hat(0.04 if i % 2 == 0 else 0.015, 0.3), (0.12 if i % 4 == 2 else 0.06) * (1 + 0.3 * (lvl > 1)), 0.2 + 0.6 * r.random(), send=0.08)
    for _ in range(3):
        m.add(t + r.integers(16) * S16, glass(PENTA[r.integers(len(PENTA))] + 24, 1.2), 0.05, r.random(), send=0.8)
    for tt, d, mm, pos in hook_notes(b, 0, 3 if lvl == 1 else 0):
        ring = max(d * 2.5, 1.6) if lvl == 1 else 1.4
        m.add(tt, glass(mm, ring), 0.3, 0.35 + 0.3 * ((pos // 3) % 2), send=0.7, echo=0.25)
        if lvl >= 2:
            n = n_of(d)
            x = sine(vibrato(hz(mm), n, 0.004, 4.5, 0.2), n) * adsr(n - n_of(0.15), 0.06, 0.2, 0.7, 0.15)
            m.add(tt, x, 0.16, 0.5, send=0.6)
        if lvl == 3:
            n = n_of(d)
            fl = (sine(hz(mm - 12), n) + 0.3 * tri4(hz(mm - 12), n)) * adsr(n - n_of(0.12), 0.05, 0.2, 0.8, 0.12)
            fl += filt(rng("flute", mm).standard_normal(len(fl)), lo=2000, hi=6000) * 0.03 * adsr(n - n_of(0.12), 0.02, 0.05, 0.3, 0.12)
            m.add(tt, fl, 0.15, 0.4, send=0.6)
    for beat, kind in b.accents:
        ta = t + beat * BEAT
        if kind == "hard":
            m.add(ta, impact(1.1), 0.6)
            m.add(ta, crash(1.0), 0.3, send=0.6)
            m.add(ta, pad_chord([c + 12 for c in TRIAD[b.c]] + [TRIAD[b.c][0] + 24], 0.5, cutoff=6000, a=0.002, r=1.0), 0.3, send=0.7)
            m.kick(ta, kick(1.0, 0.5, 40), 0.8)
        else:
            m.add(ta - 1.0, reverse_swell(1.0), 0.2)
            m.add(ta, glass(TRIAD[b.c][0] + 24, 2.0), 0.18, 0.5, send=0.8)


# ------------------------------------------------------------------------------------------------ vaporwave
IDEAS = ["groove", "groove", "chop", "fill", "sax", "half", "double", "drop", "groove", "fill"]


def vaporwave(m: Mix, b: Bar) -> None:
    """Vaporwave (ADHD Remix): lush detuned ninth chords on a warbling tape, a gated-reverb snare, slap bass, the hook
    on an FM electric piano a hair behind the beat. It cannot sit still: bar by bar it changes its mind (a vocal-chop
    hook, a tom fill, the hook on a sax, a half-time slump, a double-time cowbell rush, a drop to the chords alone)
    and keeps coming back to the groove. Tape warbles and tape stops are rendered after the bar (`events`)."""
    t, root, chord = b.t, ROOT[b.c], LUSH[b.c]
    idea = "groove" if b.solo else ("fill" if b.last else IDEAS[b.k % len(IDEAS)])
    lazy = 0.014
    # chords
    if idea == "double":
        for p in range(0, 16, 2):
            m.add(t + p * S16, pad_chord(chord, S16 * 1.6, cutoff=3200, a=0.005, r=0.1, voices=5, spread=0.02), 0.3, pump=True, send=0.3)
    else:
        m.add(t, pad_chord(chord, BAR, cutoff=2600, a=0.05, r=0.6, voices=5, spread=0.02), 0.36, pump=True, send=0.45)
    # drums
    kicks = {"half": (0,), "double": (0, 4, 8, 12), "drop": (0,)}.get(idea, (0, 10))
    for p in kicks:
        m.kick(t + p * S16, kick(0.8, 0.5, 42), 0.95)
    snares = {"half": (8,), "drop": (4,), "chop": ()}.get(idea, (4, 12))
    for p in snares:
        m.add(t + p * S16, gated_snare(), 0.55)
    if idea == "chop":
        for p in (4, 12):
            m.add(t + p * S16, clap(4), 0.55, send=0.3)
    hstep = 1 if idea == "double" else 2
    if idea != "drop":
        for i in range(0, 16, hstep):
            m.add(t + i * S16 + (0.02 if i % 4 == 2 else 0), hat(0.03, 0.6), 0.14 if i % 4 == 2 else 0.09, 0.65)
    else:
        for i in range(0, 8, 2):
            m.add(t + i * S16, hat(0.03, 0.6), 0.1, 0.65)
    if idea in ("double", "chop"):
        for p in (2, 6, 10, 14):
            m.add(t + p * S16, cowbell(), 0.22, 0.7)
    if idea == "fill":
        for i, f in enumerate((220, 190, 160, 140, 120, 100)):
            m.add(t + 2 * BEAT + i * S16 * 1.33, gated_snare(f, 0.18), 0.4)
    # slap bass
    pat = [(0, 0), (3, 12), (6, 0), (8, 7), (10, 12), (11, 10), (14, 0)]
    if idea not in ("drop",):
        for p, off in (pat if idea != "half" else pat[::2]):
            n = n_of(S16 * 1.8)
            f = hz(root + 12 + off)
            x = (saw(f, n) * 0.6 + sine(f / 2 if off == 0 else f, n)) * adsr(n - n_of(0.04), 0.002, 0.08, 0.5, 0.04)
            m.add(t + p * S16, filt(np.tanh(x * 1.5), hi=1300 if off < 12 else 2600), 0.5, pump=p % 4 != 0)
    # the hook, changing its mind
    for tt, d, mm, pos in hook_notes(b, 0, 3 if idea == "half" else 0):
        tt += lazy
        if idea in ("groove", "fill", "drop"):
            m.add(tt, epiano(mm - 12, d * 1.1), 0.32, 0.45, send=0.35, echo=0.25)
        elif idea == "double":
            m.add(tt, epiano(mm - 12, d), 0.26, 0.45, send=0.3, echo=0.2)
            m.add(tt, bell(mm + 12, 0.7), 0.08, 0.7, send=0.3)
        elif idea == "chop":
            m.add(tt, chop(mm, d), 0.3, 0.3 + 0.4 * (pos % 2), send=0.25, echo=0.3)
        elif idea == "sax":
            m.add(tt, sax(mm - 12, d * 0.95), 0.22, 0.5, send=0.4)
        elif idea == "half":
            m.add(tt, epiano(mm - 12, d * 1.6), 0.34, 0.45, send=0.45, echo=0.35)
    # tape
    if idea == "half":
        b.events.append(("warble", t + BEAT, 2 * BEAT, 0.06))
    if idea == "fill":
        b.events.append(("stop", t + 3.5 * BEAT, 0.5 * BEAT))
    if idea == "drop":
        b.events.append(("stop", t + 2 * BEAT, 1.0 * BEAT))


def vaporwave_post(x: np.ndarray, events: list) -> np.ndarray:
    """Tape: a constant gentle wow and flutter (zero-mean, so the grid holds), plus the bar's warbles and stops."""
    n = len(x)
    tt = np.arange(n) / SR
    speed = 1 + 0.0025 * np.sin(2 * np.pi * 0.55 * tt) + 0.0008 * np.sin(2 * np.pi * 6.3 * tt)
    pos = np.concatenate([[0.0], np.cumsum(speed[:-1])])
    y = np.stack([np.interp(np.clip(pos, 0, n - 1), np.arange(n), x[:, c]) for c in range(2)], axis=1)
    y = filt(y, hi=9000)
    for ev in events:
        kind, a, d = ev[0], n_of(ev[1]), n_of(ev[2])
        if a + d > n:
            continue
        u = np.arange(d) / d
        if kind == "warble":
            sp = 1 - ev[3] * np.sin(2 * np.pi * u)
            seg = varispeed(y, sp, a)
        else:
            sp = 1 - u
            seg = varispeed(y, sp, a) * np.clip((1 - u) * 6, 0, 1)[:, None]
        y[a:a + d] = declick(seg, 2)
    return y


# ------------------------------------------------------------------------------------------------ zalgo
TEMPLATES = [
    (None, "stut16", None, "stop"),
    (None, "rep", "crush", "drop"),
    ("stut32", None, "rev", "stut16"),
    (None, "gate", "rep", "stop"),
    (None, "crush", "stut16", "drop"),
    ("stut16", "rep", "gate", "stop"),
]


def zalgo(m: Mix, b: Bar) -> None:
    """Zalgo (glitch Remix): a treatment, not its own arrangement. The Hackerman bars (with a detuned low drone and
    sub booms on 1 and 3), then cut up on the beat grid in post: stutters, buffer repeats, bit crush, reverses, a
    gate, octave drops and tape stops, one template per bar, every bar's downbeat kept strong."""
    hackerman(m, Bar(b.t, b.g, b.c, b.k, b.n, b.sec, True, "zalgo"))
    b.events.append(("glitch", b.t, TEMPLATES[(b.g * 5 + 1) % len(TEMPLATES)]))


def zalgo_post(x: np.ndarray, events: list) -> np.ndarray:
    src = x.copy()
    y = x.copy()
    beat = n_of(BEAT)
    for ev in events:
        if ev[0] != "glitch":
            continue
        a0 = n_of(ev[1])
        for i, op in enumerate(ev[2]):
            a = a0 + i * beat
            if op is None or a + beat > len(y):
                continue
            seg = src[a:a + beat]
            if op in ("stut16", "stut32"):
                s = n_of(S16 if op == "stut16" else S16 / 2)
                piece = declick(seg[:s], 1.5)
                out = np.concatenate([piece] * (beat // s + 1))[:beat]
            elif op == "rep":
                out = src[a - beat:a] if a >= beat else seg
            elif op == "crush":
                out = crush(seg * 1.4, 4, 6) * 0.75
            elif op == "rev":
                h = beat // 2
                out = np.concatenate([seg[:h], declick(seg[:h][::-1], 2)])
            elif op == "gate":
                g = ((np.arange(beat) // n_of(S16 / 2)) % 2 == 0).astype(float)
                g = np.convolve(g, np.ones(96) / 96, "same")
                out = seg * g[:, None]
            elif op == "drop":
                out = varispeed(src, np.full(beat, 0.5), a)
            elif op == "stop":
                u = np.arange(beat) / beat
                out = varispeed(src, 1 - u, a) * np.clip((1 - u) * 4, 0, 1)[:, None]
            y[a:a + beat] = declick(out, 2)
    return y


# ------------------------------------------------------------------------------------------------ business
def business(m: Mix, b: Bar) -> None:
    """Business in the Front (Hold Music Mix): the hook as telephone hold music, completely straight. An FM electric
    piano comping seventh chords, the hook on vibes, root-and-fifth bossa bass, a soft drum machine (kick, rim on the
    clave, shaker). The band limit and mono are done in post."""
    t, root, chord = b.t, ROOT[b.c], SEVENTH[b.c]
    for p in (0, 3, 6, 10, 12):
        for i, c in enumerate(chord):
            m.add(t + p * S16 + 0.004 * i, epiano(c, S16 * 1.6, 0.4), 0.12)
    for p, off, d in ((0, 0, 5), (6, 7, 2), (8, 0, 5), (14, 7, 2)):
        n = n_of(d * S16 * 0.9)
        m.add(t + p * S16, sine(hz(root + 24 + off), n) * adsr(n - n_of(0.04), 0.004, 0.1, 0.8, 0.04) + 0.3 * filt(saw(hz(root + 24 + off), n), hi=900) * adsr(n - n_of(0.04), 0.004, 0.1, 0.8, 0.04), 0.4)
    for p in (0, 6, 8, 14):
        m.add(t + p * S16, kick(0.5, 0.2, 60), 0.45)
    for p in ((0, 6, 12) if b.c % 2 == 0 else (4, 8)):
        m.add(t + p * S16, rim(), 0.35)
    for i in range(16):
        m.add(t + i * S16, shaker(1.0 if i % 4 == 2 else 0.6), 0.22)
    for tt, d, mm, pos in hook_notes(b, -12):
        m.add(tt, vibes(mm, d + 0.4), 0.38)


def business_post(x: np.ndarray, events: list) -> np.ndarray:
    mono = x.mean(axis=1)
    mono = filt(mono, lo=300, hi=3400, order=4)
    mono = np.tanh(mono * 1.6) / 1.6
    mono += filt(rng("line").standard_normal(len(mono)), lo=300, hi=3400) * 0.0015
    mono[:n_of(0.002)] *= np.linspace(0, 1, n_of(0.002))               # the hard cut in starts from zero
    return np.stack([mono, mono], axis=1)


# ------------------------------------------------------------------------------------------------ the intro
def intro(m: Mix, b: Bar) -> None:
    """The cold open, no deck yet. First third: a drone on A and boot ticks that drift onto the grid and become hats.
    Second third: a riser builds, kicks and a snare roll swell under it. Last third: a held shimmering chord (Am11
    colors over the A pedal) for the beam through the crystal, a glass arpeggio fanning across the stereo field like
    light through a prism, and a glimpse of the hook's first notes on glass."""
    t = b.t
    third = b.k * 3 // max(b.n, 1)
    span = max(b.n // 3, 1)
    kk = b.k - third * span                               # bar inside the third
    r = rng("intro", b.g)
    if third < 2:
        n = n_of(BAR)
        drone = sine(55.0, n, 0) * 0.8 + filt(saw(55.0 * 1.002, n), hi=200 + 300 * (b.k + 1)) * 0.4 + sine(82.4, n) * 0.25
        m.add(t, declick(drone, 30), 0.32 + 0.06 * b.k, send=0.4)
    if third == 0:
        q = (kk + 0.5) / span                              # 0: free ticks, 1: on the grid
        count = 6 + 6 * kk
        for i in range(count):
            grid = (i * 16 // count) * S16
            free = r.random() * BAR
            tt = free * (1 - q) + grid * q
            if q > 0.6:
                m.add(t + grid, hat(0.02, 0.6), 0.12, r.random())
            else:
                m.add(t + tt, tick(1800 + 3000 * r.random()), 0.22, r.random(), send=0.2)
    elif third == 1:
        if kk == 0:
            m.add(t, riser(BAR * span, ("intro",)), 0.38)
        for i in range(16):
            m.add(t + i * S16, hat(0.02, 0.6), 0.1 + 0.05 * kk, 0.6)
        for i in range(4 if kk == span - 1 else 2):
            m.kick(t + i * BEAT * (1 if kk == span - 1 else 2), filt(np.asarray(kick()), hi=400 + 1200 * kk), 0.5 + 0.3 * kk)
        if kk == span - 1:
            snare_roll(m, t, 4, 0.4)
    else:
        if kk == 0:
            held = BAR * span
            m.add(t, impact(0.8), 0.45)
            m.add(t, pad_chord([45, 64, 67, 71, 74, 76, 79], held, cutoff=6000, a=0.25, r=1.5, spread=0.02), 0.3, send=0.7)
            n = n_of(held)
            trem = 1 + 0.3 * np.sin(2 * np.pi * 8 * np.arange(n) / SR)
            m.add(t, stereo(filt(sum(saw(hz(m_), n, 0.1 * i) for i, m_ in enumerate((88, 91, 95))), lo=2500, hi=9000) * trem * adsr(n - n_of(0.6), 0.8, 0.2, 0.9, 0.6) * 0.15, 0.5), 1.0, send=0.8)
            m.add(t, sub(33, held, 0.2, 1.0), 0.35)
        arp = [96, 93, 91, 88, 86, 84, 81, 79]
        for i in range(16):
            mm = arp[i % 8] - (0 if kk == 0 else 0)
            m.add(t + i * S16, glass(mm, 1.0), 0.06 + 0.04 * kk, (i % 16) / 15, send=0.7)
        hb = Bar(t, b.g, kk % 2 * 2, 0, 1, "intro")      # the hook's first notes, its call bars (cycle bars 1 and 3)
        for tt, d, mm, pos in hook_notes(hb, 0, 3):
            m.add(tt, glass(mm, 2.2), 0.14, 0.5, send=0.8)
        for i in range(8):
            m.add(t + i * BEAT / 2, hat(0.04, 0.4), 0.06 + 0.04 * kk, 0.3 + 0.4 * (i % 2), send=0.3)
        if kk == span - 1:
            m.add(t + 2 * BEAT, tom(70, 0.4), 0.3, send=0.4)


# ------------------------------------------------------------------------------------------------ the table
# id -> (bar function, post function or None, Mix.finish arguments)
MIXES = {
    "intro": (intro, None, dict(verb=3.5, tone=7000, wet=0.4)),
    "golden-era": (golden_era, None, dict(verb=1.8, tone=6500, wet=0.28, depth=0.72)),
    "hellfire": (hellfire, None, dict(verb=2.2, tone=4000, wet=0.3, depth=0.55)),
    "hackerman": (hackerman, None, dict(verb=1.0, tone=6000, wet=0.2, depth=0.5, echo_delay=0.75 * BEAT, echo_fb=0.4)),
    "hyperborea": (hyperborea, None, dict(verb=5.5, tone=8000, wet=0.45, depth=0.35, echo_delay=1.5 * BEAT, echo_fb=0.5)),
    "vaporwave": (vaporwave, vaporwave_post, dict(verb=2.6, tone=5000, wet=0.32, depth=0.6)),
    "zalgo": (zalgo, zalgo_post, dict(verb=1.2, tone=5000, wet=0.2, depth=0.55)),
    "business": (business, business_post, dict(verb=0.8, tone=4000, wet=0.1, depth=0.0)),
}
FULL = ["golden-era", "hellfire", "hackerman", "hyperborea", "vaporwave"]
TREATMENTS = ["zalgo", "business"]
# Mixes that accent picture cuts themselves; the master adds a light accent for the others.
SELF_ACCENT = {"hyperborea", "intro"}
