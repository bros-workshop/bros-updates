"""bro send — power levels: full-send (AC: all the candy), chill (battery: trimmed), locked-in (game: off)."""
import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import time

from . import choice, config as configmod, configedit, daemon, detect, env, hyprfx, levels, state

sys.path.append(str(env.ROOT / "core/lib"))
from quick_args import Parser  # noqa: E402

ICON = {"full-send": "🚀", "chill": "🌴", "locked-in": "🎮"}
BLURB = {"full-send": "all the candy", "chill": "trimmed for battery", "locked-in": "effects off, game on"}


def say(m=""):
    print(m, flush=True)


def warn(m):
    print(f"bro send: {m}", file=sys.stderr, flush=True)


def nudge_daemon(sig=signal.SIGHUP) -> bool:
    pid = daemon.running_pid()
    if pid:
        try:
            os.kill(pid, sig)
            return True
        except OSError:
            pass
    return False


LABEL = {"blur": "blur", "blur_passes": "blur passes", "blur_size": "blur size", "blur_variant": "blur variant",
         "blur_special": "special blur", "blur_popups": "popup blur", "glow": "glow", "glow_range": "glow range",
         "shadow": "shadow", "shadow_range": "shadow range", "motion_blur": "motion blur", "wobble": "wobble",
         "opacity_active": "opacity", "opacity_inactive": "inactive opac.", "animations": "animations",
         "border_period": "border spin"}


def fmt(v) -> str:
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def look_diff(deck: dict, level: str, cfg: dict) -> list[tuple[str, str, str]]:
    """[(label, 'full-send value -> level value', why)], blur size x passes as one line."""
    diff = hyprfx.level_diff(deck, level, cfg)
    full, _ = hyprfx.values(deck, "full-send", cfg)
    lv, _ = hyprfx.values(deck, level, cfg)
    keys = {k for k, *_ in diff}
    out = []
    if keys & {"blur_passes", "blur_size"} and lv.get("blur"):
        a = f"{fmt(full['blur_size'])}×{fmt(full['blur_passes'])}"
        b = f"{fmt(lv['blur_size'])}×{fmt(lv['blur_passes'])}"
        sa, sb = hyprfx.blur_width(full["blur_size"], full["blur_passes"]), hyprfx.blur_width(lv["blur_size"], lv["blur_passes"])
        why = hyprfx.CHILL_WHY["blur_passes"] if level == "chill" else ""
        out.append(("blur size×passes", f"{a} → {b} (σ {sa:.0f} → {sb:.0f} px)", why))
    for k, a, b, why in diff:
        if k in ("blur_passes", "blur_size") and lv.get("blur"):
            continue
        out.append((LABEL.get(k, k), f"{fmt(a)} → {fmt(b)}", why))
    return out


def look_summary(deck: dict, level: str, cfg: dict) -> str:
    parts = []
    for label, change, _why in look_diff(deck, level, cfg):
        after = change.split("→", 1)[1].split("(")[0].strip()
        parts.append(f"{'blur' if label == 'blur size×passes' else label} {after}")
    return " · ".join(parts) or "the deck as is"


def cmd_status(a) -> int:
    st = state.read_json()
    lv = st.get("level") or state.read_level()
    if a.json:
        say(json.dumps(st or {"level": lv}, indent=2))
        return 0
    pid = daemon.running_pid()
    say(f"{ICON.get(lv, '')} {lv} — {BLURB.get(lv, '')}")
    mode = st.get("mode", "auto")
    label = "pinned (bro send auto to undo)" if mode == "pinned" else "auto"
    if st.get("until"):
        label = "temporary (bro send resume to end early)"
    say(f"  mode:   {label}{'' if pid else '   (bro-sendd not running: no automatic switching)'}")
    for r in st.get("reasons", [])[:3]:
        say(f"  why:    {r}")
    if st.get("since"):
        say(f"  since:  {st['since']}")
    odd = {c: l for c, l in (st.get("components") or {}).items() if l != lv}
    if odd:
        say("  keeps:  " + ", ".join(f"{c} at {l}" for c, l in sorted(odd.items())))
    slv = (st.get("components") or {}).get("send") or lv
    if slv != "full-send":
        cfg, _ = configmod.load()
        say(f"  look:   {look_summary(hyprfx.load_deck(), slv, cfg)}   (bro send why: what and why)")
    return 0


