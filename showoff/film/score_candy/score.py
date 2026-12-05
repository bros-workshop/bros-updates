"""The film's score, as code: numpy in, a WAV and the spectrum the on-screen LED bars play out.

    python3 -I showoff/film/score.py OUTDIR [--cue main|proof] [--shots shots.json] [--stems DIR]

Writes OUTDIR/score.wav (48 kHz stereo, 16 bit) and OUTDIR/spectrum.json:
    {"fps": 60, "bands": N, "pre": seconds before film time 0, "frames": [[0..1]*N, ...], "peaks": [[...], ...],
     "marks": [{"deck": mix id, "section": section id, "t": seconds, "bars": n}, ...], "seconds": s}
`frames[i]` is the picture's frame i (film time i/fps - pre), measured from the finished mix, so the bars are true.
`--stems DIR` also writes one WAV per mix of the same four bars (the hook), for comparing the mixes side by side.

One track, every deck a mix of it (score_mixes.py): one tempo, one key, one chord cycle, one hook. The cue `main`
is scored from the beat sheet (shots.json `sections`), so a re-cut re-scores: each section is rendered in its mix
on its own buses, leveled to a common loudness, and laid on the bar line; risers lead into deck changes and an
impact lands on them, except where the section is a hard cut (business). The roulette renders each bar in the next
deck's mix (the decks come from the shots inside the roulette) while the composition carries on bar by bar.
Everything is synthesized: oscillators, noise, envelopes, FFT filters, noise-tail reverbs. No samples.
"""
import argparse
import json
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from score_dsp import (BAR, BEAT, SR, Mix, crash, filt, impact, loudness, n_of, riser, rng, true_peak)  # noqa: E402
from score_mixes import FULL, MIXES, SELF_ACCENT, TREATMENTS, Bar  # noqa: E402

HERE = Path(__file__).resolve().parent
TAIL = 4.0                    # seconds a section may ring past its end (cut to nothing at a hard cut)
HARD = {"business"}           # mixes that cut in and out hard: no riser, no impact, no tails across their edges
ROULETTE = ["hellfire", "hackerman", "hyperborea", "vaporwave", "zalgo", "golden-era"]
ARCADE = ["launcher", "shatter", "grind", "night"]
LEVEL = {"intro": -5.0, "business": -3.0}     # dB against the deck mixes (the cold open and the gag sit lower)
CEILING = -1.2                # dBFS true peak

SECTIONS = {k: v[0] for k, v in MIXES.items()}   # mix id -> bar function (importable, as before)


# ------------------------------------------------------------------------------------------------ the plan
def plan_main(shots_path: Path = HERE / "shots.json") -> list[dict]:
    """Pieces to render from the beat sheet: one per section, one per bar in the roulette."""
    sheet = json.loads(shots_path.read_text())
    shots = sheet["shots"]
    secs = sheet["sections"]
    anchor = next(s["bar"] for s in secs if s["mix"] in MIXES and s["mix"] != "intro")
    pieces = []
    for si, s in enumerate(secs):
        bar0, nb = s["bar"], s["bars"]
        inner = [sh for sh in shots if bar0 <= sh["bar"] < bar0 + nb]
        accents = {}

        def accent(at_bar: float, kind: str) -> None:        # shots may start on any beat (a beat is a quarter bar)
            whole = int(at_bar)
            accents.setdefault(whole, []).append((round((at_bar - whole) * 4, 3), kind))
        for sh in inner:
            if str(sh.get("clip", "")).endswith("-cuts"):          # a montage of hard cuts: one every two beats
                for i in range(int(round(sh["bars"] * 2))):
                    accent(sh["bar"] + i / 2, "hard")
            elif sh["bar"] > bar0 and sh.get("in") in ("cut", "prism"):
                accent(sh["bar"], "cut")
        last = si == len(secs) - 1
        base = dict(section=s["id"], anchor=anchor, accents=accents, last=last)
        if s["mix"] == "roulette":
            decks = [sh["deck"] for sh in sorted(inner, key=lambda x: x["bar"]) if sh.get("deck") in MIXES]
            decks = decks if len(decks) >= nb else ROULETTE
            for k in range(nb):
                pieces.append(dict(base, mix=decks[k % len(decks)], bar=bar0 + k, bars=1, solo=True,
                                   roulette=True, first=k == 0, last=last and k == nb - 1))
        else:
            colors = {}
            if s["id"] == "arcade":
                ordered = sorted(inner, key=lambda x: x["bar"])
                for bb in range(bar0, bar0 + nb):                  # each bar takes the game on screen at its middle
                    i, sh = next(((i, sh) for i, sh in enumerate(ordered) if sh["bar"] <= bb + 0.5 < sh["bar"] + sh["bars"]),
                                 (bb - bar0, None))
                    colors[bb] = next((c for c in ARCADE if sh and c in str(sh.get("clip", ""))), ARCADE[i % len(ARCADE)])
            mix = s["mix"] if s["mix"] in MIXES else "golden-era"
            pieces.append(dict(base, mix=mix, bar=bar0, bars=nb, colors=colors))
    return pieces


