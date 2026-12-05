"""The reel: which acts play, for how long, and every cue in them, as one JSON plan the stage UI plays.

Pure: no compositor, no files except the deck fragments `write_assets` puts in the show's run dir. Tests build
plans for every motion/length/level/tier combination and check them (durations, stage-only glitch, less motion = no cube,
no Drip, no flashing saver).

Cue vocabulary (the UI executes them; see ui/shell.qml):
  {"t": s, "do": "deck", "deck": name}          re-skin the stage (fragment eval + palette + wallpaper crossfade)
  {"t": s, "do": "open", "win": id, "fx": open, "close": close}   map a sample window (Drip plays `fx`)
  {"t": s, "do": "close", "win": id}           unmap it (Drip plays the window's close effect)
  {"t": s, "do": "fire", "fire": name}         Drip's burn colors
  {"t": s, "do": "workspace", "ws": n}         switch stage workspace (Kickflip spins the cube)
  {"t": s, "do": "move", "win": id, "ws": n}   put a sample window on another workspace (quietly)
  {"t": s, "do": "spawn", "id": id, "argv": [...]}   start a shipped runtime in the stage (saver, lock preview)
  {"t": s, "do": "kill", "id": id}             end it
  {"t": s, "do": "gallery", "items": [{"src", "label"}], "every": s}   stills on a glass card (less motion)
  {"t": s, "do": "gallery-off"}
  {"t": s, "do": "end"}                        the show is over (the UI plays the outro's collapse first)
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import env

# The regular rotation starts with the deck you ride and excludes opt-in decks.
DECK_ORDER = ["golden-era", "gamergirl", "hellfire", "hyperborea", "vaporwave", "hackerman", "business"]
SAFE_OPEN = ("stardust", "liquid", "portal")
SAFE_CLOSE = ("burn", "scatter")
FIRES = ("inferno", "hellfire", "spirit", "palette")
WINDOWS = ("term", "tunes", "pics")

LENGTHS = ("full", "short")
ACT_IDS = ("open", "decks", "drip", "cube", "zone", "lock", "zalgo", "outro")


def _lb():
    import sys
    p = str(env.ROOT / "longboard" / "lib")
    if p not in sys.path:
        sys.path.insert(0, p)
    from longboard import deck, hypr, optin        # noqa: E402  (LongBoard owns decks; read-only use)
    return deck, hypr, optin


def deck_names(first: str | None = None, want: int = 4, *, showcase: bool = False) -> list[str]:
    """Pick the regular rotation and optionally append the stage-only Zalgo showcase."""
    deck, _hypr, optin = _lb()
    have = {e["name"] for e in deck.all_decks()}
    first = deck.canonical(first) if first else None
    names = []
    for n in ([first] if first else []) + DECK_ORDER + sorted(have):
        if n and n != "zalgo" and n in have and n not in names:
            try:
                if optin.deck_classes(deck.resolve(n, use_overrides=False)):
                    continue
            except Exception:
                continue
            names.append(n)
    names = names[:want]
    if showcase and "zalgo" in have and "glitch" in optin.deck_classes(deck.resolve("zalgo", use_overrides=False)):
        names.append("zalgo")
    return names


def riding_deck() -> str | None:
    p = os.environ.get("HYPRBRO_DECK") or str(env.state_dir() / "deck.json")
    try:
        n = json.loads(Path(p).read_text()).get("name")
    except (OSError, ValueError, AttributeError):
        return None
    return n if isinstance(n, str) else None


def deck_card(name: str) -> dict:
    """What the UI needs from a deck: title, blurb, palette, wallpapers, drip + kickflip bits."""
    deck, _hypr, _optin = _lb()
    d = deck.resolve(name, use_overrides=False)
    name = d["name"]
    pal = d.get("palette") or {}
    wp = d.get("wallpaper") or ""
    sets = d.get("wallpapers") or {}
    walls = [w for w in (sets.get("continuation") or sets.get("variants") or []) if isinstance(w, str)]
    walls = [w for w in walls if Path(w).is_file()] or ([wp] if wp else [])
    dr = d.get("drip") or {}
    kf = d.get("kickflip") or {}
    fire = dr.get("fire") if dr.get("fire") in FIRES else "inferno"
    return {
        "name": name, "title": d.get("title") or name, "blurb": d.get("blurb") or "",
        "palette": {k: pal.get(k) for k in ("bg", "surface", "fg", "muted", "accent", "accent2", "good", "warn", "bad")
                    if isinstance(pal.get(k), str)} | {"rainbow": [c for c in pal.get("rainbow") or [] if isinstance(c, str)]},
        "wallpaper": wp if wp and Path(wp).is_file() else "",
        "walls": walls[:4],
        "fire": fire,
        "backdrop": kf.get("backdrop") if isinstance(kf.get("backdrop"), str) else "starfield",
        "saver": ((d.get("zone") or {}).get("saver") or "starfield"),
        "motif": d.get("motif") or "",
    }


def _clip(s: str, n: int = 150) -> str:
    s = " ".join(s.split())
    if len(s) <= n:
        return s
    cut = s[:n].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"


def build(*, motion: str = "full", length: str = "full", level: str = "full-send", tier: str = "solid",
          decks: list[dict], has: dict[str, bool] | None = None, assets: Path | None = None,
          runtimes: dict[str, str] | None = None, only: list[str] | None = None,
          size: tuple[int, int] = (1920, 1080)) -> dict:
    """The plan. `decks`: deck_card() dicts (first = the one the show opens on). `has`: which plugins loaded in the
    stage ({"drip": bool, "kickflip": bool}). `runtimes`: paths of shipped binaries ({"zone": …, "bouncer": …});
    an act whose runtime is missing is left out. `only`: play just these act ids (plus open/outro)."""
    if motion not in ("full", "less"):
        raise ValueError("motion is full or less")
    if length not in LENGTHS:
        raise ValueError("length is full or short")
    regular = [d for d in decks if d["name"] != "zalgo"]
    if not regular:
        raise ValueError("no regular decks to show")
    has = has or {}
    runtimes = runtimes or {}
    assets = assets or (env.ROOT / "welcome" / "assets")
    less = motion == "less"
    short = length == "short"
    chill = level == "chill" or tier == "potato"
    cues: list[dict] = []
    acts: list[dict] = []
    t = 0.0

    def act(aid: str, dur: float, **card) -> float:
        nonlocal t
        start = t
        acts.append({"id": aid, "start": round(start, 2), "dur": round(dur, 2), **card})
        t += dur
        return start

    def cue(at: float, do: str, **kw) -> None:
        cues.append({"t": round(at, 2), "do": do, **kw})

    def wanted(aid: str) -> bool:
        return not only or aid in only

    geom = f"{int(size[0])}x{int(size[1])}"     # shipped runtimes open at the stage's size (no rescale)
    first = regular[0]
    # ------------------------------------------------------------------ the open: CRT line warms up into the wordmark
    s = act("open", 3.5 if short else 5.0, kicker="BrOS", title="the show off",
            line="An automated tour of the desktop.",
            say="any key ends the show")
    cue(s, "deck", deck=first["name"])

    def ride_caption(card):
        name = card["title"].lower() if card["name"] in ("gamergirl", "golden-era") else card["name"]
        return f"bro ride {name}"

    # ------------------------------------------------------------------ decks: windows arrive, the deck changes under them
    ride = regular[: (3 if short else 4) if wanted("decks") else 1]
    drip_ok = has.get("drip", False) and not less
    open_fx = list(SAFE_OPEN)
    if wanted("decks"):
        hold = (6.5 if less else 4.2) if not short else (5.0 if less else 3.4)
        s = act("decks", 3.2 + hold * len(ride), kicker="LongBoard", title=first["title"],
                line=_clip(first["blurb"]), say=ride_caption(first))
        for i, w in enumerate(WINDOWS):
            cue(s + 0.4 + i * (1.0 if not less else 0.6), "open", win=w, fx=open_fx[i % 3] if drip_ok else "none",
                close="burn")
        for i, d in enumerate(ride[1:], start=1):
            at = s + 3.2 + hold * i - (0.0 if less else 0.3)
            cue(at, "deck", deck=d["name"])
            cue(at, "caption", kicker="LongBoard", title=d["title"], line=_clip(d["blurb"]),
                say=ride_caption(d))
    else:
        # no deck act: the windows arrive behind the wordmark, so later acts have something to show
        s = acts[0]["start"]
        for i, w in enumerate(WINDOWS):
            cue(s + 1.4 + i * 0.4, "open", win=w, fx="stardust" if drip_ok else "none", close="burn")

    # ------------------------------------------------------------------ drip: burn out, drop in (or the stills)
    if wanted("drip"):
        if drip_ok:
            seq = [("term", "burn", "portal"), ("tunes", "scatter", "stardust"), ("pics", "burn", "liquid")]
            if short:
                seq = seq[:2]
            step = 4.6 if not chill else 5.0
            s = act("drip", 0.8 + step * len(seq), kicker="Drip", title="Drop in. Burn out.",
                    line="Windows arrive in stardust, liquid glass or a portal, and leave in fire or a scatter of stars.",
                    say="bro close windows with scatter")
            # the deck's own fire, then Spirit's blue; the reel never leaves a fire that clashes with the deck
            fires = [ride[-1]["fire"], "spirit", ride[-1]["fire"]]
            for i, (w, close, reopen) in enumerate(seq):
                at = s + 0.8 + i * step
                if close == "burn":
                    cue(at - 0.2, "fire", fire=fires[i % len(fires)])
                cue(at, "close", win=w, close=close)
                cue(at + (2.3 if close == "burn" else 1.6), "open", win=w, fx=reopen, close="burn")
        else:
            items = [{"src": str(assets / f"fx-{n}.jpg"), "label": n} for n in ("stardust", "liquid", "portal", "burn", "scatter")
                     if (assets / f"fx-{n}.jpg").is_file()]
            if items:
                every = 2.6
                n = len(items[:3] if short else items)
                s = act("drip", 1.0 + every * n, kicker="Drip", title="Drop in. Burn out.",
                        line=("Less motion is on, so windows just appear. With full motion they arrive in stardust, "
                              "liquid glass or a portal, and leave in fire." if less else
                              "Drip isn't loaded here, so these are its own renders."),
                        say="bro close windows with scatter")
                cue(s + 0.4, "gallery", items=items[:n], every=every)
                cue(s + 1.0 + every * n - 0.4, "gallery-off")

    # ------------------------------------------------------------------ kickflip: the cube (never with less motion)
    if wanted("cube") and has.get("kickflip", False) and not less:
        spins = [2, 3, 4, 1] if not short else [2, 1]
        step = 2.6
        s = act("cube", 1.2 + step * len(spins), kicker="Kickflip", title="Four desktops, one cube.",
                line="Three fingers sideways turn it with your hand; SUPER + CTRL + arrows spin it.",
                say="bro spin the cube")
        # a window on faces 2 and 3, so the cube turns between real desktops; they come home after the last spin
        cue(s + 0.2, "move", win="pics", ws=2)
        cue(s + 0.3, "move", win="tunes", ws=3)
        for i, ws in enumerate(spins):
            cue(s + 1.0 + i * step, "workspace", ws=ws)
        cue(s + 1.0 + (len(spins) - 1) * step + 1.0, "move", win="pics", ws=1)
        cue(s + 1.0 + (len(spins) - 1) * step + 1.15, "move", win="tunes", ws=1)

    # ------------------------------------------------------------------ zone: a saver fills the stage
    if wanted("zone") and not short:
        if not less and runtimes.get("zone"):
            saver = first["saver"] if first["saver"] in ("starfield", "plasma", "burnout") else "starfield"
            if chill:
                saver = "starfield"
            dur = 10.0
            s = act("zone", dur, kicker="Zone", title="Zoned out.",
                    line="Walk away and the screen drifts off on its own, then locks. Any input brings you back.",
                    say=f"bro preview the {saver} saver")
            cue(s + 0.2, "spawn", id="saver", argv=[runtimes["zone"], "preview", saver, "--duration", str(int(dur - 2)),
                                                       "--size", geom], cls="hyprbro-zone-preview")
            cue(s + 4.2, "caption-off")
            cue(s + dur - 0.4, "kill", id="saver")
        else:
            items = [{"src": str(assets / f"saver-{n}.jpg"), "label": n} for n in ("starfield", "plasma", "burnout")
                     if (assets / f"saver-{n}.jpg").is_file()]
            if items:
                every = 3.0
                s = act("zone", 1.0 + every * len(items), kicker="Zone", title="Zoned out.",
                        line="Walk away and a screensaver takes over, then the lock. Any input brings you back.",
                        say="bro what screensavers are there")
                cue(s + 0.4, "gallery", items=items, every=every)
                cue(s + 1.0 + every * len(items) - 0.4, "gallery-off")

    # ------------------------------------------------------------------ bouncer: the lock screen, in a window that never locks
    if wanted("lock") and not short:
        if not less and runtimes.get("bouncer"):
            dur = 9.0
            s = act("lock", dur, kicker="Bouncer", title="Slide to unlock.",
                    line="The lock screen warms up like an old tube. This one is a preview: nothing is locked.",
                    say="bro lock tour")
            cue(s + 0.2, "spawn", id="lock", argv=[runtimes["bouncer"], "preview", "--size", geom],
                cls="hyprbro-bouncer-preview", deckfile=True)
            cue(s + 3.8, "caption-off")
            cue(s + dur - 0.4, "kill", id="lock")
        else:
            items = [{"src": str(assets / f"lock-{n}.jpg"), "label": n.replace("vibe-", "")}
                     for n in ("vibe-neon", "vibe-golden-era", "vibe-terminal", "monolith")
                     if (assets / f"lock-{n}.jpg").is_file()]
            if items:
                every = 2.6
                s = act("lock", 1.0 + every * len(items), kicker="Bouncer", title="Slide to unlock.",
                        line="The lock screen: big clock, now playing, and a slider that shimmers.",
                        say="bro lock tour")
                cue(s + 0.4, "gallery", items=items, every=every)
                cue(s + 1.0 + every * len(items) - 0.4, "gallery-off")

    # ------------------------------------------------------------------ Zalgo: opt-in effects, previewed only on the stage
    zalgo = next((d for d in decks if d["name"] == "zalgo"), None)
    if wanted("zalgo") and zalgo:
        if less:
            act("zalgo", 3.0, kicker="LongBoard", title="Zalgo",
                line="Less motion is on. Skipping the Zalgo glitch showcase.")
        else:
            lock = runtimes.get("bouncer")
            dur = 11.0 if lock else 4.2
            s = act("zalgo", dur, kicker="LongBoard", title=zalgo["title"],
                    line="Glitch on purpose. Windows tear, the lock slider scrambles, and cyan cuts through magenta. Glitch stays opt-in.",
                    say="bro ride the zalgo deck")
            cue(s, "deck", deck="zalgo")
            if drip_ok:
                cue(s + 1.15, "close", win="term", close="glitch-out")
                cue(s + 2.5, "open", win="term", fx="glitch", close="none")
            if lock:
                cue(s + 3.9, "spawn", id="zalgo-lock", argv=[lock, "preview", "--size", geom],
                    cls="hyprbro-bouncer-preview", deckfile=True)
                cue(s + 4.4, "caption-off")
                cue(s + dur - 0.35, "kill", id="zalgo-lock")
            cue(s + dur, "deck", deck=ride[-1]["name"])

    # ------------------------------------------------------------------ outro
    s = act("outro", 4.0 if short else 5.0, kicker="BrOS", title="That's BrOS.",
            line="Everything here is yours to change.",
            say="bro show me around  ·  bro show off")
    if drip_ok:
        cue(s + 0.1, "fire", fire=ride[-1]["fire"])
    for i, w in enumerate(WINDOWS):
        cue(s + 0.3 + i * 0.35, "close", win=w, close="burn" if drip_ok else "none")
    cue(t, "end")
    cues.sort(key=lambda c: c["t"])
    return {
        "version": 1,
        "motion": motion, "length": length, "level": level, "tier": tier, "chill": chill,
        "total": round(t, 2),
        "size": [int(size[0]), int(size[1])],
        "decks": {d["name"]: d for d in regular + ([zalgo] if zalgo and wanted("zalgo") and not less else [])},
        "acts": acts,
        "cues": cues,
        "windows": list(WINDOWS),
    }


def per_app_rules() -> str:
    """Drip's per-app rules for the stage: a sample window's title names its effects (bro-showoff-<win>-<open>-<close>)."""
    rules = []
    for o in SAFE_OPEN + ("none",):
        for c in SAFE_CLOSE + ("none",):
            rules.append(f"title:^bro-showoff-[a-z]+-{o}-{c}$ => open={o} close={c}")
    rules += ["title:^bro-showoff-term-.*-glitch-out$ => close=glitch-out",
              "title:^bro-showoff-term-glitch-none$ => open=glitch close=none"]
    return " ; ".join(rules)


def write_assets(plan: dict, run_dir: Path) -> None:
    """One LongBoard fragment per deck in the plan (the stage evals it on the "deck" cue) + plan.json."""
    deck, hypr, _optin = _lb()
    run_dir.mkdir(parents=True, exist_ok=True)
    for name, card in plan["decks"].items():
        d = deck.resolve(name, use_overrides=False)
        if name == "zalgo" and plan["motion"] == "full":
            d.setdefault("bouncer", {})["slide_effect"] = "zalgo"
        frag = run_dir / f"deck-{name}.lua"
        frag.write_text(hypr.fragment(d))
        (run_dir / f"deck-{name}.json").write_text(json.dumps(d))
        card["fragment"] = str(frag)
        card["deckfile"] = str(run_dir / f"deck-{name}.json")
    (run_dir / "plan.json").write_text(json.dumps(plan, indent=1))
