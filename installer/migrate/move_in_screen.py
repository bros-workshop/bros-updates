#!/usr/bin/python3 -IB
"""One Move In review for setup and login recovery."""
from contextlib import ExitStack
from dataclasses import asdict
import errno
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango

sys.path.insert(0, str(Path(__file__).resolve().parent))
import move_in as m
import move_in_steam as steam
from move_in_setup import (Blocked, NoPassword, Rates, Remaining, WindowsDrive, amount, blocked_step, choices,
                           duration, measure, prepared, preview, required_space, still_here, UNAVAILABLE)

CSS = b"""
window, dialog { background-color: #0d141e; color: #edf5f8; font: 15px Inter, sans-serif; }
headerbar { background: #16252e; border: none; }
#page { padding: 16px 32px; background-image: linear-gradient(128deg,#162f39,#10202a 52%,#131928); }
#page.compact { padding: 12px 32px; }
#muted { color: #b7cbd7; font-size: 14px; }
#balance { color: #ffce86; font-size: 16px; font-weight: bold; }
#direct, #external { padding: 9px 13px; border-radius: 4px; border-top: 2px solid #658592; }
#direct { background-image: linear-gradient(115deg,#19414a,#15303a); border-color: #57e2d4; }
#direct.short { background-image: linear-gradient(115deg,#343037,#242733); border-color: #f9bc71; }
#external { background-image: linear-gradient(115deg,#222d41,#192536); border-color: #8b9cbf; }
#external #title { color: #e1e9ff; }
#pager { font-size: 14px; padding: 4px 10px; }
#pause { padding: 9px 14px; background: #152d38; border-top: 2px solid #62e2d8; }
#go:disabled { opacity: 1; background: #24313d; color: #a0b3c1; border-color: #465661; }
#go:disabled label { color: #a0b3c1; }
#brand { color: #64e2df; font: bold 13px 'Chakra Petch', sans-serif; letter-spacing: 1px; }
#heading { font-weight: 900; font-size: 30px; color: white; }
#drive { color: #d4e5ef; font-size: 14px; }
#small { font-size: 14px; color: #c9dce5; }
#title { font-size: 17px; font-weight: bold; color: #f6fdff; }
#summary { font-size: 16px; font-weight: bold; color:#72ebe5; }
#warning { color: #ffe2ab; font-weight: bold; background: #302820; border-left: 3px solid #ffc371; padding: 8px 14px; }
button { background: transparent; color: #e0ebee; padding: 9px 18px; border: 1px solid #658390; border-radius: 7px; text-shadow: none; box-shadow: none; }
button:hover { background: #2c4652; }
button:focus, checkbutton:focus { outline-color: #ffdc93; outline-offset: -3px; outline-width: 2px; outline-style: solid; }
button:disabled { opacity: 0.55; }
#go { color: #072025; background: #5de4dc; font-weight: bold; border-color: #75eee4; }
#go:hover { background: #96fff0; }
#add { padding: 6px 13px; color: #83eee9; border-color: #46828b; }
#tile { border-radius: 7px; background: #16252e; padding: 9px 14px; border: 1px solid #39505a; }
#tile:checked { background-image: linear-gradient(120deg, #20414a, #19343f); border-color: #39636c; }
#tile:hover { border-color: #60ddd8; }
checkbutton check { min-width: 18px; min-height: 18px; margin-right: 10px; background: #0d2028; border: 1px solid #88a6af; border-radius: 5px; }
checkbutton check:checked { color: #092328; background: #62e1db; border-color: #81f2e9; -gtk-icon-shadow: none; }
#tile label { font-weight: bold; }
#tile #size { color:#d6e7f0; font-weight: normal; }
#steam { background-image: linear-gradient(105deg, #153935, #142b31); padding: 8px 14px; border: 1px solid #397163; border-radius: 8px; }
#steam-title { font-size: 17px; font-weight: bold; color: #f1fff8; }
#steam-total { color: #cde7dd; }
#skip { font-size: 14px; color: #edcc93; }
#steam check:checked, #steam check:indeterminate { background: #76edaf; color: #092328; }
#game { padding: 3px; color: #d9edef; }
#game:hover { background: #28474b; border-radius: 4px; }
#game #size { color: #bccfd8; }
#checks { font-weight: bold; padding: 5px 0; }
progressbar trough { background: #253e4b; min-height: 8px; border: none; }
progressbar progress { background: #63e7df; min-height: 8px; border: none; }
separator { background: #34505d; }
"""
COLORS = ("#80b8ff", "#bc9bf5", "#ffabcb", "#ffae76", "#6cdbcf", "#f4d47a")


def styles():
    css = Gtk.CssProvider()
    css.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def label(text, style, expand=False):
    item = Gtk.Label(label=text, xalign=0)
    item.set_name(style)
    if expand:
        item.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        item.set_hexpand(True)
        item.set_tooltip_text(text)
    return item


def button(text, name, action):
    item = Gtk.Button(label=text)
    item.set_name(name)
    item.connect("clicked", lambda _: action())
    return item


def row(*items):
    box = Gtk.Box(spacing=14)
    for item in items:
        box.add(item)
    return box


def vertical(space=10):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=space)


