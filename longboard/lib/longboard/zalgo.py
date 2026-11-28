"""Zalgo text: stack combining marks on a string, at a chosen intensity, with a legibility cap.

    zalgo("slide to unlock", 0.4, seed=7)      -> 's̷l̈i̊d̷e to unlock'-ish (deterministic per seed)
    strip(that)                                -> 'slide to unlock'

Design rules (tested in longboard/test/test_zalgo.py):
- **Font-safe by default.** `marks="safe"` uses only the combining marks that every house font has a glyph
  for: Inter (UI), JetBrains Mono (terminal) and Noto Sans (cards and renders), checked with fontTools on
  2026-11-26 (19 marks, `SAFE_*` below). A missing mark means a tofu box or a fallback font swapping the
  letter's face, which is the wrong kind of broken. `marks="wide"` adds the classic Zalgo marks that
  Noto Sans / Noto Sans Mono / DejaVu cover (for our own renders with those fonts, never for UI text).
- **Legible.** At most `cap` marks per letter (2 above, 1 below, 1 overlay at most), only on letters and
  digits (never on spaces, punctuation or existing marks), and overlays (the strike-through solidus) on
  at most `OVERLAY_CAP` of the letters. The plain text is always recoverable: strip(zalgo(s)) == NFC(s).
- **Deterministic and monotone.** Each letter's marks come from a hash of (seed, position, letter), not a
  global RNG, so the same input gives the same output on every machine, and raising the intensity only ever
  ADDS marks: animating 0 -> 1 reads as corruption creeping in, never as marks jumping around.
- `creep` biases the corruption along the string (> 0: heavier toward the end, < 0: toward the start).
"""
from __future__ import annotations

import hashlib
import math
import unicodedata

# The 19 marks present in Inter, JetBrains Mono and Noto Sans (see module docstring).
SAFE_ABOVE = "̀́̂̃̄̆̇̈̉̊̌̏"
SAFE_BELOW = "̧̨̣̦"
SAFE_OVERLAY = "̷̸"          # short / long solidus overlay: the "s̷l̷i̷d̷e̷" strike
SAFE_SIDE = "̛"                   # horn (attached, sits to the right of the letter)

# Extra marks for renders in fonts that cover them (Noto Sans, Noto Sans Mono, DejaVu Sans): the classic
# tall-stack Zalgo set. Never use these for text drawn in Inter or JetBrains Mono.
WIDE_ABOVE = SAFE_ABOVE + "̅̋̍̎̐̑̒̓̔̽͂͆͊͋͌͐͑͗"
WIDE_BELOW = SAFE_BELOW + "̖̗̘̙̜̝̞̟̠̤̥̩̪̫̬̭̮̯̰̱̲̳̹̺̻̼͇͈͉͍͎͓͔͕͖͙͚"
WIDE_OVERLAY = SAFE_OVERLAY + "̴̵̶"

# Everything Inter draws itself (fontTools, Inter 4.1, 2026-11-26), for text drawn in Inter only (the UI font:
# bouncer's labels, GTK). Marks a font lacks come from a fallback font in a separate run: they lose their
# attachment and, with letter-spacing, scatter like punctuation. Includes the small letters above (U+0363-036F).
INTER_ABOVE = SAFE_ABOVE + "\u0313\u0342\u0343\u0346\u034a\u034b\u034c\u0350\u0351\u0352\u0357\u035b" + \
    "".join(chr(c) for c in range(0x0363, 0x0370))
INTER_BELOW = SAFE_BELOW + "\u032c\u0347\u0348\u0349\u034d\u034e\u0353\u0354\u0355\u0356\u0359\u035a"

MARKSETS = {
    "safe": (SAFE_ABOVE, SAFE_BELOW, SAFE_OVERLAY, SAFE_SIDE),
    "inter": (INTER_ABOVE, INTER_BELOW, SAFE_OVERLAY, SAFE_SIDE),
    "wide": (WIDE_ABOVE, WIDE_BELOW, WIDE_OVERLAY, SAFE_SIDE),
}
ALL_MARKS = frozenset(WIDE_ABOVE + WIDE_BELOW + WIDE_OVERLAY + SAFE_SIDE + INTER_ABOVE + INTER_BELOW)

