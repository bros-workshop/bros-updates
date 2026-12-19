#!/usr/bin/env python3
"""Deck pairings for the cursor look: which look is in effect, and whether it's yours or the deck's.

Every deck pairs a look (deck.json `cursor.look`, LongBoard schema). A look you pick (`bro cursor set LOOK`) is
saved in the every-deck layer of your overrides unless the deck has its own saved choice. Clear the shared pick with `bro cursor set deck-default`.

  pairing.py source            -> "yours|override|deck LOOK PAIRED DECKNAME DECKTITLE" for the riding deck
  pairing.py upgrade           one-time, for installs that predate pairings: keep the look they had (rainbow)
                               as an explicit pick, so an update never changes anyone's cursor by itself.
                               Prints "pinned" when it wrote the pick. No-op on fresh installs (no ledger yet).
  pairing.py mark              record that this install knows about pairings (fresh installs, after install)
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("HYPRBRO_ROOT") or os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(ROOT, "longboard", "lib"), os.path.join(ROOT, "fit", "cursors")]

MARK = "pairings-v1"


def state_dir():
    return os.environ.get("HYPRBRO_STATE") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state"), "hyprbro")


def _dig(d, dotted):
    for part in dotted.split("."):
        d = d.get(part) if isinstance(d, dict) else None
    return d


def current_deck():
    try:
        with open(os.path.join(state_dir(), "longboard", "current")) as f:
            n = f.read().strip()
            if n:
                return n
    except OSError:
        pass
    try:
        with open(os.environ.get("HYPRBRO_DECK") or os.path.join(state_dir(), "deck.json")) as f:
            return json.load(f).get("name") or ""
    except (OSError, ValueError):
        return ""


def overrides():
    from longboard import deck as deckmod
    try:
        return deckmod.read_overrides()
    except Exception:  # noqa: BLE001 — no LongBoard state yet
        return {"all": {}, "decks": {}}


def source():
    import looks
    name = current_deck()
    ov = overrides()
    own = _dig((ov.get("decks") or {}).get(name) or {}, "cursor.look")
    mine = own or _dig(ov.get("all") or {}, "cursor.look")
    paired, title = "rainbow", name
    if name:
        try:
            from longboard import deck as deckmod
            raw = deckmod.resolve(name, use_overrides=False)
            paired = looks.deck_look(raw)[0] or "-"
            title = raw.get("title") or name
        except Exception:  # noqa: BLE001
            pass
    look = looks.norm_look(mine) if mine else paired
    print("%s %s %s %s %s" % ("override" if own else "yours" if mine else "deck", look or "-", paired, name or "-", title))


def upgrade():
    st = os.path.join(state_dir(), "fit")
    if os.path.exists(os.path.join(st, MARK)):
        return 0
    if not os.path.exists(os.path.join(st, "ledger.json")):
        return 0                       # fresh install: pairings apply from the start (install marks it)
    ov = overrides()
    has = _dig(ov.get("all") or {}, "cursor.look") is not None or any(
        _dig(layer or {}, "cursor.look") is not None for layer in (ov.get("decks") or {}).values())
    if not has:
        import subprocess
        lb = os.path.join(ROOT, "longboard", "bin", "bro-longboard")
        r = subprocess.run([lb, "set", "cursor.look", '"rainbow"', "--all", "--no-apply"], capture_output=True,
                           text=True)
        if r.returncode != 0:
            print("pairing upgrade: could not keep your cursor: %s" % (r.stderr.strip() or r.stdout.strip()),
                  file=sys.stderr)
            return 1
        print("pinned")
    mark()
    return 0


def mark():
    st = os.path.join(state_dir(), "fit")
    os.makedirs(st, exist_ok=True)
    with open(os.path.join(st, MARK), "w") as f:
        f.write("cursor looks follow the deck unless you pick one (bro cursor set deck-default)\n")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "source"
    if cmd == "source":
        source()
    elif cmd == "upgrade":
        sys.exit(upgrade())
    elif cmd == "mark":
        mark()
    else:
        sys.exit("pairing.py: source | upgrade | mark")
