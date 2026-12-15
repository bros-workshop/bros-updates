"""Build a Limine trial entry from the running BrOS kernel entry."""

import re


HEADER = re.compile(r"[ \t]*(/+)(\+?)([^\r\n]+)")
VERSION = re.compile(r"[ \t]*comment:[ \t]*Kernel version:[ \t]*(.+?)[ \t]*", re.IGNORECASE)
CMDLINE = re.compile(r"[ \t]*cmdline:[ \t]*(.+?)[ \t]*", re.IGNORECASE)
ROOT = re.compile(r"(?<!\S)rootflags=([^\s]+)")
SUBVOLUME = re.compile(r"/?[@a-zA-Z0-9_./-]+")
TRIAL_NAME = "BrOS Do Over trial"


def check_subvolume(path):
    if not isinstance(path, str) or not SUBVOLUME.fullmatch(path) or any(
            part in ("", "..", ".") for part in path.lstrip("/").split("/")):
        raise ValueError("Do Over cannot identify that Btrfs boot path.")
    return path.lstrip("/")


def with_root(cmdline, before, after):
    matches = list(ROOT.finditer(cmdline))
    if len(matches) != 1:
        raise ValueError("The boot entry has no single Btrfs root selector.")
    entry = matches[0]
    options = entry[1].split(",")
    selectors = [index for index, option in enumerate(options) if option.startswith(("subvol=", "subvolid="))]
    if len(selectors) != 1:
        raise ValueError("The boot entry has an ambiguous Btrfs root selector.")
    position, = selectors
    key, value = options[position].split("=", 1)
    if key != "subvol" or check_subvolume(value) != before:
        raise ValueError("The boot entry does not match the running root path.")
    options[position] = "subvol=/" + after
    return cmdline[:entry.start(1)] + ",".join(options) + cmdline[entry.end(1):]


def trial_entry(data, kernel, base, trial):
    """Return a separate, unsigned trial entry plus the known-good Limine path."""
    base, trial = map(check_subvolume, (base, trial))
    if base == trial:
        raise ValueError("The trial must use a different root subvolume.")
    parents = []
    entries = []
    for line in data.splitlines():
        header = HEADER.fullmatch(line)
        if header:
            depth, _, title = header.groups()
            level = len(depth)
            if level > len(parents) + 1:
                raise ValueError("The boot entry depth is invalid.")
            parents[level - 1:] = [title.strip()]
            entries.append((tuple(parents), []))
        elif entries:
            entries[-1][1].append(line)
    if any(path == (TRIAL_NAME,) for path, _ in entries):
        raise ValueError("A Do Over trial entry already exists.")
    candidates = []
    for path, body in entries:
        if len(path) != 2 or not any(line.strip().casefold() == "protocol: linux" for line in body):
            continue
        if not any(match and match[1] == kernel for match in map(VERSION.fullmatch, body)):
            continue
        cmdlines = [match for match in map(CMDLINE.fullmatch, body) if match]
        if len(cmdlines) != 1:
            continue
        try:
            args = with_root(cmdlines[0][1], base, trial)
        except ValueError:
            continue
        escaped = "/".join(re.sub(r"([/\\#])", r"\\\1", part) for part in path)
        options = [line.strip() for line in body if line.strip() and not line.lstrip().startswith("#")
                   and not CMDLINE.fullmatch(line)]
        candidates.append((escaped, "\n".join(["/" + TRIAL_NAME, *options, "cmdline: " + args]) + "\n"))
    if len(candidates) != 1:
        raise ValueError("Do Over could not find a unique running BrOS kernel entry.")
    return candidates[0]


def trial_fstab(data, base, trial):
    """Change only the temporary root's own fstab selector."""
    base, trial = map(check_subvolume, (base, trial))
    lines = data.splitlines(keepends=True)
    entries = []
    for index, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            continue
        fields = list(re.finditer(r"\S+", line))
        if len(fields) >= 4 and fields[1][0] == "/":
            entries.append((index, fields))
    if len(entries) != 1:
        raise ValueError("Do Over needs one root filesystem in fstab.")
    index, fields = entries[0]
    if fields[2][0] != "btrfs":
        raise ValueError("The trial fstab root must use Btrfs.")
    opts = fields[3]
    updated = with_root("rootflags=" + opts[0], base, trial).removeprefix("rootflags=")
    lines[index] = lines[index][:opts.start()] + updated + lines[index][opts.end():]
    return "".join(lines)
