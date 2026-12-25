"""The Fit's choice providers, validated setters, and isolated app preview."""
from __future__ import annotations

import configparser
from functools import cache
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import signal
import struct
import subprocess
import sys
import tempfile

from PIL import Image

DIR = Path(__file__).resolve().parent
FIT = DIR.parent
ROOT = FIT.parent
sys.path[:0] = [str(FIT / "toolkit"), str(FIT / "icons")]
import fitapply as apply
import fitdeck

PANGRAM = "Sphinx of black quartz, judge my vow."
DIGITS = "0123456789"
PICKS = {
    "ui": ("Inter", "Adwaita Sans", "Open Sans", "Noto Sans", "Liberation Sans", "DejaVu Sans"),
    "mono": ("JetBrains Mono", "Adwaita Mono", "FantasqueSansM Nerd Font Mono", "MesloLGS Nerd Font Mono",
             "Noto Sans Mono", "DejaVu Sans Mono", "Liberation Mono"),
}
ENUMS = {
    "cursor.buttons": ("lefty", "righty"),
    "fit.folder_glass": ("aero", "smoked"),
    "fit.color_scheme": ("light", "dark", "deck"),
}
APPS = ("utilities-terminal", "system-file-manager", "web-browser", "preferences-system", "accessories-calculator",
        "folder")


def xdg(kind, suffix):
    return Path(os.environ.get(f"XDG_{kind}_HOME") or Path.home() / suffix)


