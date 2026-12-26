#!/usr/bin/python
"""Shortcuts overlay for Hyprland (SUPER + /).

Shows every shortcut that is live in Hyprland right now, grouped by what you
want to do, and lets you change, turn off or restore any of them. Changes take
effect immediately and are saved to ~/.config/hypr/config/shortcuts-overrides.lua.

Live keys come from ~/.config/hypr/config/shortcuts.lua via `hyprctl repl`.
Edition history and switching go through `bro shortcuts`.
"""
import fcntl
import hashlib
import json
import os
import re
import shlex
import signal
import stat
import socket
import subprocess
import sys
import threading
import time
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gtk, Pango  # noqa: E402

warnings.filterwarnings("ignore", category=DeprecationWarning)

APP_ID_CLASS = "hypr-shortcuts"
DEBUG = bool(os.environ.get("HYPR_SHORTCUTS_DEBUG"))
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp"))
LOCK_PATH = RUNTIME / "hypr-shortcuts.lock"

# --------------------------------------------------------------------------
# Single instance: pressing SUPER + / again closes the open overlay.
# --------------------------------------------------------------------------

def take_single_instance_lock():
    """Returns the lock file, or closes the open overlay and exits (press SUPER + / again to close)."""
    lock_file = LOCK_PATH.open("a+")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        try:
            lock_file.seek(0)
            os.kill(int(lock_file.read().strip()), signal.SIGTERM)
        except (ValueError, ProcessLookupError, PermissionError):
            pass
        raise SystemExit
    lock_file.seek(0)
    lock_file.truncate()
    lock_file.write(str(os.getpid()))
    lock_file.flush()
    return lock_file


# --------------------------------------------------------------------------
# Talking to Hyprland
# --------------------------------------------------------------------------

def lua_str(s: str) -> str:
    out = []
    for byte in s.encode():
        ch = chr(byte)
        if 32 <= byte < 127 and ch not in '"\\':
            out.append(ch)
        else:
            out.append("\\%03d" % byte)
    return '"' + "".join(out) + '"'


class HyprError(Exception):
    pass


def repl(code: str):
    try:
        out = subprocess.run(["hyprctl", "repl", code], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HyprError(f"Couldn't reach Hyprland: {exc}") from exc
    text = out.stdout.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        raise HyprError(text or out.stderr.strip() or "Hyprland gave no answer") from None


def call(fn: str, *args) -> dict:
    lua_args = []
    for a in args:
        if isinstance(a, str):
            lua_args.append(lua_str(a))
        elif isinstance(a, bool):
            lua_args.append("true" if a else "false")
        elif isinstance(a, (int, float)):
            lua_args.append(str(a))
        elif isinstance(a, list):
            lua_args.append("{" + ",".join("{%s,%s}" % (lua_str(x), lua_str(y)) for x, y in a) + "}")
        elif a is None:
            lua_args.append("nil")
    return repl(f"if not HyprShortcuts then return '{{\"ok\":false,\"message\":\"The shortcuts helper is not loaded. Check hyprland.lua.\"}}' end "
                f"return HyprShortcuts.{fn}({','.join(lua_args)})")


def listen_for_reloads(on_reload):
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return
    path = RUNTIME / "hypr" / sig / ".socket2.sock"

    def run():
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(str(path))
            buf = b""
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    return
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if line.startswith(b"configreloaded"):
                        GLib.idle_add(on_reload)
        except OSError:
            return

    threading.Thread(target=run, daemon=True).start()


# --------------------------------------------------------------------------
# Turning raw binds into friendly language
# --------------------------------------------------------------------------

MOD_ORDER = ["SUPER", "CONTROL", "ALT", "SHIFT"]
MOD_ALIAS = {"SUPER": "SUPER", "WIN": "SUPER", "LOGO": "SUPER", "MOD4": "SUPER", "META": "SUPER",
             "CONTROL": "CONTROL", "CTRL": "CONTROL", "ALT": "ALT", "MOD1": "ALT", "SHIFT": "SHIFT"}
MOD_LABEL = {"SUPER": "Super", "CONTROL": "Ctrl", "ALT": "Alt", "SHIFT": "Shift"}
MOD_HINT = {"SUPER": "The key with the Windows logo", "CONTROL": "Ctrl", "ALT": "Alt", "SHIFT": "Shift"}


def split_combo(combo: str):
    mods, key = set(), ""
    for part in combo.split("+"):
        p = part.strip()
        m = MOD_ALIAS.get(p.upper())
        if m:
            mods.add(m)
        elif p:
            key = p
    return [m for m in MOD_ORDER if m in mods], key


def join_combo(mods, key):
    return " + ".join([m for m in MOD_ORDER if m in mods] + [key])


KEY_SAME_AS = {"kp_subtract": "code:82", "kp_add": "code:86", "kp_multiply": "code:63", "kp_divide": "code:106",
               "kp_enter": "code:104"}


def norm(combo: str) -> str:
    """Comparable form of a combo: same physical key, however it's spelled."""
    mods, key = split_combo(combo)
    k = key.lower()
    if re.fullmatch(r"[0-9]", k):
        k = "code:19" if k == "0" else f"code:{9 + int(k)}"
    k = KEY_SAME_AS.get(k, k)
    return join_combo(mods, k).lower()


def digit_of(key: str):
    m = re.fullmatch(r"code:(\d+)", key)
    if m and 10 <= int(m.group(1)) <= 19:
        n = int(m.group(1)) - 9
        return 0 if n == 10 else n
    if re.fullmatch(r"\d", key):
        return int(key)
    return None


KEY_LABEL = {
    "return": "Enter", "escape": "Esc", "space": "Space", "tab": "Tab", "print": "Print Screen",
    "left": "←", "right": "→", "up": "↑", "down": "↓", "slash": "/", "question": "?", "period": ".",
    "comma": ",", "minus": "−", "plus": "+", "equal": "=", "backspace": "Backspace", "delete": "Delete",
    "code:82": "Keypad −", "code:86": "Keypad +",
    "mouse:272": "Left mouse button", "mouse:273": "Right mouse button", "mouse:274": "Middle mouse button",
    "mouse_up": "Scroll up", "mouse_down": "Scroll down",
    "xf86audioraisevolume": "Volume up key", "xf86audiolowervolume": "Volume down key",
    "xf86audiomute": "Mute key", "xf86audiomicmute": "Mic mute key", "xf86audioplay": "Play key",
    "xf86audiopause": "Pause key", "xf86audionext": "Next track key", "xf86audioprev": "Previous track key",
    "xf86monbrightnessup": "Brightness up key", "xf86monbrightnessdown": "Brightness down key",
    "xf86calculator": "Calculator key", "xf86poweroff": "Power button", "sys_req": "SysRq",
    "xf86selectivescreenshot": "Screenshot key",
}


def key_label(key: str) -> str:
    d = digit_of(key)
    if d is not None:
        return str(d)
    label = KEY_LABEL.get(key.lower())
    if label:
        return label
    if len(key) == 1:
        return key.upper()
    return key[:1].upper() + key[1:]


def shortcut_label(entry, combo):
    if entry.get("slot") == "shortcuts.overlay" and norm(combo) == "super + slash":
        return "?"
    return key_label(split_combo(combo)[1])


def combo_words(combo: str) -> str:
    mods, key = split_combo(combo)
    return " + ".join([MOD_LABEL[m] for m in mods] + [key_label(key)])


def default_keys(e) -> str:
    """The keys a shortcut has when nothing of the user's is applied: its default for the map edition the profile
    follows ("" when that edition gives it no key). `original` is the classic key, which names what the shortcut
    is (its row and its family) but is no longer where "Restore original" goes."""
    if e.get("no_default"):
        return ""
    if "edition_default" in e:
        return e["edition_default"] or ""
    return e["original"]  # a registry from before editions: original was the default


def restore_if_free(entries):
    """Check ownership and restore the whole family in one registry call, with no gap for a reload."""
    wanted = {}
    changes = []
    for entry in entries:
        key = default_keys(entry)
        changes.append([entry["id"], key, entry["effective"], entry["disabled"]])
        if key:
            # The registry normalizes the modifiers. Match both names of a physical key too.
            mods, symbol = split_combo(key)
            aliases = [join_combo(mods, k).lower() for k in (*KEY_SAME_AS, *"0123456789") if norm(k) == norm(symbol)]
            for alias in [norm(key), *aliases]:
                if wanted.setdefault(alias, entry["id"]) != entry["id"]:
                    raise HyprError("Two defaults share a key. Choose separate keys for them.")
    plan = dict(edition=entries[0].get("edition"), changes=changes, wanted=wanted)
    query = """
        local s = HyprShortcuts
        local stale = '{"ok":false,"stale":true}'
        if not s or not s.migrate then return stale end
        local plan = s.migrate.json_decode(%s)
        local live = s.migrate.json_decode(s.dump())
        if not live or not plan or live.edition ~= plan.edition then return stale end
        local by_id = {}
        for _, e in ipairs(live.binds) do
            by_id[e.id] = e
            if e.live and not e.disabled and e.effective ~= "" then
                local target = plan.wanted[s.normalize(e.effective):lower()]
                if target and target ~= e.id then return s.json({ok=false, occupied=e}) end
            end
        end
        local restore = {}
        for _, c in ipairs(plan.changes) do
            local e = by_id[c[1]]
            if not e or e.effective ~= c[3] or e.disabled ~= c[4]
                or (e.no_default and "" or e.edition_default or e.original) ~= c[2] then return stale end
            table.insert(restore, {e.id, c[2]})
        end
        return s.set_many(restore)
    """ % lua_str(json.dumps(plan))
    result = repl(" ".join(line.strip() for line in query.splitlines()))
    if not isinstance(result, dict) or result.get("stale"):
        raise HyprError("This shortcut is out of date. Reopen it to check the current keys.")
    return result


# --------------------------------------------------------------------------
# Memory aids: a word under a shortcut that says what its letter stands for
# ("Q" → "Quit"). Suggested automatically; anything the user types is saved
# per shortcut and per key, so a note follows its key through undo/restore.
# --------------------------------------------------------------------------

NOTES_PATH = Path.home() / ".config/hypr/config/shortcuts-notes.json"
NOTE_MAX = 20

# Hand-picked aids where the letter isn't simply the first letter of a word in the description.
NOTE_HINTS = [
    (r"close the window|\bkill\b", {"q": "Quit", "w": "Woosh", "x": "Exit", "k": "Kill", "c": "Close"}),
    (r"file manager", {"e": "Explore", "f": "Files"}),
    (r"web browser|\bbrowser\b|firefox|chrom", {"i": "Internet", "b": "Browser", "w": "Web"}),
    (r"notification", {"a": "Alerts", "n": "Notifications"}),
    (r"clipboard", {"v": "Paste", "h": "History"}),
    (r"cursor effect", {"t": "Trail", "c": "Cursor"}),
    (r"search the web", {"g": "Google", "s": "Search", "w": "Web"}),
    (r"all shortcuts", {"slash": "? for help", "question": "Help", "h": "Help", "k": "Keys"}),
]
NOTE_STOP = set("""the a an and or to of in on for with it its your you this that from by at as is be
    open show hide go make change turn send move focus switch set get use press again back then
    one all any app apps window windows""".split())


def note_key(key: str) -> str:
    """The key part of a combo, spelled one way (so 1 and code:10 share a note)."""
    return norm(key or "")


def is_letter(key: str) -> bool:
    return len(key or "") == 1 and key.isalpha()


def suggest_note(meaning, key: str) -> str:
    if not key:
        return ""
    k = note_key(key)
    title = (meaning.title or "").lower()
    sub = (meaning.subtitle or "")
    hay = f"{title} {sub.lower()}"
    for pattern, picks in NOTE_HINTS:
        if re.search(pattern, hay) and k in picks:
            return picks[k]
    if not is_letter(key):
        return ""
    texts = [meaning.title or ""] + ([sub] if len(sub) <= 60 else [])
    for text in texts:
        for w in re.findall(r"[A-Za-z][A-Za-z0-9'’]*", text):
            if w.lower() in NOTE_STOP or len(w) > 14:
                continue
            if w[0].lower() == k:
                return w[0].upper() + w[1:]
    return ""


def note_widget(note: str, key: str, big=False):
    """The note with the letter it stands for picked out: Q̲uit, E̲xplore, Ex̲it."""
    box = Gtk.Box(halign=Gtk.Align.CENTER)
    box.add_css_class("chip-note")
    if big:
        box.add_css_class("big")
    i = -1
    if is_letter(key):
        low, l = note.lower(), key.lower()
        if low.startswith(l):
            i = 0
        else:
            m = re.search(r"\b" + re.escape(l), low)
            i = m.start() if m else low.find(l)
    parts = [(note, "note-rest")] if i < 0 else \
        [(note[:i], "note-rest"), (note[i], "note-letter"), (note[i + 1:], "note-rest")]
    for text, cls in parts:
        if text:
            lbl = Gtk.Label(label=text)
            lbl.add_css_class(cls)
            box.append(lbl)
    return box


class NoteStore:
    """Notes the user wrote, as {shortcut id: {key: note}}. "" means "no note, please"."""

    def __init__(self, path=NOTES_PATH):
        self.path = path
        self.notes = {}
        self.broken = False
        try:
            raw = json.loads(path.read_text())
            notes = raw.get("notes") if isinstance(raw, dict) else None
            if not isinstance(notes, dict):
                raise ValueError("no notes table")
            self.notes = {str(i): {str(k): str(v) for k, v in m.items()}
                          for i, m in notes.items() if isinstance(m, dict)}
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            self.broken = True  # keep the file; it's moved aside on the first save
            if DEBUG:
                print("notes file unreadable:", exc, flush=True)

    def get(self, eid, key):
        return self.notes.get(eid, {}).get(note_key(key))

    def adopt_legacy(self, binds):
        """Notes saved before shortcuts had slot ids are filed under the key's chord id ("SUPER + Q"). Copy each
        to the id that shortcut has now: its slot id, or (for the user's own binds) the renumbered chord id. The old note
        stays; nothing is lost if the user goes back."""
        changed = False
        for b in binds:
            old, new = b.get("legacy_id"), b["id"]
            if old and old != new and old in self.notes and new not in self.notes and not b.get("added"):
                self.notes[new] = dict(self.notes[old])
                changed = True
        if changed:
            self.save()

    def set(self, eid, key, text):
        """text None forgets the user's note (the suggestion shows again). Returns an error or None."""
        k = note_key(key)
        m = self.notes.setdefault(eid, {})
        if text is None:
            m.pop(k, None)
        else:
            m[k] = text
        if not m:
            self.notes.pop(eid, None)
        return self.save()

    def copy(self, from_id, to_id):
        if from_id in self.notes:
            self.notes[to_id] = dict(self.notes[from_id])
            return self.save()
        return None

    def save(self):
        try:
            if self.broken and self.path.exists():
                self.path.rename(self.path.with_name(f"{self.path.name}.broken-{time.strftime('%Y%m%d-%H%M%S')}"))
            self.broken = False
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps({"version": 1, "notes": self.notes}, indent=2, ensure_ascii=False,
                                      sort_keys=True) + "\n")
            os.replace(tmp, self.path)
            return None
        except OSError as exc:
            return f"Couldn't save the note: {exc.strerror or exc}"


