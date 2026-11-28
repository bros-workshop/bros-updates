"""Plot the bundled Burn cue at a proposed gain."""
import ctypes
import os
import struct
import sys
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
BUNDLED = HERE.parent / "assets/fwoosh-default.wav"


class SoundInfo(ctypes.Structure):
    _fields_ = [
        ("frames", ctypes.c_int64), ("samplerate", ctypes.c_int), ("channels", ctypes.c_int),
        ("format", ctypes.c_int), ("sections", ctypes.c_int), ("seekable", ctypes.c_int),
    ]


def read_custom(cue):
    if not cue.is_file():
        raise ValueError("Choose a readable audio file")
    library = ctypes.CDLL("libsndfile.so.1")
    library.sf_open.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(SoundInfo)]
    library.sf_open.restype = ctypes.c_void_p
    library.sf_close.argtypes = [ctypes.c_void_p]
    library.sf_readf_short.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_short), ctypes.c_int64]
    library.sf_readf_short.restype = ctypes.c_int64
    info = SoundInfo()
    handle = library.sf_open(os.fsencode(cue), 0x10, ctypes.byref(info))
    if not handle:
        raise ValueError("Choose an audio file supported by PipeWire")
    try:
        if not 1 <= info.channels <= 64 or info.samplerate <= 0:
            raise ValueError("Unsupported audio layout")
        count = min(info.frames, 3 * info.samplerate, 500_000 // info.channels)
        if count <= 0:
            raise ValueError("The file has no audio frames")
        data = (ctypes.c_short * (count * info.channels))()
        count = library.sf_readf_short(handle, data, count)
        channels = [iter(data)] * info.channels
        return list(zip(*channels))[:count], info.samplerate
    finally:
        library.sf_close(handle)


def waveform(cue, gain, title, subtitle=None):
    image = Image.new("RGB", (576, 324), "#1b202c")
    draw = ImageDraw.Draw(image)
    draw.text((25, 25), title, font=ImageFont.truetype("DejaVuSans.ttf", 24), fill="#f0f2fb")
    center = 176
    draw.line((25, center, 550, center), fill="#66748c")
    if gain:
        if cue == BUNDLED:
            with wave.open(str(cue), "rb") as source:
                rate = source.getframerate()
                frames = list(struct.iter_unpack("<hh", source.readframes(source.getnframes())))
        else:
            frames, rate = read_custom(cue)
        for x in range(526):
            start, end = (len(frames) * i // 526 for i in (x, x + 1))
            peak = max((abs(sample) for frame in frames[start:end] for sample in frame), default=0)
            height = min(1, peak * gain / 32768) * 82
            draw.line((25 + x, center - height, 25 + x, center + height), fill="#ff996f")
        caption = f"{len(frames) / rate:.2f} s  ·  {gain:g}× gain"
    else:
        caption = "Silent"
    draw.text((25, 275), subtitle or caption, font=ImageFont.truetype("DejaVuSans.ttf", 18), fill="#afb9cc")
    return image


def path_sample(value):
    if value and not (value.startswith("~/") or Path(value).is_absolute()):
        return waveform(BUNDLED, 0, "Burn sound file", "Enter an absolute path or ~/path.")
    if value:
        cue = Path(value).expanduser()
    else:
        personal = Path.home() / ".local/share/hyprbro/drip/fwoosh.wav"
        cue = personal if personal.is_file() else BUNDLED
    try:
        return waveform(cue, 1, "Burn cue file", str(cue.name)[:45])
    except (OSError, ValueError) as exc:
        return waveform(BUNDLED, 0, "Burn sound file", str(exc)[:55])


if __name__ == "__main__":
    mode, value, output = sys.argv[1:]
    if mode == "path":
        image = path_sample(value)
    else:
        gain = float(value)
        if not 0 <= gain <= 2:
            raise ValueError("Burn gain must be between 0 and 2")
        image = waveform(BUNDLED, gain, "Bundled Burn cue")
    image.save(output, "PNG")
