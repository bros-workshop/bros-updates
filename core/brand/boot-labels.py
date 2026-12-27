"""Change only generated Limine titles, and add the notes the drawn startup menu reads (docs/forks/BOOT-LINEUP.md).
Never rename an image or a kernel ID."""
import json
import os
import re
import sys
from pathlib import Path
from xml.etree import ElementTree

LABELS = {"linux-cachyos": "BrOS", "linux-cachyos-lts": "Spare BrOS"}
# Accept the previous generated title only with the matching kernel ID.
TITLES = {title: key for key, title in LABELS.items()}
TITLES["BrOS, long-term version"] = "linux-cachyos-lts"
HEADER = re.compile(r"^([ \t]*)(/+)([^/\r\n][^\r\n]*)", re.M)
# Limine remembers whichever entry started last, so one start from a snapshot
# kept every later start in that old system. BrOS starts the normal entry
# instead, as on a fresh install. The note keeps the original line for undo.
NOTE = "# BrOS starts the normal entry after a snapshot. Before: "
REMEMBER = re.compile(r"^([ \t]*remember_last_entry:[ \t]*yes[ \t]*)(\r?\n)", re.M | re.I)
FORGET = re.compile(r"^" + re.escape(NOTE) + r"([^\r\n]*)(\r?\n)remember_last_entry: no\r?\n", re.M)


# What a system or restore point is, for the drawn menu. Limine shows only the first comment of an entry, so these
# always follow another one.
COMMENT = re.compile(r"(?m)^([ \t]*)comment:[^\r\n]*(\r?\n)")
NOTES = re.compile(r"(?m)^[ \t]*comment: bros-(?:version|why)=[^\r\n]*\r?\n")
KEEP = object()  # Nothing here says which version this is yet: leave what Setup wrote.


