"""Listening-free checks of a rendered score (score.py), since nobody on the project listens through the machine.

    venv/bin/python -I showoff/film/score_check.py OUTDIR [--shape build|main|none] [--distinct] [--lowend]
                                                   [--video TITLE] [--subtitle TEXT]
    venv/bin/python -I showoff/film/score_check.py --pitch
    venv/bin/python -I showoff/film/score_check.py [OUTDIR] --hook N                   (third pass: a hook)
    venv/bin/python -I showoff/film/score_check.py OUTDIR --shape drop --events FILE    (third pass: the drop)

Reads OUTDIR/score.wav and OUTDIR/spectrum.json; writes OUTDIR/check.json, OUTDIR/check.txt, OUTDIR/spectrogram.png
(log frequency, sections marked) and OUTDIR/shape.png (loudness and onset density over time). Exit status 1 if a
check fails. What is checked, since ears cannot be:

- pitch, by construction (always): every riff, answer and bass note against the chord under it; the intended blue
  notes listed; anything else a semitone off a chord tone on a beat fails.
- ceilings: true peak under -1 dBFS, no clipped samples, DC near zero, no isolated click at any section line.
- low end: energy under 100 Hz present (a share of the whole) and mono (side/mid under 100 Hz).
- shape: short-term loudness and onset density over time as sparklines and a PNG. `--shape build` requires the
  build-and-drop excerpt's valley, ramp, gap and peak; `--shape main` requires contrast (a valley at least 10 dB
  under the peaks) while the deck sections' peaks stay within 3 dB of each other.
- distinctness (--distinct): each mix's four bars (riff and answer) rendered alone: onset density per bar, the
  share of percussive energy, spectral centroid, swing, low share, and how far the 120-400 Hz band ducks after a
  kick (the pump). Two rows too close fail.
- arrivals (always, from OUTDIR/form.json): in the two bars before and after every arrival the form prepares (a drop
  or the final hit after a build, a stop or a dip), the energy under 120 Hz, the stereo width above 200 Hz (side
  against mid) and the spectral flatness in third-octave bands from 40 Hz to 10 kHz, frame by frame (how much of the
  spectrum is filled at once: density). Each must step UP clearly at every arrival: the arrival brings more floor,
  more width and more density, not only more level.
- low end (--lowend): per mix, the share of energy under 100 Hz and its side/mid (real speakers), and the riff on a
  laptop: everything under 200 Hz filtered away, the riff's level against the rest of the mix in that band, and how
  often the riff note's pitch class is among the two strongest virtual pitches (subharmonic summation over its upper
  harmonics, the missing-fundamental pitch a listener hears) while it sounds.
- the LED bars: in the main cue, every full section moves all its bands; valleys look like valleys.
- the cold open (if the beat sheet starts with one): no arrival in it, its loudest 2 s at least 12 dB under the
  decks' and 6 dB under the boot that follows.
- the drop (--shape drop, with the cue's --events): the thread (above 6 kHz stays, under 1 kHz falls away in the
  last beats), the arrival's step up (the arrivals table), the gating as modulation of the 1-8 kHz band, the
  drums (no kick on every beat) and the share of onsets on triplet subdivisions (events and audio).
- the hook (--hook N): the catchiness list, measured on the page (score_tune.hook_report: distinct rhythmic values,
  range, repetition, the strongest note and its beat, the leap, rests at phrase ends, note count, the landing), the
  pitch check on the hook's chords, and in sound: four bars of the Original Mix rendered whole and with only the
  hook, the hook's level against everything else in 300 Hz - 5 kHz (where a tune is heard), and for a sung hook
  the pitch the voice really lands on against the written note (cents, median and worst).
--video TITLE also writes OUTDIR/score.mp4: the WAV as AAC 256k under a scrolling spectrum, TITLE burned in, each
section's name burned in while it plays, and --subtitle TEXT under the title.
"""
import argparse
import json
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import score_tune  # noqa: E402
import score_dsp  # noqa: E402
from score_dsp import BAR, BEAT, S16, SR, filt, loudness, n_of, short_term, true_peak  # noqa: E402

FONT = "/usr/share/fonts/TTF/JetBrainsMono-Bold.ttf"
SPARK = " ▁▂▃▄▅▆▇█"


def read_wav(p: Path) -> np.ndarray:
    with wave.open(str(p)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, w.getnchannels())
    return x.astype(float) / 32768


def spark(v, lo=None, hi=None) -> str:
    v = np.asarray(v, dtype=float)
    lo = np.nanmin(v) if lo is None else lo
    hi = np.nanmax(v) if hi is None else hi
    return "".join(SPARK[int(np.clip((a - lo) / max(hi - lo, 1e-9), 0, 1) * 8)] for a in v)


