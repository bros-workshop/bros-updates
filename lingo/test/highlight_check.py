#!/usr/bin/env python3
"""Read foreground cells from an isolated zsh PTY and verify shared command recognition."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

from vt import drive

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lingo/lib"))
from lingo import highlight, prefs, term


def foregrounds(screen, invocation):
    for row in screen.grid:
        text = "".join(char for char, _ in row)
        offset = text.find(invocation)
        if offset >= 0:
            return [style for _, style in row[offset:offset + len(invocation)]]
    raise AssertionError(f"Input missing from terminal: {invocation!r}\n{screen.text()}")


def main():
    current = highlight.Recognizer()
    valid = (
        "bro lock",
        "bro make the wallpapers infinite",
        "bro lock --status",
        "bro lock set --preview background prism",
        'bro lock set slide_text "Hello there"',
        "bro set lock rainglass",
        "bro set bouncer background prism",
        "bro set sound volume 40",
        "bro try effects portal",
        "bro get lock scene",
        "bro set wallpaper mode continuation",
        "bro set wallpaper continuation",
        "bro set little bro height 72",
        "bro set bruddy off",
        "bro little bro hide",
        "bro set little bro off",
    )
    invalid = (
        "bro lock set background prisim",
        "bro shelf set profile cockpitx",
        "bro set lock prisim",
        "bro set loxk prism",
        "bro set sound volume 401",
        "bro set bruddy height 72",
        "bro bruddy hide",
    )
    assert all(current.valid(line) for line in valid)
    assert not any(current.valid(line) for line in invalid)
    for bg in ("#0b0d12", "#757575", "#808080", "#f4f1ea"):
        palette = dict(term.GOLDEN, bg=bg)
        ramp = highlight.command_ramp(palette)
        assert min(prefs.contrast(color, bg) for color in ramp) >= 4.5
        assert highlight.sample(tuple(ramp), 8)[-1] == ramp[-1]
    if not shutil.which("zsh"):
        return
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        rc = home / ".zshrc"
        rc.write_text(f'__bro_term_shell=1\nPROMPT="❯ "\nsource {ROOT}/lingo/shell/zsh/bro.zsh\n')
        env = dict(
            PATH=os.environ.get("PATH", "/usr/bin"), HOME=tmp, ZDOTDIR=tmp,
            TERM="xterm-256color", LANG="C.UTF-8", HYPRBRO_ROOT=str(ROOT),
            LINGO_NO_ANIM="1", LINGO_COLOR="truecolor",
        )
        for invocation in (*valid[:2], valid[5], valid[7], *valid[-4:], invalid[0], invalid[1], *invalid[-3:]):
            screen, _, _ = drive(["zsh", "-i"], [invocation], cols=110, rows=14, env=env, settle=0.45)
            colors = set(re.findall(r"38;2;\d+;\d+;\d+", " ".join(foregrounds(screen, invocation))))
            assert len(colors) == (len(invocation) if invocation in valid else 0), (invocation, colors)
        env["LINGO_COLOR"] = "256"
        screen, _, _ = drive(["zsh", "-i"], [valid[0]], cols=110, rows=14, env=env, settle=0.45)
        styles = " ".join(foregrounds(screen, valid[0]))
        assert not re.search(r"38;2;", styles), styles
        assert set(re.findall(r"38;5;\d+", styles)) == {"38;5;205", "38;5;220", "38;5;135"}, styles
    print("Command recognition, contrast, truecolor cells and three-band fallback passed.")


if __name__ == "__main__":
    main()
