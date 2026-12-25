"""bro term — the HyprBro terminal: kitty dressed in the riding deck (smoked glass, house fonts, rainbow MOTD,
prompt segment, the move palette on CTRL+Space), without touching your own shell or kitty config.

Files: $HYPRBRO_CONFIG/lingo/kitty.conf (generated from the deck by lingo's hooks and by `bro term` when
missing or stale), $HYPRBRO_CONFIG/lingo/kitty-local.conf (yours, included last). Shell setup comes from
lingo/shell/<shell>/ and is passed per launch (fish -C, zsh ZDOTDIR, bash --rcfile): nothing global.
"""
import colorsys
import json
import os
import re
import shutil
import subprocess
import sys
import time

from . import env, state, term, ui

CLASS = "hyprbro-term"
GROUP = "hyprbro-term-"   # + $WAYLAND_DISPLAY: one warm kitty per desktop session
ANSI_HUES = {"red": 0, "yellow": 55, "green": 130, "cyan": 185, "blue": 225, "magenta": 290}
ORDER = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"]


# ------------------------------------------------------------------------------------------- levels
def level() -> str:
    if (env.state_dir() / "bailed").exists():
        return "bailed"
    for p in (env.state_dir() / "send",):
        try:
            v = p.read_text().strip()
            if v in ("full-send", "chill", "locked-in"):
                return v
        except OSError:
            pass
    return os.environ.get("HYPRBRO_SEND") or "full-send"


# ------------------------------------------------------------------------------------------- colors
def _hsv(h):
    r, g, b = (x / 255 for x in term.hex_rgb(h))
    return colorsys.rgb_to_hsv(r, g, b)


def _from_hsv(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, max(0, min(1, s)), max(0, min(1, v)))
    return term.rgb_hex((r * 255, g * 255, b * 255))


def ansi16(pal: dict, deck: dict) -> dict:
    """16 terminal colors from the deck: palette.terminal wins; else each ANSI hue takes the deck's rainbow
    color within 35° of it (so red stays red for diffs), else a synthesized one. Neutral decks stay gray-ish."""
    tp = (deck.get("palette") or {}).get("terminal") or {}
    rb = pal["rainbow"]
    normal, bright = {}, {}
    for name, h0 in ANSI_HUES.items():
        best, bd = None, 999
        for c in rb:
            h, s, v = _hsv(c)
            d = min(abs(h * 360 - h0), 360 - abs(h * 360 - h0))
            if s > 0.25 and d < bd:
                best, bd = c, d
        if best and bd <= 35:
            h, s, v = _hsv(best)
            normal[name] = _from_hsv(h, min(s, 0.78), max(0.78, min(v, 0.95)))
        else:
            normal[name] = _from_hsv(h0 / 360, 0.6, 0.85)
        bright[name] = term.mix(normal[name], "#ffffff", 0.28)
    normal["black"] = term.mix(pal["bg"], pal["fg"], 0.16)
    bright["black"] = term.mix(pal["bg"], pal["muted"], 0.75)
    normal["white"] = term.mix(pal["fg"], pal["muted"], 0.35)
    bright["white"] = term.mix(pal["fg"], "#ffffff", 0.5)
    for k, v in (tp.get("normal") or {}).items():
        if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", v) and k in ORDER:
            normal[k] = v[:7]
    for k, v in (tp.get("bright") or {}).items():
        if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", v) and k in ORDER:
            bright[k] = v[:7]
    return {"normal": normal, "bright": bright}


def mono_font(deck: dict) -> tuple[str, float]:
    """(family, size) from the deck's fit.font_mono, resolved to an installed family."""
    spec = ((deck.get("fit") or {}).get("font_mono") or "JetBrains Mono 11").strip()
    m = re.match(r"^(.*?)\s+([0-9.]+)$", spec)
    fam, size = (m.group(1), float(m.group(2))) if m else (spec, 11.0)
    cands = [fam, "JetBrainsMono Nerd Font", "JetBrains Mono", "monospace"]
    have = None
    if shutil.which("fc-list"):
        try:
            have = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.TimeoutExpired):
            have = None
    for c in cands:
        if have is None or c == "monospace" or any(c in line.split(",") for line in have.splitlines()):
            return c, size + 0.5
    return "monospace", size + 0.5


