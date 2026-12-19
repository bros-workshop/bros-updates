"""The print window owns the only path to submission."""
import ctypes
import cairo
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
from . import print_document, print_network, printing, ui_printing

UI = Path(__file__).resolve().parents[1] / "ui"
PAPERS = {"na_letter_8.5x11in": ("Letter", "na_letter"), "iso_a4_210x297mm": ("A4", "iso_a4"),
          "na_legal_8.5x14in": ("Legal", "na_legal"), "iso_a5_148x210mm": ("A5", "iso_a5")}


def ranges(text):
    if not text.strip():
        return ""
    result, last = [], 0
    for item in text.split(","):
        match = re.fullmatch(r"\s*([1-9]\d{0,4})(?:\s*[-–]\s*([1-9]\d{0,4}))?\s*", item)
        if not match:
            raise ValueError
        a, b = int(match[1]), int(match[2] or match[1])
        if not last < a <= b:
            raise ValueError
        last = b
        result.append(f"{a-1}-{b-1}")
    return ",".join(result)


def label(text, name=""):
    return Gtk.Label(label=text, name=name, xalign=0)


def button(text, callback, name=""):
    item = Gtk.Button(label=text, name=name)
    item.connect("clicked", callback)
    return item


def stack(spacing=10):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def parent_window(window, parent):
    if not parent:
        return
    if not re.fullmatch(r"wayland:[!-~]{1,256}", parent):
        raise ValueError
    window.realize()
    # GTK 3 does not expose the Wayland extension through introspection.
    attach = ctypes.CDLL("libgdk-3.so.0").gdk_wayland_window_set_transient_for_exported
    attach.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    if not attach(hash(window.get_window()), parent[8:].encode()):
        raise ValueError


def clear(box):
    for child in box.get_children():
        box.remove(child)


def paragraph(text, name="hint", width=39):
    item = label(text, name)
    item.set_line_wrap(True)
    item.set_max_width_chars(width)
    return item


def draw_card(widget, ctx):
    """Hardware's Jewel geometry and glass colors, painted behind GTK children."""
    w, h = widget.get_allocated_width(), widget.get_allocated_height()
    r, g, b = (1, .75, .42) if widget.get_name() == "attention" else (.49, .93, .79)
    ctx.save()
    ctx.move_to(1, 24)
    for x, y in ((24, 1), (w-1, 1), (w-1, h-24), (w-24, h-1), (1, h-1)):
        ctx.line_to(x, y)
    ctx.close_path()
    ctx.set_source_rgb(.09, .16, .24)
    ctx.fill_preserve()
    ctx.set_source_rgba(r, g, b, .82)
    ctx.set_line_width(1.7)
    ctx.stroke_preserve()
    ctx.clip()
    glow = cairo.RadialGradient(w*.5, h*.37, 0, w*.5, h*.37, h*.62)
    glow.add_color_stop_rgba(0, r, g, b, .25)
    glow.add_color_stop_rgba(1, r, g, b, 0)
    ctx.set_source(glow)
    ctx.paint()
    ctx.set_source_rgba(r, g, b, .045)
    for y in range(5, int(h*.57), 4):
        ctx.rectangle(0, y, w, 1)
    ctx.fill()
    for a, b1, c, d, e, f in ((0,0,.33,0,0,.88),(.77,0,1,0,1,.44),(.78,1,1,.32,1,1)):
        ctx.move_to(a*w, b1*h)
        ctx.line_to(c*w, d*h)
        ctx.line_to(e*w, f*h)
        ctx.fill()
    ctx.restore()
    return False


def page_icon(_, ctx):
    # A folded file symbol, never an invented preview.
    ctx.move_to(30, 8)
    for x, y in ((124, 8), (170, 54), (170, 188), (30, 188)):
        ctx.line_to(x, y)
    ctx.close_path()
    gradient = cairo.LinearGradient(30, 8, 170, 188)
    gradient.add_color_stop_rgb(0, .89, 1, .99)
    gradient.add_color_stop_rgb(1, .34, .79, .86)
    ctx.set_source(gradient)
    ctx.fill()
    ctx.set_source_rgb(.17, .5, .63)
    ctx.move_to(124, 8)
    ctx.line_to(124, 54)
    ctx.line_to(170, 54)
    ctx.fill()
    for y, length in ((85, 88), (108, 88), (131, 54)):
        ctx.rectangle(56, y, length, 6)
    ctx.fill()


