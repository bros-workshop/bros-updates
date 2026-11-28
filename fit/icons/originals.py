"""The hand-designed HyprBro originals: what replaces what, and how each kind is drawn.

kind "app"    glyph on a squircle tile        (apps, actions, devices, places like trash)
kind "folder" folders v5: tron glass (deck fit.folder_glass: aero | smoked) with the type glyph cut into a
              sandblasted plaque, over sheets (places), see tron.py; also emits the back/front/mask layers the
              Dolphin live-preview plugin (folderthumb/) composes
kind "tron"   tron neon-glass tile + line glyph (trash, network, devices)
kind "mime"   glass page + colored emblem badge (mimetypes)
Colors are deck colors: an int is an index into palette.rainbow (cycled), or accent/accent2/muted.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import fitdeck  # noqa: E402
import glyphs as G  # noqa: E402
import tiles  # noqa: E402
import tron  # noqa: E402

# (context, kind, glyph, color, names...)  the first name is the canonical file, the rest are aliases
CATALOG = [
    # ------------------------------------------------------------------ apps
    ("apps", "app", G.terminal, 3, ["utilities-terminal", "terminal", "org.gnome.Terminal", "org.gnome.Console",
                                     "org.gnome.Ptyxis", "xterm", "org.kde.konsole", "konsole", "foot"]),
    ("apps", "app", G.folder_glyph, 5, ["system-file-manager", "org.gnome.Nautilus", "org.kde.dolphin", "thunar",
                                         "org.xfce.thunar", "nemo", "pcmanfm", "pcmanfm-qt", "file-manager"]),
    ("apps", "app", G.globe, 4, ["web-browser", "internet-web-browser", "browser"]),
    ("apps", "app", G.gear, "muted", ["preferences-system", "systemsettings", "org.gnome.Settings",
                                        "gnome-control-center", "preferences-desktop", "applications-system",
                                        "settings"]),
    ("apps", "app", G.app_grid, "accent", ["view-app-grid", "applications-all", "launcher", "app-launcher"]),
    ("apps", "app", G.rainbow_ring, "accent2", ["hyprbro", "start-here", "distributor-logo",
                                                  "distributor-logo-hyprbro"]),
    ("apps", "app", G.text_editor, 2, ["accessories-text-editor", "org.gnome.TextEditor", "gedit", "org.gnome.gedit",
                                         "org.xfce.mousepad", "text-editor"]),
    ("apps", "app", G.calculator, 1, ["accessories-calculator", "org.gnome.Calculator", "gnome-calculator",
                                        "org.kde.kcalc", "galculator", "calculator"]),
    ("apps", "app", G.pulse, 3, ["utilities-system-monitor", "org.gnome.SystemMonitor", "gnome-system-monitor",
                                   "system-monitor", "ksysguard", "org.kde.plasma-systemmonitor"]),
    ("apps", "app", G.note, 0, ["multimedia-audio-player", "audio-player", "org.gnome.Music", "music"]),
    ("apps", "app", G.film, 6, ["multimedia-video-player", "video-player", "org.gnome.Totem", "totem",
                                  "org.gnome.Showtime"]),
    ("apps", "app", G.picture, 4, ["image-viewer", "org.gnome.Loupe", "eog", "org.gnome.eog", "multimedia-photo-viewer",
                                     "gthumb"]),
    ("apps", "app", G.screenshot, 5, ["accessories-screenshot", "applets-screenshooter", "org.gnome.Screenshot",
                                        "screenshot", "gnome-screenshot", "spectacle", "org.kde.spectacle"]),
    ("apps", "app", G.calendar, 0, ["office-calendar", "org.gnome.Calendar", "calendar", "x-office-calendar"]),
    ("apps", "app", G.rainbow_arc, "accent2", ["preferences-desktop-theme", "preferences-desktop-color",
                                                 "preferences-color", "applications-graphics"]),
    # round 6: GTK / Qt theme settings no longer share the HyprBro Customize arc (qt*ct use the generic theme
    # icon name, so Fit's launcher overrides point them here: lib/launchers.py REMAP)
    ("apps", "app", lambda c: G.theme_tag(c, "GTK"), 4, ["nwg-look", "hyprbro-app-nwg-look"]),
    ("apps", "app", lambda c: G.theme_tag(c, "Qt", 54), 3, ["hyprbro-app-qt6ct", "qt6ct"]),
    ("apps", "app", lambda c: G.theme_tag(c, "Qt5", 46), 3, ["hyprbro-app-qt5ct", "qt5ct"]),
    ("apps", "app", G.topology, 5, ["hwloc", "lstopo", "hyprbro-app-lstopo"]),
    ("apps", "app", G.webcam, 4, ["qv4l2", "hyprbro-app-qv4l2"]),
    ("apps", "app", G.capture, 0, ["qvidcap", "hyprbro-app-qvidcap"]),
    ("apps", "app", G.wallpaper, 4, ["preferences-desktop-wallpaper", "wallpaper"]),
    ("apps", "app", G.question, 5, ["help-browser", "help-contents", "org.gnome.Yelp", "yelp", "help-faq"]),
    ("apps", "app", G.info, 4, ["help-about", "about"]),
    ("apps", "app", G.bag, 1, ["system-software-install", "org.gnome.Software", "software-store", "octopi",
                                 "pamac", "software-center", "plasmadiscover", "org.kde.discover"]),
    ("apps", "app", G.envelope, 5, ["internet-mail", "mail-client", "evolution", "org.gnome.Evolution",
                                      "geary", "org.gnome.Geary"]),
    # ------------------------------------------------------------------ session actions
    ("actions", "app", G.power, 0, ["system-shutdown", "system-power-off", "shutdown", "gnome-shutdown"]),
    ("actions", "app", G.reboot, 1, ["system-reboot", "system-restart", "reboot"]),
    ("actions", "app", G.logout, 6, ["system-log-out", "system-logout", "logout", "gnome-logout"]),
    ("actions", "app", G.moon, 5, ["system-suspend", "system-sleep", "system-hibernate", "suspend"]),
    ("actions", "app", G.padlock, 2, ["system-lock-screen", "lock", "lock-screen", "xscreensaver"]),
    # ------------------------------------------------------------------ places
    ("places", "tron", "trash", "accent", ["user-trash", "trashcan_empty", "emptytrash"]),
    ("places", "tron", "trash-full", 0, ["user-trash-full", "trashcan_full"]),
    ("places", "folder", "node", "accent", ["folder", "inode-directory", "folder-blue", "gtk-directory",
                                              "folder-closed"]),
    ("places", "folder", "node", "accent", ["folder-open", "folder-drag-accept", "folder_open"]),
    ("places", "folder", "home", "accent2", ["user-home", "folder-home", "go-home"]),
    ("places", "folder", "desktop", 1, ["user-desktop", "folder-desktop", "desktop"]),
    ("places", "folder", "documents", 5, ["folder-documents", "folder-text", "folder_documents"]),
    ("places", "folder", "download", 4, ["folder-download", "folder-downloads", "folder_downloads"]),
    ("places", "folder", "music", 0, ["folder-music", "folder-sound", "folder_music"]),
    ("places", "folder", "pictures", 3, ["folder-pictures", "folder-images", "folder-image", "folder_images"]),
    ("places", "folder", "videos", 6, ["folder-videos", "folder-video", "folder_video"]),
    ("places", "folder", "templates", 2, ["folder-templates", "folder_templates"]),
    ("places", "folder", "share", 3, ["folder-publicshare", "folder-public", "folder_public"]),
    ("places", "folder", "remote", 5, ["folder-remote", "folder-network", "folder-cloud"]),
    ("places", "folder", "code", 6, ["folder-development", "folder-code", "folder-projects", "folder-git"]),
    ("places", "tron", "network", 4, ["network-workgroup", "network-server", "folder-remote-ftp"]),
    # ------------------------------------------------------------------ devices
    ("devices", "tron", "drive", "accent", ["drive-harddisk", "drive-harddisk-solidstate", "drive-harddisk-system",
                                              "drive-multidisk", "harddrive"]),
    ("devices", "tron", "usb", 3, ["drive-removable-media", "drive-removable-media-usb", "media-removable",
                                     "media-flash"]),
    ("devices", "tron", "disc", 6, ["media-optical", "media-optical-cd", "drive-optical", "media-optical-dvd"]),
    ("devices", "tron", "computer", 5, ["computer", "computer-laptop", "video-display", "preferences-desktop-display"]),
    # ------------------------------------------------------------------ mimetypes
    ("mimetypes", "mime", G.document, 5, ["text-x-generic", "text-plain", "text-x-readme", "application-rtf",
                                            "x-office-document", "application-vnd.oasis.opendocument.text",
                                            "application-msword",
                                            "application-vnd.openxmlformats-officedocument.wordprocessingml.document"]),
    ("mimetypes", "mime", G.code, 3, ["text-x-script", "application-x-shellscript", "text-x-python",
                                        "text-x-csrc", "text-x-chdr", "text-x-c++src", "text-x-java", "text-x-rust",
                                        "application-javascript", "text-javascript", "application-json",
                                        "application-x-yaml", "text-x-makefile", "text-markdown", "text-x-lua"]),
    ("mimetypes", "mime", G.globe, 4, ["text-html", "application-xhtml+xml", "text-css"]),
    ("mimetypes", "mime", G.play, 1, ["application-x-executable", "application-x-sharedlib",
                                        "application-x-pie-executable", "application-x-elf",
                                        "application-x-ms-dos-executable", "application-x-msdownload"]),
    ("mimetypes", "mime", G.picture, 4, ["image-x-generic", "image-png", "image-jpeg", "image-svg+xml",
                                           "image-webp", "image-gif"]),
    ("mimetypes", "mime", G.note, 0, ["audio-x-generic", "audio-mpeg", "audio-flac", "audio-x-wav", "audio-ogg"]),
    ("mimetypes", "mime", G.film, 6, ["video-x-generic", "video-mp4", "video-x-matroska", "video-webm"]),
    ("mimetypes", "mime", G.archive, 2, ["package-x-generic", "application-x-archive", "application-zip",
                                           "application-x-compressed-tar", "application-x-tar", "application-x-7z-compressed",
                                           "application-x-rar", "application-x-xz-compressed-tar",
                                           "application-x-zstd-compressed-tar", "application-gzip"]),
    ("mimetypes", "mime", lambda c: G.letters(c, "PDF", 54), 0, ["application-pdf", "x-office-document-pdf"]),
    ("mimetypes", "mime", G.chart_bars, 3, ["x-office-spreadsheet", "application-vnd.oasis.opendocument.spreadsheet",
                                              "text-csv", "application-vnd.ms-excel",
                                              "application-vnd.openxmlformats-officedocument.spreadsheetml.sheet"]),
    ("mimetypes", "mime", G.slides, 1, ["x-office-presentation", "application-vnd.oasis.opendocument.presentation",
                                          "application-vnd.ms-powerpoint",
                                          "application-vnd.openxmlformats-officedocument.presentationml.presentation"]),
    ("mimetypes", "mime", G.font_glyph, 6, ["font-x-generic", "font-ttf", "font-otf", "application-x-font-ttf"]),
    ("mimetypes", "mime", G.question, "muted", ["unknown", "application-octet-stream", "application-x-generic"]),
]


def color_of(look, key):
    if isinstance(key, int):
        return look.rb(key)
    if key == "accent":
        return look.accent
    if key == "accent2":
        return look.accent2
    if key == "muted":
        return fitdeck.mix(look.accent, (0.62, 0.66, 0.74), 0.78)
    return look.accent


def _hex(c):
    return fitdeck.to_hex(c)


def glyph_colors(look, tint):
    """Paint set for a glyph: white glass glyph with tint accents (glass) or deep accents (candy)."""
    t = look.norm_tint(tint, L=0.72, cmax=0.25)
    t2 = fitdeck.hue_rotate(t, 40)
    ink = fitdeck.mix(look.bg, tint, 0.18)
    if look.style == "candy":
        t = look.norm_tint(tint, L=0.48, cmax=0.24)
        t2 = fitdeck.hue_rotate(look.norm_tint(tint, L=0.58, cmax=0.24), 40)
    return {"g": "url(#gfill)", "a": _hex(t), "a2": _hex(t2), "ink": _hex(ink),
            "rb": [_hex(look.norm_tint(c, L=0.72, cmax=0.2)) for c in look.rainbow]}


GLYPH_DEFS = ('<linearGradient id="gfill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/>'
              '<stop offset="1" stop-color="#dfe5f0"/></linearGradient>'
              '<filter id="gsh" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur in="SourceAlpha" '
              'stdDeviation="4"/><feOffset dy="4"/><feComponentTransfer><feFuncA type="linear" slope="0.40"/>'
              '</feComponentTransfer><feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge></filter>')


def _glyph_group(markup, small, scale_small=1.2):
    t = ""
    if small:
        t = ' transform="translate(128 128) scale(%.2f) translate(-128 -128)"' % scale_small
    filt = "" if small else ' filter="url(#gsh)"'
    return f'<defs>{GLYPH_DEFS}</defs><g{t}{filt}>{markup}</g>'


def app_svg(look, glyph, tint, small=False):
    inner = _glyph_group(glyph(glyph_colors(look, tint)), small)
    return tiles.tile_svg(look, tint, inner, small=small)


def mime_svg(look, emblem, tint, small=False):
    """Glass page with folded corner and a tinted badge carrying the emblem."""
    t_hi = look.norm_tint(tint, L=0.68, cmax=0.26)     # round 2: vivid, no pastel
    t_lo = look.norm_tint(tint, L=0.48, cmax=0.22)
    t_edge = look.norm_tint(tint, L=0.86, cmax=0.16)
    if small:
        x0, x1, y0, y1, fold = 30, 226, 8, 248, 52
    else:
        x0, x1, y0, y1, fold = 46, 210, 18, 238, 50
    page = (f'M{x0 + 14},{y0} H{x1 - fold} L{x1},{y0 + fold} V{y1 - 14} a14,14 0 0 1 -14,14 H{x0 + 14} '
            f'a14,14 0 0 1 -14,-14 V{y0 + 14} a14,14 0 0 1 14,-14 Z')
    fold_p = f'M{x1 - fold},{y0} V{y0 + fold - 12} a12,12 0 0 0 12,12 H{x1} Z'
    half = _hex(fitdeck.mix((1, 1, 1), t_lo, 0.55))
    c = {"g": "#ffffff", "a": half, "a2": half, "ink": _hex(t_lo), "rb": ["#ffffff"] * len(look.rainbow)}
    if emblem is G.chart_bars or emblem is G.app_grid:
        c["rb"] = [_hex(fitdeck.mix((1, 1, 1), t_hi, 0.15))] * len(look.rainbow)
    bx0, by0, bw, bh = x0 + 16, (y0 + y1) / 2 - 6, x1 - x0 - 32, (y1 - y0) / 2 - 10
    k = 0.46 if not small else 0.62
    if small:
        bx0, by0, bw, bh = x0 + 12, y0 + 60, x1 - x0 - 24, y1 - y0 - 72
    cy = by0 + bh / 2
    sh = "" if small else ('<path d="%s" fill="#000" opacity="0.40" filter="url(#ms)" transform="translate(0,6)"/>'
                           % page)
    lines = "" if small else "".join(
        f'<rect x="{x0 + 22}" y="{y0 + 26 + i * 16}" width="{(x1 - x0 - fold - 30) - (i % 2) * 22}" height="7" '
        f'rx="3.5" fill="#000" opacity="0.10"/>' for i in range(3))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
<defs>
<linearGradient id="mp" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fbfcff"/><stop offset="1" stop-color="#dde3ee"/></linearGradient>
<linearGradient id="mb" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{_hex(t_hi)}"/><stop offset="1" stop-color="{_hex(t_lo)}"/></linearGradient>
<linearGradient id="mg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0.45"/><stop offset="1" stop-color="#fff" stop-opacity="0.0"/></linearGradient>
<filter id="ms" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="6"/></filter>
</defs>
{sh}
<path d="{page}" fill="url(#mp)" stroke="#000" stroke-opacity="0.30" stroke-width="{1.5 if not small else 4}"/>
{lines}
<path d="{fold_p}" fill="#c9d0dc"/>
<polygon points="{_chamfer_rect(bx0, by0, bw, bh, 16 if not small else 20)}" fill="url(#mb)"/>
<g transform="translate(128 {cy:.1f}) scale({k}) translate(-128 -128)">{emblem(c)}</g>
<polygon points="{_chamfer_rect(bx0, by0, bw, bh / 2, 16 if not small else 20, bottom=False)}" fill="url(#mg)" opacity="0.6"/>
<path d="M{bx0 + 16},{by0 + 1.5:.1f} H{bx0 + bw - 16}" stroke="{_hex(t_edge)}" stroke-width="{2.5 if not small else 6}"/>
</svg>'''


def _chamfer_rect(x, y, w, h, c, bottom=True):
    pts = [(x + c, y), (x + w - c, y), (x + w, y + c)]
    pts += [(x + w, y + h - c), (x + w - c, y + h), (x + c, y + h)] if bottom else [(x + w, y + h), (x, y + h)]
    pts += [(x, y + h - c)] if bottom else []
    pts += [(x, y + c)]
    return " ".join("%.1f,%.1f" % p for p in pts)


def render_entry(look, entry, small, size=None):
    """SVG for an entry. size = the pixel size it will be rendered at (folders adapt detail + scanlines);
    None = scalable (no scanlines)."""
    context, kind, glyph, color, names = entry
    tint = color_of(look, color)
    if kind == "app":
        return app_svg(look, glyph, tint, small)
    if kind == "folder":
        if small:
            return tron.folder_svg(look, glyph, tint, True, open_=names[0] == "folder-open")
        return tron.folder_v5_svg(look, glyph, tint, "full", size or 256, open_=names[0] == "folder-open",
                                  scan=None if size else False, glass=look.folder_glass)
    if kind == "tron":
        return tron.tile_svg(look, glyph, tint, small)
    return mime_svg(look, glyph, tint, small)


def all_names():
    out = {}
    for e in CATALOG:
        for n in e[4]:
            if isinstance(n, str):
                out.setdefault(n, e)
    return out
