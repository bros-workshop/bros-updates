"""The two slow answers hooks/deck needs, kept between Deck rides.

  ride.py entrance-conf DECK WORDMARK      dropin_common.py entrance-conf, drawing WORDMARK only when it would change
  ride.py boot-hash DECK RIG CACHE         dropin_common.py boot-hash, reading each generator's code once

Not part of dropin_common.py: that file is one of the things the boot screens are made from, so changing it makes
every machine rebuild them.
"""
import hashlib
import json
import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dropin_common as common  # noqa: E402


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def save(path, value):
    with open(path + ".new", "w") as f:
        json.dump(value, f)
    os.replace(path + ".new", path)


def draw_wordmark(path, size, palette):
    """The wordmark is a mask: the screen size, the code and the fonts shape it, never the Deck's colors.
    PATH.from says what the one on disk was drawn from."""
    fonts = ("/var/cache/fontconfig", os.path.expanduser("~/.local/share/fonts"), os.path.expanduser("~/.fonts"))
    made = [size, *(digest(os.path.join(HERE, f)) for f in ("brandart.py", "ringart.py", "dropin_common.py")),
            *(os.stat(d).st_mtime_ns if os.path.isdir(d) else 0 for d in fonts)]
    if os.path.isfile(path) and common.read_json(path + ".from") == made:
        return
    import brandart
    import numpy as np
    from PIL import Image
    Image.fromarray(brandart.keyframe_text(size, palette)[..., 3].astype(np.uint8), "L").save(path)
    save(path + ".from", made)


def entrance_conf(deck_path, wordmark):
    sys.argv = ["dropin_common.py", "entrance-conf", deck_path]
    runpy.run_path(os.path.join(HERE, "dropin_common.py"), run_name="__main__")
    deck = common.load_deck(deck_path)
    if deck["dropin"].get("entrance_wordmark", True):
        try:
            size = min(common.panel_size())
            draw_wordmark(wordmark, size, deck["palette"])
            print("wordmark=%s" % wordmark)
            print("wordmark_ref=%d" % size)
        except Exception as e:  # noqa: BLE001 (no Pango: the entrance just has no wordmark)
            print("# no wordmark: %s" % e)


def boot_hash(deck_path, rig_path, cache):
    """Taking the comments out of a generator means tokenizing it, so CACHE keeps the result per file content."""
    kept, used, plain = common.read_json(cache), {}, common._normalized_source
    kept = kept if isinstance(kept, dict) else {}

    def code(path):
        key = digest(path)
        used[key] = kept[key] if key in kept else plain(path)
        return used[key]
    common._normalized_source = code
    print(common.boot_hash(deck_path, rig_path))
    if used.keys() != kept.keys():
        save(cache, used)


if __name__ == "__main__":
    {"entrance-conf": entrance_conf, "boot-hash": boot_hash}[sys.argv[1]](*sys.argv[2:])
