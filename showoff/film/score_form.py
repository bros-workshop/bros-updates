"""The score's FORM, as data: what every bar of every section does (part of the COMPOSITION layer, with score_tune.py).

A section's form is a list of parts, one per bar (fitted to the section's length from shots.json, keeping its ending):

    wall    the riff heard through a wall (the cold open)           beam    the beam of light through the crystal
    hint    the riff far away                                       bare    one voice and a kick
    build   rising: drums gather, a roll, a riser, filters open     stop    the top of a build, then silence from `stop`
    drop    an arrival: full weight, more low end, more width       groove  the body without its top layers
    full    everything                                              half    half time, space
    break   nearly nothing left                                     filter  a low-pass dip: no kick, no bass
    double  double time (the arcade)                                ring    the final hit (ring 0) and its ring-out
    thread  the Seven Lions pre-drop: a build's top whose last beats keep only the air (above 6 kHz), not silence
    ldrop/lions   the Seven Lions drop (melodic dubstep, half time): its arrival bar and the bars after

Builds carry their progress `u`..`u1`. The last two bars before every arrival are THINNED (`thin` = progress of a
high pass that takes the low end away, the image narrowing to mono, a few dB down), so the arrival lands with more
low end, width and density than anything before it, not merely after a silence. `ARRIVAL_PARTS` marks where an
arrival is; score.py lists them (form.json) and score_check.py measures the step up at each.
"""
P = lambda part, **kw: dict(part=part, **kw)  # noqa: E731

FORMS = {
    # the cold open: the tube warming up (score_mixes.coldopen); no arrival, nothing of the tune
    "coldopen": ["tube", "tube", "tube", "tube"],
    # the cold open withholds: the riff through a wall for four bars, the beam at bar 5, a hard stop on beat 4 of 6
    "intro": ["wall", "wall", "wall", "wall", "beam", P("stop", stop=3.0)],
    # the first arrival; a low-pass dip at bars 5-6 (no kick, no bass) and a second arrival; a build into the fire
    # (third pass) each arrival is the Seven Lions drop for two bars (half time, the hook on gated chords, the wobble
    # answering), then the house groove takes over: a beat switch inside the section
    "golden-era": ["ldrop", "lions", "full", "full", "filter", "filter", "ldrop", "lions", "full", "full", "build",
                   P("thread", stop=2.0)],
    # the dips: a half-time breakdown, then everything but one ringing chord and the choir leaves (break, already
    # thinning), a one-bar build, and the second arrival
    "hellfire": ["drop", "full", "full", "full", "half", P("break", thin=(0.0, 0.5)), P("build", thin=(0.5, 1.0)),
                 "drop", "full", "full"],
    "hackerman": ["groove", "groove", "full", "full", "build", "build"],
    "arcade": ["drop", "double", "double", "double", "double"],
    # the long valley: no drums, then a half-time pulse; a six-bar build through the four hard cuts; on beat 4 the
    # bright thread (the lock screen collapses to a white line on black), so Vaporwave lands on bar 54's downbeat
    "hyperborea": ["break", "break", "break", "break", "half", "half", "half", "half",
                   "build", "build", "build", "build", "build", P("thread", stop=3.0)],
    # distracted: a different idea every bar (score_mixes.VAPOR_IDEAS); complete in itself (the desk-pet wink is out:
    # the clip it winked at was retired)
    "vaporwave": ["drop", "groove", "chop", "half", "groove", "double", "groove", "groove", "groove", "groove"],
    "zalgo": ["drop", "full", "full", "full", "full", "full"],
    "business": ["full", "full"],
    # the climb: one bar per mix; the last two thin out into the outro's drop
    "roulette": ["full", "full", "full", "full", "build", "build"],
    # home: the drop (two bars of the Seven Lions drop), a build, a stop on beat 3, the hit on E major, the ring-out
    "outro": ["ldrop", "lions", "build", P("stop", stop=2.0), "ring", "ring"],
}
# Where a section enters the four-bar tune (call: bars 0-1, response: bars 2-3). Most sections start on the call;
# these enter on the RESPONSE, answering the call the section before them left hanging (the owner, 02:05: "the hold
# music *must* land on the response", "Hyperborea also has to land on the response"). score_check verifies it.
# The arcade (four bars, a game a bar) answers Hackerman's call and states a whole call of its own, which
# Hyperborea's valley then answers.
# Bruddy's pass (an inserted section after Hellfire) answers Hellfire's call too: its drop (beat 20) lands on bar 4
# of the tune, the hook's leap and bend up into the top A, and Hackerman after it starts a fresh call.
OFFSET = {"pass": 2, "arcade": 2, "hyperborea": 2, "business": 2}
RESPONSE_ENTRY = tuple(OFFSET)

