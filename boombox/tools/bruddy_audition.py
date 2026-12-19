#!/usr/bin/env python3
"""Make the file-only Bruddy listening set and measurements."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
import wave

import numpy as np

from render_bruddy import ALTERNATES, BANK_LIFT, BED, QUIET, RATE, RECIPES, TAKES, measure, render, write
from bruddy_foley import BANK, HANDOFFS, LEVELS, SHIPPING_LEVEL, Drift, Takes, Wheel, gain

SETTINGS = {"pack": "glass", "volume": 20, "bruddy-level": SHIPPING_LEVEL,
            "bruddy-moves": True, "bruddy-props": True, "bruddy-magic": True}
# What reaches the speakers at the factory master and the proposed level. Every
# listening file is written at this gain, the single takes and the mixes alike.
PLAYBACK = gain(SETTINGS, "land-soft") / 100
# The designer's float_drift beats, measured from drift_start.
FLOAT = ((.30, "cruise"), (.85, "swell"), (2.05, "swell"), (3.25, "swell"), (3.65, "stop"))

# A storyboard for the listening mix, including gestures awaiting a clip.
# These times are local to the audition. They never drive the desktop actor.
DAY = (
    (2.2, "step-floor"), (2.56, "step-floor"), (2.89, "step-floor"),
    (4.4, "jump"), (4.91, "ledge-catch"), (6.95, "mantle"), (7.31, "mantle"),
    (7.50, "step-ledge"), (7.86, "step-ledge"), (8.21, "step-ledge"),
    (9.5, "sit"), (14., "phone-out"), (16., "phone-type"), (16.23, "phone-type"), (16.44, "phone-type"), (18.6, "phone-type"),
    (23., "phone-away"), (25.8, "stand"), (26.6, "slide"), (27.06, "land-soft"),
    (31.30, "warm-hands"), (36.1, "petal-catch"),
    (43.2, "board-out"), (44.1, "board-push"), (44.9, "board-roll"),
    (50., "board-scrape"), (51.8, "board-roll"), (56.9, "board-stop"), (58.3, "board-away"),
    (65.0, "pocket-out"), (66.3, "sack-kick"), (67.21, "sack-kick"), (68.54, "sack-kick"),
    (69.6, "sack-catch"), (70.8, "sack-drop"), (72.5, "pocket-away"),
    (79.5, "ladder-out"), (82.6, "step-ledge"), (84., "ladder-away"),
    (88.5, "umbrella-out"), (92.2, "umbrella-away"), (93.1, "bounce"),
    (93.75, "land-edge"), (99.8, "fold-out"), (100.23, "fold-in"),
    (105.7, "wall-walk"), (106.06, "wall-walk"), (106.42, "wall-walk"),
    (109.4, "float"), (115.1, "land-soft"), (117.5, "sit"),
)


def read(path):
    with wave.open(str(path), "rb") as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (RATE, 1, 2), path
        return np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(float) / 32768


def rolling(path, duration, start=.30):
    wheel = Wheel(path, start)
    count = round(RATE * duration)
    chunks = []
    for i in range(0, count, 480):
        u = i / count
        wheel.target = .22 + .65*np.sin(np.pi*u)**1.3 + .05*np.sin(np.pi*9*u)
        chunks.append(np.frombuffer(wheel.render(min(480, count-i)), dtype="<i2"))
    result = np.concatenate(chunks).astype(float)/32768
    result[-2400:] *= np.linspace(1, 0, 2400)
    return result


def drifting(path, beats, seconds):
    """Play the float bed through the same beats the desktop would send."""
    bed = None
    marks = sorted((round(at*RATE), beat) for at, beat in beats)
    chunks = []
    for i in range(0, round(seconds*RATE), 120):
        while marks and marks[0][0] <= i:
            beat = marks.pop(0)[1]
            if bed is None:
                bed = Drift(path, beat)
            else:
                bed.mark(beat)
        chunks.append(np.zeros(120) if bed is None else
                      np.frombuffer(bed.render(120), dtype="<i2").astype(float)/32768)
    assert bed.done, "The float bed must end inside its clip."
    return np.concatenate(chunks)


def floating(lift, bed, beats=FLOAT, seconds=4.6):
    """A whole float: the lift, then the bed from the cruise beat to the stop."""
    sound = drifting(bed, beats, seconds)
    start = read(lift)
    # The desktop hands its one player over at the cruise beat.
    cut = round(beats[0][0]*RATE)
    start = start[:cut].copy()
    start[-240:] *= np.linspace(1, 0, 240)
    sound[:len(start)] += start
    return sound


def bed():
    """Original sparse electric-piano-like bed. A little space between notes."""
    track = np.zeros(120*RATE)
    progression = ((45, 52, 55, 59, 64), (41, 48, 52, 55, 60),
                   (48, 55, 59, 62, 67), (43, 50, 55, 57, 62))
    t = np.arange(3*RATE) / RATE
    for bar in range(30):
        chord = progression[bar % len(progression)]
        for note, delay, velocity in zip(chord, (0, .18, .67, 1.04, 1.61), (.24, .11, .09, .10, .077)):
            f = 440 * 2**((note-69)/12)
            # The upper partials carry the notes on speakers with no bass.
            tone = np.sin(2*np.pi*f*t + (.5 + 1.5*np.exp(-t*3))*np.sin(2*np.pi*f*t))
            tone += .55*np.sin(2*np.pi*2*f*t + .9*np.exp(-t*4)*np.sin(2*np.pi*f*3*t))
            tone *= (1-np.exp(-t*115))*np.exp(-t*1.9)*velocity
            tone[-2400:] *= np.linspace(1, 0, 2400)
            start = round((bar*4+delay)*RATE)
            length = min(len(tone), len(track)-start)
            track[start:start+length] += tone[:length]
    track[-RATE:] *= np.linspace(1, 0, RATE)
    return track


def metrics(path):
    sound = read(path)
    duration = len(sound)/RATE
    loudness, peak = measure(path, duration)
    energy = abs(np.fft.rfft(sound))**2
    hz = np.fft.rfftfreq(len(sound), 1/RATE)
    total = energy.sum()
    return {"seconds": duration, "LUFS": loudness, "dBTP": peak,
            "centroid_hz": round(float(hz @ energy / total)),
            "above_300_pct": round(100 * float(energy[hz >= 300].sum()/total), 1),
            "high_pct_5k": round(100 * float(energy[hz >= 5000].sum()/total), 3)}


def above(sound, low=300):
    """What a small speaker passes. Laptop speakers give little under 300 Hz."""
    spectrum = np.fft.rfft(sound)
    spectrum[np.fft.rfftfreq(len(sound), 1/RATE) < low] = 0
    return np.fft.irfft(spectrum, n=len(sound))


def level(sound):
    return round(20*np.log10(max(float(np.sqrt(np.mean(sound**2))), 1e-9)), 1)


def metrics_of(samples, root):
    path = root / "temporary.wav"
    write(path, samples)
    try:
        return metrics(path)
    finally:
        path.unlink()


# What each named level should add or take away, in dB, and how far a measured
# step may stray from it.
STEP_TOLERANCE = .3


def check_steps(stems):
    """Every level above the one beneath it by its stated amount: the foley alone,
    with the bed taken out of the music mix, measured as loudness."""
    ratios = sorted((ratio, name) for name, ratio in LEVELS.items() if ratio)
    for (low, low_name), (high, high_name) in zip(ratios, ratios[1:]):
        wanted = 20*np.log10(high/low)
        got = stems[high_name] - stems[low_name]
        assert abs(got - wanted) <= STEP_TOLERANCE, (high_name, low_name, got, wanted)


def loudest(path):
    """Loudest three seconds and 400 ms. A whole storyboard is mostly silence."""
    log = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(path),
                          "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stderr
    return {"short_term_max_LUFS": max(float(x) for x in re.findall(r" S:\s*(-?[\d.]+)", log)),
            "momentary_max_LUFS": max(float(x) for x in re.findall(r" M:\s*(-?[\d.]+)", log))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = args.output
    cues = root / "cues"
    variants = root / "alternatives"
    for path in (cues, variants):
        path.mkdir(parents=True, exist_ok=True)

    silence = np.zeros(round(.35*RATE))
    archive = {}
    for name in (*RECIPES, "board-roll", BED):
        samples = []
        archive[name] = []
        for take in range(1, TAKES+1):
            path = BANK / f"{name}-{take}.wav"
            report = metrics(path)
            assert QUIET.get(name, -42.5) - 1 <= report["LUFS"]-BANK_LIFT <= -34.5 and report["dBTP"]-BANK_LIFT <= -17, (path, report)
            assert report["high_pct_5k"] < 9, (path, report)
            archive[name].append(report)
            if name == "float":
                sound = floating(path, BANK / f"{BED}-{take}.wav")
            elif name == BED:
                sound = drifting(path, ((0, "hover"), (3.6, "stop")), 4.4)
            else:
                sound = rolling(path, 3) if name == "board-roll" else read(path)
            samples += [sound * PLAYBACK, silence]
        assert max(t["LUFS"] for t in archive[name]) - min(t["LUFS"] for t in archive[name]) <= 1.5
        write(cues / f"{name}.wav", np.concatenate(samples[:-1]))

    comparisons = {}
    for (name, character), recipe in ALTERNATES.items():
        for take in range(1, TAKES+1):
            path = variants / f"{name}-{character}-{take}.wav"
            render(path, name, take-1, character)
            comparisons[path.name] = metrics(path)
            # Same loudness as the cue it would replace, so only character differs.
            assert abs(comparisons[path.name]["LUFS"] - archive[name][take-1]["LUFS"]) <= 1.5, path
            write(path, read(path) * PLAYBACK)

    wheel_speeds = {}
    for speed in (.20, .50, 1.0):
        wheel = Wheel(BANK / "board-roll-2.wav", speed)
        path = variants / "temporary.wav"
        samples = np.frombuffer(wheel.render(RATE * 5), dtype="<i2").astype(float)/32768
        write(path, samples)
        result = metrics(path)
        wheel_speeds[str(speed)] = result | {"proposed_level_LUFS": round(result["LUFS"] + 20*np.log10(PLAYBACK), 1)}
        path.unlink()
    (root / "comparison-measurements.json").write_text(json.dumps(
        {"alternate_characters": comparisons,
         "proposed_playback": {"level": SHIPPING_LEVEL, "factory_master_percent": 20,
                               "level_ratio": LEVELS[SHIPPING_LEVEL],
                               "linear_gain": round(PLAYBACK, 4)},
         "wheel_speeds": wheel_speeds}, indent=2) + "\n")

    soundtrack = np.zeros(120*RATE)
    picks = Takes(seed=12205)
    moments = []
    for at, cue in DAY:
        path, variation = picks.sample(cue)
        if cue == "board-roll":
            sound = rolling(path, 5.08)
        elif cue == "float":
            # The storyboard follows the designer's float_drift beats.
            sound = floating(path, BANK / f"{BED}-{path.stem[-1]}.wav")
        else:
            sound = read(path)
        start = round(RATE*at)
        if moments and start < moments[-1][2] + len(moments[-1][4]):
            # One player, as on the desktop: an authored handoff cuts the cue
            # before it, and nothing else may overlap.
            before = moments[-1]
            assert (before[1], cue) in HANDOFFS, f"{cue} at {at} s would be dropped behind {before[1]}"
            kept = before[4][:start - before[2]].copy()
            kept[-120:] *= np.linspace(1, 0, 120)
            moments[-1] = (*before[:4], kept, before[5])
        moments.append((at, cue, start, len(sound), sound * PLAYBACK, variation))
    for _, _, start, _, heard, variation in moments:
        soundtrack[start:start+len(heard)] += heard * variation
    track = bed()
    write(root / "bed.wav", track)
    loudness, _ = measure(root / "bed.wav", 120)
    (root / "bed.wav").unlink()
    track *= 10**((-22-loudness)/20)

    # One storyboard at each named level. The single takes in the review are
    # written at the proposed level, so a cue in that mix must match its take.
    report = {"factory_master_percent": SETTINGS["volume"], "proposed_level": SHIPPING_LEVEL,
              "playback_gain_dB": round(20*np.log10(PLAYBACK), 1), "bank_lift_dB": BANK_LIFT,
              "sounding_seconds": round(sum(len(heard) for *_, heard, _ in moments)/RATE, 1),
              "bed": metrics_of(track, root), "mixes": {}, "moments": []}
    small_bed = above(track)
    stems = {}
    for name, ratio in LEVELS.items():
        if not ratio:
            continue
        foley = soundtrack * ratio / LEVELS[SHIPPING_LEVEL]
        label = name.replace(" ", "-")
        for mode, mix in (("quiet", foley), ("music", foley + track)):
            path = root / f"day-with-bruddy-{mode}-{label}.wav"
            write(path, mix)
            report["mixes"][path.name] = metrics(path) | loudest(path)
        # The music mix with the bed subtracted out is the foley as the listener
        # gets it. Measure that, and the step between levels, from the files.
        music = read(root / f"day-with-bruddy-music-{label}.wav")
        stems[name] = metrics_of(music - track, root)["LUFS"]
        report["mixes"][f"day-with-bruddy-music-{label}.wav"]["foley_stem_LUFS"] = stems[name]
        report["mixes"][f"day-with-bruddy-music-{label}.wav"]["foley_under_bed_LU"] = round(
            report["bed"]["LUFS"] - stems[name], 1)
    check_steps(stems)
    report["level_steps_dB"] = {f"{high} minus {low}": round(stems[high]-stems[low], 2) for low, high in
                                zip((n for n in stems), list(stems)[1:])}
    small = above(soundtrack)
    for at, cue, start, _, alone, _ in moments:
        window = slice(start, start + len(alone))
        row = {"seconds": at, "cue": cue,
               "in_mix_peak_dBFS": round(20*np.log10(abs(soundtrack[window]).max()), 1),
               "single_take_peak_dBFS": round(20*np.log10(abs(alone).max()), 1),
               "over_bed_above_300_dB": round(level(small[window]) - level(small_bed[window]), 1),
               "over_bed_full_band_dB": round(level(soundtrack[window]) - level(track[window]), 1)}
        row["mix_minus_single_dB"] = round(row["in_mix_peak_dBFS"] - row["single_take_peak_dBFS"], 1)
        # Takes vary by 8 percent in the desktop. Nothing else may separate them.
        assert abs(row["mix_minus_single_dB"]) <= .8, row
        report["moments"].append(row)
    # Where the proposed level sits beside the packs Boombox already ships.
    takes = [take for name in RECIPES for take in archive[name]]
    drop = 20*np.log10(SETTINGS["volume"]/100)
    report["at_factory_master"] = {
        "bruddy_median_take": {"LUFS": round(float(np.median([t["LUFS"] for t in takes])) + report["playback_gain_dB"], 1),
                               "dBTP": round(float(np.median([t["dBTP"] for t in takes])) + report["playback_gain_dB"], 1)}}
    for pack, name in (("glass", "notification"), ("glass", "window-open"), ("skate", "notification"),
                       ("skate", "window-open"), ("schwomp", "notification"), ("schwomp", "window-open")):
        path = BANK.parent / pack / f"{name}.wav"
        with wave.open(str(path), "rb") as wav:
            loudness, peak = measure(path, wav.getnframes()/wav.getframerate())
        report["at_factory_master"][f"{pack} {name}"] = {"LUFS": round(loudness+drop, 1), "dBTP": round(peak+drop, 1)}
    (root / "level-evidence.json").write_text(json.dumps(report, indent=2) + "\n")
    (root / "measurements.json").write_text(json.dumps(archive, indent=2) + "\n")
    (root / "scoresheet.tsv").write_text("seconds\tcue\n" + "".join(f"{t}\t{cue}\n" for t, cue in DAY))
    (root / "bank-sha256.txt").write_text("".join(
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in sorted(BANK.glob("*.wav"))))
    for name, values in report["mixes"].items():
        print(name, values)


if __name__ == "__main__":
    main()
