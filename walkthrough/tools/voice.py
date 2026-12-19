#!/usr/bin/env python3
"""Records Show Me Around's spoken lines (walkthrough/voice/house.toml) with Pocket TTS. A workshop tool: the tour only
plays the finished clips and never needs any of this. Nothing here plays a sound or uses the network.

    voice.py render WORK --models DIR [--takes N] [ID...]   python with pocket_tts 4 and tokenizers 0.23.3
    voice.py check  WORK --ears DIR                         python with sherpa_onnx; DIR is Parakeet TDT v2 int8
    voice.py pack   WORK                                    any python, with ffmpeg: the best takes of its sentences -> voice/*.opus

WORK holds separate sentence takes (ID_1, ID_2, ...). A | after a sentence requests a longer beat.
Only pack adds pauses, so check still rejects unintended dead air inside a sentence.
`render` keeps the takes it already has unless the line's words changed, so re-recording one line
is: edit house.toml, then run the three again. `check` writes down what Parakeet heard in every take and measures it;
`pack` only uses takes that passed, and says which lines have none. DIR for --models is the folder that holds
model.safetensors, tokenizer.json and embeddings/VOICE.safetensors."""
import argparse
import hashlib
import json
import re
import subprocess
import tomllib
import wave
from pathlib import Path

VOICE = Path(__file__).resolve().parent.parent / "voice"
LOUD = -18.0                        # LUFS, every clip
CEILINGS = .72, .6, .5, .42         # a soft limiter holds the few peaks above this, so quiet takes match too. Opus adds a
PEAK = -.5                          # little back; a clip that ends up over PEAK (dBTP) is done again with the next one
RATE = 24000


def script():
    with open(VOICE / "house.toml", "rb") as fh:
        return tomllib.load(fh)


def spoken(line):
    return line.get("say", line["words"]).replace("’", "'")


def sentences(line):
    """Render sentences independently so a pause never costs the previous word its ending."""
    def split(text):
        return re.split(r"(?<=[.!?]) +", text)

    words, voice = split(line["words"]), split(spoken(line))
    for i, (text, say) in enumerate(zip(words, voice, strict=True), 1):
        beat = text.startswith("| ")
        if "|" in text.removeprefix("| ") or (beat and i == 1):
            raise ValueError(f"misplaced beat in {line['id']}")
        yield dict(id=f"{line['id']}_{i}", words=text.removeprefix("| "), say=say.removeprefix("| "),
                   heard=line.get("heard", {}).get(str(i), text.removeprefix("| ")),
                   gap=0 if i == 1 else (.90 if beat else .55))


def take_name(line, n):
    return f"{line['id']}.{hashlib.sha256(spoken(line).encode()).hexdigest()[:8]}.{n}"


def read(path):
    import numpy as np
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768


def render(a):
    import numpy as np
    import pocket_tts
    import torch
    doc, models = script(), Path(a.models)
    # the installed package's own English settings, pointed at the files on this disk instead of the network
    text = (Path(pocket_tts.__file__).parent / "config/english.yaml").read_text()
    for key, name in (("weights_path", "model.safetensors"), ("weights_path_without_voice_cloning", "model.safetensors"),
                      ("tokenizer_path", "tokenizer.json")):
        text, hits = re.subn(rf"(?m)^(\s*){key}:.*$", rf"\g<1>{key}: {models / name}", text)
        assert hits, f"no {key} in english.yaml"
    cfg = a.work / "voice.yaml"
    cfg.write_text(text)
    torch.set_num_threads(2)
    model = pocket_tts.TTSModel.load_model(config=cfg)
    voice = model.get_state_for_audio_prompt(models / "embeddings" / f"{doc['voice']}.safetensors")
    for parent in doc["line"]:
        for line in sentences(parent):
            if a.ids and parent["id"] not in a.ids and line["id"] not in a.ids:
                continue
            for n in range(a.takes):
                out = a.work / (take_name(line, n) + ".wav")
                if out.exists():
                    continue
                torch.manual_seed(int(hashlib.sha256(out.name.encode()).hexdigest()[:8], 16))
                pcm = model.generate_audio(voice, spoken(line)).numpy().clip(-1, 1)
                part = out.with_suffix(".part")
                with wave.open(str(part), "wb") as w:
                    w.setnchannels(1), w.setsampwidth(2), w.setframerate(model.sample_rate)
                    w.writeframes((pcm * 32767).astype("<i2").tobytes())
                part.rename(out)
            print(line["id"], flush=True)


