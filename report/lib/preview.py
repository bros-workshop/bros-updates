"""Collect and render the local, allowlisted BrOS support report."""

from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import selectors
import signal
import socket
import stat
import subprocess
import time
from uuid import UUID

import sound_chip

ROOT = Path(__file__).resolve().parents[2]
COMPONENTS = frozenset("""
    arcade boombox bouncer core dictionary drip dropin fit fluid kickflip lift
    lingo longboard pacer peaceout rain report roam send showoff studio topshelf
    welcome zone
""".split())
DECKS = frozenset("hyperborea business golden-era hackerman hellfire vaporwave zalgo gamergirl totality abracadabro moonshine".split()) | frozenset(
    "brain-freeze root-access sunset-cruise".split())  # ids before the rename: older releases still report them
LEVELS = frozenset(("full-send", "chill", "locked-in"))
CHECKS = COMPONENTS | frozenset("""
    available bail config encryption executable guard install loader os pacman-hook
    pin plugins qt rig secure-boot session-path shortcuts
""".split())
STATUSES = frozenset(("ok", "degraded", "broken"))
VENDORS = frozenset("amd intel nvidia displaylink virtio vmware qxl aspeed unknown".split())
DRIVERS = frozenset("amdgpu radeon i915 xe nvidia nouveau evdi virtio_gpu vmwgfx qxl ast".split())
MODULES = frozenset("""
    Hyprland hyprland noctalia quickshell cursor-fluid hyprbro-zone hyprbro-bouncer
    libc.so.6 libstdc++.so.6 libgcc_s.so.1 libwayland-server.so.0
    libaquamarine.so libhyprutils.so libhyprlang.so libhyprgraphics.so
    hypr-drip.so hypr-kickflip.so hypr-pacer.so
""".split())
COMMON_SYMBOLS = {
    "abort": "abort", "raise": "raise", "gsignal": "gsignal", "pthread_kill": "pthread_kill",
    "main": "main", "_start": "_start", "__libc_start_main": "__libc_start_main",
    "__libc_start_call_main": "__libc_start_call_main", "_Z12getBacktracev": "getBacktrace",
    "_ZN13CrashReporter18createAndSaveCrashEi": "CrashReporter::createAndSaveCrash",
}
PACKAGE_NAMES = frozenset(("hyprland", "hyprland-git", "bros-qoopa", "noctalia", "noctalia-git"))
PACKAGE_VERSION = r"v?[0-9]{1,5}(?:\.[0-9]{1,5}){1,4}(?:-rc[0-9]{1,3})?(?:-[0-9]{1,4}(?:\.[0-9]{1,4})?)?"
BUILD_ID = r"(?:[0-9a-fA-F]{16}|[0-9a-fA-F]{32}|[0-9a-fA-F]{40}|[0-9a-fA-F]{64})"
REL_OFFSET = r"0x[0-9a-fA-F]{1,8}"
SYMBOL_NAME = r"[A-Za-z_][A-Za-z0-9_.$:]{0,159}"
JOURNAL_FRAME = re.compile(
    rf"\s*#([0-9]{{1,3}})\s+0x[0-9a-fA-F]+\s+(.+?)\s+\((\S+)\s+\+\s+({REL_OFFSET})\)\s*")
NATIVE_FRAME = re.compile(
    rf"\s*(?:#([0-9]{{1,3}})|\[([0-9]{{1,3}})\])\s*\|\s*(\S+?)"
    rf"\(([^+()]*)\+({REL_OFFSET})\)(?:\s+\[0x[0-9a-fA-F]+\])?\s*")
MODULE_NOTE = re.compile(
    rf"\s*Module (\S+) (?:with build-id:? |[Bb]uild ID: )({BUILD_ID})\.?\s*")

