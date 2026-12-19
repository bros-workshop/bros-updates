#!/usr/bin/env python3
"""Record the spoken lines of a voice pack, one at a time, at the terminal.

    boombox/tools/record.py bro        the Bro Voice lines
    boombox/tools/record.py neutral    the Neutral Voice lines
    boombox/tools/record.py mouth      Schwomp, the mouth sounds pack: every cue, blips included
    boombox/tools/record.py schwomp    the same pack by its name
    boombox/tools/record.py bruddy board-roll   three material takes and a prepared loop
    boombox/tools/record.py bro lock   only the named cues (again, or for the first time)

For each cue it shows the line and how long it may run. Enter starts recording, Enter stops. The take is trimmed to
the speech, brought to the packs' loudness, checked against Boombox's own rules, and played back. Then: Enter keeps
it and moves on, r records it again, p plays it again, e changes the words, s skips the cue, q stops (what is done is
kept; run it again to carry on).

Takes go to ~/Music/BrOS voice takes/<pack>/ as a complete local pack (your lines plus the factory blips), never into
the repository (Schwomp's takes are in mouth/). Raw recordings are kept beside them in raw/. Nothing leaves this
machine. The window, workspace and volume blips are not spoken and are copied from the factory pack. Schwomp is the
exception: it has no words, so each cue shows when it plays instead of a line, and you record the four blips too
(they are short: 0.15 s, so a click, pop or tick; a longer one is cropped to fit).

Needs pw-record, pw-play and ffmpeg (all in the BrOS package set) and numpy.
"""
import ast
import json
import shutil
import signal
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from events import EVENTS                                   # noqa: E402
from settings import validate_wav                           # noqa: E402
from tools.render import QUIET, RATE, standardize, wav      # noqa: E402

# The Neutral lines live in tools/speech.py, which needs the speech model to import; read the table without it.
NEUTRAL = next(ast.literal_eval(node.value) for node in ast.parse((HERE / "speech.py").read_text()).body
               if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "LINES")

BRO = {
    "lock": "Locked and Loaded",
    "unlock": "Welcome Back",
    "login": "Welcome home, bro.",
    "welcome": "BrOS online. Welcome home.",
    "power-menu": "Wassup",
    "shutdown": "Peace out.",
    "reboot": "Let's run it back now, y'all",
    "sleep": "Later.",
    "deck": "Fresh deck.",
    "kickflip": "Woosh",
    "notification": "Hey look at me!",
    "screenshot": "We'll just save that for later...",
    "charger-in": "Oh!",
    "charger-out": "Oh.",
    "low-battery": "Grab the charger, bro",
    "send-level": "Got it",
    "usb-in": "It's in",
    "usb-out": "*pop*",
    "denied": "Nuh-uh",
    "logout": "Later, bro.",
    "update-available": "Fresh update.",
}
# Schwomp (mouth sounds) has no words: the prompt says when the cue plays, and e keeps a note of what you did.
MOUTH = {
    "lock": "the screen locks",
    "unlock": "the screen unlocks",
    "login": "you log in",
    "welcome": "the very first start of BrOS (the long one)",
    "power-menu": "the power menu opens",
    "shutdown": "the computer shuts down",
    "reboot": "the computer restarts",
    "sleep": "the computer goes to sleep",
    "deck": "the deck changes",
    "kickflip": "the workspace cube flips",
    "window-open": "a window opens (a blip)",
    "window-close": "a window closes (a blip)",
    "notification": "a notification arrives",
    "volume-tick": "the volume moves one step (a blip)",
    "screenshot": "a screenshot is taken",
    "charger-in": "the charger is plugged in",
    "charger-out": "the charger is unplugged",
    "low-battery": "the battery is low",
    "send-level": "the Send level changes",
    "usb-in": "a USB device is plugged in",
    "usb-out": "a USB device is removed",
    "denied": "something is refused (wrong password, not allowed)",
    "logout": "you log out",
    "workspace": "you switch workspace (a blip)",
    "update-available": "an update is available",
}
# What to type -> (takes folder, lines). Schwomp's takes keep the folder they were first recorded in.
PACKS = {"bro": ("voice-bro", BRO), "neutral": ("voice-neutral", NEUTRAL),
         "mouth": ("mouth", MOUTH), "schwomp": ("mouth", MOUTH)}
