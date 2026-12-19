"""Pure package-set comparison for the privileged fixed-release helper."""
import json
import re
import subprocess

NAME = re.compile(r"[a-zA-Z0-9@_+.][a-zA-Z0-9@_+.-]*")
VERSION = re.compile(r"(?:[0-9]+:)?[a-zA-Z0-9_.+~]+-[0-9]+(?:\.[0-9]+)*")
SHA = re.compile(r"[0-9a-f]{64}")
GROUPS = {"nvidia", "steam", "welcome"}


def load_json(text):
    def unique(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"Duplicate JSON field: {key}")
            result[key] = value
        return result

    return json.loads(text, object_pairs_hook=unique)


def shape(obj, keys, label):
    if not isinstance(obj, dict) or set(obj) != set(keys):
        raise ValueError(f"Invalid {label}. Expected {', '.join(sorted(keys))}.")


def match(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def identity(row):
    if not isinstance(row, dict):
        raise ValueError("Package entry must be an object.")
    name, version, arch = (row.get(key) for key in ("name", "version", "arch"))
    if not match(NAME, name) or not match(VERSION, version) or arch not in ("any", "x86_64"):
        raise ValueError(f"Invalid package name, version or architecture: {row!r}")
    return name, (version, arch)


def inventory(rows):
    if not isinstance(rows, list):
        raise ValueError("Package inventory must be a list.")
    result = {}
    for row in rows:
        shape(row, ("name", "version", "arch"), "package identity")
        name, value = identity(row)
        if name in result:
            raise ValueError(f"{name} is listed more than once.")
        result[name] = value
    return result


def expected(lock, selected, *, ahead=None, lock_sha256=None):
    """Accept ahead only as a separately authenticated profile from the caller."""
    if not isinstance(lock, dict) or lock.get("format") != "bros-fixed-release-oz5-v1":
        raise ValueError("This is not a supported factory package lock.")
    if (not isinstance(selected, list) or not all(isinstance(group, str) for group in selected)
            or set(selected) - GROUPS or len(selected) != len(set(selected))):
        raise ValueError("Select each factory profile at most once: NVIDIA, Steam or Welcome.")
    if lock.get("replacement") != {"remove": "noctalia", "add": "bros-qoopa"}:
        raise ValueError("Only the Noctalia to BrOS Qoopa replacement is authorized.")
    result = {}
    groups = lock.get("groups")
    if not isinstance(lock.get("packages"), dict):
        raise ValueError("Invalid lock package evidence.")
    shape(groups, GROUPS | {"base"}, "factory groups")
    for group in ["base", *sorted(selected)]:
        if not isinstance(groups[group], dict):
            raise ValueError(f"Invalid {group} package mapping.")
        for name, digest in groups[group].items():
            row = lock["packages"].get(digest) if match(SHA, digest) else None
            actual_name, value = identity(row)
            if actual_name != name or digest != row.get("sha256") or result.setdefault(name, value) != value:
                raise ValueError(f"Conflicting factory evidence for {name}.")
    if "noctalia" not in result or "bros-qoopa" in result:
        raise ValueError("The factory inventory has an invalid shell selection.")

    def preserve(records):
        if not isinstance(records, dict):
            raise ValueError("Invalid preserved package records.")
        for name, row in records.items():
            shape(row, ("name", "version", "arch", "reason"), "preserved package")
            actual_name, value = identity(row)
            if (name != actual_name or name in result or name == "bros-qoopa"
                    or not isinstance(row["reason"], str) or not row["reason"].strip()):
                raise ValueError(f"Invalid preserved package: {name}")
            result[name] = value

    preserve(lock.get("preserve"))
    if ahead is not None:
        shape(ahead, ("format", "lock_sha256", "selected", "qualification", "versions", "preserve"),
              "separately authenticated predecessor profile")
        if (ahead["format"] != "bros-fixed-release-predecessor-v1" or
                not match(SHA, lock_sha256) or ahead["lock_sha256"] != lock_sha256
                or ahead["selected"] != sorted(selected) or not match(SHA, ahead["qualification"])):
            raise ValueError("The authenticated predecessor profile does not qualify this lock and selection.")
        if not isinstance(ahead["versions"], list):
            raise ValueError("Invalid separately qualified version list.")
        seen = set()
        for row in ahead["versions"]:
            shape(row, ("name", "version", "arch", "sha256"), "qualified package version")
            name, value = identity(row)
            if (name in seen or name not in result or name == "noctalia"
                    or value[1] != result[name][1] or value == result[name] or not match(SHA, row["sha256"])):
                raise ValueError(f"Invalid separately qualified version of {name}.")
            comparison = subprocess.run(["vercmp", value[0], result[name][0]],
                                        capture_output=True, text=True, check=True)
            if comparison.stdout.strip() != "1":
                raise ValueError(f"The separately qualified version of {name} must be newer.")
            seen.add(name)
            result[name] = value
        preserve(ahead["preserve"])
    return result


def package_differences(wanted, actual):
    """Return the tested and installed identity for each differing package."""
    return [(name, wanted.get(name), actual.get(name))
            for name in sorted(wanted.keys() | actual.keys())
            if wanted.get(name) != actual.get(name)]


def mismatches(wanted, actual):
    """Compare complete sets and return human-readable, stable diagnostics."""
    errors = []
    for name, tested, installed in package_differences(wanted, actual):
        if tested is None:
            errors.append(f"{name} {installed[0]} is installed outside the approved profile.")
        elif installed is None:
            errors.append(f"{name} is missing. The approved version is {tested[0]} ({tested[1]}).")
        else:
            version, arch = installed
            approved, approved_arch = tested
            errors.append(f"{name} is {version} ({arch}). The approved version is {approved} ({approved_arch}).")
    return errors


class ProfileMismatch(ValueError):
    def __init__(self, differences):
        self.differences = differences
        super().__init__(f"{len(differences)} installed packages differ from the tested BrOS package set.")


def compare(lock, selected, installed, qoopa, *, planned=None, ahead=None, lock_sha256=None):
    """Return diagnostics and the exact final set. Never use a plan with diagnostics."""
    before = expected(lock, selected, ahead=ahead, lock_sha256=lock_sha256)
    shape(qoopa, ("name", "version", "arch", "sha256"), "authenticated Qoopa artifact")
    name, value = identity(qoopa)
    if name != "bros-qoopa" or not match(SHA, qoopa["sha256"]):
        raise ValueError("The authenticated artifact must be BrOS Qoopa.")
    after = dict(before)
    del after["noctalia"]
    after[name] = value
    actual = inventory(installed)
    if actual == after:
        if planned is None or inventory(planned) == after:
            return [], after
        return ["The replacement is already installed. A retry must leave every package unchanged.",
                *mismatches(after, inventory(planned))], after
    errors = mismatches(before, actual)
    if not errors and planned is not None:
        errors = [f"Transaction would change the approved package set. {error}"
                  for error in mismatches(after, inventory(planned))]
    return errors, after


def check_transaction(lock, selected, installed, qoopa, planned, additions, removals,
                      *, ahead=None, lock_sha256=None):
    """Check the solver's complete projection and the concrete transaction inputs."""
    errors, after = compare(lock, selected, installed, qoopa, planned=planned,
                            ahead=ahead, lock_sha256=lock_sha256)
    if errors:
        return errors
    if planned is None:
        return ["The solver must supply its complete final package set."]
    if inventory(installed) == after:
        return [] if additions == [] and removals == [] else [
            "BrOS Qoopa is already installed. The retry must have an empty transaction."]
    if additions != [qoopa] or removals != ["noctalia"]:
        return ["The transaction must remove only Noctalia and install only the approved BrOS Qoopa archive."]
    return []