PROCESSES = ("Hyprland", "hyprland", "noctalia", "cursor-fluid", "hyprbro-zone", "hyprbro-bouncer")
UNITS = (
    "hyprbro-bouncer-watch.service", "hyprbro-fit-icons.service", "hyprbro-fit-launchers.service",
    "hyprbro-sendd.service", "hyprbro-update.service", "hyprbro-workbench.service",
    "hyprbro-zone.service", "noctalia.service",
)
LINGO_ERRORS = frozenset("""
    ImportError ModuleNotFoundError OSError FileNotFoundError PermissionError TimeoutError
    ValueError JSONDecodeError KeyError TypeError AttributeError RuntimeError
""".split())
CRASH_AGE = 7 * 24 * 60 * 60
CRASH_LIMIT = 5
FRAME_LIMIT = 12
READ_LIMIT = 512 * 1024


def _read(path, limit=READ_LIMIT):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return b""
            data = stream.read(limit + 1)
    except OSError:
        return b""
    return data if len(data) <= limit else b""


def _json(data, default=None):
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        return default


def _object(value):
    return value if isinstance(value, dict) else {}


def _rows(value, limit):
    return value[:limit] if isinstance(value, list) else []


def _enum(value, allowed):
    return value if isinstance(value, str) and value in allowed else None


def _match(value, pattern):
    return value if isinstance(value, str) and re.fullmatch(pattern, value, re.ASCII) else None


def _integer(value, low, high):
    return value if type(value) is int and low <= value <= high else None


def _number(value, low, high):
    return round(value, 1) if type(value) in (int, float) and low <= value <= high else None


def _value(path):
    return _read(path, 256).decode("utf-8", "replace").strip()


def _capture(argv, *, seconds=4, limit=READ_LIMIT, env=None):
    """Cap probe time and stdout without running shell commands or collecting stderr."""
    deadline = time.monotonic() + seconds
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, start_new_session=True, env=env)
    except OSError:
        return b""
    result = bytearray()
    try:
        with proc.stdout, selectors.DefaultSelector() as ready:
            ready.register(proc.stdout, selectors.EVENT_READ)
            while len(result) <= limit:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not ready.select(remaining):
                    break
                block = os.read(proc.stdout.fileno(), 8192)
                if not block:
                    proc.wait(timeout=max(0, deadline - time.monotonic()))
                    return bytes(result)
                result.extend(block)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait()
    return b""


def _directories():
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    state = Path(os.environ.get("XDG_STATE_HOME") or home / ".local/state")
    cache = Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache")
    return (Path(os.environ.get("HYPRBRO_CONFIG") or config / "hyprbro"),
            Path(os.environ.get("HYPRBRO_STATE") or state / "hyprbro"), cache)


def _activation():
    lib = Path(os.environ.get("HYPRBRO_LIB") or Path.home() / ".local/lib/hyprbro")
    current = lib / "release/current"
    try:
        if not current.is_symlink() or current.resolve(strict=True) != ROOT:
            return None
        return datetime.fromtimestamp(current.lstat().st_mtime, timezone.utc).date().isoformat()
    except (OSError, RuntimeError, OverflowError, ValueError):
        return None


def _release(config, state):
    version = _value(ROOT / "VERSION").split(maxsplit=1)
    version = _match(version[0], r"[0-9]{4}\.[0-9]{1,2}\.[0-9]{1,6}") if version else None
    marker = _read(ROOT / ".hyprbro-release", 4096).decode("utf-8", "replace")
    commit = re.search(r"^commit=(?:tree-)?([0-9a-f]{12,64})$", marker, re.MULTILINE)
    revision = commit[1][:12] if commit else _match(
        _capture(["git", "-C", str(ROOT), "rev-parse", "--verify", "HEAD"], seconds=2)
        .decode("ascii", "replace").strip(), r"[0-9a-f]{40}|[0-9a-f]{64}")
    updates = _object(_json(_read(config / "updates/config.json")))
    deck = _value(state / "longboard/current")
    if not deck:
        path = Path(os.environ.get("HYPRBRO_DECK") or state / "deck.json")
        deck = _object(_json(_read(path))).get("name")
    return {"version": version, "revision": revision[:12] if revision else None,
            "activated_utc": _activation(),
            "channel": _enum(updates.get("channel", "stable"), {"stable", "edge"}),
            "deck": _enum(deck, DECKS) or ("custom" if isinstance(deck, str) and deck else None),
            "send": _enum(_value(state / "send"), LEVELS)}