NOCTALIA = {
    "panel-toggle launcher /emo": ("Pick an emoji", "Search for emoji and copy one", "panels"),
    "panel-toggle launcher": ("Search and open apps", "The app launcher. Start typing an app's name", "apps"),
    "settings-toggle": ("Open settings", "Desktop settings: bar, theme, wallpaper and more", "panels"),
    "panel-toggle control-center notifications": ("Show notifications", "", "panels"),
    "panel-toggle control-center": ("Quick settings", "Wi-Fi, Bluetooth, sound, brightness", "panels"),
    "session lock": ("Lock the screen", "Your apps stay open behind the lock screen", "system"),
    "panel-toggle session": ("Power menu", "Log out, restart or shut down", "system"),
    "window-switcher": ("Switch windows (big previews)", "", "getting_around"),
    "panel-toggle clipboard": ("Clipboard history", "Paste something you copied earlier", "panels"),
    "panel-toggle wallpaper": ("Change the wallpaper", "", "looks"),
    "volume-up": ("Volume up", "", "keys"),
    "volume-down": ("Volume down", "", "keys"),
    "volume-mute": ("Mute sound", "", "keys"),
    "mic-mute": ("Mute microphone", "", "keys"),
    "media toggle": ("Play / pause music and video", "", "keys"),
    "media next": ("Next track", "", "keys"),
    "media previous": ("Previous track", "", "keys"),
    "brightness-up": ("Brighter screen", "", "keys"),
    "brightness-down": ("Dimmer screen", "", "keys"),
    "screenshot-fullscreen": ("Screenshot the whole screen", "", "capture"),
}

DIRS = {"l": "left", "r": "right", "u": "up", "d": "down", "left": "left", "right": "right", "up": "up", "down": "down"}
ARROWS = {"left": "←", "right": "→", "up": "↑", "down": "↓"}


@dataclass
class Meaning:
    title: str
    subtitle: str = ""
    category: str = "other"
    icon: str = ""
    gicon: object = None
    keywords: str = ""
    not_set_up: bool = False


_app_cache = {}


def find_app(command: str):
    """Find the installed app a command launches, for a friendly name and icon."""
    try:
        parts = shlex.split(command)
    except ValueError:
        parts = command.split()
    if not parts:
        return None
    exe = os.path.basename(parts[0])
    if exe == "bro":
        return None  # it opens many things; the first app that starts with it is Welcome
    if exe in _app_cache:
        return _app_cache[exe]
    if exe.endswith(".desktop"):
        try:
            found = Gio.DesktopAppInfo.new(exe)
        except TypeError:
            found = None
        _app_cache[exe] = found
        return found
    found = None
    for info in Gio.AppInfo.get_all():
        if not isinstance(info, Gio.DesktopAppInfo):
            continue
        ex = info.get_executable() or ""
        if os.path.basename(ex) == exe or (info.get_id() or "").removesuffix(".desktop").lower() == exe.lower():
            found = info
            if info.should_show():
                break
    _app_cache[exe] = found
    return found


class Describer:
    def __init__(self):
        self._sources = {}

    def source_lines(self, path):
        if path not in self._sources:
            try:
                self._sources[path] = Path(path).read_text().splitlines()
            except OSError:
                self._sources[path] = []
        return self._sources[path]

    def comments(self, b):
        """(trailing comment on the bind's line, nearest comment above it)."""
        lines = self.source_lines(b.get("source") or "")
        n = (b.get("line") or 0) - 1
        trailing, above = "", ""
        if 0 <= n < len(lines):
            m = re.search(r"--\s*(.+)$", lines[n])
            if m and not lines[n].strip().startswith("--"):
                trailing = m.group(1).strip()
            # nearest block of comment lines above the bind (skipping code in between)
            block = []
            for i in range(n - 1, max(-1, n - 25), -1):
                s = lines[i].strip()
                is_comment = s.startswith("--") and not s.startswith("----") and not re.fullmatch(r"-+", s)
                if is_comment:
                    block.insert(0, s.lstrip("-#").strip())
                elif block:
                    break
            above = " ".join(block)
        return trailing, above

    def describe(self, b) -> Meaning:
        action = b.get("action")
        args = b.get("args") or []
        arg = args[0] if args else None
        mods, key = split_combo(b["original"])
        if b.get("added") and b.get("target"):
            # the registry says which keys the target shortcut ships on; an old registry only gave its chord id
            key = split_combo(b.get("target_original") or b["target"].split(" #")[0])[1]
        trailing, above = self.comments(b)
        m = self._describe(b, action, arg, key, above)
        if b.get("description"):
            m.title = b["description"]
            if m.category == "other" and re.match(r"(Carry|Send) window ", m.title):
                m.category, m.icon = "windows", "mail-send-symbolic"
            elif m.category == "other" and m.title.startswith("Go to monitor "):
                m.category, m.icon = "screens", "video-display-symbolic"
            if b.get("is_function") or m.subtitle == arg:
                m.subtitle = ""  # guessed from a comment, or the bare command
        elif trailing and not m.subtitle:
            m.subtitle = trailing[:1].upper() + trailing[1:]
        return m

    def _describe(self, b, action, arg, key, above) -> Meaning:
        if action == "exec_cmd" and isinstance(arg, str):
            return self._command(arg)
        if b.get("is_function"):
            text = above.lower()
            if "force-quit" in text:
                return self._command("hyprctl kill")
            if "zoom" in text:
                out = key.lower() in ("minus", "code:82")
                return Meaning("Zoom out" if out else "Zoom in", "Magnify around the mouse pointer",
                               "capture", "zoom-out-symbolic" if out else "zoom-in-symbolic", keywords="magnify bigger smaller")
            if "wallpaper" in text or "desktop" in text:
                return Meaning("Show the desktop", "Press again to go back to your windows", "getting_around",
                               "user-desktop-symbolic", keywords="hide windows wallpaper")
            if "panic" in text:
                return Meaning("Turn screen effects off", "Always works, whatever effect is on", "looks",
                               "weather-clear-night-symbolic", keywords="shader crt off")
            if "screen effect" in text:
                return Meaning("Cycle screen effects", "Off → CRT → Chromatic aberration → Off", "looks",
                               "applications-graphics-symbolic", keywords="shader crt retro")
            return Meaning((above.split(". ")[0] if above else "Custom action")[:70], "", "other", "emblem-system-symbolic")
        a = arg if isinstance(arg, dict) else {}
        if action == "window.close":
            return Meaning("Close the window", "", "windows", "window-close-symbolic", keywords="quit exit kill")
        if action == "window.float":
            return Meaning("Float or tile the window", "Floating windows hover freely instead of filling a slot",
                           "windows", "focus-windows-symbolic", keywords="pop out")
        if action == "window.fullscreen":
            return Meaning("Fullscreen", "Press again to go back", "windows", "view-fullscreen-symbolic", keywords="maximize")
        if action == "layout" and arg == "togglesplit":
            return Meaning("Flip the split", "Switch two windows between side by side and stacked", "windows",
                           "view-dual-symbolic", keywords="rotate layout")
        if action == "window.drag":
            return Meaning("Move a window with the mouse", "Hold the keys, then drag", "mouse", "input-mouse-symbolic",
                           keywords="drag")
        if action == "window.resize":
            return Meaning("Resize a window with the mouse", "Hold the keys, then drag", "mouse", "input-mouse-symbolic",
                           keywords="size bigger smaller")
        if action == "window.set_prop" and a.get("prop") == "opacity":
            pct = int(round(float(str(a.get("value", "1")).split()[0]) * 100))
            return Meaning(f"Make the window {pct}% visible", "", "looks", "display-brightness-symbolic",
                           keywords="opacity transparent see-through")
        if action == "workspace.toggle_special":
            return Meaning("Show or hide the scratchpad", "A hidden workspace for stashing windows", "getting_around",
                           "view-reveal-symbolic", keywords="special hidden stash")
        if action in ("window.move", "focus"):
            return self._move(action, a, key)
        return Meaning(action or "Custom action", "", "other", "emblem-system-symbolic")

    def _move(self, action, a, key) -> Meaning:
        mouse_scroll = key.lower() in ("mouse_up", "mouse_down")
        cat = "mouse" if mouse_scroll else None
        if "direction" in a:
            d = DIRS.get(str(a["direction"]).lower(), a["direction"])
            if action == "focus":
                return Meaning(f"Focus the window {'above' if d == 'up' else 'below' if d == 'down' else 'to the ' + d}",
                               "", cat or "getting_around", "go-%s-symbolic" % ("previous" if d == "left" else "next" if d == "right" else d),
                               keywords="select switch")
            return Meaning(f"Move the window {d}", "Swaps places with its neighbor", cat or "windows",
                           "go-%s-symbolic" % ("previous" if d == "left" else "next" if d == "right" else d))
        if "monitor" in a:
            mon = str(a["monitor"])
            if mon in ("", "None"):
                return Meaning("Screen shortcut (not set up)", "Assign a screen in variables.lua (MONITOR1–3) to use it",
                               cat or "screens", "video-display-symbolic", not_set_up=True)
            if mon in ("-1", "+1"):
                which = "previous" if mon == "-1" else "next"
                return Meaning(f"Send the window to the {which} screen", "", cat or "screens", "video-display-symbolic")
            d = DIRS.get(mon.lower())
            if d:
                return Meaning(f"Send the window to the screen {'above' if d == 'up' else 'below' if d == 'down' else 'on the ' + d}",
                               "", cat or "screens", "video-display-symbolic")
            verb = "Focus screen" if action == "focus" else "Send the window to screen"
            return Meaning(f"{verb} {mon}", "", cat or "screens", "video-display-symbolic")
        if "workspace" in a:
            ws = str(a["workspace"])
            follow = a.get("follow", True)
            stay = "" if follow is not False else " (you stay here)"
            if ws == "special":
                return Meaning("Stash the window in the scratchpad", "Bring it back with the scratchpad shortcut",
                               "windows", "view-conceal-symbolic", keywords="hide special")
            if ws in ("m+1", "m-1", "+1", "-1", "e+1", "e-1"):
                which = "next" if "+" in ws else "previous"
                if action == "focus":
                    return Meaning(f"Go to the {which} workspace", "", cat or "getting_around",
                                   "go-next-symbolic" if which == "next" else "go-previous-symbolic", keywords="desktop space")
                return Meaning(f"Send the window to the {which} workspace{stay}", "", cat or "windows", "mail-send-symbolic")
            if ws == "emptym":
                return Meaning("Go to an empty workspace", "A fresh, empty space to work in", "getting_around",
                               "list-add-symbolic", keywords="new desktop")
            num = ws.removeprefix("m~")
            if action == "focus":
                return Meaning(f"Go to workspace {num}", "", cat or "getting_around", "view-grid-symbolic", keywords="desktop space")
            return Meaning(f"Send the window to workspace {num}{stay}", "", cat or "windows", "mail-send-symbolic")
        return Meaning(action, "", "other", "emblem-system-symbolic")

    def _command(self, cmd: str) -> Meaning:
        c = cmd.strip()
        c = re.sub(r"^uwsm app --\s*", "", c)
        if c == '"$HOME/.local/bin/bro" welcome wordcraft':
            return Meaning("Open WordCraft", "Write a document or use the Pad if WordCraft is unavailable", "apps",
                           keywords="writing word processor documents")
        if c == '"$HOME/.local/bin/bro" studio':
            return Meaning("Open BrOS Studio", "Preview a Deck, wallpaper, cursor or effect", "looks",
                           "preferences-desktop-appearance-symbolic", keywords="customize")
        if c == '"$HOME/.local/bin/bro" toggles':
            return Meaning("Open Toggles", "Wi-Fi, Bluetooth, sound and the other system settings", "panels",
                           "preferences-system-symbolic", keywords="settings")
        if c == '"$HOME/.local/bin/bro" hardware':
            return Meaning("Open Hardware", "What's connected to this PC", "panels", "computer-symbolic",
                           keywords="devices printer headset")
        if re.search(r"/bro['\"]? lock$", c):
            return Meaning(*NOCTALIA["session lock"], NOCTALIA_ICONS["session lock"])
        if c.startswith("noctalia msg "):
            rest = c[len("noctalia msg "):]
            if rest.startswith("screen-text"):
                return Meaning("Copy words off the screen", "Drag over a picture, a video or an error", "capture",
                               "edit-copy-symbolic", keywords="text ocr read qr code barcode extract grab")
            if rest.startswith("screenshot-region"):
                if "--save-to-file" in rest:
                    return Meaning("Screenshot an area and save it", "Saved in Pictures/Screenshots", "capture",
                                   "camera-photo-symbolic", keywords="capture snip picture")
                return Meaning("Screenshot an area and copy it", "Drag a box, then paste it anywhere", "capture",
                               "camera-photo-symbolic", keywords="capture snip picture clipboard")
            for prefix, (title, sub, cat) in NOCTALIA.items():
                if rest == prefix or rest.startswith(prefix + " ") or rest.startswith(prefix):
                    return Meaning(title, sub, cat, NOCTALIA_ICONS.get(prefix, "emblem-system-symbolic"))
            return Meaning(rest.replace("-", " ").capitalize(), "", "panels", "emblem-system-symbolic")
        known = [
            ("hyprctl kill", Meaning("Force-quit a frozen app", "Then click the app's window. Esc cancels", "system",
                                     "process-stop-symbolic", keywords="kill hang stuck")),
            ("hyprpicker", Meaning("Pick a color from the screen", "The color code is copied for you", "capture",
                                   "color-select-symbolic", keywords="eyedropper color hex")),
            ("window-picker.py", Meaning("Switch windows (list)", "Hold Alt, tap Tab to move down the list", "getting_around",
                                         "view-list-symbolic", keywords="alt tab")),
            ("search.py", Meaning("Search the web", "Try def for definitions, etym for word origins, or ? for every search prefix",
                                  "apps", "system-search-symbolic", keywords="google wikipedia find look up internet")),
            ("shortcuts.py", Meaning("Show all shortcuts", "This window. Press again to close it", "system",
                                     "preferences-desktop-keyboard-shortcuts-symbolic", keywords="help cheat sheet keys")),
            ("offline-dictionary", Meaning("Look up a word", "Offline dictionary", "capture", "accessories-dictionary-symbolic",
                                           keywords="define meaning")),
            ("cursor-fluid-toggle", Meaning("Fluid cursor effect on or off", "", "looks", "input-mouse-symbolic",
                                            keywords="pointer trail mouse")),
            ("missioncenter", Meaning("Open the task manager", "See what's using your CPU and memory", "system",
                                      "utilities-system-monitor-symbolic", keywords="processes")),
            ("hyprbro-peace", Meaning("Peace Out", "", "system", "system-shutdown-symbolic", keywords="shut down restart sleep sign out")),
            ("peace power-key", Meaning("Peace Out", "", "system", "system-shutdown-symbolic", keywords="shut down restart sleep sign out")),
            ("hyprbro-zone now", Meaning("Zone out now", "", "system", "system-lock-screen-symbolic", keywords="screen saver")),
        ]
        for needle, meaning in known:
            if needle in c:
                return meaning
        app = find_app(c)
        if app:
            name = app.get_display_name() or app.get_name()
            generic = app.get_generic_name() or ""
            friendly = {"terminal": "the terminal", "file manager": "the file manager", "web browser": "the web browser",
                        "text editor": "the text editor", "calculator": "the calculator"}
            g = generic.lower().replace(" emulator", "")
            if g in friendly and friendly[g].split()[-1].lower() not in name.lower().split():
                return Meaning(f"Open {friendly[g]}", f"{name}", "apps", gicon=app.get_icon(),
                               keywords=f"launch start {generic} {name}")
            if generic and generic.lower() != name.lower():
                sub = generic
            else:
                sub = app.get_description() or ""
            return Meaning(f"Open {name}", sub, "apps", gicon=app.get_icon(), keywords=f"launch start {generic}")
        exe = os.path.basename(c.split()[0]) if c else "command"
        return Meaning(f"Run {exe}", c, "apps", "system-run-symbolic")


