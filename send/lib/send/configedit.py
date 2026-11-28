"""Edit ~/.config/hyprbro/send.toml from the command line (bro send set/unset/keep/thermal), keeping the user's
comments and layout: a line-based editor for the `[section]` + `key = value` shape send.toml uses.
Every edit is checked with the real validator (plus value types) before it is saved; a refused edit leaves
the file exactly as it was. A send.json (the other accepted format) is edited as JSON."""
import copy
import json
import re
import tomllib
from pathlib import Path

from . import config as configmod, env

HEADER = re.compile(r"^\s*\[([^\[\]]+)\]\s*(#.*)?$")
KEYLINE = re.compile(r"^(\s*)([A-Za-z0-9_\-]+)\s*=(.*)$")
TOP_SECTIONS = ("auto", "games", "thermal", "power", "timing")  # flat tables with a fixed key set


class EditError(Exception):
    pass


def path() -> Path:
    return configmod.path() or (env.config_dir() / "send.toml")


def toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    raise EditError(f"cannot write a {type(v).__name__}")


def parse_cli(s: str):
    """CLI text -> value: on/off/true/false, numbers, JSON lists/strings, else the bare string."""
    low = s.strip().lower()
    if low in ("true", "on", "yes"):
        return True
    if low in ("false", "off", "no"):
        return False
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return s


def split(dotted: str) -> tuple[str, str]:
    """'thermal.hot_c' -> ('thermal', 'hot_c'); 'chill.hypr.blur-passes' -> ('chill.hypr', 'blur_passes').
    Level names keep their dash (full-send, locked-in); key names take - or _."""
    parts = dotted.strip().split(".")
    if len(parts) < 2 or not all(parts):
        raise EditError(f"say section.key, e.g. thermal.enabled or auto.on_battery (got {dotted!r})")
    return ".".join(parts[:-1]), parts[-1].replace("-", "_")


def normalize(dotted: str) -> str:
    s, k = split(dotted)
    return f"{s}.{k}"


def check(dotted: str, value) -> list[str]:
    """Key/value problems the config validator doesn't see (unknown keys, wrong types)."""
    section, key = split(dotted)
    parts = section.split(".")
    top = parts[0]
    if top not in configmod.DEFAULTS:
        return [f"{top}: not a send.toml section ({', '.join(configmod.DEFAULTS)})"]
    if top in TOP_SECTIONS:
        if len(parts) != 1 or key not in configmod.DEFAULTS[top]:
            return [f"{dotted}: unknown key (known in [{top}]: {', '.join(configmod.DEFAULTS[top])})"]
        if value is None:
            return []
        want = configmod.DEFAULTS[top][key]
        if isinstance(want, bool) and not isinstance(value, bool):
            return [f"{dotted}: say on or off"]
        if isinstance(want, (int, float)) and not isinstance(want, bool) and (
                isinstance(value, bool) or not isinstance(value, (int, float))):
            return [f"{dotted}: needs a number"]
        if isinstance(want, list) and not (isinstance(value, list) and all(isinstance(x, str) for x in value)):
            return [f'{dotted}: needs a list, e.g. \'["gaming"]\'']
        if isinstance(want, str) and not isinstance(value, str):
            return [f"{dotted}: needs a word"]
        return []
    # a level: keep = [...], or hypr.<knob>
    if parts == [top] and key == "keep":
        if value is not None and not (isinstance(value, list) and all(isinstance(x, str) for x in value)):
            return [f'{dotted}: needs a list of components, e.g. \'["drip"]\' (or: bro send keep drip)']
        return []
    if parts == [top, "hypr"]:
        from . import hyprfx
        if key not in hyprfx.KNOB_TYPES:
            return [f"{dotted}: unknown knob (known: {', '.join(hyprfx.KNOB_TYPES)})"]
        if value is not None and value != "keep" and hyprfx.check_value(key, value) is None:
            t = hyprfx.KNOB_TYPES[key]
            hint = ("on or off" if t is bool else " | ".join(t) if isinstance(t[0], str) else f"{t[0]}..{t[1]}")
            return [f"{dotted}: {value!r} is not a value for this knob ({hint}, or keep = the deck's)"]
        return []
    return [f"{dotted}: [{top}] has keep and hypr.<knob> (e.g. {top}.hypr.blur_passes)"]