def _hardware(config):
    path = Path(os.environ.get("HYPRBRO_RIG") or config / "rig.json")
    rig = _object(_json(_read(path)))
    cpu = _object(rig.get("cpu"))
    # Keep public model syntax only. In particular, OEM labels and arbitrary model text stay local.
    model = _match(cpu.get("model"), r"(?:"
                   r"(?:[0-9]{2}(?:st|nd|rd|th) Gen )?Intel(?:\(R\))? "
                   r"(?:Core(?:\(TM\))? (?:Ultra )?(?:i[3579][- ]?|[3579] )?[0-9]{3,5}(?:[A-Z]{1,3}[0-9]?)?|"
                   r"(?:Pentium|Celeron)(?:\(R\)|\(TM\))? [A-Z]?[0-9]{3,5}[A-Z]?|"
                   r"Xeon(?:\(R\))?(?: CPU)? [A-Z0-9]{1,6}(?:[- ][0-9]{3,5}[A-Z0-9]{0,3})?)"
                   r"(?: CPU)?(?: @ [0-9]{1,2}\.[0-9]{1,2}GHz)?"
                   r"|AMD (?:Ryzen(?: Threadripper)?|EPYC)(?: [3579])?(?: PRO)? [0-9]{3,5}[A-Z0-9]{0,4}"
                   r"(?: [0-9]{1,3}-Core Processor| with Radeon Graphics)?)")
    gpus = []
    for item in _rows(rig.get("gpus"), 8):
        gpu = _object(item)
        entry = {"vendor": _enum(gpu.get("vendor"), VENDORS),
                 "device_id": _match(gpu.get("device_id"), r"0x[0-9a-f]{4}"),
                 "driver": _enum(gpu.get("driver"), DRIVERS),
                 "kind": _enum(gpu.get("kind"), {"integrated", "discrete", "virtual", "displaylink", "unknown"}),
                 "vram_mib": _integer(gpu.get("vram_mib"), 1, 1048576)}
        if any(value is not None for value in entry.values()):
            gpus.append(entry)
    panels = []
    for item in _rows(rig.get("monitors"), 12):
        panel = _object(item)
        if type(panel.get("internal")) is bool:
            panels.append({"internal": panel["internal"],
                           "mode": _match(panel.get("preferred_mode"), r"[0-9]{3,5}x[0-9]{3,5}"),
                           "refresh_hz": _number(panel.get("refresh_hz"), 10, 1000)})
    disks = []
    devices = _object(_json(_capture(["lsblk", "--json", "--bytes", "--nodeps",
                                     "--output", "KNAME,TYPE,SIZE,ROTA,TRAN"])))
    for item in _rows(devices.get("blockdevices"), 16):
        disk = _object(item)
        if _match(disk.get("kname"), r"(?:ram|zram)[0-9]+"):
            continue
        size = _integer(disk.get("size"), 1, 10**17)
        if disk.get("type") == "disk" and size is not None:
            rotational = disk.get("rota")
            disks.append({"size_gib": round(size / 2**30, 1),
                          "rotational": rotational if type(rotational) is bool else None,
                          "transport": _enum(disk.get("tran"), {"ata", "sata", "sas", "nvme", "usb",
                                                              "scsi", "virtio", "mmc"})})
    return {"cpu": {"model": model, "vendor": _enum(cpu.get("vendor"), {"GenuineIntel", "AuthenticAMD"}),
                    "threads": _integer(cpu.get("threads"), 1, 65536)},
            "ram_mib": _integer(_object(rig.get("memory")).get("total_mib"), 1, 2**31),
            "gpus": gpus, "panels": panels, "disks": disks, "sound": sound_chip.read(_capture)}


def _installed(state):
    registry = state / "installed"
    if registry.is_dir():
        return [name for name in sorted(COMPONENTS) if (registry / name).is_file()]
    legacy = _object(_json(_read(state / "installed.json"))).get("components")
    return sorted(set(legacy.split()) & COMPONENTS) if isinstance(legacy, str) else []


