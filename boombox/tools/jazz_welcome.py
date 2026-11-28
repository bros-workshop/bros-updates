"""Render the two named Jazz welcomes with python3 -B -m boombox.tools.jazz_welcome."""

import numpy as np

from boombox.tools.render import ROOT, gated_loudness, true_peak, wav
from boombox.tools.voices import RATE, fade, hz, instrument, noise, sine

# Onsets are written in seconds. Both metered pieces use long-short eighths.
# The rubato voicings in Curtain Up spread adjacent tones in the same 2:1 ratio.
CANDIDATES = {
    "jazz-entrance": (4.55, """
.013 .40 bass B1 .65
.486 .41 bass C2 .77
.979 .50 bass D2 .95
.987 .73 vibe E4+F4+A4+C5 .56
.998 .44 vibe F5 .95
1.287 .42 brush - .21
1.309 .53 vibe A5 .85
1.459 .42 bass F2 .71
1.768 .36 brush - .26
1.933 .50 bass G2 .91
1.951 .79 vibe B3+F4+A4+E5 .58
2.238 .38 brush - .19
2.261 .53 vibe B5 .89
2.414 .44 bass B2 .70
2.731 .29 brush - .16
2.881 1.54 bass C2 1.04
2.881 1.66 ride - .30
2.881 1.669 trem E4+G4+B4 .62
2.881 1.669 trem D6 1.00
"""),
    "jazz-curtain-up": (4.87, """
.076 .86 vibe F4 .66
.146 .80 vibe A4 .56
.181 .81 vibe E5 .58
.252 .79 vibe B5 .70
.958 .92 vibe E4 .66
1.037 .83 vibe G#4 .58
1.075 .81 vibe D5 .56
1.154 .75 vibe F5 .49
1.193 .70 vibe Bb5 .65
1.860 1.10 vibe A3 .73
1.943 1.06 vibe E4 .55
1.985 1.05 vibe G4 .52
2.073 .96 vibe B4 .58
2.116 .89 vibe C5 .70
2.972 1.898 trem E4 .55
3.064 1.806 trem G4 .51
3.110 1.760 trem B4 .56
3.193 1.677 trem D5 .81
3.338 1.532 ride - .25
3.338 1.532 bass C2 1.00
"""),
}


def voice(kind, token, t, rng):
    if kind == "brush":
        return instrument("jazz", "welcome", "brush", t, rng)
    if kind == "ride":
        body = noise(t, rng, 2100, 4900)
        bloom = (1 - np.exp(-t / .21)) * np.exp(-t / .32)
        ring = sum(sine(t * pitch) * np.exp(-t / decay) for pitch, decay in
                   ((892, .19), (1471, .23), (2189, .28), (2843, .14))) * .07
        return (body + ring) * bloom

    pitch = hz(token)
    phase = pitch * t
    if kind == "bass":
        # The second harmonic carries C2 at 131 Hz on small speakers.
        pluck = .20 * sine(3 * phase) * np.exp(-t / .071)
        body = .68 * sine(phase) + .67 * sine(2 * phase)
        return (body + pluck) * np.exp(-t / (.13 + .16 * t[-1]))
    vibe = (sine(phase) + .24 * sine(4.001 * phase) * np.exp(-t / .19)
            + .09 * sine(9.02 * phase) * np.exp(-t / .046))
    if kind == "trem":
        return vibe * (.84 + .16 * sine(t * 4.25)) * np.exp(-t / 1.05)
    return vibe * np.exp(-t / (.17 + .43 * t[-1]))


def render(length, notes):
    out = np.zeros(round(length * RATE))
    rng = np.random.default_rng(802)
    for line in notes.strip().splitlines():
        onset, duration, kind, chord, level = line.split()
        start = round(float(onset) * RATE)
        frames = min(len(out) - start, round(float(duration) * RATE))
        t = np.arange(frames) / RATE
        pitches = chord.split("+")
        signal = sum(voice(kind, pitch, t, rng) for pitch in pitches)
        release = .34 if kind in {"trem", "ride"} else .075
        out[start:start + frames] += signal * fade(t, .006, release) * float(level) / np.sqrt(len(pitches))
    # Match the shipped Jazz welcome at -21.8 LUFS. Round the loudest attacks
    # gently so the quieter candidate can reach that level under the peak ceiling.
    out = np.tanh(.90 * out / np.max(np.abs(out)))
    gain = min(10 ** ((-21.8 - gated_loudness(out)) / 20),
               10 ** (-6.10 / 20) / true_peak(out))
    return np.rint(out * gain * 32767).astype("<i2")


if __name__ == "__main__":
    for name, score in CANDIDATES.items():
        wav(ROOT / "packs/chimes" / f"{name}-welcome.wav", render(*score))
