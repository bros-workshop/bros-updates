"""The film's score, as code: a WAV and the spectrum the on-screen LED bars play out.

    venv/bin/python -I showoff/film/score.py OUTDIR [--cue main|proof|riff|hook|build|drop|flips|valley|ending|intro|hold|arcade|hellpass|vapor|pass]
                                             [--riff a|b] [--hook 3|4|5] [--a4 HZ] [--straight] [--hellfire metal|wall]
                                             [--shots FILE | --no pass | --with pass] [--stems DIR] [--events FILE]

Needs numpy and scipy (a venv; see showoff/README.md, "Regenerating the score"). The show itself only plays the
rendered files. Writes OUTDIR/score.wav (48 kHz stereo, 16 bit), OUTDIR/spectrum.json:
    {"fps": 60, "bands": N, "pre": seconds before film time 0, "frames": [[0..1]*N, ...], "peaks": [[...], ...],
     "marks": [{"deck": mix id, "section": section id, "t": seconds, "bars": n}, ...], "seconds": s}
(`frames[i]` is the picture's frame i, film time i/fps - pre, measured from the finished mix, so the bars are true)
and OUTDIR/form.json (every bar's part and the arrivals, for score_check.py). `--stems DIR` also writes one WAV per
mix of the same four bars. `--events FILE` writes the whole cue's ARRANGEMENT as JSON (every note and hit with its
time, voice, pitch, length, velocity, role and parameters, plus the effect events) and a standard MIDI file per mix
beside it (FILE stem + .MIX.mid), so another back end could play the same music.

The score is built in three layers, so the music survives a change of instruments:
    COMPOSITION   score_tune.py (riffs, answer, chords) and score_form.py (what every bar of every section does)
    ARRANGEMENT   score_mixes.py: one function per mix that writes a bar as abstract events and automation
    SOUND         score_voices.py (the voice registry, each mix's bus and post effects) on score_dsp.py
Swapping an instrument touches only the sound layer.

This is the SECOND score (the first is frozen in score_candy/). One track, every deck a mix of it: a riff in E minor
and its answer, every mix a genre flip. The cue `main` is scored from the beat sheet (shots.json `sections`).
Sections are leveled on their LOUDEST passage, not their average, so quiet parts stay quiet. Every arrival is
prepared on the page: the build's last bars are thinned (score_form.py) so the arrival brings more low end, width
and density than anything before it. A deck change is a beat switch with a break-and-heal moment on the bar line.

THIRD PASS: `--hook N` puts a hook (score_tune.HOOKS; the owner chose 5) on top of the track; every mix plays it.
The score has no voice: the synthesized "bro" was cut on the owner's word (2026-12-03). The places held open for
one (the riff's hole on beat 4 of a phrase end, the bright thread before a drop) stay in the writing; the live show
may lay the user's own recorded "bro" into them at run time (shots.json voice cues).

Excerpt cues for steering by ear: `riff`, `hook` (the hook once nearly bare, then twice in the Original Mix), `build` (near nothing, a build, a hard stop, the drop), `drop` (the Seven Lions drop: a valley, a build, the bright
thread, the drop and eight bars of it), `pass` (the first section whose mix flips
at given beats, see FLIPS, and the first bar after it; needs a beat sheet with one, --shots), `flips` (the same
four bars in four decks), `valley` (the end of the arcade, Hyperborea's valley and climb, the arrival in Vaporwave)
and `ending` (the roulette, the outro, the hit and the ring-out); the last two are cut from the main cue.
"""
import argparse
import json
import struct
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import score_dsp  # noqa: E402,F401  (fails with one line if scipy is missing)
import score_form  # noqa: E402
import score_mixes  # noqa: E402
import score_tune  # noqa: E402
from score_dsp import (BAR, BEAT, S16, SR, Mix, crush, declick, filt, limit, loudness, n_of, saturate,  # noqa: E402
                       short_term, stutter, tape, tape_stop, true_peak)
from score_form import P, form, ramp  # noqa: E402
from score_mixes import FULL, MIXES, SELF_ACCENT, TRANSPOSE, TREATMENTS, Bar, play_bar  # noqa: E402
from score_voices import SOUND, TAPE, TAPE_SEMIS, VOICES  # noqa: E402

HERE = Path(__file__).resolve().parent
TAIL = 4.0                    # seconds a section may ring past its end (cut to nothing at a hard cut)
HARD = {"business", "coldopen"}   # mixes that cut in and out hard: no glitch, no shatter, no tails across their edges
FIXED = {"coldopen": -9.0}    # sections played at a set level (dB), not leveled to TARGET: the cold open sits
                              # about 10 dB under the boot that follows it
COLD = "coldopen"             # a cold open ahead of the intro: the bars after it keep the numbers they had without it,
                              # so every seed (and so every sample) of the old opening is what the owner approved
ROULETTE = ["hackerman", "hellfire", "hyperborea", "vaporwave", "zalgo", "golden-era"]
ARCADE = ["launcher", "shatter", "grind", "night"]
LEVEL = {"intro": -1.0, "business": -6.0, "hyperborea": -1.0, "vaporwave": -0.5}   # dB on each section's peak
TARGET = -10.5                # short-term loudness (2 s windows) of each section's loudest passage, before the master
CEILING = -1.2                # dBFS true peak