def _doctor(state):
    # The first invocation on legacy installs can migrate the registry. Preview is read-only.
    if not (state / "installed").is_dir() and (state / "installed.json").exists():
        return {"status": "unavailable", "checks": []}
    result = _object(_json(_capture([str(ROOT / "bin/bro"), "doctor", "--json"], seconds=12)))
    checks = set()
    for item in _rows(result.get("checks"), 128):
        check = _object(item)
        name = _enum(check.get("name"), CHECKS)
        status = _enum(check.get("status"), STATUSES)
        if name and status:
            checks.add((name, status))
    return {"status": _enum(result.get("status"), STATUSES) or "unavailable",
            "checks": [{"name": name, "status": status} for name, status in sorted(checks)]}


def _misses(state):
    catalog = _json(_read(ROOT / "lingo/catalog/rescue.json"), [])
    commands = set()
    for item in _rows(catalog, 10000):
        if not isinstance(item, list) or not item or not isinstance(item[0], list):
            continue
        words = item[0]
        if words and len(words) <= 16 and all(_match(word, r"[a-z][a-z_.-]{0,31}") for word in words):
            commands.add(" ".join(words))
    # An account or host can have the same spelling as a catalog word.
    private_words = {socket.gethostname().casefold().split(".")[0], Path.home().name.casefold()}
    private_words.update(os.environ.get(key, "").casefold() for key in ("USER", "LOGNAME"))
    commands = {command for command in commands if private_words.isdisjoint(command.split())}
    counts = Counter()
    for line in _read(state / "lingo/misses.jsonl").splitlines()[-200:]:
        item = _object(_json(line))
        kind = _enum(item.get("kind"), {"command", "sentence"})
        if not kind:
            continue
        # Recognize a complete public command. A private operand that happens to be a
        # command elsewhere must not be pulled out of its original position.
        typed = _enum(item.get("typed"), commands)
        suggested = _enum(item.get("suggested"), commands)
        if typed or suggested:
            counts[kind, typed, suggested] += 1
    ordered = sorted(counts.items(), key=lambda item: (-item[1], tuple(part or "" for part in item[0])))
    return [{"kind": kind, "typed": typed, "suggested": suggested, "count": count}
            for (kind, typed, suggested), count in ordered[:20]]


def _module(value):
    name = Path(value).name
    if name in MODULES:
        return name
    for stem in ("libaquamarine", "libhyprutils", "libhyprlang", "libhyprgraphics"):
        if re.fullmatch(re.escape(stem) + r"\.so(?:\.[0-9]{1,4}){1,3}", name):
            return stem + ".so"
    plugin = re.fullmatch(r"(hypr-(?:drip|kickflip|pacer))-[0-9a-f]{7,64}\.so", name)
    return plugin[1] + ".so" if plugin else None


def _installed_elf(module):
    if module.startswith("hypr-") and module.endswith(".so"):
        component = module.removeprefix("hypr-").removesuffix(".so")
        directory = Path(os.environ.get("HYPRBRO_LIB") or Path.home() / ".local/lib/hyprbro") / component
        name = _value(directory / "current")
        if _module(name) == module and re.fullmatch(r"[A-Za-z0-9.-]{1,120}", name):
            return directory / name
        return None
    if module == "hyprland":
        module = "Hyprland"
    if ".so" in module:
        return Path("/usr/lib") / module
    if module in ("Hyprland", "noctalia", "quickshell", "cursor-fluid"):
        return Path("/usr/bin") / module
    return None


def _elf_tools():
    # Only inspect binaries selected by the fixed module list. Never open a filename from a crash report.
    env = dict(os.environ, DEBUGINFOD_URLS="", LC_ALL="C")

    @lru_cache(maxsize=32)
    def build_id(module):
        path = _installed_elf(module)
        if path is None or not path.is_file():
            return None
        notes = _capture(["readelf", "--notes", "--", str(path)], seconds=2, env=env)
        match = re.search(rb"^[ \t]*Build ID: ([0-9a-fA-F]+)[ \t]*$", notes, re.MULTILINE)
        value = _match(match[1].decode("ascii"), BUILD_ID) if match else None
        return value.lower() if value else None

    @lru_cache(maxsize=16)
    def symbols(module):
        path = _installed_elf(module)
        if path is None or not path.is_file():
            return frozenset()
        output = _capture(["nm", "--dynamic", "--defined-only", "--", str(path)],
                          seconds=2, limit=8 * 1024 * 1024, env=env)
        return frozenset(match[1].partition("@")[0]
                         for line in output.decode("ascii", "replace").splitlines()
                         if (match := re.fullmatch(r"[0-9a-fA-F]+\s+[TtWwiI]\s+(\S+)", line)))

    return build_id, symbols


