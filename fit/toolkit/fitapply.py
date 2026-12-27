#!/usr/bin/env python3
"""Fit toolkit applier: make GTK3, GTK4/libadwaita, Qt6 (qt6ct), Qt5 (qt5ct if present), kitty and fonts
follow the deck, on top of the colors the bar hands out (never fighting them).

  fitapply.py apply   [--deck F] [--no-gsettings] [--level full-send|chill|locked-in]
  fitapply.py restore                      undo everything recorded in the ledger
  fitapply.py fragment [--deck F]          print the Hyprland Lua fragment (for bro_fragment)
  fitapply.py cursor-theme [--level L]     print "THEME SIZE ANIM STANCE STYLE" for this deck + send level
  fitapply.py cursor-target [--level L]    the same + LOOK (rainbow|deck|neon|pink|chrome, "-" = foreign theme)
  fitapply.py status                       one-line status (doctor)

Every change is recorded on first touch in $HYPRBRO_STATE/fit/ledger.json (old value or "created"), so
`restore` (used by `hooks/install --uninstall`) puts the machine back exactly. Ownership:
  Fit owns:      color-schemes/HyprBro.colors, $HYPRBRO_LIB/fit/plugins (Dolphin thumbnailer), gtk-3.0/hyprbro.css, gtk-4.0/hyprbro.css, qt6ct/colors/hyprbro.conf, qt5ct/colors/hyprbro.conf,
                 kitty/hyprbro-fit.conf, kitty/hyprbro-colors.conf, fontconfig/conf.d/50-hyprbro-fit.conf,
                 uwsm/env.d/50-hyprbro-fit, ~/.icons/default/index.theme (cursor fallback for X11 apps)
  Fit edits:     one @import line in gtk-3.0/gtk.css + gtk-4.0/gtk.css (after the bar's), one include line at
                 the end of kitty.conf, keys in gtk-3.0/settings.ini, gtk-4.0/settings.ini, qt6ct.conf,
                 qt5ct.conf, kdeglobals ([Icons] Theme, [General] fonts, [WM] activeFont, [UiSettings] ColorScheme),
                 dolphinrc ([UiSettings] ColorScheme, [PreviewSettings] Plugins: directorythumbnail -> ours),
                 gsettings org.gnome.desktop.interface + wm.preferences titlebar-font
  The bar owns:  noctalia.css, noctalia-extensions.css, qt*ct/colors/noctalia.conf, kitty/themes/noctalia.conf,
                 the gtk-theme gsettings key (adw-gtk3 / adw-gtk3-dark; Fit sets the same value)
"""
import json
import math
import os
import shutil
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "lib"), os.path.join(HERE, "..", "cursors")]
import fitdeck  # noqa: E402
import floppy  # noqa: E402
import launchers  # noqa: E402

MARK = "HyprBro Fit"


# ---------------------------------------------------------------------------------------- paths
def home():
    return os.path.expanduser("~")


def cfg(*p):
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home(), ".config"), *p)


def data(*p):
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(home(), ".local", "share"), *p)


def hyprbro_lib(*p):
    return os.path.join(os.environ.get("HYPRBRO_LIB") or os.path.join(home(), ".local", "lib", "hyprbro"), *p)


def folderthumb_plugin_dir():
    """QT_PLUGIN_PATH entry holding kf6/thumbcreator/hyprbrofolderthumbnail.so ('' when not built)."""
    d = hyprbro_lib("fit", "plugins")
    return d if os.path.isfile(os.path.join(d, "kf6", "thumbcreator", "hyprbrofolderthumbnail.so")) else ""


def state(*p):
    base = os.environ.get("HYPRBRO_STATE") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.join(home(), ".local", "state"), "hyprbro")
    return os.path.join(base, "fit", *p)


def guard_home():
    """Refuse to write config when an XDG home or the HyprBro state dir lies outside HOME: a test harness
    that sandboxed HOME but inherited XDG_CONFIG_HOME & co. (2026-11-25 incident), or redirected the
    state dir so the restore ledger would be lost. core's dry-run jail sets HYPRBRO_IN_JAIL=1."""
    if os.environ.get("HYPRBRO_IN_JAIL"):
        return
    hm = os.path.realpath(home()).rstrip("/") + "/"
    bad = []
    for v in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "HYPRBRO_STATE", "HYPRBRO_LIB"):
        p = os.environ.get(v)
        if p and not (os.path.realpath(p) + "/").startswith(hm):
            bad.append("%s=%s" % (v, p))
    if not (os.path.realpath(state()) + "/").startswith(hm):
        bad.append("state=%s" % state())
    if bad:
        sys.stderr.write("fit: refusing to touch config for HOME=%s, outside it: %s\n" % (home(), " ".join(bad)))
        sys.exit(3)


# ---------------------------------------------------------------------------------------- ledger
class Ledger:
    """First-touch record of everything Fit changes, so restore is exact."""

    def __init__(self):
        self.path = state("ledger.json")
        self.entries = []
        try:
            with open(self.path) as f:
                self.entries = json.load(f).get("entries", [])
        except (OSError, ValueError):
            pass

    def _key(self, e):
        return (e["kind"], e.get("path"), e.get("section"), e.get("key"), e.get("schema"), e.get("line"))

    def has(self, e):
        k = self._key(e)
        return any(self._key(x) == k for x in self.entries)

    def add(self, e):
        if not self.has(e):
            self.entries.append(e)

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".new"
        with open(tmp, "w") as f:
            json.dump({"version": 1, "entries": self.entries}, f, indent=1)
        os.replace(tmp, self.path)


def backup_path(p):
    return state("backup", p.lstrip("/").replace("/", "__"))


def missing_dirs(path):
    out, d = [], os.path.dirname(path)
    while d and not os.path.isdir(d):
        out.append(d)
        d = os.path.dirname(d)
    return out


def write_owned(led, path, content, mode=0o644):
    """Write a file Fit owns. First touch: remember whether it existed (and back it up)."""
    e = {"kind": "file", "path": path}
    if not led.has(e):
        e["dirs_created"] = missing_dirs(path)
        if os.path.lexists(path):
            bp = backup_path(path)
            os.makedirs(os.path.dirname(bp), exist_ok=True)
            shutil.copy2(path, bp, follow_symlinks=False)
            e["backup"] = bp
        else:
            e["created"] = True
        led.add(e)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.isfile(path) and not os.path.islink(path):
        with open(path) as f:
            if f.read() == content:
                return False
    tmp = path + ".hyprbro-new"
    with open(tmp, "w") as f:
        f.write(content)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    return True


def ensure_line(led, path, line, after_pattern=None, at_end=False):
    """Make sure LINE is present (after the last line containing after_pattern, or at the end)."""
    lines = []
    if os.path.exists(path):
        with open(path) as f:
            lines = f.read().splitlines()
    else:
        led.add({"kind": "file", "path": path, "created": True, "dirs_created": missing_dirs(path)})
    e = {"kind": "line", "path": path, "line": line}
    if not led.has(e):
        # a line that is already there on first touch (e.g. a reinstall over a live setup) is not ours to remove
        e["preexisting"] = any(x.strip() == line.strip() for x in lines)
        led.add(e)
    want = [x for x in lines if x.strip() != line.strip()]
    pos = len(want)
    if after_pattern and not at_end:
        idx = [i for i, x in enumerate(want) if after_pattern in x]
        pos = (idx[-1] + 1) if idx else len(want)
    new = want[:pos] + [line] + want[pos:]
    if new == lines:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    real = os.path.realpath(path)
    with open(real, "w") as f:
        f.write("\n".join(new) + "\n")
    return True


