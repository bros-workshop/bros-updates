"""A bar made of pieces: what stands where, and how somebody's own bar is written down, changed, saved and read.

In a person's choices (~/.config/hyprbro/topshelf.json):

    "looks": {"internet": "wakes-up"}       a look they picked for a piece, on a bar that is otherwise the Deck's
    "bar":   {"from": "four-questions", "deck": "golden-era", "left": [...], "middle": [...], "right": [...]}
    "bars":  {"Work": {the same, and "looks" with the settings that are looks}}

An entry is "piece" or "piece:look" (or {"piece": .., "look": ..}), a widget of the shell's or another plugin's by its own
name, or a list of entries that belong together. A meter always has its look written down. The rest follow the Deck until
somebody picks one. Without "bar" nothing here has a say. What this version doesn't know stays in the file: an unknown
piece is left off the bar, and an unknown look is the piece's usual one.
"""
import copy
import json
import sys
import time
from pathlib import Path

BOOK = json.loads((Path(__file__).resolve().parents[1] / "tools/pieces.json").read_text())
PIECES, SETS = BOOK["pieces"], BOOK["sets"]
LANES = "left", "middle", "right"
ROWS = "labels-right", "hud", "arcade"        # the looks the rack draws by itself
METER = {row["reads"]: piece for piece, row in PIECES.items() if " " not in row.get("reads", " ")}      # cpu: processor
READS = {piece: row["reads"].split() for piece, row in PIECES.items() if "reads" in row}
OF = {"launcher": "search", "ts_chip": "shelf", "clock": "clock", "ts_clock": "clock", "weather": "weather", "workspaces": "workspaces",
      "ts_spaces": "workspaces", "active_window": "title", "media": "song", "ts_media": "song", "ts_viz": "spectrum", "tray": "tray",
      "notifications": "notices", "network": "network", "ts_network": "network", "bluetooth": "bluetooth", "ts_bluetooth": "bluetooth",
      "ts_heybro": "microphone", "ts_hands": "camera", "ts_cell": "battery", "ts_volcap": "sound", "volume": "sound", "ts_volume": "sound",
      "ts_update": "update", "ts_usage": "usage", "ts_power": "power-button", "session": "power-button", "ts_gap": "space"}
SHORT = {"ts_network": "network:icon", "ts_bluetooth": "bluetooth:icon", "ts_media": "song:cover", "ts_volume": "sound:icon"}
# Where a piece goes when somebody adds it: after the nearest of the ones before it here that is on the bar.
HOME = {"left": ("search", "shelf", "camera", "weather", "clock", "workspaces", "title"),
        "right": ("song", "spectrum", "tray", "notices", "network", "bluetooth", "microphone", *READS, "battery", "update", "sound",
                  "usage", "power-button")}
EDGE = {"left": ("search", "shelf", "camera"), "right": ("power-button",)}      # they keep the ends
SIDE = {"left": "on the left", "middle": "in the middle", "right": "on the right"}
# The settings that say how the bar is put together, and the ones that are the look of one piece.
ORDER = "bar", "looks", "profile", "meter_layout", "meters", "rack_split", "clock_position"
LOOKS = ("battery_skin", "battery_hearts", "battery_pixel", "battery_colors", "workspaces", "clock_style", "clock_size", "clock_pm",
         "segments", "sparklines", "values", "meter_style", "history_style", "meter_colors", "meter_color_overrides", "spark_style", "net_spark")
# What goes first when the bar is too full, and what stands in for it until there is room. The rest never leaves.
LEAVES = {piece: at for at, piece in enumerate((
    "song", "network", "bluetooth", "sound", "weather", "usage", "spectrum", "title", "tray", "disk", "swap", "graphics-heat", "summary",
    "power", "graphics", "processor", "load", "memory", "heat", "internet"), 1)}
SHORTER = {"media": "ts_media", "network": "ts_network", "bluetooth": "ts_bluetooth", "volume": "ts_volume",
           "ts_volcap": "ts_volume", "tray": "ts_tray"}
SHORTENS = "song", "network", "bluetooth", "sound", "tray"      # these get shorter and stay
SWITCH = {"weather": "weather", "show_usage": "usage", "viz": "spectrum", "show_battery": "battery"}


class Sorry(ValueError):
    """A change that can't be made, in words for the person who asked."""


class Already(Sorry):
    """There is nothing to change."""


# ---------------------------------------------------------------------------------------------- reading a bar
def split(entry):
    """-> piece, look. A widget that isn't a piece is its own name, without a look."""
    if isinstance(entry, dict):
        entry = f"{entry.get('piece')}:{entry.get('look') or ''}"
    if not isinstance(entry, str):
        return None, ""
    piece, _, look = entry.partition(":")
    return (piece, look) if piece in PIECES or "/" not in entry else (entry, "")