def _safe_symbol(symbol, module, symbols):
    if symbol in COMMON_SYMBOLS:
        return COMMON_SYMBOLS[symbol]
    if not _match(symbol, SYMBOL_NAME):
        return None
    return symbol if symbol in symbols(module) else None


def _frames(text, build_id, symbols, package_notes=None):
    # systemd can emit build-ID notes before or after stack lines.
    lines = text.splitlines()
    crash_ids = {}
    for line in lines:
        match = MODULE_NOTE.fullmatch(line)
        if match and (module := _module(match[1])):
            crash_ids[module] = match[2].lower()
    for name, metadata in _object(package_notes).items():
        module = _module(name)
        note = _object(metadata)
        identifier = _match(note.get("buildId") or note.get("build-id"), BUILD_ID)
        if module and identifier:
            crash_ids.setdefault(module, identifier.lower())

    frames = []
    previous = None
    previous_index = None
    for line in lines:
        match = JOURNAL_FRAME.fullmatch(line)
        if match:
            index, symbol, raw_module, offset = match.groups()
            symbol_offset = None
        else:
            match = NATIVE_FRAME.fullmatch(line)
            if not match:
                if line.lstrip().startswith("Stack trace of thread"):
                    previous = None
                continue
            hash_index, bracket_index, raw_module, symbol, offset = match.groups()
            index = hash_index if hash_index is not None else bracket_index
            symbol_offset = offset if symbol else None
            offset = None if symbol else offset
        index = int(index)
        module = _module(raw_module)
        if not module:
            previous = None
            continue
        crash_id = crash_ids.get(module)
        entry = {"module": module, "symbol": _safe_symbol(symbol, module, symbols),
                 "offset": hex(int(offset, 16)) if offset else None,
                 "symbol_offset": hex(int(symbol_offset, 16)) if symbol_offset else None,
                 "build_id": crash_id, "installed_build_id": None if crash_id else build_id(module)}
        if previous == entry and index == previous_index + 1:
            frames[-1]["repeat"] += 1
        else:
            if len(frames) == FRAME_LIMIT:
                break
            frames.append(entry | {"repeat": 1})
        previous = entry
        previous_index = index
    return frames


def _demangle_frames(recent):
    frames = [frame for event in recent for frame in event["frames"]]
    mangled = sorted({frame["symbol"] for frame in frames
                      if frame["symbol"] and frame["symbol"].startswith("_Z")})
    if not mangled:
        return
    output = _capture(["c++filt", "-p", "--", *mangled], seconds=2, limit=64 * 1024)
    names = output.decode("ascii", "replace").splitlines()
    if len(names) != len(mangled):
        return
    verified = {original: name for original, name in zip(mangled, names)
                if _match(name, r"[A-Za-z_][A-Za-z0-9_.$: <>,&*\[\]-]{0,159}")}
    for frame in frames:
        if frame["symbol"] in verified:
            frame["symbol"] = verified[frame["symbol"]]


def _versions(packages):
    return {"hyprland": packages.get("hyprland") or packages.get("hyprland-git"),
            "qoopa_noctalia": next((f"{name} {packages[name]}" for name in
                                   ("bros-qoopa", "noctalia", "noctalia-git") if name in packages), None)}


def _installed_versions():
    versions = {}
    data = _capture(["pacman", "-Q", *sorted(PACKAGE_NAMES)], seconds=2)
    for line in data.decode("ascii", "replace").splitlines():
        name, _, version = line.partition(" ")
        if name in PACKAGE_NAMES and _match(version, PACKAGE_VERSION):
            versions[name] = version
    return _versions(versions)