def plan_proof() -> list[dict]:
    """The first pass the owner heard: two bars per deck, a wipe every 4 s, an ending hit."""
    out = []
    for i, mix in enumerate(["golden-era", "hellfire", "hackerman", "hyperborea"]):
        out.append(dict(section=mix, mix=mix, bar=1 + 2 * i, bars=2, anchor=1, solo=True, accents={}, last=False))
    return out


CUES = {"main": plan_main, "proof": plan_proof}


# ------------------------------------------------------------------------------------------------ rendering
def render_piece(p: dict) -> tuple[np.ndarray, list[Bar]]:
    """One section (or one roulette bar) in its mix, on its own buses: stereo, its bars plus TAIL seconds."""
    fn, post, fin = MIXES[p["mix"]]
    m = Mix(p["bars"] * BAR + TAIL)
    ring = 2 if (p.get("last") and not p.get("roulette") and p["bars"] > 2 and p["mix"] == "golden-era") else 0
    bars = []
    for k in range(p["bars"]):
        g = p["bar"] + k
        b = Bar(k * BAR, g, (g - p["anchor"]) % 4, k if not p.get("roulette") else 0, p["bars"] - ring, p["section"],
                solo=p.get("solo", False), color=p.get("colors", {}).get(g, ""),
                accents=tuple(p["accents"].get(g, ())), ring=k - (p["bars"] - ring) if ring and k >= p["bars"] - ring else -1)
        fn(m, b)
        bars.append(b)
    x = m.finish(key=(p["section"], p["bar"]), **fin)
    if post:
        x = post(x, [e for b in bars for e in b.events])
    return x, bars


def body_loudness(x: np.ndarray, p: dict) -> float:
    ring = 2 if (p.get("last") and p["mix"] == "golden-era" and not p.get("roulette") and p["bars"] > 2) else 0
    return loudness(x[:n_of((p["bars"] - ring) * BAR)])


def assemble(pieces, rendered, gains, total: float, ending: bool) -> np.ndarray:
    out = np.zeros((n_of(total), 2))
    t_of = lambda p: (p["bar"] - pieces[0]["bar"]) * BAR
    for i, (p, x) in enumerate(zip(pieces, rendered)):
        t = t_of(p)
        nxt = pieces[i + 1] if i + 1 < len(pieces) else None
        hard = nxt is not None and (p["mix"] in HARD or nxt["mix"] in HARD)
        body = n_of(p["bars"] * BAR)
        y = x * 10 ** (gains[i] / 20)
        tail = np.arange(len(y) - body) / SR
        if nxt is None:
            env = np.ones_like(tail)
        elif hard:
            env = np.clip(1 - tail / 0.004, 0, 1)
        else:                                     # tails ring over the bar line, held under the new downbeat
            env = np.minimum(1, 0.45 + 0.55 * np.clip(1 - tail / 0.015, 0, 1)) * np.exp(-tail / 0.9)
        y = y.copy()
        y[body:] *= env[:, None]
        a = n_of(t)
        y = y[:len(out) - a]
        out[a:a + len(y)] += y
    # risers into deck changes, impacts on them; small impacts on every roulette bar line; light accents on cuts
    for i, p in enumerate(pieces):
        t = t_of(p)
        prev = pieces[i - 1] if i else None
        if p.get("roulette"):
            hit = impact(0.6)
            out[n_of(t):n_of(t) + len(hit)] += np.stack([hit, hit], 1)[:len(out) - n_of(t)] * 0.32
        elif prev is not None and prev["mix"] != p["mix"] and p["mix"] not in HARD and prev["mix"] not in HARD \
                and not prev.get("roulette"):
            rs = riser(BAR, (p["section"],))
            a = n_of(t) - len(rs)
            out[a:a + len(rs)] += np.stack([rs * 0.95, rs], 1) * 0.3
            hit = impact()
            out[n_of(t):n_of(t) + len(hit)] += np.stack([hit, hit], 1)[:len(out) - n_of(t)] * 0.5
        if p["mix"] not in SELF_ACCENT and not p.get("roulette"):
            for g, acc in p["accents"].items():
                for beat, kind in acc:
                    tt = (g - pieces[0]["bar"]) * BAR + beat * BEAT
                    c = crash(0.8)
                    a = n_of(tt)
                    out[a:a + len(c)] += np.stack([c * 0.9, c], 1)[:len(out) - a] * 0.16
    if ending:                                   # the proof's ending hit
        t = sum(p["bars"] for p in pieces) * BAR
        hit = impact()
        out[n_of(t):n_of(t) + len(hit)] += np.stack([hit, hit], 1)[:len(out) - n_of(t)] * 0.7
    return out


