"""Kitty's fallback marker and the truecolor foreground painter for active prompts."""
from functools import lru_cache
import os
from pathlib import Path
import re
import sys
from weakref import ref

_LIB = Path(__file__).resolve().parents[1] / "lib"
_CMD = re.compile(r"(?:^|[❯›»>$#%λ➜→▶]\s{1,3})(bro)(?=\s|$)(.*?)(?=\s{3,}|$)")
_PROMPT = re.compile(r"(?:^|[❯›»>$#%λ➜→▶]\s{1,3})(bro)(?=\s|$)")


@lru_cache(maxsize=1)
def _highlight():
    if str(_LIB) not in sys.path:
        sys.path.insert(0, str(_LIB))
    from lingo import highlight
    return highlight, highlight.Recognizer()


@lru_cache(maxsize=512)
def marker(text):
    """Three static bands for terminals using the coarser marker."""
    if "bro" not in text or "NO_COLOR" in os.environ:
        return ()
    _, recognizer = _highlight()
    out = []
    for match in _CMD.finditer(text):
        start, end = match.start(1), match.end(2)
        command = text[start:end].rstrip()
        if not recognizer.valid(command):
            continue
        for band in range(3):
            a = start + band * len(command) // 3
            b = start + (band + 1) * len(command) // 3
            out.append((a, b - 1, band + 1))
    return tuple(out)


def sgr_foreground(sequence):
    """Translate the shell's autosuggestion foreground into Kitty's cell encoding."""
    result = None
    for sgr in re.findall(r"(?:\x1b)?\[([0-9;:]*)m", sequence):
        params = iter(int(field or "0") for field in sgr.replace(":", ";").split(";"))
        for field in params:
            if field in (0, 39):
                result = 0
            elif 30 <= field <= 37 or 90 <= field <= 97:
                index = field - 30 if field < 90 else field - 82
                result = (index << 8) | 1
            elif field == 38:
                kind = next(params, None)
                if kind == 5:
                    index = next(params, 0)
                    result = (index << 8) | 1
                elif kind == 2:
                    r, g, b = (next(params, 0) for _ in range(3))
                    result = (r << 24) | (g << 16) | (b << 8) | 2
    return result


class PromptGradient:
    """Color only the foreground of the active command. Coalesce Kitty's render callbacks."""

    def __init__(self, window, suggestion=""):
        from kitty.fast_data_types import add_timer
        self.window = ref(window)
        self.schedule = add_timer
        self.pending = False
        self.saved = {}
        self.signature = None
        self.phase = 0
        self.shimmering = False
        self.invocation = ""
        self.suggestion = sgr_foreground(suggestion)
        self.refresh()

    def refresh(self):
        highlight, _ = _highlight()
        from lingo import env, term
        try:
            data = (env.lingo_state() / "command-rainbow").read_text().splitlines()
            if len(data) != highlight.RAMP_SIZE or not all(highlight.COLOR.fullmatch(c) for c in data):
                raise ValueError("invalid command gradient")
        except (OSError, ValueError):
            data = highlight.command_ramp(term.load_palette())
        self.ramp = tuple((int(color[1:], 16) << 8) | 2 for color in data)
        self.signature = None

    def observe(self, text):
        """The marker only signals dirty lines. A one-shot timer changes cells after the render walk."""
        window = self.window()
        if not self.pending and window and (self.saved or "bro" in text) and window.screen.cursor_at_prompt():
            self.pending = True
            self.schedule(self.paint, 0.001, False)
        return ()

    def paint(self, _timer):
        self.pending = False
        window = self.window()
        if not window:
            return
        try:
            self._paint(window.screen)
        except Exception:
            # An unavailable Kitty cell API falls back to the supported three-band marker.
            window.set_marker(f"function {__file__}")

    def shimmer(self):
        if self.shimmering:
            return
        from kitty.fast_data_types import remove_timer
        step = 0
        self.shimmering = True

        def tick(timer):
            nonlocal step
            step += 1
            self.phase = step * len(self.ramp) // 8
            self.paint(timer)
            if step >= 8 or self.invocation != "bro":
                self.phase = 0
                self.shimmering = False
                remove_timer(timer)
                self.paint(timer)

        self.schedule(tick, 0.04, True)

    def _paint(self, screen):
        first = screen.cursor_prompt_line()
        last = screen.cursor.y
        if not screen.cursor_at_prompt() or not 0 <= first <= last < screen.lines:
            self.saved.clear()
            self.signature = None
            self.invocation = ""
            return
        cells = []
        text = []
        for row in range(first, last + 1):
            line = screen.line(row)
            cursor_x = min(screen.cursor.x, screen.columns) if row == last else screen.columns
            stop = cursor_x
            if row == last and self.suggestion not in (None, 0):
                while stop < screen.columns:
                    char = line[stop]
                    if char == "\0" or line.cursor_from(stop).fg == self.suggestion:
                        break
                    stop += 1
            for column in range(stop):
                char = line[column]
                if char != "\0":
                    text.append(char)
                    cells.extend([(row, column, char)] * len(char))
        command = "".join(text)
        match = _PROMPT.search(command)
        highlight, recognizer = _highlight()
        paint = {}
        self.invocation = ""
        if match:
            start = match.start(1)
            invocation = command[start:].rstrip()
            if recognizer.valid(invocation):
                self.invocation = invocation
                selected = cells[start:start + len(invocation)]
                phase = self.phase if invocation == "bro" else 0
                ramp = self.ramp[phase:] + self.ramp[:phase] if phase else self.ramp
                paint = {(row, column): (char, rgb) for (row, column, char), rgb in
                         zip(selected, highlight.sample(ramp, len(invocation)))}
        signature = (first, last, command)
        if signature == self.signature and all(
            screen.line(row).cursor_from(column).fg == rgb
            for (row, column), (_, rgb) in paint.items()
        ):
            return
        self.signature = signature
        saved = {}
        changed = False
        for row, column in self.saved.keys() | paint.keys():
            if row >= screen.lines or column >= screen.columns:
                continue
            line = screen.line(row)
            char = line[column]
            attrs = line.cursor_from(column)
            old_ch, original, old_color = self.saved.get((row, column), ("", attrs.fg, attrs.fg))
            original = original if old_ch == char and attrs.fg == old_color else attrs.fg
            if (row, column) in paint:
                _, color = paint[row, column]
                saved[row, column] = char, original, color
            else:
                color = original
            if attrs.fg != color:
                attrs.fg = color
                line.apply_cursor(attrs, column)
                changed = True
        self.saved = saved
        if changed:
            screen.mark_as_dirty()
