"""Instruments for the factory cue scores."""

import re

import numpy as np

RATE = 24000
PITCH = re.compile(r"([A-G])([b#]?)([0-9])")
SEMITONES = dict(zip("CDEFGAB", (0, 2, 4, 5, 7, 9, 11)))


def sine(phase):
    return np.sin(2 * np.pi * phase)


def hz(note):
    letter, accidental, octave = PITCH.fullmatch(note).groups()
    midi = 12 * (int(octave) + 1) + SEMITONES[letter] + {"b": -1, "#": 1, "": 0}[accidental]
    return 440 * 2 ** ((midi - 69) / 12)


def fade(t, attack, tail):
    remaining = t[-1] - t
    return np.sin(np.pi / 2 * np.minimum(t / attack, 1)) ** 2 * np.sin(
        np.pi / 2 * np.minimum(np.maximum(remaining, 0) / tail, 1)) ** 2


def noise(t, rng, center, ceiling):
    frequencies = np.fft.rfftfreq(len(t), 1 / RATE)
    shape = frequencies / center / (1 + (frequencies / center) ** 2)
    return np.fft.irfft(np.fft.rfft(rng.standard_normal(len(t))) * shape /
                         (1 + (frequencies / ceiling) ** 6), n=len(t))


def percussion(name, t, rng):
    decay, pitches, grit, center = {
        "click": (.014, (1080, 1720), .14, 1800),
        "relay": (.032, (420, 1570), .16, 1100),
        "degauss": (.15, (61, 103), .42, 570),
        "static": (.105, (0,), 1.2, 2600),
        "wood": (.041, (168, 403, 737), .40, 880),
        "rail": (.38, (171, 503), 1.4, 1400),
        "landing": (.063, (81, 227, 451), .63, 720),
        "wheel": (.46, (104, 159), .9, 580),
        "rim": (.025, (666, 1091, 1832), .34, 1200),
        "brush": (.19, (145, 201), 1.45, 1500),
        "clave": (.032, (543, 818), .21, 780),
    }[name]
    band = noise(t, rng, center, min(4100, center * 2.6))
    if name in {"rail", "wheel", "brush"}:
        band *= .55 + .45 * sine(t * (31 if name == "rail" else 13)) ** 2
    modes = sum(sine(t * pitch) * np.exp(-t * i / (.018 + decay)) / (1 + i)
                for i, pitch in enumerate(pitches))
    return (grit * band + .67 * modes) * np.exp(-t / decay)


def instrument(pack, event, token, t, rng):
    if token == "wah":
        phi = np.cumsum(181 + 12 * sine(t * 2) - 62 * (t / t[-1]) ** 2) / RATE
        opening = np.sin(np.pi * t / t[-1]) ** 2
        return (sine(phi) + .40 * sine(2 * phi) + opening *
                (.53 * sine(4 * phi) + .22 * sine(6 * phi))) * np.exp(-t / .33)
    if not PITCH.match(token):
        return percussion(token, t, rng)
    pitches = [hz(note) for note in token.split(">")]
    pitch = np.exp(np.interp(t / t[-1], np.linspace(0, 1, len(pitches)), np.log(pitches)))
    length = t[-1]
    if pack == "lofi":
        pitch *= 1 + .004 * sine(t * 1.7) + .0016 * sine(t * 8.9)
        if event in {"lock", "shutdown"}:
            pitch *= np.maximum(.045, 1 - (t / length) ** (2.8 if event == "lock" else 2))
    phase = np.cumsum(pitch) / RATE
    if pack == "glass":
        return (sine(phase) + .27 * sine(phase * 2.006) + .19 * sine(phase * 2.756) *
                np.exp(-t / .18)) * np.exp(-t / (.10 + length * .35))
    if pack == "crt":
        buzz = sine(phase + .18 * sine(t * 51)) + .29 * sine(phase * 2.01) + .18 * sine(phase * 3)
        return (.76 * buzz + .18 * noise(t, rng, 680, 1900)) * np.exp(-t / (.21 + length * .5))
    if pack == "skate":
        return (sine(phase) + .41 * sine(phase * 1.72) + .18 * sine(phase * 3.12)) * np.exp(-t / .08)
    if pack == "lofi":
        mod = .91 * np.exp(-t / .13) + .25
        env = np.exp(-t / (.29 + .22 * length))
        if event == "lock":
            env *= np.exp(-4 * t / length)
        return (.85 * sine(phase + mod * sine(phase * 2.003)) +
                .20 * sine(phase * 2.009) * np.exp(-t / .15)) * env
    if pack == "jazz":
        if pitches[0] < 200:
            return (.76 * sine(phase) + .52 * sine(2 * phase) + .30 * sine(3 * phase) *
                    np.exp(-t / .057) + .17 * noise(t, rng, 530, 2100) * np.exp(-t / .017)
                    ) * np.exp(-t / (.105 + .19 * length))
        return (sine(phase) + .27 * sine(phase * 4.001) * np.exp(-t / .19) +
                .11 * sine(phase * 9.02) * np.exp(-t / .035)) * np.exp(-t / (.17 + .43 * length))
    if pack == "kalimba":
        return (sine(phase) + .34 * sine(phase * 2.01) * np.exp(-t / .16) +
                .22 * sine(phase * 3.94) * np.exp(-t / .055)) * np.exp(-t / (.14 + length * .28))
    if pack == "club":
        phase = np.cumsum(pitch * (1 + .45 * np.exp(-t / .013))) / RATE
        swell = .28 + .72 * (1 - np.exp(-t / .23)) if length > .52 else 1
        return (sine(phase) + .36 * sine(2 * phase) + .21 * sine(3 * phase) *
                np.exp(-t / .094)) * swell * np.exp(-t / (.11 + length * .44))
    if pack in {"console", "strings"}:
        if length < .37 or pitches[0] > 505:
            return (sine(phase) + .21 * sine(phase * 2.007) + .13 * sine(phase * 4.7) *
                    np.exp(-t / .085)) * np.exp(-t / (.17 + length * .34))
        pad = sum(sine(phase * detune + .024 * sine(t * rate)) for detune, rate in
                  ((.996, 2.7), (1, 3.1), (1.004, 3.7))) / 3
        color = np.minimum(t / max(.14, length * .46), 1)
        harmonics = .18 * sine(2 * phase) + .076 * sine(3 * phase)
        if pack == "strings":
            harmonics += .13 * sine(4 * phase) + .081 * sine(5 * phase) + .045 * sine(6 * phase)
        return (pad + harmonics * color) * np.sin(np.pi * (t / length) ** .78) ** .75
    raise ValueError(f"unknown instrument {pack}")
