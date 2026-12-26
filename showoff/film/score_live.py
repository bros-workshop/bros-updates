"""Render the live Show Off score. See SCORE.md for the edit and listening notes."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import score
import score_dsp as d
import score_tune as tune
from score_cues import FORMS, HOLDS, TAILS, WHEELS, cues, parts
from score_sweep import arrange, lock_hits
from score_voices import SOUND, chain

BAR = d.n_of(d.BAR)
BEAT = d.n_of(d.BEAT)
SOUND["gamergirl"] = (chain(None), dict(verb=2.3, tone=7500, wet=.31, depth=.78, rel=.15,
                                       echo_delay=.375, echo_fb=.41))
# Match peaks over two seconds. Quiet bars retain their own dynamics.
LEVEL = {"coldopen": -29, "studio": -14, "gamergirl": -11.4, "hellfire": -12,
         "hackerman": -12.4, "hyperborea": -13.7, "vaporwave": -12, "zalgo": -12, "business": -19,
         "nightmarket": -14.2, "outro": -11.4}


def deck(name):
    name = name.removeprefix("H-")
    if name == "nightmarket":
        return "vaporwave"
    return "golden-era" if name in ("studio", "outro") else name


def level(x, target, body):
    peak = d.short_term(x[:body], 2, .25)[0].max()
    return x * 10 ** ((target - peak) / 20)


def narrow(x, u):
    """Thin the entire printed mix, including returns and drum rolls, into an arrival."""
    hp = d.vcf(x, 24 * 27 ** np.sqrt(u), q=.73, poles=4, kind="hp", block=64)
    mid = hp.mean(axis=1, keepdims=True)
    return (mid + (hp - mid) * (1 - .91 * u[:, None])) * (1 - .32 * u[:, None])


def close_up(x, a, b):
    """Fade the two sides of an edit over 4 ms apiece."""
    k = d.n_of(.004)
    x[a-k:a] *= np.linspace(1, 0, k)[:, None]
    x[a:b] = 0
    if b < len(x):
        x[b:b+k] *= np.linspace(0, 1, k)[:, None]


def rewind(x):
    # Four different pieces of the bench, reverse-spun in the order Undo removes them.
    for i, (bar, beat) in enumerate(((16, 2), (14, 2), (10, 2), (9, 2))):
        a = (bar - 5) * BAR + beat * BEAT
        dst = 12 * BAR + i * BEAT
        speed = np.linspace(.55, 2.35, BEAT)
        tape = d.varispeed(x[a:a+2*BEAT][::-1], speed, start=.48 * BEAT)
        x[dst:dst+BEAT] = d.declick(tape, 14) * np.linspace(1, .24, BEAT)[:, None]
    # The mullet is a single dry chord down the phone line.
    a = 9 * BAR + 2 * BEAT
    mono = d.filt(x[a:a+2*BEAT].mean(axis=1), lo=300, hi=3400, order=4)
    x[a:a+2*BEAT] = d.declick(mono, 4)[:, None]
    close_up(x, 2 * BAR - d.n_of(.024), 2 * BAR)  # E1 can interrupt inside the file


def play(name, mix, seq, bar=1):
    plan = dict(section=name, bar=bar, bars=len(seq), mix=mix, parts=seq, accents={})
    return score.render_piece(plan, thin=False, arrange=arrange)[0]


def roulette(name):
    seq = parts(name)
    x = np.zeros(((len(seq) + 1) * BAR, 2))
    for i, (mix, q) in enumerate(zip(WHEELS[name], seq)):
        y = play(name, mix, [q], i + 1)[:2*BAR]
        y = level(y, -15 + 3 * q["climb"], BAR)
        y[BAR:] *= np.exp(-np.arange(BAR) / (.14 * d.SR))[:, None]
        x[i*BAR:(i+2)*BAR] += d.declick(y, 1)
    return x[:len(seq)*BAR]


def render(name):
    if name.startswith("H-"):
        x = play(name, deck(name), [dict(part="hold")])
        # Fold the room back into the same two seconds. Nothing leaks into Business.
        x = x.reshape(-1, BAR, 2).sum(axis=0)
        x = narrow(d.filt(x, hi=4100), np.full(BAR, .87))
        return d.declick(level(x, -25, BAR), 8)

    body = BAR * len(FORMS[name])
    if name in WHEELS:
        x = roulette(name)
    else:
        x = play(name, deck(name), parts(name))[:body + TAILS.get(name, 0) * d.SR]
        if name == "studio":
            rewind(x)
        if name == "nightmarket":
            lock_hits(x)
        x = level(x, LEVEL[name], body)
    if name in HOLDS or name in WHEELS or name == "outro":
        end = body - 2 * BAR if name == "outro" else body
        a = end - 2 * BAR
        u = np.minimum(1, np.arange(len(x[a:end])) / (2 * BAR - BEAT))
        # Carry filter state across the body/tail boundary. Pull the tape
        # toward the center early, so the optional glitch can split it apart.
        if name in ("vaporwave", "nightmarket"):
            u = u ** .44
        if name == "hackerman":
            u = u ** .55
        tail = len(x) - body
        x[a:end+tail] = narrow(x[a:end+tail], np.pad(u, (0, tail), constant_values=1))
        if tail:
            x[body:] *= np.exp(-np.arange(len(x) - body) / (.19 * d.SR))[:, None]
    if name in ("gamergirl", "hackerman") or name in WHEELS:
        a = body - (BEAT if name in WHEELS else BEAT // 2)
        x[a:] *= np.interp(np.arange(len(x)-a), [0, 600, BEAT], [1, .21, .07])[:, None]
    if name == "hellfire":
        # The last tom and roll end together. Let the room die behind the new kick.
        x[body-1200:body] *= np.linspace(1, .12, 1200)[:, None]
        x[body:] *= .12
    if name == "studio":
        close_up(x, body - BEAT, body)
    if name == "outro":
        close_up(x, 4 * BAR - 2 * BEAT, 4 * BAR)
    return d.declick(x, 3)


def master(x, name):
    # Leave headroom for Opus reconstruction and independently decoded tails.
    fade = 1.52 if name == "outro" else .005
    y = score.master(x * (1 if name.startswith("H-") else 10 ** (1.7 / 20)), fade=fade)
    # The petal transients gain nearly 2 dB on Opus reconstruction.
    return d.limit(y, -3.85 if name == "gamergirl" else -2.65)


def decode(path):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-"])
    return np.frombuffer(raw, "<f4").reshape(-1, 2)


def write(out, name, x):
    wav = out / (name + ".wav")
    target = out / "score"
    opus = target / (name + ".opus")
    ff = ["ffmpeg", "-v", "error", "-y", "-bitexact"]
    subprocess.run(ff + ["-f", "f32le", "-ar", "48000", "-ac", "2", "-i", "-", "-c:a", "pcm_s24le", wav],
                   input=x.astype("<f4").tobytes(), check=True)
    subprocess.run(ff + ["-i", wav, "-c:a", "libopus", "-b:a", "192k", "-vbr", "constrained",
                         "-bitexact", opus], check=True)
    y = decode(opus)
    assert len(y) == len(x)
    spec = score.spectrum(y)
    for key in ("frames", "peaks"):
        spec[key] = np.round(spec[key], 2).tolist()
    item = cues()["segments"][name]
    spec["seconds"] = len(y) / d.SR
    spec["marks"] = [dict(section=name, deck=deck(name) if name not in WHEELS else "roulette",
                          t=0, bars=item["bars"], **({"decks": WHEELS[name]} if name in WHEELS else {}))]
    (target / item["spectrum"]).write_text(json.dumps(spec, separators=(",", ":")))
    print(name, len(y), opus.stat().st_size, flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("names", nargs="*", help="render just these pieces")
    args = ap.parse_args()
    target = args.out / "score"
    target.mkdir(parents=True, exist_ok=True)
    sheet = cues()
    (target / "cues.json").write_text(json.dumps(sheet, indent=2) + "\n")
    tune.live_hook()
    for name in args.names or sheet["segments"]:
        write(args.out, name, master(render(name), name))


if __name__ == "__main__":
    main()
