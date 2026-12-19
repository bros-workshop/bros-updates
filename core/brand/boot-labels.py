"""Change only generated Limine titles. Never rename an image or a kernel ID."""
import re
import sys
from pathlib import Path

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


def render(text, machine, undo):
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
    for i, h in enumerate(headers):
        depth = len(h[2])
        if depth > len(path) + 1:
            return text
        path[depth-1:] = [h]
        if path[0] != ours[0] or depth not in (2, 4):
            continue
        if depth == 4 and path[1][3] != "Snapshots":
            continue
        sibling = (path[-2], h[3])
        if sibling in siblings:
            return text
        siblings.add(sibling)
        body = text[h.end():headers[i+1].start() if i+1 < len(headers) else None]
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
    for start, end, title in sorted(changes, reverse=True):
        text = text[:start] + title + text[end:]
    return text


if __name__ == "__main__":
    source, mid, mode = sys.argv[1:]
    text = Path(source).read_bytes().decode()
    sys.stdout.buffer.write(render(text, mid, mode == "remove").encode())
