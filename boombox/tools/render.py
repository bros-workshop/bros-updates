#!/usr/bin/env python3
"""Render original PCM cues, waveform tiles and tours. Requires numpy and Pillow."""

import argparse
import html
import sys
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from events import CHIMES, EVENTS, MEDLEY, PACKS, RECORDED_PACKS, WELCOME_CHIMES
from tools.art import cover
from tools.scores import SCORES
from tools.voices import RATE, fade, instrument, noise, sine

# Seconds, starting pitch, ending pitch, and number of accents.
ARCADE = {
    "lock": (.24, 540, 120, 1), "unlock": (.33, 200, 720, 2),
    "login": (.49, 270, 690, 3), "power-menu": (.16, 260, 430, 1),
    "shutdown": (.45, 410, 75, 3), "reboot": (.39, 200, 590, 3),
    "sleep": (.30, 350, 125, 2), "deck": (.35, 390, 660, 2),
    "kickflip": (.23, 180, 490, 2), "window-open": (.11, 400, 620, 1),
    "window-close": (.12, 510, 230, 1), "notification": (.22, 600, 840, 2),
    "volume-tick": (.085, 490, 490, 1), "screenshot": (.14, 700, 420, 2),
    "charger-in": (.23, 360, 690, 2), "charger-out": (.19, 610, 340, 2),
    "low-battery": (.34, 360, 295, 3), "send-level": (.20, 330, 510, 2),
    "usb-in": (.15, 440, 690, 2), "usb-out": (.15, 670, 380, 2),
    "denied": (.21, 245, 181, 2),
    "logout": (.64, 620, 173, 4), "workspace": (.109, 255, 384, 1),
    "update-available": (.45, 525, 785, 4),
}
COLORS = {
    "glass": "#45f9f0", "arcade": "#fb6de5", "crt": "#b3ff66", "skate": "#ffa760",
    "lofi": "#ffbb74", "jazz": "#e5c86c", "kalimba": "#65ffa9", "club": "#f35383",
    "console": "#9eb4ff", "voice-bro": "#ffac70", "voice-neutral": "#99d9ff",
    "schwomp": "#c59bff",
}
QUIET = {"window-open", "window-close", "volume-tick", "workspace"}


def parse_score(score):
    result = {}
    for line in score.strip().splitlines():
        header, hits, intent = line.split("|")
        event, length = header.split()
        result[event] = float(length), hits.split(), intent.strip()
    return result


def arrangement(pack, event, score):
    length, hits, _ = score
    stereo = pack == "kalimba"
    size = round(length * RATE)
    out = np.zeros((size, 2)) if stereo else np.zeros(size)
    rng = np.random.default_rng(1738 + sum(ord(c) for c in pack + event))
    for index, hit in enumerate(hits):
        start, duration, notes, *velocity = hit.split("/")
        first = round(float(start) * RATE)
        size = min(len(out) - first, round(float(duration) * RATE))
        age = np.arange(size) / RATE
        chord = notes.split("+")
        gain = float(velocity[0]) if velocity else 1
        attack = min(.21, float(duration) / 4) if pack in {"console", "strings"} else .006
        tail = min(.47 if pack in {"console", "strings"} else .065, float(duration) / 3)
        for voice, note in enumerate(chord):
            tone = gain * instrument(pack, event, note, age, rng) * fade(age, attack, tail)
            gain_per_note = tone / np.sqrt(len(chord))
            if stereo:
                pan = [.32, .75, .13, .87, .53][(index + voice) % 5]
                gain_per_note = gain_per_note[:, None] * np.sqrt([1 - pan, pan])
            out[first:first + size] += gain_per_note
    t = np.arange(len(out)) / RATE
    if pack == "lofi":
        out = np.tanh(.86 * out)
        if length > 1.3:
            crackle = noise(t, rng, 950, 2800)
            dust = rng.random(len(t)) < .002
            out += (.021 * crackle + .026 * dust * rng.choice((-1, 1), len(t))) * fade(t, .1, .16)
    target = -31 if event in QUIET else -20 if event == "welcome" else -22
    edges = fade(t, .004, .025)
    return standardize(out * (edges[:, None] if stereo else edges), target)