def discover_local(active, *, manual=False):
    from . import print_discovery, print_pack
    desk = printing.PrintDesk.local()
    link = print_network.current(manual=True) if manual else None
    print_discovery.refresh(desk.setup(), active, network=link)
    print_pack.connect(desk._connection, active)
    return desk.names() if active() else ()


class InactiveSeat(Exception):
    pass


class Window(Gtk.Window):
    busy = sent = delivered = saving = scanning = reading = failed = False
    earliest_print = next_scan = 0
    page = 1
    fd = count = name = pin = copies = image = None
    names = ()

    def __init__(self, portal, parent, app, prepare, *, desk=None, seat=None, discover=discover_local):
        super().__init__(title="Print", decorated=False, modal=True, resizable=False)
        self.portal, self.preparing, self.prepared = portal, prepare, prepare
        self.connect("delete-event", portal.cancel)
        self.connect("key-press-event", self.key)
        parent_window(self, parent)
        self.set_name("bros-print")
        Gtk.Settings.get_default().set_property("gtk-recent-files-enabled", False)
        css = Gtk.CssProvider()
        css.load_from_path(str(UI / "print.css"))
        Gtk.StyleContext.add_provider_for_screen(self.get_screen(), css, 800)
        self.seat = seat or ui_printing.Seat()
        if not self.seat():
            raise InactiveSeat
        self.desk, self.discovery = desk, discover
        self.closed = threading.Event()
        self.lock = threading.Lock()
        self.saved = Path(GLib.get_user_state_dir()) / "bros-print" / sha256(app.encode()).hexdigest() if app else None
        self.connect("destroy", self.stop)
        frame = stack(0)
        self.add(frame)
        frame.add(Gtk.Box(name="strip", height_request=4))
        outer = Gtk.Box(spacing=28, margin=19)
        frame.add(outer)
        self.stage = stack(8)
        self.stage.connect("draw", draw_card)
        self.stage.set_size_request(398, 550)
        outer.add(self.stage)
        self.right = stack(16)
        self.right.set_size_request(420, -1)
        self.right.set_margin_end(10)
        self.right.set_valign(Gtk.Align.START)
        self.right.set_margin_top(17)
        outer.add(self.right)
        self.right.add(label("Print", "heading"))
        self.guide = label("Check your pages, then press Print.", "hint")
        self.guide.set_no_show_all(True)
        self.right.add(self.guide)
        self.form = stack(12)
        self.right.add(self.form)
        self.note = paragraph("", "note", 44)
        self.note.set_no_show_all(True)
        self.right.add(self.note)
        self.actions = Gtk.Box(spacing=9)
        self.right.add(self.actions)
        self.printers = Gtk.ComboBoxText()
        self.printers.connect("changed", self.select)
        self.pages = Gtk.Entry(placeholder_text="1–3, 5", max_length=128)
        self.some = None
        self.choices = {}
        self.empty = stack(10)
        self.empty.set_margin_bottom(18)
        searching = Gtk.Box(spacing=12)
        self.spinner = Gtk.Spinner(width_request=22, height_request=22)
        self.search = label("Looking for printers…", "sub")
        searching.add(self.spinner)
        searching.add(self.search)
        self.empty.add(searching)
        self.advice = stack(12)
        self.advice.add(paragraph("Connect a printer by cable or search this network once. A search can set up compatible printers."))
        links = Gtk.Box(spacing=10)
        links.add(button("Search once", self.discover, "outline"))
        links.add(button("Set one up in Hardware", self.hardware, "quiet"))
        self.links = links
        self.advice.show_all()
        self.advice.set_no_show_all(True)
        self.empty.add(self.advice)
        self.empty.add(links)
        links.show_all()
        links.set_no_show_all(True)
        self.spinner.set_no_show_all(True)
        self.searching(True)
        self.layout()
        self.poll_timer = GLib.timeout_add(1800, self.poll)
        self.seat_timer = GLib.timeout_add(350, self.check)
        GLib.idle_add(self.start)

    def start(self):
        if self.portal.window and not self.failed:
            self.poll()
            self.discover()
        return False

    def stop(self, *_):
        self.closed.set()
        for timer in (self.poll_timer, self.seat_timer):
            GLib.source_remove(timer)
        self.seat.close()

    def check(self):
        if not self.portal.window:
            return False
        if not self.seat():
            if self.portal.window:
                self.portal.cancel()
            return False
        return bool(self.portal.window)

    def key(self, _, event):
        if event.keyval == Gdk.KEY_Escape:
            self.portal.cancel()
            return True

    def message(self, text=""):
        self.note.set_text(text)
        self.note.set_visible(bool(text))

    def hardware(self, *_):
        if self.busy or not self.check():
            return
        try:
            subprocess.Popen([str(UI.parents[1] / "bin/bro"), "hardware", "printer"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            self.message("Couldn’t open Hardware. Try opening it from the launcher.")
            return
        self.portal.cancel()

    def searching(self, active):
        self.spinner.set_visible(active)
        if active:
            self.spinner.start()
        else:
            self.spinner.stop()
        self.search.set_text("Looking for printers…" if active else "No printers found")
        self.advice.set_visible(not active)
        self.links.set_visible(not active)

    def discover(self, *clicked):
        if self.scanning or self.closed.is_set() or self.sent or self.failed or (self.prepared and not self.preparing):
            return
        self.scanning = True
        self.searching(True)

        def worker():
            names = ()
            try:
                def active():
                    return (not self.closed.is_set() and not self.failed and (self.preparing or not self.prepared)
                            and (not clicked or bool(self.seat.unlocked())))
                if self.discovery is discover_local:
                    names = discover_local(active, manual=bool(clicked))
                else:
                    names = self.discovery(active)
            except (printing.PrintError, OSError):
                pass
            finally:
                GLib.idle_add(self.scanned, names or ())
        threading.Thread(target=worker, daemon=True).start()

    def scanned(self, names):
        if self.closed.is_set() or self.failed:
            return
        self.scanning = False
        # An earlier queue may already have been selected during the scan.
        # Append new destinations without rebuilding any controls in that case.
        if self.name and not self.busy and (self.preparing or not self.prepared):
            for name in names:
                if name not in self.names:
                    self.names = (*self.names, name)
                    self.printers.append(name, ui_printing.label("printer", name).replace("_", " "))
        self.next_scan = time.monotonic() + 8
        self.searching(False)
        self.poll()

    def poll(self):
        if self.closed.is_set() or self.sent or self.failed or self.reading:
            return True
        if self.prepared and not self.preparing and not self.name:
            return True
        if not self.names and self.next_scan and time.monotonic() >= self.next_scan:
            self.discover()
        self.reading = True
        name = self.name

        def worker():
            try:
                with self.lock:
                    if self.desk is None:
                        self.desk = printing.PrintDesk.local()
                    if name:
                        result = self.desk.observe(name)._reading
                    else:
                        result = self.desk.names(), self.desk.default()
            except (printing.PrintError, OSError):
                result = None
            GLib.idle_add(self.update_queue, name, result)
        threading.Thread(target=worker, daemon=True).start()
        return True

    def update_queue(self, name, result):
        self.reading = False
        if self.closed.is_set() or self.sent or self.failed or name != self.name:
            return
        if name:
            self.latest = result
            self.status(result)
        elif result and result[0] and not self.busy and (self.preparing or not self.prepared):
            names, default = result
            if names == self.names:
                return
            self.names = names
            try:
                last = self.saved.read_text() if self.saved else None
            except OSError:
                last = None
            selected = last if last in names else names[0] if len(names) == 1 else default
            self.printers.remove_all()
            labels = [ui_printing.label("printer", n).replace("_", " ") for n in names]
            for n, text in zip(names, labels):
                self.printers.append(n, text if labels.count(text) == 1 else n)
            if selected in names:
                self.printers.set_active_id(selected)
            else:
                self.layout()

    def select(self, *_):
        self.name = self.printers.get_active_id()
        self.pin = None
        self.choices = {}
        self.copies = None
        if self.name:
            try:
                with self.lock:
                    self.pin = self.desk.observe(self.name)._reading
                    self.attrs = printing._call(self.desk._connection.getPrinterAttributes, self.name,
                        requested_attributes=[key + suffix for key in ("media", "sides", "print-color-mode",
                            "copies", "media-source") for suffix in ("-supported", "-default")] +
                            ["media-col-default", "document-format-supported"])
                copies = self.attrs.get("copies-supported", ())
                if isinstance(copies, (tuple, list)) and len(copies) == 2 and copies[1] > 1:
                    self.copies = Gtk.SpinButton.new_with_range(1, min(99, copies[1]), 1)
                self.choice("Color", "print-color-mode", {"color": "Color", "monochrome": "Black and white"})
                self.choice("Both sides", "sides", {"one-sided": "Off", "two-sided-long-edge": "Long edge",
                                                    "two-sided-short-edge": "Short edge"})
                if self.preparing:
                    self.choice("Paper", "media", {k: v[0] for k, v in PAPERS.items()})
                self.choice("Tray", "media-source", {"auto": "Automatic", "main": "Main", "manual": "Manual",
                                                    "tray-1": "Tray 1", "tray-2": "Tray 2"})
            except printing.PrintError:
                self.pin = None
        self.latest = self.pin
        self.layout()

    def choice(self, title, key, labels):
        values = printing._many(self.attrs.get(key + "-supported"))
        available = [v for v in labels if v in values]
        if not available:
            return
        field = Gtk.ComboBoxText()
        for value in available:
            field.append(value, labels[value])
        default = self.attrs.get(key + "-default")
        field.set_active_id(default if default in available else available[0])
        field.title = title
        if key == "print-color-mode":
            field.connect("changed", self.tint)
        self.choices[key] = field

    def row(self, title, widget):
        row = Gtk.Box(spacing=8)
        item = label(title, "key")
        item.set_size_request(100, -1)
        row.add(item)
        widget.get_accessible().set_name(title)
        row.pack_start(widget, True, True, 0)
        self.form.add(row)

    def layout(self):
        cursor = self.pages.get_position() if self.pages.has_focus() else None
        # GTK destroys the children of discarded rows, including combo models.
        for field in (self.printers, self.pages, self.some, self.copies, *self.choices.values()):
            if field is not None and field.get_parent():
                field.get_parent().remove(field)
        clear(self.form)
        fixed = self.prepared and not self.preparing
        if self.names:
            self.row("Printer", label(self.printers.get_active_text() or "Save as PDF") if fixed else self.printers)
        elif not fixed:
            self.form.add(self.empty)
        if self.copies:
            self.row("Copies", self.copies)
        if fixed:
            summary = paragraph(self.pages.get_text() if self.some.get_active() else "All pages", "", 29)
            summary.set_line_wrap_mode(2)
            self.row("Pages", summary)
        elif self.preparing:
            modes = Gtk.Box(spacing=6, homogeneous=True)
            partial = self.some and self.some.get_active()
            all_pages = Gtk.RadioButton.new_with_label(None, "All pages")
            self.some = Gtk.RadioButton.new_with_label_from_widget(all_pages, "Some pages")
            for option in (all_pages, self.some):
                option.set_mode(False)
                modes.add(option)
            if partial:
                self.some.set_active(True)
            self.some.connect("toggled", self.range_mode)
            self.row("Pages", modes)
            self.row("", self.pages)
            self.pages.get_accessible().set_name("Page numbers")
            self.pages.get_parent().set_no_show_all(True)
            self.range_mode()
        for key, field in self.choices.items():
            if key == "media" and fixed:
                self.row(field.title, label(field.get_active_text()))
            elif len(field.get_model()) > 1:
                self.row(field.title, field)
        if self.image is None:
            self.card()
        else:
            self.tint()
            if self.name:
                self.form.add(self.warning)
                self.status(self.latest)
        self.guide.set_visible(self.image is not None and bool(self.name))
        self.buttons()
        self.show_all()
        if cursor is not None and self.preparing:
            self.pages.grab_focus()
            self.pages.set_position(cursor)

    def range_mode(self, toggle=None):
        row = self.pages.get_parent()
        if row:
            self.pages.show()
            row.set_visible(self.some.get_active())
            if self.some.get_active() and toggle is not None:
                self.pages.grab_focus()

    def card(self):
        clear(self.stage)
        group = stack(9)
        group.set_valign(Gtk.Align.CENTER)
        group.set_halign(Gtk.Align.CENTER)
        if self.name:
            art = Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(
                str(UI / "glass/printer.svg"), 310, 232, True))
            title = label(self.printers.get_active_text(), "device")
            title.set_max_width_chars(23)
            title.set_ellipsize(3)
            title.set_xalign(.5)
            group.add(art)
            group.add(title)
            self.state = label("", "ok")
            self.state.set_xalign(.5)
            group.add(self.state)
            self.help = paragraph("", "help", 33)
            self.help.set_justify(Gtk.Justification.CENTER)
            self.help.set_xalign(.5)
            group.add(self.help)
            self.status(self.latest)
        else:
            self.stage.set_name("stage")
            icon = Gtk.DrawingArea(width_request=200, height_request=200, halign=Gtk.Align.CENTER)
            icon.connect("draw", page_icon)
            group.add(icon)
            title = label("No printer yet", "device")
            title.set_xalign(.5)
            group.add(title)
            group.add(label("You can still save it as a PDF.", "ok"))
        self.stage.pack_start(group, True, True, 0)

    def status(self, reading):
        if not reading or not self.pin or reading.identity != self.pin.identity:
            state, help_text = "Printer unavailable", "Check the printer and try again."
        else:
            q = reading.view
            state = q.reason or q.state
            help_text = printing.HELP.get(q.reason, "")
            if state == "Out of paper":
                help_text = "Load paper in the tray. Your pages will wait until there’s paper."
            elif not q.accepting:
                state = "Paused"
                help_text = "The printer isn’t accepting jobs. Check it in Hardware."
        if self.image is None:
            good = state in ("Ready", "Printing") and not help_text
            self.state.set_name("ok" if good else "warn")
            self.state.set_text(state)
            self.help.set_text(help_text)
            self.stage.set_name("stage" if good else "attention")
            self.stage.queue_draw()
        else:
            if state == "Out of paper":
                help_text = "Your pages will wait until there’s paper."
            self.warning.set_text((state + ". " + help_text) if help_text else "")
            # One problem at a time: a refused press already says why.
            self.warning.set_visible(bool(help_text) and not self.note.get_visible())

    def buttons(self):
        clear(self.actions)
        self.actions.add(button("Cancel", self.portal.cancel))
        if self.name:
            action = button("Preview pages" if self.preparing else "Print", self.proceed, "primary")
            self.actions.pack_end(action, False, False, 0)
        self.actions.pack_end(button("Save as PDF", self.save, "" if self.name else "primary"), False, False, 0)
        self.actions.show_all()

    def proceed(self, *_):
        if self.busy or self.sent or not self.check():
            return
        if not self.preparing:
            if time.monotonic() >= self.earliest_print:
                self.send()
            return
        try:
            pages = ranges(self.pages.get_text()) if self.some.get_active() else ""
            if self.some.get_active() and not pages:
                raise ValueError
        except ValueError:
            self.saving = False
            self.message("Enter pages in order, like 1–3, 5.")
            return
        settings = {"n-copies": "1", "print-pages": "ranges" if pages else "all",
                    "output-file-format": "pdf"}
        if pages:
            settings["page-ranges"] = pages
        setup = Gtk.PageSetup.new_from_gvariant(self.portal.setup) or Gtk.PageSetup()
        if "media" in self.choices:
            paper = self.choices["media"].get_active_id()
            setup.set_paper_size_and_default_margins(Gtk.PaperSize.new(PAPERS[paper][1]))
            for side in ("top", "bottom", "left", "right"):
                margin = self.attrs.get("media-col-default", {}).get("media-" + side + "-margin")
                if type(margin) is int and 0 <= margin < 5000:
                    getattr(setup, "set_" + side + "_margin")(margin / 100, Gtk.Unit.MM)
        self.busy = True
        self.preparing = False
        self.form.set_sensitive(False)
        self.waiting()
        self.earliest_print = time.monotonic() + .65
        self.message("Preparing pages…")
        self.portal.prepare(settings, setup.to_gvariant())

    def waiting(self):
        self.busy = True
        self.form.set_sensitive(False)
        clear(self.actions)
        self.actions.add(button("Cancel", self.portal.cancel))
        self.actions.show_all()

    def refused(self, message):
        self.failed = True
        self.waiting()
        self.form.hide()
        self.guide.hide()
        clear(self.stage)
        self.stage.set_name("attention")
        icon = Gtk.DrawingArea(width_request=200, height_request=200, halign=Gtk.Align.CENTER,
                               valign=Gtk.Align.CENTER)
        icon.connect("draw", page_icon)
        self.stage.pack_start(icon, True, True, 0)
        self.stage.show_all()
        self.actions.get_children()[0].set_label("Close")
        self.message(message)

    def preview(self, fd):
        self.fd = fd
        self.waiting()
        self.message("Preparing pages…")
        source, page, count = os.dup(fd), self.page, self.count

        def worker():
            try:
                result = print_document.render(source, page, count)
            except Exception:
                result = None
            finally:
                os.close(source)
            GLib.idle_add(self.loaded, result)
        threading.Thread(target=worker, daemon=True).start()

    def loaded(self, result):
        if not self.portal.window:
            return
        if not result:
            self.refused("Couldn’t open this PDF. Close this window and try printing fewer pages.")
            return
        self.busy = False
        self.message()
        self.form.set_sensitive(True)
        clear(self.stage)
        self.stage.set_name("stage")
        self.count, w, h, pixels = result
        pix = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(pixels), GdkPixbuf.Colorspace.RGB,
                                              False, 8, w, h, w*3)
        scale = min(360/w, 465/h)
        self.original = pix.scale_simple(max(1, int(w*scale)), max(1, int(h*scale)), 2)
        self.image = Gtk.Image()
        self.stage.pack_start(self.image, True, True, 8)
        nav = Gtk.Box(spacing=15, halign=Gtk.Align.CENTER, margin_bottom=13)
        back = button("←", lambda *_: self.turn(-1), "arrow")
        forward = button("→", lambda *_: self.turn(1), "arrow")
        back.get_accessible().set_name("Previous page")
        forward.get_accessible().set_name("Next page")
        back.set_sensitive(self.page > 1)
        forward.set_sensitive(self.page < self.count)
        nav.add(back)
        nav.add(label(f"Page {self.page} of {self.count}"))
        nav.add(forward)
        self.stage.add(nav)
        self.warning = paragraph("", "note")
        self.warning.set_no_show_all(True)
        self.layout()
        if self.saving:
            self.saving = False
            self.save()

    def tint(self, *_):
        if self.image is not None:
            mode = self.choices.get("print-color-mode")
            pix = self.original
            if mode and mode.get_active_id() == "monochrome":
                pix = self.original.copy()
                self.original.saturate_and_pixelate(pix, 0, False)
            self.image.set_from_pixbuf(pix)

    def turn(self, delta):
        if not self.busy and not self.sent:
            self.page += delta
            self.preview(self.fd)

    def save(self, *_):
        if self.busy or self.sent:
            return
        if self.preparing:
            self.saving = True
            self.proceed()
            return
        chooser = Gtk.FileChooserDialog(title="Save as PDF", transient_for=self, modal=True,
                                        action=Gtk.FileChooserAction.SAVE, destroy_with_parent=True)
        chooser.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.ACCEPT)
        directory = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS)
        chooser.set_current_folder(directory if directory and os.path.isdir(directory) else str(Path.home()))
        chooser.set_current_name("Document.pdf")

        def chosen(dialog, response):
            path = dialog.get_filename()
            dialog.destroy()
            if response != Gtk.ResponseType.ACCEPT or not path or not self.check():
                return
            try:
                with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
                    out.writelines(print_document.chunks(self.fd, os.fstat(self.fd).st_size))
            except OSError:
                self.message("Couldn’t save here. Choose a new name or folder.")
                return
            self.portal.finish(0)
        chooser.connect("response", chosen)
        chooser.show_all()

    def send(self):
        if not self.name or self.sent or self.fd is None or self.busy:
            return
        self.busy = True
        try:
            with self.lock:
                current = self.desk.observe(self.name)._reading
            if not self.pin or not all(self.pin.identity) or current.identity != self.pin.identity:
                raise printing.Changed("The printer changed. Reopen Print to choose it again.")
            if not current.view.accepting:
                raise printing.Changed("The printer isn’t accepting jobs. Check it and try again.")
            if "application/pdf" not in self.attrs.get("document-format-supported", ()):
                raise printing.Changed("This printer can’t print a PDF. Choose Save as PDF.")
            if not self.check():
                return
        except printing.PrintError as error:
            self.busy = False
            why = str(error) if isinstance(error, printing.Changed) else "Check the printer and try again."
            self.warning.hide()
            self.message("Nothing sent. " + why)
            return
        options = {key: field.get_active_id() for key, field in self.choices.items()}
        if self.copies:
            options["copies"] = str(self.copies.get_value_as_int())
        # From the first call into the spooler a lost reply might conceal a job.
        # Never offer a second attempt in this conversation.
        self.sent = True
        self.stage.set_sensitive(False)
        self.form.set_sensitive(False)
        try:
            with self.lock:
                number = printing._call(self.desk._connection.printFile, self.name,
                                        f"/proc/self/fd/{self.fd}", "Document", options)
            if type(number) is not int or number < 1:
                raise printing.Unverified
        except printing.PrintError:
            self.message("Couldn’t confirm printing. Check the queue in Hardware before trying again.")
            clear(self.actions)
            self.actions.add(button("Close", self.portal.cancel))
            self.actions.show_all()
            return
        self.delivered = True
        if self.saved:
            try:
                self.saved.parent.mkdir(mode=0o700, exist_ok=True)
                self.saved.write_text(self.name)
            except OSError:
                pass
        self.message("Sent to the printer")
        self.actions.set_sensitive(False)
        GLib.timeout_add(1100, lambda: self.portal.finish(0))
