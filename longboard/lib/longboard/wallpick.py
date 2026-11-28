"""bro wallpaper pick: the wallpaper picker window (GTK4), the full-featured one.

    This deck · BrOS collection · Yours     big 16:9 thumbnails (sets as a panorama + cube corner card), the BrOS-pick
                                            rainbow star, a "showing" mark on what's on the desktop now
    click            try it live (the bar keeps its colors while you look)
    double-click / Enter   keep it (the colors follow the picture)
    Esc              go back to what you had (a second Esc closes)
    arrows / Tab     move between pictures and groups; Space tries the selected one
    mode switch      one picture · infinite · variations
    Add a folder…    or drop pictures / folders anywhere on the window
Every change goes through `bro wallpaper` (one implementation; the window only queues commands, one at a time,
and coalesces quick clicks into the last one). Themed with the riding deck's palette. It never makes thumbnails
on open: install/add/refresh do (a missing one is made in the background, once, as a fallback).

`--page` opens HyprBro Customize instead (Top Shelf's GUI; its Wallpapers page is longboard/customize/wallpapers.json)."""
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from . import env, library, store

APP_ID = "bro.longboard.wallpaper"
TW, TH = 288, 162


def bro_wallpaper() -> list[str]:
    return [str(env.LONGBOARD_DIR / "bin" / "bro-wallpaper")]


def gtk_ok() -> bool:
    from .pick import gtk_ok as ok
    return ok()


def palette() -> dict:
    try:
        return json.loads(env.deck_file().read_text())["palette"]
    except (OSError, ValueError, KeyError):
        return {"bg": "#0b0b12", "fg": "#f2f2f7", "muted": "#9aa0b4", "accent": "#38d9de", "accent2": "#b669ff",
                "surface": "#151622", "rainbow": ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]}


