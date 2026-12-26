#!/usr/bin/env python3
"""Run the near-miss corpus through bin/bro, or run one command with --.

    python3 lingo/test/recovery.py
    python3 lingo/test/recovery.py -- make the wallpapers infinitess

Each call gets its own empty HOME, XDG directories, and non-TTY streams.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import csv
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CANDIDATE = re.compile(r"^[ \t]*([1-9][0-9]*)\.[ \t]+(bro .*?)[ \t]+—[ \t]+\S", re.M)
ALIASES = {"fx": "drip", "longboard": "deck", "shelf": "bar", "sound": "boombox"}
AUDIT_MINIMUM = 48
CORPUS_MINIMUM = 80
ACCEPTANCE_PERCENT = 90


@dataclass(frozen=True)
class Case:
    id: str
    baseline: str
    input: str
    kind: str
    expected: str


@dataclass(frozen=True)
class SettingCase:
    id: str
    mode: str
    input: str
    owner: str
    verify: str
    expected: str


@contextmanager
def bro_world(*, live=False, apply=False):
    with tempfile.TemporaryDirectory(prefix="lingo-recovery-") as temp:
        home = Path(temp)
        directories = {
            "XDG_CONFIG_HOME": home / "config",
            "XDG_STATE_HOME": home / "state",
            "XDG_CACHE_HOME": home / "cache",
            "XDG_DATA_HOME": home / "data",
            "XDG_RUNTIME_DIR": home / "run",
            "TMPDIR": home / "tmp",
        }
        for folder in directories.values():
            folder.mkdir(mode=0o700)
        env = {
            **directories,
            "HOME": home,
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "TERM": "dumb",
            "NO_COLOR": "1",
            "HYPRBRO_ROOT": REPO,
            "HYPRBRO_NO_LIVE": "1",
            "HYPRBRO_NO_STATE_WRITE": "1",
        }
        if not apply:
            env["BRO_LOCK_DRY"] = "1"
        if live:
            del env["HYPRBRO_NO_LIVE"]
            if not apply:
                # A malformed deck trips the repair provider. Successful owner
                # write probes need valid deck data because LongBoard validates it.
                decks = home / "config/hyprbro/decks"
                decks.mkdir(parents=True)
                (decks / "broken.json").write_text("[]")

            env.update(WAYLAND_DISPLAY="wayland-test", HYPRLAND_INSTANCE_SIGNATURE="lingo-test",
                       HYPRBRO_HYPR_SIG="lingo-test")
            # No inherited sockets. Desktop queries can be slow or return no clients.
            stub = home / "bin"
            stub.mkdir()
            ctl = stub / "hyprctl"
            cursor_reply = (
                'if [ "$#" = 5 ] && [ "$1" = --instance ] && [ "$2" = lingo-test ] '
                '&& [ "$3" = setcursor ]; then echo ok; exit 0; fi\n'
                if apply else ""
            )
            ctl.write_text("#!/bin/sh\n" + cursor_reply + "sleep .05\nexit 1\n")
            ctl.chmod(0o755)
            env["PATH"] = f"{stub}:/usr/bin:/bin"
        def bro(argv):
            return subprocess.run(
                [REPO / "bin" / "bro", *argv],
                cwd=home,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=15,
            )

        yield home, bro


def run_bro(argv, *, live=False):
    with bro_world(live=live) as (_, bro):
        return bro(argv)


@lru_cache(maxsize=1)
def public_settings():
    return json.loads((REPO / "lingo/catalog/setting-index.json").read_text())["areas"]


def owner_words(words):
    """Look up a candidate's owning argv in shipped metadata, without reading local providers."""
    if len(words) < 3 or words[0] not in ("set", "get", "reset", "try"):
        return words
    verb, area, field, *operands = words
    data = public_settings().get(area)
    if data is None:
        return words
    rows = data["keys"]
    row = rows.get(field)
    if verb in ("set", "try") and not operands:
        matches = [candidate for candidate in rows.values()
                   if verb in candidate["actions"] and candidate["type"] == "enum"
                   and not candidate.get("explicit_key")
                   and (field in candidate["values"] or field in candidate["value_aliases"])]
        if len(matches) == 1:
            row, operands = matches[0], [field]
    template = row["actions"].get(verb) if row else None
    if not template or len(operands) != template.count("{value}"):
        return words
    return [operands[0] if part == "{value}" else part for part in template]


def command_words(command):
    words = owner_words(shlex.split(command.removeprefix("bro ")))
    if words:
        words[0] = ALIASES.get(words[0], words[0])
    return words


def check(case, result):
    if result.returncode <= 0:
        return f"expected an ordinary nonzero exit, got {result.returncode}"

    candidates = [(int(rank), command_words(command)) for rank, command in CANDIDATE.findall(result.stdout)]
    if case.kind in ("next", "all"):
        expected = [command_words(option) for option in case.expected.split("|")]
        matches = (any(rank <= 3 and words == choice for rank, words in candidates) for choice in expected)
        if (all if case.kind == "all" else any)(matches):
            return ""
        quantity = "all of" if case.kind == "all" else "one of"
        return f"expected {quantity} these numbered next commands in the top three: {case.expected}"

    if case.kind == "match":
        if any(rank <= 3 and re.fullmatch(case.expected, " ".join(words)) for rank, words in candidates):
            return ""
        return f"expected a numbered next command matching {case.expected!r} in the top three"

    if not re.search(case.expected, result.stdout, re.I):
        return f"expected diagnostic matching {case.expected!r}"
    if case.kind in ("valid-error", "abstain") and candidates:
        return "expected the diagnostic without a numbered repair"
    return ""


