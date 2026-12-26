#!/usr/bin/env python3
"""Safe, minimal editing of limine.conf for the dropin managed block.

Rules (enforced, see verify()):
  * Only the GLOBAL header (everything before the first line that starts with '/') is changed.
  * Everything from the first entry line to the end of the file is byte-for-byte unchanged.
  * Our block sits between BEGIN/END marker comments at the top of the file and is replaced as a whole.
  * A global option our block sets that already exists in the header is commented out with MARK in front of
    the original line (so removal can restore the exact original line); nothing else is touched.

CLI (used by hooks/install-root; reads/writes the paths it is given, never guesses):
  limineconf.py apply  CONF BLOCKFILE OUT     write CONF + block to OUT, verify, print a summary
  limineconf.py remove CONF OUT               write CONF without our block (original lines restored) to OUT
  limineconf.py check  CONF                   parse + print entries/managed state (exit 1 on problems)
  limineconf.py verify OLD NEW [--expect-block|--expect-no-block]
"""
import json
import re
import sys

BEGIN = "# >>> hyprbro dropin: managed block"
END = "# <<< hyprbro dropin"
MARK = "#hyprbro-dropin-was# "

KNOWN_GLOBALS = {
    "timeout", "skip_menu", "quiet", "serial", "serial_baudrate", "global_dtb", "default_entry", "remember_last_entry",
    "graphics", "wallpaper", "wallpaper_style", "backdrop", "verbose", "terse", "randomise_memory",
    "randomize_memory", "hash_mismatch_panic", "measured_boot", "firmware_logo", "keyboard_layout", "mouse",
    "interface_resolution", "interface_rotation", "interface_branding", "interface_branding_colour",
    "interface_branding_color", "interface_help_hidden", "interface_help_colour", "interface_help_color",
    "interface_help_colour_bright", "interface_help_color_bright", "term_font", "term_font_size",
    "term_font_scale", "term_font_spacing", "term_palette", "term_palette_bright", "term_background",
    "term_foreground", "term_background_bright", "term_foreground_bright", "term_margin",
    "term_margin_gradient", "editor_enabled", "editor_highlighting", "editor_validation", "bros_look",
}
# options that can be given more than once: our block may, and nothing outside it adds to them
REPEATED = {"bros_look"}
# options whose UK/US spellings are the same option for Limine
ALIASES = {
    "interface_branding_color": "interface_branding_colour",
    "interface_help_color": "interface_help_colour",
    "interface_help_color_bright": "interface_help_colour_bright",
    "randomize_memory": "randomise_memory",
}


def read_text(path):
    """Read without any newline or encoding translation (CRLF, any bytes survive a round trip)."""
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
        return f.read()


def write_text(path, text):
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(text)


def canon(key):
    k = key.strip().lower()
    return ALIASES.get(k, k)


def split(text):
    """(header_lines, body_text). Lines keep their newline. body starts at the first entry line."""
    lines = text.splitlines(keepends=True)
    for i, ln in enumerate(lines):
        if ln.lstrip(" \t").startswith("/"):
            return lines[:i], "".join(lines[i:])
    return lines, ""


def option_key(line):
    s = line.strip()
    if not s or s.startswith("#") or ":" not in s:
        return None
    if s.startswith("${"):          # macro definition
        return None
    return canon(s.split(":", 1)[0])


def strip_block(header):
    """Remove our managed block and restore lines we commented out. Returns new header lines."""
    out, inside = [], False
    for ln in header:
        s = ln.rstrip("\r\n")
        if s.startswith(BEGIN):
            inside = True
            continue
        if inside:
            if s.startswith(END):
                inside = False
            continue
        if s.startswith(MARK):
            out.append(s[len(MARK):] + ln[len(s):])
            continue
        out.append(ln)
    if inside:
        raise ValueError("managed block has no end marker; refusing to edit")
    return out


def block_keys(block_text):
    keys = []
    for ln in block_text.splitlines():
        k = option_key(ln)
        if k:
            keys.append(k)
    return keys


def keep_own_wait(header, block_text):
    """A menu wait somebody typed into the file is a choice too. 4 is what the BrOS installer writes and 5
    what the base system does, so only another value keeps the default from skipping the menu."""
    keys = block_keys(block_text)
    waits = [ln.split(":", 1)[1].strip().lower() for ln in header if option_key(ln) == "timeout"]
    if "skip_menu" in keys and "timeout" not in keys and any(w not in ("4", "5") for w in waits):
        return "".join(ln for ln in block_text.splitlines(keepends=True) if option_key(ln) != "skip_menu")
    return block_text


