"""The score's ARRANGEMENT layer: one riff (score_tune.py), every deck a genre flip of it, as abstract events.

A mix is a function that writes ONE bar, given the bar's place in the track (`Bar`): where it sits in the four-bar
tune (`c`: riff, riff, answer, answer) and what the form wants from it (`part`, see score_form.py). It never makes
audio: it calls `m.play(voice, t, vel=..., pitch=..., dur=..., role=..., **params)` and adds automation (`m.sweeps`,
filter moves on the pump bus) and effect events (`b.events`: mutes, threads, glitch edits, tape stops). The
sound layer (score_voices.py) turns the named voices into audio, so a voice can be swapped without touching this
file. Roles name what a note IS in the music (riff, bass, answer, chord, lead, drums, build, fx), for the checks
and for any other back end.

So any bar can be rendered in any mix, which is what the roulette does.

Genre per deck: golden-era electro house with French-touch gloss (the reference), hellfire metal, hackerman chiptune
that becomes drum and bass in the arcade, hyperborea the cold breakdown and the climb out of it, vaporwave chopped
and slowed (truly: played on a fast tape and slowed down) and distracted, zalgo glitch-hop that breaks and heals,
business telephone hold music played straight.
"""
import math
import zlib
from dataclasses import dataclass, field

import score_tune as tune
from score_dsp import BAR, BEAT, S16, hz

RATE_S = {"4": 1.0, "8": 0.5, "8t": 1 / 3, "16": 0.25, "16t": 1 / 6}    # wobble and gate rates, in beats a cycle


@dataclass
class Bar:
    t: float                  # bar start inside the section buffer, seconds (render time)
    g: int                    # global bar number (1-based, as in shots.json)
    c: int                    # place in the four-bar tune, 0..3
    k: int                    # bar within the section
    n: int                    # section length in bars
    sec: str                  # section id
    part: str = "full"        # see score_form.py
    u: float = 0.0            # progress through the part at the bar's start (builds), 0..1
    u1: float = 1.0           # ... and at its end
    stop: float = 2.0         # for part "stop": silence from this beat (0-based) to the bar line
    color: str = ""           # a phrase color (the arcade's games)
    accents: tuple = ()       # (beat, kind) picture cuts inside this bar to accent: kind "cut" or "hard"
    ring: int = -1            # >= 0: a ring-out bar (0 = the final hit)
    fill: bool = False        # a drum fill at the end of this bar (the end of a phrase)
    climb: float = -1.0       # >= 0: a roulette bar, its place in the climb (0..1)
    run: int = -1             # place in a run of drop bars (score_form: the Seven Lions drop's phrases)
    s16: float = S16          # a sixteenth in render time (shorter on a tape that will be slowed)
    tr: int = 0               # transposition in semitones (the tape's compensation)
    events: list = field(default_factory=list)

    @property
    def beat(self) -> float:
        return 4 * self.s16

    @property
    def bar(self) -> float:
        return 16 * self.s16

    @property
    def seed(self) -> str:
        return f"{self.sec}:{self.g}"


def at(b: Bar, p: float) -> float:
    return b.t + p * b.s16


def lines(b: Bar):
    """(riff, answer, bass) notes for this bar: (sixteenth, length, midi)."""
    rf, an = tune.bar_notes(b.c, shift=b.tr)
    return rf, an, tune.bass_line(b.c, shift=b.tr)


def low_role(b: Bar) -> str:
    """What the low line is in this bar: the riff itself (bars 1-2 of the tune) or the bass under the answer."""
    return "riff" if b.c in (0, 1) else "bass"


def prev_note(b: Bar) -> int:
    return tune.bass_line((b.c - 1) % 4, shift=b.tr)[-1][2]


def with_slides(notes, before: int):
    """Mark the notes that spring in from the one before: big leaps off the beat, and the blue note bending up."""
    out, last = [], before
    for p, ln, mm in notes:
        jump = mm - last
        slide = None
        if (abs(jump) >= 7 and p % 4 != 0) or (last % 12 == tune.BLUE_PC and jump == 1):
            slide = float(last)
        out.append((p, ln, mm, slide))
        last = mm
    return out


def build_u(b: Bar, p: float) -> float:
    return b.u + (b.u1 - b.u) * p / 16


def is_build(b: Bar) -> bool:
    return b.part in ("build", "stop", "thread")


def until(b: Bar) -> float:
    """Sixteenths of the bar that sound (a stop bar falls silent at its stop beat; a thread bar keeps only its
    highs from there)."""
    return 16 if b.part not in ("stop", "thread") else b.stop * 4


def chord(b: Bar) -> list:
    return [mm + b.tr for mm in tune.CHORDS[b.c]]


def root(b: Bar) -> int:
    return tune.ROOTS[b.c] + b.tr


# ------------------------------------------------------------------------------------------------ shared moves
def roll(m, b: Bar, gain: float = 0.5, tone0: float = 180.0, tone1: float = 330.0) -> None:
    """The build's snare roll on the top bus (never thinned): quarters, then eighths, sixteenths and thirty-seconds
    as the build climbs, rising in pitch and level."""
    p = 0.0
    while p < until(b):
        u = build_u(b, p)
        step = 4 if u < 0.3 else 2 if u < 0.6 else 1 if u < 0.85 else 0.5
        if p % step == 0 or step == 0.5:
            m.play("snare", at(b, p), gain * (0.25 + 0.75 * u ** 1.3), pan=0.45 + 0.1 * ((p * 2) % 2), send=0.25,
                   bus="top", role="build", tone=round(tone0 + (tone1 - tone0) * u, -1), long=0.09)
        p += 0.5


def riser_bar(m, b: Bar, gain: float = 0.3) -> None:
    """One bar of a noise riser (top bus): a band pass climbing with the build's progress, swelling."""
    m.play("riser", b.t, gain, dur=until(b) * b.s16, bus="top", role="build", u0=round(build_u(b, 0), 4),
           u1=round(build_u(b, until(b)), 4), seed=b.seed)


def build_sweep(m, b: Bar, open_at: float = 0.6) -> None:
    """A build's filters on the pump bus: a low pass opening up to `open_at`, then a high pass climbing."""
    lp = lambda u: 280 * (16000 / 280) ** min(u / open_at, 1)  # noqa: E731
    hp = lambda u: 25 * (700 / 25) ** max((u - open_at) / (1 - open_at), 0)  # noqa: E731
    if b.u < open_at:
        m.sweeps.append((b.t, b.t + b.bar, lp(b.u), lp(b.u1), "lp"))
    if b.u1 > open_at:
        m.sweeps.append((b.t, b.t + b.bar, hp(b.u), hp(b.u1), "hp"))


def stop_events(b: Bar, m=None) -> None:
    """A stop: dead silence from the stop beat. A thread (the Seven Lions pre-drop): from the stop beat the lows and
    mids vanish and only the air stays (everything high passed at 6 kHz), with a reversed cymbal and an airy sweep
    ringing into the drop. Both are held open for a voice the live show may lay in (shots.json voice cues)."""
    if b.part == "stop":
        b.events.append({"fx": "mute", "t": b.t + b.stop * b.beat, "dur": b.bar - b.stop * b.beat})
    if b.part == "thread":
        t0 = b.t + b.stop * b.beat
        b.events.append({"fx": "thread", "t": t0, "dur": b.bar - b.stop * b.beat, "lo": 6000.0})
        if m is not None:
            span = b.bar - b.stop * b.beat
            m.play("air_sweep", t0, 0.5, dur=span, bus="top", role="build", seed=b.seed)
            m.play("reverse_swell", b.t + b.bar - 1.0, 0.35, dur=1.0, bus="top", role="build")
            m.play("crash", t0, 0.3, send=0.5, bus="top", role="build", long=1.6)


def drop_hit(m, b: Bar, size: float = 1.0, boom: bool = True) -> None:
    """An arrival's downbeat: an impact, a crash, and an 808 boom on the root that springs in from below."""
    if b.part == "drop":
        m.play("impact", b.t, 0.6, role="fx", size=round(1.2 * size, 2))
        m.play("crash", b.t, 0.45, send=0.5, role="drums", long=1.8)
        m.play("wash", b.t, 0.5 * size, dur=2 * b.bar, role="fx", seed=b.seed)
        if boom:
            m.play("sub808", b.t, 0.3, pitch=root(b) - 12, dur=2 * b.beat, role="bass", slide=root(b) - 19, decay=0.9)


def wide(m, b: Bar, gain: float = 0.3, cutoff: float = 6000.0) -> None:
    """The arrival's widest layer: the bar's chord on a 9-voice stack spread wide (only on drops and the climb)."""
    m.play("wide_stack", b.t, gain, dur=b.bar * 1.9, send=0.3, bus="pump", role="chord",
           notes=tuple(mm + 12 for mm in chord(b)[:3]), cutoff=cutoff)


def fill_end(m, b: Bar, gain: float = 0.45, tone: float = 210.0) -> None:
    """A phrase-end fill on beat 4: four sixteenth snares climbing, a tom under them."""
    for i, p in enumerate((12, 13, 14, 15)):
        m.play("snare", at(b, p), gain * (0.6 + 0.15 * i), pan=0.4 + 0.07 * i, send=0.2, role="drums",
               tone=tone + 25 * i, long=0.08)
    m.play("tom", at(b, 12), gain * 0.7, pan=0.6, send=0.2, role="drums", f=90, long=0.3)


def prism_arp(m, b: Bar, gain: float = 0.08, top: int = 3, voice: str = "pluck", sec: float = 0.16) -> None:
    """Light through a prism: every beat an arpeggio climbs the chord from low to high and sweeps left to right,
    each beat starting higher, so a bar runs the spectrum from the bass up into the air."""
    ch = chord(b)
    tones = sorted({mm + 12 * o for o in range(top + 1) for mm in ch})
    for p in range(16):
        i = min(int(p / 16 * (len(tones) - 1)) + (p % 4), len(tones) - 1)
        mm = tones[i] + 12
        kw = dict(cutoff=round(2500 + 160 * (mm - 48), -1)) if voice == "pluck" else {}
        m.play(voice, at(b, p), gain, pitch=mm, dur=sec, pan=0.08 + 0.84 * (p % 4) / 3, echo=0.2, send=0.15,
               bus="pump", role="chord", **kw)


def subs(m, b: Bar, notes, gain: float = 0.55, min_len: int = 2) -> None:
    """The floor: a clean sine an octave under the low line's longer notes, mono, on the ducked bus."""
    for p, ln, mm, slide in notes:
        if ln >= min_len:
            m.play("sub", at(b, p), gain, pitch=mm - 12, dur=ln * b.s16 * 0.92, bus="pump", role="sub",
                   slide=(slide - 12) if slide else None)