def synth(pack, event):
    if pack == "arcade":
        return arcade(event)
    return arrangement(pack, event, parse_score(SCORES[pack])[event])


def arcade(event):
    if event == "welcome":
        return arcade_welcome()
    length, start, end, accents = ARCADE[event]
    t = np.arange(round(length * RATE)) / RATE
    ramp = t / length
    beat = length / (accents + .65)
    age = t - np.minimum(np.floor(t / beat), accents - 1) * beat
    tap = (1 - np.exp(-age / .004)) * np.exp(-age / (beat * .35))
    step = np.minimum(np.floor(ramp * (4 + accents)) / (3 + accents), 1)
    phase = np.cumsum(start * (end / start) ** step) / RATE
    out = tap * (sine(phase) + .27 * sine(phase * 3)
                 + .10 * sine(phase * 5) + .16 * sine(phase * 2))
    out *= np.minimum(t / .003, 1) * np.minimum((t[-1] - t) / .014, 1)
    return standardize(out, -31 if event in QUIET else -22)


def arcade_welcome():
    """A warm-up, a syncopated lift, and a chord that settles into the hum."""
    length = 4.2
    t = np.arange(round(RATE * length)) / RATE
    rng = np.random.default_rng(1886)
    hz = np.fft.rfftfreq(len(t), 1 / RATE)
    noise = np.fft.irfft(np.fft.rfft(rng.standard_normal(len(t))) *
                         (hz / 920) / (1 + (hz / 920) ** 2) / (1 + (hz / 3800) ** 4), n=len(t))
    out = .018 * noise * (1 - np.exp(-t / .22)) * np.exp(-t / .85)
    sweep = np.cumsum(68 + 80 * (1 - np.exp(-t / .56))) / RATE
    out += (.18 * sine(sweep) + .08 * sine(2 * sweep)) * (1 - np.exp(-t / .32)) * np.exp(-t / 1.65)
    notes = [
        (.34, 254, .50, .34), (.82, 339, .47, .42),
        (1.10, 452, .44, .39), (1.57, 507, .61, .50), (1.88, 402, .53, .38),
        (2.21, 169.5, .94, .49), (2.24, 254, .88, .31), (2.29, 339, .79, .35),
        (2.36, 507, .66, .30), (2.64, 678, .62, .14),
    ]
    for i, (start, pitch, decay, gain) in enumerate(notes):
        age = np.maximum(t - start, 0)
        attack = .050 if i == 0 else .027
        env = (1 - np.exp(-age / attack)) ** 2 * np.exp(-age / decay)
        phi = age * pitch
        phi += (1 - np.exp(-age / .044)) * .48
        voice = .94 * sine(phi) + .26 * sine(3 * phi) + .12 * sine(5 * phi)
        out += gain * env * voice
    fade = np.minimum(t / .18, 1) * np.minimum((t[-1] - t) / .48, 1)
    return standardize(out * fade, target=-20)


