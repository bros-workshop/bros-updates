"""Send state + applying a level.

Files (all under $HYPRBRO_STATE):
  send        the global level, one word (core's hooks.sh reads it into $HYPRBRO_SEND)
  send.json   the last decision: level, mode, reasons, inputs, per-component levels, time
  send.pin    present = pinned level (bro send full-send|chill|locked-in); removed by `bro send auto`
  send-desktop.json   level, game flag and power source without application metadata
"""
import fcntl
import json
import os
import subprocess
import time
from pathlib import Path

from . import config as configmod, env, hyprfx, levels


def level_file() -> Path:
    return env.state_dir() / "send"


def json_file() -> Path:
    return env.state_dir() / "send.json"


def pin_file() -> Path:
    return env.state_dir() / "send.pin"


def read_level() -> str:
    try:
        v = level_file().read_text().strip()
        return v if v in env.LEVELS else "full-send"
    except OSError:
        return "full-send"


def read_json() -> dict:
    try:
        d = json.loads(json_file().read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def read_pin() -> str | None:
    try:
        v = pin_file().read_text().strip()
        return v if v in env.LEVELS else None
    except OSError:
        return None


def store_pin(level: str | None) -> None:
    if level is None:
        pin_file().unlink(missing_ok=True)
    else:
        env.atomic_write(pin_file(), level + "\n")


def write_pin(level: str | None) -> None:
    from . import choice
    if env.runtime_dir().is_dir():
        choice.save(level)
    else:
        store_pin(level)  # The installer may run outside a desktop session.


def components() -> list[Path]:
    """Component dirs in run order, via core's bro_components (same order every hook runner uses)."""
    helper = env.ROOT / "core" / "lib" / "hooks.sh"
    if helper.is_file():
        # send.json describes the whole desktop. --only limits hook execution separately.
        r = subprocess.run(["bash", "-c", '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_components'],
                           capture_output=True, text=True, env=dict(os.environ, HYPRBRO_ROOT=str(env.ROOT),
                                                                    HYPRBRO_ONLY=""))
        if r.returncode == 0:
            return [Path(x) for x in r.stdout.splitlines()]
    out = []
    for d in sorted(env.ROOT.iterdir()):
        cj = d / "component.json"
        if cj.is_file():
            try:
                order = int(json.loads(cj.read_text()).get("order", 50))
            except (ValueError, OSError):
                order = 50
            out.append((order, d.name, d))
    return [d for _o, _n, d in sorted(out)]


def _core(script: str, *args: str, timeout: float = 30) -> subprocess.CompletedProcess | None:
    """Run a core hooks.sh helper (None when core isn't there)."""
    if not (env.ROOT / "core" / "lib" / "hooks.sh").is_file():
        return None
    e = dict(os.environ, HYPRBRO_ROOT=str(env.ROOT), HYPRBRO_STATE=str(env.state_dir()),
             HYPRBRO_CONFIG=str(env.config_dir()))
    try:
        return subprocess.run(["bash", "-c", '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; ' + script, "bro", *args],
                              capture_output=True, text=True, env=e, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def hook_targets(dirs: list[Path], hook: str = "send") -> list[Path]:
    """The dirs whose hooks/<hook> may run, in order: core's bro_hook_targets (registered + not held — the
    rule `bro hooks run` uses). Without core: every dir that isn't on hold."""
    if (env.ROOT / "core" / "lib" / "hooks.sh").is_file():
        r = _core('bro_hook_targets "$1" || exit $?; '
                  'if [[ ${HYPRBRO_INSTALLING:-} == send ]] && ! bro_held send; then echo "$HYPRBRO_ROOT/send"; fi',
                  hook)
        if r is None or r.returncode:
            raise RuntimeError("could not read Send hook targets from the component registry")
        ok = {Path(x).name for x in r.stdout.splitlines()}
        return [d for d in dirs if d.name in ok]
    return [d for d in dirs if not (env.state_dir() / "hold" / d.name).exists()]


def apply(decision: dict | None, cfg: dict, by: str = "cli", inputs: dict | None = None, run_hooks: bool = True,
          force: bool = False, log=print, comps_dirs: list[Path] | None = None) -> dict:
    """Write the state and run every component's hooks/send with its effective level.
    Serialized with a lock so the daemon and the CLI never interleave."""
    sd = env.state_dir()
    sd.mkdir(parents=True, exist_ok=True)
    with open(sd / ".send.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        if decision is None:
            # A pin may have changed while the installer was probing power and game inputs.
            from . import choice
            decision = choice.current().decide(cfg, inputs or {})
        level, plevel = decision["level"], decision.get("power_level", decision["level"])
        prev = read_json()
        dirs = comps_dirs if comps_dirs is not None else components()
        comps = {}
        selected = set(filter(None, os.environ.get("HYPRBRO_ONLY", "").split(",")))
        previous_levels = prev.get("components") or {}
        for d in dirs:
            if selected and d.name not in selected and d.name in previous_levels:
                # Its hook cannot run in this install. A later full apply must still see any change.
                comps[d.name] = previous_levels[d.name]
            else:
                comps[d.name] = levels.level_for(cfg, d.name, level, plevel)
        state = {
            "level": level, "power_level": plevel, "mode": decision.get("mode", "auto"),
            "reasons": decision.get("reasons", []), "inputs": inputs or prev.get("inputs") or {},
            "components": comps, "by": by, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "since": prev.get("since"),
        }
        if decision.get("until"):
            state["until"] = decision["until"]
        changed = prev.get("level") != level or prev.get("components") != comps
        if changed or not state["since"]:
            state["since"] = state["at"]
        if prev.get("at") and all(prev.get(k) == v for k, v in state.items() if k not in ("at", "by")):
            state.update(at=prev["at"], by=prev.get("by", by))
        if "hook_failures" in prev:
            state["hook_failures"] = prev["hook_failures"]
        if prev.get("unapplied"):
            state["unapplied"] = True  # a level change made while bailed still waits for its hooks
        if not level_file().is_file() or level_file().read_text() != level + "\n":
            env.atomic_write(level_file(), level + "\n")
        desktop_path = sd / "send-desktop.json"
        on_ac = state["inputs"].get("on_ac")
        desktop_state = json.dumps({"level": level, "mode": state["mode"],
                                    "on_ac": on_ac if type(on_ac) is bool else None,
                                    "power_saver": level == "chill" or state["inputs"].get("ppd") == "power-saver",
                                    "game": bool(state["inputs"].get("games"))}) + "\n"
        if not desktop_path.is_file() or desktop_path.read_text() != desktop_state:
            env.atomic_write(desktop_path, desktop_state)
        if state != prev:
            env.atomic_write(json_file(), json.dumps(state, indent=2) + "\n")
        if not run_hooks or (not changed and not force and not prev.get("hook_failures") and not prev.get("unapplied")):
            return state
        if env.bailed():
            # Bail means effects off, so no hook runs now. Keep the change pending: `bro unbail` runs every hook
            # (apply_pending), and so does the next apply. Recording it as done left Kickflip, Drip and the
            # rest on the level they had before the bail.
            log(f"send: level {level} recorded; bailed, so no hooks run (unbail brings it back)")
            if not state.get("unapplied"):
                state["unapplied"] = True
                env.atomic_write(json_file(), json.dumps(state, indent=2) + "\n")
            return state
        state.pop("unapplied", None)
        # one batch for the whole level change: every hook's fragment writes / live evals end in ONE Hyprland
        # reload (or one round of evals) when the loop is done — core's bro_reload_commit
        outer_batch = bool(os.environ.get("HYPRBRO_BATCH"))
        e = dict(os.environ, HYPRBRO_ROOT=str(env.ROOT), HYPRBRO_SEND=level,
                 HYPRBRO_STATE=str(env.state_dir()), HYPRBRO_CONFIG=str(env.config_dir()), HYPRBRO_BATCH="1")
        failures = []
        # registered + not held (core's rule, the same list `bro hooks list send` prints)
        try:
            targets = hook_targets(dirs)
        except RuntimeError as error:
            failures.append(str(error))
            targets = []
        for d in targets:
            h = d / "hooks" / "send"
            if not os.access(h, os.X_OK):
                continue
            lv = comps.get(d.name, level)
            try:
                r = subprocess.run([str(h), lv], env=dict(e, HYPRBRO_COMPONENT=d.name, HYPRBRO_COMPONENT_DIR=str(d)),
                                   timeout=float(os.environ.get("HYPRBRO_HOOK_TIMEOUT", "20")))
                if r.returncode != 0:
                    failures.append(f"{d.name} (exit {r.returncode})")
            except subprocess.TimeoutExpired:
                failures.append(f"{d.name} (timeout)")
            except OSError as ex:
                failures.append(f"{d.name} ({ex.strerror})")
        if not outer_batch and (env.ROOT / "core" / "lib" / "hooks.sh").is_file():
            commit = _core("bro_reload_commit")
            if commit is None or commit.returncode:
                failures.append("could not commit the Send reload batch")
        if failures:
            log("send: hooks failed: " + ", ".join(failures))
        if state.get("hook_failures") != failures or prev.get("unapplied"):
            state["hook_failures"] = failures
            env.atomic_write(json_file(), json.dumps(state, indent=2) + "\n")
        return state


def apply_pending(log=print) -> bool:
    """`bro unbail`: run the hooks of a level change that was recorded while bailed. Returns whether it ran."""
    prev = read_json()
    if not prev.get("unapplied") or env.bailed():
        return False
    cfg, _ = configmod.load()
    # the recorded decision, as it was made: sendd re-decides on its next event anyway
    decision = {k: prev[k] for k in ("level", "power_level", "mode", "reasons", "until") if k in prev}
    if decision.get("level") not in env.LEVELS:
        decision = None
    apply(decision, cfg, by=prev.get("by") or "unbail", inputs=prev.get("inputs") or None, log=log)
    return True
