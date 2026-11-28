"""Read and patch the lock handoff using conf.c's literal string rules."""
from io import BytesIO
from pathlib import Path
import re
import shutil
import subprocess


PRESETS = {"loginctl lock-session": "System session locker", "hyprlock": "Hyprlock",
           "swaylock": "Swaylock"}
PREVIEWS = {"loginctl lock-session": "system", "hyprlock": "hyprlock", "swaylock": "swaylock"}


def lock_setting(text, default, replacement=None):
    # conf.c reads fgets(line, 600), strips comments outside double quotes,
    # and copies through the last quote. Backslashes have no special meaning.
    data = text.encode("utf-8", "surrogateescape")
    stream = BytesIO(data)
    section = b""
    value = default
    assignment = None
    insert = 0
    while chunk := stream.readline(599):
        start = stream.tell() - len(chunk)
        line = chunk.split(b"\0", 1)[0].strip()
        if line.startswith(b"["):
            if b"]" in line:
                section = line[1:line.index(b"]")].strip()[:31]
                if section == b"zone":
                    insert = stream.tell()
            continue
        key, eq, raw = line.partition(b"=")
        if not eq or section not in (b"", b"zone") or key.strip() != b"lock":
            continue
        quoted = False
        comment = b""
        for i, char in enumerate(raw):
            if char == ord('"'):
                quoted = not quoted
            elif char == ord("#") and not quoted:
                raw, comment = raw[:i], raw[i:]
                break
        raw = raw.strip()
        if raw.startswith(b'"'):
            end = raw.rfind(b'"', 1)
            command = raw[1:end if end >= 0 else None]
            if len(command) < 512:
                value = command.decode("utf-8", "surrogateescape")
        assignment = (start, stream.tell(), comment)
    if replacement is None or value == replacement:
        return value if replacement is None else text

    if replacement in PRESETS and not shutil.which(replacement.split()[0]):
        raise ValueError(f"{replacement.split()[0]} is not installed")
    newline = b"\r\n" if b"\r\n" in data else b"\n"
    start, end, comment = assignment or (insert, insert, b"")
    line = b'lock = "' + replacement.encode() + b'"' + newline
    if comment:
        line = comment + newline + line
    if start and data[start-1:start] != b"\n":
        line = newline + line
    updated = (data[:start] + line + data[end:]).decode("utf-8", "surrogateescape")
    if lock_setting(updated, default) != replacement:
        raise ValueError("Zone cannot represent that command in this config")
    return updated


def validate(command):
    if (not command.strip() or len(command.encode()) > 511
            or re.search(r"[\x00-\x1f\x7f]", command)):
        raise ValueError("enter a single-line locker command of 1–511 UTF-8 bytes")
    # -n parses the handoff as shell input without evaluating it.
    if subprocess.run(["/bin/sh", "-n"], input=command, text=True, capture_output=True).returncode:
        raise ValueError("the locker command has invalid shell syntax")


def choices(current, default):
    items = [(default, "Bouncer with session-lock fallback")]
    for command, label in PRESETS.items():
        if shutil.which(command.split()[0]):
            items.append((command, label))
    if current not in dict(items):
        items.append((current, "Configured command"))
    directory = Path(__file__).resolve().parents[1] / "customize" / "decisions"
    result = []
    for command, label in items:
        preview = "default" if command == default else PREVIEWS.get(command, "configured")
        result.append(dict(value=command, label=label, help=command, current=command == current,
                           image=str(directory / f"locker-{preview}.svg")))
    return result
