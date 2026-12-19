"""Optional first-desktop cache. Changes here do not invalidate root boot artwork."""
import os
import sys

from dropin_common import load_deck


def entrance_tile(path, palette, word):
    """Center half of a 1024px reference keyframe in Wayland XRGB8888."""
    import tempfile
    import numpy as np
    import ringart as ra

    # One continuous tube suffices for the still. Skip the animated shards.
    frame = ra.keyframe(1024, 1024, palette, ring=ra.ring_image(1024, palette, ss=1))
    if word:
        import brandart
        wm = brandart.keyframe_text(1024, palette)
        ra.composite_over(frame, wm, 512 - wm.shape[1] // 2, 512 - wm.shape[0] // 2)
    rgb = (np.clip(frame[256:768, 256:768], 0, 1) * 255 + .5).astype(np.uint32)
    with tempfile.NamedTemporaryFile(dir=os.path.dirname(path), delete=False) as f:
        try:
            ((rgb[:, :, 0] << 16) | (rgb[:, :, 1] << 8) | rgb[:, :, 2]).tofile(f)
            f.flush()
            os.replace(f.name, path)
        except OSError:
            os.unlink(f.name)
            raise


if __name__ == "__main__":
    deck, tile, conf = sys.argv[1:]
    with open(conf, encoding="utf-8") as src:
        wordmark = any(line.startswith("wordmark=") for line in src)
    entrance_tile(tile, load_deck(deck)["palette"], wordmark)
