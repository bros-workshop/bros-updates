"""Compare a real Limine screen (a full-resolution QEMU screendump) with limlayout's prediction.

usage: menu_match.py DUMP.png LIMINE_DIR [menu|expanded] [SELECTED]   (SNAPS=N for the expanded tree)

LIMINE_DIR is gen_limine.py's output the test ESP was built from; the tree is boottest.sh's (the shape of the real
menu). Prints the count of pixels that differ by more than 2/255 and exits 1 if there are any. Writes
DUMP-sim.png (the prediction) and DUMP-diff.png (the differing pixels) next to the dump.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "limine"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "lib"))
import numpy as np
from PIL import Image
import limlayout as L, gen_limine as G
from dropin_common import hex_rgb
dump = np.asarray(Image.open(sys.argv[1]).convert("RGB"))
d = sys.argv[2]
Wp, Hp = Image.open(d + "/dropin-wallpaper.png").size
if dump.shape[1] != Wp:   # QEMU's std VGA dumps a 1366-wide mode as 1360 wide: re-slice at the real pitch
    flat = dump.reshape(-1, 3)
    n = len(flat) // Wp
    dump = flat[:n * Wp].reshape(n, Wp, 3)
    print("re-sliced the dump at pitch %d: %d of %d rows" % (Wp, n, Hp))
W, H = Wp, Hp
blk = dict(l.split(": ", 1) for l in open(d + "/limine-block.conf").read().splitlines() if ": " in l and not l.startswith("#"))
g = G.menu_grid(W, H)
wp = np.asarray(Image.open(d + "/dropin-wallpaper.png").convert("RGB"))
font = open(d + "/dropin-font.bin", "rb").read()
c = lambda h: tuple(int(v * 255 + .5) for v in hex_rgb(h))
colors = {"default": c(blk["term_foreground"]), "branding": c(blk["interface_branding_colour"]),
          "help": c(blk["interface_help_colour"]), "help_bright": c(blk["interface_help_colour_bright"]),
          "ansi6": c(blk["term_palette"].split(";")[6])}
mode = sys.argv[3] if len(sys.argv) > 3 else "menu"
nsn = int(os.environ.get("SNAPS", "3"))
tree = L.example_tree(expand_snapshots=(mode == "expanded"), n_snapshots=nsn)
# the test config's snapshot names / comments (tools/qemu/boottest.sh)
snap = tree[0].sub[2]
snap.comment = "%d snapshots" % nsn
tree[0].sub[0].comment = "Kernel version: " + os.uname().release
tree[1].sub[0].comment = None
tree[2].comment = "Default EFI loader"
sel = int(sys.argv[4]) if len(sys.argv) > 4 else 1
best = None
for t in ([str(v) for v in range(31)] if mode == "menu" else ["0"]):
    texts, reg = L.layout(g, tree, selected=sel, branding=blk.get("interface_branding", ""),
                          timeout_running=(mode == "menu"), timeout_text=t)
    sim = L.render(wp, g, texts, font, colors)
    diff = np.abs(sim[:dump.shape[0]].astype(int) - dump.astype(int)).max(axis=2)
    if os.environ.get("ALLOW_TEXT") == "1":   # only the art must match: ignore every text cell
        for tx in texts:
            x0, y0, x1, y1 = g.rect(tx.col, tx.row, len(tx.s), 1)
            diff[y0:y1, x0:x1] = 0
    bad = int((diff > 2).sum())
    if best is None or bad < best[0]:
        best = (bad, t, sim, diff)
bad, t, sim, diff = best
print("pixels differing (>2/255): %d of %d (%.4f%%), timeout digit %s, max diff %d" % (bad, diff.size, 100.0 * bad / diff.size, t, diff.max()))
ys, xs = np.nonzero(diff > 2)
if len(ys):
    print("diff bbox x %d..%d y %d..%d" % (xs.min(), xs.max(), ys.min(), ys.max()))
Image.fromarray(((diff > 2) * 255).astype(np.uint8)).save(os.path.splitext(sys.argv[1])[0] + "-diff.png")
Image.fromarray(sim).save(os.path.splitext(sys.argv[1])[0] + "-sim.png")
sys.exit(1 if bad else 0)
