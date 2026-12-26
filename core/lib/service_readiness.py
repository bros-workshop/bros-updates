"""Check installed BrOS user units without changing their enablement."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


FLUID = "cursor-fluid.service"
GRAPHICAL = "graphical-session.target"
UNIT = re.compile(r"[A-Za-z0-9_.:@-]+\.(service|timer|path)")
ENABLED = {"enabled", "enabled-runtime"}
PROPERTIES = "LoadState,ActiveState,SubState,UnitFileState,Type,Result,ActiveEnterTimestampMonotonic"
SETTLE_SECONDS = 6


def json_file(path):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def text_file(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def command(*args, timeout=5, extra=None):
    try:
        result = subprocess.run(args, capture_output=True, text=True, errors="replace",
                                env=os.environ | {"LC_ALL": "C"} | (extra or {}), timeout=timeout)
        detail = result.stderr.strip() or f"exit status {result.returncode}"
        return result.stdout.strip(), detail if result.returncode else ""
    except (OSError, subprocess.TimeoutExpired) as error:
        return "", str(error)


def manager(*args, timeout=5):
    return command("systemctl", "--user", "--no-ask-password", *args, timeout=timeout)


def unit_status(name):
    output, error = manager("show", f"--property={PROPERTIES}", "--", name)
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line), error


def installed(state):
    registry = state / "installed"
    if registry.is_dir():
        names = [row.name for row in registry.iterdir() if row.is_file()]
    else:
        # Doctor can read a legacy installation without creating registry rows.
        names = json_file(state / "installed.json").get("components", "").split()
    return sorted(name for name in names
                  if re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) and not (state / "removed" / name).exists())


def declared_units(tree, state, config):
    for component in installed(state):
        metadata = tree / component / "component.json"
        if not metadata.is_file():
            continue
        declared = json_file(metadata)
        # A unit with its own start condition is declared apart. The 12.4 updater judges a new release's
        # "services" by its own rules, where a unit that rightly did not start is a problem.
        units = [*declared.get("services", []), *declared.get("services_on_demand", [])]
        # The v12.0 tree can still be the target of undo.
        if component == "fluid" and FLUID not in units:
            units = [*units, FLUID]
        for name in units:
            if UNIT.fullmatch(name):
                yield component, name, True, None
        if component == "core":
            if json_file(config / "updates/config.json").get("auto"):
                yield component, "hyprbro-update.timer", False, True
            yield component, "hyprbro-workbench.timer", False, False
        elif component == "fit":
            yield component, "hyprbro-fit-launchers.path", True, False
            yield component, "hyprbro-fit-icons.path", False, False
        elif component == "report" and json_file(state / "report/consent.json").get("enabled"):
            for unit in ("weekly.timer", "crash.path", "coredump.path", "retry.path"):
                yield component, f"hyprbro-report-{unit}", False, True


def send_level(state, component):
    send = json_file(state / "send.json")
    return (send.get("components", {}).get(component) or send.get("level")
            or text_file(state / "send") or "full-send")


def boombox(tree, state, config, *args):
    env = {"HYPRBRO_ROOT": str(tree), "HYPRBRO_STATE": str(state), "HYPRBRO_CONFIG": str(config)}
    if (tree / ".hyprbro-release").is_file():
        env.update(HYPRBRO_STAGED_UPDATE="1", HYPRBRO_INSTALL_LOCKED="1")
    return command(tree / "boombox/bin/bro-boombox", *args, extra=env)


def paused(tree, state, config, component, session):
    hold = state / "hold" / component
    if hold.exists() and "by=registry" not in text_file(hold).splitlines():
        return "on hold"
    if (state / "bailed").exists() and component in {"fluid", "rain", "boombox", "roam"}:
        return "paused by Bail"
    if component == "fluid":
        if send_level(state, component) == "locked-in":
            return "paused by Send"
        if FLUID in json_file(state / "lift/restore.json").get("services", []):
            return "paused by Lift"
        runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
        if session and session != "0" and session == text_file(runtime / "hyprbro-fluid.off"):
            return "turned off for this session"
        rig = Path(os.environ.get("HYPRBRO_RIG") or config / "rig.json")
        deck = Path(os.environ.get("HYPRBRO_DECK") or state / "deck.json")
        if json_file(rig).get("tier") == "potato":
            return "off for a lighter desktop"
        if json_file(deck).get("plasma", {}).get("enabled") is False:
            return "off in this deck"
    elif component == "rain":
        if (state / "rain.bailed").exists():
            return "paused by Bail"
        if (text_file(state / "rain.level") or send_level(state, component)) != "full-send":
            return "paused by Send"
        # The watcher stays up for a moving picture, even while windows cover it.
        deck = json_file(state / "rain.deck") or json_file(Path(os.environ.get("HYPRBRO_DECK") or state / "deck.json"))
        if (deck.get("live", {}).get("wallpaper") not in {"rain", "blossoms", *json_file(tree / "rain/scenes.json")}
                and json_file(state / "rain-choice.json").get("rain_choice") != "blossoms"):
            return "still picture in this deck"
    elif component == "roam" and (state / "roam.off").exists():
        return "turned off"
    elif component == "boombox":
        pack, error = boombox(tree, state, config, "get", "pack")
        if error:
            raise ValueError(f"could not read the sound pack ({error})")
        if pack == "off":
            return "sound pack off"
    return None


def loaded_state(fields, error):
    if not fields.get("LoadState"):
        return f"user manager could not read the unit ({error or 'no unit state'})"
    if fields["LoadState"] != "loaded":
        return f"unit load state is {fields['LoadState']}"
    return ""


def active_problem(fields):
    active = fields.get("ActiveState", "unknown")
    if active == "active" and fields.get("SubState") != "exited":
        return ""
    result = fields.get("Result")
    return f"expected active, found {active}/{fields.get('SubState', 'unknown')}" + (
        f" ({result})" if result and result != "success" else "")


def lock_in_use():
    # On the first upgrade an older supervisor can still live inside either
    # watcher's cgroup. Its flock covers startup and recovery too, even when
    # there is no socket to answer a status query. Never trust a stale pid.
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    try:
        with (runtime / "hyprbro/bouncer.lock").open("rb") as marker:
            fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


def check(tree, state, config, *, repair=False, restart=False):
    """Return (Doctor status, unit, explanation) rows. Repair only runtime state."""
    if any(os.environ.get(flag) == "1" for flag in
           ("HYPRBRO_NO_LIVE", "HYPRBRO_NO_SYSTEMCTL", "HYPRBRO_DRY_RUN")):
        return [(0, "services", "live service checks skipped")]
    units = list(declared_units(tree, state, config))
    if not units:
        return []
    target, error = unit_status(GRAPHICAL)
    caller_graphical = any(os.environ.get(key) for key in
                           ("HYPRLAND_INSTANCE_SIGNATURE", "WAYLAND_DISPLAY", "HYPRBRO_HYPR_SIG"))
    affected = ", ".join(name for _, name, desktop, _ in units if desktop)
    skipped = f"skipped desktop readiness checks for {affected}" if affected else "no desktop unit checks"
    if not target.get("LoadState"):
        return [(1 if caller_graphical else 0, GRAPHICAL,
                 f"user manager unavailable ({error or 'no response'}). {skipped}")]
    graphical = target.get("ActiveState") == "active"
    rows = []
    if not graphical and affected:
        state_name = target.get("ActiveState", "unknown")
        rows.append((1 if caller_graphical else 0, GRAPHICAL, f"{state_name}. {skipped}"))
    verify = []
    # Let a manager in a live user session load new and restored unit definitions.
    if repair and (graphical or any(not desktop for _, _, desktop, _ in units)):
        _, error = manager("daemon-reload")
        if error:
            rows.append((1, "services", f"could not reload user units ({error})"))
    for component, name, desktop, scheduled in units:
        if desktop and not graphical:
            continue
        try:
            reason = paused(tree, state, config, component, target.get("ActiveEnterTimestampMonotonic"))
        except ValueError as error:
            rows.append((1, name, str(error)))
            continue
        if reason:
            rows.append((0, name, reason))
            continue
        fields, error = unit_status(name)
        file_state = fields.get("UnitFileState")
        if file_state in {"masked", "masked-runtime"} or fields.get("LoadState") == "masked":
            rows.append((0, name, "masked in systemd"))
            continue
        if scheduled is False and file_state not in ENABLED:
            continue
        if problem := loaded_state(fields, error):
            rows.append((1, name, problem))
            continue
        if fields.get("Type") == "oneshot":
            continue
        if file_state == "disabled" and scheduled is not True:
            adopted = "adopted=1" in text_file(config / "env").splitlines()
            if name == FLUID and not adopted:
                rows.append((1, name, "eligible for this desktop but disabled in systemd"))
            else:
                rows.append((0, name, "autostart disabled in systemd"))
            continue
        problem = active_problem(fields)
        # Required timers and path triggers should also survive the next login.
        if scheduled is True and file_state not in ENABLED:
            rows.append((1, name, f"configured on but autostart is {file_state or 'unknown'}"))
        action = None
        if repair:
            if problem and fields.get("ActiveState") not in {"activating", "reloading"}:
                action = "start"
            elif not problem and restart and name.endswith(".service"):
                if name in {"hyprbro-bouncer-watch.service", "hyprbro-zone.service"} and lock_in_use():
                    rows.append((0, name, "active, keeping the current lock screen"))
                    continue
                action = "try-restart"
        if action:
            if action == "start" and component == "boombox":
                _, error = boombox(tree, state, config, "@resume")
            else:
                _, error = manager(action, "--", name, timeout=8)
            verify.append((name, action, error))
        elif repair and problem and fields.get("ActiveState") in {"activating", "reloading"}:
            verify.append((name, None, ""))
        else:
            rows.append((1 if problem else 0, name, problem or "active"))
    if not verify:
        return rows
    # Type=simple jobs can complete just before the process exits. Recheck all
    # policy after starts and restarts, since Send can change another unit's state.
    deadline = time.monotonic() + SETTLE_SECONDS
    watched = {name for name, _, _ in verify}
    while True:
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(.3, remaining))
        settled = check(tree, state, config)
        unresolved = {name for status, name, _ in settled if status}
        if not unresolved & watched or time.monotonic() >= deadline:
            break
    successful_starts = {name for name, action, error in verify if action == "start" and not error}
    for index, (status, name, reason) in enumerate(settled):
        if name in successful_starts and status == 0 and reason == "active":
            settled[index] = (status, name, "started")
    errors = [(1, name, f"{action} failed ({error})") for name, action, error in verify
              if error and name in unresolved]
    reload_errors = [row for row in rows if row[0] and row[1] == "services"]
    return settled + errors + reload_errors


def environment():
    home = Path.home()
    return (Path(os.environ["HYPRBRO_ROOT"]),
            Path(os.environ.get("HYPRBRO_STATE") or home / ".local/state/hyprbro"),
            Path(os.environ.get("HYPRBRO_CONFIG") or home / ".config/hyprbro"))


def report_after_update(tree, state, config, *, restart=False, quiet=False):
    try:
        rows = check(tree, state, config, repair=True, restart=restart)
    except (OSError, ValueError, TypeError, AttributeError) as error:
        rows = [(1, "services", f"could not complete service checks ({error})")]
    # Going back runs this too, and the older release may have no such service.
    if restart and (state / "fit/unready").exists() and (tree / "fit/systemd/hyprbro-fit-ready.service").is_file():
        manager("start", "--no-block", "hyprbro-fit-ready.service")   # the new release may draw the Decks another way
    problems = [(name, reason) for status, name, reason in rows if status]
    for status, name, reason in rows:
        if not quiet and (status or reason == "started" or name == GRAPHICAL):
            print(f"  {name}: {reason}", file=sys.stderr if status else sys.stdout, flush=True)
    return bool(problems)


if __name__ == "__main__":
    if sys.argv[1:] == ["prepare-update"]:
        # The published 12.1 controller still owns the final readiness verdict.
        report_after_update(*environment(), restart=True, quiet=True)
    elif sys.argv[1:] == ["after-update"]:
        # A legacy controller still owns the journal and must receive success.
        if report_after_update(*environment(), restart=True):
            print("Desktop service checks need attention. See bro doctor.", file=sys.stderr, flush=True)
    else:
        try:
            rows = check(*environment())
        except (OSError, ValueError, TypeError, AttributeError) as error:
            rows = [(1, "services", f"could not complete service checks ({error})")]
        for status, unit, reason in rows:
            print(status, unit, " ".join(reason.split()), sep="\t")