def run_gtk(screenshot: str | None = None, select: str | None = None) -> int:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    gi.require_version("GdkPixbuf", "2.0")
    import warnings
    warnings.filterwarnings("ignore", category=DeprecationWarning)
    from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

    pal = palette()
    rb = [c[:7] for c in (pal.get("rainbow") or [pal["accent"]])]
    stops = ", ".join(rb)
    css = f"""
    window.bro-wall {{ background: alpha({pal['bg']}, 0.96); color: {pal['fg']}; }}
    .bro-title {{ font-size: 22px; font-weight: 800; }}
    .bro-sub {{ color: {pal['muted']}; font-size: 12px; }}
    .bro-group {{ font-size: 17px; font-weight: 800; margin-top: 10px; }}
    .bro-count {{ color: {pal['muted']}; font-size: 12px; }}
    .bro-rule {{ background: linear-gradient(to right, {stops}); min-height: 2px; opacity: 0.55; }}
    flowbox {{ background: transparent; }}
    flowboxchild {{ padding: 5px; border-radius: 3px; background: transparent; border: 2px solid transparent; }}
    flowboxchild:hover {{ background: alpha({pal['fg']}, 0.05); }}
    flowboxchild:selected, flowboxchild:focus-within {{
        background: alpha({pal['accent']}, 0.10);
        border-image: linear-gradient(135deg, {stops}) 1;
        box-shadow: 0 0 14px alpha({pal['accent']}, 0.45); }}
    .bro-thumb {{ border-radius: 2px; }}
    .bro-tile-title {{ font-weight: 700; font-size: 13px; }}
    .bro-tile-blurb {{ color: {pal['muted']}; font-size: 11px; }}
    .bro-badge {{ background: {pal['accent']}; color: {pal['bg']}; border-radius: 2px; padding: 0 6px; font-size: 10px; font-weight: 800; }}
    .bro-set {{ border: 1px solid alpha({pal['fg']}, 0.4); color: {pal['muted']}; border-radius: 2px; padding: 0 5px; font-size: 10px; }}
    .bro-seg button {{ background: alpha({pal['fg']}, 0.06); color: {pal['fg']}; border-radius: 0; padding: 4px 14px; font-weight: 700; border: 1px solid alpha({pal['fg']}, 0.12); }}
    .bro-seg button:checked {{ background: alpha({pal['accent']}, 0.22); border-image: linear-gradient(to right, {stops}) 1; }}
    .bro-seg-label {{ color: {pal['muted']}; font-size: 11px; margin-right: 4px; }}
    button.bro-keep {{ background: {pal['accent']}; color: {pal['bg']}; font-weight: 800; border-radius: 2px; padding: 6px 22px; }}
    button.bro-quiet {{ background: alpha({pal['fg']}, 0.08); color: {pal['fg']}; border-radius: 2px; padding: 6px 14px; }}
    .bro-status {{ color: {pal['muted']}; }}
    .bro-drop {{ border: 2px dashed {pal['accent']}; background: alpha({pal['accent']}, 0.06); }}
    """
    app = Gtk.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)
    res = {"rc": 0}

    def star_widget(size=16):
        """The BrOS-pick star: a five-point star filled with the deck's rainbow."""
        import math
        da = Gtk.DrawingArea()
        da.set_content_width(size)
        da.set_content_height(size)
        da.set_tooltip_text("a BrOS pick")

        def draw(_a, cr, w, h, _d=None):
            import cairo
            pts = []
            for i in range(10):
                r = (w / 2) if i % 2 == 0 else (w / 2) * 0.45
                a = -math.pi / 2 + i * math.pi / 5
                pts.append((w / 2 + r * math.cos(a), h / 2 + r * math.sin(a) + 0.5))
            cr.move_to(*pts[0])
            for p in pts[1:]:
                cr.line_to(*p)
            cr.close_path()
            g = cairo.LinearGradient(0, 0, 0, h)
            for i, c in enumerate(rb):
                g.add_color_stop_rgb(i / max(1, len(rb) - 1), *(int(c[k:k + 2], 16) / 255 for k in (1, 3, 5)))
            cr.set_source(g)
            cr.fill()
        da.set_draw_func(draw, None)
        return da

    def activate(app_):
        prov = Gtk.CssProvider()
        prov.load_from_string(css) if hasattr(prov, "load_from_string") else prov.load_from_data(css.encode())
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        win = Gtk.ApplicationWindow(application=app_, title="BrOS — pick your wallpaper")
        win.add_css_class("bro-wall")
        win.set_default_size(1272, 840)
        win.set_resizable(False)          # fixed size: Hyprland floats it (no window rule needed), tiles stay 16:9
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=16, margin_bottom=14, margin_start=20, margin_end=20)
        win.set_child(outer)

        head = Gtk.Box(spacing=12)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        t = Gtk.Label(label="🖼  Pick your wallpaper", xalign=0)
        t.add_css_class("bro-title")
        sub = Gtk.Label(label="click to try · double-click or Enter to keep · Esc to go back · drop pictures here", xalign=0)
        sub.add_css_class("bro-sub")
        titles.append(t)
        titles.append(sub)
        head.append(titles)
        add_btn = Gtk.Button(label="Add a folder…")
        add_btn.add_css_class("bro-quiet")
        add_btn.set_valign(Gtk.Align.CENTER)
        head.append(add_btn)
        outer.append(head)

        # the switches: mode + colors (their current values come from `bro wallpaper choices`)
        bar = Gtk.Box(spacing=18)
        switches = {}

        def segment(key, label):
            box = Gtk.Box(spacing=0)
            box.add_css_class("bro-seg")
            lab = Gtk.Label(label=label)
            lab.add_css_class("bro-seg-label")
            wrap = Gtk.Box(spacing=6)
            wrap.append(lab)
            wrap.append(box)
            try:
                rows = json.loads(subprocess.run(bro_wallpaper() + ["choices", key], capture_output=True, text=True, timeout=10).stdout)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                rows = []
            group = None
            btns = {}
            for r in rows:
                b = Gtk.ToggleButton(label=r["label"])
                b.set_tooltip_text(r["help"])
                if group:
                    b.set_group(group)
                else:
                    group = b
                b.set_active(bool(r["current"]))
                btns[r["value"]] = b
                box.append(b)
            switches[key] = btns
            return wrap
        bar.append(segment("mode", "desktops"))
        bar.append(segment("colors", "bar colors"))
        outer.append(bar)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        sc.set_child(content)
        outer.append(sc)

        foot = Gtk.Box(spacing=10)
        status = Gtk.Label(xalign=0, hexpand=True)
        status.add_css_class("bro-status")
        back = Gtk.Button(label="Go back")
        back.add_css_class("bro-quiet")
        keep = Gtk.Button(label="Keep it")
        keep.add_css_class("bro-keep")
        foot.append(status)
        foot.append(back)
        foot.append(keep)
        outer.append(foot)

        st = {"items": [], "boxes": [], "trying": None, "queue": [], "busy": False, "flows": []}

        # ---------------------------------------------------------------- commands, one at a time
        def run(args, label, after=None):
            if args[0] == "try":                      # quick clicks: only the last try still waiting runs
                st["queue"] = [q for q in st["queue"] if q[0][0] != "try"]
            st["queue"].append((args, label, after))
            pump()

        def pump():
            if st["busy"] or not st["queue"]:
                return
            args, label, after = st["queue"].pop(0)
            st["busy"] = True
            status.set_label(label + "…")

            def done(proc, r, _d=None):
                try:
                    _ok, out, err = proc.communicate_utf8_finish(r)
                except GLib.Error as e:
                    out, err = "", str(e)
                st["busy"] = False
                if proc.get_exit_status() == 0:
                    status.set_label(label)
                    if after:
                        after()
                else:
                    lines = [x for x in ((err or "") + "\n" + (out or "")).splitlines() if x.strip()]
                    status.set_label("didn't work: " + (lines[-1] if lines else "?"))
                pump()
            p = Gio.Subprocess.new(bro_wallpaper() + args, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
            p.communicate_utf8_async(None, None, done, None)

        def update_buttons():
            back.set_sensitive(st["trying"] is not None)
            keep.set_sensitive(st["trying"] is not None)

        def try_it(it):
            st["trying"] = it
            update_buttons()
            run(["try", it["id"]], f"trying {it['title']} — Enter keeps it, Esc goes back")

        def keep_it(it=None):
            if it is not None and (st["trying"] is None or st["trying"]["id"] != it["id"]):
                st["trying"] = None
                update_buttons()
                run(["set", it["id"]], f"🖼  {it['title']}", reload)
                return
            if st["trying"] is None:
                return
            name = st["trying"]["title"]
            st["trying"] = None
            update_buttons()
            run(["keep"], f"🖼  kept {name}", reload)

        def go_back():
            if st["trying"] is None:
                return False
            st["trying"] = None
            update_buttons()
            run(["undo"], "back to what you had", reload)
            return True

        # ---------------------------------------------------------------- tiles
        from gi.repository import GObject

        class Thumb(GObject.Object, Gdk.Paintable):
            """A 2x texture that lays out at TW x TH (a Picture's natural size is otherwise its pixel size)."""
            def __init__(self, tex):
                super().__init__()
                self.tex = tex

            def do_get_intrinsic_width(self):
                return TW

            def do_get_intrinsic_height(self):
                return TH

            def do_get_intrinsic_aspect_ratio(self):
                return TW / TH

            def do_snapshot(self, snapshot, width, height):
                self.tex.snapshot(snapshot, width, height)

        def texture_for(path):
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, TW * 2, TH * 2, False)
                return Thumb(Gdk.Texture.new_for_pixbuf(pb))
            except GLib.Error:
                return None

        def tile(it):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            box.set_size_request(TW, -1)
            pic = Gtk.Picture()
            pic.add_css_class("bro-thumb")
            pic.set_size_request(TW, TH)
            pic.set_hexpand(False)
            pic.set_halign(Gtk.Align.START)
            if hasattr(pic, "set_can_shrink"):
                pic.set_can_shrink(True)
            if hasattr(pic, "set_content_fit"):
                pic.set_content_fit(Gtk.ContentFit.COVER)
            if it.get("thumb"):
                tex = texture_for(it["thumb"])
                if tex:
                    pic.set_paintable(tex)
            else:
                # fallback only: install/add/refresh make thumbnails; this one was missed (a file added by hand)
                def make():
                    p = store.thumb(it["file"]) if it["kind"] == "picture" else store.card(it["id"].replace(":", "-"), it["files"])
                    store.flush()
                    if p:
                        GLib.idle_add(lambda: (pic.set_paintable(texture_for(str(p))), False)[1])
                threading.Thread(target=make, daemon=True).start()
            box.append(pic)
            row = Gtk.Box(spacing=6)
            if it.get("pick"):
                row.append(star_widget(18))
            tl = Gtk.Label(label=it["title"], xalign=0, hexpand=True, max_width_chars=26)
            tl.set_ellipsize(3)
            tl.add_css_class("bro-tile-title")
            row.append(tl)
            if it["kind"] == "set":
                b = Gtk.Label(label=f"set · {len(it['files'])}")
                b.add_css_class("bro-set")
                row.append(b)
            if it.get("current"):
                b = Gtk.Label(label="showing")
                b.add_css_class("bro-badge")
                row.append(b)
            box.append(row)
            sub_ = it.get("credit") or it.get("blurb") or ""
            bl = Gtk.Label(label=sub_, xalign=0, max_width_chars=40)
            bl.set_ellipsize(3)
            bl.add_css_class("bro-tile-blurb")
            box.append(bl)
            box.set_tooltip_text(" · ".join(x for x in (it.get("blurb"), it.get("credit"), it.get("license")) if x) or None)
            return box

        def reload(keep_focus=True):
            sel_id = None
            for f in st["flows"]:
                s_ = f.get_selected_children()
                if s_:
                    sel_id = s_[0]._bro_item["id"]
            child = content.get_first_child()
            while child:
                nxt = child.get_next_sibling()
                content.remove(child)
                child = nxt
            st["flows"] = []
            st["items"] = library.items()
            by = {g: [it for it in st["items"] if it["group"] == g] for g in library.GROUPS}
            first = None
            for g in library.GROUPS:
                lst = by[g]
                hd = Gtk.Box(spacing=10)
                gl = Gtk.Label(label=library.GROUP_TITLES[g], xalign=0)     # never upper-cased: it's BrOS
                gl.add_css_class("bro-group")
                hd.append(gl)
                cnt = Gtk.Label(label=f"{len(lst)}" + (" — drop pictures here or Add a folder…" if g == "yours" and not lst else ""), xalign=0)
                cnt.add_css_class("bro-count")
                cnt.set_valign(Gtk.Align.END)
                hd.append(cnt)
                content.append(hd)
                rule = Gtk.Box()
                rule.add_css_class("bro-rule")
                content.append(rule)
                flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.SINGLE, max_children_per_line=4, min_children_per_line=1,
                                   column_spacing=8, row_spacing=8, homogeneous=True, activate_on_single_click=False)
                flow.set_halign(Gtk.Align.START)
                for it in lst:
                    ch = Gtk.FlowBoxChild()
                    ch.set_child(tile(it))
                    ch._bro_item = it
                    flow.append(ch)
                    if (sel_id and it["id"] == sel_id) or (not sel_id and it.get("current") and first is None):
                        first = (flow, ch)
                    if select and (it["id"] == select or it["title"] == select):
                        first = (flow, ch)
                click = Gtk.GestureClick()

                def on_press(gesture, n, x, y, flow=flow):
                    ch = flow.get_child_at_pos(x, y)
                    if ch is None:
                        return
                    for f in st["flows"]:
                        if f is not flow:
                            f.unselect_all()
                    flow.select_child(ch)
                    if n == 1:
                        try_it(ch._bro_item)
                    elif n == 2:
                        keep_it(ch._bro_item)
                click.connect("pressed", on_press)
                flow.add_controller(click)
                flow.connect("child-activated", lambda f, ch: keep_it(ch._bro_item))
                st["flows"].append(flow)
                content.append(flow)
            if first:
                first[0].select_child(first[1])
                if keep_focus:
                    first[1].grab_focus()
            cur = next((it for it in st["items"] if it.get("current")), None)
            if not st["busy"] and st["trying"] is None:
                status.set_label(f"showing: {cur['title']}" if cur else "showing a picture outside the library")
            for key in ("mode", "colors"):
                try:
                    rows = json.loads(subprocess.run(bro_wallpaper() + ["choices", key], capture_output=True, text=True, timeout=10).stdout)
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    rows = []
                for r in rows:
                    b = switches.get(key, {}).get(r["value"])
                    if b and r["current"] and not b.get_active():
                        b._bro_quiet = True
                        b.set_active(True)

        # ---------------------------------------------------------------- switches
        for key, verb in (("mode", "mode"), ("colors", "colors")):
            for value, b in switches.get(key, {}).items():
                def on_toggled(btn, value=value, verb=verb):
                    if getattr(btn, "_bro_quiet", False):
                        btn._bro_quiet = False
                        return
                    if btn.get_active():
                        run([verb, value], f"{verb}: {btn.get_label()}", reload)
                b.connect("toggled", on_toggled)

        # ---------------------------------------------------------------- folders + drops
        def add_paths(paths):
            paths = [p for p in paths if p]
            if paths:
                run(["add"] + paths, f"added {', '.join(Path(p).name for p in paths)}", reload)

        def on_add(_b):
            if hasattr(Gtk, "FileDialog"):
                dlg = Gtk.FileDialog(title="Add a folder of pictures")
                try:
                    dlg.set_initial_folder(Gio.File.new_for_path(str(library.pictures_dir())))
                except Exception:
                    pass

                def picked(d, r, _x=None):
                    try:
                        f = d.select_folder_finish(r)
                    except GLib.Error:
                        return
                    if f:
                        add_paths([f.get_path()])
                dlg.select_folder(win, None, picked, None)
            else:
                status.set_label("drop a folder on this window, or: bro wallpaper add FOLDER")
        add_btn.connect("clicked", on_add)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)

        def on_drop(_t, value, _x, _y):
            add_paths([f.get_path() for f in value.get_files()])
            outer.remove_css_class("bro-drop")
            return True
        drop.connect("drop", on_drop)
        drop.connect("enter", lambda *_: (outer.add_css_class("bro-drop"), Gdk.DragAction.COPY)[1])
        drop.connect("leave", lambda *_: outer.remove_css_class("bro-drop"))
        win.add_controller(drop)

        # ---------------------------------------------------------------- keys
        def selected():
            for f in st["flows"]:
                s_ = f.get_selected_children()
                if s_:
                    return s_[0]._bro_item
            return None

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def on_key(_c, keyval, _code, _state):
            if keyval == Gdk.KEY_Escape:
                if not go_back():
                    win.close()
                return True
            if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                it = selected()
                keep_it(it if (it and (st["trying"] is None or st["trying"]["id"] != it["id"])) else None)
                return True
            if keyval == Gdk.KEY_space:
                it = selected()
                if it:
                    try_it(it)
                return True
            return False
        keys.connect("key-pressed", on_key)
        win.add_controller(keys)
        back.connect("clicked", lambda *_: go_back())
        keep.connect("clicked", lambda *_: keep_it())

        def on_close(_w):
            # closing the window while trying keeps what you see (Esc is the way back)
            if st["trying"] is not None:
                subprocess.run(bro_wallpaper() + ["keep"], capture_output=True, timeout=30)
            return False
        win.connect("close-request", on_close)

        reload()
        update_buttons()
        win.present()
        if screenshot:
            def shoot():
                subprocess.run(["grim", "-o", os.environ.get("BRO_SHOT_OUTPUT", "HBRO"), screenshot])
                win.close()
                return False
            GLib.timeout_add(int(os.environ.get("BRO_SHOT_DELAY_MS", "1800")), shoot)

    app.connect("activate", activate)
    app.run([])
    return res["rc"]


