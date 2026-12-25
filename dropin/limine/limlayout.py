"""Where Limine 12.11.1 puts every character of its boot menu, and what the screen then looks like.

A port of the arithmetic in Limine's common/menu.c (`_menu`, `print_tree`, `print_branding`,
`print_secondary_help`, `print_entry_comment`) and Flanterm's fb backend (grid, offsets, glyph plotting) at the
commits Limine v12.11.1 pins (Flanterm 3e311fe). The wallpaper is drawn AROUND this layout, so the art and the
text line up to the pixel; `render()` composites the text exactly as Flanterm does (default-background cells
show the canvas, reverse video paints the bar in the foreground color and lets the canvas through the glyph),
which is what the QEMU test compares against.

Pure Python + numpy. Nothing here touches the system.
"""
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Grid:
    """Flanterm's text grid on a W x H framebuffer (flanterm_fb_init)."""
    W: int
    H: int
    font_h: int = 16
    sx: int = 1
    sy: int = 1
    spacing: int = 1
    margin: int = 64

    @property
    def cw(self):          # glyph cell width in pixels: (8 + spacing) * scale_x
        return (8 + self.spacing) * self.sx

    @property
    def ch(self):
        return self.font_h * self.sy

    @property
    def cols(self):
        return (self.W - 2 * self.margin) // self.cw

    @property
    def rows(self):
        return (self.H - 2 * self.margin) // self.ch

    @property
    def ox(self):
        return self.margin + ((self.W - 2 * self.margin) % self.cw) // 2

    @property
    def oy(self):
        return self.margin + ((self.H - 2 * self.margin) % self.ch) // 2

    def x(self, col):
        return self.ox + col * self.cw

    def y(self, row):
        return self.oy + row * self.ch

    def rect(self, col, row, ncols=1, nrows=1):
        """(x0, y0, x1, y1) pixel box of a run of cells."""
        return (self.x(col), self.y(row), self.x(col + ncols), self.y(row + nrows))


@dataclass
class Entry:
    name: str
    sub: list = field(default_factory=list)     # children (a directory when non-empty or is_dir)
    is_dir: bool = False
    expanded: bool = False
    comment: str = None


@dataclass
class Text:
    col: int
    row: int
    s: str
    color: str            # "default" | "#rrggbb" | "ansi6" ...
    reverse: bool = False


# the strings Limine prints (UTF-8 as in menu.c; Flanterm maps them to code page 437)
HELP_LEAF_EDIT = "ARROWS Select    ENTER Boot    E Edit"
HELP_LEAF = "ARROWS Select    ENTER Boot"


def secondary_help(cols, firmware_setup=True, uefi_shell=False, blank_entry=True):
    """print_secondary_help: [(key, label)], total length, column."""
    def items(short):
        out = []
        if firmware_setup:
            out.append(("S", "Setup" if short else "Firmware Setup"))
        if uefi_shell:
            out.append(("U", "Shell" if short else "UEFI Shell"))
        if blank_entry:
            out.append(("B", "Blank" if short else "Blank Entry"))
        return out
    its = items(False)
    length = sum(len(k) + 1 + len(v) for k, v in its) + 4 * (len(its) - 1)
    if length > cols:
        its = items(True)
        length = sum(len(k) + 1 + len(v) for k, v in its) + 4 * (len(its) - 1)
    return its, length, (cols - length) // 2 if cols > length else 0


def visible_lines(tree):
    """Depth-first visible entries: (entry, level, ancestors-have-next flags, is_last)."""
    out = []

    def walk(entries, level, flags):
        for i, e in enumerate(entries):
            last = i == len(entries) - 1
            out.append((e, level, list(flags), last))
            if (e.sub or e.is_dir) and e.expanded:
                walk(e.sub, level + 1, flags + [not last])
    walk(tree, 0, [])
    return out


def line_prefix(e, level, flags, last):
    """The decorations print_tree puts before the name (graphical console, not serial)."""
    s = ""
    if level:
        # for i = level-1 .. 1: the ancestor i levels up has a next sibling -> " │" else "  "
        for i in range(level - 1, 0, -1):
            s += " │" if flags[len(flags) - i] else "  "
        s += " └" if last else " ├"
    if e.sub or e.is_dir:
        s += "[-]" if e.expanded else "[+]"
    elif level:
        s += "──►"
    else:
        s += "   "
    return s