def join(piece, look=""):
    return f"{piece}:{look}" if look else piece


def flat(lane):
    for entry in lane if isinstance(lane, list) else ():
        if isinstance(entry, list):
            yield from flat(entry)
        else:
            yield entry


def looks_of(piece):
    return {**PIECES[piece].get("looks", {}), **PIECES[piece].get("own", {})}


def usual(piece):
    """The look of a meter that has none we know."""
    return next(iter(PIECES[piece]["looks"])) if piece in READS else ""


def known(bar):
    """-> {lane: [(piece, look)]}, as this version can show it, or None for something that isn't a bar."""
    if not isinstance(bar, dict) or not any(isinstance(bar.get(lane), list) and bar[lane] for lane in LANES):
        return None
    out, seen = {}, set()
    for lane in LANES:
        out[lane] = []
        for piece, look in map(split, flat(bar.get(lane))):
            raw = isinstance(piece, str) and "/" in piece
            if piece not in PIECES and not raw or piece in seen:
                continue
            if piece not in READS and piece != "space":
                seen.add(piece)
            if not raw and look not in looks_of(piece):
                look = usual(piece)
            out[lane].append((piece, look))
    # Somebody has to be able to see that a camera or a microphone is on.
    for piece in ("microphone", "camera"):
        if piece not in seen:
            put(out, (piece, ""), lambda e: e)
    for lane in LANES:      # a space is between two pieces
        row = out[lane]
        out[lane] = [e for i, e in enumerate(row) if e[0] != "space" or 0 < i and row[i - 1][0] != "space" and
                     any(later[0] != "space" for later in row[i + 1:])]
    return out


def reads(piece, look):
    """The meters this piece shows."""
    return BOOK["shares"].get(join(piece, look), " ".join(READS.get(piece, ()))).split()


def wide(entry):
    """About how much of the bar a meter takes, with the room beside it."""
    return BOOK["wide"].get(entry, BOOK["wide"].get(split(entry)[1], 50)) + 6


def runs(lane):
    """The lane with meters that stand together as one: [piece, look] or [None, ["load:wings", ..]]."""
    out = []
    for piece, look in lane:
        if piece not in READS:
            out.append((piece, look))
        elif out and out[-1][0] is None:
            out[-1][1].append(join(piece, look))
        else:
            out.append((None, [join(piece, look)]))
    return out


def set_pieces(name, battery, watts=True, rows=()):
    """The pieces of a meter layout. `rows` are the meters of Labels right."""
    if name not in SETS or "pieces" not in SETS[name]:
        return [join(METER[m], "labels-right") for m in rows]
    drop = BOOK["with_battery"] if battery else ()
    return [e for e in SETS[name]["pieces"] if e not in drop and (watts or not e.startswith("power:"))]


def dressed(entries, looks):
    """These meters in the looks somebody picked."""
    out = []
    for entry in entries:
        piece, _ = split(entry)
        look = looks.get(piece) if isinstance(looks, dict) else None
        out.append(join(piece, look) if isinstance(look, str) and look in PIECES[piece].get("looks", {}) else entry)
    return out


def write_down(lanes, widgets, compact, battery_look):
    """The bar the generator has just made, as pieces."""
    out = {}
    for lane, names in zip(LANES, lanes):
        out[lane] = []
        for name in names:
            widget = widgets.get(name, {})
            if "meters" in widget:
                row = "arcade" if widget.get("headline") else "labels-right" if widget["compact"] else "hud"
                out[lane] += widget.get("pieces") or set_pieces(widget.get("meter_layout"), widget.get("paired_cell")) or [
                    join(METER[m], row) for m in widget["meters"]]
            elif name == "ts_cell":
                out[lane].append(join("battery", battery_look))
            elif name == "ts_spaces" and widget.get("style") == "arcade":
                out[lane].append("workspaces:arcade")
            else:
                out[lane].append(SHORT[name] if name in SHORT and not compact else OF.get(name, name))
    return out


# ---------------------------------------------------------------------------------------------- finding and moving
def spot(bar, piece, of=split):
    """Every place this piece is in: [(list, index)]."""
    found = []

    def walk(row):
        for i, entry in enumerate(row):
            if isinstance(entry, list):
                walk(entry)
            elif of(entry)[0] == piece:
                found.append((row, i))
    for lane in LANES:
        walk(bar[lane])
    return found