def apply_now(decision: dict, cfg: dict, by: str, inputs: dict | None = None, force: bool = False) -> int:
    st = state.apply(decision, cfg, by=by, inputs=inputs, force=force, log=warn)
    return 1 if st.get("hook_failures") else 0


def cmd_pin(a) -> int:
    cfg, problems = configmod.load()
    for p in problems:
        warn(f"config: {p}")
    state.write_pin(a.level)
    prev = state.read_json()
    plevel = prev.get("power_level") or a.level
    d = {"level": a.level, "power_level": plevel, "mode": "pinned",
         "reasons": [f"pinned with `bro send {a.level}` (undo: bro send auto)"]}
    rc = apply_now(d, cfg, "cli", force=a.force)
    nudge_daemon()
    say(f"{ICON[a.level]} {a.level} — pinned until `bro send auto`")
    return rc


def cmd_auto(a) -> int:
    state.write_pin(None)
    if nudge_daemon():
        for _ in range(30):  # the daemon re-evaluates on SIGHUP; show its answer
            time.sleep(0.1)
            st = state.read_json()
            if st.get("mode") == "auto":
                break
        return cmd_status(argparse.Namespace(json=False))
    r = daemon.once()
    rc = apply_now(r["decision"], r["cfg"], "cli", inputs=r["inputs"])
    warn("bro-sendd is not running: decided once now; nothing will switch automatically "
         "(systemctl --user enable --now hyprbro-sendd)")
    cmd_status(argparse.Namespace(json=False))
    return rc


def cmd_timer(a) -> int:
    try:
        before = choice.settled()
        if a.cmd == "resume":
            if not before.held:
                say("No power timer is running.")
                return 0
            choice.change(before, before.pin)
        else:
            if not 1 <= a.minutes <= choice.MAX_MINUTES:
                warn(f"choose from 1 to {choice.MAX_MINUTES} minutes")
                return 2
            if before.held:
                warn("end the current timer first with bro send resume")
                return 1
            choice.change(before, before.pin, held=a.level, until=int(time.time()) + a.minutes * 60)
    except choice.Changed:
        warn("check the power level and the running session with bro send status")
        return 1
    except (choice.Unconfirmed, OSError, ValueError):
        warn("could not confirm the change. Check bro send status")
        return 1
    return cmd_status(argparse.Namespace(json=False))


def cmd_predict(_args) -> int:
    decision = daemon.once(ignore_pin=True)["decision"]
    say(json.dumps({"level": decision["level"], "reasons": decision["reasons"]}))
    return 0