NOCTALIA_ICONS = {
    "panel-toggle launcher /emo": "face-smile-big-symbolic",
    "panel-toggle launcher": "system-search-symbolic",
    "settings-toggle": "emblem-system-symbolic",
    "panel-toggle control-center notifications": "preferences-system-notifications-symbolic",
    "panel-toggle control-center": "network-wireless-symbolic",
    "session lock": "system-lock-screen-symbolic",
    "panel-toggle session": "system-shutdown-symbolic",
    "window-switcher": "view-app-grid-symbolic",
    "panel-toggle clipboard": "edit-paste-symbolic",
    "panel-toggle wallpaper": "preferences-desktop-wallpaper-symbolic",
    "volume-up": "audio-volume-high-symbolic",
    "volume-down": "audio-volume-low-symbolic",
    "volume-mute": "audio-volume-muted-symbolic",
    "mic-mute": "microphone-sensitivity-muted-symbolic",
    "media toggle": "media-playback-start-symbolic",
    "media next": "media-skip-forward-symbolic",
    "media previous": "media-skip-backward-symbolic",
    "brightness-up": "display-brightness-symbolic",
    "brightness-down": "display-brightness-symbolic",
    "screenshot-fullscreen": "camera-photo-symbolic",
}

CATEGORIES = [
    ("start", "Start here", "starred-symbolic",
     "The handful worth learning first"),
    ("apps", "Open apps", "view-app-grid-symbolic",
     "Launch the things you use every day"),
    ("panels", "Menus & panels", "open-menu-symbolic",
     "Pop-up panels: settings, clipboard, notifications"),
    ("windows", "Arrange windows", "focus-windows-symbolic",
     "Close, resize and move windows, or send them elsewhere"),
    ("getting_around", "Get around", "find-location-symbolic",
     "Jump between windows and workspaces"),
    ("screens", "Screens", "video-display-symbolic",
     "For when another monitor is plugged in"),
    ("capture", "Screenshots & tools", "camera-photo-symbolic",
     "Capture the screen, pick colors, zoom in"),
    ("looks", "Looks & effects", "applications-graphics-symbolic",
     "Make it pretty, or make it stop"),
    ("mouse", "Mouse & trackpad", "input-touchpad-symbolic",
     "Swipes and mouse moves. No keyboard needed for the swipes"),
    ("keys", "Special keys", "input-keyboard-symbolic",
     "The volume, brightness and media keys on your keyboard"),
    ("system", "System", "system-shutdown-symbolic",
     "Lock, power off, and fix a stuck app"),
    ("other", "Other", "emblem-system-symbolic", ""),
]

START_HERE = ["super + space", "super + return", "super + q", "super + tab", "alt + tab",
              "super + g", "super + slash", "super + d", "super + l", "super + alt + c"]

GESTURE_ACTIONS = {
    "workspace": ("Switch workspaces", "view-grid-symbolic"),
    "close": ("Close the window", "window-close-symbolic"),
    "fullscreen": ("Fullscreen the window", "view-fullscreen-symbolic"),
    "float": ("Float or tile the window", "focus-windows-symbolic"),
    "move": ("Move the window", "focus-windows-symbolic"),
    "resize": ("Resize the window", "focus-windows-symbolic"),
    "special": ("Show the scratchpad", "view-reveal-symbolic"),
    "dispatcher": ("Run an action", "emblem-system-symbolic"),
}
GESTURE_DIRS = {"up": "↑ up", "down": "↓ down", "left": "← left", "right": "→ right",
                "horizontal": "← → left or right", "vertical": "↑ ↓ up or down"}
DIR_OVERLAP = {"horizontal": {"left", "right", "horizontal"}, "vertical": {"up", "down", "vertical"},
               "left": {"left", "horizontal"}, "right": {"right", "horizontal"},
               "up": {"up", "vertical"}, "down": {"down", "vertical"}}


# --------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------

@dataclass
class Chip:
    """One way to trigger an action: a single bind, or a numbered family (1–3)."""
    entries: list           # raw bind dicts (one, or several for a family)
    family: bool = False
    kind: str = "digit"     # family kind: digit, arrows, hjkl, scroll
    note: str = ""          # memory aid shown under the keys ("Quit" for Q)

    @property
    def key(self):
        return split_combo(self.entries[0]["effective"])[1]

    @property
    def mods(self):
        return split_combo(self.entries[0]["effective"])[0]

    @property
    def key_text(self):
        if self.family and self.kind in ("arrows", "hjkl", "scroll"):
            keys = [split_combo(e["effective"])[1].lower() for e in self.entries]
            if self.kind == "scroll":
                return "Scroll ↑ ↓"
            order = ["left", "right", "up", "down"] if self.kind == "arrows" else ["h", "j", "k", "l"]
            return " ".join(key_label(k) for k in order if k in keys)
        if self.family:
            live = [e for e in self.entries if not e["disabled"]] or self.entries
            digits = [digit_of(split_combo(e["effective"])[1]) for e in live]
            digits = [d for d in digits if d is not None]
            if digits:
                order = sorted(digits, key=lambda d: 10 if d == 0 else d)
                return f"{order[0]}–{order[-1]}"
        # A retired or displaced default is still an editable shortcut.
        return shortcut_label(self.entries[0], self.entries[0]["effective"]) or "No key"

    @property
    def changed(self):
        return any(e["changed"] for e in self.entries)

    @property
    def disabled(self):
        return all(e["disabled"] for e in self.entries)

    @property
    def is_mouse(self):
        key = split_combo(self.entries[0]["original"])[1].lower()
        return key.startswith("mouse")

    def words(self):
        return " + ".join([MOD_LABEL[m] for m in self.mods] + [self.key_text])

    def original_words(self):
        default = default_keys(self.entries[0])
        if not default:
            return "no key"
        mods, _ = split_combo(default)
        if self.family:
            return " + ".join([MOD_LABEL[m] for m in mods] + [self.key_text])
        return " + ".join([MOD_LABEL[m] for m in mods] + [shortcut_label(self.entries[0], default)])


@dataclass
class Row:
    meaning: Meaning
    chips: list = field(default_factory=list)
    gesture: dict = None
    order: int = 0

    def search_text(self):
        parts = [self.meaning.title, self.meaning.subtitle, self.meaning.keywords]
        for c in self.chips:
            parts.append(c.words())
            parts.append(c.note)
            parts.append(" ".join(e["effective"] for e in c.entries))
        if self.gesture:
            parts.append(f"{self.gesture['fingers']} fingers swipe {self.gesture['direction']} trackpad touchpad gesture")
        return " ".join(parts).lower()


def family_title(meaning: Meaning, entries) -> str:
    t = meaning.title
    digits = sorted({digit_of(split_combo(e["original"])[1]) for e in entries} - {None}, key=lambda d: 10 if d == 0 else d)
    rng = f"{digits[0]}–{digits[-1]}" if digits else ""
    if "% visible" in t:
        return "Set how see-through the window is"
    t = re.sub(r"\b\d+\b", rng, t)
    return t


STEP_VALUES = {"m+1": "next", "m-1": "previous", "+1": "next", "-1": "previous", "e+1": "next", "e-1": "previous"}


def family_sig(b):
    """Binds that differ only by which number/arrow/letter you press share a signature."""
    mods, key = split_combo(b["original"])
    k = key.lower()
    args = b.get("args") or []
    if digit_of(key) is not None:
        return ("digit", b.get("action"), tuple(mods), re.sub(r"\d+(\.\d+)?", "#", json.dumps(args, sort_keys=True)))
    a = args[0] if args and isinstance(args[0], dict) else None
    if a is None:
        return None
    dirfield = None
    for f in ("direction", "monitor", "workspace"):
        v = str(a.get(f, "")).lower()
        if v in DIRS or v in STEP_VALUES:
            dirfield = f
    if not dirfield:
        return None
    if k in ("left", "right", "up", "down"):
        kind = "arrows"
    elif k in ("h", "j", "k", "l"):
        kind = "hjkl"
    elif k in ("mouse_up", "mouse_down"):
        kind = "scroll"
    else:
        return None
    rest = {x: y for x, y in a.items() if x != dirfield}
    return (kind, b.get("action"), tuple(mods), dirfield, json.dumps(rest, sort_keys=True))


def direction_family_meaning(entries, describer):
    first = entries[0]
    a = first["args"][0]
    action = first.get("action")
    field_ = next(f for f in ("direction", "monitor", "workspace")
                  if str(a.get(f, "")).lower() in DIRS or str(a.get(f, "")).lower() in STEP_VALUES)
    base = describer.describe(first)
    follow = "" if a.get("follow", True) is not False else " (you stay here)"
    if field_ == "direction":
        title = "Focus the window in that direction" if action == "focus" else "Move the window in that direction"
    elif field_ == "monitor":
        title = "Focus the screen in that direction" if action == "focus" else "Send the window to another screen"
    else:
        title = ("Go to the next or previous workspace" if action == "focus"
                 else f"Send the window to the next or previous workspace{follow}")
    parts = []
    for e in entries:
        key = split_combo(e["original"])[1]
        v = str(e["args"][0].get(field_, "")).lower()
        word = STEP_VALUES.get(v) or DIRS.get(v, v)
        label = key_label(key).replace("Scroll ", "Scroll ")
        if key.lower() in ("left", "right", "up", "down") and word == DIRS.get(key.lower()):
            continue  # an arrow that goes its own way needs no explanation
        parts.append(f"{label} = {word}")
    base.title = title
    base.subtitle = " · ".join(parts)
    return base


def build_rows(data, describer: Describer):
    binds = data.get("binds", [])
    # 1) families: binds that differ only by number, arrow, H/J/K/L or scroll direction
    groups = {}
    for i, b in enumerate(binds):
        sig = family_sig(b)
        if sig:
            groups.setdefault(sig, []).append(i)
    family_of = {}
    for sig, members in groups.items():
        if len(members) > 1:
            for i in members:
                family_of[i] = (sig[0], members)

    rows_by_title = {}
    rows = []
    seen_family = set()
    for i, b in enumerate(binds):
        if i in family_of:
            kind, members = family_of[i]
            members = tuple(members)
            if members in seen_family:
                continue
            seen_family.add(members)
            entries = [binds[j] for j in members]
            if kind == "digit":
                meaning = describer.describe(entries[0])
                meaning.title = family_title(meaning, entries)
                if "see-through" in meaning.title:
                    meaning.subtitle = "1 = 10% (barely there) … 9 = 90% · 0 = solid"
            else:
                meaning = direction_family_meaning(entries, describer)
            chip = Chip(entries, family=True, kind=kind)
        else:
            meaning = describer.describe(b)
            chip = Chip([b])
        if meaning.not_set_up:
            # keep each unset screen bind visible but tucked into one row
            meaning.title = "Screen shortcuts (not set up yet)"
        title_key = (meaning.title, meaning.category)
        row = rows_by_title.get(title_key)
        if not row:
            row = Row(meaning, order=len(rows))
            rows_by_title[title_key] = row
            rows.append(row)
        row.chips.append(chip)

    for g in data.get("gestures", []):
        title, icon = GESTURE_ACTIONS.get(g["action"], (g["action"].capitalize(), "input-touchpad-symbolic"))
        rows.append(Row(Meaning(title, "", "mouse", icon, keywords="swipe gesture touchpad trackpad fingers"),
                        gesture=g, order=len(rows)))
    for r in rows:
        # A second key an edition retired. Its row still has a working one, and + adds another.
        r.chips = [c for c in r.chips if c.changed or c.entries[0]["effective"] or default_keys(c.entries[0])] or r.chips
    # Add trailing comments for gestures as subtitles (e.g. "flick it up into the flames")
    for r in rows:
        if r.gesture:
            trailing, _ = describer.comments(r.gesture)
            if trailing:
                r.meaning.subtitle = trailing[:1].upper() + trailing[1:]
    return rows


# --------------------------------------------------------------------------
# Edition history is a view of the same operation as the spoken commands.
# Only the installed bro knows where snapshots live and how to switch them.
# --------------------------------------------------------------------------

def shortcut_command(action):
    if action not in ("--json", "old", "new"):
        raise ValueError(action)
    return subprocess.run([Path.home() / ".local/bin/bro", "shortcuts", action],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=6 if action == "--json" else 150, check=True).stdout


def shortcut_status():
    try:
        status = json.loads(shortcut_command("--json"))
        if (isinstance(status, dict) and type(status.get("edition")) is int
                and type(status.get("newest")) is int and 1 <= status["edition"] <= status["newest"]
                and isinstance(status.get("map"), str)
                and all(status.get(k) is None or isinstance(status[k], str)
                        for k in ("snapshot", "how_back", "how_forward", "error", "overrides_error"))
                and all(isinstance(status.get(k), list) and all(isinstance(i, dict) for i in status[k])
                        for k in ("moved", "kept_yours", "displaced", "carried", "left_for_you"))
                and all((item.get("line") is None or type(item["line"]) is int)
                        and all(item.get(k) is None or isinstance(item[k], str) for k in ("original", "why", "text"))
                        for item in status["left_for_you"])):
            return status
    except (OSError, subprocess.SubprocessError, ValueError, RecursionError):
        pass
    return None


def switch_target(status):
    if not status or status.get("error") or status.get("overrides_error") or not status.get("snapshot"):
        return ""
    if status.get("how_back") and not status.get("how_forward") and status["edition"] > 1:
        if any(norm(item["from"] or "") != norm(item["to"] or "") for item in status["moved"]):
            return "old"
    if status.get("how_forward") and not status.get("how_back") and status["edition"] < status["newest"]:
        return "new"
    return ""


def switch_shortcuts(status, target):
    """Check that we still have the choice the person accepted. Never retry a write."""
    try:
        if target and target == switch_target(status) and shortcut_status() == status:
            shortcut_command(target)
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


@dataclass
class EditionReport:
    title: str
    summary: str
    details: list = field(default_factory=list)
    target: str = ""
    retry: bool = False
    mismatch: bool = False
    changes: list = field(default_factory=list)