def _value_end(lines: list[str], i: int) -> int:
    """Last line index of the value starting on line i (multi-line arrays)."""
    depth = 0
    j = i
    while j < len(lines):
        text = lines[j] if j != i else KEYLINE.match(lines[i]).group(3)
        text = re.sub(r'"(\\.|[^"\\])*"|\'[^\']*\'', '""', text)
        text = text.split("#", 1)[0]
        depth += text.count("[") - text.count("]")
        if depth <= 0:
            return j
        j += 1
    return len(lines) - 1


def _section_span(lines: list[str], section: str) -> tuple[int, int] | None:
    start = None
    for i, ln in enumerate(lines):
        m = HEADER.match(ln)
        if m:
            if start is not None:
                return start, i
            if m.group(1).strip().replace('"', "") == section:
                start = i
    return (start, len(lines)) if start is not None else None


def edit_text(text: str, section: str, key: str, value) -> str:
    lines = text.splitlines()
    span = _section_span(lines, section)
    newline = None if value is None else f"{key} = {toml_value(value)}"
    if span is None:
        if newline is None:
            return text
        while lines and not lines[-1].strip():
            lines.pop()
        hdr = section if re.fullmatch(r"[A-Za-z0-9_\-.]+", section) else json.dumps(section)
        lines += (["", f"[{hdr}]", newline] if lines else [f"[{hdr}]", newline])
        return "\n".join(lines) + "\n"
    s, e = span
    last_key = s
    i = s + 1
    while i < e:
        m = KEYLINE.match(lines[i])
        if not m:
            i += 1
            continue
        end = _value_end(lines, i)
        if m.group(2) == key:
            comment = ""
            if end == i:
                cm = re.search(r"\s+#[^\"']*$", lines[i])
                comment = cm.group(0) if cm else ""
            repl = [] if newline is None else [m.group(1) + newline + comment]
            lines[i:end + 1] = repl
            return "\n".join(lines) + "\n"
        last_key = end
        i = end + 1
    if newline is None:
        return text
    lines.insert(last_key + 1, newline)
    return "\n".join(lines) + "\n"


def _set_nested(d: dict, section: str, key: str, value) -> None:
    cur = d
    for part in section.split("."):
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            if value is None:
                return
            nxt = cur[part] = {}
        cur = nxt
    if value is None:
        cur.pop(key, None)
    else:
        cur[key] = value


def apply(edits: list[tuple[str, object]]) -> tuple[list[str], bool]:
    """[(dotted key, value or None to unset)] -> (problems, changed). Saved only when there are no problems."""
    problems = []
    for dotted, value in edits:
        try:
            problems += check(dotted, value)
        except EditError as e:
            problems.append(str(e))
    if problems:
        return problems, False
    p = path()
    old = p.read_text() if p.exists() else ""
    if p.suffix == ".json":
        try:
            user = json.loads(old) if old.strip() else {}
        except json.JSONDecodeError as e:
            return [f"{p}: {e} (fix it by hand first)"], False
        new_user = copy.deepcopy(user)
        for dotted, value in edits:
            _set_nested(new_user, *split(dotted), value)
        text = json.dumps(new_user, indent=2) + "\n"
    else:
        try:
            tomllib.loads(old)
        except tomllib.TOMLDecodeError as e:
            return [f"{p}: {e} (fix it by hand first: bro send config --check)"], False
        text = old
        for dotted, value in edits:
            text = edit_text(text, *split(dotted), value)
        try:
            new_user = tomllib.loads(text)
        except tomllib.TOMLDecodeError as e:
            return [f"can't edit {p} by line here ({e}); edit it by hand"], False
    problems = configmod.validate(configmod._merge(configmod.DEFAULTS, new_user))
    if problems:
        return problems, False
    if text != old:
        p.parent.mkdir(parents=True, exist_ok=True)
        env.atomic_write(p, text)
        return [], True
    return [], False


def get(cfg: dict, dotted: str):
    section, key = split(dotted)
    cur = cfg
    for part in section.split(".") + [key]:
        if not isinstance(cur, dict) or part not in cur:
            raise KeyError(dotted)
        cur = cur[part]
    return cur
