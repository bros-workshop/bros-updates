"""Turn a person's own sound file into a cue.

A setting holds the file and, for a long one, the second it starts at: `/home/me/song.mp3#t=42.5`.
Boombox plays a converted copy it keeps in its settings folder, so the original can move or go.
The file is untrusted. ffmpeg gets it as an open file, may open nothing else, and reads only sound formats.
"""

import array
import math
import os
import re
import subprocess
import tempfile
import wave
from functools import lru_cache
from itertools import accumulate
from pathlib import Path

LIMITS = {"welcome": 5, "login": 2.5, "logout": 2.5, "shutdown": 3, "reboot": 3,
          "window-open": .149, "window-close": .149, "workspace": .149, "volume-tick": .149}
KINDS = "MP3, M4A, OGG, FLAC or WAV"
FORMATS = "mp3,mov,mp4,m4a,3gp,3g2,mj2,ogg,flac,wav,w64,aiff,aac,caf,matroska,webm,asf,wv,ape,amr,au"
LARGEST = 512 * 1024 * 1024
LONGEST = 20 * 60  # Only this much of a longer file is read.
MEMORY = 1536 * 1024 * 1024
RATE = 8000  # of the outline
BLOCK = RATE // 100  # 10 ms
STEPS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_"
OPENED = object()  # stands for the number of the open file in a command
START = re.compile(r"(?s)(.+)#t=([0-9]{1,6}(?:\.[0-9]{1,3})?)\Z")


def limit(event):
    return LIMITS.get(event, 1.25)


def split(value):
    """The file and the second it starts at, or None where nobody picked one."""
    found = START.match(value)
    if found and not Path(value).expanduser().is_file():
        return Path(found[1]).expanduser(), float(found[2])
    return Path(value).expanduser(), None


def join(path, start):
    return str(path) if start is None else f"{path}#t={start:g}"


def source(value):
    """The value with its file's full path, checked."""
    if not value:
        raise ValueError(f"choose a sound file: {KINDS}")
    path, start = split(value)
    try:
        path = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError(f"{path.name} is not there any more") from None
    if not path.is_file():
        raise ValueError(f"{path.name} is not a sound file")
    if path.stat().st_size > LARGEST:
        raise ValueError(f"{path.name} is too big. Choose one under 512 MB")
    return path, start


def ffmpeg(arguments, *, file=None, name="", seconds=20):
    command = ["prlimit", f"--as={MEMORY}", f"--cpu={seconds}", "ffmpeg", "-nostdin", "-hide_banner", "-nostats",
               "-loglevel", "info", "-threads", "1", "-filter_threads", "1", *arguments]
    try:
        with open(file or os.devnull, "rb") as opened:
            command = [str(opened.fileno()) if part is OPENED else part for part in command]
            done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=seconds,
                                  pass_fds=[opened.fileno()])
    except FileNotFoundError as error:
        if error.filename not in ("prlimit", "ffmpeg"):
            raise
        raise ValueError("ffmpeg is missing, so sound files cannot be read") from None
    except subprocess.TimeoutExpired:
        raise ValueError(f"{name or 'that file'} took too long to read") from None
    if done.returncode:
        raise ValueError(f"{name} has no sound that plays here. Choose an {KINDS} file")
    return done


def reader(start=None, length=LONGEST):
    """The input half of a command that reads a person's file."""
    seek = [] if start is None else ["-ss", f"{start:.3f}"]
    return ["-protocol_whitelist", "fd", "-format_whitelist", FORMATS, *seek, "-t", f"{length:.3f}",
            "-fd", OPENED, "-i", "fd:", "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1"]


