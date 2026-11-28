"""bro why / bro sup / bro oops / bro rig — answer the question a user actually has, from state, read-only."""
import json
import os
from pathlib import Path

from . import catalog, env, state, term, ui
from .spelling import neutral as neutral_tag
from .term import swidth

LEVEL_DOES = {
    "full-send": "everything at the deck's full quality",
    "chill": "lighter glass (≤ 2 blur passes), no motion blur, smaller glow, shorter animations, calmer cursor and plasma",
    "locked-in": "effects and animations off, windows opaque, border and cursor still — the GPU is the game's",
}
LEVEL_WHY_DEFAULT = {"full-send": "on AC power", "chill": "on battery", "locked-in": "a game is running"}


def _w(p):
    return min(p.width, 96)


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def _deck_offs(d: dict) -> list[tuple[str, str]]:
    """What the riding deck itself switches off: [(thing, deck key)]."""
    out = []
    w, dr, pl, kf = d.get("window") or {}, d.get("drip") or {}, d.get("plasma") or {}, d.get("kickflip") or {}
    if dr.get("close") == "none":
        out.append(("the close effect (fire)", "drip.close = none"))
    if dr.get("open") == "none":
        out.append(("drop-ins", "drip.open = none"))
    if kf.get("enabled") is False:
        out.append(("the cube (Kickflip)", "kickflip.enabled = false"))
    if pl.get("enabled") is False:
        out.append(("the plasma", "plasma.enabled = false"))
    if w.get("wobble") is False:
        out.append(("wobble", "window.wobble = false"))
    if w.get("blur") is False:
        out.append(("glass blur", "window.blur = false"))
    if w.get("glow") is False:
        out.append(("the inner glow", "window.glow = false"))
    if w.get("motion_blur") is False:
        out.append(("motion blur", "window.motion_blur = false"))
    if w.get("border_period") in (0, 0.0):
        out.append(("border rotation", "window.border_period = 0"))
    return out


def facts() -> dict:
    inst = state.installed()
    allh = state.holds()
    return {"deck": state.deck(), "send": state.send(), "bail": state.bail(), "loader": state.loader(),
            "installed": inst, "install": state.install_info(),
            "holds": {c: r for c, r in allh.items() if c in inst},  # a hold only matters for what's installed
            "holds_idle": sorted(c for c in allh if c not in inst)}