def ini_set(led, path, section, key, value, expected=None):
    """Set key=value in [section] of an INI-ish file, preserving every other line."""
    lines = []
    if os.path.exists(path):
        with open(path) as f:
            lines = f.read().splitlines()
    cur, sec_start, sec_end, hit, old = None, None, None, None, None
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            if cur == section and sec_end is None:
                sec_end = i
            cur = s[1:-1]
            if cur == section and sec_start is None:
                sec_start = i
            continue
        if cur == section and "=" in s and not s.startswith(("#", ";")):
            k = s.split("=", 1)[0].strip()
            if k == key:
                hit, old = i, s.split("=", 1)[1]
    if sec_start is not None and sec_end is None:
        sec_end = len(lines)
    if (expected is not None and old != expected) or (value is None and hit is None):
        return False
    e = {"kind": "ini", "path": path, "section": section, "key": key}
    if not led.has(e):
        e["old"] = old
        e["file_existed"] = os.path.exists(path)
        e["section_created"] = sec_start is None
        e["dirs_created"] = missing_dirs(path)
        led.add(e)
    newline = "%s=%s" % (key, value)
    if value is None:
        lines.pop(hit)
    elif hit is not None:
        if lines[hit] == newline:
            return False
        lines[hit] = newline
    elif sec_start is not None:
        ins = sec_end
        while ins > sec_start + 1 and not lines[ins - 1].strip():
            ins -= 1
        lines.insert(ins, newline)
    else:
        if lines and lines[-1].strip():
            lines.append("")
        lines += ["[%s]" % section, newline]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    return True


# ---------------------------------------------------------------------------------------- gsettings
def sandboxed():
    """HOME is not the account's real home (test HOME): gsettings would still reach the live dconf."""
    import pwd
    try:
        real = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return True
    return os.path.realpath(home()) != os.path.realpath(real)


def gs_allowed():
    """gsettings exists and would not reach the live dconf from a sandbox."""
    return bool(shutil.which("gsettings")) and (
        os.environ.get("GSETTINGS_BACKEND") in ("memory", "keyfile")
        or not (sandboxed() or os.environ.get("HYPRBRO_NO_LIVE") == "1"))


def gs_available():
    if not gs_allowed():
        return False
    r = subprocess.run(["gsettings", "list-schemas"], capture_output=True, text=True)
    return "org.gnome.desktop.interface" in r.stdout


def gs_get(schema, key):
    r = subprocess.run(["gsettings", "get", schema, key], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def gs_all(schema):
    """Every key of a schema in one call. {} when the schema is not installed."""
    r = subprocess.run(["gsettings", "list-recursively", schema], capture_output=True, text=True)
    rows = (line.split(" ", 2) for line in r.stdout.splitlines())
    return {row[1]: row[2].strip() for row in rows if len(row) == 3 and row[0] == schema}


def gs_set(led, schema, key, gvariant_text, have=None):
    old = have.get(key) if have is not None else gs_get(schema, key)
    led.add({"kind": "gsettings", "schema": schema, "key": key, "old": old})
    if old == gvariant_text:
        return False
    subprocess.run(["gsettings", "set", schema, key, gvariant_text], check=False)
    return True


def restore_color_key(led, path, section, key, written):
    """Return a color setting to its original value if it is still Fit's."""
    for entry in led.entries:
        if (entry["kind"], entry.get("path"), entry.get("section"), entry.get("key")) == ("ini", path, section, key):
            return ini_set(led, path, section, key, entry.get("old"), expected=written)
    return False


def gq(s):
    return "'" + str(s).replace("\\", "\\\\").replace("'", "\\'") + "'"


# ---------------------------------------------------------------------------------------- fonts
def families():
    if not shutil.which("fc-list"):
        return set()
    r = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True)
    out = set()
    for line in r.stdout.splitlines():
        for fam in line.split(","):
            out.add(fam.strip())
    return out


def split_font(spec, default_size=11):
    parts = (spec or "").strip().rsplit(" ", 1)
    if len(parts) == 2 and parts[1].replace(".", "", 1).isdigit():
        return parts[0], float(parts[1])
    return (spec or "").strip(), float(default_size)


UI_FALLBACKS = ["Inter", "Inter Variable", "Adwaita Sans", "Cantarell", "Noto Sans", "DejaVu Sans"]
MONO_FALLBACKS = ["JetBrains Mono", "JetBrainsMono Nerd Font", "JetBrainsMono Nerd Font Mono", "Adwaita Mono",
                  "Noto Sans Mono", "DejaVu Sans Mono"]


def resolve_font(spec, fallbacks, fams):
    fam, size = split_font(spec)
    if not fams or fam in fams:
        return fam, size
    alias = {"JetBrainsMono Nerd Font": "JetBrains Mono", "JetBrains Mono": "JetBrainsMono Nerd Font",
             "Inter": "Inter Variable"}.get(fam)
    if alias and alias in fams:
        return alias, size
    for f in fallbacks:
        if f in fams:
            return f, size
    return fam, size


def fmt_size(s):
    return ("%d" % s) if float(s).is_integer() else ("%.1f" % s)


# ---------------------------------------------------------------------------------------- colors
def contrast_fg(bg):
    return (0.03, 0.04, 0.06) if fitdeck.luminance(bg) > 0.33 else (1.0, 1.0, 1.0)


def color_scheme(deck):
    scheme = fitdeck.get(deck, "fit.color_scheme", "dark")
    return scheme if scheme in ("light", "dark") else "dark"


def ui_colors(deck):
    p = deck["palette"]
    dark = color_scheme(deck) == "dark"
    if dark != (fitdeck.luminance(fitdeck.rgb(p["bg"])) < 0.25):
        neutral = ({"bg": "#0b0d12", "surface": "#161a22", "fg": "#e8ecf4", "muted": "#8b93a7"}
                   if dark else {"bg": "#f7f8fb", "surface": "#e8ebf2", "fg": "#1e2635", "muted": "#515a6d"})
        p = {**p, **neutral}
    R = fitdeck.rgb
    bg, surface, fg, muted = R(p["bg"]), R(p["surface"]), R(p["fg"]), R(p["muted"])
    accent, accent2 = R(p["accent"]), R(p["accent2"])
    step = 0.035 if dark else -0.035
    c = {
        "window_bg": surface,
        "view_bg": fitdeck.mix(bg, surface, 0.55),
        "headerbar_bg": fitdeck.lighten(surface, step * 0.8),
        "sidebar_bg": fitdeck.mix(surface, bg, 0.30),
        "card_bg": fitdeck.lighten(surface, step * 1.2),
        "popover_bg": fitdeck.lighten(surface, step * 1.6),
        "dialog_bg": fitdeck.lighten(surface, step * 0.8),
        "fg": fg, "muted": muted,
        "accent_bg": accent, "accent_fg": contrast_fg(accent),
        "accent": fitdeck.lighten(accent, 0.06) if dark else fitdeck.lighten(accent, -0.12),
        "accent2": accent2, "accent2_fg": contrast_fg(accent2),
        "destructive": R(p["bad"]), "destructive_fg": contrast_fg(R(p["bad"])),
        "success": R(p["good"]), "success_fg": contrast_fg(R(p["good"])),
        "warning": R(p["warn"]), "warning_fg": contrast_fg(R(p["warn"])),
        "bg": bg, "dark": dark,
    }
    return c


ANSI_HUES = {"red": 29.0, "yellow": 100.0, "green": 145.0, "cyan": 195.0, "blue": 262.0, "magenta": 325.0}


def _hue(c):
    lab = fitdeck.oklab(c)
    return math.degrees(math.atan2(lab[2], lab[1])) % 360, math.hypot(lab[1], lab[2]), lab[0]