def ribbon():
    # A single proportional strip, with colors shared by the six folders.
    bar = Gtk.DrawingArea()
    bar.set_size_request(-1, 10)
    bar.weights = []

    def draw(widget, cr):
        width = widget.get_allocated_width()
        cr.set_source_rgb(.19, .29, .34)
        cr.rectangle(0, 1, width, 8)
        cr.fill()
        offset = 0
        for color, share in widget.weights:
            rgb = Gdk.RGBA()
            rgb.parse(color)
            cr.set_source_rgb(rgb.red, rgb.green, rgb.blue)
            span = share * width
            cr.rectangle(round(offset), 1, max(0, round(offset + span) - round(offset) - 2), 8)
            cr.fill()
            offset += span
    bar.connect("draw", draw)
    return bar


def tile(folder, color):
    control = Gtk.CheckButton()
    control.set_name("tile")
    control.set_active(True)
    icon = label("", "color")
    icon.set_markup(f'<span foreground="{color}">●</span>')
    title = label(folder.name, "folder", True)
    control.add(row(icon, title, label(amount(folder.size), "size")))
    control.get_accessible().set_name(f"{folder.name}, {amount(folder.size)}")
    return control


def route(title, style):
    card = vertical(4)
    card.set_name(style)
    timing = label("", "muted")
    detail = label("", "drive")
    note = label("", "muted")
    card.add(row(label(title, "title", True), timing))
    card.add(detail)
    card.add(note)
    return card, timing, detail, note