def stab_notes(b: Bar, mm: int) -> tuple:
    """The hook note on top with the bar's chord tones under it, within an octave (the stab hook's voicing)."""
    pcs = {x % 12 for x in chord(b)}
    under = [x for x in range(mm - 11, mm) if x % 12 in pcs]
    return tuple(under[-3:] + [mm])


def hook_line(m, b: Bar, an, gain: float = 0.5, voice: str | None = None, octave: int = 0, dur_k: float = 0.94,
              **kw) -> None:
    """The hook (score_tune.HOOKS) on its own voice, or on `voice`: each note with its bend up into pitch, or its
    chord under it (the stab hook), and a bent-lead flourish where the hook has one."""
    v = voice or tune.HOOKS[tune.HOOK]["voice"]
    for p, ln, mm in an:
        if p >= until(b):
            continue
        params = {}
        bend = tune.hook_bend(b.c, p)
        if bend and v in ("bend_lead", "whistle"):
            params["bend"] = bend
        if v == "stab_hook":
            params["notes"] = stab_notes(b, mm + octave)
        m.play(v, at(b, p), gain, pitch=mm + octave, dur=round(ln * b.s16 * dur_k, 4), role="hook", **params, **kw)
        fl = tune.hook_flourish(b.c, p)
        if fl and v != "bend_lead" and not octave:     # a flourish: the bend lead slides up into this note
            m.play("bend_lead", at(b, p), gain * 0.6, pitch=mm, dur=round(ln * b.s16 * dur_k, 4), role="hook",
                   bend=fl, **{k: v_ for k, v_ in kw.items() if k != "pan"}, pan=0.45)


HOOK_GAIN = {"stab_hook": 0.62, "whistle": 0.45, "bend_lead": 0.5}


def golden_bare_hook(m, b: Bar) -> None:
    """The hook judged on its own: one voice, a kick, a bass note (or the hook's own bass line, when its rhythm is part
    of the tune). Nothing else."""
    rf, an, bl = lines(b)
    for i in range(4):
        m.play("kick", at(b, 4 * i), 0.45, role="drums", duck=True, punch=1.0, long=0.26, low=44)
    if tune.HOOKS[tune.HOOK]["bass"] == "hop":      # the bass rhythm is part of this tune: it plays from the start
        for p, ln, mm in bl:
            m.play("fat_bass", at(b, p), 0.45, pitch=mm, dur=round(ln * b.s16 * 0.9, 4), role="bass", wow=0.5,
                   bite=0.4)
            if ln >= 2:
                m.play("sub", at(b, p), 0.3, pitch=mm - 12 if mm < root(b) + 12 else mm - 24,
                       dur=round(ln * b.s16 * 0.9, 4), role="sub")
    else:
        m.play("sub", b.t, 0.3, pitch=root(b) - 12, dur=b.bar * 0.97, role="sub")
        m.play("fat_bass", b.t, 0.3, pitch=root(b), dur=round(b.bar * 0.95, 4), role="bass", wow=0.3, bite=0.3)
    hook_line(m, b, an, HOOK_GAIN.get(tune.HOOKS[tune.HOOK]["voice"], 0.5), send=0.15, echo=0.12)


# ------------------------------------------------------------------------------------------------ golden era
def golden_era(m, b: Bar) -> None:
    """Golden Era (Original Mix): electro house with French-touch gloss. Four on the floor and a pumping sidechain;
    the riff on a fat resonant bass that snaps open on every note and springs on its leaps, a clean sub under it;
    the answer on a bright supersaw lead; offbeat chord stabs whose filter opens and closes across the four bars
    (the filter-house move); a prism arpeggio that runs the spectrum low to high every beat. Its dip is `filter`
    (kick and bass out, everything behind a low pass that reopens); builds, stops and drops are its parts."""
    if b.ring >= 0:
        final_hit(m, b)
        return
    part = b.part
    if part == "bare" and tune.HOOK:
        golden_bare_hook(m, b)
        return
    if part in ("lions", "ldrop"):
        lions(m, b)
        return
    if part == "valley":                        # near nothing: a far pad, the hook far off in a big room, a low hum
        rf, an, bl = lines(b)
        m.play("pad", b.t, 0.14, dur=b.bar, send=0.7, role="chord", notes=tuple(x + 12 for x in chord(b)),
               cutoff=1800, a=0.5, r=1.2)
        m.play("sub", b.t, 0.12, pitch=root(b) - 12, dur=b.bar * 0.97, role="sub")
        if tune.HOOK:
            hook_line(m, b, an, 0.3 * HOOK_GAIN.get(tune.HOOKS[tune.HOOK]["voice"], 0.5), send=0.9, echo=0.45)
        return
    rf, an, bl = lines(b)
    hint, bare, build = part in ("hint", "wall"), part == "bare", is_build(b)
    full = part in ("full", "drop")
    groove = part == "groove"
    dip = part == "filter"
    role = low_role(b)
    stop_events(b, m)
    drop_hit(m, b)
    if build:
        build_sweep(m, b)
        if part == "thread":                     # a pitch riser climbing into the thread
            m.play("pitch_riser", b.t - b.bar, 0.5, pitch=52 + b.tr, dur=b.bar + b.stop * b.beat, bus="top",
                   role="build")
    if dip:                                     # the low pass closes on the first dip bar and reopens on the second
        f0 = 3200 if b.u == 0 else 500
        f1 = 450 if b.u == 0 else 6000
        m.sweeps.append((b.t, b.t + b.bar, f0, f1, "lp"))
    # ---- drums
    if hint:
        for p in (0, 8):
            m.play("kick", at(b, p), 0.3, role="drums", duck=True, punch=0.9, long=0.4, low=44, hi=350)
    elif bare:                                  # restraint: the riff over a kit, no harmony yet
        for i in range(4):
            m.play("kick", at(b, 4 * i), 0.45, role="drums", duck=True, punch=1.0, long=0.26, low=44)
        for i in range(0, 16, 2):
            m.play("hat", at(b, i) + (0.012 if i % 4 else 0), 0.26 if i % 4 else 0.34, pan=0.62, role="drums",
                   long=0.018 if i % 4 else 0.03)
        for p in ((4, 12) if b.c % 2 == 0 else (4, 10, 12)):
            m.play("rim", at(b, p), 0.4, pan=0.45, send=0.1, role="drums")
        if b.c == 3:
            for i, p in enumerate((13, 14, 15)):
                m.play("snare", at(b, p), 0.25 + 0.08 * i, role="drums", tone=220 + 20 * i, long=0.07)
    elif dip:
        for i in range(4):
            m.play("hat", at(b, 4 * i + 2), 0.3, pan=0.38, bus="pump", role="drums", long=0.12, metal=0.7)
        for p in (4, 12):
            m.play("clap", at(b, p), 0.6, send=0.3, bus="pump", role="drums")
        if b.u > 0:
            for i in range(16):
                m.play("hat", at(b, i), 0.1 + 0.2 * i / 16, pan=0.62, role="drums", long=0.018)
            m.play("riser", b.t, 0.35, dur=b.bar, bus="top", role="build", u0=0.2, u1=1.0, seed=b.seed)
            fill_end(m, b, 0.5)
    else:
        last_kick = 0 if (build and b.u >= 0.6) else 16                 # the floor falls out under the top
        for i in range(4):
            if 4 * i < last_kick:
                m.play("kick", at(b, 4 * i), 0.68 if not part == "drop" else 0.78, role="drums", duck=True,
                       punch=1.05, long=0.26, low=45)
        if not build or b.u > 0.4:
            for p in (4, 12):
                m.play("clap", at(b, p), 1.0, send=0.15, role="drums")
                m.play("snare", at(b, p), 0.4, role="drums", tone=200, long=0.12)
        if not build or b.u > 0.2:
            for i in range(16):
                if full or i % 2 == 0:
                    hg = (0.32 if i % 2 else 0.42) * (build_u(b, i) if build else 1)
                    m.play("hat", at(b, i) + (0.012 if i % 2 else 0.0), hg, pan=0.62 if i % 4 else 0.45,
                           role="drums", long=0.018 if i % 4 else 0.03)
            for i in range(4):
                m.play("hat", at(b, 4 * i + 2), 0.38 if full else 0.26, pan=0.38, role="drums", long=0.12, metal=0.7)
        if build:
            roll(m, b, 0.5)
            riser_bar(m, b, 0.4)
        if b.fill and not build:
            fill_end(m, b, 0.42)
        if full and b.c == 0 and part != "drop":
            m.play("crash", b.t, 0.22, send=0.3, role="drums", long=1.2)
    # ---- the riff on the fat bass, the sub under it
    notes = with_slides(bl if not (bare and an) else [], prev_note(b))
    if dip:
        for p, ln, mm, slide in notes:            # the riff stays, small and up an octave, behind the low pass
            m.play("pluck", at(b, p), 0.5, pitch=mm + 12, dur=ln * b.s16 * 0.9, bus="pump", role=role, cutoff=2200)
    else:
        wow = 0.25 + 0.5 * b.u1 if hint else (0.45 + 0.55 * b.u1 if build else 1.0)
        for p, ln, mm, slide in notes:
            sec = ln * b.s16 * (0.92 if ln > 1 else 0.85)
            lvl = 1.0 if bare else (0.6 + 0.6 * b.u1 if build else 1.5)
            m.play("fat_bass", at(b, p), lvl if not hint else 0.35, pitch=mm, dur=round(sec, 4), pan=0.5,
                   bus="dry" if (bare or hint) else "pump", send=0.25 if hint else 0.04, role=role,
                   slide=slide, wow=round(wow, 2), bite=0.0 if hint else 0.6,
                   **({"lp": round(260 + 500 * b.u1)} if hint else {}))
        if full or groove or bare:
            subs(m, b, notes, 0.42 if full else 0.34)
    # ---- the hook (third pass): its own voice on top; quieter and further back in dips, grooves and early builds
    if tune.HOOK and not hint:
        lead = full or (build and b.u1 >= 0.75)
        g = HOOK_GAIN.get(tune.HOOKS[tune.HOOK]["voice"], 0.5)
        hook_line(m, b, an, g if lead else 0.6 * g * (b.u1 if build else 1), send=0.25 if lead else 0.4, echo=0.2,
                  bus="pump" if dip else "dry")
        if lead and tune.HOOKS[tune.HOOK]["voice"] in ("bend_lead", "whistle"):
            hook_line(m, b, an, 0.12, octave=12, dur_k=0.9, send=0.3, echo=0.25, pan=0.62)
    # ---- the answer
    for p, ln, mm in (an if not tune.HOOK or hint else []):
        sec = ln * b.s16
        if hint:
            m.play("pluck", at(b, p), 0.22, pitch=mm, dur=sec + 0.1, send=0.6, echo=0.3, role="answer", cutoff=900)
        elif bare:
            m.play("fat_bass", at(b, p), 0.75, pitch=mm - 12, dur=round(sec * 0.92, 4), role="answer")
        elif dip or groove or (build and b.u1 < 0.75):
            m.play("pluck", at(b, p), 0.42 * (b.u1 if build else 1), pitch=mm, dur=sec + 0.05, send=0.25, echo=0.2,
                   bus="pump" if dip else "dry", role="answer",
                   cutoff=round(2500 + 4000 * (b.u1 if build else 0.6), -1))
        else:
            m.play("gloss_lead", at(b, p), 0.5, pitch=mm, dur=round(sec * 0.94, 4), send=0.25, echo=0.22,
                   role="answer")
            if full:
                m.play("gloss_lead", at(b, p), 0.18, pitch=mm + 12, dur=round(sec * 0.9, 4), send=0.3, echo=0.25,
                       role="answer")
                m.play("bell", at(b, p), 0.05, pitch=mm + 24, dur=0.7, pan=0.6, send=0.3, role="answer")
    # the riff doubled two octaves up in the full mix, small, so it can be hummed (and heard on a phone speaker)
    if full or (build and b.u >= 0.15):
        for p, ln, mm in rf:
            m.play("pluck", at(b, p), 0.22 if full else 0.2 * b.u1, pitch=mm + 24, dur=ln * b.s16 * 0.8 + 0.04,
                   pan=0.42, send=0.12, echo=0.12, role="riff", cutoff=3600)
    # ---- the gloss: chord stabs, a pad, the prism
    if not (hint or bare):
        # thirds are earned: the groove and the early build voice the chords as power chords (root, fifth, octave)
        ch = chord(b) if (full or dip or (build and b.u >= 0.6)) else [root(b) + 12, root(b) + 19, root(b) + 24]
        for p in ((2, 6, 10, 14) if not (tune.HOOK and tune.HOOKS[tune.HOOK]["voice"] == "stab_hook") else ()):
            ph = (b.c * 16 + p) / 64
            cut = 900 + 4200 * (0.5 - 0.5 * math.cos(2 * math.pi * ph)) if not build else 700 + 5000 * build_u(b, p)
            m.play("stab", at(b, p), 0.4 if full else (0.3 * (0.2 + 0.8 * build_u(b, p)) if build else 0.3), dur=0.2,
                   send=0.15, bus="pump", role="chord", notes=tuple(mm + 12 for mm in ch[:3]), cutoff=round(cut, -1))
        m.play("pad", b.t, 0.2 if not dip else 0.3, dur=b.bar, send=0.25, bus="pump", role="chord",
               notes=tuple(mm + 12 for mm in ch), cutoff=1600 + (1600 if full else 0))
    if part == "drop":
        wide(m, b, 0.45)
    if full:
        prism_arp(m, b, 0.11)
    elif build and b.u >= 0.15:
        prism_arp(m, b, 0.04 + 0.1 * b.u1)
    if hint:
        m.play("pad", b.t, 0.18, dur=b.bar, send=0.6, role="chord", notes=(52, 59, 64, 66), cutoff=900, a=0.6, r=1.0)


