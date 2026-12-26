"""Where every window is, as a small record. Pure: Halfpipe's answers go in, nothing is read, started or written.

A split is text, the same text Halfpipe tells and takes: h1.0400(0,v0.9000(1,2+3*)) is window 0 on the left, a little
wider than half, and on the right 1 above a group of 2 and 3 with 3 in front. The number is the first part's share,
1 being half.
"""
import hashlib
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"core/lib"))
import places

VERSION = 2
WINDOW = re.compile(r"([0-9a-zA-Z]+)(\*?)")
SPLIT = re.compile(r"([hv])([01]\.\d{1,6})\(")
APP = re.compile(r"[A-Za-z0-9._+-]{1,120}")
COUNTER = re.compile(r"^[(\[*•● ]*\d*[)\] ]*\s*")


# ------------------------------------------------------------------------------------------------ splits
def read(text):
    """The split as nested tuples: ("h", 1.04, first, second), or ("+", [names], front) for one place."""
    def part(at, depth):
        if depth > 64:
            raise ValueError("Split too deep")
        if found := SPLIT.match(text, at):
            first, at = part(found.end(), depth + 1)
            if text[at:at+1] != ",":
                raise ValueError("Split without a second part")
            second, at = part(at + 1, depth + 1)
            if text[at:at+1] != ")":
                raise ValueError("Split without an end")
            return (found[1], min(1.9, max(.1, float(found[2]))), first, second), at + 1
        names, front = [], 0
        while found := WINDOW.match(text, at):
            if found[2]:
                front = len(names)
            names.append(found[1])
            at = found.end()
            if text[at:at+1] != "+":
                return ("+", names, front), at
            at += 1
        raise ValueError("Split without a window")

    tree, end = part(0, 0)
    if end != len(text):
        raise ValueError("Split with more after it")
    return tree


def write(tree):
    if tree[0] == "+":
        _, names, front = tree
        return "+".join(name + ("*" if len(names) > 1 and i == front else "") for i, name in enumerate(names))
    return f"{tree[0]}{tree[1]:.4f}({write(tree[2])},{write(tree[3])})"


def rename(tree, names):
    """The same split with other names. A window without one leaves, and its neighbors take the space."""
    if tree[0] == "+":
        front = names.get(tree[1][tree[2]])
        kept = [names[name] for name in tree[1] if name in names]
        return ("+", kept, kept.index(front) if front in kept else 0) if kept else None
    first, second = rename(tree[2], names), rename(tree[3], names)
    return (*tree[:2], first, second) if first and second else first or second


def keep(tree, here, coming):
    """The split with a place kept free for what is still coming. Of a group that is partly here, only what is here."""
    if tree[0] != "+":
        first, second = keep(tree[2], here, coming), keep(tree[3], here, coming)
        return (*tree[:2], first, second) if first and second else first or second
    free = next((coming[name] for name in tree[1] if name in coming), None)
    return rename(tree, here) or (("+", [free], 0) if free else None)


def spots(tree):
    """The windows of each place, from the first to the last."""
    return [tree[1]] if tree[0] == "+" else spots(tree[2]) + spots(tree[3])


def windows(tree):
    return sum(spots(tree), [])


# ------------------------------------------------------------------------------------------------ the record
def desk(workspace):
    """A workspace by the name Halfpipe takes back: 3, name:music, special:notes."""
    number, name = workspace.get("id"), workspace.get("address") or workspace.get("name", "")
    if type(number) is int and number > 0:
        return str(number)
    return name if name.startswith("special:") else "name:" + name


def named(text):
    return bool(re.fullmatch(r"[1-9]\d{0,8}|(?:name|special):[^\"\\\s][^\"\\]{0,63}", text)) and text.isprintable()


def mark(salt, title):
    """16 bits of a title: enough to tell five windows of one app apart, far too few to say what they show."""
    title = COUNTER.sub("", title)
    return int.from_bytes(hashlib.blake2b(title.encode(errors="replace"), digest_size=2, key=salt.encode()).digest())


def extent(monitor):
    w, h = monitor["width"], monitor["height"]
    if monitor.get("transform", 0) % 2:
        w, h = h, w
    return w / monitor["scale"], h / monitor["scale"]