def _lch(L, C, h):
    return fitdeck.from_oklab(L, C * math.cos(math.radians(h)), C * math.sin(math.radians(h)))


def terminal_colors(deck):
    """16 ANSI colors: palette.terminal wins; otherwise each hue is taken from the deck rainbow when one is
    within 35 degrees of the ANSI meaning (so red stays red for git diffs), else synthesized."""
    p = deck["palette"]
    term = p.get("terminal") or {}
    rb = [fitdeck.rgb(x) for x in p["rainbow"]]
    bg, fg, muted = fitdeck.rgb(p["bg"]), fitdeck.rgb(p["fg"]), fitdeck.rgb(p["muted"])
    normal, bright = {}, {}
    for name, h0 in ANSI_HUES.items():
        best, bd = None, 999
        for c in rb:
            h, C, _L = _hue(c)
            d = min(abs(h - h0), 360 - abs(h - h0))
            if C > 0.06 and d < bd:
                best, bd = c, d
        if best is not None and bd <= 35:
            h, C, _L = _hue(best)
            normal[name] = _lch(0.70, min(max(C, 0.11), 0.17), h)
            bright[name] = _lch(0.80, min(max(C, 0.10), 0.15), h)
        else:
            normal[name] = _lch(0.70, 0.14, h0)
            bright[name] = _lch(0.80, 0.12, h0)
    normal["black"] = fitdeck.mix(bg, fg, 0.16)
    bright["black"] = fitdeck.mix(bg, muted, 0.70)
    normal["white"] = fitdeck.mix(fg, muted, 0.35)
    bright["white"] = fitdeck.mix(fg, (1, 1, 1), 0.5)
    for k, v in (term.get("normal") or {}).items():
        if fitdeck.parse_hex(v):
            normal[k] = fitdeck.rgb(v)
    for k, v in (term.get("bright") or {}).items():
        if fitdeck.parse_hex(v):
            bright[k] = fitdeck.rgb(v)
    return normal, bright


NAMED_ACCENTS = {"blue": "#3584e4", "teal": "#2190a4", "green": "#3a944a", "yellow": "#c88800",
                 "orange": "#ed5b00", "red": "#e62d42", "pink": "#d56199", "purple": "#9141ac", "slate": "#6f8396"}


def nearest_named_accent(c):
    h0, C0, _ = _hue(c)
    if C0 < 0.04:
        return "slate"
    best, bd = "blue", 999
    for n, hx in NAMED_ACCENTS.items():
        if n == "slate":
            continue
        h, _C, _L = _hue(fitdeck.rgb(hx))
        d = min(abs(h - h0), 360 - abs(h - h0))
        if d < bd:
            best, bd = n, d
    return best


# ---------------------------------------------------------------------------------------- generators
H = fitdeck.to_hex


def gtk_css(deck, gtk4):
    c = ui_colors(deck)
    glass = bool(fitdeck.get(deck, "fit.gtk_glass", False))
    a = 0.82 if glass else 1.0

    def col(k, alpha=1.0):
        v = c[k]
        if alpha >= 0.999:
            return H(v)
        return "rgba(%d,%d,%d,%.2f)" % (round(v[0] * 255), round(v[1] * 255), round(v[2] * 255), alpha)

    names = [
        ("accent_color", col("accent")), ("accent_bg_color", col("accent_bg")), ("accent_fg_color", col("accent_fg")),
        ("destructive_color", col("destructive")), ("destructive_bg_color", col("destructive")),
        ("destructive_fg_color", col("destructive_fg")),
        ("success_color", col("success")), ("success_bg_color", col("success")), ("success_fg_color", col("success_fg")),
        ("warning_color", col("warning")), ("warning_bg_color", col("warning")), ("warning_fg_color", col("warning_fg")),
        ("error_color", col("destructive")), ("error_bg_color", col("destructive")),
        ("error_fg_color", col("destructive_fg")),
        ("window_bg_color", col("window_bg", a)), ("window_fg_color", col("fg")),
        ("view_bg_color", col("view_bg", a)), ("view_fg_color", col("fg")),
        ("headerbar_bg_color", col("headerbar_bg", min(1.0, a + 0.06))), ("headerbar_fg_color", col("fg")),
        ("headerbar_backdrop_color", "@window_bg_color"),
        ("sidebar_bg_color", col("sidebar_bg", a)), ("sidebar_fg_color", col("fg")),
        ("sidebar_backdrop_color", "@window_bg_color"),
        ("secondary_sidebar_bg_color", col("window_bg", a)), ("secondary_sidebar_fg_color", col("fg")),
        ("popover_bg_color", col("popover_bg")), ("popover_fg_color", col("fg")),
        ("card_bg_color", col("card_bg")), ("card_fg_color", col("fg")),
        ("dialog_bg_color", col("dialog_bg")), ("dialog_fg_color", col("fg")),
        ("overview_bg_color", col("sidebar_bg")), ("overview_fg_color", col("fg")),
        ("theme_selected_bg_color", "@accent_bg_color"), ("theme_selected_fg_color", "@accent_fg_color"),
    ]
    out = ["/* %s: deck '%s' color + polish layer. Generated, do not edit: `bro fit apply` rewrites it.\n"
           " * Imported after the bar's noctalia.css, so these win. fit.colors = \"noctalia\" leaves colors to\n"
           " * the bar and keeps only the polish rules. */" % (MARK, deck.get("name", "deck"))]
    if fitdeck.get(deck, "fit.colors", "deck") != "noctalia":
        out += ["@define-color %s %s;" % (k, v) for k, v in names]
        if gtk4:
            out.append(":root {")
            for k, v in names:
                if v.startswith("@"):
                    v = "var(--%s)" % v[1:].replace("_", "-")
                out.append("    --%s: %s;" % (k.replace("_", "-"), v))
            out.append("}")
    # polish: the jailbreak-era touch, kept readable. Suggested actions get a glossy accent gradient.
    g1, g2 = H(c["accent_bg"]), H(fitdeck.mix(c["accent_bg"], c["accent2"], 0.55))
    out.append("""
/* glossy suggested-action buttons (accent -> accent2), white text only when it reads */
button.suggested-action, button.suggested-action:backdrop {
    background-image: linear-gradient(to bottom, rgba(255,255,255,0.22), rgba(255,255,255,0.0) 55%%),
                      linear-gradient(to right, %s, %s);
    color: %s;
}
button.suggested-action:hover { background-image: linear-gradient(to bottom, rgba(255,255,255,0.30), rgba(255,255,255,0.04) 55%%), linear-gradient(to right, %s, %s); }
/* selection follows the deck accent */
selection, *:selected { background-color: alpha(@accent_bg_color, 0.45); }
""" % (g1, g2, H(contrast_fg(fitdeck.mix(c["accent_bg"], c["accent2"], 0.3))), g1, g2))
    if glass:
        out.append("/* Fit GTK glass */")
        if gtk4:
            out.append("window, .background { background-color: @window_bg_color; }")
        else:
            for selector, color in (("window, .background", "window_bg"), ("treeview.view, iconview.view", "view_bg"),
                                    ("placessidebar list", "sidebar_bg"), ("headerbar", "headerbar_bg")):
                out.append(f"{selector} {{ background-color: {col(color, a)}; }}")
    return "\n".join(out) + "\n"


