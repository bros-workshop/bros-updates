#!/usr/bin/python
"""Video player for the search bar (SUPER + G, then "yt …", then Enter).

The video opens on top of the thumbnail you picked and grows into a big rounded window. Nothing sits on
the video while it plays except a thin red progress line along the bottom edge; point at the very
bottom to see the time and SponsorBlock's segments and to click or drag to a spot. SponsorBlock is
built in: sponsor reads, self-promotion and "like and subscribe" bits are skipped automatically
(U puts you back), and intros, outros, recaps and tangents are marked (S skips one).

Keys: Space/K play·pause   ← → 5 s   J/L 10 s   ↑↓ volume   M mute   F fullscreen   0-9 jump
      < > speed   Shift+N / Shift+P next / previous result   Enter open on YouTube   ? keys   Esc close

Needs mpv's library (the mpv package), python-mpv and yt-dlp, plus deno or node, which yt-dlp
uses for YouTube's checks. Run by hand with a link:  player.py https://www.youtube.com/watch?v=…
(the search bar hands over a JSON file instead, so the video it already prepared starts at once).
"""
import time as _time

T0 = _time.time()  # for the debug log's timings
import ctypes  # noqa: E402
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import warnings
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gsk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402

warnings.filterwarnings("ignore", category=DeprecationWarning)

APP_CLASS = "hypr-player"
DEBUG = bool(os.environ.get("HYPR_PLAYER_DEBUG"))
CONFIG_PATH = Path(os.getenv("BROS_HOUSE") or Path.home()) / ".config/hypr/search.toml"
STATE_PATH = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "hypr-player.json"
UA_API = "hypr-search/1.0 (personal desktop search bar; Hyprland)"
UA_BROWSER = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"

# H.264 first: every GPU decodes it in hardware. Up to 1080p, which is plenty for a window.
FORMAT = ("bv*[height<=1080][vcodec^=avc1]+ba[acodec^=mp4a]/bv*[height<=1080][vcodec!^=av01]+ba/"
          "b[height<=1080]/b")
STREAM_GRACE = 3.6  # YouTube refuses a freshly issued stream address for its first few seconds

# SponsorBlock's own colors, so the seek bar reads like the browser extension.
SB_COLORS = {"sponsor": "#00d400", "selfpromo": "#ffff00", "interaction": "#cc00ff", "intro": "#00ffff",
             "outro": "#0202ed", "preview": "#008fd6", "music_offtopic": "#ff9900", "filler": "#7300ff",
             "poi_highlight": "#ff1684", "exclusive_access": "#008a5c"}
SB_NAMES = {"sponsor": "sponsor", "selfpromo": "self-promotion", "interaction": "subscribe reminder",
            "intro": "intro", "outro": "outro", "preview": "recap", "music_offtopic": "non-music part",
            "filler": "tangent", "poi_highlight": "highlight", "exclusive_access": "exclusive access"}
SB_SKIP = ["sponsor", "selfpromo", "interaction"]
SB_SHOW = ["intro", "outro", "preview", "filler", "music_offtopic"]


# --------------------------------------------------------------------------
# Getting the video (also used by the search bar, which prepares a video while you look at it)
# --------------------------------------------------------------------------

def ytdlp_cmd():
    cmd = ["yt-dlp", "--no-config", "--no-playlist", "--no-warnings"]
    if not shutil.which("deno"):  # yt-dlp looks for deno by default; node and bun work too
        for runtime in ("node", "bun"):
            if shutil.which(runtime):
                cmd += ["--js-runtimes", runtime]
                break
    return cmd