# ------------------------------------------------------------------------------------------- why
def why(p) -> list[str]:
    F = facts()
    W = _w(p)
    d, s, b, L = F["deck"], F["send"], F["bail"], F["loader"]
    inst, holds = F["installed"], F["holds"]
    out = [""]
    if not inst and not d.get("exists"):
        out += ["  " + p.markup("HyprBro isn't installed on this machine (yet), so nothing here is HyprBro's doing."),
                "", "  " + p.accent("bro install --dry-run") + p.dim("  the plan, changes nothing"),
                "  " + p.accent("bro what") + p.dim("              what HyprBro is"), ""]
        return out
    # the one-sentence answer
    lvl = s.get("level") or "full-send"
    if b.get("bailed"):
        head = "You're **bailed**: every HyprBro effect is off on purpose, and stays off until you unbail."
    elif L.get("benched"):
        head = "The plugins are **benched** this session (the last one didn't end cleanly); everything else is on."
    elif lvl == "locked-in":
        head = f"You're riding **{d.get('name') or '?'}** at **locked-in**: effects are off so the game gets the GPU."
    elif lvl == "chill":
        head = f"You're riding **{d.get('name') or '?'}** at **chill**: the same look, trimmed to save power."
    else:
        head = f"You're riding **{d.get('name') or '?'}** at **full-send**: everything the deck has, at full quality."
    for l in p.wrap(head, W - 4):
        out.append("  " + l)
    out.append("")

    # ---- the look
    out.append(ui.header(p, "the look", "deck", W))
    rows = []
    if d.get("name"):
        rows.append(("deck", f"**{d['name']}**" + (f" — {d['title']}" if d.get("title") else "") +
                     (f": _{d['blurb']}_" if d.get("blurb") else "")))
        if len(d.get("chain") or []) > 1:
            rows.append(("built from", " → ".join(d["chain"])))
        ov = state.override_list(d["name"])
        if ov:
            rows.append(("your tweaks", ", ".join(f"`{k}` = {json.dumps(v)}" + (" (all decks)" if sc == "all" else "")
                                                   for sc, k, v in ov[:8]) + (" …" if len(ov) > 8 else "")))
        if neutral_tag(d.get("tags")):
            rows.append(("color-true", "this deck keeps colors true: grays, opaque, no glow, night light off"))
    else:
        rows.append(("deck", "none riding yet — `bro deck ride golden-era`"))
    out += ui.twocol(p, rows, W, indent=3, maxleft=13, left_style=p.dim)
    out.append("")

    # ---- power
    out.append(ui.header(p, "power", "power", W))
    rows = [("level", f"**{lvl}** — {LEVEL_DOES.get(lvl, '')}")]
    reasons = s.get("reasons") or ([LEVEL_WHY_DEFAULT.get(lvl)] if not s.get("known") else [])
    if reasons:
        rows.append(("because", "; ".join(r for r in reasons if r)))
    mode = s.get("mode") or "auto"
    if mode == "pinned" or s.get("pin"):
        rows.append(("mode", "**pinned** by hand — `bro send auto` lets it follow the charger and games again"))
    else:
        rows.append(("mode", "auto: follows the charger and games" + ("" if s.get("daemon") else
                                                                      " — _but bro-sendd isn't running, so nothing switches by itself_")))
    if s.get("since"):
        rows.append(("since", state.when(s["since"])))
    kept = {c: l for c, l in (s.get("components") or {}).items() if l != lvl}
    if kept:
        rows.append(("kept apart", ", ".join(f"{c} at {l}" for c, l in sorted(kept.items())) + " (your send.toml)"))
    if s.get("hook_failures"):
        rows.append(("hiccup", "these didn't apply the level last time: " + ", ".join(s["hook_failures"])))
    out += ui.twocol(p, rows, W, indent=3, maxleft=13, left_style=p.dim)
    out.append("")

    # ---- what's off and why
    offs = []
    if b.get("bailed"):
        offs.append((p.bad(p.i("bail")), "everything (plugins, plasma, glow, blur, wobble, shaders)",
                     f"bailed {state.ago(b.get('time'))}".strip() + (f": {b['reason']}" if b.get("reason") else "") +
                     " — `bro unbail`"))
    if L.get("benched") and not b.get("bailed"):
        g = L.get("guard") or {}
        offs.append((p.warn(p.i("warn")), "plugin effects (fire, cube, border pacer)",
                     "benched: " + (g.get("reason") or "the last session didn't end cleanly") + " — log out and in to retry"))
    for pl in L.get("skipped") or []:
        if b.get("bailed"):
            break
        offs.append((p.warn(p.i("warn")), f"{pl.get('comp', '?')} plugin", pl.get("why") or "not loaded"))
    for f in L.get("broken") or []:
        offs.append((p.bad(p.i("bad")), f"fragment {f.get('file')}", (f.get("error") or "failed to load")[:120]))
    for c, r in holds.items():
        offs.append((p.dim(p.i("off")), c, "on hold" + (f" ({r})" if r else "") + f" — `bro hooks release {c}`"))
    if not b.get("bailed"):
        for thing, key in _deck_offs(d):
            offs.append((p.dim(p.i("off")), thing, f"the deck says `{key}`"))
        if lvl == "locked-in":
            offs.append((p.dim(p.i("off")), "effects, animations, glass", "locked-in (a game) — back by itself when it ends"))
        elif lvl == "chill":
            offs.append((p.dim(p.i("off")), "motion blur, heavy glass", "chill (power) — `bro send full-send` to override"))
    out.append(ui.header(p, "what's off, and why", "off", W))
    if offs:
        tw = min(34, max(swidth(t) for _i, t, _w in offs) + 2)
        for icon, thing, because in offs:
            wl = p.wrap(because, max(20, W - 7 - tw))
            out.append("   " + icon + " " + p.bold(thing) + " " * max(1, tw - swidth(thing)) + wl[0])
            for x in wl[1:]:
                out.append(" " * (5 + tw) + x)
    else:
        out.append("   " + p.good(p.i("ok")) + " " + p.markup("nothing — every installed piece is doing its thing."))
    if L.get("known") and not b.get("bailed"):
        nf = len(L.get("fragments") or [])
        npl = len([x for x in L.get("plugins") or [] if x.get("loaded")])
        out.append("   " + p.dim(f"{nf} config fragments and {npl} plugins loaded at the last config load"
                                 + (f" ({state.ago(L.get('time'))})" if state.ago(L.get("time")) else "") + "."))
    if F["install"].get("halfway"):
        out.append("   " + p.warn(p.i("warn")) + " " + p.markup("an install stopped halfway — `bro install` finishes it"))
    out.append("")
    out.append("   " + p.dim("more: ") + p.accent("bro send why") + p.dim(" (live power inputs) · ") + p.accent("bro doctor") +
               p.dim(" (full check) · ") + p.accent("bro oops") + p.dim(" (undo)"))
    out.append("")
    return out