def qt_colors(deck):
    c = ui_colors(deck)
    fg, bg, win = c["fg"], c["view_bg"], c["window_bg"]
    btn = c["card_bg"]
    light = fitdeck.lighten(btn, 0.12)
    mid = fitdeck.mix(btn, fg, 0.25)
    darkc = fitdeck.mix(c["bg"], (0, 0, 0), 0.4)

    def row(text_fg, hl, hl_fg):
        cols = [text_fg, btn, light, fitdeck.mix(btn, light, 0.5), darkc, mid, text_fg, (1, 1, 1), text_fg, bg, win,
                (0, 0, 0), hl, hl_fg, c["accent"], c["accent2"], fitdeck.mix(bg, win, 0.5), win, c["popover_bg"],
                fg, c["muted"], c["accent_bg"]]
        return ", ".join(H(x) for x in cols)

    disabled_fg = fitdeck.mix(fg, bg, 0.55)
    return ("# %s: Qt palette from deck '%s' (qt5ct/qt6ct). Generated.\n[ColorScheme]\n"
            "active_colors=%s\ndisabled_colors=%s\ninactive_colors=%s\n" % (
                MARK, deck.get("name", "deck"), row(fg, c["accent_bg"], c["accent_fg"]),
                row(disabled_fg, c["card_bg"], disabled_fg), row(fg, fitdeck.mix(c["accent_bg"], win, 0.35), c["accent_fg"])))


def _ini_get(path, section, key):
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    cur = None
    for ln in lines:
        st = ln.strip()
        if st.startswith("[") and st.endswith("]"):
            cur = st[1:-1]
        elif cur == section and "=" in st and st.split("=", 1)[0].strip() == key:
            return st.split("=", 1)[1]
    return None


def preview_plugins_with_ours():
    """Dolphin's enabled thumbnailers with 'directorythumbnail' swapped for ours (order kept). With no list
    configured anywhere, start from what KIO enables by default: every installed thumbnailer but text."""
    cur = _ini_get(cfg("dolphinrc"), "PreviewSettings", "Plugins") or _ini_get(cfg("kdeglobals"), "PreviewSettings", "Plugins")
    if cur is None:
        names = []
        for d in ("/usr/lib/qt6/plugins/kf6/thumbcreator",):
            if os.path.isdir(d):
                names += sorted(os.path.splitext(f)[0] for f in os.listdir(d) if f.endswith(".so"))
        if os.path.isdir("/usr/share/thumbnailers"):
            names += sorted(os.path.splitext(f)[0] for f in os.listdir("/usr/share/thumbnailers") if f.endswith(".thumbnailer"))
        lst = [n for n in names if n != "textthumbnail"] or ["directorythumbnail", "imagethumbnail", "jpegthumbnail"]
    else:
        lst = [x for x in cur.split(",") if x]
    out = ["hyprbrofolderthumbnail" if x == "directorythumbnail" else x for x in lst]
    if "hyprbrofolderthumbnail" not in out:
        out.insert(0, "hyprbrofolderthumbnail")
    seen = set()
    return [x for x in out if not (x in seen or seen.add(x))]


def kde_colors(deck):
    """KDE color scheme from the deck (same derivation as the GTK/Qt layer)."""
    c = ui_colors(deck)
    p = deck["palette"]

    def rgb(v):
        return "%d,%d,%d" % tuple(round(max(0, min(1, x)) * 255) for x in v[:3])
    fg, muted = c["fg"], c["muted"]
    common = {"ForegroundNormal": fg, "ForegroundInactive": muted, "ForegroundActive": c["accent"],
              "ForegroundLink": c["accent"], "ForegroundVisited": c["accent2"], "ForegroundNegative": c["destructive"],
              "ForegroundNeutral": c["warning"], "ForegroundPositive": c["success"],
              "DecorationFocus": c["accent_bg"], "DecorationHover": c["accent"]}
    groups = {
        "Colors:Window": {"BackgroundNormal": c["window_bg"], "BackgroundAlternate": c["card_bg"]},
        "Colors:View": {"BackgroundNormal": c["view_bg"], "BackgroundAlternate": fitdeck.mix(c["view_bg"], c["card_bg"], 0.5)},
        "Colors:Button": {"BackgroundNormal": c["card_bg"], "BackgroundAlternate": c["popover_bg"]},
        "Colors:Selection": {"BackgroundNormal": c["accent_bg"], "BackgroundAlternate": fitdeck.mix(c["accent_bg"], c["view_bg"], 0.45),
                             "ForegroundNormal": c["accent_fg"], "ForegroundInactive": c["accent_fg"],
                             "ForegroundActive": c["accent_fg"]},
        "Colors:Tooltip": {"BackgroundNormal": c["popover_bg"], "BackgroundAlternate": c["card_bg"]},
        "Colors:Complementary": {"BackgroundNormal": c["bg"], "BackgroundAlternate": c["window_bg"]},
        "Colors:Header": {"BackgroundNormal": c["headerbar_bg"], "BackgroundAlternate": c["window_bg"]},
        "Colors:Header][Inactive": {"BackgroundNormal": c["window_bg"], "BackgroundAlternate": c["window_bg"]},
    }
    out = ["# %s: KDE color scheme from deck '%s'. Generated." % (MARK, deck.get("name", "deck")),
           "[KDE]", "contrast=4", "", "[General]", "ColorScheme=HyprBro", "Name=HyprBro", "",
           "[ColorEffects:Disabled]", "Color=%s" % rgb(c["card_bg"]), "ColorAmount=0", "ColorEffect=0",
           "ContrastAmount=0.65", "ContrastEffect=1", "IntensityAmount=0.1", "IntensityEffect=2", "",
           "[ColorEffects:Inactive]", "ChangeSelectionColor=true", "Color=%s" % rgb(c["card_bg"]), "ColorAmount=0.025",
           "ColorEffect=2", "ContrastAmount=0.1", "ContrastEffect=2", "Enable=false", "IntensityAmount=0",
           "IntensityEffect=0", ""]
    for g, vals in groups.items():
        out.append("[%s]" % g)
        for k, v in sorted({**common, **vals}.items()):
            out.append("%s=%s" % (k, rgb(v)))
        out.append("")
    out += ["[WM]", "activeBackground=%s" % rgb(c["headerbar_bg"]), "activeBlend=%s" % rgb(c["accent_bg"]),
            "activeForeground=%s" % rgb(fg), "inactiveBackground=%s" % rgb(c["window_bg"]),
            "inactiveBlend=%s" % rgb(c["card_bg"]), "inactiveForeground=%s" % rgb(muted), ""]
    _ = p
    return "\n".join(out)


def qt_font(family, size, weight=400):
    return '"%s,%s,-1,5,%d,0,0,0,0,0,0,0,0,0,0,1"' % (family, fmt_size(size), weight)


def kitty_conf(deck, mono, mono_size, with_colors):
    lines = ["# %s: kitty fonts (+ deck colors). Generated; included at the end of kitty.conf." % MARK,
             "font_family      family=\"%s\"" % mono,
             "bold_font        auto", "italic_font      auto", "bold_italic_font auto",
             "font_size        %s" % fmt_size(mono_size),
             "# Nerd Font icons come from 'Symbols Nerd Font Mono' through fontconfig fallback",
             "disable_ligatures cursor"]
    if with_colors:
        lines.append("include hyprbro-colors.conf")
    return "\n".join(lines) + "\n"


def kitty_colors(deck):
    p = deck["palette"]
    c = ui_colors(deck)
    normal, bright = terminal_colors(deck)
    order = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"]
    out = ["# %s: terminal colors from deck '%s'. Generated." % (MARK, deck.get("name", "deck")),
           "foreground %s" % H(c["fg"]), "background %s" % H(fitdeck.rgb(p["bg"])),
           "selection_foreground %s" % H(c["accent_fg"]), "selection_background %s" % H(c["accent_bg"]),
           "cursor %s" % H(c["accent_bg"]), "cursor_text_color %s" % H(fitdeck.rgb(p["bg"])),
           "url_color %s" % H(c["accent2"]),
           "active_border_color %s" % H(c["accent_bg"]), "inactive_border_color %s" % H(c["card_bg"]),
           "active_tab_foreground %s" % H(c["accent_fg"]), "active_tab_background %s" % H(c["accent_bg"]),
           "inactive_tab_foreground %s" % H(c["muted"]), "inactive_tab_background %s" % H(c["window_bg"]),
           "tab_bar_background %s" % H(fitdeck.rgb(p["bg"]))]
    for i, n in enumerate(order):
        out.append("color%d %s" % (i, H(normal[n])))
    for i, n in enumerate(order):
        out.append("color%d %s" % (i + 8, H(bright[n])))
    return "\n".join(out) + "\n"