# ------------------------------------------------------------------------------------------- kitty.conf
def kitty_conf(lvl: str | None = None) -> str:
    lvl = lvl or level()
    p = term.load_palette()
    try:
        deck = json.loads(env.deck_file().read_text())
    except (OSError, ValueError):
        deck = {}
    a = ansi16(p, deck)
    fam, size = mono_font(deck)
    bg = term.mix(p["bg"], "#000000", 0.25)  # a touch deeper than the deck bg: the glass reads darker
    # how solid the glass is, and the cards on it
    glass, card = {"full-send": (0.41, 0.52), "chill": (0.52, 0.6), "locked-in": (0.88, 0.82),
                   "bailed": (1.0, 1.0)}.get(lvl, (0.44, 0.54))
    neutral = p.get("neutral")
    if neutral:
        glass = card = 1.0  # color-true decks: opaque, no tint from what's behind
    accent, accent2 = p["accent"], p["accent2"]
    from . import highlight, prefs
    fallback = prefs._readable(highlight.FALLBACK, bg, 4.5)
    L = [f"# HyprBro terminal (bro term) — generated by lingo from deck '{p.get('deck') or 'default'}' at level {lvl}.",
         "# Don't edit: it is rewritten on every deck/level change. Your own lines go in kitty-local.conf next to it.",
         "",
         f"font_family      family=\"{fam}\"",
         "bold_font        auto", "italic_font      auto", "bold_italic_font auto",
         f"font_size        {size:g}",
         "disable_ligatures cursor",
         "modify_font      cell_height 112%",
         "",
         "# smoked glass: translucent default background (Hyprland blurs what's behind it); the panel color",
         "# lingo paints cards and the palette with is translucent too. The background color stays off that list:",
         "# kitty then applies the glass twice to the text and once to the padding, and a frame shows around the text",
         f"background_opacity {glass:g}",
         "dynamic_background_opacity yes",
         f"transparent_background_colors {p['surface']}@{card:g}",
         "",
         f"foreground {p['fg']}", f"background {bg}",
         f"selection_foreground {p['bg']}", f"selection_background {accent}",
         f"cursor {accent}", f"cursor_text_color {p['bg']}",
         f"url_color {accent2}", "url_style curly",
         f"active_border_color {accent}", f"inactive_border_color {p['surface']}",
         "",
         "# the rainbow `bro`: a kitty marker (term/kitty_marker.py, switched on per window by the watcher) colors",
         "# `bro` at the prompt in the deck's rainbow, and the whole command once bro understands it",
         f"mark1_foreground {fallback[0]}",
         f"mark2_foreground {fallback[1]}",
         f"mark3_foreground {fallback[2]}",
         f"mark1_background {bg}", f"mark2_background {bg}", f"mark3_background {bg}",
         f"watcher {env.STABLE_LINGO / 'term' / 'kitty_watcher.py'}",
         ""]
    for i, n in enumerate(ORDER):
        L.append(f"color{i:<2} {a['normal'][n]}")
    for i, n in enumerate(ORDER):
        L.append(f"color{i + 8:<2} {a['bright'][n]}")
    L += ["",
          "window_padding_width 14 18",
          "hide_window_decorations yes",
          "confirm_os_window_close 0",
          "cursor_shape beam", "cursor_beam_thickness 2",
          # chill/locked-in/bailed: no animated flourishes
          f"cursor_trail {3 if lvl == 'full-send' and not neutral else 0}",
          "cursor_trail_decay 0.08 0.3",
          f"cursor_blink_interval {0.6 if lvl == 'full-send' else 0}",
          "",
          "tab_bar_edge top", "tab_bar_style powerline", "tab_powerline_style slanted",
          f"tab_bar_background {bg}",
          f"active_tab_foreground {p['bg']}", f"active_tab_background {accent}", "active_tab_font_style bold",
          f"inactive_tab_foreground {p['muted']}", f"inactive_tab_background {p['surface']}",
          "",
          "# the HyprBro shell setup keys off this (prompt segment, CTRL+Space palette, MOTD)",
          "env HYPRBRO_TERM=1",
          f"env HYPRBRO_ROOT={env.STABLE_ROOT}",
          "",
          "# CTRL+SHIFT+/ — the map of everything, in a pager over this window",
          f"map ctrl+shift+slash launch --type=overlay --title 'bro what' sh -c 'FORCE_COLOR=3 \"{env.STABLE_LINGO}/bin/bro-what\" | less -R'",
          ""]
    local = env.lingo_config() / "kitty-local.conf"
    L.append(f"include {local}")
    return "\n".join(L) + "\n"