SECTIONS = MIXES              # mix id -> bar function (kept for older callers)
# A lock screen: from the beat sheet's lock cue (`cues`: "do": "lock" with drag_bar, type_bar, enter_bar, cps: the
# knob slides at drag_bar, a key ticks per character typed, one more on enter); a `"locked": true` shot without a cue
# falls back to these seconds from the shot's start.
LOCK = {"knob_at": 1.2, "knob_dur": 0.7, "keys_at": 2.4, "keys_dur": 0.5}


# ------------------------------------------------------------------------------------------------ the plans
def load_sheet(path: Path | None = None, no: tuple = (), with_: tuple = ()) -> dict:
    """The beat sheet, resolved: a plain file given with --shots, or film/shots.json through sheet.load() with
    Little Bro's switches as the file sets them, overridden by `no` (switched off, e.g. ("pass",)) and `with_`
    (switched on)."""
    if path is not None:
        return json.loads(Path(path).read_text())
    import sheet
    return sheet.load({**{k: True for k in with_}, **{k: False for k in no}})


def plan_main(sheet: dict | Path | None = None) -> list[dict]:
    """Pieces to render from the beat sheet: one per section, one per bar in the roulette."""
    if not isinstance(sheet, dict):
        sheet = load_sheet(sheet)
    shots = sheet["shots"]
    secs = sheet["sections"]
    lock_cues = [c for c in sheet.get("cues", []) if c.get("do") == "lock"]
    pieces = []
    # INSERTED sections (the cold open; a section of Little Bro's that adds bars, like the pass) do not move the bar
    # numbers the music after them was written with: every seed downstream stays what it was without them
    inserted = lambda s: s["mix"] == COLD or bool(s.get("bruddy"))  # noqa: E731
    for si, s in enumerate(secs):
        gshift = sum(q["bars"] for q in secs[:si] if inserted(q))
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
            elif sh["bar"] > bar0 and sh.get("in") in ("cut", "prism") and not sh.get("joins"):
                accent(sh["bar"], "cut")            # (a shot that `joins` the one before is the same picture going on)
            if sh.get("locked") and not lock_cues:            # a lock screen without a cue: the default timing
                accent(sh["bar"] + LOCK["knob_at"] / BAR, "knob")
                n_keys = max(int(round(LOCK["keys_dur"] / 0.1)), 1)
                for i in range(n_keys + 1):
                    accent(sh["bar"] + (LOCK["keys_at"] + i * LOCK["keys_dur"] / n_keys) / BAR, "key")
        for cu in lock_cues:                                  # the lock cue (shots.json `cues`, "do": "lock")
            if not bar0 <= cu["bar"] < bar0 + nb:
                continue
            accent(cu.get("drag_bar", cu["bar"] + LOCK["knob_at"] / BAR), "knob")
            t0 = cu.get("type_bar", cu["bar"] + LOCK["keys_at"] / BAR)
            t1 = cu.get("enter_bar", t0 + LOCK["keys_dur"] / BAR)
            n_keys = max(int((t1 - t0) * BAR * cu.get("cps", 10)), 1)
            for i in range(n_keys):
                accent(t0 + i * (t1 - t0) / n_keys, "key")
            accent(t1, "key")                                 # enter
        last = si == len(secs) - 1
        base = dict(section=s["id"], accents=accents, last=last, gshift=gshift)
        if s["mix"] == "roulette":
            decks = [sh["deck"] for sh in sorted(inner, key=lambda x: x["bar"]) if sh.get("deck") in MIXES]
            decks = decks if len(decks) >= nb else ROULETTE
            parts = form("roulette", "roulette", nb)
            for k in range(nb):
                pieces.append(dict(base, mix=decks[k % len(decks)], bar=bar0 + k, bars=1, roulette=True,
                                   parts=[dict(parts[k], climb=k / max(nb - 1, 1))]))
            continue
        colors = {}
        if s["id"] == "arcade":
            ordered = sorted(inner, key=lambda x: x["bar"])
            for bb in range(bar0, bar0 + nb):                  # each bar takes the game on screen at its middle
                i, sh = next(((i, sh) for i, sh in enumerate(ordered) if sh["bar"] <= bb + 0.5 < sh["bar"] + sh["bars"]),
                             (bb - bar0, None))
                colors[bb] = next((c for c in ARCADE if sh and c in str(sh.get("clip", ""))), ARCADE[i % len(ARCADE)])
        if s["mix"] == "flips":                               # a section whose mix flips at given beats (see FLIPS)
            pieces.append(plan_flips_section(s, base, nb))
            continue
        mix = s["mix"] if s["mix"] in MIXES else "golden-era"
        parts = form(s["id"], mix, nb)
        pieces.append(dict(base, mix=mix, bar=bar0, bars=nb, colors=colors, parts=parts))
    return pieces