def gated_loudness(out):
    """Estimated BS.1770 loudness, with a silent pad for cues shorter than one block."""
    block = round(.4 * RATE)
    hop = round(.1 * RATE)
    frames = max(len(out), block)
    bins = frames + RATE // 10
    spectrum = np.fft.rfft(out.T, n=bins)
    # Evaluate the 48 kHz K-weighting transfer response at the cue's frequencies.
    freq = np.fft.rfftfreq(bins, 1 / RATE)
    z = np.exp(-2j * np.pi * freq / 48000)
    shelf = (1.53512486 - 2.69169619 * z + 1.19839281 * z ** 2) / (
        1 - 1.69065929 * z + .73248077 * z ** 2)
    high_pass = (1 - z) ** 2 / (1 - 1.99004745 * z + .99007225 * z ** 2)
    weighted = np.fft.irfft(spectrum * shelf * high_pass, n=bins)[..., :frames]
    energy = np.cumsum(np.pad(np.atleast_2d(weighted ** 2).sum(axis=0), (1, 0)))
    starts = np.arange(0, frames - block + 1, hop)
    blocks = (energy[starts + block] - energy[starts]) / block
    # Absolute gate followed by the relative -10 LU gate.
    blocks = blocks[blocks > 10 ** ((-70 + .691) / 10)]
    if not len(blocks):
        return -70
    return -.691 + 10 * np.log10(blocks[blocks > blocks.mean() / 10].mean())


def standardize(out, target=-22):
    # A-weighted active RMS, then a 4x interpolated peak ceiling. Weighting keeps
    # the quieter low-frequency motifs from being judged by energy alone.
    hz = np.fft.rfftfreq(len(out), 1 / RATE)
    sq = hz ** 2
    weight = (1.2589 * 12194**2 * sq**2 /
              ((sq + 20.6**2) * np.sqrt((sq + 107.7**2) * (sq + 737.9**2)) * (sq + 12194**2)))
    weighted = np.fft.irfft(np.fft.rfft(out.T) * weight, n=len(out))
    active = weighted[np.abs(weighted) > np.max(np.abs(weighted)) * .035]
    active_gain = 10 ** (target / 20) / np.sqrt(np.mean(active**2) * (2 if out.ndim == 2 else 1))
    loudness = gated_loudness(out * active_gain)
    quiet = target == -31
    floor, ceiling = (-39, -34) if quiet else (-24, -20)
    correction = np.clip(loudness, floor, ceiling) - loudness
    gain = min(active_gain * 10 ** (correction / 20), 10 ** (-6.10 / 20) / true_peak(out))
    return np.rint(out * gain * 32767).astype("<i2")


def true_peak(out):
    spectrum = np.fft.rfft(out.T)
    if len(out) % 2 == 0:
        spectrum[..., -1] *= .5
    return np.max(np.abs(np.fft.irfft(spectrum, n=len(out) * 4))) * 4


def wav(path, samples):
    with wave.open(str(path), "wb") as dst:
        dst.setparams((1 if samples.ndim == 1 else samples.shape[1], 2, RATE, 0, "NONE", "not compressed"))
        dst.writeframes(samples.tobytes())


def image(path, samples, color, size=(180, 54)):
    width, height = size
    top = height / 2
    im = Image.new("RGB", (width, height), "#10131f")
    draw = ImageDraw.Draw(im)
    for row in range(0, height, 4):
        draw.line((0, row, width, row), fill="#171b2a")
    draw.line((0, top, width, top), fill="#343b57")
    if samples.ndim == 2:
        samples = samples.mean(axis=1)
    samples = np.pad(samples, (0, max(0, round(.5 * RATE) - len(samples))))
    gain = height / 36000
    for x, block in enumerate(np.array_split(samples, width)):
        draw.line((x, top - block.max() * gain, x, top - block.min() * gain), fill=color)
    im.save(path, optimize=True)