# ------------------------------------------------------------------------------------------- sup
def sup(p, line=False) -> list[str]:
    F = facts()
    d, s, b, L, holds, inst = F["deck"], F["send"], F["bail"], F["loader"], F["holds"], F["installed"]
    lvl = s.get("level")
    problems = []
    if b.get("bailed"):
        problems.append("bailed")
    if L.get("benched"):
        problems.append("plugins benched")
    if L.get("broken"):
        problems.append(f"{len(L['broken'])} fragment(s) failed")
    if L.get("skipped") and not b.get("bailed"):
        problems.append(f"{len(L['skipped'])} plugin(s) not loaded")
    if s.get("known") and not s.get("daemon") and (s.get("mode") or "auto") == "auto":
        problems.append("bro-sendd not running")
    if F["install"].get("halfway"):
        problems.append("install stopped halfway")
    if line:
        parts = []
        if d.get("name"):
            parts.append(p.i("deck") + " " + p.gradient(d["name"]))
        if lvl:
            parts.append(p.i(lvl) + " " + lvl)
        parts.append(p.bad(p.i("bail") + " BAILED") if b.get("bailed") else
                     (p.warn(p.i("warn") + " " + problems[0]) if problems else p.good(p.i("ok") + " all good")))
        if not inst and not d.get("name"):
            return [p.dim("HyprBro not installed — bro install")]
        return [f" {p.dim(p.i('dot'))} ".join(parts)]
    W = min(_w(p), 72)
    rows = []
    if not inst and not d.get("name"):
        rows.append(p.markup("HyprBro isn't installed here yet — `bro install --dry-run` to see the plan."))
    else:
        if d.get("name"):
            rows.append(p.accent(p.i("deck")) + " " + p.gradient(d["name"], bold=True) +
                        (p.dim("  " + term.truncate(d.get("blurb") or "", W - 8 - swidth(d["name"]))) if d.get("blurb") else ""))
        if lvl:
            why_ = "; ".join(s.get("reasons") or []) or LEVEL_WHY_DEFAULT.get(lvl, "")
            mode = "pinned" if (s.get("mode") == "pinned" or s.get("pin")) else "auto"
            since = state.ago(s.get("since"))
            rows.append(p.accent(p.i(lvl)) + " " + p.bold(lvl) + p.dim(f"  {why_} · {mode}" + (f" · {since}" if since else "")))
        if b.get("bailed"):
            rows.append(p.bad(p.i("bail") + " BAILED") + p.dim(f"  {state.ago(b.get('time'))} · ") + p.accent("bro unbail"))
        else:
            nf = len(L.get("fragments") or []) if L.get("known") else 0
            npl = len([x for x in L.get("plugins") or [] if x.get("loaded")]) if L.get("known") else 0
            rows.append(p.good(p.i("ok")) + " " + p.bold("not bailed") +
                        p.dim(f"  {nf} fragments · {npl} plugins loaded" if L.get("known") else "  (no config load recorded yet)"))
        rows.append(p.accent(p.i("component")) + " " + p.bold(f"{len(inst)} installed") +
                    (p.dim(f"  · {len(holds)} on hold") if holds else ""))
        if problems:
            rows.append(p.warn(p.i("warn") + " look at: " + ", ".join(problems)) + p.dim("  → ") + p.accent("bro why"))
        else:
            rows.append(p.good(p.i("ok") + " all good, bro"))
    return [""] + ui.card(p, p.i("search") + " sup", "", rows, W) + [""]


# ------------------------------------------------------------------------------------------- oops
def _backups(limit=8) -> list[Path]:
    found = []
    roots = [env.hypr_dir(), env.config_dir(), env.config_home() / "kitty", env.config_home() / "gtk-3.0",
             env.config_home() / "gtk-4.0", env.config_home() / "noctalia"]
    for r in roots:
        if not r.is_dir():
            continue
        try:
            for x in sorted(r.rglob("*.bak-hyprbro-*"))[:limit]:
                if len(x.relative_to(r).parts) <= 3:
                    found.append(x)
        except OSError:
            continue
    for x in sorted(env.config_home().glob("hypr.bak-*")):
        found.append(x)
    return found[:limit]


def _newer(limit=6) -> list[Path]:
    out = []
    for r in (env.hypr_dir(), env.config_dir(), env.config_home() / "kitty"):
        if r.is_dir():
            try:
                out += [x for x in r.rglob("*.hyprbro-new") if len(x.relative_to(r).parts) <= 3]
            except OSError:
                pass
    return out[:limit]