def fontconfig_xml(ui, mono):
    return """<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<!-- %s: one look for GTK, Qt, kitty and the bar. Generated by `bro fit apply`. -->
<fontconfig>
  <!-- Rendering: grayscale antialiasing + slight hinting. Consistent on mixed-DPI, scaled and rotated
       outputs (GTK4 ignores subpixel order anyway), no color fringes on DisplayLink monitors. -->
  <match target="font">
    <edit name="antialias" mode="assign"><bool>true</bool></edit>
    <edit name="hinting" mode="assign"><bool>true</bool></edit>
    <edit name="hintstyle" mode="assign"><const>hintslight</const></edit>
    <edit name="rgba" mode="assign"><const>none</const></edit>
    <edit name="lcdfilter" mode="assign"><const>lcddefault</const></edit>
    <edit name="embeddedbitmap" mode="assign"><bool>false</bool></edit>
  </match>
  <alias binding="strong"><family>sans-serif</family>
    <prefer><family>%s</family><family>Adwaita Sans</family><family>Noto Sans</family><family>Noto Color Emoji</family></prefer></alias>
  <alias binding="strong"><family>system-ui</family>
    <prefer><family>%s</family><family>Adwaita Sans</family><family>Noto Sans</family></prefer></alias>
  <alias binding="strong"><family>monospace</family>
    <prefer><family>%s</family><family>Symbols Nerd Font Mono</family><family>Adwaita Mono</family><family>Noto Color Emoji</family></prefer></alias>
  <!-- Nerd Font glyphs for any font that lacks them (bar, terminal, editors) -->
  <alias><family>%s</family><default><family>Symbols Nerd Font Mono</family></default></alias>
</fontconfig>
""" % (MARK, ui, ui, mono, mono)


def env_dropin(cursor_theme, size):
    out = ("# %s: cursor theme for the session (uwsm sources env.d/* after env, so this wins).\n"
           "# Rewritten by `bro send` / `bro bail`. Remove this file to go back to ~/.config/uwsm/env.\n"
           "export XCURSOR_THEME=%s\nexport XCURSOR_SIZE=%d\nexport HYPRCURSOR_THEME=%s\nexport HYPRCURSOR_SIZE=%d\n"
           % (MARK, shlex.quote(cursor_theme), size, shlex.quote(cursor_theme), size))
    out += ('# Qt apps read their colors and fonts from qt6ct.conf only when this names it\n'
            'export QT_QPA_PLATFORMTHEME="${QT_QPA_PLATFORMTHEME:-qt6ct}"\n')
    pd = folderthumb_plugin_dir()
    if pd:
        out += ("# Dolphin live folder previews: the HyprBro thumbnailer lives in a user-local Qt plugin path\n"
                'export QT_PLUGIN_PATH="%s${QT_PLUGIN_PATH:+:$QT_PLUGIN_PATH}"\n' % pd)
    return out


def default_cursor_index(cursor_theme):
    return ("# %s: X11/XWayland fallback cursor theme (was written by nwg-look before).\n"
            "[Icon Theme]\nName=Default\nComment=Default Cursor Theme\nInherits=%s\n" % (MARK, cursor_theme))


def lua_fragment(cursor_theme, size, buttons=None, droop="", way_back=False):
    theme = json.dumps(cursor_theme, ensure_ascii=False)
    out = (f"-- {MARK}: cursor theme for Hyprland and the apps it starts.\n"
           "-- Generated by fit/hooks. Skipped while bailed.\n"
           f'hl.env("XCURSOR_THEME", {theme})\nhl.env("XCURSOR_SIZE", "{size}")\n'
           f'hl.env("HYPRCURSOR_THEME", {theme})\nhl.env("HYPRCURSOR_SIZE", "{size}")\n')
    if buttons in ("lefty", "righty"):
        out += "hl.config({ input = { left_handed = %s } })\n" % ("true" if buttons == "lefty" else "false")
    out += floppy.lua(droop) + "\n"
    if way_back:       # a key of its own, there for as long as the pointer is floppy
        out += ('hl.bind("SUPER + ALT + P", hl.dsp.exec_cmd([["$HOME/.local/bin/bro" cursor floppy off]]), '
                '{ description = "Floppy pointer off", action = "cursor.floppy_off" })\n')
    out += 'if not os.getenv("QT_QPA_PLATFORMTHEME") then hl.env("QT_QPA_PLATFORMTHEME", "qt6ct") end\n'
    pd = folderthumb_plugin_dir()
    if pd:
        out += ("-- Dolphin live folder previews (user-local Qt plugin path; prepended once, reload-safe)\n"
                "do\n    local cur = os.getenv(\"QT_PLUGIN_PATH\") or \"\"\n"
                "    if not cur:find(\"%s\", 1, true) then\n"
                "        hl.env(\"QT_PLUGIN_PATH\", \"%s\" .. (cur ~= \"\" and (\":\" .. cur) or \"\"))\n"
                "    end\nend\n" % (pd, pd))
    return out


# ---------------------------------------------------------------------------------------- cursor naming
LEVEL_RANK = {"full": 2, "chill": 1, "still": 0}
SEND_TO_ANIM = {"full-send": "full", "chill": "chill", "locked-in": "still"}


def looks_is_ours(theme):
    import looks
    return looks.is_ours(theme)


def cursor_theme_for(deck, level=None):
    """-> (theme, anim, stance) for the deck's cursor look + stance and the send level (cursors/looks.py)."""
    import looks
    cur = deck.get("cursor") or {}
    cap = cur.get("animation", "full")
    cap = cap if cap in LEVEL_RANK else "full"
    want = SEND_TO_ANIM.get(level or os.environ.get("HYPRBRO_SEND") or "full-send", "full")
    anim = want if LEVEL_RANK[want] <= LEVEL_RANK[cap] else cap
    t = looks.target(deck, anim)       # a deck may also name any installed cursor theme (cursor.theme)
    return t["theme"], anim, t["stance"]


def installed_theme(deck, level=None):
    """The theme config files may name now. A HyprBro theme that is still being drawn is not named yet: its
    still variant stands in if that exists, else the files keep naming the theme they named before."""
    import looks
    import naming
    theme, anim, _stance = cursor_theme_for(deck, level)
    t = looks.target(deck, anim)
    if t["foreign"]:
        return theme
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(home(), ".local", "share")

    def on_disk(name):
        return naming.usable(os.path.join(data, "icons", name))

    # Size alone cannot distinguish two Decks using the same theme in different colors.
    import make
    names = [theme, looks.target(deck, "still")["theme"]]
    for name, variant in zip(names, (anim, "still")):
        if on_disk(name) and naming.covers(os.path.join(data, "icons", name), make.record_of(deck, t, variant)):
            return name

    previous = None
    try:
        with open(cfg("uwsm", "env.d", "50-hyprbro-fit")) as f:
            for line in f:
                if line.startswith("export HYPRCURSOR_THEME="):
                    previous = line.split("=", 1)[1].strip().strip("'")
    except OSError:
        pass
    for name in (previous, *names):
        if name and on_disk(name):
            return name
    return theme          # nothing of ours is built yet (a first install draws before it gets here)