# ------------------------------------------------------------------------------------------------ measurements
def onsets(x: np.ndarray, hop: int = 256) -> tuple[np.ndarray, np.ndarray]:
    """Spectral flux onset strength (positive log-magnitude change, summed over bins) and its frame times."""
    mono = x.mean(axis=1)
    win = 1024
    nfr = max((len(mono) - win) // hop, 1)
    idx = np.arange(nfr)[:, None] * hop + np.arange(win)[None, :]
    S = np.log1p(30 * np.abs(np.fft.rfft(mono[idx] * np.hanning(win), axis=1)))
    flux = np.maximum(np.diff(S, axis=0), 0).sum(axis=1)
    return np.concatenate([[0.0], flux]), (np.arange(nfr) * hop + win / 2) / SR


def onset_times(x: np.ndarray, strong: float = 0.0) -> np.ndarray:
    """Onset times; `strong` > 0 keeps only onsets above that share of the loud onsets (the 95th percentile)."""
    f, t = onsets(x)
    if len(f) < 3:
        return np.array([])
    thr = max(np.median(f) + 1.0 * f.std(), strong * np.percentile(f, 95))
    pk = (f[1:-1] > f[:-2]) & (f[1:-1] >= f[2:]) & (f[1:-1] > thr)
    keep, last = [], -1.0
    for a in t[1:-1][pk]:                            # at most one onset per 50 ms
        if a - last > 0.05:
            keep.append(a)
            last = a
    return np.array(keep)


def percussive_share(x: np.ndarray) -> float:
    """Share of spectral energy that is percussive: median filtering across time (harmonic) against across frequency
    (percussive), the usual HPSS split, in numpy."""
    mono = x.mean(axis=1)
    win, hop = 2048, 512
    nfr = max((len(mono) - win) // hop, 1)
    idx = np.arange(nfr)[:, None] * hop + np.arange(win)[None, :]
    S = np.abs(np.fft.rfft(mono[idx] * np.hanning(win), axis=1))
    k = 8
    pad_t = np.pad(S, ((k, k), (0, 0)), mode="edge")
    H = np.median(np.stack([pad_t[i:i + nfr] for i in range(2 * k + 1)]), axis=0)
    pad_f = np.pad(S, ((0, 0), (k, k)), mode="edge")
    Pm = np.median(np.stack([pad_f[:, i:i + S.shape[1]] for i in range(2 * k + 1)]), axis=0)
    mask = Pm ** 2 / (Pm ** 2 + H ** 2 + 1e-12)
    return float((mask * S ** 2).sum() / ((S ** 2).sum() + 1e-12))


def centroid(x: np.ndarray) -> float:
    mono = x.mean(axis=1)
    X = np.abs(np.fft.rfft(mono)) ** 2
    f = np.fft.rfftfreq(len(mono), 1 / SR)
    return float((X * f).sum() / (X.sum() + 1e-12))


def swing(x: np.ndarray) -> float:
    """Mean lateness (ms) of onsets near the off sixteenths against the onsets near the on sixteenths."""
    ts = onset_times(x)
    if not len(ts):
        return 0.0
    q = ts / S16
    near = np.round(q)
    off = (q - near) * S16 * 1000
    odd = (near % 2 == 1) & (np.abs(off) < 40)
    even = (near % 2 == 0) & (np.abs(off) < 40)
    if not odd.any() or not even.any():
        return 0.0
    return float(off[odd].mean() - off[even].mean())


def low_end(x: np.ndarray) -> dict:
    lo = filt(x, hi=100, order=3)
    mid = (lo[:, 0] + lo[:, 1]) / 2
    side = (lo[:, 0] - lo[:, 1]) / 2
    return {"low_share_db": round(10 * np.log10((lo ** 2).sum() / ((x ** 2).sum() + 1e-12)), 1),
            "low_side_db": round(10 * np.log10((side ** 2).mean() / ((mid ** 2).mean() + 1e-12) + 1e-12), 1),
            "low_peak": round(float(np.abs(lo).max()), 3)}


def duck(x: np.ndarray) -> float:
    """dB the 300-1200 Hz band (bass harmonics, stabs and pads, above the kick's body and clear of the snare's) sits
    lower just after beats 1 and 3 than just before the next beat: positive means a sidechain pump."""
    band = filt(x.mean(axis=1), lo=300, hi=1200, order=2)
    e = []
    for i in range(0, int(len(band) / SR / BEAT) - 1, 2):
        t = i * BEAT
        a, b = n_of(t + 0.02), n_of(t + 0.07)
        c, d = n_of(t + BEAT - 0.12), n_of(t + BEAT - 0.03)
        e.append(10 * np.log10(((band[c:d] ** 2).mean() + 1e-12) / ((band[a:b] ** 2).mean() + 1e-12)))
    return round(float(np.median(e)), 1) if e else 0.0


# ------------------------------------------------------------------------------------------------ pictures
def spectrogram_png(x: np.ndarray, marks: list[dict], path: Path, rng_db: float = 70) -> None:
    from PIL import Image, ImageDraw
    mono = x.mean(axis=1)
    W, H, win = 1680, 420, 4096
    hop = max(len(mono) // W, 1)
    idx = np.clip(np.arange(W)[:, None] * hop + np.arange(win)[None, :], 0, len(mono) - 1)
    S = np.abs(np.fft.rfft(mono[idx] * np.hanning(win), axis=1))
    f = np.fft.rfftfreq(win, 1 / SR)
    rows = np.geomspace(30, 16000, H)
    cols = np.stack([np.interp(rows, f, s) for s in S], axis=1)[::-1]
    db = 20 * np.log10(cols + 1e-9)
    v = np.clip((db - db.max() + rng_db) / rng_db, 0, 1)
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


def shape_png(st, tc, dens, dt, marks, total, path: Path, extra=None, arrivals_t=()) -> None:
    """Loudness (yellow), onsets per second (blue bars), floor under 120 Hz (red), width above 200 Hz (cyan) over
    time; sections marked, arrivals marked with a triangle."""
    from PIL import Image, ImageDraw
    W, H = 1680, 420
    img = Image.new("RGB", (W, H), (12, 12, 16))
    dr = ImageDraw.Draw(img)
    top, bot = 22, H - 34
    lo, hi = -40.0, max(-4.0, float(np.max(st)) + 1)
    dm = max(float(np.max(dens)), 1e-9)
    for i, d in enumerate(dens):
        x0, x1 = int(i * dt / total * W), int((i + 1) * dt / total * W)
        dr.rectangle([x0, int(bot - d / dm * 90), max(x1 - 1, x0), bot], fill=(45, 105, 170))
    ypix = lambda v, a, b: int(top + (1 - (np.clip(v, a, b) - a) / (b - a)) * (bot - top))  # noqa: E731
    if extra:
        cs = [((i + 0.5) * dt / total * W) for i in range(len(extra))]
        lowp = [(int(c), ypix(e.get("low_db", -90), -60, -6)) for c, e in zip(cs, extra) if e]
        widp = [(int(c), ypix(e.get("width_db", -40), -30, 0)) for c, e in zip(cs, extra) if e]
        if len(lowp) > 1:
            dr.line(lowp, fill=(230, 80, 80), width=2)
        if len(widp) > 1:
            dr.line(widp, fill=(80, 210, 220), width=1)
    pts = [(int(t / total * W), ypix(v, lo, hi)) for t, v in zip(tc, st)]
    if len(pts) > 1:
        dr.line(pts, fill=(255, 200, 80), width=2)
    for mk in marks:
        xp = int(mk["t"] / total * W)
        dr.line([(xp, top), (xp, H)], fill=(120, 120, 130))
        dr.text((xp + 3, H - 28), mk["section"], fill=(255, 230, 120))
        dr.text((xp + 3, H - 15), f"{mk['t']:.0f}s", fill=(170, 170, 180))
    for t in arrivals_t:
        xp = int(t / total * W)
        dr.polygon([(xp - 6, top - 2), (xp + 6, top - 2), (xp, top + 9)], fill=(255, 255, 255))
    dr.text((6, 4), f"loudness (yellow, {lo:.0f}..{hi:.0f} LUFS short-term)   onsets/s (blue)   floor under 120 Hz "
                    f"(red, -60..-6 dB)   width above 200 Hz (cyan, -30..0 dB)   arrivals (white)", fill=(220, 220, 220))
    img.save(path)


# ------------------------------------------------------------------------------------------------ the LED bars
def bands(spec: dict, a: float, b: float) -> dict:
    fps, pre = spec["fps"], spec["pre"]
    F = np.array(spec["frames"])[int((a + pre) * fps):int((b + pre) * fps)]
    if not len(F):
        return {}
    mean, std = F.mean(axis=0), F.std(axis=0)
    return {"led_mean": round(float(mean.mean()), 3), "led_move": round(float(std.mean()), 3),
            "flat_bands": int(((std < 0.04) | (mean < 0.08)).sum())}


def joins(x: np.ndarray, times: list[float]) -> list[dict]:
    """At each section line: the biggest sample step within 2 ms, against the steps around it."""
    out = []
    d = np.abs(np.diff(x, axis=0)).max(axis=1)
    for t in times:
        i = n_of(t)
        near = d[max(i - n_of(0.002), 0):i + n_of(0.002)]
        before = d[max(i - n_of(0.1), 0):max(i - n_of(0.002), 1)]
        after = d[i + n_of(0.002):i + n_of(0.05)]
        if not len(near):
            continue
        ref = max(float(np.percentile(before, 99)) if len(before) else 0.0, float(after.max()) if len(after) else 0.0,
                  1e-3)
        out.append({"t": round(t, 3), "ratio": round(float(near.max()) / ref, 2)})
    return out


# ------------------------------------------------------------------------------------------------ distinctness
def distinct_table() -> tuple[list[dict], list[str]]:
    import score
    from score_mixes import FULL, TREATMENTS
    rows, fails = [], []
    for mix in FULL + TREATMENTS:
        x = score.render_piece(score.stem_piece(mix))[0][:n_of(4 * BAR)]
        x = x / (np.abs(x).max() + 1e-9)
        rows.append({"mix": mix, "onsets_per_bar": round(len(onset_times(x, 0.5)) / 4, 1),
                     "perc_share": round(percussive_share(x), 2), "centroid_hz": int(round(centroid(x))),
                     "swing_ms": round(swing(x), 1), "duck_db": duck(x), **low_end(x)})
    keys = [("onsets_per_bar", 3.0), ("perc_share", 0.12), ("centroid_hz", 500.0), ("low_share_db", 3.0),
            ("duck_db", 3.0), ("swing_ms", 5.0)]
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            d = sum(abs(rows[i][k] - rows[j][k]) / s for k, s in keys)
            if d < 1.5:
                fails.append(f"distinct: {rows[i]['mix']} and {rows[j]['mix']} are too close (distance {d:.2f} < 1.5)")
    return rows, fails


# ------------------------------------------------------------------------------------------------ arrivals
THIRDS = 40 * 2 ** (np.arange(25) / 3)           # third-octave band edges, 40 Hz to 10 kHz, for the flatness


def window_metrics(x: np.ndarray) -> dict:
    """Floor, width and density of a passage: energy under 120 Hz (dB), side/mid above 200 Hz (dB), its spectral
    flatness (third-octave bands from 40 Hz to 10 kHz, frame by frame over 85 ms frames, averaged; 0..1, 1 is
    every band equally full at once: a measure of how much of the spectrum is filled AT ONCE, so a noise riser
    sweeping one band at a time does not count as dense), loudness."""
    if len(x) < 4096:
        return {}
    lo = filt(x, hi=120, order=4)
    hi = filt(x, lo=200, order=4)
    mid, side = (hi[:, 0] + hi[:, 1]) / 2, (hi[:, 0] - hi[:, 1]) / 2
    mono = x.mean(axis=1)
    win, hop = 4096, 2048
    nfr = max((len(mono) - win) // hop, 1)
    idx = np.clip(np.arange(nfr)[:, None] * hop + np.arange(win)[None, :], 0, len(mono) - 1)
    S = np.abs(np.fft.rfft(mono[idx] * np.hanning(win), axis=1)) ** 2
    f = np.fft.rfftfreq(win, 1 / SR)
    M = np.stack([(f >= a) & (f < b) for a, b in zip(THIRDS[:-1], THIRDS[1:])]).astype(float)
    B = S @ M.T + 1e-20
    e = B.sum(axis=1)
    keep = e > e.max() * 1e-5                              # silent frames (a stop) have no spectrum to judge
    flat = float((np.exp(np.log(B[keep]).mean(axis=1)) / B[keep].mean(axis=1)).mean())
    return {"low_db": round(10 * np.log10((lo ** 2).mean() + 1e-12), 1),
            "width_db": round(10 * np.log10((side ** 2).mean() / ((mid ** 2).mean() + 1e-12) + 1e-12), 1),
            "flat": round(flat, 3), "lufs": round(loudness(x), 1)}


ARRIVAL_STEP = {"low_db": 6.0, "width_db": 1.5, "flat": 0.05}    # the least each must climb at an arrival


def arrivals(x: np.ndarray, form: dict) -> tuple[list[dict], list[str]]:
    rows, fails = [], []
    total = len(x) / SR
    rows_ = form.get("bars", [])
    for i, r in enumerate(rows_):
        # an arrival the form prepared: a drop (or the final hit) after a build, a stop or a dip
        if not r.get("arrival") or not i or rows_[i - 1]["part"] not in ("build", "stop", "thread", "filter"):
            continue
        t = r["t"]
        if t < 2 * BAR or t + BAR > total:
            continue
        before = window_metrics(x[n_of(t - 2 * BAR):n_of(t)])
        after = window_metrics(x[n_of(t):n_of(min(t + 2 * BAR, total))])
        if not before or not after:
            continue
        step = {k: round(after[k] - before[k], 3 if k == "flat" else 1) for k in ("low_db", "width_db", "flat", "lufs")}
        ok = all(step[k] >= v for k, v in ARRIVAL_STEP.items())
        rows.append({"bar": r["bar"], "t": t, "section": r["section"], "part": r["part"], "before": before,
                     "after": after, "step": step, "ok": ok})
        if not ok:
            short = [k for k, v in ARRIVAL_STEP.items() if step[k] < v]
            fails.append(f"arrival at bar {r['bar']} ({r['section']}) does not step up in {', '.join(short)}")
    return rows, fails


def arrival_lines(rows: list[dict]) -> list[str]:
    if not rows:
        return []
    out = ["", "arrivals: two bars before -> two bars after (floor = dB under 120 Hz, width = side/mid dB above "
               "200 Hz, flat = third-octave spectral flatness, LUFS)",
           f"{'bar':>4} {'section':12}{'t':>7}  {'floor':>15}  {'width':>15}  {'flat':>13}  {'LUFS':>15}  ok"]
    for r in rows:
        b, a, s = r["before"], r["after"], r["step"]
        out.append(f"{r['bar']:4d} {r['section']:12}{r['t']:7.1f}  {b['low_db']:6.1f}>{a['low_db']:5.1f} {s['low_db']:+5.1f}"
                   f"  {b['width_db']:6.1f}>{a['width_db']:5.1f} {s['width_db']:+5.1f}  {b['flat']:5.3f}>{a['flat']:5.3f}"
                   f" {s['flat']:+.3f}  {b['lufs']:6.1f}>{a['lufs']:5.1f} {s['lufs']:+5.1f}  {'yes' if r['ok'] else 'NO'}")
    return out


# ------------------------------------------------------------------------------------------------ low end
def virtual_pitch(x: np.ndarray, lo: float = 200.0, hi: float = 5000.0) -> list[int]:
    """Pitch classes of a passage that has nothing under `lo`, strongest first, by subharmonic summation (Hermes): a
    candidate note scores the spectrum at its harmonics k*f0 inside lo..hi, weighted 0.84^(k-1). This is how a low
    note is still heard on a speaker that cannot play its fundamental: through the pattern of its upper harmonics."""
    n = 1 << int(np.ceil(np.log2(max(len(x), 4096))))
    X = np.abs(np.fft.rfft(np.pad(x, (0, n - len(x))) * np.pad(np.hanning(len(x)), (0, n - len(x)))))
    f = np.fft.rfftfreq(n, 1 / SR)
    cands = np.arange(28, 65)
    score = np.zeros(len(cands))
    for j, c in enumerate(cands):
        f0 = score_dsp.A4 * 2 ** ((c - 69) / 12)
        for k in range(1, 13):
            fk = k * f0
            if fk < lo:
                continue
            if fk > hi:
                break
            sel = (f > fk * 0.985) & (f < fk * 1.015)
            if sel.any():
                score[j] += 0.84 ** (k - 1) * X[sel].max()
    order = cands[np.argsort(score)[::-1]] % 12
    out = []
    for pc in order:
        if pc not in out:
            out.append(int(pc))
    return out


def lowend_table() -> tuple[list[dict], list[str]]:
    """Per mix, four bars (riff and answer): the floor for real speakers and the riff for a laptop's."""
    import score
    from score_mixes import FULL, TREATMENTS
    rows, fails = [], []
    for mix in FULL + TREATMENTS:
        p = score.stem_piece(mix)
        x, _, notes, _ = score.render_piece(p)
        xr, _, _, _ = score.render_piece(p, roles={"riff"})
        n = n_of(4 * BAR)
        x, xr = x[:n], xr[:n]
        g = 1 / (np.abs(x).max() + 1e-9)
        x, xr = x * g, xr * g
        hp, hpr = filt(x, lo=200, order=6), filt(xr, lo=200, order=6)
        rest = hp - hpr
        riff_db = 10 * np.log10((hpr ** 2).mean() / ((rest ** 2).mean() + 1e-12) + 1e-12)
        riff = [e for e in notes if e.get("role") == "riff" and "pitch" in e and e["t"] < 2 * BAR
                and e.get("dur", 0) >= 0.1]
        seen, hits = set(), 0
        mono = hp.mean(axis=1)
        for e in riff:
            key = round(e["t"], 3)
            if key in seen:
                continue
            seen.add(key)
            a, b = n_of(e["t"] + 0.01), n_of(e["t"] + min(e["dur"], 0.4))
            hits += int(round(e["pitch"]) % 12 in virtual_pitch(mono[a:b])[:2])
        rate = hits / max(len(seen), 1)
        lows = low_end(x)
        rows.append({"mix": mix, "low_share_db": lows["low_share_db"], "low_side_db": lows["low_side_db"],
                     "riff_vs_rest_above_200_db": round(riff_db, 1), "riff_pitch_top2": round(rate, 2),
                     "riff_notes": len(seen)})
        if mix in FULL and rate < 0.5:
            fails.append(f"low end: {mix}'s riff is not identifiable above 200 Hz ({rate:.0%} of its notes)")
    return rows, fails


# ------------------------------------------------------------------------------------------------ video
def _esc(t: str) -> str:
    return t.replace("\\", "").replace(":", "\\:").replace("'", "\u2019")


def video(out: Path, title: str, subtitle: str, marks: list[dict], total: float) -> None:
    """score.mp4: the WAV as AAC 256k under a scrolling log-frequency spectrum; the title and the line on what it
    is going for at the top, each section's name in the lower left while it plays."""
    dt = []
    for i, mk in enumerate(marks):
        t1 = marks[i + 1]["t"] if i + 1 < len(marks) else total
        name = mk["section"] if mk["deck"] in (mk["section"], "roulette") or mk["deck"] == "intro" else \
            f"{mk['section']} ({mk['deck']})"
        if mk["deck"] == "roulette":
            name = "roulette: " + " / ".join(mk.get("decks", []))
        if mk.get("flips"):                       # a flips section: the mix playing now, flip by flip
            fl = mk["flips"] + [[t1, ""]]
            for (ta, mix), (tb, _) in zip(fl, fl[1:]):
                dt.append(f"drawtext=fontfile={FONT}:text='{_esc(mk['section'] + ': ' + mix)}':x=40:y=h-90:"
                          f"fontsize=36:fontcolor=0xffe680:box=1:boxcolor=black@0.6:boxborderw=12:"
                          f"enable='between(t,{ta:.3f},{tb:.3f})'")
            continue
        dt.append(f"drawtext=fontfile={FONT}:text='{_esc(name)}':x=40:y=h-90:fontsize=36:fontcolor=0xffe680:"
                  f"box=1:boxcolor=black@0.6:boxborderw=12:enable='between(t,{mk['t']:.3f},{t1:.3f})'")
    vf = (f"[0:a]showspectrum=s=1280x720:slide=scroll:mode=combined:color=intensity:scale=log:fscale=log:"
          f"orientation=vertical:legend=0:fps=30,format=yuv420p,"
          f"drawtext=fontfile={FONT}:text='{_esc(title)}':x=40:y=30:fontsize=40:fontcolor=white:box=1:"
          f"boxcolor=black@0.6:boxborderw=14")
    if subtitle:
        vf += (f",drawtext=fontfile={FONT}:text='{_esc(subtitle)}':x=40:y=96:fontsize=22:fontcolor=0xdddddd:box=1:"
               f"boxcolor=black@0.6:boxborderw=10")
    vf += "".join("," + d for d in dt) + "[v]"
    subprocess.run(["nice", "-n", "10", "ffmpeg", "-y", "-loglevel", "error", "-i", str(out / "score.wav"),
                    "-filter_complex", vf, "-map", "[v]", "-map", "0:a", "-c:v", "libx264", "-preset", "medium",
                    "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart",
                    str(out / "score.mp4")], check=True)


# ------------------------------------------------------------------------------------------------ main
def pitch_lines() -> tuple[list[str], list[str]]:
    lines, fails = [], []
    for which in sorted(score_tune.RIFFS):
        r = score_tune.pitch_report(which)
        lines.append(f"pitch, riff {which}: {len(r['bad'])} wrong; blue notes (line, bar, sixteenth) "
                     f"{[(n, c, p) for n, c, p, _ in r['blue']]}; passing {[(n, c, p) for n, c, p, _ in r['passing']]}")
        if r["bad"]:
            fails.append(f"pitch riff {which}: {r['bad']}")
    return lines, fails


def hook_lines(n: int) -> tuple[list[str], list[str], dict]:
    """The catchiness list on the page, the pitch check on the hook's chords, and the hook in sound (see the
    module docstring)."""
    import score
    score_tune.use_hook(n)
    r = score_tune.hook_report(n)
    pr = score_tune.pitch_report()
    fails = [f"hook {n}: pitch {pr['bad']}"] if pr["bad"] else []
    lines = [f"hook {n} '{r['name']}':", score_tune.hook_text(n),
             f"  notes {r['notes']}, rhythmic values {r['rhythm_values']} {r['lengths']} (onset gaps {r['onset_values']}),"
             f" range {r['range']} semitones ({score_tune.name_of(r['low'])}..{score_tune.name_of(r['high'])}),"
             f" repeats {r['repeat_notes']:.0%} of its notes and bar 1's rhythm in {r['repeat_rhythm_bars']:.0%} of bars",
             f"  strongest note {score_tune.name_of(r['strongest']['midi'])} in bar {r['strongest']['bar']} beat "
             f"{r['strongest']['beat']:g} ({'strong' if r['strongest']['on_strong_beat'] else 'weak'} beat); leaps "
             f"{[(q['semis'], q['bar']) for q in r['leaps']]}; rest at the phrase ends {r['rest_at_phrase_ends']} "
             f"sixteenths; landing on a held chord tone: {r['landing_on_strong_chord_tone']}"]
    p = score.stem_piece("golden-era")
    x, _, notes, _ = score.render_piece(p)
    xh, _, _, _ = score.render_piece(p, roles={"hook"})
    k = n_of(4 * BAR)
    x, xh = x[:k], xh[:k]
    band = lambda y: filt(y, lo=300, hi=5000, order=4)  # noqa: E731
    hb, rb = band(xh), band(x - xh)
    lvl = 10 * np.log10((hb ** 2).mean() / ((rb ** 2).mean() + 1e-12) + 1e-12)
    r["hook_vs_rest_db"] = round(float(lvl), 1)
    lines.append(f"  in the Original Mix: the hook {lvl:+.1f} dB against everything else in 300 Hz - 5 kHz")
    if lvl < -3:
        fails.append(f"hook {n}: buried ({lvl:.1f} dB under the rest where a tune is heard)")
    if score_tune.HOOKS[n]["voice"] in ("stab_hook", "bend_lead", "whistle"):
        mono = xh.mean(axis=1)
        errs = []
        for e in notes:
            if e.get("role") != "hook" or "pitch" not in e or e["t"] >= 4 * BAR or e.get("p", {}).get("notes"):
                continue
            if e["voice"] not in ("bend_lead", "whistle"):
                continue
            a = n_of(e["t"] + min(0.12, e["dur"] * 0.5))
            b = n_of(e["t"] + max(e["dur"] * 0.9, 0.14))
            seg = mono[a:b]
            if len(seg) < n_of(0.05):
                continue
            f0, v = score_dsp.f0_track(seg / (np.abs(seg).max() + 1e-9), fmin=150, fmax=1200)
            if v.sum() < 3:
                continue
            got = 69 + 12 * np.log2(np.median(f0[v]) / score_dsp.A4)
            want = e["pitch"]
            d = 100 * (got - want)
            d = (d + 600) % 1200 - 600          # octave doublings are the same note
            errs.append(d)
            if abs(d) > 50:
                lines.append(f"    off: {e['voice']} at {e['t']:.2f} s, written "
                             f"{score_tune.name_of(int(want))}, sounded {got:.2f}")
        if errs:
            r["sung_cents_median"] = round(float(np.median(np.abs(errs))), 1)
            r["sung_cents_worst"] = round(float(np.max(np.abs(errs))), 1)
            lines.append(f"  pitch as sounded (hook alone, YIN): median {r['sung_cents_median']} cents off the written "
                         f"note, worst {r['sung_cents_worst']} ({len(errs)} notes)")
            if r["sung_cents_median"] > 30:
                fails.append(f"hook {n}: out of tune ({r['sung_cents_median']} cents)")
    return lines, fails, r


def band_db(x: np.ndarray, lo: float = 0.0, hi: float = 0.0) -> float:
    y = filt(x, lo=lo, hi=hi, order=4)
    return float(10 * np.log10((y ** 2).mean() + 1e-12))


def drop_lines(x: np.ndarray, form: dict, events: dict | None) -> tuple[list[str], list[str], dict]:
    """The Seven Lions drop, on the page (--shape drop; see the module docstring): the thread before the arrival
    (energy above 6 kHz stays while energy under 1 kHz falls away), the arrival (floor, width, flatness: the
    arrivals table), the gating (modulation of the 1-8 kHz band's envelope in the drop: depth in dB between its
    loud and quiet tenths, and the share of its modulation spectrum at 2-24 Hz, the gate and wobble rates), and the
    drums: kicks per beat (no kick on every beat) and the share of onsets on triplet subdivisions (from the events,
    exact, and from the audio's onsets folded onto the beat)."""
    lines, fails, rep = ["", "the drop:"], [], {}
    bars = form.get("bars", [])
    arr = next((r for r in bars if r["part"] == "ldrop"), None)
    if not arr:
        return [], ["drop: no ldrop bar in form.json"], {}
    ta = arr["t"]
    thread = next((r for r in bars if r["part"] == "thread"), None)
    t_thr = thread["t"] + 2 * BEAT if thread else ta - 2 * BEAT
    seg = lambda a, b: x[n_of(a):n_of(b)]  # noqa: E731
    pre, gap = seg(t_thr - 2 * BEAT, t_thr), seg(t_thr + 0.03, ta - 0.01)
    hi_pre, hi_gap = band_db(pre, lo=6000), band_db(gap, lo=6000)
    lo_pre, lo_gap = band_db(pre, hi=1000), band_db(gap, hi=1000)
    rep["thread"] = {"above_6k_before": round(hi_pre, 1), "above_6k_gap": round(hi_gap, 1),
                     "under_1k_before": round(lo_pre, 1), "under_1k_gap": round(lo_gap, 1)}
    lines.append(f"  the thread (the last {(ta - t_thr) / BEAT:g} beats): above 6 kHz {hi_pre:.1f} -> {hi_gap:.1f} dB "
                 f"({hi_gap - hi_pre:+.1f}); under 1 kHz {lo_pre:.1f} -> {lo_gap:.1f} dB ({lo_gap - lo_pre:+.1f})")
    if hi_gap < hi_pre - 12:
        fails.append("drop: the highs do not stay through the gap")
    if lo_gap > lo_pre - 30:
        fails.append("drop: the lows and mids do not fall away in the gap")
    if hi_gap < -75:
        fails.append("drop: the gap is silence, not a thread")
    end = max((r["t"] for r in bars if r["part"] in ("lions", "ldrop")), default=ta) + BAR
    body = seg(ta, end)
    b18 = filt(body, lo=1000, hi=8000, order=4).mean(axis=1)
    hop = n_of(0.005)
    env = np.sqrt(np.convolve(b18 ** 2, np.ones(hop * 2) / (hop * 2), "same"))[::hop]
    edb = 20 * np.log10(env + 1e-9)
    depth = float(np.percentile(edb, 90) - np.percentile(edb, 10))
    spec = np.abs(np.fft.rfft(env - env.mean())) ** 2
    fm = np.fft.rfftfreq(len(env), 0.005)
    share = float(spec[(fm >= 2) & (fm <= 24)].sum() / (spec[fm > 0.3].sum() + 1e-12))
    rep["gating"] = {"depth_db": round(depth, 1), "mod_2_24hz_share": round(share, 2)}
    lines.append(f"  gating in 1-8 kHz across the drop: envelope depth {depth:.1f} dB (loud tenth vs quiet tenth), "
                 f"{share:.0%} of its modulation at 2-24 Hz")
    if depth < 10 or share < 0.4:
        fails.append("drop: the gating does not show in 1-8 kHz")
    # drums and triplets
    if events:
        notes = [e for e in events["notes"] if ta - 0.01 <= e["t"] < end - 0.01]
        beats = int(round((end - ta) / BEAT))
        gt = lambda e: e.get("grid_t", e["t"])  # noqa: E731   (as written: the players' hands move it a few ms)
        kick_t = [gt(e) for e in notes if e["voice"] == "kick"]
        on_beat = sum(1 for i in range(beats) if any(abs(t - (ta + i * BEAT)) < 0.01 for t in kick_t))
        grid16 = lambda t: abs(((t - ta) / (BEAT / 4)) - round((t - ta) / (BEAT / 4))) * BEAT / 4 < 0.004  # noqa
        grid3 = lambda t: abs(((t - ta) / (BEAT / 6)) - round((t - ta) / (BEAT / 6))) * BEAT / 6 < 0.004  # noqa
        drum = [gt(e) for e in notes if e.get("role") == "drums"]
        allon = sorted({round(gt(e), 4) for e in notes})
        trip = lambda ts: sum(1 for t in ts if grid3(t) and not grid16(t)) / max(len(ts), 1)  # noqa: E731
        rep["drums"] = {"beats": beats, "beats_with_kick": on_beat, "kicks": len(kick_t),
                        "triplet_share_drums": round(trip(drum), 2), "triplet_share_all": round(trip(allon), 2)}
        lines.append(f"  drums (events): {len(kick_t)} kicks over {beats} beats, a kick on {on_beat} of the {beats} "
                     f"beats ({on_beat / beats:.0%}); onsets on triplet subdivisions: {trip(drum):.0%} of the drum "
                     f"hits, {trip(allon):.0%} of all onsets")
        if on_beat >= 0.9 * beats:
            fails.append("drop: a kick on every beat (four on the floor)")
    ot = onset_times(body)
    ph = (ot % BEAT) / BEAT
    tri = sum(1 for v in ph if min(abs(v - q) for q in (1 / 6, 1 / 3, 2 / 3, 5 / 6)) < 0.03)
    six = sum(1 for v in ph if min(abs(v - q) for q in (0, 0.25, 0.5, 0.75, 1.0)) < 0.03)
    rep["onsets_audio"] = {"onsets": int(len(ot)), "triplet": tri, "sixteenth": six}
    lines.append(f"  onsets in the audio (folded onto the beat): {len(ot)}, {tri} on triplet positions "
                 f"({tri / max(len(ot), 1):.0%}), {six} on the sixteenth grid")
    return lines, fails, rep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path, nargs="?")
    ap.add_argument("--shape", default="none", choices=["none", "build", "main", "drop"])
    ap.add_argument("--events", type=Path, help="the cue's events (score.py --events), for the drop's drum check")
    ap.add_argument("--distinct", action="store_true")
    ap.add_argument("--pitch", action="store_true")
    ap.add_argument("--lowend", action="store_true")
    ap.add_argument("--video", metavar="TITLE")
    ap.add_argument("--subtitle", default="")
    ap.add_argument("--hook", type=int, choices=sorted(score_tune.HOOKS))
    a = ap.parse_args()
    lines, fails = pitch_lines()
    hook_rep = None
    if a.hook:
        hl, hf, hook_rep = hook_lines(a.hook)
        lines += [""] + hl
        fails += hf
    if not a.out:
        print("\n".join(lines + fails))
        return 1 if fails else 0
    x = read_wav(a.out / "score.wav")
    spec = json.loads((a.out / "spectrum.json").read_text())
    marks = spec["marks"]
    total = len(x) / SR
    tp = 20 * np.log10(true_peak(x) + 1e-12)
    rep = {"seconds": total, "true_peak_dbfs": round(tp, 2), "dc": [round(float(v), 6) for v in x.mean(axis=0)],
           "clipped": int((np.abs(x) >= 32766 / 32768).sum()), "integrated": round(loudness(x), 2), **low_end(x)}
    if tp > -1.0:
        fails.append(f"true peak {tp:.2f} dBFS above -1")
    if rep["clipped"]:
        fails.append(f"{rep['clipped']} clipped samples")
    if max(abs(v) for v in rep["dc"]) > 1e-3:
        fails.append(f"DC {rep['dc']}")
    if rep["low_side_db"] > -12:
        fails.append(f"low end not mono enough: side/mid under 100 Hz {rep['low_side_db']} dB")
    if rep["low_share_db"] < -14:
        fails.append(f"low end too thin: {rep['low_share_db']} dB of the energy under 100 Hz")
    # shape
    st, tc = short_term(x, 2.0, 0.5)
    hb = BAR / 2
    ot = onset_times(x)
    nb = int(np.ceil(total / hb))
    dens = np.array([((ot >= i * hb) & (ot < (i + 1) * hb)).sum() / hb for i in range(nb)])
    per_bar = [loudness(x[n_of(i * BAR):n_of((i + 1) * BAR)]) for i in range(int(total // BAR))]
    rep["bar_loudness"] = [round(v, 1) for v in per_bar]
    lines += ["", f"length {total:.2f} s  integrated {rep['integrated']}  true peak {rep['true_peak_dbfs']} dBFS  "
              f"DC {rep['dc']}  clipped {rep['clipped']}",
              f"low end: {rep['low_share_db']} dB of the energy under 100 Hz, side/mid there {rep['low_side_db']} dB, "
              f"peak {rep['low_peak']}",
              f"loudness per bar    {spark(per_bar, -40, max(per_bar))}  ({min(per_bar):.1f} .. {max(per_bar):.1f})",
              f"onsets per half bar {spark(dens)}  (max {dens.max():.1f}/s)"]
    if a.shape == "build":
        # hint bars 1-2, build 3-7, the stop is the second half of bar 8, the drop from bar 9
        # the ramp is judged above 400 Hz (the roll, the riser, the opening filter), because a build saves its low end
        # for the drop: the low band must come back at least 6 dB on the drop
        hi_x, lo_x = filt(x, lo=400, order=2), filt(x, hi=120, order=2)
        bar_db = lambda y, i: 10 * np.log10((y[n_of(i * BAR):n_of((i + 1) * BAR)] ** 2).mean() + 1e-12)
        v, peak = per_bar[:2], per_bar[8:13]
        ramp_ = [bar_db(hi_x, i) for i in range(2, 7)]
        half = lambda y, t: 10 * np.log10((y[n_of(t):n_of(t + 2 * BEAT)] ** 2).mean() + 1e-12)
        low_top, low_drop = half(lo_x, 7 * BAR), half(lo_x, 8 * BAR)
        gap = x[n_of(7 * BAR + 2 * BEAT + 0.03):n_of(7 * BAR + 3 * BEAT - 0.01)]   # (the talkbox may take beat 4)
        gap_db = 20 * np.log10(np.sqrt((gap ** 2).mean()) + 1e-12)
        rep["build"] = {"valley": round(max(v), 1), "ramp_above_400": [round(r, 1) for r in ramp_],
                        "low_top_of_build": round(low_top, 1), "low_drop": round(low_drop, 1),
                        "gap_dbfs": round(gap_db, 1), "drop": round(min(peak), 1)}
        lines.append(f"build: valley {max(v):.1f} LUFS; ramp above 400 Hz {' '.join(f'{r:.1f}' for r in ramp_)} dB; "
                     f"under 120 Hz {low_top:.1f} at the top of the build, {low_drop:.1f} on the drop; gap {gap_db:.1f} "
                     f"dBFS; drop {min(peak):.1f}..{max(peak):.1f} LUFS")
        if not max(v) < min(peak) - 8:
            fails.append("build: the valley is not 8 dB under the drop")
        if not ramp_[-1] > ramp_[0] + 6 or any(b < a - 1.0 for a, b in zip(ramp_, ramp_[1:])):
            fails.append("build: the ramp does not climb 6 dB above 400 Hz")
        if not low_drop > low_top + 6:
            fails.append("build: the low end does not come back on the drop")
        if not gap_db < -60:
            fails.append(f"build: the stop is not silent ({gap_db:.1f} dBFS)")
    secs = []
    for i, mk in enumerate(marks):
        t0 = mk["t"]
        t1 = marks[i + 1]["t"] if i + 1 < len(marks) else total
        sel = (tc - 1.0 >= t0) & (tc + 1.0 <= t1)
        row = {"section": mk["section"], "mix": mk["deck"], "t": t0, "bars": mk["bars"],
               "peak": round(float(st[sel].max()), 1) if sel.any() else None,
               "floor": round(float(st[sel].min()), 1) if sel.any() else None}
        row.update(bands(spec, t0, t1))
        secs.append(row)
    rep["sections"] = secs
    if len(secs) > 1:
        lines += ["", f"{'section':14}{'mix':12}{'t':>6}{'bars':>5}{'peak':>7}{'floor':>7}{'LED mean':>9}{'move':>6}"
                      f"{'flat':>5}"]
        for r in secs:
            lines.append(f"{r['section']:14}{r['mix']:12}{r['t']:6.0f}{r['bars']:5}{r['peak'] or 0:7.1f}"
                         f"{r['floor'] or 0:7.1f}{r.get('led_mean', 0):9.3f}{r.get('led_move', 0):6.3f}"
                         f"{r.get('flat_bands', 0):5}")
    if a.shape == "main":
        deck = [r["peak"] for r in secs if r["mix"] not in ("coldopen", "intro", "business") and r["peak"] is not None]
        valley = float(np.min(st[(tc > 4) & (tc < total - 6)]))
        spread = max(deck) - min(deck)
        lines.append(f"contrast: deck peaks {min(deck):.1f}..{max(deck):.1f} (spread {spread:.1f} dB), deepest valley "
                     f"{valley:.1f} ({max(deck) - valley:.1f} dB under the top)")
        fpath = a.out / "form.json"
        form_rows = json.loads(fpath.read_text()).get("bars", []) if fpath.exists() else []
        cold = next((r for r in secs if r["mix"] == "coldopen"), None)
        if cold:                       # the cold open: nearly silent, no arrival in it, the boot a clear step above it
            boot = next((r for r in secs if r["mix"] == "intro"), None)
            arr_in = [r["bar"] for r in form_rows if r["section"] == cold["section"] and r.get("arrival")]
            lines.append(f"cold open: peak {cold['peak']:.1f} (decks peak at {max(deck):.1f}, the boot at "
                         f"{boot['peak'] if boot else float('nan'):.1f}); arrivals in it: {arr_in or 'none'}")
            if arr_in:
                fails.append(f"cold open: an arrival in it (bars {arr_in})")
            if cold["peak"] is None or cold["peak"] > max(deck) - 12:
                fails.append("cold open: not quiet (its loudest 2 s within 12 dB of the decks')")
            if boot and boot["peak"] is not None and cold["peak"] is not None and cold["peak"] > boot["peak"] - 6:
                fails.append("cold open: the boot does not step up out of it (6 dB)")
        if spread > 3.0:
            fails.append(f"shape: deck section peaks spread {spread:.1f} dB (> 3)")
        if max(deck) - valley < 10:
            fails.append("shape: no valley 10 dB under the peaks (a plateau)")
        for r in secs:
            if r["mix"] not in ("coldopen", "intro", "business", "hyperborea") and r.get("flat_bands", 0) > 2:
                fails.append(f"LED: {r['section']} has {r['flat_bands']} bands that barely move")
    lines_t = [mk["t"] for mk in marks[1:]]
    roul = next((mk for mk in marks if mk["deck"] == "roulette"), None)
    if roul:
        lines_t += [roul["t"] + k * BAR for k in range(1, roul["bars"])]
    rep["joins"] = joins(x, sorted(lines_t))
    if rep["joins"]:
        worst = max(rep["joins"], key=lambda j: j["ratio"])
        lines.append(f"joins: {len(rep['joins'])} section lines, worst step ratio {worst['ratio']} at {worst['t']} s "
                     "(above 1.5 would be an isolated click)")
        if worst["ratio"] > 1.5:
            fails.append(f"click at {worst['t']} s")
    fp = a.out / "form.json"
    form = json.loads(fp.read_text()) if fp.exists() else {}
    # call and response: the sections the form says answer (score_form.RESPONSE_ENTRY) must enter on the response
    # (bar 3 of the tune), after a section that ended on the call (bars 1-2)
    import score_form
    rows_ = form.get("bars", [])
    cyc = []
    for i, r in enumerate(rows_):
        if i and r["section"] != rows_[i - 1]["section"] and "c" in r:
            prev = rows_[i - 1]
            cyc.append(f"{r['section']} enters at bar {r['bar']} on tune bar {r['c'] + 1} (after {prev['section']} "
                       f"ended on tune bar {prev['c'] + 1})")
            if r["section"] in score_form.RESPONSE_ENTRY and (r["c"] != 2 or prev["c"] not in (0, 1)):
                fails.append(f"call and response: {r['section']} enters on tune bar {r['c'] + 1}, after tune bar "
                             f"{prev['c'] + 1} (it must answer: tune bar 3, after the call)")
    if cyc:
        lines += ["", "where each section enters the four-bar tune (1-2 the call, 3-4 the response):"] + \
                 ["  " + c for c in cyc]
    arr, f3 = arrivals(x, form)
    rep["arrivals"] = arr
    fails += f3
    lines += arrival_lines(arr)
    if a.shape == "drop":
        ev = json.loads(a.events.read_text()) if a.events and a.events.exists() else None
        dl, df, drep = drop_lines(x, form, ev)
        lines += dl
        fails += df
        rep["drop"] = drep
    if a.lowend:
        rows, f4 = lowend_table()
        rep["lowend"] = rows
        fails += f4
        lines += ["", "low end per mix (four bars): share of energy under 100 Hz, side/mid there; with everything under "
                      "200 Hz filtered away, the riff against the rest of the mix, and how often the riff note's pitch "
                      "class is among the two strongest virtual pitches",
                  f"{'mix':12}{'<100 Hz dB':>11}{'side/mid':>9}{'riff vs rest':>13}{'pitch top-2':>12}{'notes':>6}"]
        for r in rows:
            lines.append(f"{r['mix']:12}{r['low_share_db']:11.1f}{r['low_side_db']:9.1f}"
                         f"{r['riff_vs_rest_above_200_db']:13.1f}{r['riff_pitch_top2']:12.0%}{r['riff_notes']:6d}")
    if a.distinct:
        rows, f2 = distinct_table()
        rep["distinct"] = rows
        fails += f2
        lines += ["", f"{'mix':12}{'onsets/bar':>11}{'perc':>6}{'centroid':>9}{'swing ms':>9}{'duck dB':>8}{'low dB':>7}"
                      f"{'low side':>9}"]
        for r in rows:
            lines.append(f"{r['mix']:12}{r['onsets_per_bar']:11.1f}{r['perc_share']:6.2f}{r['centroid_hz']:9d}"
                         f"{r['swing_ms']:9.1f}{r['duck_db']:8.1f}{r['low_share_db']:7.1f}{r['low_side_db']:9.1f}")
    lines += [""] + (["FAIL " + f for f in fails] if fails else ["all checks pass"])
    rep["fails"] = fails
    if hook_rep:
        rep["hook"] = hook_rep
    spectrogram_png(x, marks, a.out / "spectrogram.png")
    lowc = [window_metrics(x[n_of(i * hb):n_of((i + 1) * hb)]) for i in range(nb)]
    shape_png(st, tc, dens, hb, marks, total, a.out / "shape.png", lowc, [r["t"] for r in arr])
    (a.out / "check.json").write_text(json.dumps(rep, indent=1))
    (a.out / "check.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    if a.video:
        video(a.out, a.video, a.subtitle, marks, total)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
