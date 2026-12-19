#!/usr/bin/env python3
"""Render Bruddy's original PCM assets. Build only: NumPy and FFmpeg."""

import argparse
import subprocess
from pathlib import Path

import numpy as np

from measure import measure
from bruddy_foley import LEVELS, PREVIEWS, SHIPPING_LEVEL

RATE = 24000
TAKES = 3
SEED = 120205

# Each gesture is a timed sequence of material contacts or strokes. Times here
# shape the recording itself. The animation triggers it by event name.
RECIPES = {
    "step-floor": (.105, -39, [(0, "felt", .065, 1), (.012, "cloth", .068, .18)]),
    "step-ledge": (.106, -38, [(0, "wood", .076, .7), (.008, "felt", .075, .55)]),
    "bounce": (.166, -37, [(0, "rubber", .10, .7), (.064, "felt", .075, .39)]),
    "land-soft": (.174, -36, [(0, "felt", .111, 1), (.027, "cloth", .106, .16)]),
    "land-edge": (.183, -35.5, [(0, "wood", .093, .58), (.009, "rubber", .15, .59)]),
    "slide": (.385, -39, [(0, "grain", .37, .65), (.24, "cloth", .13, .25)]),
    "jump": (.152, -38, [(0, "felt", .058, .50), (.026, "air", .111, .7)]),
    "ledge-catch": (.173, -36, [(0, "wood", .07, .85), (.025, "felt", .09, .75)]),
    "mantle": (.265, -38, [(0, "cloth", .184, .85), (.103, "wood", .067, .36),
                           (.165, "felt", .087, .51)]),
    "sit": (.220, -38, [(0, "cloth", .135, .68), (.062, "felt", .12, .8)]),
    "stand": (.180, -40, [(0, "cloth", .159, .78), (.067, "felt", .084, .42)]),
    "board-push": (.225, -37, [(0, "felt", .09, .8), (.049, "grain", .161, .65)]),
    "board-scrape": (.291, -36, [(0, "grain", .274, .85), (.024, "wood", .09, .24)]),
    "board-stop": (.228, -37, [(0, "grain", .128, .45), (.108, "rubber", .098, .7),
                               (.147, "wood", .078, .28)]),
    "sack-kick": (.137, -37, [(0, "sack", .102, .90), (.011, "cloth", .096, .45)]),
    "sack-catch": (.158, -39, [(0, "cloth", .122, .7), (.025, "sack", .104, .5)]),
    "sack-drop": (.244, -37, [(0, "sack", .103, 1), (.076, "felt", .075, .41),
                              (.140, "cloth", .095, .25)]),
    "ladder-out": (.318, -36, [(0, "cloth", .16, .55), (.087, "wood", .106, .76),
                              (.186, "wood", .105, .51)]),
    "ladder-away": (.264, -38, [(0, "wood", .094, .59), (.071, "wood", .074, .4),
                               (.105, "cloth", .152, .7)]),
    "umbrella-out": (.411, -37, [(0, "cloth", .153, .53), (.065, "paper", .301, .9),
                                (.241, "wood", .131, .30)]),
    "umbrella-away": (.313, -39, [(0, "paper", .209, .81), (.126, "wood", .092, .37),
                                 (.193, "cloth", .106, .52)]),
    "pocket-out": (.235, -39, [(0, "cloth", .212, .9), (.091, "sack", .105, .31)]),
    "pocket-away": (.208, -40, [(0, "sack", .075, .35), (.026, "cloth", .17, .88)]),
    "phone-out": (.236, -39, [(0, "cloth", .19, .8), (.087, "shell", .08, .38)]),
    "phone-away": (.202, -40, [(0, "shell", .068, .40), (.026, "cloth", .16, .74)]),
    "phone-type": (.243, -40, [(0, "shell", .066, .48), (.076, "shell", .068, .41),
                              (.162, "shell", .074, .30)]),
    "board-out": (.276, -37, [(0, "cloth", .163, .60), (.081, "wood", .125, .88),
                             (.157, "rubber", .105, .26)]),
    "board-away": (.247, -38, [(0, "wood", .114, .66), (.074, "cloth", .153, .7)]),
    "fold-out": (.243, -39, [(0, "paper", .127, .59), (.025, "air", .203, .73)]),
    "fold-in": (.251, -40, [(0, "air", .221, .66), (.084, "paper", .124, .47)]),
    "wall-walk": (.121, -40, [(0, "felt", .083, .65), (.013, "air", .099, .34)]),
    "float": (.492, -40, [(0, "air", .473, .79), (.102, "cloth", .24, .30)]),
    "warm-hands": (.413, -40, [(0, "cloth", .17, .68), (.143, "cloth", .226, .6)]),
    "petal-catch": (.213, -40, [(0, "paper", .169, .58), (.032, "felt", .089, .29)]),
}

