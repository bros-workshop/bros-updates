"""Share a screen. The map is drawn entirely from geometry, never desktop pixels."""
import os
import time

import cairo
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gtk, Gdk, GLib, Gio, Pango, PangoCairo

from share_sources import Screen, Window, Workspace, Region, plain


CSS = b"""
* { font: 15px Inter, sans-serif; color: #eaf4ff; text-shadow: none; }
window, scrolledwindow, viewport { background: transparent; }
#heading { font-size: 26px; font-weight: 800; letter-spacing: -0.8px; }
#hint, #detail { color: #b2bfd6; font-size: 14px; }
#summary { font-weight: 600; color: #83f9e6; }
#title { font-size: 16px; font-weight: 600; }
#number { color: #b5cbf5; font-size: 19px; font-weight: 800; }
button, entry, checkbutton check {
  border: 1px solid #394561; border-radius: 6px; box-shadow: none;
  outline: none; background: #161e32; padding: 9px 16px;
}
button label { font-weight: 600; }
#tab { border-radius: 0; border-width: 0 0 2px; background: transparent; padding: 10px 6px; }
#tab label { color: #afbdd6; }
#tab.active { border-color: #53f5e0; background: linear-gradient(transparent, rgba(31,213,207,0.12)); }
#tab.active label, .picked #number { color: #71ffed; }
#item { background: rgba(26,36,60,0.8); border: 1px solid #303e5c; padding: 10px 13px; }
#item.picked { background: linear-gradient(100deg, #104044, #122535); border-color: #40ddcc; }
button:hover, #tab:hover, #item:hover { background-color: #263857; border-color: #79d2f0; }
button:focus, #tab:focus, #item:focus, entry:focus, checkbutton:focus check {
  border-color: #defcff; box-shadow: inset 0 0 0 1px #d8faff;
}
#share { padding: 9px 25px; background: linear-gradient(105deg,#8affda,#48dffc); border-color: #bafffa; }
#share label { color: #051827; font-weight: 800; }
#share:hover { background: #acfff4; }
#share:focus { box-shadow: inset 0 0 0 2px #091927, 0 0 0 1px #6dfef1; }
#share:disabled, button:disabled { background: #202a40; border-color: #344059; }
#share:disabled label, button:disabled label, checkbutton:disabled label { color: #8491ac; }
checkbutton { padding: 3px 0; }
checkbutton label { font-size: 14px; }
checkbutton check { padding: 2px; margin-right: 7px; border-radius: 4px; border-color: #75869e; }
checkbutton check:checked { color: #6cffe7; background: #134641; border-color: #59ffda; }
separator { background: #2b3851; min-height: 1px; }
entry { padding: 5px 8px; }
scrollbar slider { background: #657797; min-width: 4px; }
"""


def color(hexcode, a=1):
    return (*(i / 255 for i in bytes.fromhex(hexcode)), a)


def gradient(x1, y1, x2, y2, *colors):
    g = cairo.LinearGradient(x1, y1, x2, y2)
    for i, c in enumerate(colors):
        g.add_color_stop_rgba(i / (len(colors)-1), *color(c))
    return g


def polygon(cr, *points):
    cr.move_to(*points[0])
    for point in points[1:]:
        cr.line_to(*point)
    cr.close_path()