def corpus():
    with (HERE / "recovery.tsv").open(encoding="utf-8", newline="") as fixture:
        rows = csv.DictReader((line for line in fixture if not line.startswith("#")), delimiter="\t")
        cases = [Case(**row) for row in rows]
    audit_ids = {f"audit-{number:02}" for number in range(1, AUDIT_MINIMUM + 1)}
    assert {case.id for case in cases if case.baseline != "added"} == audit_ids
    assert len(cases) >= CORPUS_MINIMUM
    assert len({case.id for case in cases}) == len({case.input for case in cases}) == len(cases)
    assert all(case.kind in {"next", "match", "valid-error", "abstain"} for case in cases)
    return cases


def acceptance(reference, live=False):
    cases = corpus()
    passed = 0
    audit_passed = 0
    audit_targets = sum(case.baseline in ("no", "partial") for case in cases)
    for case in cases:
        try:
            result = run_bro(shlex.split(case.input), live=live)
        except subprocess.TimeoutExpired:
            print(f"FAIL {case.id}  bro {case.input}: timed out")
            continue

        failure = check(case, result)
        offered = [command for _, command in CANDIDATE.findall(result.stdout)]
        if not live:
            reference[case.id] = offered
        elif set(reference.get(case.id, [])) - set(offered):
            failure = "lost shipped suggestions in live-like mode"
        if live and case.kind != "valid-error" and not failure:
            packed = run_bro([case.input], live=True)
            failure = check(case, packed)
            if failure:
                result = packed
        if failure:
            print(f"FAIL {case.id}  bro {case.input}: {failure}")
            for line in result.stdout.splitlines():
                print(f"    {line}")
            continue

        passed += 1
        if case.baseline in ("no", "partial"):
            audit_passed += 1

    mode = "live-like" if live else "NO_LIVE"
    print(f"{mode}: {passed}/{len(cases)} accepted ({passed / len(cases):.1%}), "
          f"{audit_passed}/{audit_targets} audit No/Partial rows accepted")
    return int(passed * 100 < ACCEPTANCE_PERCENT * len(cases) or audit_passed != audit_targets)


def setting_state(home):
    return {file.relative_to(home): file.read_bytes()
            for root in ("config", "state", "data") for file in (home / root).rglob("*") if file.is_file()}


def check_setting(case, packed, live):
    argv = [case.input] if packed else shlex.split(case.input)
    with bro_world(live=live, apply=case.mode == "apply") as (home, bro):
        if case.mode == "apply":
            if case.owner.startswith("mouse "):
                # Mouse writes require Fluid in the disposable component registry.
                registry = home / "state/hyprbro/installed"
                registry.mkdir(parents=True, exist_ok=True)
                (registry / "fluid").touch()
            if case.id.startswith("cursor-"):
                # The owner can apply stance and size against an external theme
                # without building eight sizes of the animated rainbow.
                theme = bro(["deck", "set", "cursor.theme", "Adwaita", "--all", "--no-apply"])
                if theme.returncode:
                    return "could not seed the sandbox cursor theme", theme
            seeded = bro(["deck", "ride", "golden-era", "--no-hooks"])
            if seeded.returncode:
                return "could not seed the sandbox deck", seeded
            owner_probe = shlex.split(case.verify)
            before = bro(owner_probe)
            result = bro(argv)
            observed = bro(owner_probe)
            if result.returncode:
                return "the setting command failed", result
            if observed.returncode or not re.search(case.expected, observed.stdout, re.M):
                return f"owner readback after bro {case.owner} should match {case.expected!r}", observed
            if before.stdout == observed.stdout:
                return "the setting did not change the seeded state", observed
            return "", result

        before = setting_state(home)
        result = bro(argv)
        if before != setting_state(home):
            return "the diagnostic changed a sandbox setting", result
        if case.mode == "teach":
            if result.returncode or not re.search(case.expected, result.stdout, re.I):
                return f"expected successful teaching output matching {case.expected!r}", result
            return "", result
        kind = "all" if case.mode == "ambiguous" else "next"
        return check(Case(case.id, "added", case.input, kind, case.owner), result), result


def setting_acceptance(*, live=False):
    with (HERE / "settings.tsv").open(encoding="utf-8", newline="") as fixture:
        rows = csv.DictReader((line for line in fixture if not line.startswith("#")),
                              delimiter="\t", quoting=csv.QUOTE_NONE, restval="")
        cases = [SettingCase(**row) for row in rows]
    failures = 0
    for case in cases:
        for packed in (False, True):
            form = "packed" if packed else "argv"
            try:
                failure, result = check_setting(case, packed, live)
            except subprocess.TimeoutExpired:
                failures += 1
                print(f"FAIL {case.id} ({form})  bro {case.input}: timed out")
                continue
            if not failure:
                continue
            failures += 1
            print(f"FAIL {case.id} ({form})  bro {case.input}: {failure}")
            for line in result.stdout.splitlines():
                print(f"    {line}")
    total = 2 * len(cases)
    mode = "live-like" if live else "NO_LIVE"
    print(f"{mode} verb-first settings: {total - failures}/{total} accepted across argv and packed forms")
    return int(failures != 0)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--"] and len(sys.argv) > 2:
        result = run_bro(sys.argv[2:])
        sys.stdout.write(result.stdout)
        sys.exit(result.returncode)
    if len(sys.argv) != 1:
        sys.exit(__doc__)
    reference = {}
    sys.exit(max(acceptance(reference), acceptance(reference, live=True),
                 setting_acceptance(), setting_acceptance(live=True)))
