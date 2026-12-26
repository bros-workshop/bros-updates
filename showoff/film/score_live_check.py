"""Check the decoded, spliced Opus files as heard by the live player. No audio device."""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score_check import window_metrics, ARRIVAL_STEP
from score_cues import cues, parts
from score_dsp import SR, short_term
from score_live import BAR, BEAT, decode


def measure(x):
    run = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-f", "f32le", "-ar", str(SR),
                          "-ac", "2", "-i", "-", "-af", "ebur128=peak=true:framelog=verbose", "-f", "null", "-"],
                         input=x.astype("<f4").tobytes(), stderr=subprocess.PIPE, check=True)
    report = run.stderr.decode().split("Summary:")[-1]
    return tuple(float(re.search(key + r":\s+(-?[0-9.]+)", report)[1]) for key in ("I", "Peak"))


def join(sheet, audio, path, count=0):
    tracks = []
    for name in path:
        data = audio[name]
        size = sheet["segments"][name]["body_samples"]
        if name == "studio" and count:
            tracks.append((data[:2*BAR], 2*BAR))
            tracks.extend([(audio["H-studio"], BAR)] * count)
            data, size = data[2*BAR:], size - 2*BAR
        tracks.append((data, size))
        if "H-" + name in audio:
            tracks.extend([(audio["H-" + name], BAR)] * count)
    mix = np.zeros((sum(n for _, n in tracks), 2), np.float32)
    a = 0
    for track, n in tracks:
        mix[a:a+len(track)] += track
        if a:
            assert abs(mix[a] - mix[a-1]).max() < .012, f"step at {a/SR}s"
        a += n
    return mix


def steps(name, before, after):
    a, b = window_metrics(before), window_metrics(after)
    diff = {key: round(float(b[key] - a[key]), 3) for key in ARRIVAL_STEP}
    print(f"{name:18}  {diff}")
    return [name + " " + key for key, threshold in ARRIVAL_STEP.items() if diff[key] < threshold]


def check(folder):
    sheet = json.loads((folder / "cues.json").read_text())
    assert sheet == cues()
    audio, problems = {}, []
    for name, item in sheet["segments"].items():
        path = folder / item["audio"]
        spec = folder / item["spectrum"]
        x = audio[name] = decode(path)
        assert len(x) == item["body_samples"] + item["tail_samples"]
        assert 0 <= item["tail_samples"] <= BAR
        data = json.loads(spec.read_text())
        assert data["seconds"] == len(x) / SR and (data["fps"], data["bands"], data["pre"]) == (60, 24, 0)
        for key in ("frames", "peaks"):
            v = np.array(data[key])
            assert v.shape == (len(x) // 800, 24) and v.min() >= 0 and v.max() <= 1
        lu, peak = measure(x)
        print(f"{name:18} {len(x):8} samples {path.stat().st_size:7} + {spec.stat().st_size:7} bytes "
              f"{lu:6.1f} LUFS {peak:6.1f} dBTP", flush=True)
        if peak > -1:
            problems.append(name + " true peak")
    assert len(audio["nightmarket"]) == 4*BAR and len(audio["H-nightmarket"]) == BAR
    assert [p["c"] for p in parts("nightmarket")] == [2, 3, 0, 1]
    assert sheet["segments"]["nightmarket"]["next"] == ["business", "zalgo", "H-nightmarket"]
    assert sheet["segments"]["H-nightmarket"]["next"] == ["H-nightmarket", "business", "zalgo"]
    lengths = dict(default=66, zalgo=71, skip=60, zalgo_skip=64)
    for name, bars in list(lengths.items()):
        fallback = name + "_without_nightmarket"
        lengths[fallback] = bars - 4
        path = sheet["paths"][name]
        assert path[path.index("vaporwave")+1] == "nightmarket"
        assert sheet["paths"][fallback] == [s for s in path if s != "nightmarket"]
    assert sheet["paths"].keys() == lengths.keys()
    for name, bars in lengths.items():
        path = sheet["paths"][name]
        for a, b in zip(path, path[1:]):
            assert b in sheet["segments"][a]["next"]
            hold = "H-" + a
            if hold in audio:
                assert hold in sheet["segments"][a]["next"]
                assert b in sheet["segments"][hold]["next"]
        x = join(sheet, audio, path)
        assert len(x) == bars * BAR
        lu, peak = measure(x)
        print(name, bars, "bars", lu, "LUFS", peak, "dBTP")
        if abs(lu + 15.2) > .6 or peak > -1:
            problems.append(name + " levels")
        if name == "default":
            cold = short_term(x[:4*BAR], 2, .25)[0].max()
            hot = short_term(x, 2, .25)[0].max()
            print(f"cold open below loudest 2 s by {hot-cold:.1f} dB")
            assert hot - cold >= 12
            for bar in (21, 27, 33, 39, 45, 49, 61, 65):
                a = (bar - 1) * BAR
                problems.extend(steps(f"bar {bar}", x[a-2*BAR:a], x[a:a+2*BAR]))
        if name in ("zalgo", "zalgo_without_nightmarket"):
            for bar in ((53, 66) if name == "zalgo" else (49, 62)):
                a = (bar - 1) * BAR
                problems.extend(steps(f"bar {bar} opt-in", x[a-2*BAR:a], x[a:a+2*BAR]))
        # E1 is inside Studio. Every other hold goes after its whole segment.
        n_holds = 7 + int("zalgo" in path) + int("nightmarket" in path)
        for n in (1, 2, 3, 4):
            vamp = join(sheet, audio, path, n)
            assert len(vamp) == (bars + n * n_holds) * BAR
            if n == 4:
                assert measure(vamp)[1] <= -1
    for name, i in (("hackerman", 2), ("hyperborea", 0), ("business", 0)):
        assert parts(name)[i]["c"] == 2
    assert max(abs(audio["studio"][-BEAT+1000:]).max(),
               abs(audio["outro"][4*BAR-2*BEAT+1000:4*BAR-1000]).max()) < .0001
    thread = audio["hyperborea"][-BEAT+1200:-480]
    p = np.abs(np.fft.rfft(thread * np.hanning(len(thread))[:, None], axis=0)) ** 2
    assert np.mean(thread ** 2) > 1e-8 and p[:len(thread)*1000//SR].sum() < .001 * p.sum()
    if problems:
        raise SystemExit(", ".join(problems))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    check(ap.parse_args().folder)