def frame(widget, cr):
    w, h = widget.get_allocated_width(), widget.get_allocated_height()
    cr.save()
    polygon(cr, (1, 1), (w-18, 1), (w-1, 18), (w-1, h-1), (18, h-1), (1, h-18))
    cr.set_source(gradient(0, 0, w, h, "152338", "0c1326", "10162b"))
    cr.fill_preserve()
    cr.set_line_width(1.5)
    cr.set_source(gradient(0, 0, w, h, "52c8d8", "313854", "7765c0"))
    cr.stroke_preserve()
    cr.clip()
    spectrum = gradient(0, 0, w, 0, "59ffbc", "23eeff", "5476ff", "bf60ff", "ff4c98", "ffb65b")
    cr.set_source(spectrum)
    cr.rectangle(0, 0, w, 3)
    cr.fill()
    cr.set_line_width(2.4)
    cr.set_source(gradient(25, 32, 72, 75, "6bffda", "57dcff", "bd81ff"))
    cr.move_to(43, 42)
    cr.line_to(29, 42)
    cr.line_to(29, 67)
    cr.line_to(67, 67)
    cr.line_to(67, 53)
    cr.move_to(48, 67)
    cr.line_to(48, 73)
    cr.move_to(38, 73)
    cr.line_to(58, 73)
    cr.stroke()
    polygon(cr, (39, 59), (44, 48), (56, 40), (56, 32), (73, 44), (56, 55), (56, 48), (47, 51))
    cr.fill()
    cr.restore()


def display_face(cr, screen, box, picked):
    """A small illuminated glass landscape. Scanlines end below the numeral."""
    x, y, w, h = box
    cr.save()
    cr.translate(x, y)
    if picked:
        for width, alpha in ((13, .05), (8, .1), (5, .26)):
            cr.rectangle(0, 0, w, h)
            cr.set_line_width(width)
            cr.set_source_rgba(*color("26ffe4", alpha))
            cr.stroke()
    edge = "74ffe1" if picked else "889bc9"
    cr.rectangle(0, 0, w, h)
    cr.set_source(gradient(0, 0, 0, h, "142439", "0c6e79" if picked else "413674", "0d192c"))
    cr.fill_preserve()
    cr.set_source_rgba(*color(edge))
    cr.set_line_width(2 if picked else 1)
    cr.stroke_preserve()
    cr.clip()
    cr.save()
    cr.scale(w, h)
    for points, tone in [
        ([(0, .65), (.18, .44), (.5, .80), (.82, .39), (1, .57)], "328ea7" if picked else "6755b2"),
        ([(0, .72), (.25, .57), (.57, .86), (.92, .53), (1, .64)], "145065" if picked else "2a3262"),
        ([(0, .68), (.32, .86), (.41, .78), (.66, .88), (1, .61)], "0f1b34")
    ]:
        polygon(cr, *points, (1, 1), (0, 1))
        cr.set_source_rgba(*color(tone))
        cr.fill()
    polygon(cr, (0, 0), (.55, 0), (0, .85))
    cr.set_source_rgba(1, 1, 1, .045)
    cr.fill()
    cr.restore()
    cr.set_source_rgba(0, 0, .1, .13)
    for line in range(2, int(h), 3):
        cr.rectangle(0, line, w, 1)
    cr.fill()
    if min(w, h) >= 16:
        layout = PangoCairo.create_layout(cr)
        font = Pango.FontDescription("Inter Heavy")
        font.set_absolute_size(min(37, h*.46, w*.44) * Pango.SCALE)
        layout.set_font_description(font)
        layout.set_text(str(screen.number), -1)
        a, b = layout.get_pixel_size()
        cr.move_to((w-a)/2, (h-b)/2)
        cr.set_source_rgba(*color("ffffff"))
        PangoCairo.show_layout(cr, layout)
    cr.restore()


def label(text, name, expand=False):
    item = Gtk.Label(label=text, xalign=0, name=name, hexpand=expand)
    if expand:
        item.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        item.set_max_width_chars(1)
        item.set_tooltip_text(text)
    return item


def button(title, action, name="button"):
    item = Gtk.Button(label=title, name=name)
    item.connect("clicked", lambda b: action())
    return item


def vertical(spacing=0, **props):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, **props)


