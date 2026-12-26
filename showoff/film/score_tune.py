"""The composition of the second score: one riff, its answer, four chords. Everything else is arrangement.

Key: E minor. E is the open low string of a guitar (E2, 82 Hz), so the riff is literally playable on one string, a
metal chug lands on the instrument's natural note, and the riff's sub octave (E1, 41 Hz) is the lowest note a club
system and a laptop-across-the-room both still give you as felt pitch.

The four-bar tune (a cycle; `Bar.c` is the place in it):
    c=0  RIFF bar 1      over E5   (low, syncopated: the engine)
    c=1  RIFF bar 2      over E5   (falls back down and leaves a hole at beat 4)
    c=2  ANSWER bar 1    over C5   (goes up where the riff went down: the flat six)
    c=3  ANSWER bar 2    over D5   (up through the flat seven, quotes the riff's blue lick, hands back home)
Power chords and octaves follow the riff; the harmony never does more than E - C - D. The one lift is saved for the
end: in the outro's last pass the D goes on to an E MAJOR chord on the final hit (`LIFT`).

Notes are (sixteenth, length in sixteenths, midi). E2 = 40. The blue note is Bb (pitch class 10).

THE HOOK (third pass, `--hook 1..5`). The owner heard the riff and answer and found the flips excellent but the tune
not catchy enough. So a sung top line now goes over the low engine: a HOOK, two bars of question and answer, played
twice per four-bar cycle, the second time with one twist and a landing (`HOOKS`). With a hook chosen, the hook is
what every mix plays where it used to play the answer (all four bars), the low line is the hook's own bass (the
Stomp riff itself under hook 1, a root-octave-fifth line on the hook's chords otherwise), and the high doublings of
the riff fall away so the hook owns the top. `hook_report()` measures each against a catchiness list. Without a
hook (`HOOK = None`) the second pass's riff and answer play as before.
"""

KEY = 40                                 # E2
BLUE_PC = 10                             # Bb: the blue note of E minor pentatonic
SCALE_PC = {4, 7, 9, 10, 11, 2}           # E G A Bb B D: minor pentatonic plus the blue note

# Candidate riffs. Both are two bars, both start on the low E and both hand back to E.
RIFFS = {
    # 1a, "stomp": two stomps on E, a pop up to the flat seven, then a chromatic climb G A Bb that LANDS late on B (the
    # fifth, tied over beat 4). Bar 2 falls from D down the scale, lands off the beat on E, drops to the low B and leaves
    # a hole on beat 4 (where the drums, a fill or the "bro" go), then walks D-D# back up into E.
    "a": [
        [(0, 3, 40), (3, 3, 40), (6, 2, 50), (8, 2, 40), (10, 1, 43), (11, 1, 45), (12, 1, 46), (13, 3, 47)],
        [(0, 2, 50), (2, 2, 47), (4, 2, 45), (6, 1, 43), (7, 3, 40), (10, 2, 35), (14, 1, 38), (15, 1, 39)],
    ],
    # 1b, "engine": a two-note octave pump (E2, E3) broken by syncopated pushes to G and D; bar 2 turns the same pump
    # into the blue lick A Bb A G and falls to the low B. Busier and more mechanical, no hole.
    "b": [
        [(0, 2, 40), (2, 1, 52), (3, 2, 40), (5, 1, 52), (6, 2, 43), (8, 2, 40), (10, 1, 52), (11, 2, 40), (13, 1, 50),
         (14, 2, 52)],
        [(0, 2, 40), (2, 1, 52), (3, 2, 40), (5, 1, 52), (6, 2, 45), (8, 1, 46), (9, 1, 45), (10, 2, 43), (12, 2, 38),
         (14, 2, 35)],
    ],
}
RIFF = "a"                               # the chosen riff (score.py --riff overrides)

# The answer, an octave and a half up (E4..E5), over C then D. It climbs E-G-A-C, then A-D-E, and its tail (D Bb A G)
# is the riff's blue lick turned around, so the answer hands the room back to the riff.
ANSWER = [
    [(0, 3, 64), (3, 3, 67), (6, 2, 69), (8, 3, 72), (11, 3, 69), (14, 2, 67)],
    [(0, 3, 69), (3, 3, 74), (6, 2, 76), (8, 3, 76), (11, 1, 74), (12, 1, 70), (13, 1, 69), (14, 2, 67)],
]