def cursor_size_policy(deck):
    import naming
    return naming.cursor_size_policy(deck)


def cursor_size(deck):
    return cursor_size_policy(deck)[0]


# ---------------------------------------------------------------------------------------- apply / restore
def apply(deck, do_gsettings=True, level=None):
    led = Ledger()
    changed = []
    fams = families()
    ui, ui_size = resolve_font(fitdeck.get(deck, "fit.font_ui", "Inter 11"), UI_FALLBACKS, fams)
    mono, mono_size = resolve_font(fitdeck.get(deck, "fit.font_mono", "JetBrains Mono 11"), MONO_FALLBACKS, fams)
    ui_size = fitdeck.get(deck, "fit.font_ui_size", ui_size)
    mono_size = fitdeck.get(deck, "fit.font_mono_size", mono_size)
    dark = color_scheme(deck) == "dark"
    gtk_theme = fitdeck.get(deck, "fit.gtk", "HyprBro")
    if gtk_theme == "HyprBro":
        gtk_theme = "adw-gtk3-dark" if dark else "adw-gtk3"
    icons = fitdeck.get(deck, "fit.icons", "HyprBro") or "HyprBro"
    ctheme = installed_theme(deck, level)
    csize = cursor_size(deck)
    with_colors = fitdeck.get(deck, "fit.colors", "deck") != "noctalia"

    def note(flag, what):
        if flag:
            changed.append(what)

    # GTK 3 + 4: our CSS layer, imported after Noctalia's
    for ver, gtk4 in (("gtk-3.0", False), ("gtk-4.0", True)):
        note(write_owned(led, cfg(ver, "hyprbro.css"), gtk_css(deck, gtk4)), ver + "/hyprbro.css")
        note(ensure_line(led, cfg(ver, "gtk.css"), '@import url("hyprbro.css");', at_end=True), ver + "/gtk.css")
        ini = cfg(ver, "settings.ini")
        for k, v in (("gtk-icon-theme-name", icons), ("gtk-font-name", "%s %s" % (ui, fmt_size(ui_size))),
                     ("gtk-cursor-theme-name", ctheme), ("gtk-cursor-theme-size", str(csize)),
                     ("gtk-application-prefer-dark-theme", "1" if dark else "0")):
            note(ini_set(led, ini, "Settings", k, v), "%s %s" % (ver, k))
        if not gtk4:
            note(ini_set(led, ini, "Settings", "gtk-theme-name", gtk_theme),
                 "gtk-3.0 gtk-theme-name")
            for k, v in (("gtk-xft-antialias", "1"), ("gtk-xft-hinting", "1"), ("gtk-xft-hintstyle", "hintslight"),
                         ("gtk-xft-rgba", "none")):
                note(ini_set(led, ini, "Settings", k, v), "gtk-3.0 " + k)

    # Qt: qt6ct (and qt5ct when its config dir exists or qt5ct is installed)
    qt_dirs = ["qt6ct"] + (["qt5ct"] if (os.path.isdir(cfg("qt5ct")) or shutil.which("qt5ct")) else [])
    for q in qt_dirs:
        conf = cfg(q, q + ".conf")
        if with_colors:
            note(write_owned(led, cfg(q, "colors", "hyprbro.conf"), qt_colors(deck)), q + "/colors/hyprbro.conf")
            note(ini_set(led, conf, "Appearance", "color_scheme_path", cfg(q, "colors", "hyprbro.conf")), q + " colors")
            note(ini_set(led, conf, "Appearance", "custom_palette", "true"), q + " custom_palette")
        elif restore_color_key(led, conf, "Appearance", "color_scheme_path", cfg(q, "colors", "hyprbro.conf")):
            changed.append(q + " colors")
            note(restore_color_key(led, conf, "Appearance", "custom_palette", "true"), q + " custom_palette")
        note(ini_set(led, conf, "Appearance", "icon_theme", icons), q + " icon_theme")
        note(ini_set(led, conf, "Appearance", "style", "Fusion"), q + " style")
        note(ini_set(led, conf, "Fonts", "general", qt_font(ui, ui_size)), q + " font")
        note(ini_set(led, conf, "Fonts", "fixed", qt_font(mono, mono_size)), q + " fixed font")

    # KDE Frameworks apps (dolphin, kate...) read kdeglobals, not qt6ct: icons + fonts only. Colors there
    # belong to Noctalia's kcolorscheme template ([Colors:*], ColorScheme=noctalia).
    kg = cfg("kdeglobals")
    note(ini_set(led, kg, "Icons", "Theme", icons), "kdeglobals icons")
    for k, v in (("font", qt_font(ui, ui_size)), ("menuFont", qt_font(ui, ui_size)),
                 ("toolBarFont", qt_font(ui, ui_size)), ("smallestReadableFont", qt_font(ui, max(8, ui_size - 2))),
                 ("fixed", qt_font(mono, mono_size))):
        note(ini_set(led, kg, "General", k, v.strip('"')), "kdeglobals " + k)
    note(ini_set(led, kg, "WM", "activeFont", qt_font(ui, ui_size, 600).strip('"')), "kdeglobals activeFont")
    # Files opens Micro and "Open Terminal" in the terminal named here. Unnamed, KDE looks for Konsole.
    if not _ini_get(kg, "General", "TerminalApplication"):
        note(ini_set(led, kg, "General", "TerminalApplication", "kitty"), "kdeglobals terminal")
        note(ini_set(led, kg, "General", "TerminalService", "kitty.desktop"), "kdeglobals terminal service")

    # KDE apps outside Plasma take their palette from the app-level [UiSettings] ColorScheme (KColorSchemeManager);
    # kdeglobals is merged into every KDE app's config, dolphinrc names its own scheme.
    if with_colors:
        note(write_owned(led, data("color-schemes", "HyprBro.colors"), kde_colors(deck)), "HyprBro.colors")
        note(ini_set(led, kg, "UiSettings", "ColorScheme", "HyprBro"), "kdeglobals ColorScheme")
        if os.path.exists(cfg("dolphinrc")) or shutil.which("dolphin"):
            note(ini_set(led, cfg("dolphinrc"), "UiSettings", "ColorScheme", "HyprBro"), "dolphinrc ColorScheme")
    else:
        note(restore_color_key(led, kg, "UiSettings", "ColorScheme", "HyprBro"), "kdeglobals ColorScheme")
        note(restore_color_key(led, cfg("dolphinrc"), "UiSettings", "ColorScheme", "HyprBro"), "dolphinrc ColorScheme")
    # Files opens archives like folders. Turning that off removes the key, so set it only once.
    archives = {"kind": "ini", "path": cfg("dolphinrc"), "section": "General", "key": "BrowseThroughArchives"}
    if (os.path.exists(cfg("dolphinrc")) or shutil.which("dolphin")) and not led.has(archives) \
            and _ini_get(cfg("dolphinrc"), "General", "BrowseThroughArchives") is None:
        note(ini_set(led, cfg("dolphinrc"), "General", "BrowseThroughArchives", "true"), "dolphinrc archives")
    # Dolphin live folder previews: our thumbnailer replaces the stock "directorythumbnail" in the list
    if folderthumb_plugin_dir() and (os.path.exists(cfg("dolphinrc")) or shutil.which("dolphin")):
        plugins = preview_plugins_with_ours()
        note(ini_set(led, cfg("dolphinrc"), "PreviewSettings", "Plugins", ",".join(plugins)), "dolphin previews")

    # kitty: our include goes last so it wins over Noctalia's theme include
    note(write_owned(led, cfg("kitty", "hyprbro-fit.conf"), kitty_conf(deck, mono, mono_size, with_colors)),
         "kitty/hyprbro-fit.conf")
    if with_colors:
        note(write_owned(led, cfg("kitty", "hyprbro-colors.conf"), kitty_colors(deck)), "kitty/hyprbro-colors.conf")
    note(ensure_line(led, cfg("kitty", "kitty.conf"), "include hyprbro-fit.conf", at_end=True), "kitty.conf include")

    # fonts
    note(write_owned(led, cfg("fontconfig", "conf.d", "50-hyprbro-fit.conf"), fontconfig_xml(ui, mono)),
         "fontconfig")

    # cursor for the session: uwsm drop-in + X11 default fallback
    note(write_owned(led, cfg("uwsm", "env.d", "50-hyprbro-fit"), env_dropin(ctheme, csize)), "uwsm env.d")
    note(write_owned(led, os.path.join(home(), ".icons", "default", "index.theme"), default_cursor_index(ctheme)),
         "~/.icons/default")

    # launchers no icon theme can restyle (Icon=/absolute/path, T3 Code & co.) or that share another app's generic
    # icon: point them at their HyprBro tiles (lib/launchers.py), and keep them there with a tiny watcher unit
    note(apply_launchers(led, icons), "launchers")

    gs_done = []
    I = "org.gnome.desktop.interface"
    have = gs_all(I) if do_gsettings and gs_allowed() else {}
    if have:
        for k, v in (("icon-theme", gq(icons)), ("cursor-theme", gq(ctheme)), ("cursor-size", str(csize)),
                     ("font-name", gq("%s %s" % (ui, fmt_size(ui_size)))),
                     ("document-font-name", gq("%s %s" % (ui, fmt_size(ui_size + 1)))),
                     ("monospace-font-name", gq("%s %s" % (mono, fmt_size(mono_size)))),
                     ("color-scheme", gq("prefer-dark" if dark else "prefer-light")),
                     ("gtk-theme", gq(gtk_theme)),
                     ("font-antialiasing", gq("grayscale")), ("font-hinting", gq("slight")),
                     ("accent-color", gq(nearest_named_accent(fitdeck.rgb(deck["palette"]["accent"]))))):
            if gs_set(led, I, k, v, have):
                gs_done.append(k)
        if gs_set(led, "org.gnome.desktop.wm.preferences", "titlebar-font", gq("%s Bold %s" % (ui, fmt_size(ui_size)))):
            gs_done.append("titlebar-font")
    led.save()
    return {"changed": changed, "gsettings": gs_done, "font_ui": "%s %s" % (ui, fmt_size(ui_size)),
            "font_mono": "%s %s" % (mono, fmt_size(mono_size)), "cursor": ctheme, "cursor_size": csize,
            "icons": icons}