def positions(bar):
    """In presentation order. Keep the actual list and index so edits never rebuild a row from just its visible pieces."""
    counts = {}
    for lane in LANES:
        def walk(row, group=None):
            for i, entry in enumerate(row):
                if isinstance(entry, list):
                    yield from walk(entry, None if len(entry) < 2 or any(isinstance(e, list) for e in entry) or row is not bar[lane] else i)
                    continue
                piece, look = split(entry)
                if piece not in PIECES and not (isinstance(piece, str) and "/" in piece):
                    continue
                number = counts.get(piece, 0)
                counts[piece] = number + 1
                if number and piece not in READS and piece != "space":
                    continue
                yield lane, row, i, piece, number, look, group
        if isinstance(bar.get(lane), list):
            yield from walk(bar[lane])


def catalog(bar):
    """A small stable address even for two identical meters, independent of invisible neighbors."""
    lanes = {k: [] for k in LANES}
    for lane, row, i, piece, number, look, group in positions(bar):
        if piece == "space":
            continue
        lanes[lane].append(dict(piece=piece, number=number, group=group, look=look, lane=lane,
                                title=PIECES.get(piece, {}).get("title", piece)))
    return lanes


def locate(bar, ref):
    for lane, row, i, piece, number, *_ in positions(bar):
        if piece == ref["piece"] and number == ref.get("number", 0):
            return lane, row, i
    raise Sorry("That piece moved. Pick it up again.")


def regroup(bar, ref, apart=False):
    """Join the next neighbor, or open the pill containing this piece."""
    lane, row, i = locate(bar, ref)
    outer = bar[lane]
    if apart:
        if row is outer:
            raise Already("That piece is already on its own.")
        pos = next(j for j, part in enumerate(outer) if part is row)
        outer[pos:pos + 1] = row
        return "The pieces are apart now."
    pos = i if outer is row else next(j for j, part in enumerate(outer) if part is row)
    after = pos + 1
    while after < len(outer) and outer[after] == "space":
        after += 1
    if after >= len(outer):
        raise Sorry("There is no next piece in this row.")
    outer[pos:after + 1] = [list(flat([outer[pos], outer[after]]))]
    return "The pieces share a pill now."


def grouped_runs(bar, lane, visible):
    """A rack may span neighbors in the same pill, but never the edge of a pill."""
    tags = {}
    for side, _, _, piece, _, _, group in positions(bar):
        if side == lane and piece != "space":
            tags.setdefault(piece, []).append(group)
    sections = []
    for part in visible:
        group = tags[part[0]].pop(0) if tags.get(part[0]) else None
        if not sections or sections[-1][0] != group:
            sections.append((group, []))
        sections[-1][1].append(part)
    return [(g, piece, look) for g, row in sections for piece, look in runs(row)]


def edit(mine, shown, request):
    """A drop names the piece immediately after the gap, or the end of a lane. Never take a whole bar from the UI."""
    op = request["op"]
    if op == "preset":
        # A whole-bar tile starts with that profile's own meters. A meter tile only changes the set.
        profile = request["name"]
        if profile not in ("cockpit", "hud", "island", "arcade", "neon"):
            raise Sorry("Pick a bar from the list.")
        follow(mine, "profile", profile)
        mine.update(profile=profile, meter_layout="labels-right")
        return
    if op in ("save", "use", "forget", "back", "deck"):
        return ask(mine, shown, op, request["name"]) if "name" in request else ask(mine, shown, op)
    piece = request["piece"]
    if op == "look" and len(spot(shown, piece)) == 1:
        return pick(mine, shown, piece, request["look"])
    bar = own(mine, shown)
    if op in ("join", "apart"):
        return regroup(bar, request, op == "apart")
    if op == "add":
        if piece not in PIECES or piece == "space":
            raise Sorry("Pick a piece from the list.")
        if piece not in READS:
            ask(mine, shown, "add", piece)
            if "lane" not in request:
                return
            bar = mine["bar"]
            entry = lift(bar, piece)
        else:
            if piece == "power" and not shown["watts"]:
                raise Sorry("This computer doesn't say how much power it uses.")
            entry = join(piece, fitting(bar, piece))
            if "lane" not in request:
                put(bar, entry)
                return
    else:
        _, row, i = locate(bar, request)
        if op == "look":
            look = request["look"]
            if look not in PIECES[piece].get("looks", {}):
                raise Sorry(no_look(piece))
            row[i] = join(piece, look)
            return
        if op == "remove":
            if len(spot(bar, piece)) == 1:
                if piece in PIECES:
                    return ask(mine, shown, "remove", piece)
                return remove(bar, piece)
            del row[i]
            clean(bar)
            return
        if op != "move":
            raise Sorry("Pick a place for the piece.")
        entry = row[i]
    lane = request["lane"]
    if lane not in LANES:
        raise Sorry("Pick left, middle or right.")
    target, at = bar[lane], len(bar[lane])
    if anchor := request.get("before"):
        side, target, at = locate(bar, anchor)
        if side != lane:
            raise Sorry("That piece moved. Pick it up again.")
        if target is not bar[lane] and at == 0:
            at = next(j for j, item in enumerate(bar[lane]) if item is target)
            target = bar[lane]
    if op == "move":
        if row is target and i < at:
            at -= 1
        del row[i]
    target.insert(at, entry)
    clean(bar)