ROOTS = [40, 40, 36, 38]                 # E2 E2 C2 D2: the bass root of each bar of the cycle
CHORDS = [                               # triads (low voicing, around the riff's octave + 1) for stabs and pads
    [52, 55, 59, 64],                    # Em
    [52, 55, 59, 64],                    # Em
    [48, 52, 55, 60],                    # C
    [50, 54, 57, 62],                    # D
]
POWER = [[40, 47, 52], [40, 47, 52], [36, 43, 48], [38, 45, 50]]   # guitar power chords (root, fifth, octave)
LIFT = [52, 56, 59, 64]                  # E major: the final hit's chord, the one lift
CHORD_PC = [{4, 7, 11, 2}, {4, 7, 11, 2}, {0, 4, 7}, {2, 6, 9}]     # chord tones for the pitch check (Em7, C, D)

# The bass under the answer bars: root, octave and fifth, in a rhythm that INTERLOCKS with the answer (it moves on
# 5, 10, 13 and 15, where the answer is holding) and shares only the downbeat, so the low engine keeps running
# without shadowing the melody. (An earlier draft reused the riff's 3-3-2 rhythm here, the answer's own rhythm, and
# the two lines in lockstep read as parallel harmony from bar 3: the owner heard "parallel thirds too early".)
BASS_SHAPE = [(0, 5, 0), (5, 2, 12), (7, 1, 0), (10, 3, 0), (13, 2, 12), (15, 1, 7)]


# ------------------------------------------------------------------------------------------------ the hooks
# Chords, by bar of the cycle. "Em Em C D" is the second pass's; "Em C G D" is i - VI - III - VII, the anthem
# progression everyone feels without naming; "Em Em G D" lets the chant repeat its first line over the relative
# major; "Em C Em D" keeps home in bar 3 for the hook that answers itself.
PROGRESSIONS = {
    "stomp": dict(roots=[40, 40, 36, 38], chords=[[52, 55, 59, 64], [52, 55, 59, 64], [48, 52, 55, 60], [50, 54, 57, 62]],
                  pcs=[{4, 7, 11, 2}, {4, 7, 11, 2}, {0, 4, 7}, {2, 6, 9}]),
    "anthem": dict(roots=[40, 36, 43, 38], chords=[[52, 55, 59, 64], [48, 52, 55, 60], [43, 47, 50, 55], [50, 54, 57, 62]],
                   pcs=[{4, 7, 11, 2}, {0, 4, 7, 11}, {7, 11, 2}, {2, 6, 9}]),
    "chant": dict(roots=[40, 40, 43, 38], chords=[[52, 55, 59, 64], [52, 55, 59, 64], [43, 47, 50, 55], [50, 54, 57, 62]],
                  pcs=[{4, 7, 11, 2}, {4, 7, 11, 2}, {7, 11, 2}, {2, 6, 9}]),
    "home": dict(roots=[40, 36, 40, 38], chords=[[52, 55, 59, 64], [48, 52, 55, 60], [52, 55, 59, 64], [50, 54, 57, 62]],
                 pcs=[{4, 7, 11, 2}, {0, 4, 7}, {4, 7, 11, 2}, {2, 6, 9}]),
}