def master(x: np.ndarray) -> np.ndarray:
    x = filt(x, lo=22, order=2)                  # no DC, no subsonic drift
    x = np.tanh(x * 0.9)
    x -= x.mean(axis=0)
    fade = n_of(0.4)
    x[-fade:] *= np.linspace(1, 0, fade)[:, None] ** 2
    return x * (10 ** (CEILING / 20) / true_peak(x))


def render(cue: str = "main", shots: Path = HERE / "shots.json", verbose: bool = False) -> tuple[np.ndarray, list[dict]]:
    pieces = plan_main(shots) if cue == "main" else CUES[cue]()
    rendered = [render_piece(p)[0] for p in pieces]
    target = -16.0
    gains = [target + LEVEL.get(p["mix"], 0.0) - body_loudness(x, p) for p, x in zip(pieces, rendered)]
    ending = cue != "main"
    total = sum(p["bars"] for p in pieces) * BAR + (2.5 if ending else 0.0)
    for it in range(3):                          # level after the master too: the tanh and the riser change things
        x = master(assemble(pieces, rendered, gains, total, ending))
        groups = section_groups(pieces)
        meas = {}
        for sid, idx in groups.items():
            a, b = (pieces[idx[0]]["bar"] - pieces[0]["bar"]) * BAR, (pieces[idx[-1]]["bar"] + pieces[idx[-1]]["bars"] - pieces[0]["bar"]) * BAR
            p0 = pieces[idx[0]]
            if p0.get("last") and p0["mix"] == "golden-era" and not p0.get("roulette"):
                b -= 2 * BAR
            meas[sid] = loudness(x[n_of(a):n_of(b)])
        decks = [v for s, v in meas.items() if pieces[groups[s][0]]["mix"] not in LEVEL]
        ref = float(np.median(decks)) if decks else 0.0
        worst = 0.0
        for sid, idx in groups.items():
            want = ref + LEVEL.get(pieces[idx[0]]["mix"], 0.0)
            err = want - meas[sid]
            worst = max(worst, abs(err))
            if pieces[idx[0]].get("roulette"):          # roulette bars: level each bar on its own
                for i in idx:
                    p = pieces[i]
                    a = (p["bar"] - pieces[0]["bar"]) * BAR
                    gains[i] += float(np.clip(ref - loudness(x[n_of(a):n_of(a + BAR)]), -3, 3)) * 0.8
            else:
                for i in idx:
                    gains[i] += float(np.clip(err, -3, 3)) * 0.9
        if verbose:
            print(f"level pass {it}: worst {worst:.2f} dB", file=sys.stderr)
        if worst < 0.4:
            break
    x = master(assemble(pieces, rendered, gains, total, ending))
    marks, seen = [], set()
    for p in pieces:
        if p["section"] in seen:
            continue
        seen.add(p["section"])
        grp = [q for q in pieces if q["section"] == p["section"]]
        mk = {"deck": "roulette" if p.get("roulette") else p["mix"], "section": p["section"],
              "t": round((p["bar"] - pieces[0]["bar"]) * BAR, 4), "bars": sum(q["bars"] for q in grp)}
        if p.get("roulette"):
            mk["decks"] = [q["mix"] for q in grp]
        marks.append(mk)
    return x, marks


def section_groups(pieces) -> dict:
    g = {}
    for i, p in enumerate(pieces):
        g.setdefault(p["section"], []).append(i)
    return g


