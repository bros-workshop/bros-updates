"""The live score's edit list. All coordinates in the files are local, one-based.
Only the conductor needs to know how much time has passed on this particular ride.
"""
from score_form import P, ramp, runs

WHEEL = ["hackerman", "hellfire", "hyperborea", "vaporwave", "gamergirl", "golden-era"]
WHEELS = {"roulette": WHEEL, "roulette-zalgo": WHEEL[:4] + ["zalgo"] + WHEEL[4:]}
# Am, F, C, G. Zalgo steals an extra tonic before the shared F–G climb into Am.
# Tie the chord to the Deck so opting in never moves the final bend.
WHEEL_CHORD = {"hackerman": 0, "hellfire": 1, "hyperborea": 2, "vaporwave": 3,
               "zalgo": 0, "gamergirl": 1, "golden-era": 3}
FORMS = {
    "coldopen": ["tube"] * 4,
    "studio": ["wall", "wall", "start", "meter", "dials", "crystal", "mouse", "mouse",
               "heads", "heads", "flick", "spin", "undo", "ash", "beam", P("stop", stop=3)],
    "gamergirl": ["ldrop", "lions", "full", "full", "groove", "build"],
    "hellfire": ["drop", "full", "full", "half", "chord", "build"],
    "hackerman": ["drop", "groove", "double", "double", "groove", "build"],
    "hyperborea": ["break", "break", "break", "half", "build", P("thread", stop=3)],
    "vaporwave": ["chop", "half", "throw", "double"],
    "nightmarket": ["half"] * 4,
    "zalgo": ["drop", "full", "full", "full"],
    "business": ["full", "full"],
    **{name: ["full"] * (len(decks) - 2) + ["build", "build"] for name, decks in WHEELS.items()},
    "outro": ["ldrop", "lions", "build", P("stop", stop=2), P("ring", ring=0), P("ring", ring=1)],
}
# Each optional four-bar bridge answers, then leaves a call for the next one.
OFFSET = {"hyperborea": 2, "vaporwave": 2, "nightmarket": 2, "zalgo": 2, "business": 2}
HOLDS = ["studio", "gamergirl", "hellfire", "hackerman", "hyperborea", "vaporwave", "nightmarket", "zalgo"]
TAILS = {"gamergirl": 1, "hellfire": 1, "hackerman": 1}
HITS = {
    "coldopen": {"1.1": "tink", "2.1": "bloom", "4.4": "missing tick"},
    "studio": {"1.1": "Prism", "2.1": "stardust", "2.3": "Bruddy", "3.1": "Studio",
               "4.3": "push in", "5.3": "twin dials", "6.3": "crystal pills", "7.3": "Sakura",
               "8.1": "Hellfire", "8.3": "Dry Ice", "9.1": "flame", "9.3": "fog",
               "10.1": "headset", "10.3": "mullet", "11.3": "momentum", "12.1": "spin",
               "12.3": "pop", "13.1": "undo flick", "13.2": "undo mullet", "13.3": "undo pills",
               "13.4": "undo dials", "14.1": "burn", "15.1": "beam", "16.1": "B pedal",
               "16.2": "burn", "16.4": "stop"},
    "gamergirl": {"1.1": "drop", "3.1": "stardust and beat switch", "6.1": "burn"},
    "hellfire": {"1.1": "drop", "2.1": "portal", "4.1": "half time", "5.1": "one chord", "6.1": "burn"},
    "hackerman": {"1.1": "arrival", "2.1": "portal and typing", "2.4": "enter", "3.1": "Survivors",
                  "5.1": "scatter", "6.1": "burn"},
    "hyperborea": {"1.1": "fog", "2.1": "liquid", "4.1": "shatter", "5.1": "swipe",
                   "6.1": "swipe", "6.3": "wipe", "6.4": "thread"},
    "vaporwave": {"1.1": "cube lands", "2.1": "spiral", "3.3": "throw and tape stop", "4.1": "burn"},
    "nightmarket": {"1.1": "lock and rain", "1.3": "clock tick", "3.1": "cross street",
                    "4.1": "knob", "4.3": "slide complete", "4.4": "reveal"},
    "zalgo": {"1.1": "arrival", "2.1": "tear", "3.1": "broken title", "4.1": "glitch out"},
    "business": {"1.1": "cut in", "1.2": "terminal"},
    **{name: {f"{i}.1": deck for i, deck in enumerate(decks, 1)} for name, decks in WHEELS.items()},
    "outro": {"1.1": "drop", "2.1": "Prism", "3.1": "typing", "4.3": "stop", "5.1": "E major", "6.1": "ring"},
}
VOICE = [
    ("studio", 16, 4, "big", 0.7), ("gamergirl", 6, 4.5, "dry", 0.5),
    ("hackerman", 6, 4.5, "dry", 0.55), ("hyperborea", 6, 4, "big", 0.75),
    ("roulette", 6, 4, "big", 0.7), ("roulette-zalgo", 7, 4, "big", 0.7),
]