def cmd_why(a) -> int:
    st = state.read_json()
    r = daemon.once()
    d, inp = r["decision"], r["inputs"]
    lv = st.get("level") or state.read_level()
    say(f"{ICON.get(lv, '')} riding at {lv} ({st.get('mode', 'auto')}, set by {st.get('by', '?')} at {st.get('at', '?')})")
    say("")
    say("inputs right now:")
    ac = inp.get("on_ac")
    say(f"  power     {'AC' if ac else 'battery' if ac is False else 'unknown'}  ({inp.get('power') or '-'})")
    say(f"  profile   {inp.get('ppd') or 'n/a'}" + ("" if r["cfg"]["power"].get("follow_ppd", True) else " (ignored: power.follow_ppd = false)"))
    games = inp.get("games") or []
    if games:
        for g in games:
            say(f"  game      {g['class']}  — {g['reason']}" + (f"  “{g['title']}”" if g.get("title") else ""))
    else:
        say(f"  game      none" + ("" if inp.get("hyprland") else "  (no Hyprland found)"))
    say(f"  gamemode  {inp.get('gamemode', 0)} client(s)")
    th = r["cfg"].get("thermal") or {}
    if th.get("enabled"):
        t = inp.get("temp_c")
        say(f"  thermal   {'n/a' if t is None else f'{t:.0f} °C'} (step to {th['step']} at ≥ {th['hot_c']:.0f} °C for "
            f"{th['hold_s']:.0f} s, back at ≤ {th['cool_c']:.0f} °C)")
    else:
        say("  thermal   off (opt-in: [thermal] enabled = true in send.toml)")
    pin = state.read_pin()
    say(f"  pin       {pin or 'none'}")
    say("")
    say(f"rule says:  {d['level']}")
    for reason in d["reasons"]:
        say(f"  because   {reason}")
    if d["level"] != lv:
        say("")
        say("  (differs from what is riding: the daemon is still inside a debounce/hysteresis window, "
            "or it is not running)")
    comps = st.get("components") or {}
    odd = {c: l for c, l in comps.items() if l != lv}
    if odd:
        say("")
        say("per-component (send.toml keep lists):")
        for c, l in sorted(odd.items()):
            say(f"  {c:<10} {l}")
    say("")
    why_look(comps.get("send") or lv, r["cfg"])
    return 0


def why_look(slv: str, cfg: dict) -> None:
    deck = hyprfx.load_deck()
    name = deck.get("name") or "the deck"
    show = "chill" if slv == "full-send" else slv
    head = (f"on battery, chill would change on {name}" if slv == "full-send" else f"{show} changes on {name}")
    say(f"{head} (vs full-send{'; measured in docs/perf/send-knobs.md' if show == 'chill' else ''}):")
    diff = look_diff(deck, show, cfg)
    if not diff:
        say("  nothing: this deck is already as cheap as the level asks")
    for label, change, why in diff:
        say(f"  {label:<17} {change}")
        if why:
            say(f"  {'':<17} {why}")
    if show == "chill":
        say(f"  kept as the deck has them: {', '.join(hyprfx.CHILL_KEEPS)} (no measured saving)")
    _vals, notes = hyprfx.values(deck, show, cfg)
    for n in notes:
        say(f"  send.toml         {n}")


def cmd_apply(a) -> int:
    cfg, _ = configmod.load()
    plevel = a.power_level or a.level
    d = {"level": a.level, "power_level": plevel, "mode": a.mode, "reasons": a.reason or ["applied by hand"]}
    return apply_now(d, cfg, a.by, force=a.force)


def cmd_level_for(a) -> int:
    st = state.read_json()
    comps = st.get("components") or {}
    if a.component in comps:
        say(comps[a.component])
        return 0
    cfg, _ = configmod.load()
    lv = st.get("level") or state.read_level()
    say(levels.level_for(cfg, a.component, lv, st.get("power_level") or lv))
    return 0


def cmd_config(a) -> int:
    cfg, problems = configmod.load()
    if a.check:
        for p in problems:
            say(f"problem: {p}")
        say(f"{configmod.path() or '(no send.toml: defaults)'}: {'ok' if not problems else f'{len(problems)} problem(s)'}")
        return 1 if problems else 0
    say(json.dumps(cfg, indent=2))
    return 0


TITLE = {"full-send": "Full Send", "chill": "Chill", "locked-in": "Locked In"}