def _crash_versions(notes, process):
    notes = _object(notes)
    versions = {}
    if "name" in notes:
        # A flat descriptor refers to the crashed process's executable.
        notes = {process: notes}
    for module_name, fields in notes.items():
        module = _module(module_name)
        fields = _object(fields)
        name = _enum(fields.get("name"), PACKAGE_NAMES)
        version = _match(fields.get("version"), PACKAGE_VERSION)
        if name and version and ((module in {"Hyprland", "hyprland"} and name.startswith("hyprland"))
                                 or (module == "noctalia" and name in {"bros-qoopa", "noctalia", "noctalia-git"})):
            versions[name] = version
    return _versions(versions)


def _native_crash(text):
    header, separator, remainder = text.partition("\nBacktrace:\n")
    tag = re.search(rf"^Tag: ({PACKAGE_VERSION})$", header.split("\nSystem info:", 1)[0][:4096], re.MULTILINE)
    version = _versions({"hyprland": tag[1]} if tag else {})
    backtrace = remainder.split("\nLog tail:", 1)[0] if separator else ""
    return version, backtrace


def _day(epoch, now):
    if type(epoch) in (int, float) and now - CRASH_AGE <= epoch <= now:
        return datetime.fromtimestamp(epoch, timezone.utc).date().isoformat()
    return None


def _crashes(state, cache, machine_id):
    now = time.time()
    loader = _object(_json(_read(state / "loader.json")))
    guard = _object(loader.get("guard"))
    events = []
    for raw in _rows(guard.get("evidence"), 32):
        entry = _object(raw)
        epoch = entry.get("epoch")
        if entry.get("verdict") == "unclean" and (day := _day(epoch, now)):
            events.append((epoch, {"source": "BrOS crash guard", "date_utc": day}))
    try:
        with os.scandir(cache / "hyprland") as entries:
            for index, entry in enumerate(entries):
                if index >= 2048:
                    break
                if not re.fullmatch(r"hyprlandCrashReport[0-9]{1,10}\.txt", entry.name):
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode) and (day := _day(info.st_mtime, now)):
                    events.append((info.st_mtime, {"source": "Hyprland crash report", "date_utc": day,
                                                   "frames": [], "_path": Path(entry.path)}))
    except OSError:
        pass
    fields = "__REALTIME_TIMESTAMP,COREDUMP_UID,COREDUMP_COMM,COREDUMP_SIGNAL,COREDUMP_PACKAGE_JSON,MESSAGE"
    uid = str(os.geteuid())
    data = _capture(["journalctl", "--no-pager", "--quiet", "--since=7 days ago", "-n", "64",
                     "--output=json", "--all", "--output-fields=" + fields, "MESSAGE_ID=fc2e22bc6ee647b6b90729ab34a250b1",
                     "COREDUMP_UID=" + uid, *("COREDUMP_COMM=" + name for name in PROCESSES)], limit=4 * 1024 * 1024)
    for line in data.splitlines()[:64]:
        entry = _object(_json(line))
        if entry.get("COREDUMP_UID") != uid or entry.get("COREDUMP_COMM") not in PROCESSES:
            continue
        stamp = _match(entry.get("__REALTIME_TIMESTAMP"), r"[0-9]{15,17}")
        epoch = int(stamp) / 1_000_000 if stamp else None
        if day := _day(epoch, now):
            number = _match(entry.get("COREDUMP_SIGNAL"), r"[0-9]{1,2}")
            message = entry.get("MESSAGE")
            package_json = entry.get("COREDUMP_PACKAGE_JSON")
            packages = _json(package_json) if isinstance(package_json, str) else package_json
            events.append((epoch, {"source": "systemd coredump", "date_utc": day,
                                   "process": entry["COREDUMP_COMM"],
                                   "signal": _integer(int(number), 1, 64) if number else None,
                                   "versions_at_crash": _crash_versions(packages, entry["COREDUMP_COMM"]),
                                   "_package_notes": packages, "_message": message}))
    ranked = sorted(events, key=lambda item: item[0])
    occurrences = Counter()
    for _, entry in ranked:
        key = (entry["source"], entry["date_utc"], entry.get("process", ""))
        occurrences[key] += 1
        # Rank within a UTC day and source. This avoids hashing private timestamps,
        # PIDs or stack data, and keeps references stable when newer events are added.
        material = "/".join((UUID(machine_id).hex, *key, str(occurrences[key])))
        entry["id"] = hashlib.sha256(material.encode()).hexdigest()[:16]
    recent = []
    build_id, symbols = _elf_tools()
    installed_versions = _installed_versions() if ranked else None
    for _, entry in reversed(ranked[-CRASH_LIMIT:]):
        path = entry.pop("_path", None)
        notes = entry.pop("_package_notes", None)
        message = entry.pop("_message", None)
        if path:
            entry["versions_at_crash"], message = _native_crash(_read(path).decode("utf-8", "replace"))
        entry.setdefault("versions_at_crash", _versions({}))
        entry["versions_installed"] = installed_versions
        entry["frames"] = _frames(message, build_id, symbols, notes) if isinstance(message, str) else []
        recent.append(entry)
    _demangle_frames(recent)
    return {"guard": _enum(guard.get("decision"), {"ok", "bench", "bail"}), "recent": recent}