def run_text() -> int:
    """No display or no GTK: a numbered list, pick by number (Enter keeps what you have)."""
    pool = library.items()
    for i, it in enumerate(pool, 1):
        star = "★ " if it.get("pick") else ""
        mark = "▶" if it.get("current") else " "
        print(f"{mark}{i:3}  {star}{it['title']}{'  [set]' if it['kind'] == 'set' else ''}  ({it['group_title']})")
    if not sys.stdin.isatty():
        return 0
    try:
        n = input("number (Enter = keep what you have): ").strip()
    except EOFError:
        return 0
    if not n.isdigit() or not 1 <= int(n) <= len(pool):
        return 0
    return subprocess.run(bro_wallpaper() + ["set", pool[int(n) - 1]["id"]]).returncode


def main(a) -> int:
    if getattr(a, "page", False):
        exe = shutil.which("bro")
        r = subprocess.run([exe, "customize"]) if exe else None
        if r is not None and r.returncode == 0:
            print("HyprBro Customize: open the Wallpapers page (the full picker: bro wallpaper pick --window)")
            return 0
        print("bro wallpaper: HyprBro Customize isn't available here; opening the window", file=sys.stderr)
    if gtk_ok():
        return run_gtk(getattr(a, "screenshot", None), getattr(a, "select", None))
    if getattr(a, "window", False):
        print("bro wallpaper: GTK4 (python-gobject) or a display is missing", file=sys.stderr)
        return 1
    return run_text()