# Pass two replaces hard contact attacks with close fabric and padded contact.
# Mantle and phone assets describe one contact. The animation controls spacing.
SECOND_PASS = {
    "step-floor": (.126, -40.5, [(0, "pad", .103, .52), (.007, "nap", .108, .55)]),
    "step-ledge": (.128, -39, [(0, "pad", .087, .57), (.008, "seam", .111, .54)]),
    "bounce": (.217, -38, [(0, "pad", .084, .58), (.042, "elastic", .157, .73)]),
    "land-soft": (.269, -36.5, [(0, "pad", .147, .76), (.034, "nap", .221, .53)]),
    "land-edge": (.204, -36, [(0, "pad", .097, .66), (.024, "elastic", .173, .60)]),
    "jump": (.195, -38, [(0, "felt", .058, .50), (.026, "air", .111, .70),
                         (.064, "lift", .128, .22)]),
    "ledge-catch": (.174, -40, [(0, "pad", .078, .48), (.008, "seam", .155, .69)]),
    "mantle": (.29, -38.5, [(0, "nap", .266, .62), (.049, "seam", .218, .48)]),
    "sit": (.237, -38, [(0, "nap", .161, .70), (.056, "pad", .149, .62)]),
    "stand": (.216, -40, [(0, "seam", .197, .69), (.031, "nap", .159, .59)]),
    "board-push": (.218, -39, [(0, "pad", .099, .45), (.032, "suede", .172, .68)]),
    "board-stop": (.306, -37, [(0, "grain", .184, .43), (.133, "elastic", .157, .54),
                               (.182, "wood", .096, .22)]),
    "board-away": (.328, -38, [(0, "wood", .113, .63), (.079, "nap", .241, .73)]),
    "sack-kick": (.143, -37.5, [(0, "filled-cloth", .119, .81), (.012, "nap", .099, .41)]),
    "sack-catch": (.162, -39, [(0, "nap", .124, .61), (.018, "filled-cloth", .125, .66)]),
    "sack-drop": (.159, -38, [(0, "filled-cloth", .104, .87), (.066, "pad", .078, .34)]),
    "pocket-out": (.247, -39, [(0, "seam", .208, .78), (.086, "nap", .139, .43)]),
    "phone-type": (.074, -40, [(0, "pad", .043, .58), (.003, "finger", .062, .45)]),
    "wall-walk": (.130, -41, [(0, "pad", .091, .55), (.011, "nap", .109, .38)]),
    "petal-catch": (.224, -40, [(0, "leaf", .195, .65), (.034, "nap", .129, .35)]),
}
RECIPES.update(SECOND_PASS)

# Pass three answers the second review. The sack and the bounce change material,
# the ledge step is longer and lower, and the float is a short lift that hands
# over to the looping bed in "float-bed".
THIRD_PASS = {
    "step-floor": (.126, -41.5, [(0, "pad", .103, .52), (.007, "nap", .108, .55)]),
    "step-ledge": (.196, -39.5, [(0, "pad", .128, .66), (.010, "scuff", .172, .46)]),
    "bounce": (.236, -38, [(0, "squash", .092, .74), (.030, "rebound", .196, .74)]),
    "sack-kick": (.156, -38, [(0, "thud", .064, .70), (.006, "linen", .094, .56),
                              (.016, "beans", .132, .54)]),
    "sack-drop": (.224, -38.5, [(0, "thud", .072, .58), (.005, "beans", .210, .72),
                                (.014, "linen", .112, .40)]),
    "float": (.300, -41.5, [(0, "air", .292, .80), (.024, "lift", .236, .28)]),
}
RECIPES.update(THIRD_PASS)

