#!/usr/bin/env python3
"""Render the Neutral voice pack and listening excerpts into a fresh directory."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

import numpy as np
import onnxruntime as ort
from kokoro_onnx import Kokoro

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from events import EVENTS, PACKS
from settings import validate_wav
from tools.render import QUIET, RATE, join_cues, review, standardize, wav

MODEL_SHA = "c1610a859f3bdea01107e73e50100685af38fff88f5cd8e5c56df109ec880204"
VOICES_SHA = "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"
LINES = {
    "lock": "Screen locked.",
    "unlock": "Unlocked.",
    "login": "Welcome back.",
    "welcome": "Welcome aboard.",
    "power-menu": "Power options.",
    "shutdown": "Powering off.",
    "reboot": "Restarting.",
    "sleep": "Going to sleep.",
    "deck": "Theme changed.",
    "kickflip": "New workspace.",
    "notification": "New message.",
    "screenshot": "Screenshot saved.",
    "charger-in": "Charging.",
    "charger-out": "On battery.",
    "low-battery": "Battery low.",
    "send-level": "Mode changed.",
    "usb-in": "Connected.",
    "usb-out": "Removed.",
    "denied": "Denied.",
    "logout": "Signed out.",
    "update-available": "Update available.",
}


def load_voice(model, voices):
    for path, expected in ((model, MODEL_SHA), (voices, VOICES_SHA)):
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"{path}: unexpected Kokoro v1.0 asset digest")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    opts.inter_op_num_threads = 1
    opts.enable_cpu_mem_arena = False
    ort.set_seed(2117)
    session = ort.InferenceSession(str(model), opts, providers=["CPUExecutionProvider"])
    return Kokoro.from_session(session, str(voices))


def trim(samples, rate):
    # Keep the unvoiced consonants on either side of the voiced phrase.
    active = np.flatnonzero(abs(samples) > np.max(abs(samples)) * .004)
    if not len(active):
        raise ValueError("silent utterance")
    return samples[max(0, active[0] - round(rate * .014)):active[-1] + round(rate * .025) + 1]


def speech(engine, text, limit):
    speed = 1.0
    for _ in range(4):
        raw, rate = engine.create(text, voice="bm_george", speed=speed, lang="en-gb")
        if rate != RATE:
            raise ValueError(f"unexpected model sample rate {rate}")
        samples = trim(raw, rate).copy()
        if len(samples) <= round(limit * rate):
            # Only feather the outer edges. Preserve the speaker's natural harmonics and decay.
            fade = np.linspace(0, 1, round(.002 * rate))
            samples[:len(fade)] *= fade
            samples[-len(fade):] *= fade[::-1]
            return samples, speed
        speed *= 1.025 * len(samples) / (limit * rate)
        if speed > 1.24:
            break
    raise ValueError(f"rewrite overlong line for George: {text!r} ({len(samples) / rate:.2f}s)")


def blip(event):
    notes = {"window-open": ((0, 425, 730),), "window-close": ((0, 630, 348),),
             "volume-tick": ((0, 560, 552),), "workspace": ((0, 435, 440), (.066, 590, 586))}
    duration = {"window-open": .103, "window-close": .115, "volume-tick": .064, "workspace": .137}[event]
    t = np.arange(round(duration * RATE)) / RATE
    out = np.zeros_like(t)
    for start, low, high in notes[event]:
        age = t[t >= start] - start
        phase = np.cumsum(np.linspace(low, high, len(age))) * (2*np.pi / RATE) * 1.10
        env = np.minimum(age/.006, 1) * np.exp(-age/(.015 if event == "volume-tick" else .024))
        out[t >= start] += env * (np.sin(phase) + .09*np.sin(2*phase))
    return out * np.minimum((duration-t)/.010, 1)


def measure(path, seconds):
    # EBU R128 needs one 400 ms block even for a UI tick.
    filters = "apad=whole_dur=0.4," if seconds < .4 else ""
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
                           "-af", filters+"ebur128=peak=true",
                           "-f", "null", "-"], capture_output=True, text=True, check=True)
    summary = proc.stderr.rsplit("Summary:", 1)[1]
    return (float(re.search(r"I:\s*([-\d.]+) LUFS", summary)[1]),
            float(re.search(r"Peak:\s*([-\d.]+) dBFS", summary)[1]))


def render(voice, destination):
    if set(LINES) | QUIET != set(EVENTS):
        raise ValueError("speech coverage must match Boombox events")
    destination.mkdir(parents=True, exist_ok=False)
    name = "voice-neutral"
    directory = destination / name
    directory.mkdir()
    description = PACKS[name]
    (directory / "pack.toml").write_text(f'name = "{name}"\ndescription = "{description}"\n')
    clips, stats = {}, {}
    for event in EVENTS:
        if event in QUIET:
            samples = blip(event)
            line, speed = "", 1.
        else:
            line = LINES[event]
            limit = 1.59 if event in {"welcome", "login", "logout", "shutdown", "reboot"} else 1.2
            samples, speed = speech(voice, line, limit)
        pcm = standardize(samples, target=-31 if event in QUIET else -22)
        path = directory / f"{event}.wav"
        wav(path, pcm)
        validate_wav(path, event)
        seconds = len(pcm) / RATE
        lufs, peak = measure(path, seconds)
        if event not in QUIET and lufs < -24.0:
            # Raise quiet words while rounding only the loudest consonant transients.
            signal = pcm.astype(float) / 32768 * 10 ** ((-23.2 - lufs) / 20)
            knee, ceiling = 10 ** (-9 / 20), 10 ** (-6.4 / 20)
            excess = np.maximum(np.abs(signal) - knee, 0)
            level = np.minimum(np.abs(signal), knee) + (ceiling - knee) * np.tanh(excess / (ceiling - knee))
            pcm = np.rint(np.sign(signal) * level * 32767).astype("<i2")
            wav(path, pcm)
            lufs, peak = measure(path, seconds)
        if peak > -6.1:
            pcm = np.rint(pcm * 10 ** ((-6.3-peak)/20)).astype("<i2")
            wav(path, pcm)
            lufs, peak = measure(path, seconds)
        stats[event] = {"line": line, "seconds": round(seconds, 4), "tempo": round(speed, 3),
                        "LUFS": lufs, "dBTP": peak}
        clips[event] = pcm
    review(destination, name, clips)
    sample = join_cues([clips[event] for event in ("login", "usb-out", "notification")], .35)
    wav(destination / "review" / f"{name}-sample.wav", sample)
    (destination / "review" / f"{name}-measurements.json").write_text(json.dumps(stats, indent=2)+"\n")
    print(f"{name}: {len(stats)} cues rendered", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--voices", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="fresh candidate directory")
    args = parser.parse_args()
    render(load_voice(args.model, args.voices), args.output)