def final_hit(m, b: Bar) -> None:
    """The final hit: the one lift, E MAJOR, on everything at once; then the ring-out."""
    if b.ring != 0:
        return
    t = b.t
    m.play("kick", t, 1.0, role="drums", duck=True, punch=1.2, long=0.6, low=40)
    m.play("impact", t, 0.95, role="fx", size=1.8)
    m.play("crash", t, 0.5, send=0.6, role="drums", long=2.4)
    m.play("pad", t, 0.45, dur=3.5, send=0.7, role="chord", notes=tuple(tune.LIFT + [40, 47, 68, 71, 76]),
           cutoff=5200, a=0.003, r=2.5)
    m.play("wide_stack", t, 0.5, dur=3.5, send=0.5, role="chord", notes=(64, 68, 71, 76), cutoff=9000)
    m.play("shimmer", t, 1.2, dur=3.5, send=0.7, role="chord", notes=(88, 92, 95))
    m.play("sub808", t, 0.45, pitch=28, dur=3.0, role="bass", slide=21, decay=1.4)
    m.play("fat_bass", t, 0.9, pitch=40, dur=1.2, role="riff", wow=1.0, bite=0.8)
    m.play("string_chord", t, 0.3, dur=3.5, send=0.5, role="chord", notes=(40, 47, 52, 56, 59, 64))
    for i, mm in enumerate((80, 83, 88, 92, 95)):
        m.play("glass", t + 0.04 * i, 0.14, pitch=mm, dur=3.5, pan=0.15 + 0.17 * i, send=0.8, role="fx")


def end_hit(m, b: Bar) -> None:
    """An excerpt's last downbeat (not the film's ending, which keeps the lift): a hit on E minor that rings."""
    t = b.t
    m.play("kick", t, 1.0, role="drums", duck=True, punch=1.1, long=0.5, low=42)
    m.play("impact", t, 0.8, role="fx", size=1.4)
    m.play("crash", t, 0.4, send=0.5, role="drums", long=2.0)
    m.play("sub808", t, 0.6, pitch=28, dur=2.0, role="bass", slide=40, decay=0.9)
    m.play("pad", t, 0.3, dur=2.5, send=0.6, role="chord", notes=(52, 55, 59, 64, 71), cutoff=4000, a=0.003, r=1.8)


# ------------------------------------------------------------------------------------------------ the drop
# The Seven Lions drop (third pass): melodic dubstep with trance in it, at 120 BPM felt in half time (kick on 1, a
# huge snare on 3: the weight of 140-150 BPM dubstep). The hook rides on top on its own voice and as a
# melody of chords on a wide, rhythmically gated supersaw stack whose gate rate moves through the bar (eighths,
# eighth triplets, sixteenths, sixteenth triplets); in the hook's rests a talking wobble bass answers (call and
# response), a mono sub holds the floor at 37-65 Hz. The break changes every two bars (LIONS_BREAKS) and is full of
# triplets: triplet kicks and ghost snares, triplet hats and rides off the grid, triplet fills. Textures: an FM
# screech, a vocal 'yoy', a reversed hit, pitch dives, a stutter at the end of a phrase, white-noise washes.
T3 = 4 / 3                    # a sixteenth triplet, in sixteenths
E3 = 8 / 3                    # an eighth triplet
LIONS_BREAKS = [              # (kicks, ghost snares, hats as (position, kind)) per two-bar phrase, bar A then bar B
    ([(0, 10), (0, 3, 10 + E3 / 2)], [(6, 14 + T3 / 2), (6.5, 12 + T3, 12 + 2 * T3)],
     [[(i * E3, "t") for i in range(6)], [(i * E3, "t") for i in range(6)] + [(13 + T3 * k / 2, "r") for k in range(3)]]),
    ([(0, 6, 11), (0, 2 + E3 / 2, 11)], [(4 + T3, 13 + T3 / 2), (5, 14)],
     [[(2 * i + 0.25, "o") for i in range(8)], [(2 * i + 0.25, "o") for i in range(8)]]),
    ([(0, E3, 10, 10 + E3), (0, 11)], [(4 + E3 / 2, 14 + T3 / 2), (3, 6, 15)],
     [[(i * T3, "t") for i in range(12)], [(i * E3, "t") for i in range(6)]]),
    ([(0, 3, 10), (0, 7, 10 + E3 / 2)], [(6, 13), (5, 6 + T3)],
     [[(2 * i + 0.25, "o") for i in range(8)], [(i * E3, "t") for i in range(4)]]),
]
LIONS_SUB = {40: 28, 36: 36, 43: 31, 38: 26}      # root (E2 C2 G2 D2) -> the sub's note: E1 C2 G1 D1 (41 65 49 37 Hz)
GATE_SEQ = [("8",), ("8t",), ("16", "16t"), ("8t", "16t")]