# Each hook: four bars of melody (sixteenth, length, midi), bars 0-1 the question and its answer, bars 2-3 the same
# again with ONE twist and the landing. `bend` marks notes that bend up into pitch (bar, sixteenth): semitones.
# `words` gives the syllable each note is read on (the retired hooks were sung on them). `voice` is the hook's voice
# in the Original Mix (the sound layer decides what that is), `bass` is "riff" (the Stomp riff), "shape" or "hop".
HOOKS = {
    3: dict(name="Bend Lead", prog="anthem", bass="shape", voice="bend_lead",
            why="a trance anthem in twelve notes, two lengths: step, step and BEND up into the long note on beat 3, "
                "fall back; the third time it bends up a sixth onto the top G (the one big leap), lands on D",
            bars=[[(0, 4, 67), (4, 4, 71), (8, 6, 76)],
                  [(0, 4, 76), (4, 4, 74), (8, 6, 72)],
                  [(0, 4, 67), (4, 4, 71), (8, 6, 79)],
                  [(0, 4, 78), (4, 4, 76), (8, 6, 74)]],
            bend={(0, 8): -2, (2, 8): -3, (3, 0): -1},
            words=[["oh", "oh", "oh"], ["oh", "oh", "oh"], ["oh", "oh", "oh"], ["oh", "oh", "oh"]]),
    4: dict(name="Whistle Hop", prog="home", bass="shape", voice="whistle",
            why="a whistled skip on two rhythms (di-di DUM di DUM): the same skip three times, then it jumps to the "
                "top A and drops a full octave onto the landing, with a beat and a half of space after every line",
            bars=[[(0, 1, 76), (2, 1, 76), (4, 2, 79), (6, 2, 76), (8, 4, 71)],
                  [(0, 1, 76), (2, 1, 76), (4, 2, 79), (6, 2, 76), (8, 4, 72)],
                  [(0, 1, 76), (2, 1, 76), (4, 2, 79), (6, 2, 76), (8, 4, 71)],
                  [(0, 1, 78), (2, 1, 78), (4, 2, 81), (6, 2, 78), (8, 4, 69)]],
            words=[["di", "di", "dum", "di", "dum"]] * 4),
    # THE CHOSEN HOOK (the owner, after hearing the five: "H5 is the winner"), with two grafts he asked for: the bend
    # of h3's third note (a lead sliding up into the long note on beat 3) as a flourish here and there (`flourish`:
    # (bar, sixteenth): semitones the bend lead slides up from, layered over the stab), and h4's rhythm
    # (di . di . DUM di DUM ....) put down in the bass line (`bass` "hop", HOP_SHAPE).
    5: dict(name="Stab Pulse", prog="anthem", bass="hop", voice="stab_hook",
            why="the hook is a rhythm you clap (x..x..x...x.x...) played as chord stabs whose top note barely moves; "
                "the fourth time it holds on beat 3 and leaps a fifth up onto the top A, a lead bending up into it; "
                "underneath, the bass skips di-di DUM di DUM",
            flourish={(1, 6): -2, (3, 8): -2},
            bars=[[(0, 2, 71), (3, 2, 71), (6, 2, 76), (10, 2, 74), (12, 2, 71)],
                  [(0, 2, 72), (3, 2, 72), (6, 2, 76), (10, 2, 74), (12, 2, 72)],
                  [(0, 2, 71), (3, 2, 71), (6, 2, 76), (10, 2, 74), (12, 2, 71)],
                  [(0, 2, 74), (3, 2, 74), (6, 2, 74), (8, 6, 81)]],
            words=[["da"] * 5, ["da"] * 5, ["da"] * 5, ["da"] * 4]),
}
# Hooks 1 and 2 were sung by a synthesized voice (Piper: a gang chant and vocal chops of the OS's sentences). The
# voice was cut on the owner's word (2026-12-03), so they cannot be rendered; their notes stay here as data, in case
# a recorded voice ever sings them (they would need new voices in score_voices.py).
RETIRED_HOOKS = {
    1: dict(name="Gang Chant", prog="chant", bass="riff", voice="gang",
            why="a terrace chant on one clapped cell (3+3+2, then hold): oh, oh, oh-OHH; the third time it stays on "
                "one note and jumps a sixth to the top (HEY), and the crowd goes with it",
            bars=[[(0, 3, 71), (3, 3, 71), (6, 2, 74), (8, 6, 76)],
                  [(0, 3, 74), (3, 3, 74), (6, 2, 71), (8, 6, 67)],
                  [(0, 3, 71), (3, 3, 71), (6, 2, 71), (8, 6, 79)],
                  [(0, 3, 78), (3, 3, 78), (6, 2, 76), (8, 6, 74)]],
            words=[["oh", "oh", "oh", "oh"], ["oh", "oh", "oh", "oh"], ["oh", "oh", "oh", "hey"],
                   ["oh", "oh", "oh", "oh"]]),
    2: dict(name="Bro Chop", prog="anthem", bass="shape", voice="chop",
            why="the OS's own sentences chopped into a melodic-dubstep vocal riff: bro, ride the hell-fire / bro, "
                "ride the deck; the twist asks 'you got a-ny GAMES' and leaps up a fifth onto the last word",
            bars=[[(0, 3, 76), (3, 3, 74), (6, 2, 71), (8, 2, 74), (10, 2, 71)],
                  [(0, 3, 76), (3, 3, 74), (6, 2, 72), (8, 6, 67)],
                  [(0, 3, 76), (3, 3, 74), (6, 2, 71), (8, 2, 74), (10, 2, 71)],
                  [(0, 3, 74), (3, 3, 76), (6, 2, 71), (8, 6, 78)]],
            words=[["bro", "ride", "the", "hell", "fire"], ["bro", "ride", "the", "deck"],
                   ["bro", "ride", "the", "hell", "fire"], ["you", "got", "any", "games"]]),
}

