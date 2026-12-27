# bro keyboard: the logic. core/libexec/bro-keyboard runs this with python3 -I.
"""Read or change the keyboard layout of the desktop.

The layout is one line in ~/.config/hypr/local/keyboard.lua, the line the installer writes. The desktop hands it to
the lock screen and to every window, so there is nothing else to change. The sign-in screen and the password that
unlocks the drive read the system's own files, which this never touches.

A new layout is only tried on at first: nothing is saved until the person types a few words with it and keeps it.
After a minute, or on Go back, the old one returns by itself. If the PC restarts in between, the old one is what is saved.
"""
import ctypes
import difflib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUBS = ["status", "use", "back", "get", "choices"]   # read by `bro lingo check`
RULES = Path("/usr/share/X11/xkb/rules/evdev.lst")
SAFE = re.compile(r"[a-zA-Z0-9_,+-]*")
LINE = 'hl.config({{input = {{kb_layout = "{}", kb_variant = "{}"}}}})\n'
SAVED = re.compile(r'hl\.config\(\{input = \{kb_layout = "([a-zA-Z0-9_,+-]+)", kb_variant = "([a-zA-Z0-9_,+-]*)"\}\}\)\n')
TRY = 60                                             # seconds before the old layout comes back
SAMPLE = "Blue sky 42!"                              # what setup asks for too: letters, digits, Shift and a sign
ELSEWHERE = "The sign-in screen, and a drive password if you have one, keep the layout from setup."
# What people call a layout when they don't use its full name.
SPOKEN = {"american": "us", "us": "us", "english": "us", "qwerty": "us", "british": "gb", "uk": "gb", "azerty": "fr",
          "qwertz": "de", "austrian": "at", "swiss": "ch", "swiss german": "ch", "swiss french": "ch(fr)",
          "canadian": "ca", "canadian french": "ca", "mexican": "latam", "latin american": "latam", "brazilian": "br",
          "dvorak": "us(dvorak)", "colemak": "us(colemak)", "workman": "us(workman)", "us international": "us(intl)"}


class Refused(Exception):
    pass


# ---------------------------------------------------------------------------------------------- the layouts there are
def layouts():
    """{"de": "German", "us(dvorak)": "English (Dvorak)", ...} from the system's own list."""
    names, part = {}, None
    for line in RULES.read_text(encoding="utf-8").splitlines():
        if line.startswith("!"):
            part = line[1:].strip()
        elif part in ("layout", "variant") and len(row := line.split(None, 1)) == 2:
            code, name = row
            if part == "variant":
                layout, _, name = name.partition(": ")
                code = f"{layout}({code})"
            names[code] = name.strip()
    return names


def split(code):
    layout, _, variant = code.partition("(")
    return layout, variant.rstrip(")")


def join(layout, variant):
    return f"{layout}({variant})" if variant else layout


def title(code, names):
    layout, variant = split(code)
    if code in names or "," not in layout:
        return names.get(code) or code
    kinds = variant.split(",") + [""] * layout.count(",")
    return ", ".join(names.get(join(*pair), pair[0]) for pair in zip(layout.split(","), kinds))


def named(words, names):
    """The layout a person means, or None."""
    say = re.sub(r"\b(the|a|an|keyboard|layout)\b", " ", " ".join(words).lower().replace("without", "no"))
    say = " ".join(re.sub(r"[(),]", " ", say).split())
    plain = {code: " ".join(re.sub(r"[(),]", " ", name.lower()).split()) for code, name in names.items()}
    for code in names:
        if say == code.lower() or " ".join(words).lower() == code.lower():
            return code
    if say in SPOKEN:
        return SPOKEN[say]
    return next((code for code, name in plain.items() if name == say), None)