def conf_path():
    return env.lingo_config() / "kitty.conf"


def rainbow_file():
    return env.lingo_state() / "rainbow"


def write_rainbow() -> None:
    """24 steps of the deck's gradient (one #hex per line) for the shells' live `bro` highlight."""
    p = term.load_palette()
    cols = p["text"]
    text = "\n".join(term.along(cols, i / 23) for i in range(24)) + "\n"
    _write_gradient(rainbow_file(), text)
    from .highlight import command_ramp
    _write_gradient(env.lingo_state() / "command-rainbow", "\n".join(command_ramp(p)) + "\n")


def _write_gradient(path, text):
    try:
        if path.read_text() == text:
            return
    except OSError:
        pass
    env.atomic_write(path, text)


def write_conf(lvl: str | None = None) -> bool:
    """Write kitty.conf when it changed. True if written."""
    try:
        write_rainbow()
    except OSError:
        pass
    clear_motd_cache()  # the banner shows the deck and the level
    text = kitty_conf(lvl)
    f = conf_path()
    try:
        if f.read_text() == text:
            return False
    except OSError:
        pass
    env.atomic_write(f, text)
    loc = env.lingo_config() / "kitty-local.conf"
    if not loc.exists():
        env.atomic_write(loc, "# Your own kitty settings for the HyprBro terminal (bro term). Kept across updates.\n")
    return True


def _same_session(pid: int) -> bool:
    """Only terminals of THIS desktop session and home (a nested test never signals the live desktop's kitties)."""
    try:
        with open(f"/proc/{pid}/environ", "rb") as f:
            envs = dict(x.split(b"=", 1) for x in f.read().split(b"\0") if b"=" in x)
    except OSError:
        return False
    mine = {k: os.environ.get(k, "").encode() for k in ("WAYLAND_DISPLAY", "HOME")}
    return all(envs.get(k.encode(), b"") == v for k, v in mine.items())


def term_pids() -> list[int]:
    """kitty processes that are HyprBro terminals (--class hyprbro-term) of this session and home."""
    out = []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/cmdline", "rb") as f:
                argv = f.read().split(b"\0")
        except OSError:
            continue
        if argv and os.path.basename(argv[0]) in (b"kitty", b"kitty.bin") and b"--class" in argv:
            i = argv.index(b"--class")
            if i + 1 < len(argv) and argv[i + 1] in (CLASS.encode(), b"hyprbro-palette") and _same_session(int(d)):
                out.append(int(d))
    return out