HOOK: int | None = None                  # the chosen hook (score.py --hook); None: the second pass's riff and answer
PICK = 5                                 # the owner's choice

# h4's whistle rhythm put down in the bass (hook 5): di . di . DUM di DUM .... on the bar's root: root, root, the
# octave, root, and the fifth held, then a beat of space (sixteenth, length, offset from the root).
HOP_SHAPE = [(0, 1, 0), (2, 1, 0), (4, 2, 12), (6, 2, 0), (8, 4, 7)]


MELODY_SHIFT = 0


def use_hook(n: int | None, melody_shift: int = 0) -> None:
    """Choose a hook: its chords become the track's chords (everything reads ROOTS, CHORDS, POWER, CHORD_PC)."""
    global HOOK, ROOTS, CHORDS, POWER, CHORD_PC
    global MELODY_SHIFT
    HOOK = n
    MELODY_SHIFT = melody_shift
    pr = PROGRESSIONS[HOOKS[n]["prog"] if n else "stomp"]
    ROOTS = list(pr["roots"])
    CHORDS = [list(c) for c in pr["chords"]]
    POWER = [[r, r + 7, r + 12] for r in ROOTS]
    CHORD_PC = [set(c) for c in pr["pcs"]]


def live_hook() -> None:
    """h5b in A minor for the live sweep. Keep the stabs in the middle octave,
    put the hop where it carries on small speakers, leave LIFT on E major.
    """
    global ROOTS, CHORDS, POWER, CHORD_PC
    use_hook(5, melody_shift=-7)
    ROOTS = [45, 41, 36, 43]
    CHORDS = [[57, 60, 64, 69], [53, 57, 60, 65], [48, 52, 55, 60], [55, 59, 62, 67]]
    POWER = [[r, r + 7, r + 12] for r in ROOTS]
    CHORD_PC = [{x % 12 for x in chord} for chord in CHORDS]


def hook_bend(c: int, p: int) -> float:
    """Semitones a hook note bends up from (0: none)."""
    return HOOKS[HOOK].get("bend", {}).get((c, p), 0.0) if HOOK else 0.0


def hook_flourish(c: int, p: int) -> float:
    """Semitones a bent-lead flourish slides up from on this hook note (0: no flourish)."""
    return HOOKS[HOOK].get("flourish", {}).get((c, p), 0.0) if HOOK else 0.0


def riff(which: str | None = None) -> list:
    return RIFFS[which or RIFF]


def bar_notes(c: int, which: str | None = None, shift: int = 0) -> tuple[list, list]:
    """(riff notes, answer notes) sounding in cycle bar c: the riff in bars 0-1, the answer in bars 2-3. With a hook
    chosen: no high riff, and the hook in every bar where the answer was."""
    if HOOK:
        return [], [(p, ln, m + shift + MELODY_SHIFT) for p, ln, m in HOOKS[HOOK]["bars"][c]]
    if c in (0, 1):
        return [(p, ln, m + shift) for p, ln, m in riff(which)[c]], []
    return [], [(p, ln, m + shift) for p, ln, m in ANSWER[c - 2]]


def bass_line(c: int, which: str | None = None, shift: int = 0) -> list:
    """The low line for cycle bar c: the riff itself in bars 0-1, the riff's rhythm on C and D in bars 2-3. A hook
    whose bass is "shape" plays the interlocking root-octave-fifth line on its own chords in every bar."""
    if HOOK and HOOKS[HOOK]["bass"] in ("shape", "hop"):
        shape = HOP_SHAPE if HOOKS[HOOK]["bass"] == "hop" else BASS_SHAPE
        return [(p, ln, ROOTS[c] + o + shift) for p, ln, o in shape]
    if c in (0, 1):
        return [(p, ln, m + shift) for p, ln, m in riff(which)[c]]
    return [(p, ln, ROOTS[c] + o + shift) for p, ln, o in BASS_SHAPE]