# Named intensities (bro zalgo --level). "whisper" is what Zalgo uses on words people must read at a glance
# (the lock screen's slide text); "heavy" is for decorative type only.
LEVELS = {"whisper": 0.18, "light": 0.32, "medium": 0.5, "heavy": 0.75, "max": 1.0}

MAX_ABOVE, MAX_BELOW, MAX_OVERLAY = 2, 1, 1
HARD_CAP = MAX_ABOVE + MAX_BELOW + MAX_OVERLAY       # 4 marks per letter, never more (legible text)
# legible=False ("wreck"): for ONE decorative word people are not meant to read (Zalgo's "slide": onlookers
# should wonder what to unlock). Taller stacks, still deterministic, still strip()-able. Never for UI text.
WRECK_ABOVE, WRECK_BELOW, WRECK_OVERLAY = 6, 3, 1
WRECK_CAP = WRECK_ABOVE + WRECK_BELOW + WRECK_OVERLAY
OVERLAY_CAP = 0.6                                     # at most this share of letters struck through

# When each slot of a switched-on letter fills, after the letter's own threshold: (earliest, latest) delay.
# a0/a1 = first/second mark above, b = below, o = the strike overlay, s = the horn (8% of letters).
SPREAD = {
    "mix": {"a0": (0.0, 0.06), "b": (0.03, 0.35), "o": (0.10, 0.55), "a1": (0.08, 0.6), "s": (0.3, 0.9)},
    "strike": {"o": (0.0, 0.03), "a0": (0.25, 0.7), "b": (0.3, 0.8), "a1": (0.45, 1.1), "s": (0.6, 1.2)},
    "stack": {"a0": (0.0, 0.05), "a1": (0.03, 0.3), "b": (0.02, 0.4), "s": (0.3, 0.9)},
}


def _u(seed, i: int, ch: str, salt: str) -> float:
    """A uniform number in [0, 1) from (seed, position, letter, salt): stable across runs and machines."""
    h = hashlib.blake2b(f"{seed}\x1f{i}\x1f{ch}\x1f{salt}".encode(), digest_size=8).digest()
    return int.from_bytes(h, "big") / 2 ** 64


def _pick(pool: str, u: float) -> str:
    return pool[min(len(pool) - 1, int(u * len(pool)))]


def markable(ch: str) -> bool:
    """Letters and digits only: marks on spaces or punctuation read as dirt, not as Zalgo."""
    return unicodedata.category(ch)[0] in "LN"


def strip(text: str) -> str:
    """Remove every Zalgo mark (the plain text people read; screen readers, search, clipboard)."""
    return unicodedata.normalize("NFC", "".join(c for c in text if c not in ALL_MARKS))


def default_cap(intensity: float) -> int:
    """Marks per letter allowed at an intensity: 1 up to 0.3, 2 up to 0.55, 3 up to 0.8, then 4."""
    return 1 if intensity <= 0.3 else 2 if intensity <= 0.55 else 3 if intensity <= 0.8 else HARD_CAP


def level(value) -> float:
    """A named level ('light') or a number, clamped to 0..1."""
    if isinstance(value, str):
        if value in LEVELS:
            return LEVELS[value]
        value = float(value)
    return max(0.0, min(1.0, float(value)))