def resolve(url, timeout=45, procs=None):
    """The stream addresses for one video: {"id", "title", "duration", "live", "streams": [{url, headers}], "t"}.
    `procs` (a set) gets the running yt-dlp so a caller can stop it."""
    if not shutil.which("yt-dlp"):
        raise RuntimeError("yt-dlp isn't installed")
    proc = subprocess.Popen(ytdlp_cmd() + ["-j", "-f", FORMAT, url], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)
    if procs is not None:
        procs.add(proc)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise RuntimeError("YouTube took too long to answer")
    finally:
        if procs is not None:
            procs.discard(proc)
    if proc.returncode != 0 or not out.strip():
        msg = (err.strip().splitlines() or ["yt-dlp failed"])[-1]
        raise RuntimeError(re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?(\S+:\s*)?", "", msg)[:160])
    info = json.loads(out.splitlines()[-1])
    fmts = info.get("requested_formats") or [info]
    return {"id": info.get("id"), "title": info.get("title"), "duration": info.get("duration"),
            "live": bool(info.get("is_live")), "t": time.time(),
            "streams": [{"url": f["url"], "headers": f.get("http_headers") or {}} for f in fmts if f.get("url")]}


def http_get(url, ua=UA_API, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def sponsor_segments(video_id, categories):
    """SponsorBlock segments for a video. Only the first 4 characters of a hash of the video's id are sent,
    so the service doesn't learn which video you're watching."""
    prefix = hashlib.sha256(video_id.encode()).hexdigest()[:4]
    url = (f"https://sponsor.ajay.app/api/skipSegments/{prefix}?"
           + urllib.parse.urlencode({"categories": json.dumps(categories + ["poi_highlight", "exclusive_access"]),
                                     "actionTypes": json.dumps(["skip", "poi", "full"])}))
    try:
        data = json.loads(http_get(url))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # nobody has marked anything in this video
            return []
        raise
    for v in data:
        if v.get("videoID") == video_id:
            return sorted(({"cat": s["category"], "action": s.get("actionType", "skip"),
                            "start": float(s["segment"][0]), "end": float(s["segment"][1])}
                           for s in v.get("segments") or []), key=lambda s: s["start"])
    return []


def load_settings():
    sb = {"enabled": True, "skip": SB_SKIP, "show": SB_SHOW}
    try:
        cfg = tomllib.loads(CONFIG_PATH.read_text()).get("sponsorblock") or {}
        sb["enabled"] = bool(cfg.get("enabled", True))
        sb["skip"] = [str(c) for c in cfg.get("skip", SB_SKIP)]
        sb["show"] = [str(c) for c in cfg.get("show", SB_SHOW)]
    except (OSError, tomllib.TOMLDecodeError):
        pass
    return sb


def load_state():
    try:
        return json.loads(STATE_PATH.read_text())
    except (OSError, ValueError):
        return {}


def save_state(state):
    try:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps(state))
    except OSError:
        pass


def fmt_time(t):
    t = int(max(0, t or 0))
    h, m, s = t // 3600, t // 60 % 60, t % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def hypr(lua):
    try:
        return subprocess.run(["hyprctl", "repl", lua], capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def hypr_json(what):
    try:
        return json.loads(subprocess.run(["hyprctl", what, "-j"], capture_output=True, text=True, timeout=2).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


# --------------------------------------------------------------------------
# Drawing mpv's picture inside GTK
# --------------------------------------------------------------------------

_egl = ctypes.CDLL("libEGL.so.1")
_egl.eglGetProcAddress.restype = ctypes.c_void_p
_egl.eglGetProcAddress.argtypes = [ctypes.c_char_p]
_gl = ctypes.CDLL("libOpenGL.so.0")
_gl.glGetIntegerv.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_int)]
GL_DRAW_FRAMEBUFFER_BINDING, GL_VIEWPORT = 0x8CA6, 0x0BA2


def rgba(spec, alpha=None):
    c = Gdk.RGBA()
    c.parse(spec)
    if alpha is not None:
        c.alpha = alpha
    return c


def fill(snap, x, y, w, h, r, color):
    rr = Gsk.RoundedRect()
    rr.init_from_rect(Graphene.Rect().init(x, y, w, h), r)
    snap.push_rounded_clip(rr)
    snap.append_color(color, Graphene.Rect().init(x, y, w, h))
    snap.pop()


class EdgeLine(Gtk.Widget):
    """A thin red line along the bottom edge showing how far along you are. Nothing else while you
    watch; point at the very bottom to see the whole track, the time and SponsorBlock's segments,
    then click or drag to jump."""

    H = 18          # the invisible strip that reacts to the pointer
    THIN, THICK = 3, 6

    def __init__(self, on_seek):
        super().__init__(hexpand=True, valign=Gtk.Align.END)
        self.on_seek = on_seek
        self.duration, self.pos, self.cached = 0.0, 0.0, 0.0
        self.segments, self.hover, self.drag = [], None, None
        self.set_cursor_from_name("pointer")
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, _y: self._set_hover(x))
        motion.connect("leave", lambda _c: self._set_hover(None))
        self.add_controller(motion)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", self._drag_end)
        self.add_controller(drag)

    def do_measure(self, orientation, _for_size):
        return (60, 400, -1, -1) if orientation == Gtk.Orientation.HORIZONTAL else (self.H, self.H, -1, -1)

    def _frac(self, x):
        return max(0.0, min(1.0, x / max(1, self.get_width())))

    def _set_hover(self, x):
        self.hover = x
        self.queue_draw()

    def _drag_begin(self, _g, x, _y):
        self.drag = self._frac(x)
        self.queue_draw()

    def _drag_update(self, g, dx, _dy):
        _ok, sx, _sy = g.get_start_point()
        self.drag, self.hover = self._frac(sx + dx), sx + dx
        self.queue_draw()

    def _drag_end(self, g, dx, _dy):
        _ok, sx, _sy = g.get_start_point()
        f, self.drag = self._frac(sx + dx), None
        if self.duration:
            self.on_seek(f * self.duration)
        self.queue_draw()

    def segment_at(self, t):
        return next((s for s in self.segments if s["start"] <= t < s["end"] and s["action"] != "poi"), None)

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        d = self.duration or 0
        if not d:
            return
        active = self.hover is not None or self.drag is not None
        th = self.THICK if active else self.THIN
        y = h - th
        p = self.drag if self.drag is not None else self.pos / d
        if active:  # the full track, what's loaded, and the marked segments
            fill(snap, 0, y, w, th, 0, rgba("white", 0.25))
            fill(snap, 0, y, w * min(1, self.cached / d), th, 0, rgba("white", 0.25))
            for s in self.segments:
                x0 = w * s["start"] / d
                if s["action"] == "poi":
                    fill(snap, x0 - 2, y - 3, 4, th + 3, 1, rgba(SB_COLORS.get(s["cat"], "#ff1684")))
                elif s["action"] == "skip":
                    fill(snap, x0, y, max(2, w * (s["end"] - s["start"]) / d), th, 0,
                         rgba(SB_COLORS.get(s["cat"], "#888888"), 0.95))
        fill(snap, 0, y, w * p, th, 0, rgba("#ff0033"))
        if active:
            hx = self.hover if self.hover is not None else w * p
            t = self._frac(hx) * d
            seg = self.segment_at(t)
            text = f"{fmt_time(t)} / {fmt_time(d)}" + (f"  ·  {SB_NAMES.get(seg['cat'], seg['cat'])}" if seg else "")
            layout = self.create_pango_layout(text)
            layout.set_font_description(Pango.FontDescription.from_string("Sans Bold 9.5"))
            _ink, lg = layout.get_pixel_extents()
            bw, bh = lg.width + 16, lg.height + 8
            bx = max(6, min(w - bw - 6, hx - bw / 2))
            by = y - bh - 10
            fill(snap, bx, by, bw, bh, bh / 2, rgba("black", 0.72))
            snap.save()
            snap.translate(Graphene.Point().init(bx + 8, by + 4))
            snap.append_layout(layout, rgba("white"))
            snap.restore()


# HyprBro's boot-chain colors (the login screen's "resolved ring": a thin conic-rainbow ring with bloom).
RAINBOW = ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]


def _rainbow_at(f):
    """The ring's color a fraction f of the way round."""
    f = f % 1.0
    n = len(RAINBOW)
    x = f * n
    i = int(x) % n
    a, b, t = rgba(RAINBOW[i]), rgba(RAINBOW[(i + 1) % n]), x - int(x)
    return Gdk.RGBA(red=a.red + (b.red - a.red) * t, green=a.green + (b.green - a.green) * t,
                    blue=a.blue + (b.blue - a.blue) * t, alpha=1.0)