def _takes_usr1(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/status") as f:
            return any(int(line.split()[1], 16) & 0x200 for line in f if line.startswith(("SigBlk:", "SigCgt:")))
    except OSError:
        return False


def reload_terms() -> int:
    """SIGUSR1 to running HyprBro terminals: kitty re-reads its config files (colors, opacity) live.
    The signal ends a kitty that is still starting, so that one gets it as soon as it holds the signal."""
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return 0
    import signal
    n, end = 0, time.monotonic() + 2
    for pid in term_pids():
        while not (ready := _takes_usr1(pid)) and os.path.exists(f"/proc/{pid}") and time.monotonic() < end:
            time.sleep(0.05)
        try:
            if ready:
                os.kill(pid, signal.SIGUSR1)
                n += 1
        except OSError:
            pass
    return n


# ------------------------------------------------------------------------------------------- launch
def user_shell() -> str:
    """Your login shell (the passwd entry), not $SHELL: the key's command is written at install time, and the
    shell that runs an install may be a tool's (a zsh started by an agent must not become your terminal's)."""
    try:
        import pwd
        sh = pwd.getpwuid(os.getuid()).pw_shell
    except (KeyError, ImportError):
        sh = ""
    if sh and os.path.basename(sh) not in ("nologin", "false") and os.access(sh, os.X_OK):
        return sh
    return os.environ.get("SHELL") or "/bin/bash"


def shell_argv(shell: str) -> tuple[list[str], dict]:
    name = os.path.basename(shell)
    sh = env.STABLE_LINGO / "shell"
    extra = {}
    if name == "fish":
        # __bro_term_shell (not exported): this shell, and only this one, gets the cosmetics
        return [shell, "-C", f"set -g __bro_term_shell 1; source {sh / 'fish' / 'hyprbro-lingo.fish'}"], extra
    if name == "zsh":
        # via `env` in the command itself: a single-instance kitty gives new windows its own environment
        return ["env", f"HYPRBRO_ZDOTDIR_ORIG={os.environ.get('ZDOTDIR', '')}", f"ZDOTDIR={sh / 'zsh' / 'term'}",
                shell, "-i"], extra
    if name == "bash":
        return [shell, "--rcfile", str(sh / "bash" / "term.bashrc"), "-i"], extra
    return [shell, "-i"], extra


def single_instance() -> bool:
    """One warm kitty process for every HyprBro terminal: the 2nd, 3rd… open in ~30 ms. LINGO_TERM_SINGLE=0 opts out."""
    return os.environ.get("LINGO_TERM_SINGLE", "1") != "0"


def kitty_argv(shell: str | None, cmd: list[str] | None, palette: bool = False) -> tuple[list[str], dict]:
    kitty = shutil.which("kitty") or "kitty"
    argv = [kitty]
    if single_instance() and not palette and level() != "bailed":
        # kitty's single-instance socket is per user and group, shared by every session of that user: the group
        # carries the Wayland display so a nested session (or a second login) never opens windows in another one
        argv += ["--single-instance", "--instance-group", f"{GROUP}{os.environ.get('WAYLAND_DISPLAY', 'x')}"]
    argv += ["--class", "hyprbro-palette" if palette else CLASS, "--title", "bro"]
    uconf = env.config_home() / "kitty" / "kitty.conf"
    if uconf.is_file():
        argv += ["--config", str(uconf)]
    argv += ["--config", str(conf_path())]
    lvl = level()
    if lvl == "bailed":
        argv += ["--override", "background_opacity=1"]
    if palette:
        argv += ["--override", "initial_window_width=96c", "--override", "initial_window_height=18c",
                 "--override", "remember_window_size=no"]
    argv += ["--directory", os.environ.get("HOME", "~")]
    envx = {"HYPRBRO_TERM": "1", "HYPRBRO_ROOT": str(env.ROOT)}
    if palette:
        argv += [str(env.LINGO / "bin" / "bro-palette")]
        envx["HYPRBRO_PALETTE_WINDOW"] = "1"
    elif cmd:
        argv += cmd
    else:
        sa, extra = shell_argv(shell or user_shell())
        argv += sa
        envx.update(extra)
    return argv, envx


def launch_command(shell: str | None = None) -> str:
    """The HyprBro terminal as one shell command line (the Hyprland key runs this: no bash/python on the way).
    The instance group is expanded by the shell at launch time, from the session's own WAYLAND_DISPLAY."""
    import shlex
    argv, envx = kitty_argv(shell, None)
    out = []
    for a in argv:
        if a.startswith(GROUP):
            out.append(f'"{GROUP}${{WAYLAND_DISPLAY:-x}}"')
        else:
            out.append(shlex.quote(a))
    return " ".join(out)


TERM_SUBS = {"art", "text", "pink", "set", "unset"}


def _apply_prefs() -> None:
    """A text/welcome setting changed: the profile's mark colors, the shells' rainbow, the pre-drawn welcome,
    and this session's open HyprBro terminals (SIGUSR1) follow at once."""
    try:
        write_conf()
        reload_terms()
    except OSError:
        pass


def cli_prefs(argv) -> int:
    """bro term set KEY VALUE | unset KEY | text [NAME] | pink [N|more|less|none]"""
    import json
    from . import prefs
    p = term.Paint()
    ok, why = env.env_sane()
    sub, rest = argv[0], argv[1:]

    def show(key):
        v, where = prefs.get(key)
        return f"{key} = {json.dumps(v)} ({where})"
    try:
        if sub == "text" and not rest:
            cur = prefs.value("text")
            print(p.markup(f"  The HyprBro terminal's text: **{cur}**"))
            pal = term.load_palette()
            for k in prefs.SPEC["text"]["values"]:
                g = prefs.text_gradient(pal, k)
                print("   " + (p.gradient(f"{k:<10}", g, bold=(k == cur))) + "  " + p.dim(TEXT_ABOUT[k]))
            print(p.markup(f"  pink bias **{prefs.value('pink_bias'):g}** · `bro term text deck` · `bro more pink`"))
            return 0
        if sub == "pink" and not rest:
            print(show("pink_bias"))
            return 0
        if not ok:
            print(f"bro term {sub}: refusing to write outside HOME ({why})", file=sys.stderr)
            return 78
        if sub == "text":
            prefs.put("text", rest[0])
        elif sub == "pink":
            v = rest[0].lower()
            cur = prefs.value("pink_bias")
            v = {"more": cur + 0.15, "less": cur - 0.15, "none": 0, "off": 0, "default": 0.25}.get(v, v)
            prefs.put("pink_bias", v)
        elif sub == "set":
            if len(rest) < 2:
                print("usage: bro term set KEY VALUE", file=sys.stderr)
                return 64
            try:
                val = json.loads(rest[1])
            except ValueError:
                val = rest[1]
            prefs.put(rest[0], val)
        elif sub == "unset":
            if not rest:
                print("usage: bro term unset KEY", file=sys.stderr)
                return 64
            prefs.unset(rest[0])
    except ValueError as e:
        print(f"bro term {sub}: {e}", file=sys.stderr)
        return 64
    _apply_prefs()
    key = {"text": "text", "pink": "pink_bias"}.get(sub, rest[0] if rest else "")
    if key in prefs.SPEC:
        g = term.load_palette()["text"]
        print("  " + p.gradient(show(key), g, bold=True))
    return 0


TEXT_ABOUT = {"rainbow": "every color, pink first (the default)", "deck": "the deck's own colors",
              "synthwave": "pink, violet, blue, cyan", "sunset": "gold, orange, pink, violet",
              "ice": "white, cyan, blue, violet", "candy": "pastel pink, lilac, mint, sky"}


def cli_term(argv) -> int:
    if argv[:1] == ["art"]:
        from . import welcome
        return welcome.cli_art(argv[1:])
    if argv[:1] and argv[0] in ("text", "pink", "set", "unset"):
        return cli_prefs(argv)
    if argv[:1] == ["preview"]:
        from . import preview
        return preview.main(argv[1:])
    shell, cmd, palette, dry, show = None, None, False, False, False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            from . import catalog
            from .what import _help
            return _help(catalog.load(), "term", term.Paint())
        if a == "--":
            cmd = argv[i + 1:]
            break
        if a == "--shell" and i + 1 < len(argv):
            shell = shutil.which(argv[i + 1]) or argv[i + 1]
            i += 1
        elif a == "--palette":
            palette = True
        elif a == "--dry-run":
            dry = True
        elif a == "--print-config":
            show = True
        else:
            cmd = argv[i:]
            break
        i += 1
    if show:
        sys.stdout.write(kitty_conf())
        return 0
    kv, envx = kitty_argv(shell, cmd, palette)
    if dry:
        print(" ".join(f"{k}={v}" for k, v in envx.items()) + " " + " ".join(_q(x) for x in kv))
        return 0
    ok, why = env.env_sane()
    if not ok:
        print(f"bro term: refusing to write config outside HOME ({why})", file=sys.stderr)
        return 78
    try:
        if not conf_path().exists():  # the hooks keep it fresh (and recorded); just make sure there is one
            write_conf()
    except OSError as e:
        print(f"bro term: can't write {conf_path()}: {e}", file=sys.stderr)
        return 1
    if not shutil.which("kitty"):
        print("bro term: kitty isn't installed (pacman -S kitty)", file=sys.stderr)
        return 1
    e = dict(os.environ, **envx)
    # detach: the terminal outlives this command
    subprocess.Popen(kv, env=e, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return 0


def _q(s: str) -> str:
    return s if re.fullmatch(r"[\w@%+=:,./-]+", s) else "'" + s.replace("'", "'\\''") + "'"


# ------------------------------------------------------------------------------------------- motd + prompt
def motd_cache_dir():
    return env.lingo_cache() / "motd"


def clear_motd_cache() -> None:
    try:
        from . import welcome
        welcome.refresh()
    except Exception:  # noqa: BLE001
        pass
    d = motd_cache_dir()
    try:
        for f in d.glob("*.ans"):
            f.unlink()
    except OSError:
        pass


def motd(argv) -> int:
    """The banner. --static: no sweep. --prerender COLS: draw it for a terminal COLS wide into the cache (the
    shells `cat` that at startup — no python before the prompt — and pre-draw the next one in the background)."""
    if "--prerender" in argv:
        i = argv.index("--prerender")
        cols = argv[i + 1] if i + 1 < len(argv) else "80"
        if not cols.isdigit() or not env.env_sane()[0]:
            return 64
        import io
        buf = io.StringIO()
        old = sys.stdout
        os.environ["LINGO_WIDTH"] = cols
        os.environ.setdefault("FORCE_COLOR", "3")
        try:
            sys.stdout = buf
            _motd(["--static"])
        finally:
            sys.stdout = old
        env.atomic_write(motd_cache_dir() / f"{cols}.ans", buf.getvalue())
        return 0
    return _motd(argv)


def _motd(argv) -> int:
    from . import catalog, what
    p = term.Paint()
    lvl = level()
    cat = catalog.load()
    st = {"deck": state.deck(), "send": state.send(), "bail": state.bail()}
    if lvl != "bailed" and st["send"].get("level") != lvl:
        st["send"]["level"] = lvl
    wm, wmw = ui.wordmark(p)
    tip = what.tip(cat, advance=True)
    W = p.width
    right = [p.bold(p.fg(p.fgc, "a Hyprland desktop that goes hard")) if p.color else "a Hyprland desktop that goes hard",
             ui.state_line(p, st),
             p.dim("CTRL+Space ") + p.accent("the move palette") + p.dim(" · ") + p.accent("bro what") + p.dim(" the map")]
    side = W >= wmw + 6 + 40
    lines = [""]
    if side:
        for i, l in enumerate(wm):
            lines.append(l + ("    " + right[i] if i < len(right) else ""))
    else:
        lines += wm + ["  " + r for r in right]
    if tip:
        tl = p.wrap(tip, max(30, min(W, 100) - 10))
        lines.append("")
        lines.append("  " + p.accent2(p.i("tip") + " tip  ") + tl[0])
        lines += ["        " + x for x in tl[1:]]
    lines.append("")
    animate = (p.color and lvl == "full-send" and sys.stdout.isatty() and os.environ.get("LINGO_NO_ANIM") != "1"
               and "--static" not in argv and "--sweep" in argv and p.unicode)
    if animate:
        _sweep(p, wm, lines)
    else:
        term.out(lines)
    return 0


def _sweep(p, wm, lines):
    """One-shot: a white-hot band sweeps across the wordmark (~0.35 s), then the static frame. full-send only.
    Everything is printed first; only the wordmark's cells are redrawn in place, then the cursor goes back."""
    out = sys.stdout
    rows = len(wm)
    plain = [term.strip_ansi(l) for l in wm]
    below = len(lines) - 1 - rows  # printed lines under the wordmark
    out.write("\x1b[?25l" + "\n".join(lines) + "\n")
    try:
        for f in range(15):
            band = -0.15 + 1.3 * f / 14
            buf = [f"\x1b[{len(lines) - 1}A"]
            for r in range(rows):
                row = plain[r]
                w = max(1, len(row))
                vis = [c for c in row if c != " "]
                nv = max(1, len(vis) - 1)
                seg, k = [], 0
                for x, ch in enumerate(row):
                    if ch == " ":
                        seg.append("\x1b[C")  # leave the cell alone
                        continue
                    base = term.along(p.grad, k / nv)
                    k += 1
                    if r == 3:  # the floor reflection stays dim
                        seg.append(p._c(term.mix(base, p.pal["bg"], 0.8), 38) + ch)
                        continue
                    glow = max(0.0, 1 - abs(x / w - band) / 0.12)
                    seg.append(p._c(term.mix(base, "#ffffff", min(1.0, 0.75 * glow + (0.28, 0.1, 0.0)[r])), 38) + "\x1b[1m" + ch)
                buf.append("\r" + "".join(seg) + "\x1b[0m\n")
            if below > 0:
                buf.append(f"\x1b[{below}B")
            out.write("".join(buf) + "\r")
            out.flush()
            time.sleep(0.024)
        out.write(f"\x1b[{len(lines) - 1}A\r" + "\n".join(wm) + "\n" + (f"\x1b[{below}B" if below > 0 else "") + "\r")
    finally:
        out.write("\x1b[?25h")
        out.flush()


def prompt(argv) -> int:
    """The prompt segment as text (scripts; the shells build it natively for speed)."""
    d = state.deck().get("name")
    lvl = level()
    sym = {"full-send": "▶", "chill": "≈", "locked-in": "◎", "bailed": "⏻"}.get(lvl, "")
    print(" ".join(x for x in (("◆ " + d) if d else "", f"{sym} {lvl}") if x))
    return 0