def page(cfg: dict, skip_saver: bool = False) -> dict:
    """What the Energy page shows besides its settings: the level now, why, and what each level does to each effect."""
    st = state.read_json()
    if not (daemon.running_pid() and st.get("inputs")):
        r = daemon.once()
        st = dict(r["decision"], inputs=r["inputs"])
    now, inp, percent = st["level"], st["inputs"], detect.battery()
    held = choice.current()
    game, away = bool(inp.get("games")), inp.get("on_ac") is False
    rule = "gaming" if game else "on_battery" if away else "on_ac"
    where = "In a game" if game else ("On battery" + (f", {percent}%" if percent is not None else "")) if away else "Plugged in"
    why, pinned = "", True
    if held.held and held.by is None:
        why = "Until " + time.strftime("%-I:%M %p", time.localtime(held.until)) + ". Then the levels below decide again."
    elif held.pin and not held.held:
        why = "You set this level by hand, so the levels below wait."
    else:
        pinned = False
        saver = not away and not game and inp.get("ppd") == "power-saver" and cfg["power"].get("follow_ppd", True) and cfg["auto"].get("power_saver")
        if not game and inp.get("hot") and now != cfg["auto"][rule]:
            why = "The processor is hot, so effects step down until it cools."
        elif saver:
            why, pinned = "The power profile is set to save power.", True
        elif percent is not None and not game:
            other = cfg["auto"]["on_ac" if away else "on_battery"]
            why = ("Plugged in" if away else "On battery") + (f", it goes to {TITLE[other]}." if other != now else ", it stays there.")
    if env.bailed():
        why = "Bail is on, so every effect is off until you unbail."
    fill = lambda low, high: max(0.0, min(1.0, ((percent or 0) / 100 - low) / (high - low)))
    return {"title": f"{where} · {TITLE[now]}", "detail": why, "level": now, "now": f"send.auto.{rule}", "pinned": pinned,
            "manual": bool(held.pin or held.held and held.by is None), "battery": percent is not None, "power": st.get("power_level") or now,
            "sign": "battery" if away else "plug", "lamps": [1, fill(0, .25), fill(.25, .75), fill(.75, 1)] if away else [1, 1],
            "effects": levels.effects(cfg, st.get("power_level") or now, skip_saver),
            **({"until": held.until} if held.held else {})}


def cmd_settings(_args) -> int:
    """Read the settings shown together on the Power saving page."""
    cfg, problems, user = configmod.load_with_overrides()
    if problems:
        warn(problems[0])
        return 1
    values = {"send": {"auto": cfg["auto"], "thermal": cfg["thermal"]["enabled"],
                       "keep": {"battery": cfg["chill"]["keep"], "gaming": cfg["locked-in"]["keep"]}}}
    # Save and Undo must distinguish an explicit choice equal to the default
    # from an absent key. Keep unrelated configuration out of the response.
    values["_overrides"] = {
        **{f"send.auto.{key}": key in user.get("auto", {}) for key in ("on_ac", "on_battery", "gaming")},
        "send.thermal": "enabled" in user.get("thermal", {}),
        "send.keep.battery": "keep" in user.get("chill", {}),
        "send.keep.gaming": "keep" in user.get("locked-in", {}),
    }
    for args in (("zone", "settings"), ("border", "get")):
        try:
            result = subprocess.run([env.ROOT / "bin/bro", *args], check=True, capture_output=True,
                                    text=True, timeout=2)
            values.update(json.loads(result.stdout))
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            warn(f"could not read {args[0]} settings: {error}")
            return 1
    values["page"] = page(cfg, values.get("zone.chill") == "skip")
    say(json.dumps(values))
    return 0


def cmd_wear(_args) -> int:
    from . import wear
    return wear.main()


def cmd_hypr(a) -> int:
    cfg, _ = configmod.load()
    lv = a.level or state.read_level()
    sys.stdout.write(hyprfx.fragment(hyprfx.load_deck(), lv, cfg))
    return 0


def cmd_doctor(a) -> int:
    st = state.read_json()
    lv = st.get("level") or state.read_level()
    pid = daemon.running_pid()
    _cfg, problems = configmod.load()
    if problems:
        say(f"send: {lv}, send.toml has problems ({problems[0]})")
        return 1
    if not pid and os.environ.get("HYPRBRO_DOCTOR_READ_ONLY") != "1":
        say(f"send: {lv} (bro-sendd not running: no automatic switching)")
        return 1
    if st.get("hook_failures"):
        say(f"send: {lv}, hooks failed last time: {', '.join(st['hook_failures'])}")
        return 1
    say(f"send: {lv} ({st.get('mode', 'auto')})" + (f", bro-sendd pid {pid}" if pid else ""))
    return 0