FLIPS = """A section whose mix flips at given beats (the mascots' hacky-sack pass across a stopped Prism wipe), in
shots.json `sections`:
    {"id": "pass", "bar": N, "bars": 5, "mix": "flips",
     "flips": [[0, "hellfire"], [3, "hackerman"], [5.5, "hellfire"], ...],   beats from the section start (any
                 multiple of a sixteenth, 0.25), the mix that plays from that beat on; the first must be at 0
     "miss": [9, 1.0],     optional: the missed high five, [beat, length in beats]: the bottom drops out
     "drop": 16}           optional: a beat on a bar line (a multiple of 4) where a real drop lands; the two
                           bars before it build and thin (the flips go on through them)
The composition carries on bar by bar underneath (as in the roulette). Every mix the list names renders the whole
section; the section is spliced from them at the flip beats: a snap (a 5 ms crossfade) after a tiny break (the
outgoing mix's last thirty-second stutters) and a small glass tick, so a flip can come a beat and a half after the
last one without a riser or an impact each time. Each mix is leveled to the same loudness first."""


def plan_flips_section(s: dict, base: dict, nb: int) -> dict:
    flips = sorted([(float(b), str(m)) for b, m in s["flips"]], key=lambda f: f[0])
    if not flips or flips[0][0] != 0 or any(m not in MIXES for _, m in flips):
        raise SystemExit(f"score: section {s['id']}: flips must start at beat 0 and name mixes ({sorted(MIXES)})")
    off = score_form.OFFSET.get(s["id"], 0)                 # where it enters the tune (score_form.OFFSET)
    parts = [P("full", c=(k + off) % 4) for k in range(nb)]
    drop = s.get("drop")
    if drop is not None:
        k = int(round(drop / 4))
        if abs(drop - 4 * k) > 1e-6 or not 0 <= k < nb:
            raise SystemExit(f"score: section {s['id']}: the drop must be on a bar line inside the section")
        parts[k] = P("drop", c=(k + off) % 4)
        for j in range(max(k - 2, 1 if k > 2 else 0), k):     # up to two bars before it build and thin
            parts[j] = P("build", c=(j + off) % 4)
    parts = ramp(parts)
    for k, q in enumerate(parts):
        q.setdefault("fill", q["part"] == "full" and k % 4 == 3 and k < nb - 1)
    return dict(base, mix=flips[0][1], mix_out=flips[-1][1], bar=s["bar"], bars=nb, parts=parts, flips=flips,
                miss=s.get("miss"), drop=drop)


