"""Studio and spoken requests open the same personal file review."""
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("bigbro", "core/lib", "lingo/lib", "")]
import backpack as b
import backpack_drive as drives
from backpack_drive import date, status
import job_power

if __name__ == "__main__" and sys.argv[1:] == ["offer"]:
    if os.getenv("HYPRBRO_NO_LIVE") != "1":
        drives.offer()
    sys.exit(0)

if __name__ == "__main__" and sys.argv[1:] == ["status"]:
    print(status())
    sys.exit(0)

import gi
gi.require_version("Gtk","3.0")
gi.require_version("Gdk","3.0")
from gi.repository import Gtk, Gdk, GdkPixbuf, Pango, GLib

ART=Path(__file__).parent / "customize/backpack.svg"
def styles():
    provider=Gtk.CssProvider()
    provider.load_from_data(b"""
window, #page { background: #111c28; color: #edf3f6; font: 15px Inter, sans-serif; }
#page { background-image: linear-gradient(128deg,#1b3340,#111e2b 52%,#171e30); padding: 22px 32px; }
#header { font-weight: 900; font-size: 31px; color: #ffeed6; }
#brand { color:#ffbd72; font: bold 13px 'Chakra Petch',sans-serif; letter-spacing: 1.4px; }
#small { font-size: 14px; color: #bfceda; }
#title { font-weight: bold; font-size: 18px; }
#number { font-size: 24px; font-weight: 800; color: #ffcf92; }
#value { font-size: 14px; color:#a2ede0; font-weight:bold; }
#plan { border: 1px solid #486071; border-radius: 14px; background: linear-gradient(140deg,#243c4b,#1d2b40); padding: 20px; }
button { color: #d5e4ec; background: #213444; border: 1px solid #526e7f; border-radius: 8px; padding: 9px 16px; box-shadow:none; text-shadow:none; }
button:hover { background: #344c5c; }
button:focus, checkbutton:focus { outline-color: #ffdc93; outline-offset: -3px; outline-width: 2px; outline-style: solid; }
button:disabled { opacity:.5; }
#go { color:#2c2116; background:linear-gradient(#ffd08e,#ffac59); border-color: #ffd092; padding:12px 20px; font-weight:800; }
#go:hover { background:#ffe0a8; }
#add { color:#a2ede0; background:none; padding:5px 10px; border-color:#44706f; font-size:14px; }
checkbutton { padding:7px 2px; }
treeview.view check, checkbutton check { min-width:17px; min-height:17px; margin-right:10px; background:#0e1a2a; border:1px solid #88a6af; border-radius:5px; }
treeview.view check:checked, checkbutton check:checked { color:#12242c; background:#88e0d1; border-color:#86f5de; -gtk-icon-shadow:none; }
treeview {background:#152431;color:#edf3f6;padding:6px;} treeview:selected {background:#305364;color:white;} entry {background:#132431;color:#edf3f6;caret-color:#ffbd72;border-color:#466070;} viewport {background:transparent;} #date:checked {background:#30565d;border-color:#83ddd2;}
spinbutton, spinbutton entry { color:#edf3f6; background:#132431; border-color:#496477; }
spinbutton button { border-radius:0; border:0; border-left:1px solid #496477; padding:4px 8px; }
separator { background:#385061; }
""")
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),provider,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

def text(value, style="",expand=False):
    item=Gtk.Label(label=value,xalign=0)
    item.set_name(style)
    if expand:
        item.set_hexpand(True)
        item.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        item.set_tooltip_text(value)
    return item

def box(*items, space=10, vertical=False, style=""):
    b=Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=space)
    b.set_name(style)
    for i in items: b.add(i)
    return b

def col(*items, **kw):
    return box(*items,vertical=True,**kw)

def button(title,style="",action=None):
    b=Gtk.Button(label=title)
    b.set_name(style)
    b.set_valign(Gtk.Align.CENTER)
    if action: b.connect("clicked",lambda _:action())
    return b

def tick(title,on=True,amount=""):
    w=Gtk.CheckButton()
    w.set_active(on)
    w.add(box(text(title,"",True),text(amount,"small")))
    return w

def header(status, action, title="Backpack"):
    logo=Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_size(str(ART),96,96))
    return box(logo,col(text("BrOS STUDIO    /    PERSONAL FILES","brand"),text(title,"header"),
                        text(status,"small",True),space=4),action,space=18)