def version(system):
    """"12.4" when the identity file and the signed update record in the same system name one release. A copy
    installed from a checkout changes only the first, and then no number is better than a wrong one."""
    try:
        conf = (system / "etc/hyprbro/bros-identity.conf").read_text()
    except OSError:
        return None
    try:
        journal = (system / "var/lib/bros-fixed-release/journal.json").read_bytes()
        phase = re.search(rb'(?m)^  "phase": "([a-z-]+)"', journal)[1]
        tag = json.loads(re.search(rb'(?ms)^  "authorization": (\{.*?^  \})', journal)[1])["tag"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    named = re.search(r"(?m)^BROS_VERSION=([0-9.]+)$", conf)
    if named is None or tag != "v" + named[1] or phase not in (b"active", b"packages-applied"):
        return None
    return short(named[1])


def short(number):
    """2026.12.4 is called 12.4."""
    match = re.fullmatch(r"20[0-9]{2}\.([0-9]{1,2}\.[0-9]{1,6})", number)
    return match and match[1]


def reason(point, number):
    """Why a restore point was made, by snapper's own record."""
    try:
        info = ElementTree.parse(point / "info.xml").getroot()
    except (OSError, ElementTree.ParseError):
        return None
    kind, said = info.findtext("type", ""), info.findtext("description", "").strip()
    marked = any(data.findtext("key") == "bros-update" for data in info.findall("userdata"))
    if marked or said.startswith(("BrOS before update", "BrOS before desktop update")):
        return "Before the update from " + number if number else "Before an update"
    if kind in ("pre", "post"):
        return "Before an app change" if kind == "pre" else "After an app change"
    # Made by hand: what the person called it.
    return said if re.fullmatch(r"[ -~]{1,40}", said) and info.findtext("cleanup", "") != "timeline" else None


def notes(root):
    """What to write for a restore point's number, or for the running system (None)."""
    def of(number):
        if number is None:
            here = version(root)
            if not (root / "etc/hyprbro/bros-identity.conf").exists():
                return short(os.environ.get("BROS_SETUP_VERSION", "")) or KEEP, None
            return here, None
        point = root / ".snapshots" / number
        here = version(point / "snapshot")
        return here, reason(point, here)
    return of


# A separate root choice is visible in both Limine menus. The drawn menu
# reserves the Linux group for the default, spare and dated restore points.
HOUSE = "House settings"
FLAG = "bros.house=1"
BEGIN = "# BrOS house start"
END = "# End BrOS house start"
BLOCK = re.compile(r"(?m)^" + BEGIN + r"\r?\n/" + HOUSE +
                   r"\r?\n  comment: Start once with house settings\r?\n(?:[ \t]+(?:protocol|path|module_path|cmdline):[^\r\n]*\r?\n){4}" +
                   END + r"\r?\n")


def supports_house(root, esp):
    """Check the package and the copies the firmware can actually start.
    At either end of an update these can be different releases. The title
    is the exact comparison string in other_system_listed's house check.
    """
    loaders = [root / "usr/share/limine/BOOTX64.EFI"]
    if (root / "usr/lib/bros-install/refresh-secure-boot").exists():
        loaders.extend(esp / "EFI" / slot / "grubx64.efi" for slot in ("BrOS", "BOOT"))
    else:
        loaders.append(esp / "EFI/limine/limine_x64.efi")
        fallback = esp / "EFI/BOOT/BOOTX64.EFI"
        if fallback.exists():
            loaders.append(fallback)
    try:
        return all(b"House settings\0" in loader.read_bytes() for loader in loaders)
    except OSError:
        return False


def house_entry(body):
    # Copy just the normal entry's boot fields. Never duplicate kernel-id,
    # machine-id or the generator's ownership comments.
    fields = [line.strip() for line in body.splitlines() if line.strip() and
              not line.strip().startswith(("#", "comment:"))]
    opts = dict(line.split(": ", 1) for line in fields if ": " in line)
    if (len(fields) != 4 or set(opts) != {"protocol", "path", "module_path", "cmdline"}
            or opts["protocol"] != "linux" or not all(opts.values())
            or ".snapshots/" in opts["cmdline"] or FLAG in opts["cmdline"].split()
            or len((opts["cmdline"] + " " + FLAG).encode()) >= 2048):
        return ""
    opts["cmdline"] += " " + FLAG
    newline = "\r\n" if body.startswith("\r\n") else "\n"
    return newline.join([BEGIN, "/" + HOUSE, "  comment: Start once with house settings",
                         *(f"  {k}: {v}" for k, v in opts.items()), END, ""])


def render(text, machine, undo, notes=lambda number: (None, None), *, allow_house=False):
    if not re.fullmatch("[a-f0-9]{32}", machine) or re.search(r"(?im)^\s*bros_(rescue|trial)", text):
        return text
    headers = list(HEADER.finditer(text))
    roots = [h for h in headers if len(h[2]) == 1]
    marker = "comment: machine-id=" + machine
    markers = list(re.finditer(r"(?m)^[ \t]*" + re.escape(marker) + r"[ \t]*\r?$", text))
    if len(markers) != 1:
        return text
    # Both the installed generator and older media put the marker next to
    # the group, but they differ on which side of its title they use.
    mark = markers[0]
    ours = [h for h in roots if h[3] in ("+BrOS", "+CachyOS") and
            (mark.end() + 1 == h.start() or text[h.end():mark.start()] in ("\n", "\r\n"))]
    if len(ours) != 1:
        return text
    changes = []
    blocks = list(BLOCK.finditer(text))
    if len(blocks) > 1 or sum(h[3] == HOUSE for h in roots) != len(blocks):
        return text
    for block in blocks:
        changes.append((block.start(), block.end(), ""))
    house = ""
    top = headers[0].start()
    found = list((FORGET if undo else REMEMBER).finditer(text, 0, top))
    if len(found) == 1:
        line, newline = found[0].groups()
        changes.append((found[0].start(), found[0].end(),
                        line + newline if undo else NOTE + line + newline + "remember_last_entry: no" + newline))
    # Limine prints the first comment. Leave the actual Kernel version
    # line untouched for Do Over and only add/remove our display comment.
    caption = re.compile(r"(?m)^([ \t]*)comment: Kernel version: ([0-9][^\s]*?)-cachyos(?:-lts)?(\r?\n)")
    path = []
    seen = set()
    siblings = set()

    def note(number, start, body, last):
        """Replace the notes in one entry's or group's own lines. `last`: the comment they follow."""
        here, why = (None, None) if undo else notes(number)
        if here is KEEP:
            return
        for old in NOTES.finditer(body):
            changes.append((start + old.start(), start + old.end(), ""))
        line = "".join(f"{last[1]}comment: bros-{name}={value}{last[2]}"
                       for name, value in (("version", here), ("why", why)) if value)
        if line:
            changes.append((start + last.end(), start + last.end(), line))

    for i, h in enumerate(headers):
        depth = len(h[2])
        if depth > len(path) + 1:
            return text
        path[depth-1:] = [h]
        if path[0] != ours[0] or depth not in (2, 3, 4):
            continue
        end = headers[i+1].start() if i+1 < len(headers) else len(text)
        body = text[h.end():end]
        if depth == 3:
            number = re.match(r"([1-9][0-9]*) ", h[3])
            others = [c for c in COMMENT.finditer(body) if not NOTES.match(c[0])]
            if path[1][3] == "Snapshots" and number and others:
                note(number[1], h.end(), body, others[-1])
            continue
        if depth == 4 and path[1][3] != "Snapshots":
            continue
        sibling = (path[-2], h[3])
        if sibling in siblings:
            return text
        siblings.add(sibling)
        ids = re.findall(r"(?m)^[ \t]*comment: kernel-id=([^\s]+)[ \t]*\r?$", body)
        if len(ids) != 1 or ids[0] not in LABELS:
            if h[3] in LABELS or h[3] in TITLES:
                return text
            continue
        key = ids[0]
        if h[3] != key and TITLES.get(h[3]) != key:
            if h[3] in LABELS or h[3] in TITLES:
                return text
            continue
        if (path[-2], key) in seen:
            return text
        seen.add((path[-2], key))
        title = key if undo else LABELS[key]
        if version := caption.search(body):
            pos = h.end() + version.start()
            line = f"{version[1]}comment: Linux {version[2]}{version[3]}"
            present = text[:pos].endswith(line)
            if undo and present:
                changes.append((pos - len(line), pos, ""))
            elif not undo and not present:
                changes.append((pos, pos, line))
        if h[3] != title:
            changes.append((h.start(3), h.end(3), title))
        if depth == 2 and LABELS[key] == "BrOS":
            last = next(c for c in COMMENT.finditer(body) if "kernel-id=" in c[0])
            note(None, h.end(), body, last)
            if allow_house and not undo and ours[0] == headers[0] and i == 1:
                house = house_entry(body)
    for start, end, title in sorted(changes, reverse=True):
        text = text[:start] + title + text[end:]
    if house and text.endswith("\n") and not REMEMBER.search(text):
        text += house
    return text


if __name__ == "__main__":
    source, mid, mode, root, esp = sys.argv[1:]
    text = Path(source).read_bytes().decode()
    allow_house = mode != "remove" and supports_house(Path(root), Path(esp))
    sys.stdout.buffer.write(render(text, mid, mode == "remove", notes(Path(root)), allow_house=allow_house).encode())