def lions(m, b: Bar) -> None:
    """One bar of the drop (see the block comment above). `ldrop` is its arrival bar; `lions` the bars after."""
    k = max(b.run, 0)
    phrase = (k // 2) % 4
    ab = k % 2
    kicks, ghosts, hats = (z[ab] for z in LIONS_BREAKS[phrase])
    rf, an, bl = lines(b)
    ch = chord(b)
    r0 = root(b)
    last_of_phrase = ab == 1 and phrase in (1, 3)
    # ---- the arrival
    if b.part == "ldrop" or (k % 4 == 0):
        big = b.part == "ldrop"
        m.play("impact", b.t, 0.7 if big else 0.4, role="fx", size=1.4 if big else 0.9)
        m.play("crash", b.t, 0.5, send=0.5, role="drums", long=2.2)
        m.play("wash", b.t, 1.3 if big else 0.6, dur=2 * BAR, role="fx", seed=b.seed)
    if k % 4 == 3:                                       # into the next phrase: a reversed hit swelling to the line
        m.play("rev_hit", b.t + b.bar - 1.2, 0.45, dur=1.2, role="fx", size=1.0)
    # ---- drums: half time, the break changing every two bars, triplets everywhere
    for p in kicks:
        m.play("kick", at(b, p), 1.0 if p == 0 else 0.8, role="drums", duck=True, punch=1.3, long=0.32, low=45)
    m.play("big_snare", at(b, 8), 0.9, role="drums", duck=True, tone=175)
    for p in ghosts:
        m.play("snare", at(b, p), 0.22, pan=0.42, role="drums", tone=230, long=0.06)
    for p, kind in hats:
        if kind == "t":
            m.play("hat", at(b, p), 0.16 if p % 4 else 0.22, pan=0.35 + 0.3 * ((p * 3) % 2 > 0.5), role="drums",
                   long=0.02, metal=0.5)
        elif kind == "r":
            m.play("hat", at(b, p), 0.12, pan=0.7, role="drums", long=0.015, metal=0.3)
        else:
            m.play("hat", at(b, p), 0.2, pan=0.62, send=0.15, role="drums", long=0.16, metal=0.85)   # a ride, late
    if last_of_phrase:                                   # a triplet fill: eighth triplets, then sixteenth triplets
        for i, p in enumerate((12, 12 + E3 / 2, 12 + E3, 14, 14 + T3 / 2, 14 + T3, 14 + 1.5 * T3)):
            m.play("snare", at(b, p), 0.35 + 0.08 * i, pan=0.35 + 0.05 * i, send=0.2, role="drums",
                   tone=200 + 15 * i, long=0.07)
        m.play("tom", at(b, 12), 0.5, pan=0.6, send=0.2, role="drums", f=85, long=0.35)
    # ---- the floor: a mono sub on the bar's root, a pitch dive into the next phrase
    sub_m = LIONS_SUB.get(r0 - b.tr, r0 - 12) + b.tr
    m.play("sub", b.t, 0.54, pitch=sub_m, dur=b.bar * (0.97 if not last_of_phrase else 0.8), bus="pump", role="sub")
    if last_of_phrase:
        m.play("sub808", at(b, 13), 0.4, pitch=sub_m - 12, dur=3 * b.s16, bus="pump", role="sub", slide=sub_m + 12,
               decay=0.5)
    # ---- the hook: a melody of gated chords, its own voice on top
    occupied = []
    seq = GATE_SEQ[k % 4]
    for i, (p, ln, mm) in enumerate(an):
        sec = ln * b.s16
        held = ln >= 6
        if held and b.c in (1, 3):                       # the held note: the stack hits it, the bass answers
            sec_st = 2 * b.s16
        else:
            sec_st = sec
        rates = tuple((j * sec_st / len(seq), RATE_S[nm] * b.beat) for j, nm in enumerate(seq))
        depth = 0.55 if b.part == "ldrop" and p < 8 else 0.85     # the first beats land whole, then the gate bites
        m.play("gated_stack", at(b, p), 0.55, pitch=mm, dur=round(sec_st, 4), bus="pump", role="chord",
               notes=stab_notes(b, mm), rates=rates, depth=depth)
        m.play("gated_stack", at(b, p), 0.16, pitch=mm - 12, dur=round(sec_st, 4), bus="pump", role="chord",
               notes=tuple(x - 12 for x in stab_notes(b, mm)[1:]), rates=rates, depth=depth)
        occupied.append((p, p + sec_st / b.s16))
    hook_line(m, b, an, 0.7, send=0.35, echo=0.2)
    wide(m, b, 0.3 if b.part == "ldrop" else 0.2, cutoff=9000)
    # ---- the answer: a talking wobble bass in the gaps the chords leave
    gaps, pos = [], 0.0
    for a0, a1 in sorted(occupied):
        if a0 - pos >= 1.5:
            gaps.append((pos, a0))
        pos = max(pos, a1)
    if 16 - pos >= 1.5:
        gaps.append((pos, 16))
    for g0, g1 in gaps:
        if g0 < 1:                                   # the downbeat belongs to the kick and the sub
            g0 = 1
        span = (g1 - g0) * b.s16
        names = ("8t", "16t") if span > 4 * b.s16 else ("16", "16t") if span > 2 * b.s16 else ("16t",)
        rates = tuple((j * span / len(names), RATE_S[nm] * b.beat) for j, nm in enumerate(names))
        m.play("wob", at(b, g0), 0.85, pitch=r0 + 12 if b.c % 2 else r0, dur=round(span * 0.96, 4), bus="pump",
               role="bass", rates=rates, dive=-12.0 if (last_of_phrase and g1 >= 15) else 0.0,
               vowels=("o", "a") if b.c % 2 == 0 else ("u", "e"), seed=b.g)
    # ---- textures: a yoy, a screech, the stutter at the end of a phrase
    if k % 4 == 1:
        m.play("yoy", at(b, 14), 0.45, pitch=r0 + 24, dur=2 * b.s16 * 0.95, pan=0.4, send=0.2, role="fx")
    if k % 4 == 2:
        m.play("screech", at(b, 13), 0.3, pitch=r0 + 36, dur=3 * b.s16, pan=0.65, send=0.25, role="fx", seed=b.g)
    if k % 8 == 7:
        b.events.append({"fx": "glitch", "t": b.t, "beat": b.beat, "plan": [(3, "stut32")]})
    m.play("pad", b.t, 0.12, dur=b.bar, send=0.4, bus="pump", role="chord", notes=tuple(x + 12 for x in ch),
           cutoff=5000)



# ------------------------------------------------------------------------------------------------ hellfire
def hellfire(m, b: Bar) -> None:
    """Hellfire (Final Boss Remix): metal (the owner, 02:05: "'metal' from before was already basically right"; the
    third pass's wall of sound is kept as `hellfire_wall`, score.py --hellfire wall). The riff as drop-tuned power chords on a plucked-string model through a
    high-gain amp, double tracked hard left and right, palm muted on the low E and open on the moving notes; in the
    full mix the gaps fill with sixteenth chugs over a double kick; a roaring bass guitar an octave down; the answer
    on a screaming lead with heat-haze vibrato; a boss-fight ostinato; fire crackle and rising air. Its dip is
    `break` (the drums and the chugs leave: one open chord rings into the choir and the fire) and `half` (the
    half-time breakdown: only the riff's hits, a snare on 3)."""
    part = b.part
    rf, an, bl = lines(b)
    half = part == "half"
    brk = part == "break"
    full = part in ("full", "drop")
    build = is_build(b)
    role = low_role(b)
    stop_events(b)
    drop_hit(m, b)
    occupied = {q for p, ln, mm in bl for q in range(p, p + ln)}
    # ---- guitars
    if brk:
        for side, var in ((0.3, 4), (0.7, 5)):
            m.play("chug", b.t + 0.006 * var, 0.34, pitch=root(b), dur=round(b.bar * 0.98, 4), pan=side, send=0.35,
                   role="chord", muted=False, var=var)
    else:
        for p, ln, mm in bl:
            sec = round(ln * b.s16 * 0.95, 4)
            muted = mm == root(b) and ln <= 3
            for side, var, dt in ((0.0, 0, 0.0), (1.0, 1, 0.007)):
                m.play("chug", at(b, p) + dt, 0.3, pitch=mm, dur=sec, pan=side, bus="pump", role=role, muted=muted,
                       var=var)
            m.play("bass_gtr", at(b, p), 0.42, pitch=mm - 12, dur=sec, bus="pump", role="sub")
        if full or (build and b.u > 0.3):
            for q in range(16):
                if q not in occupied and q < until(b):
                    for side, var, dt in ((0.0, 2, 0.0), (1.0, 3, 0.006)):
                        m.play("chug", at(b, q) + dt, 0.2, pitch=root(b), dur=round(b.s16 * 0.9, 4), pan=side,
                               bus="pump", role="chord", muted=True, var=var)
    # ---- drums
    if brk:
        m.play("tom", at(b, 12), 0.35, pan=0.3, send=0.5, role="drums", f=80, long=0.5)
        m.play("tom", at(b, 14), 0.45, pan=0.7, send=0.5, role="drums", f=70, long=0.5)
    elif half:
        for p, ln, mm in bl:
            m.play("kick", at(b, p), 0.9, role="drums", duck=True, punch=1.4, long=0.3, low=50)
        m.play("snare", at(b, 8), 1.0, send=0.5, role="drums", tone=165, long=0.4)
        m.play("clap", at(b, 8), 0.4, send=0.4, role="drums", seed=2)
        for i in range(0, 16, 2):
            m.play("hat", at(b, i), 0.08, pan=0.7, send=0.1, role="drums", long=0.2, metal=0.85)
    else:
        if full:
            for q in range(16):
                m.play("kick", at(b, q), 0.62 if q % 4 else 0.85, role="drums", duck=True, punch=1.5, long=0.12, low=56)
        else:
            for p, ln, mm in bl:
                if p < until(b):
                    m.play("kick", at(b, p), 0.85, role="drums", duck=True, punch=1.4, long=0.2, low=52)
        if not build or b.u > 0.3:
            for p in (4, 12):
                if p < until(b):
                    m.play("snare", at(b, p), 0.85, send=0.4, role="drums", tone=170, long=0.3)
                    m.play("clap", at(b, p), 0.3, send=0.3, role="drums", seed=2)
        for i in range(0, 16, 2):
            m.play("hat", at(b, i), 0.1 if i % 4 else 0.13, pan=0.72, send=0.1, role="drums", long=0.22, metal=0.9)
        if b.c == 0 and part != "drop":
            m.play("crash", b.t, 0.3, pan=0.3, send=0.3, role="drums", long=1.4)
    if build:
        for i in range(int(until(b))):
            u = build_u(b, i)
            m.play("tom", at(b, i), 0.25 + 0.4 * u, pan=0.3 + 0.13 * (i % 4), send=0.25, bus="top", role="build",
                   f=150 - 70 * ((i % 4) / 3), long=0.25)
        riser_bar(m, b, 0.35)
    if b.fill and not build:
        for i, f in enumerate((190, 170, 150, 130, 115, 100, 90, 80)):
            m.play("tom", at(b, 8 + i), 0.55, pan=0.2 + 0.08 * i, send=0.3, role="drums", f=f, long=0.3)
    # ---- the answer: a screaming lead
    for p, ln, mm in an:
        m.play("heat_lead", at(b, p), 0.2 if not (half or brk) else 0.15, pitch=mm + 12, dur=ln * b.s16 * 0.95,
               send=0.3 if not brk else 0.6, echo=0.15, role="hook" if tune.HOOK else "answer")
        if full:
            m.play("heat_lead", at(b, p), 0.1, pitch=mm, dur=ln * b.s16 * 0.95, pan=0.35, send=0.25,
                   role="hook" if tune.HOOK else "answer", vib=0.25)
    # ---- the boss: an ostinato and a choir
    if full or part == "groove":
        pat = [76, 71, 72, 71] if not tune.MELODY_SHIFT else [81, 76, 77, 76]
        for q in range(16):
            m.play("boss", at(b, q), 0.07, pitch=pat[q % 4] + b.tr, dur=b.s16 * 0.9, pan=0.65, send=0.2, role="lead")
    if not build:
        m.play("choir", b.t, 0.3 if brk else (0.2 if half else 0.12), dur=b.bar, send=0.5, bus="pump", role="chord",
               notes=tuple(chord(b)[:3]))
    if part == "drop":
        wide(m, b, 0.35, cutoff=5000)
    # ---- heat
    m.play("crackle", b.t, 0.1 if not (half or brk) else 0.16, dur=b.bar, role="fx", seed=b.seed)
    m.play("heat_air", b.t, 0.05 if not brk else 0.09, dur=b.bar, send=0.3, role="fx", seed=b.seed)


def hellfire_wall(m, b: Bar) -> None:
    """Hellfire (Final Boss Remix), third pass: a WALL OF SOUND rather than metal (the owner is not a metal fan; the
    arrangement won him over, not the heaviness). The arrangement is the second pass's: the low line drives it,
    a half-time breakdown (`half`), a `break` where one chord rings into the choir and the fire, the boss
    ostinato, the double-time lift on the crashes. The tone changed: the guitars are thick, wide, sustained
    distorted chords (root, fifth, octave and the ninth) in four detuned takes across the field, the top rolled off;
    a shimmering high layer; the hook floating on top on a clean, sad, bending lead; drums big and roomy (a long kick, a snare with a big room, washing rides) instead of tight
    sixteenth double kicks; the heat stays as warmth and haze (saturation, rising air, a pitch shimmer)."""
    part = b.part
    rf, an, bl = lines(b)
    half = part == "half"
    brk = part == "break"
    full = part in ("full", "drop")
    build = is_build(b)
    stop_events(b)
    drop_hit(m, b)
    r0 = root(b)
    # ---- the wall: sustained chords re-struck with the low line, held to the next note (legato)
    takes = ((0.0, 0, 0.0, -7.0), (1.0, 1, 0.009, 7.0), (0.25, 2, 0.004, -3.0), (0.75, 3, 0.013, 3.0))
    narrow = ((0.38, 0, 0.0, -7.0), (0.62, 1, 0.009, 7.0))       # before an arrival the wall is narrower
    if brk:
        for side, var, dt, det in narrow:
            m.play("wall", b.t + dt, 0.3, pitch=r0, dur=round(b.bar * 0.98, 4), pan=side, send=0.5, role="chord",
                   notes=(r0, r0 + 7, r0 + 12, r0 + 14), var=var + 4, detune=det)
    else:
        hits = [q for q in bl if q[0] < until(b)]
        if half:
            hits = hits[:1] + [q for q in hits if q[0] == 8] or hits[:1]
        for i, (p, ln, mm) in enumerate(hits):
            nxt = hits[i + 1][0] if i + 1 < len(hits) else until(b)
            sec = round(max(nxt - p, ln) * b.s16 * 0.98, 4)
            ch = (r0, r0 + 7, r0 + 12, r0 + 14)              # the chord stays on the bar's root; the line moves under
            for side, var, dt, det in (takes if (full or half) else narrow):
                m.play("wall", at(b, p) + dt, 0.2 if (full or half) else 0.26, pitch=r0, dur=sec, pan=side,
                       bus="pump", send=0.3, role="chord", notes=ch, var=var, detune=det)
            m.play("bass_gtr", at(b, p), 0.36, pitch=mm - 12, dur=round(min(ln, nxt - p) * b.s16 * 0.95, 4),
                   bus="pump", role="sub")
    # ---- drums: big and roomy
    if brk:
        m.play("tom", at(b, 12), 0.35, pan=0.3, send=0.7, role="drums", f=80, long=0.7)
        m.play("tom", at(b, 14), 0.45, pan=0.7, send=0.7, role="drums", f=70, long=0.7)
    elif half:
        m.play("kick", at(b, 0), 0.95, role="drums", duck=True, punch=1.1, long=0.55, low=44)
        m.play("big_snare", at(b, 8), 0.75, role="drums", tone=160)
        for i in range(0, 16, 4):
            m.play("crash", at(b, i), 0.1, pan=0.75, send=0.4, role="drums", long=1.2)
    else:
        for p, ln, mm in bl:
            if p < until(b) and (full or p % 8 in (0, 3, 6)):
                m.play("kick", at(b, p), 0.85 if p % 4 == 0 else 0.6, role="drums", duck=True, punch=1.05, long=0.5,
                       low=46)
        if not build or b.u > 0.3:
            for p in (4, 12):
                if p < until(b):
                    m.play("big_snare", at(b, p), 0.6, role="drums", tone=165)
        for i in range(0, 16, 2):
            if i < until(b):
                m.play("hat", at(b, i), 0.09 if i % 4 else 0.12, pan=0.72, send=0.35, role="drums", long=0.35,
                       metal=0.6)
        if full:                                            # the lift: washing rides on every beat
            for i in range(0, 16, 4):
                m.play("crash", at(b, i), 0.09, pan=0.3, send=0.4, role="drums", long=1.0)
        if b.c == 0 and part != "drop":
            m.play("crash", b.t, 0.3, pan=0.3, send=0.5, role="drums", long=2.0)
    if build:
        for i in range(int(until(b))):
            u = build_u(b, i)
            m.play("tom", at(b, i), 0.22 + 0.35 * u, pan=0.3 + 0.13 * (i % 4), send=0.45, bus="top", role="build",
                   f=150 - 70 * ((i % 4) / 3), long=0.4)
        riser_bar(m, b, 0.35)
    if b.fill and not build:
        for i, f in enumerate((190, 170, 150, 130, 115, 100, 90, 80)):
            m.play("tom", at(b, 8 + i), 0.5, pan=0.2 + 0.08 * i, send=0.5, role="drums", f=f, long=0.5)
    # ---- the tune, floating: a clean, sad, bending lead
    for p, ln, mm in an:
        if p >= until(b):
            continue
        m.play("sad_lead", at(b, p), 0.36 if not (half or brk) else 0.3, pitch=mm, dur=ln * b.s16 * 0.96,
               send=0.55, echo=0.3, role="hook" if tune.HOOK else "answer", bend=-1.0 if ln >= 3 else -0.5)
    # ---- the boss: the ostinato, now a shimmering high layer; a choir
    if full or part == "groove":
        pat = [76, 71, 72, 71] if not tune.MELODY_SHIFT else [81, 76, 77, 76]
        for q in range(16):
            m.play("bell", at(b, q), 0.035, pitch=pat[q % 4] + 12 + b.tr, dur=0.5, pan=0.2 + 0.6 * (q % 2), send=0.6,
                   role="lead")
    if not build:
        m.play("choir", b.t, 0.3 if brk else (0.2 if half else 0.12), dur=b.bar, send=0.6, bus="pump", role="chord",
               notes=tuple(chord(b)[:3]))
    m.play("haze", b.t, 0.9 if (full or brk) else 0.6, dur=b.bar, send=0.4, role="chord",
           notes=tuple(x + 24 for x in chord(b)[:3]), seed=b.seed)
    if part == "drop":
        wide(m, b, 0.3, cutoff=4500)
    # ---- heat, as warmth: rising air and a little crackle
    m.play("crackle", b.t, 0.05 if not (half or brk) else 0.08, dur=b.bar, role="fx", seed=b.seed)
    m.play("heat_air", b.t, 0.05 if not brk else 0.09, dur=b.bar, send=0.5, role="fx", seed=b.seed)


# ------------------------------------------------------------------------------------------------ hackerman
GAMES = ("launcher", "shatter", "grind", "night")


def hackerman(m, b: Bar) -> None:
    """Hackerman (Sudo Remix): the machine. First chiptune (pulse waves, a 4-bit triangle bass playing the riff,
    noise drums, thirty-second arpeggios, the answer on a pulse lead with moving width). In the arcade (a game color
    on the bar, or part "double") the break doubles up into a drum and bass roller: a two-step break with ghost
    snares, and the riff becomes the bass line on a reese, an octave down, while the chip voices stay on top."""
    part = b.part
    rf, an, bl = lines(b)
    color = b.color
    dnb = bool(color) or part == "double" or b.sec == "arcade"
    build = is_build(b)
    role = low_role(b)
    stop_events(b)
    drop_hit(m, b)
    # ---- drums
    if dnb:
        for p in (0, 10):
            m.play("kick", at(b, p), 0.95, role="drums", duck=True, punch=1.3, long=0.22, low=50)
        m.play("kick", at(b, 7), 0.5, role="drums", duck=True, punch=1.1, long=0.16, low=52)
        for p in (4, 12):
            m.play("snare", at(b, p), 0.85, send=0.12, role="drums", tone=250, long=0.16, bright=11000)
            m.play("chip_noise", at(b, p), 0.3, role="drums", long=0.06, rate=9000)
        for p in (6, 9, 15):
            m.play("snare", at(b, p), 0.22, pan=0.45, role="drums", tone=260, long=0.05, bright=9000)
        for i in range(16):
            m.play("hat", at(b, i), 0.13 if i % 2 else 0.19, pan=0.6, role="drums", long=0.012 if i % 2 else 0.025,
                   metal=0.4)
        if b.k % 2 == 1:
            for i in range(8):
                m.play("hat", at(b, 12) + i * b.s16 / 2, 0.1, pan=0.7, role="drums", long=0.01, metal=0.3)
        for i in range(4):
            m.play("hat", at(b, 4 * i + 2), 0.07, pan=0.3, role="drums", long=0.25, metal=0.9)
    else:
        # the chip groove is half time (snare on 3, eighth hats), so the arcade's roller is heard to double up
        for p in (0, 10) if not build else (0, 4, 8, 12):
            if p < until(b):
                m.play("chip_kick", at(b, p), 0.95, role="drums", duck=True)
        if not build or b.u > 0.3:
            for p in (8,) if not build else (4, 12):
                if p < until(b):
                    m.play("chip_noise", at(b, p), 0.7, send=0.15, role="drums", long=0.09, rate=9000)
                    m.play("snare", at(b, p), 0.3, role="drums", tone=240, long=0.1)
        for i in range(0, 16, 2):
            if build and build_u(b, i) > 0.6:              # the top of the build: the hats leave with the floor
                continue
            m.play("chip_noise", at(b, i), 0.2 if i % 4 else 0.26, pan=0.75 if i % 4 else 0.3, role="drums",
                   long=0.012 if i % 4 else 0.025, rate=22000)
        if build:                                  # the power-up: a pulse climbing the scale, faster and higher
            scale = [0, 3, 5, 7, 10]
            p = 0.0
            while p < until(b):
                u = build_u(b, p)
                step = 2 if u < 0.4 else 1 if u < 0.75 else 0.5
                if p % step == 0:
                    i = int(u * 14 + (p / step) % 3)
                    mm = 64 + tune.MELODY_SHIFT + b.tr + 12 * (i // 5) + scale[i % 5]
                    m.play("chip_arp", at(b, p), 0.18 + 0.2 * u, pitch=mm, pan=0.35 + 0.3 * ((p / step) % 2),
                           bus="top", role="build")
                    if p % 4 == 0:
                        m.play("chip_noise", at(b, p), 0.12 + 0.1 * u, bus="top", role="build", long=0.04, rate=4000)
                p += 0.5
            riser_bar(m, b, 0.14)
    if b.fill and not build:
        for i, p in enumerate((12, 13, 14, 15)):
            m.play("chip_noise", at(b, p), 0.4, role="drums", long=0.05, rate=5000 + 2500 * i)
    # ---- the riff
    for p, ln, mm, slide in with_slides(bl, prev_note(b)):
        if p >= until(b):
            continue
        sec = ln * b.s16 * 0.9
        if dnb:
            m.play("reese", at(b, p), 0.55, pitch=mm - 12, dur=round(sec, 4), bus="pump", role=role,
                   cutoff=700 + 300 * (b.k % 2), seed=b.g)
            m.play("chip_pulse", at(b, p), 0.14, pitch=mm + 12, dur=sec * 0.7, pan=0.4, role=role, duty=0.125)
        else:
            m.play("chip_bass", at(b, p), 0.6, pitch=mm, dur=sec, bus="pump", role=role, slide=slide)
            m.play("chip_pulse", at(b, p), 0.16, pitch=mm + 12, dur=sec, pan=0.4, bus="pump", role=role, duty=0.125)
    if part == "drop" or (dnb and b.c in (0, 1)):
        subs(m, b, with_slides(bl, prev_note(b)), 0.3, 3)
    # ---- arps
    ch = chord(b)
    if color != "night":
        for i in range(32):
            mm = ch[i % 4] + 12 + (12 if (i // 4) % 2 else 0)
            m.play("chip_arp", at(b, i / 2), 0.09, pitch=mm, pan=0.1 + 0.8 * (i % 2), bus="pump",
                   role="chord")
    # ---- the answer
    shift = {"grind": -12, "shatter": 12}.get(color, 0)
    for p, ln, mm in an:
        sec = ln * b.s16 * 0.92
        if color == "night":
            m.play("chip_tri", at(b, p), 0.4, pitch=mm, dur=sec, echo=0.45, send=0.3, role="answer")
        else:
            m.play("chip_pulse", at(b, p), 0.36, pitch=mm + shift, dur=sec, echo=0.25, send=0.12, role="answer",
                   duty=0.25, pwm=0.18, vib=0.15, grind=color == "grind")
    # ---- terminal and game colors
    if not dnb:
        for i in range(16):
            r = (zlib.crc32(f"tick{b.g}{i}".encode()) % 1000) / 1000
            if r < 0.35:
                m.play("tick", at(b, i) + r * 0.05, 0.08, pan=r * 2.5 % 1, role="fx", f=round(2500 + 7000 * r, -1))
    if color == "launcher" and b.k % 2 == 0:
        m.play("chip_pulse", b.t, 0.22, pitch=83, dur=0.08, pan=0.6, role="fx", duty=0.5)
        m.play("chip_pulse", b.t + 0.08, 0.2, pitch=88, dur=0.4, pan=0.6, echo=0.3, role="fx", duty=0.5)
    if color == "shatter":
        m.play("shatter", b.t, 0.6, dur=0.9, role="fx", seed=b.g)
    if color == "grind":
        for i in range(16):
            m.play("chip_arp", at(b, i), 0.06, pitch=64 + (i * 5) % 24, pan=0.7, role="fx")
    if color == "night":
        m.play("square_pad", b.t, 0.05, dur=b.bar, send=0.4, role="chord", notes=tuple(ch))
    elif dnb:                                    # the roller's bed: a square-wave chord, offbeat chip stabs
        m.play("square_pad", b.t, 0.06, dur=b.bar, send=0.3, bus="pump", role="chord", notes=tuple(ch))
        for p in (2, 6, 10, 14):
            for j, mm in enumerate(ch[:3]):
                m.play("chip_arp", at(b, p), 0.07, pitch=mm + 12, pan=0.25 + 0.25 * j, bus="pump", role="chord")
    if part == "drop":
        wide(m, b, 0.35)


# ------------------------------------------------------------------------------------------------ hyperborea
def hyperborea(m, b: Bar) -> None:
    """Hyperborea (Brainfreeze Remix): the long valley and the climb out of it. Enormous space, cold air. `break`:
    no drums, the riff as slow struck glass two octaves up (only its long notes), the answer on a far-off lead, a
    wide pad, wind, a sub you feel more than hear. `half`: a soft half-time pulse joins, the glass plays every note.
    `build`: the climb, clearly higher bar by bar: kicks gather (half, quarters, then eighths), the riff comes back
    in the low register on the fat bass, a prism of glass arpeggios climbs an octave per two bars, the pad opens,
    a roll and a riser; the last two bars thin out under the four hard picture cuts (glass, crash, a shatter each),
    and the stop falls on beat 4."""
    part = b.part
    rf, an, bl = lines(b)
    build = is_build(b)
    brk = part == "break"
    stop_events(b, m)
    drop_hit(m, b, 0.8)
    ch = chord(b)
    u = b.u1 if build else 0.0
    # ---- space
    m.play("pad", b.t, (0.13 if brk else 0.17) + 0.1 * u, dur=b.bar, send=0.8, bus="pump" if build else "dry", role="chord",
           notes=tuple([mm + 12 for mm in ch] + [ch[0] + 26]), cutoff=round(4200 + 5000 * u), a=0.7, r=1.6,
           spread=0.018)
    if not build:
        m.play("sub", b.t, 0.22 if brk else 0.3, pitch=root(b) - 12, dur=b.bar * 0.98, role="sub")
    m.play("wind", b.t, 0.07 if not build else 0.05, dur=b.bar, send=0.5, role="fx", seed=b.g, phase=0.25 * b.k,
           width=0.7 if brk else 0.4)
    # ---- the riff as glass
    for p, ln, mm in rf or bl:
        if brk and ln < 3:
            continue
        m.play("glass", at(b, p), (0.2 if rf else 0.11) * (1 + 0.8 * u), pitch=mm + 24 + (12 if u > 0.5 else 0),
               dur=2.4 if brk else 1.4, pan=0.3 + 0.4 * ((p // 3) % 2), send=0.8, echo=0.3,
               role="riff" if rf else "bass")
    if build:                               # the riff comes back in the low register as the climb gathers
        for p, ln, mm, slide in with_slides(bl, prev_note(b)):
            if p < until(b):
                m.play("fat_bass", at(b, p), 0.4 + 0.7 * u, pitch=mm, dur=round(ln * b.s16 * 0.9, 4), bus="pump",
                       role=low_role(b), slide=slide, wow=round(0.3 + 0.7 * u, 2), bite=0.6)
    # ---- the answer, far away (closer as the build climbs)
    for p, ln, mm in an:
        if brk:
            m.play("glass", at(b, p), 0.12, pitch=mm + 12, dur=2.0, pan=0.6, send=0.85, role="answer")
        else:
            m.play("air_lead", at(b, p), 0.13 + 0.12 * u, pitch=mm + 12 + (12 if u > 0.6 else 0),
                   dur=ln * b.s16 * 1.3, send=0.8 - 0.4 * u, echo=0.35, role="answer")
    # ---- pulse
    if part in ("half", "groove"):
        m.play("kick", b.t, 0.7, role="drums", duck=True, punch=0.7, long=0.5, low=42)
        m.play("clap", at(b, 8), 0.35, send=0.9, role="drums", seed=3)
        m.play("snare", at(b, 8), 0.2, send=0.9, role="drums", tone=180, long=0.2)
    if part in ("half", "groove") or build:
        for i in range(16):
            r = ((i * 7 + b.g * 3) % 11) / 11
            m.play("hat", at(b, i), (0.08 if i % 4 == 2 else 0.04) * (1 + u), pan=0.2 + 0.6 * r, send=0.1,
                   role="drums", long=0.03 if i % 2 == 0 else 0.012, metal=0.3)
    if build:
        step = 8 if b.u < 0.3 else 4 if b.u < 0.6 else 2
        for p in range(0, int(until(b)), step):
            m.play("kick", at(b, p), 0.6 + 0.35 * u, role="drums", duck=True, punch=0.95 + 0.3 * u, long=0.38,
                   low=44)
        if b.u > 0.3:
            for p in (4, 12):
                if p < until(b):
                    m.play("clap", at(b, p), 0.5 + 0.4 * u, send=0.5, role="drums", seed=3)
        prism_arp(m, b, 0.06 + 0.1 * u, top=3 + int(2 * u), voice="glass", sec=0.6)
        roll(m, b, 0.3 + 0.3 * u)
        riser_bar(m, b, 0.4)
        if b.u == 0:
            m.play("riser_long", b.t, 0.18, dur=6 * BAR - BEAT, bus="top", role="build", seed=b.g)
    for beat, kind in b.accents:
        ta = b.t + beat * b.beat
        if kind == "knob":                     # the lock screen's knob dragged across: a bright slide
            m.play("air_sweep", ta, 0.3, dur=0.7, pan=0.45, bus="top", role="fx", seed=f"knob{b.g}")
            m.play("glass", ta + 0.68, 0.1, pitch=ch[0] + 36, dur=0.6, pan=0.6, send=0.5, bus="top", role="fx")
            continue
        if kind == "key":                      # a key of the password
            m.play("tick", ta, 0.16, pan=0.4 + 0.2 * ((beat * 10) % 2 > 1), bus="top", role="fx", f=3200)
            continue
        if kind == "hard":
            m.play("crash", ta, 0.32, send=0.6, role="fx", long=1.0)
            m.play("shatter", ta, 0.55, dur=0.8, role="fx", seed=f"{b.g}:{beat}")
            m.play("glass", ta, 0.2, pitch=ch[0] + 36, dur=1.2, pan=0.5, send=0.7, role="fx")
            m.play("kick", ta, 0.8, role="drums", duck=True, punch=1.0, long=0.5, low=40)
        else:
            m.play("reverse_swell", ta - 1.0, 0.18, dur=1.0, role="fx")
            m.play("glass", ta, 0.16, pitch=ch[0] + 24, dur=2.0, pan=0.5, send=0.8, role="fx")


# ------------------------------------------------------------------------------------------------ vaporwave
VAPOR_IDEAS = {"drop": "drop", "groove": "groove", "chop": "chop", "half": "half", "double": "double"}
VAPOR_TAPE = 3              # semitones the arrangement writes UP, which the slowed tape (score_voices.TAPE) takes back


def vaporwave(m, b: Bar) -> None:
    """Vaporwave (ADHD Remix): chopped and slowed. Played on a fast tape and slowed down three semitones, so the
    drums, the attacks and the room are truly dragged; the riff an octave down on a lazy slap bass behind the beat,
    soft seventh chords, a gated eighties snare, the answer on an FM electric piano. It keeps getting distracted:
    bar by bar it changes its mind (a vocal-chop answer, a half-time slump, a double-time rush, a tape stop) and
    comes back to the groove."""
    part = b.part
    rf, an, bl = lines(b)
    idea = part if part in VAPOR_IDEAS else "groove"
    if b.sec != "vaporwave" and part in ("full", "drop"):
        idea = "groove"
    if b.fill and idea == "groove":
        idea = "fill"
    if part in ("build", "stop", "break", "hint"):
        idea = "groove"
    stop_events(b)
    drop_hit(m, b, 0.8)
    lazy = 0.024 + 0.006 * (b.k % 3)            # behind the beat, by a little more or less each bar
    ch = chord(b)
    seventh = (ch[0], ch[1], ch[2], ch[0] + (10 if ch[1] - ch[0] == 3 else 11))
    # ---- keys
    if idea == "double":
        for p in range(0, 16, 2):
            m.play("pad", at(b, p), 0.26, dur=b.s16 * 1.6, send=0.3, bus="pump", role="chord", notes=seventh,
                   cutoff=3000, a=0.005, r=0.1)
    else:
        m.play("pad", b.t, 0.4, dur=b.bar, send=0.45, bus="pump", role="chord", notes=seventh, cutoff=2800, a=0.05,
               r=0.6, spread=0.02)
    # ---- drums
    kicks = {"half": (0,), "double": (0, 4, 8, 12), "drop": (0,)}.get(idea, (0, 10))
    for p in kicks:
        m.play("kick", at(b, p), 0.95, role="drums", duck=True, punch=0.8, long=0.5, low=42)
    snares = {"half": (8,), "drop": (4,), "chop": ()}.get(idea, (4, 12))
    for p in snares:
        m.play("gated_snare", at(b, p) + lazy, 0.55, role="drums")
    if idea == "chop":
        for p in (4, 12):
            m.play("clap", at(b, p), 0.55, send=0.3, role="drums", seed=4)
    for i in range(0, 16, 1 if idea == "double" else 2):
        m.play("hat", at(b, i) + (0.02 if i % 4 == 2 else 0), 0.13 if i % 4 == 2 else 0.08, pan=0.65,
               role="drums", long=0.03, metal=0.6)
    if idea == "fill":
        for i, f in enumerate((220, 190, 160, 140, 120, 100)):
            m.play("gated_snare", at(b, 8) + i * b.s16 * 1.33, 0.4, role="drums", tone=f, gate=0.18)
    # ---- the riff on slap bass, an octave down and behind the beat
    if idea != "drop":
        for p, ln, mm, slide in with_slides(bl if idea != "half" else bl[::2], prev_note(b)):
            sec = ln * b.s16 * (1.0 if idea != "half" else 1.8)
            m.play("slap", at(b, p) + lazy, 0.45, pitch=mm - 12 + 12 * (ln == 1), dur=sec, bus="pump" if p % 4 else "dry",
                   role=low_role(b), slide=(slide - 12) if slide else None)
    if idea == "drop":
        m.play("sub808", b.t, 0.35, pitch=root(b) - 12, dur=b.bar * 0.9, role="bass", slide=root(b) - 17, decay=1.2)
        m.play("wash", b.t, 0.45, dur=b.bar * 1.5, role="fx", seed=b.seed)       # the arrival fills the spectrum
    # ---- the answer and the riff on keys
    for p, ln, mm in an:
        tt = at(b, p) + lazy
        sec = ln * b.s16
        if idea == "chop":
            m.play("vox_chop", tt, 0.3, pitch=mm, dur=sec, pan=0.3 + 0.4 * (p % 2), send=0.25, echo=0.3, role="answer")
        else:
            m.play("epiano", tt, 0.4, pitch=mm - 12, dur=sec * (1.6 if idea == "half" else 1.1), pan=0.45,
                   send=0.35, echo=0.25, role="answer")
            if idea == "double":
                m.play("bell", tt, 0.07, pitch=mm + 12, dur=0.7, pan=0.7, send=0.3, role="answer")
    if rf:
        for p, ln, mm in rf[::2]:
            m.play("epiano", at(b, p) + lazy, 0.12, pitch=mm + 12, dur=ln * b.s16 * 1.2, pan=0.6, send=0.4,
                   role="riff", bark=0.5)
    # ---- tape moves
    if idea == "half":
        b.events.append({"fx": "warble", "t": b.t + b.beat, "dur": 2 * b.beat, "depth": 0.06})
    if idea == "fill":
        b.events.append({"fx": "stop_tape", "t": b.t + 3.5 * b.beat, "dur": 0.5 * b.beat})
    if idea == "drop" or part == "throw":
        b.events.append({"fx": "stop_tape", "t": b.t + 2 * b.beat, "dur": 1.0 * b.beat})
        # The tune's note that the stopped tape would swallow is played anyway, OVER the dying tape, on a clean FM
        # bell an octave above the e-piano's line (the owner, 2026-12-03: put the cut note back on a different
        # instrument; the tape stop stays). It is overdubbed after the tape moves, so it does not slow with it.
        for p, ln, mm in an:
            if 8 <= p < 12:
                b.events.append({"fx": "overdub", "voice": "bell", "t": at(b, p) + lazy, "dur": 0.9,
                                 "pitch": mm - b.tr, "vel": 0.3, "pan": 0.55})


# ------------------------------------------------------------------------------------------------ zalgo
# The track breaks and heals: one composed glitch plan per bar of the tune, each a list of (beat, op).
GLITCH = [
    [(3, "stut16")],                                   # riff bar 1: clean until beat 4 stutters
    [(1, "rep"), (2, "drop"), (3, "stop")],            # riff bar 2: a buffer repeat, the beat drops out, a tape stop
    [(0, "late"), (1, "crush"), (2, "late"), (3, "rev")],   # answer bar 1: comes back WRONG (late, crushed, reversed)
    [(2, "stut32"), (3, "gate")],                      # answer bar 2: back RIGHT, then a stutter roll and a gate
]


def zalgo(m, b: Bar) -> None:
    """Zalgo (glitch Remix): the track breaks. Half-time glitch-hop weight (kick, a huge snare on 3, trap hats with
    thirty-second rolls); the riff on a growling bass whose vowel talks in eighths, doubled small by a ground-down
    square an octave up, an 808 sub springing in under it; the answer on a crushed bell that wobbles off pitch. Then the bar is cut up on the beat
    grid in post (stutters, buffer repeats, a dropped beat, a late bar, bit crush, reverse, tape stop), so the beat
    drops out and comes back wrong and then right."""
    part = b.part
    rf, an, bl = lines(b)
    build = is_build(b)
    stop_events(b)
    drop_hit(m, b, boom=False)
    for p in (0, 10) if not build else (0, 8):
        if p < until(b):
            m.play("kick", at(b, p), 1.0, role="drums", duck=True, punch=1.2, long=0.45, low=42)
    if 8 < until(b):
        m.play("snare", at(b, 8), 0.95, send=0.35, role="drums", tone=170, long=0.35)
        m.play("clap", at(b, 8), 0.5, send=0.3, role="drums", seed=5)
    for i in range(16):
        m.play("hat", at(b, i), 0.12 if i % 2 else 0.17, pan=0.6, role="drums", long=0.015, metal=0.5)
        if i in (6, 14) and (zlib.crc32(f"zhat{b.g}{i}".encode()) % 10) < 8:
            for j in range(1, 3):
                m.play("hat", at(b, i) + j * b.s16 / 3, 0.09, pan=0.7, role="drums", long=0.01, metal=0.5)
    for p, ln, mm, slide in with_slides(bl, prev_note(b)):
        if p >= until(b):
            continue
        sec = ln * b.s16 * 0.95
        m.play("growl", at(b, p), 0.5, pitch=mm, dur=round(sec, 4), bus="pump", role=low_role(b),
               rate=b.beat / 2 if ln >= 3 else b.beat / 4, vowels=("o", "a") if p % 8 else ("u", "a"), seed=b.g)
        if b.c in (0, 1):                      # a crushed square doubling the riff, so a phone speaker hears it
            m.play("chip_pulse", at(b, p), 0.1, pitch=mm + 12, dur=sec * 0.8, pan=0.55, bus="pump", role="riff",
                   duty=0.5, grind=True)
    m.play("sub808", b.t, 0.5, pitch=root(b) - 12, dur=b.beat * 1.8, bus="pump", role="sub", slide=root(b), decay=0.8)
    for p, ln, mm in an:
        m.play("crushed_bell", at(b, p), 0.25, pitch=mm, dur=ln * b.s16, send=0.3, echo=0.3, role="answer")
    for i in range(4):                                         # digital debris
        h = zlib.crc32(f"deb{b.g}{i}".encode())
        if h % 10 < 6:
            m.play("debris", at(b, h % 16), 0.12, pan=(h % 97) / 97, role="fx", seed=f"{b.g}:{i}")
    if build:
        roll(m, b, 0.5)
        riser_bar(m, b, 0.35)
    if part == "drop":
        wide(m, b, 0.2, cutoff=5000)
    if part not in ("build", "stop", "hint", "bare"):
        b.events.append({"fx": "glitch", "t": b.t, "beat": b.beat, "plan": GLITCH[b.c]})


# ------------------------------------------------------------------------------------------------ business
def business(m, b: Bar) -> None:
    """Business in the Front (Hold Music Mix): the riff as telephone hold music, completely straight, as the first
    score did it. A polite FM electric piano comping seventh chords, the riff on vibes and the answer after it, a
    root-and-fifth bossa bass, a soft drum machine (kick, rim on the clave, shaker). Band limit and mono in post."""
    rf, an, bl = lines(b)
    ch = chord(b)
    seventh = [ch[0], ch[1], ch[2], ch[0] + (10 if ch[1] - ch[0] == 3 else 11)]
    for p in (0, 3, 6, 10, 12):
        for i, c in enumerate(seventh):
            m.play("epiano", at(b, p) + 0.004 * i, 0.11, pitch=c, dur=b.s16 * 1.6, role="chord", bark=0.4)
    r = root(b) + 12
    for p, off, dd in ((0, 0, 5), (6, 7, 2), (8, 0, 5), (14, 7, 2)):
        m.play("bossa_bass", at(b, p), 0.4, pitch=r + off, dur=dd * b.s16 * 0.9, role="bass")
    for p in (0, 6, 8, 14):
        m.play("kick", at(b, p), 0.45, role="drums", punch=0.5, long=0.2, low=60)
    for p in ((0, 6, 12) if b.c % 2 == 0 else (4, 8)):
        m.play("rim", at(b, p), 0.35, role="drums")
    for i in range(16):
        m.play("shaker", at(b, i), 0.22, role="drums", acc=1.0 if i % 4 == 2 else 0.6)
    for p, ln, mm in rf:
        m.play("vibes", at(b, p), 0.36, pitch=mm + 24, dur=ln * b.s16 + 0.4, role="riff")
    for p, ln, mm in an:
        m.play("vibes", at(b, p), 0.38, pitch=mm, dur=ln * b.s16 + 0.4, role="answer")


# ------------------------------------------------------------------------------------------------ the cold open
COLD_PITCH = 35          # B1: the tube's hum (61 Hz at A = 432, mains hum's own neighborhood)
COLD_TICK = 95           # B6: the tink and the ticks


def coldopen(m, b: Bar) -> None:
    """The cold open (four bars before the intro, while the live show's first stage comes up): a tube warming up
    out of black, drawn by the show's own UI. The first sound arrives with the first light: a tink as the dot flares
    (0.0 s); a mains hum swelling and brightening as the line stretches and flickers (0.5-2.0 s); a soft bloom when
    the tube opens (2.0 s) and the intro's own drone arriving under the hum, withheld (an open fifth, E under B: no
    third, no tune); in bars 3-4 a tick with each blink of the cursor (the ancestors of the boot ticks and the
    hats), and the fourth one missing: the hum powers down on beat 4 of bar 4, so the boot text arrives on a small
    vacuum. Nothing here gives the tune away.
    Planted to pay off later: the hum is on B, the dominant, and B is the pedal the intro's last bar climbs over
    into the first arrival; the tink and the ticks ring on B too."""
    t0 = b.t
    if b.k == 0:
        m.play("tink", t0, 0.5, pitch=COLD_TICK + b.tr, send=0.6, role="fx")
        m.play("hum", t0 + 0.5, 1.0, pitch=COLD_PITCH + b.tr, dur=round(4 * b.bar - 0.5 - 0.5 * b.beat, 4), role="fx",
               rise=1.5, seed="coldopen")
    if b.k == 1:
        m.play("bloom", t0, 0.6, pitch=31 + b.tr, send=0.4, role="fx")
        m.play("drone", t0, 0.16, pitch=28 + b.tr, dur=round(3 * b.bar - 0.5 * b.beat, 4), send=0.3, role="sub",
               open_=0.0)
    if b.k >= 2:
        for i in range(4):
            if b.k == 3 and i == 3:                     # the expected fourth tick does not come: the vacuum
                continue
            m.play("tick", at(b, 4 * i), 0.09 if i % 2 else 0.12, pan=0.5, send=0.35, role="drums",
                   f=round(float(hz(COLD_TICK + b.tr)), 1))


# ------------------------------------------------------------------------------------------------ the intro
def intro(m, b: Bar) -> None:
    """The cold open, no deck yet: it withholds. `wall` (bars 1-4): boot ticks drifting onto the grid, a drone, and
    the riff heard as if through a wall (Golden Era's bass behind a low pass that opens a little each bar); a kick
    heartbeat joins in bar 3, a long riser starts in bar 4. `beam` (bar 5): the beam of light through the crystal:
    one high note, narrow, that splits into a prism of glass arpeggios fanning across the stereo field over a
    shimmering chord, no low end at all. `stop` (bar 6): Golden Era's build tops out, thinned, and STOPS on beat 4
    (the riff's own hole), so Golden Era's first downbeat lands out of silence."""
    k = b.k
    if b.part == "wall":
        hb = Bar(b.t, b.g, b.c, b.k, b.n, b.sec, "wall", u=k / 4, u1=(k + 1) / 4)
        golden_era(m, hb)
        b.events += hb.events
        q = (k + 0.5) / 4
        count = 6 + 4 * k
        for i in range(count):
            h = ((i * 7919 + b.g * 104729) % 1000) / 1000
            grid = (i * 16 // count) * b.s16
            tt = h * b.bar * (1 - q) + grid * q
            m.play("tick", b.t + tt, 0.2, pan=h, send=0.2, role="fx", f=round(1800 + 3000 * h, -1))
        m.play("drone", b.t, 0.25 + 0.05 * k, pitch=28, dur=b.bar, send=0.4, role="sub", open_=k)
        if k >= 2:
            m.play("kick", b.t, 0.25 + 0.1 * k, role="drums", duck=True, punch=0.9, long=0.4, low=44, hi=500)
        if k == 3:
            m.play("riser_long", b.t, 0.2, dur=b.bar, bus="top", role="build", seed="intro")
    elif b.part == "beam":
        m.play("glass", b.t, 0.3, pitch=88, dur=1.0, pan=0.5, send=0.5, role="fx")      # the beam enters
        m.play("pad", b.t + b.beat, 0.24, dur=b.bar * 1.5, send=0.7, role="chord", notes=(52, 59, 64, 66, 71, 76),
               cutoff=6500, a=0.6, r=1.5, spread=0.02)
        m.play("shimmer", b.t, 0.9, dur=b.bar * 1.5, send=0.8, role="chord", notes=(88, 91, 95))
        for p in range(4, 16):                    # the prism fans the light out across the field
            tones = [52, 55, 59, 64, 67, 71, 76, 79, 83]
            mm = tones[min((p - 4) * len(tones) // 12 + (p % 3), len(tones) - 1)] + 12
            spread = (p - 4) / 11
            m.play("glass", at(b, p), 0.12, pitch=mm, dur=0.9, pan=0.5 + (0.45 * spread) * (1 if p % 2 else -1),
                   echo=0.2, send=0.6, role="chord")
        for i in range(16):
            m.play("hat", at(b, i), 0.06 + 0.004 * i, pan=0.3 + 0.4 * (i % 2), role="drums", long=0.02, metal=0.6)
        for p, ln, mm in tune.bar_notes(0)[0]:
            m.play("glass", at(b, p), 0.15, pitch=mm + 24, dur=1.5, pan=0.5, send=0.7, role="riff")
    elif tune.HOOK:
        intro_lift(m, b)
    else:
        bb = Bar(b.t, b.g, b.c, b.k, b.n, b.sec, "stop", u=0.6, u1=1.0, stop=b.stop)
        golden_era(m, bb)
        b.events += bb.events


def intro_lift(m, b: Bar) -> None:
    """The intro's last bar with a hook (the owner, 02:05, on 10.0 s: "Maybe it needs a synth bass pedal tone here and
    a little bit more musical justification for a build up. And anything other than this painfully simple
    melody"). A reason to rise, in harmony and in rhythm: a synth bass PEDAL on B (the dominant of E minor) pulsing
    under chords that climb C -> D -> B7 (its D sharp the leading tone into E) while their rhythm speeds up (one
    hit, eighths, sixteenths); the hook only HINTED: its response's last fragment (the twist and the bend up into
    the high note) far back in the room, so the arrival on bar 7 is the hook's first full statement; the roll and
    the riser carry on, and the bar stops on beat 4 (the hole the downbeat lands out of)."""
    bb = Bar(b.t, b.g, 3, b.k, b.n, b.sec, "stop", u=0.6, u1=1.0, stop=b.stop, s16=b.s16, tr=b.tr)
    stop_events(bb)
    b.events += bb.events
    end = until(bb)
    tr = b.tr
    ped = 35 + tr                                         # B1: the pedal
    m.play("sub", b.t, 0.32, pitch=ped, dur=end * b.s16, role="sub")
    m.play("reese", b.t, 0.3, pitch=ped + 12, dur=round(end * b.s16, 4), bus="pump", role="bass", cutoff=700,
           seed=b.g)
    pulses = [0, 2, 4, 6, 8, 9, 10, 11]                   # eighths, then sixteenths
    for i, p in enumerate(pulses):
        if p < end:
            m.play("fat_bass", at(b, p), 0.5 + 0.05 * i, pitch=ped + 12, dur=round(b.s16 * 0.8, 4), bus="pump",
                   role="bass", wow=round(0.3 + 0.09 * i, 2), bite=0.5)
    steps = [(0, 4, (48, 52, 55, 62)), (4, 2, (50, 54, 57, 62)), (6, 2, (50, 54, 57, 64)),
             (8, 1, (47, 51, 54, 57)), (9, 1, (47, 51, 54, 57)), (10, 1, (51, 54, 57, 59)), (11, 1, (51, 54, 57, 59))]
    for i, (p, ln, ch) in enumerate(steps):              # C (add 9) - D - D(sus) - B7: the climb
        m.play("stab", at(b, p), 0.32 + 0.03 * i, dur=round(ln * b.s16 * 0.9, 4), send=0.2, bus="pump", role="chord",
               notes=tuple(x + 12 + tr for x in ch), cutoff=round(1400 + 700 * i, -1))
    m.play("kick", b.t, 0.5, role="drums", duck=True, punch=1.0, long=0.4, low=44)
    for i in range(int(end)):
        m.play("hat", at(b, i), 0.08 + 0.015 * i, pan=0.62 if i % 2 else 0.45, role="drums", long=0.018)
    roll(m, bb, 0.45)
    riser_bar(m, bb, 0.4)
    # the hint: the response's last bar (its twist and bend), far back, under a low pass that opens a little
    for p, ln, mm in tune.HOOKS[tune.HOOK]["bars"][3]:
        if p >= end:
            continue
        bend = tune.hook_flourish(3, p) or tune.hook_bend(3, p) or -1.0
        m.play("bend_lead", at(b, p), 0.22, pitch=mm + tr, dur=round(min(ln * b.s16, (end - p) * b.s16) * 0.95, 4),
               send=0.6, echo=0.35, pan=0.55, role="hook", bend=bend)


# ------------------------------------------------------------------------------------------------ the roulette
def roulette_climb(m, b: Bar) -> None:
    """The roulette's climb, laid over whichever mix the bar is in: a riser that climbs across all six bars and a
    roll that gathers in the last two."""
    m.play("riser", b.t, 0.25 + 0.25 * b.climb, dur=b.bar, bus="top", role="build",
           u0=round(b.climb * 0.8, 3), u1=round(min(b.climb * 0.8 + 0.2, 1.0), 3), seed=f"roulette:{b.g}")
    if is_build(b):
        roll(m, b, 0.55)


# ------------------------------------------------------------------------------------------------ the table
MIXES = {
    "coldopen": coldopen,
    "intro": intro,
    "golden-era": golden_era,
    "hellfire": hellfire,
    "hackerman": hackerman,
    "hyperborea": hyperborea,
    "vaporwave": vaporwave,
    "zalgo": zalgo,
    "business": business,
}
HELLFIRE = {"metal": hellfire, "wall": hellfire_wall}     # score.py --hellfire (metal: the owner's choice)
TRANSPOSE = {"vaporwave": VAPOR_TAPE}         # the tape's compensation (score_voices.TAPE)
FULL = ["golden-era", "hellfire", "hackerman", "hyperborea", "vaporwave", "zalgo"]
TREATMENTS = ["business"]
SELF_ACCENT = {"hyperborea", "intro", "coldopen"}


def play_bar(mix: str, m, b: Bar) -> None:
    """Write one bar of one mix (the roulette's climb rides on top of it)."""
    if b.part == "end":
        end_hit(m, b)
        return
    MIXES[mix](m, b)
    if b.climb >= 0:
        roulette_climb(m, b)