# Pass four answers the third review. The floor step is rounder and 1.5 dB
# quieter, the petal is almost nothing, the float and its bed are 1.5 dB softer,
# and the owner's sticky-plop idea is the wall walk. Cue names keep their seeds,
# so the takes he named best stay the anchors.
FOURTH_PASS = {
    "step-floor": (.126, -43, [(0, "pad", .103, .52), (.007, "nap", .108, .55)]),
    "petal-catch": (.150, -49.5, [(0, "leaf", .120, .70), (.030, "nap", .090, .18)]),
    "float": (.300, -43, [(0, "air", .292, .80), (.024, "lift", .236, .28)]),
    "wall-walk": (.128, -41, [(0, "tack", .034, .40), (.007, "plop", .112, .86)]),
}
RECIPES.update(FOURTH_PASS)
# Other characters of a cue, rendered for a choice and kept out of the bank.
# The wall walk the owner loved before the plop is still here, beside it.
ALTERNATES = {
    ("wall-walk", "previous"): (.130, -41, [(0, "pad", .091, .55), (.011, "nap", .109, .38)]),
}
# A cue keeps the seed it was first heard with when its recipe changes hands.
SEED_NAMES = {("wall-walk", ""): "wall-walksticky-plop", ("wall-walk", "previous"): "wall-walk"}
# Attack time, corner and depth of the upper-mid shelf for cues heard as sharp.
SOFTEN = {"step-floor": (.042, 780, 11), "step-ledge": (.014, 820, 9),
          "mantle": (.022, 920, 8), "petal-catch": (.040, 1100, 8)}
# A soft high-shelf cut (corner Hz, dB) so a very quiet cue is touch, not hiss.
TILT = {"petal-catch": (1200, 6)}
PITCH = {"step-ledge": 2**(-3/12), "petal-catch": 2**(-2/12)}
TONE = {"step-ledge": .35, "petal-catch": 0}   # share of the ringing modes kept
# How hard the production-time peak rounding bites. Smaller is rounder.
CRUSH = {"step-floor": 1.8}
# Onset ramp scale per take, so the most frequent cue never starts the same way twice.
ATTACK_TAKES = {"step-floor": (1.0, 1.15, 1.3)}
BED = "float-bed"
CHANGED = frozenset((*FOURTH_PASS, BED))
# Changed exactly as the owner asked, so his answers about them still stand.
APPLIED_AS_ASKED = frozenset(("float", BED, "wall-walk"))
# Cues meant to sit far below the rest of the bank.
QUIET = {"petal-catch": -52}
# The whole bank sits 14 dB above the first two passes so the default level
# needs no gain above Boombox's master. Recipe targets keep their old scale.
BANK_LIFT = 14
REPEAT_CUES = {"step-floor", "step-ledge", "mantle", "phone-type", "wall-walk", "board-push"}

# Noise band, modal frequencies, decay time, contact/noise balance.
MATERIALS = {
    "felt": (180, 1800, (143, 280, 519), .021, .68),
    "wood": (240, 3250, (337, 613, 1143, 1771), .019, .39),
    "rubber": (145, 1700, (226, 357, 622), .040, .56),
    "cloth": (290, 2400, (413, 883), .012, .92),
    "air": (310, 1990, (270, 519), .038, .98),
    "grain": (290, 3200, (522, 991, 1485), .016, .91),
    "sack": (190, 2300, (194, 386, 672), .015, .79),
    "paper": (740, 3800, (680, 1433), .011, .96),
    "shell": (480, 2920, (640, 941, 1381), .010, .60),
    "pad": (335, 1120, (323, 641), .028, .85),
    "nap": (470, 1340, (462, 730), .023, .975),
    "seam": (540, 1590, (509, 886), .018, .965),
    "elastic": (330, 1110, (317, 501, 734), .051, .69),
    "lift": (520, 1600, (430, 636, 830), .043, .93),
    "suede": (355, 1520, (394, 710), .027, .94),
    "filled-cloth": (475, 1580, (363, 610, 855), .023, .90),
    "finger": (510, 1320, (577, 837), .012, .76),
    "leaf": (940, 2400, (688, 1100), .014, .99),
    "scuff": (540, 1590, (509, 886), .018, .965),
}