class RainbowRing(Gtk.Widget):
    """The login screen's ring, lit, with a comet of glowing dots running round it while a video gets ready.
    Unlit (dim, still) when something went wrong."""

    SIZE = 96

    def __init__(self):
        super().__init__(halign=Gtk.Align.CENTER, can_target=False)
        self.lit = True
        self._tick = 0
        self.connect("map", lambda *_: self._start())
        self.connect("unmap", lambda *_: self._stop())

    def _start(self):
        if not self._tick:
            self._tick = self.add_tick_callback(lambda *_: (self.queue_draw(), True)[1])

    def _stop(self):
        if self._tick:
            self.remove_tick_callback(self._tick)
            self._tick = 0

    def set_lit(self, lit):
        self.lit = lit
        self.queue_draw()

    def do_measure(self, _orientation, _for_size):
        return self.SIZE, self.SIZE, -1, -1

    @staticmethod
    def _circle(cx, cy, r):
        b = Gsk.PathBuilder.new()
        b.add_circle(Graphene.Point().init(cx, cy), r)
        return b.to_path()

    def _conic_stroke(self, snap, path, width, bounds, center, rot):
        stops = []
        for k, c in enumerate(RAINBOW + RAINBOW[:1]):
            st = Gsk.ColorStop()
            st.offset, st.color = k / len(RAINBOW), rgba(c)
            stops.append(st)
        snap.push_stroke(path, Gsk.Stroke.new(width))
        snap.append_conic_gradient(bounds, center, rot, stops)
        snap.pop()

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        cx, cy, R = w / 2, h / 2, self.SIZE * 0.30
        ring = self._circle(cx, cy, R)
        bounds, center = Graphene.Rect().init(0, 0, w, h), Graphene.Point().init(cx, cy)
        if not self.lit:
            snap.append_stroke(ring, Gsk.Stroke.new(2.0), rgba("white", 0.22))
            return
        clock = self.get_frame_clock()
        t = clock.get_frame_time() / 1e6 if clock else 0.0
        rot = (t * 24) % 360  # the colors drift slowly round
        snap.push_opacity(0.35)                        # wide bloom
        snap.push_blur(9)
        self._conic_stroke(snap, ring, 9, bounds, center, rot)
        snap.pop()
        snap.pop()
        snap.push_opacity(0.85)                        # glow
        snap.push_blur(3)
        self._conic_stroke(snap, ring, 4, bounds, center, rot)
        snap.pop()
        snap.pop()
        self._conic_stroke(snap, ring, 2.2, bounds, center, rot)   # the core
        snap.append_stroke(ring, Gsk.Stroke.new(0.8), rgba("white", 0.5))
        # the comet: 14 dots, brightest first, each the color of the ring where it is
        import math  # noqa: PLC0415
        head = (t / 1.4) % 1.0 * 2 * math.pi
        for k in range(14):
            th = head - k * 0.11
            rr = R + 8
            x, y = cx + rr * math.sin(th), cy - rr * math.cos(th)
            fade = (1 - k / 14) ** 2
            col = _rainbow_at((math.degrees(th) - rot) / 360)
            size = 2.6 - k * 0.1
            dot = self._circle(x, y, size)
            snap.push_opacity(0.7 * fade)
            snap.push_blur(3)
            snap.append_fill(self._circle(x, y, size * 1.9), Gsk.FillRule.WINDING, col)
            snap.pop()
            snap.pop()
            core = Gdk.RGBA(red=col.red + (1 - col.red) * 0.45, green=col.green + (1 - col.green) * 0.45,
                            blue=col.blue + (1 - col.blue) * 0.45, alpha=fade)
            snap.append_fill(dot, Gsk.FillRule.WINDING, core)


class GlassPane(Gtk.Box):
    """A small pane of frosted glass: the picture behind it, blurred and tinted, with a light edge."""

    RADIUS = 26

    def __init__(self, backdrop):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER,
                         valign=Gtk.Align.CENTER)
        self.backdrop = backdrop  # the Gtk.Picture underneath (the video's thumbnail)
        self.add_css_class("glass")

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        rect = Graphene.Rect().init(0, 0, w, h)
        rr = Gsk.RoundedRect()
        rr.init_from_rect(rect, self.RADIUS)
        snap.append_outset_shadow(rr, rgba("black", 0.45), 0, 10, 0, 30)
        snap.push_rounded_clip(rr)
        tex = self.backdrop.get_paintable() if self.backdrop.get_visible() else None
        ok, b = self.backdrop.compute_bounds(self) if tex else (False, None)
        if tex and ok and isinstance(tex, Gdk.Texture):
            tw, th = tex.get_width(), tex.get_height()
            k = max(b.get_width() / tw, b.get_height() / th)
            dw, dh = tw * k, th * k
            snap.push_blur(22)
            snap.append_scaled_texture(tex, Gsk.ScalingFilter.LINEAR, Graphene.Rect().init(
                b.get_x() + (b.get_width() - dw) / 2, b.get_y() + (b.get_height() - dh) / 2, dw, dh))
            snap.pop()
            snap.append_color(rgba("black", 0.34), rect)
        else:
            snap.append_color(rgba("black", 0.55), rect)
        snap.append_color(rgba("white", 0.06), rect)
        snap.pop()
        snap.append_border(rr, [1, 1, 1, 1], [rgba("white", 0.24)] * 4)
        child = self.get_first_child()
        while child:
            self.snapshot_child(child, snap)
            child = child.get_next_sibling()


CSS = """
window.hypr-player { background: black; }
.toast { background: alpha(black, 0.6); color: white; border-radius: 999px; padding: 8px 16px; font-weight: 650;
         transition: opacity 260ms ease; }
.toast.gone { opacity: 0; }
.skip-btn { background: alpha(black, 0.6); color: white; border-radius: 999px; padding: 7px 15px; font-weight: 700;
            border: 1px solid alpha(white, 0.22); }
.skip-btn:hover { background: alpha(black, 0.8); }
.flash { background: alpha(black, 0.5); color: white; border-radius: 999px; min-width: 84px; min-height: 84px; opacity: 0; }
.flash image { -gtk-icon-size: 38px; }
.flash.go { animation: flash 650ms ease-out; }
@keyframes flash { from { opacity: 0.95; transform: scale(0.82); } to { opacity: 0; transform: scale(1.3); } }
.muted { background: alpha(black, 0.6); color: white; border-radius: 999px; padding: 6px 12px; font-weight: 700; }
.corner-x { background: alpha(black, 0.6); color: white; border-radius: 999px; min-width: 34px; min-height: 34px;
            padding: 0; opacity: 0; transition: opacity 180ms ease; }
.corner-x.show { opacity: 1; }
.corner-x:hover { background: alpha(#ff3b30, 0.88); }
.poster { transition: opacity 320ms ease; }
.poster.gone { opacity: 0; }
.dim { background: alpha(black, 0.45); transition: opacity 320ms ease; }
.dim.gone { opacity: 0; }
.glass { padding: 22px 48px 22px 48px; min-width: 420px; }
.status { color: white; font-weight: 700; font-size: 1.1em; }
.status-sub { color: white; opacity: 0.72; font-size: 0.92em; }
.keys { background: alpha(black, 0.78); color: white; border-radius: 22px; padding: 20px 26px; }
.keys .k { font-weight: 800; color: #ff5c7a; }
.v-title { font-weight: 750; font-size: 1.3em; }
"""


