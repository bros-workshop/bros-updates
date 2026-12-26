"""Drop In recovery. The renderer runs in a disposable process on a failed boot.

No DRM master, mode changes, VT switches or input grabs. Only paint over an
idle text-mode startup console. Keep a usable text screen underneath it.
"""
import fcntl
import os
from pathlib import Path
import select
import struct
import termios
import time
import tty

THEME = Path("/usr/share/plymouth/themes/hyprbro")
ACTIVE = Path("/sys/class/tty/tty0/active")
DEVICES = Path("/dev")
CONSOLES = Path("/sys/class/vtconsole")
SCREENS = Path("/sys/class/graphics")

# All startup recovery copy, including the getty fallback. Keep the console
# lines short. The large console font maps U+2019 to its apostrophe glyph.
RETRY = "Opening the sign-in screen again."
PREVIOUS = "BrOS will try a system that worked before, just once."
TITLE = "Let’s get you back in."
SAFE = "The sign-in screen didn’t open. BrOS hasn’t touched your files."
GUIDE = "Try restarting first."
AGAIN = "Restarting didn’t fix it. Try another version of BrOS."
NO_OTHER = "Restarting didn’t fix it. Open More for help."
WAIT = "A restart has to wait. Open More for help."
KEYS = "Use the arrow keys and Enter, or press a number."
MORE = "More options"
HELP = "For someone helping you"
LOG = "After signing in, type journalctl -b -u sddm -u bros-sign-in"
QUIT = "Press q to close the log."
CHECK = "Check for a late sign-in screen with Ctrl+Alt+F{}."
OTHER = "Choose another version at startup"
MENU = "When the startup menu appears, use the arrow keys and Enter."
LTS = 'Choose "Spare BrOS" to use the same files with a steadier core.'
SNAPSHOT = "Open Snapshots and choose an earlier copy."
BLOCKED = "A restart has to wait. Sign in with text."
LABELS = {
    "restart": "Try again",
    "other": "Choose another version of BrOS",
    "more": "More",
    "back": "Back",
    "boot": "Restart to choose a version",
    "text": "Sign in with text",
}
HINTS = {
    "restart": "Restarts your computer.",
    "other": "See how to choose it at startup.",
    "more": "Text sign-in and details for someone helping you.",
    "text": "Opens a text screen, not your desktop.",
}
CONSOLE = "BrOS"
REBOOT = "Press Ctrl+Alt+Delete once to restart."
LOGIN = "To sign in here with text, use your usual account."


def page(view, reason, choices):
    """Title, supporting lines and ordered actions in keyboard order."""
    if view == "soft":
        remaining = max(1, int(reason))
        unit = "second" if remaining == 1 else "seconds"
        return ("Soft Reset",
                ["Opening the sign-in screen.", f"If it doesn’t open, BrOS restarts in {remaining} {unit}."], [])
    if view == "retry":
        return RETRY, [], []
    if view == "more":
        return MORE, [HELP, LOG, QUIT], ["back", "text"]
    if view == "other":
        return OTHER, [MENU, LTS if choices[0] else SNAPSHOT], ["boot", "back"]
    if view == "blocked":
        return TITLE, [BLOCKED], ["back", "text"]
    actions = ["restart", "other", "more"] if any(choices) else ["restart", "more"]
    guide = GUIDE
    if view == "hold":
        guide = WAIT
    elif reason == "manual":
        guide = AGAIN if any(choices) else NO_OTHER
    return TITLE, [SAFE, guide], actions


def greeting(vt, choices, restart):
    def color(line, code):
        return f"\033[1;{code}m{line}\033[0m"
    lines = [color(CONSOLE, 36), "", color(TITLE, 37), SAFE, "", color(REBOOT if restart else BLOCKED, 36)]
    if restart and any(choices):
        lines.extend(["", MENU, LTS if choices[0] else SNAPSHOT])
    lines += ["", color(HELP, 37)]
    if 1 <= vt <= 12:
        lines.append(CHECK.format(vt))
    lines += [LOG, QUIT, "", LOGIN]
    # Clear the distribution banner at the start of agetty's issue.
    return "\033[2J\033[H\n" + "".join("    " + line + "\n" for line in lines) + "\n"