class Dialog:
    def __init__(self, request):
        self.request = request
        self.result = self.choice = self.region_process = None
        self.finished = False
        self.loop = GLib.MainLoop()
        GLib.set_prgname("hyprland-share-picker")
        GLib.set_application_name("Share a screen")
        self.win = win = Gtk.Window(title="Share a screen", decorated=False, resizable=False)
        win.set_app_paintable(True)
        win.connect("draw", frame)
        win.connect("delete-event", self.cancel)
        win.connect("destroy", self.cancel)
        win.connect("key-press-event", self.key)
        css = Gtk.CssProvider()
        css.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(win.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION+1)
        visual = win.get_screen().get_rgba_visual()
        if visual:
            win.set_visual(visual)
        outer = vertical(14, margin=26)
        win.add(outer)
        heading = vertical(3, margin_start=62)
        heading.add(label("Share a screen", "heading"))
        heading.add(label("Choose what the app can see. Nothing is shared until you press Share.", "hint"))
        outer.add(heading)
        self.tabs = Gtk.Box(homogeneous=True)
        for index, name in enumerate(("Screens", "Windows", "Workspaces", "Region")):
            self.tabs.add(button(name, lambda i=index: self.page(i), "tab"))
        outer.add(self.tabs)
        self.body = Gtk.Box(spacing=18)
        self.body.set_size_request(716, 235)
        outer.add(self.body)
        outer.add(Gtk.Separator())
        self.summary = label("", "summary", True)
        outer.add(self.summary)
        row = Gtk.Box(spacing=12)
        self.remember = Gtk.CheckButton()
        self.scope = label("", "hint", True)
        consent = vertical(2)
        consent.add(label("Let this app share again without asking", "permission"))
        consent.add(self.scope)
        self.remember.add(consent)
        row.pack_start(self.remember, True, True, 0)
        self.share = button("Share", self.accept, "share")
        row.pack_end(self.share, False, False, 0)
        row.pack_end(button("Cancel", self.cancel), False, False, 0)
        outer.add(row)
        self.page(0)

    def page(self, index):
        self.index = index
        for i, tab in enumerate(self.tabs.get_children()):
            style = tab.get_style_context()
            (style.add_class if index == i else style.remove_class)("active")
        for widget in self.body.get_children():
            widget.destroy()
        self.rows, self.boxes = {}, {}
        self.map = None
        if index in (0, 3):
            self.sources = self.request.screens
            if index == 0:
                self.make_map()
            else:
                self.region_form()
        else:
            self.sources = self.request.windows if index == 1 else self.request.spaces

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
        self.body.pack_end(scroll, True, True, 0)
        rows = vertical(7, valign=Gtk.Align.CENTER if len(self.sources) <= 3 else Gtk.Align.START)
        scroll.add(rows)
        if not self.sources:
            rows.add(label("No windows available." if index == 1 else "No workspaces available.", "hint"))
        for n, source in enumerate(self.sources, 1):
            row = button("", lambda s=source: self.pick(s), "item")
            row.get_child().destroy()
            box = Gtk.Box(spacing=14)
            row.add(box)
            title = vertical(3)
            if isinstance(source, Screen):
                main, sub = source.name, f"{source.port}   ·   {source.resolution} px"
                n = source.number
            elif isinstance(source, Window):
                main, sub = plain(source.title) or "Untitled", plain(source.app) or "Window"
            else:
                main, sub = f"Workspace {plain(source.name) or '—'}", ", ".join(map(plain, source.outputs)) or "Workspace"
            box.add(label(str(n), "number"))
            title.add(label(main, "title", True))
            title.add(label(sub, "detail", True))
            box.pack_start(title, True, True, 0)
            mark = label("✓", "number")
            box.pack_end(mark, False, False, 0)
            row.get_accessible().set_name(f"{n}  {main}  {sub}")
            row.set_tooltip_text(source.label)
            rows.add(row)
            self.rows[source] = row, mark
        self.pick(None)
        self.body.show_all()
        self.changed_rows()

    def make_map(self):
        group = vertical(8)
        self.body.pack_start(group, False, False, 0)
        self.map = Gtk.DrawingArea()
        self.map.set_size_request(399, 202)
        self.map.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.map.connect("draw", self.draw_map)
        self.map.connect("button-press-event", self.map_click)
        group.pack_start(self.map, True, True, 0)
        group.add(label("Click a screen or press its number.", "hint"))

    def draw_map(self, widget, cr):
        w, h = widget.get_allocated_width(), widget.get_allocated_height()
        cr.set_source_rgba(*color("080f20"))
        cr.paint()
        cr.set_source_rgba(*color("6270a8", .34))
        for a in range(10, w, 16):
            for b in range(10, h, 16):
                cr.rectangle(a, b, 1.5, 1.5)
        cr.fill()
        rects = [s.rect for s in self.sources]
        left = min(x for x, y, a, b in rects)
        top = min(y for x, y, a, b in rects)
        width = max(x+a for x, y, a, b in rects) - left
        height = max(y+b for x, y, a, b in rects) - top
        ratio = min((w-24)/width, (h-24)/height)
        for s in self.sources:
            x, y, a, b = s.rect
            gap = min(4, min(a, b)*ratio*.07)
            box = ((w-width*ratio)/2 + (x-left)*ratio + gap, (h-height*ratio)/2 + (y-top)*ratio + gap,
                   a*ratio - gap*2, b*ratio - gap*2)
            self.boxes[s] = box
            display_face(cr, s, box, self.choice == s)

    def map_click(self, widget, event):
        hits = [s for s, (x, y, w, h) in self.boxes.items()
                if x <= event.x < x+w and y <= event.y < y+h]
        if event.button == 1 and len(hits) == 1:
            self.pick(hits[0])
            self.rows[hits[0]][0].grab_focus()

    def pick(self, source):
        self.region_screen = source if self.index == 3 else None
        self.choice = source
        self.remember.set_active(False)
        for s, (row, mark) in self.rows.items():
            style = row.get_style_context()
            (style.add_class if s == source else style.remove_class)("picked")
            mark.set_opacity(int(s == source))
        if self.map:
            self.map.queue_draw()
        if self.index == 3:
            self.update_region()
        else:
            self.update(source)

    def update(self, source):
        self.choice = source
        self.remember.set_sensitive(source is not None)
        self.share.set_sensitive(source is not None)
        if source is None:
            text = ("Choose a screen to share.", "Choose a window to share.", "Choose a workspace to share.",
                    "Choose a screen and enter a region inside it.")[self.index]
        elif isinstance(source, (Workspace, Window)):
            text = f"Selected   {self.sources.index(source)+1}  ·  {source.label}"
        else:
            text = ("Screen   " if self.index == 0 else "Region   ") + source.label
        scope = "Off until you choose to allow it."
        if isinstance(source, Screen):
            scope = f"Uses whichever screen is connected to {source.port}."
        elif isinstance(source, Region):
            scope = f"Uses this area on any screen connected to {source.screen.port}."
        elif isinstance(source, Window):
            scope = "May share a different window of the same app."
        elif isinstance(source, Workspace):
            scope = "Matches the workspace by name, even if it moves."
        self.scope.set_text(scope)
        self.scope.set_tooltip_text(scope)
        self.remember.get_accessible().set_name("Let this app share again without asking. " + scope)
        self.summary.set_text(text)
        self.summary.set_tooltip_text(text)

    def region_form(self):
        group = vertical(8, valign=Gtk.Align.CENTER)
        group.set_size_request(399, -1)
        self.body.pack_start(group, False, False, 0)
        if os.access("/usr/bin/slurp", os.X_OK):
            group.add(button("Draw a region on the desktop", self.draw_region))
        self.bounds = label("Choose a screen to set the bounds.", "hint")
        group.add(self.bounds)
        self.fields = []
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        group.add(grid)
        for i, name in enumerate(("Left", "Top", "Width", "Height")):
            item = Gtk.Entry(width_chars=6, max_length=10, input_purpose=Gtk.InputPurpose.DIGITS)
            item.get_accessible().set_name(name)
            item.connect("changed", self.update_region)
            grid.attach(label(name, "hint"), (i%2)*2, i//2, 1, 1)
            grid.attach(item, (i%2)*2+1, i//2, 1, 1)
            self.fields.append(item)

    def update_region(self, *_):
        self.remember.set_active(False)
        s = self.region_screen
        if s:
            self.bounds.set_text(f"From top left  ·  {s.rect[2]} × {s.rect[3]} logical pixels")
        values = [entry.get_text() for entry in self.fields]
        area = None
        if s and all(v.isascii() and v.isdecimal() for v in values):
            try:
                area = Region(s, tuple(map(int, values)))
            except ValueError:
                pass
        self.update(area)

    def draw_region(self):
        self.win.hide()
        try:
            # XDPH takes output-local logical coordinates, including on
            # rotated or scaled displays. Never accept a cross-output crop.
            self.region_process = Gio.Subprocess.new(
                ["/usr/bin/slurp", "-f", "%o %X %Y %w %h"],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
            self.region_process.communicate_utf8_async(None, None, self.drawn)
        except GLib.Error:
            self.cancel()

    def drawn(self, process, result):
        self.region_process = None
        try:
            ok, data, _ = process.communicate_utf8_finish(result)
            if not ok or not process.get_successful() or self.finished:
                return self.cancel()
            port, x, y, w, h = data.rstrip("\n").split(" ")
            s = next(s for s in self.sources if s.port == port)
            area = Region(s, tuple(map(int, (x, y, w, h))))
            self.pick(s)
            for entry, value in zip(self.fields, area.box):
                entry.set_text(str(value))
            self.win.present()
        except (GLib.Error, ValueError, StopIteration):
            self.cancel()

    def key(self, win, event):
        if event.keyval == Gdk.KEY_Escape:
            return self.cancel()
        if isinstance(win.get_focus(), Gtk.Entry):
            return False
        if Gdk.KEY_1 <= event.keyval <= Gdk.KEY_9:
            n = event.keyval - Gdk.KEY_0
            for i, source in enumerate(self.sources, 1):
                if n == (source.number if isinstance(source, Screen) else i) and self.request.valid(source):
                    self.pick(source)
                    self.rows[source][0].grab_focus()
                    return True
        return False

    def accept(self):
        if not self.finished and self.choice is not None:
            self.result = self.choice, self.remember.get_active()
            self.finished = True
            self.loop.quit()

    def cancel(self, *_):
        self.result = None
        if not self.finished:
            self.finished = True
            if self.region_process:
                self.region_process.force_exit()
            self.loop.quit()
        return True

    def changed_rows(self):
        for source, (row, _) in self.rows.items():
            row.set_sensitive(self.request.valid(source))

    def changed(self, *_):
        try:
            self.request.drain()
            if self.choice and not self.request.valid(self.choice):
                return self.cancel()
            self.changed_rows()
        except Exception:
            return self.cancel()
        return True

    def run(self, reply, end):
        display = self.win.get_display()
        display.connect("monitor-added", self.cancel)
        display.connect("monitor-removed", self.cancel)
        display.get_default_screen().connect("monitors-changed", self.cancel)
        errors = GLib.IO_HUP | GLib.IO_ERR | GLib.IO_NVAL
        GLib.io_add_watch(reply, GLib.PRIORITY_HIGH, errors, self.cancel)
        GLib.io_add_watch(self.request.events.fileno(), GLib.PRIORITY_HIGH, GLib.IO_IN | errors, self.changed)
        GLib.timeout_add(max(1, int(1000 * (end - time.monotonic()))), self.cancel)
        self.win.show_all()
        if not self.finished:
            self.loop.run()
        return self.result