def amount(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000:
            return f"{n:.1f} {unit}" if 0 < n < 10 and unit != "B" else f"{n:.0f} {unit}"
        n /= 1000
    return f"{n:.1f} PB"


def duration(seconds):
    if seconds < 60:
        return "under a minute"
    return f"{round(seconds / 60)} min" if seconds < 3600 else f"{seconds / 3600:.1f} hr"


def scroll(item, height=190):
    frame = Gtk.ScrolledWindow()
    frame.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    frame.set_min_content_height(height)
    frame.set_vexpand(True)
    frame.add(item)
    return frame


class Restore(Gtk.Box):
    def __init__(self, pack, snaps, rates, back, submit, trusted=True):
        self.trusted = trusted
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.set_name("page")
        self.pack, self.rates, self.submit = pack, rates, submit
        self.add(header("From " + pack.disk.path.name + "   ·   USB drive", button("Back to Backpack", "", back), "Restore files"))
        self.add(Gtk.Separator())
        self.dates = col(space=8)
        self.dates.set_size_request(205, -1)
        self.query = Gtk.SearchEntry(placeholder_text="Find a file or folder")
        self.query.set_hexpand(True)
        self.query.connect("search-changed", self.find)
        self.listing = Gtk.ListStore(bool, str, str, str, str)
        self.filtered = self.listing.filter_new()
        self.filtered.set_visible_func(lambda model, it, _:
                                       self.query.get_text().casefold() in model[it][1].casefold())
        self.view = Gtk.TreeView(model=self.filtered, headers_visible=False)
        toggle = Gtk.CellRendererToggle()
        toggle.connect("toggled", self.toggle)
        self.view.append_column(Gtk.TreeViewColumn("", toggle, active=0))
        for i in range(1, 4):
            cell = Gtk.CellRendererText()
            cell.set_property("foreground", ("#edf3f6", "#95e2d6", "#bfceda")[i - 1])
            column = Gtk.TreeViewColumn("", cell, text=i)
            if i == 2:
                column.add_attribute(cell, "foreground", 4)
            if i == 1:
                cell.set_property("ellipsize", Pango.EllipsizeMode.MIDDLE)
                column.set_expand(True)
            self.view.append_column(column)
        self.view.set_tooltip_column(1)
        self.view.connect("row-activated", lambda _, path, __: self.toggle(None, path))
        self.all = button("Select all", "add", self.select)
        panel = col(box(self.query, self.all), scroll(self.view))
        panel.set_hexpand(True)
        self.add(box(col(text("Pick a date", "title"), scroll(self.dates)), panel, space=24))
        self.where = text("", "title", True)
        self.summary = text("", "value", True)
        self.check = tick("Verify restored files", b.copy_checks.enabled())
        self.check.connect("toggled", self.refresh)
        self.go = button("Restore files", "go", self.start)
        self.detail = text("", "small", True)
        self.add(box(col(self.where, self.summary, self.detail),
                     self.check, self.go, style="plan"))
        self.current = None
        for snap in snaps:
            item = Gtk.ToggleButton()
            item.set_name("date")
            item.add(col(text(date(snap.date, "%b %-d, %Y"), "title"),
                         text(date(snap.date, "%-I:%M %p") + (f"  ·  {len(snap.files):,} files" if snap.checked else "  ·  Unchecked"),
                              "small"), space=4))
            item.connect("clicked", self.choose, snap)
            self.dates.add(item)
        self.dates.get_children()[0].clicked()

    def find(self, *_):
        self.filtered.refilter()
        self.refresh()

    def choose(self, item, snap):
        if not item.get_active():
            if item == self.current:
                item.set_active(True)
            return
        if item == self.current:
            return
        old, self.current = self.current, item
        if old:
            old.set_active(False)
        self.snap = snap
        self.listing.clear()
        self.picked = set()
        self.total = 0
        self.original = set()
        with b.home(self.pack) as base:
            self.target = b.recovery_name(base, snap)
            priority = {"Deleted or moved": 0, "Newer on this PC": 1}
            rows = [(b.location(base, p, r, self.trusted), p, r) for p, r in snap.files.items()]
            for state, path, row in sorted(rows, key=lambda x: (priority.get(x[0], 2), x[1])):
                if state == "Deleted or moved":
                    self.original.add(path)
                color = {"Deleted or moved": "#ffca88", "Still here": "#bfceda"}.get(state, "#95e2d6")
                self.listing.append([False, path, state, amount(row["stamp"][3]), color])
        self.refresh()

    def mark(self, row, value):
        if row[0] == value:
            return
        row[0] = value
        (self.picked.add if value else self.picked.discard)(row[1])
        self.total += (1 if value else -1) * self.snap.files[row[1]]["stamp"][3]

    def toggle(self, _, path):
        row = self.filtered[path]
        self.mark(self.listing[self.filtered.convert_path_to_child_path(row.path)], not row[0])
        self.refresh()

    def select(self):
        value = self.all.get_label() != "Clear"
        for row in self.filtered:
            self.mark(self.listing[self.filtered.convert_path_to_child_path(row.path)], value)
        self.refresh()

    def refresh(self, *_):
        count = len(self.picked)
        self.all.set_label("Clear" if len(self.filtered) and all(row[0] for row in self.filtered) else "Select all")
        self.go.set_sensitive(bool(count))
        back = self.picked & self.original
        folders = {str(Path(p).parent) for p in back}
        if not count:
            where, detail = "Restore files", "Select a file to see where it will go."
        elif len(back) == count:
            where = "Back to " + (next(iter(folders)) if len(folders) == 1 else "original folders")
            detail = Path(next(iter(back))).name if count == 1 else "Missing files return to their original folders."
        elif not back:
            where = "To Home   /   " + self.target
            detail = "Your copy stays here. This version goes in a new folder."
        else:
            where = f"{len(back)} back in their folders"
            detail = f"{count - len(back)} to Home / {self.target}"
        self.where.set_text(where)
        self.where.set_tooltip_text(where)
        self.detail.set_text(detail)
        self.detail.set_tooltip_text(detail)
        seconds, _ = self.rates.estimate(self.total, count, self.check.get_active())
        self.summary.set_text((f"{count:,} selected   ·   {amount(self.total)}   ·   {duration(seconds)}"
                               if count else "Choose files to see size and time"))

    def start(self):
        self.submit(self.snap, sorted(self.picked), self.check.get_active(), self.original, self.target)


def left_out(links):
    """A linked folder looks like any other in Files, so its missing copy needs saying by name."""
    if not links:
        return ""
    names = list(links)
    if len(names) == 1:
        return f"Left out: {names[0]} is a link to {links[names[0]]}. Only folders that are really in Home are copied."
    more = f" and {len(names) - 3} more" if len(names) > 3 else ""
    listed = ", ".join(names[:3]) + more if more else ", ".join(names[:-1]) + " and " + names[-1]
    return f"Left out: {listed} are links to other places. Only folders that are really in Home are copied."


class Backup(Gtk.Box):
    def __init__(self, plan, groups, add, restore, submit, change):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=11)
        self.set_name("page")
        self.plan, self.submit = plan, submit
        self.add(header(status(), button("Restore files", "", restore)))
        self.add(Gtk.Separator())
        rows = col(space=4)
        self.options = {}
        for group in dict.fromkeys([*b.DEFAULT, *groups]):
            size = sum(st[3] for st in plan.select([group]).values())
            item = tick(group, group in groups, "Too many files" if group in plan.large else amount(size))
            if group == b.DEFAULT[-1]:
                item.set_tooltip_text("Deck, personal changes, Big Bro, Top Shelf, Files and appearance settings")
            if group in plan.large:
                # Still ticked underneath, so the choice is remembered for when the folder fits.
                item.set_inconsistent(True)
                item.set_sensitive(False)
            self.options[group] = item
            rows.add(item)
            item.connect("toggled", self.refresh)
        self.kept = text("", "value", True)
        exclusions = text("Downloads and games are left out by default.", "small", True)
        if plan.skipped:
            exclusions.set_text(f"{len(plan.skipped)} unavailable or excluded  ·  Hover for details")
            exclusions.set_tooltip_text("\n".join(map(ascii, plan.skipped[:40])))
        if plan.large:
            exclusions.set_text(f"Left out, over {b.usb.MAX_ENTRIES:,} files: {', '.join(plan.large)}")
        self.links = text("", "small")
        self.links.set_line_wrap(True)
        self.links.set_max_width_chars(50)
        self.links.set_no_show_all(True)
        left = col(box(text("What to keep", "title", True), button("+  Add folder", "add", add)),
                   scroll(rows), self.kept, self.links, exclusions)
        left.set_hexpand(True)
        self.amount = text("", "number")
        self.count = text("", "small")
        self.check = tick("Check every file", plan.preference is not False)
        self.check.connect("toggled", self.refresh)
        self.time = text("", "small")
        self.time.set_line_wrap(True)
        self.time.set_lines(2)
        self.time.set_max_width_chars(40)
        pack = plan.pack
        self.limit = Gtk.SpinButton.new_with_range(0, pack.capacity / b.GB, .1)
        self.limit.set_digits(1)
        self.limit.connect("output", self.format_limit)
        self.limit.set_value(drives.saved().get("limit", pack.capacity // 10) / b.GB)
        self.limit.set_tooltip_text("Space for older versions in GB. Zero keeps only the current backup.")
        self.go = button("Back up now", "go", self.start)
        title = text("TO " + pack.disk.path.name.upper() + "   ·   USB", "brand", True)
        right = col(box(title, button("Change", "add", change)),
                    text("Connected   ·   " + amount(pack.disk.free) + " available", "small"),
                    Gtk.Separator(), self.amount, self.count, self.check, self.time, Gtk.Separator(),
                    box(text("Older versions  ·  Up to"), self.limit, text("GB")),
                    text("Oldest go first.", "small"), self.go, style="plan", space=7)
        right.set_size_request(385, -1)
        self.add(box(left, right, space=26))
        self.add(text("Anyone with this drive can read the copies.", "small"))
        self.refresh()

    @staticmethod
    def format_limit(spin):
        spin.set_text(f"{spin.get_value():.1f}".removesuffix(".0"))
        return True

    def groups(self):
        return [g for g, item in self.options.items() if item.get_active()]

    def refresh(self, *_):
        plan = self.plan
        selected = plan.select(self.groups())
        changes = plan.changes(selected)
        size = sum(st[3] for st in changes.values())
        total = sum(st[3] for st in selected.values())
        self.kept.set_text(f"{amount(total)} selected   ·   {len(selected):,} files")
        links = plan.linked(self.groups())
        self.links.set_text(left_out(links))
        self.links.set_tooltip_text("\n".join(f"{name}  →  {there}" for name, there in links.items()))
        self.links.set_visible(bool(links))
        self.amount.set_text(amount(size) + " to copy")
        since = " since " + date(plan.previous.date, "%b %-d") if plan.previous else ""
        self.count.set_text(f"{len(changes):,} new or changed" + since)
        recheck = total - size
        seconds, extra = plan.rates.estimate(size, len(selected), self.check.get_active(), recheck)
        hint = ("About " + duration(seconds) if seconds >= 60 else "Under a minute")
        if self.check.get_active():
            hint += (", including " + duration(extra) + " to check." if extra >= 60 else ", including checks.")
        else:
            hint += ". Sizes only. Damage can go unnoticed."
        disk = plan.pack.disk
        room = plan.required(selected) + disk.margin < (plan.free if plan.free is not None else disk.free)
        fits = len(selected) <= b.usb.MAX_ENTRIES
        if not fits:
            hint = f"One backup holds up to {b.usb.MAX_ENTRIES:,} files. Choose fewer folders."
        elif not room:
            hint = "This drive is short on space. Choose fewer folders or another drive."
        self.time.set_text(hint)
        self.go.set_sensitive(bool(selected) and room and fits)

    def start(self):
        self.limit.update()
        self.submit(self.groups(), self.check.get_active(), int(self.limit.get_value() * b.GB))


ERRORS = {
    "drive": "The drive changed or disconnected. Reconnect the same drive and try again.",
    "read_only": "This drive is read-only. You can still restore files.",
    "full": "There isn’t room for this copy. Free some space or choose fewer files.",
    "verify": "This drive changed some of what was saved. Your original is still here. Try another drive.",
    "unsupported": "This drive can’t read files back directly. Try another drive.",
    "size": "A file is too large for the drive or has changed size. Check the files and try again.",
    "changed": "The backup changed while it was open. Check the drive and try again.",
    "empty": "There are no files to copy. Choose a folder with files in it.",
    "index": "The backup list is damaged. Try a different backup.",
    "corrupt": "A saved file no longer matches the backup. Try another date.",
    "limit": "There are too many files to review at once. Choose fewer folders.",
    "clock": "The latest backup is in the future. Check this computer’s clock.",
    "stop": "Copy stopped. Files already restored are in place. You can try again.",
}


class Window(Gtk.Window):
    def __init__(self, mode="backup"):
        super().__init__(title="Backpack")
        self.set_default_size(900, 610)
        self.connect("destroy", lambda *_: Gtk.main_quit())
        self.connect("delete-event", self.close_request)
        self.stop = threading.Event()
        self.active = self.leaving = False
        self.resume = None
        self.mount_watch = None
        self.open(mode)

    def page(self, child):
        if self.get_child():
            self.remove(self.get_child())
        self.add(child)
        self.show_all()

    def close_request(self, *_):
        if self.active:
            # The step under way ends safely first, then the window goes. No second close.
            self.leaving = True
            self.stop.set()
            return True
        self.stop_watch()
        return False

    def panel(self, title, note, *buttons, details=None, finished=False):
        self.note = text(note, "small")
        self.note.set_line_wrap(True)
        self.note.set_max_width_chars(74)
        body = col(text(title, "number"), self.note, style="plan", space=20)
        if details:
            names = text("\n".join(details), "small")
            names.set_line_wrap(True)
            names.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            names.set_max_width_chars(74)
            body.add(scroll(names, 120) if len(details) > 4 or max(map(len, details)) > 74 else names)
        body.add(box(*buttons))
        summary = status(show_check=not details)
        action = Gtk.Box() if finished else button("Close", "", self.close)
        self.page(col(header(summary, action), Gtk.Separator(),
                      body,
                      style="page", space=24))

    def job(self, title, work, done, *, copying=False):
        self.stop_watch()
        self.stop.clear()
        self.active = True
        self.shown = 0
        self.panel(title, "Preparing your files…", button("Stop", "", self.stop.set))

        def finish(value, error):
            self.active = False
            if self.leaving:
                self.destroy()
            elif error:
                self.failed(error)
            else:
                try:
                    done(value)
                except Exception as exc:
                    self.failed(exc)

        def run():
            try:
                if copying:
                    with job_power.hold("Copying personal files"):
                        result = work()
                else:
                    result = work()
                GLib.idle_add(finish, result, None)
            except Exception as exc:
                GLib.idle_add(finish, None, exc)
        threading.Thread(target=run, daemon=True).start()

    def progress(self, phase, event):
        if self.stop.is_set() and phase != "published":
            raise b.Refused("stop")
        if time.monotonic() - self.shown > .12:
            self.shown = time.monotonic()
            line = "Reviewing files…"
            if isinstance(event, b.copier.Progress):
                verb = {"verify": "Checking", "write": "Copying", "repair": "Repairing"}[event.phase]
                line = f"{verb} {phase}   ·   {amount(event.done)} of {amount(event.size)}"
            elif phase == "file":
                line = "Saved " + event
            GLib.idle_add(self.note.set_text, line)

    def stop_watch(self):
        if self.mount_watch:
            source, mounts = self.mount_watch
            GLib.source_remove(source)
            mounts.close()
            self.mount_watch = None

    def watch_mounts(self, again):
        """Call again once, when a drive opens or leaves."""
        def once():
            if self.mount_watch:
                self.stop_watch()
                again()

        def changed(*_):
            GLib.idle_add(once)
            return GLib.SOURCE_CONTINUE

        self.stop_watch()
        mounts = open("/proc/self/mountinfo", "rb")
        self.mount_watch = GLib.io_add_watch(mounts, GLib.PRIORITY_DEFAULT, GLib.IO_PRI, changed), mounts

    def wait_for_drive(self):
        def retry():
            self.job("Continuing your backup", lambda: b.resume(*self.resume, self.progress),
                     lambda result: self.saved(self.resume[0], self.resume[1], result), copying=True)

        self.panel("Backup paused", b.PAUSED, button("Stop", "", self.close),
                   button("Try again", "go", retry))
        self.watch_mounts(retry)

    def failed(self, error):
        if self.resume and b.interrupted(error):
            self.wait_for_drive()
            return
        self.resume = None
        reason = error.args[0] if isinstance(error, b.Refused) else ""
        if isinstance(error, OSError) and error.errno in (28, 122):
            reason = "full"
        if reason == "verify":
            drives.remember(unreliable=True)
        self.panel("Couldn’t finish" if reason != "stop" else "Stopped",
                   ERRORS.get(reason, "BrOS couldn’t confirm the files and drive. Check both and try again."),
                   button("Try again", "", self.open), button("Restore files", "", lambda: self.open("restore")))

    def open(self, mode="backup"):
        if mode == "stop":
            self.stopping(self.close)
            return

        def look():
            packs = list(drives.available())
            return packs, drives.others(packs)

        self.job("Looking for your drive", look, lambda found: self.pick(*found, mode))

    def pick(self, packs, others, mode):
        pack = drives.known(packs, drives.saved().get("key"))
        if mode == "restore" and pack:
            self.recover(pack, b.account(pack)[0])
        elif mode == "backup" and pack and pack.disk.writable:
            self.plan(pack, b.choices())
        else:
            self.choose_drive(packs, others, mode)

    def choose_drive(self, packs, others, mode):
        lines = col(space=12)
        config = drives.saved()
        using = config.get("key")
        stop = button("Stop using it", "add", lambda: self.stopping(lambda: self.open(mode)))
        if using and not drives.known(packs, using) and mode != "restore":
            lines.add(box(text(f"{config.get('label', 'Your drive')}   ·   Your Backpack   ·   Not connected", "title", True), stop))
        for pack in packs:
            disk = pack.disk
            label = f"{disk.path.name}   ·   {amount(pack.capacity)}   ·   {disk.fs}"
            if pack.key == using:
                label += "   ·   Your Backpack"
            row = box(text(label, "title", True), button("Find backups", "", lambda p=pack: self.browse(p)))
            if disk.writable and mode != "restore" and pack.key == using:
                row.add(stop)
                row.add(button("Keep using it", "add", self.open))
            elif disk.writable and mode != "restore" and drives.earlier(pack.key):
                row.add(button("Delete backups", "", lambda p=pack: self.look_before_deleting(p.key)))
                row.add(button("Use again", "add", lambda p=pack: self.use_again(p.key)))
            elif disk.writable and mode != "restore":
                row.add(button("Use as Backpack", "add", lambda p=pack: self.confirm(p)))
            elif not disk.writable:
                row.add(text("Read-only", "small"))
            lines.add(row)
        for name, why in others:
            reason = text(why, "small")
            reason.set_line_wrap(True)
            reason.set_max_width_chars(70)
            lines.add(col(text(name, "title", True), reason, space=3))
        self.page(col(header(status(), button("Check again", "", lambda: self.open(mode))), Gtk.Separator(),
                      text("Choose a drive" if packs else "Connect your Backpack", "number"),
                      text("Open the drive in Files first. BrOS needs a separate USB drive with a unique serial number.", "small"),
                      scroll(lines), button("Back", "", self.open) if mode != "backup" else button("Close", "", self.close),
                      style="page", space=18))
        if not packs:
            self.watch_mounts(lambda: self.open(mode))      # it asked for the drive, so it notices the drive

    def confirm(self, pack):
        self.panel("Use " + pack.disk.path.name + " as your Backpack?",
                   f"{pack.disk.path}   ·   {amount(pack.capacity)}   ·   {pack.disk.fs}\n"
                   "BrOS will create a new backup folder and test the speed with a temporary 2 MB file. "
                   "When this drive opens in Files, you’ll get one offer to back up. Existing backups stay in place.",
                   button("Cancel", "", self.open),
                   button("Use as Backpack", "go", lambda: self.job("Preparing Backpack",
                          lambda: b.pair(pack), lambda _: self.open())))

    def stopping(self, back):
        config = drives.saved()
        if not config.get("key"):
            self.panel("You aren’t using a Backpack", "Choose a USB drive to start one.",
                       button("Choose drive", "go", lambda: self.open("choose")))
            return
        name = config.get("label", "this drive")
        self.panel(f"Stop using {name} as your Backpack?",
                   "BrOS stops offering to back up when you plug it in. The backups on it stay. "
                   "You can restore from them or use the drive again whenever you like.",
                   button("Cancel", "", back), button("Stop using it", "go", self.stopped))

    def stopped(self):
        config = drives.saved()
        drives.stop()
        name, key = config.get("label", "the drive"), config["key"]
        last = config.get("last") or config.get("good")
        note = ("Its backups are still on it. The last one is from " + date(last, "%b %-d, %Y") + "." if last
                else "It has no finished backup on it.")
        self.panel("BrOS stopped using " + name, note, button("Use it again", "", lambda: self.use_again(key)),
                   button("Delete the backups", "", lambda: self.look_before_deleting(key)),
                   button("Done", "go", self.close), finished=True)

    def with_earlier(self, key, title, work, done):
        """Find an earlier drive first. If it isn't here, ask for it and notice it."""
        def look():
            pack = drives.known(drives.available(), key)
            return pack, pack and work(pack)

        def found(result):
            pack, value = result
            if pack:
                done(pack, value)
                return
            again = lambda: self.with_earlier(key, title, work, done)
            name = (drives.earlier(key) or {}).get("label", "the drive")
            self.panel("Connect " + name, "Plug it in and open it in Files.", button("Done", "", self.close),
                       button("Check again", "go", again))
            self.watch_mounts(again)
        self.job(title, look, found)

    def use_again(self, key):
        def done(pack, kept):
            if kept:
                self.open()
            else:
                self.confirm(pack)      # its backups are gone, so it starts like a new drive
        self.with_earlier(key, "Looking for your drive", b.again, done)

    def look_before_deleting(self, key):
        def ask(pack, kept):
            name = pack.disk.path.name
            if not kept:
                self.panel("No backups on " + name, "Its backup folder is already gone.",
                           button("Done", "go", self.close), finished=True)
                return
            count = len(kept.dates)
            if count:
                first, last = date(kept.dates[-1], "%b %-d, %Y"), date(kept.dates[0], "%b %-d, %Y")
                note = (f"{count:,} backups, {first} to {last}" if count > 1 else f"1 backup, {first}") + f"   ·   {amount(kept.size)}"
            else:
                note = "Only an unfinished backup"
            if kept.only:
                files = "1 file in them is" if kept.only == 1 else f"{kept.only:,} files in them are"
                note += f"\n\n{files} no longer on this computer. Restore first if you want to keep " + ("it." if kept.only == 1 else "them.")
            note += "\n\nDeleted backups can’t be brought back. Other files on the drive stay."
            buttons = [button("Delete the backups", "", lambda: self.delete(pack, kept))]
            if count:
                buttons.append(button("Restore files", "", lambda: self.recover(pack, kept.vault)))
            self.panel(f"Delete the backups on {name}?", note, *buttons, button("Keep them", "go", self.close))
        self.with_earlier(key, "Reading the backups", b.kept, ask)

    def delete(self, pack, kept):
        def progress(phase, event):
            if self.stop.is_set():
                raise b.Refused("stop")
            line = "Finishing…"
            if phase == "date":
                line = f"{event[0]:,} of {event[1]:,}   ·   " + date(event[2], "%b %-d, %Y")
            GLib.idle_add(self.note.set_text, line)

        def work():
            try:
                return b.erase(pack, progress)
            except b.Refused as error:
                if error.args != ("stop",):
                    raise

        def done(left):
            if left is None:
                self.panel("Stopped", "The newest backups are still there, and each one is whole.",
                           button("Delete the rest", "", lambda: self.look_before_deleting(pack.key)),
                           button("Done", "go", self.close), finished=True)
                return
            note = pack.disk.path.name + " has " + amount(kept.size) + " more room."
            if left:
                note += (f"\n{left:,} " + ("file" if left == 1 else "files") + " BrOS didn’t make "
                         + ("is" if left == 1 else "are") + f" still in the folder {kept.vault}.")
            self.panel("The backups are deleted", note, button("Done", "go", self.close), finished=True)
        self.job("Deleting the backups", work, done)

    def plan(self, pack, groups, rates=None, chosen=None):
        all_groups = list(dict.fromkeys([*b.DEFAULT, *groups]))
        def display(plan):
            def submit(selected, check, limit):
                self.resume = (plan, selected, check, limit)
                self.job("Backing up", lambda: b.save(plan, selected, check, limit, self.progress),
                         lambda result: self.saved(plan, selected, result), copying=True)
            self.review = Backup(plan, groups, lambda: self.add_folder(pack, plan.rates),
                                 lambda: self.browse(pack), submit, lambda: self.open("choose"))
            if chosen:
                self.review.check.set_active(chosen[0])
                self.review.limit.set_value(chosen[1])
            self.page(self.review)
        self.job("Measuring this backup", lambda: b.review(pack, all_groups, self.progress, rates), display)

    def add_folder(self, pack, rates):
        mounts = b.usb.home.mounts()
        with b.home(pack) as base:
            candidates = sorted(p for p in os.listdir(base) if not p.startswith(".") and b.valid(p)
                                and p not in self.review.options and p not in b.SKIP
                                and Path.home() / p not in mounts
                                and b.stat.S_ISDIR(os.stat(p, dir_fd=base, follow_symlinks=False).st_mode))
        if not candidates:
            self.review.kept.set_text("All available Home folders are listed.")
            return
        dialog = Gtk.Dialog(title="Add a folder from Home", transient_for=self, modal=True)
        picker = Gtk.ComboBoxText()
        for name in candidates:
            picker.append_text(name)
        picker.set_active(0)
        dialog.get_content_area().add(picker)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Add folder", Gtk.ResponseType.OK)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            page = self.review
            page.limit.update()             # a number still being typed counts
            self.plan(pack, [*page.groups(), picker.get_active_text()], rates,
                      (page.check.get_active(), page.limit.get_value()))
        dialog.destroy()

    def saved(self, plan, groups, result):
        self.resume = None
        snap, repairs = result
        title = "Backup complete" if snap.files else "No new backup"
        note = (f"{snap.copied:,} files copied   ·   {amount(snap.written)}"
                f"   ·   {len(snap.files):,} files in this backup")
        if plan.skipped:
            note += f"\n{len(plan.skipped):,} unavailable or excluded"
        if missing := left_out(plan.linked(groups)):
            note += "\n" + missing
        if repairs:
            note += f"\n{repairs:,} blocks repaired"
        if not snap.files:
            note = "No files were available to save."
        if snap.busy:
            count = len(snap.busy)
            subject = "1 file was" if count == 1 else f"{count:,} files were"
            note += f"\n\n{subject} in use and will be picked up next time."
        details = [p + ("   ·   Earlier copy kept" if p in snap.files else "   ·   No copy in this backup")
                   for p in snap.busy]
        self.panel(title, note, button("Restore files", "", lambda: self.open("restore")),
                   button("Done", "go", self.close), details=details, finished=True)

    def browse(self, pack):
        def choose(names):
            if len(names) == 1:
                self.recover(pack, names[0])
            elif names:
                self.page(col(header(status(), button("Back", "", self.open)),
                              text("Choose a backup folder", "title"),
                              scroll(col(*(button(n, "", lambda x=n: self.recover(pack, x)) for n in names))),
                              style="page"))
            else:
                self.panel("No backups found", "Choose a drive that already holds a BrOS backup.",
                           button("Choose drive", "", lambda: self.open("choose")))
        self.job("Finding backups", lambda: b.vaults(pack), choose)

    def recover(self, pack, vault):
        def read():
            key = b.auth(pack, vault)
            snaps = b.indexes(pack, vault, key)
            if not snaps:
                return None
            return snaps, b.restore_rates(pack, vault, snaps[0]), bool(key)

        def submit(snap, paths, check, original, target):
            self.job("Restoring files", lambda: b.restore(pack, vault, snap, paths, check,
                     self.progress, original, target), self.restored, copying=True)

        def show(result):
            if not result:
                self.panel("No backups yet", "Back up your files first or choose a different drive.",
                           button("Back", "", self.open), button("Choose drive", "", lambda: self.open("choose")))
                return
            snaps, rates, trusted = result
            self.page(Restore(pack, snaps, rates, self.open, submit, trusted))
        self.job("Reading backup dates", read, show)

    def restored(self, paths):
        def reveal():
            if not b.usb.home.show_uri(paths[0].as_uri(), select=True):
                self.note.set_text(str(paths[0]))
        self.panel("File restored" if len(paths) == 1 else f"{len(paths):,} files restored",
                   "Home   /   " + str(paths[0].relative_to(Path.home())),
                   button("Done", "", self.close), button("Open folder", "go", reveal))


if __name__ == "__main__":
    styles()
    window = Window(sys.argv[1] if len(sys.argv) > 1 else "backup")
    Gtk.main()