def apply(text, block_text):
    """Return the new text. Our block's own keys must be known Limine globals; keys already in the file
    are never judged (the file is not ours: `comment:`, future options, anything). Every active header line
    that sets one of our keys is commented out with MARK (restored exactly on removal)."""
    if not block_text.startswith(BEGIN) or END not in block_text:
        raise ValueError("block lacks markers")
    header, body = split(text)
    header = strip_block(header)
    block_text = keep_own_wait(header, block_text)
    keys = set(block_keys(block_text))
    bad = [k for k in keys if k not in KNOWN_GLOBALS]
    if bad:
        raise ValueError("our block sets unknown global options: %s" % ", ".join(bad))
    nl = "\r\n" if "\r\n" in text and "\n" not in text.replace("\r\n", "") else "\n"
    new_header = []
    for ln in header:
        k = option_key(ln)
        if k and k in keys:
            body_ln = ln.rstrip("\r\n")
            new_header.append(MARK + body_ln + ln[len(body_ln):])
        else:
            new_header.append(ln)
    blk = block_text if block_text.endswith("\n") else block_text + "\n"
    if nl == "\r\n":
        blk = blk.replace("\r\n", "\n").replace("\n", "\r\n")
    return blk + "".join(new_header) + body


def conflicts(text, block_text):
    """Active header lines (outside our block) that set a key our block sets: these get commented out."""
    header, _ = split(text)
    keys = set(block_keys(block_text))
    return [ln.strip() for ln in strip_block(header) if option_key(ln) in keys]


def remove(text):
    header, body = split(text)
    return "".join(strip_block(header)) + body


def entries(text):
    """Entry title lines (with their depth slashes), in order."""
    return [ln.strip() for ln in text.splitlines() if ln.lstrip(" \t").startswith("/")]


def managed(text):
    header, _ = split(text)
    return any(ln.startswith(BEGIN) for ln in header)


def active_globals(text):
    header, _ = split(text)
    res = {}
    for ln in header:
        k = option_key(ln)
        if k:
            res.setdefault(k, []).append(ln.strip())
    return res


def verify(old, new, expect_block=None, our_keys=None):
    """Raise ValueError unless NEW is a safe edit of OLD:
      * the entries section (first entry line to EOF) is byte-identical, so is the entry list;
      * outside our block every original header line survives byte for byte, possibly behind MARK;
      * none of OUR keys is active twice (Limine takes one value; a second wallpaper would even be
        picked at random), apart from the REPEATED ones inside our block. Keys we do not set are not judged at all."""
    _, ob = split(old)
    _, nb = split(new)
    if ob != nb:
        raise ValueError("entries section changed (must be byte-identical)")
    if entries(old) != entries(new):
        raise ValueError("entry list changed")
    if not entries(new):
        raise ValueError("no boot entries found")
    if remove(new) != remove(old):
        raise ValueError("an original header line would not survive byte for byte")
    nh, _ = split(new)
    ours = []
    inside = False
    for ln in nh:
        st = ln.rstrip("\r\n")
        if st.startswith(BEGIN):
            inside = True
        elif st.startswith(END):
            inside = False
        elif inside and option_key(ln):
            ours.append(option_key(ln))
    if our_keys is None:
        our_keys = set(ours)
    g = active_globals(new)
    dup = sorted(k for k in our_keys if len(g.get(k, [])) > (max(1, ours.count(k)) if k in REPEATED else 1))
    if dup:
        raise ValueError("our keys would be active twice: %s" % ", ".join(dup))
    if expect_block is True and not managed(new):
        raise ValueError("managed block missing")
    if expect_block is False and managed(new):
        raise ValueError("managed block still present")


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    try:
        if cmd == "apply":
            old = read_text(argv[2])
            blk = read_text(argv[3])
            new = apply(old, blk)
            verify(old, new, expect_block=True)
            write_text(argv[4], new)
            g = active_globals(new)
            print(json.dumps({"entries": len(entries(new)), "conflicts": conflicts(old, blk),
                              "commented_out": [ln.strip() for ln in new.splitlines() if ln.startswith(MARK)],
                              "wallpaper": g.get("wallpaper"),
                              "other_globals": sorted(k for k in g if k not in set(block_keys(blk)))}))
        elif cmd == "remove":
            old = read_text(argv[2])
            new = remove(old)
            verify(old, new, expect_block=False, our_keys=set())
            write_text(argv[3], new)
            print(json.dumps({"entries": len(entries(new))}))
        elif cmd == "check":
            t = read_text(argv[2])
            ents = entries(t)
            g = active_globals(t)
            unknown = [k for k in g if k not in KNOWN_GLOBALS]   # informational only: the file is not ours
            print(json.dumps({"entries": ents, "managed": managed(t), "globals": g, "unknown": unknown}, indent=1))
            return 1 if not ents else 0
        elif cmd == "verify":
            exp = None
            if "--expect-block" in argv:
                exp = True
            if "--expect-no-block" in argv:
                exp = False
            verify(read_text(argv[2]), read_text(argv[3]), exp)
            print("ok")
        else:
            print(__doc__)
            return 64
    except (OSError, ValueError, UnicodeError) as e:
        print("limineconf: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