def zalgo(text: str, intensity: float | str = "light", seed=0, *, cap: int | None = None,
          marks: str | tuple = "safe", creep: float = 0.0, overlay: bool = True, style: str = "mix",
          legible: bool = True) -> str:
    """Zalgo-fy `text`. intensity 0..1 (or a LEVELS name); same (text, intensity, seed) -> same output.
    style: "mix" (stacks + the odd strike), "strike" (the solidus first: "s̷l̷i̷d̷e̷"), "stack" (no strikes)."""
    if style not in SPREAD:
        raise ValueError(f"style must be one of {', '.join(SPREAD)}")
    k = level(intensity)
    base = strip(text)
    if k <= 0 or not base:
        return base
    above, below, over, side = MARKSETS[marks] if isinstance(marks, str) else marks
    n_above, n_below, hard = (MAX_ABOVE, MAX_BELOW, HARD_CAP) if legible else (WRECK_ABOVE, WRECK_BELOW, WRECK_CAP)
    cap = max(0, min(hard, (default_cap(k) if legible else WRECK_CAP) if cap is None else int(cap)))
    creep = max(-1.0, min(1.0, float(creep)))
    idx = [i for i, c in enumerate(base) if markable(c)]
    n = max(1, len(idx) - 1)
    order = {c: r for r, c in enumerate(above + side + below + over)}
    per: dict[int, list] = {}
    for rank, i in enumerate(idx):
        ch = base[i]
        pos = rank / n if len(idx) > 1 else 0.5
        ki = max(0.0, min(1.0, k * (1 + creep * (2 * pos - 1))))
        if ki <= 0 or cap == 0:
            continue
        # A letter switches on at its own threshold T; each of its slots fills a little later (T + d). All
        # thresholds are fixed per (seed, position, letter), so raising the intensity only ever adds marks
        # (monotone: an animation reads as corruption creeping in, never as marks jumping around), and a
        # letter that switches on gets a small cluster at once (reads as glitch, not as a stray accent).
        T = _u(seed, i, ch, "T") * 0.9
        slots = []
        extra = [("above", above, f"a{j}") for j in range(2, n_above)] + [("below", below, f"b{j}") for j in range(1, n_below)]
        for kind, pool, salt in (("above", above, "a0"), ("above", above, "a1"), ("below", below, "b"),
                                 ("over", over if overlay else "", "o"), ("side", side, "s"), *extra):
            j = int(salt[1:]) if salt[1:].isdigit() else 0
            lo_hi = SPREAD[style].get(salt) or ((0.08 + 0.07 * j, 0.5 + 0.08 * j) if salt[0] in "ab" else None)
            if not pool or lo_hi is None or (kind == "side" and _u(seed, i, ch, "S") > 0.08):
                continue
            lo, hi = lo_hi
            slots.append((kind, T + lo + (hi - lo) * _u(seed, i, ch, salt), _pick(pool, _u(seed, i, ch, salt.upper()))))
        got, seen = [], set()
        for t, kind, m in sorted((t, kind, m) for kind, t, m in slots if t < ki):
            if m not in seen and len(got) < cap:
                got.append((t, kind, m))
                seen.add(m)
        if got:
            per[i] = got
    # at most OVERLAY_CAP of the letters struck through: keep the overlays that appeared first (lowest
    # threshold), so the cap is monotone too
    overs = sorted((t, i) for i, g in per.items() for t, kind, _m in g if kind == "over")
    allowed = int(OVERLAY_CAP * len(idx) + 1e-9)
    for _t, i in overs[allowed:]:
        per[i] = [x for x in per[i] if x[1] != "over"]
    out = []
    for i, ch in enumerate(base):
        out.append(ch)
        if i in per:
            out.extend(sorted((m for _t, _k, m in per[i]), key=lambda m: order.get(m, 99)))
    return "".join(out)


def stats(s: str) -> dict:
    """Marks per letter (max), share of letters with marks, share struck through: the legibility numbers."""
    per, cur, letters, struck_letters, marked = [], 0, 0, 0, 0
    over = set(WIDE_OVERLAY)
    has_over = False
    for c in s + "\0":
        if c in ALL_MARKS:
            cur += 1
            has_over = has_over or c in over
            continue
        if letters or cur:
            per.append(cur)
            marked += cur > 0
            struck_letters += has_over
        cur, has_over = 0, False
        if c != "\0" and markable(c):
            letters += 1
    letters = max(1, letters)
    return {"max_marks": max(per or [0]), "marked": marked / letters, "struck": struck_letters / letters}