def review(shots, pack, clips):
    stereo = any(pcm.ndim == 2 for pcm in clips.values())
    gap = np.zeros((round(.6 * RATE), 2) if stereo else round(.6 * RATE), dtype="<i2")
    timeline = []
    pieces = []
    offset = 0
    for event, pcm in clips.items():
        timeline.append((event, offset + len(pcm) / 2))
        if stereo and pcm.ndim == 1:
            pcm = np.repeat(pcm[:, None], 2, axis=1)
        pieces.extend((pcm, gap))
        offset += len(pcm) + len(gap)
    reel = np.concatenate(pieces[:-1])
    directory = shots / "review"
    directory.mkdir(exist_ok=True)
    wav(directory / f"{pack}-reel.wav", reel)
    width, height = 1640, 230
    bins = 512
    centers = np.linspace(bins, len(reel) - bins, width, dtype=int)
    mono = reel.mean(axis=1) if stereo else reel
    frames = mono[centers[:, None] + np.arange(-bins, bins)] / 32768
    power = np.abs(np.fft.rfft(frames * np.hanning(bins * 2)))
    steps = np.geomspace(2, bins / 2, height).astype(int)
    level = np.clip((20 * np.log10(np.maximum(power[:, steps], 1e-5)) + 65) / 95, 0, 1).T[::-1]
    rgb = np.stack((9 + 112 * level, 13 + 218 * level, 24 + 195 * level), axis=-1)
    sheet = Image.new("RGB", (width, height + 115), "#090d18")
    sheet.paste(Image.fromarray(rgb.astype("uint8")), (0, 0))
    draw = ImageDraw.Draw(sheet)
    for index, (event, center) in enumerate(timeline):
        x = min(width - 85, max(0, round(center * width / len(reel)) - 22))
        y = height + 8 + (index % 4) * 24
        draw.line((round(center * width / len(reel)), height, x, y + 4), fill="#59647a")
        draw.text((x, y), event, fill="#edf4ff")
    sheet.save(directory / f"{pack}-reel.png", optimize=True)


EXTRA_CHIMES = parse_score("""
strings-welcome 4.24 | 0/3.02/C3+G3 .81/2.38/D4+G4 1.55/2.69/F3+C4+A4 2.33/1.91/C5+E5 | Raise a layered string chord
strings-login 1.56 | 0/1.33/C3+G3 .50/1.06/F3+A4+C5 | Rise into a brief string resolution
ident-welcome .92 | 0/.35/F5 .18/.36/A5 .40/.52/E6 | Three distinct high notes
ident-login .68 | 0/.28/F5 .125/.25/A5 .26/.42/E6 | Three quick identity notes
""")


def join_cues(clips, gap):
    gap_frames = round(RATE * gap)
    tail = np.zeros((gap_frames, 2) if clips[0].ndim == 2 else gap_frames, dtype="<i2")
    return np.concatenate([piece for pcm in clips[:-1] for piece in (pcm, tail)] + [clips[-1]])


def recorded_pcm(pack, event):
    path = ROOT / "packs" / pack / f"{event}.wav"
    with wave.open(str(path), "rb") as clip:
        if (clip.getframerate(), clip.getsampwidth(), clip.getnchannels()) != (RATE, 2, 1):
            raise ValueError(f"Expected {RATE} Hz mono PCM16 in {path}")
        return np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2")