def oops(p) -> list[str]:
    W = _w(p)
    F = facts()
    d, s, b, holds = F["deck"], F["send"], F["bail"], F["holds"]
    items = []  # (title, [(cmd, what)])
    if b.get("bailed"):
        items.append(("you bailed" + (f" {state.ago(b.get('time'))}" if state.ago(b.get("time")) else ""),
                      [("bro unbail", "every effect back (or SUPER + CTRL + ALT + SHIFT + B)")]))
    hist = state.deck_history()
    cur = d.get("name")
    prev = None
    for h in reversed(hist):
        if h["deck"] != cur:
            prev = h
            break
    if prev:
        items.append((f"you switched decks: {prev['deck']} → {cur}" + (f" ({state.ago(prev['time'])})" if state.ago(prev["time"]) else ""),
                      [(f"bro deck ride {prev['deck']}", "back to the one before")]))
    elif cur and cur != "golden-era":
        items.append((f"you're riding {cur}", [("bro deck ride golden-era", "back to the default look")]))
    ov = state.override_list(cur)
    if ov:
        rows = [(f"bro deck unset {k}" + (" --all" if sc == "all" else (f" --deck {sc}" if sc != cur else "")),
                 f"drop your tweak ({json.dumps(v)})") for sc, k, v in ov[:6]]
        items.append(("you tweaked the deck", rows))
    if s.get("mode") == "pinned" or s.get("pin"):
        items.append((f"you pinned the power level ({s.get('level') or s.get('pin')})", [("bro send auto", "let it follow the charger and games again")]))
    if holds:
        items.append(("components on hold", [(f"bro hooks release {c}", f"drive {c} again" + (f" (held: {r})" if r else "")) for c, r in holds.items()]))
    if state.lift_restore_pending():
        items.append(("a benchmark was interrupted", [("bro lift restore", "put back the settings it changed")]))
    newer = _newer()
    if newer:
        items.append(("HyprBro kept your edits", [(env.tilde(x), "its newer version, next to your file — compare and merge") for x in newer]))
    baks = _backups()
    if baks:
        items.append(("backups of files HyprBro replaced", [(env.tilde(x), "the original (bro uninstall restores these)") for x in baks]))
    out = ["", "  " + p.markup("**Oops?** Here's the way back" + (" from what changed:" if items else " — nothing to undo right now.")), ""]
    for title, rows in items:
        out.append("  " + p.accent2(p.i("arrow")) + " " + p.bold(_cap(title)))
        out += ui.twocol(p, rows, W, indent=5, maxleft=40)
        out.append("")
    out.append(ui.header(p, "when the screen itself is the problem", "bail", W))
    out += ui.twocol(p, [
        ("SUPER + CTRL + ALT + B", "Bail: every effect off, right now (stays off until you unbail)"),
        ("CTRL + ALT + F3", "a text console: log in, run `~/.local/bin/bro bail`, then CTRL + ALT + F1"),
        ("bro uninstall --dry-run", "the nuclear option, previewed (your edits stay)"),
    ], W, indent=3, maxleft=26)
    out.append("")
    return out