STROKES = {"air", "cloth", "grain", "paper", "nap", "seam", "suede", "leaf", "lift", "scuff"}
GRANULAR = {"thud", "linen", "beans", "squash", "rebound", "tack", "plop"}


def noise(rng, count, low, high):
    hz = np.fft.rfftfreq(count, 1 / RATE)
    profile = (hz / np.maximum(low, hz)) ** 2 / (1 + (hz / high) ** 4)
    signal = np.fft.irfft(np.fft.rfft(rng.standard_normal(count)) * profile, n=count)
    return signal / max(signal.std(), 1e-8)


def swell(count, attack, decay):
    t = np.arange(count) / RATE
    return (1-np.exp(-t/attack)) * np.exp(-t/decay)


def lobes(rng, count, points, low=.35):
    """Uneven pressure: a handful of random levels joined smoothly."""
    marks = rng.uniform(low, 1, points)
    x = np.linspace(0, points-1, count)
    i = np.minimum(x.astype(int), points-2)
    u = x - i
    return marks[i] + (marks[i+1]-marks[i]) * (3*u*u - 2*u**3)


def granular(rng, material, duration, pitch):
    """Soft bodies built from noise alone: no ringing mode, nothing periodic."""
    count = round(duration * RATE)
    t = np.arange(count) / RATE
    if material == "thud":
        # The weight of a small filled bag meeting a foot or the floor.
        return noise(rng, count, 300*pitch, 640*pitch) * swell(count, .011, .018)
    if material == "linen":
        # Coarse weave folding once. Two uneven presses, not a hiss.
        return (noise(rng, count, 520*pitch, 1500*pitch) * lobes(rng, count, 5)
                * (1-np.exp(-t/.009)) * np.sin(np.pi*t/duration)**.8 * np.exp(-t/.040))
    if material == "beans":
        # A few dry beans knocking each other through the cloth, crowded at the
        # contact and thinning as the bag stops moving.
        sound = np.zeros(count)
        for at in np.sort(np.minimum(rng.exponential(duration*.24, 11), rng.uniform(.45, .70, 11)*duration)):
            start = round(at * RATE)
            length = round(rng.uniform(.006, .013) * RATE)
            if start + length >= count:
                continue
            center = rng.uniform(540, 1150) * pitch
            grain = noise(rng, length, center*.72, center*1.25) * swell(length, .0020, rng.uniform(.0018, .0034))
            sound[start:start+length] += grain * rng.uniform(.35, 1) * np.exp(-at/(duration*.42))
        return sound
    if material in {"squash", "rebound"}:
        # A padded body gives, then springs back. The pitch dips with the
        # squeeze and rises on the release. Breath and friction blur the tone.
        if material == "squash":
            return noise(rng, count, 320*pitch, 820*pitch) * swell(count, .006, .026)
        glide = 372*pitch * (.80 + .50*(1-np.exp(-t/.052)))
        wobble = 1 + .018*np.sin(2*np.pi*23*t + rng.uniform(0, 6.28))
        phase = 2*np.pi*np.cumsum(glide*wobble)/RATE
        skin = .5 + .5*lobes(rng, count, 7, .1)
        tone = (np.sin(phase) + .22*np.sin(1.5*phase + 1.1)) * skin
        air = noise(rng, count, 360*pitch, 980*pitch)
        return (.50*tone + .64*air) * swell(count, .012, .050)
    if material == "tack":
        # The sole touches and sticks.
        return noise(rng, count, 560*pitch, 1450*pitch) * swell(count, .003, .007)
    # "plop": a small wet pocket closing under the foot, pitch rising as it shuts.
    glide = 410*pitch * (1 + .92*(1-np.exp(-t/.030)))
    phase = 2*np.pi*np.cumsum(glide)/RATE
    wet = noise(rng, count, 420*pitch, 1250*pitch) * lobes(rng, count, 6, .2)
    return (.76*np.sin(phase)*(.72+.28*lobes(rng, count, 5, .2)) + .34*wet) * swell(count, .007, .024)