def data_dirs():
    return [xdg("DATA", ".local/share"), *map(Path, os.getenv("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":"))]


@cache
def fonts(role):
    pattern = ":spacing=100" if role == "mono" else ":"
    result = subprocess.check_output(["fc-list", pattern, "--format", "%{family[0]}\n"], text=True)
    return set(result.splitlines())


def font_choices(role):
    deck = fitdeck.load()
    spec = fitdeck.get(deck, f"fit.font_{role}")
    installed = fonts(role)
    family, size = apply.resolve_font(spec, apply.UI_FALLBACKS if role == "ui" else apply.MONO_FALLBACKS, installed)
    size = fitdeck.get(deck, f"fit.font_{role}_size", size)
    for name in PICKS[role]:
        if name in installed:
            yield {"label": name, "value": f"{name} {apply.fmt_size(size)}", "current": name == family,
                   "pick": name == PICKS[role][0], "image": str(font_image(name, role))}


def cached_image(key, render):
    cache_dir = xdg("CACHE", ".cache") / "hyprbro/fit/appearance"
    cache_dir.mkdir(parents=True, exist_ok=True)
    dest = cache_dir / (hashlib.sha256(repr(key).encode()).hexdigest()[:24] + ".webp")
    if not dest.is_file():
        with tempfile.TemporaryDirectory(dir=cache_dir) as work:
            temp = Path(work) / "sample.webp"
            render(temp)
            temp.replace(dest)
    return dest


def font_image(family, role):
    """The letters that tell two typefaces apart, big enough to read on a tile."""
    def render(dest):
        sample = dest.with_suffix(".png")
        subprocess.run(["pango-view", "--no-display", "--pixels", "--margin=0", "--background=#151a23",
                        "--foreground=#edf2ff", f"--font={family}, 82",
                        "--text=" + ("0Oo 1lI" if role == "mono" else "Brag 27"), f"--output={sample}"],
                       check=True, stdout=subprocess.DEVNULL)
        with Image.open(sample) as image:
            canvas = Image.new("RGB", (384, 216), "#151a23")
            image.thumbnail((352, 190))
            canvas.paste(image, ((384 - image.width) // 2, (216 - image.height) // 2))
            canvas.save(dest, quality=92)
    return cached_image(("font-v5", family, role), render)


def themes(kind):
    loc = "themes" if kind == "gtk" else "icons"
    paths = [base / loc for base in data_dirs()]
    paths.append(Path.home() / ("." + loc))
    if kind == "theme":
        paths += [Path(p).expanduser() for p in os.getenv("XCURSOR_PATH", "").split(":") if p]
    result = {}
    for base in paths:
        for item in sorted(base.glob("*")):
            if item.name in ("default", "hicolor") or kind == "theme" and not re.fullmatch(r"[\w.-]+", item.name):
                continue
            matches = {"gtk": (item / "gtk-3.0/gtk.css").is_file,
                       "icons": (item / "index.theme").is_file,
                       "theme": (item / "cursors/left_ptr").is_file}
            if matches[kind]():
                if kind == "icons":
                    config = configparser.ConfigParser(interpolation=None)
                    try:
                        config.read(item / "index.theme", encoding="utf-8")
                        if not config.get("Icon Theme", "Directories", fallback=""):
                            continue
                    except (configparser.Error, UnicodeError):
                        continue
                result.setdefault(item.name, item)
    return result


def bros_icon(deck, name, size):
    import originals
    import render
    import tiles

    return render.svg_to_pil(originals.render_entry(tiles.Look(deck), originals.all_names()[name], False,
                                                    size=size), size)


def icon_image(name, deck):
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk
    def make(dest):
        canvas = Image.new("RGBA", (384, 216), "#151a23")
        theme = Gtk.IconTheme.new()
        theme.set_search_path([str(base / "icons") for base in data_dirs()] + [str(Path.home() / ".icons")])
        if name != "HyprBro":
            theme.set_custom_theme(name)
        for i, icon in enumerate(APPS):
            if name == "HyprBro":
                img = bros_icon(deck, icon, 92)
            else:
                alternatives = {"web-browser": "web-browser-symbolic", "multimedia-audio-player": "audio-x-generic"}
                info = theme.choose_icon([icon, alternatives.get(icon, icon), icon + "-symbolic"], 92, 0)
                if info is None:
                    continue
                pix = info.load_symbolic(Gdk.RGBA(0.86, 0.88, 0.94, 1))[0] if info.is_symbolic() else info.load_icon()
                img = Image.frombytes("RGBA" if pix.get_has_alpha() else "RGB",
                                      (pix.get_width(), pix.get_height()), pix.get_pixels(),
                                      "raw", "RGBA" if pix.get_has_alpha() else "RGB", pix.get_rowstride())
                img = img.resize((92, 92)) if img.width < 92 else img
                img.thumbnail((92, 92))
            x, y = 76 + i % 3 * 116, 9 + i // 3 * 106
            canvas.paste(img, (x - img.width // 2, y), img if img.mode == "RGBA" else None)
        canvas.convert("RGB").save(dest, quality=91)
    key = ("icons-v4", name, deck["palette"], deck["fit"]["icon_style"], deck["fit"]["folder_glass"])
    return cached_image(key, make)


def theme_name(name, folder):
    if name == "HyprBro":
        return "BrOS"
    index = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        index.read(folder / "index.theme", encoding="utf-8")
        return index["Icon Theme"]["Name"]
    except (configparser.Error, KeyError, UnicodeError):
        return name


def cursor_image(path):
    # Xcursor image chunks hold little-endian ARGB pixels. Show the nearest size to the BrOS pointer.
    def make(dest):
        data = path.read_bytes()
        header, _, count = struct.unpack_from("<III", data, 4)
        entries = [struct.unpack_from("<III", data, header + 12 * i) for i in range(count)]
        _, _, pos = min((entry for entry in entries if entry[0] == 0xfffd0002),
                        key=lambda entry: abs(entry[1] - 48))
        width, height = struct.unpack_from("<II", data, pos + 16)
        if not (0 < width <= 512 and 0 < height <= 512):
            raise ValueError("Invalid Xcursor dimensions")
        image = Image.frombytes("RGBA", (width, height), data[pos + 36:pos + 36 + width * height * 4], "raw", "BGRA")
        canvas = Image.new("RGB", (192, 108), "#151a23")
        image.thumbnail((88, 88))
        canvas.paste(image, ((192 - image.width) // 2, (108 - image.height) // 2), image)
        canvas.save(dest, quality=92)

    stat = path.stat()
    return cached_image(("cursor-v1", str(path), stat.st_mtime_ns, stat.st_size), make)


def choices(key):
    deck = fitdeck.load()
    if key in ("font_ui", "font_mono"):
        return list(font_choices(key.removeprefix("font_")))
    if key == "color_scheme":
        config = Path(os.environ.get("HYPRBRO_CONFIG") or xdg("CONFIG", ".config") / "hyprbro")
        try:
            all_decks = json.loads((config / "deck-overrides.json").read_text()).get("all", {})
        except (OSError, ValueError):
            all_decks = {}
        current = fitdeck.get(all_decks, "fit.color_scheme", "deck")
        return [{"value": value, "label": label, "current": value == current,
                 "image": str(DIR / "previews" / f"gtk-{shot}.jpg")}
                for value, label, shot in (("deck", "Follow the deck", "deck"), ("light", "Light", "light"),
                                            ("dark", "Dark", "dark"))]
    found = themes(key)
    if key == "theme":
        import looks
        items = [{"value": "", "label": "BrOS cursor look", "current": not looks.deck_look(deck)[1],
                  "image": str(DIR / "previews/cursor-rainbow.jpg")}]
        for name, item in sorted(found.items()):
            if looks.is_ours(name):
                continue
            try:
                image = cursor_image(item / "cursors/left_ptr")
            except (ValueError, OSError, struct.error):
                continue
            items.append({"value": name, "label": name, "image": str(image)})
        return items
    if key == "icons":
        return [{"value": name, "label": theme_name(name, found.get(name)), "image": str(icon_image(name, deck)),
                 "pick": name == "HyprBro"} for name in ("HyprBro", *sorted(set(found) - {"HyprBro"}))]
    if key == "gtk":
        return [{"value": name, "label": label, "image": str(DIR / "previews" / f"gtk-{shot}.jpg"),
                 "pick": name == "HyprBro"}
                for name, label, shot in (("HyprBro", "BrOS", "dark"), ("Adwaita", "Adwaita", "adwaita"),
                                           ("adw-gtk3", "Adwaita for GTK 3", "light"),
                                           ("adw-gtk3-dark", "Adwaita for GTK 3 Dark", "dark"))
                if name in ("HyprBro", "Adwaita") or name in found]
    raise ValueError(f"Unknown appearance choices: {key}")


def set_choice(key, value):
    if key in ENUMS:
        if value not in ENUMS[key]:
            raise ValueError(f"{key} expects {' or '.join(ENUMS[key])}")
    elif key in ("fit.font_ui_size", "fit.font_mono_size"):
        value = float(value)
        if not 8 <= value <= 32:
            raise ValueError("Font size must be between 8 and 32 points")
    else:
        raise ValueError(f"Unknown Fit setting: {key}")
    args = ["set", key, json.dumps(value)]
    if key == "fit.color_scheme" and value == "deck":
        args = ["unset", key]
    return subprocess.call([str(ROOT / "longboard/bin/bro-longboard"), *args, "--all"])


def gtk():
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk, Pango
    return Gtk, Pango


def browse_fonts(role):
    Gtk, Pango = gtk()
    dialog = Gtk.Dialog(title="All installed fonts", default_width=680, default_height=440)
    dialog.add_buttons("Close", Gtk.ResponseType.CANCEL, "Use font", Gtk.ResponseType.OK)
    view = Gtk.TreeView(model=Gtk.ListStore(str, str, str))
    for name in sorted(fonts(role), key=str.casefold):
        view.get_model().append([name, f"{PANGRAM}  {DIGITS}", f"{name}, 11"])
    for title, column in (("Font family", 0), ("Sample", 1)):
        cell = Gtk.CellRendererText(ypad=8)
        view.append_column(Gtk.TreeViewColumn(title, cell, text=column, font=2))
    scroll = Gtk.ScrolledWindow()
    scroll.add(view)
    box = dialog.get_content_area()
    box.pack_start(scroll, True, True, 0)
    label = Gtk.Label(label=f"{PANGRAM}\n{DIGITS}", margin=12)
    box.pack_start(label, False, False, 0)
    key = f"fit.font_{role}"
    deck = fitdeck.load()
    size = apply.split_font(fitdeck.get(deck, key))[1]
    size = fitdeck.get(deck, key + "_size", size)

    def sample(selection):
        model, row = selection.get_selected()
        if row is not None:
            name = model[row][0]
            label.modify_font(Pango.FontDescription.from_string(f"{name}, {size}"))

    view.get_selection().connect("changed", sample)
    view.get_selection().select_path(0)
    dialog.show_all()
    result = dialog.run()
    model, row = view.get_selection().get_selected()
    dialog.destroy()
    if result == Gtk.ResponseType.OK and row is not None:
        return subprocess.call([str(ROOT / "longboard/bin/bro-longboard"), "set", key,
                                json.dumps(f"{model[row][0]} {apply.fmt_size(size)}"), "--all"])
    return 0


def file_browser():
    Gtk, _ = gtk()
    window = Gtk.FileChooserDialog(title="Files · Fit preview", action=Gtk.FileChooserAction.OPEN,
                                   default_width=760, default_height=500)
    window.add_button("Close", Gtk.ResponseType.CLOSE)
    window.set_current_folder(str(Path.home() / "Preview"))
    window.run()
    window.destroy()


def preview_icons(home, deck):
    icons = home / ".local/share/icons/HyprBro"
    scaled = icons / "48x48/places"
    scaled.mkdir(parents=True)
    for name in (*APPS, "folder-documents", "folder-music", "folder-pictures", "folder-videos", "folder-home"):
        bros_icon(deck, name, 48).save(scaled / f"{name}.png")
    (icons / "index.theme").write_text(
        "[Icon Theme]\nName=HyprBro\nDirectories=48x48/places\nInherits=Adwaita,breeze,hicolor\n"
        "[48x48/places]\nSize=48\nType=Fixed\nContext=Places\n")


def prepare_preview(home, deck, custom_icons=False):
    home = Path(home)
    env = os.environ.copy()
    old_config = xdg("CONFIG", ".config")
    old_data = xdg("DATA", ".local/share")
    for kind, suffix in (("CONFIG", ".config"), ("DATA", ".local/share"), ("STATE", ".local/state"), ("CACHE", ".cache")):
        dest = home / suffix
        dest.mkdir(parents=True)
        env[f"XDG_{kind}_HOME"] = str(dest)
    env.update(HOME=str(home), GSETTINGS_BACKEND="memory", GTK_USE_PORTAL="0", GDK_BACKEND="wayland",
               QT_QPA_PLATFORM="wayland", QT_QPA_PLATFORMTHEME="qt6ct", GTK_A11Y="none", NO_AT_BRIDGE="1")
    for name in ("HYPRBRO_CONFIG", "HYPRBRO_STATE", "HYPRBRO_LIB", "HYPRBRO_RIG", "HYPRBRO_HYPR",
                 "DISPLAY", "GTK_THEME", "HYPRBRO_IN_JAIL"):
        env.pop(name, None)
    # Read shared theme/fonts assets through search paths so user config and cache stay private.
    env["XDG_DATA_DIRS"] = f'{old_data}:{env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"}'
    env["XCURSOR_PATH"] = ":".join(str(p) for p in (old_data / "icons", Path.home() / ".icons", Path("/usr/share/icons")))
    if fitdeck.get(deck, "fit.colors") == "noctalia":
        for rel in ("gtk-3.0/noctalia.css", "gtk-3.0/noctalia-extensions.css",
                    "gtk-4.0/noctalia.css", "gtk-4.0/noctalia-extensions.css", "qt6ct/colors/noctalia.conf",
                    "qt6ct/qt6ct.conf", "kdeglobals"):
            source = old_config / rel
            if source.is_file():
                dest = home / ".config" / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, dest)
        for version in ("gtk-3.0", "gtk-4.0"):
            directory = home / ".config" / version
            imports = [f'@import url("{file}");\n' for file in ("noctalia.css", "noctalia-extensions.css")
                       if (directory / file).exists()]
            if imports:
                (directory / "gtk.css").write_text("".join(imports))
    if custom_icons and deck["fit"]["icons"] == "HyprBro":
        preview_icons(home, deck)
    path = home / "deck.json"
    path.write_text(json.dumps(deck))
    env["HYPRBRO_DECK"] = str(path)
    subprocess.run([sys.executable, str(FIT / "toolkit/fitapply.py"), "apply", "--no-gsettings"],
                   env=env, check=True, stdout=subprocess.DEVNULL)
    sample = home / "Preview"
    for name in ("Documents", "Music", "Pictures", "Projects", "Videos"):
        (sample / name).mkdir(parents=True)
    (sample / "Read me.txt").write_text(f"{PANGRAM}\n{DIGITS}\n")
    return env, sample


def demo(key=None, value=None):
    if not os.environ.get("WAYLAND_DISPLAY"):
        raise ValueError("The app preview needs a Wayland session")
    deck = fitdeck.load()
    if key is not None:
        area, _, field = key.partition(".")
        allowed = {"font_ui", "font_mono", "font_ui_size", "font_mono_size",
                   "icons", "icon_style", "folder_glass", "gtk", "color_scheme", "colors", "gtk_glass"}
        if area != "fit" or field not in allowed:
            raise ValueError(f"No app preview for {key}")
        if field != "color_scheme" or value != "deck":
            deck[area][field] = value
    with tempfile.TemporaryDirectory(prefix="fit-preview-") as home:
        env, sample = prepare_preview(home, deck, custom_icons=key in ("fit.icon_style", "fit.folder_glass"))
        gtk_app = [shutil.which("thunar"), str(sample)] if shutil.which("thunar") else [
            sys.executable, str(__file__), "files"]
        qt_app = [shutil.which("dolphin"), "--new-window", str(sample)] if shutil.which("dolphin") else [
            shutil.which("qt6ct")]
        if not qt_app[0]:
            raise ValueError("The Qt app preview needs Dolphin or qt6ct")
        apps = []
        try:
            for command in (gtk_app, qt_app):
                apps.append(subprocess.Popen(["dbus-run-session", "--", *command], env=env, start_new_session=True))
            return int(any(code != 0 for code in [app.wait() for app in apps]))
        finally:
            for app in apps:
                if app.poll() is None:
                    os.killpg(app.pid, signal.SIGTERM)
                    app.wait()


def main(argv):
    cmd, *args = argv
    if cmd == "choices" and len(args) == 1:
        print(json.dumps(choices(*args)))
        return 0
    if cmd == "set" and len(args) == 2:
        return set_choice(*args)
    if cmd == "fonts" and len(args) == 1 and args[0] in PICKS:
        return browse_fonts(*args)
    if cmd == "files" and not args:
        file_browser()
        return 0
    if cmd == "spin" and (not args or len(args) == 2):
        return demo(args[0], json.loads(args[1])) if args else demo()
    raise ValueError("Use choices KEY, set KEY VALUE, fonts ui|mono, or spin [KEY JSON]")


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Fit: {error}")