def parts(name):
    seq = runs(ramp([P(s) if isinstance(s, str) else s.copy() for s in FORMS[name]]))
    for i, q in enumerate(seq):
        q["c"] = WHEEL_CHORD[WHEELS[name][i]] if name in WHEELS else (i + OFFSET.get(name, 0)) % 4
        if name in WHEELS:
            q["climb"] = i / (len(seq) - 1)
    return seq


def paths():
    routes = {}
    for glitch in (False, True):
        for skip in (False, True):
            name = ("zalgo_skip" if skip else "zalgo") if glitch else ("skip" if skip else "default")
            start = ["coldopen", "studio", "gamergirl", "hellfire", "hackerman", "hyperborea", "vaporwave"]
            end = ["zalgo", "business"] if glitch else ["business"]
            if not skip:
                end.append("roulette-zalgo" if glitch else "roulette")
            end.append("outro")
            routes[name] = start + ["nightmarket"] + end
            routes[name + "_without_nightmarket"] = start + end
    return routes


def cues():
    routes = paths()
    segments = {}
    for name in list(FORMS) + ["H-" + n for n in HOLDS]:
        hold = name.startswith("H-")
        bars = 1 if hold else len(FORMS[name])
        item = dict(bars=bars, body_samples=96000 * bars, tail_samples=48000 * TAILS.get(name, 0),
                    audio=name + ".opus", spectrum=name + ".json", next=[], hits=HITS.get(name, {}))
        if name in WHEELS:
            item["decks"] = WHEELS[name]
        segments[name] = item
    for path in routes.values():
        for a, b in zip(path, path[1:]):
            if b not in segments[a]["next"]:
                segments[a]["next"].append(b)
    elastic = {"E0": dict(before="coldopen", hold=None),
               "E1": dict(before="studio", bar=3, hold="H-studio"),
               "E8": dict(after="business", hold=None, skip_to="outro")}
    for name in HOLDS:
        hold = "H-" + name
        segments[hold]["next"] = [hold] + segments[name]["next"]
        if name == "studio":
            segments[hold]["next"].append("studio")
        segments[name]["next"].append(hold)
    for i, name in enumerate(HOLDS[:5], 2):
        elastic[f"E{i}"] = dict(after=name, before=segments[name]["next"][0], hold="H-" + name)
    elastic["E6n"] = dict(after="vaporwave", before="nightmarket", hold="H-vaporwave",
                          skip_to="business", skip_to_zalgo="zalgo")
    elastic["E7z"] = dict(after="nightmarket", before="zalgo", hold="H-nightmarket",
                          without_nightmarket=dict(after="vaporwave", before="zalgo", hold="H-vaporwave"))
    # If Zalgo is present it still owns the final hold before the phone cut.
    after_zalgo = dict(after="zalgo", before="business", hold="H-zalgo")
    elastic["E7"] = dict(after="nightmarket", before="business", hold="H-nightmarket",
                         with_zalgo=after_zalgo,
                         without_nightmarket=dict(**after_zalgo, without_zalgo=dict(after="vaporwave",
                                                                                   hold="H-vaporwave")))
    return dict(bpm=120, sample_rate=48000, samples_per_bar=96000, max_hold_bars=4, key="A minor", a4=432,
                coordinates="one-based bar.beat within segment; resume studio at bar 3 after E1",
                segments=segments, elastic=elastic, paths=routes,
                voice=[dict(segment=s, bar=b, beat=t, take=k, gain=g) for s, b, t, k, g in VOICE])