BUILD_PARTS = ("build", "stop", "thread")
RAMP_PARTS = ("build", "stop", "thread", "filter")   # parts that carry a progress u..u1 across their run
ARRIVAL_PARTS = ("drop", "ldrop")  # plus the final hit (ring 0)
DROP_PARTS = ("ldrop", "lions")    # the Seven Lions drop: its bars count their place in the run (`run`)
FILL_PARTS = ("full", "groove", "double", "half")
THIN_BARS = 2                      # how many bars before an arrival are thinned


def fit(seq: list, n: int) -> list:
    """Stretch or cut a form to n bars, keeping its ending (the last two bars) and its opening."""
    seq = [dict(s) if isinstance(s, dict) else P(s) for s in seq]
    if len(seq) == n:
        return seq
    if len(seq) > n:
        return seq[:max(n - 2, 0)] + seq[len(seq) - min(2, n):] if n >= 2 else seq[-n:]
    mid = seq[len(seq) // 2]
    return seq[:len(seq) // 2] + [dict(mid) for _ in range(n - len(seq))] + seq[len(seq) // 2:]


def ramp(parts: list[dict]) -> list[dict]:
    """Give every run of build/stop bars its progress u..u1 (0 -> 1 across the run), and thin the run's last bars:
    `thin` = (u0, u1) across each of the last THIN_BARS bars, reaching 1 at the stop beat or the bar line."""
    runs, cur = [], []
    for i, p in enumerate(parts):
        if p["part"] in RAMP_PARTS:
            if cur and (i != cur[-1] + 1 or (parts[cur[-1]]["part"] == "filter") != (p["part"] == "filter")):
                runs.append(cur)
                cur = []
            cur.append(i)
    if cur:
        runs.append(cur)
    for run in runs:
        for j, i in enumerate(run):
            parts[i].setdefault("u", j / len(run))
            parts[i].setdefault("u1", (j + 1) / len(run))
        if parts[run[0]]["part"] == "filter":
            continue
        tail = run[-THIN_BARS:]
        for j, i in enumerate(tail):
            parts[i].setdefault("thin", (j / len(tail), (j + 1) / len(tail)))
    return parts


def form(sec_id: str, mix: str, n: int) -> list[dict]:
    """The part of every bar of a section."""
    key = sec_id if sec_id in FORMS else mix
    out = ramp(fit(FORMS.get(key, ["full"] * n), n))
    off = OFFSET.get(key, 0)
    for k, p in enumerate(out):
        p.setdefault("c", (k + off) % 4)
        if p["part"] in FILL_PARTS and p["c"] == 3 and k < n - 1:
            p.setdefault("fill", True)
    runs(out)
    rings = [k for k, p in enumerate(out) if p["part"] == "ring"]
    for k in rings:
        p = out[k]
        p["ring"] = k - rings[0]
    return out


def runs(parts: list[dict]) -> list[dict]:
    """Number the bars of every run of drop bars (`run` 0, 1, ...), so the drop's break can change every two bars."""
    k = -1
    for p in parts:
        if p["part"] in DROP_PARTS:
            k += 1
            p.setdefault("run", k)
        else:
            k = -1
    return parts


def is_arrival(p: dict) -> bool:
    return p["part"] in ARRIVAL_PARTS or (p["part"] == "ring" and p.get("ring") == 0)
