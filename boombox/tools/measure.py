#!/usr/bin/env python3
"""Measure the shipped recorded Boombox cues with EBU R128, without audio output."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from events import EVENTS

PACKS = ("voice-bro", "voice-neutral", "schwomp")


def measure(path, seconds):
    # EBU R128 needs one 400 ms block even for a UI tick.
    filters = "apad=whole_dur=0.4," if seconds < .4 else ""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
         "-af", filters + "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )
    summary = proc.stderr.rsplit("Summary:", 1)[1]
    return (float(re.search(r"I:\s*([-\d.]+) LUFS", summary)[1]),
            float(re.search(r"Peak:\s*([-\d.]+) dBFS", summary)[1]))


def measurements(pack):
    results = {}
    for cue in EVENTS:
        path = ROOT / "packs" / pack / f"{cue}.wav"
        with wave.open(str(path), "rb") as audio:
            seconds = audio.getnframes() / audio.getframerate()
        loudness, peak = measure(path, seconds)
        results[cue] = {"seconds": round(seconds, 4), "LUFS": loudness, "dBTP": peak}
    return json.dumps(results, indent=2) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare with the recorded measurements")
    args = parser.parse_args()
    stale = []
    for pack in PACKS:
        destination = ROOT / "shots/review" / f"{pack}-measurements.json"
        text = measurements(pack)
        if args.check:
            if not destination.is_file() or destination.read_text() != text:
                stale.append(pack)
        else:
            destination.write_text(text)
    if stale:
        print(f"Stale cue measurements: {', '.join(stale)}", file=sys.stderr)
        return 1
    print(f"Measured {len(EVENTS)} cues in each of {len(PACKS)} recorded packs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