# ------------------------------------------------------------------------------------------- rig
def rig(p) -> tuple[list[str], int]:
    R = state.rig()
    W = _w(p)
    if not R:
        return ["", "  " + p.markup("No rig yet — `bro spot` looks at this machine (read-only) and writes it."), ""], 1
    caps = R.get("caps") or {}
    tier = R.get("tier", "?")
    m = R.get("machine") or {}
    cpu = R.get("cpu") or {}
    mem = (R.get("memory") or {}).get("total_mib") or 0
    gpus = R.get("gpus") or []
    mons = R.get("monitors") or []
    out = [""]
    tier_say = {"potato": "a **potato**: HyprBro picks the cheapest variants and leaves the plasma off by default",
                "solid": "**solid**: the default look, every effect on at sensible settings",
                "beast": "a **beast**: everything on, more particles, higher frame rates"}.get(tier, f"tier **{tier}**")
    what = f"{m.get('vendor') or ''} {m.get('product') or ''}".strip()
    head = f"Your rig ({what or 'this machine'}, a {m.get('chassis') or 'computer'}) is {tier_say}."
    for l in p.wrap(head, W - 4):
        out.append("  " + l)
    if R.get("tier_why"):
        out.append("  " + p.dim(f"why: {R['tier_why']}" + (" · overridden by you" if R.get("overridden") else "")))
    out.append("")
    rows = []
    for g in gpus:
        if g.get("displaylink"):
            continue
        kind = g.get("kind") or "gpu"
        say = f"{(g.get('vendor') or '?').upper() if (g.get('vendor') or '') in ('amd', 'nvidia') else (g.get('vendor') or '?').capitalize()} {kind} ({g.get('driver') or 'no driver'})"
        if kind == "integrated" and len([x for x in gpus if not x.get("displaylink")]) == 1:
            say += " — fine for the full look; Pacer keeps the rotating border nearly free"
        if g.get("vendor") == "nvidia":
            say += " — NVIDIA: HyprBro sets the environment Hyprland needs"
        rows.append(("graphics", say))
    if caps.get("hybrid_gpu"):
        rows.append(("", "two GPUs (hybrid): the desktop runs on the integrated one, games on the discrete one"))
    rows.append(("cpu · ram", f"{cpu.get('threads', '?')} threads · {mem // 1024} GiB"))
    for mo in mons:
        say = f"{mo.get('connector')}" + (f" {mo.get('description')}" if mo.get("description") else "") + \
              f": {mo.get('preferred_mode', '?')} @ {round(mo.get('max_refresh_hz') or 0)} Hz" + \
              (f", scale {mo.get('scale')}" if mo.get("scale") else "")
        if mo.get("displaylink"):
            say += " — **DisplayLink**: no vblank, so Hyprland would redraw it hundreds of times a second; Pacer caps it"
        rows.append(("monitor", say))
    if caps.get("displaylink") and not any(mo.get("displaylink") for mo in mons):
        rows.append(("dock", "DisplayLink driver installed: Pacer's frame cap is ready for when you dock"))
    pw = R.get("power") or {}
    rows.append(("power", ("battery — Send switches to **chill** when you unplug" if caps.get("battery") else
                           "no battery (desktop): always **full-send** unless a game runs")))
    if caps.get("gestures"):
        rows.append(("touchpad", "yes — 3 fingers: up closes (burns), down fullscreens, sideways spins the cube"))
    rows.append(("power meter", "RAPL readable — `bro lift` can measure watts per effect" if caps.get("rapl") else
                 "RAPL not readable — `bro lift setup-rapl` explains the opt-in"))
    if caps.get("vm"):
        rows.append(("vm", "a virtual machine: plugins are optional, effects run in software and stay modest"))
    bt = R.get("boot") or {}
    se = R.get("session") or {}
    rows.append(("boot · login", f"{bt.get('loader', '?')} + {bt.get('initramfs', '?')}" +
                 (" + plymouth" if bt.get("plymouth") else "") + f" · {se.get('display_manager', '?')}"))
    rows.append(("software", f"{(R.get('os') or {}).get('name', '?')} · Hyprland {se.get('hyprland', '?')} · Noctalia {se.get('noctalia', '?')}"))
    for c in ((R.get("gpu") or {}).get("caveats") or []):
        rows.append(("heads up", c))
    out.append(ui.header(p, "the rig", "rig", W))
    out += ui.twocol(p, rows, W, indent=3, maxleft=13, left_style=p.dim)
    out.append("")
    out.append("   " + p.dim("spotted ") + p.dim(state.ago(R.get("generated")) or R.get("generated", "")) +
               p.dim(" · look again: ") + p.accent("bro spot") + p.dim(" · overrule it: ") + p.accent("bro where rig-overrides"))
    out.append("")
    return out, 0


# ------------------------------------------------------------------------------------------- CLIs
def _help(path):
    from .what import _help as h
    return h(catalog.load(), path, term.Paint())


def cli_why(argv) -> int:
    if any(a in ("-h", "--help") for a in argv):
        return _help("why")
    if "--json" in argv:
        print(json.dumps(facts(), indent=2, default=str))
        return 0
    term.out(why(term.Paint()))
    return 0


def cli_sup(argv) -> int:
    if any(a in ("-h", "--help") for a in argv):
        return _help("sup")
    if "--json" in argv:
        print(json.dumps(facts(), indent=2, default=str))
        return 0
    term.out(sup(term.Paint(), line="--line" in argv))
    return 0


def cli_oops(argv) -> int:
    if any(a in ("-h", "--help") for a in argv):
        return _help("oops")
    term.out(oops(term.Paint()))
    return 0


def cli_rig(argv) -> int:
    if any(a in ("-h", "--help") for a in argv):
        return _help("rig")
    if "--json" in argv:
        print(json.dumps(state.rig(), indent=2))
        return 0
    lines, rc = rig(term.Paint())
    term.out(lines)
    return rc