def render_flips(p: dict):
    """Render a flips section (FLIPS): each named mix over the whole section, leveled alike, spliced at the flips."""
    mixes = list(dict.fromkeys(m for _, m in p["flips"]))
    outs = {}
    for mix in mixes:
        q = dict(p, mix=mix)
        x, bars, ev, fx = render_piece(q)
        g = 10 ** ((TARGET + LEVEL.get(mix, 0.0) - peak_loudness(x, q)) / 20)
        outs[mix] = (x * g, ev, fx)
    n = max(len(v[0]) for v in outs.values())
    y = np.zeros((n, 2))
    times = [b * BEAT for b, _ in p["flips"]] + [n / SR]
    xf = n_of(0.005)
    notes, fxs = [], []
    for i, ((beat, mix), t1) in enumerate(zip(p["flips"], times[1:])):
        t0 = beat * BEAT
        a, b = n_of(t0), n_of(t1) if i + 1 < len(p["flips"]) else n
        src = np.concatenate([outs[mix][0], np.zeros((max(n - len(outs[mix][0]), 0), 2))])
        seg = src[max(a - xf, 0):min(b + xf, n)].copy()
        w = np.ones(len(seg))
        if a > 0:
            w[:xf] = np.linspace(0, 1, xf)
        if b < n:
            w[-xf:] = np.linspace(1, 0, xf)
        if i + 1 < len(p["flips"]):                       # the tiny break: the last thirty-second stutters
            k = n_of(S16 / 2)
            tail = seg[-xf - k:-xf] if len(seg) > k + xf else seg
            seg[-xf - k:-xf] = declick(stutter(tail, [S16 / 4] * 2), 1)
        y[max(a - xf, 0):max(a - xf, 0) + len(seg)] += seg * w[:, None]
        notes += [dict(e, flip_mix=mix) for e in outs[mix][1] if t0 <= e["t"] < t1]
        fxs += [dict(e, flip_mix=mix) for e in outs[mix][2] if t0 <= e.get("t", 0) < t1]
        if a > 0:                                         # the heal: a small glass tick as the sack crosses
            tick = VOICES["glass"](88 + (i % 3) * 3, 0.35)
            tick = tick if tick.ndim == 2 else score_dsp.stereo(tick, 0.35 + 0.3 * (i % 2))
            y[a:a + len(tick)] += tick[:n - a] * 0.12
            notes.append({"t": round(t0, 5), "voice": "glass", "vel": 0.12, "pitch": 88 + (i % 3) * 3, "dur": 0.35,
                          "role": "fx", "bus": "dry", "pan": 0.5, "flip_mix": mix})
    if p.get("miss"):                                     # the missed high five: the bottom drops out
        mb, ml = p["miss"]
        a, b = n_of(mb * BEAT), min(n_of((mb + ml) * BEAT), n)
        seg = filt(y[a:b], lo=380, order=4)
        k = min(n_of(0.01), (b - a) // 2)
        w = np.ones(b - a)
        w[:k], w[-k:] = np.linspace(0, 1, k), np.linspace(1, 0, k)
        y[a:b] = y[a:b] * (1 - w[:, None]) + seg * w[:, None] * 0.8
        fxs.append({"fx": "miss", "t": round(mb * BEAT, 5), "dur": round(ml * BEAT, 5)})
    return y, None, notes, fxs


def plan_proof() -> list[dict]:
    """Two bars per deck, a wipe every 4 s, an ending hit (the first pass's shape)."""
    out = []
    for i, mix in enumerate(["golden-era", "hellfire", "hackerman", "hyperborea"]):
        part = "half" if mix == "hyperborea" else "full"
        out.append(dict(section=mix, mix=mix, bar=1 + 2 * i, bars=2, accents={}, last=False,
                        parts=[P(part, c=0), P(part, c=1)]))
    out.append(dict(section="end", mix="golden-era", bar=9, bars=1, accents={}, last=True, parts=[P("end", c=0)]))
    return out


def plan_riff() -> list[dict]:
    """Excerpt 1: the riff and its answer once nearly bare (one voice and a kick), then at full weight."""
    parts = [P("bare", c=k) for k in range(4)] + [P("drop", c=0), P("full", c=1), P("full", c=2), P("full", c=3),
                                                  P("end", c=0)]
    return [dict(section="riff", mix="golden-era", bar=1, bars=len(parts), accents={}, last=True, parts=parts)]


def plan_hook() -> list[dict]:
    """A hook excerpt: the hook once nearly bare (one voice, a kick, a bass note), then twice in the Original Mix
    (the second time with its twist and landing), and a ringing end."""
    parts = [P("bare", c=0), P("bare", c=1), P("drop", c=0), P("full", c=1), P("full", c=2), P("full", c=3),
             P("end", c=0)]
    return [dict(section="hook", mix="golden-era", bar=1, bars=len(parts), accents={}, last=True, parts=parts)]


def plan_build() -> list[dict]:
    """Excerpt 2: near nothing, a five-bar build (its last two bars thinned), a hard stop, the drop, five bars at
    full weight."""
    parts = [P("hint", c=0, u=0.0, u1=0.5), P("hint", c=1, u=0.5, u1=1.0)]
    parts += [P("build", c=c) for c in (2, 3, 0, 1, 2)] + [P("stop", c=3, stop=2.0)]
    parts += [P("drop", c=0), P("full", c=1), P("full", c=2), P("full", c=3, fill=True), P("full", c=0),
              P("full", c=1), P("end", c=0)]
    return [dict(section="build-drop", mix="golden-era", bar=1, bars=len(parts), accents={}, last=True,
                 parts=ramp(parts))]


def plan_drop() -> list[dict]:
    """The Seven Lions drop (third pass): a valley (the hook far off), a six-bar build whose top stays bright (the
    thread: the last two beats keep only the air), the drop, eight bars at full weight, a ringing end."""
    parts = [P("valley", c=0), P("valley", c=1)]
    parts += [P("build", c=c) for c in (2, 3, 0, 1, 2)] + [P("thread", c=3, stop=2.0)]
    parts += [P("ldrop", c=0)] + [P("lions", c=c % 4) for c in range(1, 8)] + [P("end", c=0)]
    return [dict(section="drop", mix="golden-era", bar=1, bars=len(parts), accents={}, last=True,
                 parts=score_form.runs(ramp(parts)))]


def plan_flips() -> list[dict]:
    """Excerpt 3: the same four bars as four decks, a beat switch on each bar line."""
    out, bar = [], 1
    for mix, section, part in (("golden-era", "golden-era", "full"), ("hellfire", "hellfire", "full"),
                               ("hackerman", "arcade", "double"), ("zalgo", "zalgo", "full")):
        parts = [P("drop" if mix != "golden-era" else "full", c=0)] + [P(part, c=c) for c in (1, 2, 3)]
        out.append(dict(section=section, mix=mix, bar=bar, bars=4, accents={}, last=False, parts=parts))
        bar += 4
    out.append(dict(section="end", mix="zalgo", bar=bar, bars=1, accents={}, last=True, parts=[P("end", c=0)]))
    return out


# cues cut from the main cue: (first bar, bar after the last, seconds kept after it)
# cues cut from the main cue, anchored on a section so they follow the beat sheet whatever is switched on:
# (section, bars from its first bar to the slice's first bar, bars long, seconds kept after it)
SLICES = {"valley": ("hyperborea", -1, 20, 0.0), "ending": ("roulette", 0, 12, 0.0),
          "intro": ("coldopen", 0, 14, 0.0), "hold": ("business", -4, 8, 0.0), "arcade": ("hyperborea", -3, 8, 0.0),
          "hellpass": ("pass", -3, 12, 0.0), "vapor": ("vaporwave", -2, 6, 0.0)}


def slice_bars(sheet: dict, cue: str) -> tuple[int, int, float]:
    """(first bar, bar after the last, seconds kept after it) of a slice cue on this sheet."""
    sec_id, off, n, keep = SLICES[cue]
    sec = next((s for s in sheet["sections"] if s["id"] == sec_id), None)
    if sec is None:
        raise SystemExit(f"score: --cue {cue} needs the {sec_id} section in the beat sheet")
    a = max(sec["bar"] + off, 1)
    return a, a + n, keep


CUES = {"main": plan_main, "proof": plan_proof, "riff": plan_riff, "hook": plan_hook, "build": plan_build,
        "drop": plan_drop, "flips": plan_flips, "pass": plan_main, "intro": plan_main,
        "hold": plan_main, "arcade": plan_main, "hellpass": plan_main, "vapor": plan_main,
        "valley": plan_main, "ending": plan_main}


# ------------------------------------------------------------------------------------------------ rendering
def render_piece(p: dict, roles=None, thin: bool = True, arrange=play_bar) -> tuple[np.ndarray, list[Bar], list[dict], list[dict]]:
    """One section (or one roulette bar) in its mix, on its own buses: stereo, its bars plus TAIL seconds. Returns
    the audio, the bars, the note events and the effect events (both in seconds from the piece's start, as heard)."""
    mix = p["mix"]
    post, fin = SOUND[mix]
    up, down = TAPE.get(mix, (1, 1))
    k = down / up                                      # render time per film second (a fast tape, slowed later)
    fin = dict(fin)
    if k != 1:
        fin["echo_delay"] = fin.get("echo_delay", 0.75 * BEAT) * k
    m = Mix((p["bars"] * BAR + TAIL) * k, VOICES, roles)
    gs = p.get("gshift", 0)
    m.s16 = S16 * k
    bars = []
    for i, q in enumerate(p["parts"]):
        g = p["bar"] + i
        b = Bar(i * BAR * k, g - gs, q.get("c", i % 4), i, p["bars"], p["section"], part=q["part"], u=q.get("u", 0.0),
                u1=q.get("u1", 1.0), stop=q.get("stop", 2.0), color=p.get("colors", {}).get(g, ""),
                accents=tuple(p["accents"].get(g, ())), ring=q.get("ring", -1), fill=q.get("fill", False),
                climb=q.get("climb", -1.0), s16=S16 * k, tr=TRANSPOSE.get(mix, 0),
                run=q.get("run", -1))
        if thin and q.get("thin"):
            end = b.t + (b.stop * b.beat if q["part"] == "stop" else b.bar)
            m.thin.append((b.t, end, q["thin"][0], q["thin"][1]))
        arrange(mix, m, b)
        bars.append(b)
    x = m.finish(key=(p["section"], p["bar"] - gs), **fin)
    fx = [e for b in bars for e in b.events]
    notes = m.events
    if k != 1:
        x = tape(x, up, down)
        n = n_of(p["bars"] * BAR + TAIL)
        x = np.concatenate([x, np.zeros((max(n - len(x), 0), 2))])[:n]
        s = 1 / k
        fx = [{kk: (v * s if kk in ("t", "dur", "beat") else v) for kk, v in e.items()} for e in fx]
        semis = TAPE_SEMIS[mix]
        notes = [dict(e, t=round(e["t"] * s, 5), **({"dur": round(e["dur"] * s, 5)} if "dur" in e else {}),
                      **({"pitch": round(e["pitch"] + semis, 3)} if "pitch" in e else {}), tape=round(k, 5))
                 for e in notes]
    if post:
        x = post(x, fx)
    return x, bars, notes, fx


def peak_loudness(x: np.ndarray, p: dict) -> float:
    """The loudest 2 s of a piece's body (short-term, K-weighted): what the leveling matches across sections."""
    body = sum(1 for q in p["parts"] if q["part"] not in ("ring", "end"))
    seg = x[:n_of(max(body, 1) * BAR)]
    if len(seg) < n_of(2.0):
        return loudness(seg)
    st, _ = short_term(seg, 2.0, 0.25)
    return float(st.max())


def break_out(y: np.ndarray, end: int, to_mix: str) -> np.ndarray:
    """The outgoing mix breaks in its last beat before a deck wipe: a stutter (into the machine and the glitch), a
    tape stop (into the fire), a freeze (into the cold); otherwise a half-beat buffer repeat."""
    y = y.copy()
    beat = n_of(BEAT)
    if to_mix in ("hackerman", "zalgo"):
        a = end - beat
        out = stutter(y[a:end], [S16] * 2 + [S16 / 2] * 2 + [S16 / 4] * 4 + [S16 / 8] * 16)
        if to_mix == "zalgo":
            out = crush(out * 1.3, 5, 4) * 0.8
    elif to_mix == "hellfire":
        a = end - beat
        out = tape_stop(y, a, beat, 0.7)
    elif to_mix == "hyperborea":
        a = end - beat
        out = stutter(np.asarray(y[a:end]), [S16])
        out = filt(out, hi=2500) * np.linspace(1, 0.2, len(out))[:, None]
    else:
        a = end - beat // 2
        out = stutter(y[a:end], [S16 / 2] * 2 + [S16 / 4] * 8)
    y[a:end] = declick(out, 2)
    return y


def assemble(pieces, rendered, gains, total: float, extra: list) -> np.ndarray:
    """Lay the pieces on the timeline; the transitions (shatter, impacts, cut accents) are events too (`extra`)."""
    out = np.zeros((n_of(total), 2))
    t_of = lambda p: (p["bar"] - pieces[0]["bar"]) * BAR  # noqa: E731

    def put(voice, t, vel, pan=0.5, **kw):
        extra.append({"t": round(t, 5), "voice": voice, "vel": vel, "pan": pan, "bus": "master", "role": "fx",
                      "mix": "transition",
                      **({"p": dict(kw)} if kw else {})})
        kw = dict(kw)
        x = VOICES[voice](None, kw.pop("dur", None), **kw)
        if x.ndim == 1:
            x = score_dsp.stereo(x, pan)
        a = n_of(t)
        out[a:a + len(x)] += x[:len(out) - a] * vel

    for i, (p, x) in enumerate(zip(pieces, rendered)):
        t = t_of(p)
        nxt = pieces[i + 1] if i + 1 < len(pieces) else None
        out_mix = p.get("mix_out", p["mix"])                # a flips section ends in its last flip's mix
        hard = nxt is not None and (out_mix in HARD or nxt["mix"] in HARD)
        body = n_of(p["bars"] * BAR)
        y = x * 10 ** (gains[i] / 20)
        change = nxt is not None and nxt["mix"] != out_mix and not hard
        if change and p["parts"][-1]["part"] not in ("stop", "thread"):
            y = break_out(y, body, nxt["mix"])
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
    # glass across every deck change (the Prism wipe crosses the frame's middle on the bar line), an impact unless
    # the new section brings its own; small ones on the roulette's bar lines
    for i, p in enumerate(pieces):
        if not i:
            continue
        prev = pieces[i - 1]
        prev_out = prev.get("mix_out", prev["mix"])
        if prev_out == p["mix"] or p["mix"] in HARD or prev_out in HARD:
            continue
        t = t_of(p)
        small = p.get("roulette") and prev.get("roulette")
        put("shatter", t - 0.08, 0.35 if small else 0.5, dur=0.7 if small else 1.3, seed=f"{p['section']}:{p['bar'] - p.get('gshift', 0)}")
        if p["parts"][0]["part"] not in ("drop",):
            put("impact", t, 0.3 if small else 0.45, size=0.6 if small else 1.0)
    for i, p in enumerate(pieces):                     # light accents on picture cuts in mixes that do not do their own
        if p["mix"] in SELF_ACCENT or p.get("roulette"):
            continue
        for g, acc in p["accents"].items():
            for beat, kind in acc:
                if kind in ("knob", "key"):           # lock-screen sounds belong to the mix that plays them
                    continue
                put("crash", (g - pieces[0]["bar"]) * BAR + beat * BEAT, 0.12, pan=0.55, long=0.8)
    return out


def master(x: np.ndarray, fade: float = 0.4) -> np.ndarray:
    """The low end in mono, a little warm saturation for glue (oversampled), no DC, a look-ahead limiter, the
    true-peak ceiling."""
    lows = filt(x, hi=120, order=2)
    x = x - lows + lows.mean(axis=1, keepdims=True)
    x = saturate(x, 1.4, 0.05)
    x = filt(x, lo=24, order=2)                      # after the saturation, which makes DC: silence stays silent
    k = n_of(fade)
    x[-k:] *= np.linspace(1, 0, k)[:, None] ** 2
    x = limit(x, CEILING - 0.3)
    return x * min(1.0, 10 ** (CEILING / 20) / true_peak(x))


def render(cue: str = "main", shots: dict | Path | None = None, verbose: bool = False):
    """The cue: (audio, marks, the form's bars, note events, effect events). `shots` is the resolved beat sheet (or a
    path to one; None: shots.json through sheet.load())."""
    if not isinstance(shots, dict):
        shots = load_sheet(shots)
    pieces = plan_main(shots) if cue in ("main", "pass") or cue in SLICES else CUES[cue]()
    if cue == "pass":                                     # the first flips section and the next section's first bar
        i = next((k for k, p in enumerate(pieces) if p.get("flips")), None)
        nxt = pieces[i + 1] if i is not None and i + 1 < len(pieces) else None
        pieces = [] if i is None else [pieces[i]] + ([dict(nxt, bars=1, parts=nxt["parts"][:1], last=True)]
                                                       if nxt and not nxt.get("roulette") else [])
        if not pieces:
            raise SystemExit("score: --cue pass needs a section with \"mix\": \"flips\" in the beat sheet (--shots)")
    if cue in SLICES:
        a, b, _ = slice_bars(shots, cue)
        pieces = [p for p in pieces if p["bar"] < b and p["bar"] + p["bars"] > a]
    rendered, notes, fxs = [], [], []
    for p in pieces:
        x, _, ev, fx = render_flips(p) if p.get("flips") else render_piece(p)
        off = (p["bar"] - pieces[0]["bar"]) * BAR
        for e in ev:
            notes.append(dict(e, t=round(e["t"] + off, 5), mix=p["mix"], section=p["section"]))
        for e in fx:
            fxs.append(dict({kk: v for kk, v in e.items() if kk != "plan"}, t=round(e["t"] + off, 5), mix=p["mix"],
                            **({"plan": [list(o) for o in e["plan"]]} if "plan" in e else {})))
        rendered.append(x)
        if verbose:
            print(f"rendered {p['section']} {p['mix']} {p['bars']} bars", file=sys.stderr)
    gains = []
    for p, x in zip(pieces, rendered):
        if p.get("roulette") and any(q.get("thin") for q in p["parts"]):
            ref = peak_loudness(render_piece(p, thin=False)[0], p)      # level a thinned bar as if it were whole
        else:
            ref = peak_loudness(x, p)
        g = FIXED[p["mix"]] if p["mix"] in FIXED else TARGET + LEVEL.get(p["mix"], 0.0) - ref
        if p.get("roulette"):                         # the roulette climbs: its first bar 3 dB under, its last at full
            g -= 3.0 * (1 - p["parts"][0].get("climb", 1.0))
        gains.append(g)
    total = sum(p["bars"] for p in pieces) * BAR + (TAIL if cue not in ("main",) else 0.0)
    extra = []
    x = assemble(pieces, rendered, gains, total, extra)
    bars, t0 = [], 0.0
    for p in pieces:
        for i, q in enumerate(p["parts"]):
            bars.append({"bar": p["bar"] + i, "t": round((p["bar"] - pieces[0]["bar"] + i) * BAR, 4), "mix": p["mix"],
                         "section": p["section"], "part": q["part"], "c": q.get("c", i % 4),
                         "arrival": score_form.is_arrival(q),
                         **({"thin": list(q["thin"])} if q.get("thin") else {})})
    if cue in SLICES:
        a, b, keep = slice_bars(shots, cue)
        t0 = (a - pieces[0]["bar"]) * BAR
        t1 = (b - pieces[0]["bar"]) * BAR + (TAIL if pieces[-1]["last"] else keep)
        x = x[n_of(t0):n_of(t1)].copy()
        k = n_of(0.25)
        if t0 > 0:                                    # a slice from the very top keeps its first sound whole
            x[:k] *= np.linspace(0, 1, k)[:, None]
        bars = [dict(r, t=round(r["t"] - t0, 4)) for r in bars if a <= r["bar"] < b]
        notes = [dict(e, t=round(e["t"] - t0, 5)) for e in notes if t0 <= e["t"] < t1]
        fxs = [dict(e, t=round(e["t"] - t0, 5)) for e in fxs if t0 <= e["t"] < t1]
        extra = [dict(e, t=round(e["t"] - t0, 5)) for e in extra if t0 <= e["t"] < t1]
    x = master(x)
    marks, seen = [], set()
    for p in pieces:
        if p["section"] in seen:
            continue
        seen.add(p["section"])
        grp = [q for q in pieces if q["section"] == p["section"]]
        tt = (p["bar"] - pieces[0]["bar"]) * BAR - t0
        nbars = sum(q["bars"] for q in grp)
        if tt < 0:
            nbars -= int(round(-tt / BAR))
            tt = 0.0
        mk = {"deck": "roulette" if p.get("roulette") else ("flips" if p.get("flips") else p["mix"]),
              "section": p["section"], "t": round(tt, 4), "bars": nbars}
        if p.get("flips"):
            mk["flips"] = [[round(tt + b * BEAT, 4), m] for b, m in p["flips"]]
        if p.get("roulette"):
            mk["decks"] = [q["mix"] for q in grp]
        if tt < len(x) / SR:
            marks.append(mk)
    return x, marks, bars, notes + extra, fxs


def render_stems(out: Path) -> list[Path]:
    """Each mix of the same four bars (riff and answer, full arrangement), leveled alike."""
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for mix in FULL + TREATMENTS:
        p = stem_piece(mix)
        x, _, _, _ = render_piece(p)
        x = x[:n_of(4 * BAR + 1.5)]
        x *= 10 ** ((TARGET + LEVEL.get(mix, 0.0) - peak_loudness(x, p)) / 20)
        paths.append(write_wav(out / f"{mix}.wav", master(x)))
    return paths


def stem_piece(mix: str, part: str | None = None) -> dict:
    part = part or {"hyperborea": "half", "hackerman": "double"}.get(mix, "full")
    return dict(section=f"stem-{mix}", mix=mix, bar=1, bars=4, accents={}, last=False,
                parts=[P(part, c=c) for c in range(4)])


def write_wav(path: Path, x: np.ndarray) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(np.round(np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return path


# ------------------------------------------------------------------------------------------------ events out
GM_DRUMS = {"kick": 36, "chip_kick": 36, "snare": 38, "gated_snare": 40, "clap": 39, "rim": 37, "hat": 42,
            "crash": 49, "tom": 45, "shaker": 70, "chip_noise": 39, "tick": 76, "impact": 35}


def write_midi(path: Path, events: list[dict]) -> None:
    """A standard MIDI file (format 1, 480 ticks a quarter, 120 BPM), one track per voice; drums on channel 10."""
    tpq = 480

    def vlq(v: int) -> bytes:
        out = [v & 0x7F]
        v >>= 7
        while v:
            out.append(0x80 | (v & 0x7F))
            v >>= 7
        return bytes(reversed(out))

    def track(evs: list[tuple], name: str) -> bytes:
        body = b"\x00\xff\x03" + vlq(len(name.encode())) + name.encode()
        last = 0
        for tick, data in sorted(evs, key=lambda e: (e[0], e[1][0] & 0xF0 == 0x90)):
            body += vlq(tick - last) + data
            last = tick
        body += b"\x00\xff\x2f\x00"
        return b"MTrk" + struct.pack(">I", len(body)) + body

    tick = lambda s: max(int(round(s / BEAT * tpq)), 0)  # noqa: E731
    tracks = [track([(0, b"\xff\x51\x03" + (500000).to_bytes(3, "big"))], "tempo")]
    voices = sorted({e["voice"] for e in events})
    chan = 0
    for v in voices:
        evs = []
        drum = v in GM_DRUMS
        ch = 9 if drum else chan
        if not drum:
            chan = (chan + 1) % 16
            if chan == 9:
                chan = 10
        for e in events:
            if e["voice"] != v:
                continue
            notes = e.get("p", {}).get("notes") or ([e["pitch"]] if "pitch" in e else ([GM_DRUMS[v]] if drum else []))
            vel = int(np.clip(round(e["vel"] * 100), 1, 127))
            dur = e.get("dur") or 0.1
            for nn in notes:
                nn = int(np.clip(round(nn), 0, 127))
                evs.append((tick(e["t"]), bytes([0x90 | ch, nn, vel])))
                evs.append((tick(e["t"] + dur), bytes([0x80 | ch, nn, 0])))
        if evs:
            tracks.append(track(evs, v))
    path.write_bytes(b"MThd" + struct.pack(">IHHH", 6, 1, len(tracks), tpq) + b"".join(tracks))


def write_events(path: Path, cue: str, notes: list[dict], fxs: list[dict]) -> list[Path]:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {"cue": cue, "bpm": 120, "riff": score_tune.RIFF, "hook": score_tune.HOOK,
           "about": "the arrangement of the cue: every note and hit (t, dur in seconds; pitch in MIDI notes, as heard; "
                    "vel; voice names a score_voices.VOICES entry; role says what the note is in the music; bus and "
                    "send are mix routing) and the effect events (fx: mute, glitch, warble, stop_tape, overdub, thread)",
           "notes": sorted(notes, key=lambda e: (e["t"], e["voice"])), "fx": sorted(fxs, key=lambda e: e["t"])}
    path.write_text(json.dumps(doc, separators=(",", ":")))
    out = [path]
    for mix in sorted({e.get("mix") for e in notes if e.get("mix")}):
        mp = path.with_name(f"{path.stem}.{mix}.mid")
        write_midi(mp, [e for e in notes if e.get("mix") == mix])
        out.append(mp)
    return out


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
    ap.add_argument("--riff", default=score_tune.RIFF, choices=sorted(score_tune.RIFFS), help="which candidate riff")
    ap.add_argument("--hook", type=int, choices=sorted(score_tune.HOOKS), help="a candidate hook on top (third pass)")
    ap.add_argument("--a4", type=float, default=432.0, help="concert pitch in Hz (the owner's choice: 432)")
    ap.add_argument("--straight", action="store_true", help="play dead on the grid (no players' hands)")
    ap.add_argument("--hellfire", default="metal", choices=["metal", "wall"],
                    help="Hellfire's tone: metal (the second pass's, the owner's choice) or the third pass's wall of sound")
    ap.add_argument("--shots", type=Path, help="a resolved beat sheet to score from (default: film/shots.json "
                                               "through sheet.load(), Little Bro's switches applied)")
    ap.add_argument("--no", default="", help="Little Bro's pieces to switch off, as sheet.py takes them (pass,campfire)")
    ap.add_argument("--with", dest="with_", default="", help="Little Bro's pieces to switch on, whatever the file says")
    ap.add_argument("--pre", type=float, default=3.0, help="seconds of picture before film time 0 (the take's run-up)")
    ap.add_argument("--stems", type=Path, help="also write one WAV per mix of the same four bars here")
    ap.add_argument("--events", type=Path, help="also write the cue's events here (JSON) and a MIDI file per mix")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    score_tune.RIFF = a.riff
    score_tune.use_hook(a.hook)
    score_dsp.A4 = a.a4
    score_dsp.HUMAN = 0.0 if a.straight else 1.0
    if a.hellfire == "wall":
        import score_voices
        score_mixes.MIXES["hellfire"] = score_mixes.hellfire_wall
        SOUND["hellfire"] = score_voices.HELLFIRE_WALL_SOUND
    a.out.mkdir(parents=True, exist_ok=True)
    sheet_ = load_sheet(a.shots, tuple(k for k in a.no.split(",") if k), tuple(k for k in a.with_.split(",") if k))
    x, marks, bars, notes, fxs = render(a.cue, sheet_, a.verbose)
    write_wav(a.out / "score.wav", x)
    spec = spectrum(x, pre=a.pre if a.cue in ("main", "proof") else 0.0)
    spec["marks"] = marks
    spec["seconds"] = round(len(x) / SR, 3)
    (a.out / "spectrum.json").write_text(json.dumps(spec, separators=(",", ":")))
    (a.out / "form.json").write_text(json.dumps({"cue": a.cue, "riff": a.riff, "hook": a.hook, "bars": bars,
                                                 "arrivals": [r["t"] for r in bars if r["arrival"]]}, indent=0))
    if a.events:
        write_events(a.events, a.cue, notes, fxs)
    if a.stems:
        render_stems(a.stems)
    print(json.dumps({"seconds": spec["seconds"], "frames": len(spec["frames"]), "marks": marks}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