def outline(path):
    """The loudest point of every 10 ms, from 0 to 32768."""
    done = ffmpeg([*reader(), "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"], file=path, name=path.name)
    samples = array.array("h")
    samples.frombytes(done.stdout[:len(done.stdout) // 2 * 2])
    peaks = [max(max(part), -min(part)) for at in range(0, len(samples), BLOCK) if (part := samples[at:at + BLOCK])]
    if max(peaks, default=0) < 33:  # -60 dB
        raise ValueError(f"{path.name} has no sound in it")
    return peaks


def heard(peaks, event):
    """The blocks that can be heard, first and last, and whether that is more than the event plays."""
    floor = max(peaks) / 100
    loud = [at for at, peak in enumerate(peaks) if peak > floor]
    first, last = max(0, loud[0] - 1), min(len(peaks), loud[-1] + 2)
    return first, last, last - first > limit(event) * 100 + 5  # an MP3 smears a short sound by a few blocks


def loudest_start(peaks, window):
    """Where a loud part begins: loud all the way through, louder than what came before it, and on a hit."""
    power = [0, *accumulate(peak * peak for peak in peaks)]

    def mean(first, last):
        first, last = max(0, first), min(len(peaks), last)
        return (power[last] - power[first]) / max(1, last - first)

    def score(at):
        part, onset = mean(at, at + window), mean(at, at + 10) - mean(at - 10, at)
        return part + max(0, part - mean(at - window, at)) + max(0, onset) / 2

    return max(range(max(1, len(peaks) - window + 1)), key=score)


def look(path, event):
    """What Studio draws: the outline of the file, how much of it plays, and a first pick when it is too long."""
    path, _ = source(str(path))
    peaks = outline(path)
    first, last, cut = heard(peaks, event)
    top = max(peaks)
    start = max(0, loudest_start(peaks, round(limit(event) * 100)) - 1) if cut else first
    return {"file": str(path), "name": path.name, "seconds": len(peaks) / 100, "limit": limit(event), "cut": cut,
            "first": first / 100, "from": start / 100, "length": min(limit(event), (last - first) / 100), "more": len(peaks) >= LONGEST * 100,
            "outline": "".join(STEPS[min(63, math.ceil(63 * peak / top))] for peak in peaks)}


def picked(look, start):
    """The same outline with the part a person picked."""
    if start is None or not look["cut"]:
        return look
    return look | {"from": max(0, min(start, look["seconds"] - look["length"]))}


def spoken(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02}" if seconds >= 60 else f"{seconds:.1f} seconds"


def loudness(path):
    """EBU R128 needs one 400 ms block even for a UI tick."""
    done = ffmpeg(["-i", str(path), "-af", "apad=whole_dur=0.4,ebur128", "-f", "null", "-"], name=path.name)
    return float(re.search(rb"I:\s*([-\d.]+|-?inf|nan) LUFS", done.stderr.rsplit(b"Summary:", 1)[1])[1])


@lru_cache
def house(event):
    """The level of the house sound for this event."""
    return loudness(Path(__file__).absolute().parent / "packs/glass" / f"{event}.wav")


def convert(value, event, destination):
    """Write the cue. Returns the note a person should read when only part of the file plays, or None."""
    path, start = source(value)
    longest, note = limit(event), None
    length = longest
    if start is None:
        peaks = outline(path)
        first, last, cut = heard(peaks, event)
        start, length = first / 100, min(longest, (last - first) / 100)
        if cut:
            note = (f"{path.name} is {spoken(len(peaks) / 100)} long, so its first {round(longest, 2):g} seconds play. "
                    "Open Sounds in Toggles to pick another part.")
    with tempfile.TemporaryDirectory(prefix=".sound-", dir=destination.parent) as folder:
        part, made = Path(folder, "part.wav"), Path(folder, "made.wav")
        ffmpeg([*reader(start, length), "-af", "aformat=sample_rates=48000:channel_layouts=mono|stereo",
                "-c:a", "pcm_s16le", str(part)], file=path, name=path.name)
        with wave.open(str(part), "rb") as clip:
            seconds = clip.getnframes() / clip.getframerate()
        level = loudness(part) if seconds else -math.inf
        if not level > -69:
            raise ValueError(f"there is no sound in that part of {path.name}")
        out = min(.25, seconds / 5)
        ffmpeg(["-i", str(part), "-af",
                f"volume={min(40, house(event) - level):.2f}dB,alimiter=limit=0.5:level=disabled:latency=1,"
                f"afade=t=in:d=0.003,afade=t=out:st={seconds - out:.4f}:d={out:.4f}",
                "-c:a", "pcm_s16le", "-bitexact", str(made)], name=path.name)
        made.replace(destination)
    return note