def edition_report(status, live):
    """Keep the history separate from the live keys, particularly when a reload failed."""
    if not status:
        return EditionReport("Couldn’t check for shortcut changes", "The list shows the keys in use.", retry=True)
    edition = status["edition"]
    if edition != live.get("edition") or status["newest"] != live.get("newest_edition"):
        return EditionReport("Your saved shortcuts aren’t in use yet",
                             "Sign out and back in to load them. The list shows what works now.",
                             retry=True, mismatch=True)
    if status.get("error") or status.get("overrides_error"):
        return EditionReport("BrOS couldn’t read your saved shortcuts" if status.get("overrides_error") else
                             "The last shortcut update didn’t finish",
                             "Check your saved shortcuts before switching.",
                             [status.get("overrides_error") or status["error"]], retry=True)

    target = switch_target(status)
    kept = status["kept_yours"] if target == "old" else []
    conflicts = status["displaced"]
    carried = status["carried"]
    left = status["left_for_you"]
    if not (target or conflicts or carried or left):
        return None

    def key(chord):
        return combo_words(chord) if chord else "No key"

    def path(value):
        return value.replace(str(Path.home()) + "/", "~/", 1)

    details, preview, counts, changes = [], "", [], []
    title = "Your shortcut settings"
    if target == "old":
        title = "You’re using the new shortcuts"
        rows = {e["slot"]: e for e in live["binds"] if e.get("slot")}
        moves = status["moved"]
        if status.get("reset_personal"):
            # Put BrOS controls first, then apps, then defaults without a new assignment.
            moves = sorted(moves, key=lambda item: (not item["to"], item.get("family") != "studio"))
        for item in moves:
            before, after = item["from"], item["to"]
            if norm(before or "") == norm(after or ""):
                continue
            changes.append((item["label"], key(before), key(after)))
            row = rows.get(item["slot"])
            if (not preview and row and row.get("live") and not row.get("disabled") and not item["yours"]
                    and before and after and norm(row["effective"]) == norm(after)):
                preview = f'{item["label"]}   {key(before)}  →  {key(after)}'
        if status.get("reset_personal"):
            preview = "Your old shortcuts and additions are saved. Use Alt for apps and Super for BrOS."
        elif preview:
            title = "Your shortcuts moved"
        for item in kept:
            choice = "Turned off" if item["disabled"] else key(item["key"])
            if item["disabled"] and item["from"]:
                choice += f' ({key(item["from"])})'
            details.append(f'Your choice · {item["label"]}   {choice}')
        if not preview and len(kept) == 1:
            item = kept[0]
            if item["disabled"]:
                preview = f'{item["label"]} · You turned this shortcut off. It’s still off.'
            else:
                preview = f'{item["label"]} still uses your shortcut, {key(item["key"])}.'
        elif kept:
            counts.append(f"{len(kept)} personal {'choice' if len(kept) == 1 else 'choices'} kept")
    elif target == "new":
        title = "You’re using your old shortcuts"
        preview = "Your newer shortcuts are saved. You can switch back here."

    if conflicts:
        counts.append(f"{len(conflicts)} key {'conflict' if len(conflicts) == 1 else 'conflicts'}")
        for index, item in enumerate(conflicts):
            owner = item.get("yours") or {}
            name = owner.get("label") or "Another shortcut"
            chord = key(item["chord"])
            now = f'Use {key(item["now"])} instead.' if item.get("now") else "Choose another key."
            details.append(f'{item["label"]} · {chord} → {name}. {now}')
            if index == 0:
                result = f'uses {key(item["now"])}' if item.get("now") else "needs a key"
                preview = f'{chord} → {name}. {item["label"]} {result}.'
    if carried:
        superseded = {item["slot"] for item in carried if item["kind"] == "yours_won"}
        for item in carried:
            if item["kind"] in ("moved", "off") and item.get("slot") in superseded:
                continue
            if item["kind"] == "line":
                text = f'Line {item["line"]} saved in {path(item["file"])}'
            elif item["kind"] == "moved":
                text = f'{item["label"]}   {key(item["from"])}  →  {key(item["to"])}'
            elif item["kind"] == "off":
                text = f'{item["label"]}   {key(item.get("chord"))} turned off'
            else:
                effective = next((b["effective"] for b in live["binds"] if b.get("slot") == item["slot"]
                                  and b.get("live") and not b.get("disabled")), None)
                edit = item["from_binds"]
                choice = key(edit.removeprefix("moved to ")) if edit.startswith("moved to ") else "Turned off"
                text = f'{item["label"]}   {choice} in the file. Current key — {key(effective)}.'
            details.append(f"From binds.lua · {text}")
    if left:
        counts.append("Whole file skipped" if not left[0].get("line") else
                      f"{len(left)} {'line' if len(left) == 1 else 'lines'} skipped")
    if status.get("snapshot") and not (left and (left[0].get("original") or "").startswith(status["snapshot"])):
        details.append(f'Saved copy · {path(status["snapshot"])}')
    if target:
        details.append(f'You can also say “{status["how_back" if target == "old" else "how_forward"]}”.')
    summary = "\n".join(filter(None, [preview, "  ·  ".join(counts)]))
    return EditionReport(title, summary, details, target, changes=changes)


def switch_summary(status, target):
    if status.get("separate_maps"):
        if target == "new":
            text = ("Your new shortcuts will return just as you left them. "
                    "Edits you made to the old map stay with that map.")
        else:
            text = "BrOS restores the old map and keeps your new map for later."
    elif target == "old":
        text = "BrOS restores the old map and saves your current shortcuts so you can switch back here."
    else:
        text = ("If you edited your old shortcuts, those edits will replace the ones on the new set. "
                "BrOS keeps both copies. You can go back here.")
    if status.get("left_for_you"):
        text += " BrOS won’t apply the edits below automatically."
    return text


def read_original(filename):
    """Read only a saved binds.lua. Never dispatch a file handler or evaluate Lua."""
    state_home = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
    root = Path(os.environ.get("HYPRBRO_STATE") or Path(state_home) / "hyprbro") / "shortcuts"
    path = Path(filename)
    snapshot = path.parent.parent
    if (snapshot.parent != root or not snapshot.name.startswith("before-edition-")
            or path != snapshot / "config/binds.lua"):
        raise ValueError("Unexpected shortcut file")

    # Walk within the snapshot by descriptor. Reject links, devices, pipes and oversized files.
    def read_at(folder, name):
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("Expected a regular file")
            limit = 1024 * 1024
            data = stream.read(limit + 1)
            if len(data) > limit:
                raise ValueError("File too large to preview")
            return data

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    folder = os.open(snapshot, flags)
    try:
        manifest = json.loads(read_at(folder, "manifest.json"))
        config = os.open("config", flags, dir_fd=folder)
        try:
            data = read_at(config, "binds.lua")
        finally:
            os.close(config)
    finally:
        os.close(folder)
    if hashlib.sha256(data).hexdigest() != manifest["files"]["config/binds.lua"]:
        raise ValueError("Saved file changed")
    return data.decode().replace("\0", "␀")


def skipped_lines(items):
    for item in items:
        number = item.get("line")
        heading = f"binds.lua  ·  Line {number}" if number else "Entire binds.lua file"
        reason = item.get("why") or ""
        if reason == "not a shortcut; BrOS cannot carry it over":
            reason = "This line doesn’t define a shortcut."
        yield heading, item.get("text") if number else "", reason


class EditionBanner(Gtk.Box):
    """One read at a time. A newer registry dump supersedes every older answer."""

    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, visible=False)
        self.win = win
        self.reading = False
        self.switching = False
        self.pending = None
        self.dialog = None
        self.report = None
        self.dismissed = None
        self.outcome = None
        self.viewer = None

    def refresh(self):
        self.report = None
        self.set_visible(False)
        live = self.win.data
        if not live or self.reading or ("edition" not in live and not self.pending):
            return
        self.reading = True

        def read():
            GLib.idle_add(self._read, live, shortcut_status())

        threading.Thread(target=read, daemon=True).start()

    def _read(self, live, status):
        self.reading = False
        if not self.win.get_application():
            return
        if self.win.data is not live:
            self.refresh()
            return
        try:
            report = edition_report(status, live)
        except (KeyError, TypeError, AttributeError, ValueError):
            report = edition_report(None, live)
        if report and report.retry and not report.mismatch and not self.win.editable:
            # A failed retry is no evidence that it is safe to edit a stale registry.
            report.mismatch = True
            report.summary = "Editing is paused. Check again when BrOS can read your saved shortcuts."
        if self.pending or (report and report.retry):
            self._dismiss_outcome()
        if self.pending:
            target, before, completed = self.pending
            self.pending = None
            reverse = "new" if target == "old" else "old"
            if completed and report and report.target == reverse and live.get("edition") != before:
                self.outcome = Adw.Toast(title=f"You’re using your {target} shortcuts.")
            else:
                self.outcome = Adw.Toast(title="Couldn’t confirm the switch. Check the keys in use.", timeout=7)
            self.win.toasts.add_toast(self.outcome)
            self.win.content.set_sensitive(True)
        self.win.set_editable(not (report and report.mismatch))
        self.report = report
        if report:
            self._draw(status, live)
        self.win.apply_filter()

    @staticmethod
    def _label(text, style=None):
        label = Gtk.Label(label=text, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, hexpand=True)
        if style:
            label.add_css_class(style)
        return label

    def _dismiss_outcome(self):
        if self.outcome:
            self.outcome.dismiss()
            self.outcome = None

    def _original(self, item):
        if self.viewer or self.switching or self.pending:
            return
        self._dismiss_outcome()
        number = item.get("line")
        subtitle = f"Line {number}  ·  Read only" if number else "Read only"
        viewer = Adw.Dialog(title="Saved binds.lua", content_width=700, content_height=500)
        viewer.add_css_class("edition-dialog")
        toolbar = Adw.ToolbarView()
        viewer.set_child(toolbar)
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Saved binds.lua", subtitle=subtitle))
        toolbar.add_top_bar(header)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_bottom=14,
                       margin_start=16, margin_end=16)
        toolbar.set_content(page)
        path = item["original"]
        try:
            text = read_original(path)
        except (OSError, TypeError, KeyError, ValueError, RecursionError):
            page.append(self._label("Couldn’t verify the saved file for preview. Check the copy at this path."))
        else:
            scroll = Gtk.ScrolledWindow(vexpand=True)
            source = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                  left_margin=12, right_margin=12, top_margin=10, bottom_margin=10)
            buffer = source.get_buffer()
            buffer.set_text(text)
            if number and 1 <= number <= buffer.get_line_count():
                _, start = buffer.get_iter_at_line(number - 1)
                end = start.copy()
                end.forward_to_line_end()
                buffer.select_range(start, end)
                source.scroll_to_mark(buffer.get_insert(), 0, True, 0, 0.25)
            scroll.set_child(source)
            page.append(scroll)
        location = self._label(path.replace(str(Path.home()) + "/", "~/", 1), "caption")
        location.set_selectable(True)
        page.append(location)
        self.viewer = viewer
        self.win.editing = True

        def closed(*_):
            if self.viewer is viewer:
                self.viewer = None
                self.win.editing = self.dialog is not None

        viewer.connect("closed", closed)
        viewer.present(self.win)

    def _warning(self, items, compact=False):
        direction = Gtk.Orientation.VERTICAL if compact else Gtk.Orientation.HORIZONTAL
        box = Gtk.Box(orientation=direction, spacing=6)
        box.add_css_class("edition-warning")
        lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for heading, text, reason in skipped_lines(items):
            lines.append(self._label(heading, "heading"))
            if text:
                code = self._label(text, "monospace")
                code.set_selectable(True)
                code.set_focusable(False)
                lines.append(code)
            lines.append(self._label(reason, "caption"))
        snippets = (item.get("text") or "" for item in items)
        if len(items) > 2 or any(len(code) > 120 or "\n" in code for code in snippets):
            scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, min_content_height=156,
                                        hexpand=True, overlay_scrolling=False)
            scroll.set_child(lines)
            box.append(scroll)
        else:
            box.append(lines)
        if items[0].get("original"):
            view = Gtk.Button(label="View saved original", halign=Gtk.Align.START, valign=Gtk.Align.CENTER)
            view.add_css_class("flat")
            view.connect("clicked", lambda *_: self._original(items[0]))
            box.append(view)
        return box

    def _changes(self, changes):
        grid = Gtk.Grid(column_homogeneous=True, column_spacing=12, row_spacing=4)
        grid.add_css_class("edition-grid")
        for y, row in enumerate([("Action", "Old default", "New default"), *changes]):
            for x, text in enumerate(row):
                label = self._label(text)
                label.set_selectable(y > 0)
                if not y:
                    label.add_css_class("heading")
                elif text == "No key":
                    label.add_css_class("dim-label")
                elif x == 2:
                    label.add_css_class("edition-key")
                grid.attach(label, x, y, 1, 1)
        return grid

    def _draw(self, status, live):
        self.win._clear(self)
        if self.dismissed is not None and self.dismissed == live.get("edition") and not self.report.mismatch:
            show = Gtk.Button(label="Show shortcut changes", halign=Gtk.Align.START)
            show.add_css_class("flat")
            show.connect("clicked", lambda *_: self._dismiss(status, live, False))
            self.append(show)
            return

        report = self.report
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        box.add_css_class("edition")
        self.append(box)
        header = Gtk.Box(spacing=10)
        box.append(header)
        icon = Gtk.Image.new_from_icon_name("dialog-warning-symbolic" if report.retry else "input-keyboard-symbolic")
        icon.add_css_class("edition-icon")
        header.append(icon)
        header.append(self._label(report.title, "title-3"))
        if not report.mismatch:
            close = Gtk.Button(icon_name="window-close-symbolic", tooltip_text="Hide shortcut changes")
            close.add_css_class("flat")
            close.add_css_class("circular")
            close.update_property([Gtk.AccessibleProperty.LABEL], ["Hide shortcut changes"])
            close.connect("clicked", lambda *_: self._dismiss(status, live, True))
            header.append(close)
        if report.summary:
            box.append(self._label(report.summary))

        actions = Gtk.Box(spacing=12)
        box.append(actions)
        if status and not report.retry and status["left_for_you"]:
            box.append(self._warning(status["left_for_you"]))
        if report.details or report.changes:
            details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, visible=False)
            if report.changes:
                details.append(self._changes(report.changes))
            for text in report.details:
                detail = self._label(str(text))
                heading, sep, body = str(text).partition(" · ")
                if sep:
                    detail.set_markup(f'<span color="#89f2ee" weight="bold">{GLib.markup_escape_text(heading)}</span>'
                                      f'   {GLib.markup_escape_text(body)}')
                detail.set_selectable(True)
                details.append(detail)
            box.append(details)
            review = Gtk.ToggleButton(label="Show details")
            review.add_css_class("flat")

            def toggle(button):
                details.set_visible(button.get_active())
                button.set_label("Hide details" if button.get_active() else "Show details")

            review.connect("toggled", toggle)
            actions.append(review)
        if report.target or report.retry:
            actions.append(Gtk.Box(hexpand=True))
            if report.retry:
                action = Gtk.Button(label="Check again")
                action.connect("clicked", lambda *_: self.win.load(keep_scroll=True))
            else:
                action = Gtk.Button(label="Use my old shortcuts…" if report.target == "old" else "Use the new shortcuts…")
                action.connect("clicked", lambda *_: self._confirm(status, live, report.target))
            action.add_css_class("edition-action")
            actions.append(action)

    def _dismiss(self, status, live, hide):
        self.dismissed = live["edition"] if hide else None
        self._draw(status, live)
        self.win.apply_filter()
        self.child_focus(Gtk.DirectionType.TAB_FORWARD)

    def _confirm(self, status, live, target):
        if self.win.editing or self.switching or self.pending or self.win.data is not live:
            return
        self._dismiss_outcome()
        old = target == "old"
        dialog = Adw.AlertDialog(
            heading="Use your old shortcuts?" if old else "Use the new shortcuts?",
            body=switch_summary(status, target))
        dialog.add_css_class("edition-dialog")
        dialog.set_prefer_wide_layout(True)
        if status["left_for_you"]:
            dialog.set_extra_child(self._warning(status["left_for_you"], compact=True))
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("switch", "Use my old shortcuts" if old else "Use the new shortcuts")
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.set_response_appearance("switch", Adw.ResponseAppearance.SUGGESTED)
        self.win.editing = True
        self.dialog = dialog

        def respond(_, response):
            if self.dialog is not dialog:
                return
            self.dialog = None
            self.win.editing = False
            if response != "switch" or self.win.data is not live or self.switching or not self.win.get_application():
                return
            self.switching = True
            self.win.set_editable(False)
            self.win.content.set_sensitive(False)
            self.win._clear(self)
            self.append(self._label("Switching shortcuts…", "held-banner"))
            app = self.win.get_application()
            app.hold()

            def run():
                completed = switch_shortcuts(status, target)
                GLib.idle_add(self._switched, app, target, live["edition"], completed)

            # Closing the overlay must not interrupt an approved switch halfway through.
            threading.Thread(target=run, daemon=False).start()

        dialog.connect("response", respond)
        dialog.present(self.win)

    def _switched(self, app, target, before, completed):
        self.switching = False
        if self.win.get_application():
            self.pending = target, before, completed
            self.win.load(keep_scroll=True)
        app.release()


# --------------------------------------------------------------------------
# Widgets
# --------------------------------------------------------------------------