# ------------------------------------------------------------------ send.toml from the command line
def reapply_own_fragment() -> None:
    """Send's own 80-send.lua at its current level (a [<level>.hypr] edit changes no component level, so the
    daemon's re-decision wouldn't rewrite it). Same lock + batch + one reload commit as a level change."""
    h = env.ROOT / "send" / "hooks" / "send"
    if not os.access(h, os.X_OK):
        return
    sd = env.state_dir()
    sd.mkdir(parents=True, exist_ok=True)
    with open(sd / ".send.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        st = state.read_json()
        lv = (st.get("components") or {}).get("send") or state.read_level()
        outer = bool(os.environ.get("HYPRBRO_BATCH"))
        e = dict(os.environ, HYPRBRO_ROOT=str(env.ROOT), HYPRBRO_SEND=lv, HYPRBRO_STATE=str(sd),
                 HYPRBRO_CONFIG=str(env.config_dir()), HYPRBRO_BATCH="1", HYPRBRO_COMPONENT="send",
                 HYPRBRO_COMPONENT_DIR=str(env.ROOT / "send"))
        try:
            subprocess.run([str(h), lv], env=e, timeout=20, stdout=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as ex:
            warn(f"re-applying Send's own knobs failed: {ex}")
        if not outer:
            state._core("bro_reload_commit")


def take_effect(edits: list[tuple[str, object]]) -> int:
    """After a saved edit: the daemon re-reads send.toml and decides again (SIGHUP); without it, decide once now
    (auto) or re-apply the pin with the new keep lists. [<level>.hypr] edits re-apply Send's own fragment."""
    keys = [configedit.normalize(k) for k, _v in edits]
    rc = 0
    if nudge_daemon():
        msg = "bro-sendd re-read send.toml"
    else:
        cfg, _ = configmod.load()
        st = state.read_json()
        if state.read_pin():
            lv = state.read_pin()
            d = {"level": lv, "power_level": st.get("power_level") or lv, "mode": "pinned",
                 "reasons": st.get("reasons") or [f"pinned with `bro send {lv}`"]}
            rc = apply_now(d, cfg, "cli")
            msg = "applied to the pinned level (bro-sendd is not running)"
        else:
            r = daemon.once()
            rc = apply_now(r["decision"], r["cfg"], "cli", inputs=r["inputs"])
            msg = "decided once now (bro-sendd is not running: nothing switches by itself)"
    if any(".hypr." in k for k in keys):
        reapply_own_fragment()
    say(f"  {msg}")
    return rc


def show_saved(edits, before: dict) -> None:
    after, _ = configmod.load()
    for k, v in edits:
        k = configedit.normalize(k)
        try:
            old = configedit.get(before, k)
        except KeyError:
            old = None
        try:
            new = configedit.get(after, k)
        except KeyError:
            new = None
        what = "removed (default)" if v is None else json.dumps(new, ensure_ascii=False)
        say(f"send.toml: {k} = {what}" + ("" if old == new else f"   (was {json.dumps(old, ensure_ascii=False)})"))


def save(edits: list[tuple[str, object]]) -> int:
    before, _ = configmod.load()
    problems, changed = configedit.apply(edits)
    if problems:
        for pr in problems:
            warn(pr)
        warn(f"nothing saved ({configedit.path()})")
        return 2
    show_saved(edits, before)
    if not changed:
        say("  (already so: nothing to do)")
        return 0
    return take_effect(edits)


def _listy(dotted: str) -> bool:
    sec, key = configedit.split(dotted)
    top = sec.split(".")[0]
    if key == "keep" and sec in env.LEVELS:
        return True
    return isinstance((configmod.DEFAULTS.get(top) or {}).get(key), list) and sec == top


def cmd_set(a) -> int:
    raw = " ".join(a.value)
    v = configedit.parse_cli(raw)
    try:
        if _listy(a.key) and not isinstance(v, list):
            v = [x for x in raw.replace(",", " ").split() if x]
    except configedit.EditError as e:
        warn(str(e))
        return 2
    return save([(a.key, v)])


def cmd_unset(a) -> int:
    return save([(k, None) for k in a.key])


def cmd_get(a) -> int:
    cfg, _ = configmod.load()
    try:
        sec, key = configedit.split(a.key)
    except configedit.EditError as e:
        warn(str(e))
        return 2
    parts = sec.split(".")
    if len(parts) == 2 and parts[0] in env.LEVELS and parts[1] == "hypr" and key in hyprfx.KNOB_TYPES:
        vals, _ = hyprfx.values(hyprfx.load_deck(), parts[0], cfg)   # the effective value on this deck
        say(json.dumps(vals[key]))
        return 0
    try:
        say(json.dumps(configedit.get(cfg, a.key), ensure_ascii=False))
    except KeyError:
        warn(f"{a.key}: no such setting (bro send config prints them all)")
        return 2
    return 0


def known_components() -> set[str]:
    return {d.name for d in state.components()} | {"send", "hypr", "*"}


def cmd_keep(a, add: bool = True) -> int:
    cfg, _ = configmod.load()
    lv = a.level
    if add:
        unknown = [c for c in a.component if c not in known_components()]
        if unknown:
            warn(f"unknown component(s): {', '.join(unknown)} (known: {', '.join(sorted(known_components()))})")
            return 2
    keep = list(cfg[lv].get("keep") or [])
    for c in a.component:
        if add and c not in keep:
            keep.append(c)
        elif not add and c in keep:
            keep.remove(c)
    meaning = {"chill": "stay at full-send on battery", "locked-in": "keep the power level while gaming",
               "full-send": "(keep lists only matter below full-send)"}[lv]
    rc = save([(f"{lv}.keep", keep)])
    if rc == 0:
        say(f"  {lv}.keep: {', '.join(keep) or 'nothing'} — {meaning}")
    return rc


def cmd_unkeep(a) -> int:
    return cmd_keep(a, add=False)


def cmd_thermal(a) -> int:
    edits = []
    if a.state in ("on", "off"):
        edits.append(("thermal.enabled", a.state == "on"))
    for opt, key in (("hot", "thermal.hot_c"), ("cool", "thermal.cool_c"), ("hold", "thermal.hold_s"), ("step", "thermal.step")):
        v = getattr(a, opt)
        if v is not None:
            edits.append((key, v))
    if edits:
        rc = save(edits)
        if rc:
            return rc
    cfg, _ = configmod.load()
    th = cfg["thermal"]
    sensor = detect.cpu_temp_sensor(th.get("sensor", "auto"))
    t = detect.cpu_temp(sensor) if sensor else None
    say(f"thermal rule: {'on' if th['enabled'] else 'off'} — at full-send, ≥ {th['hot_c']:g} °C for {th['hold_s']:g} s "
        f"→ {th['step']}, back at ≤ {th['cool_c']:g} °C")
    say(f"  sensor: {sensor or 'none found'}" + ("" if t is None else f" ({t:.0f} °C now)"))
    return 0


def build_parser():
    p = Parser(prog="bro send", description="Send: power levels (full-send / chill / locked-in).")
    sp = p.add_subparsers(dest="cmd", metavar="COMMAND")
    s = sp.add_parser("status", help="current level (default)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)
    for lv in env.LEVELS:
        s = sp.add_parser(lv, help=f"pin {lv} ({BLURB[lv]}) until `bro send auto`")
        s.add_argument("--force", action="store_true", help="run every hook even if nothing changed")
        s.set_defaults(fn=cmd_pin, level=lv)
    s = sp.add_parser("auto", help="let bro-sendd decide again (default)")
    s.set_defaults(fn=cmd_auto)
    s = sp.add_parser("hold", help="use one level for a set number of minutes")
    s.add_argument("level", choices=env.LEVELS)
    s.add_argument("minutes", type=int)
    s.set_defaults(fn=cmd_timer)
    s = sp.add_parser("resume", help="end the timer and resume the earlier power rule")
    s.set_defaults(fn=cmd_timer)
    s = sp.add_parser("why", help="explain the decision (inputs read fresh)")
    s.set_defaults(fn=cmd_why)
    s = sp.add_parser("predict", help="predict the automatic level without the pin as JSON")
    s.set_defaults(fn=cmd_predict)
    s = sp.add_parser("apply", help=argparse.SUPPRESS)
    s.add_argument("level", choices=env.LEVELS)
    s.add_argument("--power-level", choices=env.LEVELS)
    s.add_argument("--mode", default="auto")
    s.add_argument("--by", default="cli")
    s.add_argument("--reason", action="append")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_apply)
    s = sp.add_parser("level-for", help="effective level of one component (after send.toml keep lists)")
    s.add_argument("component")
    s.set_defaults(fn=cmd_level_for)
    s = sp.add_parser("config", help="print the effective send config (--check to validate send.toml)")
    s.add_argument("--check", action="store_true")
    s.set_defaults(fn=cmd_config)
    s = sp.add_parser("settings", help="read the Power saving settings as JSON")
    s.set_defaults(fn=cmd_settings)
    s = sp.add_parser("wear", help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_wear)
    s = sp.add_parser("hypr", help="print Send's Hyprland fragment for a level")
    s.add_argument("level", nargs="?", choices=env.LEVELS)
    s.set_defaults(fn=cmd_hypr)
    s = sp.add_parser("doctor", help="one status line")
    s.set_defaults(fn=cmd_doctor)
    s = sp.add_parser("set", help="change one send.toml setting, e.g. set auto.on_battery full-send, "
                                  "set thermal.hot_c 85, set chill.hypr.blur_passes 2")
    s.add_argument("key")
    s.add_argument("value", nargs="+")
    s.set_defaults(fn=cmd_set)
    s = sp.add_parser("unset", help="back to the default for KEY (removes it from send.toml)")
    s.add_argument("key", nargs="+")
    s.set_defaults(fn=cmd_unset)
    s = sp.add_parser("get", help="the effective value of one setting (chill.hypr.<knob>: on the current deck)")
    s.add_argument("key")
    s.set_defaults(fn=cmd_get)
    for name, fn, verb in (("keep", cmd_keep, "keep"), ("unkeep", cmd_unkeep, "stop keeping")):
        s = sp.add_parser(name, help=f"{verb} components at full candy in a level (default chill: "
                                     f"`bro send {name} drip` = {'drip stays at full-send on battery' if name == 'keep' else 'drip chills again'})")
        s.add_argument("component", nargs="+")
        s.add_argument("--in", dest="level", choices=env.LEVELS, default="chill",
                       help="chill (on battery) or locked-in (while gaming)")
        s.set_defaults(fn=fn)
    s = sp.add_parser("thermal", help="the thermal rule: thermal on|off [--hot °C] [--cool °C] [--hold s] (no args: show)")
    s.add_argument("state", nargs="?", choices=("on", "off"))
    s.add_argument("--hot", type=float, help="step down at or above this many °C (default 90)")
    s.add_argument("--cool", type=float, help="come back at or below this (default 78)")
    s.add_argument("--hold", type=float, help="seconds it must stay hot (default 30)")
    s.add_argument("--step", choices=env.LEVELS, help="the level a hot machine drops to (default chill)")
    s.set_defaults(fn=cmd_thermal)
    return p


def main(argv=None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if not getattr(a, "fn", None):
        a = p.parse_args(["status"] + list(argv or []))
    if a.cmd in ("full-send", "chill", "locked-in", "auto", "hold", "resume", "apply", "set", "unset", "keep", "unkeep", "thermal", "wear"):
        env.require_sane_env("bro send")
    try:
        return a.fn(a)
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())  # no "Exception ignored" at exit
        return 0
    except KeyboardInterrupt:
        return 130
