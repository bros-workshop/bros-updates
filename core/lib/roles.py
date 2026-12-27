#!/usr/bin/env python3
"""Name-agnostic package identity: which package currently fills a role.

Stdlib only; imports nothing from fixed_release*, so the signed apply code,
update.py, spot.py and root runtime can all import it.  It reads the pacman
local database directly (<root>/var/lib/pacman/local/*/desc) and never runs
pacman.

A role counts a package only if its name is in names(role): the stock package
or a listed house package.  A house package must also provide the role's
provides name (bare or versioned).  Anything else that provides the name (an
AUR hyprland-git, say) is not a candidate, so the answer is None.

If stock and a valid house package are both installed (only possible mid-swap),
the house package wins: it is the newer intent, and it matches the shell-side
"house name first" query.  Stock is the fallback when the house package does
not provide the role.

Test override: HYPRBRO_PACMAN_ROOT names a fixture root used instead of "/" for
callers that pass no root.  It is honored only when HYPRBRO_TEST_SANDBOX is set
and the fixture lies inside that sandbox; otherwise it is ignored.

CLI: python3 roles.py [--root DIR] provider ROLE
     prints name<TAB>version<TAB>provided; exit 1 if none, 2 on bad usage.
"""
import os
import sys
from collections import namedtuple
from pathlib import Path

Role = namedtuple("Role", "provides stock houses")
Provider = namedtuple("Provider", "role name version provided house")

ROLES = {
    "compositor": Role("hyprland", "hyprland", ("bros-halfpipe",)),
    "bootloader": Role("limine", "limine", ("bros-limine",)),
    "shell": Role("noctalia", "noctalia", ("bros-qoopa",)),
    "toolkit": Role("quickshell", "quickshell", ("bros-quickshell",)),
    "greeter": Role("sddm", "sddm", ("bros-sign-in",)),
}

_DB = "var/lib/pacman/local"


def names(role):
    """Stock name first, then house names."""
    r = ROLES[role]
    return (r.stock,) + tuple(r.houses)


def role_of(name):
    for role in ROLES:
        if name in names(role):
            return role
    return None


def upstream(version):
    """'2:0.57.2-2' -> '0.57.2' (epoch and pkgrel removed)."""
    v = str(version).strip()
    if ":" in v:
        v = v.split(":", 1)[1]
    if "-" in v:
        v = v.rsplit("-", 1)[0]
    return v


def protected_names():
    return frozenset(n for role in ROLES for n in names(role))


def _provided_version(provides, name):
    """None if `name` is not provided; "" if provided unversioned; else the version."""
    for item in provides:
        item = item.strip()
        if item == name:
            return ""
        if item.startswith(name + "="):
            return item[len(name) + 1:].strip()
    return None


def resolve(role, packages):
    """Pure.  packages = {name: (version, provides_tuple)}.  Provider or None."""
    r = ROLES[role]
    for name in tuple(r.houses) + (r.stock,):
        if name not in packages:
            continue
        version, provides = packages[name][0], packages[name][1]
        if not version:
            continue
        house = name != r.stock
        pv = _provided_version(provides, r.provides)
        if house and pv is None:
            continue
        # Stock provides its own name implicitly; an unversioned provide falls back to its own version.
        return Provider(role, name, version, pv or version, house)
    return None


def _parse_desc(text):
    out, key = {}, None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("%") and line.endswith("%") and len(line) > 2:
            key = line[1:-1]
            out.setdefault(key, [])
        elif line and key is not None:
            out[key].append(line)
    return out


def installed(root=None):
    """{name: (version, provides_tuple)} from the local DB; {} if absent or unreadable."""
    base = Path(default_root() if root is None else root) / _DB
    pkgs = {}
    try:
        entries = sorted(base.iterdir())
    except OSError:
        return pkgs
    for entry in entries:
        try:
            fields = _parse_desc((entry / "desc").read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        name, version = fields.get("NAME", []), fields.get("VERSION", [])
        if len(name) != 1 or len(version) != 1:
            continue  # malformed: skip rather than guess
        pkgs[name[0]] = (version[0], tuple(fields.get("PROVIDES", [])))
    return pkgs


def default_root():
    """"/" on a real machine; a fixture root only under a valid test sandbox."""
    override = os.environ.get("HYPRBRO_PACMAN_ROOT", "")
    sandbox = os.environ.get("HYPRBRO_TEST_SANDBOX", "")
    if override and sandbox and override.startswith("/") and sandbox.startswith("/"):
        real, box = os.path.realpath(override), os.path.realpath(sandbox)
        if real == box or real.startswith(box.rstrip("/") + "/"):
            return Path(real)
    return Path("/")


def provider(role, *, root=None):
    return resolve(role, installed(default_root() if root is None else root))


def in_inventory(role, inv):
    """For {name: (version, arch)} inventories: (name, value) of the provider, house first, or None.
    No provides data exists here, so a house name present is taken as filling the role."""
    for name in tuple(ROLES[role].houses) + (ROLES[role].stock,):
        if name in inv:
            return name, inv[name]
    return None


def main(argv):
    args = list(argv)
    root = Path("/")
    if args[:1] == ["--root"] and len(args) >= 2:
        root, args = Path(args[1]), args[2:]
    if args[:1] == ["versions"]:
        # Pin asks about the whole lock together. Resolve every role against one inventory.
        packages = installed(root)
        for name in args[1:]:
            role = role_of(name)
            if role:
                found = resolve(role, packages)
                version = found.provided if found else ""
            else:
                version = packages.get(name, ("", ()))[0]
            print(name, upstream(version) or "—")
        return 0
    if len(args) != 2 or args[0] != "provider" or args[1] not in ROLES:
        sys.stderr.write("usage: roles.py [--root DIR] provider {%s}\n" % "|".join(ROLES))
        return 2
    p = provider(args[1], root=root)
    if p is None:
        return 1
    print("%s\t%s\t%s" % (p.name, p.version, p.provided))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