def picture(monitors, workspaces, clients, apps, homes=None, trees=None):
    """The record. apps: {window address: what is known about its app}; a window that is not in it is left out.
    homes: {desk: display} for a desk whose own display is away. trees: splits to use in place of the live ones."""
    keys = {screen.port: screen.key for screen in places.displays(monitors)}
    screens = {m["id"]: m for m in monitors}
    live = {desk(row): row for row in workspaces}
    rows, numbers, used = [], {}, {}
    focus = None
    for client in sorted(clients, key=lambda c: int(c.get("stableId", "0"), 16)):
        if not client["mapped"] or client["hidden"] and not client.get("grouped"):
            continue
        name, screen, address = desk(client["workspace"]), screens.get(client["monitor"]), client["address"]
        if not screen or not named(name):
            continue
        (w, h), (x, y), size = extent(screen), client["at"], client["size"]
        box = [round(n, 4) for n in ((x-screen["x"])/w, (y-screen["y"])/h, size[0]/w, size[1]/h)]
        if address not in apps:
            continue
        used.setdefault(name, screen)
        row = {**apps[address], "desk": name, "box": box}
        if client["floating"]:
            row["float"] = 1
        if client.get("pinned"):
            row["pin"] = 1
        if client.get("fullscreen") in (1, 2):
            row["full"] = client["fullscreen"]
        numbers[address] = str(len(rows))
        if client.get("focusHistoryID") == 0:
            focus = len(rows)
        rows.append(row)
    shown = {}
    for screen in monitors:
        name = desk(screen["activeWorkspace"])
        if (keys.get(screen["name"]) or len(monitors) == 1) and named(name):  # some displays don't say who they are
            shown[name] = screen
    desks = []
    for name in sorted({row["desk"] for row in rows} | set(shown)):
        screen = shown.get(name) or used.get(name)
        port = live.get(name, {}).get("monitor") or screen["name"]
        out = {"id": name, "display": (homes or {}).get(name) or keys.get(port)}
        if name in shown:
            out["shown"] = 2 if shown[name].get("focused") else 1
        try:
            if tree := rename(read((trees or {}).get(name) or live[name]["tiles"]), numbers):
                out["tiles"] = write(tree)
        except (KeyError, ValueError):
            pass  # a desktop that does not tell its splits, or a workspace with nothing in one
        desks.append(out)
    return {"v": VERSION, "desks": desks, "windows": rows, "focus": focus}


def check(record):
    """The record is only a file. Raise ValueError unless every part of it is what picture() writes."""
    try:
        if record["v"] != VERSION or len(record["windows"]) > 400 or not re.fullmatch("[0-9a-f]{8}", record["salt"]):
            raise ValueError("Unknown record")
        for row in record["windows"]:
            if (not APP.fullmatch(row["app"]) or not named(row["desk"]) or not row["class"].isprintable()
                    or len(row["class"]) > 200 or len(row["box"]) != 4 or type(row["proc"]) is not int
                    or not all(type(n) in (int, float) and -9 < n < 9 for n in row["box"])
                    or not isinstance(row.get("folder", ""), str)):
                raise ValueError("Damaged window")
        for row in record["desks"]:
            if not named(row["id"]) or not isinstance(row["display"], (str, type(None))):
                raise ValueError("Damaged desk")
            if "tiles" in row and not all(0 <= int(n) < len(record["windows"]) for n in windows(read(row["tiles"]))):
                raise ValueError("Damaged split")
        return record
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Damaged record") from error


def only(record, keep):
    """The record with some of its windows. The others leave their splits."""
    numbers = {str(old): str(new) for new, old in enumerate(sorted(keep))}
    desks = []
    for row in record["desks"]:
        tree = "tiles" in row and rename(read(row["tiles"]), numbers)
        row = {key: value for key, value in row.items() if key != "tiles"}
        desks.append({**row, "tiles": write(tree)} if tree else row)
    focus = numbers.get(str(record.get("focus")))
    return {**record, "desks": desks, "windows": [record["windows"][i] for i in sorted(keep)],
            "focus": int(focus) if focus else None}