def _undo_failure(state):
    failure = _object(_json(_read(state / "updates/undo-failure.json", 64 * 1024)))
    if _day(failure.get("time"), time.time()):
        return failure
    return {}


def _recent_errors(state):
    now = time.time()
    counts = Counter()
    if failure := _undo_failure(state):
        # Only the explicitly requested ticket diagnostics include scrubbed
        # installer text. The automatic report has a fixed vocabulary.
        reason = _enum(failure.get("error"), LINGO_ERRORS | {"CalledProcessError", "UpdateError", "KeyboardInterrupt"})
        detail = failure.get("detail")
        if isinstance(detail, str):
            hook = re.search(r"\b([a-z]+): install hook failed", detail)
            if hook and hook[1] in COMPONENTS | {"outline", "notices", "bruddy"}:
                reason = hook[1] + " install failed"
            if "hyprland/src/plugins/PluginAPI.hpp: No such file" in detail:
                reason = "missing Hyprland plugin headers"
        counts[_day(failure["time"], now), "Update undo", reason or "other error"] += 1
    for line in _read(state / "lingo/misses.jsonl").splitlines()[-200:]:
        item = _object(_json(line))
        if item.get("kind") != "error":
            continue
        timestamp = _match(item.get("time"), r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\+00:00|Z)")
        if not timestamp:
            continue
        try:
            day = _day(datetime.fromisoformat(timestamp.replace("Z", "+00:00")).timestamp(), now)
        except (ValueError, OverflowError, OSError):
            continue
        if day:
            counts[day, "Lingo", _enum(item.get("error"), LINGO_ERRORS) or "other error"] += 1
    fields = "__REALTIME_TIMESTAMP,_SYSTEMD_USER_UNIT,PRIORITY"
    data = _capture(["journalctl", "--user", "--no-pager", "--quiet", "--since=7 days ago", "-n", "64",
                     "--output=json", "--output-fields=" + fields, "--priority=err",
                     *("_SYSTEMD_USER_UNIT=" + unit for unit in UNITS)])
    for line in data.splitlines()[:64]:
        item = _object(_json(line))
        unit = _enum(item.get("_SYSTEMD_USER_UNIT"), UNITS)
        priority = _enum(item.get("PRIORITY"), {"0", "1", "2", "3"})
        stamp = _match(item.get("__REALTIME_TIMESTAMP"), r"[0-9]{15,17}")
        day = _day(int(stamp) / 1_000_000 if stamp else None, now)
        if unit and priority and day:
            counts[day, unit, "journal error"] += 1
    return [{"date_utc": day, "source": source, "type": error, "count": count}
            for (day, source, error), count in sorted(counts.items(), reverse=True)[:12]]


