"""bro deck pick: visual deck picker.

GTK4 (python-gobject, already on every Hyprland/Noctalia box we target) window of preview cards, themed
with the riding deck's own palette; arrow keys / click to choose, Enter or double-click to ride, Esc to
leave. It is a fixed-size window, so Hyprland floats it by itself (no window rule needed).
Fallbacks when GTK4 or a display is missing: `noctalia dmenu` (text launcher), then fzf with
`bro deck preview` as the preview pane, then a numbered prompt."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import deck as deckmod, env

CLASS = "bro.longboard.pick"


FEATURED = ["golden-era", "vaporwave", "hellfire", "hyperborea", "hackerman", "gamergirl", "business"]


def entries() -> list[dict]:
    out = []
    order = {n: i for i, n in enumerate(FEATURED)}
    decks = sorted(deckmod.all_decks(), key=lambda e: (order.get(e["name"], len(FEATURED)), e["origin"] != "user", e["name"]))
    for e in decks:
        try:
            d = deckmod.resolve(e["name"])
        except deckmod.DeckError:
            continue
        img = None
        for c in (e["path"].parent / "preview.webp", e["path"].parent / e["name"] / "preview.webp"):
            if c.is_file():
                img = c
                break
        from . import optin
        out.append({"name": e["name"], "title": d["title"], "blurb": d["blurb"], "origin": e["origin"],
                    "preview": img, "palette": d["palette"], "border": deckmod.effective_colors(d)["border"],
                    "opt_in": optin.deck_classes(d), "mark": optin.mark(optin.deck_classes(d)) or None})
    return out


def bro_cmd() -> list[str]:
    return [str(env.LONGBOARD_DIR / "bin" / "bro-longboard")]


def current() -> str | None:
    from .cli import current_name
    return current_name()


# ------------------------------------------------------------------------------------- GTK
def gtk_ok() -> bool:
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        return False
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        from gi.repository import Gtk  # noqa: F401
        return True
    except (ImportError, ValueError):
        return False


def run_gtk(items: list[dict], screenshot: str | None = None) -> int:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    gi.require_version("GdkPixbuf", "2.0")
    import warnings
    warnings.filterwarnings("ignore", category=DeprecationWarning)
    from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

    cur = current()
    pal = next((i["palette"] for i in items if i["name"] == cur), None) or items[0]["palette"]
    css = f"""
    window.bro-pick {{ background: {pal['bg']}; color: {pal['fg']}; }}
    .bro-title {{ font-size: 22px; font-weight: 800; }}
    .bro-sub {{ color: {pal['muted']}; }}
    flowboxchild {{ border-radius: 16px; padding: 6px; background: transparent; }}
    flowboxchild:selected {{ background: alpha({pal['accent']}, 0.18); outline: 2px solid {pal['accent']}; outline-offset: -2px; }}
    flowboxchild:hover {{ background: alpha({pal['fg']}, 0.06); }}
    .bro-card picture {{ border-radius: 12px; }}
    .bro-card-title {{ font-weight: 700; font-size: 15px; }}
    .bro-card-blurb {{ color: {pal['muted']}; font-size: 12px; }}
    .bro-riding {{ background: {pal['accent']}; color: {pal['bg']}; border-radius: 999px; padding: 1px 8px; font-size: 11px; font-weight: 700; }}
    .bro-yours {{ border: 1px solid {pal['muted']}; color: {pal['muted']}; border-radius: 999px; padding: 0 7px; font-size: 11px; }}
    button.bro-ride {{ background: {pal['accent']}; color: {pal['bg']}; font-weight: 800; border-radius: 10px; padding: 6px 22px; }}
    button.bro-cancel {{ background: alpha({pal['fg']}, 0.08); color: {pal['fg']}; border-radius: 10px; padding: 6px 16px; }}
    .bro-status {{ color: {pal['muted']}; }}
    .bro-optin {{ border: 1px solid {pal['warn']}; color: {pal['warn']}; border-radius: 3px; padding: 0 6px; font-size: 11px; font-weight: 700; }}
    """
    app = Gtk.Application(application_id="bro.longboard.pick", flags=Gio.ApplicationFlags.NON_UNIQUE)
    result = {"rc": 1}

    def activate(app_):
        prov = Gtk.CssProvider()
        prov.load_from_string(css) if hasattr(prov, "load_from_string") else prov.load_from_data(css.encode())
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        win = Gtk.ApplicationWindow(application=app_, title="HyprBro — pick a deck")
        win.add_css_class("bro-pick")
        win.set_default_size(1180, 760)
        win.set_resizable(False)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=18, margin_bottom=16, margin_start=22, margin_end=22)
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t = Gtk.Label(label="🛹  Pick your deck", xalign=0)
        t.add_css_class("bro-title")
        s = Gtk.Label(label=f"riding {cur or 'nothing yet'} · ←↑→↓ to look, Enter to ride, Esc to bail", xalign=0)
        s.add_css_class("bro-sub")
        head.append(t)
        head.append(s)
        outer.append(head)
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.SINGLE, max_children_per_line=3, min_children_per_line=3,
                           column_spacing=10, row_spacing=10, homogeneous=True, activate_on_single_click=False)
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        sc.set_child(flow)
        outer.append(sc)
        foot = Gtk.Box(spacing=10)
        status = Gtk.Label(xalign=0, hexpand=True)
        status.add_css_class("bro-status")
        cancel = Gtk.Button(label="Nah")
        cancel.add_css_class("bro-cancel")
        ride = Gtk.Button(label="Ride it")
        ride.add_css_class("bro-ride")
        foot.append(status)
        foot.append(cancel)
        foot.append(ride)
        outer.append(foot)
        win.set_child(outer)

        children = []
        for it in items:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.add_css_class("bro-card")
            pic = None
            if it["preview"]:
                try:
                    # via GdkPixbuf: its loaders cover WebP everywhere; GTK's own texture loader may not
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(it["preview"]), 704, 440, True)
                    pic = Gtk.Picture.new_for_paintable(Gdk.Texture.new_for_pixbuf(pb))
                except GLib.Error:
                    pic = Gtk.Picture.new_for_filename(str(it["preview"]))
            if pic is not None:
                if hasattr(pic, "set_content_fit"):
                    pic.set_content_fit(Gtk.ContentFit.COVER)
                pic.set_size_request(352, 220)
                card.append(pic)
            else:
                ph = Gtk.Box()
                ph.set_size_request(352, 220)
                card.append(ph)
            row = Gtk.Box(spacing=8)
            tl = Gtk.Label(label=it["title"], xalign=0)
            tl.add_css_class("bro-card-title")
            row.append(tl)
            if it["name"] == cur:
                b = Gtk.Label(label="riding")
                b.add_css_class("bro-riding")
                row.append(b)
            if it["origin"] == "user":
                b = Gtk.Label(label="yours")
                b.add_css_class("bro-yours")
                row.append(b)
            if it.get("mark"):
                b = Gtk.Label(label=f"⚠ {it['mark']}")
                b.add_css_class("bro-optin")
                b.set_tooltip_text("This deck switches on effects that look like breakage. Nothing is broken; "
                                   "the first ride asks once. Panic key: SUPER+CTRL+ALT+B")
                row.append(b)
            card.append(row)
            bl = Gtk.Label(label=it["blurb"], xalign=0, wrap=True, lines=2, max_width_chars=44)
            bl.set_ellipsize(3)  # Pango.EllipsizeMode.END
            bl.add_css_class("bro-card-blurb")
            card.append(bl)
            flow.append(card)
            children.append(it)
        idx = next((i for i, it in enumerate(items) if it["name"] == cur), 0)
        flow.select_child(flow.get_child_at_index(idx))

        def chosen():
            sel = flow.get_selected_children()
            return items[sel[0].get_index()] if sel else None

        def on_sel(_f):
            it = chosen()
            if it:
                armed["name"] = None
                ride.set_label("Ride it")
                status.set_label(f"{it['title']} — {it['name']}" + (f" · ⚠ {it['mark']}" if it.get("mark") else ""))

        armed = {"name": None}

        def do_ride(*_a):
            it = chosen()
            if not it:
                return
            yes = []
            if it.get("opt_in"):
                from . import optin
                if not optin.acknowledged(it["name"], it["opt_in"]):
                    if armed["name"] != it["name"]:
                        # the heads-up, in the picker itself: a second, explicit press rides it
                        armed["name"] = it["name"]
                        status.set_label(f"Heads-up: {it['title']} {it['mark']}. Nothing is broken. "
                                         f"Panic key SUPER+CTRL+ALT+B. Press Ride again to ride it.")
                        ride.set_label(f"Ride {it['title']} anyway")
                        return
                    yes = ["--yes"]
            armed["name"] = None
            ride.set_label("Ride it")
            ride.set_sensitive(False)
            status.set_label(f"riding {it['title']}…")

            def done(proc, res, _data=None):
                ok, out, err = proc.communicate_utf8_finish(res)
                if proc.get_exit_status() == 0:
                    result["rc"] = 0
                    status.set_label(f"🛹 riding {it['title']}. Looking good, bro.")
                    GLib.timeout_add(700, lambda: (win.close(), False)[1])
                else:
                    status.set_label("ride failed: " + ((err or out or "").strip().splitlines() or ["?"])[-1])
                    ride.set_sensitive(True)
            p = Gio.Subprocess.new(bro_cmd() + ["ride", it["name"], *yes], Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
            p.communicate_utf8_async(None, None, done, None)

        flow.connect("selected-children-changed", on_sel)
        flow.connect("child-activated", lambda *_: do_ride())
        ride.connect("clicked", do_ride)
        cancel.connect("clicked", lambda *_: win.close())
        keys = Gtk.EventControllerKey()

        def on_key(_c, keyval, _code, _state):
            if keyval == Gdk.KEY_Escape:
                win.close()
                return True
            if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                do_ride()
                return True
            return False
        keys.connect("key-pressed", on_key)
        win.add_controller(keys)
        on_sel(flow)
        win.present()
        if screenshot:
            GLib.timeout_add(1500, lambda: (subprocess.run(["grim", screenshot]), win.close(), False)[2])

    app.connect("activate", activate)
    app.run([])
    return result["rc"]


# ------------------------------------------------------------------------------------- fallbacks
def run_dmenu(items: list[dict]) -> int:
    lines = "\n".join(f"{i['title']}\t" + (f"[{i['mark']}] " if i.get("mark") else "") + i["blurb"] for i in items)
    try:
        r = subprocess.run(["noctalia", "dmenu", "-p", "Ride which deck?"], input=lines, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        return 1
    pickd = r.stdout.strip().split("\t")[0]
    it = next((i for i in items if i["title"] == pickd), None)
    return subprocess.run(bro_cmd() + ["ride", it["name"]]).returncode if it else 1


def run_fzf(items: list[dict]) -> int:
    lines = "\n".join(f"{i['name']}\t{i['title']}" + (f" [{i['mark']}]" if i.get("mark") else "") + f" — {i['blurb']}" for i in items)
    r = subprocess.run(["fzf", "--delimiter=\t", "--with-nth=2", "--prompt=deck> ", "--preview-window=right:60%",
                        "--preview", " ".join(bro_cmd()) + " preview {1}"], input=lines, stdout=subprocess.PIPE, text=True)
    name = r.stdout.split("\t")[0].strip()
    return subprocess.run(bro_cmd() + ["ride", name]).returncode if name else 1


def run_prompt(items: list[dict]) -> int:
    for n, i in enumerate(items, 1):
        print(f" {n}) {i['title']:<24} " + (f"[{i['mark']}] " if i.get("mark") else "") + i["blurb"][:70])
    try:
        v = input("ride which? ").strip()
    except EOFError:
        return 1
    if v.isdigit() and 1 <= int(v) <= len(items):
        return subprocess.run(bro_cmd() + ["ride", items[int(v) - 1]["name"]]).returncode
    return 1


def main(a) -> int:
    items = entries()
    if not items:
        print("bro deck: no decks found", file=sys.stderr)
        return 1
    ui = getattr(a, "ui", "auto")
    if ui in ("auto", "gtk") and gtk_ok():
        return run_gtk(items, getattr(a, "screenshot", None))
    if ui == "gtk":
        print("bro deck: GTK4 (python-gobject) or a display is missing", file=sys.stderr)
        return 1
    from . import noctalia
    if ui in ("auto", "dmenu") and shutil.which("noctalia") and noctalia.ipc_ok()[0]:   # our own home's Noctalia only
        return run_dmenu(items)
    if ui in ("auto", "fzf") and shutil.which("fzf") and sys.stdin.isatty():
        return run_fzf(items)
    return run_prompt(items)
