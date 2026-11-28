"""Read and edit Bouncer's machine overrides without splitting monitor names."""

import argparse
import fcntl
import json
from pathlib import Path
import shlex
import subprocess
import sys


FIELDS = {"background", "ambient"}
MAX_OUTPUTS = 8  # Bouncer's MAX_OUTPUT_CFG


def load_outputs(config: Path) -> dict:
    path = config / "deck-overrides.json"
    try:
        value = json.loads(path.read_text())["all"]["bouncer"]["outputs"]
    except (FileNotFoundError, KeyError):
        return {}
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("saved Bouncer output overrides must be an object")
    return value


def validate_outputs(bouncer: str, rules: dict, previous: dict) -> None:
    if len(rules) > MAX_OUTPUTS and len(rules) > len(previous):
        raise ValueError(f"configure at most {MAX_OUTPUTS} output overrides")
    for output, rule in rules.items():
        if output in previous and previous[output] == rule:
            continue
        if not output or len(output.encode()) > 31 or not output.isprintable():
            raise ValueError("an output name must be printable and between 1 and 31 UTF-8 bytes")
        if not isinstance(rule, dict) or not rule:
            raise ValueError(f"{output!r} needs a background or ambient setting")
        old = previous.get(output)
        for field, value in rule.items():
            if isinstance(old, dict) and field in old and old[field] == value:
                continue
            if field not in FIELDS or not isinstance(value, str) or not value or not value.isprintable():
                raise ValueError(f"{output!r} needs a scene string for background or ambient")
            subprocess.run([bouncer, "config", "--validate", f"outputs.{output}.{field}", json.dumps(value)],
                           stdout=subprocess.DEVNULL, check=True)


def edit(args, previous: dict) -> dict:
    if args.key == "outputs":
        if args.action == "unset":
            return {}
        rules = json.loads(args.value)
        if not isinstance(rules, dict):
            raise ValueError("outputs expects a JSON object keyed by monitor name")
        return rules

    output, _, field = args.key.removeprefix("outputs.").rpartition(".")
    if not output or field not in FIELDS:
        raise ValueError("use outputs.MONITOR.background or outputs.MONITOR.ambient")
    changed = previous.copy()
    old = previous.get(output)
    if old is not None and not isinstance(old, dict):
        raise ValueError(f"saved override for {output!r} must be an object")
    rule = dict(old or {})
    if args.action == "set":
        try:
            rule[field] = json.loads(args.value)
        except json.JSONDecodeError:
            rule[field] = args.value
    else:
        rule.pop(field, None)
    if rule:
        changed[output] = rule
    else:
        changed.pop(output, None)
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("bro")
    parser.add_argument("bouncer")
    parser.add_argument("action", choices=("read", "set", "unset"))
    parser.add_argument("key", nargs="?")
    parser.add_argument("value", nargs="?")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.action == "read":
        rules = load_outputs(args.config)
        print(json.dumps(rules if args.key == "outputs" else {"output_overrides": rules}))
        return 0

    if args.dry_run:
        previous = load_outputs(args.config)
        changed = edit(args, previous)
        validate_outputs(args.bouncer, changed, previous)
        command = ["set", "bouncer.outputs", json.dumps(changed), "--all"] if changed else ["unset", "bouncer.outputs", "--all"]
        print(shlex.join(["bro", "deck", *command]))
        return 0

    args.config.mkdir(parents=True, exist_ok=True)
    with (args.config / "bouncer-outputs.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = load_outputs(args.config)
        changed = edit(args, previous)
        validate_outputs(args.bouncer, changed, previous)
        if changed == previous:
            return 0
        if changed:
            command = ["set", "bouncer.outputs", json.dumps(changed), "--all"]
        else:
            command = ["unset", "bouncer.outputs", "--all"]
        return subprocess.run([args.bro, "deck", *command]).returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.CalledProcessError:
        sys.exit(2)  # The native validator already printed the reason.
    except (OSError, ValueError, TypeError) as error:
        print(f"bouncer: {error}", file=sys.stderr)
        sys.exit(2)