def types_everything(code):
    """Whether this layout exists and has every letter and digit, which passwords and shortcuts need."""
    class Names(ctypes.Structure):
        _fields_ = [(name, ctypes.c_char_p) for name in ("rules", "model", "layout", "variant", "options")]
    pointer, number = ctypes.c_void_p, ctypes.c_uint32
    xkb = ctypes.CDLL("libxkbcommon.so.0")
    xkb.xkb_context_new.restype = xkb.xkb_keymap_new_from_names.restype = pointer
    xkb.xkb_context_set_log_level.argtypes = [pointer, ctypes.c_int]
    xkb.xkb_keymap_new_from_names.argtypes = [pointer, ctypes.POINTER(Names), ctypes.c_int]
    xkb.xkb_keymap_key_get_syms_by_level.argtypes = [pointer, number, number, number, ctypes.POINTER(ctypes.POINTER(number))]
    xkb.xkb_keymap_unref.argtypes = xkb.xkb_context_unref.argtypes = [pointer]
    context = xkb.xkb_context_new(0)
    xkb.xkb_context_set_log_level(context, 10)
    layout, variant = split(code)
    keymap = xkb.xkb_keymap_new_from_names(context, Names(b"evdev", b"pc105", layout.encode(), variant.encode(), b""), 0)
    found = [set(), set()]
    if keymap:
        syms = ctypes.POINTER(number)()
        for key in range(9, 255):
            for level in range(4):
                for i in range(xkb.xkb_keymap_key_get_syms_by_level(keymap, key, 0, level, ctypes.byref(syms))):
                    found[level > 0].add(syms[i])
        xkb.xkb_keymap_unref(keymap)
    xkb.xkb_context_unref(context)
    return set(b"abcdefghijklmnopqrstuvwxyz") <= found[0] and set(b"0123456789") <= found[0] | found[1]


# --------------------------------------------------------------------------------------------------- what is saved
def config():
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return Path(os.environ.get("HYPRBRO_HYPR") or base / "hypr") / "local/keyboard.lua"


def memory():
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return Path(os.environ.get("HYPRBRO_STATE") or state / "hyprbro") / "keyboard.json"


def before():
    """The layout used before this one."""
    try:
        code = json.loads(memory().read_text())["before"]
        return code if isinstance(code, str) and SAFE.fullmatch(code.replace("(", "").replace(")", "")) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, new = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(handle, "w") as stream:
            stream.write(text)
        os.replace(new, path)
    except BaseException:
        os.unlink(new)
        raise


def own_file():
    """The person's own settings file that already decides the keyboard, if one does."""
    for path in sorted(config().parent.glob("*.lua")):
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        if path == config() and not path.is_symlink() and SAVED.fullmatch(text):
            continue
        if re.search(r"^(?!\s*--).*\bkb_(layout|variant|file)\b", text, re.M):
            return path
    return None


# ------------------------------------------------------------------------------------------------- the live desktop
def hyprctl(*args):
    done = subprocess.run([os.environ.get("HYPRBRO_HYPRCTL") or "hyprctl", *args], capture_output=True, text=True, timeout=5)
    if done.returncode:
        raise Refused("The desktop isn’t answering, so the keyboard stays as it is.")
    return done.stdout.strip()


def on_now():
    """The layout of the keyboard in use, else the saved one."""
    try:
        boards = json.loads(hyprctl("-j", "devices"))["keyboards"]
        board = next((b for b in boards if b.get("main")), boards[0])
        if board.get("layout"):
            return join(board["layout"], board.get("variant") or "")
    except (Refused, OSError, ValueError, KeyError, IndexError, subprocess.TimeoutExpired):
        pass
    try:
        return join(*SAVED.fullmatch(config().read_text()).groups())
    except (OSError, AttributeError):
        return "us"


