"""Cursor looks (color treatments), theme names and the deck -> target resolution.

Light module (no numpy/cairo): used by the fast hook paths, `bro cursor` and fitapply.

Looks
  rainbow  HyprBro-Rainbow   the spinning deck rainbow (default, animated; the only look with a soft style)
  deck     HyprBro-Deck      the riding deck's two accent colors, faceted
  twotone  HyprBro-Twotone   exactly two colors: the ones the deck names in `cursor.colors`, else its two accents
  neon     HyprBro-Neon      electric cyan edge line on dark smoked glass
  pink     HyprBro-Pink      solid hot pink, white-hot edge
  chrome   HyprBro-Chrome    calm white chrome, no color
  phosphor HyprBro-Phosphor  green-screen phosphor on black glass, pixel-sharp, scanlines
  brimstone HyprBro-Brimstone a molten edge on charred obsidian
  ice      HyprBro-Ice       black ice: frosted body, cold white facets
  crosstalk HyprBro-Crosstalk cyan and magenta faces, each fringed by the other, pulled out of register
           (made for the Zalgo deck, selectable on any)

Every deck pairs a look (deck.json `cursor.look`); a look you pick (`bro cursor set …`, saved for every deck)
wins over the pairing until `bro cursor set deck-default`.

Every look exists in both stances (regular, goofy = left-handed mirror) and is drawn at the sizes the chosen
pointer size and the screens need (naming.sizes_for). Each look has full, chill and still variants. Still does not
animate.

Names: rainbow keeps the names it always had (naming.theme_name: HyprBro-Rainbow[-Soft][-Goofy][-Chill|-Still]);
the other looks are HyprBro-<Look>[-Goofy][-Chill|-Still].
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import naming  # noqa: E402  (pure python)

DEFAULT_LOOK = "rainbow"
SIZE_CHOICES = (32, 48, 64)               # what `bro cursor list` and Welcome offer; 48 is the default
DEFAULT_SIZE = 48

LOOKS = {
    "rainbow": {"title": "Rainbow", "base": "HyprBro-Rainbow", "animated": True,
                "blurb": "the spinning deck rainbow, faceted neon (house default)"},
    "deck": {"title": "Deck", "base": "HyprBro-Deck", "animated": True,
             "blurb": "your deck's two accent colors, faceted; follows the deck"},
    "twotone": {"title": "Two-Tone", "base": "HyprBro-Twotone", "animated": True,
                "blurb": "exactly two colors, one down each half; your deck names them"},
    "neon": {"title": "Neon", "base": "HyprBro-Neon", "animated": True,
             "blurb": "electric cyan edge on dark smoked glass"},
    "pink": {"title": "Hot Pink", "base": "HyprBro-Pink", "animated": True,
             "blurb": "solid hot pink with a white-hot edge"},
    "chrome": {"title": "Chrome", "base": "HyprBro-Chrome", "animated": True,
               "blurb": "calm white chrome, no color"},
    "phosphor": {"title": "Phosphor", "base": "HyprBro-Phosphor", "animated": True,
                 "blurb": "green-screen phosphor on black glass: pixel-sharp, scanlines, CRT glow"},
    "brimstone": {"title": "Brimstone", "base": "HyprBro-Brimstone", "animated": True,
                  "blurb": "a molten edge, white-hot to deep red, on charred obsidian"},
    "ice": {"title": "Black Ice", "base": "HyprBro-Ice", "animated": True,
            "blurb": "frosted ice, cold white facets, a cyan chill"},
    "crosstalk": {"title": "Crosstalk", "base": "HyprBro-Crosstalk", "animated": True,
                  "blurb": "cyan and magenta faces, pulled slightly out of register (made for Zalgo)"},
}
ORDER = ["rainbow", "deck", "twotone", "neon", "pink", "chrome", "phosphor", "brimstone", "ice",
         "crosstalk"]
DECK_DEFAULT = "deck-default"   # `bro cursor set deck-default`: drop your pick, the riding deck's pairing applies

# words people use for a look (CLI, lingo synonyms)
ALIASES = {
    "rainbow": "rainbow", "rgb": "rainbow", "hyprbro": "rainbow", "default": "rainbow", "house": "rainbow",
    "deck": "deck", "accent": "deck", "accents": "deck", "theme": "deck", "palette": "deck",
    "twotone": "twotone", "two-tone": "twotone", "two-color": "twotone", "two-colors": "twotone", "two-colored": "twotone",
    "silk": "twotone", "shot-silk": "twotone",
    "neon": "neon", "glass": "neon", "tron": "neon", "cyan": "neon", "outline": "neon",
    "pink": "pink", "hot-pink": "pink", "hotpink": "pink", "hot_pink": "pink", "magenta": "pink",
    "chrome": "chrome", "white": "chrome", "silver": "chrome", "calm": "chrome", "plain": "chrome",
    "phosphor": "phosphor", "green": "phosphor", "terminal": "phosphor", "matrix": "phosphor", "crt": "phosphor",
    "green-screen": "phosphor", "greenscreen": "phosphor", "root": "phosphor",
    "brimstone": "brimstone", "ember": "brimstone", "fire": "brimstone", "lava": "brimstone", "molten": "brimstone",
    "hellfire": "brimstone", "flame": "brimstone",
    "ice": "ice", "black-ice": "ice", "blackice": "ice", "frost": "ice", "frosty": "ice", "icy": "ice",
    "frozen": "ice", "glacier": "ice",
    "crosstalk": "crosstalk", "cross-talk": "crosstalk", "zalgo": "crosstalk", "cyan-and-magenta": "crosstalk",
    "cyan-magenta": "crosstalk", "magenta-and-cyan": "crosstalk",
}

ANIMS = ("full", "chill", "still")


def norm_look(word):
    """'Hot Pink' / 'hot-pink' / 'HyprBro-Pink' -> 'pink'; None if unknown."""
    if not word:
        return None
    w = str(word).strip().lower().replace(" ", "-")
    if w.startswith("hyprbro-"):
        rest = w[len("hyprbro-"):].split("-")[0]
        for k, v in LOOKS.items():
            if v["base"].lower() == "hyprbro-" + rest:
                return k
        return None
    return ALIASES.get(w)


def theme_name(look, stance="regular", anim="full", style="sharp"):
    """Installed theme directory/name for a look, stance and animation level."""
    look = look if look in LOOKS else DEFAULT_LOOK
    if look == "rainbow":
        return naming.theme_name("HyprBro-Rainbow", stance, anim, style)
    return naming.theme_name(LOOKS[look]["base"], stance, anim, "sharp")


def all_theme_names(look, stance, style="sharp"):
    return [theme_name(look, stance, variant, style) for variant in ANIMS]


def deck_look(deck):
    """-> (look, foreign). foreign = a non-HyprBro theme the deck names (cursor.theme), used as is."""
    cur = deck.get("cursor") if isinstance(deck.get("cursor"), dict) else {}
    theme = str(cur.get("theme") or "HyprBro-Rainbow")
    look = norm_look(cur.get("look"))
    if not theme.startswith("HyprBro-"):
        return None, theme
    if look is None:
        # cursor.theme = HyprBro-Pink selects the look too; HyprBro-Rainbow (every shipped deck) means "no opinion"
        tl = norm_look(theme)
        look = tl if tl and tl != "rainbow" else DEFAULT_LOOK
    return look, None


def target(deck, anim="full"):
    """-> dict(theme, look, stance, style, lean, anim, foreign) for a deck and an animation level."""
    stance, lean, style = naming.deck_cursor_opts(deck)
    look, foreign = deck_look(deck)
    if foreign:
        return {"theme": foreign, "look": None, "stance": stance, "style": style, "lean": lean, "anim": anim,
                "foreign": True}
    if look != "rainbow":
        style = "sharp"          # the soft (round-1) set exists for the rainbow only
    # Different names make clients invalidate the old pointer, including the still stand-in.
    name = theme_name(look, stance, anim, style) + ("-Hand" if naming.hand_pointer(deck) else "")
    return {"theme": name, "look": look, "stance": stance,
            "style": style, "lean": lean, "anim": anim, "foreign": False}


def is_ours(theme):
    return theme == naming.X11_THEME or any(theme == v["base"] or theme.startswith(v["base"] + "-") for v in LOOKS.values())


def _list(a):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
    import theme_cache
    here = {n for n in os.listdir(a.icons) if naming.usable(os.path.join(a.icons, n))} \
        if os.path.isdir(a.icons) else set()
    here |= {naming.read_record(d).get("name") for d in theme_cache.parked("cursors")}
    print("cursor looks  (bro cursor set LOOK; deck-default lets each deck pick)")
    for k in ORDER:
        v = LOOKS[k]
        mark = ("\u25b6" if k == a.look else " ") + ("\u25c7" if k == a.paired and a.source == "yours" else " ")
        names = all_theme_names(k, a.stance, a.style if k == "rainbow" else "sharp")
        if a.theme.endswith("-Hand"):
            names = [name + "-Hand" for name in names]
        have = "ready" if here & set(names) else "builds on first use"
        print(" %s %-9s %-9s %s  [%s]" % (mark, k, v["title"], v["blurb"], have))
    sizes = sorted(set(SIZE_CHOICES) | {a.configured})
    row = "  ".join(("\u25b6%d" if s == a.configured else " %d") % s for s in sizes)
    print("sizes         %s   (bro cursor size N|bigger|smaller; 16-128 work, 48 is the house size)" % row)
    if a.size != a.configured:
        print("              you get %d here: DisplayLink's cursor plane is 64 px (cursor.displaylink_cap)" % a.size)
    st = "  ".join(("\u25b6" if s == a.stance else " ") + s for s in ("regular", "goofy"))
    print("stance        %s   (goofy = left-handed, the arrow points up-right)" % st)
    sy = "  ".join(("\u25b6" if s == a.style else " ") + s for s in ("sharp", "soft"))
    print("style         %s   (soft = the round-1 rounded rainbow; rainbow only)" % sy)
    print("now           %s @ %d, animation %s (bro deck set cursor.animation full|chill|still)" % (a.theme, a.size, a.anim))
    if a.source == "yours":
        print("              the look is your pick (\u25c7 = this deck's pairing: bro cursor set deck-default)")
    elif a.source == "deck":
        print("              the look is this deck's pairing (bro cursor set LOOK makes it yours)")


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="cursor looks: names and the `bro cursor list` table")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("names")
    n = sp.add_parser("norm")
    n.add_argument("word", nargs="+")
    t = sp.add_parser("title")
    t.add_argument("look")
    li = sp.add_parser("list")
    for k in ("look", "stance", "style", "theme", "anim", "icons", "source", "paired"):
        li.add_argument("--" + k, default="")
    li.add_argument("--size", type=int, default=DEFAULT_SIZE)
    li.add_argument("--configured", type=int, default=DEFAULT_SIZE)
    a = ap.parse_args(argv)
    if a.cmd == "names":
        print(" | ".join(ORDER))
    elif a.cmd == "norm":
        k = norm_look(" ".join(a.word))
        if not k:
            return 1
        print(k)
    elif a.cmd == "title":
        print(LOOKS.get(a.look, {}).get("title", a.look))
    elif a.cmd == "list":
        _list(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