class Player(Adw.ApplicationWindow):
    def __init__(self, app, videos, index, prepared, thumb_path):
        super().__init__(application=app, title="Video")
        self.add_css_class(APP_CLASS)
        self.set_default_size(464, 261)
        self.set_size_request(320, 180)
        self.videos, self.index, self.prepared = videos, index, dict(prepared or {})
        self.settings, self.state = load_settings(), load_state()
        self.gen = 0                      # bumps when a different video starts, so late answers are ignored
        self.started = False              # first frame of the current video is on screen
        self.tries, self.info = 0, None
        self.segments, self.skipped_undo, self.allowed = [], None, set()
        self.manual_seg = None
        self.procs = set()                # yt-dlp runs to stop when closing
        self.address = None
        self._pending = {}
        self._hide_id = self._toast_id = self._click_id = 0
        self._prev_focus = (hypr_json("activewindow") or {}).get("address") if os.environ.get("HYPR_PLAYER_TEST_CTL") else None
        self.t_open = time.time()

        import mpv  # noqa: PLC0415 (only the player needs it)
        self.mpv_mod = mpv
        self.mpv = mpv.MPV(vo="libmpv", hwdec="auto-safe", keep_open="yes", idle="yes", ytdl=False,
                           cache="yes", demuxer_max_bytes="200MiB", network_timeout=20,
                           # The volume is remembered, but a video never starts muted or nearly silent.
                           volume=max(20.0, float(self.state.get("volume", 100))), volume_max=130,
                           mute=False, audio_client_name="hypr-player")
        if os.environ.get("HYPR_PLAYER_TEST_AUDIO_DEVICE"):  # test hook: play into a silent test output
            self.mpv.audio_device = os.environ["HYPR_PLAYER_TEST_AUDIO_DEVICE"]
        self.ctx = None
        for prop in ("time-pos", "duration", "pause", "demuxer-cache-time", "volume", "mute", "speed",
                     "eof-reached", "paused-for-cache"):
            self.mpv.observe_property(prop, self._prop)
        self.mpv.register_event_callback(self._event)

        # --- layers: video, poster (the thumbnail until the first frame), controls on top --------
        overlay = Gtk.Overlay()
        self.set_content(overlay)
        self.area = Gtk.GLArea(hexpand=True, vexpand=True, auto_render=False)
        self.area.connect("realize", self._realize)
        self.area.connect("unrealize", self._unrealize)
        self.area.connect("render", self._render)
        overlay.set_child(self.area)

        self.poster = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True)
        self.poster.add_css_class("poster")
        self.has_poster = bool(thumb_path and os.path.exists(thumb_path))
        if self.has_poster:
            self.poster.set_filename(thumb_path)
        overlay.add_overlay(self.poster)
        self.dim = Gtk.Box()
        self.dim.add_css_class("dim")
        overlay.add_overlay(self.dim)
        # While a video gets ready: the login screen's rainbow ring, and what's happening, on a pane of glass.
        self.status = GlassPane(self.poster)
        self.spinner = RainbowRing()
        self.status.append(self.spinner)
        self.status_label = Gtk.Label(label="Getting the video ready…", wrap=True, justify=Gtk.Justification.CENTER)
        self.status_label.add_css_class("status")
        self.status.append(self.status_label)
        self.status_sub = Gtk.Label(label="", wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=64)
        self.status_sub.add_css_class("status-sub")
        self.status.append(self.status_sub)
        overlay.add_overlay(self.status)

        # The only thing on the video while it plays: a thin red line along the bottom edge.
        self.seekbar = EdgeLine(self.seek_to)
        overlay.add_overlay(self.seekbar)
        self.muted = Gtk.Box(spacing=6, halign=Gtk.Align.START, valign=Gtk.Align.START, margin_top=16, margin_start=16,
                             visible=False, can_target=False)
        self.muted.add_css_class("muted")
        self.muted.append(Gtk.Image(icon_name="audio-volume-muted-symbolic"))
        self.muted_label = Gtk.Label(label="Muted · M")
        self.muted.append(self.muted_label)
        overlay.add_overlay(self.muted)
        # A way out with the mouse that stays out of sight: point at the top-right corner and a × fades in.
        self.corner = Gtk.Box(halign=Gtk.Align.END, valign=Gtk.Align.START, width_request=110, height_request=90)
        self.close_btn = Gtk.Button(icon_name="window-close-symbolic", tooltip_text="Close (Esc)", focusable=False,
                                    halign=Gtk.Align.END, valign=Gtk.Align.START, margin_top=14, margin_end=14,
                                    hexpand=True)
        self.close_btn.add_css_class("corner-x")
        self.close_btn.connect("clicked", lambda *_: self.close())
        self.corner.append(self.close_btn)
        near = Gtk.EventControllerMotion()
        near.connect("enter", lambda *_: (self.close_btn.add_css_class("show"), setattr(self, "in_corner", True)))
        near.connect("leave", lambda *_: (self.close_btn.remove_css_class("show"), setattr(self, "in_corner", False)))
        self.corner.add_controller(near)
        overlay.add_overlay(self.corner)
        self.in_corner = False

        # "Skip intro  S" (for segments you skip by hand), toasts, the play/pause flash, the keys card
        self.skip_btn = Gtk.Button(halign=Gtk.Align.END, valign=Gtk.Align.END, margin_end=22, margin_bottom=30,
                                   visible=False, focusable=False)
        self.skip_btn.add_css_class("skip-btn")
        self.skip_btn.connect("clicked", lambda *_: self.skip_manual())
        overlay.add_overlay(self.skip_btn)
        self.toast_label = Gtk.Label(halign=Gtk.Align.CENTER, valign=Gtk.Align.START, margin_top=22)
        self.toast_label.add_css_class("toast")
        self.toast_label.add_css_class("gone")
        self.toast_label.set_can_target(False)
        overlay.add_overlay(self.toast_label)
        self.flash = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, can_target=False)
        self.flash.add_css_class("flash")
        self.flash_icon = Gtk.Image(icon_name="media-playback-start-symbolic", hexpand=True, halign=Gtk.Align.CENTER)
        self.flash.append(self.flash_icon)
        overlay.add_overlay(self.flash)
        self.keys = self._keys_card()
        overlay.add_overlay(self.keys)

        clicks = Gtk.GestureClick()
        clicks.connect("pressed", self._clicked)
        self.area.add_controller(clicks)
        moves = Gtk.EventControllerMotion()
        moves.connect("motion", lambda *_: self.poke())
        self.add_controller(moves)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self.connect("close-request", self._close)
        self.connect("map", lambda *_: GLib.timeout_add(80, self._grow))
        if DEBUG:
            self.connect("map", lambda *_: print(f"[player] window on screen {time.time() - T0:.2f}s after start",
                                                 file=sys.stderr, flush=True))

        self._update_volume()
        self.play_index(index, first=True)
        self._ctl = os.environ.get("HYPR_PLAYER_TEST_CTL")  # test hook: lines like "key shift+N" appended to a file
        if self._ctl:
            self._ctl_pos = 0
            GLib.timeout_add(150, self._test_poll)

    def _test_poll(self):
        try:
            with open(self._ctl) as f:
                f.seek(self._ctl_pos)
                lines = f.readlines()
                self._ctl_pos = f.tell()
        except OSError:
            return True
        for line in lines:
            parts = line.split()
            if len(parts) == 2 and parts[0] == "corner":  # "corner on/off": as if pointing at the top-right
                (self.close_btn.add_css_class if parts[1] == "on" else self.close_btn.remove_css_class)("show")
            if len(parts) == 2 and parts[0] == "hover":  # "hover 0.4" / "hover off": as if pointing at the edge
                self.seekbar.hover = None if parts[1] == "off" else float(parts[1]) * self.seekbar.get_width()
                self.seekbar.queue_draw()
            if len(parts) == 2 and parts[0] == "key":
                mods, _, name = parts[1].rpartition("+")
                state = Gdk.ModifierType.SHIFT_MASK if "shift" in mods else 0
                self._key(None, Gdk.keyval_from_name(name), 0, state)
        return True

    # ---- the window: opens over the thumbnail, then grows ----------------------------------
    def _grow(self, tries=[0]):
        tries[0] += 1
        me = next((c for c in hypr_json("clients") or [] if c.get("pid") == os.getpid() and c.get("class") == APP_CLASS), None)
        if not me:
            return tries[0] < 40
        self.address = me["address"]
        mons = hypr_json("monitors") or []
        x, y = me["at"]
        mon = next((m for m in mons if m["x"] <= x < m["x"] + m["width"] / m["scale"]
                    and m["y"] <= y < m["y"] + m["height"] / m["scale"]), None) or next(
            (m for m in mons if m.get("focused")), None)
        if not mon:
            return False
        mw, mh = mon["width"] / mon["scale"], mon["height"] / mon["scale"]
        if mon.get("transform", 0) % 2:
            mw, mh = mh, mw
        left, top, right, bottom = (list(mon.get("reserved") or []) + [0, 0, 0, 0])[:4]
        aw, ah = mw - left - right, mh - top - bottom
        w = int(min(aw * 0.88, ah * 0.9 * 16 / 9))
        h = int(w * 9 / 16)
        tx, ty = int(mon["x"] + left + (aw - w) / 2), int(mon["y"] + top + (ah - h) / 2)
        a = f'window = "address:{self.address}"'
        hypr(f'hl.dispatch(hl.dsp.window.resize({{ x = {w}, y = {h}, {a} }})) '
             f'hl.dispatch(hl.dsp.window.move({{ x = {tx}, y = {ty}, {a} }}))')
        if os.environ.get("HYPR_PLAYER_TEST_CTL") and self._prev_focus:
            # Test runs hand the keyboard back once. The window itself stays an ordinary window:
            # clickable, focusable, and closable with Esc, SUPER+Q or the corner ×.
            hypr(f'hl.dispatch(hl.dsp.focus({{ window = "address:{self._prev_focus}" }}))')
        else:
            hypr(f'hl.dispatch(hl.dsp.focus({{ {a} }}))')
        return False

    # ---- mpv drawing ----------------------------------------------------------------------
    def _realize(self, area):
        area.make_current()
        if area.get_error():
            self.fail("Your graphics driver refused to show video here.", str(area.get_error()))
            return

        @self.mpv_mod.MpvGlGetProcAddressFn
        def get_proc_address(_ctx, name):
            return _egl.eglGetProcAddress(name)
        self._gpa = get_proc_address  # keep it alive while mpv holds it
        self.ctx = self.mpv_mod.MpvRenderContext(self.mpv, "opengl", opengl_init_params={"get_proc_address": get_proc_address})
        self.ctx.update_cb = lambda: GLib.idle_add(self.area.queue_render)

    def _unrealize(self, area):
        if self.ctx:
            area.make_current()
            self.ctx.free()
            self.ctx = None

    def _render(self, _area, _glctx):
        if not self.ctx:
            return True
        fbo, vp = ctypes.c_int(), (ctypes.c_int * 4)()
        _gl.glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, ctypes.byref(fbo))
        _gl.glGetIntegerv(GL_VIEWPORT, vp)
        self.ctx.render(flip_y=True, opengl_fbo={"w": vp[2], "h": vp[3], "fbo": fbo.value})
        return True

    # ---- mpv's news arrives on its own thread; hand it to the GTK thread ------------------
    def _prop(self, name, value):
        first = name not in self._pending
        self._pending[name] = value
        if first:
            GLib.idle_add(self._apply_props)

    def _apply_props(self):
        pending, self._pending = self._pending, {}
        for name, value in pending.items():
            if name == "time-pos" and value is not None:
                self.seekbar.pos = value
                self._sponsorblock(value)
            elif name == "duration" and value:
                self.seekbar.duration = value
            elif name == "demuxer-cache-time" and value is not None:
                self.seekbar.cached = value
            elif name == "pause":
                self.poke()
            elif name in ("volume", "mute"):
                if DEBUG:
                    print(f"[player] {name} -> {value}", file=sys.stderr, flush=True)
                self._update_volume()
            elif name == "eof-reached" and value:
                self.toast("That's the end  ·  Space plays it again  ·  Shift+N next result", 6)
                self.poke()
            elif name == "paused-for-cache" and self.started:
                if value:
                    self.show_status("", "")  # just the ring, while it catches up
                else:
                    self.status.set_visible(False)
        self.seekbar.queue_draw()
        return False

    def _event(self, event):
        eid = event.event_id.value
        if eid == self.mpv_mod.MpvEventID.PLAYBACK_RESTART:
            GLib.idle_add(self._first_frame)
        elif eid == self.mpv_mod.MpvEventID.END_FILE:
            d = event.data
            if d.reason == d.ERROR:
                GLib.idle_add(self._load_failed, d.error)

    def _first_frame(self):
        if self.started:
            return False
        self.started = True
        if DEBUG:
            print(f"[player] first frame {time.time() - self.t_open:.2f}s after opening", file=sys.stderr, flush=True)
            GLib.timeout_add(1500, lambda: print(
                f"[player] audio: ao={self.mpv.current_ao} device={self.mpv.audio_device} aid={self.mpv.aid} "
                f"codec={self.mpv.audio_codec_name} volume={self.mpv.volume} mute={self.mpv.mute}",
                file=sys.stderr, flush=True) and False)
        self.poster.add_css_class("gone")
        self.dim.add_css_class("gone")
        self.status.set_visible(False)
        GLib.timeout_add(400, lambda: (self.poster.set_visible(False), self.dim.set_visible(False)) and False)
        self.poke()
        if self.index + 1 < len(self.videos):  # get the next one ready too, so Shift+N is quick
            GLib.timeout_add_seconds(8, self._prepare, self.index + 1, self.gen)
        return False

    # ---- choosing and starting a video ---------------------------------------------------
    def play_index(self, i, first=False):
        if not 0 <= i < len(self.videos):
            return
        self.gen += 1
        gen = self.gen
        self.index, self.started, self.tries, self.info = i, False, 0, None
        self.t_open = time.time()
        self.segments, self.skipped_undo, self.allowed, self.manual_seg = [], None, set(), None
        v = self.videos[i]
        self.set_title(v.get("title") or "Video")
        self.seekbar.segments, self.seekbar.pos, self.seekbar.cached = [], 0, 0
        self.seekbar.duration = 0
        self.skip_btn.set_visible(False)
        for w in (self.poster, self.dim):
            w.set_visible(True)
            w.remove_css_class("gone")
        self.show_status("Getting the video ready…", "Space pause  ·  ← → seek  ·  ? keys")
        if not first:
            self.mpv.command("stop")
            self.poster.set_paintable(None)
        self.poke()
        threading.Thread(target=self._get_ready, args=(gen, v, first), daemon=True).start()
        if self.settings["enabled"] and v.get("id"):
            threading.Thread(target=self._get_segments, args=(gen, v["id"]), daemon=True).start()

    def _get_ready(self, gen, v, first):
        if not (first and self.has_poster):  # the thumbnail, while the video gets ready
            try:
                tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(http_get(v["thumb"], ua=UA_BROWSER)))
                GLib.idle_add(lambda: gen == self.gen and not self.started and self.poster.set_paintable(tex) and False)
            except Exception:  # noqa: BLE001
                pass
        info = self.prepared.get(v["id"])
        if not info or time.time() - info["t"] > 4 * 3600:  # stream addresses expire after ~6 hours
            try:
                info = resolve(v["url"], procs=self.procs)
            except Exception as exc:  # noqa: BLE001
                GLib.idle_add(self._resolve_failed, gen, str(exc))
                return
            self.prepared[v["id"]] = info
        wait = max(0.0, info["t"] + STREAM_GRACE - time.time())
        GLib.timeout_add(int(wait * 1000), self._start_stream, gen, info)

    def _resolve_failed(self, gen, msg):
        if gen == self.gen:
            self.fail("Couldn't get this video.", f"{msg}\nEnter opens it on YouTube instead.")
        return False

    def _start_stream(self, gen, info):
        if gen != self.gen:
            return False
        self.info = info
        s = info["streams"]
        headers = s[0]["headers"]
        self.mpv.user_agent = headers.get("User-Agent", UA_BROWSER)
        self.mpv.http_header_fields = [f"{k}: {x}" for k, x in headers.items() if k.lower() != "user-agent"]
        self.mpv.audio_files = [x["url"] for x in s[1:]]
        v = self.videos[self.index]
        if not v.get("title") and info.get("title"):  # opened from a bare link
            v["title"] = info["title"]
            self.set_title(v["title"])
        self.mpv.force_media_title = v.get("title") or ""
        self.mpv.loadfile(s[0]["url"])
        self.mpv.pause = False
        return False

    def _load_failed(self, err):
        if self.started or not self.info:
            if self.started:
                self.toast("The connection dropped. Press Space to try again.", 5)
            return False
        self.tries += 1
        if self.tries <= 8:  # most often YouTube's few-second wait on new stream addresses
            GLib.timeout_add(1000, self._start_stream, self.gen, self.info)
        else:
            self.fail("YouTube wouldn't send this video.", "Enter opens it on YouTube instead.")
        return False

    def show_status(self, text, sub, busy=True):
        self.status.set_visible(True)
        self.spinner.set_lit(busy)
        self.status_label.set_label(text)
        self.status_label.set_visible(bool(text))
        self.status_sub.set_label(sub)
        self.status_sub.set_visible(bool(sub))

    def fail(self, text, sub=""):
        self.show_status(text, sub, busy=False)

    def _prepare(self, i, gen):
        if gen != self.gen or not 0 <= i < len(self.videos):
            return False
        v = self.videos[i]
        if v["id"] in self.prepared or v.get("live"):
            return False

        def work():
            try:
                self.prepared[v["id"]] = resolve(v["url"], procs=self.procs)
            except Exception:  # noqa: BLE001 (it'll be tried again if you actually go there)
                pass
        threading.Thread(target=work, daemon=True).start()
        return False

    def step_video(self, delta):
        j = self.index + delta
        if 0 <= j < len(self.videos):
            self.play_index(j)
        else:
            self.toast("That was the last result" if delta > 0 else "That's the first result", 2)

    # ---- SponsorBlock ----------------------------------------------------------------------
    def _get_segments(self, gen, vid):
        try:
            segs = sponsor_segments(vid, self.settings["skip"] + self.settings["show"])
        except Exception:  # noqa: BLE001 (playing without SponsorBlock is fine)
            segs = []
        GLib.idle_add(self._got_segments, gen, segs)

    def _got_segments(self, gen, segs):
        if gen != self.gen:
            return False
        self.segments = segs
        self.seekbar.segments = segs
        self.seekbar.queue_draw()
        return False

    def _auto_chain(self, first):
        """`first` plus every auto-skip segment touching or overlapping it, so back-to-back or doubled-up
        segments (often a sponsor and a self-promo marked over the same spot) are one skip."""
        chain, end = [first], first["end"]
        grew = True
        while grew:
            grew = False
            for o in self.segments:
                if (o not in chain and o["action"] == "skip" and o["cat"] in self.settings["skip"]
                        and id(o) not in self.allowed and o["start"] <= end + 0.5 and o["end"] > first["start"]):
                    chain.append(o)
                    end = max(end, o["end"])
                    grew = True
        return chain, end

    def _sponsorblock(self, t):
        manual = None
        for s in self.segments:
            if s["action"] != "skip" or id(s) in self.allowed or not s["start"] <= t < s["end"]:
                continue
            if s["cat"] in self.settings["skip"]:
                # Only on the way in: if you jump into the middle of one yourself, it's left alone.
                if t < s["start"] + 1.5 and t < s["end"] - 0.3:
                    chain, end = self._auto_chain(s)
                    if DEBUG:
                        print(f"[player] skip {'+'.join(c['cat'] for c in chain)} {s['start']:.1f}-{end:.1f} at t={t:.2f}",
                              file=sys.stderr, flush=True)
                    self.mpv.seek(end, "absolute", "exact")
                    self.skipped_undo = (chain, min(c["start"] for c in chain))
                    names = []
                    for c in chain:
                        n = SB_NAMES.get(c["cat"], c["cat"])
                        if n not in names:
                            names.append(n)
                    self.toast(f"Skipped {' + '.join(names)} ({fmt_time(end - s['start'])})  ·  U to watch it", 4)
                    return
            elif s["cat"] in self.settings["show"]:
                manual = s
        if manual is not self.manual_seg:
            if DEBUG:
                print(f"[player] skip button {'for ' + manual['cat'] if manual else 'hidden'} at t={t:.2f}", file=sys.stderr, flush=True)
            self.manual_seg = manual
            if manual:
                self.skip_btn.set_label(f"Skip {SB_NAMES.get(manual['cat'], manual['cat'])}   S")
            self.skip_btn.set_visible(manual is not None)

    def skip_manual(self):
        s = self.manual_seg
        if s:
            self.mpv.seek(s["end"], "absolute", "exact")
            self.skip_btn.set_visible(False)
            self.manual_seg = None

    def undo_skip(self):
        if not self.skipped_undo:
            self.toast("Nothing skipped just now", 1.5)
            return
        chain, start = self.skipped_undo
        self.skipped_undo = None
        for c in chain:
            self.allowed.add(id(c))
        if DEBUG:
            print(f"[player] undo: back to {start:.1f}", file=sys.stderr, flush=True)
        self.mpv.seek(start, "absolute", "exact")
        self.toast(f"Watching the {SB_NAMES.get(chain[0]['cat'], chain[0]['cat'])}", 2)

    # ---- controls -------------------------------------------------------------------------
    def toggle_pause(self):
        if self.mpv.eof_reached:
            self.mpv.seek(0, "absolute")
            self.mpv.pause = False
        elif not self.started and self.info and self.tries > 8:
            self.tries = 0
            self._start_stream(self.gen, self.info)
        else:
            self.mpv.cycle("pause")
        paused = bool(self.mpv.pause)
        self.flash_icon.set_from_icon_name("media-playback-pause-symbolic" if paused else "media-playback-start-symbolic")
        self.flash.remove_css_class("go")
        GLib.idle_add(lambda: self.flash.add_css_class("go") and False)

    def seek_to(self, t):
        self.mpv.seek(max(0, t), "absolute", "exact")
        self.poke()

    def seek_by(self, dt):
        self.mpv.seek(dt, "relative", "exact")
        d = self.seekbar.duration
        to = max(0, min(d or 1e9, (self.seekbar.pos or 0) + dt))
        self.toast(("» " if dt > 0 else "« ") + f"{abs(dt)} s   ·   {fmt_time(to)}" + (f" / {fmt_time(d)}" if d else ""), 1)
        self.poke()

    def toggle_mute(self):
        self.mpv.cycle("mute")

    def change_volume(self, dv):
        self.mpv.volume = max(0, min(130, (self.mpv.volume or 0) + dv))
        self.mpv.mute = False
        self.toast(f"Volume {int(self.mpv.volume)}%", 1)

    def _update_volume(self):
        try:
            vol, mute = self.mpv.volume or 0, bool(self.mpv.mute)
        except Exception:  # noqa: BLE001 (mpv already closed)
            return
        self.muted.set_visible(mute or vol == 0)
        self.muted_label.set_label("Muted · M" if mute else "Volume 0 · ↑")
        self.state["volume"] = vol
        self.state.pop("mute", None)  # never remembered: the next video always has sound

    def change_speed(self, d):
        self.mpv.speed = max(0.25, min(3.0, round((self.mpv.speed or 1) + d, 2)))
        self.toast(f"Speed {self.mpv.speed:g}×", 1)

    def toggle_fullscreen(self):
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()

    def open_on_youtube(self):
        v = self.videos[self.index]
        t = int(self.seekbar.pos or 0)
        url = v["url"] + (f"&t={t}s" if t > 3 else "")
        self.mpv.pause = True
        if os.environ.get("HYPR_SEARCH_TEST_NO_OPEN"):
            print("would open", url, file=sys.stderr, flush=True)
            return
        launcher = ["uwsm", "app", "--", "xdg-open", url] if shutil.which("uwsm") else ["xdg-open", url]
        subprocess.Popen(launcher, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def toast(self, text, secs=3):
        self.toast_label.set_label(text)
        self.toast_label.remove_css_class("gone")
        if self._toast_id:
            GLib.source_remove(self._toast_id)
        self._toast_id = GLib.timeout_add(int(secs * 1000), self._toast_gone)

    def _toast_gone(self):
        self._toast_id = 0
        self.toast_label.add_css_class("gone")
        return False

    # Nothing to show or hide while watching; the pointer just gets out of the way.
    def poke(self):
        self.set_cursor_from_name(None)
        if self._hide_id:
            GLib.source_remove(self._hide_id)
        self._hide_id = GLib.timeout_add(1500, self._hide_cursor)

    def _hide_cursor(self):
        self._hide_id = 0
        try:
            playing = self.started and not self.mpv.pause
        except Exception:  # noqa: BLE001
            return False
        if playing and not self.keys.get_visible() and self.seekbar.hover is None and not self.in_corner:
            self.set_cursor_from_name("none")
        return False

    def _clicked(self, gesture, n, _x, _y):
        if self._click_id:
            GLib.source_remove(self._click_id)
            self._click_id = 0
        if n == 2:
            self.toggle_fullscreen()
        else:  # wait a moment, in case it's a double-click
            self._click_id = GLib.timeout_add(240, lambda: (setattr(self, "_click_id", 0), self.toggle_pause()) and False)

    def _keys_card(self):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, halign=Gtk.Align.CENTER,
                       valign=Gtk.Align.CENTER, visible=False)
        card.add_css_class("keys")
        head = Gtk.Label(label="Keys", xalign=0)
        head.add_css_class("v-title")
        card.append(head)
        grid = Gtk.Grid(column_spacing=18, row_spacing=6)
        rows = [("Space  K", "play / pause"), ("←  →", "back / ahead 5 s"), ("J  L", "back / ahead 10 s"),
                ("↑  ↓", "volume"), ("M", "mute"), ("F", "fullscreen (or double-click)"), ("0 … 9", "jump to 0 … 90%"),
                ("<  >", "slower / faster"), ("Shift+N  Shift+P", "next / previous result"),
                ("U", "watch the bit SponsorBlock just skipped"), ("S", "skip an intro, outro or recap"),
                ("Enter", "open on YouTube, at this moment"), ("Esc", "close")]
        for r, (k, what) in enumerate(rows):
            kl = Gtk.Label(label=k, xalign=1)
            kl.add_css_class("k")
            grid.attach(kl, 0, r, 1, 1)
            grid.attach(Gtk.Label(label=what, xalign=0), 1, r, 1, 1)
        card.append(grid)
        return card

    def _key(self, _ctrl, kv, _code, state):
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        self.poke()
        K = Gdk
        if kv == K.KEY_Escape:
            if self.keys.get_visible():
                self.keys.set_visible(False)
            elif self.is_fullscreen():
                self.unfullscreen()
            else:
                self.close()
        elif kv in (K.KEY_question, K.KEY_slash):
            self.keys.set_visible(not self.keys.get_visible())
        elif kv in (K.KEY_space, K.KEY_k, K.KEY_K):
            self.toggle_pause()
        elif kv == K.KEY_Left:
            self.seek_by(-5)
        elif kv == K.KEY_Right:
            self.seek_by(5)
        elif kv in (K.KEY_j, K.KEY_J):
            self.seek_by(-10)
        elif kv in (K.KEY_l, K.KEY_L):
            self.seek_by(10)
        elif kv == K.KEY_Up:
            self.change_volume(5)
        elif kv == K.KEY_Down:
            self.change_volume(-5)
        elif kv in (K.KEY_m, K.KEY_M):
            self.toggle_mute()
        elif kv in (K.KEY_f, K.KEY_F):
            self.toggle_fullscreen()
        elif kv in (K.KEY_less, K.KEY_comma) and (shift or kv == K.KEY_less):
            self.change_speed(-0.25)
        elif kv in (K.KEY_greater, K.KEY_period) and (shift or kv == K.KEY_greater):
            self.change_speed(0.25)
        elif kv in (K.KEY_N,) or (kv == K.KEY_n and shift):
            self.step_video(1)
        elif kv in (K.KEY_P,) or (kv == K.KEY_p and shift):
            self.step_video(-1)
        elif kv in (K.KEY_u, K.KEY_U):
            self.undo_skip()
        elif kv in (K.KEY_s, K.KEY_S):
            self.skip_manual()
        elif kv in (K.KEY_Return, K.KEY_KP_Enter):
            self.open_on_youtube()
        elif K.KEY_0 <= kv <= K.KEY_9 and not ctrl and self.seekbar.duration:
            self.seek_to(self.seekbar.duration * (kv - K.KEY_0) / 10)
        else:
            return False
        return True

    def _close(self, *_):
        self.gen += 1
        save_state(self.state)
        for p in list(self.procs):
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
        if self.ctx:
            self.area.make_current()
            self.ctx.free()
            self.ctx = None
        self.mpv.terminate()
        return False