def tilt(sound, corner, depth):
    """A gentle high-shelf cut: `depth` dB off by two octaves above the corner."""
    hz = np.fft.rfftfreq(len(sound), 1 / RATE)
    octave = np.clip(np.log2(np.maximum(hz, 1) / corner) / 1.5, 0, 1)
    shelf = 10 ** (-depth * (3*octave**2 - 2*octave**3) / 20)
    return np.fft.irfft(np.fft.rfft(sound) * shelf, n=len(sound))


def soften(sound, attack, corner, depth):
    """Round the onset and lower the upper mids. The body under the corner stays."""
    hz = np.fft.rfftfreq(len(sound), 1 / RATE)
    octave = np.clip(np.log2(np.maximum(hz, 1) / corner), 0, 1)
    shelf = 10 ** (-depth * (3*octave**2 - 2*octave**3) / 20)
    sound = np.fft.irfft(np.fft.rfft(sound) * shelf, n=len(sound))
    ramp = min(round(attack * RATE), len(sound))
    sound[:ramp] *= np.sin(np.linspace(0, np.pi/2, ramp)) ** 2
    return sound


def contact(rng, material, duration, pitch, character, tone=1.):
    if material in GRANULAR:
        sound = granular(rng, material, duration, pitch)
        start = min(round(.003 * RATE), len(sound))
        end = min(round(.015 * RATE), len(sound))
        sound[:start] *= np.linspace(0, 1, start)
        sound[-end:] *= np.linspace(1, 0, end)
        return sound / max(sound.std(), 1e-8) * .30
    lo, hi, modes, decay, grit = MATERIALS[material]
    if material == "sack" and character == "sewn-linen":
        lo, hi, decay, grit = 440, 2050, .010, .93
    count = round(duration * RATE)
    t = np.arange(count) / RATE
    sound = noise(rng, count, lo * pitch, hi * pitch)
    if material == "filled-cloth":
        # Sewn linen supplies the outer swish, the beans a quieter second layer.
        linen = noise(rng, count, 540*pitch, 1570*pitch)
        beans = noise(rng, count, 320*pitch, 1010*pitch)
        sound = .72*linen + .28*beans*(.72+.28*np.sin(2*np.pi*(31*t+90*t*t)))

    if material in STROKES:
        # Irregular pressure as fabric or a board scrubs across the surface.
        control = np.interp(t, np.linspace(0, duration, 8), rng.uniform(.48, 1.14, 8))
        stroke = np.sin(np.pi * t / duration) ** (1.1 if material == "air" else .64)
        if material == "scuff":
            # A seam dragged by a foot that has already landed: most of it comes early.
            stroke *= np.exp(-t / (duration * .38))
        sound *= control * stroke
    else:
        envelope = np.exp(-t / (decay * .50))
        if material in {"pad", "elastic", "filled-cloth", "finger"}:
            envelope *= 1-np.exp(-t/.010)
        sound *= envelope
    sound *= grit
    for i, mode in enumerate(modes):
        # Inharmonic modes with the higher ones dying first. The rubber pitch
        # droops as the little spring relaxes.
        phase = t
        if material in {"rubber", "elastic"}:
            phase = .78*t + .005*(1-np.exp(-t/.022))
        elif material == "lift":
            phase = .70*t + .30*t*t/duration
        sound += tone * ((1 - grit) / (1 + i*.67)) * np.sin(2 * np.pi * mode * pitch * phase) * \
            np.exp(-t / (decay / (1 + i*.32)))
    start = min(round(.003 * RATE), count)
    end = min(round(.015 * RATE), count)
    sound[:start] *= np.linspace(0, 1, start)
    sound[-end:] *= np.linspace(1, 0, end)
    return sound


