"""Listening-free checks of a rendered score (score.py), since nobody on the project listens through the machine.

    python3 -I showoff/film/score_check.py OUTDIR [--stems DIR] [--video]

Reads OUTDIR/score.wav and OUTDIR/spectrum.json and writes OUTDIR/check.json, OUTDIR/check.txt and
OUTDIR/spectrogram.png (log frequency, section boundaries and names marked). With --video also OUTDIR/score.mp4 (the
WAV as AAC 256k under an ffmpeg showcqt picture). With --stems, each stem's hook presence: how well its sixteenth-note
chroma follows the hook's pitch classes (1 = only the hook sounding, 0 = unrelated).
"""
import argparse
import json
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from score_dsp import BAR, S16, SR, loudness, n_of, short_term, true_peak  # noqa: E402
from score_mixes import HOOK  # noqa: E402


def read_wav(p: Path) -> np.ndarray:
    with wave.open(str(p)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, w.getnchannels())
    return x.astype(float) / 32768


def joins(x: np.ndarray, times: list[float]) -> list[dict]:
    """At each section line: the biggest sample step within 2 ms, against the typical steps of the 100 ms before."""
    out = []
    d = np.abs(np.diff(x, axis=0)).max(axis=1)
    for t in times:
        i = n_of(t)
        near = d[max(i - n_of(0.002), 0):i + n_of(0.002)]
        before = d[max(i - n_of(0.1), 0):max(i - n_of(0.002), 1)]
        after = d[i + n_of(0.002):i + n_of(0.05)]
        out.append({"t": round(t, 3), "step": round(float(near.max()), 4),
                    "before": round(float(np.percentile(before, 99)), 4) if len(before) else 0.0,
                    "after": round(float(after.max()), 4)})
    return out


def bands(spec: dict, a: float, b: float) -> dict:
    fps, pre = spec["fps"], spec["pre"]
    F = np.array(spec["frames"])[int((a + pre) * fps):int((b + pre) * fps)]
    if not len(F):
        return {}
    mean, std = F.mean(axis=0), F.std(axis=0)
    flux = np.abs(np.diff(F, axis=0)).mean(axis=0) * fps          # level change per second, per band
    return {"mean": round(float(mean.mean()), 3), "movement": round(float(std.mean()), 3),
            "flux": round(float(flux.mean()), 2), "flat_bands": int(((std < 0.04) | (mean < 0.08)).sum()),
            "flat_which": [int(i) for i in np.where((std < 0.04) | (mean < 0.08))[0]],
            "low": round(float(std[:6].mean()), 3), "mid": round(float(std[6:16].mean()), 3),
            "high": round(float(std[16:].mean()), 3)}