# ASCII stand-ins for a "scramble" frame: one letter briefly becomes its lookalike (every font has these).
LOOKALIKE = {"s": "5", "l": "1", "i": "!", "e": "3", "o": "0", "a": "4", "t": "7", "b": "8", "g": "9", "z": "2"}


def glitch_frames(word: str, n: int = 10, seed="frames", *, scramble_every: int = 4, marks: str = "inter") -> list[str]:
    """Frames for a word that glitches in place (Zalgo's "slide"): each frame wrecked anew (legible=False),
    intensity breathing between 0.8 and 1, every `scramble_every`-th frame one letter swapped for its ASCII
    lookalike, and one frame in between a stuttered letter ("sliide"). Frame 0 is never scrambled (it is the still frame for less motion / static renderers).
    Deterministic per seed. Play them no faster than 2.5 frames per second (photosensitivity: a frame change
    swaps a few thin marks in a small area; it is not a flash, but keep it calm)."""
    out = []
    base = strip(word)
    for i in range(n):
        k = 0.8 + 0.2 * (0.5 + 0.5 * math.cos(i * 2.4))
        w = base
        if i and scramble_every and i % scramble_every == 0:
            pos = [j for j, c in enumerate(base) if c.lower() in LOOKALIKE]
            if pos:
                j = pos[int(_u(seed, i, base, "swap") * len(pos))]
                w = base[:j] + LOOKALIKE[base[j].lower()] + base[j + 1:]
        elif i and scramble_every and i % scramble_every == scramble_every // 2 + 1 and len(base) > 2:
            # a stutter: one letter twice, like a datamoshed frame repeating a block ("sliide")
            j = 1 + int(_u(seed, i, base, "stutter") * (len(base) - 2))
            w = base[:j] + base[j] + base[j:]
        out.append(zalgo(w, k, seed=f"{seed}:{i}", marks=marks, legible=False, style="strike" if i % 2 else "mix"))
    return out


def build_parser():
    import argparse
    p = argparse.ArgumentParser(prog="bro zalgo", description="Corrupt some text, tastefully: combining marks that "
                                "every house font draws, a cap that keeps it legible, the same marks every time "
                                "for the same seed. Reads stdin when there is no text.")
    p.add_argument("text", nargs="*")
    p.add_argument("--level", "-l", default="light",
                   help="whisper light medium heavy max, or a number 0..1 (default light)")
    p.add_argument("--seed", "-s", default="0", help="same seed, same marks (default 0)")
    p.add_argument("--style", choices=sorted(SPREAD), default="mix",
                   help="mix (default), strike (the s̷l̷a̷s̷h first) or stack (no strikes)")
    p.add_argument("--creep", type=float, default=0.0, help="-1..1: heavier toward the start (<0) or the end (>0)")
    p.add_argument("--wide", action="store_true",
                   help="the tall classic marks too (Noto/DejaVu only: Inter and JetBrains Mono lack them)")
    p.add_argument("--strip", action="store_true", help="the reverse: take the marks off")
    return p


def main(argv=None) -> int:
    """bro zalgo "text" [--level light|0.4] [--seed N] [--style mix|strike|stack] [--creep X] [--wide] [--strip]"""
    import sys
    p = build_parser()
    a = p.parse_args(argv)
    try:
        k = level(a.level)
    except ValueError:
        p.error(f"--level: {a.level!r} is not one of {', '.join(LEVELS)} or a number")
    text = " ".join(a.text) if a.text else sys.stdin.read().rstrip("\n")
    if a.strip:
        print(strip(text))
        return 0
    print("\n".join(zalgo(line, k, f"{a.seed}:{n}" if n else a.seed, marks="wide" if a.wide else "safe",
                          creep=a.creep, style=a.style) for n, line in enumerate(text.split("\n"))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