ROLLS = {
    "urethane": (120, 2280, .71, 1.36),
    "wood-deck": (206, 2850, .84, 1.27),
    "soft-rubber": (92, 1670, .52, 1.47),
}


def roll(rng, character):
    if character == "owner-blend":
        return (.56*roll_texture(rng, "soft-rubber", 1.36)
                + .44*roll_texture(rng, "wood-deck", 1.36)
                + .27*noise(rng, round(RATE*1.36), 550, 1450))
    return roll_texture(rng, character, ROLLS[character][-1])


def roll_texture(rng, character, duration):
    lo, hi, texture, _ = ROLLS[character]
    count = round(RATE * duration)
    t = np.arange(count) / count
    shimmer = noise(rng, count, lo * 2.7, hi)  # periodic FFT texture
    body = noise(rng, count, lo, lo * 3.3)
    # Integer cycles and smooth envelopes give continuous seam slope and
    # uneven wheel chatter. The emitter replays a changing span of this road.
    track = 1 + .12*np.sin(2*np.pi*7*t) + .07*np.cos(2*np.pi*13*t)
    chatter = (.74 + .26*np.sin(2*np.pi*(23*t + .16*np.sin(2*np.pi*5*t)))) ** 2
    return .57*body*track + texture*shimmer*chatter


def drift_bed(rng):
    """One seamless, even period of the air a floating body moves through."""
    count = round(RATE * 1.8)
    t = np.arange(count) / count
    air = noise(rng, count, 380, 1500)
    cloth = noise(rng, count, 560, 1250)
    # Whole cycles keep the join silent. Unequal ones keep the loop from ticking.
    breath = 1 + .05*np.sin(2*np.pi*2*t + rng.uniform(0, 6.28)) + .03*np.cos(2*np.pi*5*t)
    flutter = (.84 + .16*np.sin(2*np.pi*(7*t + .21*np.sin(2*np.pi*3*t)))) ** 2
    return .80*air*breath + .34*cloth*flutter


def synth(name, take, character=""):
    key = SEED_NAMES.get((name, character), name + character)
    seed = SEED + sum((i + 1) * byte for i, byte in enumerate(key.encode()))
    rng = np.random.default_rng(seed + 109 * take)
    if name == "board-roll":
        return roll(rng, character or "owner-blend"), -36.8 + (-.35, 0, .35)[take]
    if name == BED:
        return drift_bed(rng), -40 + (-.3, 0, .3)[take]
    duration, target, layers = ALTERNATES.get((name, character)) or RECIPES[name]
    sound = np.zeros(round(duration*RATE))
    cents = (-115, 0, 83) if name in REPEAT_CUES else (-24, 0, 31)
    pitch = 2**(cents[take]/1200) * rng.uniform(.994, 1.006) * PITCH.get(name, 1)
    for at, material, span, gain in layers:
        if at:
            at = max(0, at + rng.uniform(-.003, .003))
        start = round(at * RATE)
        if name in REPEAT_CUES:
            span *= (.82, 1., 1.04)[take]
            gain *= (.86, 1.06, 1.15)[take] if material in STROKES else (1.16, 1., .84)[take]
        layer = contact(rng, material, span, pitch, character, TONE.get(name, 1))
        count = min(len(layer), len(sound)-start)
        sound[start:start+count] += layer[:count] * gain * rng.uniform(.90, 1.10)
    if name == "float":
        # The lift ends as the bed takes over at the authored cruise marker.
        sound[-1680:] *= np.linspace(1, 0, 1680)
    if name in SOFTEN and not character:
        attack, *rest = SOFTEN[name]
        sound = soften(sound, attack * ATTACK_TAKES.get(name, (1, 1, 1))[take], *rest)
    if name in TILT:
        sound = tilt(sound, *TILT[name])
    return sound, target + (-.48, 0, .43)[take]


def write(path, samples):
    import wave
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        wav.writeframes(np.rint(np.clip(samples, -.999, .999) * 32767).astype("<i2").tobytes())