def text_frame(size, view, reason, choices, selected):
    _, rows = size
    title, lines, actions = page(view, reason, choices)
    body = [(CONSOLE, "1;36"), ("", ""), (title, "1;37"), ("", "")]
    body.extend((line, "1;36" if line == HELP else "0") for line in lines)
    for index, action in enumerate(actions):
        focus = index == selected
        label = ("> " if focus else "  ") + f"{index+1}   {LABELS[action]}"
        body += [("", ""), (label.ljust(50), "30;46" if focus else "1;37")]
        if action in HINTS:
            body.append(("      " + HINTS[action], "0"))
    if actions:
        body += [("", ""), (KEYS, "1;36")]
    top = max(1, (rows - len(body)) // 2 + 1)
    out = ["\033[0m\033[2J\033[H"]
    for i, (line, style) in enumerate(body):
        out.append(f"\033[{top+i};5H\033[{style}m{line}\033[0m")
    return "".join(out).encode()


def render(size, view, reason, choices, selected):
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    width, height = size
    scale = min(width / 840, height / 800)
    cx, cy = width // 2, height // 2
    title, lines, actions = page(view, reason, choices)
    image = Image.new("RGB", size, "#0b0d12")
    draw = ImageDraw.Draw(image)
    white, cool, accent = "#f3f6ff", "#b9c4d9", "#58e4e4"

    def px(value):
        return round(value * scale)

    def face(size, bold):
        try:
            font = ImageFont.truetype("/usr/share/fonts/inter/InterVariable.ttf", size)
            font.set_variation_by_name("Bold" if bold else "Regular")
            return font
        except (OSError, ValueError, AttributeError):
            name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
            return ImageFont.truetype("/usr/share/fonts/TTF/" + name, size)

    def text(value, x, y, points, color=white, bold=False, anchor="mm", limit=774):
        font = face(px(points), bold)
        length = font.getlength(value)
        if length > px(limit):
            font = face(int(px(points) * px(limit) / length), bold)
        pos = (cx + px(x), cy + px(y))
        if anchor == "mm":
            left, _, right, _ = draw.textbbox((0, 0), value, font=font, anchor="lm")
            pos = (pos[0] - (left + right) // 2, pos[1])
        draw.text(pos, value, font=font, fill=color, anchor="lm")

    ring = Image.open(THEME / "ring.png")
    simple = view in ("retry", "soft")
    factor = px(262 if simple else 202) / ring.width
    center = cy if simple else cy - px(259)
    if view == "soft":
        center -= px(55)
    for part, ratio in (("bloom", 2), ("ring", 1), ("wordmark", 1)):
        art = ring if part == "ring" else Image.open(THEME / (part + ".png"))
        art = art.convert("RGBA").resize(tuple(round(n * factor * ratio) for n in art.size),
                                         Image.Resampling.LANCZOS)
        if part == "bloom":
            art.putalpha(art.getchannel("A").point(lambda a: a * .35))
        image.paste(art, (cx - art.width // 2, center - art.height // 2), art)

    if view == "soft":
        text(title, 0, 111, 27, bold=True)
        text(lines[0], 0, 154, 22)
        text(lines[1], 0, 190, 22, cool)
        return image
    if view == "retry":
        text(title, 0, 143, 24)
        return image

    text(title, 0, -136, 35, bold=True)
    for i, line in enumerate(lines):
        heading = line == HELP
        text(line, 0, -80 + i * 33,
             21, accent if heading else cool, bold=heading)

    def corners(x, y, w, h, cut):
        return [(x+cut, y), (x+w-cut, y), (x+w, y+cut), (x+w, y+h-cut),
                (x+w-cut, y+h), (x+cut, y+h), (x, y+h-cut), (x, y+cut)]

    # Keep the halo local to the selected edge, away from the text.
    # The shorter startup instructions need less space above their rows.
    lift = 54 + (3 - len(lines)) * 33 if view in ("other", "more", "blocked") else 0
    for i, action in enumerate(actions):
        y = 231 - (len(actions) - i - 1) * 94 - lift
        focus = i == selected
        x0, y0 = cx - px(317), cy + px(y-40)
        w, h, cut = 2 * px(317), px(80), px(15)
        card = corners(x0, y0, w, h, cut)
        draw.polygon(card, fill="#161a22", outline="#303849", width=px(2))
        if focus:
            pad = px(12)
            edge = Image.new("L", (w + 2*pad, h + 2*pad))
            ImageDraw.Draw(edge).polygon(corners(pad, pad, w, h, cut), outline=255, width=px(3))
            halo = edge.filter(ImageFilter.GaussianBlur(4 * scale))
            image.paste("#00eaff", (x0-pad, y0-pad, x0+w+pad, y0+h+pad), halo)
            draw.polygon(card, outline="#86faff", width=px(2))
        badge = corners(cx-px(295), cy+px(y-19), px(38), px(38), px(8))
        draw.polygon(badge, fill=accent if focus else "#293140")
        text(str(i + 1), -276, y, 21, "#0b171d" if focus else cool, bold=True)
        text(LABELS[action], -236, y - (13 if action in HINTS else 0), 22,
             white, bold=True, anchor="lm", limit=490)
        if action in HINTS:
            text(HINTS[action], -236, y+14, 18, cool, anchor="lm", limit=490)
        if focus:
            draw.line([(cx+px(x), cy+px(y+d)) for x, d in [(278,-8), (286,0), (278,8)]],
                      accent, width=max(2, px(3)))
    text(KEYS, 0, 320 - lift, 19, cool)
    return image


def hide_retry_cursor(scope):
    # Only on the already-validated startup VT, after the retry was
    # accepted. Restore on every outcome, even if drawing times out.
    fd = os.open("/dev/tty1", os.O_WRONLY | os.O_NONBLOCK | os.O_NOCTTY)
    scope.callback(os.close, fd)
    if startup_tty(fd):
        def restore():
            try:
                os.write(fd, b"\033[?25h")
            except OSError:
                pass
        scope.callback(restore)
        os.write(fd, b"\033[?25l")


def startup_tty(fd):
    # KDGETMODE == KD_TEXT, VT_GETMODE == VT_AUTO. Never take over X's VT.
    active = ACTIVE.read_text().strip()
    if active != "tty1":
        print("Recovery console inactive:", active, flush=True)
        return False
    kd = int.from_bytes(fcntl.ioctl(fd, 0x4B3B, bytes(4)), "little")
    vt = fcntl.ioctl(fd, 0x5601, bytes(8))[0]
    if kd or vt:
        print(f"Recovery tty1 unavailable: KD mode {kd}, VT mode {vt}", flush=True)
        return False
    return True


def clear_start(text=False):
    """Leave nothing of the start under the sign-in screen and the desktop.

    Between one program's last frame and the next one's first, the kernel shows its own picture memory. A graphics
    driver that takes over from the firmware can keep what the screen showed at that moment, and a quiet start never
    prints anything over it. So a frame of the splash, seconds old, came back when the splash ended and again after
    sign-in. Wiping the console's text can't help: nothing has drawn that text.

    Only while nobody is reading a console: either no text was ever drawn, or a program has the screen. Going back
    to text draws all of it again. With text, once sign-in works, startup's own console is emptied as well.
    """
    # Never without O_NOCTTY. This terminal would become the service's own, and SDDM couldn't give it to a session.
    front = os.open(DEVICES / "tty0", os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY)
    try:
        graphics = int.from_bytes(fcntl.ioctl(front, 0x4B3B, bytes(4)), "little")  # KDGETMODE
    finally:
        os.close(front)
    if not graphics and any("frame buffer" in (console / "name").read_text() for console in CONSOLES.iterdir()):
        return
    for screen in sorted(SCREENS.glob("fb[0-9]*")):
        stride = int((screen / "stride").read_text())
        rows = int((screen / "virtual_size").read_text().split(",")[1])
        with open(DEVICES / screen.name, "r+b", buffering=0) as fb:
            # Most drivers start with an empty picture. Look at every sixteenth row before writing.
            if any(any(os.pread(fb.fileno(), stride, row * stride)) for row in range(0, rows, 16)):
                fb.write(bytes(stride * rows))
    if text and graphics:
        fd = os.open(DEVICES / "tty1", os.O_WRONLY | os.O_NONBLOCK | os.O_NOCTTY)
        try:
            os.write(fd, b"\033[?25l\033[H\033[2J\033[3J")
        finally:
            os.close(fd)


def geometry(fd):
    # Linux fb_var_screeninfo and fb_fix_screeninfo (x86-64). Refuse a
    # panned, rotated, non-standard or ambiguous framebuffer.
    var = struct.unpack_from("40I", fcntl.ioctl(fd, 0x4600, bytes(256)))
    fixed = fcntl.ioctl(fd, 0x4602, bytes(128))
    width, height = var[:2]
    length, kind, _, visual = struct.unpack_from("4I", fixed, 24)
    stride, = struct.unpack_from("I", fixed, 48)
    if (not 800 <= width <= 5120 or not 600 <= height <= 2880
            or var[4:17] != (0, 0, 32, 0, 16, 8, 0, 8, 8, 0, 0, 8, 0)
            or var[20] or var[34] or kind or visual != 2
            or not width * 4 <= stride <= 32768 or stride * height > length):
        raise ValueError("Unsupported console layout")
    return width, height, stride


def console_map(fb):
    # FBIOGET_CON2FBMAP returns -1 until deferred fbcon binding.
    return struct.unpack("ii", fcntl.ioctl(fb, 0x460F, struct.pack("ii", 1, 0)))


def require_framebuffer(terminal, fb, valid):
    mapping = console_map(fb)
    if mapping == (1, -1):
        # A quiet boot may never have printed a character. Escape sequences
        # alone don't wake fbcon. Request normal binding with real output
        # on the idle startup VT, never by setting a mapping or changing mode.
        if not valid() or not startup_tty(terminal):
            raise ValueError("Startup console changed before fbcon binding")
        print("Recovery tty1 has no framebuffer mapping (-1). Waking fbcon.", flush=True)
        terminal.write(("\033[H\033[1;36m" + CONSOLE + "\033[0m").encode())
        for _ in range(8):
            time.sleep(.05)
            mapping = console_map(fb)
            if mapping != (1, -1):
                break
        print("Recovery console mapping after output:", mapping, flush=True)
    if mapping != (1, 0):
        raise ValueError(f"Expected tty1 on fb0, got {mapping}")


def paint(valid, *args):
    with open("/dev/tty1", "r+b", buffering=0) as terminal, open("/dev/fb0", "r+b", buffering=0) as fb:
        if not startup_tty(terminal):
            return False
        require_framebuffer(terminal, fb, valid)
        w, h, stride = geometry(fb)
        data = render((w, h), *args).tobytes("raw", "BGRX", stride)
        if not valid():
            raise ValueError("Sign-in state changed while drawing")
        if not startup_tty(terminal):
            return False
        if console_map(fb) != (1, 0) or geometry(fb) != (w, h, stride):
            raise ValueError("Framebuffer mapping or geometry changed while drawing")
        if fb.write(data) != len(data):
            raise OSError("Incomplete framebuffer write")
        return True


def keypress(fd):
    key = os.read(fd, 1)
    if not key:
        raise OSError("Lost console")
    if key == b"\x1b":
        for _ in range(2):
            if not select.select([fd], [], [], .05)[0]:
                break
            key += os.read(fd, 1)
    return key


def menu(valid, draw, reason, choices, view="home"):
    """No countdown. Never leave a timed-out frame accepting blind input."""
    home = view
    initial = 0
    if view == "hold":
        initial = page(home, reason, choices)[2].index("more")
    elif view == "home" and reason == "manual":
        initial = 1  # Another version if available, otherwise More.
    selected = initial
    with open("/dev/tty1", "r+b", buffering=0) as terminal:
        if not valid() or not startup_tty(terminal):
            return None
        fd = terminal.fileno()
        saved = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            terminal.write(b"\033[?25l")
            while True:
                actions = page(view, reason, choices)[2]
                if not draw(terminal, view, selected):
                    return None
                while not select.select([fd], [], [], 2)[0]:
                    if not valid() or not startup_tty(fd):
                        return "yield"
                if not valid() or not startup_tty(fd):
                    return "yield"
                key = keypress(fd)
                if key in (b"\x1b[A", b"\x1b[D", b"\x1b[B", b"\x1b[C"):
                    delta = -1 if key[-1:] in (b"A", b"D") else 1
                    selected = (selected + delta) % len(actions)
                    continue
                if key in (b"\r", b"\n"):
                    action = actions[selected]
                elif key in (b"1", b"2", b"3") and int(key) <= len(actions):
                    action = actions[int(key)-1]
                elif key == b"\x1b":
                    action = "back" if view not in ("home", "hold") else "text"
                else:
                    continue
                if view == "blocked" or action in ("text", "restart", "boot"):
                    return action
                view, selected = (home, initial) if action == "back" else (action, 0)
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, saved)
            terminal.write(b"\033[?25h")


if __name__ == "__main__":  # as the splash ends: plymouth-quit.service, from hooks/install-root
    clear_start()