def spectrogram_png(x: np.ndarray, marks: list[dict], path: Path) -> None:
    from PIL import Image, ImageDraw
    mono = x.mean(axis=1)
    W, H, hop, win = 1680, 420, None, 4096
    hop = max(len(mono) // W, 1)
    idx = np.arange(W)[:, None] * hop + np.arange(win)[None, :]
    idx = np.clip(idx, 0, len(mono) - 1)
    S = np.abs(np.fft.rfft(mono[idx] * np.hanning(win), axis=1))
    f = np.fft.rfftfreq(win, 1 / SR)
    rows = np.geomspace(30, 16000, H)
    cols = np.stack([np.interp(rows, f, s) for s in S], axis=1)[::-1]
    db = 20 * np.log10(cols + 1e-9)
    v = np.clip((db - db.max() + 80) / 80, 0, 1)
    rgb = np.stack([v ** 0.6, v ** 1.6, (v ** 0.9) * 0.6 + 0.4 * v ** 3], axis=-1)
    img = Image.fromarray((rgb * 255).astype(np.uint8)).convert("RGB")
    canvas = Image.new("RGB", (W, H + 46), (12, 12, 16))
    canvas.paste(img, (0, 0))
    dr = ImageDraw.Draw(canvas)
    total = len(mono) / SR
    for mk in marks:
        xpix = int(mk["t"] / total * W)
        dr.line([(xpix, 0), (xpix, H + 4)], fill=(255, 255, 255), width=1)
        dr.text((xpix + 3, H + 6), mk["section"], fill=(255, 230, 120))
        dr.text((xpix + 3, H + 24), f"{mk['t']:.0f}s", fill=(180, 180, 190))
    for hzv in (100, 1000, 10000):
        y = int((1 - np.log(hzv / 30) / np.log(16000 / 30)) * (H - 1))
        dr.text((W - 50, y - 6), f"{hzv}Hz", fill=(200, 200, 200))
    canvas.save(path)


def hook_presence(x: np.ndarray, bars: int = 4) -> float:
    """Mean correlation between the stem's 12-bin chroma and the hook's pitch class, per sixteenth that starts a
    hook note (bass and drums are in there too, so 0.3 to 0.6 is a clear hook)."""
    mono = x.mean(axis=1)
    win = 4096
    f = np.fft.rfftfreq(win, 1 / SR)
    keep = (f > 400) & (f < 2500)
    pc = (np.round(12 * np.log2(np.maximum(f, 1) / 440)) + 9) % 12
    scores = []
    for b in range(bars):
        for pos, ln, m in HOOK[b % 4]:
            i = n_of(b * BAR + pos * S16 + 0.02)
            seg = mono[i:i + win]
            if len(seg) < win:
                continue
            mag = np.abs(np.fft.rfft(seg * np.hanning(win))) ** 2
            chroma = np.array([mag[keep & (pc == k)].sum() for k in range(12)])
            chroma /= chroma.sum() + 1e-12
            scores.append(chroma[m % 12])
    return round(float(np.mean(scores)), 3)


def hook_share(bars: int = 4) -> dict:
    """How far the hook stands out of each mix: each stem's four bars rendered with and without the hook (same seeds,
    so the difference is the hook layer), then the hook layer's level against everything else, in the 300 Hz to
    5 kHz band where a melody is heard. Around 0 dB or above: the hook leads; below -6 dB: it is buried."""
    import score
    import score_mixes
    from score_dsp import filt
    out = {}
    for mix in score_mixes.FULL + score_mixes.TREATMENTS:
        p = dict(section=f"stem-{mix}", mix=mix, bar=1, bars=bars, anchor=1, solo=True, accents={}, last=False)
        score_mixes.MUTE_HOOK = False
        full = score.render_piece(p)[0][:n_of(bars * BAR)]
        score_mixes.MUTE_HOOK = True
        rest = score.render_piece(p)[0][:n_of(bars * BAR)]
        score_mixes.MUTE_HOOK = False
        h = filt(full - rest, lo=300, hi=5000)
        r = filt(rest, lo=300, hi=5000)
        out[mix] = round(10 * np.log10((h ** 2).mean() / ((r ** 2).mean() + 1e-12)), 1)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--stems", type=Path)
    ap.add_argument("--video", action="store_true")
    a = ap.parse_args()
    x = read_wav(a.out / "score.wav")
    spec = json.loads((a.out / "spectrum.json").read_text())
    marks = spec["marks"]
    total = len(x) / SR
    rep = {"seconds": total, "peak_dbfs": round(20 * np.log10(np.abs(x).max()), 2),
           "true_peak_dbfs": round(20 * np.log10(true_peak(x)), 2),
           "dc": [round(float(v), 6) for v in x.mean(axis=0)],
           "clipped_samples": int((np.abs(x) >= 32766 / 32768).sum()),
           "integrated": round(loudness(x), 2)}
    st, tc = short_term(x)
    secs = []
    for i, mk in enumerate(marks):
        t0 = mk["t"]
        t1 = marks[i + 1]["t"] if i + 1 < len(marks) else total
        sel = (tc - 1.5 >= t0) & (tc + 1.5 <= t1)
        row = {"section": mk["section"], "mix": mk["deck"], "t": t0, "bars": mk["bars"],
               "integrated": round(loudness(x[n_of(t0):n_of(t1)]), 2),
               "short_max": round(float(st[sel].max()), 2) if sel.any() else None,
               "short_min": round(float(st[sel].min()), 2) if sel.any() else None}
        row.update(bands(spec, t0, t1))
        secs.append(row)
    rep["sections"] = secs
    bar_lines = [mk["t"] for mk in marks[1:]]
    roul = next((mk for mk in marks if mk["deck"] == "roulette"), None)
    if roul:
        bar_lines += [roul["t"] + k * BAR for k in range(1, roul["bars"])]
        rep["roulette_bars"] = [{"bar": k + 1, "mix": roul["decks"][k],
                                 "integrated": round(loudness(x[n_of(roul["t"] + k * BAR):n_of(roul["t"] + (k + 1) * BAR)]), 2)}
                                for k in range(roul["bars"])]
    rep["joins"] = joins(x, sorted(bar_lines))
    if a.stems:
        rep["stems"] = {p.stem: {"integrated": round(loudness(read_wav(p)[:n_of(4 * BAR)]), 2),
                                 "hook": hook_presence(read_wav(p))}
                        for p in sorted(a.stems.glob("*.wav"))}
        for k, v in hook_share().items():
            rep["stems"][k]["hook_vs_rest_db"] = v
    spectrogram_png(x, marks, a.out / "spectrogram.png")
    (a.out / "check.json").write_text(json.dumps(rep, indent=1))
    deck = [r["integrated"] for r in secs if r["mix"] not in ("intro", "business")]
    med = float(np.median(deck)) if deck else 0
    lines = [f"length {total:.3f} s  integrated {rep['integrated']} LUFS-ish  sample peak {rep['peak_dbfs']} dBFS  "
             f"true peak {rep['true_peak_dbfs']} dBFS  DC {rep['dc']}  clipped {rep['clipped_samples']}", "",
             f"{'section':14}{'mix':14}{'t':>6}{'bars':>5}{'int':>8}{'vs med':>8}{'st min':>8}{'st max':>8}"
             f"{'LED mean':>9}{'move':>6}{'low':>6}{'mid':>6}{'high':>6}{'flat':>5}"]
    for r in secs:
        lines.append(f"{r['section']:14}{r['mix']:14}{r['t']:6.0f}{r['bars']:5}{r['integrated']:8.2f}"
                     f"{r['integrated'] - med:8.2f}{r['short_min'] or 0:8.2f}{r['short_max'] or 0:8.2f}"
                     f"{r.get('mean', 0):9.3f}{r.get('movement', 0):6.3f}{r.get('low', 0):6.3f}{r.get('mid', 0):6.3f}"
                     f"{r.get('high', 0):6.3f}{r.get('flat_bands', 0):5}")
    if roul:
        lines += ["", "roulette bars: " + "  ".join(f"{r['mix']} {r['integrated']:.2f}" for r in rep["roulette_bars"])]
    worst = max(rep["joins"], key=lambda j: j["step"] / max(j["before"], j["after"], 1e-4))
    lines += ["", f"joins: {len(rep['joins'])} bar lines; the largest sample step within 2 ms of a line, against the "
              f"largest step in the 50 ms after it (the new bar's own attacks): worst ratio "
              f"{worst['step'] / max(worst['before'], worst['after'], 1e-4):.2f} at {worst['t']} s (above 1 would be an isolated click)"]
    if a.stems:
        lines += ["", "stems (same four bars): " + "  ".join(f"{k}: {v['integrated']:.1f} LUFS, hook chroma {v['hook']}, hook vs rest {v.get('hook_vs_rest_db')} dB" for k, v in rep["stems"].items())]
    (a.out / "check.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    if a.video:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(a.out / "score.wav"), "-filter_complex",
                        "[0:a]showcqt=s=1280x720:fps=30:bar_g=2:sono_g=4:axis=0:text=0[v]", "-map", "[v]", "-map", "0:a",
                        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", str(a.out / "score.mp4")], check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