# Boombox's limits (settings.validate_wav), less a little room for the fades
LIMITS = {"welcome": 5, "login": 2.5, "logout": 2.5, "shutdown": 3, "reboot": 3}
LEAD, TAIL = 0.010, 0.060           # seconds kept before the first sound and after the last


def limit(event):
    return 0.149 if event in QUIET else LIMITS.get(event, 1.25)


def capture(raw, *, prompt="Say the line"):
    """Record the default microphone to `raw` (48 kHz mono) between two presses of Enter."""
    input("      Enter to start recording…")
    proc = subprocess.Popen(["pw-record", "--rate", "48000", "--channels", "1", "--format", "s16", str(raw)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        input(f"      ● recording. {prompt}, then Enter.")
    finally:
        proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


def load(raw):
    """The recording as float mono at the packs' sample rate."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(raw), "-ac", "1", "-ar", str(RATE),
                          "-af", "highpass=f=70", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype="<i2").astype(float) / 32768


def trim(samples, blip=False):
    """Cut to the sound: from just before the first sound to just after the last, with short fades. A blip keeps a
    shorter tail and is cropped to its 0.149 s if it runs a little over."""
    if not len(samples):
        return samples
    win = int(RATE * 0.010)
    frames = len(samples) // win
    level = np.sqrt(np.mean(samples[:frames * win].reshape(frames, win) ** 2, axis=1))
    floor = max(np.percentile(level, 20) * 3, level.max() * 0.04, 1e-4)
    loud = np.flatnonzero(level > floor)
    if not len(loud):
        return samples[:0]
    start = max(0, loud[0] * win - int(RATE * LEAD))
    end = min(len(samples), (loud[-1] + 1) * win + int(RATE * (0.015 if blip else TAIL)))
    cut = samples[start:end].copy()
    most = int(RATE * 0.147)
    if blip and most < len(cut) <= int(RATE * 0.40):
        cut = cut[:most]                                 # the head of a click or pop is the part that reads
    a, b = int(RATE * 0.004), int(RATE * (0.012 if blip else 0.030))
    cut[:a] *= np.linspace(0, 1, a)
    cut[-b:] *= np.linspace(1, 0, b)
    return cut


def play(path):
    subprocess.run(["pw-play", str(path)], check=False)


def take(event, line, folder, words=True):
    raw_dir = folder / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    final = folder / f"{event}.wav"
    while True:
        blip = event in QUIET
        print(f"\n  {event}   up to {limit(event):g} s\n      " + (f"“{line}”" if words else f"plays when {line}"))
        raw = raw_dir / f"{event}.wav"
        capture(raw)
        try:
            speech = trim(load(raw), blip)
        except (subprocess.CalledProcessError, OSError) as error:
            print(f"      Could not read the recording ({error}). Is a microphone connected?")
            speech = np.zeros(0)
        seconds = len(speech) / RATE
        if seconds < (0.02 if blip else 0.08):
            print("      Heard nothing. Check the microphone is not muted, then try again.")
        elif seconds > limit(event):
            print(f"      {seconds:.2f} s is over the {limit(event):g} s this cue allows. "
                  + ("Make it one quick click, pop or tick." if blip else "Make it a little quicker."))
        else:
            trial = folder / f".{event}.trial.wav"
            wav(trial, standardize(speech, target=-31 if blip else -22))
            try:
                validate_wav(trial, event)
            except ValueError as error:
                print(f"      Boombox would not accept that take: {error}")
                trial.unlink(missing_ok=True)
            else:
                print(f"      {seconds:.2f} s. Playing it back…")
                play(trial)
                while True:
                    answer = input(f"      Enter keep · r again · p play · e {'change the words' if words else 'note what you did'} · s skip · q stop: ").strip().lower()
                    if answer == "p":
                        play(trial)
                        continue
                    break
                if answer == "":
                    trial.replace(final)
                    return line
                trial.unlink(missing_ok=True)
                if answer == "s":
                    return None
                if answer == "q":
                    raise KeyboardInterrupt
                if answer == "e":
                    line = input("      New words: " if words else "      Note: ").strip() or line
                continue
        answer = input(f"      Enter to try again · e {'change the words' if words else 'note what you did'} · s skip · q stop: ").strip().lower()
        if answer == "s":
            return None
        if answer == "q":
            raise KeyboardInterrupt
        if answer == "e":
            line = input("      New words: " if words else "      Note: ").strip() or line


def bruddy_takes(cues):
    from render_bruddy import RECIPES, prepare_recording

    if not cues or any(cue not in RECIPES and cue != "board-roll" for cue in cues):
        sys.exit("Name a Little Bro cue: " + " ".join((*RECIPES, "board-roll")))
    if len(set(cues)) != len(cues):
        sys.exit("Name each requested cue once.")
    if not all(shutil.which(tool) for tool in ("pw-record", "pw-play", "ffmpeg")):
        sys.exit("Recording needs pw-record, pw-play, and ffmpeg.")
    folder = Path.home() / "Music" / "BrOS foley takes" / "bruddy"
    raw_dir = folder / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    print(f"Raw and prepared Little Bro takes go to {folder}.")
    try:
        for cue in cues:
            for index in (1, 2, 3):
                name = f"{cue}-{index}.wav"
                final = folder / name
                if final.exists():
                    print(f"Kept {name} already.")
                    continue
                trial = folder / f".trial-{name}"
                raw = raw_dir / name
                while True:
                    print(f"  {cue}, take {index} of 3")
                    capture(raw, prompt="Make the sound")
                    try:
                        prepare_recording(trial, cue, raw)
                    except (OSError, ValueError, subprocess.CalledProcessError) as error:
                        print(error)
                        answer = input("      Enter to try again · s skip · q stop: ").strip().lower()
                    else:
                        while True:
                            answer = input("      Enter keep · r again · p play · s skip · q stop: ").strip().lower()
                            if answer != "p":
                                break
                            play(trial)
                        if not answer:
                            trial.replace(final)
                            break
                    trial.unlink(missing_ok=True)
                    if answer == "s":
                        break
                    if answer == "q":
                        raise KeyboardInterrupt
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Kept takes are saved.")
    print("Copy the approved, numbered WAVs into boombox/packs/bruddy to replace their matching takes.")


def main(argv):
    if len(argv) >= 2 and argv[1] == "bruddy":
        bruddy_takes(argv[2:])
        return
    if len(argv) < 2 or argv[1] not in PACKS:
        sys.exit(__doc__)
    words = PACKS[argv[1]][1] is not MOUTH
    spoken_events = [e for e in EVENTS if not (words and e in QUIET)]     # mouth sounds include the blips
    if any(e not in spoken_events for e in argv[2:]):
        sys.exit(__doc__)
    for tool in ("pw-record", "pw-play", "ffmpeg"):
        if not shutil.which(tool):
            sys.exit(f"record: {tool} is not installed")
    name, lines = PACKS[argv[1]]
    folder = Path.home() / "Music" / "BrOS voice takes" / name
    folder.mkdir(parents=True, exist_ok=True)
    spoken_path = folder / "lines.json"
    spoken = json.loads(spoken_path.read_text()) if spoken_path.exists() else {}
    factory = HERE.parent / "packs" / name
    if words:
        for event in QUIET:                          # the blips are not spoken
            shutil.copyfile(factory / f"{event}.wav", folder / f"{event}.wav")
    (folder / "pack.toml").write_text(f'name = "my-{name}"\ndescription = "My own takes for {name}."\n')
    wanted = argv[2:] or [e for e in spoken_events if not (folder / f"{e}.wav").exists()]
    if not wanted:
        print(f"Every line of {name} has a take in {folder}. Name a cue to record it again, e.g. `record.py {argv[1]} lock`.")
        return
    print(f"{name}: {len(wanted)} {'line' if words else 'sound'}(s) to record. Takes go to {folder}.")
    try:
        for event in wanted:
            said = take(event, spoken.get(event, lines[event]), folder, words)
            if said is not None:
                spoken[event] = said
                spoken_path.write_text(json.dumps(spoken, indent=1, ensure_ascii=False) + "\n")
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. What you kept is saved; run the same command to carry on.")
    done = [e for e in spoken_events if (folder / f"{e}.wav").exists()]
    left = [e for e in spoken_events if e not in done]
    print(f"\n{len(done)} of {len(done) + len(left)} recorded." + (f" Still to do: {', '.join(left)}." if left else ""))
    print(f"Hear them on the desktop:  bro import a sound pack from \"{folder}\"")


if __name__ == "__main__":
    main(sys.argv)
