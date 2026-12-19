"""Identify programs from launcher metadata and executable names. Never display command lines."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import shlex

from process_catalog import Program, catalog
import launchers
import words as w
from lingo import env
from lingo.env import products

ROOT = Path(__file__).resolve().parents[1]
SHELLS = {"bash", "sh", "zsh", "fish", "dash", "node", "nodejs", "perl", "ruby", "lua", "qs", "quickshell"}
KNOWN = {"noctalia": products.NAMES["desktop_bar"], "noctalia-shell": products.NAMES["desktop_bar"],
         "pipewire": "Sound Crew", "pipewire-pulse": "Sound Crew", "wireplumber": "Sound Director",
         "Hyprland": "Hyprland", "sway": "Sway", "qs": "BrOS Window Painters", "quickshell": "BrOS Window Painters"}
ROLES = {"bigbro": "investigator", "pad": "scratchpad", "topshelf": "desktop_bar",
         "lingo": "terminal", "bruddy": "desktop_pet"}
PRIVATE_TOOLS = {"crystal": "bigbro", "surface": "bruddy", "rain": "rain",
                 "presenter": "showoff", "stagehand": "showoff"}
GECKO = {"firefox", "firefox-bin", "thunderbird", "thunderbird-bin", "zen", "zen-bin", "librewolf", "waterfox"}


def lookup(*names):
    """Bare names alone cannot identify these programs, even in launcher metadata."""
    return catalog().match(*(name for name in names if name and name.casefold() not in PRIVATE_TOOLS
                             and name.casefold() != "reaper"))


def interpreter(name):
    return name in SHELLS or re.fullmatch(r"python(?:[0-9.]+)?", name)


def clean(text, limit=96):
    if not isinstance(text, str) or not text.isprintable() or len(text) > limit or "://" in text:
        return ""
    return " ".join(text.split())


@lru_cache(maxsize=1)
def launchers_by_name():
    """Use a launcher only when the alias identifies exactly one application."""
    names = {}
    for desktop, paths in launchers.scan().items():
        try:
            path = Path(paths[0])
            if not path.is_file():
                continue
            with path.open("rb") as entry:
                keys = launchers.parse(entry.read(65536))
            name = clean(keys.get("Name"))
            if not name or keys.get("Hidden") == "true" or keys.get("Type", "Application") != "Application":
                continue
            argv = shlex.split(keys.get("Exec", ""))
        except (OSError, ValueError):
            continue
        ident = desktop.removesuffix(".desktop")
        what = clean(keys.get("Comment"), 380) or clean(keys.get("GenericName"))
        app = Program(name, what, "desktop:" + ident)
        aliases = [ident, keys.get("StartupWMClass")]
        binary = os.path.basename(argv[0]) if argv else ""
        if binary not in {"bro", "env", "flatpak", "gtk-launch", "electron"} and not interpreter(binary):
            aliases.append(binary)
        for alias in filter(None, aliases):
            token = alias.casefold()
            if names.setdefault(token, app) != app:
                names[token] = None
    return names


def desktop_names():
    return {alias: entry.name if entry else None for alias, entry in launchers_by_name().items()}


@lru_cache(maxsize=80)
def component(key):
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", key):
        return None
    try:
        data = json.loads((ROOT / key / "component.json").read_text())
        title = products.NAMES[ROLES[key]] if key in ROLES else data["title"]
        if program := catalog().names.get(title) or catalog().match("bro-" + key, key):
            return program
        return Program(title, clean(data.get("description"), 380), "component:" + key)
    except (OSError, ValueError, KeyError):
        return None


def launcher(alias):
    entry = launchers_by_name().get(alias.casefold())
    if entry:
        return lookup(entry.group.removeprefix("desktop:"), entry.name) or entry


def unit_dirs(user):
    if user:
        return (env.config_home() / "systemd/user", Path("/etc/systemd/user"), Path("/usr/lib/systemd/user"))
    return (Path("/etc/systemd/system"), Path("/usr/lib/systemd/system"))


@lru_cache(maxsize=256)
def unit_program(unit, user):
    """Resolve a cgroup locally. Never run systemctl, expand a unit or follow its command."""
    if not re.fullmatch(r"[\w.@:+\\-]{1,255}\.(service|scope)", unit):
        return None
    stem = unit.rsplit(".", 1)[0]
    if stem.startswith("app-"):
        stem = re.sub(r"^app-(?:(?:flatpak|gnome|KDE|kde)-)?", "", stem)
        stem = re.sub(r"-(?:[0-9]+|[a-f0-9]{32}|[a-f0-9-]{36})$", "", stem)
    ident = stem.partition("@")[0].replace(r"\x2d", "-")
    if app := lookup(ident) or launcher(ident):
        return app
    if not unit.endswith(".service"):
        return None
    for directory in unit_dirs(user):
        path = directory / unit
        try:
            if not path.is_file():
                continue
            with path.open("rb") as handle:
                data = handle.read(16384).decode(errors="replace")
        except OSError:
            continue
        main = False
        for line in data.splitlines():
            if line.startswith("["):
                main = line.strip() == "[Unit]"
            if main and line.startswith("Description="):
                what = clean(line.partition("=")[2], 220)
                if what and "%" not in what and "/" not in what:
                    return Program(w.SERVICE, what, "unit:" + unit)
                break
        break


def unit_owner(folder):
    try:
        with (folder / "cgroup").open("rb") as handle:
            records = handle.read(4096).decode(errors="replace").splitlines()
    except OSError:
        return None
    for record in records:
        if not record.startswith(("0::/", "1:name=systemd:/")):
            continue
        # A login scope or user manager is not the owner of everything below it.
        for unit in reversed(record.split("/")):
            if unit.startswith(("user@", "session-")):
                break
            if unit.endswith((".service", ".scope")):
                return unit_program(unit, "/user.slice/" in record)


def script_program(folder, executable):
    # Look only for the interpreter's program. Inline code, document arguments,
    # URLs and anything following the script stay out of the sample and UI.
    with (folder / "cmdline").open("rb") as f:
        args = f.read(4096).decode(errors="replace").split("\0")[1:]
    for i, arg in enumerate(args):
        if arg == "-m" and i + 1 < len(args):
            module = args[i + 1]
            if re.fullmatch(r"[\w.]{1,80}", module):
                return lookup(module) or launcher(module) or Program(module, "", "module:" + module)
            return None
        if arg == "-c" and i + 2 < len(args):
            if args[i+2] in {str(env.LINGO / "lib"), str(ROOT / "lingo/lib")}:
                return component("lingo")
            if args[i+2] == str(ROOT / "send/lib"):
                return component("send")
            return None
        if arg in {"-p", "--path"} and executable in {"quickshell", "qs"}:
            continue
        if arg in {"--", "-u", "-s"} or re.fullmatch(r"-[ISBOEu]+", arg):
            continue
        if not arg or arg.startswith("-") or not arg.isprintable() or "://" in arg:
            return None
        script = Path(os.path.normpath(arg))
        # Top Shelf's installed helpers live with the Noctalia plugin outside BrOS.
        if script.parent.parts[-4:] == ("noctalia", "plugins", "topshelf", "bin"):
            return component("topshelf")
        for base in (ROOT, env.ROOT):
            if script.is_relative_to(base):
                key = script.relative_to(base).parts
                if key and (title := component(key[0])):
                    return title
        if program := lookup(script.name) or launcher(script.name):
            return program
        if not script.suffix and executable in SHELLS:
            return None
        if name := clean(script.name, 80):
            return Program(name, "", "script:" + name)
        return None


def executable_path(folder):
    try:
        return Path(os.readlink(folder / "exe").removesuffix(" (deleted)"))
    except OSError:
        return None


def browser_owner(folder, binary):
    # Names like "Isolated Web Co" are shared by mail, browser tabs and add-ons.
    # A fork server may sit between the helper and the app. Read no arguments.
    if binary in GECKO and not binary.startswith("firefox"):
        return lookup(binary)
    for depth in range(4):
        try:
            line = (folder / "stat").read_text(errors="replace")
            heading, fields = line.rsplit(")", 1)
            if depth:
                path = executable_path(folder)
                name = path.name if path else heading.partition("(")[2]
                if name in GECKO:
                    return lookup(name)
            pid = int(fields.split()[1])
            if pid <= 1:
                break
            folder = folder.parent / str(pid)
        except (OSError, ValueError, IndexError):
            break
    return lookup(binary) if binary in GECKO else None


def describe(folder, raw):
    if folder == Path("/proc") / str(os.getpid()):
        return component("bigbro")
    executable = executable_path(folder)
    binary = executable.name if executable else raw
    if executable and (owner := PRIVATE_TOOLS.get(binary)):
        if executable == (env.lib_dir() / owner / binary).resolve():
            return catalog().match(binary) or component(owner)
    if executable and binary == "reaper":
        if (executable.parent.name in {"ubuntu12_32", "ubuntu12_64"}
                and any(p.casefold() in {"steam", ".steam", "com.valvesoftware.steam"} for p in executable.parts)):
            if steam := catalog().match(binary):
                return steam
        if executable.parent.name.casefold() == "reaper":
            return launcher(binary) or Program("REAPER", w.REAPER, "app:reaper")
    if binary in {"noctalia", "noctalia-shell"}:
        return component("topshelf")
    if interpreter(binary) or interpreter(raw):
        script = None
        try:
            script = script_program(folder, binary)
        except OSError:
            pass
        if script and not script.group.startswith(("script:", "module:")):
            return script
        # A shared interpreter describes how a program starts, not which app owns it.
        if app := unit_owner(folder):
            return app
        if script:
            # The runtime can be known even when the script's job is not.
            runtime = lookup(binary)
            return Program(script.name, runtime.what, script.group) if runtime else script
    member = catalog().member(raw)
    if member and member.group == "catalog:firefox" and raw.casefold() not in GECKO:
        owner = browser_owner(folder, binary)
        if owner:
            return catalog().match(raw) if owner.group == member.group else owner
        # Without evidence of a parent these names don't establish Firefox.
        app = lookup(binary) if binary.casefold() != raw.casefold() else None
    else:
        app = lookup(binary, raw)
    if app:
        return app
    if app := launcher(binary) or launcher(raw) or unit_owner(folder):
        return app
    name = (KNOWN.get(binary) or KNOWN.get(raw) or w.HELPER_NAMES.get(binary) or w.HELPER_NAMES.get(raw))
    if name:
        return Program(name, "", "known:" + name, name in w.PLURAL_TASKS)
    if binary.startswith("python"):
        return Program(w.PYTHON_TASKS, "", "python", True)
    if raw.startswith(("kworker", "systemd-", "ksoftirqd", "rcu_", "migration/", "irq/")):
        return Program(w.SYSTEM_TASKS, "", "system", True)
    if raw[:1].isupper() and clean(raw):
        return Program(raw, "", "unlisted:" + raw)
    return Program(w.HELPERS, "", "unlisted", True)


def identify(folder, raw):
    return describe(folder, raw).name