LAUNCHER_UNITS = ("hyprbro-fit-launchers.path", "hyprbro-fit-launchers.service", "hyprbro-fit-ready.service")


def stable_root(root):
    """A release snapshot (…/release/<hash>) gets pruned by later releases: anything written to disk names
    …/release/current when that is what the snapshot is (same rule as lingo/lib/lingo/env.py _stable())."""
    root = os.path.realpath(root)
    parent = os.path.dirname(root)
    cur = os.path.join(parent, "current")
    try:
        if os.path.basename(parent) == "release" and os.path.islink(cur) and os.path.realpath(cur) == root:
            return cur
    except OSError:
        pass
    return root


def launcher_units():
    root = stable_root(os.path.join(HERE, "..", ".."))
    units = []
    for name in LAUNCHER_UNITS:
        with open(os.path.join(HERE, "..", "systemd", name)) as f:
            units.append((name, f.read().replace("@HYPRBRO_ROOT@", root)))
    return units


def apply_launchers(led, icons, dry=False):
    """-> True when a launcher file changed. Needs the generated theme (its tiles decide what can be pointed)."""
    theme_dir = data("icons", icons)
    if not os.path.isfile(os.path.join(theme_dir, ".hyprbro-fit-stamp")):
        return False
    if not dry:
        led.add({"kind": "launchers", "path": launchers.state_dir("launchers.json")})
        for name, text in launcher_units():
            write_owned(led, cfg("systemd", "user", name), text)
    rep = launchers.apply(theme_dir, dry=dry)
    apply_launchers.last = rep
    return any(r.get("changed") for r in rep)


def restore():
    led = Ledger()
    out = []
    for e in reversed(led.entries):
        k = e["kind"]
        try:
            if k == "launchers":
                for r in launchers.restore():
                    out.append("launcher %s" % json.dumps(r, sort_keys=True))
            elif k == "gsettings":
                if e.get("old") is not None and shutil.which("gsettings"):
                    subprocess.run(["gsettings", "set", e["schema"], e["key"], e["old"]], check=False)
                    out.append("gsettings %s %s" % (e["key"], e["old"]))
            elif k == "ini":
                p = e["path"]
                if not os.path.exists(p):
                    continue
                if e.get("old") is None:
                    with open(p) as f:
                        lines = f.read().splitlines()
                    cur, keep = None, []
                    for ln in lines:
                        s = ln.strip()
                        if s.startswith("[") and s.endswith("]"):
                            cur = s[1:-1]
                        if cur == e["section"] and "=" in s and s.split("=", 1)[0].strip() == e["key"]:
                            continue
                        keep.append(ln)
                    if e.get("section_created"):
                        keep = _drop_empty_section(keep, e["section"])
                    with open(p, "w") as f:
                        f.write("\n".join(keep) + "\n")
                else:
                    _ini_put(p, e["section"], e["key"], e["old"])
                out.append("ini %s [%s] %s" % (p, e["section"], e["key"]))
            elif k == "line":
                p = e["path"]
                if e.get("preexisting"):
                    continue
                if os.path.exists(p):
                    with open(p) as f:
                        lines = f.read().splitlines()
                    keep = [x for x in lines if x.strip() != e["line"].strip()]
                    if keep != lines:
                        with open(os.path.realpath(p), "w") as f:
                            f.write("\n".join(keep) + ("\n" if keep else ""))
                    out.append("line %s" % p)
            elif k == "file":
                p = e["path"]
                if e.get("created"):
                    if os.path.lexists(p):
                        os.remove(p)
                        out.append("removed %s" % p)
                    for d in e.get("dirs_created", []):
                        try:
                            os.rmdir(d)
                        except OSError:
                            pass
                elif e.get("backup") and os.path.lexists(e["backup"]):
                    if os.path.lexists(p):
                        os.remove(p)
                    shutil.copy2(e["backup"], p, follow_symlinks=False)
                    out.append("restored %s" % p)
        except OSError as ex:
            out.append("FAILED %s: %s" % (e, ex))
    # INI files Fit created from nothing (e.g. kdeglobals on a non-KDE box): drop them once empty
    for e in led.entries:
        if e["kind"] == "ini" and e.get("file_existed") is False and os.path.isfile(e["path"]):
            with open(e["path"]) as f:
                if not any("=" in ln for ln in f.read().splitlines()):
                    os.remove(e["path"])
                    out.append("removed %s" % e["path"])
                    for d in e.get("dirs_created", []):
                        try:
                            os.rmdir(d)
                        except OSError:
                            pass
    # every directory Fit created (recorded on first touch), deepest first, if it ended up empty
    dirs = sorted({d for e in led.entries for d in e.get("dirs_created", [])}, key=lambda d: -d.count(os.sep))
    for d in dirs:
        try:
            os.rmdir(d)
            out.append("removed dir %s" % d)
        except OSError:
            pass
    try:
        os.remove(led.path)
    except OSError:
        pass
    return out