def put(bar, entry, of=split):
    """Where it usually is. Meters that stand together are not parted."""
    piece = of(entry)[0]

    def meter(row, i):
        return piece not in READS and 0 <= i < len(row) and not isinstance(row[i], list) and of(row[i])[0] in READS
    lane = "left" if piece in HOME["left"] else "right"
    order = HOME[lane]
    at = order.index(piece) if piece in order else len(order) - 1
    for before in reversed(order[:at]):
        if there := spot(bar, before, of):
            row, i = there[-1]
            while meter(row, i) and meter(row, i + 1):
                i += 1
            row.insert(i + 1, entry)
            return
    for after in order[at:]:
        if there := spot(bar, after, of):
            row, i = there[0]
            while meter(row, i) and meter(row, i - 1):
                i -= 1
            row.insert(i, entry)
            return
    bar[lane].append(entry)


def called(piece):
    """The part's name inside a sentence. A bare "the internet is off" would say something else."""
    some = PIECES.get(piece, {"said": piece})
    return some.get("said") or some["title"][0].lower() + some["title"][1:]


def named(row):
    row = list(row)
    return row[0] if len(row) == 1 else ", ".join(row[:-1]) + " or " + row[-1]


def lane_of(bar, piece):
    for lane in LANES:
        if any(split(e)[0] == piece for e in flat(bar[lane])):
            return lane
    return None


def need(bar, piece):
    """Its places on the bar, or why there are none."""
    if places := spot(bar, piece):
        return places
    for lane in LANES:
        for entry in flat(bar[lane]):
            other, look = split(entry)
            if piece == "clock" and entry == "workspaces:arcade":
                return []
            if other in READS and piece in READS and set(READS[piece]) <= set(reads(other, look)):
                raise Sorry(f"The {called(piece)} is part of the {called(other)} here. “bro use Four questions for the meters” has "
                            "them apart." if other != "load" or piece not in ("processor", "graphics") else
                            "The processor and the graphics are one piece here. “bro move the processor and graphics …” moves both.")
    raise Sorry(f"The {called(piece)} isn't on your bar. “bro add the {called(piece)} to the bar” puts it there.")


def lift(bar, piece):
    """Take it out of its places. -> what stood in the first one."""
    if piece == "clock" and not spot(bar, piece):       # Arcade's stands over the workspaces
        row, i = next((r, i) for r, i in spot(bar, "workspaces") if r[i] == "workspaces:arcade")
        row[i] = "workspaces"
        return "clock"
    places = spot(bar, piece)
    entry = places[0][0][places[0][1]]
    row, i = places[0]
    del row[i]
    return entry


def clean(bar):
    """No empty groups."""
    for lane in LANES:
        bar[lane] = [e[0] if isinstance(e, list) and len(e) == 1 else e for e in bar[lane] if e != []]


def is_are(piece):
    return "are" if piece in ("workspaces", "notices", "load") else "is"


def place(bar, piece, where, other=None):
    """Put a piece on the left, in the middle, on the right, or before or after another one."""
    need(bar, piece)
    before = copy.deepcopy(bar)
    if where in LANES:
        entry = lift(bar, piece)
        row = bar[where]
        if where == "left":
            i = next((i for i, e in enumerate(row) if isinstance(e, list) or split(e)[0] not in EDGE["left"]), len(row))
            row.insert(0 if piece in EDGE["left"] else i, entry)
        elif where == "right" and piece not in EDGE["right"]:
            i = len(row)
            while i and not isinstance(row[i - 1], list) and split(row[i - 1])[0] in EDGE["right"]:
                i -= 1
            row.insert(i, entry)
        else:
            row.append(entry)
        said = SIDE[where]
    else:
        if other == piece:
            raise Sorry(f"That is the {called(piece)} itself.")
        need(bar, other)
        entry = lift(bar, piece)
        places = spot(bar, other)
        row, i = places[0] if where == "before" else places[-1]
        row.insert(i + (where == "after"), entry)
        said = f"{where} the {called(other)}"
    clean(bar)
    if bar == before:
        raise Already(f"The {called(piece)} {is_are(piece)} already {said}.")
    return f"The {called(piece)} {is_are(piece)} {said} now."