class Choices(Gtk.Grid):
    """Keep complete pairs visible, including after appending a custom folder."""
    def __init__(self, rows):
        super().__init__(column_spacing=12, row_spacing=7, column_homogeneous=True)
        self.limit = 2 * rows
        self.items = []
        self.first = 0
        self.previous = button("↑  Earlier", "pager", lambda: self.show_from(self.first - self.limit))
        self.next = button("More  ↓", "pager", lambda: self.show_from(self.first + self.limit))
        self.range = label("", "drive")
        self.nav = row(self.previous, self.range, self.next)
        self.nav.show_all()
        self.nav.set_no_show_all(True)
        self.nav.hide()

    def append(self, item):
        i = len(self.items)
        self.items.append(item)
        self.attach(item, i % 2, i // 2, 1, 1)
        item.show_all()
        item.set_no_show_all(True)
        if i >= self.limit:
            item.hide()

    def show_from(self, first):
        count = len(self.items)
        self.first = max(0, min(first, ((count + 1) // 2) * 2 - self.limit))
        end = min(self.first + self.limit, count)
        for i, item in enumerate(self.items):
            item.set_visible(self.first <= i < end)
        self.nav.set_visible(count > self.limit)
        self.previous.set_sensitive(self.first > 0)
        self.next.set_sensitive(end < count)
        self.range.set_text(f"{self.first + 1}–{end} of {count}")


def onedrive(drives):
    """True when Windows keeps folders in OneDrive, where Move In's own check refuses to read."""
    with ExitStack() as stack:
        root, _ = drives.roots(stack)
        for name in os.listdir(root):
            if name.startswith("OneDrive") and not stat.S_ISREG(os.stat(name, dir_fd=root, follow_symlinks=False).st_mode):
                try:
                    with ExitStack() as sub:
                        m.descend(sub, root, (name,), flags=drives.flags)
                except (OSError, ValueError):
                    return True
    return False


class Review(Gtk.Box):
    def __init__(self, drives, folders, rates, free, check, add, accept, close, inventory=((), ()),
                 *, windows_limit=None, staging=None, recheck=None, cloud=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self.set_name("page")
        if inventory[0] or inventory[1]:
            self.get_style_context().add_class("compact")
        self.rates, self.free = rates, free
        self.windows_limit, self.staging = windows_limit, staging
        self.buttons = []
        self.switch = button("View Steam", "pager", self.switch_section)
        self.switch.show_all()
        self.switch.set_no_show_all(True)
        self.switch.hide()
        self.show_games = False
        self.add(row(label("Bring your things from Windows", "heading", True), self.switch,
                     label("BrOS    /    Move In", "brand")))
        self.add(row(label(f"From  {drives.profile}  ·  {drives.source_name}", "drive", True),
                     label(f"To  BrOS Home  ·  {drives.target_name}", "drive")))
        self.add(Gtk.Separator())
        self.grid = Choices(3)
        self.syncing = False
        self.content = vertical(7)
        self.steam_section(*inventory, getattr(drives, "steam_account", None))
        self.folder_total = label("", "title", True)
        self.personal = vertical(7)
        self.personal.add(row(self.folder_total, self.grid.nav, button("+  Add a folder", "add", add)))
        self.personal.add(self.grid)
        if cloud:
            self.personal.add(label("Windows keeps some of your folders in OneDrive. Move In doesn’t copy those. "
                                    "Get them at onedrive.com.", "skip"))
        self.content.add(self.personal)
        self.grid.set_vexpand(True)
        self.grid.set_row_homogeneous(True)
        if self.steam:
            # A short window gets a whole section at a time. Keep the
            # totals, consent and shortcut to the other section in view.
            viewport = Gtk.ScrolledWindow()
            viewport.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            viewport.set_min_content_height(180)
            viewport.add(self.content)
            self.full_height = None
            viewport.connect("size-allocate", self.fit_sections)
            self.pack_start(viewport, True, True, 0)
        else:
            self.pack_start(self.content, True, True, 0)
        self.check = Gtk.CheckButton(label="Check every file")
        self.check.set_name("checks")
        self.check.set_active(check)
        self.cost = label("", "small")
        self.add(row(self.check, self.cost))
        self.check.connect("toggled", self.refresh)
        self.total = label("", "title", True)
        self.balance = label("", "summary")
        self.bar = ribbon()
        self.add(self.bar)
        self.add(row(self.total, self.balance))
        routes = Gtk.Box(spacing=12, homogeneous=True)
        self.home_card, self.time, self.direct, self.direct_note = route("Move directly to BrOS", "direct")
        other, self.external_time, self.external, self.external_note = route("Use a temporary drive", "external")
        routes.add(self.home_card)
        routes.add(other)
        self.add(routes)
        self.left = label("", "small", True)
        self.add(self.left)
        self.warning = label("", "warning")
        self.add(self.warning)
        self.go = button("Move my files", "go", lambda: self.submit(accept))
        self.cancel = button("Cancel", "cancel", close)
        actions = row(label("", "small", True), self.cancel, self.go)
        self.recheck = None
        if recheck:
            self.recheck = button("Recheck space", "add", recheck)
            self.recheck.show_all()
            self.recheck.set_no_show_all(True)
            actions.pack_start(self.recheck, False, False, 0)
            actions.reorder_child(self.recheck, 0)
        self.add(actions)
        for folder in folders:
            self.append(folder)
        self.refresh()

    def fit_sections(self, viewport, allocation):
        if self.steam_box.get_visible() and self.personal.get_visible():
            self.full_height = self.content.get_preferred_height().minimum_height
        if self.full_height:
            self.switch.set_visible(allocation.height < self.full_height)
            self.show_sections()

    def switch_section(self):
        self.show_games = not self.show_games
        self.show_sections()

    def show_sections(self):
        compact = self.switch.get_visible()
        self.game_grid.set_vexpand(compact and self.show_games)
        self.steam_box.set_visible(not compact or self.show_games)
        self.personal.set_visible(not compact or not self.show_games)
        if compact:
            choices = self.buttons if self.show_games else self.games
            count = sum(item.get_active() for item, _, _ in choices)
            title = "folders" if self.show_games else "Steam"
            text = f"View {title}  ·  {count} selected"
            if self.switch.get_label() != text:
                self.switch.set_label(text)

    def submit(self, accept):
        if self.go.is_sensitive():
            accept(self.selected(), self.check.get_active())

    def steam_section(self, games, notes, account):
        self.games = []
        self.steam = None
        if not games and not notes:
            return
        self.notes = notes
        self.account = account
        box = self.steam_box = vertical(6)
        box.set_name("steam")
        self.steam = Gtk.CheckButton()
        icon = label("", "color")
        icon.set_markup('<span foreground="#76edaf">●</span>')
        self.steam.add(row(icon, label("Steam games", "steam-title")))
        self.steam.get_accessible().set_name("Steam games")
        self.steam.set_name("steam-title")
        self.steam.set_sensitive(bool(games))
        self.steam.connect("clicked", self.toggle_games)
        self.steam_total = label("", "steam-total", True)
        info = button("Saves and skipped games…" if notes else "View game saves…", "add", self.details)
        grid = self.game_grid = Choices(2)
        grid.set_row_homogeneous(True)
        box.add(row(self.steam, self.steam_total, grid.nav, info))
        for game in games:
            item = Gtk.CheckButton()
            item.set_name("game")
            name = label(game.name, "game-name", True)
            size = label(amount(game.size), "size")
            item.add(row(name, size))
            item.get_accessible().set_name(f"{game.name}, {amount(game.size)}")
            item.connect("toggled", self.refresh)
            self.games.append((item, game, "#76edaf"))
            grid.append(item)
        grid.show_from(0)
        if games:
            box.add(grid)
            box.add(label("Sign in through Steam on BrOS to play." if account else
                          "Steam account unknown. Local Steam saves stay in Windows.", "drive"))
        if notes:
            line = label("On hold  ·  " + notes[0] + (f"  (+{len(notes)-1} more)" if len(notes) > 1 else ""), "skip", True)
            box.add(line)
        self.content.add(box)

    def toggle_games(self, *_):
        if self.syncing:
            return
        self.syncing = True
        for item, _, _ in self.games:
            item.set_active(self.steam.get_active())
        self.syncing = False
        self.refresh()

    def details(self):
        dialog = Gtk.Dialog(title="Steam games", transient_for=self.get_toplevel(), modal=True)
        dialog.add_button("Done", Gtk.ResponseType.OK)
        dialog.set_default_size(600, 410)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        content = vertical(12)
        content.set_name("page")

        def line(text, style="small"):
            widget = label(text, style)
            widget.set_line_wrap(True)
            widget.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            widget.set_max_width_chars(54)
            content.add(widget)

        line("Sign in through Steam on BrOS", "title")
        line("BrOS moves game files and Workshop content. Steam handles sign-in and cloud saves.")
        if self.account:
            line("Local Steam saves for the signed-in Windows account move with each game.")
        else:
            line("Setup couldn’t confirm your Steam account. Local Steam saves stay in Windows.")
        if self.notes:
            line("Staying in Windows", "title")
            for note in self.notes:
                line(note)
        line("Other possible saves", "title")
        line("Documents moves only if you select it. AppData stays in Windows. "
             "BrOS can’t tell where each game expects these folders.")
        for _, game, _ in self.games:
            line(game.name + "\n" + ("\n".join(game.saves) or "No matching folders found."))
        scroll.add(content)
        dialog.get_content_area().pack_start(scroll, True, True, 0)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def append(self, folder):
        index = len(self.buttons)
        color = COLORS[index % len(COLORS)]
        item = tile(folder, color)
        item.connect("toggled", self.refresh)
        self.buttons.append((item, folder, color))
        self.grid.append(item)
        self.grid.show_from(index)
        self.refresh()

    def selected(self):
        return [folder for item, folder, _ in self.buttons + self.games if item.get_active()]

    def compare(self, plan, count):
        # Only measured transfers can be compared. Neither staging nor
        # the time to change the drive layout is available in this build.
        timed = plan.copy_seconds is not None
        self.time.set_name("summary" if timed else "muted")
        self.time.set_text(duration(plan.copy_seconds).capitalize() if timed else "")
        self.external_time.set_text("Unavailable")
        self.external.set_text("Windows → temporary drive → BrOS Home" if plan.staging_short is None else
                               "Setup can’t use a temporary drive yet.")
        if plan.staging_short is None:
            detail = "This version can’t move files through a second drive."
        elif plan.staging_short:
            detail = f"Temporary drive needs {required_space(plan.staging_short)} more."
        elif plan.staging_seconds is None:
            detail = "Temporary copy fits. Transfer time unknown."
        else:
            detail = f"Fits · {duration(plan.staging_seconds)} for both transfers"
            if (timed and plan.staging_seconds > plan.copy_seconds
                    and duration(plan.staging_seconds) != duration(plan.copy_seconds)):
                detail += " · slower"
        self.external_note.set_text(detail)
        self.direct.set_text("Transfer  ·  Windows → BrOS Home")
        style = self.home_card.get_style_context()
        style.remove_class("short")
        if not count:
            note = "Select files to estimate transfer time."
        elif plan.home_short:
            style.add_class("short")
            note = "Extra time to make room is unknown."
            if plan.windows_limit is not None and plan.windows_limit < plan.home_short:
                note = "Windows can’t make enough room."
            elif plan.windows_limit is not None:
                note = "Windows may have room. Extra time unknown."
        elif not timed:
            note = "Setup couldn’t measure the transfer speed."
        else:
            note = "Everything fits. No extra drive needed."
        self.direct_note.set_text(note)

    def refresh(self, *_):
        if self.syncing:
            return
        selected = self.selected()
        count = sum(len(f.files) for f in selected)
        left = sum(len(f.left) for f in selected)
        check = self.check.get_active()
        plan = preview(selected, self.free, check, self.rates,
                       windows_limit=self.windows_limit, staging=self.staging)
        size = plan.total
        self.compare(plan, count)
        picked = []
        if self.steam:
            picked = [game for item, game, _ in self.games if item.get_active()]
            self.syncing = True
            self.steam.set_inconsistent(0 < len(picked) < len(self.games))
            self.steam.set_active(bool(picked))
            self.syncing = False
            self.steam_total.set_text(f"{len(picked)} of {len(self.games)}  ·  {amount(sum(g.size for g in picked))}"
                                      if picked else "None selected" if self.games else "None ready")
        folders = [f for f in selected if not isinstance(f, steam.Game)]
        personal = sum(f.size for f in folders)
        self.folder_total.set_text(f"Personal folders  ·  {len(folders)} selected" +
                                   (f"  ·  {amount(personal)}" if self.games and personal else ""))
        scale = max(size, self.free)
        self.bar.weights = ([("#76edaf", sum(g.size for g in picked) / scale)] if picked and size else [])
        self.bar.weights += [(color, f.size / scale) for item, f, color in self.buttons
                            if item.get_active() and size and f.size]
        self.bar.queue_draw()
        balance = (f"{required_space(plan.home_short)} short for the full move" if plan.home_short else
                   f"{amount(self.free - size)} left after the move" if self.free > size else "No spare room")
        self.balance.set_name("balance" if plan.home_short else "summary")
        self.balance.set_text(balance if count else "")
        self.total.set_text(f"{amount(size) if size else '0 bytes'} selected  ·  "
                            f"{amount(self.free) if self.free else '0 bytes'} free in BrOS Home")
        self.total.set_tooltip_text(f"{size:,} bytes selected · {self.free:,} bytes free in BrOS Home")
        extra = duration(self.rates.checking(selected)) if plan.copy_seconds is not None and check else ""
        self.cost.set_text(("Read each copy back." + (f" Checks take {extra}, included in transfer time." if extra else ""))
                           if check else "Compare sizes only. BrOS still waits for each file to finish saving.")
        note = "Matching names get a number, like Photo (2).jpg. Extra folders go in Home → From Windows."
        if left:
            note = f"{left} unavailable or protected items will stay in Windows."
        elif self.steam and count:
            staying = [game.name for item, game, _ in self.games if not item.get_active()]
            staying.extend(n.split(" · ", 1)[0] for n in self.notes if " · " in n)
            note = ("Staying in Windows  ·  " + ", ".join(staying) if staying else
                    "Steam handles sign-in and cloud saves. Extra folders go in Home → From Windows.")
        consent = ("These files will no longer be in Windows. Windows apps will lose access.\n"
                   "BrOS can’t undo this move.")
        if picked:
            titles = (", ".join(g.name for g in picked[:-1]) + " and " if len(picked) > 1 else "") + picked[-1].name
            if len(titles) > 40:
                titles = f"The {len(picked)} selected games" if len(picked) > 1 else "The selected game"
            consent = (f"{titles} will no longer be installed in Windows.\n"
                       "Selected files will leave Windows too. BrOS can’t undo this move.")
        if not count:
            consent = "Choose a folder with files or a game to continue.\nNothing will move until you say yes."
        elif plan.home_short:
            note = "Free space in Windows stays separate until BrOS gets a larger share of the drive and checks it again."
            unit = plan.next_game or plan.next_file or "The next file"
            if len(unit) > 28:
                unit = unit[:16] + "…" + unit[-9:]
            first = (f"{unit} is the first item that won’t fit." if plan.next_short == plan.home_short else
                     f"First item that won’t fit  ·  {unit} needs {required_space(plan.next_short)} more.")
            consent = f"Select less or free {required_space(plan.home_short)} in BrOS Home to move everything.\n{first}"
        elif not plan.ready:
            consent = "Recheck space to measure the drive speed again.\nYour files are still in Windows."
        self.warning.set_text(consent)
        self.left.set_text(note)
        self.left.set_tooltip_text("\n".join(p for f in selected for p in f.left[:10])[:1200]
                                   if left and not plan.home_short else note)
        action = f"Yes, move {amount(size)} from Windows" if size else "Yes, move my files from Windows"
        self.go.set_label(action if plan.ready else "Move unavailable")
        self.go.set_sensitive(plan.ready)
        if self.recheck:
            self.recheck.set_visible(bool(count and not plan.ready))


class Stopped(Exception):
    pass


class Window(Gtk.Window):
    def __init__(self, drives=prepared, windows=None, text="Looking for your Windows folders…"):
        super().__init__(title="Move In")
        self.set_default_size(920, 670)
        self.connect("destroy", self.quit)
        self.connect("delete-event", self.closing)
        self.source = drives
        self.held = windows
        self.paused_job = None
        self.stop = threading.Event()
        self.active = False
        self.busy(text)
        self.worker(self.open, self.ready)

    def quit(self, *_):
        # Let go of the Windows drive. The helper unmounts it cleanly.
        if self.held:
            self.held.close()
        Gtk.main_quit()

    @property
    def step(self):
        return self.held.status.get("step") if self.held else None

    def page(self, widget):
        if self.get_child():
            self.remove(self.get_child())
        self.add(widget)
        self.show_all()

    def busy(self, text):
        page = vertical(18)
        page.set_name("page")
        body = vertical(16)
        body.set_valign(Gtk.Align.CENTER)
        page.pack_start(body, True, True, 0)
        body.add(label("BrOS    /    Move In", "brand"))
        self.head = label(text, "heading", True)
        body.add(self.head)
        self.message = label("", "drive")
        self.message.set_line_wrap(True)
        self.message.set_max_width_chars(76)
        body.add(self.message)
        self.actions = row(label("", "small", True))
        self.meter = Gtk.ProgressBar()
        body.add(self.meter)
        body.add(self.actions)
        self.page(page)
        self.meter.hide()

    def closing(self, *_):
        if self.active:
            self.stop.set()
            self.message.set_text("Stopping safely. Files already moved will stay in BrOS.")
            return True
        return False

    def worker(self, job, done):
        def run():
            try:
                value = job()
            except Exception as error:
                GLib.idle_add(self.failed, error)
            else:
                GLib.idle_add(done, value)
        threading.Thread(target=run, daemon=True).start()

    def open(self):
        self.drives = self.source()
        self.expected = self.drives.identify()
        if (self.drives.state / "plan").exists():
            self.resume_plan = m.read_record(self.drives.state / "plan")
            if self.paused_job is not None and self.paused_job != self.resume_plan["id"]:
                raise ValueError(m.CHANGED)
            return None
        self.paused_job = None
        if os.statvfs(self.drives.windows).f_flag & os.ST_RDONLY:
            raise m.NeedsWindows()
        self.pref = m.copy_checks.explicit()
        folders = [m.scan(self.drives, name) for name in m.DEFAULTS]
        games, notes = steam.scan(self.drives)
        return folders, measure(self.drives, folders + games), (games, notes), onedrive(self.drives)

    def ready(self, result):
        if result is None:
            self.begin()
            return
        folders, rates, inventory, cloud = result
        self.review = Review(self.drives, folders, rates, m.io.free(self.drives.home),
                             self.pref is not False, self.choose, self.begin, self.destroy, inventory,
                             recheck=self.recheck, cloud=cloud)
        if inventory[0] or inventory[1]:
            self.resize(920, 844)
        self.page(self.review)
        self.review.cancel.grab_focus()

    def recheck(self):
        review = self.review
        review.set_sensitive(False)
        review.recheck.set_label("Checking…")

        def probe():
            with ExitStack() as stack:
                who, home = self.drives.roots(stack)
                self.drives.verify(who, home, self.expected)
                rates = review.rates or measure(self.drives, [f for _, f, _ in review.buttons + review.games])
                return m.io.free(home), rates

        def done(result):
            review.free, review.rates = result
            review.recheck.set_label("Recheck space")
            review.set_sensitive(True)
            review.refresh()
            review.cancel.grab_focus()
        self.worker(probe, done)

    def choose(self):
        # Only enumerate inside this profile. No path entry or navigation
        # through junctions, drives, or other people's files.
        dialog = Gtk.Dialog(title="Add a folder", transient_for=self, modal=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Add folder", Gtk.ResponseType.OK)
        picker = Gtk.ComboBoxText()
        picker.set_margin_start(20)
        picker.set_margin_end(20)
        picker.set_margin_top(20)
        picker.set_margin_bottom(20)
        existing = {f.name for _, f, _ in self.review.buttons}
        try:
            with ExitStack() as stack:
                root, _ = self.drives.roots(stack)
                for name in sorted(os.listdir(root)):
                    if name in existing or not m.allowed(name):
                        continue
                    try:
                        with ExitStack() as sub:
                            m.descend(sub, root, (name,), flags=self.drives.flags)
                        picker.append_text(name)
                    except (OSError, ValueError):
                        continue
            picker.set_active(0)
            if picker.get_active_text() is None:
                self.review.left.set_text("All available personal folders are already listed.")
                return
            dialog.get_content_area().add(picker)
            dialog.show_all()
            if dialog.run() != Gtk.ResponseType.OK:
                return
            name = picker.get_active_text()
        finally:
            dialog.destroy()
        self.review.set_sensitive(False)

        def scan():
            f = m.scan(self.drives, name)
            return f, measure(self.drives, [f] + [g for _, g, _ in self.review.buttons + self.review.games])

        def add(result):
            folder, self.review.rates = result
            self.review.append(folder)
            self.review.set_sensitive(True)
            self.review.buttons[-1][0].grab_focus()
        self.worker(scan, add)

    def begin(self, folders=None, check=None):
        if self.active:
            return
        self.stop.clear()
        self.active = True
        self.has_games = (any(isinstance(f, steam.Game) for f in folders) if folders else
                          any("app" in item for item in self.resume_plan["files"]))
        self.busy("Moving your files" if folders else "Checking your saved move…")
        self.meter.show()
        stop_label = "Pause after this file" if self.has_games else "Stop after this file"
        self.actions.add(button(stop_label, "cancel", self.closing))
        self.actions.show_all()
        self.worker(lambda: self.move(folders, check), self.finished)

    def move(self, folders, check):
        if folders:
            if check != (self.pref is not False):
                m.copy_checks.save(m.copy_checks.KEY, check, expected=self.pref)
            files = [item for folder in folders for item in folder.files]
            rates = self.review.rates
        else:
            plan = self.resume_plan
            del self.resume_plan
            files, check = plan["files"], plan["check"]
            rates = Rates(**plan["rates"]) if plan.get("rates") else None
        timer = Remaining(files, rates, check) if rates else None
        last, start = 0, time.monotonic()
        transferring = False
        initial = None

        def progress(index, item, event):
            nonlocal last, initial, transferring
            if self.stop.is_set() and not event:
                raise Stopped(index)
            now = time.monotonic()
            if now - last < .12 and (transferring or not event):
                return
            transferring = transferring or bool(event)
            last = now
            if initial is None:
                initial = index
            if timer:
                fraction, seconds = timer.update(index, event)
            else:
                fraction = index / len(files)
                seconds = ((now - start) * (len(files) - index) / (index - initial)
                           if index > initial else None)
            text = f"{index+1:,} of {len(files):,}   ·   {m.portable(Path(item['path']).name)}"
            if seconds is not None:
                text = f"{duration(seconds).capitalize()} left   ·   " + text
            GLib.idle_add(self.show_progress, text, fraction, transferring)

        task = m.Move(self.drives, progress)
        try:
            return (task.start(folders, check, self.expected, rates=asdict(rates)) if folders
                    else task.resume(expected_job=plan["id"]))
        except Stopped as stopped:
            if self.has_games:
                return task.progress_at(stopped.args[0])
            task.cancel()
            return None

    def show_progress(self, text, fraction, transferring):
        if self.active and not self.stop.is_set():
            if transferring:
                self.head.set_text("Moving your files")
            self.message.set_text(text)
            self.meter.set_fraction(fraction)

    def finished(self, count):
        self.active = False
        if isinstance(count, m.Progress):
            self.paused(count)
            return
        self.busy("Your files are in BrOS" if count else "Move stopped")
        self.message.set_text(f"Moved {count:,} files to Home. Unavailable items stayed in Windows."
                              if count else "Files already moved are in BrOS. The rest stay in Windows.")
        if count and self.has_games:
            self.message.set_text("Your games are in the Steam library. If Steam is open, quit it. Then open it and sign in to play.")
        self.actions.add(button("Done", "go", self.destroy))
        self.actions.show_all()

    def paused(self, progress, space=None):
        self.paused_job = progress.job
        page = vertical()
        page.set_name("page")
        body = vertical(9)
        body.set_valign(Gtk.Align.CENTER)
        page.pack_start(body, True, True, 0)
        self.head = label("Move paused", "heading", True)
        body.add(row(self.head, label("BrOS    /    Move In", "brand")))
        saved = vertical(6)
        saved.set_name("pause")
        moved = amount(progress.moved) if progress.moved else "0 bytes"
        self.completed = label(f"{progress.index:,} of {progress.count:,} files in BrOS  ·  {moved}", "title", True)
        method = "Read back and checked" if progress.check else "File sizes checked"
        saved.add(row(self.completed, label(method if progress.index else "No files moved yet", "drive")))
        self.meter = Gtk.ProgressBar()
        self.meter.set_fraction(progress.index / progress.count)
        saved.add(self.meter)
        game = f"{progress.game}  /  " if progress.game else ""
        next_step = "Next in Windows" if space else "Next to check"
        self.next_item = label(f"{next_step}  ·  {game}{progress.next_file}", "drive", True)
        saved.add(row(self.next_item, label(f"{amount(progress.remaining)} left to move", "drive")))
        body.add(saved)
        if space:
            gap = required_space(progress.remaining - space.free)
            unit = "the rest of this game" if space.app else "the next file"
            need = required_space(space.required - space.free)
            message = f"Free {gap} in BrOS Home to finish."
            if space.required < progress.remaining:
                message += f" You need {need} more for {unit}."
            message += "\nBrOS will recheck the drives before it continues automatically."
        else:
            message = "Your progress is saved. BrOS will check the drives before continuing."
        self.message = label(message, "drive")
        body.add(self.message)
        self.actions = row(label("", "small", True))
        if space:
            self.actions.add(button("Stop move", "cancel", self.cancel))
        self.actions.add(button("Close", "cancel", self.destroy))
        self.actions.add(button("Check again" if space else "Check and continue", "go", self.retry))
        body.add(self.actions)
        self.page(page)
        if space:
            # Keep the page steady while space is unchanged. This poll can
            # only request a full recheck, never authorize a copy.
            def changed():
                if self.get_child() != page or not self.quiet:
                    return False
                try:
                    if m.io.free(self.drives.home) == space.free:
                        return True
                except OSError:
                    pass
                self.retry()
                return False
            GLib.timeout_add_seconds(5, changed)

    @property
    def quiet(self):
        """A check nobody clicked for must never bring up the password window."""
        return self.held is None or self.held.running

    def retry(self):
        self.busy("Checking the drives…")
        self.worker(self.open, self.ready)

    def failed(self, error):
        self.active = False
        pending = (Path.home() / m.STATE / "plan").is_file()
        retry = False
        if isinstance(error, m.NeedsWindows) or isinstance(error, Blocked):
            self.busy("Finish in Windows")
            if isinstance(error, Blocked) or not pending and self.step:
                self.message.set_text(str(error) if isinstance(error, Blocked) else self.step)
            else:
                self.message.set_text(str(error) + (" BrOS is out of room." if error.full else "")
                                      + " Restart into Windows once. Move In will offer to continue when you return.")
            if isinstance(error, Blocked) and not error.restart:
                self.busy("Move In")
                self.message.set_text(str(error))
                self.actions.add(button("Close", "cancel", self.destroy))
            else:
                self.actions.add(button("Later", "cancel", self.destroy))
                self.actions.add(button("Finish in Windows", "go", self.windows))
            self.actions.show_all()
            return
        if isinstance(error, m.NeedsSpace) and pending:
            self.paused(error.progress, error)
            return
        if isinstance(error, OSError) and error.errno in (errno.ENOSPC, errno.EDQUOT):
            reason = "BrOS ran out of space. Free up space in BrOS Home so Move In can check the saved move."
            retry = pending
        elif isinstance(error, OSError) and error.errno == errno.EBUSY:
            reason, retry = m.BUSY, True
        elif pending and str(error) == UNAVAILABLE:
            reason, retry = m.DISCONNECTED, True
        elif isinstance(error, m.local_copy.Refused):
            reason = f"BrOS couldn’t verify the copy on {self.drives.target_name}. The original stays in Windows."
        elif str(error) in (UNAVAILABLE, m.DISCONNECTED, m.CHANGED, steam.NO_STEAM):
            reason = str(error)
            retry = pending and str(error) != m.CHANGED
        elif isinstance(error, NoPassword):
            reason = str(error)
        else:
            reason = "BrOS couldn’t confirm both drives and the saved move. Completed files are in BrOS."
            retry = pending and isinstance(error, OSError) and error.errno in (errno.ENODEV, errno.ENOENT)
        self.busy("Move paused" if pending else "Move In")
        self.message.set_text(reason)
        if pending:
            self.actions.add(button("Stop move", "cancel", self.cancel))
        self.actions.add(button("Close", "cancel", self.destroy))
        self.actions.add(button("Try again" if isinstance(error, NoPassword) else "Check again", "go", self.retry))
        self.actions.show_all()
        if retry and self.quiet:
            page = self.get_child()
            GLib.timeout_add_seconds(5, lambda: self.retry() if self.get_child() == page and self.quiet else False)

    def windows(self):
        self.actions.set_sensitive(False)
        self.message.set_text("Preparing to restart into Windows once…")

        def restart():
            if os.getenv("HYPRBRO_NO_LIVE") == "1":
                return False
            try:
                return subprocess.run([str(m.ROOT / "bin/bro"), "peace", "windows"],
                                      close_fds=True).returncode == 0
            except OSError:
                return False

        def result(ok):
            if not ok:
                self.actions.set_sensitive(True)
                self.message.set_text("BrOS couldn’t start Windows. Your move is saved. "
                                      "You can try again when Windows is available.")
        self.worker(restart, result)

    def cancel(self):
        try:
            m.cancel_pending(Path.home())
        except (OSError, ValueError):
            self.message.set_text("BrOS couldn’t close the saved move while the drive was away.")
        else:
            self.finished(None)


def explain(error):
    """Someone asked for Move In. Say why it can't open instead of doing nothing."""
    known = isinstance(error, Blocked) or isinstance(error, ValueError) and str(error) in (UNAVAILABLE, m.DISCONNECTED)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pipeup" / "lib"))
    try:
        import pipeup
    except ImportError:
        return
    try:
        pipeup.show_text("Move In", "Move In from Windows", str(error) if known else UNAVAILABLE)
    except pipeup.Unavailable:
        pass


def saved_plan():
    path = Path.home() / m.STATE / "plan"
    try:
        return m.read_record(path) if path.is_file() else None
    except (OSError, ValueError, KeyError):
        return None


def whose(options):
    """More than one Windows person or drive: ask whose folders to move."""
    me = Path.home().name.casefold()
    dialog = Gtk.Dialog(title="Move In", modal=True, resizable=False)  # a small card in the middle, not a whole tile
    dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
    dialog.add_button("Continue", Gtk.ResponseType.OK)
    box = dialog.get_content_area()
    box.set_spacing(10)
    box.set_border_width(20)
    box.add(label("Whose Windows folders should move to BrOS?", "title"))
    group = None
    picks = []
    for drive, profile in options:
        many = len({d["partuuid"] for d, _ in options}) > 1
        text = profile + (f"  ·  {drive['label'] or 'Windows'} · {amount(drive['size'])}" if many else "")
        group = Gtk.RadioButton.new_with_label_from_widget(group, text)
        group.set_active(profile.casefold() == me)
        picks.append(group)
        box.add(group)
    box.add(label("Only that person's folders are listed. Other people's files stay in Windows.", "muted"))
    dialog.show_all()
    try:
        if dialog.run() != Gtk.ResponseType.OK:
            return None
        return next(o for o, b in zip(options, picks) if b.get_active())
    finally:
        dialog.destroy()


def question(text, detail, *buttons):
    """A few words and their buttons, the main one last. Returns its number, or None when closed."""
    styles()
    dialog = Gtk.Dialog(title="Move In", resizable=False)  # a small card in the middle, not a whole tile
    for number, name in enumerate(buttons):
        dialog.add_button(name, number)
    dialog.set_default_response(number)
    dialog.get_widget_for_response(number).set_name("go")
    box = dialog.get_content_area()
    box.set_spacing(10)
    box.set_border_width(20)
    box.add(label(text, "title"))
    if detail:
        box.add(label(detail, "muted"))
    dialog.show_all()
    try:
        answer = dialog.run()
        return answer if answer >= 0 else None
    finally:
        dialog.destroy()


def resume(saved):
    """At sign-in: offer an unfinished move. The password window follows a click, never the sign-in itself."""
    if not still_here(saved):
        return False
    answer = question("Your move from Windows isn’t finished.",
                      "Continue asks for your password to open the Windows drive.", "Stop move", "Later", "Continue")
    if answer == 0:
        try:
            m.cancel_pending(Path.home())
        except (OSError, ValueError):
            question("BrOS couldn’t close the saved move.", None, "Close")
        else:
            question("Move stopped.", "Files already moved are in BrOS. The rest stay in Windows.", "Done")
    return answer == 2


def offer():
    """Once, at a sign-in after Welcome (move_in_offer.py). True when the person wants to look."""
    answer = question("Bring your things from Windows?",
                      "Your documents, pictures, music and Steam games can move over from the Windows on this PC. You pick "
                      "what comes along.\nYou’ll find this again in Toggles, under Big Bro.", "Not now", "Choose what to move")
    offered = Path.home() / m.STATE
    offered.parent.mkdir(parents=True, exist_ok=True)
    offered.with_name("move-in-offered").touch()
    return answer == 1


def windows_source(drive, profile, held):
    def source():
        held.hold(drive, profile)
        return prepared()
    return source


def main(asked):
    # A stale offer or saved journal alone must never put a window on screen.
    # A person who opened Move In from Studio or Lingo hears why it can't start.
    try:
        prepared()
    except (OSError, ValueError, TypeError, KeyError, m.local_copy.Refused) as error:
        held = WindowsDrive()
        if not held.available():
            return explain(error) if asked else None
        saved = saved_plan()
        if not asked and (saved is None or not resume(saved)):
            return None
        while True:
            try:
                drives, steps = held.scan()
                break
            except NoPassword as closed:
                if question(str(closed), None, "Close", "Try again") != 1:
                    return None
            except (OSError, ValueError, KeyError) as failure:
                return explain(failure)
        options = choices(drives, saved)
        if not options:
            step = blocked_step(drives, steps)
            if step is None:
                held.close()
                return explain(ValueError(UNAVAILABLE))

            def first():
                raise step
            styles()
            Window(first, held)
            return Gtk.main()
        styles()
        pick = options[0] if len(options) == 1 else whose(options)
        if pick is None:
            return held.close()
        Window(windows_source(*pick, held), held, "Getting your Windows drive ready…")
        return Gtk.main()
    styles()
    Window()
    Gtk.main()


if __name__ == "__main__":
    signal.signal(signal.SIGIO, signal.SIG_IGN)
    if sys.argv[1:] != ["--offer"] or offer():
        main(sys.argv[1:] in (["--asked"], ["--offer"]))