def _drop_empty_section(lines, section):
    """Remove [section] (and the blank line before it) when it has no keys left."""
    out, i = [], 0
    while i < len(lines):
        s = lines[i].strip()
        if s == "[%s]" % section:
            j = i + 1
            while j < len(lines) and not (lines[j].strip().startswith("[") and lines[j].strip().endswith("]")):
                if lines[j].strip():
                    break
                j += 1
            else:
                if out and not out[-1].strip():
                    out.pop()
                i = j
                continue
        out.append(lines[i])
        i += 1
    return out


def _ini_put(path, section, key, value):
    class _Null:
        def has(self, e):
            return True

        def add(self, e):
            pass
    ini_set(_Null(), path, section, key, value)


def status(deck):
    problems = []
    led = Ledger()
    if not led.entries:
        return 1, "not applied (run `bro fit apply` or the deck hook)"
    for ver in ("gtk-3.0", "gtk-4.0"):
        try:
            with open(cfg(ver, "gtk.css")) as f:
                if "hyprbro.css" not in f.read():
                    problems.append(ver + " import missing")
        except OSError:
            problems.append(ver + "/gtk.css missing")
    try:
        with open(cfg("kitty", "kitty.conf")) as f:
            kl = [x.strip() for x in f.read().splitlines() if x.strip().startswith("include")]
        if not kl or kl[-1] != "include hyprbro-fit.conf":
            problems.append("kitty include not last")
    except OSError:
        pass
    if gs_available():
        ct, _a, _s = cursor_theme_for(deck)
        cur = gs_get("org.gnome.desktop.interface", "cursor-theme")
        if cur and cur.strip("'") not in (ct, "Adwaita") and not looks_is_ours(cur.strip("'")):
            problems.append("cursor-theme is %s" % cur)
        elif cur and cur.strip("'") != ct:
            import ready
            if ready.stalled_pointer(deck, ct, cur.strip("'")):
                problems.append("The pointer is stuck on its first frame. Run `bro fit ready`")
    note = cursor_size_policy(deck)[1]
    # launchers Fit points at tiles: an app that rewrote its .desktop since (and no watcher re-pointed it)
    lst = launchers.load_state().get("entries", {})
    drift = [d for d, r in lst.items() if r.get("mode") == "inplace" and os.path.exists(r["path"])
             and launchers.sha(launchers.read(r["path"])) != r.get("patched_sha")]
    if drift:
        problems.append("%d launcher(s) back on their raw icon: %s (run `bro fit launchers`; the watcher "
                        "hyprbro-fit-launchers.path does it on its own)" % (len(drift), ", ".join(sorted(drift))))
    if lst:
        note = (note + "; " if note else "") + "%d launcher(s) on their tiles" % (len(lst) - len(drift))
    msg = "; ".join(problems) if problems else "toolkits follow the deck"
    return (1 if problems else 0), (msg + ("; " + note if note else ""))


def cursor_target(deck, level=None):
    """THEME SIZE ANIM STANCE STYLE LOOK (LOOK = "-" for a foreign theme)"""
    import looks
    t, anim, stance = cursor_theme_for(deck, level)
    tg = looks.target(deck, anim)
    return "%s %d %s %s %s %s" % (t, cursor_size(deck), anim, stance, tg["style"], tg["look"] or "-")


def fragment(deck, ready_theme=None):
    """The Hyprland fragment. Deliberately independent of the send level: core reloads Hyprland when a fragment
    changes, so it only changes with the deck; send switches the live cursor with hyprctl setcursor."""
    t = ready_theme or installed_theme(deck, "full-send")
    way_back = floppy.on(deck)
    return lua_fragment(t, cursor_size(deck), fitdeck.get(deck, "cursor.buttons"),
                        floppy.code(deck, way_back and less_motion()), way_back)


def less_motion():
    path = os.path.join(HERE, "..", "..", "longboard", "lib")
    if path not in sys.path:
        sys.path.append(path)
    from longboard import optin
    return optin.less_motion()


def main():
    import argparse
    sys.path.append(os.path.join(HERE, "../../core/lib"))
    from quick_args import Parser
    ap = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["apply", "restore", "fragment", "cursor-theme", "cursor-target", "status", "env",
                                    "send-prep", "launchers"])
    ap.add_argument("--dry", action="store_true", help="launchers: only say what would change")
    ap.add_argument("--deck", default=os.environ.get("HYPRBRO_DECK"))
    ap.add_argument("--no-gsettings", action="store_true")
    ap.add_argument("--level", default=None)
    ap.add_argument("--icons", default=None, help="send-prep: also say which cursor can be shown from this folder")
    ap.add_argument("--theme", default=None, help="env: cursor theme to write (bail uses Adwaita)")
    a = ap.parse_args()
    deck = fitdeck.load(a.deck)
    if a.cmd in ("apply", "env", "send-prep", "restore", "launchers"):
        guard_home()
    if a.cmd == "apply":
        print(json.dumps(apply(deck, not a.no_gsettings, a.level), indent=1))
    elif a.cmd == "restore":
        print("\n".join(restore()))
    elif a.cmd == "fragment":
        sys.stdout.write(fragment(deck))
    elif a.cmd == "cursor-theme":
        import looks
        t, anim, stance = cursor_theme_for(deck, a.level)
        print("%s %d %s %s %s" % (t, cursor_size(deck), anim, stance, looks.target(deck, anim)["style"]))
    elif a.cmd == "cursor-target":
        if a.theme:  # cursor-finish may be publishing a still stand-in or the final animation
            import looks
            import make
            want = make.anim_for(deck, a.level)
            target = looks.target(deck, want)
            variant = want if a.theme == target["theme"] else "still"
            if (target["foreign"] or looks.target(deck, variant)["theme"] != a.theme or
                    not make.fresh(data("icons"), a.theme, deck, target["look"], variant, target["lean"],
                                   target["stance"] == "goofy", target["style"])):
                sys.exit(1)
        print(cursor_target(deck, a.level))
    elif a.cmd == "env":
        led = Ledger()
        t = a.theme or installed_theme(deck, a.level)
        write_owned(led, cfg("uwsm", "env.d", "50-hyprbro-fit"), env_dropin(t, cursor_size(deck)))
        write_owned(led, os.path.join(home(), ".icons", "default", "index.theme"), default_cursor_index(t))
        led.save()
    elif a.cmd == "send-prep":
        # one cheap call for hooks/send: env drop-in + X11 fallback + fragment text + target on stdout
        t, anim, stance = cursor_theme_for(deck, a.level)
        size = cursor_size(deck)
        led = Ledger()
        named = installed_theme(deck, a.level)
        write_owned(led, cfg("uwsm", "env.d", "50-hyprbro-fit"), env_dropin(named, size))
        write_owned(led, os.path.join(home(), ".icons", "default", "index.theme"), default_cursor_index(named))
        led.save()
        print("%s %d %s %s" % (t, size, anim, stance))
        if a.icons:
            # the answers of cursor-target and `make.py ensure --mode have`, without two more Python starts
            import looks
            import make
            tg = looks.target(deck, anim)
            print("%s %d %s %s %s %s" % (t, size, anim, stance, tg["style"], tg["look"] or "-"))
            if not tg["foreign"]:
                print("\n".join(make.have(a.icons, deck, tg, anim)))
    elif a.cmd == "launchers":
        # the watcher's entry point (hyprbro-fit-launchers.service): cheap, no re-tiling
        led = Ledger()
        apply_launchers(led, fitdeck.get(deck, "fit.icons", "HyprBro") or "HyprBro", dry=a.dry)
        if not a.dry:
            led.save()
        print(json.dumps(getattr(apply_launchers, "last", []), indent=1))
    elif a.cmd == "status":
        rc, msg = status(deck)
        print(msg)
        sys.exit(rc)


if __name__ == "__main__":
    main()