def render_stems(out: Path) -> list[Path]:
    """Each mix of the same four bars (the hook, from the top of the chord cycle), leveled alike."""
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for mix in FULL + TREATMENTS:
        p = dict(section=f"stem-{mix}", mix=mix, bar=1, bars=4, anchor=1, solo=True, accents={}, last=False)
        x, _ = render_piece(p)
        x = x[:n_of(4 * BAR + 1.5)]
        x *= 10 ** ((-16.0 + LEVEL.get(mix, 0.0) - body_loudness(x, p)) / 20)
        x = master(x)
        x *= 10 ** ((-16.0 + LEVEL.get(mix, 0.0) - loudness(x[:n_of(4 * BAR)])) / 20)
        x *= min(1.0, 10 ** (CEILING / 20) / true_peak(x))
        paths.append(write_wav(out / f"{mix}.wav", x))
    return paths


def write_wav(path: Path, x: np.ndarray) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(np.round(np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return path


# ------------------------------------------------------------------------------------------------ the bars
def spectrum(x: np.ndarray, fps: int = 60, bands: int = 24, pre: float = 0.0) -> dict:
    """What the LED bars show, per picture frame: log-spaced bands of the finished mix, fast up, slower down.

    Each band is leveled against its own loud moments over the whole cue (its 98th percentile), blended with the
    cue-wide level, so the treble bars move as much as the bass bars while quiet passages still look quiet. The
    window ends at the frame's instant: no look-ahead."""
    mono = x.mean(axis=1)
    win = 4096
    w = np.hanning(win)
    edges = np.geomspace(45, 13000, bands + 1)
    f = np.fft.rfftfreq(win, 1 / SR)
    M = np.zeros((bands, len(f)))
    for j, (lo, hi) in enumerate(zip(edges[:-1], edges[1:])):
        sel = (f >= lo) & (f < hi)
        if not sel.any():
            sel = np.abs(f - np.sqrt(lo * hi)) == np.min(np.abs(f - np.sqrt(lo * hi)))
        M[j, sel] = 1 / sel.sum()
    nframes = int((len(mono) / SR + pre) * fps)
    padded = np.concatenate([np.zeros(win), mono, np.zeros(win)])
    ends = np.array([n_of(k / fps - pre) for k in range(nframes)]) + win
    valid = ends - win >= 0
    raw = np.zeros((nframes, bands))
    for s in range(0, nframes, 512):
        e = ends[s:s + 512]
        ok = valid[s:s + 512] & (e <= len(padded))
        if not ok.any():
            continue
        idx = e[ok][:, None] - win + np.arange(win)[None, :]
        mag = np.abs(np.fft.rfft(padded[idx] * w, axis=1)) ** 2
        raw[s:s + 512][ok] = np.sqrt(mag @ M.T)
    raw *= (edges[:-1] / 200) ** 0.45                    # tilt: music falls off with frequency, the eye wants balance
    db = 20 * np.log10(raw + 1e-9)
    loud = db[(db.max(axis=1) > db.max() - 60)]
    ref_band = np.percentile(loud, 98, axis=0) if len(loud) else db.max(axis=0)
    ref_all = ref_band.max()
    own = np.clip((db - ref_band + 34) / 34, 0, 1)
    glob = np.clip((db - ref_all + 42) / 42, 0, 1)
    lvl = np.clip(0.65 * own + 0.35 * glob, 0, 1) ** 1.15
    out = np.zeros_like(lvl)
    peak = np.zeros_like(lvl)
    cur = np.zeros(bands)
    pk = np.zeros(bands)
    for k in range(nframes):
        cur = np.maximum(lvl[k], cur * 0.86)
        pk = np.maximum(cur, pk - 0.012)
        out[k], peak[k] = cur, pk
    return {"fps": fps, "bands": bands, "pre": pre,
            "frames": np.round(out, 3).tolist(), "peaks": np.round(peak, 3).tolist()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--cue", default="main", choices=sorted(CUES))
    ap.add_argument("--shots", type=Path, default=HERE / "shots.json", help="the beat sheet the main cue is scored from")
    ap.add_argument("--pre", type=float, default=3.0, help="seconds of picture before film time 0 (the take's run-up)")
    ap.add_argument("--stems", type=Path, help="also write one WAV per mix of the same four bars here")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    x, marks = render(a.cue, a.shots, a.verbose)
    write_wav(a.out / "score.wav", x)
    spec = spectrum(x, pre=a.pre)
    spec["marks"] = marks
    spec["seconds"] = round(len(x) / SR, 3)
    (a.out / "spectrum.json").write_text(json.dumps(spec, separators=(",", ":")))
    if a.stems:
        render_stems(a.stems)
    print(json.dumps({"seconds": spec["seconds"], "frames": len(spec["frames"]), "marks": marks}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