def named_chimes(shots, reviews):
    clips = {}
    extras = ROOT / "packs/chimes"
    extras.mkdir(exist_ok=True)
    for name in CHIMES:
        if name in RECORDED_PACKS:
            continue  # Recorded chime choices play the packaged event WAVs directly.
        for event in ("welcome", "login"):
            if name in PACKS:
                pcm = synth(name, event)
            else:
                instrument_name = name if name == "strings" else "glass"
                pcm = arrangement(instrument_name, event, EXTRA_CHIMES[f"{name}-{event}"])
                wav(extras / f"{name}-{event}.wav", pcm)
            clips[f"{name}-{event}"] = pcm
    if reviews:
        for name, label in WELCOME_CHIMES.items():
            if name in CHIMES:
                continue
            # The approved Jazz alternatives have their own score renderer.
            with wave.open(str(extras / f"{name}-welcome.wav"), "rb") as clip:
                assert (clip.getframerate(), clip.getsampwidth(), clip.getnchannels()) == (RATE, 2, 1)
                clips[label] = np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2")
        review(shots, "chimes", clips)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--reviews", action="store_true", help="also render labeled review reels")
    options = args.parse_args()
    html_sections = []
    shots = ROOT / "shots"
    waveforms = shots / "waveforms"
    waveforms.mkdir(parents=True, exist_ok=True)
    for pack, description in PACKS.items():
        directory = ROOT / "packs" / pack
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "pack.toml").write_text(f'name = "{pack}"\ndescription = "{description}"\n')
        clips = {}
        tiles = []
        for event in EVENTS:
            if pack in RECORDED_PACKS:
                pcm = recorded_pcm(pack, event)
            else:
                pcm = synth(pack, event)
                wav(directory / f"{event}.wav", pcm)
            clips[event] = pcm
            image(waveforms / f"{pack}-{event}.png", pcm, COLORS[pack])

            label = 'First boot' if event == 'welcome' else event
            tiles.append(f'<article><h3>{label}</h3><img src="waveforms/{pack}-{event}.png" '
                         f'alt="{event} waveform"><audio controls preload="none" '
                         f'src="../packs/{pack}/{event}.wav"></audio></article>')
        cover(directory / "preview.png", pack, COLORS[pack])
        wav(directory / "medley.wav", join_cues([clips[event] for event in MEDLEY], .20))
        if pack in RECORDED_PACKS:
            label = CHIMES[pack]
            tour = f"../packs/{pack}/medley.wav"
            player_label = f"{label} four-cue medley"
            player_caption = "<p>Four-cue medley</p>"
        else:
            label = "Glass ★" if pack == "glass" else pack.title()
            tour = f"{pack}-tour.wav"
            player_label = f"{pack} tour"
            player_caption = ""
            wav(shots / tour, join_cues(list(clips.values()), .24))
            if options.reviews:
                review(shots, pack, clips)
        html_sections.append(f'<section style="--accent:{COLORS[pack]}"><h2>{label}</h2>'
                             f'<p>{html.escape(description)}</p>{player_caption}<audio controls preload="none" '
                             f'aria-label="{player_label}" src="{tour}"></audio>'
                             f'<div class="tiles">{"".join(tiles)}</div></section>')
    named_chimes(shots, options.reviews)
    cover(ROOT / "customize/off.png", "off", "#9eb1d3")
    (shots / "index.html").write_text(HEAD + "\n".join(html_sections) + """
<section style="--accent:#9eb1d3"><h2>Off</h2><p>Silence for every event.</p></section>
<script>document.addEventListener("play", ({target}) => {
    for (const clip of document.querySelectorAll("audio")) if (clip !== target) clip.pause();
}, true);</script></body></html>
""")


HEAD = """<!DOCTYPE html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Boombox / HyprBro</title><style>
:root{color-scheme:dark} *{box-sizing:border-box} body{
margin:auto;padding:clamp(1rem,4vw,3rem);max-width:85rem;color:#f0f3ff;
background:radial-gradient(ellipse at top left,#192137,#090b15 60%) fixed;font:1rem system-ui,sans-serif}
h1{font-size:clamp(3rem,9vw,6rem);line-height:.9;letter-spacing:-.07em;margin:1.8rem 0 1rem}
p{color:#bac7df} section{margin:3rem 0;border-top:2px solid var(--accent);padding:1rem 0}
h2{color:var(--accent);font-size:2rem;margin:.25rem 0} h3{font:600 .9rem ui-monospace,monospace;margin:.2rem 0 .8rem}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(11rem,1fr));gap:.55rem;margin-top:1rem}
article{background:#151928;border-left:2px solid var(--accent);padding:.7rem;clip-path:polygon(0 0,100% 0,100% calc(100% - 8px),calc(100% - 8px) 100%,0 100%)}
article img{width:100%;height:54px;object-fit:fill} audio{max-width:100%;height:2.1rem;display:block;margin:.4rem 0}
</style><body><header><h1>Boombox</h1><p>Original HyprBro sound packs. Tours follow the cue order below.</p></header>
"""
if __name__ == "__main__":
    main()