def pitch_report(which: str | None = None) -> dict:
    """Every riff, answer and bass note against the chord under it: strong-beat notes (on a beat) must be chord
    tones or a whole step away from one; listed blue notes and passing notes on weak sixteenths are allowed."""
    bad, blue, passing = [], [], []
    for c in range(4):
        rf, an = bar_notes(c, which)
        lines = [("riff", rf), ("answer", an), ("bass", bass_line(c, which))]
        for name, notes in lines:
            for p, ln, m in notes:
                pc = m % 12
                strong = p % 4 == 0
                near = min(min((pc - t) % 12, (t - pc) % 12) for t in CHORD_PC[c])
                if pc == BLUE_PC:
                    blue.append((name, c, p, m))
                elif pc not in SCALE_PC | CHORD_PC[c]:
                    (bad if strong else passing).append((name, c, p, m))
                elif strong and near == 1:
                    bad.append((name, c, p, m))
    return {"bad": bad, "blue": blue, "passing": passing}


# ------------------------------------------------------------------------------------------------ catchiness
def hook_report(n: int) -> dict:
    """The catchiness list, measured on the page (a hook is four bars: question, answer, question, twisted answer):
    distinct rhythmic values (note lengths and onset gaps: few), range in semitones (within about an octave),
    repetition (share of notes in bars 3-4 whose pitch AND rhythm repeat bars 1-2; and share of bars that reuse bar
    1's rhythm), the strongest note (the longest, then highest) and whether it sits on a strong beat, the leaps (a
    fifth or more inside a breath: one is the memorable one), rest at each phrase end (sixteenths of silence closing bars 2
    and 4), the note count, and whether the landing is a chord tone held on a strong beat."""
    h = HOOKS[n]
    bars = h["bars"]
    pcs = PROGRESSIONS[h["prog"]]["pcs"]
    notes = [(c * 16 + p, ln, m) for c, bar in enumerate(bars) for p, ln, m in bar]
    lens = sorted({ln for _, ln, _ in notes})
    gaps = sorted({b[0] - a[0] for a, b in zip(notes, notes[1:])} | set(lens))
    pitches = [m for *_, m in notes]
    first = {(p, ln, m) for p, ln, m in bars[0]} | {(p + 16, ln, m) for p, ln, m in bars[1]}
    second = [(p - 32, ln, m) for p, ln, m in notes if p >= 32]
    rep = sum(1 for q in second if q in first) / max(len(second), 1)
    rhythm0 = [(p, ln) for p, ln, _ in bars[0]]
    rbars = sum(1 for bar in bars if [(p, ln) for p, ln, _ in bar] == rhythm0) / 4
    strong = max(notes, key=lambda q: (q[1], q[2]))
    # a leap is a fifth or more between notes sung in one breath (not across a rest of an eighth or more)
    leaps = [(b[2] - a[2], b[0]) for a, b in zip(notes, notes[1:]) if abs(b[2] - a[2]) >= 7 and b[0] - (a[0] + a[1]) < 2]
    rest = []
    for c in (1, 3):
        end = max(p + ln for p, ln, _ in bars[c])
        rest.append(16 - end)
    last = notes[-1]
    land_ok = last[0] % 8 == 0 and last[1] >= 4 and last[2] % 12 in pcs[3]
    return {"hook": n, "name": h["name"], "notes": len(notes), "rhythm_values": len(lens), "lengths": lens,
            "onset_values": len(gaps), "range": max(pitches) - min(pitches), "low": min(pitches), "high": max(pitches),
            "repeat_notes": round(rep, 2), "repeat_rhythm_bars": rbars,
            "strongest": {"bar": strong[0] // 16 + 1, "beat": strong[0] % 16 / 4 + 1, "midi": strong[2],
                          "on_strong_beat": strong[0] % 8 == 0},
            "leaps": [{"semis": s, "bar": p // 16 + 1} for s, p in leaps], "rest_at_phrase_ends": rest,
            "landing_on_strong_chord_tone": land_ok}


NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "Bb", "B"]


def name_of(m: int) -> str:
    return f"{NOTE_NAMES[m % 12]}{m // 12 - 1}"


def hook_text(n: int) -> str:
    """The hook in note names and rhythm, a bar per line: NOTE/length in sixteenths, '.' a sixteenth of rest."""
    h = HOOKS[n]
    out = []
    for c, bar in enumerate(h["bars"]):
        pos, parts = 0, []
        for (p, ln, m), w in zip(bar, h["words"][c]):
            if p > pos:
                parts.append("." * (p - pos))
            parts.append(f"{name_of(m)}/{ln}({w})")
            pos = p + ln
        if pos < 16:
            parts.append("." * (16 - pos))
        chords = PROGRESSIONS[h["prog"]]["roots"]
        out.append(f"  [{name_of(chords[c])[:-1]}] " + " ".join(parts))
    return "\n".join(out)
