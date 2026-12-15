"""Compatibility routes declared by an authenticated BrOS release."""
import json
import re


PATH = "core/update/route.json"
LIMIT = 4096
MAX_HOPS = 8
ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def signed_text(reader, commit, path, limit):
    entry = reader("ls-tree", "-lz", commit, "--", path).stdout
    if not entry:
        return None
    metadata, _, name = entry.removesuffix("\0").partition("\t")
    mode, kind, oid, size = metadata.split()
    if (name != path or mode != "100644" or kind != "blob" or not ID.fullmatch(oid)
            or not size.isascii() or not size.isdigit() or not 0 < int(size) <= limit):
        raise ValueError(f"Invalid signed release file: {path}")
    return reader("cat-file", "blob", oid, errors="strict").stdout


def declaration(text, tag, version):
    if text is None:
        return None
    try:
        route = json.loads(text)
        if (not isinstance(route, dict) or set(route) - {"minimum", "waypoint"}
                or not isinstance(route.get("minimum"), str)):
            raise ValueError
        floor = version(route["minimum"])
        if not floor or floor > version(tag):
            raise ValueError
        if "waypoint" in route:
            step = route["waypoint"]
            validate_identity(step, version)
            if not floor <= version(step["tag"]) < version(tag):
                raise ValueError
        return route
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError(f"BrOS {tag} has invalid signed update route information. Ask BrOS support.") from error


def identity(candidate):
    return {name: candidate[name] for name in ("tag", "tag_object", "commit")}


def validate_identity(step, version):
    if (not isinstance(step, dict) or set(step) != {"tag", "tag_object", "commit"}
            or not all(isinstance(value, str) for value in step.values())
            or not version(step["tag"]) or not ID.fullmatch(step["tag_object"]) or not ID.fullmatch(step["commit"])):
        raise ValueError("Invalid BrOS release identity.")


def required_waypoint(candidate, start, version):
    route = candidate.get("route")
    if not route or version(start) >= version(route["minimum"]):
        return None
    if "waypoint" in route:
        return route["waypoint"]
    raise ValueError(f"BrOS {candidate['tag']} needs BrOS {route['minimum']} or newer. "
                     f"Install {route['minimum']} with bro update --to {route['minimum']}, "
                     "or use an update drive for that release, then try again.")


def path_to(final, start, version, lookup):
    """Follow only the exact waypoint objects selected by the signed targets."""
    path = [final]
    while step := required_waypoint(path[-1], start, version):
        if len(path) >= MAX_HOPS:
            raise ValueError("This BrOS update route is too long. Ask BrOS support for an intermediate release.")
        candidate = lookup(step)
        if identity(candidate) != step:
            raise ValueError(f"BrOS {step['tag']} differs from the signed waypoint. "
                             "Get the update and its waypoint from the same BrOS source.")
        if not candidate.get("route"):
            raise ValueError(f"BrOS {step['tag']} cannot continue an update route. "
                             f"Install it with bro update --to {step['tag']}, then run bro update again.")
        path.append(candidate)
    return list(reversed(path))