def plain(s):
    """Words as a listener would write them, so spelling differences don't count as mistakes."""
    s = s.lower().replace("’", "'")
    for was, now in (("kick flip", "kickflip"), ("all right", "alright"), ("windows's", "windows"), ("okay", "ok"), ("ctrl", "control"), ("two", "too"),
                     ("you are", "you're"), ("touch pad", "touchpad")):
        s = s.replace(was, now)
    return re.sub(r"[^a-z0-9 ]", "", s.replace("-", " ")).split()


def check(a):
    import numpy as np
    import sherpa_onnx
    d = str(a.ears) + "/"
    ears = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=d + "encoder.int8.onnx", decoder=d + "decoder.int8.onnx", joiner=d + "joiner.int8.onnx",
        tokens=d + "tokens.txt", num_threads=2, model_type="nemo_transducer")
    book = a.work / "check.json"
    heard = json.loads(book.read_text()) if book.exists() else {}
    parts = [part for line in script()["line"] for part in sentences(line)]
    for line in parts:
        for f in sorted(a.work.glob(f"{take_name(line, 0)[:-1]}*.wav")):
            if f.stem in heard:
                continue
            pcm = read(f)
            s = ears.create_stream()
            s.accept_waveform(RATE, np.concatenate([np.zeros(RATE // 4, np.float32), pcm, np.zeros(RATE // 2, np.float32)]))
            ears.decode_stream(s)
            hop = RATE // 100
            level = np.sqrt((pcm[:len(pcm) // hop * hop].reshape(-1, hop) ** 2).mean(1))
            on = np.flatnonzero(level > .008)
            start, end = (int(on[0]), int(on[-1]) + 1) if len(on) else (0, 0)
            heard[f.stem] = {"text": s.result.text.strip(), "start": start / 100, "end": end / 100,
                             "gap": float(np.diff(on).max()) / 100 if len(on) > 1 else 0.0,
                             "hot": int((np.abs(pcm) >= .999).sum()), "length": len(pcm) / RATE,
                             "tail": float(level[-3:].max()), "pitch": pitch(pcm)}
            book.write_text(json.dumps(heard, indent=1))
    for line in parts:
        takes = {k: v for k, v in heard.items() if k.startswith(take_name(line, 0)[:-1])}
        good = [k for k, v in takes.items() if not faults(line, v)]
        print(f"{line['id']}: {len(good)} of {len(takes)} good")
        if len(good) < 2:
            for v in takes.values():
                print("   ", faults(line, v), v["text"])


def pitch(pcm):
    """Median and spread of the voice's pitch: a flat take and a take that drifted off the voice both show here."""
    import numpy as np
    got = []
    for i in range(0, len(pcm) - 1200, 480):
        x = pcm[i:i + 1200]
        if np.sqrt((x ** 2).mean()) < .02:
            continue
        x = x - x.mean()
        c = np.correlate(x, x, "full")[1199:]
        k = 80 + int(c[80:400].argmax())
        if c[k] > .5 * c[0]:
            got.append(RATE / k)
    return [round(float(np.median(got)), 1), round(float(np.std(np.log2(got)) * 12), 2)] if got else [0.0, 0.0]


def faults(line, v):
    out = []
    if plain(v["text"]) not in (plain(line["words"]), plain(line.get("heard", line["words"]))):
        out.append("words")
    if v["hot"]:
        out.append("clipping")
    if v["gap"] > 1.0 or v["start"] > 1.0:
        out.append("dead air")
    if v["end"] - v["start"] < (.15 if len(line["words"].split()) == 1 else .3):
        out.append("silence")
    if v["tail"] > .03:
        out.append("cut off")
    return out


def measure(path, *before):
    log = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",
                          ",".join([*before, "ebur128=peak=true"]), "-f", "null", "-"], capture_output=True, text=True).stderr
    tail = log[log.rindex("Summary:"):]
    return float(re.search(r"I:\s+(-?[\d.]+)", tail)[1]), float(re.search(r"Peak:\s+(-?[\d.]+)", tail)[1])


def edges(wav, v):
    """Follow quieter consonants and room decay beyond the speech detector's .008 threshold.
    Allow 80 ms for a delayed release (such as a final t), 20 ms before an attack."""
    from array import array
    import sys
    with wave.open(str(wav)) as w:
        samples = array("h", w.readframes(w.getnframes()))
    if sys.byteorder != "little":
        samples.byteswap()
    hop = RATE // 200

    def extend(at, step):
        edge = at
        for i in range(at, len(samples) // hop if step > 0 else 0, step):
            lo = min(i, i + step) * hop
            if sum(x * x for x in samples[lo:lo + hop]) > hop * (.003 * 32768) ** 2:
                edge = i + step
            elif abs(i + step - edge) >= (16 if step > 0 else 4):
                break
        return edge / 200

    return extend(round(v["start"] * 200), -1), extend(round(v["end"] * 200), 1)


def join(work, chosen, path):
    """Keep the natural release and attack inside the pause. Fade only their quiet outer edges."""
    inputs, filters = [], []
    lead, tail = .06, .16
    for i, (part, name, v) in enumerate(chosen):
        wav = work / f"{name}.wav"
        inputs += ["-i", str(wav)]
        start, end = edges(wav, v)
        # Provide enough silence even when the source starts or ends right against a word.
        before = max(0, lead - start)
        duration = lead + end - start + tail
        trim = [f"atrim=start={max(0, start - lead):.3f}", "asetpts=PTS-STARTPTS",
                f"adelay={round(before * 1000)}:all=1", "apad", f"atrim=duration={duration:.3f}",
                "afade=t=in:d=0.015", f"afade=t=out:st={duration - .135:.3f}:d=0.135"]
        # The loudness meter needs at least one 400 ms block, even for “Hey.”
        level, _ = measure(wav, *trim, "apad=pad_dur=0.4")
        trim.append(f"volume={LOUD - level:.2f}dB")
        if i:
            trim.append(f"adelay={round((part['gap'] - lead - tail) * 1000)}:all=1")
        filters.append(f"[{i}:a]" + ",".join(trim) + f"[s{i}]")
    streams = "".join(f"[s{i}]" for i in range(len(chosen)))
    filters.append(f"{streams}concat=n={len(chosen)}:v=0:a=1")
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(filters),
                    "-c:a", "pcm_f32le", str(path)], check=True)


def pack(a):
    from statistics import median
    from tempfile import TemporaryDirectory
    heard = json.loads((a.work / "check.json").read_text())
    lines = [x for x in script()["line"] if not a.ids or x["id"] in a.ids]
    good = {}
    for line in lines:
        for part in sentences(line):
            good[part["id"]] = [(k, v) for k, v in heard.items()
                                if k.startswith(take_name(part, 0)[:-1]) and not faults(part, v)]
    missing = [k for k, takes in good.items() if not takes]
    if missing:
        raise SystemExit("no good take of: " + ", ".join(missing))
    tone = median(v["pitch"][0] for takes in good.values() for _, v in takes)
    size = 0
    for line in lines:
        chosen = []
        for part in sentences(line):
            takes = good[part["id"]]
            pace = median(v["end"] - v["start"] for _, v in takes)

            def score(item):
                v = item[1]
                return (abs(v["pitch"][0] - tone) / 10 + abs(v["end"] - v["start"] - pace) / pace * 5
                        - min(v["pitch"][1], 4) / 2 + max(0, v["gap"] - .7) * 4)

            chosen.append((part, *min(takes, key=score)))
        out = VOICE / f"{line['id']}.opus"
        with TemporaryDirectory(dir=a.work) as tmp:
            wav = Path(tmp) / "joined.wav"
            join(a.work, chosen, wav)
            gain = LOUD - measure(wav)[0]
            for ceiling in CEILINGS:
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-map_metadata", "-1", "-af",
                                f"volume={gain:.2f}dB,alimiter=limit={ceiling}:level=0:latency=1",
                                "-ac", "1", "-c:a", "libopus", "-b:a", "40k", "-application", "voip", "-fflags", "+bitexact",
                                "-flags:a", "+bitexact", str(out)], check=True)
                loud, peak = measure(out)
                if peak <= PEAK:
                    break
            else:
                raise SystemExit(f"too loud: {out}")
        size += out.stat().st_size
        print(f"{line['id']:22} {loud:6.1f} LUFS  {peak:5.1f} dBTP  " + " ".join(k for _, k, _ in chosen), flush=True)
    print(f"{size / 1e6:.2f} MB in all")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("do", choices=["render", "check", "pack"])
    ap.add_argument("work", type=Path)
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--models")
    ap.add_argument("--ears")
    ap.add_argument("--takes", type=int, default=6)
    args = ap.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    {"render": render, "check": check, "pack": pack}[args.do](args)