CSS = """
.edition {
  color: #f4f9ff;
  padding: 10px 16px 14px;
  border-radius: 12px;
  border-left: 3px solid #43f1de;
  background-image: linear-gradient(112deg, #10293a, #1c1d39 70%, #29203e);
  box-shadow: inset 0 1px alpha(#87ebff, 0.34), inset 0 -1px alpha(#ae7cf4, 0.4);
}
.edition-grid {
  padding: 10px 12px;
  background: alpha(#020c21, 0.32);
  border-radius: 8px;
}
.edition-grid .heading, .edition-key { color: #89f2ee; }
.edition-warning {
  padding: 9px 12px 6px;
  border-radius: 8px;
  border-left: 2px solid #ffba70;
  background: alpha(#100d20, 0.48);
  color: #fcf7ff;
}
.edition-warning .heading { color: #ffc17d; }
.edition-warning button.flat { color: #89f2ee; padding: 3px 8px; min-height: 22px; }
.edition-warning button.flat:hover { background: alpha(#8ceaff, 0.14); }
.edition-dialog sheet {
  color: #f4f9ff;
  background-image: linear-gradient(120deg, #10293a, #1c1d39 70%, #29203e);
  box-shadow: inset 0 1px alpha(#87ebff, 0.52), inset 0 -1px alpha(#ae7cf4, 0.52);
}
.edition-dialog button.suggested-action { background: #73ede1; color: #062438; }
.edition-dialog button.suggested-action:hover { background: #acfff4; }
.edition-icon { color: #54f5e9; }
.edition button { color: #eaf8ff; }
.edition button.flat:hover, .edition button.flat:checked { background: alpha(#8ceaff, 0.14); }
.edition button.edition-action {
  color: #9cfaf2;
  background: alpha(#43f1de, 0.09);
  box-shadow: inset 0 0 0 1px alpha(#43f1de, 0.55);
  border-radius: 8px;
}
.edition button.edition-action:hover { background: alpha(#43f1de, 0.18); }
.edition button:focus-visible { outline: 2px solid #ffffff; outline-offset: 1px; }
.keycap {
  font-weight: 650;
  font-size: 0.92em;
  padding: 2px 8px;
  min-width: 14px;
  border-radius: 7px;
  background: alpha(@window_fg_color, 0.07);
  border: 1px solid alpha(@window_fg_color, 0.16);
  box-shadow: inset 0 -2px alpha(@window_fg_color, 0.14);
}
.keycap.big { font-size: 1.35em; padding: 6px 14px; border-radius: 10px; box-shadow: inset 0 -3px alpha(@window_fg_color, 0.16); }
.keycap.held { background: alpha(@accent_bg_color, 0.25); border-color: alpha(@accent_color, 0.6); }
.keyplus { opacity: 0.45; font-size: 0.85em; }
.chip { padding: 3px 6px; border-radius: 10px; }
.chip.changed { box-shadow: 0 0 0 2px alpha(@accent_color, 0.65); }
.chip.off { opacity: 0.45; }
.chip.off .keycap { text-decoration: line-through; }
.chip-or { opacity: 0.5; font-size: 0.85em; margin: 0 2px; }
.capture-box {
  border-radius: 16px;
  padding: 18px 18px;
  background: alpha(@accent_bg_color, 0.08);
  border: 2px dashed alpha(@accent_color, 0.45);
}
.capture-box.listening { border-style: solid; border-color: @accent_color; background: alpha(@accent_bg_color, 0.14); }
.capture-box.done { border-style: solid; border-color: alpha(@success_color, 0.8); background: alpha(@success_bg_color, 0.10); }
.hint-card { border-radius: 14px; padding: 14px 16px; background: alpha(@accent_bg_color, 0.10); }
.held-banner { border-radius: 12px; padding: 10px 14px; background: alpha(@accent_bg_color, 0.18); font-weight: 600; }
.notice { border-radius: 10px; padding: 10px 12px; }
.notice.warning { background: alpha(@warning_bg_color, 0.18); }
.notice.ok { background: alpha(@success_bg_color, 0.14); }
.section-desc { opacity: 0.7; }
.navigation-sidebar row { border-radius: 8px; }
.muted { opacity: 0.6; }
.chip-note { font-size: 0.78em; }
.chip-note .note-rest { opacity: 0.6; }
.chip-note .note-letter { color: @accent_color; font-weight: 800; text-decoration: underline; }
.chip-note.big { font-size: 1.3em; margin-top: 4px; }
.chip-note.off { opacity: 0.45; }
.add-alt { opacity: 0.45; }
.add-alt:hover, .add-alt:focus-visible { opacity: 1; }
"""


def keycap(text, big=False, held=False, tooltip=None):
    lbl = Gtk.Label(label=text)
    lbl.add_css_class("keycap")
    if big:
        lbl.add_css_class("big")
    if held:
        lbl.add_css_class("held")
    if tooltip:
        lbl.set_tooltip_text(tooltip)
    return lbl


def keycaps_box(mods, key_text, big=False, held_mods=()):
    box = Gtk.Box(spacing=4 if not big else 8, valign=Gtk.Align.CENTER)
    for i, m in enumerate(mods):
        box.append(keycap(MOD_LABEL[m], big, m in held_mods, MOD_HINT.get(m)))
        plus = Gtk.Label(label="+")
        plus.add_css_class("keyplus")
        box.append(plus)
    if key_text:
        box.append(keycap(key_text, big))
    return box


def gesture_box(g, big=False):
    box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
    icon = Gtk.Image.new_from_icon_name("input-touchpad-symbolic")
    if big:
        icon.set_pixel_size(28)
    box.append(icon)
    box.append(keycap(f"{g['fingers']} fingers", big))
    box.append(keycap(GESTURE_DIRS.get(g["direction"], g["direction"]), big))
    return box


def icon_for(meaning: Meaning, size=20):
    theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
    if meaning.gicon:
        img = Gtk.Image.new_from_gicon(meaning.gicon)
    else:
        name = meaning.icon if meaning.icon and theme.has_icon(meaning.icon) else "emblem-system-symbolic"
        img = Gtk.Image.new_from_icon_name(name)
    img.set_pixel_size(size)
    return img


# --------------------------------------------------------------------------
# The "change a shortcut" dialog
# --------------------------------------------------------------------------

MOD_KEYVALS = {
    Gdk.KEY_Super_L: "SUPER", Gdk.KEY_Super_R: "SUPER", Gdk.KEY_Meta_L: "SUPER", Gdk.KEY_Meta_R: "SUPER",
    Gdk.KEY_Control_L: "CONTROL", Gdk.KEY_Control_R: "CONTROL",
    Gdk.KEY_Alt_L: "ALT", Gdk.KEY_Alt_R: "ALT", Gdk.KEY_ISO_Level3_Shift: "ALT",
    Gdk.KEY_Shift_L: "SHIFT", Gdk.KEY_Shift_R: "SHIFT",
}


def mods_from_state(state):
    mods = set()
    if state & Gdk.ModifierType.SUPER_MASK or state & Gdk.ModifierType.META_MASK:
        mods.add("SUPER")
    if state & Gdk.ModifierType.CONTROL_MASK:
        mods.add("CONTROL")
    if state & Gdk.ModifierType.ALT_MASK:
        mods.add("ALT")
    if state & Gdk.ModifierType.SHIFT_MASK:
        mods.add("SHIFT")
    return mods


def hypr_key_from_event(keycode, keyval):
    """Name of the physical key, ignoring Shift, in Hyprland's spelling."""
    display = Gdk.Display.get_default()
    base = keyval
    try:
        ok, kv, _g, _l, _c = display.translate_key(keycode, Gdk.ModifierType(0), 0)
        if ok:
            base = kv
    except (TypeError, AttributeError):
        pass
    # Number row: bind by physical key like the rest of the config (works on AZERTY too).
    if 10 <= keycode <= 19:
        return f"code:{keycode}"
    name = Gdk.keyval_name(base) or ""
    if name.startswith("KP_"):
        return f"code:{keycode}"  # keypad keys, like the config's code:82 / code:86
    if len(name) == 1:
        return name.upper()
    return name


def guarded(fn):
    """Run a dialog action; if Hyprland can't be reached, say so instead of failing silently."""
    def wrapper(self, *args):
        try:
            if not self.win.editable:
                raise HyprError("Your saved shortcuts aren’t in use yet. Sign out and back in before editing.")
            return fn(self, *args)
        except HyprError as exc:
            self.win.toast(f"Nothing was changed. {exc}", timeout=6)
            self.win.load(keep_scroll=True)
            self.close()
    wrapper.__name__ = fn.__name__
    return wrapper