def swap(bar, piece, other):
    if piece == other:
        raise Sorry(f"That is the {called(piece)} itself.")
    if not need(bar, piece) or not need(bar, other):      # Arcade's clock: out from over the workspaces first
        entry = lift(bar, "clock")
        row, i = spot(bar, "workspaces")[0]
        row.insert(i, entry)
    (a, i), (b, j) = need(bar, piece)[0], need(bar, other)[0]
    a[i], b[j] = b[j], a[i]
    return f"The {called(piece)} and the {called(other)} have swapped places."


def remove(bar, piece):
    if stays := PIECES.get(piece, {}).get("stays"):
        raise Sorry(stays)
    if not need(bar, piece):
        row, i = next((r, i) for r, i in spot(bar, "workspaces") if r[i] == "workspaces:arcade")
        row[i] = "workspaces"
    while spot(bar, piece):
        lift(bar, piece)
    clean(bar)
    if not any(split(e)[0] != "space" for lane in LANES for e in flat(bar[lane])):
        raise Sorry("That is the last thing on your bar.")
    return f"The {called(piece)} {is_are(piece)} off the bar."


def fitting(bar, piece):
    """The look for a new meter or the battery: what most of the others have, where this one has it too."""
    worn = [split(e)[1] for lane in LANES for e in flat(bar[lane]) if split(e)[0] in READS]
    if piece == "battery":      # Four questions and two others have it in a shape of their own
        return next((SETS[look]["battery"] for look in worn if "battery" in SETS.get(look, {})), "")
    if piece not in READS:
        return ""
    have = [look for look in worn if look in PIECES[piece]["looks"]]
    return max(have, key=have.count) if have else usual(piece)


def add(bar, piece, look="", where=None):
    if look and look not in PIECES[piece].get("looks", {}):
        raise Sorry(no_look(piece))
    if spot(bar, piece) and not (look and piece in READS):
        raise Already(f"The {called(piece)} {is_are(piece)} already on your bar, {SIDE[lane_of(bar, piece)]}.")
    if not spot(bar, piece) and not look:
        for entry in (e for lane in LANES for e in flat(bar[lane])):
            other = split(entry)
            if piece in READS and other[0] in READS and set(READS[piece]) <= set(reads(*other)) and other[0] != "summary":
                raise Already(f"The {called(piece)} {is_are(piece)} already on your bar, in the {called(other[0])}.")
    put(bar, join(piece, look or fitting(bar, piece)))
    if where:
        place(bar, piece, where)
    return f"The {called(piece)} {is_are(piece)} on the bar now, {SIDE[lane_of(bar, piece)]}."


def no_look(piece):
    looks = PIECES[piece].get("looks")
    if not looks:
        return f"The {called(piece)} has only one look."
    return f"The {called(piece)} {'come' if is_are(piece) == 'are' else 'comes'} as {named(looks.values())}."


def wear(bar, piece, look):
    """Another look for a meter, where it stands."""
    title = PIECES[piece]["title"]
    if piece in ("processor", "graphics") and look not in PIECES[piece]["looks"] and look in PIECES["load"]["looks"]:
        piece = "load"      # these show the two in one drawing
        if not spot(bar, piece) and spot(bar, "processor"):
            row, i = spot(bar, "processor")[0]
            row[i] = "load"
            for one in ("processor", "graphics"):
                while spot(bar, one):
                    lift(bar, one)
    if look not in PIECES[piece].get("looks", {}):
        raise Sorry(no_look(piece))
    for row, i in need(bar, piece):
        row[i] = join(piece, look)
    return f"{title}: {PIECES[piece]['looks'][look]}."


def meters(bar, name, battery, watts=True, rows=("cpu", "gpu", "ram", "temp", "net", "watts")):
    """Another set of meters, where the first of these stand."""
    new = set_pieces(name, battery, watts, [m for m in rows if watts or m != "watts"])
    places = [p for p in (spot(bar, piece) for piece in READS) if p]
    first = next((e for lane in LANES for e in flat(bar[lane]) if split(e)[0] in READS), None)
    if places:
        row, i = next((r, i) for piece in READS for r, i in spot(bar, piece) if r[i] is first or r[i] == first)
        row.insert(i, "space:meters")
        for piece in READS:
            while spot(bar, piece):
                lift(bar, piece)
    else:
        put(bar, new[0])
        row, i = spot(bar, split(new[0])[0])[0]
        row[i] = "space:meters"
    row, i = next((r, i) for r, i in spot(bar, "space") if r[i] == "space:meters")
    row[i:i + 1] = new
    for row, i in spot(bar, "battery"):
        row[i] = join("battery", SETS[name].get("battery", ""))
    clean(bar)
    return f"Meters: {SETS[name]['title']}."


