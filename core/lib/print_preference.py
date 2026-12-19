"""Own just the Print entry in the effective Hyprland portal preferences."""
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

PRINT = b"org.freedesktop.impl.portal.Print"
RULE = PRINT + b"=bros;gtk\n"
MARK = b"# BrOS Print "
SECTION = re.compile(rb"(?m)^[ \t]*\[preferred\][ \t]*\r?\n")
OWN = re.compile(rb"(?m)^" + re.escape(MARK) + rb"(existing|[a-f0-9]{64})\n" + re.escape(RULE))


def inherited(directory):
    # portals.conf(5) selects one whole file. Copy its other keys verbatim
    # when creating a desktop-specific override of a generic configuration.
    config = os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg"
    data = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    for base in [directory.parent, *config.split(":"), "/etc", home, *data.split(":"), "/usr/share"]:
        folder = Path(base) / "xdg-desktop-portal"
        if folder.is_absolute():
            for name in ("hyprland-portals.conf", "portals.conf"):
                path = folder / name
                if path.is_file():
                    return path.read_bytes()
    return None


def update(directory, remove):
    path = directory / "hyprland-portals.conf"
    if path.is_symlink() or directory.is_symlink():
        return
    original = path.read_bytes() if path.is_file() else None
    if remove:
        match = OWN.search(original or b"")
        if not match:
            return
        new = original[:match.start()] + original[match.end():]
        if sha256(new).hexdigest().encode() == match[1]:
            path.unlink()
            return
    else:
        base = original if original is not None else inherited(directory)
        if not base or re.search(rb"(?m)^[ \t]*" + re.escape(PRINT) + rb"[ \t]*=", base):
            return  # preserve an explicit user or administrator choice, including none
        section = SECTION.search(base)
        if not section or MARK in base:
            return
        stamp = b"existing" if original is not None else sha256(base).hexdigest().encode()
        i = section.end()
        new = base[:i] + MARK + stamp + b"\n" + RULE + base[i:]
    mode = stat.S_IMODE(path.stat().st_mode) if original is not None else 0o600
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as out:
        out.write(new)
        os.fchmod(out.fileno(), mode)
    tmp = Path(out.name)
    try:
        if original is None:
            os.link(tmp, path)
        elif not path.is_symlink() and path.read_bytes() == original:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    update(Path(sys.argv[1]), sys.argv[2:] == ["--uninstall"])