class EditDialog(Adw.Dialog):
    def __init__(self, win, row: Row, chip: Chip = None, mode="edit", app=None):
        """mode: "edit" an existing shortcut, "alias" = add another key for row's action,
        "app" = new shortcut that opens `app` (a Gio.AppInfo)."""
        super().__init__()
        self.win, self.row, self.mode, self.app = win, row, mode, app
        self.target = chip if mode == "alias" else None
        self.chip = chip if mode == "edit" else None
        chip = self.chip
        self.gesture = row.gesture if (row and mode == "edit") else None
        self.set_title("Change gesture" if self.gesture else
                       {"edit": "Change shortcut", "alias": "Add another shortcut", "app": "New app shortcut"}[mode])
        self.set_content_width(560)
        self.new_mods = set(chip.mods) if chip else set()
        self.new_key = None if not chip else split_combo(chip.entries[0]["effective"])[1]
        self.fixed_key = chip is not None and (chip.family or chip.is_mouse)
        self.is_added = bool(chip and chip.entries[0].get("added"))
        self.redundant = False
        if row:
            self.meaning = row.meaning
        else:
            self.meaning = Meaning(f"Open {app.get_display_name()}", app.get_generic_name() or app.get_description() or "",
                                   "apps", gicon=app.get_icon())
        self.captured = False
        self.listening = False
        self.conflict_choice = "swap"
        self.note_row = None
        self.note_dirty = False      # the user typed in the note box: stop suggesting
        self._setting_note = False

        tv = Adw.ToolbarView()
        header = Adw.HeaderBar()
        tv.add_top_bar(header)
        self.set_child(tv)

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                       margin_top=4, margin_bottom=8, margin_start=24, margin_end=24)
        # Scrolls only if the screen is too short; the buttons stay pinned at the bottom.
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        scroller.set_child(page)
        tv.set_content(scroller)

        # What this does
        top = Gtk.Box(spacing=12)
        top.append(icon_for(self.meaning, 32))
        tbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        t = Gtk.Label(label=self.meaning.title, xalign=0, wrap=True)
        t.add_css_class("title-3")
        tbox.append(t)
        if self.meaning.subtitle:
            s = Gtk.Label(label=self.meaning.subtitle, xalign=0, wrap=True)
            s.add_css_class("dim-label")
            tbox.append(s)
        top.append(tbox)
        page.append(top)

        # status / conflicts: placed right under where you press keys, so a clash is never off-screen
        self.notice = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.notice.add_css_class("notice")
        self.notice.set_visible(False)
        if self.gesture:
            self._build_gesture(page)
            page.append(self.notice)
        else:
            self._build_keys(page)

        # Buttons
        actions = Gtk.Box(spacing=8, margin_top=8, margin_bottom=18, margin_start=24, margin_end=24)
        self.off_btn = Gtk.Button(label="Turn off")
        self.off_btn.set_tooltip_text("Stop this shortcut from doing anything. You can turn it back on here")
        self.off_btn.connect("clicked", self.on_toggle_off)
        actions.append(self.off_btn)
        self.reset_btn = Gtk.Button(label="Restore original")
        self.reset_btn.connect("clicked", self.on_reset)
        actions.append(self.reset_btn)
        spacer = Gtk.Box(hexpand=True)
        actions.append(spacer)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.close())
        self.cancel_btn = cancel
        actions.append(cancel)
        self.save_btn = Gtk.Button(label="Save")
        self.save_btn.add_css_class("suggested-action")
        self.save_btn.connect("clicked", self.on_save)
        actions.append(self.save_btn)
        tv.add_bottom_bar(actions)

        if self.mode != "edit":
            self.off_btn.set_visible(False)
            self.reset_btn.set_visible(False)
            self.save_btn.set_label("Add")
        elif self.is_added:
            self.reset_btn.set_label("Remove")
            self.reset_btn.set_tooltip_text("Delete this shortcut you added")

        self._update_buttons()
        self.connect("closed", self.on_closed)

    # ---- keyboard shortcuts -------------------------------------------
    def _build_keys(self, page):
        chip = self.chip
        cur = Adw.WrapBox(child_spacing=8, line_spacing=6)
        if self.mode == "edit":
            lbl = Gtk.Label(label="Right now:")
            lbl.add_css_class("dim-label")
            cur.append(lbl)
            cur.append(keycaps_box(chip.mods, chip.key_text))
            if chip.changed:
                was = Gtk.Label(label=f"(originally {chip.original_words()})")
                was.add_css_class("dim-label")
                cur.append(was)
            if self.is_added:
                mine = Gtk.Label(label="(you added this one)")
                mine.add_css_class("dim-label")
                cur.append(mine)
            if chip.disabled:
                off = Gtk.Label(label="(turned off)")
                off.add_css_class("dim-label")
                cur.append(off)
            if not self.fixed_key and self.row.meaning.category != "keys":
                more = Gtk.Button(valign=Gtk.Align.CENTER, margin_start=8)
                more.add_css_class("flat")
                more.set_child(Adw.ButtonContent(icon_name="list-add-symbolic", label="Add another instead"))
                more.set_tooltip_text("Keep this shortcut, and add a second one that does the same thing")
                more.connect("clicked", self.on_add_instead)
                cur.append(more)
            page.append(cur)
        elif self.mode == "alias":
            lbl = Gtk.Label(label="Already works with:")
            lbl.add_css_class("dim-label")
            cur.append(lbl)
            for i, c in enumerate(self.row.chips):
                if i:
                    o = Gtk.Label(label="or")
                    o.add_css_class("chip-or")
                    cur.append(o)
                cur.append(keycaps_box(c.mods, c.key_text))
            page.append(cur)
        else:
            lbl = Gtk.Label(label="Choose the keys that will open it.", xalign=0)
            lbl.add_css_class("dim-label")
            page.append(lbl)

        self.capture = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.capture.add_css_class("capture-box")
        self.capture_title = Gtk.Label()
        self.capture_title.add_css_class("heading")
        self.capture_keys = Gtk.Box(halign=Gtk.Align.CENTER, height_request=48)
        self.capture_hint = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        self.capture_hint.add_css_class("dim-label")
        self.capture_note = Gtk.Box(halign=Gtk.Align.CENTER)  # live preview of the memory aid
        keys_and_note = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        keys_and_note.append(self.capture_keys)
        keys_and_note.append(self.capture_note)
        self.capture.append(self.capture_title)
        self.capture.append(keys_and_note)
        self.capture.append(self.capture_hint)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_: self.start_listening())
        self.capture.add_controller(click)
        page.append(self.capture)
        page.append(self.notice)

        # Modifier toggles: an alternative to pressing keys, and the only way for
        # mouse/number-family shortcuts where the key itself stays the same.
        mod_row = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        hold = Gtk.Label(label="Or tap to choose:" if not self.fixed_key else "Keys to hold:")
        hold.add_css_class("dim-label")
        mod_row.append(hold)
        self.mod_buttons = {}
        for m in MOD_ORDER:
            b = Gtk.ToggleButton(label=MOD_LABEL[m], focus_on_click=False)
            b.set_tooltip_text(MOD_HINT[m])
            b.set_active(m in self.new_mods)
            b.connect("toggled", self.on_mod_toggled, m)
            self.mod_buttons[m] = b
            mod_row.append(b)
        if self.fixed_key:
            plus = Gtk.Label(label="+")
            plus.add_css_class("keyplus")
            mod_row.append(plus)
            mod_row.append(keycap(chip.key_text))
        page.append(mod_row)

        if not self.fixed_key:
            # The memory aid: one word for what the letter stands for, shown under the shortcut.
            nl = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            nl.add_css_class("boxed-list")
            self.note_row = Adw.EntryRow()
            self.note_row.add_prefix(Gtk.Image.new_from_icon_name("starred-symbolic"))
            try:
                self.note_row.get_delegate().set_max_length(NOTE_MAX)
            except (AttributeError, TypeError):
                pass
            self._set_note_text(self.chip.note if self.chip else "")
            self.note_row.connect("changed", self._on_note_changed)
            focus = Gtk.EventControllerFocus()
            focus.connect("enter", self._on_note_focus)
            self.note_row.add_controller(focus)
            press = Gtk.GestureClick()  # clicking the box while it already has focus counts too
            press.connect("pressed", self._on_note_focus)
            self.note_row.add_controller(press)
            nl.append(self.note_row)
            page.append(nl)
            self._update_note_title()

        self.key_ctrl = Gtk.EventControllerKey()
        self.key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.key_ctrl.connect("key-pressed", self.on_key_pressed)
        self.key_ctrl.connect("key-released", self.on_key_released)
        self._active_handler = self.win.connect("notify::is-active", self._on_active)
        # Keys go to the dialog (not the window) while an Adw.Dialog is open.
        self.add_controller(self.key_ctrl)
        self.held = set()
        GLib.idle_add(self.start_listening)

    # ---- memory-aid note ---------------------------------------------------
    def note_text(self):
        return self.note_row.get_text().strip()[:NOTE_MAX] if self.note_row else ""

    def _note_id(self):
        return self.chip.entries[0]["id"] if (self.mode == "edit" and self.chip) else None

    def _note_default(self, key):
        """What the note box would say for this key if the user didn't type anything."""
        eid = self._note_id()
        mine = self.win.notes.get(eid, key) if eid else None
        return mine if mine is not None else suggest_note(self.meaning, key)

    def _note_changed(self):
        return bool(self.note_row and self.new_key) and self.note_text() != self._note_default(self.new_key)

    def _set_note_text(self, text):
        self._setting_note = True
        self.note_row.set_text(text or "")
        self._setting_note = False

    def _update_note_title(self):
        if not self.note_row:
            return
        key = self.new_key
        if is_letter(key):
            self.note_row.set_title(f"What does {key.upper()} stand for?  One word to help you remember")
        elif key:
            self.note_row.set_title("A word to help you remember it (optional)")
        else:
            self.note_row.set_title("What does the key stand for? (optional)")

    def _refresh_note_for_key(self):
        """A new key was pressed: suggest a word for it, unless the user already wrote one."""
        if not self.note_row:
            return
        self._update_note_title()
        if not self.note_dirty:
            self._set_note_text(self._note_default(self.new_key) if self.new_key else "")

    def _on_note_changed(self, *_):
        if self._setting_note:
            return
        self.note_dirty = True
        self._render_note_preview()
        self._update_buttons()

    def _note_has_focus(self):
        w = self.get_focus() if self.note_row else None
        while w is not None:
            if w is self.note_row:
                return True
            w = w.get_parent()
        return False

    def _on_note_focus(self, *_):
        """Typing a note: stop recording keys so the letters reach the box."""
        if self.listening:
            self.stop_listening()
            self.held = set()
            self._render_capture()

    def _render_note_preview(self):
        child = self.capture_note.get_first_child()
        if child:
            self.capture_note.remove(child)
        text = self.note_text()
        showing_keys = self.new_key and not (self.listening and (self.held or not self.captured))
        if text and showing_keys:
            self.capture_note.append(note_widget(text, self.new_key, big=True))

    def _store_note(self, eid, key):
        """Save what's in the note box for this shortcut and key. Returns an error message or None."""
        if not self.note_row or not key or not eid:
            return None
        text = self.note_text()
        if text == self._note_default(key):
            return None
        # Matching the suggestion again means "use the suggestion"; anything else (even blank) is theirs.
        return self.win.notes.set(eid, key, None if text == suggest_note(self.meaning, key) else text)

    def _note_words(self, key):
        text = self.note_text()
        if not text:
            return ""
        return f" ({key_label(key)} for {text})" if is_letter(key) else f" ({text})"

    def start_listening(self, *_):
        if self.gesture:
            return False
        if self._note_has_focus():
            self.set_focus(None)  # recording again: take the cursor out of the note box
        self.listening = True
        self.captured = False
        self.held = set()
        try:
            call("capture_begin", 25)
        except HyprError:
            pass
        if not getattr(self, "_renew", None):
            self._renew = GLib.timeout_add_seconds(15, self._renew_capture)
        self._render_capture()
        return False

    def _on_active(self, win, _pspec):
        """Clicked into another app: un-pause shortcuts there. Come back: pause again."""
        if not self.listening:
            return
        try:
            call("capture_begin", 25) if win.is_active() else call("capture_end")
        except HyprError:
            pass
        if not win.is_active():
            self.held = set()
            self._render_capture()

    def _renew_capture(self):
        if self.listening and self.win.is_active():
            try:
                call("capture_begin", 25)
            except HyprError:
                pass
        return True

    def stop_listening(self):
        self.listening = False
        try:
            call("capture_end")
        except HyprError:
            pass

    def _light_mods(self):
        """Light up the Super/Ctrl/Alt/Shift buttons for keys being held right now."""
        for m, b in self.mod_buttons.items():
            if self.listening and self.held:
                on = m in self.held
            else:
                on = m in self.new_mods
            if b.get_active() != on:
                b.handler_block_by_func(self.on_mod_toggled)
                b.set_active(on)
                b.handler_unblock_by_func(self.on_mod_toggled)

    def _render_capture(self):
        self._light_mods()
        child = self.capture_keys.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.capture_keys.remove(child)
            child = nxt
        for cls in ("listening", "done"):
            self.capture.remove_css_class(cls)
        if self.listening and self.held:
            self.capture.add_css_class("listening")
            self.capture_title.set_label("Keep holding, now press a key…" if not self.fixed_key else "Now press any key…")
            self.capture_keys.append(keycaps_box([m for m in MOD_ORDER if m in self.held], "", True, self.held))
            self.capture_hint.set_label("Let go to start over")
        elif self.listening and self.captured:
            self.capture.add_css_class("done")
            self.capture_title.set_label("Got it ✓")
            key_text = self.chip.key_text if self.fixed_key else key_label(self.new_key or "")
            self.capture_keys.append(keycaps_box([m for m in MOD_ORDER if m in self.new_mods], key_text, True))
            verb = "add" if self.mode != "edit" else "save"
            self.capture_hint.set_label(f"Enter to {verb} · press another shortcut to change it · Esc cancels")
        elif self.listening:
            self.capture.add_css_class("listening")
            if True:
                self.capture_title.set_label("Press the new shortcut")
                ph = Gtk.Label(label="⌨")
                ph.add_css_class("title-1")
                ph.add_css_class("muted")
                self.capture_keys.append(ph)
            self.capture_hint.set_label(
                "Hold Super, Ctrl, Alt or Shift, then press a key.\n"
                "Your other shortcuts are paused meanwhile · Esc cancels" if not self.fixed_key else
                "Hold the modifier keys you want and press any key, or use the buttons below. Esc cancels.")
        else:
            if self.captured:
                self.capture.add_css_class("done")
                self.capture_title.set_label("Got it ✓")
            else:
                self.capture_title.set_label("Click here to record a new shortcut")
            key_text = self.chip.key_text if self.fixed_key else key_label(self.new_key or "")
            self.capture_keys.append(keycaps_box([m for m in MOD_ORDER if m in self.new_mods], key_text, True))
            self.capture_hint.set_label("Click to record again" if self.captured else "")
        self._render_note_preview()
        self._check()

    def on_key_pressed(self, ctrl, keyval, keycode, state):
        if DEBUG:
            print("dialog key", Gdk.keyval_name(keyval), keycode, state, "listening", self.listening, flush=True)
        if not self.listening:
            if keyval == Gdk.KEY_Escape:
                self.close()
                return True
            if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and self.save_btn.get_sensitive() \
                    and self.get_focus() not in (self.cancel_btn, self.off_btn, self.reset_btn):
                self.on_save()
                return True
            return False
        mods = mods_from_state(state)
        if keyval in MOD_KEYVALS:
            self.held = mods | {MOD_KEYVALS[keyval]}
            self._render_capture()
            return True
        if not mods and keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if not mods and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self.save_btn.get_sensitive():
                self.on_save()
            return True
        if not mods and keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            return False  # keyboard navigation between buttons
        key = hypr_key_from_event(keycode, keyval)
        self.new_mods = mods
        if not self.fixed_key:
            self.new_key = key
            self._refresh_note_for_key()
        for m, b in self.mod_buttons.items():
            b.handler_block_by_func(self.on_mod_toggled)
            b.set_active(m in self.new_mods)
            b.handler_unblock_by_func(self.on_mod_toggled)
        self.captured = True
        self.held = set()
        self._render_capture()
        return True

    def on_key_released(self, ctrl, keyval, keycode, state):
        if self.listening and keyval in MOD_KEYVALS and self.held:
            self.held = mods_from_state(state) - {MOD_KEYVALS[keyval]}
            self._render_capture()

    def on_mod_toggled(self, btn, mod):
        if btn.get_active():
            self.new_mods.add(mod)
        else:
            self.new_mods.discard(mod)
        self.captured = True
        self._render_capture()

    # ---- gestures ---------------------------------------------------------
    def _build_gesture(self, page):
        g = self.gesture
        cur = Gtk.Box(spacing=8)
        lbl = Gtk.Label(label="Right now:")
        lbl.add_css_class("dim-label")
        cur.append(lbl)
        cur.append(gesture_box(g))
        page.append(cur)
        self.g_fingers = g["fingers"]
        self.g_dir = g["direction"]

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.add_css_class("capture-box")
        lab = Gtk.Label(label="How many fingers?")
        lab.add_css_class("heading")
        box.append(lab)
        fingers = Adw.ToggleGroup(halign=Gtk.Align.CENTER)
        for n in (3, 4):
            fingers.add(Adw.Toggle(label=f"{n} fingers", name=str(n)))
        fingers.set_active_name(str(g["fingers"]))
        fingers.connect("notify::active-name", lambda tg, _p: self._set_g(fingers=int(tg.get_active_name())))
        box.append(fingers)
        lab2 = Gtk.Label(label="Which way do you swipe?")
        lab2.add_css_class("heading")
        box.append(lab2)
        dirs = Adw.ToggleGroup(halign=Gtk.Align.CENTER)
        for d in ("up", "down", "left", "right", "horizontal", "vertical"):
            label = {"horizontal": "← →", "vertical": "↑ ↓"}.get(d, GESTURE_DIRS[d].split()[0])
            t = Adw.Toggle(label=label, name=d, tooltip=GESTURE_DIRS[d])
            dirs.add(t)
        dirs.set_active_name(g["direction"])
        dirs.connect("notify::active-name", lambda tg, _p: self._set_g(direction=tg.get_active_name()))
        box.append(dirs)
        self.g_preview = Gtk.Box(halign=Gtk.Align.CENTER)
        box.append(self.g_preview)
        page.append(box)
        GLib.idle_add(self._check)

    def _set_g(self, fingers=None, direction=None):
        if fingers:
            self.g_fingers = fingers
        if direction:
            self.g_dir = direction
        self._check()

    # ---- validation -----------------------------------------------------
    def proposed(self):
        """[(entry_id, new_combo)] for the current choice."""
        if self.mode != "edit":
            return [("__new__", join_combo(self.new_mods, self.new_key))] if self.new_key else []
        if not self.chip:
            return []
        out = []
        for e in self.chip.entries:
            key = split_combo(e["effective"])[1] if self.fixed_key else (self.new_key or "")
            out.append((e["id"], join_combo(self.new_mods, key)))
        return out

    def _clear_notice(self):
        child = self.notice.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.notice.remove(child)
            child = nxt
        self.notice.remove_css_class("warning")
        self.notice.remove_css_class("ok")

    def _check(self):
        self._clear_notice()
        self.conflicts = []
        if self.gesture:
            child = self.g_preview.get_first_child()
            if child:
                self.g_preview.remove(child)
            self.g_preview.append(gesture_box({"fingers": self.g_fingers, "direction": self.g_dir}, big=True))
            for r in self.win.rows:
                g = r.gesture
                if g and g is not self.gesture and not g["disabled"] and g["fingers"] == self.g_fingers \
                        and self.g_dir in DIR_OVERLAP.get(g["direction"], {g["direction"]}):
                    self.conflicts.append(r)
            if self.conflicts:
                self._warn(f"{self.g_fingers} fingers {GESTURE_DIRS.get(self.g_dir, self.g_dir)} already does "
                           f"“{self.conflicts[0].meaning.title}”. Saving turns that gesture off.")
            self._update_buttons()
            return False

        prop = self.proposed()
        if not prop or not prop[0][1] or (not self.fixed_key and not self.new_key):
            self._update_buttons()
            return False
        mine = {e["id"] for e in self.chip.entries} if self.chip else set()
        self.redundant = False
        used = {}
        for r in self.win.rows:
            for c in r.chips:
                for e in c.entries:
                    if e["id"] not in mine and not e["disabled"]:
                        used.setdefault(norm(e["effective"]), []).append((r, c, e))
        for eid, combo in prop:
            for hit in used.get(norm(combo), []):
                self.conflicts.append(hit)
        mods, key = split_combo(prop[0][1])
        if self.conflicts and self.mode != "edit" and any(
                hit[0] is self.row or hit[0].meaning.title == self.meaning.title for hit in self.conflicts):
            self.redundant = True
            self.notice.add_css_class("ok")
            self.notice.append(Gtk.Label(label=f"{combo_words(prop[0][1])} already does this, so there's nothing to add.",
                                         xalign=0, wrap=True))
            self.notice.set_visible(True)
        elif self.conflicts:
            r, c, e = self.conflicts[0]
            self.notice.add_css_class("warning")
            title = Gtk.Label(xalign=0, wrap=True, use_markup=True)
            title.set_markup(f"<b>{GLib.markup_escape_text(combo_words(e['effective']))}</b> already does "
                             f"“{GLib.markup_escape_text(r.meaning.title)}”.")
            self.notice.append(title)
            old = self.chip.entries[0]["effective"] if self.chip else ""
            can_swap = (self.mode == "edit" and len(self.conflicts) == 1 and len(prop) == 1
                        and norm(old) != norm(prop[0][1]) and not self.chip.disabled
                        and not self.conflicts[0][1].family)
            if can_swap:
                swap = Gtk.CheckButton(label=f"Swap them: “{r.meaning.title}” moves to {combo_words(old)}")
                take = Gtk.CheckButton(label=f"Take it over: “{r.meaning.title}” gets turned off", group=swap)
                (swap if self.conflict_choice == "swap" else take).set_active(True)
                swap.connect("toggled", lambda b: b.get_active() and setattr(self, "conflict_choice", "swap"))
                take.connect("toggled", lambda b: b.get_active() and setattr(self, "conflict_choice", "take"))
                self.notice.append(swap)
                self.notice.append(take)
            else:
                self.conflict_choice = "take"
                more = Gtk.Label(label="Saving will turn the other shortcut(s) off. You can turn them back on any time.",
                                 xalign=0, wrap=True)
                self.notice.append(more)
            self.notice.set_visible(True)
        elif not mods and not key.lower().startswith(("xf86", "print", "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "mouse")):
            self._warn("Without Super, Ctrl or Alt, this key will stop typing normally in your apps. "
                       "Most people hold Super (the Windows-logo key) for their own shortcuts.")
        elif self.captured:
            self.notice.add_css_class("ok")
            self.notice.append(Gtk.Label(label="That one's free. Nothing else uses it.", xalign=0))
            self.notice.set_visible(True)
        self._update_buttons()
        return False

    def _warn(self, text):
        self.notice.add_css_class("warning")
        self.notice.append(Gtk.Label(label=text, xalign=0, wrap=True))
        self.notice.set_visible(True)

    def _update_buttons(self):
        if self.gesture:
            g = self.gesture
            same = self.g_fingers == g["fingers"] and self.g_dir == g["direction"]
            self.save_btn.set_sensitive(not same or g["disabled"])
            self.off_btn.set_label("Turn back on" if g["disabled"] else "Turn off")
            self.reset_btn.set_sensitive(g["changed"] or g["disabled"])
            return
        prop = self.proposed()
        if self.mode != "edit":
            self.save_btn.set_sensitive(bool(prop) and not self.redundant)
            return
        current = [(e["id"], e["effective"]) for e in self.chip.entries]
        unchanged = all(norm(a[1]) == norm(b[1]) for a, b in zip(prop, current))
        valid = bool(prop) and (self.fixed_key or bool(self.new_key))
        self.save_btn.set_sensitive(valid and (not unchanged or self.chip.disabled or self._note_changed()))
        self.off_btn.set_label("Turn back on" if self.chip.disabled else "Turn off")
        self.reset_btn.set_sensitive(self.is_added or self.chip.changed or self.chip.disabled)

    # ---- actions --------------------------------------------------------
    @guarded
    def on_save(self, *_):
        if self.gesture:
            for r in self.conflicts:
                call("set_gesture", r.gesture["id"], r.gesture["fingers"], r.gesture["direction"], True)
            res = call("set_gesture", self.gesture["id"], self.g_fingers, self.g_dir, False)
            self.win.after_change(res, f"Swipe {self.g_fingers} fingers {GESTURE_DIRS[self.g_dir]} now: {self.row.meaning.title}",
                                  undo=self._gesture_undo(), reload=True)
            self.close()
            return
        prop = self.proposed()
        if self.mode != "edit":
            self._save_new(prop[0][1])
            return
        current = [e["effective"] for e in self.chip.entries]
        if not self.chip.disabled and all(norm(a[1]) == norm(b) for a, b in zip(prop, current)):
            self._save_note_only()
            return
        undo = self.win.snapshot([e for e in self.chip.entries] + [hit[2] for hit in self.conflicts])
        changes = list(prop)
        disable = []
        if self.conflicts:
            old = self.chip.entries[0]["effective"]
            can_swap = (len(self.conflicts) == 1 and len(prop) == 1 and norm(old) != norm(prop[0][1])
                        and not self.chip.disabled and not self.conflicts[0][1].family)
            if self.conflict_choice == "swap" and can_swap:
                changes.append((self.conflicts[0][2]["id"], old))
            else:
                disable = [hit[2]["id"] for hit in self.conflicts]
        # Apply the change first; only turn other shortcuts off once it has worked.
        res = call("set_many", changes)
        note_err = None
        if res.get("ok"):
            for eid in disable:
                call("disable", eid)
            if not self.fixed_key:
                note_err = self._store_note(self._note_id(), self.new_key)
        words = combo_words(prop[0][1]) if not self.chip.family else \
            " + ".join([MOD_LABEL[m] for m in MOD_ORDER if m in self.new_mods] + [self.chip.key_text])
        aid = "" if self.fixed_key else self._note_words(self.new_key)
        self.win.after_change(res, note_err or f"Saved. Try it now: {words}{aid}", undo=undo)
        self.close()

    def _save_note_only(self):
        eid, key = self._note_id(), self.new_key
        before = self.win.notes.get(eid, key)
        err = self._store_note(eid, key)
        text = self.note_text()
        if err:
            msg = err
        elif not text:
            msg = f"Memory aid removed from {self.chip.words()}"
        else:
            msg = f"Memory aid saved: {self.chip.words()}{self._note_words(key)}"

        def undo():
            e = self.win.notes.set(eid, key, before)
            return {"ok": e is None, "message": e}
        self.win.after_change({"ok": err is None, "message": err}, msg, undo=undo)
        self.close()

    def _save_new(self, combo):
        taken = [hit[2]["id"] for hit in self.conflicts]
        if self.mode == "alias":
            res = call("add_alias", self.target.entries[0]["id"], combo)
        else:
            res = call("add_app", combo, self.app.get_id(), self.app.get_display_name())
        if res.get("ok"):
            for eid in taken:
                call("disable", eid)
        uid = res.get("uid")
        note_err = self._store_note(uid, self.new_key) if res.get("ok") else None

        def undo():
            r = call("remove_added", uid) if uid else {"ok": False, "message": "There was nothing to undo"}
            for eid in taken:
                call("enable", eid)
            return r
        self.win.after_change(res, note_err or f"Added. Try it now: {combo_words(combo)}{self._note_words(self.new_key)}",
                              undo=undo)
        self.close()

    def on_add_instead(self, *_):
        row, chip = self.row, self.chip
        self.close()
        GLib.idle_add(lambda: self.win.add_alias(row, chip) and False)

    def _gesture_undo(self):
        g = dict(self.gesture)
        others = [dict(r.gesture) for r in self.conflicts]

        def undo():
            for o in others + [g]:
                call("set_gesture", o["id"], o["fingers"], o["direction"], o["disabled"])
            return {"ok": True, "message": "Undone"}
        return undo

    @guarded
    def on_toggle_off(self, *_):
        if self.gesture:
            g = self.gesture
            res = call("set_gesture", g["id"], g["fingers"], g["direction"], not g["disabled"])
            self.win.after_change(res, "Gesture turned back on" if g["disabled"] else "Gesture turned off",
                                  undo=self._gesture_undo(), reload=True)
            self.close()
            return
        if self.chip.disabled:
            hits = self.win.conflicts_for([e["effective"] for e in self.chip.entries],
                                          {e["id"] for e in self.chip.entries})
            undo = self.win.snapshot(list(self.chip.entries) + [h[2] for h in hits])
            for e in self.chip.entries:
                res = call("enable", e["id"])
            msg = f"Turned back on: {self.chip.words()}"
            if res.get("ok") and hits:
                for h in hits:
                    call("disable", h[2]["id"])
                msg += f". “{hits[0][0].meaning.title}” used the same keys, so it's off now"
            self.win.after_change(res, msg, undo=undo)
            self.close()
            return
        undo = self.win.snapshot(self.chip.entries)
        for e in self.chip.entries:
            res = call("disable", e["id"])
        msg = f"Turned off. {self.chip.words()} now does nothing"
        self.win.after_change(res, msg, undo=undo)
        self.close()

    @guarded
    def on_reset(self, *_):
        if self.gesture:
            g = self.gesture
            res = call("set_gesture", g["id"], g["original"]["fingers"], g["original"]["direction"], False)
            self.win.after_change(res, "Gesture restored", undo=self._gesture_undo(), reload=True)
            self.close()
            return
        if self.is_added:
            e = self.chip.entries[0]
            res = call("remove_added", e["uid"])

            def undo():
                if e.get("kind") == "alias":
                    r = call("add_alias", e["target"], e["effective"])
                else:
                    r = call("add_app", e["effective"], e.get("command") or "", e.get("name") or "")
                if r.get("ok") and e["disabled"] and r.get("uid"):
                    call("disable", r["uid"])
                if r.get("ok") and r.get("uid"):
                    self.win.notes.copy(e["uid"], r["uid"])
                return r
            self.win.after_change(res, f"Removed {self.chip.words()}", undo=undo)
            self.close()
            return
        undo = self.win.snapshot(self.chip.entries)
        res = restore_if_free(self.chip.entries)
        if occupied := res.get("occupied"):
            title = self.win.describer.describe(occupied).title
            # Let the person read this before recording another key. Preserve any
            # separate swap or takeover warning for a shortcut they already typed.
            if self.listening:
                self.stop_listening()
            self._render_capture()
            if not self.conflicts:
                self._clear_notice()
            self._warn(f'{combo_words(occupied["effective"])} already belongs to “{title}”. '
                       'Nothing changed. Choose another key here, or edit that shortcut first.')
            return
        self.win.after_change(res, f"Restored: {self.chip.original_words()}", undo=undo)
        self.close()

    def on_closed(self, *_):
        if not self.gesture:
            if self.listening:
                self.stop_listening()
            try:
                call("capture_end")
            except HyprError:
                pass
            if getattr(self, "_renew", None):
                GLib.source_remove(self._renew)
                self._renew = None
            if getattr(self, "_active_handler", None):
                self.win.disconnect(self._active_handler)
                self._active_handler = None
        self.win.editing = False


class AppChooser(Adw.Dialog):
    """Pick any installed app, then choose keys for it."""

    def __init__(self, win):
        super().__init__(title="Pick an app", content_width=480, content_height=600)
        self.win = win
        self.picked = False
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        self.set_child(tv)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      margin_top=6, margin_bottom=16, margin_start=16, margin_end=16)
        tv.set_content(box)
        self.search = Gtk.SearchEntry(placeholder_text="Search your apps")
        box.append(self.search)
        scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.add_css_class("boxed-list")
        scroll.set_child(self.list)
        box.append(scroll)

        apps = [a for a in Gio.AppInfo.get_all() if a.should_show() and a.get_id()]
        apps.sort(key=lambda a: (a.get_display_name() or "").lower())
        for a in apps:
            row = Adw.ActionRow(title=GLib.markup_escape_text(a.get_display_name() or a.get_id()),
                                subtitle=GLib.markup_escape_text(a.get_generic_name() or ""), activatable=True)
            img = Gtk.Image.new_from_gicon(a.get_icon()) if a.get_icon() else \
                Gtk.Image.new_from_icon_name("application-x-executable-symbolic")
            img.set_pixel_size(32)
            row.add_prefix(img)
            row.app = a
            row.haystack = " ".join(filter(None, [a.get_display_name(), a.get_generic_name(), a.get_id(),
                                                  " ".join(a.get_keywords() or [])])).lower()
            self.list.append(row)
        self.list.set_filter_func(self._filter)
        self.list.connect("row-activated", lambda _l, row: self.pick(row.app))
        self.search.connect("search-changed", lambda *_: self.list.invalidate_filter())
        self.search.connect("activate", self._pick_first)
        self.connect("closed", self._closed)
        GLib.idle_add(lambda: self.search.grab_focus() and False)

    def _filter(self, row):
        q = self.search.get_text().strip().lower()
        return all(w in row.haystack for w in q.split())

    def _pick_first(self, *_):
        i = 0
        while (row := self.list.get_row_at_index(i)) is not None:
            if self._filter(row):
                self.pick(row.app)
                return
            i += 1

    def pick(self, app):
        self.picked = True
        self.close()
        win = self.win

        def open_editor():
            win.editing = True
            EditDialog(win, None, None, mode="app", app=app).present(win)
            return False
        GLib.idle_add(open_editor)

    def _closed(self, *_):
        if not self.picked:
            self.win.editing = False


# --------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------

class ShortcutsWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Shortcuts")
        self.set_default_size(1180, 820)
        self.describer = Describer()
        self.notes = NoteStore()
        self.data = None
        self.editions = EditionBanner(self)
        self.edit_generation = 0
        self.editable = True
        self.rows = []
        self.editing = False
        self.held = set()
        self.section_widgets = {}

        self.toasts = Adw.ToastOverlay()
        tv = Adw.ToolbarView()
        self.toasts.set_child(tv)
        self.set_content(self.toasts)

        header = Adw.HeaderBar()
        title = Adw.WindowTitle(title="Your shortcuts", subtitle="Live from Hyprland")
        header.set_title_widget(title)
        self.search = Gtk.SearchEntry(placeholder_text="What do you want to do?  e.g. screenshot, close, volume",
                                      width_chars=44)
        self.search.connect("search-changed", lambda *_: self.apply_filter())
        self.search.connect("stop-search", lambda *_: self.close())
        header.pack_start(self.search)
        help_btn = Gtk.MenuButton(icon_name="help-about-symbolic", tooltip_text="About this window")
        pop = Gtk.Popover()
        pl = Gtk.Label(wrap=True, max_width_chars=42, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12,
                       label="The list shows what your keyboard does right now. Click a shortcut to change it "
                             "or restore its default.\n\n"
                             "Your changes are saved in ~/.config/hypr/config/shortcuts-overrides.lua.\n\n"
                             "Your memory-aid words live in ~/.config/hypr/config/shortcuts-notes.json.")
        pop.set_child(pl)
        self.help_popover = pop
        help_btn.set_popover(pop)
        header.pack_end(help_btn)
        tv.add_top_bar(header)

        body = Gtk.Box()
        tv.set_content(body)

        # Sidebar
        side_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, width_request=230)
        self.sidebar = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.sidebar.add_css_class("navigation-sidebar")
        self.sidebar.connect("row-activated", self.on_side)
        side_scroll.set_child(self.sidebar)
        body.append(side_scroll)
        body.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        # Content
        self.scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        clamp = Adw.Clamp(maximum_size=860, tightening_threshold=600)
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=26,
                               margin_top=18, margin_bottom=40, margin_start=24, margin_end=24)
        clamp.set_child(self.content)
        self.scroll.set_child(clamp)
        body.append(self.scroll)

        # Key handling: Esc closes; holding modifiers previews what they do.
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key_pressed)
        keys.connect("key-released", self.on_key_released)
        self.add_controller(keys)
        self.search.set_key_capture_widget(self)

        self.connect("notify::is-active", self.on_active_changed)
        self.load()
        listen_for_reloads(self.on_reload)
        # Test hook: HYPR_SHORTCUTS_OPEN="Close the window" opens that row's editor.
        target = os.environ.get("HYPR_SHORTCUTS_OPEN")
        if target:
            GLib.timeout_add(int(os.environ.get("HYPR_SHORTCUTS_OPEN_DELAY", "500")), self._open_for_test, target)
        scroll_to = os.environ.get("HYPR_SHORTCUTS_SECTION")
        if scroll_to:
            GLib.timeout_add(400, self._section_for_test, scroll_to)

    def _open_for_test(self, title):
        act = os.environ.get("HYPR_SHORTCUTS_ACT")  # test hook: run a dialog button after opening
        if act:
            def press():
                dlg = getattr(self, "_last_dialog", None)
                if dlg:
                    {"toggle": dlg.on_toggle_off, "reset": dlg.on_reset}[act]()
                return False
            GLib.timeout_add(900, press)
        if title == "chooser":
            self.add_app()
            return False
        if title.startswith("app:"):
            app = Gio.DesktopAppInfo.new(title[4:])
            self.editing = True
            EditDialog(self, None, None, mode="app", app=app).present(self)
            return False
        if title.startswith("gesture:"):
            for r in self.rows:
                if r.gesture and r.meaning.title == title[8:]:
                    self.edit(r, None)
                    break
            return False
        if title.startswith("alias:"):
            for r in self.rows:
                if r.meaning.title == title[6:]:
                    self.add_alias(r)
                    break
            return False
        for r in self.rows:
            if r.meaning.title == title:
                self.edit(r, r.chips[0] if r.chips else None)
                break
        return False

    def _section_for_test(self, cid):
        i = 0
        while (srow := self.sidebar.get_row_at_index(i)) is not None:
            if srow.cid == cid:
                self.sidebar.select_row(srow)
                self.on_side(self.sidebar, srow)
            i += 1
        return False

    # ---- data -------------------------------------------------------------
    def load(self, keep_scroll=False):
        pos = self.scroll.get_vadjustment().get_value() if keep_scroll else 0
        try:
            data = repl("if not HyprShortcuts then return '{\"missing\":true}' end return HyprShortcuts.dump()")
        except HyprError as exc:
            self.show_problem(f"Couldn't read your shortcuts from Hyprland.\n\n{exc}")
            return
        if data.get("missing"):
            self.show_problem("The shortcuts helper isn't loaded.\n\nMake sure hyprland.lua starts with "
                              "require(\"config.shortcuts\"), then reload Hyprland.")
            return
        if self.data and self.data.get("edition") != data.get("edition"):
            self.editions._dismiss_outcome()
            self.edit_generation += 1
        self.data = data
        self.editions.refresh()
        self.notes.adopt_legacy(data.get("binds", []))
        self.rows = build_rows(data, self.describer)
        for r in self.rows:
            for c in r.chips:
                c.note = self.note_for(r.meaning, c)
        self.render()
        if keep_scroll:
            GLib.idle_add(lambda: self.scroll.get_vadjustment().set_value(pos) and False)

    def on_reload(self):
        if not self.get_application() or self.editions.switching:
            return False
        if self.editions.viewer:
            viewer, self.editions.viewer = self.editions.viewer, None
            viewer.force_close()
            self.editing = False
        if self.editions.dialog:
            dialog, self.editions.dialog = self.editions.dialog, None
            self.editing = False
            dialog.force_close()
        if not self.editing:
            self.load(keep_scroll=True)
        return False

    def show_problem(self, text):
        self.data = None
        self.edit_generation += 1
        self.editions.pending = None
        self.editions._dismiss_outcome()
        self.content.set_sensitive(True)
        self._clear(self.content)
        self.sidebar.remove_all()
        status = Adw.StatusPage(icon_name="dialog-warning-symbolic", title="Something's not hooked up", description=text)
        retry = Gtk.Button(label="Check again", halign=Gtk.Align.CENTER)
        retry.connect("clicked", lambda *_: self.load())
        status.set_child(retry)
        self.content.append(status)

    def set_editable(self, editable):
        # An edit in the live registry would write its old edition over the saved one.
        if self.editable and not editable:
            self.edit_generation += 1
        self.editable = editable
        for group, _ in self.section_widgets.values():
            group.set_sensitive(editable)

    @staticmethod
    def _clear(box):
        child = box.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

    def note_for(self, meaning, chip):
        """The memory aid under a shortcut: the user's own, else a suggestion."""
        if chip.family or chip.is_mouse or meaning.not_set_up:
            return ""
        mine = self.notes.get(chip.entries[0]["id"], chip.key)
        return mine if mine is not None else suggest_note(meaning, chip.key)

    def conflicts_for(self, combos, exclude_ids):
        """Enabled shortcuts (other than exclude_ids) already using any of these combos."""
        want = {norm(c) for c in combos}
        hits = []
        for r in self.rows:
            for c in r.chips:
                for e in c.entries:
                    if e["id"] not in exclude_ids and not e["disabled"] and norm(e["effective"]) in want:
                        hits.append((r, c, e))
        return hits

    def on_active_changed(self, *_):
        if not self.is_active() and self.held:
            self.held = set()
            self.apply_filter()

    def snapshot(self, entries):
        saved = [(e["id"], e["effective"], e["disabled"]) for e in entries]

        def undo():
            res = call("set_many", [(i, k) for i, k, _d in saved])
            for i, _k, d in saved:
                if d:
                    call("disable", i)
            return res
        return undo

    def after_change(self, res, message, undo=None, reload=False):
        if not res.get("ok"):
            self.toast(f"That didn't work: {res.get('message')}", timeout=6)
            self.load(keep_scroll=True)
            return
        if reload:
            subprocess.Popen(["hyprctl", "reload", "config-only"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            self.load(keep_scroll=True)
        toast = Adw.Toast(title=message, timeout=6)
        if undo:
            toast.set_button_label("Undo")

            generation = self.edit_generation

            def do_undo(*_):
                if generation != self.edit_generation or not self.editable:
                    self.toast("Your shortcut set changed. Check your current keys before editing.")
                    return
                try:
                    r = undo()
                except HyprError as exc:
                    r = {"ok": False, "message": str(exc)}
                if reload:
                    subprocess.Popen(["hyprctl", "reload", "config-only"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                else:
                    self.load(keep_scroll=True)
                self.toast("Undone. Back the way it was" if r.get("ok") else f"Couldn't undo: {r.get('message')}")
            toast.connect("button-clicked", do_undo)
        self.toasts.add_toast(toast)

    def toast(self, text, timeout=4):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=timeout))

    # ---- rendering ----------------------------------------------------------
    def render(self):
        self._clear(self.content)
        self.sidebar.remove_all()
        self.section_widgets = {}
        self.row_widgets = []

        intro = Gtk.Box(spacing=14)
        intro.add_css_class("hint-card")
        intro.append(icon_for(Meaning("", icon="preferences-desktop-keyboard-shortcuts-symbolic"), 36))
        it = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        h = Gtk.Label(xalign=0, wrap=True, use_markup=True)
        h.set_markup("<b>Everything your keyboard and trackpad can do</b>")
        it.append(h)
        line = Gtk.Box(spacing=6)
        line.append(keycap("Super", tooltip=MOD_HINT["SUPER"]))
        sl = Gtk.Label(label="is the key with the Windows logo, next to Alt.", xalign=0, wrap=True)
        line.append(sl)
        it.append(line)
        tips = Gtk.Label(xalign=0, wrap=True,
                         label="Click any shortcut to change it. Changes work right away. Use Undo to reverse the last edit. "
                               "Tip: hold Super, Alt or Ctrl to see what each one does.")
        tips.add_css_class("dim-label")
        it.append(tips)
        aid = Gtk.Box(spacing=10)
        sample = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        sample.append(keycaps_box(["SUPER"], "Q"))
        sample.append(note_widget("Quit", "q"))
        aid.append(sample)
        al = Gtk.Label(xalign=0, wrap=True, hexpand=True,
                       label="The small words under keys are memory aids, like Q for Quit. "
                             "Write your own whenever you change a shortcut.")
        al.add_css_class("dim-label")
        aid.append(al)
        it.append(aid)
        intro.append(it)
        self.content.append(self.editions)
        self.content.append(intro)
        self.intro = intro

        self.held_banner = Gtk.Label(xalign=0)
        self.held_banner.add_css_class("held-banner")
        self.held_banner.set_visible(False)
        self.content.append(self.held_banner)

        problems = [e for e in self.data.get("errors", [])] + \
                   [b["error"] for b in self.data.get("binds", []) if b.get("error")]
        if problems:
            warn = Adw.Banner(title=problems[0], revealed=True)
            self.content.append(warn)

        self.empty = Adw.StatusPage(icon_name="system-search-symbolic", title="Nothing matches",
                                    description="Try a different word, like “window”, “sound” or “screenshot”.")
        self.empty.set_visible(False)
        self.content.append(self.empty)

        start_rows = [r for r in self.rows if any(norm(e["original"]) in START_HERE for c in r.chips for e in c.entries)]
        start_rows.sort(key=lambda r: min((START_HERE.index(norm(e["original"])) for c in r.chips for e in c.entries
                                           if norm(e["original"]) in START_HERE), default=99))
        for cid, name, icon, desc in CATEGORIES:
            rows = start_rows if cid == "start" else [r for r in self.rows if r.meaning.category == cid]
            if not rows:
                continue
            if cid == "mouse":
                rows = sorted(rows, key=lambda r: (r.gesture is None, r.order))
            self._section(cid, name, icon, desc, rows)
        first = self.sidebar.get_row_at_index(0)
        if first:
            self.sidebar.select_row(first)
        self.apply_filter()

    def _section(self, cid, name, icon, desc, rows):
        group = Adw.PreferencesGroup(title=GLib.markup_escape_text(name), description=GLib.markup_escape_text(desc))
        self.content.append(group)
        widgets = []
        for r in rows:
            w = self._row_widget(r)
            group.add(w)
            widgets.append((r, w))
            self.row_widgets.append((r, w, group))
        group.set_sensitive(self.editable)
        self.section_widgets[cid] = (group, widgets)
        if cid == "apps":
            add = Adw.ButtonRow(title="Add a shortcut for any app…", start_icon_name="list-add-symbolic")
            add.connect("activated", self.add_app)
            group.add(add)
            self.add_app_row = add

        srow = Gtk.ListBoxRow()
        srow.cid = cid
        b = Gtk.Box(spacing=10, margin_top=4, margin_bottom=4)
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        b.append(Gtk.Image.new_from_icon_name(icon if theme.has_icon(icon) else "emblem-system-symbolic"))
        b.append(Gtk.Label(label=name, xalign=0, hexpand=True))
        count = Gtk.Label(label=str(len(rows)))
        count.add_css_class("dim-label")
        b.append(count)
        srow.set_child(b)
        srow.count_label = count
        self.sidebar.append(srow)

    def _row_widget(self, r: Row):
        w = Adw.ActionRow(title=GLib.markup_escape_text(r.meaning.title), title_lines=2, subtitle_lines=2)
        units = []
        w.chip_units = units
        if r.meaning.subtitle:
            w.set_subtitle(GLib.markup_escape_text(r.meaning.subtitle))
        w.add_prefix(icon_for(r.meaning, 22))
        chips = Adw.WrapBox(child_spacing=4, line_spacing=4, valign=Gtk.Align.CENTER, halign=Gtk.Align.END,
                            justify=Adw.JustifyMode.NONE, align=1.0, natural_line_length=420,
                            natural_line_length_unit=Adw.LengthUnit.SP)
        if r.gesture:
            btn = Gtk.Button(valign=Gtk.Align.CENTER)
            btn.add_css_class("flat")
            btn.add_css_class("chip")
            if r.gesture["changed"]:
                btn.add_css_class("changed")
                o = r.gesture["original"]
                btn.set_tooltip_text(f"Changed. Originally {o['fingers']} fingers {GESTURE_DIRS.get(o['direction'])}")
            else:
                btn.set_tooltip_text("Click to change")
            if r.gesture["disabled"]:
                btn.add_css_class("off")
                btn.set_tooltip_text("Turned off. Click to turn back on or change")
            btn.set_child(gesture_box(r.gesture))
            btn.connect("clicked", lambda *_: self.edit(r, None))
            chips.append(btn)
        else:
            has_notes = any(c.note for c in r.chips)
            for i, c in enumerate(r.chips):
                # keys on top, the memory-aid word centered underneath
                unit = Gtk.Grid(column_spacing=2, valign=Gtk.Align.START if has_notes else Gtk.Align.CENTER)
                if i:
                    orl = Gtk.Label(label="or")
                    orl.add_css_class("chip-or")
                    unit.attach(orl, 0, 0, 1, 1)
                chips.append(unit)
                unit.chip = c
                units.append(unit)
                btn = Gtk.Button(valign=Gtk.Align.CENTER)
                btn.add_css_class("flat")
                btn.add_css_class("chip")
                tip = "Click to change"
                if c.entries[0].get("added"):
                    btn.add_css_class("changed")
                    tip = "You added this. Click to change or remove it"
                if c.changed:
                    btn.add_css_class("changed")
                    tip = f"You changed this. Originally {c.original_words()}"
                if c.disabled:
                    btn.add_css_class("off")
                    tip = "Turned off. Click to turn back on or change"
                if r.meaning.not_set_up:
                    tip = "Not set up yet: no screen is assigned to this number"
                btn.set_tooltip_text(tip)
                btn.set_child(keycaps_box(c.mods, c.key_text))
                btn.set_halign(Gtk.Align.CENTER)
                btn.connect("clicked", lambda _b, c=c: self.edit(r, c))
                unit.attach(btn, 1, 0, 1, 1)
                if c.note:
                    nw = note_widget(c.note, c.key)
                    if c.disabled:
                        nw.add_css_class("off")
                    what = f"{key_label(c.key)} for “{c.note}”" if is_letter(c.key) else f"“{c.note}”"
                    nw.set_tooltip_text(f"A memory aid: {what}. Click the shortcut to change it")
                    unit.attach(nw, 1, 1, 1, 1)
                if i == 0:
                    first_btn = btn
        w.add_suffix(chips)
        if r.chips and not r.gesture and not r.meaning.not_set_up and r.meaning.category != "keys" \
                and not any(c.family or c.is_mouse for c in r.chips):
            plus = Gtk.Button(icon_name="list-add-symbolic", valign=Gtk.Align.CENTER,
                              tooltip_text="Add another shortcut for this")
            plus.add_css_class("flat")
            plus.add_css_class("circular")
            plus.add_css_class("add-alt")
            plus.connect("clicked", lambda *_: self.add_alias(r))
            w.add_suffix(plus)
        if r.meaning.not_set_up:
            w.add_css_class("dim-label")
        w.set_activatable_widget(chips.get_first_child() if r.gesture else first_btn)
        return w

    def edit(self, row, chip):
        self.editing = True
        self._last_dialog = EditDialog(self, row, chip)
        self._last_dialog.present(self)

    def add_alias(self, row, chip=None):
        if chip is None:
            chip = next((c for c in row.chips if not c.entries[0].get("added")), row.chips[0])
        self.editing = True
        EditDialog(self, row, chip, mode="alias").present(self)

    def add_app(self, *_):
        self.editing = True
        AppChooser(self).present(self)

    def on_side(self, _lb, srow):
        group = self.section_widgets.get(srow.cid, (None,))[0]
        if not group:
            return
        ok, pt = group.compute_point(self.content, Graphene.Point())
        if ok:
            adj = self.scroll.get_vadjustment()
            target = min(pt.y + 18 - 12, adj.get_upper() - adj.get_page_size())
            anim = Adw.TimedAnimation.new(self.scroll, adj.get_value(), max(0, target), 280,
                                          Adw.CallbackAnimationTarget.new(lambda v: adj.set_value(v)))
            anim.set_easing(Adw.Easing.EASE_OUT_CUBIC)
            anim.play()

    # ---- filtering ----------------------------------------------------------
    def apply_filter(self):
        if not self.data:
            return
        query = self.search.get_text().strip().lower()
        words = query.split()
        held = self.held
        any_visible = False
        counts = {}
        for cid, (group, widgets) in self.section_widgets.items():
            visible = 0
            for r, w in widgets:
                show = True
                if words:
                    text = r.search_text()
                    show = all(wd in text for wd in words)
                if held:
                    show = show and bool(r.chips) and any(
                        set(c.mods) >= held and not c.disabled for c in r.chips)
                w.set_visible(show)
                visible += show
                for unit in getattr(w, "chip_units", []):
                    unit.set_opacity(0.3 if held and not set(unit.chip.mods) >= held else 1.0)
            # In "Start here", don't repeat results while searching/holding.
            if cid == "start" and (words or held):
                group.set_visible(False)
                visible = 0
            else:
                group.set_visible(visible > 0)
            counts[cid] = visible
            any_visible = any_visible or visible > 0
        self.empty.set_visible(not any_visible)
        if getattr(self, "add_app_row", None):
            self.add_app_row.set_visible(not words and not held)
        show_edition = self.editions.report is not None and not words and not held
        self.editions.set_visible(show_edition)
        self.intro.set_visible(not words and not held and
                               (not show_edition or self.editions.dismissed == self.data.get("edition")))
        i = 0
        while (srow := self.sidebar.get_row_at_index(i)) is not None:
            n = counts.get(srow.cid, 0)
            srow.set_visible(n > 0 or (srow.cid == "start" and not words and not held))
            srow.count_label.set_label(str(n))
            i += 1
        if held:
            names = " + ".join(MOD_LABEL[m] for m in MOD_ORDER if m in held)
            total = sum(counts.values())
            self.held_banner.set_label(f"Holding {names}: here's what it does with another key ({total})")
            self.held_banner.set_visible(True)
        else:
            self.held_banner.set_visible(False)

    def on_key_pressed(self, ctrl, keyval, keycode, state):
        if DEBUG:
            print("window key", Gdk.keyval_name(keyval), keycode, state, "editing", self.editing, flush=True)
        if self.editing or self.help_popover.get_visible():
            return False
        if keyval == Gdk.KEY_Escape:
            if self.search.get_text():
                self.search.set_text("")
            else:
                self.close()
            return True
        if keyval in MOD_KEYVALS:
            self.held = mods_from_state(state) | {MOD_KEYVALS[keyval]}
            self.apply_filter()
        return False

    def on_key_released(self, ctrl, keyval, keycode, state):
        if self.editing:
            return
        if keyval in MOD_KEYVALS:
            self.held = mods_from_state(state) - {MOD_KEYVALS[keyval]}
            self.apply_filter()


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.connect("activate", self.on_activate)

    def on_activate(self, app):
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.PREFER_DARK)
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.win = ShortcutsWindow(self)
        self.win.present()


def main():
    lock_file = take_single_instance_lock()  # noqa: F841 (held for the life of the process)
    GLib.set_prgname(APP_ID_CLASS)
    GLib.set_application_name("Shortcuts")
    app = App()

    def quit_cleanly(*_):
        try:
            call("capture_end")
        except HyprError:
            pass
        app.quit()
        return GLib.SOURCE_REMOVE

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, quit_cleanly)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, quit_cleanly)
    try:
        app.run([])
    finally:
        try:
            call("capture_end")
        except HyprError:
            pass


if __name__ == "__main__":
    main()