# ---------------------------------------------------------------------------------------------- somebody's choices
def follow(mine, key, value):
    """A setting that also says what is on the bar, picked while the bar is somebody's own (Studio, Toggles, `bro`)."""
    if key == "profile":        # another whole bar
        mine.pop("bar", None)
        mine.pop("looks", None)
        return
    if key == "meter_layout":
        mine.pop("looks", None)
    if known(mine.get("bar")) is None:
        return
    bar = whole(mine["bar"])
    try:
        if key == "meter_layout" and value in SETS:
            meters(bar, value, bool(spot(bar, "battery")))
        elif key == "meters" and value:
            meters(bar, "labels-right", True, rows=value)
        elif key == "clock_position" and value in ("left", "center"):
            if not spot(bar, "clock"):
                add(bar, "clock")
            place(bar, "clock", {"center": "middle"}.get(value, value))
        elif key in SWITCH and value is not None:
            (add if value else remove)(bar, SWITCH[key])
        elif key.startswith("extra_"):
            lane = LANES[("extra_start", "extra_center", "extra_end").index(key)]
            for name in value or ():
                if not spot(bar, name):
                    bar[lane].append(name)
    except Sorry:
        return      # it is so already
    mine["bar"] = bar


def whole(bar):
    """A copy with all three lanes, to change."""
    bar = copy.deepcopy(bar)
    for lane in LANES:
        bar[lane] = bar[lane] if isinstance(bar.get(lane), list) else []
    return bar


def own(mine, shown):
    """The bar to change: theirs, or the one they are looking at, written down. `shown` is what the generator says it is."""
    if known(mine.get("bar")) is None:
        mine.pop("looks", None)     # they are in the pieces now
        mine["bar"] = {k: shown[k] for k in ("from", "deck", *LANES)}
    mine["bar"] = whole(mine["bar"])
    return mine["bar"]


def pick(mine, shown, piece, look):
    """A look for one piece. On a bar that is the Deck's the order stays the Deck's."""
    if setting := PIECES[piece].get("setting"):     # the battery and the workspaces have theirs in a setting
        if look not in PIECES[piece]["looks"]:
            raise Sorry(no_look(piece))
        if known(mine.get("bar")):
            need(mine["bar"], piece)
        mine[setting] = look
        return f"{PIECES[piece]['title']}: {PIECES[piece]['looks'][look]}."
    if known(mine.get("bar")):
        return wear(own(mine, shown), piece, look)
    bar = whole(shown)
    said = wear(bar, piece, look)
    old = [split(e)[0] for lane in LANES for e in flat(shown[lane])]
    new = [split(e)[0] for lane in LANES for e in flat(bar[lane])]
    if old != new or piece not in READS:        # one drawing took the place of two
        wear(own(mine, shown), piece, look)
    else:
        mine["looks"] = {**(mine.get("looks") or {}), piece if piece in new else "load": look}
    return said


def title(name):
    return {"cockpit": "Cockpit", "hud": "HUD", "island": "Island", "arcade": "Arcade", "neon": "Neon"}.get(
        name) or SETS.get(name, {}).get("title") or name


def saved(mine, name):
    """The name a bar was saved under, however it is written now."""
    bars = mine.get("bars") if isinstance(mine.get("bars"), dict) else {}
    for one in bars:
        if one.casefold() == name.strip().casefold():
            return one
    raise Sorry(f"No bar is saved as {name.strip()}." + (f" You have {named(bars).replace(' or ', ' and ')}." if bars else
                                                         " “bro save this bar as Work” saves the one you have now."))


def save(mine, shown, name):
    name = " ".join(name.split())
    if not name or len(name) > 40:
        raise Sorry("A bar needs a name of up to 40 letters.")
    if name.casefold() in {title(n).casefold() for n in (*SETS, "cockpit", "hud", "island", "arcade", "neon")}:
        raise Sorry(f"{name} is one of the bars BrOS comes with. Pick another name.")
    bar = copy.deepcopy(mine["bar"]) if known(mine.get("bar")) else {k: shown[k] for k in ("from", "deck", *LANES)}
    bar["looks"] = {k: copy.deepcopy(mine[k]) for k in LOOKS if k in mine}
    bars = mine["bars"] = dict(mine.get("bars") or {})
    try:
        name = saved(mine, name)
        said = f"{name} is saved again, as the bar is now."
    except Sorry:
        said = f"Saved as {name}. “bro use my {name} bar” brings it back."
    bars[name] = bar
    if known(mine.get("bar")):
        mine["bar"]["from"] = name
    return said