def normalize(path, samples, target, crush=3.4):
    # Keep contact peaks rounded before measuring gain. This acts during
    # production only and leaves the finished PCM entirely linear at playback.
    rms = np.sqrt(np.mean(samples**2))
    if not rms:
        raise ValueError("The take is silent.")
    samples = np.tanh(samples/(crush*rms))
    samples *= .1 / max(abs(samples))
    write(path, samples)
    loudness, peak = measure(path, len(samples) / RATE)
    gain = min(target-loudness, -17-peak) + BANK_LIFT
    write(path, samples * 10**(gain/20))


def render(path, name, take, character=""):
    normalize(path, *synth(name, take, character), crush=CRUSH.get(name, 3.4))


def prepare_recording(path, name, raw):
    """Convert a locally approved take to the same PCM and gain as the bank."""
    pcm = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(raw), "-ac", "1", "-ar", str(RATE),
         "-af", "highpass=f=70,lowpass=f=4400", "-t", "15", "-f", "s16le", "-"],
        capture_output=True, check=True).stdout
    samples = np.frombuffer(pcm, dtype="<i2").astype(float)/32768
    if len(samples) < .03 * RATE or np.max(abs(samples)) < .002:
        raise ValueError("The take is empty or too quiet.")
    if name == "board-roll":
        if len(samples) < 2 * RATE:
            raise ValueError("Record at least two seconds of steady rolling.")
        length = round(ROLLS["urethane"][-1] * RATE)
        blend = int(.125 * RATE)
        start = (len(samples)-length-blend)//2
        cut = samples[start:start+length+blend]
        u = np.linspace(0, 1, blend)
        seam = cut[-blend:] * (1-u) + cut[:blend] * u
        samples = np.concatenate((seam, cut[blend:-blend]))
        target = -36.8
    else:
        planned, target, _ = RECIPES[name]
        peaks = np.flatnonzero(abs(samples) > max(.001, np.max(abs(samples)) * .035))
        lead, tail = int(.003*RATE), int(.015*RATE)
        samples = samples[max(0, peaks[0]-lead):peaks[-1]+tail+1]
        if len(samples) > (planned + .070) * RATE:
            raise ValueError(f"Keep that gesture to about {planned:.2f} seconds after trimming.")
        samples[:lead] *= np.linspace(0, 1, lead)
        tail = min(tail, len(samples))
        samples[-tail:] *= np.linspace(1, 0, tail)
    normalize(path, samples, target)


def write_waveforms(assets, out):
    """Use the actual preview take and relative setting level for each card."""
    import wave
    from PIL import Image, ImageDraw

    out.mkdir(parents=True, exist_ok=True)
    cards = {level.replace(" ", "-"): (PREVIEWS["bruddy-level"], gain) for level, gain in LEVELS.items() if gain}
    cards.update({key.removeprefix("bruddy-"): (cue, LEVELS[SHIPPING_LEVEL])
                  for key, cue in PREVIEWS.items() if key != "bruddy-level"})
    for label, (cue, gain) in cards.items():
        with wave.open(str(assets / f"{cue}-2.wav"), "rb") as source:
            samples = np.frombuffer(source.readframes(source.getnframes()), "<i2").astype(float)
        image = Image.new("RGB", (288, 76), "#201c2b")
        draw = ImageDraw.Draw(image)
        draw.line((12, 38, 275, 38), fill="#574668")
        reference = abs(samples).max()
        for x, chunk in enumerate(np.array_split(samples, 128)):
            height = max(1, round(abs(chunk).max()/reference * 31 * gain/max(LEVELS.values())))
            draw.line((16 + 2*x, 38-height, 16 + 2*x, 38+height), fill="#dbb7ff")
        image.save(out / f"bruddy-{label}.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--only", nargs="+", help="render just these cues, for tuning")
    parser.add_argument("--waveforms", type=Path, help="also write the Studio preview cards")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for name in (*RECIPES, "board-roll", BED):
        if args.only and name not in args.only:
            continue
        for take in range(TAKES):
            render(args.output / f"{name}-{take+1}.wav", name, take)
    if args.waveforms:
        write_waveforms(args.output, args.waveforms)


if __name__ == "__main__":
    main()