class App(Adw.Application):
    def __init__(self, args):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.args = args
        self.connect("activate", self.on_activate)

    def on_activate(self, _app):
        prov = Gtk.CssProvider()
        prov.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        self.win = Player(self, **self.args)
        self.win.present()


def args_from(argv):
    """A handoff file from the search bar, or a YouTube link typed by hand."""
    if not argv:
        raise SystemExit(__doc__)
    arg = argv[0]
    if arg.endswith(".json") and os.path.exists(arg):
        data = json.loads(Path(arg).read_text())
        try:
            os.unlink(arg)
        except OSError:
            pass
        return {"videos": data["videos"], "index": data.get("index", 0), "prepared": data.get("prepared") or {},
                "thumb_path": data.get("thumb")}
    m = re.search(r"(?:v=|youtu\.be/|shorts/|live/)([\w-]{11})", arg) or re.fullmatch(r"([\w-]{11})", arg)
    if not m:
        raise SystemExit(f"Not a YouTube link: {arg}")
    vid = m.group(1)
    return {"videos": [{"id": vid, "title": "", "url": f"https://www.youtube.com/watch?v={vid}",
                        "thumb": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"}], "index": 0, "prepared": {},
            "thumb_path": None}


def main():
    args = args_from(sys.argv[1:])
    GLib.set_prgname(APP_CLASS)
    GLib.set_application_name("Video")
    app = App(args)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: app.win.close() or GLib.SOURCE_REMOVE)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: app.win.close() or GLib.SOURCE_REMOVE)
    app.run([])


if __name__ == "__main__":
    main()