def use(mine, name):
    name = saved(mine, name)
    bar = copy.deepcopy(mine["bars"][name])
    looks = bar.pop("looks", None) or {}
    if known(bar) is None:
        raise Sorry(f"{name} has nothing on it that this version of BrOS knows.")
    mine.pop("looks", None)
    for key in LOOKS:
        mine.pop(key, None)
    mine.update({k: v for k, v in looks.items() if k in LOOKS})
    mine["bar"] = {**bar, "from": name}
    return f"Your {name} bar is on."


def forget(mine, name):
    name = saved(mine, name)
    del mine["bars"][name]
    if not mine["bars"]:
        del mine["bars"]
    return f"{name} is no longer one of your bars."


def differs(mine, shown, name):
    saved_bar = mine["bars"][name]
    return any(saved_bar.get(k) != shown.get(k) for k in LANES) or any(
        here(saved_bar.get("looks", {}), k) != here(mine, k) for k in LOOKS)


def back(mine, shown):
    """The bar as it was before somebody changed it: the saved one it came from, or BrOS's."""
    if known(mine.get("bar")) is None:
        if not mine.pop("looks", None):
            raise Already(f"Your bar is {title(shown['from'])} as it comes. There is nothing to put back.")
        return f"Your bar is {title(shown['from'])} again."
    name = mine["bar"].get("from")
    if name in (mine.get("bars") or {}) and differs(mine, mine["bar"], name):
        use(mine, name)
        return f"Your {name} bar is as you saved it."
    del mine["bar"]
    mine.pop("looks", None)
    return None      # the generator knows what it is now


def follow_deck(mine):
    """Everything about what is where is the Deck's again."""
    if not any(key in mine for key in ORDER):
        raise Already("Your bar is the Deck's already.")
    for key in ORDER:
        mine.pop(key, None)
    return "Your bar is the Deck's now."


# ---------------------------------------------------------------------------------------------- one step back
KEPT = 20


def steps(path):
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    return found if isinstance(found, list) else []


def here(mine, key):
    return [mine[key]] if key in mine else []


def remember(path, before, after, keys=None):
    """What a change to the bar replaced, for undo(). A step: {"at": seconds, "was": {setting: [value] or []}, "now": the same}."""
    keys = [k for k in (keys or (*ORDER, *LOOKS, "bars", *SWITCH)) if here(before, k) != here(after, k)]
    if keys:
        step = {"at": time.time(), "was": {k: here(before, k) for k in keys}, "now": {k: here(after, k) for k in keys}}
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = path.with_suffix(".new")
        fresh.write_text(json.dumps([*steps(path), step][-KEPT:]))
        fresh.replace(path)


def undo(path, mine):
    """The last change to the bar that nothing has changed again since."""
    done = steps(path)
    if not done:
        raise Sorry("There is no change to the bar to undo.")
    step = done.pop()
    if any(here(mine, k) != now for k, now in step["now"].items()):
        raise Sorry("Your bar has been changed another way since, in Studio or Toggles. “bro go back to the bar as it was” still works.")
    for key, was in step["was"].items():
        if was:
            mine[key] = was[0]
        else:
            mine.pop(key, None)
    return done


def reverts(path, mine, key, value):
    """Is this setting going back to what it was one change ago? Then so does whatever went along with it."""
    last = (steps(path) or [{"was": {}, "now": {}}])[-1]
    return last["was"].get(key) == value and all(here(mine, k) == now for k, now in last["now"].items())


# ---------------------------------------------------------------------------------------------- `bro shelf`
def find(names, word, what):
    """A piece, a look or a set of meters by its id or its name."""
    want = word.strip().casefold()
    for key, said in names.items():
        if want in (key, key.replace("-", " "), said.casefold()):
            return key
    raise Sorry(f"There is no {what} called {word.strip()}. There is {named(names.values()).replace(' or ', ' and ')}.")


def piece_called(word):
    return find({k: v["title"] for k, v in PIECES.items() if k != "space"}, word, "part of the bar")