def layout(grid, tree, selected=0, branding="", secondary=(True, False, True), editor=True,
           timeout_running=True, timeout_text="5", help_hidden=False):
    """Everything on screen as a list of Text, plus named regions (rows/cols) for the art."""
    cols, rows = grid.cols, grid.rows
    texts = []
    header_offset = 2 if branding else 0
    has_secondary = editor or secondary[0] or secondary[1]
    if has_secondary:
        header_offset += 2
    regions = {"header_offset": header_offset, "cols": cols, "rows": rows}
    if branding:
        w = len(branding)
        if w <= cols - 2:
            texts.append(Text((cols - w) // 2, 1, branding, "branding"))
            regions["branding"] = ((cols - w) // 2, 1, w)
            regions["ringed"] = branding.find("O")
    lines = visible_lines(tree)
    window = rows - 8 - header_offset
    tree_offset = 0
    if selected >= tree_offset + window:
        tree_offset = selected - (window - 1)
    max_len = 0
    for e, level, flags, last in lines:
        # print_tree counts the decorations in cells but the name with strlen(), i.e. in UTF-8 BYTES: a
        # snapshot title with "│" (3 bytes) makes the tree wider than it looks and moves it left
        max_len = max(max_len, len(line_prefix(e, level, flags, last)) + 1 + len(e.name.encode()) + 1)
    height = min(len(lines), window)
    prefix = (cols - max_len - 3) // 2 if cols > max_len + 3 else 1
    start = max((rows - height) // 2, 4 + header_offset)
    regions.update(tree_prefix=prefix, tree_max_len=max_len, tree_start=start, tree_height=height,
                   window=window, window_rows=(4 + header_offset, rows - 5), up_row=3 + header_offset,
                   down_row=rows - 4)
    sel_entry = lines[selected][0] if lines else None
    for i, (e, level, flags, last) in enumerate(lines):
        if i < tree_offset or i >= tree_offset + window:
            continue
        row = start + i - tree_offset
        deco = line_prefix(e, level, flags, last)
        texts.append(Text(prefix, row, deco, "default"))
        name = " %s " % e.name
        max_name = cols - (prefix + len(deco) + 2)
        if len(e.name.encode()) > max_name > 3:
            name = " %s..." % e.name.encode()[:max_name - 3].decode("utf-8", "ignore")
        texts.append(Text(prefix + len(deco), row, name, "default", reverse=(i == selected)))
    if lines:
        if tree_offset > 0:
            texts.append(Text((cols - 3) // 2, 3 + header_offset, "↑↑↑", "default"))
        if tree_offset + window < len(lines):
            texts.append(Text((cols - 3) // 2, rows - 4, "↓↓↓", "default"))
    if not help_hidden and lines:
        primary_row = 1 + header_offset - (2 if has_secondary else 0)
        if not (sel_entry.sub or sel_entry.is_dir):
            msg = HELP_LEAF_EDIT if editor else HELP_LEAF
            col = (cols - len(msg)) // 2
            keys = ("ARROWS", "ENTER", "E") if editor else ("ARROWS", "ENTER")
        else:
            action = "Collapse" if sel_entry.expanded else "Expand"
            msg = "ARROWS Select    ENTER " + action
            col = (cols - (23 + len(action))) // 2
            keys = ("ARROWS", "ENTER")
        _help_texts(texts, col, primary_row, msg, keys)
        regions["primary_help"] = (col, primary_row, len(msg))
        if has_secondary:
            its, length, col2 = secondary_help(cols, *secondary)
            msg2 = "    ".join("%s %s" % kv for kv in its)
            _help_texts(texts, col2, 1 + header_offset, msg2, tuple(k for k, _ in its))
            regions["secondary_help"] = (col2, 1 + header_offset, length)
    skip_timeout = not lines or sel_entry.sub or sel_entry.is_dir or not timeout_running
    if sel_entry is not None and sel_entry.comment:
        crow = rows - 3 if not skip_timeout else rows - 2
        c = sel_entry.comment
        if len(c) <= cols - 2:
            texts.append(Text((cols - len(c)) // 2, crow, c, "ansi6"))
        else:
            keep = max(cols - 2 - 3, 0)
            texts.append(Text(1, crow, c[:keep] + "...", "ansi6"))
    if not skip_timeout:
        msg = "Booting automatically in %s..." % timeout_text
        col = (cols - (28 + len(timeout_text))) // 2
        texts.append(Text(col, rows - 2, "Booting automatically in ", "help"))
        texts.append(Text(col + 25, rows - 2, timeout_text, "help_bright"))
        texts.append(Text(col + 25 + len(timeout_text), rows - 2, "...", "help"))
        regions["countdown"] = (col, rows - 2, len(msg))
    regions["comment_rows"] = (rows - 3, rows - 2)
    return texts, regions


def _help_texts(texts, col, row, msg, keys):
    """A help line: the key names in the help color, the words in the default color."""
    i = 0
    for part in msg.split(" "):
        if part:
            texts.append(Text(col + i, row, part, "help" if part in keys else "default"))
        i += len(part) + 1


# ------------------------------------------------------------------ code page 437 (Flanterm's mapping)
CP437_GFX = ("\u0000☺☻♥♦♣♠•◘○◙♂♀♪♫☼"
             "►◄↕‼¶§▬↨↑↓→←∟↔▲▼")


def cp437_index(ch):
    o = ord(ch)
    if 0x20 <= o < 0x7f:
        return o
    if ch == "◯":
        return 0x09
    if ch in CP437_GFX:
        return CP437_GFX.index(ch)
    try:
        return ch.encode("cp437")[0]
    except UnicodeEncodeError:
        return ord("?")


def font_bool(font_bytes, font_h, spacing):
    """Flanterm's font_bool table: (256, font_h, 8 + spacing), columns past 8 replicate bit 0 for 0xC0-0xDF."""
    fb = np.unpackbits(np.frombuffer(font_bytes[:256 * font_h], np.uint8)).reshape(256, font_h, 8).astype(bool)
    if spacing:
        ext = np.zeros((256, font_h, spacing), bool)
        ext[0xC0:0xE0] = fb[0xC0:0xE0, :, 7:8]
        fb = np.concatenate([fb, ext], axis=2)
    return fb


def render(canvas, grid, texts, font_bytes, colors):
    """Composite the menu text over the canvas (uint8 HxWx3) as Flanterm draws it. colors: name -> (r, g, b)."""
    out = canvas.copy()
    fb = font_bool(font_bytes, grid.font_h, grid.spacing)
    for t in texts:
        fg = np.array(colors[t.color], np.uint8)
        for i, ch in enumerate(t.s):
            col = t.col + i
            if col >= grid.cols or t.row >= grid.rows:
                continue
            g = fb[cp437_index(ch)]
            g = np.repeat(np.repeat(g, grid.sy, axis=0), grid.sx, axis=1)
            x0, y0 = grid.x(col), grid.y(t.row)
            cell = out[y0:y0 + grid.ch, x0:x0 + grid.cw]
            under = canvas[y0:y0 + grid.ch, x0:x0 + grid.cw]
            if t.reverse:
                cell[:] = fg                 # bar in the (default) foreground color
                cell[g] = under[g]           # glyph = the canvas showing through
            else:
                cell[g] = fg
    return out


def example_tree(expand_snapshots=False, n_snapshots=3, other=True):
    """A sample menu with two kernels, numbered recovery points and an EFI fallback."""
    kern = [Entry("BrOS", comment="Example kernel"),
            Entry("Spare BrOS", comment="Example spare kernel")]
    snaps = [Entry("Example recovery point %02d" % (i + 1), is_dir=True,
                   sub=[Entry("BrOS"), Entry("Spare BrOS")],
                   comment="Example package update")
             for i in range(n_snapshots)]
    tree = [Entry("BrOS", is_dir=True, expanded=True, sub=kern + [
        Entry("Snapshots", is_dir=True, expanded=expand_snapshots, sub=snaps, comment="%d snapshots" % n_snapshots)])]
    if other:
        tree += [Entry("Other systems and bootloaders", is_dir=True, expanded=True,
                       sub=[Entry("Windows Boot Manager")]), Entry("EFI fallback")]
    return tree