def build_report(machine_id, include_name=False):
    """Return a structured report for this installation, without writing local state."""
    if not _match(machine_id, r"(?:[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})"):
        raise ValueError("Expected a random machine UUID")
    if UUID(machine_id).version != 4:
        raise ValueError("Expected a random machine UUID")
    config, state, cache = _directories()
    result = {"machine_id": machine_id, "release": _release(config, state), "hardware": _hardware(config),
              "components": _installed(state), "doctor": _doctor(state), "left_on_read": _misses(state),
              "crashes": _crashes(state, cache, machine_id), "errors": _recent_errors(state)}
    if include_name is True:
        try:
            name = _match(pwd.getpwuid(os.geteuid()).pw_name, r"[A-Za-z_][A-Za-z0-9_.-]{0,63}")
        except KeyError:
            name = None
        if name:
            result["username"] = name
    return result


def render_report(report):
    """Render the collected report exactly as the user can review and submit it."""
    def display(value):
        if value is None:
            return "unavailable"
        if type(value) is bool:
            return "yes" if value else "no"
        return str(value)

    def details(entry):
        return ", ".join(f"{key.replace('_', ' ')} {display(value)}" for key, value in entry.items())

    def listing(rows):
        return [f"- {row}" for row in rows] or ["- None available"]

    lines = ["Bro Signal report", "", f"Machine ID: {report['machine_id']}"]
    if "username" in report:
        lines.append(f"Username: {report['username']}")
    lines += ["", "Release and desktop", *listing(
        f"{'Activated UTC' if key == 'activated_utc' else key.title()}: {display(value)}" for key, value in report["release"].items())]
    hardware = report["hardware"]
    lines += ["", "Hardware", f"- CPU: {details(hardware['cpu'])}",
              f"- RAM (MiB): {display(hardware['ram_mib'])}"]
    for label, key in (("GPU", "gpus"), ("Panel", "panels"), ("Disk", "disks"), ("Sound", "sound")):
        rows = hardware[key]
        lines.extend(f"- {label}: {details(row)}" for row in rows)
        if not rows:
            lines.append(f"- {label}: unavailable")
    lines += ["", "Installed components", *listing(report["components"]), "",
              f"Doctor: {report['doctor']['status']}",
              *listing(f"{row['name']}: {row['status']}" for row in report["doctor"]["checks"]),
              "", "Left on read"]
    misses = []
    for row in report["left_on_read"]:
        typed = f"bro {row['typed']}" if row["typed"] else "private input omitted"
        suggestion = f" (suggested: bro {row['suggested']})" if row["suggested"] else ""
        misses.append(f"{row['count']} × {row['kind']}: {typed}{suggestion}")
    lines += listing(misses)
    lines += ["", "Recent crashes (past 7 days)", f"- Crash guard: {display(report['crashes']['guard'])}"]
    events = report["crashes"]["recent"]
    if not events:
        lines.append("- None available")
    for event in events:
        line = f"- {event['date_utc']} UTC · {event['source']}"
        if event.get("process"):
            line += f" · {event['process']}"
        if event.get("signal"):
            line += f" · signal {event['signal']}"
        lines.append(f"{line} · ref {event['id']}")
        for label, key in (("Hyprland", "hyprland"), ("Qoopa", "qoopa_noctalia")):
            at_crash = display(event["versions_at_crash"][key])
            installed = display(event["versions_installed"][key])
            lines.append(f"  - {label}: crash-time version {at_crash}, installed version {installed}")
        if not event["frames"]:
            lines.append("  - Stack frames: unavailable")
        for frame in event["frames"]:
            function = f" ({frame['symbol']})" if frame["symbol"] else " (function unavailable)"
            repeat = f" × {frame['repeat']}" if frame["repeat"] > 1 else ""
            offset = f"module offset {display(frame['offset'])}"
            if frame["symbol_offset"]:
                offset += f", function offset {frame['symbol_offset']}"
            lines.append(f"  - {frame['module']}{function}{repeat} · {offset}"
                         f" · crash-time build ID {display(frame['build_id'])}"
                         f" · installed build ID {display(frame['installed_build_id'])}")
    lines += ["", "Recent BrOS errors (past 7 days)", *listing(
        f"{row['date_utc']} UTC · {row['source']} · {row['type']} × {row['count']}"
        for row in report["errors"])]
    return "\n".join(lines) + "\n"