def look_called(piece, word):
    looks = dict(PIECES[piece].get("looks", {}))
    if piece in ("processor", "graphics"):
        looks |= {k: v for k, v in PIECES["load"]["looks"].items() if k not in looks}
    try:
        return find(looks, word, "look")
    except Sorry:
        raise Sorry(no_look(piece)) from None


def told(bar, mine):
    """The bar in words, a line for each side."""
    out = []
    for lane in LANES:
        said = []
        for piece, look in map(split, flat(bar[lane])):
            if piece == "space" or "stays" in PIECES.get(piece, {}):
                continue
            some = looks_of(piece).get(look) if piece in READS else None
            said.append("Workspaces under the clock" if (piece, look) == ("workspaces", "arcade") else
                        (PIECES[piece]["title"] if piece in PIECES else piece) + (f" ({some})" if some else ""))
        out.append(f"{lane.capitalize()}: {', '.join(said) or 'nothing'}")
    if bars := mine.get("bars"):
        out.append("Saved: " + ", ".join(bars))
    return "\n".join(out)


def ask(mine, shown, word, *words):
    """One request about the bar. It changes `mine`. -> what to say, or None for "it is ... again"."""
    if word in ("join", "apart"):
        return regroup(own(mine, shown), {"piece": piece_called(words[0])}, word == "apart")
    if word in ("move", "add", "remove", "swap"):
        piece = piece_called(words[0])
        there = {"center": "middle"}.get(words[1], words[1]) if len(words) > 1 else None
        bar = own(mine, shown)
        if word == "swap":
            return swap(bar, piece, piece_called(words[1]))
        if word == "remove":
            said = remove(bar, piece)
        elif word == "add":
            if piece == "battery" and not shown["battery"]:
                raise Sorry("This computer has no battery to show.")
            if piece == "power" and not shown["watts"]:
                raise Sorry("This computer doesn't say how much power it uses.")
            said = add(bar, piece, look_called(piece, words[1]) if len(words) > 1 else "")
        elif there in LANES and len(words) == 2:
            return place(bar, piece, there)
        elif there in ("before", "after") and len(words) == 3:
            return place(bar, piece, there, piece_called(words[2]))
        else:
            raise Sorry("Say left, middle or right, or before or after another part of the bar.")
        for key, switched in SWITCH.items():        # the setting that says the same
            if switched == piece and key in mine:
                mine[key] = word == "add"
        return said
    if word == "look":
        piece = piece_called(words[0])
        return pick(mine, shown, piece, look_called(piece, " ".join(words[1:])))
    if word == "back":
        if not words or mine.get("bar", {}).get("from") == words[0]:
            return back(mine, shown)
        mine.pop("bar", None)
        mine.pop("looks", None)
        mine["meter_layout" if words[0] in SETS else "profile"] = words[0]
        return None
    if word == "deck":
        return follow_deck(mine)
    if word in ("save", "use", "forget"):
        name = " ".join(words)
        return save(mine, shown, name) if word == "save" else use(mine, name) if word == "use" else forget(mine, name)
    raise Sorry(f"Top Shelf can't {word} the bar.")


def main(argv):
    """GENERATOR LOCAL UNDO WORD [WORDS..] -- the generator's arguments. Prints what happened. Exit 3: nothing to change."""
    import contextlib
    import io
    import runpy
    at = argv.index("--")
    generator, local, past = map(Path, argv[:3])
    word, *words = argv[3:at]
    layer = runpy.run_path(str(generator))
    done = {}

    def shown():
        made = io.StringIO()
        with contextlib.redirect_stdout(made):
            layer["main"]([*argv[at + 1:], "--local", str(local), "--pieces"])
        return json.loads(made.getvalue())

    def change(mine):
        done["before"] = copy.deepcopy(mine)
        if word == "undo":
            done["steps"] = undo(past, mine)
            done["said"] = "The bar is as it was before that."
        else:
            done["said"] = ask(mine, shown(), word, *words)
    try:
        if word in ("pieces", "bars"):
            mine = layer["load_json"](str(local))
            now = shown()
            print(json.dumps({**now, "bars": list(mine.get("bars") or {})}) if words == ["--json"] else
                  told(now, mine) if word == "pieces" else "\n".join(mine.get("bars") or ["No bar is saved. “bro save this bar as Work” saves this one."]))
            return 3
        mine = layer["edit_local"](local, change)
    except ValueError as error:
        print(error, file=sys.stdout if isinstance(error, Already) else sys.stderr)
        return 3 if isinstance(error, Already) else 1
    if word == "undo":
        past.write_text(json.dumps(done["steps"]))
    else:
        remember(past, done["before"], mine)
    print(done["said"] or f"Your bar is {title(shown()['from'])} again.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