def wear(code):
    """Put a layout on every keyboard now, without saving it."""
    layout, variant = split(code)
    if not SAFE.fullmatch(layout + variant):
        raise Refused("That isn’t a keyboard layout.")
    said = hyprctl("eval", LINE.format(layout, variant).strip())
    end = time.monotonic() + 2
    while on_now() != code:
        if time.monotonic() > end:
            raise Refused("The desktop didn’t take that layout" + (f": {said}" if said not in ("", "ok") else "."))
        time.sleep(0.05)


class Late(Exception):
    pass


def types_right(name, old):
    """Ask in the desktop's own dialog. Only typing the words with the new layout keeps it."""
    sys.path.insert(0, str(ROOT / "pipeup/lib"))
    import pipeup

    def late(*_):
        raise Late
    signal.signal(signal.SIGALRM, late)
    signal.alarm(TRY)
    try:
        return pipeup.ask_line(
            "Keyboard", f"Keep {name}?",
            f"Type {SAMPLE} to check it. Without that, {old} comes back in a minute.",
            accept="Keep", cancel="Go back", placeholder=SAMPLE, pattern="[Bb]lue [Ss]ky 42!",
            invalid=f"That doesn’t say {SAMPLE} yet.") is not None
    except Late:
        return False
    except pipeup.Unavailable:
        raise Refused(f"I couldn’t ask whether it types right, so {old} is back.") from None
    finally:
        signal.alarm(0)


def change(code, names, ask=True):
    if path := own_file():
        raise Refused(f"Your own settings decide the keyboard. Change kb_layout in {path}.")
    now = on_now()
    if code == now:
        print(f"Your keyboard is already {title(code, names)}.")
        return
    if not types_everything(code):
        raise Refused(f"{title(code, names)} can’t type every letter and digit. Your password and shortcuts need them.")

    def stop(*_):
        raise SystemExit(1)
    for ending in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(ending, stop)
    kept = False
    try:
        wear(code)
        kept = not ask or types_right(title(code, names), title(now, names))
        if kept:
            write(memory(), json.dumps({"before": now}) + "\n")
            write(config(), LINE.format(*split(code)))
    except BaseException:
        kept = False
        raise
    finally:
        if not kept:
            wear(now)
    if not kept:
        raise Refused(f"Your keyboard is {title(now, names)} again.")
    print(f"Your keyboard is {title(code, names)} now, on the lock screen and in every app too. {ELSEWHERE}")


# --------------------------------------------------------------------------------------------------------- commands
def choices(names):
    """For Toggles: the one in use, the one before it, then the rest by name."""
    now, old = on_now(), before()
    rest = [code for code in names if ("(" not in code or split(code)[0] in ("us", split(now)[0])) and types_everything(code)]
    order = dict.fromkeys([now, *([old] if old else []), *sorted(rest, key=lambda code: names[code].casefold())])
    return [{"value": code, "label": title(code, names), "current": code == now,
             "help": "In use" if code == now else "The one before" if code == old else ""} for code in order]


def main(args):
    names = layouts()
    verb, words = (args[0], args[1:]) if args else ("status", [])
    if verb == "status" and not words:
        old = before()
        print(f"Your keyboard is {title(on_now(), names)}." + (f" Before that it was {title(old, names)}." if old else ""))
    elif verb == "get" and not words:
        print(json.dumps({"keyboard": {"layout": on_now()}}))
    elif verb == "choices" and not words:
        print(json.dumps(choices(names)))
    elif verb == "back" and not words:
        old = before()
        if not old:
            raise Refused("This is the only layout you’ve used here.")
        change(old, names, ask=False)
    elif verb == "use" and words:
        code = named(words, names)
        if not code:
            said = " ".join(words)
            near = difflib.get_close_matches(said.title(), names.values(), 3, 0.5)
            raise Refused(f"There’s no keyboard layout called {said}."
                          + (f" Did you mean {' or '.join(near)}?" if near else " Toggles → Keyboard lists them."))
        change(code, names)
    else:
        print("usage: bro keyboard [use NAME | back]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (Refused, OSError, subprocess.TimeoutExpired) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
